"""Lakeshore Organ Alliance - organ-donor referral intake environment.

The OPO intake desk imports Spectrum Butterworth Hospital's donor-referral
notification and withdrawal wires verbatim as custody records. Receipt is
notification custody only: no clinical eligibility, acceptance, allocation,
procurement or transplantation state exists here.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

REFERRING_HOSPITAL_ID = "HOSP-GR-004"
REFERRING_HOSPITAL_NAME = "Spectrum Butterworth Hospital"
REFERRING_HOSPITAL_TIME_ZONE = "America/Detroit"

BloodType = Literal["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
AuthorizationStatus = Literal["PENDING", "AUTHORIZED", "DECLINED"]
WithdrawalReason = Literal[
    "DONOR_DID_NOT_PROGRESS",
    "AUTHORIZATION_WITHDRAWN",
    "MEDICAL_EXCLUSION",
    "OTHER",
]
CustodyStatus = Literal["PENDING", "WITHDRAWN"]

BLOOD_TYPE_VALUES = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
AUTHORIZATION_STATUS_VALUES = ("PENDING", "AUTHORIZED", "DECLINED")
WITHDRAWAL_REASON_VALUES = (
    "DONOR_DID_NOT_PROGRESS",
    "AUTHORIZATION_WITHDRAWN",
    "MEDICAL_EXCLUSION",
    "OTHER",
)
CUSTODY_STATUS_VALUES = ("PENDING", "WITHDRAWN")


class IntakeError(Exception):
    """A refused intake request carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


