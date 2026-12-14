"""PlacementDesk: the HiringOffice agency placement coordinator console."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo ships with supported runtimes
    from zoneinfo import ZoneInfo

    _BOISE = ZoneInfo("America/Boise")
except Exception:  # pragma: no cover
    _BOISE = timezone(timedelta(hours=-6))

CURRENCY = "USD"
MINIMUM_HOURLY_WAGE = Decimal("7.25")
ISSUED_BY = "placement coordinator"

OFFER_STATUSES = ["issued", "accepted", "declined", "withdrawn", "voided"]
PLACEMENT_STATUSES = ["active", "released", "onboarding_started", "started", "void"]
DECISION_CODES = ["advance_to_offer", "decline"]
WITHDRAWAL_REASONS = [
    "schedule_mismatch",
    "candidate_withdrew_acceptance",
    "candidate_declined_offer",
    "pay_below_candidate_minimum",
    "pre_start_condition_not_met",
    "employer_withdrew",
    "position_filled_internally",
    "superseded_requisition_version",
]
VOID_OFFER_REASONS = [
    "wrong_application_reference",
    "duplicate_offer",
    "superseded_requisition_version",
]
VOID_PLACEMENT_REASONS = [
    "wrong_application_reference",
    "duplicate_offer",
    "employer_withdrew",
    "pre_start_condition_not_met",
]
PAY_UNITS = ["hourly", "annual"]
RESPONSE_CHANNELS = ["in_person", "phone", "email", "portal"]
CANDIDATE_STATUS_LABELS = ["offer extended", "hired", "closed - offer withdrawn"]
WITHDRAWN_BY = ["employer", "candidate", "agency"]
REQUIREMENT_CODES = [
    "food_handler_certification",
    "two_years_line_cook_experience",
    "background_check",
    "employment_eligibility_i9",
    "references",
]
PRE_START_ORDER = [
    "food_handler_certification",
    "background_check",
    "employment_eligibility_i9",
    "references",
]
PRE_START_CATALOG: Dict[str, Dict[str, str]] = {
    "food_handler_certification": {
        "label": "Current Idaho food-handler card",
        "evidence_required": "card number, issuer, expiry",
    },
    "background_check": {
        "label": "Background check",
        "evidence_required": "clearance report reference",
    },
    "employment_eligibility_i9": {
        "label": "Employment eligibility (Form I-9)",
        "evidence_required": "completed Form I-9",
    },
    "references": {
        "label": "Professional references",
        "evidence_required": "two professional references",
    },
}
EXPIRY_POLICY = "fifth business day (Mon-Fri) after the issue date, America/Boise"

PayUnitT = Literal["hourly", "annual"]
RequirementCodeT = Literal[
    "food_handler_certification",
    "two_years_line_cook_experience",
    "background_check",
    "employment_eligibility_i9",
    "references",
]
PreStartCodeT = Literal[
    "food_handler_certification",
    "background_check",
    "employment_eligibility_i9",
    "references",
]
OfferStatusT = Literal["issued", "accepted", "declined", "withdrawn", "voided"]
PlacementStatusT = Literal["active", "released", "onboarding_started", "started", "void"]
DecisionCodeT = Literal["advance_to_offer", "decline"]
ChannelT = Literal["in_person", "phone", "email", "portal"]
NoticeTypeT = Literal["application_withdrawn", "case_closed", "rescreened"]
ResponseTypeT = Literal["accepted", "declined"]
CandidateLabelT = Literal["offer extended", "hired", "closed - offer withdrawn"]
ReleaseStatusT = Literal["released", "superseded"]
OnboardingT = Literal["onboarding_started", "onboarding_cancelled"]
NoticeStateT = Literal["pending", "cancelled", "not_applicable"]


class Shift(BaseModel):
    """Shift definition in America/Boise local clock time."""

    label: str = Field(description="Shift label, e.g. Evening.")
    start_time: str = Field(description="24-hour local clock start time, e.g. 15:00.")
    end_time: str = Field(description="24-hour local clock end time, e.g. 23:00.")
    time_zone: Literal["America/Boise"] = Field(
        default="America/Boise", description="Time zone, always America/Boise."
    )


class RequisitionRequirement(BaseModel):
    """One requirement stated by a requisition version."""

    code: RequirementCodeT = Field(description="Requirement code from the closed catalogue.")
    label: str = Field(description="Human readable requirement label.")


class PreStartCondition(BaseModel):
    """A condition the employee must satisfy before the first day."""

    code: PreStartCodeT = Field(description="Pre-start condition code.")
    label: str = Field(description="Human readable condition label.")
    evidence_required: str = Field(description="Evidence StaffRecords collects.")


class RequisitionTermsSnapshot(BaseModel):
    """Immutable copy of one requisition version released by RequisitionDesk."""

    requisition_reference: str = Field(description="RequisitionDesk reference, e.g. REQ-26-0142.")
    version: int = Field(description="Requisition version number, strictly increasing per requisition.")
    employer_reference: str = Field(description="Employer account reference.")
    employer_name: str = Field(description="Employer display name, e.g. Cedar Bench Kitchen.")
    job_title: str = Field(description="Job title as published, e.g. Line Cook.")
    work_location: str = Field(description="Work location text, e.g. Boise, ID.")
    shift: Shift = Field(description="Shift definition carried by the version.")
    pay_min_hourly: float = Field(description="Lower bound of the pay range in pay_unit.")
    pay_max_hourly: float = Field(description="Upper bound of the pay range in pay_unit.")
    pay_unit: PayUnitT = Field(description="hourly or annual.")
    currency: str = Field(default=CURRENCY, description="USD only.")
    requirements: List[RequisitionRequirement] = Field(
        default_factory=list, description="Requirement entries stated by the version."
    )
    application_close_date: str = Field(description="Local date the application window closes.")
    target_start_date: str = Field(description="Local date the employer targets for the start.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Version this snapshot replaces; null for the first version."
    )
    change_reason: Optional[str] = Field(
        default=None, description="Why this version supersedes the previous one."
    )
    recorded_at: str = Field(description="UTC instant the snapshot was recorded.")


class PanelDecisionNotice(BaseModel):
    """InterviewDesk panel decision as received by application reference."""

    decision_reference: str = Field(description="InterviewDesk decision reference.")
    application_reference: str = Field(description="Application the panel decided on.")
    shortlist_reference: str = Field(description="Shortlist the panel received.")
    requisition_reference: str = Field(description="Requisition interviewed against.")
    requisition_version: int = Field(description="Requisition version the decision was made under.")
    candidate_reference: str = Field(description="OpeningBoard candidate reference.")
    candidate_full_name: str = Field(description="Candidate name supplied by InterviewDesk.")
    candidate_phone: str = Field(description="Candidate phone used to convey the offer.")
    candidate_email: str = Field(description="Candidate email used to convey the offer.")
    decision_code: DecisionCodeT = Field(description="advance_to_offer or decline.")
    reason_code: Optional[str] = Field(default=None, description="Optional panel reason code.")
    decision_note: Optional[str] = Field(default=None, description="Panel handoff note.")
    appointment_reference: str = Field(description="Interview appointment the decision follows.")
    decided_at: str = Field(description="UTC instant the panel decided.")
    panel_members: List[str] = Field(default_factory=list, description="Panel member names.")
    status: Literal["active", "superseded"] = Field(
        default="active", description="active or superseded."
    )
    supersedes_decision_reference: Optional[str] = Field(
        default=None, description="Prior advance decision this notice replaces."
    )
    supersede_reason: Optional[str] = Field(
        default=None, description="Why the prior decision was replaced."
    )
    received_at: str = Field(description="UTC instant the coordinator recorded the notice.")


class ApplicationStatusNotice(BaseModel):
    """Peer notice from ApplicationDesk or OpeningBoard keyed by application reference."""

    notice_reference: str = Field(description="Peer notice reference.")
    application_reference: str = Field(description="Application the notice is keyed to.")
    notice_type: NoticeTypeT = Field(
        description="application_withdrawn, case_closed or rescreened."
    )
    reason_code: Optional[str] = Field(default=None, description="Peer reason code when supplied.")
    preference_version_cited: Optional[int] = Field(
        default=None, description="Candidate preference version the re-screen used."
    )
    peer_reference: str = Field(description="Peer re-screen or case reference behind the notice.")
    notified_at: str = Field(description="UTC instant the peer issued the notice.")
    recorded_at: str = Field(description="UTC instant the coordinator recorded the notice.")


class OfferVersion(BaseModel):
    """Immutable numbered term snapshot of an offer."""

    version: int = Field(description="Version number, strictly increasing per offer.")
    created_at: str = Field(description="UTC instant the version was recorded.")
    change_reason: Optional[str] = Field(default=None, description="Why this version exists.")
    supersedes_version: Optional[int] = Field(default=None, description="Version this one replaces.")
    pay_rate: float = Field(description="Pay rate in pay_unit and currency.")
    pay_unit: PayUnitT = Field(description="hourly or annual.")
    currency: str = Field(default=CURRENCY, description="USD only.")
    start_date: str = Field(description="Local calendar start date.")
    expires_on: str = Field(description="Local calendar date the offer can still be accepted.")
    pre_start_conditions: List[PreStartCondition] = Field(
        default_factory=list, description="Pre-start conditions carried to the placement."
    )
    requires_reacceptance: bool = Field(
        default=False, description="True only when an answered offer would need a new answer."
    )


class OfferResponse(BaseModel):
    """The candidate's single answer to an offer."""

    response_type: ResponseTypeT = Field(description="accepted or declined.")
    responded_on: str = Field(description="Local calendar date the candidate answered.")
    responded_at: str = Field(description="UTC instant the coordinator recorded the answer.")
    channel: ChannelT = Field(description="in_person, phone, email or portal.")
    offer_version_answered: int = Field(description="Offer version in force when answered.")


class OfferWithdrawal(BaseModel):
    """Withdrawal record attached to an offer."""

    withdrawal_reference: str = Field(description="Withdrawal notice reference.")
    withdrawn_by: Literal["employer", "candidate", "agency"] = Field(
        description="employer, candidate or agency."
    )
    reason_code: str = Field(description="Closed withdrawal reason code.")
    withdrawn_on: str = Field(description="Local date the withdrawal was decided.")
    effective_on: str = Field(description="Local date the withdrawal takes effect.")
    evidence_notice_reference: Optional[str] = Field(
        default=None, description="ApplicationStatusNotice cited as evidence."
    )
    noticed_at: str = Field(description="UTC instant the notice was recorded.")


class Offer(BaseModel):
    """The offer of record issued from a panel decision and a requisition version."""

    offer_reference: str = Field(description="PlacementDesk offer reference, e.g. OFF-2071.")
    application_reference: str = Field(description="Application the offer answers.")
    candidate_reference: str = Field(description="Candidate reference carried from the decision.")
    shortlist_reference: str = Field(description="Shortlist the panel received.")
    decision_reference: str = Field(description="PanelDecisionNotice authorising the offer.")
    requisition_reference: str = Field(description="Requisition cited by the offer.")
    requisition_version: int = Field(description="Requisition version the terms came from.")
    employer_reference: str = Field(description="Employer reference from the snapshot.")
    employer_name: str = Field(description="Employer name from the snapshot.")
    job_title: str = Field(description="Job title from the snapshot.")
    work_location: str = Field(description="Work location from the snapshot.")
    shift: Shift = Field(description="Shift from the snapshot.")
    current_version: int = Field(description="Highest OfferVersion number.")
    versions: List[OfferVersion] = Field(default_factory=list, description="All offer versions.")
    issued_at: str = Field(description="UTC instant the offer was issued.")
    issued_by: str = Field(default=ISSUED_BY, description="Who issued the offer.")
    status: OfferStatusT = Field(description="Stored lifecycle status.")
    response: Optional[OfferResponse] = Field(default=None, description="The single recorded answer.")
    withdrawal: Optional[OfferWithdrawal] = Field(default=None, description="Withdrawal record.")
    void_reason_code: Optional[str] = Field(default=None, description="Correction code from void_offer.")
    void_reason_note: Optional[str] = Field(default=None, description="Free text from void_offer.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant the offer was voided.")


class Placement(BaseModel):
    """The accepted engagement created from an accepted offer."""

    placement_reference: str = Field(description="PlacementDesk placement reference, e.g. PLC-903.")
    offer_reference: str = Field(description="Accepted offer that created the placement.")
    offer_version_accepted: int = Field(description="Offer version the candidate accepted.")
    application_reference: str = Field(description="Application reference.")
    candidate_reference: str = Field(description="Candidate reference.")
    requisition_reference: str = Field(description="Requisition reference.")
    requisition_version: int = Field(description="Requisition version the terms came from.")
    employer_reference: str = Field(description="Employer reference.")
    employer_name: str = Field(description="Employer name.")
    job_title: str = Field(description="Job title.")
    start_date: str = Field(description="Current local calendar start date.")
    pay_rate: float = Field(description="Pay rate in pay_unit and currency.")
    pay_unit: PayUnitT = Field(description="hourly or annual.")
    currency: str = Field(default=CURRENCY, description="USD.")
    shift: Shift = Field(description="Shift carried from the accepted version.")
    pre_start_conditions: List[PreStartCondition] = Field(
        default_factory=list, description="Pre-start conditions carried unchanged on every release."
    )
    status: PlacementStatusT = Field(description="Placement lifecycle status.")
    current_release_reference: Optional[str] = Field(
        default=None, description="Release StaffRecords should act on."
    )
    current_release_acknowledged: bool = Field(
        default=False, description="True once StaffRecords acknowledged the current release."
    )
    employee_reference: Optional[str] = Field(default=None, description="Employee record reference.")
    onboarding_status: Optional[OnboardingT] = Field(
        default=None, description="onboarding_started or onboarding_cancelled."
    )
    cancelled_reason: Optional[str] = Field(default=None, description="Why onboarding was cancelled.")
    started_on: Optional[str] = Field(default=None, description="Local date the employee started.")
    void_reason: Optional[str] = Field(default=None, description="Reason the placement is void.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant the placement was voided.")
    created_at: str = Field(description="UTC instant the placement was created.")


