"""FormCheck: the studio acceptance tester's console for a client's ordinary public web form.

The desk mirrors RenderCheck page captures, records the live control inventory of the form
on a capture, sends one clearly marked studio-test submission and records the returned
submission reference and acknowledgement - or the observed absence - as citable
``form-return`` evidence.  It never changes the form or the client's systems.
"""

import re
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants and closed vocabularies
# --------------------------------------------------------------------------------------

STUDIO_TEST_MARKER = "STUDIO TEST"
OPENING_INSTANT = "2026-07-20T16:00:00+00:00"

CONTROL_TYPES = [
    "text",
    "email",
    "tel",
    "textarea",
    "select-one",
    "checkbox",
    "radio",
    "hidden",
    "submit",
    "file",
    "reset",
    "button",
    "number",
    "date",
]
#: Controls that never carry a caller-supplied entry on the wire.
NON_VALUE_CONTROL_TYPES = ["submit", "reset", "button"]
FORM_METHODS = ["get", "post"]
FORM_ENCTYPES = [
    "application/x-www-form-urlencoded",
    "multipart/form-data",
    "text/plain",
]
RESPONSE_STATUSES = [200, 201, 204, 303, 400, 403, 422, 429, 500]
EVIDENCE_KINDS = [
    "domain-delegation",
    "hosting-documentation",
    "rendered-page",
    "public-record",
    "form-return",
]
EVIDENCE_STANDINGS = ["satisfied", "unsatisfied", "stale", "voided"]
CAPTURE_STANDINGS = ["live", "retaken", "voided"]
ATTEMPT_STATES = ["awaiting-return", "returned", "no-return", "voided"]
VOID_REASON_CODES = [
    "wrong-capture",
    "wrong-form",
    "duplicate-attempt",
    "mis-observed-response",
    "site-defect-obscured",
    "challenge-blocked",
]
CAPTURE_REASON_CODES = ["capture-retaken", "capture-voided"]
ATTEMPT_VOID_REASON_CODES = VOID_REASON_CODES + CAPTURE_REASON_CODES
STALE_REASON_CODES = CAPTURE_REASON_CODES
CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")

REFERENCE_DATA: Dict[str, dict] = {
    "control_type": {
        "name": "control_type",
        "codes": list(CONTROL_TYPES),
        "notes": "HTML input types plus multi-line and choice controls; file is refused for submission",
    },
    "form_method": {
        "name": "form_method",
        "codes": list(FORM_METHODS),
        "notes": "as observed on the rendered form",
    },
    "form_enctype": {
        "name": "form_enctype",
        "codes": list(FORM_ENCTYPES),
        "notes": "default is application/x-www-form-urlencoded",
    },
    "response_http_status": {
        "name": "response_http_status",
        "codes": [str(code) for code in RESPONSE_STATUSES],
        "notes": "representative statuses; 303 is a redirect followed to response_final_url",
    },
    "evidence_kind": {
        "name": "evidence_kind",
        "codes": list(EVIDENCE_KINDS),
        "notes": "FormCheck mints only form-return",
    },
    "evidence_standing": {
        "name": "evidence_standing",
        "codes": list(EVIDENCE_STANDINGS),
        "notes": "only satisfied is citable as form-return",
    },
    "capture_standing": {
        "name": "capture_standing",
        "codes": list(CAPTURE_STANDINGS),
        "notes": "only a live capture can be inspected or submitted against",
    },
    "attempt_state": {
        "name": "attempt_state",
        "codes": list(ATTEMPT_STATES),
        "notes": "one attempt per capture may be awaiting-return or returned",
    },
    "void_reason_code": {
        "name": "void_reason_code",
        "codes": list(VOID_REASON_CODES),
        "notes": "coded reason recorded when an attempt or evidence record is retired",
    },
    "stale_reason_code": {
        "name": "stale_reason_code",
        "codes": list(STALE_REASON_CODES),
        "notes": "set when RenderCheck retires the capture the evidence cites",
    },
    "entry_list_rule": {
        "name": "entry_list_rule",
        "codes": [
            "nameless-controls-excluded",
            "disabled-controls-excluded",
            "unchecked-choice-contributes-nothing",
            "checked-choice-contributes-value-default-on",
            "names-compared-exactly",
        ],
        "notes": "ordered name/value pairs sent as the form data set",
    },
}
CATALOG_ORDER = [
    "control_type",
    "form_method",
    "form_enctype",
    "response_http_status",
    "evidence_kind",
    "evidence_standing",
    "capture_standing",
    "attempt_state",
    "void_reason_code",
    "stale_reason_code",
    "entry_list_rule",
]


class Refusal(Exception):
    """A controlled refusal returned to the caller as the shared error envelope."""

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


# --------------------------------------------------------------------------------------
# Pure helpers: instants, field validation
# --------------------------------------------------------------------------------------


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise Refusal("missing-field", f"{field} is required", field)
    text = value.strip()
    if text == "":
        raise Refusal("missing-field", f"{field} is required", field)
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise Refusal(
            "invalid-instant", f"{field} {value} is not an ISO-8601 instant", field
        )
    if parsed.tzinfo is None:
        raise Refusal(
            "invalid-instant", f"{field} {value} must carry a UTC offset", field
        )
    return parsed.astimezone(timezone.utc)