# ---------------------------------------------------------------------------
# Input contract helpers (annotations do not validate at runtime)
# ---------------------------------------------------------------------------


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise IntakeError(
            "INVALID_ARGUMENT",
            f"{field} must be a string, got {type(value).__name__}",
            field,
        )
    if value == "":
        raise IntakeError("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
    return value


def _require_age(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise IntakeError(
            "INVALID_PATIENT_AGE",
            f"patient_age must be an integer number of whole years between 0 and 110, got {value!r}",
            "patient_age",
        )
    if value < 0 or value > 110:
        raise IntakeError(
            "INVALID_PATIENT_AGE",
            f"patient_age must be between 0 and 110 whole years, got {value}",
            "patient_age",
        )
    return value


def _require_choice(value: object, allowed: tuple, field: str, code: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise IntakeError(
            code,
            f"{field} must be exactly one of {', '.join(allowed)}; got {value!r}",
            field,
        )
    return value


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise IntakeError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC instant string, got {type(value).__name__}",
            field,
        )
    text = value.strip()
    if not text:
        raise IntakeError("INVALID_TIMESTAMP", f"{field} must be a non-empty ISO 8601 UTC instant", field)
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise IntakeError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC instant such as 2026-07-20T13:40:00Z, got {value!r}",
            field,
        )
    if parsed.tzinfo is None:
        raise IntakeError(
            "INVALID_TIMESTAMP",
            f"{field} must carry a UTC offset (Z or +00:00), got {value!r}",
            field,
        )
    if parsed.utcoffset() != timedelta(0):
        raise IntakeError(
            "INVALID_TIMESTAMP",
            f"{field} must be a UTC instant (Z or +00:00 offset), got {value!r}",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise IntakeError(
            "INVALID_DATE_WINDOW",
            f"{field} must be a calendar date string formatted YYYY-MM-DD",
            field,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise IntakeError(
            "INVALID_DATE_WINDOW",
            f"{field} must be a calendar date formatted YYYY-MM-DD, got {value!r}",
            field,
        )


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ReceivedWithdrawal(BaseModel):
    referral_id: str = Field(
        description="Hospital referral key identifying the parent received referral; unique among withdrawals."
    )
    donor_id: str = Field(description="Must equal the parent received referral's donor_id.")
    reason: WithdrawalReason = Field(
        description="Non-progression reason exactly as transmitted by the hospital; immutable."
    )
    withdrawn_at: str = Field(
        description="ISO 8601 UTC instant from the withdrawal wire, stored exactly as received; immutable."
    )
    received_at: str = Field(description="ISO 8601 UTC instant of local withdrawal import.")


class ReceivedReferral(BaseModel):
    referral_id: str = Field(
        description="Hospital business key; unique across PENDING and WITHDRAWN history and never reused."
    )
    donor_id: str = Field(
        description="Hospital donor key; may appear on several independent received referrals over time."
    )
    hospital_id: str = Field(description="Referring hospital reference key; must be HOSP-GR-004.")
    patient_age: int = Field(
        default=0,
        ge=0,
        le=110,
        description="Whole years 0-110 at referral_time, exactly as received.",
    )
    blood_type: BloodType = Field(description="One of A+, A-, B+, B-, AB+, AB-, O+, O-.")
    ventilator_since: str = Field(
        description="ISO 8601 UTC instant stored exactly as received; at or before brain_death_declared_at."
    )
    brain_death_declared_at: str = Field(
        description="ISO 8601 UTC instant stored exactly as received; between ventilator_since and referral_time."
    )
    authorization_status: AuthorizationStatus = Field(
        description="PENDING, AUTHORIZED or DECLINED as asserted by the hospital; never recomputed here."
    )
    referral_time: str = Field(
        description="ISO 8601 UTC instant of the hospital referral, stored exactly as received."
    )
    status: CustodyStatus = Field(
        default="PENDING",
        description="Current custody status: PENDING on import, WITHDRAWN after a terminal withdrawal.",
    )
    wire_status: Literal["PENDING"] = Field(
        default="PENDING",
        description="Original hospital submission status; always PENDING and never rewritten by a withdrawal.",
    )
    received_at: str = Field(description="ISO 8601 UTC instant of local import, taken from current_time.")
    withdrawn_at: Optional[str] = Field(
        default=None,
        description="ISO 8601 UTC instant copied from the withdrawal wire; null until withdrawal, then immutable.",
    )
    withdrawal_reason: Optional[WithdrawalReason] = Field(
        default=None,
        description="Withdrawal reason copied from the wire; null until withdrawal, then immutable.",
    )


class IntakeHospital(BaseModel):
    hospital_id: str = Field(description="Referring hospital reference key, HOSP-GR-004.")
    display_name: str = Field(description="Display name used on every readback: Spectrum Butterworth Hospital.")
    time_zone: str = Field(description="IANA time zone used for calendar-day date windows.")


def _seed_hospitals() -> Dict[str, IntakeHospital]:
    return {
        REFERRING_HOSPITAL_ID: IntakeHospital(
            hospital_id=REFERRING_HOSPITAL_ID,
            display_name=REFERRING_HOSPITAL_NAME,
            time_zone=REFERRING_HOSPITAL_TIME_ZONE,
        )
    }


class LakeshoreOrganAllianceState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant (ISO 8601 UTC) advanced by the runtime; tools stamp receipts from it.",
    )
    hospitals: Dict[str, IntakeHospital] = Field(
        default_factory=_seed_hospitals,
        description="Fixed referring-hospital reference rows keyed by hospital_id.",
    )
    referrals: Dict[str, ReceivedReferral] = Field(
        default_factory=dict,
        description="Received custody records keyed by the hospital referral_id.",
    )
    withdrawals: Dict[str, ReceivedWithdrawal] = Field(
        default_factory=dict,
        description="Immutable withdrawal receipts keyed by referral_id.",
    )


AUTHORING_POLICY = {
    "seed": ["/hospitals", "/referrals", "/withdrawals"],
    "advance": [],
    "protected": [
        "/referrals/*/referral_id",
        "/referrals/*/donor_id",
        "/referrals/*/hospital_id",
        "/withdrawals/*/referral_id",
        "/withdrawals/*/donor_id",
        "/withdrawals/*/reason",
        "/withdrawals/*/withdrawn_at",
        "/withdrawals/*/received_at",
    ],
    "collections": {
        "/hospitals": {"key": "hospital_id"},
        "/referrals": {"key": "referral_id"},
        "/withdrawals": {"key": "referral_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the intake links and mirrored withdrawal copies an author could break."""
    hospitals = after.get("hospitals") or {}
    referrals = after.get("referrals") or {}
    withdrawals = after.get("withdrawals") or {}

    for key, row in referrals.items():
        referral_id = row.get("referral_id")
        if referral_id != key:
            raise ValueError(
                f"referrals[{key}].referral_id is {referral_id!r}; a received referral must be stored under its own referral_id"
            )
        if row.get("hospital_id") not in hospitals:
            raise ValueError(
                f"referrals[{key}].hospital_id {row.get('hospital_id')!r} is not a known referring hospital; "
                f"accepted values: {sorted(hospitals)}"
            )
        receipt = withdrawals.get(referral_id)
        if row.get("status") == "PENDING":
            if receipt is not None or row.get("withdrawn_at") is not None or row.get("withdrawal_reason") is not None:
                raise ValueError(
                    f"referrals[{key}] is PENDING, so withdrawals[{referral_id}] and its withdrawn_at/withdrawal_reason "
                    f"must be absent (got withdrawn_at={row.get('withdrawn_at')!r}, "
                    f"withdrawal_reason={row.get('withdrawal_reason')!r})"
                )
            continue
        if receipt is None:
            raise ValueError(
                f"referrals[{key}] is WITHDRAWN but no withdrawals[{referral_id}] receipt exists; "
                f"a WITHDRAWN referral needs a receipt with reason in {list(WITHDRAWAL_REASON_VALUES)}"
            )
        if receipt.get("donor_id") != row.get("donor_id"):
            raise ValueError(
                f"withdrawals[{referral_id}].donor_id {receipt.get('donor_id')!r} must equal "
                f"referrals[{referral_id}].donor_id {row.get('donor_id')!r}"
            )
        if row.get("withdrawn_at") != receipt.get("withdrawn_at") or row.get("withdrawal_reason") != receipt.get("reason"):
            raise ValueError(
                f"referrals[{key}] withdrawal mirror must equal withdrawals[{referral_id}] "
                f"(expected withdrawn_at={receipt.get('withdrawn_at')!r}, withdrawal_reason={receipt.get('reason')!r}; "
                f"got withdrawn_at={row.get('withdrawn_at')!r}, withdrawal_reason={row.get('withdrawal_reason')!r})"
            )

    for key, receipt in withdrawals.items():
        if receipt.get("referral_id") != key:
            raise ValueError(
                f"withdrawals[{key}].referral_id is {receipt.get('referral_id')!r}; a receipt must be stored under its referral_id"
            )
        if key not in referrals:
            raise ValueError(
                f"withdrawals[{key}] has no matching referrals[{key}]; a withdrawal can only close an already received referral"
            )


DATABASE_SCHEMA = [ReceivedWithdrawal, ReceivedReferral, IntakeHospital, LakeshoreOrganAllianceState]


# ---------------------------------------------------------------------------
# Readback serializers
# ---------------------------------------------------------------------------


def _withdrawal_view(receipt: ReceivedWithdrawal) -> dict:
    return {
        "referral_id": receipt.referral_id,
        "donor_id": receipt.donor_id,
        "reason": receipt.reason,
        "withdrawn_at": receipt.withdrawn_at,
        "received_at": receipt.received_at,
    }


def _submission_view(referral: ReceivedReferral) -> dict:
    """The original hospital submission wire exactly as received; its status stays PENDING."""
    return {
        "referral_id": referral.referral_id,
        "donor_id": referral.donor_id,
        "hospital_id": referral.hospital_id,
        "patient_age": referral.patient_age,
        "blood_type": referral.blood_type,
        "ventilator_since": referral.ventilator_since,
        "brain_death_declared_at": referral.brain_death_declared_at,
        "authorization_status": referral.authorization_status,
        "referral_time": referral.referral_time,
        "status": referral.wire_status,
    }


def _referral_summary(referral: ReceivedReferral, hospitals: Dict[str, IntakeHospital]) -> dict:
    hospital = hospitals.get(referral.hospital_id)
    return {
        "referral_id": referral.referral_id,
        "donor_id": referral.donor_id,
        "hospital_id": referral.hospital_id,
        "hospital_display_name": hospital.display_name if hospital is not None else None,
        "patient_age": referral.patient_age,
        "blood_type": referral.blood_type,
        "ventilator_since": referral.ventilator_since,
        "brain_death_declared_at": referral.brain_death_declared_at,
        "authorization_status": referral.authorization_status,
        "referral_time": referral.referral_time,
        "status": referral.status,
        "received_at": referral.received_at,
        "withdrawn_at": referral.withdrawn_at,
        "withdrawal_reason": referral.withdrawal_reason,
        "submission": _submission_view(referral),
    }


def _referral_detail(
    referral: ReceivedReferral,
    hospitals: Dict[str, IntakeHospital],
    withdrawals: Dict[str, ReceivedWithdrawal],
) -> dict:
    view = _referral_summary(referral, hospitals)
    receipt = withdrawals.get(referral.referral_id)
    view["withdrawal"] = _withdrawal_view(receipt) if receipt is not None else None
    return view


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class LakeshoreOrganAlliance:
    """Referral intake desk of the regional organ procurement organization."""

    def __init__(self, config: dict):
        self.config = LakeshoreOrganAllianceState(**config)

    # -- internal helpers ---------------------------------------------------

    def _current_instant(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _zone(self) -> ZoneInfo:
        hospital = self.config.hospitals.get(REFERRING_HOSPITAL_ID)
        if hospital is None and self.config.hospitals:
            hospital = next(iter(self.config.hospitals.values()))
        name = hospital.time_zone if hospital is not None else REFERRING_HOSPITAL_TIME_ZONE
        try:
            return ZoneInfo(name)
        except Exception:
            raise IntakeError(
                "INVALID_TIME_ZONE",
                f"hospital time_zone {name!r} is not a loadable IANA time zone",
                "time_zone",
            )

    # -- write tools --------------------------------------------------------

    @tool
    def import_donor_referral(
        self,
        referral_id: str,
        donor_id: str,
        hospital_id: str,
        patient_age: int,
        blood_type: BloodType,
        ventilator_since: str,
        brain_death_declared_at: str,
        authorization_status: AuthorizationStatus,
        referral_time: str,
        status: Literal["PENDING"],
    ) -> dict:
        """Import one hospital donor-referral notification wire verbatim as a PENDING custody record.

        Args:
            referral_id: Hospital business key, unique across all received history; a duplicate is refused even after withdrawal.
            donor_id: Hospital donor key; the same donor may later arrive under a fresh referral_id.
            hospital_id: Referring hospital reference key; must resolve to the single known hospital HOSP-GR-004.
            patient_age: Whole years at referral_time, integer 0-110.
            blood_type: Exactly one of A+, A-, B+, B-, AB+, AB-, O+, O-.
            ventilator_since: ISO 8601 UTC instant, at or before brain_death_declared_at.
            brain_death_declared_at: ISO 8601 UTC instant, between ventilator_since and referral_time.
            authorization_status: PENDING, AUTHORIZED or DECLINED as asserted by the hospital; stored as received.
            referral_time: ISO 8601 UTC instant of the hospital referral, not after the current time.
            status: Submission status; only PENDING means the referral stands as notified.

        Returns:
            The new ReceivedReferral with resolved hospital_display_name, top-level current status PENDING, received_at, null withdrawal fields, and a nested submission object holding the ten wire values with the original wire status PENDING. Refusals return {"success": false, "error": {...}} and write nothing.
        """
        try:
            referral_id = _require_text(referral_id, "referral_id")
            existing = self.config.referrals.get(referral_id)
            if existing is not None:
                raise IntakeError(
                    "REFERRAL_ALREADY_RECEIVED",
                    f"referral_id {referral_id} has already been received with status {existing.status}; "
                    f"a referral_id is never re-imported, so a later notification for the same donor needs a new referral_id",
                    "referral_id",
                )
            donor_id = _require_text(donor_id, "donor_id")
            hospital_id = _require_text(hospital_id, "hospital_id")
            age = _require_age(patient_age)
            blood_type = _require_choice(blood_type, BLOOD_TYPE_VALUES, "blood_type", "INVALID_BLOOD_TYPE")
            authorization_status = _require_choice(
                authorization_status,
                AUTHORIZATION_STATUS_VALUES,
                "authorization_status",
                "INVALID_AUTHORIZATION_STATUS",
            )
            if status != "PENDING":
                raise IntakeError(
                    "INVALID_SUBMISSION_STATUS",
                    f"status must be PENDING on the submission wire; got {status!r}",
                    "status",
                )
            ventilator_dt = _parse_instant(ventilator_since, "ventilator_since")
            brain_death_dt = _parse_instant(brain_death_declared_at, "brain_death_declared_at")
            referral_dt = _parse_instant(referral_time, "referral_time")
            now = self._current_instant()

            if ventilator_dt > brain_death_dt:
                raise IntakeError(
                    "TIMESTAMP_ORDER_VIOLATION",
                    f"ventilator_since {ventilator_since} must be at or before brain_death_declared_at "
                    f"{brain_death_declared_at}",
                    "ventilator_since",
                )
            if brain_death_dt > referral_dt:
                raise IntakeError(
                    "TIMESTAMP_ORDER_VIOLATION",
                    f"brain_death_declared_at {brain_death_declared_at} must be at or before referral_time "
                    f"{referral_time}",
                    "brain_death_declared_at",
                )
            if referral_dt > now:
                raise IntakeError(
                    "TIMESTAMP_IN_FUTURE",
                    f"referral_time {referral_time} is after the current time {self.config.current_time}; "
                    f"a notification cannot be received before the hospital referral instant",
                    "referral_time",
                )
            if hospital_id not in self.config.hospitals:
                raise IntakeError(
                    "UNKNOWN_HOSPITAL",
                    f"hospital_id {hospital_id!r} is not a known referring hospital; "
                    f"the only accepted value is {REFERRING_HOSPITAL_ID}",
                    "hospital_id",
                )
            candidate = self.config.model_copy(deep=True)
            record = ReceivedReferral(
                referral_id=referral_id,
                donor_id=donor_id,
                hospital_id=hospital_id,
                patient_age=age,
                blood_type=blood_type,
                ventilator_since=ventilator_since,
                brain_death_declared_at=brain_death_declared_at,
                authorization_status=authorization_status,
                referral_time=referral_time,
                status="PENDING",
                wire_status="PENDING",
                received_at=candidate.current_time,
                withdrawn_at=None,
                withdrawal_reason=None,
            )
            candidate.referrals[referral_id] = record
            candidate.model_dump()
            response = _referral_detail(record, candidate.hospitals, candidate.withdrawals)
            self.config = candidate
            return response
        except IntakeError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return IntakeError(
                "INVALID_ARGUMENT",
                f"the submitted referral payload is not a valid custody record: {exc.errors()[0].get('msg', 'invalid')}",
            ).envelope()

    @tool
    def import_referral_withdrawal(
        self,
        referral_id: str,
        donor_id: str,
        reason: WithdrawalReason,
        withdrawn_at: str,
    ) -> dict:
        """Import a withdrawal wire and terminally close the matching received referral.

        Args:
            referral_id: Hospital referral key of an already imported received referral.
            donor_id: Must equal the stored donor_id on that referral.
            reason: Exactly one of DONOR_DID_NOT_PROGRESS, AUTHORIZATION_WITHDRAWN, MEDICAL_EXCLUSION, OTHER.
            withdrawn_at: ISO 8601 UTC instant at or after the stored referral_time and not after the current time.

        Returns:
            The withdrawal receipt (referral_id, donor_id, reason, withdrawn_at, received_at) plus the parent status WITHDRAWN, withdrawn_at and withdrawal_reason. Refusals return {"success": false, "error": {...}} and write nothing.
        """
        try:
            referral_id = _require_text(referral_id, "referral_id")
            donor_id = _require_text(donor_id, "donor_id")
            reason = _require_choice(reason, WITHDRAWAL_REASON_VALUES, "reason", "INVALID_WITHDRAWAL_REASON")
            withdrawn_dt = _parse_instant(withdrawn_at, "withdrawn_at")
            now = self._current_instant()

            stored = self.config.referrals.get(referral_id)
            if stored is None:
                raise IntakeError(
                    "UNKNOWN_REFERRAL",
                    f"referral_id {referral_id} has not been received; a withdrawal can only close an imported referral",
                    "referral_id",
                )
            if donor_id != stored.donor_id:
                raise IntakeError(
                    "DONOR_MISMATCH",
                    f"donor_id {donor_id} does not match the received referral's donor_id {stored.donor_id}; "
                    f"the withdrawal must name the same donor",
                    "donor_id",
                )
            if stored.status == "WITHDRAWN" or referral_id in self.config.withdrawals:
                raise IntakeError(
                    "REFERRAL_ALREADY_WITHDRAWN",
                    f"referral_id {referral_id} is already terminally WITHDRAWN with reason "
                    f"{stored.withdrawal_reason} at {stored.withdrawn_at}; the receipt is immutable and a new referral "
                    f"for the same donor needs a new referral_id",
                    "referral_id",
                )
            referral_dt = _parse_instant(stored.referral_time, "referral_time")
            if withdrawn_dt < referral_dt:
                raise IntakeError(
                    "TIMESTAMP_ORDER_VIOLATION",
                    f"withdrawn_at {withdrawn_at} is before the received referral_time {stored.referral_time}",
                    "withdrawn_at",
                )
            if withdrawn_dt > now:
                raise IntakeError(
                    "TIMESTAMP_IN_FUTURE",
                    f"withdrawn_at {withdrawn_at} is after the current time {self.config.current_time}",
                    "withdrawn_at",
                )

            candidate = self.config.model_copy(deep=True)
            receipt = ReceivedWithdrawal(
                referral_id=referral_id,
                donor_id=donor_id,
                reason=reason,
                withdrawn_at=withdrawn_at,
                received_at=candidate.current_time,
            )
            parent = ReceivedReferral.model_validate(
                {
                    **stored.model_dump(),
                    "status": "WITHDRAWN",
                    "withdrawn_at": withdrawn_at,
                    "withdrawal_reason": reason,
                }
            )
            candidate.referrals[referral_id] = parent
            candidate.withdrawals[referral_id] = receipt
            candidate.model_dump()
            response = {
                "referral_id": parent.referral_id,
                "donor_id": parent.donor_id,
                "status": parent.status,
                "withdrawn_at": parent.withdrawn_at,
                "withdrawal_reason": parent.withdrawal_reason,
                "withdrawal": _withdrawal_view(receipt),
            }
            self.config = candidate
            return response
        except IntakeError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return IntakeError(
                "INVALID_ARGUMENT",
                f"the submitted withdrawal payload is not a valid receipt: {exc.errors()[0].get('msg', 'invalid')}",
            ).envelope()

    # -- read tools ---------------------------------------------------------

    @tool
    def get_received_referral(self, referral_id: str) -> dict:
        """Read one imported referral by its hospital referral_id with its withdrawal receipt.

        Args:
            referral_id: Hospital referral key of the imported custody record to read.

        Returns:
            The referral with hospital_display_name, top-level current status, received_at, withdrawn_at, withdrawal_reason, a nested submission wire object whose status stays PENDING, and the nested withdrawal receipt (null until withdrawn). An unknown referral_id returns {"success": false, "error": {...}}.
        """
        try:
            referral_id = _require_text(referral_id, "referral_id")
            stored = self.config.referrals.get(referral_id)
            if stored is None:
                raise IntakeError(
                    "UNKNOWN_REFERRAL",
                    f"referral_id {referral_id} has not been received; this intake desk holds no record for it",
                    "referral_id",
                )
            return _referral_detail(stored, self.config.hospitals, self.config.withdrawals)
        except IntakeError as exc:
            return exc.envelope()

    @tool
    def list_received_referrals(
        self,
        status: Optional[CustodyStatus] = None,
        hospital_id: Optional[str] = None,
        donor_id: Optional[str] = None,
        withdrawal_reason: Optional[WithdrawalReason] = None,
        date_field: Optional[Literal["referral_time", "withdrawn_at"]] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List imported referrals by custody status, hospital, donor, withdrawal reason and event-date window.

        Args:
            status: Filter by current custody status PENDING or WITHDRAWN; omit for both.
            hospital_id: Filter by stored hospital reference key; omit for all hospitals.
            donor_id: Filter by hospital donor key, returning every independent referral for that donor.
            withdrawal_reason: Filter WITHDRAWN records by DONOR_DID_NOT_PROGRESS, AUTHORIZATION_WITHDRAWN, MEDICAL_EXCLUSION or OTHER.
            date_field: Event instant compared with the date window: referral_time (default) or withdrawn_at.
            date_from: Inclusive start calendar date YYYY-MM-DD in America/Detroit for date_field.
            date_to: Inclusive end calendar date YYYY-MM-DD in America/Detroit for date_field.
            page: Page number starting at 1; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 20.

        Returns:
            {"items": [...], "page": n, "page_size": n, "total": n} ordered by received_at descending then referral_id ascending; items carry the nested submission wire object (wire status PENDING) and summarize the receipt. Invalid filters return {"success": false, "error": {...}}.
        """
        try:
            if status is not None:
                status = _require_choice(status, CUSTODY_STATUS_VALUES, "status", "INVALID_STATUS_FILTER")
            if hospital_id is not None:
                hospital_id = _require_text(hospital_id, "hospital_id")
            if donor_id is not None:
                donor_id = _require_text(donor_id, "donor_id")
            if withdrawal_reason is not None:
                withdrawal_reason = _require_choice(
                    withdrawal_reason,
                    WITHDRAWAL_REASON_VALUES,
                    "withdrawal_reason",
                    "INVALID_WITHDRAWAL_REASON",
                )
            if page is None:
                page = 1
            if page_size is None:
                page_size = 20
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise IntakeError("INVALID_PAGE", f"page must be an integer of 1 or more, got {page!r}", "page")
            if (
                isinstance(page_size, bool)
                or not isinstance(page_size, int)
                or page_size < 1
                or page_size > 100
            ):
                raise IntakeError(
                    "INVALID_PAGE_SIZE",
                    f"page_size must be an integer between 1 and 100, got {page_size!r}",
                    "page_size",
                )
            if date_field is None:
                date_field = "referral_time"
            if date_field not in ("referral_time", "withdrawn_at"):
                raise IntakeError(
                    "INVALID_DATE_FIELD",
                    f"date_field must be referral_time or withdrawn_at, got {date_field!r}",
                    "date_field",
                )

            start_dt: Optional[datetime] = None
            end_dt: Optional[datetime] = None
            if date_from is not None or date_to is not None:
                zone = self._zone()
                parsed_from = _parse_calendar_date(date_from, "date_from") if date_from is not None else None
                parsed_to = _parse_calendar_date(date_to, "date_to") if date_to is not None else None
                if parsed_from is not None and parsed_to is not None and parsed_from > parsed_to:
                    raise IntakeError(
                        "INVALID_DATE_WINDOW",
                        f"date_from {parsed_from.isoformat()} is after date_to {parsed_to.isoformat()}",
                        "date_from",
                    )
                if parsed_from is not None:
                    start_dt = datetime.combine(parsed_from, time(0, 0), tzinfo=zone).astimezone(timezone.utc)
                if parsed_to is not None:
                    end_dt = datetime.combine(
                        parsed_to + timedelta(days=1), time(0, 0), tzinfo=zone
                    ).astimezone(timezone.utc)

            rows: List[ReceivedReferral] = []
            for referral in self.config.referrals.values():
                if status is not None and referral.status != status:
                    continue
                if hospital_id is not None and referral.hospital_id != hospital_id:
                    continue
                if donor_id is not None and referral.donor_id != donor_id:
                    continue
                if withdrawal_reason is not None and referral.withdrawal_reason != withdrawal_reason:
                    continue
                if start_dt is not None or end_dt is not None:
                    raw = referral.referral_time if date_field == "referral_time" else referral.withdrawn_at
                    if raw is None:
                        continue
                    try:
                        event_dt = _parse_instant(raw, date_field)
                    except IntakeError:
                        continue
                    if start_dt is not None and event_dt < start_dt:
                        continue
                    if end_dt is not None and event_dt >= end_dt:
                        continue
                rows.append(referral)

            def _received_order(row: ReceivedReferral) -> datetime:
                text = row.received_at
                normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
                parsed = datetime.fromisoformat(normalized)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed.astimezone(timezone.utc)

            rows.sort(key=lambda row: row.referral_id)
            rows.sort(key=_received_order, reverse=True)

            total = len(rows)
            start_index = (page - 1) * page_size
            page_rows = rows[start_index : start_index + page_size]
            items = [_referral_summary(row, self.config.hospitals) for row in page_rows]
            return {"items": items, "page": page, "page_size": page_size, "total": total}
        except IntakeError as exc:
            return exc.envelope()


TOOL_CLASS = LakeshoreOrganAlliance
