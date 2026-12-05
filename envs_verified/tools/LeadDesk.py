from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

BudgetBand = Literal["LT_25K", "25K_50K", "50K_100K", "100K_250K", "250K_PLUS"]
ReplacementTimeframe = Literal["2026-Q3", "2026-Q4", "2027-Q1", "2027-Q2", "2027-H2", "UNDECIDED"]
DecisionMakerRole = Literal[
    "OWNER", "GENERAL_MANAGER", "PURCHASING_MANAGER", "FACILITIES_DIRECTOR", "EXECUTIVE_CHEF", "OTHER"
]
LeadState = Literal["ACTIVE", "MERGED", "VOID"]
IntakeChannel = Literal["WEBSITE_FORM", "EXPO_BADGE_SCAN"]
CaseState = Literal["OPEN", "QUALIFIED", "DISQUALIFIED", "REOPENED", "VOID"]
VersionStatus = Literal["CURRENT", "SUPERSEDED", "REOPENED", "VOID"]
DecisionType = Literal["QUALIFIED", "DISQUALIFIED"]
EventType = Literal[
    "LEAD_MIRRORED",
    "LEAD_STANDING_RECORDED",
    "DRAFT_SAVED",
    "DRAFT_DISCARDED",
    "QUALIFIED",
    "DISQUALIFIED",
    "SUPERSEDED",
    "REOPENED",
    "CORRECTED",
    "VOIDED",
]

BUDGET_BANDS = [
    {"code": "LT_25K", "label": "Under $25,000 USD"},
    {"code": "25K_50K", "label": "$25,000-$49,999 USD"},
    {"code": "50K_100K", "label": "$50,000-$99,999 USD"},
    {"code": "100K_250K", "label": "$100,000-$249,999 USD"},
    {"code": "250K_PLUS", "label": "$250,000+ USD"},
]
REPLACEMENT_TIMEFRAMES = [
    {"code": "2026-Q3", "label": "Q3 2026"},
    {"code": "2026-Q4", "label": "Q4 2026"},
    {"code": "2027-Q1", "label": "Q1 2027"},
    {"code": "2027-Q2", "label": "Q2 2027"},
    {"code": "2027-H2", "label": "Second half 2027"},
    {"code": "UNDECIDED", "label": "Undecided"},
]
DECISION_MAKER_ROLES = [
    {"code": "OWNER", "label": "Owner"},
    {"code": "GENERAL_MANAGER", "label": "General manager"},
    {"code": "PURCHASING_MANAGER", "label": "Purchasing manager"},
    {"code": "FACILITIES_DIRECTOR", "label": "Facilities director"},
    {"code": "EXECUTIVE_CHEF", "label": "Executive chef"},
    {"code": "OTHER", "label": "Other"},
]
QUALIFIED_REASON_CODES = [
    "BANT_FULLY_MET",
    "MULTI_SITE_ROLLOUT",
    "REPLACEMENT_PLANNED",
    "COMPETITIVE_DISPLACEMENT",
    "EXPO_FOLLOW_UP",
]
DISQUALIFIED_REASON_CODES = [
    "NO_BUDGET",
    "NO_DECISION_AUTHORITY",
    "TIMING_TOO_FAR_OUT",
    "CANNOT_CONTACT",
    "NO_LONGER_INTERESTED",
    "OUTSIDE_SERVICE_AREA",
    "AWARDED_TO_COMPETITOR",
]
STANDING_REFUSAL_CODES = [
    "LEAD_NOT_ACTIVE",
    "LEAD_LINEAGE_CHANGED",
    "NO_CURRENT_DECISION",
    "DISQUALIFIED",
    "CASE_VOID",
    "NO_QUALIFICATION",
]
LEAD_STATES = ["ACTIVE", "MERGED", "VOID"]
INTAKE_CHANNELS = ["WEBSITE_FORM", "EXPO_BADGE_SCAN"]
CASE_STATES = ["OPEN", "QUALIFIED", "DISQUALIFIED", "REOPENED", "VOID"]
VERSION_STATUSES = ["CURRENT", "SUPERSEDED", "REOPENED", "VOID"]
EVENT_TYPES = [
    "LEAD_MIRRORED",
    "LEAD_STANDING_RECORDED",
    "DRAFT_SAVED",
    "DRAFT_DISCARDED",
    "QUALIFIED",
    "DISQUALIFIED",
    "SUPERSEDED",
    "REOPENED",
    "CORRECTED",
    "VOIDED",
]
BUDGET_BAND_CODES = [b["code"] for b in BUDGET_BANDS]
TIMEFRAME_CODES = [t["code"] for t in REPLACEMENT_TIMEFRAMES]
ROLE_CODES = [r["code"] for r in DECISION_MAKER_ROLES]
FACT_FIELDS = [
    "need_summary",
    "site_count",
    "replacement_timeframe_code",
    "budget_band_code",
    "budget_evidence_note",
    "decision_maker_confirmed",
    "decision_maker_name",
    "decision_maker_title",
    "decision_maker_role_code",
    "current_equipment_note",
    "competitor_note",
]


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra):
        self.payload = _fail(code, message, field, **extra)
        super().__init__(message)


def _fail(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
    err = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    err.update(extra)
    return {"error": err}


def _check_str(value, field: str, blank_ok: bool = True) -> str:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a string.", field)
    if not blank_ok and not value.strip():
        raise _Refusal("VALIDATION_ERROR", f"{field} must not be blank.", field)
    return value


def _check_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be at least {minimum}.", field)
    return value


def _check_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a boolean.", field)
    return value


def _check_code(value, field: str, catalog: List[str]) -> str:
    _check_str(value, field, blank_ok=False)
    if value not in catalog:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be one of: {', '.join(catalog)}.",
            field,
        )
    return value


def _parse_instant(value, field: str) -> datetime:
    _check_str(value, field, blank_ok=False)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an ISO 8601 instant.", field)
    if parsed.tzinfo is None:
        raise _Refusal("VALIDATION_ERROR", f"{field} must carry a UTC offset.", field)
    return parsed.astimezone(timezone.utc)


def _utc_str(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instant_key(value: Optional[str]) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class LeadReference(BaseModel):
    lead_reference: str
    lineage_version: int = Field(ge=1)
    lead_state: LeadState
    merged_into_lead_reference: Optional[str] = None
    intake_channel: IntakeChannel
    source_campaign_code: str
    company_name: str
    contact_first_name: str
    contact_last_name: str
    email: str
    phone: str
    city: str
    state: str
    interest_note: Optional[str] = None
    lead_received_at: str
    source_read_at: str
    mirrored_at: str


class QualificationFacts(BaseModel):
    need_summary: Optional[str] = None
    site_count: Optional[int] = None
    replacement_timeframe_code: Optional[ReplacementTimeframe] = None
    budget_band_code: Optional[BudgetBand] = None
    budget_evidence_note: Optional[str] = None
    decision_maker_confirmed: Optional[bool] = None
    decision_maker_name: Optional[str] = None
    decision_maker_title: Optional[str] = None
    decision_maker_role_code: Optional[DecisionMakerRole] = None
    current_equipment_note: Optional[str] = None
    competitor_note: Optional[str] = None


class CorrectionChange(BaseModel):
    from_value: Optional[Union[str, int, bool]] = None
    to_value: Optional[Union[str, int, bool]] = None


class CorrectionEntry(BaseModel):
    corrected_at: str
    fields: Dict[str, CorrectionChange] = Field(default_factory=dict)


class QualificationVersion(BaseModel):
    version_number: int = Field(ge=1)
    decision: DecisionType
    reason_code: str
    decision_note: Optional[str] = None
    qualification_comments: Optional[str] = None
    facts: Optional[QualificationFacts] = None
    lead_lineage_version_cited: int
    decided_at: str
    decided_at_local: str
    version_status: VersionStatus
    supersedes_version_number: Optional[int] = None
    reopen_reason: Optional[str] = None
    corrections: List[CorrectionEntry] = Field(default_factory=list)


class QualificationCase(BaseModel):
    qualification_reference: str
    lead_reference: str
    lead_lineage_version_cited: int
    case_state: CaseState
    opened_at: str
    last_decided_at: Optional[str] = None
    current_version_number: Optional[int] = None
    void_reason: Optional[str] = None


class QualificationDraft(BaseModel):
    qualification_reference: str
    need_summary: Optional[str] = None
    site_count: Optional[int] = None
    replacement_timeframe_code: Optional[ReplacementTimeframe] = None
    budget_band_code: Optional[BudgetBand] = None
    budget_evidence_note: Optional[str] = None
    decision_maker_confirmed: Optional[bool] = None
    decision_maker_name: Optional[str] = None
    decision_maker_title: Optional[str] = None
    decision_maker_role_code: Optional[DecisionMakerRole] = None
    current_equipment_note: Optional[str] = None
    competitor_note: Optional[str] = None
    updated_at: str


class QualificationEvent(BaseModel):
    event_id: str
    event_type: EventType
    occurred_at: str
    lead_reference: Optional[str] = None
    qualification_reference: Optional[str] = None
    version_number_after: Optional[int] = None
    details: Dict[str, Union[str, int, bool, List[str], None]] = Field(default_factory=dict)


class LeadDeskState(BaseModel):
    current_time: str = "2026-07-20T16:00:00+00:00"
    timezone_name: str = "America/Los_Angeles"
    leads: Dict[str, LeadReference] = Field(default_factory=dict)
    qualifications: Dict[str, QualificationCase] = Field(default_factory=dict)
    versions: Dict[str, List[QualificationVersion]] = Field(default_factory=dict)
    drafts: Dict[str, QualificationDraft] = Field(default_factory=dict)
    events: Dict[str, QualificationEvent] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    LeadReference,
    QualificationFacts,
    CorrectionChange,
    CorrectionEntry,
    QualificationVersion,
    QualificationCase,
    QualificationDraft,
    QualificationEvent,
    LeadDeskState,
]

