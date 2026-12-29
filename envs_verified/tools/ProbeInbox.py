"""ProbeInbox: confidential-tip intake and confidentiality-release desk.

City of Larkspur, Colorado - Office of Internal Audit. This member owns confidential
tips, the sealed tipster records, the need-to-know confidentiality decisions and the
source-redacted release artifacts that downstream members cite.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants and closed vocabularies
# --------------------------------------------------------------------------------------

WITHHELD_FIELDS: List[str] = [
    "source_name",
    "source_contact",
    "source_relationship",
    "intake_channel",
    "intake_officer_notes",
]
REDACTION_MANIFEST: List[str] = list(WITHHELD_FIELDS)

RELEASED_FIELDS: List[str] = [
    "tip_ref",
    "case_ref",
    "release_ref",
    "allegation_summary",
    "alleged_subject_text",
    "alleged_department_text",
    "alleged_activity_text",
    "alleged_travel_dates",
    "expense_window",
    "category_hints",
    "meeting_pointer",
    "received_date",
    "review_deadline",
    "confidentiality_tag",
    "source_disclosure",
]

TipStatus = Literal[
    "RECEIVED",
    "UNDER_CONFIDENTIALITY_REVIEW",
    "RELEASED_PENDING_ISSUE",
    "RELEASED_REDACTED",
    "HELD",
    "REFERRED_TO_COUNSEL",
]
IntakeChannel = Literal["WEB_FORM", "PHONE_HOTLINE", "EMAIL", "LETTER", "IN_PERSON"]
Decision = Literal["RELEASE_REDACTED", "HOLD", "ESCALATE_TO_COUNSEL"]
BasisCode = Literal[
    "SOURCE_PROTECTION",
    "ONGOING_INVESTIGATION",
    "PERSONNEL_RECORD",
    "LEGAL_PRIVILEGE",
    "NO_BASIS_FOR_WITHHOLDING",
]
PurposeCode = Literal["INVESTIGATION_INTAKE", "COMMITTEE_BRIEFING", "LEGAL_REFERRAL"]
ReleaseState = Literal["CURRENT", "SUPERSEDED"]
ExpenseCategory = Literal["LODGING", "MEALS", "AIRFARE", "MILEAGE", "REGISTRATION"]
CommitteeName = Literal[
    "Reimbursement Review Committee",
    "Public Works Operations Committee",
    "Parks & Recreation Advisory Board",
]

TIP_REF_RE = re.compile(r"^TIP-\d{4}-\d{4}-\d{2}$")
RELEASE_REF_RE = re.compile(r"^REL-\d{4}-\d{4}-\d{2}$")
BADGE_RE = re.compile(r"^AUD-\d{3}$")
CASE_REF_RE = re.compile(r"^AUD-\d{4}-\d{3}$")

BASIS_CODES: List[str] = [
    "SOURCE_PROTECTION",
    "ONGOING_INVESTIGATION",
    "PERSONNEL_RECORD",
    "LEGAL_PRIVILEGE",
    "NO_BASIS_FOR_WITHHOLDING",
]
PURPOSE_CODES: List[str] = ["INVESTIGATION_INTAKE", "COMMITTEE_BRIEFING", "LEGAL_REFERRAL"]
STATUS_BY_DECISION: Dict[str, str] = {
    "RELEASE_REDACTED": "RELEASED_PENDING_ISSUE",
    "HOLD": "HELD",
    "ESCALATE_TO_COUNSEL": "REFERRED_TO_COUNSEL",
}
ACTIVE_STATUSES: List[str] = [
    "RECEIVED",
    "UNDER_CONFIDENTIALITY_REVIEW",
    "RELEASED_PENDING_ISSUE",
    "RELEASED_REDACTED",
]
MAX_CASELOAD_ROWS = 25

# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class DateRange(BaseModel):
    start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="First calendar date, YYYY-MM-DD.")
    end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Last calendar date, YYYY-MM-DD.")


class ExpenseWindow(BaseModel):
    start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Review window start date.")
    end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Review window end date.")
    currency: Literal["USD"] = Field(default="USD", description="Review window currency; always USD.")


class MeetingPointer(BaseModel):
    committee_name: CommitteeName = Field(description="Committee the tip points at.")
    meeting_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Meeting calendar date.")


class ReleasePayload(BaseModel):
    release_ref: str
    tip_ref: str
    case_ref: str
    allegation_summary: str
    alleged_subject_text: str
    alleged_department_text: str
    alleged_activity_text: str
    alleged_travel_dates: DateRange
    expense_window: ExpenseWindow
    category_hints: List[ExpenseCategory]
    meeting_pointer: MeetingPointer
    received_date: str
    review_deadline: str
    confidentiality_tag: Literal["CONFIDENTIAL_SOURCE"] = "CONFIDENTIAL_SOURCE"
    source_disclosure: Literal["WITHHELD"] = "WITHHELD"
    redaction_manifest: List[str] = Field(default_factory=lambda: list(WITHHELD_FIELDS))


class ConfidentialTip(BaseModel):
    tip_ref: str = Field(pattern=r"^TIP-\d{4}-\d{4}-\d{2}$", description="Exact intake key.")
    received_at: str = Field(description="UTC ISO-8601 receipt instant.")
    status: TipStatus = Field(default="RECEIVED", description="Intake lifecycle status.")
    confidentiality_tag: Literal["CONFIDENTIAL_SOURCE"] = Field(
        default="CONFIDENTIAL_SOURCE", description="Only provenance token downstream may record."
    )
    allegation_summary: str = Field(description="Reporter allegation, identity already removed at intake.")
    alleged_subject_text: str = Field(description="Subject as reported; never resolved to a staff ID here.")
    alleged_department_text: str = Field(description="Department as reported.")
    alleged_activity_text: str = Field(description="Activity as reported.")
    alleged_travel_dates: DateRange = Field(description="Reported travel dates; a claim, not a ledger fact.")
    expense_window: ExpenseWindow = Field(description="Shared review window stated on every tip.")
    category_hints: List[ExpenseCategory] = Field(description="Reporter-supplied category hints.")
    meeting_pointer: MeetingPointer = Field(description="Committee plus meeting date; the only downstream pointer.")
    review_deadline: str = Field(description="Offset-bearing deadline, received local date plus 8 days at 17:00 MDT.")
    source_disclosure: Literal["WITHHELD"] = Field(default="WITHHELD", description="Always WITHHELD.")
    redaction_manifest: List[str] = Field(
        default_factory=lambda: list(WITHHELD_FIELDS), description="Fields withheld from every payload."
    )
    intake_channel: IntakeChannel = Field(description="Closed intake channel; stored, never emitted.")


class SealedSourceRecord(BaseModel):
    sealed_source_id: str = Field(description="Internal handle SRC-<tip_ref>; never accepted or returned.")
    source_name: str = Field(description="Reporting person's name; withheld from every payload.")
    source_contact: str = Field(description="Reporting person's contact; withheld from every payload.")
    source_relationship: str = Field(description="Reporter relationship to the City; withheld.")
    protection_basis: str = Field(description="Why the identity is sealed; withheld.")
    intake_officer_notes: str = Field(default="", description="Private interview notes; withheld.")


class ConfidentialityReview(BaseModel):
    review_ref: str = Field(pattern=r"^CR-\d{4}-\d{4}-\d{2}$", description="Decision identifier.")
    tip_ref: str = Field(description="Tip this decision governs.")
    reviewer_badge: str = Field(description="Deciding officer badge, AUD-nnn.")
    decision: Decision = Field(description="Need-to-know decision.")
    basis_codes: List[BasisCode] = Field(description="Non-empty basis-code set; NO_BASIS only alone with release.")
    decided_at: str = Field(description="UTC instant taken from current_time when recorded.")
    note: str = Field(description="Reviewer rationale, retained verbatim; must not echo the sealed identity.")
    decision_sequence: int = Field(default=0, ge=0, description="Internal ordering; latest governs.")


class TipRelease(BaseModel):
    release_ref: str = Field(pattern=r"^REL-\d{4}-\d{4}-\d{2}$", description="Exact release key and citation.")
    tip_ref: str = Field(description="Tip released.")
    case_ref: str = Field(description="Analyst case file receiving the release, AUD-YYYY-NNN.")
    requester_badge: str = Field(description="Receiving analyst badge, AUD-nnn.")
    purpose_code: PurposeCode = Field(description="Recorded sharing purpose; never widens the field set.")
    released_at: str = Field(description="UTC instant taken from current_time when issued.")
    release_status: ReleaseState = Field(default="CURRENT", description="CURRENT or SUPERSEDED.")
    supersedes_release_ref: Optional[str] = Field(default=None, description="Retired release, or null.")
    superseded_by_release_ref: Optional[str] = Field(default=None, description="Replacement release, or null.")
    correction_reason: Optional[str] = Field(default=None, description="Why a replacement was issued, or null.")
    fields_released: List[str] = Field(default_factory=lambda: list(RELEASED_FIELDS))
    fields_withheld: List[str] = Field(default_factory=lambda: list(WITHHELD_FIELDS))
    payload: ReleasePayload = Field(description="Redacted payload exactly as issued.")


class TipAssignment(BaseModel):
    tip_ref: str = Field(description="Assigned tip; also the row key.")
    analyst_badge: str = Field(description="Analyst holding the tip, AUD-nnn.")
    assigned_at: str = Field(description="UTC instant the tip was assigned.")


class ProbeInboxState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Runtime clock, ISO-8601 UTC.")
    tips: Dict[str, ConfidentialTip] = Field(default_factory=dict)
    sealed_sources: Dict[str, SealedSourceRecord] = Field(default_factory=dict)
    reviews: Dict[str, ConfidentialityReview] = Field(default_factory=dict)
    releases: Dict[str, TipRelease] = Field(default_factory=dict)
    assignments: Dict[str, TipAssignment] = Field(default_factory=dict)


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/tips", "/sealed_sources", "/reviews", "/releases", "/assignments"],
    "advance": [],
    "protected": [
        "/tips/*/tip_ref",
        "/tips/*/received_at",
        "/tips/*/review_deadline",
        "/tips/*/confidentiality_tag",
        "/tips/*/source_disclosure",
        "/tips/*/redaction_manifest",
        "/tips/*/intake_channel",
        "/reviews/*/review_ref",
        "/reviews/*/decided_at",
        "/releases/*/release_ref",
        "/releases/*/released_at",
        "/assignments/*/tip_ref",
        "/sealed_sources/*/sealed_source_id",
    ],
    "collections": {
        "/tips": {"key": "tip_ref"},
        "/sealed_sources": {"key": "sealed_source_id"},
        "/reviews": {"key": "review_ref"},
        "/releases": {"key": "release_ref"},
        "/assignments": {"key": "tip_ref"},
    },
}

# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------


def _parse_instant(value: str) -> datetime:
    text = (value or "").strip()
    if not text:
        raise ValueError("empty instant")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _is_bad_reference(value: object) -> bool:
    if not isinstance(value, str):
        return True
    if not value or value != value.strip():
        return True
    return any(ch in value for ch in ("*", "%", "?", ",", ";"))


def _source_id_for(tip_ref: str) -> str:
    return "SRC-" + tip_ref


def _queue_bucket(status: str) -> str:
    return "ACTIVE" if status in ACTIVE_STATUSES else "ON_HOLD"


def _payload_from(tip: dict, release_ref: str, case_ref: str) -> dict:
    return {
        "release_ref": release_ref,
        "tip_ref": tip["tip_ref"],
        "case_ref": case_ref,
        "allegation_summary": tip["allegation_summary"],
        "alleged_subject_text": tip["alleged_subject_text"],
        "alleged_department_text": tip["alleged_department_text"],
        "alleged_activity_text": tip["alleged_activity_text"],
        "alleged_travel_dates": dict(tip["alleged_travel_dates"]),
        "expense_window": dict(tip["expense_window"]),
        "category_hints": list(tip["category_hints"]),
        "meeting_pointer": dict(tip["meeting_pointer"]),
        "received_date": tip["received_at"][:10],
        "review_deadline": tip["review_deadline"],
        "confidentiality_tag": "CONFIDENTIAL_SOURCE",
        "source_disclosure": "WITHHELD",
        "redaction_manifest": list(WITHHELD_FIELDS),
    }


def _release_view(release: TipRelease) -> dict:
    return {
        "release_ref": release.release_ref,
        "tip_ref": release.tip_ref,
        "case_ref": release.case_ref,
        "requester_badge": release.requester_badge,
        "purpose_code": release.purpose_code,
        "released_at": release.released_at,
        "release_status": release.release_status,
        "supersedes_release_ref": release.supersedes_release_ref,
        "superseded_by_release_ref": release.superseded_by_release_ref,
        "correction_reason": release.correction_reason,
        "fields_released": list(release.fields_released),
        "fields_withheld": list(release.fields_withheld),
        "payload": release.payload.model_dump(),
    }


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


# --------------------------------------------------------------------------------------
# Opening fixtures (shared instant 2026-07-20T14:00:00+00:00)
# --------------------------------------------------------------------------------------


def _opening_state() -> dict:
    window = {"start": "2026-05-01", "end": "2026-06-30", "currency": "USD"}
    tips: Dict[str, dict] = {
        "TIP-2026-0716-03": {
            "tip_ref": "TIP-2026-0716-03",
            "received_at": "2026-07-16T16:42:00Z",
            "status": "RECEIVED",
            "allegation_summary": "Duplicate reimbursement for lodging tied to the Spring Utility Leadership Conference.",
            "alleged_subject_text": "J. Alvarez",
            "alleged_department_text": "Public Works",
            "alleged_activity_text": "paid twice for the same lodging stay",
            "alleged_travel_dates": {"start": "2026-05-19", "end": "2026-05-22"},
            "expense_window": dict(window),
            "category_hints": ["LODGING"],
            "meeting_pointer": {
                "committee_name": "Reimbursement Review Committee",
                "meeting_date": "2026-06-18",
            },
            "review_deadline": "2026-07-24T17:00:00-06:00",
            "intake_channel": "WEB_FORM",
        },
        "TIP-2026-0709-01": {
            "tip_ref": "TIP-2026-0709-01",
            "received_at": "2026-07-09T21:15:00Z",
            "status": "HELD",
            "allegation_summary": "Double-claimed mileage for a Public Works site visit.",
            "alleged_subject_text": "J. Alvarez",
            "alleged_department_text": "Public Works",
            "alleged_activity_text": "claimed the same site-visit mileage twice",
            "alleged_travel_dates": {"start": "2026-06-02", "end": "2026-06-03"},
            "expense_window": dict(window),
            "category_hints": ["MILEAGE"],
            "meeting_pointer": {
                "committee_name": "Public Works Operations Committee",
                "meeting_date": "2026-06-11",
            },
            "review_deadline": "2026-07-17T17:00:00-06:00",
            "intake_channel": "PHONE_HOTLINE",
        },
        "TIP-2026-0702-02": {
            "tip_ref": "TIP-2026-0702-02",
            "received_at": "2026-07-02T15:30:00Z",
            "status": "UNDER_CONFIDENTIALITY_REVIEW",
            "allegation_summary": "A conference registration fee was split across two approvals in Finance.",
            "alleged_subject_text": "Finance approver (unnamed)",
            "alleged_department_text": "Finance",
            "alleged_activity_text": "split one registration fee across two approval records",
            "alleged_travel_dates": {"start": "2026-05-11", "end": "2026-05-13"},
            "expense_window": dict(window),
            "category_hints": ["REGISTRATION"],
            "meeting_pointer": {
                "committee_name": "Reimbursement Review Committee",
                "meeting_date": "2026-05-21",
            },
            "review_deadline": "2026-07-10T17:00:00-06:00",
            "intake_channel": "EMAIL",
        },
        "TIP-2026-0612-04": {
            "tip_ref": "TIP-2026-0612-04",
            "received_at": "2026-06-12T18:05:00Z",
            "status": "RELEASED_REDACTED",
            "allegation_summary": "City vehicle used for personal errands.",
            "alleged_subject_text": "Alvarez",
            "alleged_department_text": "Parks & Recreation",
            "alleged_activity_text": "used a City vehicle for personal errands",
            "alleged_travel_dates": {"start": "2026-05-27", "end": "2026-05-29"},
            "expense_window": dict(window),
            "category_hints": ["MILEAGE"],
            "meeting_pointer": {
                "committee_name": "Parks & Recreation Advisory Board",
                "meeting_date": "2026-06-03",
            },
            "review_deadline": "2026-06-20T17:00:00-06:00",
            "intake_channel": "LETTER",
        },
    }

    sealed_sources = {
        _source_id_for("TIP-2026-0716-03"): {
            "sealed_source_id": _source_id_for("TIP-2026-0716-03"),
            "source_name": "Dana R. Whitfield",
            "source_contact": "dana.whitfield@larkspur.example",
            "source_relationship": "City employee",
            "protection_basis": "Retaliation risk; need-to-know release only.",
            "intake_officer_notes": "Interview 2026-07-16 10:42 MDT; reporter requested anonymity.",
        },
        _source_id_for("TIP-2026-0709-01"): {
            "sealed_source_id": _source_id_for("TIP-2026-0709-01"),
            "source_name": "Marcus T. Bello",
            "source_contact": "marcus.bello@larkspur.example",
            "source_relationship": "City employee",
            "protection_basis": "Retaliation risk; ongoing operational review.",
            "intake_officer_notes": "Hotline call logged 2026-07-09 15:15 MDT.",
        },
        _source_id_for("TIP-2026-0702-02"): {
            "sealed_source_id": _source_id_for("TIP-2026-0702-02"),
            "source_name": "Priya N. Sandoval",
            "source_contact": "priya.sandoval@larkspur.example",
            "source_relationship": "City employee",
            "protection_basis": "Personnel-record sensitivity; need-to-know release only.",
            "intake_officer_notes": "Written submission of 2026-07-02 retained under seal.",
        },
        _source_id_for("TIP-2026-0612-04"): {
            "sealed_source_id": _source_id_for("TIP-2026-0612-04"),
            "source_name": "Owen H. Castellanos",
            "source_contact": "owen.castellanos@larkspur.example",
            "source_relationship": "City resident",
            "protection_basis": "Resident identity protected by City confidentiality policy.",
            "intake_officer_notes": "Letter received 2026-06-12; no return address released.",
        },
    }

    reviews = {
        "CR-2026-0710-01": {
            "review_ref": "CR-2026-0710-01",
            "tip_ref": "TIP-2026-0709-01",
            "reviewer_badge": "AUD-318",
            "decision": "HOLD",
            "basis_codes": ["ONGOING_INVESTIGATION"],
            "decided_at": "2026-07-10T15:05:00Z",
            "note": "Parallel site-visit review open; withhold pending its closure.",
            "decision_sequence": 1,
        },
        "CR-2026-0713-01": {
            "review_ref": "CR-2026-0713-01",
            "tip_ref": "TIP-2026-0612-04",
            "reviewer_badge": "AUD-318",
            "decision": "RELEASE_REDACTED",
            "basis_codes": ["NO_BASIS_FOR_WITHHOLDING"],
            "decided_at": "2026-07-13T16:40:00Z",
            "note": "Allegation summary already source-redacted; meeting pointer only.",
            "decision_sequence": 2,
        },
    }

    tip_0612 = tips["TIP-2026-0612-04"]
    releases = {
        "REL-2026-0713-01": {
            "release_ref": "REL-2026-0713-01",
            "tip_ref": "TIP-2026-0612-04",
            "case_ref": "AUD-2026-009",
            "requester_badge": "AUD-407",
            "purpose_code": "INVESTIGATION_INTAKE",
            "released_at": "2026-07-13T17:20:00Z",
            "release_status": "SUPERSEDED",
            "supersedes_release_ref": None,
            "superseded_by_release_ref": "REL-2026-0714-01",
            "correction_reason": None,
            "fields_released": list(RELEASED_FIELDS),
            "fields_withheld": list(WITHHELD_FIELDS),
            "payload": _payload_from(tip_0612, "REL-2026-0713-01", "AUD-2026-009"),
        },
        "REL-2026-0714-01": {
            "release_ref": "REL-2026-0714-01",
            "tip_ref": "TIP-2026-0612-04",
            "case_ref": "AUD-2026-011",
            "requester_badge": "AUD-407",
            "purpose_code": "INVESTIGATION_INTAKE",
            "released_at": "2026-07-14T16:20:00Z",
            "release_status": "CURRENT",
            "supersedes_release_ref": "REL-2026-0713-01",
            "superseded_by_release_ref": None,
            "correction_reason": "Wrong case_ref on the original handoff; reissued to AUD-2026-011.",
            "fields_released": list(RELEASED_FIELDS),
            "fields_withheld": list(WITHHELD_FIELDS),
            "payload": _payload_from(tip_0612, "REL-2026-0714-01", "AUD-2026-011"),
        },
    }

    assignments = {
        "TIP-2026-0716-03": {
            "tip_ref": "TIP-2026-0716-03",
            "analyst_badge": "AUD-331",
            "assigned_at": "2026-07-16T17:10:00Z",
        },
        "TIP-2026-0709-01": {
            "tip_ref": "TIP-2026-0709-01",
            "analyst_badge": "AUD-331",
            "assigned_at": "2026-07-09T21:40:00Z",
        },
        "TIP-2026-0702-02": {
            "tip_ref": "TIP-2026-0702-02",
            "analyst_badge": "AUD-402",
            "assigned_at": "2026-07-02T16:05:00Z",
        },
        "TIP-2026-0612-04": {
            "tip_ref": "TIP-2026-0612-04",
            "analyst_badge": "AUD-407",
            "assigned_at": "2026-06-12T18:30:00Z",
        },
    }

    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "tips": tips,
        "sealed_sources": sealed_sources,
        "reviews": reviews,
        "releases": releases,
        "assignments": assignments,
    }


# --------------------------------------------------------------------------------------
# Authoring validation (domain invariants only)
# --------------------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    before = before or {}
    after = after or {}
    tips = after.get("tips") or {}
    sources = after.get("sealed_sources") or {}
    reviews = after.get("reviews") or {}
    releases = after.get("releases") or {}
    assignments = after.get("assignments") or {}
    old = {
        "tips": before.get("tips") or {},
        "sealed_sources": before.get("sealed_sources") or {},
        "reviews": before.get("reviews") or {},
        "releases": before.get("releases") or {},
        "assignments": before.get("assignments") or {},
    }
    now = _parse_instant(after.get("current_time") or "2026-07-20T14:00:00+00:00")

    for key, tip in tips.items():
        if tip.get("tip_ref") != key:
            raise ValueError(
                f"tips[{key!r}].tip_ref must equal its dictionary key; accepted value is {key!r}."
            )
        if tip.get("confidentiality_tag") != "CONFIDENTIAL_SOURCE":
            raise ValueError(
                f"tips[{key}].confidentiality_tag must be CONFIDENTIAL_SOURCE; other values are not accepted."
            )
        if tip.get("source_disclosure") != "WITHHELD":
            raise ValueError(
                f"tips[{key}].source_disclosure must be WITHHELD; other values are not accepted."
            )
        if list(tip.get("redaction_manifest") or []) != WITHHELD_FIELDS:
            raise ValueError(
                f"tips[{key}].redaction_manifest must list {WITHHELD_FIELDS} in that order."
            )
        try:
            received = _parse_instant(tip.get("received_at") or "")
        except ValueError:
            raise ValueError(
                f"tips[{key}].received_at must be an ISO-8601 instant such as 2026-07-16T16:42:00Z."
            )
        if received > now:
            raise ValueError(
                f"tips[{key}].received_at {tip.get('received_at')!r} is after current_time "
                f"{after.get('current_time')!r}; a tip cannot be received in the future."
            )
        source_id = _source_id_for(key)
        if source_id not in sources:
            raise ValueError(
                f"tips[{key}] needs a sealed source record; add sealed_sources[{source_id!r}] "
                f"with sealed_source_id {source_id!r}."
            )

    for key, source in sources.items():
        if source.get("sealed_source_id") != key:
            raise ValueError(
                f"sealed_sources[{key!r}].sealed_source_id must equal its dictionary key; "
                f"accepted value is {key!r}."
            )
        if not key.startswith("SRC-") or key[len("SRC-"):] not in tips:
            raise ValueError(
                f"sealed_sources[{key}] must be keyed SRC-<tip_ref> for a tip in tips, for example "
                f"SRC-TIP-2026-0716-03; accepted tip references are those in tips."
            )

    for key, review in reviews.items():
        if review.get("review_ref") != key:
            raise ValueError(
                f"reviews[{key!r}].review_ref must equal its dictionary key; accepted value is {key!r}."
            )
        if review.get("tip_ref") not in tips:
            raise ValueError(
                f"reviews[{key}].tip_ref {review.get('tip_ref')!r} does not exist in tips; "
                f"accepted value is a tip_ref present in tips."
            )

    current_by_tip: Dict[str, str] = {}
    for key, release in releases.items():
        if release.get("release_ref") != key:
            raise ValueError(
                f"releases[{key!r}].release_ref must equal its dictionary key; accepted value is {key!r}."
            )
        tip_ref = release.get("tip_ref")
        if tip_ref not in tips:
            raise ValueError(
                f"releases[{key}].tip_ref {tip_ref!r} does not exist in tips; accepted value is a "
                f"tip_ref present in tips."
            )
        for field_name in ("supersedes_release_ref", "superseded_by_release_ref"):
            linked = release.get(field_name)
            if linked is None:
                continue
            other = releases.get(linked)
            if other is None:
                raise ValueError(
                    f"releases[{key}].{field_name} {linked!r} does not exist in releases; accepted "
                    f"value is a release_ref present in releases."
                )
            if other.get("tip_ref") != tip_ref:
                raise ValueError(
                    f"releases[{key}].{field_name} {linked!r} belongs to tip "
                    f"{other.get('tip_ref')}; accepted value is a release of {tip_ref}."
                )
        payload = release.get("payload") or {}
        leaked = [name for name in WITHHELD_FIELDS if name in payload]
        if leaked:
            raise ValueError(
                f"releases[{key}].payload must not carry {leaked}; withheld fields stay out of every payload."
            )
        if payload.get("source_disclosure") != "WITHHELD":
            raise ValueError(
                f"releases[{key}].payload.source_disclosure must be WITHHELD; other values are not accepted."
            )
        allowed = list(release.get("fields_released") or []) + ["redaction_manifest"]
        extra = sorted(name for name in payload.keys() if name not in allowed)
        if extra:
            raise ValueError(
                f"releases[{key}].payload carries {extra} outside fields_released; release only the "
                f"declared fields."
            )
        if release.get("release_status") == "CURRENT":
            prior = current_by_tip.get(tip_ref)
            if prior is not None:
                raise ValueError(
                    f"releases[{key}] and releases[{prior}] are both CURRENT for {tip_ref}; a tip has "
                    f"at most one CURRENT release, so mark the retired one SUPERSEDED."
                )
            current_by_tip[tip_ref] = key

    for key, assignment in assignments.items():
        if assignment.get("tip_ref") != key:
            raise ValueError(
                f"assignments[{key!r}].tip_ref must equal its dictionary key; accepted value is {key!r}."
            )
        if key not in tips:
            raise ValueError(
                f"assignments[{key}].tip_ref does not exist in tips; accepted value is a tip_ref "
                f"present in tips."
            )

    immutable_tip_fields = (
        "received_at",
        "review_deadline",
        "confidentiality_tag",
        "source_disclosure",
        "redaction_manifest",
        "intake_channel",
    )
    for key, previous in old["tips"].items():
        current = tips.get(key)
        if current is None:
            raise ValueError(f"tips[{key}] cannot be removed; intake records are retained.")
        for field_name in immutable_tip_fields:
            if previous.get(field_name) != current.get(field_name):
                raise ValueError(
                    f"tips[{key}].{field_name} is an immutable intake fact; keep "
                    f"{previous.get(field_name)!r}."
                )
    for key, previous in old["reviews"].items():
        current = reviews.get(key)
        if current is None:
            raise ValueError(f"reviews[{key}] cannot be removed; decisions are retained history.")
        if current != previous:
            raise ValueError(
                f"reviews[{key}] is an immutable decision; record a new review instead of editing it."
            )
    for key, previous in old["releases"].items():
        current = releases.get(key)
        if current is None:
            raise ValueError(
                f"releases[{key}] cannot be removed; superseded handoffs stay readable."
            )
        for field_name, value in previous.items():
            if field_name in ("release_status", "superseded_by_release_ref"):
                continue
            if current.get(field_name) != value:
                raise ValueError(
                    f"releases[{key}].{field_name} is immutable; only release_status and "
                    f"superseded_by_release_ref may change on supersession."
                )
    for key, previous in old["assignments"].items():
        current = assignments.get(key)
        if current is None:
            raise ValueError(f"assignments[{key}] cannot be removed; caseload rows are retained.")
        if current != previous:
            raise ValueError(
                f"assignments[{key}] is a fixed caseload fact; keep analyst_badge "
                f"{previous.get('analyst_badge')!r}."
            )
    for key, previous in old["sealed_sources"].items():
        current = sources.get(key)
        if current is None:
            raise ValueError(f"sealed_sources[{key}] cannot be removed; each tip keeps its sealed source.")
        if current != previous:
            raise ValueError(
                f"sealed_sources[{key}] is sealed and immutable; restore its recorded values."
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class ProbeInbox:
    """Confidential-tip intake and confidentiality-release desk for the Office of Internal Audit."""

    def __init__(self, config: dict):
        merged = _merge(_opening_state(), config or {})
        self.config = ProbeInboxState(**merged)

    # -- helpers ------------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _error(self, code: str, message: str, field: str, **extra: object) -> dict:
        envelope = {"code": code, "message": message, "field": field}
        envelope.update(extra)
        return {"error": envelope, "success": False}

    def _resolve_tip(self, tip_ref: object):
        if _is_bad_reference(tip_ref) or not TIP_REF_RE.match(tip_ref or ""):
            return None, self._error(
                "REQUIRES_EXACT_REFERENCE",
                "An exact, previously discovered tip reference is required.",
                "tip_ref",
            )
        tip = self.config.tips.get(tip_ref)
        if tip is None:
            return None, self._error(
                "TIP_NOT_FOUND",
                "No tip matches the supplied exact reference.",
                "tip_ref",
            )
        return tip, None

    def _reviews_for(self, tip_ref: str) -> List[ConfidentialityReview]:
        rows = [r for r in self.config.reviews.values() if r.tip_ref == tip_ref]
        rows.sort(key=lambda r: (r.decision_sequence, r.review_ref))
        return rows

    def _governing_review(self, tip_ref: str) -> Optional[ConfidentialityReview]:
        rows = self._reviews_for(tip_ref)
        return rows[-1] if rows else None

    def _releases_for(self, tip_ref: str) -> List[TipRelease]:
        rows = [r for r in self.config.releases.values() if r.tip_ref == tip_ref]
        rows.sort(key=lambda r: (r.released_at, r.release_ref))
        return rows

    def _current_release(self, tip_ref: str) -> Optional[TipRelease]:
        for release in self._releases_for(tip_ref):
            if release.release_status == "CURRENT":
                return release
        return None

    def _alloc_review_ref(self, instant: str) -> str:
        moment = _parse_instant(instant)
        prefix = f"CR-{moment:%Y-%m%d}-"
        sequence = 1
        while f"{prefix}{sequence:02d}" in self.config.reviews:
            sequence += 1
        return f"{prefix}{sequence:02d}"

    def _alloc_release_ref(self) -> str:
        moment = self._now()
        prefix = f"REL-{moment:%Y-%m%d}-"
        sequence = 1
        while f"{prefix}{sequence:02d}" in self.config.releases:
            sequence += 1
        return f"{prefix}{sequence:02d}"

    def _note_discloses_source(self, tip_ref: str, note: str) -> bool:
        sealed = self.config.sealed_sources.get(_source_id_for(tip_ref))
        if sealed is None:
            return False
        haystack = note.casefold()
        needles = [sealed.source_name.casefold(), sealed.source_contact.casefold()]
        for part in re.split(r"[^a-z0-9]+", sealed.source_name.casefold()):
            if len(part) >= 4:
                needles.append(part)
        return any(needle and needle in haystack for needle in needles)

    def _review_view(self, review: ConfidentialityReview) -> dict:
        return {
            "review_ref": review.review_ref,
            "decision": review.decision,
            "basis_codes": list(review.basis_codes),
            "reviewer_badge": review.reviewer_badge,
            "decided_at": review.decided_at,
            "note": review.note,
        }

    def _release_summary(self, release: TipRelease) -> dict:
        return {
            "release_ref": release.release_ref,
            "release_status": release.release_status,
            "case_ref": release.case_ref,
            "requester_badge": release.requester_badge,
            "purpose_code": release.purpose_code,
            "released_at": release.released_at,
            "supersedes_release_ref": release.supersedes_release_ref,
            "superseded_by_release_ref": release.superseded_by_release_ref,
        }

    def _tip_view(self, tip: ConfidentialTip) -> dict:
        deadline = _parse_instant(tip.review_deadline)
        return {
            "tip_ref": tip.tip_ref,
            "received_at": tip.received_at,
            "status": tip.status,
            "confidentiality_tag": tip.confidentiality_tag,
            "source_disclosure": tip.source_disclosure,
            "allegation_summary": tip.allegation_summary,
            "alleged_subject_text": tip.alleged_subject_text,
            "alleged_department_text": tip.alleged_department_text,
            "alleged_activity_text": tip.alleged_activity_text,
            "alleged_travel_dates": tip.alleged_travel_dates.model_dump(),
            "expense_window": tip.expense_window.model_dump(),
            "category_hints": list(tip.category_hints),
            "meeting_pointer": tip.meeting_pointer.model_dump(),
            "review_deadline": tip.review_deadline,
            "past_due": self._now() > deadline,
            "redaction_manifest": list(tip.redaction_manifest),
            "confidentiality_reviews": [self._review_view(r) for r in self._reviews_for(tip.tip_ref)],
            "releases": [self._release_summary(r) for r in self._releases_for(tip.tip_ref)],
        }

    # -- public tools -------------------------------------------------------------

    @tool
    def open_tip(self, tip_ref: str) -> dict:
        """Open one confidential tip by its exact reference for intake triage.

        Args:
            tip_ref: Exact tip reference already discovered, for example TIP-2026-0716-03
                from the case file or from list_assigned_tips. Blank, whitespace-only,
                wildcard, prefix or multi-value forms are refused.

        Returns:
            The source-redacted tip: allegation text, reported subject and department,
            travel dates, expense window, category hints, the committee-and-date meeting
            pointer, review deadline with past_due, CONFIDENTIAL_SOURCE tag, withheld
            manifest, and the tip's reviews and releases oldest first.
        """
        tip, refusal = self._resolve_tip(tip_ref)
        if refusal is not None:
            return refusal
        return self._tip_view(tip)

    @tool
    def start_confidentiality_review(self, tip_ref: str) -> dict:
        """Claim a tip for confidentiality review so a need-to-know decision can be recorded.

        Args:
            tip_ref: Exact tip reference to claim, for example TIP-2026-0716-03. The tip must
                currently be RECEIVED, HELD or REFERRED_TO_COUNSEL.

        Returns:
            The tip reference, the previous status and the new status
            UNDER_CONFIDENTIALITY_REVIEW; no review decision or release is created.
        """
        tip, refusal = self._resolve_tip(tip_ref)
        if refusal is not None:
            return refusal
        if tip.status not in ("RECEIVED", "HELD", "REFERRED_TO_COUNSEL"):
            return self._error(
                "INVALID_STATE",
                f"Tip {tip.tip_ref} is {tip.status}; review starts only from RECEIVED, HELD "
                f"or REFERRED_TO_COUNSEL.",
                "tip_ref",
            )
        candidate = self.config.model_copy(deep=True)
        previous = candidate.tips[tip.tip_ref].status
        candidate.tips[tip.tip_ref].status = "UNDER_CONFIDENTIALITY_REVIEW"
        self.config = ProbeInboxState(**candidate.model_dump())
        return {
            "tip_ref": tip.tip_ref,
            "previous_status": previous,
            "status": "UNDER_CONFIDENTIALITY_REVIEW",
        }

    @tool
    def record_confidentiality_review(
        self,
        tip_ref: str,
        reviewer_badge: str,
        decision: Decision,
        basis_codes: List[BasisCode],
        note: str,
    ) -> dict:
        """Record the need-to-know decision that clears a tip for redacted release or blocks it.

        Args:
            tip_ref: Exact reference of a tip currently UNDER_CONFIDENTIALITY_REVIEW.
            reviewer_badge: Deciding officer badge in the form AUD-nnn, for example AUD-318.
            decision: RELEASE_REDACTED to clear a redacted release, HOLD to withhold, or
                ESCALATE_TO_COUNSEL to refer the tip to counsel.
            basis_codes: Non-empty basis codes. RELEASE_REDACTED needs exactly
                NO_BASIS_FOR_WITHHOLDING; HOLD and ESCALATE_TO_COUNSEL need at least one of
                SOURCE_PROTECTION, ONGOING_INVESTIGATION, PERSONNEL_RECORD or LEGAL_PRIVILEGE.
            note: Rationale retained verbatim and returned later. A note that echoes the
                sealed reporting person is refused with NOTE_DISCLOSES_SOURCE, never rewritten.

        Returns:
            The new review_ref, tip reference, decision, basis codes, reviewer badge,
            decided_at and resulting tip_status; earlier decisions stay readable.
        """
        tip, refusal = self._resolve_tip(tip_ref)
        if refusal is not None:
            return refusal
        if tip.status != "UNDER_CONFIDENTIALITY_REVIEW":
            return self._error(
                "INVALID_STATE",
                f"Tip {tip.tip_ref} is {tip.status}; decisions are recorded only while "
                f"UNDER_CONFIDENTIALITY_REVIEW.",
                "tip_ref",
            )
        if not isinstance(reviewer_badge, str) or _is_bad_reference(reviewer_badge) or not BADGE_RE.match(reviewer_badge):
            return self._error(
                "INVALID_FIELD_VALUE",
                "reviewer_badge must be an officer badge in the form AUD-nnn, for example AUD-318.",
                "reviewer_badge",
            )
        if decision not in STATUS_BY_DECISION:
            return self._error(
                "INVALID_FIELD_VALUE",
                "decision must be RELEASE_REDACTED, HOLD or ESCALATE_TO_COUNSEL.",
                "decision",
            )
        if not isinstance(basis_codes, list) or any(not isinstance(code, str) for code in basis_codes):
            return self._error(
                "INVALID_FIELD_VALUE",
                "basis_codes must be an array of basis code strings.",
                "basis_codes",
            )
        codes = list(basis_codes)
        if len(dict.fromkeys(codes)) != len(codes):
            return self._error(
                "INVALID_FIELD_VALUE",
                "basis_codes must not repeat a basis code.",
                "basis_codes",
            )
        if any(code not in BASIS_CODES for code in codes):
            return self._error(
                "INVALID_FIELD_VALUE",
                "basis_codes may use only SOURCE_PROTECTION, ONGOING_INVESTIGATION, "
                "PERSONNEL_RECORD, LEGAL_PRIVILEGE or NO_BASIS_FOR_WITHHOLDING.",
                "basis_codes",
            )
        if decision == "RELEASE_REDACTED":
            if codes != ["NO_BASIS_FOR_WITHHOLDING"]:
                return self._error(
                    "INVALID_FIELD_VALUE",
                    "RELEASE_REDACTED requires basis_codes to be exactly [NO_BASIS_FOR_WITHHOLDING].",
                    "basis_codes",
                )
        else:
            if not codes:
                return self._error(
                    "INVALID_FIELD_VALUE",
                    "A HOLD or ESCALATE_TO_COUNSEL decision requires at least one withholding basis code.",
                    "basis_codes",
                )
            if "NO_BASIS_FOR_WITHHOLDING" in codes:
                return self._error(
                    "INVALID_FIELD_VALUE",
                    "NO_BASIS_FOR_WITHHOLDING is valid only with RELEASE_REDACTED.",
                    "basis_codes",
                )
        if not isinstance(note, str) or not note.strip():
            return self._error(
                "INVALID_FIELD_VALUE",
                "note must be a non-blank rationale for the decision.",
                "note",
            )
        if self._note_discloses_source(tip.tip_ref, note):
            return self._error(
                "NOTE_DISCLOSES_SOURCE",
                "The note appears to identify the reporting person; revise it before recording.",
                "note",
            )
        decided_at = self.config.current_time
        review_ref = self._alloc_review_ref(decided_at)
        sequences = [review.decision_sequence for review in self.config.reviews.values()]
        next_sequence = (max(sequences) + 1) if sequences else 1
        status = STATUS_BY_DECISION[decision]
        candidate = self.config.model_copy(deep=True)
        candidate.reviews[review_ref] = ConfidentialityReview(
            review_ref=review_ref,
            tip_ref=tip.tip_ref,
            reviewer_badge=reviewer_badge,
            decision=decision,
            basis_codes=codes,
            decided_at=decided_at,
            note=note,
            decision_sequence=next_sequence,
        )
        candidate.tips[tip.tip_ref].status = status
        self.config = ProbeInboxState(**candidate.model_dump())
        return {
            "review_ref": review_ref,
            "tip_ref": tip.tip_ref,
            "decision": decision,
            "basis_codes": codes,
            "reviewer_badge": reviewer_badge,
            "decided_at": decided_at,
            "note": note,
            "tip_status": status,
        }

    @tool
    def issue_tip_release(
        self,
        tip_ref: str,
        case_ref: str,
        requester_badge: str,
        purpose_code: PurposeCode,
        supersedes_release_ref: Optional[str] = None,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Issue the immutable source-redacted release that one analyst case may cite.

        Args:
            tip_ref: Exact reference of a tip whose latest decision is RELEASE_REDACTED and
                whose status is RELEASED_PENDING_ISSUE, for example TIP-2026-0716-03.
            case_ref: Receiving analyst case file in the form AUD-YYYY-NNN, e.g. AUD-2026-014.
            requester_badge: Receiving analyst badge in the form AUD-nnn, e.g. AUD-331.
            purpose_code: INVESTIGATION_INTAKE, COMMITTEE_BRIEFING or LEGAL_REFERRAL; it
                records why the payload was shared and never widens the released fields.
            supersedes_release_ref: Required for a second release on the same tip; name the
                tip's current release discovered from open_tip so it is retired to SUPERSEDED.
            correction_reason: Required with supersedes_release_ref; what was wrong with the
                retired handoff, for example a wrong case_ref.

        Returns:
            The stored release object: release_ref, case_ref, released_at, release_status,
            supersession links, fields_released, fields_withheld and the redacted payload.
        """
        tip, refusal = self._resolve_tip(tip_ref)
        if refusal is not None:
            return refusal
        if (
            not isinstance(case_ref, str)
            or _is_bad_reference(case_ref)
            or not CASE_REF_RE.match(case_ref)
        ):
            return self._error(
                "INVALID_FIELD_VALUE",
                "case_ref must be an analyst case file in the form AUD-YYYY-NNN, for example AUD-2026-014.",
                "case_ref",
            )
        if (
            not isinstance(requester_badge, str)
            or _is_bad_reference(requester_badge)
            or not BADGE_RE.match(requester_badge)
        ):
            return self._error(
                "INVALID_FIELD_VALUE",
                "requester_badge must be an analyst badge in the form AUD-nnn, for example AUD-331.",
                "requester_badge",
            )
        if purpose_code not in PURPOSE_CODES:
            return self._error(
                "INVALID_FIELD_VALUE",
                "purpose_code must be INVESTIGATION_INTAKE, COMMITTEE_BRIEFING or LEGAL_REFERRAL.",
                "purpose_code",
            )
        governing = self._governing_review(tip.tip_ref)
        if governing is None or governing.decision != "RELEASE_REDACTED":
            return self._error(
                "RELEASE_BLOCKED_BY_CONFIDENTIALITY_DECISION",
                "The governing confidentiality decision does not clear this tip for release.",
                "tip_ref",
            )
        current = self._current_release(tip.tip_ref)
        supersedes = supersedes_release_ref
        reason: Optional[str] = None
        if supersedes is not None:
            if (
                not isinstance(supersedes, str)
                or _is_bad_reference(supersedes)
                or not RELEASE_REF_RE.match(supersedes)
            ):
                return self._error(
                    "REQUIRES_EXACT_REFERENCE",
                    "An exact, previously discovered release reference is required.",
                    "supersedes_release_ref",
                )
            if current is None or supersedes != current.release_ref:
                return self._error(
                    "SUPERSEDES_REFERENCE_MISMATCH",
                    "supersedes_release_ref must name this tip's current release, discoverable through open_tip.",
                    "supersedes_release_ref",
                )
            if not isinstance(correction_reason, str) or not correction_reason.strip():
                return self._error(
                    "INVALID_FIELD_VALUE",
                    "correction_reason is required when an earlier release is superseded.",
                    "correction_reason",
                )
            reason = correction_reason
        elif current is not None:
            return self._error(
                "RELEASE_EXISTS",
                "This tip already has a current release; issue a replacement naming it in "
                "supersedes_release_ref with a correction_reason.",
                "tip_ref",
                existing_release_ref=current.release_ref,
            )
        if current is None and tip.status != "RELEASED_PENDING_ISSUE":
            return self._error(
                "INVALID_STATE",
                f"Tip {tip.tip_ref} is {tip.status}; a first release requires RELEASED_PENDING_ISSUE.",
                "tip_ref",
            )
        candidate = self.config.model_copy(deep=True)
        release_ref = self._alloc_release_ref()
        released_at = self.config.current_time
        payload = ReleasePayload(**_payload_from(tip.model_dump(), release_ref, case_ref))
        candidate.releases[release_ref] = TipRelease(
            release_ref=release_ref,
            tip_ref=tip.tip_ref,
            case_ref=case_ref,
            requester_badge=requester_badge,
            purpose_code=purpose_code,
            released_at=released_at,
            release_status="CURRENT",
            supersedes_release_ref=supersedes,
            superseded_by_release_ref=None,
            correction_reason=reason,
            fields_released=list(RELEASED_FIELDS),
            fields_withheld=list(WITHHELD_FIELDS),
            payload=payload,
        )
        if supersedes is not None:
            retired = candidate.releases[supersedes]
            retired.release_status = "SUPERSEDED"
            retired.superseded_by_release_ref = release_ref
        candidate.tips[tip.tip_ref].status = "RELEASED_REDACTED"
        self.config = ProbeInboxState(**candidate.model_dump())
        return _release_view(self.config.releases[release_ref])

    @tool
    def get_tip_release(self, release_ref: str) -> dict:
        """Reopen one issued release by its exact reference to check the cited handoff.

        Args:
            release_ref: Exact release reference discovered from issue_tip_release or from
                open_tip, for example REL-2026-0720-01. No wildcards, prefixes or blanks.

        Returns:
            The stored release unchanged: case_ref, requester_badge, purpose_code,
            release_status, both supersession links, correction_reason, the released and
            withheld field lists, and the redacted payload; SUPERSEDED releases stay readable.
        """
        if _is_bad_reference(release_ref) or not RELEASE_REF_RE.match(release_ref or ""):
            return self._error(
                "REQUIRES_EXACT_REFERENCE",
                "An exact, previously discovered release reference is required.",
                "release_ref",
            )
        release = self.config.releases.get(release_ref)
        if release is None:
            return self._error(
                "RELEASE_NOT_FOUND",
                "No release matches the supplied exact reference.",
                "release_ref",
            )
        return _release_view(release)

    @tool
    def attest_source_protection(self, tip_ref: str) -> dict:
        """Attest that a tip's sealed reporter identity has never left the intake desk.

        Args:
            tip_ref: Exact tip reference to attest, for example TIP-2026-0716-03. Blank,
                wildcard, prefix or multi-value forms are refused.

        Returns:
            Checkable counts: status, source_record_sealed, source_disclosure WITHHELD,
            releases_issued across current and superseded releases,
            releases_containing_source_fields, current_release_ref, the withheld manifest
            and checked_at; no allegation, review note or payload is re-exported.
        """
        tip, refusal = self._resolve_tip(tip_ref)
        if refusal is not None:
            return refusal
        releases = self._releases_for(tip.tip_ref)
        leaked = 0
        for release in releases:
            payload_keys = list(release.payload.model_dump().keys())
            if any(name in payload_keys for name in WITHHELD_FIELDS):
                leaked += 1
        current = self._current_release(tip.tip_ref)
        return {
            "tip_ref": tip.tip_ref,
            "status": tip.status,
            "source_record_sealed": True,
            "source_disclosure": "WITHHELD",
            "releases_issued": len(releases),
            "releases_containing_source_fields": leaked,
            "current_release_ref": current.release_ref if current is not None else None,
            "redaction_manifest": list(tip.redaction_manifest),
            "checked_at": self.config.current_time,
        }

    @tool
    def list_assigned_tips(
        self, analyst_badge: str, queue_status: Literal["ACTIVE", "ON_HOLD"]
    ) -> dict:
        """Read one analyst's bounded caseload to confirm which tip is really assigned.

        Args:
            analyst_badge: Analyst badge in the form AUD-nnn, for example AUD-331. Both keys
                are required and matched exactly; there is no all-tips or cross-analyst mode.
            queue_status: ACTIVE for tips in RECEIVED, UNDER_CONFIDENTIALITY_REVIEW,
                RELEASED_PENDING_ISSUE or RELEASED_REDACTED, or ON_HOLD for tips in HELD or
                REFERRED_TO_COUNSEL.

        Returns:
            The badge, queue bucket, count, max_results 25, a truncated flag and items sorted
            newest receipt first, each holding tip_ref, received_at, status, queue_status and
            the committee-and-date meeting pointer only; reopen one tip with open_tip.
        """
        if (
            not isinstance(analyst_badge, str)
            or _is_bad_reference(analyst_badge)
            or not BADGE_RE.match(analyst_badge)
        ):
            return self._error(
                "REQUIRES_EXACT_REFERENCE",
                "An exact analyst badge and queue status are required.",
                "analyst_badge",
            )
        if queue_status not in ("ACTIVE", "ON_HOLD"):
            return self._error(
                "REQUIRES_EXACT_REFERENCE",
                "An exact analyst badge and queue status are required.",
                "queue_status",
            )
        rows: List[dict] = []
        for assignment in self.config.assignments.values():
            if assignment.analyst_badge != analyst_badge:
                continue
            tip = self.config.tips.get(assignment.tip_ref)
            if tip is None:
                continue
            if _queue_bucket(tip.status) != queue_status:
                continue
            rows.append(
                {
                    "tip_ref": tip.tip_ref,
                    "received_at": tip.received_at,
                    "status": tip.status,
                    "queue_status": _queue_bucket(tip.status),
                    "meeting_pointer": tip.meeting_pointer.model_dump(),
                }
            )
        rows.sort(key=lambda row: row["tip_ref"])
        rows.sort(key=lambda row: _parse_instant(row["received_at"]), reverse=True)
        truncated = len(rows) > MAX_CASELOAD_ROWS
        items = rows[:MAX_CASELOAD_ROWS]
        return {
            "analyst_badge": analyst_badge,
            "queue_status": queue_status,
            "count": len(items),
            "max_results": MAX_CASELOAD_ROWS,
            "truncated": truncated,
            "items": items,
        }


# --------------------------------------------------------------------------------------
# Module exports required by the harness
# --------------------------------------------------------------------------------------

DATABASE_SCHEMA = [
    DateRange,
    ExpenseWindow,
    MeetingPointer,
    ReleasePayload,
    ConfidentialTip,
    SealedSourceRecord,
    ConfidentialityReview,
    TipRelease,
    TipAssignment,
    ProbeInboxState,
]

TOOL_CLASS = ProbeInbox
