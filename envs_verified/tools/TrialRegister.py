"""TrialRegister: read-only FHIR-shaped participant-status ledger for RIDGE-204 at site LV-018.

Owns the authoritative participant status (ELIGIBLE / WITHDRAWN / PENDING_VERIFICATION)
and FUP-M3 visit facts for the fictional Lakeview Clinical Research Unit. The member
never calculates indicators, never edits visits or statuses and never writes to another
system: every public tool is a search or read.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

STUDY_IDENTIFIER_SYSTEM = "urn:clinicTrialOps:study"
PARTICIPANT_IDENTIFIER_SYSTEM = "urn:clinicTrialOps:ridge-204:participant"

ParticipantStatus = Literal["ELIGIBLE", "WITHDRAWN", "PENDING_VERIFICATION"]
VisitStatus = Literal["scheduled", "completed", "cancelled"]
VisitCode = Literal["FUP-M3"]
CancelReasonText = Literal[
    "PARTICIPANT_UNAVAILABLE", "INTERCURRENT_ILLNESS", "SCHEDULING_ERROR"
]

PARTICIPANT_STATUSES: Tuple[str, ...] = ("ELIGIBLE", "WITHDRAWN", "PENDING_VERIFICATION")
VISIT_STATUSES: Tuple[str, ...] = ("scheduled", "completed", "cancelled")
VISIT_CODES: Tuple[str, ...] = ("FUP-M3",)
CANCEL_REASONS: Tuple[str, ...] = (
    "PARTICIPANT_UNAVAILABLE",
    "INTERCURRENT_ILLNESS",
    "SCHEDULING_ERROR",
)

# ---------------------------------------------------------------------------
# small time / value helpers (no wall clock, no tz database dependency)
# ---------------------------------------------------------------------------


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _chicago_offset(day: date) -> int:
    """UTC offset in whole hours for America/Chicago (US DST rules, 2007 onward)."""
    year = day.year
    march_first = date(year, 3, 1)
    second_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7 + 7)
    november_first = date(year, 11, 1)
    first_sunday_november = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    return -5 if second_sunday_march <= day < first_sunday_november else -6


def _local_bound(day: date, end_of_day: bool) -> datetime:
    tz = timezone(timedelta(hours=_chicago_offset(day)))
    return datetime.combine(day, time.max if end_of_day else time.min, tzinfo=tz)


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(
            tzinfo=timezone(timedelta(hours=_chicago_offset(parsed.date())))
        )
    return parsed


def _reference_id(reference: object, resource_type: str) -> str:
    if not isinstance(reference, str):
        return ""
    prefix = resource_type + "/"
    return reference[len(prefix):] if reference.startswith(prefix) else ""


def _url_value(value: str) -> str:
    return value.replace(" ", "%20")


def _self_url(base: str, params: List[Tuple[str, str]]) -> str:
    if not params:
        return base
    return base + "?" + "&".join(f"{key}={_url_value(val)}" for key, val in params)


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class Reference(BaseModel):
    reference: str = Field(description="FHIR reference string, e.g. ResearchStudy/RIDGE-204.")


class Sponsor(BaseModel):
    display: str = Field(description="Sponsor institution display name.")


class SiteAddress(BaseModel):
    city: str = Field(description="City of the site.")
    state: str = Field(description="Two-letter state code.")
    country: str = Field(description="Two-letter country code.")


class Site(BaseModel):
    site_key: str = Field(description="Site identifier, LV-018.")
    name: str = Field(description="Site name, Lakeview Clinical Research Unit.")
    address: SiteAddress = Field(description="Site postal address.")
    timezone: str = Field(description="IANA time zone used to site date-only bounds.")


class ReportingPeriod(BaseModel):
    period_key: str = Field(description="Reporting period key, 2026-M07.")
    start_date: str = Field(description="Inclusive local calendar start date.")
    end_date: str = Field(description="Inclusive local calendar end date.")
    label: str = Field(description="Human label for the reporting period.")
    timezone: str = Field(description="Zone in which the calendar window is interpreted.")


class Study(BaseModel):
    study_key: str = Field(description="Business identifier RIDGE-204.")
    id: str = Field(description="FHIR resource id of the study.")
    title: str = Field(description="Study title.")
    status: Literal["active"] = Field(description="ResearchStudy.status.")
    sponsor: Sponsor = Field(description="Fictional sponsor institution.")
    sites: List[Site] = Field(description="Ordered site list; contains LV-018 only.")
    reporting_periods: List[ReportingPeriod] = Field(
        description="Local reporting periods, including 2026-M07."
    )


class HumanName(BaseModel):
    use: str = Field(description="FHIR name use, e.g. official.")
    given: List[str] = Field(description="Given names.")
    family: str = Field(description="Family name.")
    text: str = Field(description="Display text; not unique inside the site.")


class Patient(BaseModel):
    patient_id: str = Field(description="FHIR Patient resource id, e.g. pt-018-047.")
    name: List[HumanName] = Field(description="FHIR HumanName list carrying display text.")
    managing_organization: Reference = Field(description="Organization/LV-018 reference.")


class Participant(BaseModel):
    participant_key: str = Field(description="Opaque business identifier, e.g. R204-018-047.")
    id: str = Field(description="FHIR ResearchSubject resource id, e.g. rs-018-047.")
    status: ParticipantStatus = Field(description="Authoritative participant status.")
    status_effective_at: str = Field(description="Instant the current status took effect.")
    enrollment_date: str = Field(description="Calendar date the participant enrolled.")
    assigned_arm: Optional[str] = Field(default=None, description="Arm label, omitted when unassigned.")
    study_reference: Reference = Field(description="ResearchStudy/RIDGE-204 reference.")
    individual_reference: Reference = Field(description="Patient reference resolved by _include.")
    site_key: str = Field(description="Site scope of the participant, LV-018.")
    meta_version_id: str = Field(description="meta.versionId; unchanged by the reporting pack.")
    meta_last_updated: str = Field(description="meta.lastUpdated UTC instant.")


class CancelationReason(BaseModel):
    text: CancelReasonText = Field(description="Closed local cancellation reason.")


class Visit(BaseModel):
    visit_id: str = Field(description="FHIR Appointment resource id, e.g. ap-018-047-m3.")
    participant_key: str = Field(description="Exact participant key the visit belongs to.")
    participant_reference: Reference = Field(description="Appointment participant actor reference.")
    study_key: str = Field(description="Study scope, RIDGE-204.")
    site_key: str = Field(description="Site scope, LV-018.")
    visit_code: VisitCode = Field(description="Visit taxonomy code, closed to FUP-M3.")
    scheduled_start: str = Field(description="Scheduled start instant with local offset.")
    scheduled_end: str = Field(description="Scheduled end instant with local offset.")
    actual_start: Optional[str] = Field(default=None, description="Actual start; completed visits only.")
    visit_status: VisitStatus = Field(description="scheduled | completed | cancelled.")
    cancellation_reason: Optional[CancelationReason] = Field(
        default=None, description="Present only for cancelled visits."
    )
    meta_version_id: str = Field(description="meta.versionId; unchanged by the reporting pack.")
    meta_last_updated: str = Field(description="meta.lastUpdated UTC instant.")


class StatusHistoryEntry(BaseModel):
    participant_key: str = Field(description="Exact participant key the transition belongs to.")
    changed_at: str = Field(description="Instant of the transition, never after opening.")
    from_status: Optional[ParticipantStatus] = Field(
        default=None, description="Status before the transition; null on enrollment."
    )
    to_status: ParticipantStatus = Field(description="Status after the transition.")
    reason: str = Field(description="Short reason recorded by the source system.")
    recorded_by: str = Field(description="Source-system or coordinator label that recorded it.")


# ---------------------------------------------------------------------------
# opening fixtures (2026-07-20T14:00:00Z = 09:00 CDT Monday 20 July 2026)
# ---------------------------------------------------------------------------


def _seed_studies() -> Dict[str, Study]:
    study = Study(
        study_key="RIDGE-204",
        id="RIDGE-204",
        title="RIDGE-204 Adjuvant Therapy Follow-up",
        status="active",
        sponsor=Sponsor(display="Wexford Cancer Institute"),
        sites=[
            Site(
                site_key="LV-018",
                name="Lakeview Clinical Research Unit",
                address=SiteAddress(city="Naperville", state="IL", country="US"),
                timezone="America/Chicago",
            )
        ],
        reporting_periods=[
            ReportingPeriod(
                period_key="2026-M07",
                start_date="2026-07-01",
                end_date="2026-07-31",
                label="Month 3 follow-up",
                timezone="America/Chicago",
            )
        ],
    )
    return {"RIDGE-204": study}


def _seed_patients() -> Dict[str, Patient]:
    rows = [
        ("pt-018-047", "Jordan", "Vale"),
        ("pt-018-033", "Amara", "Nwosu"),
        ("pt-018-056", "Dmitri", "Sokolov"),
        ("pt-018-049", "Marcus", "Bell"),
        ("pt-018-052", "Jordan", "Vale"),
        ("pt-018-060", "Hana", "Kimura"),
        ("pt-018-041", "Priya", "Raman"),
    ]
    return {
        patient_id: Patient(
            patient_id=patient_id,
            name=[
                HumanName(
                    use="official",
                    given=[given],
                    family=family,
                    text=f"{given} {family}",
                )
            ],
            managing_organization=Reference(reference="Organization/LV-018"),
        )
        for patient_id, given, family in rows
    }


def _seed_participants() -> Dict[str, Participant]:
    rows = [
        # key, resource id, status, status_effective_at, enrolled, arm, patient, version, lastUpdated
        ("R204-018-047", "rs-018-047", "ELIGIBLE", "2026-06-02T09:10:00-05:00", "2026-04-14", "ARM-B", "pt-018-047", "3", "2026-07-14T14:12:00.000Z"),
        ("R204-018-033", "rs-018-033", "ELIGIBLE", "2026-05-11T10:20:00-05:00", "2026-04-02", "ARM-A", "pt-018-033", "2", "2026-07-07T15:25:00.000Z"),
        ("R204-018-056", "rs-018-056", "ELIGIBLE", "2026-05-19T08:45:00-05:00", "2026-04-08", "ARM-B", "pt-018-056", "3", "2026-07-09T18:20:00.000Z"),
        ("R204-018-049", "rs-018-049", "ELIGIBLE", "2026-06-15T11:30:00-05:00", "2026-05-06", "ARM-A", "pt-018-049", "2", "2026-07-13T16:05:00.000Z"),
        ("R204-018-052", "rs-018-052", "PENDING_VERIFICATION", "2026-07-06T13:15:00-05:00", "2026-06-22", None, "pt-018-052", "2", "2026-07-06T18:15:00.000Z"),
        ("R204-018-060", "rs-018-060", "PENDING_VERIFICATION", "2026-07-08T09:05:00-05:00", "2026-05-27", None, "pt-018-060", "2", "2026-07-08T14:05:00.000Z"),
        ("R204-018-041", "rs-018-041", "WITHDRAWN", "2026-06-18T15:40:00-05:00", "2026-04-02", "ARM-B", "pt-018-041", "4", "2026-06-18T20:40:00.000Z"),
    ]
    return {
        key: Participant(
            participant_key=key,
            id=resource_id,
            status=status,
            status_effective_at=effective_at,
            enrollment_date=enrolled,
            assigned_arm=arm,
            study_reference=Reference(reference="ResearchStudy/RIDGE-204"),
            individual_reference=Reference(reference=f"Patient/{patient_id}"),
            site_key="LV-018",
            meta_version_id=version,
            meta_last_updated=last_updated,
        )
        for (key, resource_id, status, effective_at, enrolled, arm, patient_id, version, last_updated) in rows
    }


def _seed_visits() -> Dict[str, Visit]:
    rows = [
        # id, participant, patient, code, status, start, end, actual, reason, version, lastUpdated
        ("ap-018-047-m3", "R204-018-047", "pt-018-047", "completed", "2026-07-14T08:45:00-05:00", "2026-07-14T09:45:00-05:00", "2026-07-14T08:52:00-05:00", None, "2", "2026-07-14T14:12:00.000Z"),
        ("ap-018-033-m3", "R204-018-033", "pt-018-033", "completed", "2026-07-07T10:15:00-05:00", "2026-07-07T11:15:00-05:00", "2026-07-07T10:22:00-05:00", None, "2", "2026-07-07T15:25:00.000Z"),
        ("ap-018-056-m3", "R204-018-056", "pt-018-056", "cancelled", "2026-07-09T13:00:00-05:00", "2026-07-09T14:00:00-05:00", None, "PARTICIPANT_UNAVAILABLE", "3", "2026-07-09T18:20:00.000Z"),
        ("ap-018-049-m3", "R204-018-049", "pt-018-049", "scheduled", "2026-07-27T09:30:00-05:00", "2026-07-27T10:30:00-05:00", None, None, "1", "2026-07-13T16:05:00.000Z"),
        ("ap-018-052-m3", "R204-018-052", "pt-018-052", "scheduled", "2026-07-28T11:00:00-05:00", "2026-07-28T12:00:00-05:00", None, None, "1", "2026-07-06T18:15:00.000Z"),
        ("ap-018-060-m3", "R204-018-060", "pt-018-060", "completed", "2026-07-06T14:00:00-05:00", "2026-07-06T15:00:00-05:00", "2026-07-06T14:05:00-05:00", None, "2", "2026-07-06T19:10:00.000Z"),
        ("ap-018-041-m3", "R204-018-041", "pt-018-041", "cancelled", "2026-07-02T09:00:00-05:00", "2026-07-02T10:00:00-05:00", None, "PARTICIPANT_UNAVAILABLE", "2", "2026-06-18T20:40:00.000Z"),
    ]
    return {
        visit_id: Visit(
            visit_id=visit_id,
            participant_key=participant_key,
            participant_reference=Reference(reference=f"Patient/{patient_id}"),
            study_key="RIDGE-204",
            site_key="LV-018",
            visit_code="FUP-M3",
            scheduled_start=start,
            scheduled_end=end,
            actual_start=actual_start,
            visit_status=visit_status,
            cancellation_reason=(
                CancelationReason(text=reason) if reason is not None else None
            ),
            meta_version_id=version,
            meta_last_updated=last_updated,
        )
        for (
            visit_id,
            participant_key,
            patient_id,
            visit_status,
            start,
            end,
            actual_start,
            reason,
            version,
            last_updated,
        ) in rows
    }


def _seed_status_history() -> Dict[str, StatusHistoryEntry]:
    rows = [
        # history id, participant, changed_at, from, to, reason, recorded_by
        ("sh-018-047-1", "R204-018-047", "2026-04-14T09:00:00-05:00", None, "PENDING_VERIFICATION", "screening record created at LV-018", "CTMS enrollment"),
        ("sh-018-047-2", "R204-018-047", "2026-06-02T09:10:00-05:00", "PENDING_VERIFICATION", "ELIGIBLE", "eligibility verification completed", "site research coordinator"),
        ("sh-018-033-1", "R204-018-033", "2026-04-02T09:40:00-05:00", None, "PENDING_VERIFICATION", "screening record created at LV-018", "CTMS enrollment"),
        ("sh-018-033-2", "R204-018-033", "2026-05-11T10:20:00-05:00", "PENDING_VERIFICATION", "ELIGIBLE", "eligibility verification completed", "site research coordinator"),
        ("sh-018-056-1", "R204-018-056", "2026-04-08T11:15:00-05:00", None, "PENDING_VERIFICATION", "screening record created at LV-018", "CTMS enrollment"),
        ("sh-018-056-2", "R204-018-056", "2026-05-19T08:45:00-05:00", "PENDING_VERIFICATION", "ELIGIBLE", "eligibility verification completed", "site research coordinator"),
        ("sh-018-049-1", "R204-018-049", "2026-05-06T13:30:00-05:00", None, "PENDING_VERIFICATION", "screening record created at LV-018", "CTMS enrollment"),
        ("sh-018-049-2", "R204-018-049", "2026-06-15T11:30:00-05:00", "PENDING_VERIFICATION", "ELIGIBLE", "eligibility verification completed", "site research coordinator"),
        ("sh-018-052-1", "R204-018-052", "2026-06-22T10:05:00-05:00", None, "PENDING_VERIFICATION", "screening record created at LV-018", "CTMS enrollment"),
        ("sh-018-052-2", "R204-018-052", "2026-07-06T13:15:00-05:00", "ELIGIBLE", "PENDING_VERIFICATION", "source document discrepancy reopened verification", "site research coordinator"),
        ("sh-018-060-1", "R204-018-060", "2026-05-27T09:25:00-05:00", None, "ELIGIBLE", "enrollment verified against source records", "site research coordinator"),
        ("sh-018-060-2", "R204-018-060", "2026-07-08T09:05:00-05:00", "ELIGIBLE", "PENDING_VERIFICATION", "consent re-verification pending", "site research coordinator"),
        ("sh-018-041-1", "R204-018-041", "2026-04-02T10:05:00-05:00", None, "ELIGIBLE", "enrollment", "CTMS enrollment"),
        ("sh-018-041-2", "R204-018-041", "2026-06-18T15:40:00-05:00", "ELIGIBLE", "WITHDRAWN", "participant withdrew consent", "site research coordinator"),
    ]
    return {
        history_id: StatusHistoryEntry(
            participant_key=participant_key,
            changed_at=changed_at,
            from_status=from_status,
            to_status=to_status,
            reason=reason,
            recorded_by=recorded_by,
        )
        for (
            history_id,
            participant_key,
            changed_at,
            from_status,
            to_status,
            reason,
            recorded_by,
        ) in rows
    }


class TrialRegisterState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Shared opening instant, 2026-07-20T14:00:00Z (09:00 CDT).",
    )
    studies: Dict[str, Study] = Field(default_factory=_seed_studies)
    patients: Dict[str, Patient] = Field(default_factory=_seed_patients)
    participants: Dict[str, Participant] = Field(default_factory=_seed_participants)
    visits: Dict[str, Visit] = Field(default_factory=_seed_visits)
    status_history: Dict[str, StatusHistoryEntry] = Field(default_factory=_seed_status_history)


DATABASE_SCHEMA = [
    Reference,
    Sponsor,
    SiteAddress,
    Site,
    ReportingPeriod,
    Study,
    HumanName,
    Patient,
    Participant,
    CancelationReason,
    Visit,
    StatusHistoryEntry,
    TrialRegisterState,
]

AUTHORING_POLICY = {
    "seed": [
        "/studies",
        "/patients",
        "/participants",
        "/visits",
        "/status_history",
    ],
    "advance": [],
    "protected": [
        "/studies/*/study_key",
        "/studies/*/id",
        "/patients/*/patient_id",
        "/participants/*/participant_key",
        "/participants/*/id",
        "/visits/*/visit_id",
        "/visits/*/participant_key",
    ],
    "collections": {
        "/studies": {"key": "study_key"},
        "/patients": {"key": "patient_id"},
        "/participants": {"key": "participant_key"},
        "/visits": {"key": "visit_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants only: links, visit facts and committed status history."""
    studies = after.get("studies") or {}
    patients = after.get("patients") or {}
    participants = after.get("participants") or {}
    visits = after.get("visits") or {}
    history = after.get("status_history") or {}

    site_index: Dict[str, List[str]] = {}
    for study_key, study in studies.items():
        if study.get("study_key") != study_key:
            raise ValueError(
                f"Study row {study_key}: study_key field must equal the collection key; "
                f"accepted value {study_key!r}, received {study.get('study_key')!r}"
            )
        site_index[study_key] = [str(s.get("site_key")) for s in (study.get("sites") or [])]

    participant_study: Dict[str, str] = {}
    for participant_key, participant in participants.items():
        if participant.get("participant_key") != participant_key:
            raise ValueError(
                f"Participant row {participant_key}: participant_key field must equal the collection key; "
                f"accepted value {participant_key!r}, received {participant.get('participant_key')!r}"
            )
        study_ref = (participant.get("study_reference") or {}).get("reference")
        study_key = _reference_id(study_ref, "ResearchStudy")
        if study_key not in studies:
            raise ValueError(
                f"Participant {participant_key}: study_reference {study_ref!r} does not resolve; "
                f"accepted references are 'ResearchStudy/<study_key>' for {sorted(studies)}"
            )
        known_sites = site_index.get(study_key, [])
        if participant.get("site_key") not in known_sites:
            raise ValueError(
                f"Participant {participant_key}: site_key {participant.get('site_key')!r} is not a site of "
                f"{study_key}; accepted site keys are {known_sites}"
            )
        individual_ref = (participant.get("individual_reference") or {}).get("reference")
        patient_id = _reference_id(individual_ref, "Patient")
        if patient_id not in patients:
            raise ValueError(
                f"Participant {participant_key}: individual_reference {individual_ref!r} does not resolve; "
                f"accepted references are 'Patient/<patient_id>' for {sorted(patients)}"
            )
        if participant.get("status") not in PARTICIPANT_STATUSES:
            raise ValueError(
                f"Participant {participant_key}: status {participant.get('status')!r} is not one of "
                f"{list(PARTICIPANT_STATUSES)}"
            )
        participant_study[participant_key] = study_key

    for visit_id, visit in visits.items():
        if visit.get("visit_id") != visit_id:
            raise ValueError(
                f"Visit row {visit_id}: visit_id field must equal the collection key; "
                f"accepted value {visit_id!r}, received {visit.get('visit_id')!r}"
            )
        participant_key = visit.get("participant_key")
        if participant_key not in participants:
            raise ValueError(
                f"Visit {visit_id}: participant_key {participant_key!r} does not resolve; "
                f"accepted keys are {sorted(participants)}"
            )
        owner = participants[participant_key]
        if (
            visit.get("study_key") != participant_study.get(participant_key)
            or visit.get("site_key") != owner.get("site_key")
        ):
            raise ValueError(
                f"Visit {visit_id}: scope {visit.get('study_key')!r}/{visit.get('site_key')!r} does not match "
                f"participant {participant_key} scope "
                f"{participant_study.get(participant_key)!r}/{owner.get('site_key')!r}"
            )
        if visit.get("visit_code") not in VISIT_CODES:
            raise ValueError(
                f"Visit {visit_id}: visit_code {visit.get('visit_code')!r} is not one of {list(VISIT_CODES)}"
            )
        status = visit.get("visit_status")
        if status not in VISIT_STATUSES:
            raise ValueError(
                f"Visit {visit_id}: visit_status {status!r} is not one of {list(VISIT_STATUSES)}"
            )
        actual_start = visit.get("actual_start")
        reason = visit.get("cancellation_reason")
        if status == "completed" and not actual_start:
            raise ValueError(
                f"Visit {visit_id}: visit_status 'completed' requires actual_start "
                f"(accepted e.g. '2026-07-14T08:52:00-05:00'), received {actual_start!r}"
            )
        if status != "completed" and actual_start:
            raise ValueError(
                f"Visit {visit_id}: visit_status {status!r} must omit actual_start; "
                f"accepted actual_start is null for scheduled and cancelled visits"
            )
        if status == "cancelled":
            reason_text = (reason or {}).get("text")
            if reason_text not in CANCEL_REASONS:
                raise ValueError(
                    f"Visit {visit_id}: cancelled visits require cancellation_reason.text in "
                    f"{list(CANCEL_REASONS)}, received {reason_text!r}"
                )
        elif reason:
            raise ValueError(
                f"Visit {visit_id}: visit_status {status!r} must omit cancellation_reason; "
                f"only cancelled visits carry one"
            )

    opening = _parse_instant(after.get("current_time"))
    for history_id, entry in history.items():
        participant_key = entry.get("participant_key")
        if participant_key not in participants:
            raise ValueError(
                f"Status history {history_id}: participant_key {participant_key!r} does not resolve; "
                f"accepted keys are {sorted(participants)}"
            )
        if entry.get("to_status") not in PARTICIPANT_STATUSES:
            raise ValueError(
                f"Status history {history_id}: to_status {entry.get('to_status')!r} is not one of "
                f"{list(PARTICIPANT_STATUSES)}"
            )
        from_status = entry.get("from_status")
        if from_status is not None and from_status not in PARTICIPANT_STATUSES:
            raise ValueError(
                f"Status history {history_id}: from_status {from_status!r} must be null or one of "
                f"{list(PARTICIPANT_STATUSES)}"
            )
        changed_at = _parse_instant(entry.get("changed_at"))
        if changed_at is None:
            raise ValueError(
                f"Status history {history_id}: changed_at {entry.get('changed_at')!r} is not a parseable instant "
                f"(accepted e.g. '2026-06-18T15:40:00-05:00')"
            )
        if opening is not None and changed_at > opening:
            raise ValueError(
                f"Status history {history_id}: changed_at {entry.get('changed_at')!r} is later than current_time "
                f"{after.get('current_time')!r}; the reporting pack records no status transition"
            )

    if mode != "seed":
        before_history = before.get("status_history") or {}
        for history_id, prior in before_history.items():
            current = history.get(history_id)
            if current is not None and current != prior:
                raise ValueError(
                    f"Status history {history_id}: committed transition cannot be rewritten; "
                    f"accepted values are the recorded {prior!r}"
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class TrialRegister:
    """Read-only, FHIR-shaped participant-status ledger for RIDGE-204 at LV-018.

    Observable: the study record with its LV-018 site and 2026-M07 reporting window,
    participant status records (ELIGIBLE / WITHDRAWN / PENDING_VERIFICATION) with
    version evidence, FUP-M3 visit facts and dated status history. It never computes the
    follow-up indicator, never edits a status or visit, and never writes to another
    member, so its records and versions stay fixed for the whole reporting pack.
    """

    def __init__(self, config: dict):
        self.config = TrialRegisterState(**config)

    # -- internal helpers ---------------------------------------------------

    def _timestamp(self) -> str:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return self.config.current_time
        utc = parsed.astimezone(timezone.utc)
        return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"

    def _bad_request(self, code: str, diagnostics: str, status: int = 400) -> dict:
        return {
            "resourceType": "OperationOutcome",
            "status": status,
            "issue": [{"severity": "error", "code": code, "diagnostics": diagnostics}],
        }

    def _paging(self, count: object, offset: object):
        if not _is_int(count) or not (1 <= int(count) <= 100):
            return (
                None,
                None,
                self._bad_request(
                    "value", "Invalid value for _count: must be an integer between 1 and 100"
                ),
            )
        if not _is_int(offset) or int(offset) < 0:
            return (
                None,
                None,
                self._bad_request(
                    "value",
                    "Invalid value for _offset: must be an integer greater than or equal to 0",
                ),
            )
        return int(count), int(offset), None

    def _require_scope(self, study: object, site: object) -> Optional[dict]:
        for name, value in (("study", study), ("site", site)):
            if value is None:
                return self._bad_request(
                    "required", f"Missing required parameter {name}: the scope parameter is required"
                )
            if not isinstance(value, str):
                return self._bad_request(
                    "value", f"Invalid value for {name}: expected the site's {name} key as a string"
                )
        return None

    def _status_values(self, status: object, allowed: Tuple[str, ...], field: str):
        if status is None:
            return None, None
        if isinstance(status, str) or not isinstance(status, list):
            return (
                None,
                self._bad_request(
                    "value",
                    f"Invalid value for {field}: expected an array of status codes, each one of "
                    f"{', '.join(allowed)}",
                ),
            )
        codes: List[str] = []
        for item in status:
            if not isinstance(item, str) or item not in allowed:
                return (
                    None,
                    self._bad_request(
                        "value",
                        f"Invalid value for {field}: each value must be one of {', '.join(allowed)}",
                    ),
                )
            if item not in codes:
                codes.append(item)
        return codes, None

    def _make_bundle(
        self,
        base: str,
        params: List[Tuple[str, str]],
        total: int,
        count: int,
        offset: int,
        entries: List[dict],
    ) -> dict:
        links = [{"relation": "self", "url": _self_url(base, params)}]
        if offset + count < total:
            links.append(
                {
                    "relation": "next",
                    "url": _self_url(base, params + [("_offset", str(offset + count))]),
                }
            )
        return {
            "resourceType": "Bundle",
            "type": "searchset",
            "timestamp": self._timestamp(),
            "total": total,
            "link": links,
            "entry": entries,
        }

    def _patient_for(self, participant: Participant) -> Optional[Patient]:
        patient_id = _reference_id(participant.individual_reference.reference, "Patient")
        return self.config.patients.get(patient_id)

    def _display_name(self, participant: Participant) -> str:
        patient = self._patient_for(participant)
        if patient is None or not patient.name:
            return ""
        return patient.name[0].text

    def _participant_study_key(self, participant: Participant) -> str:
        return _reference_id(participant.study_reference.reference, "ResearchStudy")

    def _participant_resource(self, participant: Participant) -> dict:
        resource = {
            "resourceType": "ResearchSubject",
            "id": participant.id,
            "identifier": [
                {"system": PARTICIPANT_IDENTIFIER_SYSTEM, "value": participant.participant_key}
            ],
            "status": participant.status,
            "study": {"reference": participant.study_reference.reference},
            "individual": {"reference": participant.individual_reference.reference},
            "siteKey": participant.site_key,
            "statusEffectiveAt": participant.status_effective_at,
            "enrollmentDate": participant.enrollment_date,
        }
        if participant.assigned_arm is not None:
            resource["assignedArm"] = participant.assigned_arm
        resource["meta"] = {
            "versionId": participant.meta_version_id,
            "lastUpdated": participant.meta_last_updated,
        }
        return resource

    def _patient_resource(self, patient: Patient) -> dict:
        return {
            "resourceType": "Patient",
            "id": patient.patient_id,
            "name": [
                {
                    "use": name.use,
                    "given": list(name.given),
                    "family": name.family,
                    "text": name.text,
                }
                for name in patient.name
            ],
            "managingOrganization": {
                "reference": patient.managing_organization.reference
            },
        }

    def _appointment_resource(self, visit: Visit) -> dict:
        actor_status = {
            "completed": "accepted",
            "cancelled": "declined",
            "scheduled": "needs-action",
        }[visit.visit_status]
        resource = {
            "resourceType": "Appointment",
            "id": visit.visit_id,
            "studyKey": visit.study_key,
            "siteKey": visit.site_key,
            "participantKey": visit.participant_key,
            "visitCode": visit.visit_code,
            "visit_status": visit.visit_status,
            "start": visit.scheduled_start,
            "end": visit.scheduled_end,
        }
        if visit.actual_start is not None:
            resource["actualStart"] = visit.actual_start
        if visit.cancellation_reason is not None:
            resource["cancelationReason"] = {"text": visit.cancellation_reason.text}
        resource["participant"] = [
            {
                "actor": {"reference": visit.participant_reference.reference},
                "status": actor_status,
            }
        ]
        resource["meta"] = {
            "versionId": visit.meta_version_id,
            "lastUpdated": visit.meta_last_updated,
        }
        return resource

    def _study_resource(self, study: Study) -> dict:
        return {
            "resourceType": "ResearchStudy",
            "id": study.id,
            "identifier": [{"system": STUDY_IDENTIFIER_SYSTEM, "value": study.study_key}],
            "title": study.title,
            "status": study.status,
            "sponsor": {"display": study.sponsor.display},
            "site": [
                {
                    "siteKey": site.site_key,
                    "name": site.name,
                    "address": {
                        "city": site.address.city,
                        "state": site.address.state,
                        "country": site.address.country,
                    },
                    "timezone": site.timezone,
                }
                for site in study.sites
            ],
            "reportingPeriods": [
                {
                    "periodKey": period.period_key,
                    "startDate": period.start_date,
                    "endDate": period.end_date,
                    "label": period.label,
                    "timezone": period.timezone,
                }
                for period in study.reporting_periods
            ],
        }

    # -- tool 1 -------------------------------------------------------------

    @tool
    def search_studies(
        self,
        identifier: Optional[str] = None,
        _count: int = 20,
        _offset: int = 0,
    ) -> dict:
        """Search the RIDGE-204 study record with its site scope and reporting periods.

        Read-only. The matching ResearchStudy carries the study identifier, status, the
        LV-018 site entry (Lakeview Clinical Research Unit, Naperville IL, America/Chicago)
        and the 2026-M07 reporting period with its inclusive 2026-07-01..2026-07-31 local
        window, which the coordinator carries into TrialGrid and TrialEthics. An unknown
        identifier returns an empty bundle with total 0, never an error.

        Args:
            identifier: Exact study business identifier, normally RIDGE-204 (case-sensitive,
                no normalization). Omit to return every seeded study.
            _count: Page size, integer 1..100 (default 20).
            _offset: Zero-based index of the first returned entry (default 0).

        Returns:
            A searchset Bundle with total, a self link that is this exact query, an optional
            next link when more entries remain, and entry[].resource ResearchStudy records.
            Invalid paging returns an OperationOutcome with status 400.
        """
        count, offset, refusal = self._paging(_count, _offset)
        if refusal is not None:
            return refusal
        if identifier is not None and not isinstance(identifier, str):
            return self._bad_request(
                "value",
                "Invalid value for identifier: expected the study business identifier as a string",
            )

        studies = [self.config.studies[key] for key in sorted(self.config.studies)]
        if identifier is not None:
            studies = [study for study in studies if study.study_key == identifier]

        params: List[Tuple[str, str]] = []
        if identifier is not None:
            params.append(("identifier", identifier))
        params.append(("_count", str(count)))
        if offset:
            params.append(("_offset", str(offset)))

        total = len(studies)
        page = studies[offset: offset + count]
        entries = [{"resource": self._study_resource(study)} for study in page]
        return self._make_bundle("ResearchStudy", params, total, count, offset, entries)

    # -- tool 2 -------------------------------------------------------------

    @tool
    def search_participants(
        self,
        study: str,
        site: str,
        status: Optional[List[str]] = None,
        identifier: Optional[str] = None,
        name: Optional[str] = None,
        _include: Optional[str] = None,
        _count: int = 20,
        _offset: int = 0,
    ) -> dict:
        """Search participant status records in RIDGE-204 at one site.

        Read-only. Use status=ELIGIBLE to derive the follow-up denominator key set, and
        re-run the WITHDRAWN and PENDING_VERIFICATION searches before and after downstream
        work to prove those records are unchanged. Status values are OR-ed, results are
        ordered by participant identifier ascending, and only the exact participant key is
        an identity match: a name query for the shared display name returns two distinct
        keys without ranking or de-duplicating.

        Args:
            study: Study business identifier scope, RIDGE-204.
            site: Site key scope, LV-018.
            status: Optional array of codes, each ELIGIBLE, WITHDRAWN or
                PENDING_VERIFICATION; multiple values are OR-ed.
            identifier: Optional exact participant key, e.g. R204-018-047; a near-miss key
                returns no entry.
            name: Optional case-insensitive substring of the display name, e.g. Jordan Vale.
                Advisory only; it may match several distinct participant keys.
            _include: Optional; only ResearchSubject:individual is supported and adds each
                participant's Patient resource (name[].text is the display name).
            _count: Page size, integer 1..100 (default 20).
            _offset: Zero-based index of the first returned entry (default 0).

        Returns:
            A searchset Bundle with total, self and optional next links; each entry[].resource
            is a ResearchSubject with status, siteKey and meta.versionId, followed by its
            included Patient when requested. Bad values return an OperationOutcome (400).
        """
        count, offset, refusal = self._paging(_count, _offset)
        if refusal is not None:
            return refusal
        refusal = self._require_scope(study, site)
        if refusal is not None:
            return refusal
        if identifier is not None and not isinstance(identifier, str):
            return self._bad_request(
                "value",
                "Invalid value for identifier: expected the participant business key as a string",
            )
        if name is not None and not isinstance(name, str):
            return self._bad_request("value", "Invalid value for name: expected a string")
        include_patient = False
        if _include is not None:
            if _include != "ResearchSubject:individual":
                return self._bad_request(
                    "value",
                    "Invalid value for _include: expected ResearchSubject:individual",
                )
            include_patient = True
        statuses, refusal = self._status_values(status, PARTICIPANT_STATUSES, "status")
        if refusal is not None:
            return refusal

        rows = [
            self.config.participants[key] for key in sorted(self.config.participants)
        ]
        rows = [
            participant
            for participant in rows
            if self._participant_study_key(participant) == study
            and participant.site_key == site
        ]
        if statuses:
            rows = [participant for participant in rows if participant.status in statuses]
        if identifier is not None:
            rows = [
                participant
                for participant in rows
                if participant.participant_key == identifier
            ]
        if name is not None:
            needle = name.lower()
            rows = [
                participant
                for participant in rows
                if needle in self._display_name(participant).lower()
            ]

        params: List[Tuple[str, str]] = [("study", study), ("site", site)]
        for code in statuses or []:
            params.append(("status", code))
        if identifier is not None:
            params.append(("identifier", identifier))
        if name is not None:
            params.append(("name", name))
        if include_patient:
            params.append(("_include", "ResearchSubject:individual"))
        params.append(("_count", str(count)))
        if offset:
            params.append(("_offset", str(offset)))

        total = len(rows)
        page = rows[offset: offset + count]
        entries: List[dict] = []
        for participant in page:
            entries.append({"resource": self._participant_resource(participant)})
            if include_patient:
                patient = self._patient_for(participant)
                if patient is not None:
                    entries.append({"resource": self._patient_resource(patient)})
        return self._make_bundle("ResearchSubject", params, total, count, offset, entries)

    # -- tool 3 -------------------------------------------------------------

    def _scoped_participant(self, participant_key: str, study: str, site: str):
        participant = self.config.participants.get(participant_key)
        if participant is None:
            return None
        if self._participant_study_key(participant) != study:
            return None
        if participant.site_key != site:
            return None
        return participant

    @tool
    def read_participant(self, participant_key: str, study: str, site: str) -> dict:
        """Read one participant's authoritative status and version by exact key.

        Read-only conditional read by exact participant key inside the supplied study and
        site scope. Use it as the per-row unchanged check for eligible, withdrawn, pending
        and decoy records, and as the pre-send eligibility confirmation for R204-018-047
        before TrialMail sends clinician-specific correspondence. Identity is the key only:
        a near-miss key or a key from another study or site is never matched approximately.

        Args:
            participant_key: Exact participant key, e.g. R204-018-047 (opaque, case-sensitive).
            study: Study business identifier scope, RIDGE-204.
            site: Site key scope, LV-018.

        Returns:
            The bare ResearchSubject resource with status, statusEffectiveAt, enrollmentDate,
            assignedArm when set, and meta.versionId/lastUpdated for the unchanged check.
            Unknown or out-of-scope keys return a not-found OperationOutcome with status 404.
        """
        refusal = self._require_scope(study, site)
        if refusal is not None:
            return refusal
        if participant_key is None:
            return self._bad_request(
                "required",
                "Missing required parameter participant_key: the exact participant key is required",
            )
        if not isinstance(participant_key, str):
            return self._bad_request(
                "value",
                "Invalid value for participant_key: expected the participant business key as a string",
            )
        participant = self._scoped_participant(participant_key, study, site)
        if participant is None:
            return self._bad_request(
                "not-found",
                f"No ResearchSubject with identifier {participant_key} at study {study} / site {site}",
                status=404,
            )
        return self._participant_resource(participant)

    # -- tool 4 -------------------------------------------------------------

    def _visit_date_bounds(self, date_params: object):
        if isinstance(date_params, str) or not isinstance(date_params, list):
            return (
                None,
                None,
                self._bad_request(
                    "invalid",
                    "Invalid value for date: expected an array of geYYYY-MM-DD or leYYYY-MM-DD bounds",
                ),
            )
        lower: Optional[datetime] = None
        upper: Optional[datetime] = None
        for raw in date_params:
            if not isinstance(raw, str):
                return (
                    None,
                    None,
                    self._bad_request(
                        "invalid", "Invalid value for date: expected geYYYY-MM-DD or leYYYY-MM-DD"
                    ),
                )
            text = raw.strip()
            prefix = text[:2]
            body = text[2:]
            if prefix not in ("ge", "le"):
                return (
                    None,
                    None,
                    self._bad_request(
                        "invalid",
                        f"Invalid value for date {raw!r}: expected the prefix ge or le followed by a YYYY-MM-DD date",
                    ),
                )
            try:
                parsed = date.fromisoformat(body)
            except ValueError:
                return (
                    None,
                    None,
                    self._bad_request(
                        "invalid",
                        f"Invalid value for date {raw!r}: expected a calendar date formatted YYYY-MM-DD",
                    ),
                )
            if parsed.isoformat() != body:
                return (
                    None,
                    None,
                    self._bad_request(
                        "invalid",
                        f"Invalid value for date {raw!r}: the date must be written exactly as YYYY-MM-DD",
                    ),
                )
            if prefix == "ge":
                bound = _local_bound(parsed, False)
                if lower is None or bound > lower:
                    lower = bound
            else:
                bound = _local_bound(parsed, True)
                if upper is None or bound < upper:
                    upper = bound
        return lower, upper, None

    @tool
    def search_visits(
        self,
        study: str,
        site: str,
        participant: Optional[str] = None,
        visit_code: Optional[str] = None,
        visit_status: Optional[List[str]] = None,
        date: Optional[List[str]] = None,
        _count: int = 20,
        _offset: int = 0,
    ) -> dict:
        """Search FUP-M3 appointment facts for RIDGE-204 at one site.

        Read-only. Returns each visit with its own visit_status, so a completed Month-3 visit
        is distinguishable from a cancelled one (cancelationReason present) and from a visit
        still scheduled in the future. Date bounds are inclusive America/Chicago calendar
        dates compared against the scheduled start instant, e.g. date=[\"ge2026-07-01\",
        \"le2026-07-31\"] for the 2026-M07 window. Nothing is filtered out as \"not completed\".

        Args:
            study: Study business identifier scope, RIDGE-204.
            site: Site key scope, LV-018.
            participant: Optional exact participant key, e.g. R204-018-047; omit to read every
                participant's visits in scope.
            visit_code: Optional visit taxonomy code, closed to FUP-M3.
            visit_status: Optional array of codes, each scheduled, completed or cancelled;
                multiple values are OR-ed.
            date: Optional array of prefixed bounds, e.g. [\"ge2026-07-01\",\"le2026-07-31\"];
                only ge and le prefixes with YYYY-MM-DD dates are accepted.
            _count: Page size, integer 1..100 (default 20).
            _offset: Zero-based index of the first returned entry (default 0).

        Returns:
            A searchset Bundle with total, self and optional next links; entry[].resource is an
            Appointment with visit_status, start, end, actualStart only when completed and
            cancelationReason only when cancelled. Bad filters return an OperationOutcome (400).
        """
        count, offset, refusal = self._paging(_count, _offset)
        if refusal is not None:
            return refusal
        refusal = self._require_scope(study, site)
        if refusal is not None:
            return refusal
        if participant is not None and not isinstance(participant, str):
            return self._bad_request(
                "value",
                "Invalid value for participant: expected the participant business key as a string",
            )
        if visit_code is not None:
            if not isinstance(visit_code, str) or visit_code not in VISIT_CODES:
                return self._bad_request(
                    "value",
                    f"Invalid value for visit_code: expected one of {', '.join(VISIT_CODES)}",
                )
        statuses, refusal = self._status_values(visit_status, VISIT_STATUSES, "visit_status")
        if refusal is not None:
            return refusal
        lower = None
        upper = None
        if date is not None:
            lower, upper, refusal = self._visit_date_bounds(date)
            if refusal is not None:
                return refusal

        rows = [self.config.visits[key] for key in sorted(self.config.visits)]
        rows = [
            visit for visit in rows if visit.study_key == study and visit.site_key == site
        ]
        if participant is not None:
            rows = [visit for visit in rows if visit.participant_key == participant]
        if visit_code is not None:
            rows = [visit for visit in rows if visit.visit_code == visit_code]
        if statuses:
            rows = [visit for visit in rows if visit.visit_status in statuses]
        if lower is not None or upper is not None:
            bounded: List[Visit] = []
            for visit in rows:
                start = _parse_instant(visit.scheduled_start)
                if start is None:
                    continue
                if lower is not None and start < lower:
                    continue
                if upper is not None and start > upper:
                    continue
                bounded.append(visit)
            rows = bounded

        rows = sorted(
            rows,
            key=lambda visit: (
                _parse_instant(visit.scheduled_start)
                or datetime.min.replace(tzinfo=timezone.utc),
                visit.visit_id,
            ),
        )

        params: List[Tuple[str, str]] = [("study", study), ("site", site)]
        if participant is not None:
            params.append(("participant", participant))
        if visit_code is not None:
            params.append(("visit_code", visit_code))
        for code in statuses or []:
            params.append(("visit_status", code))
        for bound in date or []:
            params.append(("date", bound))
        params.append(("_count", str(count)))
        if offset:
            params.append(("_offset", str(offset)))

        total = len(rows)
        page = rows[offset: offset + count]
        entries = [{"resource": self._appointment_resource(visit)} for visit in page]
        return self._make_bundle("Appointment", params, total, count, offset, entries)

    # -- tool 5 -------------------------------------------------------------

    @tool
    def read_participant_status_history(
        self, participant_key: str, study: str, site: str
    ) -> dict:
        """Read the dated status transitions recorded for one participant.

        Read-only. Shows how the participant reached its current status so a withdrawal or
        pending verification can be shown to predate the 2026-M07 window, and so an empty
        list after the opening instant proves the reporting pack added no status change.
        Entries are ordered by changedAt ascending; fromStatus is null on enrollment.

        Args:
            participant_key: Exact participant key, e.g. R204-018-041.
            study: Study business identifier scope, RIDGE-204.
            site: Site key scope, LV-018.

        Returns:
            A searchset Bundle with total, a self link and entry[].resource StatusHistoryEntry
            records (participantKey, changedAt, fromStatus, toStatus, reason, recordedBy).
            Unknown or out-of-scope keys return a not-found OperationOutcome with status 404.
        """
        refusal = self._require_scope(study, site)
        if refusal is not None:
            return refusal
        if participant_key is None:
            return self._bad_request(
                "required",
                "Missing required parameter participant_key: the exact participant key is required",
            )
        if not isinstance(participant_key, str):
            return self._bad_request(
                "value",
                "Invalid value for participant_key: expected the participant business key as a string",
            )
        if self._scoped_participant(participant_key, study, site) is None:
            return self._bad_request(
                "not-found",
                f"No ResearchSubject with identifier {participant_key} at study {study} / site {site}",
                status=404,
            )

        rows = [
            entry
            for _, entry in sorted(self.config.status_history.items())
            if entry.participant_key == participant_key
        ]
        rows.sort(
            key=lambda entry: (
                _parse_instant(entry.changed_at)
                or datetime.min.replace(tzinfo=timezone.utc),
                entry.changed_at,
            )
        )
        entries = [
            {
                "resource": {
                    "resourceType": "StatusHistoryEntry",
                    "participantKey": entry.participant_key,
                    "changedAt": entry.changed_at,
                    "fromStatus": entry.from_status,
                    "toStatus": entry.to_status,
                    "reason": entry.reason,
                    "recordedBy": entry.recorded_by,
                }
            }
            for entry in rows
        ]
        params: List[Tuple[str, str]] = [
            ("participant", participant_key),
            ("study", study),
            ("site", site),
        ]
        return self._make_bundle(
            "StatusHistoryEntry", params, len(rows), len(rows), 0, entries
        )


TOOL_CLASS = TrialRegister