class PlacementRelease(BaseModel):
    """Versioned StaffRecords handoff for a placement."""

    release_reference: str = Field(description="Release reference, e.g. REL-501.")
    placement_reference: str = Field(description="Placement being released.")
    version: int = Field(description="Release version, increasing per placement.")
    released_at: str = Field(description="UTC instant the release was recorded.")
    supersedes_release_reference: Optional[str] = Field(
        default=None, description="Prior release this one replaces."
    )
    change_reason: Optional[str] = Field(default=None, description="Why a replacement release exists.")
    candidate_reference: str = Field(description="Carried candidate reference.")
    employer_name: str = Field(description="Carried employer name.")
    start_date: str = Field(description="Carried local calendar start date.")
    pay_rate: float = Field(description="Carried pay rate.")
    pay_unit: PayUnitT = Field(description="Carried pay unit.")
    currency: str = Field(default=CURRENCY, description="Carried currency.")
    shift: Shift = Field(description="Carried shift.")
    pre_start_conditions: List[PreStartCondition] = Field(
        default_factory=list, description="Carried pre-start conditions."
    )
    status: ReleaseStatusT = Field(description="released or superseded.")
    acknowledged_by_staff_records: bool = Field(
        default=False, description="True once StaffRecords acknowledged this release version."
    )


class WithdrawalNotice(BaseModel):
    """Notice telling StaffRecords and RequisitionDesk that an offer no longer stands."""

    withdrawal_reference: str = Field(description="Notice reference, e.g. WDN-701.")
    placement_reference: Optional[str] = Field(
        default=None, description="Affected placement; null when nothing was accepted."
    )
    offer_reference: str = Field(description="Affected offer.")
    application_reference: str = Field(description="Affected application.")
    reason_code: str = Field(description="Closed reason code.")
    withdrawn_by: Literal["employer", "candidate", "agency"] = Field(
        description="employer, candidate or agency."
    )
    withdrawn_on: str = Field(description="Local date the withdrawal was decided.")
    effective_on: str = Field(description="Local date the withdrawal takes effect.")
    noticed_at: str = Field(description="UTC instant the notice was recorded.")
    evidence_notice_reference: Optional[str] = Field(
        default=None, description="ApplicationStatusNotice that justified the withdrawal."
    )
    staff_records_status: NoticeStateT = Field(
        description="pending, cancelled or not_applicable."
    )


class CandidateStatusNotice(BaseModel):
    """Public-safe status label mirrored to OpeningBoard for one application."""

    notice_reference: str = Field(description="Notice reference, e.g. CSN-1201.")
    application_reference: str = Field(description="The only key OpeningBoard uses.")
    status_label: CandidateLabelT = Field(description="Public status label.")
    public_reason: str = Field(description="Public-safe reason text.")
    emitted_at: str = Field(description="UTC instant the label was emitted.")


class MainModel(BaseModel):
    """Complete PlacementDesk state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current UTC instant owned by the runtime.",
    )
    offer_seq: int = Field(default=2070, description="Last issued offer number.")
    placement_seq: int = Field(default=902, description="Last created placement number.")
    release_seq: int = Field(default=500, description="Last issued release number.")
    withdrawal_seq: int = Field(default=700, description="Last issued withdrawal notice number.")
    candidate_notice_seq: int = Field(default=1200, description="Last emitted candidate notice number.")
    requisition_snapshots: Dict[str, RequisitionTermsSnapshot] = Field(
        default_factory=dict, description="Requisition versions held by this desk, keyed by reference and version."
    )
    panel_decisions: Dict[str, PanelDecisionNotice] = Field(
        default_factory=dict, description="Panel decision notices keyed by decision reference."
    )
    application_status_notices: Dict[str, ApplicationStatusNotice] = Field(
        default_factory=dict, description="Peer application notices keyed by notice reference."
    )
    offers: Dict[str, Offer] = Field(default_factory=dict, description="Offers keyed by offer reference.")
    placements: Dict[str, Placement] = Field(
        default_factory=dict, description="Placements keyed by placement reference."
    )
    releases: Dict[str, PlacementRelease] = Field(
        default_factory=dict, description="Placement releases keyed by release reference."
    )
    withdrawal_notices: Dict[str, WithdrawalNotice] = Field(
        default_factory=dict, description="Withdrawal notices keyed by withdrawal reference."
    )
    candidate_status_notices: Dict[str, CandidateStatusNotice] = Field(
        default_factory=dict, description="Candidate status notices keyed by notice reference."
    )


DATABASE_SCHEMA = [
    Shift,
    RequisitionRequirement,
    PreStartCondition,
    RequisitionTermsSnapshot,
    PanelDecisionNotice,
    ApplicationStatusNotice,
    OfferVersion,
    OfferResponse,
    OfferWithdrawal,
    Offer,
    Placement,
    PlacementRelease,
    WithdrawalNotice,
    CandidateStatusNotice,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/offer_seq",
        "/placement_seq",
        "/release_seq",
        "/withdrawal_seq",
        "/candidate_notice_seq",
    ],
    "collections": {
        "/offers": {"key": "offer_reference", "counter": "/offer_seq"},
        "/placements": {"key": "placement_reference", "counter": "/placement_seq"},
        "/releases": {"key": "release_reference", "counter": "/release_seq"},
        "/withdrawal_notices": {"key": "withdrawal_reference", "counter": "/withdrawal_seq"},
        "/candidate_status_notices": {"key": "notice_reference", "counter": "/candidate_notice_seq"},
        "/panel_decisions": {"key": "decision_reference"},
        "/application_status_notices": {"key": "notice_reference"},
    },
}

ALLOCATIONS = {
    "offer": ("offer_seq", "OFF", "offers"),
    "placement": ("placement_seq", "PLC", "placements"),
    "release": ("release_seq", "REL", "releases"),
    "withdrawal": ("withdrawal_seq", "WDN", "withdrawal_notices"),
    "notice": ("candidate_notice_seq", "CSN", "candidate_status_notices"),
}

_CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)(:([0-5]\d))?$")


def _is_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _is_clock(value) -> bool:
    return isinstance(value, str) and bool(_CLOCK.match(value))


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("not a string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timezone offset required")
    return parsed


def _parse_calendar_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("not a string")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("not an exact YYYY-MM-DD date")
    return parsed


def _snapshot_key(requisition_reference: str, version: int) -> str:
    return f"{requisition_reference}#v{version}"


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links and copied facts for Seed/Advance authoring."""
    offers = after.get("offers") or {}
    placements = after.get("placements") or {}
    releases = after.get("releases") or {}
    notices = after.get("withdrawal_notices") or {}
    decisions = after.get("panel_decisions") or {}

    for ref, offer in offers.items():
        if offer.get("offer_reference") != ref:
            raise ValueError(
                f"offer {ref}: offer_reference must equal its key {ref!r}."
            )
        if offer.get("status") not in OFFER_STATUSES:
            raise ValueError(
                f"offer {ref}: status {offer.get('status')!r} must be one of {', '.join(OFFER_STATUSES)}."
            )
        if offer.get("decision_reference") not in decisions:
            raise ValueError(
                f"offer {ref}: decision_reference {offer.get('decision_reference')!r} must name a recorded "
                "panel decision; record it with record_panel_decision first."
            )

    for ref, placement in placements.items():
        if placement.get("placement_reference") != ref:
            raise ValueError(
                f"placement {ref}: placement_reference must equal its key {ref!r}."
            )
        offer = offers.get(placement.get("offer_reference"))
        if offer is None:
            raise ValueError(
                f"placement {ref}: offer_reference {placement.get('offer_reference')!r} must name a stored offer."
            )
        for field in ("application_reference", "candidate_reference", "requisition_reference"):
            if placement.get(field) != offer.get(field):
                raise ValueError(
                    f"placement {ref}: {field} {placement.get(field)!r} must match the accepted offer's "
                    f"{offer.get(field)!r}."
                )
        if placement.get("status") not in PLACEMENT_STATUSES:
            raise ValueError(
                f"placement {ref}: status {placement.get('status')!r} must be one of "
                f"{', '.join(PLACEMENT_STATUSES)}."
            )

    for ref, release in releases.items():
        if release.get("release_reference") != ref:
            raise ValueError(f"release {ref}: release_reference must equal its key {ref!r}.")
        placement = placements.get(release.get("placement_reference"))
        if placement is None:
            raise ValueError(
                f"release {ref}: placement_reference {release.get('placement_reference')!r} must name a stored placement."
            )
        for field in ("candidate_reference", "employer_name", "pay_rate", "pay_unit", "currency"):
            if release.get(field) != placement.get(field):
                raise ValueError(
                    f"release {ref}: {field} {release.get(field)!r} must carry the placement's "
                    f"{placement.get(field)!r}."
                )

    for ref, notice in notices.items():
        if notice.get("withdrawal_reference") != ref:
            raise ValueError(f"withdrawal notice {ref}: withdrawal_reference must equal its key {ref!r}.")
        if notice.get("offer_reference") not in offers:
            raise ValueError(
                f"withdrawal notice {ref}: offer_reference {notice.get('offer_reference')!r} must name a stored offer."
            )
        placement_ref = notice.get("placement_reference")
        if placement_ref is not None and placement_ref not in placements:
            raise ValueError(
                f"withdrawal notice {ref}: placement_reference {placement_ref!r} must name a stored placement."
            )

    for ref, placement in placements.items():
        prior = (before.get("placements") or {}).get(ref)
        if prior and prior.get("offer_reference") != placement.get("offer_reference"):
            raise ValueError(
                f"placement {ref}: offer_reference is committed history and cannot change from "
                f"{prior.get('offer_reference')!r}."
            )


