"""DonorHospital environment.

Hospital-side organ-donation referral management for the ICU donation liaison nurse at
Spectrum Butterworth Hospital (HOSP-GR-004), Grand Rapids, in the Lakeshore Organ
Alliance. The member maintains donor referral drafts, records brain-death documentation
and authorization evidence, submits the fixed referral notification wire to
OrganProcurement, and withdraws sent referrals. OPO evaluation, tissue typing,
allocation, recipient selection, transport and transplant outcomes are outside this
member.
"""

from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import AfterValidator, BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    _DETROIT_ZONE = ZoneInfo("America/Detroit")
except Exception:  # pragma: no cover - deterministic fallback below
    _DETROIT_ZONE = None


# --------------------------------------------------------------------------------------
# Shared reference values
# --------------------------------------------------------------------------------------

HOSPITAL_ID = "HOSP-GR-004"
HOSPITAL_NAME = "Spectrum Butterworth Hospital"
TIME_ZONE = "America/Detroit"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"

BLOOD_TYPES = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
AUTHORIZATION_STATES = ("PENDING", "AUTHORIZED", "DECLINED")
REFERRAL_STATUSES = ("PENDING", "WITHDRAWN")
SUBMISSION_STATES = ("DRAFT", "SENT", "DISCARDED")
DATE_FIELDS = ("referral_time", "withdrawn_at")
WITHDRAWAL_REASONS = (
    "DONOR_DID_NOT_PROGRESS",
    "AUTHORIZATION_WITHDRAWN",
    "MEDICAL_EXCLUSION",
    "OTHER",
)

WIRE_KEYS = (
    "referral_id",
    "donor_id",
    "hospital_id",
    "patient_age",
    "blood_type",
    "ventilator_since",
    "brain_death_declared_at",
    "authorization_status",
    "referral_time",
    "status",
)

