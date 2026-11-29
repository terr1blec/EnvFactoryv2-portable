"""LeadForms member: Camino Media's lead-form register, Santa Fe, New Mexico."""

import functools
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # America/Denver is the agency zone (MDT, UTC-06:00, through July 2026).
    from zoneinfo import ZoneInfo

    DENVER_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover - tzdata unavailable
    DENVER_TZ = timezone(timedelta(hours=-6))


def parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant that must carry an explicit UTC offset."""
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry an explicit UTC offset")
    return parsed


def denver_text(moment: datetime) -> str:
    """Render an instant in America/Denver with second precision."""
    return moment.astimezone(DENVER_TZ).replace(microsecond=0).isoformat()


FORM_CODE_RE = re.compile(r"^[A-Z0-9]+(-[A-Z0-9]+)*$")
FIELD_KEY_RE = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")

TRACKING_SOURCE_CODES: List[Dict[str, str]] = [
    {"code": "TRAIL-SEARCH", "channel_code": "PAID_SEARCH"},
    {"code": "TRAIL-SOCIAL", "channel_code": "PAID_SOCIAL"},
    {"code": "TRAIL-RADIO", "channel_code": "LOCAL_RADIO"},
]
SOURCE_CODE_SET = [item["code"] for item in TRACKING_SOURCE_CODES]
FIELD_TYPES = ["TEXT", "EMAIL", "PHONE", "TEXTAREA", "SELECT", "CHECKBOX", "HIDDEN"]
CONSENT_DECISIONS = ["GRANTED", "NOT_GRANTED"]
FORM_VERSION_STATUSES = ["DRAFT", "LIVE", "SUPERSEDED", "WITHDRAWN"]
SUBMISSION_STATES = ["RECORDED", "WITHDRAWN"]
CORRECTION_REASON_CODES = [
    "EMAIL_TYPO",
    "NAME_TYPO",
    "WRONG_SUBMISSION_TIME",
    "WRONG_SOURCE_CODE",
    "CONSENT_RESTATED",
    "WRONG_FIELD_VALUE",
]
WITHDRAWAL_REASON_CODES = [
    "TEST_SUBMISSION",
    "DUPLICATE_SUBMISSION",
    "SPAM",
    "SUBJECT_REMOVAL_REQUEST",
    "WRONG_FORM",
    "CAPTURED_IN_ERROR",
]
RESTORE_REASON_CODES = ["WITHDRAWN_IN_ERROR", "SUBJECT_RECONSIDERED"]
VERSION_WITHDRAWAL_REASON_CODES = [
    "WRONG_SOURCE_CODE",
    "WRONG_CONSENT_WORDING",
    "WRONG_FIELDS",
    "FORM_RETIRED",
]

CONSENT_WORDING_V1 = (
    "I agree that Camino Media may share my details with Rio Grande Outfitters "
    "and contact me about my enquiry."
)

FieldType = Literal["TEXT", "EMAIL", "PHONE", "TEXTAREA", "SELECT", "CHECKBOX", "HIDDEN"]
VersionStatus = Literal["DRAFT", "LIVE", "SUPERSEDED", "WITHDRAWN"]
ConsentDecision = Literal["GRANTED", "NOT_GRANTED"]
SubmissionState = Literal["RECORDED", "WITHDRAWN"]
EventType = Literal["RECORDED", "CORRECTED", "WITHDRAWN", "RESTORED"]
SourceCode = Literal["TRAIL-SEARCH", "TRAIL-SOCIAL", "TRAIL-RADIO"]
CorrectionReasonCode = Literal[
    "EMAIL_TYPO",
    "NAME_TYPO",
    "WRONG_SUBMISSION_TIME",
    "WRONG_SOURCE_CODE",
    "CONSENT_RESTATED",
    "WRONG_FIELD_VALUE",
]
WithdrawalReasonCode = Literal[
    "TEST_SUBMISSION",
    "DUPLICATE_SUBMISSION",
    "SPAM",
    "SUBJECT_REMOVAL_REQUEST",
    "WRONG_FORM",
    "CAPTURED_IN_ERROR",
]
RestoreReasonCode = Literal["WITHDRAWN_IN_ERROR", "SUBJECT_RECONSIDERED"]
VersionWithdrawalReasonCode = Literal[
    "WRONG_SOURCE_CODE",
    "WRONG_CONSENT_WORDING",
    "WRONG_FIELDS",
    "FORM_RETIRED",
]
EventReasonCode = Literal[
    "EMAIL_TYPO",
    "NAME_TYPO",
    "WRONG_SUBMISSION_TIME",
    "WRONG_SOURCE_CODE",
    "CONSENT_RESTATED",
    "WRONG_FIELD_VALUE",
    "TEST_SUBMISSION",
    "DUPLICATE_SUBMISSION",
    "SPAM",
    "SUBJECT_REMOVAL_REQUEST",
    "WRONG_FORM",
    "CAPTURED_IN_ERROR",
    "WITHDRAWN_IN_ERROR",
    "SUBJECT_RECONSIDERED",
]


class FormField(BaseModel):
    field_key: str = Field(description="Lowercase snake_case key, unique in the version.")
    label: str = Field(description="Label shown to the submitter.")
    field_type: FieldType = Field(description="One of the served field types.")
    required: bool = Field(description="Whether an answer is mandatory.")
    display_order: int = Field(description="Unique positive display position.")
    options: List[str] = Field(default_factory=list, description="Allowed values for SELECT and CHECKBOX.")


class FormVersion(BaseModel):
    form_code: str
    version_number: int
    status: VersionStatus
    tracking_source_code: SourceCode
    consent_wording_text: str
    consent_required: bool
    fields: List[FormField] = Field(default_factory=list)
    submit_label: str
    change_note: str
    published_at: Optional[str] = None
    superseded_by_version: Optional[int] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason_code: Optional[VersionWithdrawalReasonCode] = None
    withdrawal_note: Optional[str] = None
    created_at: str
    updated_at: str


class OriginalValues(BaseModel):
    email_address: str
    submitted_at: str
    tracking_source_code: SourceCode
    consent_decision: ConsentDecision
    field_answers: Dict[str, str] = Field(default_factory=dict)


class Submission(BaseModel):
    submission_reference: str
    form_code: str
    form_version_number: int
    email_address: str
    email_normalized: str
    submitted_at: str
    received_at: str
    tracking_source_code: SourceCode
    consent_decision: ConsentDecision
    consent_wording_version: int
    consent_stated_at: str
    field_answers: Dict[str, str] = Field(default_factory=dict)
    external_submission_reference: Optional[str] = None
    state: SubmissionState
    revision_number: int
    original_values: OriginalValues
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = None
    withdrawal_note: Optional[str] = None
    withdrawn_at: Optional[str] = None
    restored_at: Optional[str] = None
    created_at: str
    updated_at: str


class SubmissionEvent(BaseModel):
    event_id: str
    submission_reference: str
    event_type: EventType
    occurred_at: str
    revision_number_after: int
    changed_fields: Dict[str, Dict[str, Union[str, int, Dict[str, str], None]]] = Field(
        default_factory=dict
    )
    reason_code: Optional[EventReasonCode] = None
    note: Optional[str] = None


class LeadForm(BaseModel):
    form_code: str
    form_name: str
    client_reference: str
    latest_version_number: int
    live_version_number: Optional[int] = None
    created_at: str
    updated_at: str


def _opening_forms() -> Dict[str, LeadForm]:
    return {
        "TRAIL-GUIDE": LeadForm(
            form_code="TRAIL-GUIDE",
            form_name="Trail Days Guide Download",
            client_reference="Rio Grande Outfitters",
            latest_version_number=1,
            live_version_number=1,
            created_at="2026-07-14T16:20:00-06:00",
            updated_at="2026-07-15T09:40:00-06:00",
        )
    }


def _opening_versions() -> Dict[str, FormVersion]:
    version = FormVersion(
        form_code="TRAIL-GUIDE",
        version_number=1,
        status="LIVE",
        tracking_source_code="TRAIL-SEARCH",
        consent_wording_text=CONSENT_WORDING_V1,
        consent_required=True,
        fields=[
            FormField(
                field_key="email",
                label="Email address",
                field_type="EMAIL",
                required=True,
                display_order=1,
                options=[],
            ),
            FormField(
                field_key="full_name",
                label="Full name",
                field_type="TEXT",
                required=False,
                display_order=2,
                options=[],
            ),
        ],
        submit_label="Send me the guide",
        change_note="Initial Trail Days guide form.",
        published_at="2026-07-15T09:40:00-06:00",
        created_at="2026-07-14T16:30:00-06:00",
        updated_at="2026-07-15T09:40:00-06:00",
    )
    return {"TRAIL-GUIDE:1": version}


def _opening_submissions() -> Dict[str, Submission]:
    answers = {"email": "marisol.quintana@example.com", "full_name": "Marisol Quintana"}
    submission = Submission(
        submission_reference="SUB-000001",
        form_code="TRAIL-GUIDE",
        form_version_number=1,
        email_address="marisol.quintana@example.com",
        email_normalized="marisol.quintana@example.com",
        submitted_at="2026-07-20T08:12:00-06:00",
        received_at="2026-07-20T08:12:30-06:00",
        tracking_source_code="TRAIL-SEARCH",
        consent_decision="GRANTED",
        consent_wording_version=1,
        consent_stated_at="2026-07-20T08:12:00-06:00",
        field_answers=dict(answers),
        external_submission_reference=None,
        state="RECORDED",
        revision_number=1,
        original_values=OriginalValues(
            email_address="marisol.quintana@example.com",
            submitted_at="2026-07-20T08:12:00-06:00",
            tracking_source_code="TRAIL-SEARCH",
            consent_decision="GRANTED",
            field_answers=dict(answers),
        ),
        created_at="2026-07-20T08:12:30-06:00",
        updated_at="2026-07-20T08:12:30-06:00",
    )
    return {"SUB-000001": submission}


def _opening_events() -> Dict[str, SubmissionEvent]:
    event = SubmissionEvent(
        event_id="EVT-000001",
        submission_reference="SUB-000001",
        event_type="RECORDED",
        occurred_at="2026-07-20T08:12:30-06:00",
        revision_number_after=1,
        changed_fields={},
        reason_code=None,
        note=None,
    )
    return {"EVT-000001": event}


class LeadFormsState(BaseModel):
    """Complete LeadForms state; an empty dict yields the opening register."""

    current_time: str = "2026-07-20T15:00:00+00:00"
    forms: Dict[str, LeadForm] = Field(default_factory=_opening_forms)
    form_versions: Dict[str, FormVersion] = Field(default_factory=_opening_versions)
    submissions: Dict[str, Submission] = Field(default_factory=_opening_submissions)
    submission_events: Dict[str, SubmissionEvent] = Field(default_factory=_opening_events)
    submission_seq: int = 1
    event_seq: int = 1


AUTHORING_POLICY = {
    "seed": ["/forms", "/form_versions", "/submissions", "/submission_events"],
    "advance": [],
    "protected": [
        "/forms/*/form_code",
        "/form_versions/*/created_at",
        "/submissions/*/submission_reference",
        "/submissions/*/received_at",
        "/submissions/*/created_at",
        "/submissions/*/original_values",
        "/submission_events/*/event_id",
    ],
    "collections": {
        "/forms": {"key": "form_code"},
        "/submissions": {
            "key": "submission_reference",
            "counter": "/submission_seq",
            "counter_prefix": "SUB-",
            "counter_offset": 0,
        },
        "/submission_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of LeadForms state."""
    forms_after = after.get("forms") or {}
    versions_before = before.get("form_versions") or {}
    versions_after = after.get("form_versions") or {}
    subs_before = before.get("submissions") or {}
    subs_after = after.get("submissions") or {}
    events_before = before.get("submission_events") or {}
    events_after = after.get("submission_events") or {}

    for event_id, event in events_before.items():
        if events_after.get(event_id) != event:
            raise ValueError(
                f"submission_events[{event_id}]: audit events are append-only; "
                f"{mode} may add events but never change or remove one."
            )

    for key, version in versions_before.items():
        current = versions_after.get(key)
        if current is None:
            if version.get("status") != "DRAFT":
                raise ValueError(
                    f"form_versions[{key}]: a {version.get('status')} version cannot be deleted; "
                    f"only a DRAFT may be discarded."
                )
            continue
        allowed = {
            "DRAFT": {"DRAFT", "LIVE"},
            "LIVE": {"LIVE", "SUPERSEDED", "WITHDRAWN"},
            "SUPERSEDED": {"SUPERSEDED"},
            "WITHDRAWN": {"WITHDRAWN"},
        }
        if current.get("status") not in allowed.get(version.get("status"), {version.get("status")}):
            raise ValueError(
                f"form_versions[{key}]: status cannot move from {version.get('status')} to "
                f"{current.get('status')}; allowed next statuses are "
                f"{sorted(allowed.get(version.get('status'), set()))}."
            )
        if version.get("status") != "DRAFT":
            for field in (
                "form_code",
                "version_number",
                "tracking_source_code",
                "consent_wording_text",
                "consent_required",
                "fields",
                "submit_label",
                "published_at",
                "created_at",
            ):
                if current.get(field) != version.get(field):
                    raise ValueError(
                        f"form_versions[{key}].{field}: a published version is frozen and cannot be "
                        f"rewritten; publish a new numbered version instead."
                    )

    for code, form in forms_after.items():
        owned = [v for v in versions_after.values() if v.get("form_code") == code]
        numbers = sorted(int(v.get("version_number", 0)) for v in owned)
        expected = numbers[-1] if numbers else 0
        if int(form.get("latest_version_number", 0)) != expected:
            raise ValueError(
                f"forms[{code}].latest_version_number: must equal the highest existing version "
                f"number {expected}."
            )
        live = [v for v in owned if v.get("status") == "LIVE"]
        if len(live) > 1:
            raise ValueError(
                f"forms[{code}]: at most one LIVE version is allowed; found versions "
                f"{[v.get('version_number') for v in live]}."
            )
        pointer = form.get("live_version_number")
        if pointer is None:
            if live:
                raise ValueError(
                    f"forms[{code}].live_version_number: must be {live[0].get('version_number')} "
                    f"while that version is LIVE, or null."
                )
        elif not live or live[0].get("version_number") != pointer:
            raise ValueError(
                f"forms[{code}].live_version_number: must point at a LIVE version of the form; "
                f"LIVE versions are {[v.get('version_number') for v in live]}."
            )

    for reference, submission in subs_after.items():
        code = submission.get("form_code")
        version_key = f"{code}:{submission.get('form_version_number')}"
        if version_key not in versions_after:
            raise ValueError(
                f"submissions[{reference}].form_version_number: must cite an existing version "
                f"{version_key}."
            )
        wording_key = f"{code}:{submission.get('consent_wording_version')}"
        if wording_key not in versions_after:
            raise ValueError(
                f"submissions[{reference}].consent_wording_version: must cite an existing version "
                f"{wording_key} of form {code}."
            )
        normalized = str(submission.get("email_address", "")).strip().lower()
        if submission.get("email_normalized") != normalized:
            raise ValueError(
                f"submissions[{reference}].email_normalized: must be the trimmed lower-case form "
                f"{normalized!r} of email_address."
            )
        original = submission.get("original_values") or {}
        if reference not in subs_before:
            for field in ("email_address", "submitted_at", "tracking_source_code", "consent_decision"):
                if original.get(field) != submission.get(field):
                    raise ValueError(
                        f"submissions[{reference}].original_values.{field}: must freeze the "
                        f"captured value {submission.get(field)!r}."
                    )

    seen_external: Dict[str, str] = {}
    for reference in sorted(subs_after):
        submission = subs_after[reference]
        if submission.get("state") != "RECORDED":
            continue
        external = submission.get("external_submission_reference")
        if external is None:
            continue
        key = f"{submission.get('form_code')}|{external}"
        if key in seen_external:
            raise ValueError(
                f"submissions[{reference}].external_submission_reference: {external!r} is "
                f"already held by RECORDED submission {seen_external[key]} on form "
                f"{submission.get('form_code')}; only one RECORDED submission per form may "
                f"hold a platform reference."
            )
        seen_external[key] = reference

    for reference, submission in subs_before.items():
        current = subs_after.get(reference)
        if current is None:
            raise ValueError(
                f"submissions[{reference}]: captured submissions are never deleted; withdraw the "
                f"record instead."
            )
        for field in (
            "form_code",
            "consent_wording_version",
            "consent_stated_at",
            "received_at",
            "created_at",
            "external_submission_reference",
            "original_values",
        ):
            if current.get(field) != submission.get(field):
                raise ValueError(
                    f"submissions[{reference}].{field}: captured evidence is frozen; "
                    f"the accepted value is {submission.get(field)!r}."
                )
        if current.get("form_version_number") != submission.get("form_version_number"):
            if int(current.get("form_version_number", 0)) <= int(
                submission.get("form_version_number", 0)
            ):
                raise ValueError(
                    f"submissions[{reference}].form_version_number: a re-cite may only move "
                    f"forward to a later version of {submission.get('form_code')}; the cited "
                    f"version is {submission.get('form_version_number')}."
                )
            if not any(
                eid not in events_before
                and e.get("submission_reference") == reference
                and e.get("event_type") == "CORRECTED"
                for eid, e in events_after.items()
            ):
                raise ValueError(
                    f"submissions[{reference}].form_version_number: moving the citation to "
                    f"version {current.get('form_version_number')} needs a matching CORRECTED "
                    f"submission event."
                )
        if int(current.get("revision_number", 1)) < int(submission.get("revision_number", 1)):
            raise ValueError(
                f"submissions[{reference}].revision_number: may not decrease below "
                f"{submission.get('revision_number')}."
            )
        if current.get("revision_number") != submission.get("revision_number"):
            added = [
                e
                for eid, e in events_after.items()
                if eid not in events_before
                and e.get("submission_reference") == reference
                and e.get("event_type") == "CORRECTED"
            ]
            if not added:
                raise ValueError(
                    f"submissions[{reference}].revision_number: a revision needs a matching "
                    f"CORRECTED submission event."
                )