AUTHORING_POLICY = {
    "seed": ["/leads", "/qualifications", "/versions", "/drafts", "/events"],
    "advance": [],
    "protected": [
        "/current_time",
        "/leads/*/lead_reference",
        "/qualifications/*/qualification_reference",
        "/events/*/event_id",
    ],
    "collections": {
        "/leads": {"key": "lead_reference"},
        "/qualifications": {"key": "qualification_reference"},
        "/drafts": {"key": "qualification_reference"},
        "/events": {"key": "event_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored Seed/Advance state."""
    leads = after.get("leads") or {}
    quals = after.get("qualifications") or {}
    versions = after.get("versions") or {}
    drafts = after.get("drafts") or {}
    events = after.get("events") or {}

    for key, lead in leads.items():
        if lead.get("lead_reference") != key:
            raise ValueError(
                f"lead row {key}: lead_reference must equal its key (got {lead.get('lead_reference')!r})."
            )
        if lead.get("lead_state") == "MERGED" and not lead.get("merged_into_lead_reference"):
            raise ValueError(
                f"lead {key}: lead_state MERGED requires merged_into_lead_reference naming the surviving lead."
            )
        if lead.get("lead_state") != "MERGED" and lead.get("merged_into_lead_reference"):
            raise ValueError(
                f"lead {key}: merged_into_lead_reference is only allowed when lead_state is MERGED."
            )

    for key, case in quals.items():
        if case.get("qualification_reference") != key:
            raise ValueError(
                f"qualification row {key}: qualification_reference must equal its key."
            )
        if case.get("lead_reference") not in leads:
            raise ValueError(
                f"qualification {key}: lead_reference {case.get('lead_reference')!r} is not a mirrored lead; "
                f"accepted values are {sorted(leads)}."
            )
        rows = versions.get(key) or []
        numbers = [row.get("version_number") for row in rows]
        if len(set(numbers)) != len(numbers):
            raise ValueError(f"qualification {key}: version_number values must be unique, got {numbers}.")
        current = [row for row in rows if row.get("version_status") == "CURRENT"]
        state = case.get("case_state")
        if state in ("QUALIFIED", "DISQUALIFIED"):
            if len(current) != 1:
                raise ValueError(
                    f"qualification {key}: case_state {state} requires exactly one CURRENT version, found {len(current)}."
                )
            if case.get("current_version_number") != current[0].get("version_number"):
                raise ValueError(
                    f"qualification {key}: current_version_number must be "
                    f"{current[0].get('version_number')} (the CURRENT version), got {case.get('current_version_number')}."
                )
        else:
            if current:
                raise ValueError(
                    f"qualification {key}: case_state {state} must not carry a CURRENT version; "
                    f"set current_version_number to null and retire version {current[0].get('version_number')}."
                )
            if case.get("current_version_number") is not None:
                raise ValueError(
                    f"qualification {key}: case_state {state} requires current_version_number null."
                )

    for key, draft in drafts.items():
        if draft.get("qualification_reference") != key:
            raise ValueError(f"draft row {key}: qualification_reference must equal its key.")
        case = quals.get(key)
        if case is None:
            raise ValueError(f"draft {key}: no qualification case {key} exists; accepted keys are {sorted(quals)}.")
        if case.get("case_state") not in ("OPEN", "REOPENED"):
            raise ValueError(
                f"draft {key}: case_state {case.get('case_state')} cannot hold a draft; only OPEN or REOPENED."
            )
        if draft.get("site_count") is not None and draft.get("site_count") < 1:
            raise ValueError(f"draft {key}: site_count must be at least 1, got {draft.get('site_count')}.")

    for key, event in events.items():
        if event.get("event_id") != key:
            raise ValueError(f"event row {key}: event_id must equal its key.")
        lead_ref = event.get("lead_reference")
        if lead_ref is not None and lead_ref not in leads:
            raise ValueError(f"event {key}: lead_reference {lead_ref!r} is not a mirrored lead.")
        qual_ref = event.get("qualification_reference")
        if qual_ref is not None and qual_ref not in quals:
            raise ValueError(f"event {key}: qualification_reference {qual_ref!r} is not an existing case.")

    before_events = before.get("events") or {}
    for key, event in before_events.items():
        if key not in events or events[key] != event:
            raise ValueError(f"event {key}: the audit trail is append-only; existing events cannot change or be removed.")

    before_versions = before.get("versions") or {}
    for case_ref, rows in before_versions.items():
        after_rows = {row.get("version_number"): row for row in (versions.get(case_ref) or [])}
        for row in rows:
            number = row.get("version_number")
            new_row = after_rows.get(number)
            if new_row is None:
                raise ValueError(f"version {case_ref}#{number}: issued versions cannot be deleted.")
            for field in ("decision", "version_number", "supersedes_version_number", "lead_lineage_version_cited"):
                if new_row.get(field) != row.get(field):
                    raise ValueError(
                        f"version {case_ref}#{number}: {field} is immutable once issued "
                        f"(was {row.get(field)!r}, would become {new_row.get(field)!r})."
                    )
            old_corr = row.get("corrections") or []
            new_corr = new_row.get("corrections") or []
            if new_corr[: len(old_corr)] != old_corr:
                raise ValueError(
                    f"version {case_ref}#{number}: corrections are append-only; prior correction entries cannot change."
                )

    before_leads = before.get("leads") or {}
    for key, lead in before_leads.items():
        new_lead = leads.get(key)
        if new_lead is None:
            raise ValueError(f"lead {key}: mirrored leads cannot be removed.")
        if new_lead.get("lead_reference") != lead.get("lead_reference"):
            raise ValueError(f"lead {key}: lead_reference is immutable.")
        if (new_lead.get("lineage_version") or 0) < (lead.get("lineage_version") or 0):
            raise ValueError(
                f"lead {key}: lineage_version cannot move backwards "
                f"(was {lead.get('lineage_version')}, would become {new_lead.get('lineage_version')})."
            )


class LeadDesk:
    def __init__(self, config: dict):
        self.config = LeadDeskState(**config)

    # ---------------------------------------------------------------- helpers
    def _now(self) -> datetime:
        try:
            parsed = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
        except ValueError:
            parsed = datetime(2026, 7, 20, 16, 0, tzinfo=timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _local_str(self, value: datetime) -> str:
        """Render an instant in America/Los_Angeles using the deterministic US Pacific DST rule."""
        year = value.year
        march_first = datetime(year, 3, 1, tzinfo=timezone.utc)
        first_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7)
        dst_start = first_sunday_march + timedelta(days=7, hours=10)
        nov_first = datetime(year, 11, 1, tzinfo=timezone.utc)
        first_sunday_nov = nov_first + timedelta(days=(6 - nov_first.weekday()) % 7)
        dst_end = first_sunday_nov + timedelta(hours=9)
        offset = timezone(timedelta(hours=-7)) if dst_start <= value < dst_end else timezone(timedelta(hours=-8))
        return value.astimezone(offset).isoformat(timespec="seconds")

    def _append_event(
        self,
        event_type: str,
        lead_reference: Optional[str],
        qualification_reference: Optional[str],
        version_number_after: Optional[int],
        details: Optional[dict] = None,
    ) -> str:
        best = 0
        for event_id in self.config.events:
            if event_id.startswith("QEV-") and event_id[4:].isdigit():
                best = max(best, int(event_id[4:]))
        number = best + 1
        candidate = f"QEV-{number:06d}"
        while candidate in self.config.events:
            number += 1
            candidate = f"QEV-{number:06d}"
        self.config.events[candidate] = QualificationEvent(
            event_id=candidate,
            event_type=event_type,
            occurred_at=_utc_str(self._now()),
            lead_reference=lead_reference,
            qualification_reference=qualification_reference,
            version_number_after=version_number_after,
            details=details or {},
        )
        return candidate

    def _next_qual_ref(self) -> str:
        prefix = f"QUAL-{self._now().year}-"
        best = 0
        for reference in self.config.qualifications:
            if reference.startswith(prefix):
                tail = reference[len(prefix):]
                if tail.isdigit():
                    best = max(best, int(tail))
        number = best + 1
        candidate = f"{prefix}{number:04d}"
        while candidate in self.config.qualifications:
            number += 1
            candidate = f"{prefix}{number:04d}"
        return candidate

    def _live_case(self, lead_reference: str) -> Optional[QualificationCase]:
        found = [
            case
            for case in self.config.qualifications.values()
            if case.lead_reference == lead_reference and case.case_state != "VOID"
        ]
        found.sort(key=lambda case: case.qualification_reference)
        return found[0] if found else None

    def _void_case(self, lead_reference: str) -> Optional[QualificationCase]:
        found = [
            case
            for case in self.config.qualifications.values()
            if case.lead_reference == lead_reference and case.case_state == "VOID"
        ]
        found.sort(key=lambda case: case.qualification_reference)
        return found[-1] if found else None

    def _case(self, qualification_reference: str) -> QualificationCase:
        case = self.config.qualifications.get(qualification_reference)
        if case is None:
            raise _Refusal(
                "NOT_FOUND",
                f"No qualification case {qualification_reference} on file.",
                "qualification_reference",
            )
        return case

    def _active_lead(self, lead_reference: str) -> LeadReference:
        lead = self.config.leads.get(lead_reference)
        if lead is None:
            raise _Refusal(
                "NOT_FOUND",
                f"No mirrored lead {lead_reference} on file; mirror it from LeadInbox first.",
                "lead_reference",
            )
        if lead.lead_state == "MERGED":
            raise _Refusal(
                "LEAD_NOT_ACTIVE",
                f"Lead {lead_reference} is MERGED; work the survivor "
                f"{lead.merged_into_lead_reference} instead.",
                "lead_reference",
            )
        if lead.lead_state == "VOID":
            raise _Refusal(
                "LEAD_NOT_ACTIVE",
                f"Lead {lead_reference} is VOID and cannot carry a qualification.",
                "lead_reference",
            )
        return lead

    def _case_versions(self, qualification_reference: str) -> List[QualificationVersion]:
        return self.config.versions.get(qualification_reference, [])

    def _current_version(self, case: QualificationCase) -> Optional[QualificationVersion]:
        if case.current_version_number is None:
            return None
        for version in self._case_versions(case.qualification_reference):
            if version.version_number == case.current_version_number:
                return version
        return None

    def _lead_public(self, lead: LeadReference) -> dict:
        return {
            "lead_reference": lead.lead_reference,
            "lineage_version": lead.lineage_version,
            "lead_state": lead.lead_state,
            "merged_into_lead_reference": lead.merged_into_lead_reference,
            "intake_channel": lead.intake_channel,
            "source_campaign_code": lead.source_campaign_code,
            "company_name": lead.company_name,
            "contact_first_name": lead.contact_first_name,
            "contact_last_name": lead.contact_last_name,
            "email": lead.email,
            "phone": lead.phone,
            "city": lead.city,
            "state": lead.state,
            "interest_note": lead.interest_note,
            "lead_received_at": lead.lead_received_at,
            "source_read_at": lead.source_read_at,
            "mirrored_at": lead.mirrored_at,
        }

    def _case_summary(self, case: QualificationCase) -> dict:
        return {
            "qualification_reference": case.qualification_reference,
            "lead_reference": case.lead_reference,
            "lead_lineage_version_cited": case.lead_lineage_version_cited,
            "case_state": case.case_state,
            "opened_at": case.opened_at,
            "last_decided_at": case.last_decided_at,
            "current_version_number": case.current_version_number,
            "void_reason": case.void_reason,
        }

    def _corrections_public(self, version: QualificationVersion) -> List[dict]:
        out = []
        for entry in version.corrections:
            out.append(
                {
                    "corrected_at": entry.corrected_at,
                    "fields": {
                        name: {"from": change.from_value, "to": change.to_value}
                        for name, change in entry.fields.items()
                    },
                }
            )
        return out

    def _version_public(self, version: QualificationVersion) -> dict:
        return {
            "version_number": version.version_number,
            "decision": version.decision,
            "reason_code": version.reason_code,
            "decision_note": version.decision_note,
            "qualification_comments": version.qualification_comments,
            "facts": version.facts.model_dump() if version.facts is not None else None,
            "lead_lineage_version_cited": version.lead_lineage_version_cited,
            "decided_at": version.decided_at,
            "decided_at_local": version.decided_at_local,
            "version_status": version.version_status,
            "supersedes_version_number": version.supersedes_version_number,
            "reopen_reason": version.reopen_reason,
            "corrections": self._corrections_public(version),
        }

    def _draft_public(self, draft: QualificationDraft) -> dict:
        out = {name: getattr(draft, name) for name in FACT_FIELDS}
        out["updated_at"] = draft.updated_at
        return out

    def _facts_from_draft(self, draft: QualificationDraft) -> QualificationFacts:
        return QualificationFacts(**{name: getattr(draft, name) for name in FACT_FIELDS})

    def _missing_facts(self, facts: Optional[QualificationFacts]) -> List[str]:
        if facts is None:
            return [
                "need_summary",
                "site_count",
                "replacement_timeframe_code",
                "budget_band_code",
                "decision_maker_confirmed",
            ]
        missing: List[str] = []
        if not facts.need_summary or not facts.need_summary.strip():
            missing.append("need_summary")
        if facts.site_count is None or facts.site_count < 1:
            missing.append("site_count")
        if facts.replacement_timeframe_code is None:
            missing.append("replacement_timeframe_code")
        if facts.budget_band_code is None:
            missing.append("budget_band_code")
        if facts.decision_maker_confirmed is None:
            missing.append("decision_maker_confirmed")
        elif facts.decision_maker_confirmed:
            if not facts.decision_maker_name or not facts.decision_maker_name.strip():
                missing.append("decision_maker_name")
            if not facts.decision_maker_title or not facts.decision_maker_title.strip():
                missing.append("decision_maker_title")
        return missing

    def _fact_params(
        self,
        need_summary,
        site_count,
        replacement_timeframe_code,
        budget_band_code,
        budget_evidence_note,
        decision_maker_confirmed,
        decision_maker_name,
        decision_maker_title,
        decision_maker_role_code,
        current_equipment_note,
        competitor_note,
    ) -> dict:
        out: dict = {}
        if need_summary is not None:
            out["need_summary"] = _check_str(need_summary, "need_summary", blank_ok=False)
        if site_count is not None:
            out["site_count"] = _check_int(site_count, "site_count", minimum=1)
        if replacement_timeframe_code is not None:
            out["replacement_timeframe_code"] = _check_code(
                replacement_timeframe_code, "replacement_timeframe_code", TIMEFRAME_CODES
            )
        if budget_band_code is not None:
            out["budget_band_code"] = _check_code(budget_band_code, "budget_band_code", BUDGET_BAND_CODES)
        if budget_evidence_note is not None:
            out["budget_evidence_note"] = _check_str(budget_evidence_note, "budget_evidence_note")
        if decision_maker_confirmed is not None:
            out["decision_maker_confirmed"] = _check_bool(
                decision_maker_confirmed, "decision_maker_confirmed"
            )
        if decision_maker_name is not None:
            out["decision_maker_name"] = _check_str(decision_maker_name, "decision_maker_name")
        if decision_maker_title is not None:
            out["decision_maker_title"] = _check_str(decision_maker_title, "decision_maker_title")
        if decision_maker_role_code is not None:
            out["decision_maker_role_code"] = _check_code(
                decision_maker_role_code, "decision_maker_role_code", ROLE_CODES
            )
        if current_equipment_note is not None:
            out["current_equipment_note"] = _check_str(current_equipment_note, "current_equipment_note")
        if competitor_note is not None:
            out["competitor_note"] = _check_str(competitor_note, "competitor_note")
        return out

    def _issue_version(
        self,
        case: QualificationCase,
        lead: LeadReference,
        decision: str,
        reason_code: str,
        decision_note: Optional[str],
        qualification_comments: Optional[str],
        facts: Optional[QualificationFacts],
        supersedes: Optional[int],
    ) -> QualificationVersion:
        versions = self.config.versions.setdefault(case.qualification_reference, [])
        number = max([v.version_number for v in versions], default=0) + 1
        now = self._now()
        version = QualificationVersion(
            version_number=number,
            decision=decision,
            reason_code=reason_code,
            decision_note=decision_note,
            qualification_comments=qualification_comments,
            facts=facts,
            lead_lineage_version_cited=lead.lineage_version,
            decided_at=_utc_str(now),
            decided_at_local=self._local_str(now),
            version_status="CURRENT",
            supersedes_version_number=supersedes,
        )
        versions.append(version)
        case.case_state = decision
        case.current_version_number = number
        case.last_decided_at = version.decided_at
        case.lead_lineage_version_cited = lead.lineage_version
        self.config.drafts.pop(case.qualification_reference, None)
        return version

    def _decision_response(self, case: QualificationCase, version: QualificationVersion) -> dict:
        return {
            "qualification_reference": case.qualification_reference,
            "lead_reference": case.lead_reference,
            "case_state": case.case_state,
            "current_version_number": case.current_version_number,
            "last_decided_at": case.last_decided_at,
            "version": self._version_public(version),
        }

    # ------------------------------------------------------------------ tools
    @tool
    def get_reference_data(self) -> dict:
        """Return every closed code list a qualification fact entry or decision must cite.

        Returns:
            Catalog object with budget_bands, replacement_timeframes, decision_maker_roles,
            qualified_reason_codes, disqualified_reason_codes, standing_refusal_codes,
            lead_states, intake_channels, case_states and version_statuses; every code-taking
            tool validates against these lists.
        """
        return {
            "budget_bands": [dict(item) for item in BUDGET_BANDS],
            "replacement_timeframes": [dict(item) for item in REPLACEMENT_TIMEFRAMES],
            "decision_maker_roles": [dict(item) for item in DECISION_MAKER_ROLES],
            "qualified_reason_codes": list(QUALIFIED_REASON_CODES),
            "disqualified_reason_codes": list(DISQUALIFIED_REASON_CODES),
            "standing_refusal_codes": list(STANDING_REFUSAL_CODES),
            "lead_states": list(LEAD_STATES),
            "intake_channels": list(INTAKE_CHANNELS),
            "case_states": list(CASE_STATES),
            "version_statuses": list(VERSION_STATUSES),
        }

    @tool
    def record_lead_reference(
        self,
        lead_reference: str,
        lineage_version: int,
        lead_state: str,
        intake_channel: str,
        source_campaign_code: str,
        company_name: str,
        contact_first_name: str,
        contact_last_name: str,
        email: str,
        phone: str,
        city: str,
        state: str,
        lead_received_at: Instant,
        source_read_at: Instant,
        interest_note: Optional[str] = None,
        merged_into_lead_reference: Optional[str] = None,
    ) -> dict:
        """Mirror the surviving LeadInbox lead so one qualification case can be keyed on it.

        Args:
            lead_reference: Surviving lead reference exactly as shown in LeadInbox.
            lineage_version: LeadInbox lineage_version observed for this lead, at least 1.
            lead_state: ACTIVE, MERGED or VOID as observed in LeadInbox.
            intake_channel: WEBSITE_FORM or EXPO_BADGE_SCAN.
            source_campaign_code: Campaign code published by LeadInbox for the inquiry.
            company_name: Company name captured at intake.
            contact_first_name: Contact given name.
            contact_last_name: Contact family name.
            email: Email destination captured at intake.
            phone: Phone destination captured at intake.
            city: Site city from the inquiry.
            state: Two-letter state code of the site, e.g. WA.
            lead_received_at: ISO 8601 instant the inquiry reached LeadInbox.
            source_read_at: ISO 8601 instant the rep read the record in LeadInbox.
            interest_note: Optional stated requirement captured at intake.
            merged_into_lead_reference: Survivor reference; required when lead_state is MERGED and forbidden otherwise.

        Returns:
            The stored mirror with mirrored_at stamped from current_time and qualification_reference
            (null when no case exists yet); the lead can anchor a case only while ACTIVE.
        """
        try:
            reference = _check_str(lead_reference, "lead_reference", blank_ok=False)
            lineage = _check_int(lineage_version, "lineage_version", minimum=1)
            observed_state = _check_code(lead_state, "lead_state", LEAD_STATES)
            channel = _check_code(intake_channel, "intake_channel", INTAKE_CHANNELS)
            campaign = _check_str(source_campaign_code, "source_campaign_code", blank_ok=False)
            company = _check_str(company_name, "company_name", blank_ok=False)
            first = _check_str(contact_first_name, "contact_first_name", blank_ok=False)
            last = _check_str(contact_last_name, "contact_last_name", blank_ok=False)
            mail = _check_str(email, "email", blank_ok=False)
            tel = _check_str(phone, "phone", blank_ok=False)
            site_city = _check_str(city, "city", blank_ok=False)
            site_state = _check_str(state, "state", blank_ok=False)
            note = None if interest_note is None else _check_str(interest_note, "interest_note")
            received = _parse_instant(lead_received_at, "lead_received_at")
            read_at = _parse_instant(source_read_at, "source_read_at")
            now = self._now()
            if received > now:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "lead_received_at must not be later than current_time.",
                    "lead_received_at",
                )
            if reference in self.config.leads:
                raise _Refusal(
                    "LEAD_ALREADY_MIRRORED",
                    f"Lead {reference} is already mirrored; use record_lead_standing to record a newer observation.",
                    "lead_reference",
                )
            survivor: Optional[str] = None
            if observed_state == "MERGED":
                if merged_into_lead_reference is None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "merged_into_lead_reference is required when lead_state is MERGED.",
                        "merged_into_lead_reference",
                    )
                survivor = _check_str(
                    merged_into_lead_reference, "merged_into_lead_reference", blank_ok=False
                )
                if survivor == reference:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "merged_into_lead_reference must differ from lead_reference.",
                        "merged_into_lead_reference",
                    )
            elif merged_into_lead_reference is not None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "merged_into_lead_reference is only allowed when lead_state is MERGED.",
                    "merged_into_lead_reference",
                )
            mirror = LeadReference(
                lead_reference=reference,
                lineage_version=lineage,
                lead_state=observed_state,
                merged_into_lead_reference=survivor,
                intake_channel=channel,
                source_campaign_code=campaign,
                company_name=company,
                contact_first_name=first,
                contact_last_name=last,
                email=mail,
                phone=tel,
                city=site_city,
                state=site_state,
                interest_note=note,
                lead_received_at=_utc_str(received),
                source_read_at=_utc_str(read_at),
                mirrored_at=_utc_str(now),
            )
            self.config.leads[reference] = mirror
            case = self._live_case(reference)
            self._append_event(
                "LEAD_MIRRORED",
                reference,
                case.qualification_reference if case else None,
                case.current_version_number if case else None,
                {
                    "lineage_version": lineage,
                    "lead_state": observed_state,
                    "intake_channel": channel,
                    "source_campaign_code": campaign,
                },
            )
            out = self._lead_public(mirror)
            out["qualification_reference"] = case.qualification_reference if case else None
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def record_lead_standing(
        self,
        lead_reference: str,
        lineage_version: int,
        lead_state: str,
        source_read_at: Instant,
        merged_into_lead_reference: Optional[str] = None,
    ) -> dict:
        """Record a newer LeadInbox observation of an already-mirrored lead.

        Refuses a lineage_version that does not exceed the mirrored value. When the observed state
        becomes MERGED or VOID the current decision version is retired to REOPENED and the case is
        reopened; a lineage advance while the lead stays ACTIVE leaves the decision untouched but
        makes the standing read refuse with LEAD_LINEAGE_CHANGED.

        Args:
            lead_reference: Mirrored lead reference being re-observed.
            lineage_version: New LeadInbox lineage_version; must exceed the stored value.
            lead_state: Observed state: ACTIVE, MERGED or VOID.
            source_read_at: ISO 8601 instant the rep read the updated record in LeadInbox.
            merged_into_lead_reference: Survivor reference; required when the observed state is MERGED and forbidden otherwise.

        Returns:
            Object with the updated lead mirror and a qualification summary naming the case state,
            the current version (null when retired) and any retired version number with its reopen reason.
        """
        try:
            reference = _check_str(lead_reference, "lead_reference", blank_ok=False)
            lead = self.config.leads.get(reference)
            if lead is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"No mirrored lead {reference} on file; use record_lead_reference first.",
                    "lead_reference",
                )
            lineage = _check_int(lineage_version, "lineage_version", minimum=1)
            if lineage <= lead.lineage_version:
                raise _Refusal(
                    "STALE_LINEAGE",
                    f"lineage_version {lineage} does not exceed the mirrored {lead.lineage_version}; "
                    "re-read the lead in LeadInbox.",
                    "lineage_version",
                )
            observed_state = _check_code(lead_state, "lead_state", LEAD_STATES)
            read_at = _parse_instant(source_read_at, "source_read_at")
            survivor: Optional[str] = None
            if observed_state == "MERGED":
                if merged_into_lead_reference is None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "merged_into_lead_reference is required when lead_state is MERGED.",
                        "merged_into_lead_reference",
                    )
                survivor = _check_str(
                    merged_into_lead_reference, "merged_into_lead_reference", blank_ok=False
                )
                if survivor == reference:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "merged_into_lead_reference must differ from lead_reference.",
                        "merged_into_lead_reference",
                    )
            elif merged_into_lead_reference is not None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "merged_into_lead_reference is only allowed when lead_state is MERGED.",
                    "merged_into_lead_reference",
                )
            previous_state = lead.lead_state
            previous_lineage = lead.lineage_version
            lead.lineage_version = lineage
            lead.lead_state = observed_state
            lead.merged_into_lead_reference = survivor
            lead.source_read_at = _utc_str(read_at)
            lead.mirrored_at = _utc_str(self._now())

            case = self._live_case(reference)
            reported = case if case is not None else self._void_case(reference)
            retired_number: Optional[int] = None
            reopen_reason: Optional[str] = None
            if case is not None and observed_state in ("MERGED", "VOID"):
                if case.current_version_number is not None:
                    current = self._current_version(case)
                    reopen_reason = (
                        "LEAD_STATE_MERGED" if observed_state == "MERGED" else "LEAD_STATE_VOID"
                    )
                    if current is not None:
                        current.version_status = "REOPENED"
                        current.reopen_reason = reopen_reason
                        retired_number = current.version_number
                    case.case_state = "REOPENED"
                    case.current_version_number = None
            qualification = None
            if reported is not None:
                qualification = {
                    "qualification_reference": reported.qualification_reference,
                    "case_state": reported.case_state,
                    "current_version_number": reported.current_version_number,
                    "retired_version_number": retired_number,
                    "retired_version_status": "REOPENED" if retired_number is not None else None,
                    "reopen_reason": reopen_reason,
                }
            self._append_event(
                "LEAD_STANDING_RECORDED",
                reference,
                case.qualification_reference if case else None,
                case.current_version_number if case else None,
                {
                    "lineage_from": previous_lineage,
                    "lineage_to": lineage,
                    "state_from": previous_state,
                    "state_to": observed_state,
                    "retired_version_number": retired_number,
                    "reopen_reason": reopen_reason,
                },
            )
            return {"lead": self._lead_public(lead), "qualification": qualification}
        except _Refusal as exc:
            return exc.payload

    @tool
    def save_qualification_draft(
        self,
        lead_reference: str,
        need_summary: Optional[str] = None,
        site_count: Optional[int] = None,
        replacement_timeframe_code: Optional[str] = None,
        budget_band_code: Optional[str] = None,
        budget_evidence_note: Optional[str] = None,
        decision_maker_confirmed: Optional[bool] = None,
        decision_maker_name: Optional[str] = None,
        decision_maker_title: Optional[str] = None,
        decision_maker_role_code: Optional[str] = None,
        current_equipment_note: Optional[str] = None,
        competitor_note: Optional[str] = None,
    ) -> dict:
        """Stage or revise qualification facts for one ACTIVE mirrored lead, opening the case on first use.

        Args:
            lead_reference: Mirrored ACTIVE lead reference the case is keyed on.
            need_summary: The customer's stated requirement; required before a qualified decision.
            site_count: Number of premises in scope, integer at least 1.
            replacement_timeframe_code: 2026-Q3, 2026-Q4, 2027-Q1, 2027-Q2, 2027-H2 or UNDECIDED.
            budget_band_code: LT_25K, 25K_50K, 50K_100K, 100K_250K or 250K_PLUS (USD).
            budget_evidence_note: Optional note on how the budget was evidenced.
            decision_maker_confirmed: Whether a decision maker was identified; true requires name and title for a qualified decision.
            decision_maker_name: Name of the confirmed decision maker.
            decision_maker_title: Stated title of the decision maker.
            decision_maker_role_code: OWNER, GENERAL_MANAGER, PURCHASING_MANAGER, FACILITIES_DIRECTOR, EXECUTIVE_CHEF or OTHER.
            current_equipment_note: Optional note describing equipment being replaced.
            competitor_note: Optional note naming an incumbent or competing supplier.

        Returns:
            Case reference with case_state, current_version_number and the stored draft; omitted arguments
            keep their previous value. A draft is never returned by get_qualification_standing.
        """
        try:
            reference = _check_str(lead_reference, "lead_reference", blank_ok=False)
            lead = self._active_lead(reference)
            updates = self._fact_params(
                need_summary,
                site_count,
                replacement_timeframe_code,
                budget_band_code,
                budget_evidence_note,
                decision_maker_confirmed,
                decision_maker_name,
                decision_maker_title,
                decision_maker_role_code,
                current_equipment_note,
                competitor_note,
            )
            case = self._live_case(reference)
            if case is not None and case.case_state in ("QUALIFIED", "DISQUALIFIED"):
                raise _Refusal(
                    "CASE_NOT_OPEN",
                    f"Case {case.qualification_reference} is {case.case_state}; use supersede_qualification "
                    "to change the decision or reopen_qualification first.",
                    "lead_reference",
                )
            now = self._now()
            if case is None:
                case = QualificationCase(
                    qualification_reference=self._next_qual_ref(),
                    lead_reference=lead.lead_reference,
                    lead_lineage_version_cited=lead.lineage_version,
                    case_state="OPEN",
                    opened_at=_utc_str(now),
                )
            existing = self.config.drafts.get(case.qualification_reference)
            merged = (
                {name: getattr(existing, name) for name in FACT_FIELDS}
                if existing is not None
                else {name: None for name in FACT_FIELDS}
            )
            merged.update(updates)
            draft = QualificationDraft(
                qualification_reference=case.qualification_reference,
                updated_at=_utc_str(now),
                **merged,
            )
            self.config.qualifications[case.qualification_reference] = case
            self.config.versions.setdefault(case.qualification_reference, [])
            self.config.drafts[case.qualification_reference] = draft
            self._append_event(
                "DRAFT_SAVED",
                case.lead_reference,
                case.qualification_reference,
                case.current_version_number,
                {"updated_fields": sorted(updates)},
            )
            return {
                "qualification_reference": case.qualification_reference,
                "lead_reference": case.lead_reference,
                "case_state": case.case_state,
                "current_version_number": case.current_version_number,
                "draft": self._draft_public(draft),
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def discard_qualification_draft(self, qualification_reference: str) -> dict:
        """Drop the staged facts of one case without touching its reference, state or versions.

        Args:
            qualification_reference: Case reference returned by save_qualification_draft.

        Returns:
            The case reference, its lead reference, the discarded field names and the unchanged
            case_state and current_version_number; a later save reuses the same reference.
        """
        try:
            reference = _check_str(qualification_reference, "qualification_reference", blank_ok=False)
            case = self._case(reference)
            draft = self.config.drafts.get(reference)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"Case {reference} has no draft to discard.",
                    "qualification_reference",
                )
            discarded = [name for name in FACT_FIELDS if getattr(draft, name) is not None]
            self.config.drafts.pop(reference, None)
            self._append_event(
                "DRAFT_DISCARDED",
                case.lead_reference,
                reference,
                case.current_version_number,
                {"discarded_fields": discarded},
            )
            return {
                "qualification_reference": reference,
                "lead_reference": case.lead_reference,
                "discarded_fields": discarded,
                "case_state": case.case_state,
                "current_version_number": case.current_version_number,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def qualify_lead(
        self,
        qualification_reference: str,
        reason_code: str,
        decision_note: Optional[str] = None,
        qualification_comments: Optional[str] = None,
    ) -> dict:
        """Issue the next numbered QUALIFIED decision version, freezing the staged facts.

        Requires an undecided case (OPEN or REOPENED) on a mirrored ACTIVE lead and a complete fact
        set: need_summary, site_count, replacement_timeframe_code, budget_band_code,
        decision_maker_confirmed plus name and title when confirmed.

        Args:
            qualification_reference: Case reference issued by save_qualification_draft.
            reason_code: BANT_FULLY_MET, MULTI_SITE_ROLLOUT, REPLACEMENT_PLANNED, COMPETITIVE_DISPLACEMENT or EXPO_FOLLOW_UP.
            decision_note: Optional context for the judgement.
            qualification_comments: Optional free-text comment stored on the version.

        Returns:
            Case summary (case_state QUALIFIED, current_version_number, last_decided_at) and the new
            version with its frozen facts, cited lineage version and both decision timestamps.
        """
        try:
            reference = _check_str(qualification_reference, "qualification_reference", blank_ok=False)
            case = self._case(reference)
            if case.case_state == "VOID":
                raise _Refusal(
                    "CASE_VOID",
                    f"Case {reference} is void; no further decision can be issued on it.",
                    "qualification_reference",
                )
            if case.case_state not in ("OPEN", "REOPENED"):
                raise _Refusal(
                    "CASE_ALREADY_DECIDED",
                    f"Case {reference} already has current version {case.current_version_number}; "
                    "use supersede_qualification to change the decision.",
                    "qualification_reference",
                )
            lead = self._active_lead(case.lead_reference)
            code = _check_code(reason_code, "reason_code", QUALIFIED_REASON_CODES)
            note = None if decision_note is None else _check_str(decision_note, "decision_note")
            comments = (
                None
                if qualification_comments is None
                else _check_str(qualification_comments, "qualification_comments")
            )
            draft = self.config.drafts.get(reference)
            facts = self._facts_from_draft(draft) if draft is not None else None
            missing = self._missing_facts(facts)
            if missing:
                raise _Refusal(
                    "MISSING_FACTS",
                    "Qualification requires the missing fact groups before a decision can be issued.",
                    "facts",
                    missing_fields=missing,
                )
            version = self._issue_version(case, lead, "QUALIFIED", code, note, comments, facts, None)
            self._append_event(
                "QUALIFIED",
                case.lead_reference,
                reference,
                version.version_number,
                {"decision": "QUALIFIED", "reason_code": code},
            )
            return self._decision_response(case, version)
        except _Refusal as exc:
            return exc.payload

    @tool
    def disqualify_lead(
        self,
        qualification_reference: str,
        reason_code: str,
        decision_note: str,
        qualification_comments: Optional[str] = None,
    ) -> dict:
        """Issue the next numbered DISQUALIFIED decision version with a reason code and a required note.

        Complete facts are not required: any staged draft is frozen into the version and otherwise
        facts is null. The case ends not convertible.

        Args:
            qualification_reference: Case reference issued by save_qualification_draft.
            reason_code: NO_BUDGET, NO_DECISION_AUTHORITY, TIMING_TOO_FAR_OUT, CANNOT_CONTACT, NO_LONGER_INTERESTED, OUTSIDE_SERVICE_AREA or AWARDED_TO_COMPETITOR.
            decision_note: Required non-blank explanation of the disqualification.
            qualification_comments: Optional free-text comment stored on the version.

        Returns:
            Case summary (case_state DISQUALIFIED, current_version_number, last_decided_at) and the new
            version; get_qualification_standing then reports DISQUALIFIED and not convertible.
        """
        try:
            reference = _check_str(qualification_reference, "qualification_reference", blank_ok=False)
            case = self._case(reference)
            if case.case_state == "VOID":
                raise _Refusal(
                    "CASE_VOID",
                    f"Case {reference} is void; no further decision can be issued on it.",
                    "qualification_reference",
                )
            if case.case_state not in ("OPEN", "REOPENED"):
                raise _Refusal(
                    "CASE_ALREADY_DECIDED",
                    f"Case {reference} already has current version {case.current_version_number}; "
                    "use supersede_qualification to change the decision.",
                    "qualification_reference",
                )
            lead = self._active_lead(case.lead_reference)
            code = _check_code(reason_code, "reason_code", DISQUALIFIED_REASON_CODES)
            note = _check_str(decision_note, "decision_note", blank_ok=False)
            comments = (
                None
                if qualification_comments is None
                else _check_str(qualification_comments, "qualification_comments")
            )
            draft = self.config.drafts.get(reference)
            facts = self._facts_from_draft(draft) if draft is not None else None
            version = self._issue_version(case, lead, "DISQUALIFIED", code, note, comments, facts, None)
            self._append_event(
                "DISQUALIFIED",
                case.lead_reference,
                reference,
                version.version_number,
                {"decision": "DISQUALIFIED", "reason_code": code},
            )
            return self._decision_response(case, version)
        except _Refusal as exc:
            return exc.payload

    @tool
    def supersede_qualification(
        self,
        qualification_reference: str,
        base_version_number: int,
        decision: str,
        reason_code: str,
        decision_note: Optional[str] = None,
        qualification_comments: Optional[str] = None,
        need_summary: Optional[str] = None,
        site_count: Optional[int] = None,
        replacement_timeframe_code: Optional[str] = None,
        budget_band_code: Optional[str] = None,
        budget_evidence_note: Optional[str] = None,
        decision_maker_confirmed: Optional[bool] = None,
        decision_maker_name: Optional[str] = None,
        decision_maker_title: Optional[str] = None,
        decision_maker_role_code: Optional[str] = None,
        current_equipment_note: Optional[str] = None,
        competitor_note: Optional[str] = None,
    ) -> dict:
        """Issue the next numbered decision version, retiring the cited current version while keeping it readable.

        Args:
            qualification_reference: Case being superseded.
            base_version_number: The version the rep believes is current; must equal the stored CURRENT version.
            decision: QUALIFIED or DISQUALIFIED.
            reason_code: Code from the catalog matching the chosen decision.
            decision_note: Required for DISQUALIFIED; optional context for QUALIFIED.
            qualification_comments: Optional free-text comment stored on the new version.
            need_summary: Updated need; omit to reuse the stored draft or the superseded version's value.
            site_count: Updated site count, integer at least 1; omit to reuse the previous value.
            replacement_timeframe_code: Updated timeframe code; omit to reuse the previous value.
            budget_band_code: Updated USD band code; omit to reuse the previous value.
            budget_evidence_note: Optional budget evidence note for the new version.
            decision_maker_confirmed: Updated decision-maker flag; omit to reuse the previous value.
            decision_maker_name: Updated decision-maker name.
            decision_maker_title: Updated decision-maker title.
            decision_maker_role_code: Updated role code from the decision_maker_role catalog.
            current_equipment_note: Optional updated equipment note.
            competitor_note: Optional updated competitor note.

        Returns:
            New case summary, the superseded version summary (still readable) and the new CURRENT version
            with its facts and cited lineage version.
        """
        try:
            reference = _check_str(qualification_reference, "qualification_reference", blank_ok=False)
            case = self._case(reference)
            if case.case_state == "VOID":
                raise _Refusal(
                    "CASE_VOID",
                    f"Case {reference} is void; no further decision can be issued on it.",
                    "qualification_reference",
                )
            current = self._current_version(case)
            if current is None:
                raise _Refusal(
                    "NO_CURRENT_DECISION",
                    f"Case {reference} has no current decision; use qualify_lead or disqualify_lead.",
                    "qualification_reference",
                )
            base = _check_int(base_version_number, "base_version_number", minimum=1)
            if base != current.version_number:
                raise _Refusal(
                    "STALE_VERSION",
                    f"base_version_number {base} is not the current version; version "
                    f"{current.version_number} is current.",
                    "base_version_number",
                )
            chosen = _check_code(decision, "decision", ["QUALIFIED", "DISQUALIFIED"])
            lead = self._active_lead(case.lead_reference)
            if lead.lineage_version != current.lead_lineage_version_cited:
                raise _Refusal(
                    "LEAD_LINEAGE_CHANGED",
                    f"Lead {lead.lead_reference} lineage is now {lead.lineage_version} but version "
                    f"{current.version_number} cited {current.lead_lineage_version_cited}; "
                    "use reopen_qualification first.",
                    "lead_reference",
                )
            catalog = QUALIFIED_REASON_CODES if chosen == "QUALIFIED" else DISQUALIFIED_REASON_CODES
            code = _check_code(reason_code, "reason_code", catalog)
            note = None if decision_note is None else _check_str(decision_note, "decision_note")
            if chosen == "DISQUALIFIED" and (note is None or not note.strip()):
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "decision_note is required when decision is DISQUALIFIED.",
                    "decision_note",
                )
            comments = (
                None
                if qualification_comments is None
                else _check_str(qualification_comments, "qualification_comments")
            )
            updates = self._fact_params(
                need_summary,
                site_count,
                replacement_timeframe_code,
                budget_band_code,
                budget_evidence_note,
                decision_maker_confirmed,
                decision_maker_name,
                decision_maker_title,
                decision_maker_role_code,
                current_equipment_note,
                competitor_note,
            )
            merged = {name: None for name in FACT_FIELDS}
            if current.facts is not None:
                merged.update(current.facts.model_dump())
            draft = self.config.drafts.get(reference)
            if draft is not None:
                for name in FACT_FIELDS:
                    value = getattr(draft, name)
                    if value is not None:
                        merged[name] = value
            merged.update(updates)
            facts = QualificationFacts(**merged)
            if chosen == "QUALIFIED":
                missing = self._missing_facts(facts)
                if missing:
                    raise _Refusal(
                        "MISSING_FACTS",
                        "Qualification requires the missing fact groups before a decision can be issued.",
                        "facts",
                        missing_fields=missing,
                    )
            current.version_status = "SUPERSEDED"
            current.reopen_reason = None
            version = self._issue_version(
                case, lead, chosen, code, note, comments, facts, current.version_number
            )
            self._append_event(
                "SUPERSEDED",
                case.lead_reference,
                reference,
                version.version_number,
                {
                    "decision": chosen,
                    "reason_code": code,
                    "superseded_version_number": current.version_number,
                },
            )
            out = self._decision_response(case, version)
            out["superseded_version"] = {
                "version_number": current.version_number,
                "decision": current.decision,
                "reason_code": current.reason_code,
                "version_status": current.version_status,
            }
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def reopen_qualification(self, qualification_reference: str, reopen_reason: str) -> dict:
        """Pull a standing decision back for re-work, leaving the case with no current version.

        Args:
            qualification_reference: Case whose current decision is being pulled back.
            reopen_reason: Why the decision no longer stands, e.g. LEAD_LINEAGE_CHANGED, MERGE_CORRECTED, LEAD_VOIDED, FACTS_CHANGED_BY_CUSTOMER or MANAGER_REVIEW.

        Returns:
            Case summary (case_state REOPENED, current_version_number null) and the retired version with
            its reopen reason; numbering continues from the highest existing version.
        """
        try:
            reference = _check_str(qualification_reference, "qualification_reference", blank_ok=False)
            case = self._case(reference)
            if case.case_state == "VOID":
                raise _Refusal(
                    "CASE_VOID",
                    f"Case {reference} is void; no current decision can be reopened.",
                    "qualification_reference",
                )
            current = self._current_version(case)
            if current is None:
                raise _Refusal(
                    "NO_CURRENT_DECISION",
                    f"Case {reference} has no current decision to reopen.",
                    "qualification_reference",
                )
            reason = _check_str(reopen_reason, "reopen_reason", blank_ok=False)
            current.version_status = "REOPENED"
            current.reopen_reason = reason
            case.case_state = "REOPENED"
            case.current_version_number = None
            self._append_event(
                "REOPENED",
                case.lead_reference,
                reference,
                None,
                {
                    "retired_version_number": current.version_number,
                    "reopen_reason": reason,
                },
            )
            return {
                "qualification_reference": case.qualification_reference,
                "lead_reference": case.lead_reference,
                "case_state": case.case_state,
                "current_version_number": case.current_version_number,
                "retired_version": {
                    "version_number": current.version_number,
                    "decision": current.decision,
                    "reason_code": current.reason_code,
                    "version_status": current.version_status,
                    "reopen_reason": current.reopen_reason,
                },
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def correct_qualification(
        self,
        qualification_reference: str,
        version_number: int,
        decision: Optional[str] = None,
        new_lead_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        decision_note: Optional[str] = None,
        qualification_comments: Optional[str] = None,
        decided_at: Optional[Instant] = None,
        need_summary: Optional[str] = None,
        site_count: Optional[int] = None,
        replacement_timeframe_code: Optional[str] = None,
        budget_band_code: Optional[str] = None,
        budget_evidence_note: Optional[str] = None,
        decision_maker_confirmed: Optional[bool] = None,
        decision_maker_name: Optional[str] = None,
        decision_maker_title: Optional[str] = None,
        decision_maker_role_code: Optional[str] = None,
        current_equipment_note: Optional[str] = None,
        competitor_note: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed value on an issued version without rewriting its decision or status.

        Every change appends a corrections entry holding the prior and new value, so the earlier values
        stay readable. Re-pointing to another lead is refused while a CURRENT version exists or when the
        target lead already has a non-void case.

        Args:
            qualification_reference: Case holding the version to correct.
            version_number: Version being corrected.
            decision: The decision the version is believed to carry; any value other than the stored decision is refused.
            new_lead_reference: Correct surviving lead reference when the case was keyed on the wrong lead; only while no CURRENT version exists.
            reason_code: Replacement reason code from the same decision family as the version.
            decision_note: Corrected decision note.
            qualification_comments: Corrected free-text comment.
            decided_at: Corrected ISO 8601 decision instant; must be at or after the lead's lead_received_at and not after current_time.
            need_summary: Corrected need summary.
            site_count: Corrected site count, integer at least 1.
            replacement_timeframe_code: Corrected timeframe code from the catalog.
            budget_band_code: Corrected USD budget band code from the catalog.
            budget_evidence_note: Corrected budget evidence note.
            decision_maker_confirmed: Corrected decision-maker flag.
            decision_maker_name: Corrected decision-maker name.
            decision_maker_title: Corrected decision-maker title.
            decision_maker_role_code: Corrected role code from the catalog.
            current_equipment_note: Corrected equipment note.
            competitor_note: Corrected competitor note.

        Returns:
            Case summary and the corrected version with its corrections list, unchanged version_number,
            decision and version_status.
        """
        try:
            reference = _check_str(qualification_reference, "qualification_reference", blank_ok=False)
            case = self._case(reference)
            number = _check_int(version_number, "version_number", minimum=1)
            version = None
            for candidate in self._case_versions(reference):
                if candidate.version_number == number:
                    version = candidate
                    break
            if version is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Case {reference} has no version {number}.",
                    "version_number",
                )
            if decision is not None:
                supplied = _check_code(decision, "decision", ["QUALIFIED", "DISQUALIFIED"])
                if supplied != version.decision:
                    raise _Refusal(
                        "DECISION_CHANGE_REQUIRES_SUPERSEDE",
                        f"Correction cannot change decision {version.decision} to {supplied}; "
                        "use supersede_qualification.",
                        "decision",
                    )
            changes: Dict[str, tuple] = {}
            catalog = (
                QUALIFIED_REASON_CODES if version.decision == "QUALIFIED" else DISQUALIFIED_REASON_CODES
            )
            if reason_code is not None:
                code = _check_code(reason_code, "reason_code", catalog)
                changes["reason_code"] = (version.reason_code, code)
            if decision_note is not None:
                note = _check_str(decision_note, "decision_note")
                if version.decision == "DISQUALIFIED" and not note.strip():
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "decision_note must not be blank on a DISQUALIFIED version.",
                        "decision_note",
                    )
                changes["decision_note"] = (version.decision_note, note)
            if qualification_comments is not None:
                comments = _check_str(qualification_comments, "qualification_comments")
                changes["qualification_comments"] = (version.qualification_comments, comments)
            new_decided = None
            if decided_at is not None:
                parsed = _parse_instant(decided_at, "decided_at")
                now = self._now()
                lead_for_bound = self.config.leads.get(case.lead_reference)
                if lead_for_bound is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"Case {reference} names lead {case.lead_reference} which is not mirrored.",
                        "lead_reference",
                    )
                received = _parse_instant(lead_for_bound.lead_received_at, "lead_received_at")
                if parsed < received or parsed > now:
                    raise _Refusal(
                        "DECIDED_AT_OUT_OF_RANGE",
                        f"decided_at must fall between the lead's received instant "
                        f"{lead_for_bound.lead_received_at} and current_time {self.config.current_time}.",
                        "decided_at",
                    )
                changes["decided_at"] = (version.decided_at, _utc_str(parsed))
                new_decided = parsed
            fact_updates = self._fact_params(
                need_summary,
                site_count,
                replacement_timeframe_code,
                budget_band_code,
                budget_evidence_note,
                decision_maker_confirmed,
                decision_maker_name,
                decision_maker_title,
                decision_maker_role_code,
                current_equipment_note,
                competitor_note,
            )
            facts_current = (
                version.facts.model_dump()
                if version.facts is not None
                else {name: None for name in FACT_FIELDS}
            )
            for name, value in fact_updates.items():
                changes[name] = (facts_current.get(name), value)
            new_lead = None
            if new_lead_reference is not None:
                target_ref = _check_str(new_lead_reference, "new_lead_reference", blank_ok=False)
                if target_ref == case.lead_reference:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"new_lead_reference is already the lead on case {reference}.",
                        "new_lead_reference",
                    )
                if case.current_version_number is not None:
                    raise _Refusal(
                        "CASE_DECIDED",
                        f"Case {reference} has current version {case.current_version_number}; "
                        "reopen_qualification before re-pointing the case at another lead.",
                        "new_lead_reference",
                    )
                target = self.config.leads.get(target_ref)
                if target is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"No mirrored lead {target_ref} on file; mirror it from LeadInbox first.",
                        "new_lead_reference",
                    )
                if target.lead_state != "ACTIVE":
                    raise _Refusal(
                        "LEAD_NOT_ACTIVE",
                        f"Lead {target_ref} is {target.lead_state}; only an ACTIVE lead can carry a case.",
                        "new_lead_reference",
                    )
                if self._live_case(target_ref) is not None:
                    raise _Refusal(
                        "TARGET_LEAD_HAS_CASE",
                        f"Lead {target_ref} already has a live qualification case.",
                        "new_lead_reference",
                    )
                new_lead = target
                changes["lead_reference"] = (case.lead_reference, target_ref)
            if not changes:
                raise _Refusal(
                    "NOTHING_TO_CORRECT",
                    "Supply at least one value to correct on this version.",
                    "version_number",
                )
            corrected_at = _utc_str(self._now())
            entry = CorrectionEntry(corrected_at=corrected_at)
            for name, (old, new) in changes.items():
                entry.fields[name] = CorrectionChange(from_value=old, to_value=new)
            version.corrections.append(entry)
            if "reason_code" in changes:
                version.reason_code = changes["reason_code"][1]
            if "decision_note" in changes:
                version.decision_note = changes["decision_note"][1]
            if "qualification_comments" in changes:
                version.qualification_comments = changes["qualification_comments"][1]
            if new_decided is not None:
                version.decided_at = _utc_str(new_decided)
                version.decided_at_local = self._local_str(new_decided)
                if case.current_version_number == version.version_number:
                    case.last_decided_at = version.decided_at
            if fact_updates:
                for name, value in fact_updates.items():
                    facts_current[name] = value
                version.facts = QualificationFacts(**facts_current)
            if new_lead is not None:
                case.lead_reference = new_lead.lead_reference
                case.lead_lineage_version_cited = new_lead.lineage_version
                version.lead_lineage_version_cited = new_lead.lineage_version
            self._append_event(
                "CORRECTED",
                case.lead_reference,
                reference,
                case.current_version_number,
                {"corrected_fields": sorted(changes), "version_number": number},
            )
            out = self._decision_response(case, version)
            out["version"]["corrected"] = True
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def void_qualification(self, qualification_reference: str, void_reason: str) -> dict:
        """Withdraw a whole case opened against a wrong reference, keeping every version readable.

        Args:
            qualification_reference: Case to void.
            void_reason: Why the case is withdrawn, e.g. WRONG_COMPANY or WRONG_LEAD_REFERENCE.

        Returns:
            The voided case with void_reason, current_version_number null and its version chain; the
            standing read reports CASE_VOID and the lead itself is untouched.
        """
        try:
            reference = _check_str(qualification_reference, "qualification_reference", blank_ok=False)
            case = self._case(reference)
            if case.case_state == "VOID":
                raise _Refusal(
                    "CASE_VOID",
                    f"Case {reference} is already void.",
                    "qualification_reference",
                )
            reason = _check_str(void_reason, "void_reason", blank_ok=False)
            current = self._current_version(case)
            if current is not None:
                current.version_status = "VOID"
            case.case_state = "VOID"
            case.void_reason = reason
            case.current_version_number = None
            versions = [
                {
                    "version_number": row.version_number,
                    "decision": row.decision,
                    "reason_code": row.reason_code,
                    "version_status": row.version_status,
                    "decided_at": row.decided_at,
                }
                for row in sorted(
                    self._case_versions(reference), key=lambda row: row.version_number
                )
            ]
            self._append_event(
                "VOIDED",
                case.lead_reference,
                reference,
                None,
                {"void_reason": reason},
            )
            return {
                "qualification_reference": case.qualification_reference,
                "lead_reference": case.lead_reference,
                "case_state": case.case_state,
                "void_reason": case.void_reason,
                "current_version_number": case.current_version_number,
                "versions": versions,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_lead(self, lead_reference: str) -> dict:
        """Read one mirrored lead together with the case currently keyed on it.

        Args:
            lead_reference: Mirrored lead reference.

        Returns:
            The stored mirror, the live qualification summary (qualification_reference, case_state,
            current_version_number, last_decided_at; null when no live case exists) and
            voided_case_count for that lead.
        """
        try:
            reference = _check_str(lead_reference, "lead_reference", blank_ok=False)
            lead = self.config.leads.get(reference)
            if lead is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"No mirrored lead {reference} on file; mirror it from LeadInbox first.",
                    "lead_reference",
                )
            case = self._live_case(reference)
            voided = sum(
                1
                for candidate in self.config.qualifications.values()
                if candidate.lead_reference == reference and candidate.case_state == "VOID"
            )
            out = self._lead_public(lead)
            out["qualification"] = (
                None
                if case is None
                else {
                    "qualification_reference": case.qualification_reference,
                    "case_state": case.case_state,
                    "current_version_number": case.current_version_number,
                    "last_decided_at": case.last_decided_at,
                }
            )
            out["voided_case_count"] = voided
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_leads(
        self,
        lead_state: Optional[str] = None,
        intake_channel: Optional[str] = None,
        source_campaign_code: Optional[str] = None,
        company_query: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Discover mirrored leads by state, channel, campaign code or company, newest mirror first.

        Args:
            lead_state: Filter by ACTIVE, MERGED or VOID.
            intake_channel: Filter by WEBSITE_FORM or EXPO_BADGE_SCAN.
            source_campaign_code: Exact campaign code filter, e.g. the Inland Hospitality Expo 2026 code.
            company_query: Case-insensitive substring match on company_name.
            limit: Page size 1-100; defaults to 25.
            offset: Zero-based offset; defaults to 0.

        Returns:
            Page object with total, limit, offset and leads (each lead summary carries the live
            qualification_reference and case_state, both null when no case exists).
        """
        try:
            state_filter = (
                None if lead_state is None else _check_code(lead_state, "lead_state", LEAD_STATES)
            )
            channel_filter = (
                None
                if intake_channel is None
                else _check_code(intake_channel, "intake_channel", INTAKE_CHANNELS)
            )
            campaign_filter = (
                None
                if source_campaign_code is None
                else _check_str(source_campaign_code, "source_campaign_code", blank_ok=False)
            )
            company_filter = (
                None if company_query is None else _check_str(company_query, "company_query")
            )
            page_limit = 25 if limit is None else _check_int(limit, "limit", minimum=1)
            if page_limit > 100:
                raise _Refusal("VALIDATION_ERROR", "limit must be between 1 and 100.", "limit")
            page_offset = 0 if offset is None else _check_int(offset, "offset", minimum=0)

            rows = []
            for lead in self.config.leads.values():
                if state_filter is not None and lead.lead_state != state_filter:
                    continue
                if channel_filter is not None and lead.intake_channel != channel_filter:
                    continue
                if campaign_filter is not None and lead.source_campaign_code != campaign_filter:
                    continue
                if company_filter is not None and company_filter.lower() not in lead.company_name.lower():
                    continue
                case = self._live_case(lead.lead_reference)
                rows.append(
                    {
                        "lead_reference": lead.lead_reference,
                        "lineage_version": lead.lineage_version,
                        "lead_state": lead.lead_state,
                        "merged_into_lead_reference": lead.merged_into_lead_reference,
                        "intake_channel": lead.intake_channel,
                        "source_campaign_code": lead.source_campaign_code,
                        "company_name": lead.company_name,
                        "city": lead.city,
                        "state": lead.state,
                        "lead_received_at": lead.lead_received_at,
                        "mirrored_at": lead.mirrored_at,
                        "qualification_reference": case.qualification_reference if case else None,
                        "case_state": case.case_state if case else None,
                    }
                )
            rows.sort(key=lambda row: (-_instant_key(row["mirrored_at"]), row["lead_reference"]))
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            return {"total": total, "limit": page_limit, "offset": page_offset, "leads": page}
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_qualification(self, qualification_reference: str) -> dict:
        """Read one qualification case with its full version chain, frozen facts and correction history.

        Args:
            qualification_reference: Case reference to read.

        Returns:
            Case summary plus the lead's mirrored state and lineage, the stored draft (null when none) and
            every version newest first with facts, both decision timestamps, status, supersession link and
            corrections.
        """
        try:
            reference = _check_str(qualification_reference, "qualification_reference", blank_ok=False)
            case = self._case(reference)
            lead = self.config.leads.get(case.lead_reference)
            draft = self.config.drafts.get(reference)
            rows = sorted(
                self._case_versions(reference),
                key=lambda row: -row.version_number,
            )
            out = self._case_summary(case)
            out["lead_state"] = lead.lead_state if lead else None
            out["lead_lineage_version"] = lead.lineage_version if lead else None
            out["draft"] = self._draft_public(draft) if draft is not None else None
            out["versions"] = [self._version_public(row) for row in rows]
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_qualifications(
        self,
        case_state: Optional[str] = None,
        lead_reference: Optional[str] = None,
        decision: Optional[str] = None,
        reason_code: Optional[str] = None,
        decision_window_start: Optional[Instant] = None,
        decision_window_end: Optional[Instant] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Discover qualification cases by state, lead, decision, reason code or decision window.

        Filters combine with AND and all are optional; results are most recently decided first with
        undecided cases last.

        Args:
            case_state: OPEN, QUALIFIED, DISQUALIFIED, REOPENED or VOID.
            lead_reference: Exact lead reference filter.
            decision: QUALIFIED or DISQUALIFIED, matched on the current version.
            reason_code: Exact reason code on the current version.
            decision_window_start: Inclusive ISO 8601 lower bound on last_decided_at.
            decision_window_end: Inclusive ISO 8601 upper bound on last_decided_at.
            limit: Page size 1-100; defaults to 25.
            offset: Zero-based offset; defaults to 0.

        Returns:
            Page object with total, limit, offset and qualifications (each carries company_name,
            case_state, current_version_number, decision, reason_code and last_decided_at).
        """
        try:
            state_filter = None if case_state is None else _check_code(case_state, "case_state", CASE_STATES)
            lead_filter = (
                None if lead_reference is None else _check_str(lead_reference, "lead_reference", blank_ok=False)
            )
            decision_filter = (
                None if decision is None else _check_code(decision, "decision", ["QUALIFIED", "DISQUALIFIED"])
            )
            reason_filter = None if reason_code is None else _check_str(reason_code, "reason_code", blank_ok=False)
            start = (
                None
                if decision_window_start is None
                else _parse_instant(decision_window_start, "decision_window_start")
            )
            end = (
                None
                if decision_window_end is None
                else _parse_instant(decision_window_end, "decision_window_end")
            )
            page_limit = 25 if limit is None else _check_int(limit, "limit", minimum=1)
            if page_limit > 100:
                raise _Refusal("VALIDATION_ERROR", "limit must be between 1 and 100.", "limit")
            page_offset = 0 if offset is None else _check_int(offset, "offset", minimum=0)
            rows = []
            for case in self.config.qualifications.values():
                if state_filter is not None and case.case_state != state_filter:
                    continue
                if lead_filter is not None and case.lead_reference != lead_filter:
                    continue
                current = self._current_version(case)
                if decision_filter is not None and (current is None or current.decision != decision_filter):
                    continue
                if reason_filter is not None and (current is None or current.reason_code != reason_filter):
                    continue
                if start is not None:
                    if case.last_decided_at is None:
                        continue
                    if _instant_key(case.last_decided_at) < start.timestamp():
                        continue
                if end is not None:
                    if case.last_decided_at is None:
                        continue
                    if _instant_key(case.last_decided_at) > end.timestamp():
                        continue
                lead = self.config.leads.get(case.lead_reference)
                rows.append(
                    {
                        "qualification_reference": case.qualification_reference,
                        "lead_reference": case.lead_reference,
                        "company_name": lead.company_name if lead else None,
                        "case_state": case.case_state,
                        "current_version_number": case.current_version_number,
                        "decision": current.decision if current else None,
                        "reason_code": current.reason_code if current else None,
                        "last_decided_at": case.last_decided_at,
                    }
                )
            rows.sort(
                key=lambda row: (
                    0 if row["last_decided_at"] else 1,
                    -_instant_key(row["last_decided_at"]),
                    row["qualification_reference"],
                )
            )
            total = len(rows)
            return {
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
                "qualifications": rows[page_offset: page_offset + page_limit],
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_qualification_standing(self, lead_reference: str) -> dict:
        """Read the single standing record downstream conversion and campaign enrolment consume for one lead.

        Succeeds whether or not the qualification stands: convertible is true only for a CURRENT QUALIFIED
        version on an ACTIVE lead whose mirrored lineage_version equals the version's cited lineage.

        Args:
            lead_reference: Mirrored lead reference downstream conversion is keyed on.

        Returns:
            Record with convertible, refusal_reason and refusal_message, the stable qualification_reference,
            version_number, decision, reason_code, cited and mirrored lineage versions, the facts snapshot and
            the company, contact, email, phone, city, state, source_campaign_code and intake_channel to carry forward.
        """
        try:
            reference = _check_str(lead_reference, "lead_reference", blank_ok=False)
            lead = self.config.leads.get(reference)
            if lead is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"No mirrored lead {reference} on file; mirror it from LeadInbox first.",
                    "lead_reference",
                )
            case = self._live_case(reference)
            if case is None:
                case = self._void_case(reference)
            if case is None:
                return {
                    "convertible": False,
                    "refusal_reason": "NO_QUALIFICATION",
                    "refusal_message": f"Lead {reference} has no qualification case on file.",
                    "qualification_reference": None,
                    "version_number": None,
                    "decision": None,
                    "reason_code": None,
                    "case_state": None,
                    "lead_reference": lead.lead_reference,
                    "lead_state": lead.lead_state,
                    "lead_lineage_version_cited": None,
                    "lead_lineage_version": lead.lineage_version,
                    "decided_at": None,
                    "facts": None,
                    "company_name": lead.company_name,
                    "contact_first_name": lead.contact_first_name,
                    "contact_last_name": lead.contact_last_name,
                    "email": lead.email,
                    "phone": lead.phone,
                    "city": lead.city,
                    "state": lead.state,
                    "source_campaign_code": lead.source_campaign_code,
                    "intake_channel": lead.intake_channel,
                }
            current = self._current_version(case)
            rows = self._case_versions(case.qualification_reference)
            last = current
            if last is None and rows:
                last = max(rows, key=lambda row: row.version_number)
            refusal: Optional[str] = None
            message: Optional[str] = None
            if case.case_state == "VOID":
                refusal = "CASE_VOID"
                message = (
                    f"Case {case.qualification_reference} is void ({case.void_reason}); "
                    "open a new case against a corrected lead reference."
                )
            elif lead.lead_state != "ACTIVE":
                refusal = "LEAD_NOT_ACTIVE"
                if lead.lead_state == "MERGED":
                    message = (
                        f"Lead {reference} is MERGED; work the survivor "
                        f"{lead.merged_into_lead_reference} instead."
                    )
                else:
                    message = f"Lead {reference} is VOID; no qualification can stand."
            elif current is None:
                refusal = "NO_CURRENT_DECISION"
                message = (
                    f"Case {case.qualification_reference} has no current decision; "
                    "record the next qualified or disqualified decision."
                )
            elif current.decision == "DISQUALIFIED":
                refusal = "DISQUALIFIED"
                message = (
                    f"Case {case.qualification_reference} was disqualified with reason "
                    f"{current.reason_code}."
                )
            elif current.lead_lineage_version_cited != lead.lineage_version:
                refusal = "LEAD_LINEAGE_CHANGED"
                message = (
                    f"Lead {reference} lineage advanced to {lead.lineage_version}; "
                    "reopen the qualification and record a new decision."
                )
            return {
                "convertible": refusal is None,
                "refusal_reason": refusal,
                "refusal_message": message,
                "qualification_reference": case.qualification_reference,
                "version_number": last.version_number if last else None,
                "decision": last.decision if last else None,
                "reason_code": last.reason_code if last else None,
                "case_state": case.case_state,
                "lead_reference": lead.lead_reference,
                "lead_state": lead.lead_state,
                "lead_lineage_version_cited": last.lead_lineage_version_cited if last else None,
                "lead_lineage_version": lead.lineage_version,
                "decided_at": last.decided_at if last else None,
                "facts": last.facts.model_dump() if last is not None and last.facts is not None else None,
                "company_name": lead.company_name,
                "contact_first_name": lead.contact_first_name,
                "contact_last_name": lead.contact_last_name,
                "email": lead.email,
                "phone": lead.phone,
                "city": lead.city,
                "state": lead.state,
                "source_campaign_code": lead.source_campaign_code,
                "intake_channel": lead.intake_channel,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_qualification_events(
        self,
        lead_reference: Optional[str] = None,
        qualification_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        occurred_at_start: Optional[Instant] = None,
        occurred_at_end: Optional[Instant] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Read the append-only audit trail of one lead or case, oldest event first.

        Args:
            lead_reference: Lead whose mirror and case events are wanted.
            qualification_reference: Case whose events are wanted; when both are supplied they must agree.
            event_type: LEAD_MIRRORED, LEAD_STANDING_RECORDED, DRAFT_SAVED, DRAFT_DISCARDED, QUALIFIED, DISQUALIFIED, SUPERSEDED, REOPENED, CORRECTED or VOIDED.
            occurred_at_start: Inclusive ISO 8601 lower bound on occurred_at.
            occurred_at_end: Inclusive ISO 8601 upper bound on occurred_at.
            limit: Page size 1-200; defaults to 50.
            offset: Zero-based offset; defaults to 0.

        Returns:
            Page object with total, limit, offset and events (each with event_id, event_type, occurred_at,
            lead_reference, qualification_reference, version_number_after and change details).
        """
        try:
            if lead_reference is None and qualification_reference is None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "Supply lead_reference or qualification_reference.",
                    "lead_reference",
                )
            lead_filter = (
                None if lead_reference is None else _check_str(lead_reference, "lead_reference", blank_ok=False)
            )
            case_filter = (
                None
                if qualification_reference is None
                else _check_str(qualification_reference, "qualification_reference", blank_ok=False)
            )
            if case_filter is not None and case_filter not in self.config.qualifications:
                raise _Refusal(
                    "NOT_FOUND",
                    f"No qualification case {case_filter} on file.",
                    "qualification_reference",
                )
            if lead_filter is not None and case_filter is not None:
                if self.config.qualifications[case_filter].lead_reference != lead_filter:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"Case {case_filter} is not keyed on lead {lead_filter}.",
                        "lead_reference",
                    )
            type_filter = None if event_type is None else _check_code(event_type, "event_type", EVENT_TYPES)
            start = (
                None
                if occurred_at_start is None
                else _parse_instant(occurred_at_start, "occurred_at_start")
            )
            end = (
                None if occurred_at_end is None else _parse_instant(occurred_at_end, "occurred_at_end")
            )
            page_limit = 50 if limit is None else _check_int(limit, "limit", minimum=1)
            if page_limit > 200:
                raise _Refusal("VALIDATION_ERROR", "limit must be between 1 and 200.", "limit")
            page_offset = 0 if offset is None else _check_int(offset, "offset", minimum=0)
            rows = []
            for event in self.config.events.values():
                if type_filter is not None and event.event_type != type_filter:
                    continue
                if lead_filter is not None and event.lead_reference != lead_filter:
                    continue
                if case_filter is not None and event.qualification_reference != case_filter:
                    continue
                if start is not None and _instant_key(event.occurred_at) < start.timestamp():
                    continue
                if end is not None and _instant_key(event.occurred_at) > end.timestamp():
                    continue
                rows.append(
                    {
                        "event_id": event.event_id,
                        "event_type": event.event_type,
                        "occurred_at": event.occurred_at,
                        "lead_reference": event.lead_reference,
                        "qualification_reference": event.qualification_reference,
                        "version_number_after": event.version_number_after,
                        "details": dict(event.details),
                    }
                )
            rows.sort(key=lambda row: (_instant_key(row["occurred_at"]), row["event_id"]))
            total = len(rows)
            return {
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
                "events": rows[page_offset: page_offset + page_limit],
            }
        except _Refusal as exc:
            return exc.payload


TOOL_CLASS = LeadDesk