BloodType = Literal["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
AuthorizationState = Literal["PENDING", "AUTHORIZED", "DECLINED"]
ReferralStatus = Literal["PENDING", "WITHDRAWN"]
SubmissionState = Literal["DRAFT", "SENT", "DISCARDED"]
WithdrawalReason = Literal[
    "DONOR_DID_NOT_PROGRESS",
    "AUTHORIZATION_WITHDRAWN",
    "MEDICAL_EXCLUSION",
    "OTHER",
]


# --------------------------------------------------------------------------------------
# Timestamp helpers (all wire timestamps are ISO 8601 UTC)
# --------------------------------------------------------------------------------------

def _parse_ts(value: str) -> datetime:
    """Parse an ISO 8601 timestamp that must carry a UTC offset."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO 8601 string")
    text = value.strip()
    if not text:
        raise ValueError("timestamp must not be empty")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must carry a UTC offset")
    return parsed.astimezone(timezone.utc)


def _fmt_ts(moment: datetime) -> str:
    """Render an aware datetime as canonical ISO 8601 UTC with a Z suffix."""
    text = moment.astimezone(timezone.utc).isoformat()
    if text.endswith("+00:00"):
        text = text[:-6] + "Z"
    return text


def _iso_utc(value: str) -> str:
    try:
        _parse_ts(value)
    except Exception as exc:  # noqa: BLE001 - surfaced as a schema error
        raise ValueError(
            f"must be an ISO 8601 UTC datetime such as 2026-07-20T13:40:00Z, received {value!r}"
        ) from exc
    return value


UtcTimestamp = Annotated[str, AfterValidator(_iso_utc)]


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _detroit_offset_hours(moment: datetime) -> int:
    year = moment.year
    dst_start = datetime.combine(
        _nth_sunday(year, 3, 2), dtime(7, 0), tzinfo=timezone.utc
    )
    dst_end = datetime.combine(
        _nth_sunday(year, 11, 1), dtime(6, 0), tzinfo=timezone.utc
    )
    return -4 if dst_start <= moment < dst_end else -5


def _local_day(value: str) -> date:
    """America/Detroit calendar day of a stored UTC timestamp."""
    moment = _parse_ts(value)
    if _DETROIT_ZONE is not None:
        return moment.astimezone(_DETROIT_ZONE).date()
    return (moment + timedelta(hours=_detroit_offset_hours(moment))).date()


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------

class Hospital(BaseModel):
    hospital_id: str = Field(
        default=HOSPITAL_ID,
        description="Shared hospital reference identifier; only HOSP-GR-004 exists in this member.",
    )
    display_name: str = Field(
        default=HOSPITAL_NAME,
        description="Fixed hospital display name echoed in referral readbacks.",
    )
    time_zone: str = Field(
        default=TIME_ZONE,
        description="IANA time zone used to evaluate local calendar-day filters; wire timestamps stay UTC.",
    )


class DonorReferral(BaseModel):
    referral_id: str = Field(
        description="Hospital business key of the referral (for example DR-2026-0142); immutable and unique across drafts, sent, discarded and withdrawn referrals."
    )
    donor_id: str = Field(
        description="Business key of the donor subject (for example DN-2026-0088); immutable, and at most one non-terminal referral may exist per donor."
    )
    hospital_id: str = Field(
        default=HOSPITAL_ID,
        description="Referring hospital reference; only HOSP-GR-004 (Spectrum Butterworth Hospital) is accepted in this member.",
    )
    patient_age: int = Field(
        ge=0,
        le=110,
        description="Donor age in whole years at referral, 0-110.",
    )
    blood_type: BloodType = Field(
        description="Hospital-recorded ABO/Rh; not a laboratory confirmation."
    )
    ventilator_since: UtcTimestamp = Field(
        description="ISO 8601 UTC datetime when mechanical ventilation started."
    )
    brain_death_declared_at: UtcTimestamp = Field(
        description="ISO 8601 UTC datetime of the documented clinical brain-death determination."
    )
    authorization_status: AuthorizationState = Field(
        description="Recorded hospital authorization state; PENDING and DECLINED never imply permission to recover."
    )
    referral_time: UtcTimestamp = Field(
        description="ISO 8601 UTC datetime of the hospital's referral decision/documentation; not the transmission time."
    )
    status: ReferralStatus = Field(
        default="PENDING",
        description="Shared referral status; locally only PENDING then WITHDRAWN. ELIGIBLE and INELIGIBLE are OPO-owned and never stored here.",
    )
    submission_state: SubmissionState = Field(
        default="DRAFT",
        description="Local, non-wire state distinguishing an unsent draft from a sent referral that is still PENDING.",
    )
    sent_at: Optional[UtcTimestamp] = Field(
        default=None,
        description="Local audit ISO 8601 UTC timestamp of the successful submission; absent from the wire.",
    )
    withdrawn_at: Optional[UtcTimestamp] = Field(
        default=None,
        description="ISO 8601 UTC event time of the withdrawal; also carried in the withdrawal wire.",
    )
    created_at: UtcTimestamp = Field(
        description="Local audit ISO 8601 UTC creation timestamp."
    )
    updated_at: UtcTimestamp = Field(
        description="Local audit ISO 8601 UTC timestamp of the last accepted write to the referral."
    )


class AuthorizationRecord(BaseModel):
    authorization_id: str = Field(
        description="Local identity of this evidence record (for example AUTH-2026-0001)."
    )
    referral_id: str = Field(description="The draft referral this evidence governs.")
    donor_id: str = Field(
        description="Donor subject of the referral, copied from the referral record."
    )
    status: AuthorizationState = Field(
        description="Authorization state established by this decision."
    )
    recorded_at: UtcTimestamp = Field(
        description="ISO 8601 UTC time the decision was recorded; the latest recorded_at governs."
    )
    decision_maker_relationship: str = Field(
        description="Relationship or source of the person making the gift, refusal or revocation (for example spouse, adult child, donor registry)."
    )
    evidence_reference: str = Field(
        description="Reference to the documentation supporting the decision."
    )
    revoked_at: Optional[UtcTimestamp] = Field(
        default=None,
        description="ISO 8601 UTC time an earlier authorization was revoked; null when no revocation applies, and never later than recorded_at.",
    )


class BrainDeathDocumentation(BaseModel):
    documentation_id: str = Field(
        description="Local identity of this documentation record (for example BDD-2026-0001)."
    )
    referral_id: str = Field(
        description="The draft referral whose declaration time this record governs."
    )
    donor_id: str = Field(
        description="Donor subject of the referral, copied from the referral record."
    )
    declared_at: UtcTimestamp = Field(
        description="ISO 8601 UTC time the brain-death determination was completed; becomes the referral's brain_death_declared_at."
    )
    declared_by: str = Field(
        description="Name or identifier of the clinician who documented the determination; never invented by the system."
    )
    documented_at: UtcTimestamp = Field(
        description="ISO 8601 UTC time the liaison entered the documentation; at or after declared_at and later than earlier documentation for the referral."
    )


class ReferralWithdrawal(BaseModel):
    withdrawal_id: str = Field(
        description="Local identity of the withdrawal event (for example WD-2026-0001)."
    )
    referral_id: str = Field(description="The sent referral being withdrawn.")
    donor_id: str = Field(
        description="Donor subject; must match the referral's donor_id."
    )
    reason: WithdrawalReason = Field(
        description="One of the four shared withdrawal reasons."
    )
    withdrawn_at: UtcTimestamp = Field(
        description="ISO 8601 UTC event time supplied by the liaison; at or after sent_at and referral_time and never in the future."
    )
    transmitted_at: UtcTimestamp = Field(
        description="Local audit ISO 8601 UTC timestamp of the successful withdrawal wire emission; absent from the wire."
    )


def _default_hospitals() -> Dict[str, Hospital]:
    return {
        HOSPITAL_ID: Hospital(
            hospital_id=HOSPITAL_ID,
            display_name=HOSPITAL_NAME,
            time_zone=TIME_ZONE,
        )
    }


def _default_referrals() -> Dict[str, DonorReferral]:
    opening = DonorReferral(
        referral_id="DR-2026-0142",
        donor_id="DN-2026-0088",
        hospital_id=HOSPITAL_ID,
        patient_age=42,
        blood_type="O-",
        ventilator_since="2026-07-19T22:10:00Z",
        brain_death_declared_at="2026-07-20T12:30:00Z",
        authorization_status="AUTHORIZED",
        referral_time="2026-07-20T13:40:00Z",
        status="PENDING",
        submission_state="DRAFT",
        sent_at=None,
        withdrawn_at=None,
        created_at="2026-07-20T13:40:00Z",
        updated_at="2026-07-20T13:40:00Z",
    )
    return {opening.referral_id: opening}


class MainModel(BaseModel):
    current_time: UtcTimestamp = Field(
        default=INITIAL_TIME,
        description="Runtime-owned ISO 8601 UTC clock. Tools stamp new records with it and never advance it.",
    )
    hospitals: Dict[str, Hospital] = Field(
        default_factory=_default_hospitals,
        description="Static hospital reference rows keyed by hospital_id.",
    )
    referrals: Dict[str, DonorReferral] = Field(
        default_factory=_default_referrals,
        description="Every hospital referral keyed by referral_id, in any lifecycle state.",
    )
    authorization_records: Dict[str, AuthorizationRecord] = Field(
        default_factory=dict,
        description="Authorization evidence records keyed by authorization_id.",
    )
    brain_death_documentation: Dict[str, BrainDeathDocumentation] = Field(
        default_factory=dict,
        description="Brain-death documentation records keyed by documentation_id.",
    )
    withdrawals: Dict[str, ReferralWithdrawal] = Field(
        default_factory=dict,
        description="Immutable withdrawal events keyed by withdrawal_id.",
    )
    authorization_seq: int = Field(
        default=0,
        ge=0,
        description="Counter of the last authorization evidence number issued.",
    )
    documentation_seq: int = Field(
        default=0,
        ge=0,
        description="Counter of the last brain-death documentation number issued.",
    )
    withdrawal_seq: int = Field(
        default=0,
        ge=0,
        description="Counter of the last withdrawal number issued.",
    )


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/hospitals",
        "/referrals",
        "/authorization_records",
        "/brain_death_documentation",
        "/withdrawals",
    ],
    "advance": [],
    "protected": [
        "/referrals/*/referral_id",
        "/referrals/*/donor_id",
        "/referrals/*/hospital_id",
        "/referrals/*/created_at",
        "/authorization_records/*/referral_id",
        "/authorization_records/*/donor_id",
        "/brain_death_documentation/*/referral_id",
        "/brain_death_documentation/*/donor_id",
        "/withdrawals/*/referral_id",
        "/withdrawals/*/donor_id",
        "/withdrawals/*/reason",
        "/withdrawals/*/withdrawn_at",
        "/withdrawals/*/transmitted_at",
    ],
    "collections": {
        "/referrals": {"key": "referral_id"},
        "/authorization_records": {
            "key": "authorization_id",
            "counter": "/authorization_seq",
            "counter_pattern": "AUTH-[0-9]{4}-([0-9]{4})",
            "counter_offset": 1,
        },
        "/brain_death_documentation": {
            "key": "documentation_id",
            "counter": "/documentation_seq",
            "counter_pattern": "BDD-[0-9]{4}-([0-9]{4})",
            "counter_offset": 1,
        },
        "/withdrawals": {
            "key": "withdrawal_id",
            "counter": "/withdrawal_seq",
            "counter_pattern": "WD-[0-9]{4}-([0-9]{4})",
            "counter_offset": 1,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state transition (no mutation)."""
    old_refs = before.get("referrals") or {}
    refs = after.get("referrals") or {}
    hospitals = after.get("hospitals") or {}
    auths = after.get("authorization_records") or {}
    docs = after.get("brain_death_documentation") or {}
    withdrawals = after.get("withdrawals") or {}
    old_withdrawals = before.get("withdrawals") or {}

    known_hospitals = sorted(hospitals.keys())

    for referral_id, referral in refs.items():
        hospital_id = referral.get("hospital_id")
        if hospital_id not in hospitals:
            raise ValueError(
                f"referral {referral_id} field hospital_id: {hospital_id!r} is not a seeded hospital; "
                f"add the hospital reference first (known: {known_hospitals})"
            )

    for authorization_id, record in auths.items():
        referral_id = record.get("referral_id")
        referral = refs.get(referral_id)
        if referral is None:
            raise ValueError(
                f"authorization record {authorization_id} field referral_id: {referral_id!r} has no referral; "
                f"create referral {referral_id} first"
            )
        if record.get("donor_id") != referral.get("donor_id"):
            raise ValueError(
                f"authorization record {authorization_id} field donor_id: {record.get('donor_id')!r} must equal "
                f"the donor_id {referral.get('donor_id')!r} of referral {referral_id}"
            )

    for documentation_id, record in docs.items():
        referral_id = record.get("referral_id")
        referral = refs.get(referral_id)
        if referral is None:
            raise ValueError(
                f"brain-death documentation {documentation_id} field referral_id: {referral_id!r} has no referral; "
                f"create referral {referral_id} first"
            )
        if record.get("donor_id") != referral.get("donor_id"):
            raise ValueError(
                f"brain-death documentation {documentation_id} field donor_id: {record.get('donor_id')!r} must equal "
                f"the donor_id {referral.get('donor_id')!r} of referral {referral_id}"
            )

    for withdrawal_id, record in withdrawals.items():
        referral_id = record.get("referral_id")
        referral = refs.get(referral_id)
        if referral is None:
            raise ValueError(
                f"withdrawal {withdrawal_id} field referral_id: {referral_id!r} has no referral; "
                f"create referral {referral_id} first"
            )
        if record.get("donor_id") != referral.get("donor_id"):
            raise ValueError(
                f"withdrawal {withdrawal_id} field donor_id: {record.get('donor_id')!r} must equal the donor_id "
                f"{referral.get('donor_id')!r} of referral {referral_id}"
            )
        if referral.get("status") != "WITHDRAWN":
            raise ValueError(
                f"withdrawal {withdrawal_id} field referral_id: referral {referral_id} has status "
                f"{referral.get('status')!r}; a withdrawal requires status 'WITHDRAWN'"
            )
        if referral.get("withdrawn_at") != record.get("withdrawn_at"):
            raise ValueError(
                f"withdrawal {withdrawal_id} field withdrawn_at: {record.get('withdrawn_at')!r} must equal "
                f"referral {referral_id} withdrawn_at {referral.get('withdrawn_at')!r}"
            )

    for referral_id, referral in refs.items():
        if referral.get("status") == "WITHDRAWN":
            matches = [
                wid for wid, w in withdrawals.items() if w.get("referral_id") == referral_id
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"referral {referral_id} field status: 'WITHDRAWN' requires exactly one withdrawal record "
                    f"carrying its reason and time (found {len(matches)}); the referral and its withdrawal travel together"
                )

    active: Dict[str, str] = {}
    for referral_id, referral in refs.items():
        if referral.get("submission_state") not in ("DRAFT", "SENT"):
            continue
        if referral.get("status") != "PENDING":
            continue
        donor_id = referral.get("donor_id")
        if donor_id in active:
            raise ValueError(
                f"referral {referral_id} field donor_id: donor {donor_id} already has active referral "
                f"{active[donor_id]}; only one non-terminal referral per donor is allowed, so withdraw or "
                f"discard {active[donor_id]} first"
            )
        active[donor_id] = referral_id

    for referral_id, referral in refs.items():
        state = referral.get("submission_state")
        sent_at = referral.get("sent_at")
        if state == "DRAFT" and sent_at is not None:
            raise ValueError(
                f"referral {referral_id} field sent_at: a DRAFT referral must have sent_at null, "
                f"not {sent_at!r}; submit it to record transmission"
            )
        if state == "SENT" and sent_at is None:
            raise ValueError(
                f"referral {referral_id} field sent_at: a SENT referral needs the transmission timestamp, "
                f"which is not null; use submission_state 'DRAFT' for an unsent draft"
            )
        if state == "DISCARDED" and sent_at is not None:
            raise ValueError(
                f"referral {referral_id} field sent_at: a DISCARDED draft was never transmitted, "
                f"so sent_at must be null, not {sent_at!r}"
            )

    frozen_keys = (
        "referral_id",
        "donor_id",
        "hospital_id",
        "patient_age",
        "blood_type",
        "ventilator_since",
        "brain_death_declared_at",
        "authorization_status",
        "referral_time",
        "sent_at",
        "created_at",
    )
    for referral_id, old in old_refs.items():
        new = refs.get(referral_id)
        if new is None:
            raise ValueError(
                f"referral {referral_id} was removed; referral ids stay reserved and readable, so a "
                f"replacement notification uses a new referral_id"
            )
        if old.get("submission_state") == "SENT":
            for key in frozen_keys:
                if old.get(key) != new.get(key):
                    raise ValueError(
                        f"referral {referral_id} field {key}: committed sent value {old.get(key)!r} cannot "
                        f"become {new.get(key)!r}; withdraw the referral and create a new referral_id"
                    )
            if new.get("submission_state") != "SENT":
                raise ValueError(
                    f"referral {referral_id} field submission_state: a sent referral stays SENT "
                    f"(currently {new.get('submission_state')!r}); it is never re-sent or discarded"
                )
        if old.get("submission_state") == "DISCARDED" and new.get("submission_state") != "DISCARDED":
            raise ValueError(
                f"referral {referral_id} field submission_state: discarded is terminal, so "
                f"{old.get('submission_state')!r} cannot become {new.get('submission_state')!r}"
            )
        if old.get("status") == "WITHDRAWN" and new.get("status") != "WITHDRAWN":
            raise ValueError(
                f"referral {referral_id} field status: withdrawal is terminal, so 'WITHDRAWN' cannot "
                f"become {new.get('status')!r}"
            )

    for withdrawal_id, old in old_withdrawals.items():
        new = withdrawals.get(withdrawal_id)
        if new is None:
            raise ValueError(
                f"withdrawal {withdrawal_id} was removed; withdrawal events are immutable and retained"
            )
        for key in ("referral_id", "donor_id", "reason", "withdrawn_at", "transmitted_at"):
            if old.get(key) != new.get(key):
                raise ValueError(
                    f"withdrawal {withdrawal_id} field {key}: {old.get(key)!r} is immutable and cannot "
                    f"become {new.get(key)!r}"
                )


# --------------------------------------------------------------------------------------
# Refusals
# --------------------------------------------------------------------------------------

class _Refusal(Exception):
    """A controlled, non-writing refusal returned to the caller."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _fail(code: str, message: str, field: Optional[str] = None) -> None:
    raise _Refusal(code, message, field)


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class DonorHospital:
    """ICU donation liaison referral workspace for Spectrum Butterworth Hospital."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers -----------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _now_iso(self) -> str:
        return _fmt_ts(self._now())

    def _hospital_name(self, hospital_id: str) -> str:
        hospital = self.config.hospitals.get(hospital_id)
        return hospital.display_name if hospital is not None else hospital_id

    def _require_text(self, value: object, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            _fail("INVALID_VALUE", f"{field} must be a non-empty string; received {value!r}.", field)
        return value  # type: ignore[return-value]

    def _require_age(self, value: object) -> int:
        if not isinstance(value, int) or isinstance(value, bool):
            _fail(
                "INVALID_VALUE",
                f"patient_age must be a whole number of years between 0 and 110; received {value!r}.",
                "patient_age",
            )
        if value < 0 or value > 110:
            _fail(
                "INVALID_VALUE",
                f"patient_age must be between 0 and 110 whole years; received {value!r}.",
                "patient_age",
            )
        return value

    def _require_blood_type(self, value: object) -> str:
        if value not in BLOOD_TYPES:
            _fail(
                "INVALID_VALUE",
                f"blood_type must be one of {', '.join(BLOOD_TYPES)}; received {value!r}.",
                "blood_type",
            )
        return value  # type: ignore[return-value]

    def _require_authorization_state(self, value: object) -> str:
        if value not in AUTHORIZATION_STATES:
            _fail(
                "INVALID_VALUE",
                f"authorization_status must be one of {', '.join(AUTHORIZATION_STATES)}; received {value!r}.",
                "authorization_status",
            )
        return value  # type: ignore[return-value]

    def _require_ts(self, value: object, field: str) -> datetime:
        try:
            return _parse_ts(value)  # type: ignore[arg-type]
        except Exception:
            _fail(
                "INVALID_VALUE",
                f"{field} must be an ISO 8601 UTC datetime such as 2026-07-20T13:40:00Z; received {value!r}.",
                field,
            )
        raise AssertionError("unreachable")

    def _referral(self, referral_id: object) -> DonorReferral:
        if isinstance(referral_id, str):
            referral = self.config.referrals.get(referral_id)
            if referral is not None:
                return referral
        _fail(
            "REFERRAL_NOT_FOUND",
            f"No referral {referral_id!r} exists in this hospital's records; use list_donor_referrals to find one.",
            "referral_id",
        )
        raise AssertionError("unreachable")

    def _check_window(
        self,
        ventilator_since: str,
        brain_death_declared_at: str,
        referral_time: str,
    ) -> None:
        ventilated = _parse_ts(ventilator_since)
        declared = _parse_ts(brain_death_declared_at)
        referred = _parse_ts(referral_time)
        now = self._now()
        if declared < ventilated:
            _fail(
                "TIMESTAMP_ORDER",
                f"brain_death_declared_at {_fmt_ts(declared)} must be at or after ventilator_since "
                f"{_fmt_ts(ventilated)}.",
                "brain_death_declared_at",
            )
        if referred < declared:
            _fail(
                "TIMESTAMP_ORDER",
                f"referral_time {_fmt_ts(referred)} must be at or after brain_death_declared_at "
                f"{_fmt_ts(declared)}.",
                "referral_time",
            )
        if referred > now:
            _fail(
                "TIMESTAMP_ORDER",
                f"referral_time {_fmt_ts(referred)} must not be later than the current time "
                f"{_fmt_ts(now)}.",
                "referral_time",
            )

    def _active_referral_for(self, donor_id: str, exclude: Optional[str] = None) -> Optional[DonorReferral]:
        for referral in self.config.referrals.values():
            if referral.donor_id != donor_id:
                continue
            if exclude is not None and referral.referral_id == exclude:
                continue
            if referral.status == "PENDING" and referral.submission_state in ("DRAFT", "SENT"):
                return referral
        return None

    def _withdrawal_for(self, referral_id: str) -> Optional[ReferralWithdrawal]:
        matches = [
            withdrawal
            for withdrawal in self.config.withdrawals.values()
            if withdrawal.referral_id == referral_id
        ]
        if not matches:
            return None
        matches.sort(key=lambda w: (_parse_ts(w.withdrawn_at), w.withdrawal_id))
        return matches[-1]

    def _authorization_records(self, referral_id: str) -> List[dict]:
        pairs = [
            (record.authorization_id, record)
            for record in self.config.authorization_records.values()
            if record.referral_id == referral_id
        ]
        pairs.sort(key=lambda pair: (_parse_ts(pair[1].recorded_at), pair[0]), reverse=True)
        current_id = pairs[0][0] if pairs else None
        return [
            {
                "authorization_id": record.authorization_id,
                "status": record.status,
                "recorded_at": record.recorded_at,
                "decision_maker_relationship": record.decision_maker_relationship,
                "evidence_reference": record.evidence_reference,
                "revoked_at": record.revoked_at,
                "is_current": record.authorization_id == current_id,
            }
            for _, record in pairs
        ]

    def _brain_death_records(self, referral_id: str) -> List[dict]:
        pairs = [
            (record.documentation_id, record)
            for record in self.config.brain_death_documentation.values()
            if record.referral_id == referral_id
        ]
        pairs.sort(key=lambda pair: (_parse_ts(pair[1].documented_at), pair[0]), reverse=True)
        current_id = pairs[0][0] if pairs else None
        return [
            {
                "documentation_id": record.documentation_id,
                "declared_at": record.declared_at,
                "declared_by": record.declared_by,
                "documented_at": record.documented_at,
                "is_current": record.documentation_id == current_id,
            }
            for _, record in pairs
        ]

    def _wire(self, referral: DonorReferral) -> dict:
        values = {
            "referral_id": referral.referral_id,
            "donor_id": referral.donor_id,
            "hospital_id": referral.hospital_id,
            "patient_age": referral.patient_age,
            "blood_type": referral.blood_type,
            "ventilator_since": referral.ventilator_since,
            "brain_death_declared_at": referral.brain_death_declared_at,
            "authorization_status": referral.authorization_status,
            "referral_time": referral.referral_time,
            "status": referral.status,
        }
        return {key: values[key] for key in WIRE_KEYS}

    def _readback(self, referral: DonorReferral, include_records: bool = True) -> dict:
        withdrawal = self._withdrawal_for(referral.referral_id)
        data: Dict[str, object] = {
            "referral_id": referral.referral_id,
            "donor_id": referral.donor_id,
            "hospital_id": referral.hospital_id,
            "hospital_name": self._hospital_name(referral.hospital_id),
            "patient_age": referral.patient_age,
            "blood_type": referral.blood_type,
            "ventilator_since": referral.ventilator_since,
            "brain_death_declared_at": referral.brain_death_declared_at,
            "authorization_status": referral.authorization_status,
            "referral_time": referral.referral_time,
            "status": referral.status,
            "submission_state": referral.submission_state,
            "sent_at": referral.sent_at,
            "withdrawn_at": referral.withdrawn_at,
            "withdrawal_reason": withdrawal.reason if withdrawal is not None else None,
            "created_at": referral.created_at,
            "updated_at": referral.updated_at,
        }
        if include_records:
            data["authorization_records"] = self._authorization_records(referral.referral_id)
            data["brain_death_documentation"] = self._brain_death_records(referral.referral_id)
        return dict(data)

    def _alloc_id(self, kind: str) -> str:
        year = self._now().year
        if kind == "authorization":
            prefix, attribute, store = "AUTH", "authorization_seq", self.config.authorization_records
        elif kind == "documentation":
            prefix, attribute, store = "BDD", "documentation_seq", self.config.brain_death_documentation
        else:
            prefix, attribute, store = "WD", "withdrawal_seq", self.config.withdrawals
        number = getattr(self.config, attribute) + 1
        while f"{prefix}-{year}-{number:04d}" in store:
            number += 1
        setattr(self.config, attribute, number)
        return f"{prefix}-{year}-{number:04d}"

    # -- tools -------------------------------------------------------------------

    @tool
    def create_donor_referral_draft(
        self,
        referral_id: str,
        donor_id: str,
        hospital_id: str,
        patient_age: int,
        blood_type: BloodType,
        ventilator_since: str,
        brain_death_declared_at: str,
        authorization_status: AuthorizationState,
        referral_time: str,
    ) -> dict:
        """Create the hospital's unsent referral draft for a potential organ donor.

        Nothing is transmitted: the draft must still be submitted with submit_donor_referral, and
        it can be corrected with update_donor_referral_draft, record_brain_death_documentation,
        record_authorization_decision or discarded while it stays DRAFT.

        Args:
            referral_id: Business key to assign (for example DR-2026-0144). It must be unused by any
                referral in any state, because discarded and withdrawn ids stay reserved.
            donor_id: Donor business key (for example DN-2026-0090). Only one non-terminal referral
                (DRAFT, or SENT and still PENDING) may exist per donor.
            hospital_id: Referring hospital; only HOSP-GR-004 (Spectrum Butterworth Hospital) is accepted.
            patient_age: Donor age in whole years, 0-110.
            blood_type: Hospital-recorded ABO/Rh: A+, A-, B+, B-, AB+, AB-, O+, O-.
            ventilator_since: ISO 8601 UTC datetime mechanical ventilation started.
            brain_death_declared_at: ISO 8601 UTC datetime of the documented brain-death determination;
                it must be at or after ventilator_since and at or before referral_time.
            authorization_status: Recorded hospital authorization state: PENDING, AUTHORIZED or DECLINED.
            referral_time: ISO 8601 UTC datetime of the hospital's referral decision; not the send time
                and never later than the current time.

        Returns:
            The full referral readback (wire values, submission_state DRAFT, hospital_name, null
            sent_at/withdrawn_at, audit timestamps, empty evidence arrays), or an error envelope.
        """
        try:
            self._require_text(referral_id, "referral_id")
            self._require_text(donor_id, "donor_id")
            self._require_text(hospital_id, "hospital_id")
            age = self._require_age(patient_age)
            blood = self._require_blood_type(blood_type)
            authorization = self._require_authorization_state(authorization_status)
            ventilated = self._require_ts(ventilator_since, "ventilator_since")
            declared = self._require_ts(brain_death_declared_at, "brain_death_declared_at")
            referred = self._require_ts(referral_time, "referral_time")

            if referral_id in self.config.referrals:
                _fail(
                    "DUPLICATE_REFERRAL_ID",
                    f"Referral {referral_id} already exists with submission_state "
                    f"{self.config.referrals[referral_id].submission_state}; referral ids are never reused, "
                    f"so choose a new referral_id.",
                    "referral_id",
                )
            if hospital_id not in self.config.hospitals:
                _fail(
                    "INVALID_HOSPITAL",
                    f"hospital_id {hospital_id!r} is not a referring hospital of this member; only "
                    f"{HOSPITAL_ID} ({HOSPITAL_NAME}) is accepted.",
                    "hospital_id",
                )
            active = self._active_referral_for(donor_id)
            if active is not None:
                _fail(
                    "DUPLICATE_ACTIVE_REFERRAL",
                    f"Donor {donor_id} already has an active referral {active.referral_id} "
                    f"(submission_state {active.submission_state}); withdraw or discard it before creating a "
                    f"new referral.",
                    "donor_id",
                )

            now_iso = self._now_iso()
            referral = DonorReferral(
                referral_id=referral_id,
                donor_id=donor_id,
                hospital_id=hospital_id,
                patient_age=age,
                blood_type=blood,
                ventilator_since=_fmt_ts(ventilated),
                brain_death_declared_at=_fmt_ts(declared),
                authorization_status=authorization,
                referral_time=_fmt_ts(referred),
                status="PENDING",
                submission_state="DRAFT",
                sent_at=None,
                withdrawn_at=None,
                created_at=now_iso,
                updated_at=now_iso,
            )
            self._check_window(
                referral.ventilator_since,
                referral.brain_death_declared_at,
                referral.referral_time,
            )

            self.config.referrals[referral.referral_id] = referral
            return self._readback(referral)
        except _Refusal as refusal:
            return refusal.envelope()
        except (ValidationError, ValueError) as exc:
            return _Refusal("INVALID_VALUE", str(exc)[:300]).envelope()

    @tool
    def update_donor_referral_draft(
        self,
        referral_id: str,
        patient_age: Optional[int] = None,
        blood_type: Optional[BloodType] = None,
        ventilator_since: Optional[str] = None,
        referral_time: Optional[str] = None,
    ) -> dict:
        """Correct hospital-recorded values on an unsent draft before its first transmission.

        Only a DRAFT can be edited; brain_death_declared_at, authorization_status, referral_id,
        donor_id and hospital_id are changed through their own tools or require a new draft.

        Args:
            referral_id: Draft referral to edit, from create_donor_referral_draft or list_donor_referrals.
            patient_age: Corrected donor age in whole years, 0-110; omit to keep the stored value.
            blood_type: Corrected ABO/Rh: A+, A-, B+, B-, AB+, AB-, O+, O-; omit to keep the stored value.
            ventilator_since: Corrected ISO 8601 UTC ventilation start; it must stay at or before
                brain_death_declared_at and referral_time; omit to keep the stored value.
            referral_time: Corrected ISO 8601 UTC referral documentation time; it must stay at or after
                brain_death_declared_at and not be later than the current time; omit to keep the stored value.

        Returns:
            The full referral readback with the corrected wire values and refreshed updated_at, plus
            submission_state DRAFT, hospital_name and evidence arrays; or an error envelope.
        """
        try:
            referral = self._referral(referral_id)
            if referral.submission_state != "DRAFT":
                _fail(
                    "REFERRAL_NOT_EDITABLE",
                    f"Referral {referral.referral_id} has submission_state {referral.submission_state} and "
                    f"cannot be edited; only a DRAFT referral can be corrected. A sent referral is repaired by "
                    f"withdraw_donor_referral plus a new referral_id.",
                    "referral_id",
                )
            if patient_age is None and blood_type is None and ventilator_since is None and referral_time is None:
                _fail(
                    "NO_FIELDS_TO_UPDATE",
                    "Supply at least one of patient_age, blood_type, ventilator_since or referral_time; a call "
                    "with no supplied value changes nothing.",
                    None,
                )

            data = referral.model_dump()
            if patient_age is not None:
                data["patient_age"] = self._require_age(patient_age)
            if blood_type is not None:
                data["blood_type"] = self._require_blood_type(blood_type)
            if ventilator_since is not None:
                data["ventilator_since"] = _fmt_ts(
                    self._require_ts(ventilator_since, "ventilator_since")
                )
            if referral_time is not None:
                data["referral_time"] = _fmt_ts(
                    self._require_ts(referral_time, "referral_time")
                )

            candidate = DonorReferral(**data)
            self._check_window(
                candidate.ventilator_since,
                candidate.brain_death_declared_at,
                candidate.referral_time,
            )
            candidate.updated_at = self._now_iso()

            self.config.referrals[candidate.referral_id] = candidate
            return self._readback(candidate)
        except _Refusal as refusal:
            return refusal.envelope()
        except (ValidationError, ValueError) as exc:
            return _Refusal("INVALID_VALUE", str(exc)[:300]).envelope()

    @tool
    def discard_donor_referral_draft(self, referral_id: str) -> dict:
        """Retire an unsent draft that must never reach OrganProcurement.

        The record, its wire values and its referral_id are retained and stay readable, but the
        draft can never be submitted; the donor is free for a new referral under a new referral_id.

        Args:
            referral_id: Draft referral to discard, from create_donor_referral_draft or
                list_donor_referrals.

        Returns:
            The full referral readback with submission_state DISCARDED, status PENDING, null
            sent_at/withdrawn_at and refreshed updated_at; or an error envelope.
        """
        try:
            referral = self._referral(referral_id)
            if referral.submission_state != "DRAFT":
                _fail(
                    "REFERRAL_NOT_EDITABLE",
                    f"Referral {referral.referral_id} has submission_state {referral.submission_state}; only a "
                    f"DRAFT can be discarded. A sent referral ends through withdraw_donor_referral.",
                    "referral_id",
                )
            data = referral.model_dump()
            data["submission_state"] = "DISCARDED"
            data["updated_at"] = self._now_iso()
            candidate = DonorReferral(**data)
            self.config.referrals[candidate.referral_id] = candidate
            return self._readback(candidate)
        except _Refusal as refusal:
            return refusal.envelope()
        except (ValidationError, ValueError) as exc:
            return _Refusal("INVALID_VALUE", str(exc)[:300]).envelope()

    @tool
    def record_authorization_decision(
        self,
        referral_id: str,
        status: AuthorizationState,
        recorded_at: str,
        decision_maker_relationship: str,
        evidence_reference: str,
        revoked_at: Optional[str] = None,
    ) -> dict:
        """Record the legally authorized decision-maker and evidence for a draft's authorization state.

        The new record becomes the governing one and updates the draft's authorization_status;
        nothing is transmitted until submit_donor_referral. A sent referral cannot be changed here.

        Args:
            referral_id: Draft referral whose authorization evidence is being recorded.
            status: Authorization state established by this decision: PENDING, AUTHORIZED or DECLINED.
            recorded_at: ISO 8601 UTC time of the decision; strictly later than every existing
                authorization record for this referral and not later than the current time.
            decision_maker_relationship: Relationship or source of the decision-maker, for example
                spouse, adult child or donor registry.
            evidence_reference: Reference to the documentation supporting the decision.
            revoked_at: ISO 8601 UTC time an earlier authorization was revoked; omit when no revocation
                applies, otherwise it must not be later than recorded_at.

        Returns:
            The new evidence record (authorization_id, referral_id, donor_id, status, recorded_at,
            decision_maker_relationship, evidence_reference, revoked_at, is_current true) plus the
            referral's resulting authorization_status; or an error envelope.
        """
        try:
            referral = self._referral(referral_id)
            if referral.submission_state != "DRAFT":
                _fail(
                    "REFERRAL_NOT_EDITABLE",
                    f"Referral {referral.referral_id} has submission_state {referral.submission_state}; "
                    f"authorization evidence can only be recorded on a DRAFT. For a sent referral use "
                    f"withdraw_donor_referral with reason AUTHORIZATION_WITHDRAWN.",
                    "referral_id",
                )
            authorization = self._require_authorization_state(status)
            relationship = self._require_text(
                decision_maker_relationship, "decision_maker_relationship"
            )
            evidence = self._require_text(evidence_reference, "evidence_reference")
            recorded = self._require_ts(recorded_at, "recorded_at")
            revoked: Optional[datetime] = None
            if revoked_at is not None:
                revoked = self._require_ts(revoked_at, "revoked_at")
                if revoked > recorded:
                    _fail(
                        "INVALID_VALUE",
                        f"revoked_at {_fmt_ts(revoked)} must not be later than recorded_at "
                        f"{_fmt_ts(recorded)}.",
                        "revoked_at",
                    )
            now = self._now()
            if recorded > now:
                _fail(
                    "FUTURE_TIMESTAMP",
                    f"recorded_at {_fmt_ts(recorded)} must not be later than the current time "
                    f"{_fmt_ts(now)}.",
                    "recorded_at",
                )
            for existing in self.config.authorization_records.values():
                if existing.referral_id != referral.referral_id:
                    continue
                if _parse_ts(existing.recorded_at) >= recorded:
                    _fail(
                        "STALE_EVIDENCE",
                        f"recorded_at {_fmt_ts(recorded)} must be later than the existing record "
                        f"{existing.authorization_id} recorded_at {existing.recorded_at}; an older decision "
                        f"cannot supersede later evidence.",
                        "recorded_at",
                    )

            authorization_id = self._alloc_id("authorization")
            record = AuthorizationRecord(
                authorization_id=authorization_id,
                referral_id=referral.referral_id,
                donor_id=referral.donor_id,
                status=authorization,
                recorded_at=_fmt_ts(recorded),
                decision_maker_relationship=relationship,
                evidence_reference=evidence,
                revoked_at=_fmt_ts(revoked) if revoked is not None else None,
            )
            data = referral.model_dump()
            data["authorization_status"] = authorization
            data["updated_at"] = self._now_iso()
            candidate = DonorReferral(**data)

            self.config.authorization_records[authorization_id] = record
            self.config.referrals[candidate.referral_id] = candidate
            return {
                "authorization_id": record.authorization_id,
                "referral_id": record.referral_id,
                "donor_id": record.donor_id,
                "status": record.status,
                "recorded_at": record.recorded_at,
                "decision_maker_relationship": record.decision_maker_relationship,
                "evidence_reference": record.evidence_reference,
                "revoked_at": record.revoked_at,
                "is_current": True,
                "authorization_status": candidate.authorization_status,
            }
        except _Refusal as refusal:
            return refusal.envelope()
        except (ValidationError, ValueError) as exc:
            return _Refusal("INVALID_VALUE", str(exc)[:300]).envelope()

    @tool
    def record_brain_death_documentation(
        self,
        referral_id: str,
        declared_at: str,
        declared_by: str,
        documented_at: str,
    ) -> dict:
        """Record or correct the documented brain-death determination time on a draft referral.

        The declaration time must fit between the ventilation start and the referral time. A sent
        referral cannot be changed here: withdraw it and create a new referral_id.

        Args:
            referral_id: Draft referral whose declaration time is being documented or corrected.
            declared_at: ISO 8601 UTC time the brain-death determination was completed; at or after
                ventilator_since and at or before referral_time.
            declared_by: Name or identifier of the clinician who documented the determination; never
                inferred by the system.
            documented_at: ISO 8601 UTC time the liaison entered the documentation; at or after
                declared_at, later than earlier documentation for the referral, and not later than the
                current time.

        Returns:
            The new documentation record (documentation_id, referral_id, donor_id, declared_at,
            declared_by, documented_at, is_current true) plus the referral's resulting
            brain_death_declared_at; or an error envelope.
        """
        try:
            referral = self._referral(referral_id)
            if referral.submission_state != "DRAFT":
                _fail(
                    "REFERRAL_NOT_EDITABLE",
                    f"Referral {referral.referral_id} has submission_state {referral.submission_state}; "
                    f"brain-death documentation can only be recorded on a DRAFT. A sent referral with a wrong "
                    f"declaration time is withdrawn and replaced by a new referral_id.",
                    "referral_id",
                )
            clinician = self._require_text(declared_by, "declared_by")
            declared = self._require_ts(declared_at, "declared_at")
            documented = self._require_ts(documented_at, "documented_at")
            ventilated = _parse_ts(referral.ventilator_since)
            referred = _parse_ts(referral.referral_time)
            now = self._now()
            if declared < ventilated:
                _fail(
                    "TIMESTAMP_ORDER",
                    f"declared_at {_fmt_ts(declared)} must be at or after ventilator_since "
                    f"{referral.ventilator_since}.",
                    "declared_at",
                )
            if declared > referred:
                _fail(
                    "TIMESTAMP_ORDER",
                    f"declared_at {_fmt_ts(declared)} must be at or before referral_time "
                    f"{referral.referral_time}.",
                    "declared_at",
                )
            if documented < declared:
                _fail(
                    "TIMESTAMP_ORDER",
                    f"documented_at {_fmt_ts(documented)} must be at or after declared_at "
                    f"{_fmt_ts(declared)}.",
                    "documented_at",
                )
            if documented > now:
                _fail(
                    "FUTURE_TIMESTAMP",
                    f"documented_at {_fmt_ts(documented)} must not be later than the current time "
                    f"{_fmt_ts(now)}.",
                    "documented_at",
                )
            for existing in self.config.brain_death_documentation.values():
                if existing.referral_id != referral.referral_id:
                    continue
                if _parse_ts(existing.documented_at) >= documented:
                    _fail(
                        "STALE_EVIDENCE",
                        f"documented_at {_fmt_ts(documented)} must be later than the existing record "
                        f"{existing.documentation_id} documented_at {existing.documented_at}.",
                        "documented_at",
                    )

            documentation_id = self._alloc_id("documentation")
            record = BrainDeathDocumentation(
                documentation_id=documentation_id,
                referral_id=referral.referral_id,
                donor_id=referral.donor_id,
                declared_at=_fmt_ts(declared),
                declared_by=clinician,
                documented_at=_fmt_ts(documented),
            )
            data = referral.model_dump()
            data["brain_death_declared_at"] = record.declared_at
            data["updated_at"] = self._now_iso()
            candidate = DonorReferral(**data)

            self.config.brain_death_documentation[documentation_id] = record
            self.config.referrals[candidate.referral_id] = candidate
            return {
                "documentation_id": record.documentation_id,
                "referral_id": record.referral_id,
                "donor_id": record.donor_id,
                "declared_at": record.declared_at,
                "declared_by": record.declared_by,
                "documented_at": record.documented_at,
                "is_current": True,
                "brain_death_declared_at": candidate.brain_death_declared_at,
            }
        except _Refusal as refusal:
            return refusal.envelope()
        except (ValidationError, ValueError) as exc:
            return _Refusal("INVALID_VALUE", str(exc)[:300]).envelope()

    @tool
    def submit_donor_referral(self, referral_id: str) -> dict:
        """Transmit a completed draft to OrganProcurement as the fixed referral notification.

        Success means the hospital produced the referral wire; it does not mean the OPO evaluated,
        accepted or recorded the donor, and the local status never becomes ELIGIBLE or INELIGIBLE.
        The ten wire values freeze: a wrong sent value requires withdrawal and a new referral_id.

        Args:
            referral_id: Draft referral to transmit, from create_donor_referral_draft,
                update_donor_referral_draft or list_donor_referrals.

        Returns:
            The emitted wire record with exactly referral_id, donor_id, hospital_id, patient_age,
            blood_type, ventilator_since, brain_death_declared_at, authorization_status, referral_time
            and status; or an error envelope.
        """
        try:
            referral = self._referral(referral_id)
            if referral.status == "WITHDRAWN":
                _fail(
                    "REFERRAL_ALREADY_WITHDRAWN",
                    f"Referral {referral.referral_id} was withdrawn at {referral.withdrawn_at} and never "
                    f"returns to PENDING; a new notification needs a new referral_id.",
                    "referral_id",
                )
            if referral.submission_state == "SENT":
                _fail(
                    "REFERRAL_ALREADY_SENT",
                    f"Referral {referral.referral_id} was already transmitted at {referral.sent_at}; a second "
                    f"submit would duplicate the wire, so correct the case by withdrawal and a new referral_id.",
                    "referral_id",
                )
            if referral.submission_state == "DISCARDED":
                _fail(
                    "REFERRAL_DISCARDED",
                    f"Referral {referral.referral_id} was discarded while a draft and can never be "
                    f"transmitted; create a new referral_id for this donor.",
                    "referral_id",
                )
            if referral.hospital_id not in self.config.hospitals:
                _fail(
                    "INVALID_HOSPITAL",
                    f"hospital_id {referral.hospital_id!r} is not a referring hospital of this member; only "
                    f"{HOSPITAL_ID} ({HOSPITAL_NAME}) is accepted.",
                    "hospital_id",
                )
            if referral.blood_type not in BLOOD_TYPES:
                _fail(
                    "INVALID_VALUE",
                    f"blood_type must be one of {', '.join(BLOOD_TYPES)}; stored value "
                    f"{referral.blood_type!r} is invalid.",
                    "blood_type",
                )
            if referral.authorization_status not in AUTHORIZATION_STATES:
                _fail(
                    "INVALID_VALUE",
                    f"authorization_status must be one of {', '.join(AUTHORIZATION_STATES)}; stored value "
                    f"{referral.authorization_status!r} is invalid.",
                    "authorization_status",
                )
            self._check_window(
                referral.ventilator_since,
                referral.brain_death_declared_at,
                referral.referral_time,
            )
            other = self._active_referral_for(referral.donor_id, exclude=referral.referral_id)
            if other is not None:
                _fail(
                    "DUPLICATE_ACTIVE_REFERRAL",
                    f"Donor {referral.donor_id} already has an active referral {other.referral_id} "
                    f"(submission_state {other.submission_state}); withdraw or discard it before transmitting "
                    f"{referral.referral_id}.",
                    "donor_id",
                )

            now_iso = self._now_iso()
            data = referral.model_dump()
            data["submission_state"] = "SENT"
            data["sent_at"] = now_iso
            data["updated_at"] = now_iso
            candidate = DonorReferral(**data)

            self.config.referrals[candidate.referral_id] = candidate
            return self._wire(candidate)
        except _Refusal as refusal:
            return refusal.envelope()
        except (ValidationError, ValueError) as exc:
            return _Refusal("INVALID_VALUE", str(exc)[:300]).envelope()

    @tool
    def withdraw_donor_referral(
        self,
        referral_id: str,
        donor_id: str,
        reason: WithdrawalReason,
        withdrawn_at: str,
    ) -> dict:
        """Send the fixed withdrawal notification for a referral that was already transmitted.

        Withdrawal is terminal: there is no un-withdraw, and a wrong reason or time cannot be edited.
        If the case must still proceed, create a new referral with a new referral_id.

        Args:
            referral_id: Sent referral to withdraw, from submit_donor_referral or list_donor_referrals.
            donor_id: Donor business key; it must match the referral's stored donor_id.
            reason: DONOR_DID_NOT_PROGRESS, AUTHORIZATION_WITHDRAWN, MEDICAL_EXCLUSION or OTHER.
            withdrawn_at: ISO 8601 UTC event time of the withdrawal; at or after the local sent_at and
                the referral_time, and not later than the current time.

        Returns:
            The emitted withdrawal wire with exactly referral_id, donor_id, reason and withdrawn_at;
            or an error envelope.
        """
        try:
            referral = self._referral(referral_id)
            if referral.status == "WITHDRAWN":
                _fail(
                    "REFERRAL_ALREADY_WITHDRAWN",
                    f"Referral {referral.referral_id} was already withdrawn at {referral.withdrawn_at}; there "
                    f"is one withdrawal per referral and no second event.",
                    "referral_id",
                )
            if referral.submission_state != "SENT":
                _fail(
                    "REFERRAL_NOT_SENT",
                    f"Referral {referral.referral_id} has submission_state {referral.submission_state} and was "
                    f"never transmitted; only a sent referral can be withdrawn. Use "
                    f"discard_donor_referral_draft for an unsent draft.",
                    "referral_id",
                )
            if donor_id != referral.donor_id:
                _fail(
                    "DONOR_MISMATCH",
                    f"donor_id {donor_id!r} does not match referral {referral.referral_id}, whose donor_id is "
                    f"{referral.donor_id}.",
                    "donor_id",
                )
            if reason not in WITHDRAWAL_REASONS:
                _fail(
                    "INVALID_REASON",
                    f"reason must be one of {', '.join(WITHDRAWAL_REASONS)}; received {reason!r}.",
                    "reason",
                )
            moment = self._require_ts(withdrawn_at, "withdrawn_at")
            now = self._now()
            sent = _parse_ts(referral.sent_at) if referral.sent_at is not None else None
            referred = _parse_ts(referral.referral_time)
            if sent is not None and moment < sent:
                _fail(
                    "TIMESTAMP_ORDER",
                    f"withdrawn_at {_fmt_ts(moment)} must be at or after the sent_at "
                    f"{referral.sent_at}.",
                    "withdrawn_at",
                )
            if moment < referred:
                _fail(
                    "TIMESTAMP_ORDER",
                    f"withdrawn_at {_fmt_ts(moment)} must be at or after referral_time "
                    f"{referral.referral_time}.",
                    "withdrawn_at",
                )
            if moment > now:
                _fail(
                    "FUTURE_TIMESTAMP",
                    f"withdrawn_at {_fmt_ts(moment)} must not be later than the current time "
                    f"{_fmt_ts(now)}.",
                    "withdrawn_at",
                )

            transmitted_at = now_iso = self._now_iso()
            withdrawal_id = self._alloc_id("withdrawal")
            withdrawal = ReferralWithdrawal(
                withdrawal_id=withdrawal_id,
                referral_id=referral.referral_id,
                donor_id=referral.donor_id,
                reason=reason,
                withdrawn_at=_fmt_ts(moment),
                transmitted_at=transmitted_at,
            )
            data = referral.model_dump()
            data["status"] = "WITHDRAWN"
            data["withdrawn_at"] = withdrawal.withdrawn_at
            data["updated_at"] = now_iso
            candidate = DonorReferral(**data)

            self.config.withdrawals[withdrawal_id] = withdrawal
            self.config.referrals[candidate.referral_id] = candidate
            return {
                "referral_id": withdrawal.referral_id,
                "donor_id": withdrawal.donor_id,
                "reason": withdrawal.reason,
                "withdrawn_at": withdrawal.withdrawn_at,
            }
        except _Refusal as refusal:
            return refusal.envelope()
        except (ValidationError, ValueError) as exc:
            return _Refusal("INVALID_VALUE", str(exc)[:300]).envelope()

    @tool
    def get_donor_referral(self, referral_id: str) -> dict:
        """Read one referral with every stored wire value and its local submission state.

        The read never changes state, never advances the clock and never invents an OPO-owned status.

        Args:
            referral_id: Referral business key (for example DR-2026-0142), from list_donor_referrals or
                any create/submit result.

        Returns:
            The referral readback: the ten wire values, hospital_name, submission_state, sent_at,
            withdrawn_at, withdrawal_reason, audit timestamps, authorization_records and
            brain_death_documentation (both newest first); or an error envelope.
        """
        try:
            referral = self._referral(referral_id)
            return self._readback(referral)
        except _Refusal as refusal:
            return refusal.envelope()
        except (ValidationError, ValueError) as exc:
            return _Refusal("INVALID_VALUE", str(exc)[:300]).envelope()

    @tool
    def list_donor_referrals(
        self,
        submission_state: Optional[SubmissionState] = None,
        status: Optional[ReferralStatus] = None,
        donor_id: Optional[str] = None,
        date_field: Literal["referral_time", "withdrawn_at"] = "referral_time",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List the hospital's referrals, filtered by local state, status, donor and event date.

        Date bounds are America/Detroit calendar days while stored timestamps stay UTC; rows whose
        chosen date is null are excluded whenever a bound is supplied.

        Args:
            submission_state: Filter by local state DRAFT, SENT or DISCARDED; omit for all states.
            status: Filter by referral status PENDING or WITHDRAWN; omit for both.
            donor_id: Filter to one donor business key (for example DN-2026-0088); omit for all donors.
            date_field: Event date the range applies to: referral_time (default) or withdrawn_at;
                ignored when no range is supplied.
            date_from: First America/Detroit calendar day (YYYY-MM-DD) included; omit for no lower bound.
            date_to: Last America/Detroit calendar day (YYYY-MM-DD) included; omit for no upper bound.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-100, default 20.

        Returns:
            An object with items (each referral's wire values, hospital_name, submission_state,
            sent_at, withdrawn_at, withdrawal_reason and audit timestamps, ordered by referral_time
            descending then referral_id) plus page, page_size and total.
        """
        try:
            if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                _fail(
                    "INVALID_VALUE",
                    f"page must be an integer of 1 or more; received {page!r}.",
                    "page",
                )
            if (
                not isinstance(page_size, int)
                or isinstance(page_size, bool)
                or page_size < 1
                or page_size > 100
            ):
                _fail(
                    "INVALID_VALUE",
                    f"page_size must be an integer between 1 and 100; received {page_size!r}.",
                    "page_size",
                )
            if date_field not in DATE_FIELDS:
                _fail(
                    "INVALID_VALUE",
                    f"date_field must be one of {', '.join(DATE_FIELDS)}; received {date_field!r}.",
                    "date_field",
                )
            if submission_state is not None and submission_state not in SUBMISSION_STATES:
                _fail(
                    "INVALID_VALUE",
                    f"submission_state must be one of {', '.join(SUBMISSION_STATES)}; received "
                    f"{submission_state!r}.",
                    "submission_state",
                )
            if status is not None and status not in REFERRAL_STATUSES:
                _fail(
                    "INVALID_VALUE",
                    f"status must be one of {', '.join(REFERRAL_STATUSES)}; received {status!r}.",
                    "status",
                )
            lower = _parse_day(date_from, "date_from") if date_from is not None else None
            upper = _parse_day(date_to, "date_to") if date_to is not None else None
            if lower is not None and upper is not None and lower > upper:
                _fail(
                    "INVALID_VALUE",
                    f"date_from {lower.isoformat()} must not be later than date_to {upper.isoformat()}.",
                    "date_from",
                )

            rows: List[DonorReferral] = []
            for referral in self.config.referrals.values():
                if submission_state is not None and referral.submission_state != submission_state:
                    continue
                if status is not None and referral.status != status:
                    continue
                if donor_id is not None and referral.donor_id != donor_id:
                    continue
                if lower is not None or upper is not None:
                    value = (
                        referral.referral_time
                        if date_field == "referral_time"
                        else referral.withdrawn_at
                    )
                    if value is None:
                        continue
                    local = _local_day(value)
                    if lower is not None and local < lower:
                        continue
                    if upper is not None and local > upper:
                        continue
                rows.append(referral)

            rows.sort(key=lambda r: r.referral_id)
            rows.sort(key=lambda r: _parse_ts(r.referral_time), reverse=True)
            total = len(rows)
            start = (page - 1) * page_size
            window = rows[start : start + page_size]
            return {
                "items": [self._readback(r, include_records=False) for r in window],
                "page": page,
                "page_size": page_size,
                "total": total,
            }
        except _Refusal as refusal:
            return refusal.envelope()
        except (ValidationError, ValueError) as exc:
            return _Refusal("INVALID_VALUE", str(exc)[:300]).envelope()


def _parse_day(value: object, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        _fail(
            "INVALID_VALUE",
            f"{field} must be a calendar day in YYYY-MM-DD form; received {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value)  # type: ignore[arg-type]
    except ValueError:
        _fail(
            "INVALID_VALUE",
            f"{field} must be a calendar day in YYYY-MM-DD form; received {value!r}.",
            field,
        )
    raise AssertionError("unreachable")


DATABASE_SCHEMA = [
    Hospital,
    DonorReferral,
    AuthorizationRecord,
    BrainDeathDocumentation,
    ReferralWithdrawal,
    MainModel,
]

TOOL_CLASS = DonorHospital