class PlacementDesk:
    """The agency placement coordinator's offer and placement console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _today(self) -> date:
        return self._now().astimezone(_BOISE).date()

    def _local_date(self, instant: str) -> date:
        return _parse_instant(instant).astimezone(_BOISE).date()

    def _alloc(self, kind: str) -> str:
        attr, prefix, collection = ALLOCATIONS[kind]
        seq = getattr(self.config, attr)
        existing = getattr(self.config, collection)
        while True:
            seq += 1
            reference = f"{prefix}-{seq}"
            if reference not in existing:
                break
        setattr(self.config, attr, seq)
        return reference

    def _snapshot(self, requisition_reference: str, version: int) -> Optional[RequisitionTermsSnapshot]:
        return self.config.requisition_snapshots.get(_snapshot_key(requisition_reference, version))

    def _snapshot_versions(self, requisition_reference: str) -> List[RequisitionTermsSnapshot]:
        rows = [
            snap
            for snap in self.config.requisition_snapshots.values()
            if snap.requisition_reference == requisition_reference
        ]
        return sorted(rows, key=lambda snap: snap.version)

    @staticmethod
    def _current_version(offer: Offer) -> OfferVersion:
        return max(offer.versions, key=lambda version: version.version)

    def _effective_status(self, offer: Offer) -> str:
        if offer.status != "issued":
            return offer.status
        current = self._current_version(offer)
        if self._today() > _parse_calendar_date(current.expires_on):
            return "expired"
        return "issued"

    @staticmethod
    def _terms(version: OfferVersion) -> dict:
        return {
            "version": version.version,
            "pay_rate": version.pay_rate,
            "pay_unit": version.pay_unit,
            "currency": version.currency,
            "start_date": version.start_date,
            "expires_on": version.expires_on,
            "pre_start_conditions": [cond.model_dump() for cond in version.pre_start_conditions],
            "change_reason": version.change_reason,
            "supersedes_version": version.supersedes_version,
            "requires_reacceptance": version.requires_reacceptance,
        }

    def _version_public(self, offer: Offer, version: OfferVersion) -> dict:
        data = self._terms(version)
        data["created_at"] = version.created_at
        data["status"] = "current" if version.version == offer.current_version else "superseded"
        return data

    def _versions_public(self, offer: Offer, newest_first: bool = True) -> List[dict]:
        versions = sorted(offer.versions, key=lambda version: version.version, reverse=newest_first)
        return [self._version_public(offer, version) for version in versions]

    @staticmethod
    def _candidate_notice_public(notice: CandidateStatusNotice) -> dict:
        return notice.model_dump()

    def _notices_for(self, application_reference: str) -> List[CandidateStatusNotice]:
        rows = [
            notice
            for notice in self.config.candidate_status_notices.values()
            if notice.application_reference == application_reference
        ]
        return sorted(rows, key=lambda notice: (notice.emitted_at, notice.notice_reference))

    def _application_notices(self, application_reference: str) -> List[ApplicationStatusNotice]:
        rows = [
            notice
            for notice in self.config.application_status_notices.values()
            if notice.application_reference == application_reference
        ]
        return sorted(rows, key=lambda notice: (notice.notified_at, notice.notice_reference))

    def _decisions_for(self, application_reference: str) -> List[PanelDecisionNotice]:
        rows = [
            decision
            for decision in self.config.panel_decisions.values()
            if decision.application_reference == application_reference
        ]
        return sorted(rows, key=lambda decision: (decision.received_at, decision.decision_reference))

    def _blocking_notice(self, application_reference: str) -> Optional[ApplicationStatusNotice]:
        for notice in self._application_notices(application_reference):
            if notice.notice_type in ("application_withdrawn", "case_closed"):
                return notice
        return None

    def _live_offer_for(self, application_reference: str) -> Optional[Offer]:
        blocking = {"issued", "accepted", "declined", "withdrawn"}
        rows = [
            offer
            for offer in self.config.offers.values()
            if offer.application_reference == application_reference and offer.status in blocking
        ]
        rows.sort(key=lambda offer: offer.offer_reference)
        return rows[0] if rows else None

    def _placement_for_offer(self, offer_reference: str) -> Optional[Placement]:
        rows = [
            placement
            for placement in self.config.placements.values()
            if placement.offer_reference == offer_reference
        ]
        if not rows:
            return None
        rows.sort(key=lambda placement: placement.placement_reference)
        for placement in rows:
            if placement.status != "void":
                return placement
        return rows[0]

    def _releases_for(self, placement_reference: str) -> List[PlacementRelease]:
        rows = [
            release
            for release in self.config.releases.values()
            if release.placement_reference == placement_reference
        ]
        return sorted(rows, key=lambda release: release.version, reverse=True)

    def _withdrawal_for_placement(self, placement_reference: str) -> Optional[WithdrawalNotice]:
        rows = [
            notice
            for notice in self.config.withdrawal_notices.values()
            if notice.placement_reference == placement_reference
        ]
        rows.sort(key=lambda notice: (notice.noticed_at, notice.withdrawal_reference))
        return rows[-1] if rows else None

    def _serialize_offer(self, offer: Offer) -> dict:
        current = self._current_version(offer)
        placement = self._placement_for_offer(offer.offer_reference)
        return {
            "offer_reference": offer.offer_reference,
            "application_reference": offer.application_reference,
            "candidate_reference": offer.candidate_reference,
            "shortlist_reference": offer.shortlist_reference,
            "decision_reference": offer.decision_reference,
            "requisition_reference": offer.requisition_reference,
            "requisition_version": offer.requisition_version,
            "employer_reference": offer.employer_reference,
            "employer_name": offer.employer_name,
            "job_title": offer.job_title,
            "work_location": offer.work_location,
            "shift": offer.shift.model_dump(),
            "current_version": offer.current_version,
            "current_terms": self._terms(current),
            "issued_at": offer.issued_at,
            "issued_by": offer.issued_by,
            "status": offer.status,
            "effective_status": self._effective_status(offer),
            "response": offer.response.model_dump() if offer.response else None,
            "withdrawal": offer.withdrawal.model_dump() if offer.withdrawal else None,
            "void_reason_code": offer.void_reason_code,
            "void_reason_note": offer.void_reason_note,
            "voided_at": offer.voided_at,
            "placement_reference": placement.placement_reference if placement else None,
            "candidate_status_notices": [
                self._candidate_notice_public(notice)
                for notice in self._notices_for(offer.application_reference)
            ],
        }

    def _serialize_placement(self, placement: Placement) -> dict:
        return {
            "placement_reference": placement.placement_reference,
            "offer_reference": placement.offer_reference,
            "offer_version_accepted": placement.offer_version_accepted,
            "application_reference": placement.application_reference,
            "candidate_reference": placement.candidate_reference,
            "requisition_reference": placement.requisition_reference,
            "requisition_version": placement.requisition_version,
            "employer_reference": placement.employer_reference,
            "employer_name": placement.employer_name,
            "job_title": placement.job_title,
            "start_date": placement.start_date,
            "pay_rate": placement.pay_rate,
            "pay_unit": placement.pay_unit,
            "currency": placement.currency,
            "shift": placement.shift.model_dump(),
            "pre_start_conditions": [cond.model_dump() for cond in placement.pre_start_conditions],
            "status": placement.status,
            "current_release_reference": placement.current_release_reference,
            "current_release_acknowledged": placement.current_release_acknowledged,
            "employee_reference": placement.employee_reference,
            "onboarding_status": placement.onboarding_status,
            "cancelled_reason": placement.cancelled_reason,
            "started_on": placement.started_on,
            "void_reason": placement.void_reason,
            "voided_at": placement.voided_at,
            "created_at": placement.created_at,
        }

    @staticmethod
    def _serialize_release(release: PlacementRelease) -> dict:
        return release.model_dump()

    @staticmethod
    def _serialize_withdrawal(notice: WithdrawalNotice) -> dict:
        return notice.model_dump()

    @staticmethod
    def _serialize_snapshot(snapshot: RequisitionTermsSnapshot) -> dict:
        return snapshot.model_dump()

    @staticmethod
    def _serialize_decision(decision: PanelDecisionNotice) -> dict:
        return decision.model_dump()

    @staticmethod
    def _serialize_application_notice(notice: ApplicationStatusNotice) -> dict:
        return notice.model_dump()

    def _business_expiry(self, start: date) -> date:
        current = start
        counted = 0
        while counted < 5:
            current += timedelta(days=1)
            if current.weekday() < 5:
                counted += 1
        return current

    def _conditions(self, codes, snapshot: RequisitionTermsSnapshot):
        if not isinstance(codes, list) or not all(isinstance(code, str) for code in codes):
            return None, self._err(
                "invalid_argument",
                "pre_start_condition_codes must be a JSON array of strings.",
                "pre_start_condition_codes",
            )
        unknown = sorted({code for code in codes if code not in PRE_START_CATALOG})
        if unknown:
            return None, self._err(
                "unknown_condition_code",
                f"Unknown pre-start condition code(s): {', '.join(unknown)}.",
                "pre_start_condition_codes",
            )
        required = [item.code for item in snapshot.requirements if item.code in PRE_START_CATALOG]
        missing = [code for code in required if code not in codes]
        if missing:
            return None, self._err(
                "pre_start_condition_missing",
                "pre_start_condition_codes must cover the requisition requirements: "
                f"{', '.join(missing)}.",
                "pre_start_condition_codes",
            )
        conditions = [
            PreStartCondition(
                code=code,
                label=PRE_START_CATALOG[code]["label"],
                evidence_required=PRE_START_CATALOG[code]["evidence_required"],
            )
            for code in PRE_START_ORDER
            if code in codes
        ]
        return conditions, None

    def _validate_terms(
        self,
        snapshot: RequisitionTermsSnapshot,
        pay_rate,
        start_date,
        expires_on,
        codes,
    ):
        if not _is_number(pay_rate):
            return self._err("invalid_argument", "pay_rate must be a finite JSON number.", "pay_rate"), None
        rate = Decimal(str(pay_rate))
        if snapshot.pay_unit == "hourly" and rate < MINIMUM_HOURLY_WAGE:
            return (
                self._err(
                    "pay_below_minimum_wage",
                    "An hourly pay rate must be at least USD 7.25.",
                    "pay_rate",
                ),
                None,
            )
        low = Decimal(str(snapshot.pay_min_hourly))
        high = Decimal(str(snapshot.pay_max_hourly))
        if rate < low or rate > high:
            return (
                self._err(
                    "pay_out_of_range",
                    f"pay_rate must be between {snapshot.pay_min_hourly} and {snapshot.pay_max_hourly} "
                    f"per {snapshot.pay_unit} for {snapshot.requisition_reference} "
                    f"v{snapshot.version}; record a newer requisition version to change the range.",
                    "pay_rate",
                ),
                None,
            )
        try:
            start = _parse_calendar_date(start_date)
        except (TypeError, ValueError):
            return (
                self._err(
                    "invalid_argument",
                    "start_date must be a calendar date in YYYY-MM-DD form.",
                    "start_date",
                ),
                None,
            )
        target = _parse_calendar_date(snapshot.target_start_date)
        if start < target:
            return (
                self._err(
                    "start_before_target",
                    f"start_date may not precede the requisition target start date {snapshot.target_start_date}.",
                    "start_date",
                ),
                None,
            )
        today = self._today()
        if start < today:
            return (
                self._err(
                    "start_in_past",
                    f"start_date may not precede today's America/Boise date {today.isoformat()}.",
                    "start_date",
                ),
                None,
            )
        if expires_on is not None:
            try:
                expiry = _parse_calendar_date(expires_on)
            except (TypeError, ValueError):
                return (
                    self._err(
                        "invalid_argument",
                        "expires_on must be a calendar date in YYYY-MM-DD form.",
                        "expires_on",
                    ),
                    None,
                )
            if expiry < today:
                return (
                    self._err(
                        "expired_deadline",
                        f"expires_on may not precede today's America/Boise date {today.isoformat()}.",
                        "expires_on",
                    ),
                    None,
                )
        conditions, error = self._conditions(codes, snapshot)
        if error is not None:
            return error, None
        return None, {
            "pay_rate": float(rate),
            "pay_unit": snapshot.pay_unit,
            "currency": CURRENCY,
            "start_date": start_date,
            "expires_on": expires_on,
            "pre_start_conditions": conditions,
        }

    def _emit_candidate_notice(self, application_reference: str, label: str, reason: str) -> CandidateStatusNotice:
        notice = CandidateStatusNotice(
            notice_reference=self._alloc("notice"),
            application_reference=application_reference,
            status_label=label,
            public_reason=reason,
            emitted_at=self.config.current_time,
        )
        self.config.candidate_status_notices[notice.notice_reference] = notice
        return notice


    # ------------------------------------------------------------- record facts
    @tool
    def record_requisition_version(
        self,
        requisition_reference: str,
        version: int,
        employer_reference: str,
        employer_name: str,
        job_title: str,
        work_location: str,
        shift: Dict[str, str],
        pay_min_hourly: float,
        pay_max_hourly: float,
        pay_unit: PayUnitT,
        requirements: List[Dict[str, str]],
        application_close_date: str,
        target_start_date: str,
        currency: Optional[str] = None,
        change_reason: Optional[str] = None,
    ) -> dict:
        """Record one requisition version released by RequisitionDesk as an immutable terms snapshot.

        Versions must arrive in order (1, then 2, ...) and are never edited; a changed range, shift
        or start date must arrive as the next version. The shift time zone is set to America/Boise.

        Args:
            requisition_reference: RequisitionDesk reference, e.g. REQ-26-0142.
            version: Requisition version being released; 1 for the first snapshot, else the previous
                highest version plus one.
            employer_reference: Employer account reference carried from RequisitionDesk.
            employer_name: Employer display name, e.g. Cedar Bench Kitchen.
            job_title: Job title as published, e.g. Line Cook.
            work_location: Work location text, e.g. Boise, ID.
            shift: Object with label, start_time and end_time (24-hour local HH:MM), e.g.
                {"label": "Evening", "start_time": "15:00", "end_time": "23:00"}.
            pay_min_hourly: Lower bound of the pay range in USD for pay_unit.
            pay_max_hourly: Upper bound of the pay range in USD for pay_unit.
            pay_unit: hourly or annual.
            requirements: Array of {code, label} entries; codes come from get_reference_data.
            application_close_date: Local close date, YYYY-MM-DD.
            target_start_date: Local target start date, YYYY-MM-DD, not before the close date.
            currency: USD only; defaults to USD.
            change_reason: Why this version supersedes the previous one; required above version 1.

        Returns:
            The stored snapshot plus held_versions, one row per version now held for the requisition.
        """
        if not _is_text(requisition_reference):
            return self._err(
                "invalid_argument",
                "requisition_reference must be a non-blank string.",
                "requisition_reference",
            )
        if not _is_int(version) or version < 1:
            return self._err("invalid_argument", "version must be a positive integer.", "version")
        held = self._snapshot_versions(requisition_reference)
        highest = held[-1].version if held else 0
        if version != highest + 1:
            return self._err(
                "version_conflict",
                f"Version {version} cannot be recorded for {requisition_reference}; the next version is "
                f"{highest + 1}.",
                "version",
            )
        for name, value in (
            ("employer_reference", employer_reference),
            ("employer_name", employer_name),
            ("job_title", job_title),
            ("work_location", work_location),
        ):
            if not _is_text(value):
                return self._err("invalid_argument", f"{name} must be a non-blank string.", name)
        if not isinstance(shift, dict):
            return self._err(
                "invalid_argument",
                "shift must be a JSON object with label, start_time and end_time.",
                "shift",
            )
        shift_label = shift.get("label")
        shift_start = shift.get("start_time")
        shift_end = shift.get("end_time")
        if not _is_text(shift_label) or not _is_clock(shift_start) or not _is_clock(shift_end):
            return self._err(
                "invalid_argument",
                "shift needs a non-blank label and 24-hour HH:MM start_time and end_time.",
                "shift",
            )
        if not _is_number(pay_min_hourly) or not _is_number(pay_max_hourly):
            return self._err(
                "invalid_argument",
                "pay_min_hourly and pay_max_hourly must be finite JSON numbers.",
                "pay_min_hourly",
            )
        low = Decimal(str(pay_min_hourly))
        high = Decimal(str(pay_max_hourly))
        if low < 0 or high < 0:
            return self._err(
                "invalid_argument", "Pay bounds may not be negative.", "pay_min_hourly"
            )
        if low > high:
            return self._err(
                "invalid_range",
                "pay_min_hourly may not exceed pay_max_hourly.",
                "pay_min_hourly",
            )
        if pay_unit not in PAY_UNITS:
            return self._err(
                "invalid_argument", f"pay_unit must be one of {', '.join(PAY_UNITS)}.", "pay_unit"
            )
        if currency is None:
            currency = CURRENCY
        if currency != CURRENCY:
            return self._err("invalid_argument", "currency must be USD.", "currency")
        if not isinstance(requirements, list):
            return self._err(
                "invalid_argument", "requirements must be a JSON array of {code, label} objects.", "requirements"
            )
        parsed_requirements: List[RequisitionRequirement] = []
        seen: List[str] = []
        for entry in requirements:
            if not isinstance(entry, dict):
                return self._err(
                    "invalid_argument",
                    "each requirement must be an object with code and label.",
                    "requirements",
                )
            code = entry.get("code")
            label = entry.get("label")
            if code not in REQUIREMENT_CODES:
                return self._err(
                    "unknown_requirement_code",
                    f"Unknown requirement code {code!r}; accepted codes are "
                    f"{', '.join(REQUIREMENT_CODES)}.",
                    "requirements",
                )
            if not _is_text(label):
                return self._err(
                    "invalid_argument", f"requirement {code} needs a non-blank label.", "requirements"
                )
            if code in seen:
                continue
            seen.append(code)
            parsed_requirements.append(RequisitionRequirement(code=code, label=label))
        try:
            close_date = _parse_calendar_date(application_close_date)
        except (TypeError, ValueError):
            return self._err(
                "invalid_argument",
                "application_close_date must be a calendar date in YYYY-MM-DD form.",
                "application_close_date",
            )
        try:
            target_date = _parse_calendar_date(target_start_date)
        except (TypeError, ValueError):
            return self._err(
                "invalid_argument",
                "target_start_date must be a calendar date in YYYY-MM-DD form.",
                "target_start_date",
            )
        if target_date < close_date:
            return self._err(
                "invalid_range",
                "target_start_date may not precede application_close_date.",
                "target_start_date",
            )
        if version > 1 and not _is_text(change_reason):
            return self._err(
                "invalid_argument",
                f"change_reason is required when version is greater than 1 (got version {version}).",
                "change_reason",
            )
        snapshot = RequisitionTermsSnapshot(
            requisition_reference=requisition_reference,
            version=version,
            employer_reference=employer_reference,
            employer_name=employer_name,
            job_title=job_title,
            work_location=work_location,
            shift=Shift(
                label=shift_label,
                start_time=shift_start,
                end_time=shift_end,
                time_zone="America/Boise",
            ),
            pay_min_hourly=float(low),
            pay_max_hourly=float(high),
            pay_unit=pay_unit,
            currency=CURRENCY,
            requirements=parsed_requirements,
            application_close_date=application_close_date,
            target_start_date=target_start_date,
            supersedes_version=highest if version > 1 else None,
            change_reason=change_reason if version > 1 else None,
            recorded_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.requisition_snapshots[_snapshot_key(requisition_reference, version)] = snapshot
        self.config = candidate
        held = self._snapshot_versions(requisition_reference)
        return {
            "snapshot": self._serialize_snapshot(snapshot),
            "held_versions": [
                {
                    "version": row.version,
                    "recorded_at": row.recorded_at,
                    "pay_min_hourly": row.pay_min_hourly,
                    "pay_max_hourly": row.pay_max_hourly,
                    "pay_unit": row.pay_unit,
                    "target_start_date": row.target_start_date,
                    "supersedes_version": row.supersedes_version,
                }
                for row in held
            ],
        }

    @tool
    def record_panel_decision(
        self,
        decision_reference: str,
        application_reference: str,
        shortlist_reference: str,
        requisition_reference: str,
        requisition_version: int,
        candidate_reference: str,
        candidate_full_name: str,
        candidate_phone: str,
        candidate_email: str,
        decision_code: DecisionCodeT,
        appointment_reference: str,
        decided_at: str,
        panel_members: List[str],
        reason_code: Optional[str] = None,
        decision_note: Optional[str] = None,
        supersedes_decision_reference: Optional[str] = None,
        supersede_reason: Optional[str] = None,
    ) -> dict:
        """Record InterviewDesk's panel decision by application reference; only advance_to_offer authorises an offer.

        The cited requisition version must already be recorded here, decided_at may not be later than the
        current clock, and a replacement decision must cite the live decision it supersedes plus a reason.

        Args:
            decision_reference: InterviewDesk decision reference from its get_panel_decision read.
            application_reference: Application the panel decided on, e.g. APP-3107.
            shortlist_reference: Shortlist the panel received, e.g. SHORT-118.
            requisition_reference: Requisition the panel interviewed against.
            requisition_version: Requisition version the panel decided under.
            candidate_reference: OpeningBoard candidate reference carried by the decision.
            candidate_full_name: Candidate name supplied by InterviewDesk.
            candidate_phone: Candidate phone used to convey the offer.
            candidate_email: Candidate email used to convey the offer.
            decision_code: advance_to_offer or decline.
            appointment_reference: Interview appointment the decision follows.
            decided_at: UTC instant the panel decided, e.g. 2026-07-23T21:00:00Z; not in the future.
            panel_members: Array of panel member name strings.
            reason_code: Optional panel reason code.
            decision_note: Optional panel handoff note.
            supersedes_decision_reference: Prior active decision this notice replaces.
            supersede_reason: Why the prior decision is replaced; required with a supersede reference.

        Returns:
            The stored decision notice with its status, supersede link and received_at.
        """
        for name, value in (
            ("decision_reference", decision_reference),
            ("application_reference", application_reference),
            ("shortlist_reference", shortlist_reference),
            ("requisition_reference", requisition_reference),
            ("candidate_reference", candidate_reference),
            ("candidate_full_name", candidate_full_name),
            ("candidate_phone", candidate_phone),
            ("candidate_email", candidate_email),
            ("appointment_reference", appointment_reference),
        ):
            if not _is_text(value):
                return self._err("invalid_argument", f"{name} must be a non-blank string.", name)
        if not _is_int(requisition_version) or requisition_version < 1:
            return self._err(
                "invalid_argument", "requisition_version must be a positive integer.", "requisition_version"
            )
        if decision_code not in DECISION_CODES:
            return self._err(
                "invalid_argument",
                f"decision_code must be one of {', '.join(DECISION_CODES)}.",
                "decision_code",
            )
        try:
            decided = _parse_instant(decided_at)
        except (TypeError, ValueError):
            return self._err(
                "invalid_argument",
                "decided_at must be an ISO-8601 instant with a UTC offset.",
                "decided_at",
            )
        if decided > self._now():
            return self._err(
                "invalid_argument", "decided_at is later than the current clock.", "decided_at"
            )
        if not isinstance(panel_members, list) or not all(_is_text(member) for member in panel_members):
            return self._err(
                "invalid_argument",
                "panel_members must be a JSON array of non-blank name strings.",
                "panel_members",
            )
        if reason_code is not None and not isinstance(reason_code, str):
            return self._err("invalid_argument", "reason_code must be a string when supplied.", "reason_code")
        if decision_note is not None and not isinstance(decision_note, str):
            return self._err("invalid_argument", "decision_note must be a string when supplied.", "decision_note")
        if self._snapshot(requisition_reference, requisition_version) is None:
            return self._err(
                "requisition_version_not_recorded",
                f"{requisition_reference} version {requisition_version} has not been recorded here; record "
                "the requisition version before the decision.",
                "requisition_version",
            )
        existing = self.config.panel_decisions.get(decision_reference)
        if existing is not None:
            if (
                existing.application_reference == application_reference
                and existing.decision_code == decision_code
                and existing.candidate_reference == candidate_reference
            ):
                return self._serialize_decision(existing)
            return self._err(
                "notice_conflict",
                f"Decision {decision_reference} is already recorded for "
                f"{existing.application_reference}.",
                "decision_reference",
            )
        for offer in self.config.offers.values():
            if (
                offer.application_reference == application_reference
                and offer.status == "accepted"
                and decision_code == "advance_to_offer"
            ):
                return self._err(
                    "offer_already_accepted",
                    f"{application_reference} already has an accepted offer; a further panel decision cannot "
                    "be recorded.",
                    "application_reference",
                )
        active = [
            decision
            for decision in self._decisions_for(application_reference)
            if decision.status == "active"
        ]
        if active and supersedes_decision_reference is None:
            return self._err(
                "decision_conflict",
                f"{application_reference} already has active decision {active[-1].decision_reference}; "
                "cite it in supersedes_decision_reference with a supersede_reason.",
                "supersedes_decision_reference",
            )
        superseded: Optional[PanelDecisionNotice] = None
        if supersedes_decision_reference is not None:
            if not _is_text(supersede_reason):
                return self._err(
                    "invalid_argument",
                    "supersede_reason is required when supersedes_decision_reference is supplied.",
                    "supersede_reason",
                )
            superseded = self.config.panel_decisions.get(supersedes_decision_reference)
            if superseded is None:
                return self._err(
                    "not_found",
                    f"No decision {supersedes_decision_reference} is recorded here.",
                    "supersedes_decision_reference",
                )
            if superseded.application_reference != application_reference:
                return self._err(
                    "invalid_argument",
                    f"Decision {supersedes_decision_reference} belongs to "
                    f"{superseded.application_reference}, not {application_reference}.",
                    "supersedes_decision_reference",
                )
            if superseded.status != "active":
                return self._err(
                    "invalid_state",
                    f"Decision {supersedes_decision_reference} is already superseded.",
                    "supersedes_decision_reference",
                )
        notice = PanelDecisionNotice(
            decision_reference=decision_reference,
            application_reference=application_reference,
            shortlist_reference=shortlist_reference,
            requisition_reference=requisition_reference,
            requisition_version=requisition_version,
            candidate_reference=candidate_reference,
            candidate_full_name=candidate_full_name,
            candidate_phone=candidate_phone,
            candidate_email=candidate_email,
            decision_code=decision_code,
            reason_code=reason_code,
            decision_note=decision_note,
            appointment_reference=appointment_reference,
            decided_at=decided_at,
            panel_members=list(panel_members),
            status="active",
            supersedes_decision_reference=supersedes_decision_reference,
            supersede_reason=supersede_reason,
            received_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        if superseded is not None:
            candidate.panel_decisions[superseded.decision_reference] = superseded.model_copy(
                update={"status": "superseded"}
            )
        candidate.panel_decisions[notice.decision_reference] = notice
        self.config = candidate
        return self._serialize_decision(notice)

    @tool
    def record_application_status_notice(
        self,
        notice_reference: str,
        application_reference: str,
        notice_type: NoticeTypeT,
        peer_reference: str,
        notified_at: str,
        reason_code: Optional[str] = None,
        preference_version_cited: Optional[int] = None,
    ) -> dict:
        """Record an ApplicationDesk or OpeningBoard notice for an application.

        A withdrawal or closure notice permanently blocks issuing an offer for that application. A
        rescreened notice changes nothing by itself; cite its reference as withdrawal evidence.

        Args:
            notice_reference: The peer notice reference from ApplicationDesk or OpeningBoard.
            application_reference: Application the notice is keyed to, e.g. APP-3107.
            notice_type: application_withdrawn, case_closed or rescreened.
            peer_reference: Reference of the peer re-screen or case record behind the notice.
            notified_at: UTC instant the peer issued the notice, e.g. 2026-07-30T16:00:00Z.
            reason_code: Peer reason code when supplied, e.g. schedule_mismatch.
            preference_version_cited: Candidate preference version the re-screen used, for a rescreened notice.

        Returns:
            The stored notice plus blocks_new_offers, true for withdrawal and closure notices.
        """
        for name, value in (
            ("notice_reference", notice_reference),
            ("application_reference", application_reference),
            ("peer_reference", peer_reference),
        ):
            if not _is_text(value):
                return self._err("invalid_argument", f"{name} must be a non-blank string.", name)
        if notice_type not in ("application_withdrawn", "case_closed", "rescreened"):
            return self._err(
                "invalid_argument",
                "notice_type must be application_withdrawn, case_closed or rescreened.",
                "notice_type",
            )
        try:
            notified = _parse_instant(notified_at)
        except (TypeError, ValueError):
            return self._err(
                "invalid_argument",
                "notified_at must be an ISO-8601 instant with a UTC offset.",
                "notified_at",
            )
        if notified > self._now():
            return self._err(
                "invalid_argument", "notified_at is later than the current clock.", "notified_at"
            )
        if reason_code is not None and not isinstance(reason_code, str):
            return self._err("invalid_argument", "reason_code must be a string when supplied.", "reason_code")
        if preference_version_cited is not None:
            if not _is_int(preference_version_cited) or preference_version_cited < 1:
                return self._err(
                    "invalid_argument",
                    "preference_version_cited must be a positive integer when supplied.",
                    "preference_version_cited",
                )
            if notice_type != "rescreened":
                return self._err(
                    "invalid_argument",
                    "preference_version_cited applies only to a rescreened notice.",
                    "preference_version_cited",
                )
        existing = self.config.application_status_notices.get(notice_reference)
        if existing is not None:
            if (
                existing.application_reference == application_reference
                and existing.notice_type == notice_type
                and existing.peer_reference == peer_reference
                and existing.notified_at == notified_at
                and existing.reason_code == reason_code
                and existing.preference_version_cited == preference_version_cited
            ):
                return {
                    **self._serialize_application_notice(existing),
                    "blocks_new_offers": existing.notice_type in ("application_withdrawn", "case_closed"),
                }
            return self._err(
                "notice_conflict",
                f"Notice {notice_reference} is already recorded with different content.",
                "notice_reference",
            )
        notice = ApplicationStatusNotice(
            notice_reference=notice_reference,
            application_reference=application_reference,
            notice_type=notice_type,
            reason_code=reason_code,
            preference_version_cited=preference_version_cited,
            peer_reference=peer_reference,
            notified_at=notified_at,
            recorded_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.application_status_notices[notice.notice_reference] = notice
        self.config = candidate
        return {
            **self._serialize_application_notice(notice),
            "blocks_new_offers": notice_type in ("application_withdrawn", "case_closed"),
        }

    @tool
    def issue_offer(
        self,
        application_reference: str,
        decision_reference: str,
        requisition_reference: str,
        requisition_version: int,
        candidate_reference: str,
        pay_rate: float,
        start_date: str,
        pre_start_condition_codes: List[str],
        expires_on: Optional[str] = None,
    ) -> dict:
        """Issue the offer of record from an active advance-to-offer decision and a recorded requisition version.

        Employer, title, location, shift, pay unit and required conditions come from the recorded version.
        The rate must sit inside its range and the start date may not precede its target start. Issuing
        emits the candidate label 'offer extended' and refuses a second live offer for the application.

        Args:
            application_reference: Application being offered, e.g. APP-3107.
            decision_reference: Panel decision recorded here with record_panel_decision.
            requisition_reference: Requisition the offer cites, e.g. REQ-26-0142.
            requisition_version: Version recorded here, not older than the decision's version.
            candidate_reference: Must equal the candidate on the panel decision.
            pay_rate: Offered rate in the version's pay unit and USD, e.g. 22.50.
            start_date: Local start date YYYY-MM-DD, on or after the version's target start, e.g. 2026-08-17.
            pre_start_condition_codes: Codes that must cover every pre-start requirement of the version.
            expires_on: Local acceptance deadline YYYY-MM-DD; defaults to the fifth business day after today.

        Returns:
            The offer with offer_reference, current_terms, status, effective_status and the emitted
            candidate status notice.
        """
        for name, value in (
            ("application_reference", application_reference),
            ("decision_reference", decision_reference),
            ("requisition_reference", requisition_reference),
            ("candidate_reference", candidate_reference),
        ):
            if not _is_text(value):
                return self._err("invalid_argument", f"{name} must be a non-blank string.", name)
        if not _is_int(requisition_version) or requisition_version < 1:
            return self._err(
                "invalid_argument", "requisition_version must be a positive integer.", "requisition_version"
            )
        decision = self.config.panel_decisions.get(decision_reference)
        if decision is None:
            return self._err(
                "not_found",
                f"No panel decision {decision_reference} is recorded here; record it with "
                "record_panel_decision first.",
                "decision_reference",
            )
        if decision.status != "active" or decision.decision_code != "advance_to_offer":
            return self._err(
                "no_advance_decision",
                f"Decision {decision_reference} is not an active advance_to_offer decision for "
                f"{application_reference}.",
                "decision_reference",
            )
        if decision.application_reference != application_reference:
            return self._err(
                "decision_mismatch",
                f"Decision {decision_reference} belongs to {decision.application_reference}, not "
                f"{application_reference}.",
                "application_reference",
            )
        if decision.candidate_reference != candidate_reference:
            return self._err(
                "candidate_mismatch",
                f"candidate_reference must equal the decision's candidate "
                f"{decision.candidate_reference}.",
                "candidate_reference",
            )
        if decision.requisition_reference != requisition_reference:
            return self._err(
                "requisition_mismatch",
                f"Decision {decision_reference} was made under {decision.requisition_reference}, not "
                f"{requisition_reference}.",
                "requisition_reference",
            )
        blocking = self._blocking_notice(application_reference)
        if blocking is not None:
            return self._err(
                "application_closed",
                f"Notice {blocking.notice_reference} ({blocking.notice_type}) permanently blocks an offer "
                f"for {application_reference}.",
                "application_reference",
            )
        live = self._live_offer_for(application_reference)
        if live is not None:
            return self._err(
                "offer_exists",
                f"{application_reference} already has offer {live.offer_reference} with status "
                f"{live.status}; revise or withdraw it instead of issuing another.",
                "application_reference",
            )
        snapshot = self._snapshot(requisition_reference, requisition_version)
        if snapshot is None:
            return self._err(
                "requisition_version_not_recorded",
                f"{requisition_reference} version {requisition_version} has not been recorded here; record it "
                "with record_requisition_version first.",
                "requisition_version",
            )
        if requisition_version < decision.requisition_version:
            return self._err(
                "stale_requisition_version",
                f"Decision {decision_reference} was made under version {decision.requisition_version}; an "
                f"offer may not use the older version {requisition_version}.",
                "requisition_version",
            )
        today = self._today()
        if expires_on is None:
            expires_on = self._business_expiry(today).isoformat()
        error, terms = self._validate_terms(
            snapshot, pay_rate, start_date, expires_on, pre_start_condition_codes
        )
        if error is not None:
            return error
        offer_reference = self._alloc("offer")
        version = OfferVersion(
            version=1,
            created_at=self.config.current_time,
            change_reason=None,
            supersedes_version=None,
            pay_rate=terms["pay_rate"],
            pay_unit=terms["pay_unit"],
            currency=terms["currency"],
            start_date=terms["start_date"],
            expires_on=terms["expires_on"],
            pre_start_conditions=terms["pre_start_conditions"],
            requires_reacceptance=False,
        )
        offer = Offer(
            offer_reference=offer_reference,
            application_reference=application_reference,
            candidate_reference=candidate_reference,
            shortlist_reference=decision.shortlist_reference,
            decision_reference=decision_reference,
            requisition_reference=requisition_reference,
            requisition_version=requisition_version,
            employer_reference=snapshot.employer_reference,
            employer_name=snapshot.employer_name,
            job_title=snapshot.job_title,
            work_location=snapshot.work_location,
            shift=snapshot.shift,
            current_version=1,
            versions=[version],
            issued_at=self.config.current_time,
            issued_by=ISSUED_BY,
            status="issued",
        )
        candidate = self.config.model_copy(deep=True)
        candidate.offers[offer.offer_reference] = offer
        self.config = candidate
        self._emit_candidate_notice(application_reference, "offer extended", "offer issued")
        return self._serialize_offer(self.config.offers[offer.offer_reference])

    @tool
    def revise_offer(
        self,
        offer_reference: str,
        change_reason: str,
        pay_rate: Optional[float] = None,
        start_date: Optional[str] = None,
        expires_on: Optional[str] = None,
        pre_start_condition_codes: Optional[List[str]] = None,
    ) -> dict:
        """Supersede an unanswered offer's terms with a new immutable version.

        Only an offer still stored as issued and without a recorded response may be revised; the prior
        version stays readable as superseded. Supplied terms are validated against the requisition version
        the offer was issued from, and a revision that changes nothing is refused.

        Args:
            offer_reference: Offer to revise, e.g. OFF-2071.
            change_reason: Why the terms change, e.g. 'mis-keyed hourly rate'.
            pay_rate: Replacement rate in the snapshot pay unit and USD; omit to keep the current rate.
            start_date: Replacement local start date YYYY-MM-DD; omit to keep the current start date.
            expires_on: Replacement acceptance deadline YYYY-MM-DD; omit to keep the current expiry.
            pre_start_condition_codes: Replacement condition codes covering the requisition requirements;
                omit to keep the current list.

        Returns:
            The offer with the new current_version, current_terms and the full version list newest first.
        """
        if not _is_text(offer_reference):
            return self._err("invalid_argument", "offer_reference must be a non-blank string.", "offer_reference")
        offer = self.config.offers.get(offer_reference)
        if offer is None:
            return self._err("not_found", f"No offer {offer_reference} exists.", "offer_reference")
        if not _is_text(change_reason):
            return self._err("invalid_argument", "change_reason must be a non-blank string.", "change_reason")
        if offer.response is not None:
            return self._err(
                "offer_already_answered",
                f"{offer_reference} has a recorded {offer.response.response_type} response; use withdraw_offer "
                "or void_placement to end it.",
                "offer_reference",
            )
        if offer.status != "issued":
            return self._err(
                "invalid_state",
                f"{offer_reference} is {offer.status} and cannot be revised.",
                "offer_reference",
            )
        snapshot = self._snapshot(offer.requisition_reference, offer.requisition_version)
        if snapshot is None:
            return self._err(
                "requisition_version_not_recorded",
                f"{offer.requisition_reference} version {offer.requisition_version} is no longer recorded here.",
                "requisition_version",
            )
        current = self._current_version(offer)
        new_rate = current.pay_rate if pay_rate is None else pay_rate
        new_start = current.start_date if start_date is None else start_date
        new_expiry = current.expires_on if expires_on is None else expires_on
        new_codes = (
            [cond.code for cond in current.pre_start_conditions]
            if pre_start_condition_codes is None
            else pre_start_condition_codes
        )
        error, terms = self._validate_terms(snapshot, new_rate, new_start, new_expiry, new_codes)
        if error is not None:
            return error
        unchanged = (
            terms["pay_rate"] == current.pay_rate
            and terms["start_date"] == current.start_date
            and terms["expires_on"] == current.expires_on
            and [cond.code for cond in terms["pre_start_conditions"]]
            == [cond.code for cond in current.pre_start_conditions]
        )
        if unchanged:
            return self._err(
                "no_change",
                "The revision would not change any offer term.",
                "change_reason",
            )
        version = OfferVersion(
            version=offer.current_version + 1,
            created_at=self.config.current_time,
            change_reason=change_reason,
            supersedes_version=offer.current_version,
            pay_rate=terms["pay_rate"],
            pay_unit=terms["pay_unit"],
            currency=terms["currency"],
            start_date=terms["start_date"],
            expires_on=terms["expires_on"],
            pre_start_conditions=terms["pre_start_conditions"],
            requires_reacceptance=False,
        )
        candidate = self.config.model_copy(deep=True)
        updated = candidate.offers[offer_reference].model_copy(deep=True)
        updated.versions = list(updated.versions) + [version]
        updated.current_version = version.version
        candidate.offers[offer_reference] = updated
        self.config = candidate
        result = self._serialize_offer(self.config.offers[offer_reference])
        result["versions"] = self._versions_public(self.config.offers[offer_reference])
        return result

    @tool
    def record_offer_response(
        self,
        offer_reference: str,
        response_type: ResponseTypeT,
        responded_on: str,
        channel: ChannelT,
    ) -> dict:
        """Record the candidate's single answer to an issued, unexpired offer.

        Acceptance creates exactly one active placement from the accepted version and emits the 'hired'
        label; a decline closes the offer with no placement. A second response, an expired offer, or a
        date outside the issue date and expiry is refused.

        Args:
            offer_reference: Offer being answered, e.g. OFF-2071.
            response_type: accepted or declined.
            responded_on: Local calendar date the candidate answered, YYYY-MM-DD, e.g. 2026-07-24; on or
                after the issue date, on or before expires_on, and not later than today.
            channel: in_person, phone, email or portal.

        Returns:
            The updated offer with its response and, on acceptance, the created placement with its reference
            and status.
        """
        if not _is_text(offer_reference):
            return self._err("invalid_argument", "offer_reference must be a non-blank string.", "offer_reference")
        offer = self.config.offers.get(offer_reference)
        if offer is None:
            return self._err("not_found", f"No offer {offer_reference} exists.", "offer_reference")
        if response_type not in ("accepted", "declined"):
            return self._err(
                "invalid_argument", "response_type must be accepted or declined.", "response_type"
            )
        if channel not in RESPONSE_CHANNELS:
            return self._err(
                "invalid_argument",
                f"channel must be one of {', '.join(RESPONSE_CHANNELS)}.",
                "channel",
            )
        try:
            responded = _parse_calendar_date(responded_on)
        except (TypeError, ValueError):
            return self._err(
                "invalid_argument",
                "responded_on must be a calendar date in YYYY-MM-DD form.",
                "responded_on",
            )
        if offer.response is not None:
            return self._err(
                "offer_already_answered",
                f"{offer_reference} already has a recorded {offer.response.response_type} response; end it "
                "with withdraw_offer instead.",
                "offer_reference",
            )
        if offer.status != "issued":
            return self._err(
                "invalid_state",
                f"{offer_reference} is {offer.status} and cannot be answered.",
                "offer_reference",
            )
        current = self._current_version(offer)
        expiry = _parse_calendar_date(current.expires_on)
        if self._effective_status(offer) == "expired":
            return self._err(
                "offer_expired",
                f"{offer_reference} expired on {current.expires_on} and cannot be accepted; revise_offer with "
                "a later expiry.",
                "responded_on",
            )
        issued_local = self._local_date(offer.issued_at)
        if responded < issued_local:
            return self._err(
                "response_before_issue",
                f"responded_on {responded_on} precedes the issue date {issued_local.isoformat()}.",
                "responded_on",
            )
        if responded > expiry:
            return self._err(
                "offer_expired",
                f"responded_on {responded_on} is after expires_on {current.expires_on}; revise_offer with a "
                "later expiry.",
                "responded_on",
            )
        if responded > self._today():
            return self._err(
                "invalid_argument",
                f"responded_on may not be later than today's America/Boise date "
                f"{self._today().isoformat()}.",
                "responded_on",
            )
        response = OfferResponse(
            response_type=response_type,
            responded_on=responded_on,
            responded_at=self.config.current_time,
            channel=channel,
            offer_version_answered=offer.current_version,
        )
        if response_type == "accepted" and self._placement_for_offer(offer_reference) is not None:
            return self._err(
                "placement_exists",
                f"{offer_reference} already has placement "
                f"{self._placement_for_offer(offer_reference).placement_reference}.",
                "offer_reference",
            )
        placement_reference = self._alloc("placement") if response_type == "accepted" else None
        candidate = self.config.model_copy(deep=True)
        updated = candidate.offers[offer_reference].model_copy(deep=True)
        updated.response = response
        if response_type == "accepted":
            updated.status = "accepted"
            placement = Placement(
                placement_reference=placement_reference,
                offer_reference=offer.offer_reference,
                offer_version_accepted=offer.current_version,
                application_reference=offer.application_reference,
                candidate_reference=offer.candidate_reference,
                requisition_reference=offer.requisition_reference,
                requisition_version=offer.requisition_version,
                employer_reference=offer.employer_reference,
                employer_name=offer.employer_name,
                job_title=offer.job_title,
                start_date=current.start_date,
                pay_rate=current.pay_rate,
                pay_unit=current.pay_unit,
                currency=current.currency,
                shift=offer.shift,
                pre_start_conditions=current.pre_start_conditions,
                status="active",
                created_at=self.config.current_time,
            )
            candidate.placements[placement.placement_reference] = placement
            candidate.offers[offer_reference] = updated
            self.config = candidate
            self._emit_candidate_notice(offer.application_reference, "hired", "offer accepted")
            stored = self.config.placements[placement.placement_reference]
            return {
                "offer": self._serialize_offer(self.config.offers[offer_reference]),
                "response": response.model_dump(),
                "placement": self._serialize_placement(stored),
            }
        updated.status = "declined"
        candidate.offers[offer_reference] = updated
        self.config = candidate
        self._emit_candidate_notice(
            offer.application_reference, "closed - offer withdrawn", "offer declined by candidate"
        )
        return {
            "offer": self._serialize_offer(self.config.offers[offer_reference]),
            "response": response.model_dump(),
            "placement": None,
        }

    @tool
    def withdraw_offer(
        self,
        offer_reference: str,
        withdrawn_by: Literal["employer", "candidate", "agency"],
        reason_code: str,
        withdrawn_on: str,
        effective_on: str,
        evidence_notice_reference: Optional[str] = None,
    ) -> dict:
        """End a live or accepted offer and, when accepted, void the placement and issue the withdrawal notice.

        The offer becomes withdrawn; an accepted offer's placement becomes void and can never be released,
        acknowledged or started. Exactly one WithdrawalNotice is created for StaffRecords and
        RequisitionDesk, and the candidate label becomes 'closed - offer withdrawn'.

        Args:
            offer_reference: Offer to withdraw, e.g. OFF-2071.
            withdrawn_by: employer, candidate or agency.
            reason_code: Closed reason code such as schedule_mismatch, candidate_withdrew_acceptance or
                pre_start_condition_not_met.
            withdrawn_on: Local date the withdrawal was decided, YYYY-MM-DD, e.g. 2026-07-30; not after today.
            effective_on: Local date the withdrawal takes effect, YYYY-MM-DD; on or after withdrawn_on.
            evidence_notice_reference: ApplicationStatusNotice reference justifying the withdrawal, e.g. the
                re-screened preference notice; omit when none applies.

        Returns:
            The withdrawn offer, the voided placement if any, the withdrawal notice with its
            staff_records_status, and the emitted candidate status notice.
        """
        if not _is_text(offer_reference):
            return self._err("invalid_argument", "offer_reference must be a non-blank string.", "offer_reference")
        offer = self.config.offers.get(offer_reference)
        if offer is None:
            return self._err("not_found", f"No offer {offer_reference} exists.", "offer_reference")
        if withdrawn_by not in WITHDRAWN_BY:
            return self._err(
                "invalid_argument", f"withdrawn_by must be one of {', '.join(WITHDRAWN_BY)}.", "withdrawn_by"
            )
        if reason_code not in WITHDRAWAL_REASONS:
            return self._err(
                "invalid_argument",
                f"reason_code must be one of {', '.join(WITHDRAWAL_REASONS)}.",
                "reason_code",
            )
        try:
            withdrawn = _parse_calendar_date(withdrawn_on)
        except (TypeError, ValueError):
            return self._err(
                "invalid_argument",
                "withdrawn_on must be a calendar date in YYYY-MM-DD form.",
                "withdrawn_on",
            )
        try:
            effective = _parse_calendar_date(effective_on)
        except (TypeError, ValueError):
            return self._err(
                "invalid_argument",
                "effective_on must be a calendar date in YYYY-MM-DD form.",
                "effective_on",
            )
        if withdrawn > self._today():
            return self._err(
                "invalid_argument",
                f"withdrawn_on may not be later than today's America/Boise date "
                f"{self._today().isoformat()}.",
                "withdrawn_on",
            )
        if effective < withdrawn:
            return self._err(
                "invalid_argument", "effective_on may not precede withdrawn_on.", "effective_on"
            )
        evidence: Optional[ApplicationStatusNotice] = None
        if evidence_notice_reference is not None:
            evidence = self.config.application_status_notices.get(evidence_notice_reference)
            if evidence is None:
                return self._err(
                    "not_found",
                    f"No ApplicationStatusNotice {evidence_notice_reference} is recorded here.",
                    "evidence_notice_reference",
                )
            if evidence.application_reference != offer.application_reference:
                return self._err(
                    "invalid_argument",
                    f"Notice {evidence_notice_reference} belongs to {evidence.application_reference}, not "
                    f"{offer.application_reference}.",
                    "evidence_notice_reference",
                )
        if offer.status not in ("issued", "accepted"):
            return self._err(
                "invalid_state",
                f"{offer_reference} is already {offer.status}.",
                "offer_reference",
            )
        placement = self._placement_for_offer(offer_reference) if offer.status == "accepted" else None
        if placement is not None and placement.status == "void":
            return self._err(
                "invalid_state",
                f"Placement {placement.placement_reference} is already void.",
                "offer_reference",
            )
        withdrawal_reference = self._alloc("withdrawal")
        had_release = placement is not None and placement.current_release_reference is not None
        notice = WithdrawalNotice(
            withdrawal_reference=withdrawal_reference,
            placement_reference=placement.placement_reference if placement else None,
            offer_reference=offer.offer_reference,
            application_reference=offer.application_reference,
            reason_code=reason_code,
            withdrawn_by=withdrawn_by,
            withdrawn_on=withdrawn_on,
            effective_on=effective_on,
            noticed_at=self.config.current_time,
            evidence_notice_reference=evidence_notice_reference,
            staff_records_status="pending" if had_release else "not_applicable",
        )
        record = OfferWithdrawal(
            withdrawal_reference=withdrawal_reference,
            withdrawn_by=withdrawn_by,
            reason_code=reason_code,
            withdrawn_on=withdrawn_on,
            effective_on=effective_on,
            evidence_notice_reference=evidence_notice_reference,
            noticed_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        updated = candidate.offers[offer_reference].model_copy(deep=True)
        updated.status = "withdrawn"
        updated.withdrawal = record
        candidate.offers[offer_reference] = updated
        candidate.withdrawal_notices[notice.withdrawal_reference] = notice
        if placement is not None:
            voided = candidate.placements[placement.placement_reference].model_copy(deep=True)
            voided.status = "void"
            voided.void_reason = reason_code
            voided.voided_at = self.config.current_time
            candidate.placements[voided.placement_reference] = voided
        self.config = candidate
        if withdrawn_by == "employer":
            public_reason = "offer withdrawn by employer"
        elif withdrawn_by == "candidate":
            public_reason = "offer withdrawn by candidate"
        else:
            public_reason = "offer withdrawn"
        label = self._emit_candidate_notice(
            offer.application_reference, "closed - offer withdrawn", public_reason
        )
        result = {
            "offer": self._serialize_offer(self.config.offers[offer_reference]),
            "placement": None,
            "withdrawal_notice": self._serialize_withdrawal(
                self.config.withdrawal_notices[withdrawal_reference]
            ),
            "candidate_status_notice": self._candidate_notice_public(label),
        }
        if placement is not None:
            result["placement"] = self._serialize_placement(
                self.config.placements[placement.placement_reference]
            )
        return result

    @tool
    def void_offer(
        self,
        offer_reference: str,
        reason_code: str,
        reason_note: str,
    ) -> dict:
        """Retire an unanswered offer raised against a wrong reference or superseded before any response.

        No withdrawal notice is created because nothing was accepted. The voided offer does not block a
        fresh offer for the same application, and the candidate label becomes 'closed - offer withdrawn'.

        Args:
            offer_reference: Offer to retire, e.g. OFF-2071.
            reason_code: wrong_application_reference, duplicate_offer or superseded_requisition_version.
            reason_note: Why the offer is retired, e.g. 'keyed to APP-3107 in error'.

        Returns:
            The voided offer with void_reason_code, voided_at, its candidate notices and
            blocks_future_offers (always false).
        """
        if not _is_text(offer_reference):
            return self._err("invalid_argument", "offer_reference must be a non-blank string.", "offer_reference")
        offer = self.config.offers.get(offer_reference)
        if offer is None:
            return self._err("not_found", f"No offer {offer_reference} exists.", "offer_reference")
        if reason_code not in VOID_OFFER_REASONS:
            return self._err(
                "invalid_argument",
                f"reason_code must be one of {', '.join(VOID_OFFER_REASONS)}.",
                "reason_code",
            )
        if not _is_text(reason_note):
            return self._err("invalid_argument", "reason_note must be a non-blank string.", "reason_note")
        if offer.response is not None:
            return self._err(
                "response_already_recorded",
                f"{offer_reference} has a recorded response; void the placement instead.",
                "offer_reference",
            )
        if offer.status != "issued":
            return self._err(
                "invalid_state",
                f"{offer_reference} is {offer.status} and cannot be voided.",
                "offer_reference",
            )
        candidate = self.config.model_copy(deep=True)
        updated = candidate.offers[offer_reference].model_copy(deep=True)
        updated.status = "voided"
        updated.void_reason_code = reason_code
        updated.void_reason_note = reason_note
        updated.voided_at = self.config.current_time
        candidate.offers[offer_reference] = updated
        self.config = candidate
        self._emit_candidate_notice(offer.application_reference, "closed - offer withdrawn", "offer withdrawn")
        stored = self.config.offers[offer_reference]
        return {
            "offer_reference": stored.offer_reference,
            "application_reference": stored.application_reference,
            "status": stored.status,
            "effective_status": self._effective_status(stored),
            "void_reason_code": stored.void_reason_code,
            "void_reason_note": stored.void_reason_note,
            "voided_at": stored.voided_at,
            "candidate_status_notices": [
                self._candidate_notice_public(notice)
                for notice in self._notices_for(stored.application_reference)
            ],
            "blocks_future_offers": False,
        }

    @tool
    def release_placement(self, placement_reference: str) -> dict:
        """Release an active accepted placement to StaffRecords as release version 1.

        Only an active placement whose offer is accepted and not void may be released, and only once.
        Carried fields (candidate, employer, start date, rate, unit, currency, shift, pre-start conditions)
        come from the placement, never from the caller.

        Args:
            placement_reference: Active placement to release, e.g. PLC-903, from record_offer_response or
                get_placement.

        Returns:
            The new release with its release_reference and carried fields, plus the placement now marked
            released with its current_release_reference.
        """
        if not _is_text(placement_reference):
            return self._err(
                "invalid_argument", "placement_reference must be a non-blank string.", "placement_reference"
            )
        placement = self.config.placements.get(placement_reference)
        if placement is None:
            return self._err("not_found", f"No placement {placement_reference} exists.", "placement_reference")
        if placement.status == "void":
            return self._err(
                "placement_not_active",
                f"{placement_reference} is void and cannot be released.",
                "placement_reference",
            )
        if placement.current_release_reference is not None or placement.status != "active":
            return self._err(
                "placement_not_active",
                f"{placement_reference} is {placement.status} and already has release "
                f"{placement.current_release_reference}; use revise_placement for a start-date change.",
                "placement_reference",
            )
        offer = self.config.offers.get(placement.offer_reference)
        if offer is None or offer.status != "accepted" or offer.response is None:
            return self._err(
                "placement_not_active",
                f"{placement_reference} has no live accepted offer behind it.",
                "placement_reference",
            )
        release = PlacementRelease(
            release_reference=self._alloc("release"),
            placement_reference=placement.placement_reference,
            version=1,
            released_at=self.config.current_time,
            supersedes_release_reference=None,
            change_reason=None,
            candidate_reference=placement.candidate_reference,
            employer_name=placement.employer_name,
            start_date=placement.start_date,
            pay_rate=placement.pay_rate,
            pay_unit=placement.pay_unit,
            currency=placement.currency,
            shift=placement.shift,
            pre_start_conditions=placement.pre_start_conditions,
            status="released",
            acknowledged_by_staff_records=False,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.releases[release.release_reference] = release
        updated = candidate.placements[placement_reference].model_copy(deep=True)
        updated.status = "released"
        updated.current_release_reference = release.release_reference
        updated.current_release_acknowledged = False
        candidate.placements[placement_reference] = updated
        self.config = candidate
        return {
            "release": self._serialize_release(self.config.releases[release.release_reference]),
            "placement": {
                "placement_reference": updated.placement_reference,
                "status": updated.status,
                "start_date": updated.start_date,
                "current_release_reference": updated.current_release_reference,
                "current_release_acknowledged": updated.current_release_acknowledged,
            },
        }

    @tool
    def revise_placement(
        self,
        placement_reference: str,
        start_date: str,
        change_reason: str,
        candidate_reconfirmed_on: Optional[str] = None,
    ) -> dict:
        """Record a start-date change as a new release version instead of editing released values.

        The placement must be active, released or onboarding_started and not started or void. A later start
        date, or replacing the accepted date before any release, needs the candidate's reconfirmation date.
        Pay, shift and pre-start conditions cannot change here; use withdraw_offer and a fresh offer. A
        placement already onboarding stays onboarding_started and only needs its new release acknowledged.

        Args:
            placement_reference: Live placement to reschedule, e.g. PLC-903.
            start_date: Replacement local start date YYYY-MM-DD; must differ from the current one, may not
                precede today or the requisition target start date.
            change_reason: Why the start date changes, e.g. 'employer rescheduled first day'.
            candidate_reconfirmed_on: Local date YYYY-MM-DD the candidate reconfirmed; required when
                replacing an accepted date before release or moving the date later, on or after the
                acceptance date and not later than today.

        Returns:
            The new release, the placement with its updated start date and current release, and the
            superseded release rows.
        """
        if not _is_text(placement_reference):
            return self._err(
                "invalid_argument", "placement_reference must be a non-blank string.", "placement_reference"
            )
        placement = self.config.placements.get(placement_reference)
        if placement is None:
            return self._err("not_found", f"No placement {placement_reference} exists.", "placement_reference")
        if not _is_text(change_reason):
            return self._err("invalid_argument", "change_reason must be a non-blank string.", "change_reason")
        if placement.status == "void":
            return self._err(
                "invalid_state", f"{placement_reference} is void and cannot be rescheduled.", "placement_reference"
            )
        if placement.status == "started":
            return self._err(
                "invalid_state",
                f"{placement_reference} has already started and cannot be rescheduled.",
                "placement_reference",
            )
        if placement.status not in ("active", "released", "onboarding_started"):
            return self._err(
                "invalid_state",
                f"{placement_reference} is {placement.status} and cannot be rescheduled.",
                "placement_reference",
            )
        try:
            new_start = _parse_calendar_date(start_date)
        except (TypeError, ValueError):
            return self._err(
                "invalid_argument", "start_date must be a calendar date in YYYY-MM-DD form.", "start_date"
            )
        current_start = _parse_calendar_date(placement.start_date)
        if new_start == current_start:
            return self._err(
                "no_change",
                f"start_date already is {placement.start_date}.",
                "start_date",
            )
        today = self._today()
        if new_start < today:
            return self._err(
                "start_in_past",
                f"start_date may not precede today's America/Boise date {today.isoformat()}.",
                "start_date",
            )
        snapshot = self._snapshot(placement.requisition_reference, placement.requisition_version)
        if snapshot is not None and new_start < _parse_calendar_date(snapshot.target_start_date):
            return self._err(
                "start_before_target",
                f"start_date may not precede the requisition target start date {snapshot.target_start_date}.",
                "start_date",
            )
        offer = self.config.offers.get(placement.offer_reference)
        accepted_on = None
        if offer is not None and offer.response is not None:
            accepted_on = _parse_calendar_date(offer.response.responded_on)
        requires = placement.current_release_reference is None or new_start > current_start
        if requires and candidate_reconfirmed_on is None:
            return self._err(
                "reconfirmation_required",
                "A later start date requires candidate_reconfirmed_on.",
                "candidate_reconfirmed_on",
            )
        if candidate_reconfirmed_on is not None:
            try:
                reconfirmed = _parse_calendar_date(candidate_reconfirmed_on)
            except (TypeError, ValueError):
                return self._err(
                    "invalid_argument",
                    "candidate_reconfirmed_on must be a calendar date in YYYY-MM-DD form.",
                    "candidate_reconfirmed_on",
                )
            if accepted_on is not None and reconfirmed < accepted_on:
                return self._err(
                    "invalid_argument",
                    f"candidate_reconfirmed_on may not precede the acceptance date "
                    f"{accepted_on.isoformat()}.",
                    "candidate_reconfirmed_on",
                )
            if reconfirmed > today:
                return self._err(
                    "invalid_argument",
                    "candidate_reconfirmed_on may not be later than today's America/Boise date.",
                    "candidate_reconfirmed_on",
                )
        existing = self._releases_for(placement_reference)
        previous = existing[0] if existing else None
        release = PlacementRelease(
            release_reference=self._alloc("release"),
            placement_reference=placement.placement_reference,
            version=(previous.version + 1) if previous else 1,
            released_at=self.config.current_time,
            supersedes_release_reference=previous.release_reference if previous else None,
            change_reason=change_reason if previous else None,
            candidate_reference=placement.candidate_reference,
            employer_name=placement.employer_name,
            start_date=start_date,
            pay_rate=placement.pay_rate,
            pay_unit=placement.pay_unit,
            currency=placement.currency,
            shift=placement.shift,
            pre_start_conditions=placement.pre_start_conditions,
            status="released",
            acknowledged_by_staff_records=False,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.releases[release.release_reference] = release
        superseded_rows = []
        for row in existing:
            prior = candidate.releases[row.release_reference].model_copy(
                update={"status": "superseded"}
            )
            candidate.releases[row.release_reference] = prior
            superseded_rows.append(
                {
                    "release_reference": prior.release_reference,
                    "version": prior.version,
                    "start_date": prior.start_date,
                    "status": prior.status,
                }
            )
        updated = candidate.placements[placement_reference].model_copy(deep=True)
        updated.start_date = start_date
        if placement.status == "onboarding_started" and placement.onboarding_status == "onboarding_started":
            updated.status = "onboarding_started"
        else:
            updated.status = "released"
        updated.current_release_reference = release.release_reference
        updated.current_release_acknowledged = False
        candidate.placements[placement_reference] = updated
        self.config = candidate
        return {
            "release": self._serialize_release(self.config.releases[release.release_reference]),
            "placement": {
                "placement_reference": updated.placement_reference,
                "status": updated.status,
                "start_date": updated.start_date,
                "current_release_reference": updated.current_release_reference,
                "current_release_acknowledged": updated.current_release_acknowledged,
            },
            "superseded_releases": superseded_rows,
        }

    @tool
    def void_placement(self, placement_reference: str, reason_code: str, reason_note: str) -> dict:
        """Retire a wrongly-keyed or duplicate placement without deleting it.

        When the placement had already been released, a WithdrawalNotice with staff_records_status pending
        tells StaffRecords to cancel onboarding. If no other live placement stands behind the accepted offer,
        the offer becomes voided and the candidate label becomes 'closed - offer withdrawn'.

        Args:
            placement_reference: Placement to retire, e.g. PLC-903.
            reason_code: wrong_application_reference, duplicate_offer, employer_withdrew or
                pre_start_condition_not_met.
            reason_note: Why the placement is voided, e.g. 'duplicate acceptance record'.

        Returns:
            The voided placement, the withdrawal notice if one was issued (else null), and the offer summary.
        """
        if not _is_text(placement_reference):
            return self._err(
                "invalid_argument", "placement_reference must be a non-blank string.", "placement_reference"
            )
        placement = self.config.placements.get(placement_reference)
        if placement is None:
            return self._err("not_found", f"No placement {placement_reference} exists.", "placement_reference")
        if reason_code not in VOID_PLACEMENT_REASONS:
            return self._err(
                "invalid_argument",
                f"reason_code must be one of {', '.join(VOID_PLACEMENT_REASONS)}.",
                "reason_code",
            )
        if not _is_text(reason_note):
            return self._err("invalid_argument", "reason_note must be a non-blank string.", "reason_note")
        if placement.status == "void":
            return self._err(
                "invalid_state", f"{placement_reference} is already void.", "placement_reference"
            )
        if placement.status == "started":
            return self._err(
                "invalid_state",
                f"{placement_reference} has already started and cannot be voided.",
                "placement_reference",
            )
        if placement.status not in ("active", "released", "onboarding_started"):
            return self._err(
                "invalid_state",
                f"{placement_reference} is {placement.status} and cannot be voided.",
                "placement_reference",
            )
        had_release = placement.current_release_reference is not None
        notice = None
        if had_release:
            notice = WithdrawalNotice(
                withdrawal_reference=self._alloc("withdrawal"),
                placement_reference=placement.placement_reference,
                offer_reference=placement.offer_reference,
                application_reference=placement.application_reference,
                reason_code=reason_code,
                withdrawn_by="agency",
                withdrawn_on=self._today().isoformat(),
                effective_on=self._today().isoformat(),
                noticed_at=self.config.current_time,
                evidence_notice_reference=None,
                staff_records_status="pending",
            )
        others = [
            row
            for row in self.config.placements.values()
            if row.offer_reference == placement.offer_reference
            and row.placement_reference != placement.placement_reference
            and row.status != "void"
        ]
        candidate = self.config.model_copy(deep=True)
        voided = candidate.placements[placement_reference].model_copy(deep=True)
        voided.status = "void"
        voided.void_reason = reason_code
        voided.voided_at = self.config.current_time
        candidate.placements[placement_reference] = voided
        offer = candidate.offers.get(placement.offer_reference)
        offer_voided = False
        if notice is not None:
            candidate.withdrawal_notices[notice.withdrawal_reference] = notice
        if offer is not None and not others and offer.status == "accepted":
            offer = offer.model_copy(deep=True)
            offer.status = "voided"
            offer.void_reason_code = reason_code
            offer.void_reason_note = reason_note
            offer.voided_at = self.config.current_time
            candidate.offers[offer.offer_reference] = offer
            offer_voided = True
        self.config = candidate
        if offer_voided:
            self._emit_candidate_notice(
                placement.application_reference, "closed - offer withdrawn", "placement voided"
            )
        stored_offer = self.config.offers.get(placement.offer_reference)
        return {
            "placement": self._serialize_placement(self.config.placements[placement_reference]),
            "withdrawal_notice": self._serialize_withdrawal(notice) if notice else None,
            "offer": {
                "offer_reference": stored_offer.offer_reference,
                "status": stored_offer.status,
                "effective_status": self._effective_status(stored_offer),
            }
            if stored_offer
            else None,
        }

    @tool
    def record_employee_record(
        self,
        placement_reference: str,
        employee_reference: str,
        onboarding_status: OnboardingT,
        cancelled_reason: Optional[str] = None,
    ) -> dict:
        """Read back StaffRecords' employee record so the placement shows onboarding started or cancelled.

        onboarding_started requires a released, non-void placement and acknowledges the current release.
        onboarding_cancelled requires a cancelled_reason plus a void placement or a pending withdrawal
        notice, and flips that notice to cancelled.

        Args:
            placement_reference: Released placement the employee record came from, e.g. PLC-903.
            employee_reference: StaffRecords employee record reference, e.g. EMP-4416.
            onboarding_status: onboarding_started or onboarding_cancelled.
            cancelled_reason: Why onboarding was cancelled; required with onboarding_cancelled.

        Returns:
            The placement with its employee reference, onboarding status and release acknowledgement, plus
            the updated withdrawal notice when one was cancelled.
        """
        if not _is_text(placement_reference) or not _is_text(employee_reference):
            return self._err(
                "invalid_argument",
                "placement_reference and employee_reference must be non-blank strings.",
                "employee_reference",
            )
        placement = self.config.placements.get(placement_reference)
        if placement is None:
            return self._err("not_found", f"No placement {placement_reference} exists.", "placement_reference")
        if onboarding_status not in ("onboarding_started", "onboarding_cancelled"):
            return self._err(
                "invalid_argument",
                "onboarding_status must be onboarding_started or onboarding_cancelled.",
                "onboarding_status",
            )
        if onboarding_status == "onboarding_started":
            if cancelled_reason is not None:
                return self._err(
                    "invalid_argument",
                    "cancelled_reason applies only to onboarding_cancelled.",
                    "cancelled_reason",
                )
            if placement.status == "void":
                return self._err(
                    "placement_void",
                    f"{placement_reference} is void; onboarding cannot be started from it.",
                    "placement_reference",
                )
            if placement.current_release_reference is None:
                return self._err(
                    "release_required",
                    f"{placement_reference} has not been released to StaffRecords; call release_placement first.",
                    "placement_reference",
                )
            if placement.employee_reference is not None:
                if placement.employee_reference == employee_reference and placement.onboarding_status == (
                    "onboarding_started"
                ):
                    if placement.current_release_acknowledged:
                        return {
                            "placement": self._serialize_placement(placement),
                            "withdrawal_notice": None,
                        }
                    candidate = self.config.model_copy(deep=True)
                    updated = candidate.placements[placement_reference].model_copy(deep=True)
                    updated.status = "onboarding_started"
                    updated.current_release_acknowledged = True
                    candidate.placements[placement_reference] = updated
                    release_ref = updated.current_release_reference
                    if release_ref is not None and release_ref in candidate.releases:
                        candidate.releases[release_ref] = candidate.releases[release_ref].model_copy(
                            update={"acknowledged_by_staff_records": True}
                        )
                    self.config = candidate
                    return {
                        "placement": self._serialize_placement(
                            self.config.placements[placement_reference]
                        ),
                        "withdrawal_notice": None,
                    }
                return self._err(
                    "employee_mismatch",
                    f"{placement_reference} already records employee "
                    f"{placement.employee_reference}; a different employee reference is refused.",
                    "employee_reference",
                )
            candidate = self.config.model_copy(deep=True)
            updated = candidate.placements[placement_reference].model_copy(deep=True)
            updated.status = "onboarding_started"
            updated.employee_reference = employee_reference
            updated.onboarding_status = "onboarding_started"
            updated.current_release_acknowledged = True
            candidate.placements[placement_reference] = updated
            release_ref = updated.current_release_reference
            if release_ref is not None and release_ref in candidate.releases:
                candidate.releases[release_ref] = candidate.releases[release_ref].model_copy(
                    update={"acknowledged_by_staff_records": True}
                )
            self.config = candidate
            return {
                "placement": self._serialize_placement(self.config.placements[placement_reference]),
                "withdrawal_notice": None,
            }
        if not _is_text(cancelled_reason):
            return self._err(
                "invalid_argument",
                "cancelled_reason is required when onboarding_status is onboarding_cancelled.",
                "cancelled_reason",
            )
        outstanding = [
            notice
            for notice in self.config.withdrawal_notices.values()
            if notice.placement_reference == placement_reference and notice.staff_records_status == "pending"
        ]
        outstanding.sort(key=lambda notice: (notice.noticed_at, notice.withdrawal_reference))
        if placement.status != "void" and not outstanding:
            return self._err(
                "no_withdrawal_outstanding",
                f"{placement_reference} is {placement.status} with no pending withdrawal notice; "
                "onboarding cannot be cancelled.",
                "placement_reference",
            )
        candidate = self.config.model_copy(deep=True)
        updated = candidate.placements[placement_reference].model_copy(deep=True)
        updated.onboarding_status = "onboarding_cancelled"
        updated.cancelled_reason = cancelled_reason
        updated.status = "void"
        candidate.placements[placement_reference] = updated
        notice_out = None
        if outstanding:
            target = outstanding[-1]
            cancelled_notice = candidate.withdrawal_notices[target.withdrawal_reference].model_copy(
                update={"staff_records_status": "cancelled"}
            )
            candidate.withdrawal_notices[target.withdrawal_reference] = cancelled_notice
            notice_out = cancelled_notice
        self.config = candidate
        return {
            "placement": self._serialize_placement(self.config.placements[placement_reference]),
            "withdrawal_notice": self._serialize_withdrawal(notice_out) if notice_out else None,
        }

    @tool
    def record_start_confirmation(
        self, placement_reference: str, employee_reference: str, started_on: str
    ) -> dict:
        """Record the employee's actual first day so the placement reaches started.

        The placement must be onboarding_started with the same employee reference, and started_on must be a
        local date on or after the agreed start date and not later than today.

        Args:
            placement_reference: Onboarding-started placement, e.g. PLC-903.
            employee_reference: StaffRecords employee record reference, e.g. EMP-4416.
            started_on: Local date YYYY-MM-DD the employee actually started, e.g. 2026-08-17.

        Returns:
            The placement with status started, its started_on, employee reference and current release.
        """
        if not _is_text(placement_reference) or not _is_text(employee_reference):
            return self._err(
                "invalid_argument",
                "placement_reference and employee_reference must be non-blank strings.",
                "employee_reference",
            )
        placement = self.config.placements.get(placement_reference)
        if placement is None:
            return self._err("not_found", f"No placement {placement_reference} exists.", "placement_reference")
        if placement.status == "void":
            return self._err(
                "invalid_state", f"{placement_reference} is void and cannot start.", "placement_reference"
            )
        if placement.status == "started":
            if placement.started_on == started_on and placement.employee_reference == employee_reference:
                return {"placement": self._serialize_placement(placement)}
            return self._err(
                "invalid_state",
                f"{placement_reference} is already started on {placement.started_on}.",
                "placement_reference",
            )
        if placement.status != "onboarding_started":
            return self._err(
                "invalid_state",
                f"{placement_reference} is not onboarding yet; record the employee record first.",
                "placement_reference",
            )
        if placement.employee_reference != employee_reference:
            return self._err(
                "employee_mismatch",
                f"{placement_reference} records employee {placement.employee_reference}, not "
                f"{employee_reference}.",
                "employee_reference",
            )
        try:
            started = _parse_calendar_date(started_on)
        except (TypeError, ValueError):
            return self._err(
                "invalid_argument", "started_on must be a calendar date in YYYY-MM-DD form.", "started_on"
            )
        if started < _parse_calendar_date(placement.start_date):
            return self._err(
                "start_in_past",
                f"started_on may not precede the agreed start date {placement.start_date}.",
                "started_on",
            )
        if started > self._today():
            return self._err(
                "invalid_argument",
                "started_on may not be later than today's America/Boise date.",
                "started_on",
            )
        candidate = self.config.model_copy(deep=True)
        updated = candidate.placements[placement_reference].model_copy(deep=True)
        updated.status = "started"
        updated.started_on = started_on
        candidate.placements[placement_reference] = updated
        self.config = candidate
        return {"placement": self._serialize_placement(self.config.placements[placement_reference])}

    # ------------------------------------------------------------------ reads
    @tool
    def get_offer(self, offer_reference: str) -> dict:
        """Read one offer of record by offer reference.

        Returns the stored status plus effective_status, which reports issued offers whose expiry date has
        passed as expired without persisting anything.

        Args:
            offer_reference: Offer reference, e.g. OFF-2071, from issue_offer or list_offers.

        Returns:
            The offer with current_terms, every version newest first, its response, withdrawal, placement
            reference and emitted candidate status notices.
        """
        if not _is_text(offer_reference):
            return self._err("invalid_argument", "offer_reference must be a non-blank string.", "offer_reference")
        offer = self.config.offers.get(offer_reference)
        if offer is None:
            return self._err("not_found", f"No offer {offer_reference} exists.", "offer_reference")
        result = self._serialize_offer(offer)
        result["versions"] = self._versions_public(offer)
        return result

    @tool
    def list_offers(
        self,
        application_reference: Optional[str] = None,
        candidate_reference: Optional[str] = None,
        requisition_reference: Optional[str] = None,
        status: Optional[str] = None,
        issued_on_from: Optional[str] = None,
        issued_on_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List offers newest first, filtered by application, candidate, requisition, status or issue window.

        Args:
            application_reference: Filter to one application, e.g. APP-3107.
            candidate_reference: Filter to one candidate reference.
            requisition_reference: Filter to one requisition, e.g. REQ-26-0142.
            status: issued, accepted, declined, withdrawn, voided, or expired for offers reading as expired.
            issued_on_from: Earliest local issue date YYYY-MM-DD to include.
            issued_on_to: Latest local issue date YYYY-MM-DD to include.
            page: 1-based page number; defaults to 1.
            page_size: Page size 1-100; defaults to 20.

        Returns:
            An offers array of summaries with status and placement_reference, and pagination
            {page, page_size, total, has_more}.
        """
        filters = (
            ("application_reference", application_reference),
            ("candidate_reference", candidate_reference),
            ("requisition_reference", requisition_reference),
            ("status", status),
            ("issued_on_from", issued_on_from),
            ("issued_on_to", issued_on_to),
        )
        for name, value in filters:
            if value is not None and not isinstance(value, str):
                return self._err("invalid_argument", f"{name} must be a string when supplied.", name)
        allowed = OFFER_STATUSES + ["expired"]
        if status is not None and status not in allowed:
            return self._err(
                "invalid_argument", f"status must be one of {', '.join(allowed)}.", "status"
            )
        bounds = {}
        for name, value in (("issued_on_from", issued_on_from), ("issued_on_to", issued_on_to)):
            if value is None:
                continue
            try:
                bounds[name] = _parse_calendar_date(value)
            except (TypeError, ValueError):
                return self._err(
                    "invalid_argument", f"{name} must be a calendar date in YYYY-MM-DD form.", name
                )
        if not _is_int(page) or page < 1:
            return self._err("invalid_argument", "page must be a positive integer.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return self._err(
                "invalid_argument", "page_size must be an integer between 1 and 100.", "page_size"
            )
        rows = []
        for offer in self.config.offers.values():
            effective = self._effective_status(offer)
            if application_reference is not None and offer.application_reference != application_reference:
                continue
            if candidate_reference is not None and offer.candidate_reference != candidate_reference:
                continue
            if requisition_reference is not None and offer.requisition_reference != requisition_reference:
                continue
            if status is not None and effective != status:
                continue
            issued_local = self._local_date(offer.issued_at)
            if "issued_on_from" in bounds and issued_local < bounds["issued_on_from"]:
                continue
            if "issued_on_to" in bounds and issued_local > bounds["issued_on_to"]:
                continue
            rows.append((offer.issued_at, offer.offer_reference, offer, effective))
        rows.sort(key=lambda row: (row[0], row[1]), reverse=True)
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        offers = []
        for _, _, offer, effective in window:
            current = self._current_version(offer)
            placement = self._placement_for_offer(offer.offer_reference)
            offers.append(
                {
                    "offer_reference": offer.offer_reference,
                    "application_reference": offer.application_reference,
                    "candidate_reference": offer.candidate_reference,
                    "requisition_reference": offer.requisition_reference,
                    "requisition_version": offer.requisition_version,
                    "employer_name": offer.employer_name,
                    "pay_rate": current.pay_rate,
                    "pay_unit": current.pay_unit,
                    "currency": current.currency,
                    "start_date": current.start_date,
                    "status": offer.status,
                    "effective_status": effective,
                    "issued_at": offer.issued_at,
                    "placement_reference": placement.placement_reference if placement else None,
                }
            )
        return {
            "offers": offers,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total": total,
                "has_more": start + page_size < total,
            },
        }

    @tool
    def get_placement(self, placement_reference: str) -> dict:
        """Read one placement of record with its releases, withdrawal notice and StaffRecords acknowledgement.

        Args:
            placement_reference: Placement reference, e.g. PLC-903, from record_offer_response or
                list_placements.

        Returns:
            The placement with carried terms and status, its releases newest first, the accepted offer
            summary and the withdrawal notice affecting it, if any.
        """
        if not _is_text(placement_reference):
            return self._err(
                "invalid_argument", "placement_reference must be a non-blank string.", "placement_reference"
            )
        placement = self.config.placements.get(placement_reference)
        if placement is None:
            return self._err("not_found", f"No placement {placement_reference} exists.", "placement_reference")
        offer = self.config.offers.get(placement.offer_reference)
        notice = self._withdrawal_for_placement(placement_reference)
        return {
            "placement": self._serialize_placement(placement),
            "releases": [
                self._serialize_release(release) for release in self._releases_for(placement_reference)
            ],
            "offer": {
                "offer_reference": offer.offer_reference,
                "status": offer.status,
                "effective_status": self._effective_status(offer),
                "current_version": offer.current_version,
            }
            if offer
            else None,
            "withdrawal_notice": self._serialize_withdrawal(notice) if notice else None,
        }

    @tool
    def list_placements(
        self,
        requisition_reference: Optional[str] = None,
        employer_reference: Optional[str] = None,
        status: Optional[str] = None,
        start_date_from: Optional[str] = None,
        start_date_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List placements newest first, filtered by requisition, employer, status or start-date window.

        Args:
            requisition_reference: Filter to one requisition, e.g. REQ-26-0142.
            employer_reference: Filter to one employer account reference.
            status: active, released, onboarding_started, started or void.
            start_date_from: Earliest current start date YYYY-MM-DD to include.
            start_date_to: Latest current start date YYYY-MM-DD to include.
            page: 1-based page number; defaults to 1.
            page_size: Page size 1-100; defaults to 20.

        Returns:
            A placements array of summaries carrying the identifiers peers cite, and pagination
            {page, page_size, total, has_more}.
        """
        for name, value in (
            ("requisition_reference", requisition_reference),
            ("employer_reference", employer_reference),
            ("status", status),
            ("start_date_from", start_date_from),
            ("start_date_to", start_date_to),
        ):
            if value is not None and not isinstance(value, str):
                return self._err("invalid_argument", f"{name} must be a string when supplied.", name)
        if status is not None and status not in PLACEMENT_STATUSES:
            return self._err(
                "invalid_argument",
                f"status must be one of {', '.join(PLACEMENT_STATUSES)}.",
                "status",
            )
        bounds = {}
        for name, value in (("start_date_from", start_date_from), ("start_date_to", start_date_to)):
            if value is None:
                continue
            try:
                bounds[name] = _parse_calendar_date(value)
            except (TypeError, ValueError):
                return self._err(
                    "invalid_argument", f"{name} must be a calendar date in YYYY-MM-DD form.", name
                )
        if not _is_int(page) or page < 1:
            return self._err("invalid_argument", "page must be a positive integer.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return self._err(
                "invalid_argument", "page_size must be an integer between 1 and 100.", "page_size"
            )
        rows = []
        for placement in self.config.placements.values():
            if requisition_reference is not None and placement.requisition_reference != requisition_reference:
                continue
            if employer_reference is not None and placement.employer_reference != employer_reference:
                continue
            if status is not None and placement.status != status:
                continue
            start_date = _parse_calendar_date(placement.start_date)
            if "start_date_from" in bounds and start_date < bounds["start_date_from"]:
                continue
            if "start_date_to" in bounds and start_date > bounds["start_date_to"]:
                continue
            rows.append((placement.created_at, placement.placement_reference, placement))
        rows.sort(key=lambda row: (row[0], row[1]), reverse=True)
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        placements = []
        for _, _, placement in window:
            placements.append(
                {
                    "placement_reference": placement.placement_reference,
                    "offer_reference": placement.offer_reference,
                    "application_reference": placement.application_reference,
                    "candidate_reference": placement.candidate_reference,
                    "requisition_reference": placement.requisition_reference,
                    "requisition_version": placement.requisition_version,
                    "employer_name": placement.employer_name,
                    "start_date": placement.start_date,
                    "pay_rate": placement.pay_rate,
                    "pay_unit": placement.pay_unit,
                    "currency": placement.currency,
                    "shift": placement.shift.model_dump(),
                    "status": placement.status,
                    "employee_reference": placement.employee_reference,
                    "current_release_reference": placement.current_release_reference,
                }
            )
        return {
            "placements": placements,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total": total,
                "has_more": start + page_size < total,
            },
        }

    @tool
    def get_application_case(self, application_reference: str) -> dict:
        """Read everything this desk holds for one application: decisions, notices, offers and placements.

        The requisition snapshot includes its employer reference and full requirement list. An unknown
        application returns an empty case with the reference echoed rather than a refusal.

        Args:
            application_reference: Application reference, e.g. APP-3107, from the panel decision or
                ApplicationDesk.

        Returns:
            The case with candidate, requisition snapshot(s), panel_decisions, application_status_notices,
            offer summaries, placement summaries and candidate status notices newest last.
        """
        if not _is_text(application_reference):
            return self._err(
                "invalid_argument", "application_reference must be a non-blank string.", "application_reference"
            )
        decisions = self._decisions_for(application_reference)
        offers = [
            offer
            for offer in self.config.offers.values()
            if offer.application_reference == application_reference
        ]
        offers.sort(key=lambda offer: (offer.issued_at, offer.offer_reference))
        placements = [
            placement
            for placement in self.config.placements.values()
            if placement.application_reference == application_reference
        ]
        placements.sort(key=lambda placement: (placement.created_at, placement.placement_reference))
        candidate_reference = None
        candidate_full_name = None
        requisition_reference = None
        requisition_version = None
        for decision in decisions:
            candidate_reference = decision.candidate_reference
            candidate_full_name = decision.candidate_full_name
            requisition_reference = decision.requisition_reference
            requisition_version = decision.requisition_version
        for offer in offers:
            candidate_reference = offer.candidate_reference
            requisition_reference = offer.requisition_reference
            requisition_version = offer.requisition_version
        snapshot = None
        if requisition_reference is not None and requisition_version is not None:
            stored = self._snapshot(requisition_reference, requisition_version)
            if stored is not None:
                snapshot = {
                    "requisition_reference": stored.requisition_reference,
                    "version": stored.version,
                    "employer_reference": stored.employer_reference,
                    "employer_name": stored.employer_name,
                    "job_title": stored.job_title,
                    "work_location": stored.work_location,
                    "shift": stored.shift.model_dump(),
                    "pay_min_hourly": stored.pay_min_hourly,
                    "pay_max_hourly": stored.pay_max_hourly,
                    "pay_unit": stored.pay_unit,
                    "currency": stored.currency,
                    "requirements": [item.model_dump() for item in stored.requirements],
                    "target_start_date": stored.target_start_date,
                    "application_close_date": stored.application_close_date,
                }
        return {
            "application_reference": application_reference,
            "candidate_reference": candidate_reference,
            "candidate_full_name": candidate_full_name,
            "requisition_reference": requisition_reference,
            "requisition_version": requisition_version,
            "requisition_snapshot": snapshot,
            "panel_decisions": [
                {
                    "decision_reference": decision.decision_reference,
                    "decision_code": decision.decision_code,
                    "shortlist_reference": decision.shortlist_reference,
                    "requisition_version": decision.requisition_version,
                    "status": decision.status,
                    "decision_note": decision.decision_note,
                    "decided_at": decision.decided_at,
                }
                for decision in decisions
            ],
            "application_status_notices": [
                self._serialize_application_notice(notice)
                for notice in self._application_notices(application_reference)
            ],
            "offers": [
                {
                    "offer_reference": offer.offer_reference,
                    "status": offer.status,
                    "effective_status": self._effective_status(offer),
                    "pay_rate": self._current_version(offer).pay_rate,
                    "pay_unit": self._current_version(offer).pay_unit,
                    "currency": self._current_version(offer).currency,
                    "start_date": self._current_version(offer).start_date,
                    "current_version": offer.current_version,
                    "withdrawal_reference": offer.withdrawal.withdrawal_reference
                    if offer.withdrawal
                    else None,
                }
                for offer in offers
            ],
            "placements": [
                {
                    "placement_reference": placement.placement_reference,
                    "offer_reference": placement.offer_reference,
                    "status": placement.status,
                    "start_date": placement.start_date,
                    "employee_reference": placement.employee_reference,
                    "onboarding_status": placement.onboarding_status,
                    "current_release_reference": placement.current_release_reference,
                }
                for placement in placements
            ],
            "candidate_status_notices": [
                self._candidate_notice_public(notice)
                for notice in self._notices_for(application_reference)
            ],
        }

    @tool
    def get_reference_data(self) -> dict:
        """Read the closed code catalogues this desk accepts.

        Returns:
            offer_statuses, placement_statuses, decision_codes, withdrawal_and_void_reasons,
            pre_start_condition_codes with labels and evidence, pay_units, currencies, response_channels,
            candidate_status_labels and offer_expiry_policy.
        """
        return {
            "offer_statuses": OFFER_STATUSES + ["expired"],
            "placement_statuses": list(PLACEMENT_STATUSES),
            "decision_codes": list(DECISION_CODES),
            "withdrawal_and_void_reasons": list(WITHDRAWAL_REASONS) + ["duplicate_offer"],
            "pre_start_condition_codes": [
                {"code": code, **PRE_START_CATALOG[code]} for code in PRE_START_ORDER
            ],
            "requirement_codes": list(REQUIREMENT_CODES),
            "pay_units": list(PAY_UNITS),
            "currencies": [CURRENCY],
            "response_channels": list(RESPONSE_CHANNELS),
            "candidate_status_labels": list(CANDIDATE_STATUS_LABELS),
            "offer_expiry_policy": EXPIRY_POLICY,
        }


TOOL_CLASS = PlacementDesk