def advance(state: dict, new_time: str) -> dict:
    """Advance the desk clock; LeadForms has no time-driven transitions."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


class ToolError(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        payload = {"code": code, "message": message}
        if field is not None:
            payload["field"] = field
        self.payload = {"error": payload}
        super().__init__(message)


def guarded(func):
    """Turn a ToolError into the native refusal envelope."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ToolError as exc:
            return exc.payload

    return wrapper


class LeadForms:
    """Camino Media's lead-form register."""

    def __init__(self, config: dict) -> None:
        self.config = LeadFormsState(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> datetime:
        return parse_instant(self.config.current_time)

    def _now_text(self) -> str:
        return denver_text(self._now())

    def _candidate(self) -> LeadFormsState:
        return self.config.model_copy(deep=True)

    def _install(self, state: LeadFormsState) -> None:
        self.config = LeadFormsState.model_validate(state.model_dump())

    def _text(self, value, field: str) -> str:
        if value is None:
            raise ToolError("REQUIRED_FIELD_MISSING", f"{field} is required.", field)
        if not isinstance(value, str):
            raise ToolError("INVALID_ARGUMENT", f"{field} must be a string.", field)
        if not value.strip():
            raise ToolError("REQUIRED_FIELD_MISSING", f"{field} must not be empty.", field)
        return value

    def _form_or_fail(self, form_code) -> LeadForm:
        code = self._text(form_code, "form_code")
        form = self.config.forms.get(code)
        if form is None:
            raise ToolError(
                "FORM_NOT_FOUND", f"No form is registered under form_code {code}.", "form_code"
            )
        return form

    def _version_or_fail(self, form_code: str, version_number) -> FormVersion:
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            raise ToolError(
                "INVALID_ARGUMENT", "version_number must be an integer.", "version_number"
            )
        version = self.config.form_versions.get(f"{form_code}:{version_number}")
        if version is None:
            raise ToolError(
                "VERSION_NOT_FOUND",
                f"Form {form_code} has no version {version_number}.",
                "version_number",
            )
        return version

    def _submission_or_fail(self, submission_reference) -> Submission:
        reference = self._text(submission_reference, "submission_reference")
        submission = self.config.submissions.get(reference)
        if submission is None:
            raise ToolError(
                "SUBMISSION_NOT_FOUND",
                f"No submission exists with reference {reference}.",
                "submission_reference",
            )
        return submission

    def _versions_of(self, form_code: str) -> List[FormVersion]:
        rows = [v for v in self.config.form_versions.values() if v.form_code == form_code]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _replacement_version(
        self, cited: FormVersion, source: str
    ) -> Optional[FormVersion]:
        """Find the later published version of the same form that carries `source`."""
        if cited.superseded_by_version is not None:
            direct = self.config.form_versions.get(
                f"{cited.form_code}:{cited.superseded_by_version}"
            )
            if (
                direct is not None
                and direct.status in ("LIVE", "SUPERSEDED")
                and direct.tracking_source_code == source
            ):
                return direct
        candidates = [
            v
            for v in self._versions_of(cited.form_code)
            if v.version_number > cited.version_number
            and v.status in ("LIVE", "SUPERSEDED")
            and v.tracking_source_code == source
        ]
        return candidates[0] if candidates else None

    def _source_code(self, value) -> str:
        if not isinstance(value, str):
            raise ToolError(
                "INVALID_ARGUMENT", "tracking_source_code must be a string.", "tracking_source_code"
            )
        if value not in SOURCE_CODE_SET:
            raise ToolError(
                "UNKNOWN_SOURCE_CODE",
                f"Tracking source code {value} is not in the served catalogue; use one of "
                f"{', '.join(SOURCE_CODE_SET)}.",
                "tracking_source_code",
            )
        return value

    def _email(self, value) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ToolError(
                "INVALID_EMAIL", "email_address must be a non-empty email address.", "email_address"
            )
        if not EMAIL_RE.match(value.strip()):
            raise ToolError(
                "INVALID_EMAIL",
                f"email_address {value!r} is not a valid email address.",
                "email_address",
            )
        return value

    def _consent(self, value) -> str:
        if not isinstance(value, str) or value not in CONSENT_DECISIONS:
            raise ToolError(
                "INVALID_CONSENT_DECISION",
                f"consent_decision must be one of {', '.join(CONSENT_DECISIONS)}.",
                "consent_decision",
            )
        return value

    def _instant(self, value, field: str, code: str) -> datetime:
        if not isinstance(value, str):
            raise ToolError(
                code,
                f"{field} must be an ISO-8601 string with an explicit UTC offset, "
                f"e.g. 2026-07-20T08:12:00-06:00.",
                field,
            )
        try:
            return parse_instant(value)
        except Exception:
            raise ToolError(
                code,
                f"{field} {value!r} is not a valid ISO-8601 instant with an explicit offset.",
                field,
            )

    def _page_args(self, page, page_size):
        if page is None:
            page = 1
        if page_size is None:
            page_size = 50
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            raise ToolError("INVALID_ARGUMENT", "page must be a positive integer.", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or page_size < 1:
            raise ToolError("INVALID_ARGUMENT", "page_size must be a positive integer.", "page_size")
        return page, min(page_size, 200)

    def _slice(self, rows: List, page: int, page_size: int):
        start = (page - 1) * page_size
        return rows[start : start + page_size]

    def _email_field_key(self, version: FormVersion) -> str:
        keys = [f.field_key for f in version.fields if f.field_type == "EMAIL"]
        if len(keys) != 1:
            raise ToolError(
                "EMAIL_FIELD_INVALID",
                f"Version {version.version_number} of {version.form_code} must contain exactly one "
                f"EMAIL field; found {len(keys)}.",
                "fields",
            )
        return keys[0]

    def _event_view(self, event: SubmissionEvent, with_reference: bool = False) -> dict:
        row = {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "revision_number_after": event.revision_number_after,
            "changed_fields": event.changed_fields,
            "reason_code": event.reason_code,
            "note": event.note,
        }
        if with_reference:
            row = {"event_id": event.event_id, "submission_reference": event.submission_reference}
            row.update(
                {
                    "event_type": event.event_type,
                    "occurred_at": event.occurred_at,
                    "revision_number_after": event.revision_number_after,
                    "changed_fields": event.changed_fields,
                    "reason_code": event.reason_code,
                    "note": event.note,
                }
            )
        return row

    def _events_for(self, reference: str) -> List[SubmissionEvent]:
        rows = [e for e in self.config.submission_events.values() if e.submission_reference == reference]
        rows.sort(key=lambda e: (parse_instant(e.occurred_at), e.event_id))
        return rows

    # -------------------------------------------------------------------- tools

    @tool
    @guarded
    def get_reference_data(self) -> dict:
        """Serve every closed catalogue a LeadForms write validates against.

        Returns the tracking source codes mirrored from the live campaign plan (with a
        read-only channel code label), field types, consent decisions, version statuses,
        submission states and the correction, withdrawal, restore and form-version
        withdrawal reason codes.

        Returns:
            dict: One payload holding each catalogue under its own key; read it before
            publishing a version or recording a submission.
        """
        return {
            "tracking_source_codes": [dict(item) for item in TRACKING_SOURCE_CODES],
            "field_types": list(FIELD_TYPES),
            "consent_decisions": list(CONSENT_DECISIONS),
            "form_version_statuses": list(FORM_VERSION_STATUSES),
            "submission_states": list(SUBMISSION_STATES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "restore_reason_codes": list(RESTORE_REASON_CODES),
            "form_version_withdrawal_reason_codes": list(VERSION_WITHDRAWAL_REASON_CODES),
        }

    @tool
    @guarded
    def register_form(self, form_code: str, form_name: str, client_reference: str) -> dict:
        """Register a new lead-form identity for a client.

        The form starts with no versions and no live capture authority; publish a version
        before recording submissions against it.

        Args:
            form_code: Immutable natural key, uppercase letters, digits and single hyphens,
                e.g. SUMMER-CLUB.
            form_name: Human label, e.g. Summer Club Signup.
            client_reference: Plain client name, e.g. Rio Grande Outfitters.

        Returns:
            dict: The stored form identity with latest_version_number 0 and
            live_version_number null; pass form_code to the version tools next.
        """
        code = self._text(form_code, "form_code")
        name = self._text(form_name, "form_name")
        client = self._text(client_reference, "client_reference")
        if not FORM_CODE_RE.match(code):
            raise ToolError(
                "INVALID_FORM_CODE",
                f"Form code {code!r} must be uppercase letters, digits and single hyphens, "
                f"e.g. TRAIL-GUIDE.",
                "form_code",
            )
        if code in self.config.forms:
            raise ToolError(
                "FORM_CODE_EXISTS", f"Form code {code} is already registered.", "form_code"
            )
        now = self._now_text()
        form = LeadForm(
            form_code=code,
            form_name=name,
            client_reference=client,
            latest_version_number=0,
            live_version_number=None,
            created_at=now,
            updated_at=now,
        )
        state = self._candidate()
        state.forms[code] = form
        self._install(state)
        return form.model_dump()

    @tool
    @guarded
    def list_forms(
        self,
        client_reference: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List registered form identities, newest first, with their version pointers.

        Args:
            client_reference: Optional exact client filter, matched case-insensitively.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 50, maximum 200.

        Returns:
            dict: items rows (form_code, form_name, client_reference, latest_version_number,
            live_version_number) plus page, page_size and total; pass a form_code to
            get_form or list_form_versions.
        """
        page, page_size = self._page_args(page, page_size)
        if client_reference is not None and not isinstance(client_reference, str):
            raise ToolError(
                "INVALID_ARGUMENT", "client_reference must be a string.", "client_reference"
            )
        rows = list(self.config.forms.values())
        if client_reference is not None:
            wanted = client_reference.strip().lower()
            rows = [f for f in rows if f.client_reference.strip().lower() == wanted]
        rows.sort(key=lambda f: f.form_code)
        rows.sort(key=lambda f: parse_instant(f.created_at), reverse=True)
        items = [
            {
                "form_code": f.form_code,
                "form_name": f.form_name,
                "client_reference": f.client_reference,
                "latest_version_number": f.latest_version_number,
                "live_version_number": f.live_version_number,
            }
            for f in self._slice(rows, page, page_size)
        ]
        return {"items": items, "page": page, "page_size": page_size, "total": len(rows)}

    @tool
    @guarded
    def get_form(self, form_code: str) -> dict:
        """Read one form's identity, version pointers and version-chain summary.

        Use it to confirm which numbered version is currently live before recording a
        submission; capture_open is false when no version is live.

        Args:
            form_code: Natural key of the form, e.g. TRAIL-GUIDE.

        Returns:
            dict: The form identity, latest_version_number, live_version_number,
            capture_open and a versions array ordered by version_number with status,
            tracking_source_code, consent_required and publish/supersede/withdraw stamps.
        """
        form = self._form_or_fail(form_code)
        versions = self._versions_of(form.form_code)
        return {
            "form_code": form.form_code,
            "form_name": form.form_name,
            "client_reference": form.client_reference,
            "latest_version_number": form.latest_version_number,
            "live_version_number": form.live_version_number,
            "capture_open": form.live_version_number is not None,
            "created_at": form.created_at,
            "updated_at": form.updated_at,
            "versions": [
                {
                    "version_number": v.version_number,
                    "status": v.status,
                    "tracking_source_code": v.tracking_source_code,
                    "consent_required": v.consent_required,
                    "published_at": v.published_at,
                    "superseded_by_version": v.superseded_by_version,
                    "withdrawn_at": v.withdrawn_at,
                }
                for v in versions
            ],
        }

    @tool
    @guarded
    def list_form_versions(
        self,
        form_code: str,
        status: Optional[Literal["DRAFT", "LIVE", "SUPERSEDED", "WITHDRAWN"]] = None,
    ) -> dict:
        """Read the numbered version chain of one form, oldest version first.

        Superseded and withdrawn versions stay listed forever because submissions cite
        them; discarded drafts are absent.

        Args:
            form_code: Natural key of the form, e.g. TRAIL-GUIDE.
            status: Optional filter: DRAFT, LIVE, SUPERSEDED or WITHDRAWN.

        Returns:
            dict: form_code, total and a versions array carrying status, source code,
            consent_required, change_note, publish/supersede/withdraw stamps and the
            withdrawal reason code and note.
        """
        form = self._form_or_fail(form_code)
        if status is not None and status not in FORM_VERSION_STATUSES:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"status must be one of {', '.join(FORM_VERSION_STATUSES)}.",
                "status",
            )
        versions = self._versions_of(form.form_code)
        if status is not None:
            versions = [v for v in versions if v.status == status]
        return {
            "form_code": form.form_code,
            "total": len(versions),
            "versions": [
                {
                    "version_number": v.version_number,
                    "status": v.status,
                    "tracking_source_code": v.tracking_source_code,
                    "consent_required": v.consent_required,
                    "change_note": v.change_note,
                    "published_at": v.published_at,
                    "superseded_by_version": v.superseded_by_version,
                    "withdrawn_at": v.withdrawn_at,
                    "withdrawal_reason_code": v.withdrawal_reason_code,
                    "withdrawal_note": v.withdrawal_note,
                }
                for v in versions
            ],
        }

    @tool
    @guarded
    def get_form_version(self, form_code: str, version_number: int) -> dict:
        """Read one exact version definition, including after supersession or withdrawal.

        Args:
            form_code: Natural key of the form, e.g. TRAIL-GUIDE.
            version_number: Version to read, as listed by list_form_versions or cited by a
                submission's form_version_number.

        Returns:
            dict: The frozen definition: status, tracking_source_code, consent wording and
            consent_required, the full fields array, submit_label, change_note and the
            publish, supersede and withdraw stamps.
        """
        form = self._form_or_fail(form_code)
        version = self._version_or_fail(form.form_code, version_number)
        return version.model_dump()

    def _validate_fields(self, fields) -> List[FormField]:
        if not isinstance(fields, list) or not fields:
            raise ToolError(
                "INVALID_FIELDS",
                "fields must be a non-empty array of field definition objects.",
                "fields",
            )
        parsed: List[FormField] = []
        keys: List[str] = []
        orders: List[int] = []
        for index, raw in enumerate(fields):
            if not isinstance(raw, dict):
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}] must be an object with field_key, label, field_type, "
                    f"required, display_order and options.",
                    "fields",
                )
            key = raw.get("field_key")
            label = raw.get("label")
            field_type = raw.get("field_type")
            required = raw.get("required")
            order = raw.get("display_order")
            options = raw.get("options", [])
            if not isinstance(key, str) or not FIELD_KEY_RE.match(key):
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}].field_key must be lowercase snake_case, e.g. email; "
                    f"got {key!r}.",
                    "fields",
                )
            if key in keys:
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}].field_key {key!r} is duplicated; every field_key must be unique.",
                    "fields",
                )
            if not isinstance(label, str) or not label.strip():
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}].label must be a non-empty string.",
                    "fields",
                )
            if not isinstance(field_type, str) or field_type not in FIELD_TYPES:
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}].field_type must be one of {', '.join(FIELD_TYPES)}; "
                    f"got {field_type!r}.",
                    "fields",
                )
            if not isinstance(required, bool):
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}].required must be a boolean.",
                    "fields",
                )
            if not isinstance(order, int) or isinstance(order, bool) or order < 1:
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}].display_order must be a positive integer.",
                    "fields",
                )
            if order in orders:
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}].display_order {order} is duplicated; display_order must be unique.",
                    "fields",
                )
            if not isinstance(options, list) or any(not isinstance(o, str) for o in options):
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}].options must be an array of strings.",
                    "fields",
                )
            if field_type in ("SELECT", "CHECKBOX"):
                if not options or any(not o.strip() for o in options):
                    raise ToolError(
                        "INVALID_FIELDS",
                        f"fields[{index}].options must be a non-empty array of allowed values "
                        f"for a {field_type} field.",
                        "fields",
                    )
            elif options:
                raise ToolError(
                    "INVALID_FIELDS",
                    f"fields[{index}].options must be empty for a {field_type} field.",
                    "fields",
                )
            keys.append(key)
            orders.append(order)
            parsed.append(
                FormField(
                    field_key=key,
                    label=label,
                    field_type=field_type,
                    required=required,
                    display_order=order,
                    options=list(options),
                )
            )
        parsed.sort(key=lambda f: f.display_order)
        return parsed

    def _check_wording(self, wording, consent_required: bool) -> str:
        if not isinstance(wording, str):
            raise ToolError(
                "INVALID_ARGUMENT", "consent_wording_text must be a string.", "consent_wording_text"
            )
        if consent_required and not wording.strip():
            raise ToolError(
                "CONSENT_WORDING_REQUIRED",
                "consent_wording_text must be non-empty while consent_required is true.",
                "consent_wording_text",
            )
        return wording

    def _next_submission_reference(self, state: LeadFormsState) -> str:
        candidate = state.submission_seq + 1
        while f"SUB-{candidate:06d}" in state.submissions:
            candidate += 1
        state.submission_seq = candidate
        return f"SUB-{candidate:06d}"

    def _next_event_id(self, state: LeadFormsState) -> str:
        candidate = state.event_seq + 1
        while f"EVT-{candidate:06d}" in state.submission_events:
            candidate += 1
        state.event_seq = candidate
        return f"EVT-{candidate:06d}"

    def _append_event(
        self,
        state: LeadFormsState,
        reference: str,
        event_type: str,
        revision_number_after: int,
        changed_fields: dict,
        reason_code: Optional[str],
        note: Optional[str],
        occurred_at: str,
    ) -> SubmissionEvent:
        event = SubmissionEvent(
            event_id=self._next_event_id(state),
            submission_reference=reference,
            event_type=event_type,
            occurred_at=occurred_at,
            revision_number_after=revision_number_after,
            changed_fields=changed_fields,
            reason_code=reason_code,
            note=note,
        )
        state.submission_events[event.event_id] = event
        return event

    @tool
    @guarded
    def create_form_version_draft(
        self,
        form_code: str,
        tracking_source_code: str,
        consent_wording_text: str,
        fields: List[Dict[str, Union[str, int, bool, List[str]]]],
        submit_label: str,
        change_note: str,
        consent_required: Optional[bool] = None,
    ) -> dict:
        """Open the next numbered version of a form in DRAFT.

        A form holds at most one open draft. The draft accepts no submissions until
        publish_form_version makes it LIVE.

        Args:
            form_code: Natural key of the form, e.g. TRAIL-GUIDE.
            tracking_source_code: The single source code this version will publish under,
                from get_reference_data, e.g. TRAIL-SOCIAL.
            consent_wording_text: Consent wording shown to submitters; required non-empty
                when consent_required is true.
            fields: Ordered field definitions, each an object with field_key (lowercase
                snake_case, unique), label, field_type (TEXT, EMAIL, PHONE, TEXTAREA,
                SELECT, CHECKBOX, HIDDEN), required (boolean), display_order (unique
                positive integer) and options (non-empty for SELECT and CHECKBOX).
            submit_label: Button label, e.g. Send me the guide.
            change_note: What this version changes, shown in the version chain.
            consent_required: Whether a NOT_GRANTED decision is refused at capture;
                default true.

        Returns:
            dict: The stored DRAFT version with its assigned version_number; edit it with
            update_form_version_draft and make it live with publish_form_version.
        """
        form = self._form_or_fail(form_code)
        source = self._source_code(tracking_source_code)
        if consent_required is None:
            consent_required = True
        if not isinstance(consent_required, bool):
            raise ToolError(
                "INVALID_ARGUMENT", "consent_required must be a boolean.", "consent_required"
            )
        wording = self._check_wording(consent_wording_text, consent_required)
        parsed_fields = self._validate_fields(fields)
        label = self._text(submit_label, "submit_label")
        note = self._text(change_note, "change_note")
        versions = self._versions_of(form.form_code)
        for version in versions:
            if version.status == "DRAFT":
                raise ToolError(
                    "FORM_DRAFT_EXISTS",
                    f"Form {form.form_code} already has an open draft at version "
                    f"{version.version_number}.",
                    "form_code",
                )
        now = self._now_text()
        number = (versions[-1].version_number if versions else 0) + 1
        version = FormVersion(
            form_code=form.form_code,
            version_number=number,
            status="DRAFT",
            tracking_source_code=source,
            consent_wording_text=wording,
            consent_required=consent_required,
            fields=parsed_fields,
            submit_label=label,
            change_note=note,
            created_at=now,
            updated_at=now,
        )
        state = self._candidate()
        state.form_versions[f"{form.form_code}:{number}"] = version
        stored = state.forms[form.form_code]
        stored.latest_version_number = number
        stored.updated_at = now
        self._install(state)
        return version.model_dump()

    @tool
    @guarded
    def update_form_version_draft(
        self,
        form_code: str,
        version_number: int,
        tracking_source_code: Optional[str] = None,
        consent_wording_text: Optional[str] = None,
        consent_required: Optional[bool] = None,
        fields: Optional[List[Dict[str, Union[str, int, bool, List[str]]]]] = None,
        submit_label: Optional[str] = None,
        change_note: Optional[str] = None,
    ) -> dict:
        """Correct any part of an unpublished DRAFT version before publication.

        Only supplied parameters change; the merged draft must still pass every draft
        validation. A published version is frozen and must be replaced instead.

        Args:
            form_code: Natural key of the form, e.g. TRAIL-GUIDE.
            version_number: Draft version number from create_form_version_draft.
            tracking_source_code: Replacement source code from get_reference_data.
            consent_wording_text: Replacement consent wording.
            consent_required: Replacement consent requirement flag.
            fields: Replacement full field list in the create_form_version_draft shape.
            submit_label: Replacement button label.
            change_note: Replacement change note.

        Returns:
            dict: The updated DRAFT version with updated_at stamped; publish it or discard
            it next.
        """
        form = self._form_or_fail(form_code)
        version = self._version_or_fail(form.form_code, version_number)
        if version.status != "DRAFT":
            raise ToolError(
                "VERSION_NOT_DRAFT",
                f"Version {version.version_number} of {form.form_code} is {version.status} and "
                f"cannot be edited; publish a new version instead.",
                "version_number",
            )
        source = version.tracking_source_code
        if tracking_source_code is not None:
            source = self._source_code(tracking_source_code)
        required_flag = version.consent_required
        if consent_required is not None:
            if not isinstance(consent_required, bool):
                raise ToolError(
                    "INVALID_ARGUMENT", "consent_required must be a boolean.", "consent_required"
                )
            required_flag = consent_required
        wording = version.consent_wording_text
        if consent_wording_text is not None:
            wording = consent_wording_text
        wording = self._check_wording(wording, required_flag)
        parsed_fields = version.fields
        if fields is not None:
            parsed_fields = self._validate_fields(fields)
        label = version.submit_label
        if submit_label is not None:
            label = self._text(submit_label, "submit_label")
        note = version.change_note
        if change_note is not None:
            note = self._text(change_note, "change_note")
        now = self._now_text()
        state = self._candidate()
        stored = state.form_versions[f"{form.form_code}:{version.version_number}"]
        stored.tracking_source_code = source
        stored.consent_wording_text = wording
        stored.consent_required = required_flag
        stored.fields = parsed_fields
        stored.submit_label = label
        stored.change_note = note
        stored.updated_at = now
        self._install(state)
        return self.config.form_versions[f"{form.form_code}:{version.version_number}"].model_dump()

    @tool
    @guarded
    def discard_form_version_draft(self, form_code: str, version_number: int) -> dict:
        """Drop an unpublished DRAFT version so it never consumes a version number.

        The draft disappears from every read and the next draft reuses its number; a LIVE,
        SUPERSEDED or WITHDRAWN version cannot be discarded.

        Args:
            form_code: Natural key of the form, e.g. TRAIL-GUIDE.
            version_number: Draft version number to discard.

        Returns:
            dict: form_code, discarded_version_number and the form's resulting
            latest_version_number and live_version_number.
        """
        form = self._form_or_fail(form_code)
        version = self._version_or_fail(form.form_code, version_number)
        if version.status != "DRAFT":
            raise ToolError(
                "VERSION_NOT_DRAFT",
                f"Version {version.version_number} of {form.form_code} is {version.status} and "
                f"cannot be discarded; withdraw it instead.",
                "version_number",
            )
        now = self._now_text()
        state = self._candidate()
        del state.form_versions[f"{form.form_code}:{version.version_number}"]
        remaining = [
            v for v in state.form_versions.values() if v.form_code == form.form_code
        ]
        highest = max((v.version_number for v in remaining), default=0)
        stored = state.forms[form.form_code]
        stored.latest_version_number = highest
        stored.updated_at = now
        self._install(state)
        return {
            "form_code": form.form_code,
            "discarded_version_number": version.version_number,
            "latest_version_number": highest,
            "live_version_number": state.forms[form.form_code].live_version_number,
        }

    @tool
    @guarded
    def publish_form_version(self, form_code: str, version_number: int) -> dict:
        """Make one DRAFT version the form's only LIVE version at the current clock.

        The published version becomes capture authority for record_submission and any
        previously LIVE version is marked SUPERSEDED in the same call.

        Args:
            form_code: Natural key of the form, e.g. TRAIL-GUIDE.
            version_number: DRAFT version number to publish.

        Returns:
            dict: The published version with published_at, the form's version pointers
            and superseded_version_number when an earlier live version was retired.
        """
        form = self._form_or_fail(form_code)
        version = self._version_or_fail(form.form_code, version_number)
        if version.status != "DRAFT":
            raise ToolError(
                "VERSION_NOT_DRAFT",
                f"Version {version.version_number} of {form.form_code} is {version.status} and "
                f"cannot be published.",
                "version_number",
            )
        self._source_code(version.tracking_source_code)
        self._check_wording(version.consent_wording_text, version.consent_required)
        email_keys = [f.field_key for f in version.fields if f.field_type == "EMAIL"]
        email_required = [
            f.field_key for f in version.fields if f.field_type == "EMAIL" and f.required
        ]
        if len(email_keys) != 1 or len(email_required) != 1:
            raise ToolError(
                "EMAIL_FIELD_INVALID",
                f"Version {version.version_number} must contain exactly one required EMAIL field; "
                f"found {len(email_keys)} EMAIL field(s) and {len(email_required)} required.",
                "fields",
            )
        now = self._now_text()
        state = self._candidate()
        superseded_number: Optional[int] = None
        for other in state.form_versions.values():
            if other.form_code != form.form_code or other.status != "LIVE":
                continue
            other.status = "SUPERSEDED"
            other.superseded_by_version = version.version_number
            other.updated_at = now
            superseded_number = other.version_number
        stored = state.form_versions[f"{form.form_code}:{version.version_number}"]
        stored.status = "LIVE"
        stored.published_at = now
        stored.updated_at = now
        stored_form = state.forms[form.form_code]
        stored_form.live_version_number = version.version_number
        stored_form.updated_at = now
        self._install(state)
        live = self.config.form_versions[f"{form.form_code}:{version.version_number}"]
        return {
            "form_code": live.form_code,
            "version_number": live.version_number,
            "status": live.status,
            "tracking_source_code": live.tracking_source_code,
            "consent_required": live.consent_required,
            "published_at": live.published_at,
            "superseded_by_version": live.superseded_by_version,
            "withdrawn_at": live.withdrawn_at,
            "updated_at": live.updated_at,
            "form": {
                "latest_version_number": stored_form.latest_version_number,
                "live_version_number": stored_form.live_version_number,
            },
            "superseded_version_number": superseded_number,
        }

    @tool
    @guarded
    def withdraw_form_version(
        self,
        form_code: str,
        version_number: int,
        withdrawal_reason_code: VersionWithdrawalReasonCode,
        withdrawal_note: str,
    ) -> dict:
        """Stop a LIVE version from accepting submissions, leaving the form without one.

        Already-captured submissions keep their form_version_number citation and stay
        readable; record_submission refuses FORM_NOT_LIVE until a replacement is published.

        Args:
            form_code: Natural key of the form, e.g. TRAIL-GUIDE.
            version_number: LIVE version number to withdraw.
            withdrawal_reason_code: One of WRONG_SOURCE_CODE, WRONG_CONSENT_WORDING,
                WRONG_FIELDS, FORM_RETIRED.
            withdrawal_note: Explanation kept in the version chain.

        Returns:
            dict: The withdrawn version's status, withdrawn_at, reason code and note, plus
            the form's version pointers and capture_open false.
        """
        form = self._form_or_fail(form_code)
        version = self._version_or_fail(form.form_code, version_number)
        if version.status != "LIVE":
            raise ToolError(
                "VERSION_NOT_LIVE",
                f"Version {version.version_number} of {form.form_code} is {version.status}, "
                f"not LIVE.",
                "version_number",
            )
        if not isinstance(withdrawal_reason_code, str) or (
            withdrawal_reason_code not in VERSION_WITHDRAWAL_REASON_CODES
        ):
            raise ToolError(
                "UNKNOWN_WITHDRAWAL_REASON",
                f"withdrawal_reason_code must be one of "
                f"{', '.join(VERSION_WITHDRAWAL_REASON_CODES)}.",
                "withdrawal_reason_code",
            )
        note = self._text(withdrawal_note, "withdrawal_note")
        now = self._now_text()
        state = self._candidate()
        stored = state.form_versions[f"{form.form_code}:{version.version_number}"]
        stored.status = "WITHDRAWN"
        stored.withdrawn_at = now
        stored.withdrawal_reason_code = withdrawal_reason_code
        stored.withdrawal_note = note
        stored.updated_at = now
        stored_form = state.forms[form.form_code]
        stored_form.live_version_number = None
        stored_form.updated_at = now
        self._install(state)
        return {
            "form_code": stored.form_code,
            "version_number": stored.version_number,
            "status": stored.status,
            "withdrawn_at": stored.withdrawn_at,
            "withdrawal_reason_code": stored.withdrawal_reason_code,
            "withdrawal_note": stored.withdrawal_note,
            "form": {
                "latest_version_number": stored_form.latest_version_number,
                "live_version_number": stored_form.live_version_number,
            },
            "capture_open": False,
        }

    def _validate_answers(
        self, version: FormVersion, email_address: str, field_answers
    ) -> Dict[str, str]:
        if not isinstance(field_answers, dict):
            raise ToolError(
                "INVALID_ARGUMENT",
                "field_answers must be an object mapping field_key to a string answer.",
                "field_answers",
            )
        by_key = {f.field_key: f for f in version.fields}
        cleaned: Dict[str, str] = {}
        for key, value in field_answers.items():
            if not isinstance(key, str) or key not in by_key:
                raise ToolError(
                    "UNKNOWN_FIELD",
                    f"field_answers key {key!r} is not a field of version "
                    f"{version.version_number}; known keys are {', '.join(sorted(by_key))}.",
                    "field_answers",
                )
            if not isinstance(value, str):
                raise ToolError(
                    "INVALID_FIELD_ANSWER",
                    f"field_answers[{key!r}] must be a string answer.",
                    "field_answers",
                )
            cleaned[key] = value
        email_key = self._email_field_key(version)
        supplied_email = cleaned.get(email_key)
        if supplied_email is not None and supplied_email.strip().lower() != email_address.strip().lower():
            raise ToolError(
                "EMAIL_ANSWER_MISMATCH",
                f"field_answers[{email_key!r}] must equal email_address {email_address!r}; the EMAIL "
                f"field is filled from email_address.",
                "field_answers",
            )
        cleaned[email_key] = email_address
        for field in version.fields:
            value = cleaned.get(field.field_key)
            if field.required and (value is None or not value.strip()):
                raise ToolError(
                    "REQUIRED_ANSWER_MISSING",
                    f"Field {field.field_key!r} is required by version {version.version_number}.",
                    "field_answers",
                )
            if value is None:
                continue
            if field.field_type in ("SELECT", "CHECKBOX") and value not in field.options:
                raise ToolError(
                    "INVALID_OPTION",
                    f"Field {field.field_key!r} accepts only {', '.join(field.options)}; "
                    f"got {value!r}.",
                    "field_answers",
                )
        return cleaned

    def _check_temporal(
        self, version: FormVersion, submitted_at, enforce_publication: bool = True
    ) -> str:
        moment = self._instant(submitted_at, "submitted_at", "INVALID_SUBMITTED_AT")
        if enforce_publication and version.published_at is not None:
            published = parse_instant(version.published_at)
            if moment < published:
                raise ToolError(
                    "SUBMISSION_BEFORE_FORM_VERSION",
                    f"submitted_at {denver_text(moment)} is before version "
                    f"{version.version_number} was published at {version.published_at}.",
                    "submitted_at",
                )
        if moment > self._now():
            raise ToolError(
                "FUTURE_SUBMISSION_TIME",
                f"submitted_at {denver_text(moment)} is after the desk clock "
                f"{self._now_text()}.",
                "submitted_at",
            )
        return denver_text(moment)

    def _check_consent(self, version: FormVersion, consent_decision) -> str:
        decision = self._consent(consent_decision)
        if decision == "NOT_GRANTED" and version.consent_required:
            raise ToolError(
                "CONSENT_REQUIRED",
                f"Version {version.version_number} of {version.form_code} requires consent; a "
                f"NOT_GRANTED decision cannot be recorded against it.",
                "consent_decision",
            )
        return decision

    @tool
    @guarded
    def record_submission(
        self,
        form_code: str,
        email_address: str,
        submitted_at: str,
        tracking_source_code: str,
        consent_decision: ConsentDecision,
        field_answers: Dict[str, str],
        external_submission_reference: Optional[str] = None,
    ) -> dict:
        """Capture one arrival against the form's LIVE version and mint its reference.

        The submission pins the live version number and its consent wording. The captured
        source code must equal that version's single code, submitted_at must be at or after
        its publication and not after the desk clock, and NOT_GRANTED is refused while the
        version requires consent.

        Args:
            form_code: Natural key of the form, e.g. TRAIL-GUIDE.
            email_address: Submitter's email as given; validated, kept with original casing
                and used to fill the version's EMAIL field.
            submitted_at: ISO-8601 instant with explicit offset, e.g.
                2026-07-20T08:12:00-06:00; stored in America/Denver offset.
            tracking_source_code: Source code captured with the arrival; must equal the live
                version's code, e.g. TRAIL-SEARCH.
            consent_decision: GRANTED or NOT_GRANTED as stated by the submitter.
            field_answers: Object mapping field_key to string answer, excluding the EMAIL
                key which is filled from email_address.
            external_submission_reference: Optional platform identifier; unique per form
                among RECORDED submissions, because a WITHDRAWN record releases it.

        Returns:
            dict: The stored submission in state RECORDED with its submission_reference,
            cited form_version_number and consent_wording_text; read it back with
            get_submission.
        """
        form = self._form_or_fail(form_code)
        if form.live_version_number is None:
            raise ToolError(
                "FORM_NOT_LIVE",
                f"Form {form.form_code} has no LIVE version; publish one before recording "
                f"submissions.",
                "form_code",
            )
        version = self._version_or_fail(form.form_code, form.live_version_number)
        email = self._email(email_address)
        source = self._source_code(tracking_source_code)
        if source != version.tracking_source_code:
            raise ToolError(
                "SOURCE_CODE_MISMATCH",
                f"Live version {version.version_number} of {form.form_code} accepts "
                f"{version.tracking_source_code}, not {source}.",
                "tracking_source_code",
            )
        decision = self._check_consent(version, consent_decision)
        submitted_text = self._check_temporal(version, submitted_at)
        answers = self._validate_answers(version, email, field_answers)
        external = None
        if external_submission_reference is not None:
            if not isinstance(external_submission_reference, str) or not external_submission_reference.strip():
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "external_submission_reference must be a non-empty string when supplied.",
                    "external_submission_reference",
                )
            external = external_submission_reference
            for existing in self.config.submissions.values():
                if (
                    existing.form_code == form.form_code
                    and existing.state == "RECORDED"
                    and existing.external_submission_reference == external
                ):
                    raise ToolError(
                        "DUPLICATE_EXTERNAL_REFERENCE",
                        f"External reference {external} is already held by RECORDED "
                        f"submission {existing.submission_reference} on form "
                        f"{form.form_code}; a WITHDRAWN record releases it.",
                        "external_submission_reference",
                    )
        now = self._now_text()
        state = self._candidate()
        reference = self._next_submission_reference(state)
        submission = Submission(
            submission_reference=reference,
            form_code=form.form_code,
            form_version_number=version.version_number,
            email_address=email,
            email_normalized=email.strip().lower(),
            submitted_at=submitted_text,
            received_at=now,
            tracking_source_code=source,
            consent_decision=decision,
            consent_wording_version=version.version_number,
            consent_stated_at=submitted_text,
            field_answers=dict(answers),
            external_submission_reference=external,
            state="RECORDED",
            revision_number=1,
            original_values=OriginalValues(
                email_address=email,
                submitted_at=submitted_text,
                tracking_source_code=source,
                consent_decision=decision,
                field_answers=dict(answers),
            ),
            created_at=now,
            updated_at=now,
        )
        state.submissions[reference] = submission
        self._append_event(state, reference, "RECORDED", 1, {}, None, None, now)
        self._install(state)
        stored = self.config.submissions[reference]
        payload = stored.model_dump()
        payload["consent_wording_text"] = version.consent_wording_text
        return payload

    def _submission_view(self, submission: Submission) -> dict:
        payload = submission.model_dump()
        cited = self.config.form_versions.get(
            f"{submission.form_code}:{submission.consent_wording_version}"
        )
        payload["consent_wording_text"] = cited.consent_wording_text if cited else None
        return payload

    @tool
    @guarded
    def get_submission(self, submission_reference: str) -> dict:
        """Read one submission as last corrected, with its evidence and event trail.

        A WITHDRAWN submission is returned in full with its withdrawal reason and note
        rather than hidden.

        Args:
            submission_reference: Desk-minted reference such as SUB-000001, from
                record_submission or list_submissions.

        Returns:
            dict: The submission with email, submitted_at, source code, consent decision and
            consent_wording_text, cited form version, state, revision_number,
            original_values, withdrawal and restore stamps, plus events in time order.
        """
        submission = self._submission_or_fail(submission_reference)
        payload = self._submission_view(submission)
        payload["events"] = [self._event_view(e) for e in self._events_for(submission.submission_reference)]
        return payload

    @tool
    @guarded
    def list_submissions(
        self,
        form_code: Optional[str] = None,
        email_address: Optional[str] = None,
        tracking_source_code: Optional[str] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
        state: Optional[Literal["RECORDED", "WITHDRAWN"]] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List recorded arrivals, newest submission time first.

        The email filter is the path by which the same case is found again after a
        correction. Filters combine with AND; withdrawn submissions are listed unless a
        state filter excludes them.

        Args:
            form_code: Optional exact form filter, e.g. TRAIL-GUIDE.
            email_address: Optional email filter, matched case-insensitively and trimmed.
            tracking_source_code: Optional exact source-code filter, e.g. TRAIL-SEARCH.
            submitted_from: Optional inclusive lower bound on submitted_at, ISO-8601 with
                offset, e.g. 2026-07-20T00:00:00-06:00.
            submitted_to: Optional inclusive upper bound on submitted_at, ISO-8601 with
                offset, e.g. 2026-07-20T23:59:59-06:00.
            state: Optional state filter: RECORDED or WITHDRAWN.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 50, maximum 200.

        Returns:
            dict: items rows with submission_reference, form and version, email,
            submitted_at, source code, consent decision, state and revision_number, plus
            page, page_size and total.
        """
        page, page_size = self._page_args(page, page_size)
        if form_code is not None and not isinstance(form_code, str):
            raise ToolError("INVALID_ARGUMENT", "form_code must be a string.", "form_code")
        if email_address is not None and not isinstance(email_address, str):
            raise ToolError(
                "INVALID_ARGUMENT", "email_address must be a string.", "email_address"
            )
        if tracking_source_code is not None and not isinstance(tracking_source_code, str):
            raise ToolError(
                "INVALID_ARGUMENT",
                "tracking_source_code must be a string.",
                "tracking_source_code",
            )
        if state is not None and state not in SUBMISSION_STATES:
            raise ToolError(
                "INVALID_ARGUMENT",
                f"state must be one of {', '.join(SUBMISSION_STATES)}.",
                "state",
            )
        lower = None
        if submitted_from is not None:
            lower = self._instant(submitted_from, "submitted_from", "INVALID_ARGUMENT")
        upper = None
        if submitted_to is not None:
            upper = self._instant(submitted_to, "submitted_to", "INVALID_ARGUMENT")
        rows = list(self.config.submissions.values())
        if form_code is not None:
            rows = [s for s in rows if s.form_code == form_code]
        if email_address is not None:
            wanted = email_address.strip().lower()
            rows = [s for s in rows if s.email_normalized == wanted]
        if tracking_source_code is not None:
            rows = [s for s in rows if s.tracking_source_code == tracking_source_code]
        if lower is not None:
            rows = [s for s in rows if parse_instant(s.submitted_at) >= lower]
        if upper is not None:
            rows = [s for s in rows if parse_instant(s.submitted_at) <= upper]
        if state is not None:
            rows = [s for s in rows if s.state == state]
        rows.sort(key=lambda s: (parse_instant(s.submitted_at), s.submission_reference), reverse=True)
        items = [
            {
                "submission_reference": s.submission_reference,
                "form_code": s.form_code,
                "form_version_number": s.form_version_number,
                "email_address": s.email_address,
                "submitted_at": s.submitted_at,
                "tracking_source_code": s.tracking_source_code,
                "consent_decision": s.consent_decision,
                "state": s.state,
                "revision_number": s.revision_number,
            }
            for s in self._slice(rows, page, page_size)
        ]
        return {"items": items, "page": page, "page_size": page_size, "total": len(rows)}

    @tool
    @guarded
    def correct_submission(
        self,
        submission_reference: str,
        correction_reason_code: CorrectionReasonCode,
        note: str,
        email_address: Optional[str] = None,
        submitted_at: Optional[str] = None,
        tracking_source_code: Optional[str] = None,
        consent_decision: Optional[ConsentDecision] = None,
        field_answers: Optional[Dict[str, str]] = None,
        form_version_number: Optional[int] = None,
    ) -> dict:
        """Append a revision repairing captured values on a RECORDED submission.

        The merged record is re-validated against the version it cites; original_values,
        the cited consent wording version and every earlier revision stay frozen. When the
        cited version carried a wrong tracking source code, the correction re-cites the
        later published version that carries the true code and keeps the arrival instant, so
        a truthful arrival recorded before that replacement was published stays repairable.
        A WITHDRAWN submission refuses correction until it is restored. Moving the citation
        forward does not change the frozen original_values or the consent wording version.

        Args:
            submission_reference: Reference of the submission to correct, e.g. SUB-000001.
            correction_reason_code: One of EMAIL_TYPO, NAME_TYPO, WRONG_SUBMISSION_TIME,
                WRONG_SOURCE_CODE, CONSENT_RESTATED, WRONG_FIELD_VALUE.
            note: Operator explanation stored on the CORRECTED event.
            email_address: Replacement email address.
            submitted_at: Replacement submission instant, ISO-8601 with offset.
            tracking_source_code: Replacement source code; when it is the code of a later
                published version of the same form, the citation moves to that version,
                otherwise it must equal the cited version's code.
            consent_decision: Replacement stated consent decision, GRANTED or NOT_GRANTED.
            field_answers: Replacement full answer map for the cited version's fields.
            form_version_number: Optional later published version of the same form to re-cite
                explicitly, e.g. the replacement for a withdrawn wrong-wording or
                wrong-fields version; the captured arrival instant is preserved.

        Returns:
            dict: The updated submission with revision_number raised, original_values intact
            and a last_event object carrying the per-field from/to changes.
        """
        submission = self._submission_or_fail(submission_reference)
        if submission.state != "RECORDED":
            raise ToolError(
                "SUBMISSION_WITHDRAWN",
                f"{submission.submission_reference} is WITHDRAWN; restore it before correcting.",
                "submission_reference",
            )
        if not isinstance(correction_reason_code, str) or (
            correction_reason_code not in CORRECTION_REASON_CODES
        ):
            raise ToolError(
                "UNKNOWN_CORRECTION_REASON",
                f"correction_reason_code must be one of {', '.join(CORRECTION_REASON_CODES)}.",
                "correction_reason_code",
            )
        reason_note = self._text(note, "note")
        if all(
            value is None
            for value in (
                email_address,
                submitted_at,
                tracking_source_code,
                consent_decision,
                field_answers,
                form_version_number,
            )
        ):
            raise ToolError(
                "NO_CHANGES_SUPPLIED",
                "Supply at least one of email_address, submitted_at, tracking_source_code, "
                "consent_decision, field_answers or form_version_number.",
                "submission_reference",
            )
        cited = self._version_or_fail(submission.form_code, submission.form_version_number)
        target = cited
        if form_version_number is not None:
            if not isinstance(form_version_number, int) or isinstance(form_version_number, bool):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "form_version_number must be an integer.",
                    "form_version_number",
                )
            candidate = self.config.form_versions.get(
                f"{submission.form_code}:{form_version_number}"
            )
            if candidate is None:
                raise ToolError(
                    "VERSION_NOT_FOUND",
                    f"Form {submission.form_code} has no version {form_version_number}.",
                    "form_version_number",
                )
            if (
                candidate.version_number <= cited.version_number
                or candidate.status not in ("LIVE", "SUPERSEDED")
            ):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    f"form_version_number must be a later published version of "
                    f"{submission.form_code} than the cited version {cited.version_number}; "
                    f"version {candidate.version_number} is {candidate.status}.",
                    "form_version_number",
                )
            target = candidate
        new_email = submission.email_address
        if email_address is not None:
            new_email = self._email(email_address)
        new_source = submission.tracking_source_code
        if tracking_source_code is not None:
            new_source = self._source_code(tracking_source_code)
        if target is cited and new_source != cited.tracking_source_code:
            replacement = self._replacement_version(cited, new_source)
            if replacement is None:
                raise ToolError(
                    "SOURCE_CODE_MISMATCH",
                    f"Version {cited.version_number} of {cited.form_code} carries "
                    f"{cited.tracking_source_code}, not {new_source}, and no later published "
                    f"version of {cited.form_code} carries {new_source}.",
                    "tracking_source_code",
                )
            target = replacement
        recited = target.version_number != cited.version_number
        if recited:
            if tracking_source_code is None:
                new_source = target.tracking_source_code
            elif new_source != target.tracking_source_code:
                raise ToolError(
                    "SOURCE_CODE_MISMATCH",
                    f"Version {target.version_number} of {target.form_code} carries "
                    f"{target.tracking_source_code}, not {new_source}.",
                    "tracking_source_code",
                )
        new_decision = submission.consent_decision
        if consent_decision is not None:
            new_decision = self._check_consent(target, consent_decision)
        elif recited:
            new_decision = self._check_consent(target, submission.consent_decision)
        new_submitted = submission.submitted_at
        if submitted_at is not None:
            new_submitted = self._check_temporal(
                cited if recited else target, submitted_at
            )
        raw_answers = dict(submission.field_answers)
        if field_answers is not None:
            raw_answers = dict(field_answers)
        if recited:
            allowed_keys = {f.field_key for f in target.fields}
            raw_answers = {k: v for k, v in raw_answers.items() if k in allowed_keys}
        if email_address is not None and field_answers is None:
            email_key = self._email_field_key(target)
            raw_answers[email_key] = new_email
        new_answers = self._validate_answers(target, new_email, raw_answers)

        changes: Dict[str, Dict[str, object]] = {}
        if recited:
            changes["form_version_number"] = {
                "from": submission.form_version_number,
                "to": target.version_number,
            }
        if new_email != submission.email_address:
            changes["email_address"] = {"from": submission.email_address, "to": new_email}
        if new_submitted != submission.submitted_at:
            changes["submitted_at"] = {"from": submission.submitted_at, "to": new_submitted}
        if new_source != submission.tracking_source_code:
            changes["tracking_source_code"] = {
                "from": submission.tracking_source_code,
                "to": new_source,
            }
        if new_decision != submission.consent_decision:
            changes["consent_decision"] = {
                "from": submission.consent_decision,
                "to": new_decision,
            }
        if new_answers != submission.field_answers:
            changes["field_answers"] = {
                "from": dict(submission.field_answers),
                "to": dict(new_answers),
            }
        if not changes:
            raise ToolError(
                "NO_CHANGES_SUPPLIED",
                "The supplied values match the current record, so there is nothing to correct.",
                "submission_reference",
            )
        now = self._now_text()
        state = self._candidate()
        stored = state.submissions[submission.submission_reference]
        stored.form_version_number = target.version_number
        stored.email_address = new_email
        stored.email_normalized = new_email.strip().lower()
        stored.submitted_at = new_submitted
        stored.consent_stated_at = new_submitted
        stored.tracking_source_code = new_source
        stored.consent_decision = new_decision
        stored.field_answers = dict(new_answers)
        stored.revision_number = submission.revision_number + 1
        stored.updated_at = now
        event = self._append_event(
            state,
            stored.submission_reference,
            "CORRECTED",
            stored.revision_number,
            changes,
            correction_reason_code,
            reason_note,
            now,
        )
        self._install(state)
        payload = self._submission_view(self.config.submissions[stored.submission_reference])
        payload["last_event"] = self._event_view(
            self.config.submission_events[event.event_id]
        )
        return payload

    @tool
    @guarded
    def withdraw_submission(
        self,
        submission_reference: str,
        withdrawal_reason_code: WithdrawalReasonCode,
        note: str,
    ) -> dict:
        """Mark a RECORDED submission WITHDRAWN without deleting its evidence.

        Use it for a test, spam, duplicate, subject removal request or wrong form. The
        reference is never reused and the record stays readable with its reason and note.

        Args:
            submission_reference: Reference of the submission to withdraw, e.g. SUB-000001.
            withdrawal_reason_code: One of TEST_SUBMISSION, DUPLICATE_SUBMISSION, SPAM,
                SUBJECT_REMOVAL_REQUEST, WRONG_FORM, CAPTURED_IN_ERROR.
            note: Explanation stored on the record and the WITHDRAWN event.

        Returns:
            dict: The submission with state WITHDRAWN, its reason code, note, withdrawn_at
            and unchanged revision_number.
        """
        submission = self._submission_or_fail(submission_reference)
        if submission.state == "WITHDRAWN":
            raise ToolError(
                "SUBMISSION_NOT_WITHDRAWN",
                f"{submission.submission_reference} is already WITHDRAWN.",
                "submission_reference",
            )
        if not isinstance(withdrawal_reason_code, str) or (
            withdrawal_reason_code not in WITHDRAWAL_REASON_CODES
        ):
            raise ToolError(
                "UNKNOWN_WITHDRAWAL_REASON",
                f"withdrawal_reason_code must be one of {', '.join(WITHDRAWAL_REASON_CODES)}.",
                "withdrawal_reason_code",
            )
        reason_note = self._text(note, "note")
        now = self._now_text()
        state = self._candidate()
        stored = state.submissions[submission.submission_reference]
        stored.state = "WITHDRAWN"
        stored.withdrawal_reason_code = withdrawal_reason_code
        stored.withdrawal_note = reason_note
        stored.withdrawn_at = now
        stored.updated_at = now
        self._append_event(
            state,
            stored.submission_reference,
            "WITHDRAWN",
            stored.revision_number,
            {"state": {"from": "RECORDED", "to": "WITHDRAWN"}},
            withdrawal_reason_code,
            reason_note,
            now,
        )
        self._install(state)
        return self._submission_view(self.config.submissions[stored.submission_reference])

    @tool
    @guarded
    def restore_submission(
        self,
        submission_reference: str,
        restore_reason_code: RestoreReasonCode,
        note: str,
    ) -> dict:
        """Reverse a wrong withdrawal, returning a submission to RECORDED.

        The earlier WITHDRAWN event stays visible in the trail and the reference is
        unchanged; correction becomes possible again afterwards. Restoration is refused with
        DUPLICATE_EXTERNAL_REFERENCE when another RECORDED submission on the same form has
        since taken this record's external_submission_reference.

        Args:
            submission_reference: Reference of the withdrawn submission, e.g. SUB-000003.
            restore_reason_code: One of WITHDRAWN_IN_ERROR, SUBJECT_RECONSIDERED.
            note: Explanation stored on the RESTORED event.

        Returns:
            dict: The submission with state RECORDED, withdrawal fields cleared, restored_at
            stamped, revision_number unchanged and a last_event object.
        """
        submission = self._submission_or_fail(submission_reference)
        if submission.state != "WITHDRAWN":
            raise ToolError(
                "SUBMISSION_NOT_WITHDRAWN",
                f"{submission.submission_reference} is RECORDED, not WITHDRAWN.",
                "submission_reference",
            )
        if not isinstance(restore_reason_code, str) or (
            restore_reason_code not in RESTORE_REASON_CODES
        ):
            raise ToolError(
                "UNKNOWN_RESTORE_REASON",
                f"restore_reason_code must be one of {', '.join(RESTORE_REASON_CODES)}.",
                "restore_reason_code",
            )
        reason_note = self._text(note, "note")
        external = submission.external_submission_reference
        if external is not None:
            for other in self.config.submissions.values():
                if (
                    other.submission_reference != submission.submission_reference
                    and other.form_code == submission.form_code
                    and other.state == "RECORDED"
                    and other.external_submission_reference == external
                ):
                    raise ToolError(
                        "DUPLICATE_EXTERNAL_REFERENCE",
                        f"External reference {external} is now held by RECORDED submission "
                        f"{other.submission_reference} on form {submission.form_code}; "
                        f"{submission.submission_reference} cannot be restored while that "
                        f"record holds it.",
                        "submission_reference",
                    )
        now = self._now_text()
        state = self._candidate()
        stored = state.submissions[submission.submission_reference]
        stored.state = "RECORDED"
        stored.withdrawal_reason_code = None
        stored.withdrawal_note = None
        stored.withdrawn_at = None
        stored.restored_at = now
        stored.updated_at = now
        event = self._append_event(
            state,
            stored.submission_reference,
            "RESTORED",
            stored.revision_number,
            {"state": {"from": "WITHDRAWN", "to": "RECORDED"}},
            restore_reason_code,
            reason_note,
            now,
        )
        self._install(state)
        payload = self._submission_view(self.config.submissions[stored.submission_reference])
        payload["last_event"] = self._event_view(
            self.config.submission_events[event.event_id]
        )
        return payload

    @tool
    @guarded
    def list_submission_events(
        self,
        submission_reference: Optional[str] = None,
        form_code: Optional[str] = None,
        event_type: Optional[Literal["RECORDED", "CORRECTED", "WITHDRAWN", "RESTORED"]] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List the append-only submission event trail, earliest event first.

        Filters combine with AND. An unknown submission_reference yields an empty items
        array rather than a refusal.

        Args:
            submission_reference: Optional single-submission filter, e.g. SUB-000001.
            form_code: Optional form filter covering every submission of that form.
            event_type: Optional filter: RECORDED, CORRECTED, WITHDRAWN or RESTORED.
            occurred_from: Optional inclusive lower bound on occurred_at, ISO-8601 with
                offset.
            occurred_to: Optional inclusive upper bound on occurred_at, ISO-8601 with
                offset.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 50, maximum 200.

        Returns:
            dict: items events with event_id, submission_reference, event_type,
            occurred_at, revision_number_after, changed_fields, reason_code and note, plus
            page, page_size and total.
        """
        page, page_size = self._page_args(page, page_size)
        if submission_reference is not None and not isinstance(submission_reference, str):
            raise ToolError(
                "INVALID_ARGUMENT",
                "submission_reference must be a string.",
                "submission_reference",
            )
        if form_code is not None and not isinstance(form_code, str):
            raise ToolError("INVALID_ARGUMENT", "form_code must be a string.", "form_code")
        if event_type is not None and event_type not in (
            "RECORDED",
            "CORRECTED",
            "WITHDRAWN",
            "RESTORED",
        ):
            raise ToolError(
                "INVALID_ARGUMENT",
                "event_type must be one of RECORDED, CORRECTED, WITHDRAWN, RESTORED.",
                "event_type",
            )
        lower = None
        if occurred_from is not None:
            lower = self._instant(occurred_from, "occurred_from", "INVALID_ARGUMENT")
        upper = None
        if occurred_to is not None:
            upper = self._instant(occurred_to, "occurred_to", "INVALID_ARGUMENT")
        rows = list(self.config.submission_events.values())
        if submission_reference is not None:
            rows = [e for e in rows if e.submission_reference == submission_reference]
        if form_code is not None:
            owned = {
                s.submission_reference
                for s in self.config.submissions.values()
                if s.form_code == form_code
            }
            rows = [e for e in rows if e.submission_reference in owned]
        if event_type is not None:
            rows = [e for e in rows if e.event_type == event_type]
        if lower is not None:
            rows = [e for e in rows if parse_instant(e.occurred_at) >= lower]
        if upper is not None:
            rows = [e for e in rows if parse_instant(e.occurred_at) <= upper]
        rows.sort(key=lambda e: (parse_instant(e.occurred_at), e.event_id))
        items = [self._event_view(e, with_reference=True) for e in self._slice(rows, page, page_size)]
        return {"items": items, "page": page, "page_size": page_size, "total": len(rows)}



DATABASE_SCHEMA = [FormField, FormVersion, OriginalValues, Submission, SubmissionEvent, LeadForm, LeadFormsState]
TOOL_CLASS = LeadForms