def _fmt(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal("invalid-field", f"{field} must be a string", field)
    if value.strip() == "":
        raise Refusal("missing-field", f"{field} is required", field)
    return value


def _optional_text(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Refusal("invalid-field", f"{field} must be a string or null", field)
    return value


def _require_int(
    value: object, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None
) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise Refusal("invalid-field", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise Refusal("invalid-field", f"{field} must be at least {minimum}", field)
    if maximum is not None and value > maximum:
        raise Refusal("invalid-field", f"{field} must be at most {maximum}", field)
    return value


def _optional_int(
    value: object, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None
) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field, minimum, maximum)


def _require_bool(value: object, field: str, default: Optional[bool] = None) -> bool:
    if value is None and default is not None:
        return default
    if not isinstance(value, bool):
        raise Refusal("invalid-field", f"{field} must be a boolean", field)
    return value


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class FormRef(BaseModel):
    form_id: Optional[str] = Field(default=None, description="id attribute, or null")
    form_name: Optional[str] = Field(default=None, description="name attribute, or null")


class FormOption(BaseModel):
    value: str = Field(description="option value attribute")
    label: str = Field(description="option label as rendered")


class FormControl(BaseModel):
    field_name: Optional[str] = Field(default=None, description="name attribute, or null")
    control_type: Literal[
        "text",
        "email",
        "tel",
        "textarea",
        "select-one",
        "checkbox",
        "radio",
        "hidden",
        "submit",
        "file",
        "reset",
        "button",
        "number",
        "date",
    ] = Field(description="observed control type")
    required: bool = Field(default=False, description="required attribute")
    disabled: bool = Field(default=False, description="disabled attribute")
    label_text: str = Field(default="", description="rendered label text")
    placeholder: Optional[str] = Field(default=None, description="placeholder, or null")
    max_length: Optional[int] = Field(default=None, ge=0, description="maxlength, or null")
    options: List[FormOption] = Field(default_factory=list, description="choice options")
    checked_default: Optional[bool] = Field(default=None, description="checked state")
    consent_control: bool = Field(default=False, description="contact-consent control")


class RenderCaptureReference(BaseModel):
    capture_reference: str
    case_reference: str
    hostname: str
    page_path: str
    page_url: str
    final_url: Optional[str] = None
    http_status: int
    title: Optional[str] = None
    main_headings: Optional[List[str]] = None
    asset_count: int
    snapshot_checksum: str
    captured_at: str
    domain_check_reference: str
    domain_check_checked_as_of: str
    forms_present: List[FormRef] = Field(default_factory=list)
    standing: Literal["live", "retaken", "voided"] = "live"
    superseded_by_capture_reference: Optional[str] = None
    standing_reason_code: Optional[str] = None
    recorded_at: str


class FormControlSnapshot(BaseModel):
    control_snapshot_reference: str
    case_reference: str
    capture_reference: str
    hostname: str
    form_id: Optional[str] = None
    form_name: Optional[str] = None
    form_action_url: str
    form_method: Literal["get", "post"]
    form_enctype: Literal[
        "application/x-www-form-urlencoded", "multipart/form-data", "text/plain"
    ]
    submit_control_label: Optional[str] = None
    controls: List[FormControl] = Field(default_factory=list)
    inspected_at: str
    standing: Literal["current", "superseded", "voided"] = "current"
    superseded_by: Optional[str] = None


class SubmittedValue(BaseModel):
    field_name: str
    control_type: str
    value: Optional[str] = None
    consent_checked: bool = False


class TestSubmission(BaseModel):
    submission_attempt_reference: str
    case_reference: str
    capture_reference: str
    control_snapshot_reference: str
    attempt_number: int
    submitted_values: List[SubmittedValue] = Field(default_factory=list)
    message_field_name: str
    message_text: str
    studio_test_marker: str
    request_method: Literal["get", "post"]
    request_url: str
    submitted_at: str
    state: Literal["awaiting-return", "returned", "no-return", "voided"] = "awaiting-return"
    void_reason_code: Optional[str] = None


class FieldError(BaseModel):
    field_name: Optional[str] = None
    message: Optional[str] = None


class FormEvidenceVersion(BaseModel):
    evidence_version: int
    is_current: bool
    outcome: Literal["returned-record", "no-returned-record"]
    site_submission_reference: Optional[str] = None
    acknowledgement_text: Optional[str] = None
    received_at: Optional[str] = None
    response_http_status: Optional[int] = None
    response_final_url: Optional[str] = None
    observed_error_text: Optional[str] = None
    field_errors: List[FieldError] = Field(default_factory=list)
    challenge_present: bool = False
    evidence_instant: str
    observed_at: str
    standing: Literal["satisfied", "unsatisfied", "stale", "voided"]
    stale_reason_code: Optional[str] = None
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    correction_reason: Optional[str] = None
    recorded_at: str


class FormEvidence(BaseModel):
    form_evidence_reference: str
    evidence_kind: Literal["form-return"] = "form-return"
    case_reference: str
    hostname: str
    capture_reference: str
    submission_attempt_reference: str
    control_snapshot_reference: str
    versions: List[FormEvidenceVersion] = Field(default_factory=list)


class FormCheckState(BaseModel):
    current_time: str = OPENING_INSTANT
    render_captures: Dict[str, RenderCaptureReference] = Field(default_factory=dict)
    control_snapshots: Dict[str, FormControlSnapshot] = Field(default_factory=dict)
    test_submissions: Dict[str, TestSubmission] = Field(default_factory=dict)
    form_evidence: Dict[str, FormEvidence] = Field(default_factory=dict)
    snapshot_seq: int = 0
    submission_seq: int = 0
    evidence_seq: int = 0


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/render_captures"],
    "advance": ["/render_captures"],
    "protected": [
        "/render_captures/*/capture_reference",
        "/render_captures/*/recorded_at",
    ],
    "collections": {"/render_captures": {"key": "capture_reference"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of mirrored captures."""
    previous = before.get("render_captures") or {}
    captures = after.get("render_captures") or {}
    if not isinstance(captures, dict):
        raise ValueError("render_captures must be an object keyed by capture_reference")
    for key, row in captures.items():
        if not isinstance(row, dict):
            raise ValueError(f"render_captures[{key}] must be an object")
        if row.get("capture_reference") != key:
            raise ValueError(
                f"render_captures[{key}].capture_reference must equal the key {key!r}"
            )
        hostname = row.get("hostname")
        if not isinstance(hostname, str) or hostname != hostname.lower():
            raise ValueError(
                f"render_captures[{key}].hostname must be a lowercase FQDN, got {hostname!r}"
            )
        checksum = row.get("snapshot_checksum")
        if not isinstance(checksum, str) or not CHECKSUM_RE.match(checksum):
            raise ValueError(
                f"render_captures[{key}].snapshot_checksum must be 64 lowercase hex "
                f"characters, got {checksum!r}"
            )
        try:
            captured = _parse_instant(row.get("captured_at"), "captured_at")
            checked = _parse_instant(
                row.get("domain_check_checked_as_of"), "domain_check_checked_as_of"
            )
        except Refusal as exc:
            raise ValueError(f"render_captures[{key}]: {exc.message}")
        if checked > captured:
            raise ValueError(
                f"render_captures[{key}].domain_check_checked_as_of {_fmt(checked)} is later "
                f"than captured_at {_fmt(captured)}"
            )
        standing = row.get("standing")
        if standing not in CAPTURE_STANDINGS:
            raise ValueError(
                f"render_captures[{key}].standing must be one of {CAPTURE_STANDINGS}, "
                f"got {standing!r}"
            )
        if standing == "retaken" and not row.get("superseded_by_capture_reference"):
            raise ValueError(
                f"render_captures[{key}].superseded_by_capture_reference is required when "
                f"standing is retaken"
            )
        if standing == "live" and row.get("superseded_by_capture_reference"):
            raise ValueError(
                f"render_captures[{key}].superseded_by_capture_reference must be null while "
                f"standing is live"
            )
        old = previous.get(key)
        if mode == "seed" and isinstance(old, dict) and old.get("standing") != "voided":
            for field_name in (
                "case_reference",
                "hostname",
                "page_path",
                "page_url",
                "captured_at",
                "snapshot_checksum",
                "domain_check_reference",
            ):
                if old.get(field_name) != row.get(field_name):
                    raise ValueError(
                        f"render_captures[{key}].{field_name} is immutable on an existing "
                        f"capture; mirror a new capture reference instead"
                    )


# --------------------------------------------------------------------------------------
# Serializers
# --------------------------------------------------------------------------------------


def _control_dict(control: FormControl) -> dict:
    return {
        "field_name": control.field_name,
        "control_type": control.control_type,
        "required": control.required,
        "disabled": control.disabled,
        "label_text": control.label_text,
        "placeholder": control.placeholder,
        "max_length": control.max_length,
        "options": [{"value": o.value, "label": o.label} for o in control.options],
        "checked_default": control.checked_default,
        "consent_control": control.consent_control,
    }


def _capture_dict(capture: RenderCaptureReference) -> dict:
    return {
        "capture_reference": capture.capture_reference,
        "case_reference": capture.case_reference,
        "hostname": capture.hostname,
        "page_path": capture.page_path,
        "page_url": capture.page_url,
        "final_url": capture.final_url,
        "http_status": capture.http_status,
        "title": capture.title,
        "main_headings": (
            None if capture.main_headings is None else list(capture.main_headings)
        ),
        "asset_count": capture.asset_count,
        "snapshot_checksum": capture.snapshot_checksum,
        "captured_at": capture.captured_at,
        "domain_check_reference": capture.domain_check_reference,
        "domain_check_checked_as_of": capture.domain_check_checked_as_of,
        "forms_present": [
            {"form_id": f.form_id, "form_name": f.form_name} for f in capture.forms_present
        ],
        "standing": capture.standing,
        "superseded_by_capture_reference": capture.superseded_by_capture_reference,
        "standing_reason_code": capture.standing_reason_code,
        "recorded_at": capture.recorded_at,
    }


def _snapshot_dict(snapshot: FormControlSnapshot) -> dict:
    consent = next((c for c in snapshot.controls if c.consent_control), None)
    return {
        "control_snapshot_reference": snapshot.control_snapshot_reference,
        "case_reference": snapshot.case_reference,
        "capture_reference": snapshot.capture_reference,
        "hostname": snapshot.hostname,
        "form_id": snapshot.form_id,
        "form_name": snapshot.form_name,
        "form_action_url": snapshot.form_action_url,
        "form_method": snapshot.form_method,
        "form_enctype": snapshot.form_enctype,
        "submit_control_label": snapshot.submit_control_label,
        "control_count": len(snapshot.controls),
        "controls": [_control_dict(c) for c in snapshot.controls],
        "consent_control_present": consent is not None,
        "consent_control_name": consent.field_name if consent is not None else None,
        "consent_control_required": bool(consent.required) if consent is not None else False,
        "inspected_at": snapshot.inspected_at,
        "standing": snapshot.standing,
        "superseded_by": snapshot.superseded_by,
    }


def _attempt_dict(attempt: TestSubmission, evidence_reference: Optional[str] = None) -> dict:
    payload = {
        "submission_attempt_reference": attempt.submission_attempt_reference,
        "case_reference": attempt.case_reference,
        "capture_reference": attempt.capture_reference,
        "control_snapshot_reference": attempt.control_snapshot_reference,
        "attempt_number": attempt.attempt_number,
        "submitted_values": [
            {
                "field_name": v.field_name,
                "control_type": v.control_type,
                "value": v.value,
                "consent_checked": v.consent_checked,
            }
            for v in attempt.submitted_values
        ],
        "message_field_name": attempt.message_field_name,
        "message_text": attempt.message_text,
        "studio_test_marker": attempt.studio_test_marker,
        "request_method": attempt.request_method,
        "request_url": attempt.request_url,
        "submitted_at": attempt.submitted_at,
        "state": attempt.state,
        "void_reason_code": attempt.void_reason_code,
    }
    if evidence_reference is not None:
        payload["form_evidence_reference"] = evidence_reference
    return payload


def _version_dict(version: FormEvidenceVersion) -> dict:
    return {
        "evidence_version": version.evidence_version,
        "is_current": version.is_current,
        "outcome": version.outcome,
        "site_submission_reference": version.site_submission_reference,
        "acknowledgement_text": version.acknowledgement_text,
        "received_at": version.received_at,
        "response_http_status": version.response_http_status,
        "response_final_url": version.response_final_url,
        "observed_error_text": version.observed_error_text,
        "field_errors": [
            {"field_name": fe.field_name, "message": fe.message} for fe in version.field_errors
        ],
        "challenge_present": version.challenge_present,
        "evidence_instant": version.evidence_instant,
        "observed_at": version.observed_at,
        "standing": version.standing,
        "stale_reason_code": version.stale_reason_code,
        "void_reason_code": version.void_reason_code,
        "void_note": version.void_note,
        "correction_reason": version.correction_reason,
        "recorded_at": version.recorded_at,
    }


def _current_version(evidence: FormEvidence) -> FormEvidenceVersion:
    for version in evidence.versions:
        if version.is_current:
            return version
    return evidence.versions[-1]


def _citable(evidence: FormEvidence, captures: Dict[str, RenderCaptureReference]) -> bool:
    version = _current_version(evidence)
    capture = captures.get(evidence.capture_reference)
    return bool(
        version.standing == "satisfied"
        and version.site_submission_reference
        and version.acknowledgement_text
        and version.received_at
        and capture is not None
        and capture.standing == "live"
    )


def _evidence_payload(
    evidence: FormEvidence, captures: Dict[str, RenderCaptureReference]
) -> dict:
    version = _current_version(evidence)
    payload = {
        "form_evidence_reference": evidence.form_evidence_reference,
        "evidence_kind": evidence.evidence_kind,
        "evidence_version": version.evidence_version,
        "is_current": version.is_current,
        "case_reference": evidence.case_reference,
        "hostname": evidence.hostname,
        "capture_reference": evidence.capture_reference,
        "submission_attempt_reference": evidence.submission_attempt_reference,
        "control_snapshot_reference": evidence.control_snapshot_reference,
        "outcome": version.outcome,
        "site_submission_reference": version.site_submission_reference,
        "acknowledgement_text": version.acknowledgement_text,
        "received_at": version.received_at,
        "response_http_status": version.response_http_status,
        "response_final_url": version.response_final_url,
        "observed_error_text": version.observed_error_text,
        "field_errors": [
            {"field_name": fe.field_name, "message": fe.message} for fe in version.field_errors
        ],
        "challenge_present": version.challenge_present,
        "evidence_instant": version.evidence_instant,
        "observed_at": version.observed_at,
        "standing": version.standing,
        "stale_reason_code": version.stale_reason_code,
        "void_reason_code": version.void_reason_code,
        "void_note": version.void_note,
        "correction_reason": version.correction_reason,
        "citable_as_form_return": _citable(evidence, captures),
        "recorded_at": version.recorded_at,
    }
    return payload


class FormCheck:
    """The studio acceptance tester's console for a client's ordinary public web form."""

    def __init__(self, config: dict):
        self.config = FormCheckState(**config)

    # ---------------------------------------------------------------- clock / ids
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _stamp(self) -> str:
        return _fmt(self._now())

    def _next_id(self, counter: str, prefix: str, taken: Dict[str, object]) -> str:
        seq = int(getattr(self.config, counter))
        while True:
            seq += 1
            reference = f"{prefix}{seq:04d}"
            if reference not in taken:
                break
        setattr(self.config, counter, seq)
        return reference

    # ---------------------------------------------------------------- lookups
    def _capture(self, reference: object) -> RenderCaptureReference:
        text = _require_text(reference, "capture_reference")
        capture = self.config.render_captures.get(text)
        if capture is None:
            raise Refusal(
                "not-found",
                f"no mirrored capture with reference {text}",
                "capture_reference",
            )
        return capture

    def _snapshot(self, reference: object) -> FormControlSnapshot:
        text = _require_text(reference, "control_snapshot_reference")
        snapshot = self.config.control_snapshots.get(text)
        if snapshot is None:
            raise Refusal(
                "not-found",
                f"no control snapshot with reference {text}",
                "control_snapshot_reference",
            )
        return snapshot

    def _attempt(self, reference: object) -> TestSubmission:
        text = _require_text(reference, "submission_attempt_reference")
        attempt = self.config.test_submissions.get(text)
        if attempt is None:
            raise Refusal(
                "not-found",
                f"no test submission with reference {text}",
                "submission_attempt_reference",
            )
        return attempt

    def _evidence(self, reference: object) -> FormEvidence:
        text = _require_text(reference, "form_evidence_reference")
        evidence = self.config.form_evidence.get(text)
        if evidence is None:
            raise Refusal(
                "not-found",
                f"no form evidence with reference {text}",
                "form_evidence_reference",
            )
        return evidence

    def _attempts_on(self, capture_reference: str) -> List[TestSubmission]:
        return [
            attempt
            for attempt in self.config.test_submissions.values()
            if attempt.capture_reference == capture_reference
        ]

    # ---------------------------------------------------------------- tools (part 1)
    @tool
    def mirror_render_capture(
        self,
        capture_reference: str,
        case_reference: str,
        hostname: str,
        page_path: str,
        page_url: str,
        http_status: int,
        asset_count: int,
        snapshot_checksum: str,
        captured_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        domain_check_reference: str,
        domain_check_checked_as_of: Annotated[
            str, Field(json_schema_extra={"format": "date-time"})
        ],
        forms_present: List[Dict[str, Optional[str]]],
        final_url: Optional[str] = None,
        title: Optional[str] = None,
        main_headings: Optional[List[str]] = None,
    ) -> dict:
        """Mirror one RenderCheck page capture so the tester may inspect and submit its form.

        Stores the already-obtained RenderCheck observation as the authorized page for the
        case; nothing on the client's site is contacted. The capture must not post-date the
        desk clock and must follow the domain check's post-change instant.

        Args:
            capture_reference: RenderCheck capture identifier, unique among live and retaken mirrors.
            case_reference: Migration case reference the capture belongs to.
            hostname: Public hostname of the migrated site; stored lowercased.
            page_path: Path of the captured page, e.g. /contact.
            page_url: Absolute URL the editor requested.
            http_status: HTTP status the editor observed for the page.
            asset_count: Number of assets the capture loaded.
            snapshot_checksum: SHA-256 hex over the capture: exactly 64 lowercase hex characters.
            captured_at: UTC ISO-8601 instant of the capture, not later than the desk clock.
            domain_check_reference: DomainDesk reference the capture followed.
            domain_check_checked_as_of: UTC instant of that post-change read, at or before captured_at.
            forms_present: Distinct forms RenderCheck saw, each {form_id, form_name}; [] when none.
            final_url: URL the capture finally resolved to, or null when none was recorded.
            title: Rendered document title, or null.
            main_headings: Rendered main headings in page order, or null.

        Returns:
            The stored capture with standing live, its forms_present and its recorded_at; every
            later inspection, attempt and evidence record cites capture_reference.
        """
        try:
            reference = _require_text(capture_reference, "capture_reference")
            case = _require_text(case_reference, "case_reference")
            host = _require_text(hostname, "hostname").strip().lower()
            path = _require_text(page_path, "page_path")
            url = _require_text(page_url, "page_url")
            status = _require_int(http_status, "http_status", 100, 599)
            assets = _require_int(asset_count, "asset_count", 0)
            checksum = _require_text(snapshot_checksum, "snapshot_checksum")
            if not CHECKSUM_RE.match(checksum):
                raise Refusal(
                    "invalid-checksum",
                    f"snapshot_checksum {checksum} is not exactly 64 lowercase hex characters",
                    "snapshot_checksum",
                )
            captured = _parse_instant(captured_at, "captured_at")
            now = self._now()
            if captured > now:
                raise Refusal(
                    "future-capture",
                    f"captured_at {_fmt(captured)} is later than the desk clock {_fmt(now)}",
                    "captured_at",
                )
            domain_reference = _require_text(domain_check_reference, "domain_check_reference")
            checked = _parse_instant(domain_check_checked_as_of, "domain_check_checked_as_of")
            if checked > captured:
                raise Refusal(
                    "out-of-order-evidence",
                    f"domain_check_checked_as_of {_fmt(checked)} is later than captured_at "
                    f"{_fmt(captured)}",
                    "domain_check_checked_as_of",
                )
            if not isinstance(forms_present, list):
                raise Refusal(
                    "invalid-field", "forms_present must be an array of objects", "forms_present"
                )
            forms: List[FormRef] = []
            for index, item in enumerate(forms_present):
                if not isinstance(item, dict):
                    raise Refusal(
                        "invalid-field",
                        f"forms_present[{index}] must be an object",
                        "forms_present",
                    )
                form_id = item.get("form_id")
                form_name = item.get("form_name")
                if form_id is not None and not isinstance(form_id, str):
                    raise Refusal(
                        "invalid-field",
                        f"forms_present[{index}].form_id must be a string or null",
                        "forms_present",
                    )
                if form_name is not None and not isinstance(form_name, str):
                    raise Refusal(
                        "invalid-field",
                        f"forms_present[{index}].form_name must be a string or null",
                        "forms_present",
                    )
                forms.append(FormRef(form_id=form_id, form_name=form_name))
            headings: Optional[List[str]] = None
            if main_headings is not None:
                if not isinstance(main_headings, list) or any(
                    not isinstance(h, str) for h in main_headings
                ):
                    raise Refusal(
                        "invalid-field",
                        "main_headings must be an array of strings or null",
                        "main_headings",
                    )
                headings = list(main_headings)
            existing = self.config.render_captures.get(reference)
            if existing is not None and existing.standing in ("live", "retaken"):
                raise Refusal(
                    "duplicate-capture",
                    f"capture {reference} is already mirrored with standing {existing.standing}",
                    "capture_reference",
                )
            capture = RenderCaptureReference(
                capture_reference=reference,
                case_reference=case,
                hostname=host,
                page_path=path,
                page_url=url,
                final_url=_optional_text(final_url, "final_url"),
                http_status=status,
                title=_optional_text(title, "title"),
                main_headings=headings,
                asset_count=assets,
                snapshot_checksum=checksum,
                captured_at=_fmt(captured),
                domain_check_reference=domain_reference,
                domain_check_checked_as_of=_fmt(checked),
                forms_present=forms,
                standing="live",
                superseded_by_capture_reference=None,
                standing_reason_code=None,
                recorded_at=self._stamp(),
            )
            self.config.render_captures[reference] = capture
            return _capture_dict(capture)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_render_captures(
        self,
        case_reference: str,
        standing: Optional[Literal["live", "retaken", "voided"]] = None,
    ) -> dict:
        """List the captures mirrored for a migration case, newest captured first.

        Read-only. Shows which capture is still live to inspect and which earlier captures
        were retaken or voided, with counts of the records resting on each.

        Args:
            case_reference: Migration case reference to list captures for.
            standing: Optional filter, one of live, retaken or voided; omitted returns all.

        Returns:
            {captures: [...], count} where each row carries capture_reference, hostname,
            page_path, http_status, title, snapshot_checksum, captured_at,
            domain_check_reference, domain_check_checked_as_of, standing and the counts
            control_snapshot_count, test_submission_count, form_evidence_count.
        """
        try:
            case = _require_text(case_reference, "case_reference")
            if standing is not None and standing not in CAPTURE_STANDINGS:
                raise Refusal(
                    "invalid-field",
                    f"standing must be one of {CAPTURE_STANDINGS} or null",
                    "standing",
                )
            rows = [
                capture
                for capture in self.config.render_captures.values()
                if capture.case_reference == case
                and (standing is None or capture.standing == standing)
            ]
            rows.sort(
                key=lambda c: (_parse_instant(c.captured_at, "captured_at"), c.capture_reference),
                reverse=True,
            )
            payload = []
            for capture in rows:
                payload.append(
                    {
                        "capture_reference": capture.capture_reference,
                        "hostname": capture.hostname,
                        "page_path": capture.page_path,
                        "http_status": capture.http_status,
                        "title": capture.title,
                        "snapshot_checksum": capture.snapshot_checksum,
                        "captured_at": capture.captured_at,
                        "domain_check_reference": capture.domain_check_reference,
                        "domain_check_checked_as_of": capture.domain_check_checked_as_of,
                        "standing": capture.standing,
                        "superseded_by_capture_reference": capture.superseded_by_capture_reference,
                        "standing_reason_code": capture.standing_reason_code,
                        "control_snapshot_count": len(
                            [
                                s
                                for s in self.config.control_snapshots.values()
                                if s.capture_reference == capture.capture_reference
                            ]
                        ),
                        "test_submission_count": len(self._attempts_on(capture.capture_reference)),
                        "form_evidence_count": len(
                            [
                                e
                                for e in self.config.form_evidence.values()
                                if e.capture_reference == capture.capture_reference
                            ]
                        ),
                    }
                )
            return {"captures": payload, "count": len(payload)}
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_render_capture(self, capture_reference: str) -> dict:
        """Read one mirrored capture with the snapshots, attempts and evidence resting on it.

        Read-only. Use it to see whether a capture is still live, whether its form has been
        inspected and which attempt or evidence reference to continue from.

        Args:
            capture_reference: Capture to read, from mirror_render_capture or list_render_captures.

        Returns:
            {capture, control_snapshots, test_submissions, form_evidence}; each nested list
            holds the reference, standing/state and instants needed to choose the next step.
        """
        try:
            capture = self._capture(capture_reference)
            snapshots = [
                {
                    "control_snapshot_reference": s.control_snapshot_reference,
                    "form_id": s.form_id,
                    "form_name": s.form_name,
                    "form_action_url": s.form_action_url,
                    "form_method": s.form_method,
                    "form_enctype": s.form_enctype,
                    "control_count": len(s.controls),
                    "consent_control_present": any(c.consent_control for c in s.controls),
                    "inspected_at": s.inspected_at,
                    "standing": s.standing,
                    "superseded_by": s.superseded_by,
                }
                for s in self.config.control_snapshots.values()
                if s.capture_reference == capture.capture_reference
            ]
            attempts = [
                {
                    "submission_attempt_reference": a.submission_attempt_reference,
                    "attempt_number": a.attempt_number,
                    "state": a.state,
                    "submitted_at": a.submitted_at,
                    "message_field_name": a.message_field_name,
                    "void_reason_code": a.void_reason_code,
                }
                for a in self._attempts_on(capture.capture_reference)
            ]
            evidence_rows = []
            for evidence in self.config.form_evidence.values():
                if evidence.capture_reference != capture.capture_reference:
                    continue
                for version in evidence.versions:
                    evidence_rows.append(
                        {
                            "form_evidence_reference": evidence.form_evidence_reference,
                            "evidence_version": version.evidence_version,
                            "is_current": version.is_current,
                            "outcome": version.outcome,
                            "standing": version.standing,
                            "evidence_instant": version.evidence_instant,
                        }
                    )
            return {
                "capture": _capture_dict(capture),
                "control_snapshots": snapshots,
                "test_submissions": attempts,
                "form_evidence": evidence_rows,
            }
        except Refusal as exc:
            return exc.envelope()


    @tool
    def record_capture_standing(
        self,
        capture_reference: str,
        standing: Literal["retaken", "voided"],
        reason_code: Literal["capture-retaken", "capture-voided"],
        superseded_by_capture_reference: Optional[str] = None,
    ) -> dict:
        """Apply RenderCheck's notice that a capture was retaken or voided.

        Retires the capture in one step: its control snapshots are superseded or voided,
        every attempt on it is voided and each current evidence version is marked stale, so
        nothing built on this capture stays citable as form-return. Retired records stay
        readable.

        Args:
            capture_reference: Capture RenderCheck retired.
            standing: New standing, retaken or voided.
            reason_code: capture-retaken when standing is retaken, capture-voided when voided.
            superseded_by_capture_reference: Replacement RenderCheck capture; required for
                retaken and ignored for voided.

        Returns:
            The retired capture's reference and standing plus cascade counts
            control_snapshots_superseded, attempts_voided and form_evidence_marked_stale.
        """
        try:
            capture = self._capture(capture_reference)
            if standing not in ("retaken", "voided"):
                raise Refusal(
                    "invalid-field", "standing must be retaken or voided", "standing"
                )
            if reason_code not in CAPTURE_REASON_CODES:
                raise Refusal(
                    "invalid-reason-code",
                    f"reason_code must be one of {CAPTURE_REASON_CODES}",
                    "reason_code",
                )
            expected = "capture-retaken" if standing == "retaken" else "capture-voided"
            if reason_code != expected:
                raise Refusal(
                    "invalid-reason-code",
                    f"reason_code {reason_code} does not match standing {standing}; use "
                    f"{expected}",
                    "reason_code",
                )
            if capture.standing != "live":
                raise Refusal(
                    "already-retired",
                    f"capture {capture.capture_reference} already has standing "
                    f"{capture.standing}",
                    "capture_reference",
                )
            replacement: Optional[str] = None
            if standing == "retaken":
                replacement = _require_text(
                    superseded_by_capture_reference, "superseded_by_capture_reference"
                )
                if replacement == capture.capture_reference:
                    raise Refusal(
                        "invalid-field",
                        "superseded_by_capture_reference may not be the capture itself",
                        "superseded_by_capture_reference",
                    )
                other = self.config.render_captures.get(replacement)
                if other is not None:
                    if _parse_instant(other.captured_at, "captured_at") <= _parse_instant(
                        capture.captured_at, "captured_at"
                    ):
                        raise Refusal(
                            "out-of-order-replacement",
                            f"replacement capture {replacement} was captured at "
                            f"{other.captured_at}, not later than {capture.captured_at}",
                            "superseded_by_capture_reference",
                        )
            capture.standing = standing
            capture.superseded_by_capture_reference = replacement
            capture.standing_reason_code = reason_code
            snapshot_state = "superseded" if standing == "retaken" else "voided"
            snapshots_touched = 0
            for snapshot in self.config.control_snapshots.values():
                if snapshot.capture_reference != capture.capture_reference:
                    continue
                if snapshot.standing == "current":
                    snapshot.standing = snapshot_state
                    snapshots_touched += 1
            attempts_voided = 0
            for attempt in self._attempts_on(capture.capture_reference):
                if attempt.state in ("awaiting-return", "returned"):
                    attempt.state = "voided"
                    attempt.void_reason_code = reason_code
                    attempts_voided += 1
            evidence_stale = 0
            for evidence in self.config.form_evidence.values():
                if evidence.capture_reference != capture.capture_reference:
                    continue
                for version in evidence.versions:
                    if version.is_current and version.standing in ("satisfied", "unsatisfied"):
                        version.standing = "stale"
                        version.stale_reason_code = reason_code
                        evidence_stale += 1
            return {
                "capture_reference": capture.capture_reference,
                "standing": capture.standing,
                "superseded_by_capture_reference": capture.superseded_by_capture_reference,
                "standing_reason_code": capture.standing_reason_code,
                "control_snapshots_superseded": snapshots_touched,
                "attempts_voided": attempts_voided,
                "form_evidence_marked_stale": evidence_stale,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def inspect_form_controls(
        self,
        capture_reference: str,
        form_action_url: str,
        form_method: Literal["get", "post"],
        form_enctype: Literal[
            "application/x-www-form-urlencoded", "multipart/form-data", "text/plain"
        ],
        controls: List[Dict[str, Union[str, bool, int, None, List[Dict[str, str]]]]],
        form_id: Optional[str] = None,
        form_name: Optional[str] = None,
        submit_control_label: Optional[str] = None,
    ) -> dict:
        """Record the live control inventory of one form on a mirrored capture.

        Read-only toward the client's site: it stores what the operator observed and never
        alters the form. The capture must be live and must list a form; when the page lists
        several distinct forms, name the one to inspect. A new inspection supersedes the
        previous current snapshot on the same capture.

        Args:
            capture_reference: Live capture to inspect.
            form_action_url: Resolved action URL the form submits to.
            form_method: get or post, as observed.
            form_enctype: application/x-www-form-urlencoded, multipart/form-data or text/plain.
            controls: Ordered controls as rendered; each {field_name (string|null),
                control_type, required, disabled, label_text, placeholder (string|null),
                max_length (int|null), options (array of {value,label}),
                checked_default (bool|null), consent_control (bool)}.
            form_id: id attribute of the form to inspect, when the page lists more than one.
            form_name: name attribute of the form to inspect, used when form_id is absent.
            submit_control_label: Label of the form's submit control, or null.

        Returns:
            The stored snapshot with its control_snapshot_reference, derived control_count and
            consent summary, standing current and inspected_at; submit it with
            submit_test_submission.
        """
        try:
            capture = self._capture(capture_reference)
            if capture.standing != "live":
                raise Refusal(
                    "capture-not-live",
                    f"capture {capture.capture_reference} has standing {capture.standing}; "
                    f"mirror the replacement capture and inspect it",
                    "capture_reference",
                )
            distinct: List[FormRef] = []
            for form in capture.forms_present:
                if not any(
                    f.form_id == form.form_id and f.form_name == form.form_name
                    for f in distinct
                ):
                    distinct.append(form)
            if not distinct:
                raise Refusal(
                    "no-form-present",
                    f"capture {capture.capture_reference} recorded no form on "
                    f"{capture.page_path}",
                    "capture_reference",
                )
            selected: Optional[FormRef] = None
            if form_id is not None or form_name is not None:
                wanted_id = _optional_text(form_id, "form_id")
                wanted_name = _optional_text(form_name, "form_name")
                for form in distinct:
                    if wanted_id is not None and form.form_id != wanted_id:
                        continue
                    if wanted_name is not None and form.form_name != wanted_name:
                        continue
                    selected = form
                    break
                if selected is None:
                    raise Refusal(
                        "form-not-in-capture",
                        f"capture {capture.capture_reference} lists no form with id "
                        f"{wanted_id!r} / name {wanted_name!r}",
                        "form_id",
                    )
            elif len(distinct) > 1:
                raise Refusal(
                    "ambiguous-form",
                    f"capture {capture.capture_reference} lists {len(distinct)} forms; supply "
                    f"form_id or form_name",
                    "form_id",
                )
            else:
                selected = distinct[0]
            action = _require_text(form_action_url, "form_action_url")
            if form_method not in FORM_METHODS:
                raise Refusal(
                    "invalid-field",
                    f"form_method must be one of {FORM_METHODS}",
                    "form_method",
                )
            if form_enctype not in FORM_ENCTYPES:
                raise Refusal(
                    "invalid-field",
                    f"form_enctype must be one of {FORM_ENCTYPES}",
                    "form_enctype",
                )
            if not isinstance(controls, list):
                raise Refusal(
                    "invalid-field", "controls must be an array of objects", "controls"
                )
            parsed: List[FormControl] = []
            for index, item in enumerate(controls):
                prefix = f"controls[{index}]"
                if not isinstance(item, dict):
                    raise Refusal("invalid-field", f"{prefix} must be an object", "controls")
                control_type = item.get("control_type")
                if control_type not in CONTROL_TYPES:
                    raise Refusal(
                        "invalid-field",
                        f"{prefix}.control_type {control_type!r} is not one of {CONTROL_TYPES}",
                        "controls",
                    )
                field_name = item.get("field_name")
                if field_name is not None and not isinstance(field_name, str):
                    raise Refusal(
                        "invalid-field",
                        f"{prefix}.field_name must be a string or null",
                        "controls",
                    )
                label_text = item.get("label_text", "")
                if label_text is None:
                    label_text = ""
                if not isinstance(label_text, str):
                    raise Refusal(
                        "invalid-field",
                        f"{prefix}.label_text must be a string",
                        "controls",
                    )
                placeholder = item.get("placeholder")
                if placeholder is not None and not isinstance(placeholder, str):
                    raise Refusal(
                        "invalid-field",
                        f"{prefix}.placeholder must be a string or null",
                        "controls",
                    )
                max_length = _optional_int(item.get("max_length"), f"{prefix}.max_length", 0)
                checked_default = item.get("checked_default")
                if checked_default is not None and not isinstance(checked_default, bool):
                    raise Refusal(
                        "invalid-field",
                        f"{prefix}.checked_default must be a boolean or null",
                        "controls",
                    )
                raw_options = item.get("options")
                options: List[FormOption] = []
                if raw_options is not None:
                    if not isinstance(raw_options, list):
                        raise Refusal(
                            "invalid-field",
                            f"{prefix}.options must be an array",
                            "controls",
                        )
                    for opt_index, option in enumerate(raw_options):
                        if not isinstance(option, dict):
                            raise Refusal(
                                "invalid-field",
                                f"{prefix}.options[{opt_index}] must be an object",
                                "controls",
                            )
                        value = option.get("value")
                        label = option.get("label")
                        if not isinstance(value, str) or not isinstance(label, str):
                            raise Refusal(
                                "invalid-field",
                                f"{prefix}.options[{opt_index}] needs string value and label",
                                "controls",
                            )
                        options.append(FormOption(value=value, label=label))
                parsed.append(
                    FormControl(
                        field_name=field_name,
                        control_type=control_type,
                        required=_require_bool(item.get("required"), f"{prefix}.required", False),
                        disabled=_require_bool(item.get("disabled"), f"{prefix}.disabled", False),
                        label_text=label_text,
                        placeholder=placeholder,
                        max_length=max_length,
                        options=options,
                        checked_default=checked_default,
                        consent_control=_require_bool(
                            item.get("consent_control"), f"{prefix}.consent_control", False
                        ),
                    )
                )
            reference = self._next_id(
                "snapshot_seq", "FC-SNAP-", self.config.control_snapshots
            )
            for snapshot in self.config.control_snapshots.values():
                if (
                    snapshot.capture_reference == capture.capture_reference
                    and snapshot.standing == "current"
                ):
                    snapshot.standing = "superseded"
                    snapshot.superseded_by = reference
            snapshot = FormControlSnapshot(
                control_snapshot_reference=reference,
                case_reference=capture.case_reference,
                capture_reference=capture.capture_reference,
                hostname=capture.hostname,
                form_id=selected.form_id,
                form_name=selected.form_name,
                form_action_url=action,
                form_method=form_method,
                form_enctype=form_enctype,
                submit_control_label=_optional_text(
                    submit_control_label, "submit_control_label"
                ),
                controls=parsed,
                inspected_at=self._stamp(),
                standing="current",
                superseded_by=None,
            )
            self.config.control_snapshots[reference] = snapshot
            return _snapshot_dict(snapshot)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_control_snapshot(self, control_snapshot_reference: str) -> dict:
        """Read one recorded control inventory in full, including every control's flags.

        Read-only. A superseded or voided snapshot stays readable but cannot be submitted
        against; only a current one accepts a studio-test submission.

        Args:
            control_snapshot_reference: Snapshot to read, e.g. FC-SNAP-0001.

        Returns:
            The full snapshot: form identity, action, method, enctype, the ordered controls
            array, derived control_count and consent summary, inspected_at and standing.
        """
        try:
            return _snapshot_dict(self._snapshot(control_snapshot_reference))
        except Refusal as exc:
            return exc.envelope()
    @tool
    def submit_test_submission(
        self,
        control_snapshot_reference: str,
        message_field_name: str,
        message_text: str,
        values: List[Dict[str, Optional[str]]],
    ) -> dict:
        """Send one clearly marked studio-test submission against the current control inventory.

        Requires a current snapshot on a live capture, a message carrying the studio-test
        marker, and values drawn only from the snapshot's named, enabled controls. The desk
        stamps submitted_at from its clock; one attempt per capture may be awaiting-return or
        returned, and a returned attempt blocks further test mail.

        Args:
            control_snapshot_reference: Current snapshot to submit against, e.g. FC-SNAP-0001.
            message_field_name: Field name of the control carrying the marked message.
            message_text: Message body; must contain the studio-test marker STUDIO TEST.
            values: Entries besides the message, each {field_name, value (string|null)}; a
                consent control's non-null value records that the tester observed it ticked and
                null records it unticked. Field names must match the snapshot exactly.

        Returns:
            The stored attempt with its submission_attempt_reference, attempt_number, the
            ordered submitted_values actually sent, submitted_at and state awaiting-return.
            No form-return evidence exists until the return or the absence is recorded.
        """
        try:
            snapshot = self._snapshot(control_snapshot_reference)
            if snapshot.standing != "current":
                raise Refusal(
                    "snapshot-not-current",
                    f"snapshot {snapshot.control_snapshot_reference} has standing "
                    f"{snapshot.standing}; re-inspect the form on the live capture",
                    "control_snapshot_reference",
                )
            capture = self._capture(snapshot.capture_reference)
            if capture.standing != "live":
                raise Refusal(
                    "capture-not-live",
                    f"capture {capture.capture_reference} has standing {capture.standing}",
                    "capture_reference",
                )
            attempts = self._attempts_on(capture.capture_reference)
            for attempt in attempts:
                if attempt.state == "returned":
                    raise Refusal(
                        "already-returned",
                        f"attempt {attempt.submission_attempt_reference} on capture "
                        f"{capture.capture_reference} already returned a record; void its "
                        f"evidence to release the capture",
                        "control_snapshot_reference",
                    )
            for attempt in attempts:
                if attempt.state == "awaiting-return":
                    raise Refusal(
                        "attempt-pending",
                        f"attempt {attempt.submission_attempt_reference} on capture "
                        f"{capture.capture_reference} is still awaiting-return; record its "
                        f"return or absence, or void it",
                        "control_snapshot_reference",
                    )
            message_field = _require_text(message_field_name, "message_field_name")
            body = _require_text(message_text, "message_text")
            if STUDIO_TEST_MARKER not in body:
                raise Refusal(
                    "marker-missing",
                    f"message_text must contain the studio-test marker {STUDIO_TEST_MARKER}",
                    "message_text",
                )
            target = None
            for control in snapshot.controls:
                if control.field_name == message_field:
                    target = control
                    break
            if (
                target is None
                or target.disabled
                or target.control_type in NON_VALUE_CONTROL_TYPES
                or target.control_type == "file"
            ):
                raise Refusal(
                    "unknown-control",
                    f"message_field_name {message_field} is not a named, enabled, submittable "
                    f"control in snapshot {snapshot.control_snapshot_reference}",
                    "message_field_name",
                )
            if not isinstance(values, list):
                raise Refusal("invalid-field", "values must be an array of objects", "values")
            supplied: Dict[str, Optional[str]] = {}
            for index, item in enumerate(values):
                if not isinstance(item, dict):
                    raise Refusal(
                        "invalid-field", f"values[{index}] must be an object", "values"
                    )
                name = item.get("field_name")
                if not isinstance(name, str) or name == "":
                    raise Refusal(
                        "invalid-field",
                        f"values[{index}].field_name must be a non-empty string",
                        "values",
                    )
                raw = item.get("value")
                if raw is not None and not isinstance(raw, str):
                    raise Refusal(
                        "invalid-field",
                        f"values[{index}].value must be a string or null",
                        "values",
                    )
                if name in supplied:
                    raise Refusal(
                        "duplicate-field",
                        f"field_name {name} appears more than once in values",
                        "values",
                    )
                if name == message_field:
                    raise Refusal(
                        "duplicate-field",
                        f"field_name {name} carries message_text; do not also supply it in "
                        f"values",
                        "values",
                    )
                control = None
                for candidate in snapshot.controls:
                    if candidate.field_name == name:
                        control = candidate
                        break
                if control is None:
                    raise Refusal(
                        "unknown-control",
                        f"field_name {name} is not a named control in snapshot "
                        f"{snapshot.control_snapshot_reference}",
                        "values",
                    )
                if control.disabled:
                    raise Refusal(
                        "disabled-control",
                        f"field_name {name} is disabled and contributes no entry",
                        "values",
                    )
                if control.control_type == "file":
                    raise Refusal(
                        "unsupported-control",
                        f"field_name {name} is a file control, which this desk does not submit",
                        "values",
                    )
                supplied[name] = raw
            for control in snapshot.controls:
                if (
                    control.consent_control
                    or not control.required
                    or control.disabled
                    or control.field_name is None
                    or control.control_type in NON_VALUE_CONTROL_TYPES
                ):
                    continue
                if control.field_name == message_field:
                    continue
                value = supplied.get(control.field_name)
                if value is None or value.strip() == "":
                    raise Refusal(
                        "required-value-missing",
                        f"required control {control.field_name} needs a non-empty value",
                        "values",
                    )
            entries: List[SubmittedValue] = []
            for control in snapshot.controls:
                name = control.field_name
                if name is None or control.disabled:
                    continue
                if control.control_type in NON_VALUE_CONTROL_TYPES:
                    continue
                if name == message_field:
                    entries.append(
                        SubmittedValue(
                            field_name=name,
                            control_type=control.control_type,
                            value=body,
                            consent_checked=False,
                        )
                    )
                    continue
                if name not in supplied:
                    continue
                value = supplied[name]
                if control.consent_control:
                    entries.append(
                        SubmittedValue(
                            field_name=name,
                            control_type=control.control_type,
                            value=value,
                            consent_checked=value is not None,
                        )
                    )
                    continue
                if value is None:
                    continue
                entries.append(
                    SubmittedValue(
                        field_name=name,
                        control_type=control.control_type,
                        value=value,
                        consent_checked=False,
                    )
                )
            reference = self._next_id(
                "submission_seq", "FC-SUB-", self.config.test_submissions
            )
            attempt = TestSubmission(
                submission_attempt_reference=reference,
                case_reference=snapshot.case_reference,
                capture_reference=snapshot.capture_reference,
                control_snapshot_reference=snapshot.control_snapshot_reference,
                attempt_number=len(attempts) + 1,
                submitted_values=entries,
                message_field_name=message_field,
                message_text=body,
                studio_test_marker=STUDIO_TEST_MARKER,
                request_method=snapshot.form_method,
                request_url=snapshot.form_action_url,
                submitted_at=self._stamp(),
                state="awaiting-return",
                void_reason_code=None,
            )
            self.config.test_submissions[reference] = attempt
            return _attempt_dict(attempt)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_test_submission(self, submission_attempt_reference: str) -> dict:
        """Read one recorded studio-test attempt in full, including the entries actually sent.

        Read-only. Use it to confirm what went out before recording a return, an absence or a
        void.

        Args:
            submission_attempt_reference: Attempt to read, e.g. FC-SUB-0001.

        Returns:
            The attempt with its ordered submitted_values, marked message, request method and
            URL, desk-stamped submitted_at, state and void_reason_code, plus
            form_evidence_reference when a record cites it.
        """
        try:
            attempt = self._attempt(submission_attempt_reference)
            evidence_reference = None
            for evidence in self.config.form_evidence.values():
                if evidence.submission_attempt_reference == attempt.submission_attempt_reference:
                    evidence_reference = evidence.form_evidence_reference
                    break
            return _attempt_dict(attempt, evidence_reference)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def void_test_submission(
        self,
        submission_attempt_reference: str,
        reason_code: Literal[
            "wrong-capture",
            "wrong-form",
            "duplicate-attempt",
            "mis-observed-response",
            "site-defect-obscured",
            "challenge-blocked",
        ],
    ) -> dict:
        """Retire a studio-test attempt that is still awaiting a return.

        The attempt stays readable but never yields evidence; with no attempt left
        awaiting-return or returned, the capture accepts a fresh attempt numbered
        attempt_number + 1 on the same current snapshot.

        Args:
            submission_attempt_reference: Attempt in state awaiting-return to retire.
            reason_code: One of wrong-capture, wrong-form, duplicate-attempt,
                mis-observed-response, site-defect-obscured or challenge-blocked.

        Returns:
            The voided attempt's reference, attempt_number, state, void_reason_code and
            capture_released_for_new_attempt.
        """
        try:
            attempt = self._attempt(submission_attempt_reference)
            if attempt.state != "awaiting-return":
                if attempt.state == "returned":
                    raise Refusal(
                        "attempt-closed",
                        f"attempt {attempt.submission_attempt_reference} is in state returned; "
                        f"retire its evidence through void_form_evidence",
                        "submission_attempt_reference",
                    )
                raise Refusal(
                    "attempt-closed",
                    f"attempt {attempt.submission_attempt_reference} is in state "
                    f"{attempt.state} and cannot be voided again",
                    "submission_attempt_reference",
                )
            if reason_code not in VOID_REASON_CODES:
                raise Refusal(
                    "invalid-reason-code",
                    f"reason_code must be one of {VOID_REASON_CODES}",
                    "reason_code",
                )
            attempt.state = "voided"
            attempt.void_reason_code = reason_code
            released = not any(
                other.state in ("awaiting-return", "returned")
                for other in self._attempts_on(attempt.capture_reference)
            )
            return {
                "submission_attempt_reference": attempt.submission_attempt_reference,
                "capture_reference": attempt.capture_reference,
                "attempt_number": attempt.attempt_number,
                "state": attempt.state,
                "void_reason_code": attempt.void_reason_code,
                "submitted_at": attempt.submitted_at,
                "capture_released_for_new_attempt": released,
            }
        except Refusal as exc:
            return exc.envelope()
    @tool
    def record_returned_record(
        self,
        submission_attempt_reference: str,
        site_submission_reference: str,
        acknowledgement_text: str,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        response_http_status: Optional[int] = None,
        response_final_url: Optional[str] = None,
    ) -> dict:
        """Record the submission reference and acknowledgement the client's form returned.

        Closes the studio-test attempt and mints citable form-return evidence at version 1
        with standing satisfied, citing the attempt's capture and snapshot. The values are
        recorded exactly as observed; the desk invents nothing about the site's wording.

        Args:
            submission_attempt_reference: Attempt in state awaiting-return, e.g. FC-SUB-0001.
            site_submission_reference: Reference the client's form handler returned, as observed.
            acknowledgement_text: Acknowledgement text the site showed, as observed.
            received_at: UTC instant the returned record was received; at or after the
                attempt's submitted_at and not later than the desk clock.
            response_http_status: HTTP status of the site's response, or null when not observed.
            response_final_url: URL the response finally resolved to, or null.

        Returns:
            The new evidence version with its form_evidence_reference, evidence_instant,
            standing satisfied and citable_as_form_return true; cite it for form-return.
        """
        try:
            attempt = self._attempt(submission_attempt_reference)
            if attempt.state != "awaiting-return":
                raise Refusal(
                    "attempt-closed",
                    f"attempt {attempt.submission_attempt_reference} is in state "
                    f"{attempt.state} and cannot receive a returned record",
                    "submission_attempt_reference",
                )
            capture = self._capture(attempt.capture_reference)
            if capture.standing != "live":
                raise Refusal(
                    "capture-not-live",
                    f"capture {capture.capture_reference} has standing {capture.standing}",
                    "capture_reference",
                )
            site_reference = _require_text(
                site_submission_reference, "site_submission_reference"
            )
            acknowledgement = _require_text(acknowledgement_text, "acknowledgement_text")
            received = _parse_instant(received_at, "received_at")
            submitted = _parse_instant(attempt.submitted_at, "submitted_at")
            now = self._now()
            if received < submitted:
                raise Refusal(
                    "out-of-order-evidence",
                    f"received_at {_fmt(received)} is earlier than submitted_at "
                    f"{attempt.submitted_at}",
                    "received_at",
                )
            if received > now:
                raise Refusal(
                    "future-instant",
                    f"received_at {_fmt(received)} is later than the desk clock {_fmt(now)}",
                    "received_at",
                )
            status = _optional_int(response_http_status, "response_http_status", 100, 599)
            final_url = _optional_text(response_final_url, "response_final_url")
            reference = self._next_id("evidence_seq", "FC-EV-", self.config.form_evidence)
            stamp = self._stamp()
            version = FormEvidenceVersion(
                evidence_version=1,
                is_current=True,
                outcome="returned-record",
                site_submission_reference=site_reference,
                acknowledgement_text=acknowledgement,
                received_at=_fmt(received),
                response_http_status=status,
                response_final_url=final_url,
                observed_error_text=None,
                field_errors=[],
                challenge_present=False,
                evidence_instant=_fmt(received),
                observed_at=stamp,
                standing="satisfied",
                stale_reason_code=None,
                void_reason_code=None,
                void_note=None,
                correction_reason=None,
                recorded_at=stamp,
            )
            evidence = FormEvidence(
                form_evidence_reference=reference,
                evidence_kind="form-return",
                case_reference=attempt.case_reference,
                hostname=capture.hostname,
                capture_reference=attempt.capture_reference,
                submission_attempt_reference=attempt.submission_attempt_reference,
                control_snapshot_reference=attempt.control_snapshot_reference,
                versions=[version],
            )
            attempt.state = "returned"
            self.config.form_evidence[reference] = evidence
            return _evidence_payload(evidence, self.config.render_captures)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def record_missing_return(
        self,
        submission_attempt_reference: str,
        observed_error_text: Optional[str] = None,
        field_errors: Optional[List[Dict[str, Optional[str]]]] = None,
        response_http_status: Optional[int] = None,
        response_final_url: Optional[str] = None,
        challenge_present: Optional[bool] = None,
    ) -> dict:
        """Record that the studio-test submission produced no usable returned record.

        The absence must cite something observed: error text, per-field errors, a status of
        400 or above, or a challenge. It mints form-return evidence at version 1 with standing
        unsatisfied, which stays readable and auditable but never satisfies the kind.

        Args:
            submission_attempt_reference: Attempt in state awaiting-return, e.g. FC-SUB-0001.
            observed_error_text: Error text the site showed, or null when it showed none.
            field_errors: Per-control errors the site reported, each {field_name, message}.
            response_http_status: HTTP status of the response, or null when not observed.
            response_final_url: URL the response finally resolved to, or null.
            challenge_present: True when a human-verification or bot challenge was interposed.

        Returns:
            The new evidence version with standing unsatisfied, its evidence_instant from the
            desk clock and citable_as_form_return false; a further attempt may then be sent.
        """
        try:
            attempt = self._attempt(submission_attempt_reference)
            if attempt.state != "awaiting-return":
                raise Refusal(
                    "attempt-closed",
                    f"attempt {attempt.submission_attempt_reference} is in state "
                    f"{attempt.state} and cannot receive an absence record",
                    "submission_attempt_reference",
                )
            capture = self._capture(attempt.capture_reference)
            if capture.standing != "live":
                raise Refusal(
                    "capture-not-live",
                    f"capture {capture.capture_reference} has standing {capture.standing}",
                    "capture_reference",
                )
            error_text = _optional_text(observed_error_text, "observed_error_text")
            status = _optional_int(response_http_status, "response_http_status", 100, 599)
            final_url = _optional_text(response_final_url, "response_final_url")
            challenge = _require_bool(challenge_present, "challenge_present", False)
            errors: List[FieldError] = []
            if field_errors is not None:
                if not isinstance(field_errors, list):
                    raise Refusal(
                        "invalid-field", "field_errors must be an array", "field_errors"
                    )
                for index, item in enumerate(field_errors):
                    if not isinstance(item, dict):
                        raise Refusal(
                            "invalid-field",
                            f"field_errors[{index}] must be an object",
                            "field_errors",
                        )
                    name = item.get("field_name")
                    message = item.get("message")
                    if name is not None and not isinstance(name, str):
                        raise Refusal(
                            "invalid-field",
                            f"field_errors[{index}].field_name must be a string or null",
                            "field_errors",
                        )
                    if message is not None and not isinstance(message, str):
                        raise Refusal(
                            "invalid-field",
                            f"field_errors[{index}].message must be a string or null",
                            "field_errors",
                        )
                    errors.append(FieldError(field_name=name, message=message))
            has_error_text = error_text is not None and error_text.strip() != ""
            has_field_errors = any(
                (fe.message is not None and fe.message.strip() != "") for fe in errors
            )
            if not (has_error_text or has_field_errors or (status is not None and status >= 400) or challenge):
                raise Refusal(
                    "no-observation",
                    "supply error text, field errors, a status of 400 or above, or "
                    "challenge_present true",
                    "observed_error_text",
                )
            reference = self._next_id("evidence_seq", "FC-EV-", self.config.form_evidence)
            stamp = self._stamp()
            version = FormEvidenceVersion(
                evidence_version=1,
                is_current=True,
                outcome="no-returned-record",
                site_submission_reference=None,
                acknowledgement_text=None,
                received_at=None,
                response_http_status=status,
                response_final_url=final_url,
                observed_error_text=error_text,
                field_errors=errors,
                challenge_present=challenge,
                evidence_instant=stamp,
                observed_at=stamp,
                standing="unsatisfied",
                stale_reason_code=None,
                void_reason_code=None,
                void_note=None,
                correction_reason=None,
                recorded_at=stamp,
            )
            evidence = FormEvidence(
                form_evidence_reference=reference,
                evidence_kind="form-return",
                case_reference=attempt.case_reference,
                hostname=capture.hostname,
                capture_reference=attempt.capture_reference,
                submission_attempt_reference=attempt.submission_attempt_reference,
                control_snapshot_reference=attempt.control_snapshot_reference,
                versions=[version],
            )
            attempt.state = "no-return"
            self.config.form_evidence[reference] = evidence
            return _evidence_payload(evidence, self.config.render_captures)
        except Refusal as exc:
            return exc.envelope()
    @tool
    def correct_form_evidence(
        self,
        form_evidence_reference: str,
        correction_reason: str,
        site_submission_reference: Optional[str] = None,
        acknowledgement_text: Optional[str] = None,
        observed_error_text: Optional[str] = None,
        response_http_status: Optional[int] = None,
        response_final_url: Optional[str] = None,
    ) -> dict:
        """Fix a mis-transcribed response detail by minting a superseding evidence version.

        The new version inherits the immutable bindings, outcome and every instant, so a
        transcription fix can never move the cited evidence_instant or revive evidence whose
        capture was retaken or voided. A wrong response altogether must be voided and
        re-observed instead of rewritten: a no-returned-record version may not gain a site
        reference or acknowledgement, and a returned-record version may not lose either
        (outcome-field-conflict).

        Args:
            form_evidence_reference: Evidence reference whose current version is corrected.
            correction_reason: Why the transcription is being corrected.
            site_submission_reference: Corrected site reference; omit to keep the current value.
            acknowledgement_text: Corrected acknowledgement text; omit to keep the current one.
            observed_error_text: Corrected error text on an absence record; omit to keep it.
            response_http_status: Corrected response status; omit to keep the current value.
            response_final_url: Corrected final URL; omit to keep the current value.

        Returns:
            The new current version with evidence_version incremented, its standing carried
            over, correction_reason recorded and citable_as_form_return recomputed.
        """
        try:
            evidence = self._evidence(form_evidence_reference)
            current = _current_version(evidence)
            if current.standing in ("voided", "stale"):
                raise Refusal(
                    "evidence-not-citable",
                    f"current version of {evidence.form_evidence_reference} is "
                    f"{current.standing}; re-inspect the replacement capture and resubmit",
                    "form_evidence_reference",
                )
            reason = _require_text(correction_reason, "correction_reason")
            new_reference = current.site_submission_reference
            new_ack = current.acknowledgement_text
            new_error = current.observed_error_text
            new_status = current.response_http_status
            new_url = current.response_final_url
            if site_submission_reference is not None:
                new_reference = _require_text(
                    site_submission_reference, "site_submission_reference"
                )
            if acknowledgement_text is not None:
                new_ack = _require_text(acknowledgement_text, "acknowledgement_text")
            if observed_error_text is not None:
                new_error = _require_text(observed_error_text, "observed_error_text")
            if response_http_status is not None:
                new_status = _require_int(response_http_status, "response_http_status", 100, 599)
            if response_final_url is not None:
                new_url = _require_text(response_final_url, "response_final_url")
            if current.outcome == "no-returned-record":
                if new_reference is not None:
                    raise Refusal(
                        "outcome-field-conflict",
                        f"outcome no-returned-record cannot carry a site_submission_reference; "
                        f"void {evidence.form_evidence_reference} and re-observe instead",
                        "site_submission_reference",
                    )
                if new_ack is not None:
                    raise Refusal(
                        "outcome-field-conflict",
                        f"outcome no-returned-record cannot carry an acknowledgement_text; "
                        f"void {evidence.form_evidence_reference} and re-observe instead",
                        "acknowledgement_text",
                    )
            elif current.outcome == "returned-record":
                if new_reference is None:
                    raise Refusal(
                        "outcome-field-conflict",
                        "outcome returned-record requires a non-empty site_submission_reference",
                        "site_submission_reference",
                    )
                if new_ack is None:
                    raise Refusal(
                        "outcome-field-conflict",
                        "outcome returned-record requires a non-empty acknowledgement_text",
                        "acknowledgement_text",
                    )
            if (
                new_reference == current.site_submission_reference
                and new_ack == current.acknowledgement_text
                and new_error == current.observed_error_text
                and new_status == current.response_http_status
                and new_url == current.response_final_url
            ):
                raise Refusal(
                    "no-change",
                    "the supplied values equal the current version; nothing to correct",
                    "form_evidence_reference",
                )
            current.is_current = False
            version = FormEvidenceVersion(
                evidence_version=current.evidence_version + 1,
                is_current=True,
                outcome=current.outcome,
                site_submission_reference=new_reference,
                acknowledgement_text=new_ack,
                received_at=current.received_at,
                response_http_status=new_status,
                response_final_url=new_url,
                observed_error_text=new_error,
                field_errors=list(current.field_errors),
                challenge_present=current.challenge_present,
                evidence_instant=current.evidence_instant,
                observed_at=current.observed_at,
                standing=current.standing,
                stale_reason_code=current.stale_reason_code,
                void_reason_code=None,
                void_note=None,
                correction_reason=reason,
                recorded_at=self._stamp(),
            )
            evidence.versions.append(version)
            return _evidence_payload(evidence, self.config.render_captures)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def void_form_evidence(
        self,
        form_evidence_reference: str,
        reason_code: Literal[
            "wrong-capture",
            "wrong-form",
            "duplicate-attempt",
            "mis-observed-response",
            "site-defect-obscured",
            "challenge-blocked",
        ],
        void_note: Optional[str] = None,
    ) -> dict:
        """Retire a form-return evidence record so it stops being citable.

        The current version becomes voided with the coded reason and stays readable for audit;
        if its attempt is in state returned, that attempt is voided too, which releases the
        capture for a fresh, correctly numbered studio-test attempt.

        Args:
            form_evidence_reference: Evidence reference to retire, e.g. FC-EV-0001.
            reason_code: One of wrong-capture, wrong-form, duplicate-attempt,
                mis-observed-response, site-defect-obscured or challenge-blocked.
            void_note: Optional short note explaining the void.

        Returns:
            The voided current version with citable_as_form_return false, the cited attempt's
            state and capture_released_for_new_attempt.
        """
        try:
            evidence = self._evidence(form_evidence_reference)
            if reason_code not in VOID_REASON_CODES:
                raise Refusal(
                    "invalid-reason-code",
                    f"reason_code must be one of {VOID_REASON_CODES}",
                    "reason_code",
                )
            current = _current_version(evidence)
            if current.standing == "voided":
                raise Refusal(
                    "already-voided",
                    f"current version of {evidence.form_evidence_reference} is already voided",
                    "form_evidence_reference",
                )
            note = _optional_text(void_note, "void_note")
            current.standing = "voided"
            current.void_reason_code = reason_code
            current.void_note = note
            attempt = self.config.test_submissions.get(evidence.submission_attempt_reference)
            if attempt is not None and attempt.state == "returned":
                attempt.state = "voided"
                attempt.void_reason_code = reason_code
            released = True
            if attempt is not None:
                released = not any(
                    other.state in ("awaiting-return", "returned")
                    for other in self._attempts_on(attempt.capture_reference)
                )
            return {
                "form_evidence_reference": evidence.form_evidence_reference,
                "evidence_version": current.evidence_version,
                "is_current": current.is_current,
                "outcome": current.outcome,
                "standing": current.standing,
                "void_reason_code": current.void_reason_code,
                "void_note": current.void_note,
                "citable_as_form_return": False,
                "submission_attempt_reference": evidence.submission_attempt_reference,
                "submission_attempt_state": attempt.state if attempt is not None else None,
                "capture_released_for_new_attempt": released,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_form_evidence(self, form_evidence_reference: str) -> dict:
        """Read one form-return evidence reference with every version of it, newest first.

        Read-only. AcceptanceDesk cites the current version's reference, evidence_instant and
        standing; earlier versions show what a correction replaced.

        Args:
            form_evidence_reference: Evidence reference to read, e.g. FC-EV-0001.

        Returns:
            The reference with its immutable bindings, citable_as_form_return (true only when
            the current version is satisfied and its capture is still live) and versions[]
            carrying outcome, values, instants, standing and void or correction reasons.
        """
        try:
            evidence = self._evidence(form_evidence_reference)
            versions = sorted(
                evidence.versions, key=lambda v: v.evidence_version, reverse=True
            )
            return {
                "form_evidence_reference": evidence.form_evidence_reference,
                "evidence_kind": evidence.evidence_kind,
                "case_reference": evidence.case_reference,
                "hostname": evidence.hostname,
                "capture_reference": evidence.capture_reference,
                "submission_attempt_reference": evidence.submission_attempt_reference,
                "control_snapshot_reference": evidence.control_snapshot_reference,
                "citable_as_form_return": _citable(evidence, self.config.render_captures),
                "versions": [_version_dict(v) for v in versions],
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_form_evidence(
        self,
        case_reference: str,
        standing: Optional[Literal["satisfied", "unsatisfied", "stale", "voided"]] = None,
    ) -> dict:
        """List the form-return evidence recorded for a migration case, newest instant first.

        Read-only. Returns current versions only, so AcceptanceDesk can pick the one satisfied
        reference and the tester can spot stale or voided observations.

        Args:
            case_reference: Migration case reference to list evidence for.
            standing: Optional filter, one of satisfied, unsatisfied, stale or voided.

        Returns:
            {evidence: [...], count}; each row carries form_evidence_reference, evidence_version,
            outcome, standing, evidence_instant, the cited capture, attempt and snapshot,
            site_submission_reference and citable_as_form_return.
        """
        try:
            case = _require_text(case_reference, "case_reference")
            if standing is not None and standing not in EVIDENCE_STANDINGS:
                raise Refusal(
                    "invalid-field",
                    f"standing must be one of {EVIDENCE_STANDINGS} or null",
                    "standing",
                )
            rows = []
            for evidence in self.config.form_evidence.values():
                if evidence.case_reference != case:
                    continue
                version = _current_version(evidence)
                if standing is not None and version.standing != standing:
                    continue
                rows.append(
                    {
                        "form_evidence_reference": evidence.form_evidence_reference,
                        "evidence_version": version.evidence_version,
                        "evidence_kind": evidence.evidence_kind,
                        "outcome": version.outcome,
                        "standing": version.standing,
                        "evidence_instant": version.evidence_instant,
                        "capture_reference": evidence.capture_reference,
                        "submission_attempt_reference": evidence.submission_attempt_reference,
                        "control_snapshot_reference": evidence.control_snapshot_reference,
                        "site_submission_reference": version.site_submission_reference,
                        "stale_reason_code": version.stale_reason_code,
                        "void_reason_code": version.void_reason_code,
                        "citable_as_form_return": _citable(
                            evidence, self.config.render_captures
                        ),
                    }
                )
            rows.sort(
                key=lambda row: (
                    _parse_instant(row["evidence_instant"], "evidence_instant"),
                    row["form_evidence_reference"],
                ),
                reverse=True,
            )
            return {"evidence": rows, "count": len(rows)}
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_reference_data(self, catalog: Optional[str] = None) -> dict:
        """Read the closed catalogs the inspection, submission and evidence steps use.

        Read-only. Values are fixed; use them to choose accepted control types, form methods,
        encodings, response statuses, evidence kinds and standings, and void or stale reasons.

        Args:
            catalog: Optional catalog name: control_type, form_method, form_enctype,
                response_http_status, evidence_kind, evidence_standing, capture_standing,
                attempt_state, void_reason_code, stale_reason_code or entry_list_rule; omit
                for every catalog.

        Returns:
            {catalogs: [{name, codes, notes}]}, one entry per catalog requested.
        """
        try:
            if catalog is None:
                return {"catalogs": [REFERENCE_DATA[name] for name in CATALOG_ORDER]}
            if not isinstance(catalog, str) or catalog not in REFERENCE_DATA:
                raise Refusal(
                    "unknown-catalog",
                    f"catalog {catalog} is not defined",
                    "catalog",
                )
            return {"catalogs": [REFERENCE_DATA[catalog]]}
        except Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    FormRef,
    FormOption,
    FormControl,
    RenderCaptureReference,
    FormControlSnapshot,
    SubmittedValue,
    TestSubmission,
    FieldError,
    FormEvidenceVersion,
    FormEvidence,
    FormCheckState,
]

TOOL_CLASS = FormCheck
