"""BayStateEnvironmental — MassDEP asbestos-program reviewer console.

The console receives Bayside Abatement's versioned AQ 04 / ANF-001 asbestos removal
notifications for SITE-HMR-14 (project HMR-2026, 14 Hathaway Street, Fall River), reviews
the ten-working-day advance period and the filed work window under 310 CMR 7.15, records
the reviewer's findings, and exports versioned ACCEPTED / CONDITIONAL / REJECTED
acknowledgements. It performs no abatement, no clearance inspection and no demolition
authorization.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

NY_ZONE = ZoneInfo("America/New_York")

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"

# Full 2026 Massachusetts legal holiday list (M.G.L. c. 4, s. 7) used for working-day
# counting; 310 CMR 7.15(1) defines a working day as a day MassDEP is open for business.
MASSACHUSETTS_2026_HOLIDAYS = (
    "2026-01-01",
    "2026-01-19",
    "2026-02-16",
    "2026-04-20",
    "2026-05-25",
    "2026-06-19",
    "2026-07-03",
    "2026-09-07",
    "2026-10-12",
    "2026-11-11",
    "2026-11-26",
    "2026-12-25",
)
_HOLIDAYS = frozenset(MASSACHUSETTS_2026_HOLIDAYS)


class RefusalError(Exception):
    """A controlled refusal that leaves the console state untouched."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> Dict[str, Dict[str, str]]:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


# --------------------------------------------------------------------------- helpers


def _calendar_date(value: str, field: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise RefusalError("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise RefusalError("invalid_date", f"{field} is not a real calendar date: {value}", field) from None


def _instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or value == "":
        raise RefusalError("invalid_timestamp", f"{field} must be an ISO-8601 date-time with a timezone offset", field)
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise RefusalError(
            "invalid_timestamp", f"{field} must be an ISO-8601 date-time with a timezone offset", field
        ) from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RefusalError("invalid_timestamp", f"{field} must include a timezone offset", field)
    return parsed


def _ny_day(value: str, field: str) -> date:
    return _instant(value, field).astimezone(NY_ZONE).date()


def _count_working_days(after_day: date, before_day: date) -> int:
    """Working days strictly after ``after_day`` and strictly before ``before_day``."""
    total = 0
    cursor = after_day + timedelta(days=1)
    while cursor < before_day:
        if cursor.weekday() < 5 and cursor.isoformat() not in _HOLIDAYS:
            total += 1
        cursor += timedelta(days=1)
    return total


def _sort_instant(value: str) -> datetime:
    text = value[:-1] + "+00:00" if isinstance(value, str) and value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return datetime(1, 1, 1, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _int_argument(value, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise RefusalError("invalid_argument", f"{field} must be an integer >= {minimum}", field)
    return value


def _string_argument(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise RefusalError("invalid_argument", f"{field} must be a non-empty string", field)
    return value


def _string_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise RefusalError("invalid_argument", f"{field} must be an array of strings", field)
    collected: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise RefusalError("invalid_argument", f"{field} must contain only strings", field)
        collected.append(item)
    return collected


def _notification_key(notification_id: str, version: int) -> str:
    return f"{notification_id}#v{version}"


def _review_key(notification_id: str, version: int) -> str:
    return f"{notification_id}#v{version}"


def _acknowledgement_key(acknowledgement_id: str, version: int) -> str:
    return f"{acknowledgement_id}#v{version}"


def _acknowledgement_id_for(notification_id: str) -> str:
    if notification_id.startswith("ASB-"):
        return "ACK-" + notification_id[len("ASB-"):]
    return "ACK-" + notification_id


# ----------------------------------------------------------------------------- state


class ReferenceRow(BaseModel):
    """A shared reference row that this console reads but never writes."""

    ref_id: str = Field(default="", description="Shared reference identifier, e.g. SITE-HMR-14.")
    name: str = Field(default="", description="Human-readable name of the referenced organisation, site or project.")
    kind: Literal["PROJECT", "SITE", "PARTY", "LABORATORY", "AUTHORITY"] = Field(
        default="PARTY", description="Reference kind used by the completeness check."
    )
    detail: str = Field(default="", description="Short descriptive detail for the reviewer.")


class ReceivedAbatementNotification(BaseModel):
    """One peer-owned ANF-001 notification version, held verbatim as received."""

    notification_id: str = Field(default="", description="Bayside's filing business identifier, preserved verbatim.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1; corrections increment by one.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior notification version superseded; null on version 1."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="SUBMITTED, or WITHDRAWN for a terminal withdrawal version."
    )
    work_order_id: str = Field(default="", description="Bayside work order business ID cited by the filing.")
    work_order_version: int = Field(default=1, ge=1, description="Version of the cited work order.")
    contractor_party_id: str = Field(default="", description="Abatement contractor party ID; shared reference ABT-0007.")
    site_id: str = Field(default="", description="Site identifier; shared reference SITE-HMR-14.")
    project_id: str = Field(default="", description="Project identifier; shared reference HMR-2026.")
    notification_date: str = Field(
        default="", pattern=DATE_PATTERN, description="Calendar date declared on the filing (America/New_York)."
    )
    work_start_date: str = Field(
        default="", pattern=DATE_PATTERN, description="Filed work-window start date (America/New_York), including set-up."
    )
    work_end_date: str = Field(
        default="", pattern=DATE_PATTERN, description="Filed work-window end date (America/New_York)."
    )
    abatement_method: str = Field(default="", description="Ordinary string naming the abatement work-practice method.")
    submitted_at: str = Field(default="", description="Timezone-aware instant the filer submitted this version.")
    imported_at: str = Field(default="", description="Console instant at which this version arrived; arrival order.")


class NotificationReview(BaseModel):
    """Local reviewer findings and determination for one notification version."""

    notification_id: str = Field(default="", description="Business ID of the reviewed notification.")
    notification_version: int = Field(default=1, ge=1, description="Exact reviewed notification version.")
    reviewed_at: str = Field(default="", description="Console instant at which the review was recorded.")
    receipt_date: str = Field(
        default="", pattern=DATE_PATTERN, description="America/New_York date of the reviewed notification's submitted_at."
    )
    advance_period_working_days: int = Field(
        default=0, ge=0, description="Working days after receipt_date and before work_start_date."
    )
    advance_period_met: bool = Field(default=False, description="True when the advance period is at least ten working days.")
    deficiency_deadline: str = Field(
        default="", pattern=DATE_PATTERN, description="receipt_date plus ten calendar days, inclusive."
    )
    window_valid: bool = Field(default=False, description="True when work_end_date is not before work_start_date.")
    completeness_valid: bool = Field(default=False, description="True when the shared project, site and contractor references resolve.")
    completeness_findings: List[str] = Field(default_factory=list, description="Unresolved declarations or references; empty when complete.")
    revision_valid: bool = Field(default=True, description="True when the version satisfies the revision window rules.")
    revision_findings: List[str] = Field(default_factory=list, description="Revision failures; empty when valid.")
    determination: Literal["ACCEPTED", "CONDITIONAL", "REJECTED"] = Field(
        default="ACCEPTED", description="Reviewer decision for this notification version."
    )
    conditions: List[str] = Field(default_factory=list, description="Conditions carried into the acknowledgement; non-empty only for CONDITIONAL.")
    reasons: List[str] = Field(default_factory=list, description="Reviewer reasons; non-empty for CONDITIONAL and REJECTED.")


class NotificationAcknowledgement(BaseModel):
    """The Department's versioned acknowledgement, exported as the fixed wire."""

    acknowledgement_id: str = Field(default="", description="Department acknowledgement business identifier.")
    version: int = Field(default=1, ge=1, description="Integer acknowledgement version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior acknowledgement version superseded; null on version 1."
    )
    status: Literal["ACCEPTED", "CONDITIONAL", "REJECTED"] = Field(
        default="ACCEPTED", description="ACCEPTED, CONDITIONAL or REJECTED; there is no WITHDRAWN or VOID member."
    )
    notification_id: str = Field(default="", description="Exact reviewed notification business ID.")
    notification_version: int = Field(default=1, ge=1, description="Exact reviewed notification version.")
    received_date: str = Field(
        default="", pattern=DATE_PATTERN, description="America/New_York receipt date echoing the reviewed notification."
    )
    conditions: List[str] = Field(default_factory=list, description="Condition strings; non-empty only for CONDITIONAL.")
    agency_id: str = Field(default="MADEP-ASB", description="Always MADEP-ASB.")
    issued_at: str = Field(default="", description="Timezone-aware instant the acknowledgement was issued.")


def _default_references() -> Dict[str, ReferenceRow]:
    rows = [
        ReferenceRow(
            ref_id="HMR-2026",
            name="2026 Hathaway Mill redevelopment",
            kind="PROJECT",
            detail="Partial demolition and renovation of the vacant mill at 14 Hathaway Street, Fall River.",
        ),
        ReferenceRow(
            ref_id="SITE-HMR-14",
            name="14 Hathaway Street, Fall River, Massachusetts",
            kind="SITE",
            detail="Bristol County, Massachusetts; all calendar dates evaluated in America/New_York.",
        ),
        ReferenceRow(
            ref_id="OWN-0014",
            name="Hathaway Mills LLC",
            kind="PARTY",
            detail="Owner/operator of project HMR-2026.",
        ),
        ReferenceRow(
            ref_id="ABT-0007",
            name="Bayside Abatement Inc.",
            kind="PARTY",
            detail="Licensed asbestos abatement contractor filing ANF-001 notifications.",
        ),
        ReferenceRow(
            ref_id="LAB-0142",
            name="Harbor Analytical Laboratories",
            kind="LABORATORY",
            detail="Bulk and clearance air sample laboratory.",
        ),
        ReferenceRow(
            ref_id="AHJ-FRB",
            name="City of Fall River Building Department",
            kind="AUTHORITY",
            detail="Local building permit authority; issues demolition permits and final inspections.",
        ),
        ReferenceRow(
            ref_id="MADEP-ASB",
            name="Massachusetts Department of Environmental Protection Asbestos Program",
            kind="AUTHORITY",
            detail="State asbestos program (310 CMR 7.15); Southeast Regional Office, 20 Riverside Drive, Lakeville, MA.",
        ),
    ]
    return {row.ref_id: row for row in rows}


class MainModel(BaseModel):
    """Complete console state: shared references, received notifications, reviews and acknowledgements."""

    current_time: str = Field(
        default="2026-04-06T13:00:00+00:00", description="Console clock as a timezone-aware ISO-8601 instant."
    )
    references: Dict[str, ReferenceRow] = Field(
        default_factory=_default_references, description="Shared read-only reference rows, keyed by ref_id."
    )
    notification_versions: Dict[str, ReceivedAbatementNotification] = Field(
        default_factory=dict, description="Imported notification versions keyed by '<notification_id>#v<version>'."
    )
    reviews: Dict[str, NotificationReview] = Field(
        default_factory=dict, description="Recorded reviews keyed by '<notification_id>#v<version>'."
    )
    acknowledgements: Dict[str, NotificationAcknowledgement] = Field(
        default_factory=dict, description="Issued acknowledgements keyed by '<acknowledgement_id>#v<version>'."
    )


AUTHORING_POLICY = {
    "seed": ["/references", "/notification_versions", "/reviews", "/acknowledgements"],
    "advance": ["/notification_versions"],
    "protected": [
        "/notification_versions/*/notification_id",
        "/notification_versions/*/version",
        "/reviews/*/notification_id",
        "/acknowledgements/*/acknowledgement_id",
    ],
    "collections": {"/references": {"key": "ref_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check version chains, receipt copies and review/acknowledgement links for authored state."""
    notifications = after.get("notification_versions") or {}
    reviews = after.get("reviews") or {}
    acknowledgements = after.get("acknowledgements") or {}

    by_notification = {}
    for key, row in notifications.items():
        notification_id = row["notification_id"]
        expected_key = f"{notification_id}#v{row['version']}"
        if key != expected_key:
            raise ValueError(f"notification_versions[{key!r}]: row must be stored as {expected_key!r}")
        by_notification.setdefault(notification_id, []).append(row)

    for notification_id, rows in by_notification.items():
        rows.sort(key=lambda item: item["version"])
        for index, row in enumerate(rows):
            expected_version = index + 1
            if row["version"] != expected_version:
                raise ValueError(
                    f"notification_versions: notification {notification_id} versions must be consecutive from 1; "
                    f"found version {row['version']} where version {expected_version} is required"
                )
            expected_prior = None if expected_version == 1 else expected_version - 1
            if row["supersedes_version"] != expected_prior:
                raise ValueError(
                    f"notification_versions: notification {notification_id} version {row['version']} must set "
                    f"supersedes_version to {expected_prior}, got {row['supersedes_version']}"
                )
            if row["status"] == "WITHDRAWN" and expected_version != len(rows):
                raise ValueError(
                    f"notification_versions: notification {notification_id} version {row['version']} is WITHDRAWN, "
                    f"which is terminal; no later version may be received"
                )
        if rows[0]["status"] == "WITHDRAWN":
            raise ValueError(
                f"notification_versions: notification {notification_id} version 1 cannot be WITHDRAWN; accept SUBMITTED"
            )

    for key, review in reviews.items():
        notification_id = review["notification_id"]
        expected_key = f"{notification_id}#v{review['notification_version']}"
        if key != expected_key:
            raise ValueError(f"reviews[{key!r}]: row must be stored as {expected_key!r}")
        note = notifications.get(expected_key)
        if note is None:
            raise ValueError(
                f"reviews[{key!r}]: notification {notification_id} version {review['notification_version']} is not "
                f"imported; import the peer record before recording a review"
            )
        receipt = _ny_day(note["submitted_at"], "submitted_at")
        if review["receipt_date"] != receipt.isoformat():
            raise ValueError(
                f"reviews[{key!r}].receipt_date: must equal the America/New_York date of submitted_at "
                f"({receipt.isoformat()}), got {review['receipt_date']}"
            )
        if review["deficiency_deadline"] != (receipt + timedelta(days=10)).isoformat():
            raise ValueError(
                f"reviews[{key!r}].deficiency_deadline: must be receipt_date plus ten calendar days "
                f"({(receipt + timedelta(days=10)).isoformat()}), got {review['deficiency_deadline']}"
            )
        recomputed = _count_working_days(receipt, date.fromisoformat(note["work_start_date"]))
        if review["advance_period_working_days"] != recomputed:
            raise ValueError(
                f"reviews[{key!r}].advance_period_working_days: must be {recomputed} working days between "
                f"{receipt.isoformat()} and {note['work_start_date']}, got {review['advance_period_working_days']}"
            )
        if (review["determination"] == "CONDITIONAL") != bool(review["conditions"]):
            raise ValueError(
                f"reviews[{key!r}].conditions: must be non-empty exactly when determination is CONDITIONAL"
            )
        if review["determination"] in ("CONDITIONAL", "REJECTED") and not review["reasons"]:
            raise ValueError(f"reviews[{key!r}].reasons: {review['determination']} requires non-empty reasons")

    by_acknowledgement = {}
    for key, ack in acknowledgements.items():
        acknowledgement_id = ack["acknowledgement_id"]
        expected_key = f"{acknowledgement_id}#v{ack['version']}"
        if key != expected_key:
            raise ValueError(f"acknowledgements[{key!r}]: row must be stored as {expected_key!r}")
        by_acknowledgement.setdefault(acknowledgement_id, []).append(ack)
        notification_id = ack["notification_id"]
        note = notifications.get(f"{notification_id}#v{ack['notification_version']}")
        if note is None:
            raise ValueError(
                f"acknowledgements[{key!r}]: cited notification {notification_id} version "
                f"{ack['notification_version']} is not imported"
            )
        if reviews.get(f"{notification_id}#v{ack['notification_version']}") is None:
            raise ValueError(
                f"acknowledgements[{key!r}]: no review is recorded for notification {notification_id} version "
                f"{ack['notification_version']}; record a review before issuing an acknowledgement"
            )
        receipt = _ny_day(note["submitted_at"], "submitted_at")
        if ack["received_date"] != receipt.isoformat():
            raise ValueError(
                f"acknowledgements[{key!r}].received_date: must echo the reviewed notification's America/New_York "
                f"receipt date {receipt.isoformat()}, got {ack['received_date']}"
            )
        if ack["agency_id"] != "MADEP-ASB":
            raise ValueError(f"acknowledgements[{key!r}].agency_id: must be MADEP-ASB")
        if (ack["status"] == "CONDITIONAL") != bool(ack["conditions"]):
            raise ValueError(
                f"acknowledgements[{key!r}].conditions: must be non-empty exactly when status is CONDITIONAL"
            )

    for acknowledgement_id, rows in by_acknowledgement.items():
        rows.sort(key=lambda item: item["version"])
        for index, ack in enumerate(rows):
            expected_version = index + 1
            if ack["version"] != expected_version:
                raise ValueError(
                    f"acknowledgements: acknowledgement {acknowledgement_id} versions must be consecutive from 1; "
                    f"found version {ack['version']} where version {expected_version} is required"
                )
            expected_prior = None if expected_version == 1 else expected_version - 1
            if ack["supersedes_version"] != expected_prior:
                raise ValueError(
                    f"acknowledgements: acknowledgement {acknowledgement_id} version {ack['version']} must set "
                    f"supersedes_version to {expected_prior}, got {ack['supersedes_version']}"
                )

    if mode == "advance":
        for key, row in (before.get("notification_versions") or {}).items():
            if notifications.get(key) != row:
                raise ValueError(
                    f"notification_versions[{key!r}]: received peer records are immutable; replace a filing with a "
                    f"new version under the same notification_id instead of editing the imported row"
                )
        for key, row in (before.get("acknowledgements") or {}).items():
            if acknowledgements.get(key) != row:
                raise ValueError(
                    f"acknowledgements[{key!r}]: issued acknowledgement versions are immutable; issue a new "
                    f"superseding version instead"
                )


# ------------------------------------------------------------------ wire serializers


def _notification_wire(note: ReceivedAbatementNotification) -> dict:
    return {
        "notification_id": note.notification_id,
        "version": note.version,
        "supersedes_version": note.supersedes_version,
        "status": note.status,
        "work_order_id": note.work_order_id,
        "work_order_version": note.work_order_version,
        "contractor_party_id": note.contractor_party_id,
        "site_id": note.site_id,
        "project_id": note.project_id,
        "notification_date": note.notification_date,
        "work_start_date": note.work_start_date,
        "work_end_date": note.work_end_date,
        "abatement_method": note.abatement_method,
        "submitted_at": note.submitted_at,
    }


def _review_wire(review: NotificationReview) -> dict:
    return {
        "notification_id": review.notification_id,
        "notification_version": review.notification_version,
        "reviewed_at": review.reviewed_at,
        "receipt_date": review.receipt_date,
        "advance_period_working_days": review.advance_period_working_days,
        "advance_period_met": review.advance_period_met,
        "deficiency_deadline": review.deficiency_deadline,
        "window_valid": review.window_valid,
        "completeness_valid": review.completeness_valid,
        "completeness_findings": list(review.completeness_findings),
        "revision_valid": review.revision_valid,
        "revision_findings": list(review.revision_findings),
        "determination": review.determination,
        "conditions": list(review.conditions),
        "reasons": list(review.reasons),
    }


def _acknowledgement_wire(ack: NotificationAcknowledgement) -> dict:
    return {
        "acknowledgement_id": ack.acknowledgement_id,
        "version": ack.version,
        "supersedes_version": ack.supersedes_version,
        "status": ack.status,
        "notification_id": ack.notification_id,
        "notification_version": ack.notification_version,
        "received_date": ack.received_date,
        "conditions": list(ack.conditions),
        "agency_id": ack.agency_id,
        "issued_at": ack.issued_at,
    }


# ------------------------------------------------------------------------- environment


class BayStateEnvironmental:
    """MassDEP asbestos-program reviewer console for the 2026 Hathaway Mill redevelopment."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- internals

    def _commit(self, **updates) -> None:
        raw = self.config.model_dump()
        raw.update(updates)
        try:
            candidate = MainModel(**raw)
        except ValidationError as exc:
            message = exc.errors()[0]["msg"] if exc.errors() else str(exc)
            raise RefusalError("state_validation_error", f"The resulting console state would be invalid: {message}", "state") from None
        self.config = candidate

    def _highest_notification_version(self, notification_id: str) -> Optional[int]:
        versions = [
            note.version
            for note in self.config.notification_versions.values()
            if note.notification_id == notification_id
        ]
        return max(versions) if versions else None

    def _require_notification(
        self, notification_id: str, version: Optional[int], field: str
    ) -> ReceivedAbatementNotification:
        _string_argument(notification_id, "notification_id")
        if version is None:
            highest = self._highest_notification_version(notification_id)
            if highest is None:
                raise RefusalError(
                    "notification_not_found",
                    f"No notification version is imported under notification_id {notification_id}",
                    "notification_id",
                )
            version = highest
        else:
            _int_argument(version, field, 1)
        note = self.config.notification_versions.get(_notification_key(notification_id, version))
        if note is None:
            raise RefusalError(
                "notification_not_found",
                f"Notification {notification_id} version {version} is not imported",
                field,
            )
        return note

    def _revision_result(self, note: ReceivedAbatementNotification, advance_met: bool) -> dict:
        if note.version == 1 or note.supersedes_version is None:
            return {"valid": True, "findings": []}
        predecessor = self.config.notification_versions.get(
            _notification_key(note.notification_id, note.supersedes_version)
        )
        if predecessor is None:
            return {
                "valid": False,
                "findings": [
                    f"Superseded notification version {note.supersedes_version} of {note.notification_id} is not "
                    f"available for the 310 CMR 7.15(6)(g) window comparison."
                ],
            }
        receipt = _ny_day(note.submitted_at, "submitted_at")
        start = date.fromisoformat(note.work_start_date)
        end = date.fromisoformat(note.work_end_date)
        prior_start = date.fromisoformat(predecessor.work_start_date)
        prior_end = date.fromisoformat(predecessor.work_end_date)
        findings: List[str] = []
        if start != prior_start and (not advance_met or not receipt < prior_start):
            findings.append(
                f"Start date changed to {note.work_start_date}: a revised start date requires receipt at least ten "
                f"working days before the new start date and before the original start date "
                f"{predecessor.work_start_date}; this version was received {receipt.isoformat()}."
            )
        if end < prior_end and not receipt < end:
            findings.append(
                f"End date shortened to {note.work_end_date}: the revised notification must be received before the "
                f"revised end date; this version was received {receipt.isoformat()}."
            )
        if end > prior_end and not receipt <= prior_end:
            findings.append(
                f"End date extended to {note.work_end_date}: an extension is allowed only while the original end date "
                f"{predecessor.work_end_date} has not passed; this version was received {receipt.isoformat()}."
            )
        return {"valid": not findings, "findings": findings}

    def _evaluate(self, note: ReceivedAbatementNotification) -> dict:
        receipt = _ny_day(note.submitted_at, "submitted_at")
        start = date.fromisoformat(note.work_start_date)
        end = date.fromisoformat(note.work_end_date)
        advance = _count_working_days(receipt, start)
        advance_met = advance >= 10
        deadline = receipt + timedelta(days=10)
        today = _ny_day(self.config.current_time, "current_time")
        window_open = today <= deadline
        findings: List[str] = []
        for ref_id, kind, label in (
            (note.project_id, "PROJECT", "project"),
            (note.site_id, "SITE", "site"),
            (note.contractor_party_id, "PARTY", "contractor"),
        ):
            row = self.config.references.get(ref_id)
            if row is None or row.kind != kind:
                findings.append(f"Unknown {label} reference: {ref_id}")
        window_valid = end >= start
        withdrawn = note.status == "WITHDRAWN"
        completeness_valid = not findings
        if withdrawn:
            revision_valid = True
            revision_findings: List[str] = []
        else:
            revision = self._revision_result(note, advance_met)
            revision_valid = revision["valid"]
            revision_findings = revision["findings"]
        if withdrawn:
            issuable: List[str] = []
        elif window_open:
            if advance_met and window_valid and completeness_valid and revision_valid:
                issuable = ["ACCEPTED", "CONDITIONAL"]
            else:
                issuable = ["CONDITIONAL", "REJECTED"]
        else:
            issuable = ["ACCEPTED"]
        return {
            "receipt_date": receipt.isoformat(),
            "advance_period_working_days": advance,
            "advance_period_met": advance_met,
            "deficiency_deadline": deadline.isoformat(),
            "deficiency_window_open": window_open,
            "window_valid": window_valid,
            "completeness_valid": completeness_valid,
            "completeness_findings": findings,
            "revision_valid": revision_valid,
            "revision_findings": revision_findings,
            "issuable_statuses": issuable,
            "withdrawn": withdrawn,
        }

    def _issuability_refusal(
        self,
        determination: str,
        conditions: List[str],
        reasons: List[str],
        advance_met: bool,
        window_valid: bool,
        completeness_valid: bool,
        revision_valid: bool,
        deadline: str,
    ) -> Optional[RefusalError]:
        today = _ny_day(self.config.current_time, "current_time")
        deadline_day = date.fromisoformat(deadline)
        all_checks_pass = advance_met and window_valid and completeness_valid and revision_valid
        if today > deadline_day:
            if determination != "ACCEPTED" or conditions:
                return RefusalError(
                    "determination_not_issuable",
                    f"The ten-calendar-day deficiency window closed on {deadline}; only ACCEPTED with empty "
                    f"conditions is issuable as the deemed-acceptance outcome",
                    "determination",
                )
            return None
        if determination == "ACCEPTED":
            if not all_checks_pass:
                return RefusalError(
                    "determination_not_issuable",
                    "ACCEPTED requires the advance-period, work-window, completeness and revision checks to all pass",
                    "determination",
                )
            if conditions:
                return RefusalError(
                    "determination_not_issuable",
                    "ACCEPTED must carry no conditions; record CONDITIONAL when conditions are required",
                    "conditions",
                )
            return None
        if determination == "CONDITIONAL":
            if not conditions:
                return RefusalError(
                    "determination_not_issuable", "CONDITIONAL requires non-empty conditions", "conditions"
                )
            if not reasons:
                return RefusalError(
                    "determination_not_issuable", "CONDITIONAL requires non-empty reasons", "reasons"
                )
            return None
        if all_checks_pass:
            return RefusalError(
                "determination_not_issuable",
                "REJECTED requires at least one failed check; the advance-period, work-window, completeness and "
                "revision checks all pass for this version",
                "determination",
            )
        if conditions:
            return RefusalError("determination_not_issuable", "REJECTED must carry no conditions", "conditions")
        if not reasons:
            return RefusalError("determination_not_issuable", "REJECTED requires non-empty reasons", "reasons")
        return None

    # ------------------------------------------------------------------- tools

    @tool
    def import_abatement_notification(
        self,
        notification_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        work_order_id: str,
        work_order_version: int,
        contractor_party_id: str,
        site_id: str,
        project_id: str,
        notification_date: str,
        work_start_date: str,
        work_end_date: str,
        abatement_method: str,
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive one versioned ANF-001 abatement notification from Bayside Abatement.

        The producer wire is stored verbatim after identity, type and timing checks: the first
        version of a filing must be version 1 with a null supersedes_version, each later version
        must be the next consecutive version naming the previous one, and a WITHDRAWN version is
        terminal. An exact duplicate re-import is refused with no write. Unknown project, site or
        contractor references are stored and later reported as completeness findings.

        Args:
            notification_id: Bayside's filing business identifier, preserved verbatim.
            version: Notification version, integer >= 1; a correction increments by one.
            supersedes_version: Prior notification version superseded; null on version 1, otherwise
                the highest received version. Send JSON null for version 1.
            status: SUBMITTED or WITHDRAWN; WITHDRAWN is only valid on a version after the first.
            work_order_id: Bayside work order business ID cited by the filing.
            work_order_version: Version of the cited work order, integer >= 1.
            contractor_party_id: Abatement contractor party ID; shared reference ABT-0007.
            site_id: Site ID; shared reference SITE-HMR-14.
            project_id: Project ID; shared reference HMR-2026.
            notification_date: Calendar date declared on the filing, YYYY-MM-DD, America/New_York.
            work_start_date: Filed work-window start date, YYYY-MM-DD; includes set-up and pre-cleaning.
            work_end_date: Filed work-window end date, YYYY-MM-DD.
            abatement_method: Work-practice method string, e.g. WET_REMOVAL.
            submitted_at: Timezone-aware instant Bayside submitted this version; its America/New_York
                date is the governing receipt date.

        Returns:
            The stored notification version with imported_at, is_current true and review null; pass
            notification_id and version to preview_notification_review or record_notification_review next.
        """
        try:
            for name, value in (
                ("notification_id", notification_id),
                ("work_order_id", work_order_id),
                ("contractor_party_id", contractor_party_id),
                ("site_id", site_id),
                ("project_id", project_id),
                ("abatement_method", abatement_method),
            ):
                _string_argument(value, name)
            if status not in ("SUBMITTED", "WITHDRAWN"):
                raise RefusalError("invalid_status", "status must be SUBMITTED or WITHDRAWN", "status")
            _int_argument(version, "version", 1)
            _int_argument(work_order_version, "work_order_version", 1)
            if supersedes_version is not None:
                _int_argument(supersedes_version, "supersedes_version", 1)
            notification_day = _calendar_date(notification_date, "notification_date")
            _calendar_date(work_start_date, "work_start_date")
            _calendar_date(work_end_date, "work_end_date")
            submitted = _instant(submitted_at, "submitted_at")
            now = _instant(self.config.current_time, "current_time")
            if submitted > now:
                raise RefusalError(
                    "submitted_at_in_future",
                    f"submitted_at cannot be after the console's current_time {self.config.current_time}",
                    "submitted_at",
                )
            receipt = submitted.astimezone(NY_ZONE).date()
            if notification_day > receipt:
                raise RefusalError(
                    "invalid_notification_date",
                    f"notification_date cannot be after the America/New_York receipt date {receipt.isoformat()}",
                    "notification_date",
                )
            key = _notification_key(notification_id, version)
            stored = self.config.notification_versions
            if key in stored:
                prior = stored[key]
                identical = (
                    prior.supersedes_version == supersedes_version
                    and prior.status == status
                    and prior.work_order_id == work_order_id
                    and prior.work_order_version == work_order_version
                    and prior.contractor_party_id == contractor_party_id
                    and prior.site_id == site_id
                    and prior.project_id == project_id
                    and prior.notification_date == notification_date
                    and prior.work_start_date == work_start_date
                    and prior.work_end_date == work_end_date
                    and prior.abatement_method == abatement_method
                    and prior.submitted_at == submitted_at
                )
                if identical:
                    raise RefusalError(
                        "duplicate_import",
                        f"Notification {notification_id} version {version} is already imported with identical values",
                        "version",
                    )
                raise RefusalError(
                    "version_conflict",
                    f"Notification {notification_id} version {version} is already imported with different values; "
                    f"a correction must be imported as a new version",
                    "version",
                )
            highest = self._highest_notification_version(notification_id)
            if highest is None:
                if version != 1:
                    raise RefusalError(
                        "invalid_version",
                        f"The first version received for notification {notification_id} must be version 1, got {version}",
                        "version",
                    )
                if supersedes_version is not None:
                    raise RefusalError(
                        "invalid_supersedes_version", "supersedes_version must be null on version 1", "supersedes_version"
                    )
                if status == "WITHDRAWN":
                    raise RefusalError(
                        "invalid_status",
                        f"Notification {notification_id} version 1 cannot be WITHDRAWN; a withdrawal requires a "
                        f"prior SUBMITTED version",
                        "status",
                    )
            else:
                highest_row = stored[_notification_key(notification_id, highest)]
                if highest_row.status == "WITHDRAWN":
                    raise RefusalError(
                        "notification_withdrawn",
                        f"Notification {notification_id} version {highest} is WITHDRAWN, which is terminal for this "
                        f"notification_id; a new filing requires a new notification_id",
                        "notification_id",
                    )
                if version != highest + 1:
                    raise RefusalError(
                        "invalid_version",
                        f"Notification {notification_id} already has version {highest}; the next version must be "
                        f"{highest + 1}, got {version}",
                        "version",
                    )
                if supersedes_version != highest:
                    raise RefusalError(
                        "invalid_supersedes_version",
                        f"A revision of notification {notification_id} must set supersedes_version to {highest}, "
                        f"got {supersedes_version}",
                        "supersedes_version",
                    )
            record = ReceivedAbatementNotification(
                notification_id=notification_id,
                version=version,
                supersedes_version=supersedes_version,
                status=status,
                work_order_id=work_order_id,
                work_order_version=work_order_version,
                contractor_party_id=contractor_party_id,
                site_id=site_id,
                project_id=project_id,
                notification_date=notification_date,
                work_start_date=work_start_date,
                work_end_date=work_end_date,
                abatement_method=abatement_method,
                submitted_at=submitted_at,
                imported_at=self.config.current_time,
            )
            updated = dict(stored)
            updated[key] = record
            self._commit(notification_versions=updated)
        except RefusalError as exc:
            return exc.envelope()
        payload = _notification_wire(record)
        payload["imported_at"] = record.imported_at
        payload["is_current"] = True
        payload["review"] = None
        return payload

    @tool
    def get_abatement_notification(self, notification_id: str, version: Optional[int] = None) -> dict:
        """Read one imported notification version, defaulting to the current highest version.

        Args:
            notification_id: Business identifier of the notification to read.
            version: Exact notification version to read; omit or send null for the highest
                received version for that notification_id.

        Returns:
            Every preserved producer wire value plus imported_at, is_current and the recorded
            review object for that exact version (null when the version has not been reviewed).
        """
        try:
            note = self._require_notification(notification_id, version, "version")
        except RefusalError as exc:
            return exc.envelope()
        review = self.config.reviews.get(_review_key(note.notification_id, note.version))
        payload = _notification_wire(note)
        payload["imported_at"] = note.imported_at
        payload["is_current"] = self._highest_notification_version(note.notification_id) == note.version
        payload["review"] = None if review is None else _review_wire(review)
        return payload

    @tool
    def list_abatement_notifications(
        self,
        notification_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported notification versions with currentness and pagination.

        Args:
            notification_id: Optional business identifier filter; omit or send null for all.
            status: Optional status filter, SUBMITTED or WITHDRAWN.
            current_only: When true, keep only the highest version of each notification_id.
            limit: Maximum items to return, 1-200; defaults to 50.
            offset: Number of matches to skip, >= 0; defaults to 0.

        Returns:
            Page object with items (every wire field plus imported_at and is_current), the total
            match count before pagination, and the applied limit and offset.
        """
        try:
            if notification_id is not None:
                _string_argument(notification_id, "notification_id")
            if status is not None and status not in ("SUBMITTED", "WITHDRAWN"):
                raise RefusalError("invalid_status", "status must be SUBMITTED or WITHDRAWN", "status")
            if not isinstance(current_only, bool):
                raise RefusalError("invalid_argument", "current_only must be a boolean", "current_only")
            if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
                raise RefusalError(
                    "invalid_pagination", "limit must be between 1 and 200 and offset must be non-negative", "limit"
                )
            if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
                raise RefusalError(
                    "invalid_pagination", "limit must be between 1 and 200 and offset must be non-negative", "offset"
                )
        except RefusalError as exc:
            return exc.envelope()
        rows = list(self.config.notification_versions.values())
        if notification_id is not None:
            rows = [note for note in rows if note.notification_id == notification_id]
        if status is not None:
            rows = [note for note in rows if note.status == status]
        if current_only:
            rows = [note for note in rows if self._highest_notification_version(note.notification_id) == note.version]
        rows.sort(key=lambda note: (_sort_instant(note.imported_at), note.notification_id, note.version))
        total = len(rows)
        page = rows[offset: offset + limit]
        items = []
        for note in page:
            item = _notification_wire(note)
            item["imported_at"] = note.imported_at
            item["is_current"] = self._highest_notification_version(note.notification_id) == note.version
            items.append(item)
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    @tool
    def preview_notification_review(self, notification_id: str, version: int) -> dict:
        """Compute the 310 CMR 7.15 review for one notification version without writing state.

        Shows the governing receipt date (the America/New_York date of submitted_at), the advance
        period in working days counted strictly after receipt and strictly before work_start_date,
        the ten-calendar-day deficiency deadline, work-window validity, reference completeness,
        revision findings against the superseded version, and the acknowledgement statuses that
        remain issuable at current_time. WITHDRAWN versions list no issuable status.

        Args:
            notification_id: Business identifier of the notification to preview.
            version: Exact notification version to preview, integer >= 1.

        Returns:
            The computed checks plus issuable_statuses, withdrawn and evaluated_at; no state is
            written and nothing may be exported until record_notification_review is called.
        """
        try:
            note = self._require_notification(notification_id, version, "version")
        except RefusalError as exc:
            return exc.envelope()
        evaluation = self._evaluate(note)
        return {
            "notification_id": note.notification_id,
            "version": note.version,
            "receipt_date": evaluation["receipt_date"],
            "advance_period_working_days": evaluation["advance_period_working_days"],
            "advance_period_met": evaluation["advance_period_met"],
            "deficiency_deadline": evaluation["deficiency_deadline"],
            "deficiency_window_open": evaluation["deficiency_window_open"],
            "window_valid": evaluation["window_valid"],
            "completeness_valid": evaluation["completeness_valid"],
            "completeness_findings": evaluation["completeness_findings"],
            "revision_valid": evaluation["revision_valid"],
            "revision_findings": evaluation["revision_findings"],
            "issuable_statuses": evaluation["issuable_statuses"],
            "withdrawn": evaluation["withdrawn"],
            "evaluated_at": self.config.current_time,
        }

    @tool
    def record_notification_review(
        self,
        notification_id: str,
        notification_version: int,
        determination: Literal["ACCEPTED", "CONDITIONAL", "REJECTED"],
        conditions: List[str],
        reasons: List[str],
    ) -> dict:
        """Persist the reviewer's findings and determination for the current notification version.

        The findings are computed at current_time exactly as in preview_notification_review and
        replace any earlier review for that same notification version. A determination that the
        deficiency clock forbids is refused: ACCEPTED needs all four checks to pass and empty
        conditions; CONDITIONAL needs non-empty conditions and reasons; REJECTED needs at least one
        failed check, empty conditions and non-empty reasons; after the deadline only ACCEPTED with
        empty conditions remains issuable as the deemed-acceptance outcome.

        Args:
            notification_id: Business identifier of the notification being reviewed.
            notification_version: Exact current notification version being reviewed, integer >= 1.
            determination: ACCEPTED, CONDITIONAL or REJECTED.
            conditions: Condition strings carried into the acknowledgement; empty for ACCEPTED and
                REJECTED, non-empty for CONDITIONAL.
            reasons: Reviewer reasons; non-empty for CONDITIONAL and REJECTED, optional for ACCEPTED.

        Returns:
            The stored review with the computed checks, determination, conditions and reasons; pass
            notification_id and notification_version to export_notification_acknowledgement next.
        """
        try:
            _string_argument(notification_id, "notification_id")
            _int_argument(notification_version, "notification_version", 1)
            if determination not in ("ACCEPTED", "CONDITIONAL", "REJECTED"):
                raise RefusalError(
                    "invalid_determination", "determination must be ACCEPTED, CONDITIONAL or REJECTED", "determination"
                )
            clean_conditions = _string_list(conditions, "conditions")
            clean_reasons = _string_list(reasons, "reasons")
            note = self._require_notification(notification_id, notification_version, "notification_version")
            highest = self._highest_notification_version(notification_id)
            if highest != notification_version:
                raise RefusalError(
                    "notification_not_current",
                    f"Notification {notification_id} version {notification_version} is not current; version "
                    f"{highest} is current, so review that version instead",
                    "notification_version",
                )
            if note.status == "WITHDRAWN":
                raise RefusalError(
                    "notification_withdrawn",
                    f"Notification {notification_id} version {notification_version} is WITHDRAWN; no review or "
                    f"acknowledgement can be recorded for a withdrawn version",
                    "notification_version",
                )
            evaluation = self._evaluate(note)
            review = NotificationReview(
                notification_id=note.notification_id,
                notification_version=note.version,
                reviewed_at=self.config.current_time,
                receipt_date=evaluation["receipt_date"],
                advance_period_working_days=evaluation["advance_period_working_days"],
                advance_period_met=evaluation["advance_period_met"],
                deficiency_deadline=evaluation["deficiency_deadline"],
                window_valid=evaluation["window_valid"],
                completeness_valid=evaluation["completeness_valid"],
                completeness_findings=evaluation["completeness_findings"],
                revision_valid=evaluation["revision_valid"],
                revision_findings=evaluation["revision_findings"],
                determination=determination,
                conditions=clean_conditions,
                reasons=clean_reasons,
            )
            problem = self._issuability_refusal(
                determination=review.determination,
                conditions=review.conditions,
                reasons=review.reasons,
                advance_met=review.advance_period_met,
                window_valid=review.window_valid,
                completeness_valid=review.completeness_valid,
                revision_valid=review.revision_valid,
                deadline=review.deficiency_deadline,
            )
            if problem is not None:
                raise problem
            updated = dict(self.config.reviews)
            updated[_review_key(note.notification_id, note.version)] = review
            self._commit(reviews=updated)
        except RefusalError as exc:
            return exc.envelope()
        return _review_wire(review)

    @tool
    def export_notification_acknowledgement(self, notification_id: str, notification_version: int) -> dict:
        """Issue the Department's versioned acknowledgement wire to Bayside Abatement.

        The notification version must be the current SUBMITTED version and must have a recorded
        review; issuability is re-checked at current_time before anything is written. Each
        acknowledgement for the same notification supersedes the previous version, while earlier
        versions stay readable, and re-issuing the same status and conditions for the same
        notification version is refused as a duplicate.

        Args:
            notification_id: Business identifier of the current reviewed notification.
            notification_version: Exact current notification version being acknowledged, integer >= 1.

        Returns:
            The acknowledgement wire: acknowledgement_id, version, supersedes_version, status,
            notification_id, notification_version, received_date, conditions, agency_id, issued_at.
        """
        try:
            _string_argument(notification_id, "notification_id")
            _int_argument(notification_version, "notification_version", 1)
            note = self._require_notification(notification_id, notification_version, "notification_version")
            highest = self._highest_notification_version(notification_id)
            if highest != notification_version:
                raise RefusalError(
                    "notification_not_current",
                    f"Notification {notification_id} version {notification_version} is not current; version "
                    f"{highest} is current, so acknowledge that version instead",
                    "notification_version",
                )
            if note.status == "WITHDRAWN":
                raise RefusalError(
                    "notification_withdrawn",
                    f"Notification {notification_id} version {notification_version} is WITHDRAWN; no "
                    f"acknowledgement can be issued for a withdrawn version",
                    "notification_version",
                )
            review = self.config.reviews.get(_review_key(notification_id, notification_version))
            if review is None:
                raise RefusalError(
                    "review_required",
                    f"No review is recorded for notification {notification_id} version {notification_version}; "
                    f"call record_notification_review before exporting an acknowledgement",
                    "notification_version",
                )
            problem = self._issuability_refusal(
                determination=review.determination,
                conditions=list(review.conditions),
                reasons=list(review.reasons),
                advance_met=review.advance_period_met,
                window_valid=review.window_valid,
                completeness_valid=review.completeness_valid,
                revision_valid=review.revision_valid,
                deadline=review.deficiency_deadline,
            )
            if problem is not None:
                raise problem
            acknowledgement_id = _acknowledgement_id_for(notification_id)
            existing = self.config.acknowledgements
            prior_versions = [
                ack.version for ack in existing.values() if ack.acknowledgement_id == acknowledgement_id
            ]
            highest_ack = max(prior_versions) if prior_versions else None
            if highest_ack is not None:
                current_ack = existing[_acknowledgement_key(acknowledgement_id, highest_ack)]
                if (
                    current_ack.notification_version == review.notification_version
                    and current_ack.status == review.determination
                    and list(current_ack.conditions) == list(review.conditions)
                ):
                    raise RefusalError(
                        "duplicate_acknowledgement",
                        f"Acknowledgement {acknowledgement_id} version {highest_ack} already records "
                        f"{current_ack.status} for notification version {review.notification_version} with the same "
                        f"conditions; change the review to issue a correction",
                        "notification_version",
                    )
            version = 1 if highest_ack is None else highest_ack + 1
            record = NotificationAcknowledgement(
                acknowledgement_id=acknowledgement_id,
                version=version,
                supersedes_version=None if highest_ack is None else highest_ack,
                status=review.determination,
                notification_id=review.notification_id,
                notification_version=review.notification_version,
                received_date=review.receipt_date,
                conditions=list(review.conditions),
                agency_id="MADEP-ASB",
                issued_at=self.config.current_time,
            )
            updated = dict(existing)
            updated[_acknowledgement_key(acknowledgement_id, version)] = record
            self._commit(acknowledgements=updated)
        except RefusalError as exc:
            return exc.envelope()
        return _acknowledgement_wire(record)

    @tool
    def get_notification_acknowledgement(self, acknowledgement_id: str, version: Optional[int] = None) -> dict:
        """Read one acknowledgement version, defaulting to the current highest version.

        Args:
            acknowledgement_id: Department acknowledgement business identifier, e.g. ACK-2026-0042.
            version: Exact acknowledgement version to read; omit or send null for the highest
                version of that acknowledgement_id.

        Returns:
            Every acknowledgement wire field plus is_current against the highest acknowledgement
            version and is_stale, true when a later notification version has since been received.
        """
        try:
            _string_argument(acknowledgement_id, "acknowledgement_id")
            versions = [
                ack.version
                for ack in self.config.acknowledgements.values()
                if ack.acknowledgement_id == acknowledgement_id
            ]
            if not versions:
                raise RefusalError(
                    "acknowledgement_not_found",
                    f"No acknowledgement is issued under acknowledgement_id {acknowledgement_id}",
                    "acknowledgement_id",
                )
            highest = max(versions)
            if version is None:
                version = highest
            else:
                _int_argument(version, "version", 1)
            ack = self.config.acknowledgements.get(_acknowledgement_key(acknowledgement_id, version))
            if ack is None:
                raise RefusalError(
                    "acknowledgement_not_found",
                    f"Acknowledgement {acknowledgement_id} version {version} is not issued",
                    "version",
                )
        except RefusalError as exc:
            return exc.envelope()
        payload = _acknowledgement_wire(ack)
        payload["is_current"] = highest == ack.version
        latest_notification = self._highest_notification_version(ack.notification_id)
        payload["is_stale"] = latest_notification is not None and latest_notification > ack.notification_version
        return payload

    @tool
    def list_notification_acknowledgements(
        self,
        notification_id: Optional[str] = None,
        acknowledgement_id: Optional[str] = None,
        status: Optional[Literal["ACCEPTED", "CONDITIONAL", "REJECTED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List acknowledgement versions with currentness, staleness and pagination.

        Args:
            notification_id: Optional notification business identifier filter; omit or send null for all.
            acknowledgement_id: Optional acknowledgement business identifier filter.
            status: Optional status filter, ACCEPTED, CONDITIONAL or REJECTED.
            current_only: When true, keep only the highest version of each acknowledgement_id.
            limit: Maximum items to return, 1-200; defaults to 50.
            offset: Number of matches to skip, >= 0; defaults to 0.

        Returns:
            Page object with items (every acknowledgement wire field plus is_current and is_stale),
            the total match count before pagination, and the applied limit and offset.
        """
        try:
            if notification_id is not None:
                _string_argument(notification_id, "notification_id")
            if acknowledgement_id is not None:
                _string_argument(acknowledgement_id, "acknowledgement_id")
            if status is not None and status not in ("ACCEPTED", "CONDITIONAL", "REJECTED"):
                raise RefusalError(
                    "invalid_status", "status must be ACCEPTED, CONDITIONAL or REJECTED", "status"
                )
            if not isinstance(current_only, bool):
                raise RefusalError("invalid_argument", "current_only must be a boolean", "current_only")
            if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
                raise RefusalError(
                    "invalid_pagination", "limit must be between 1 and 200 and offset must be non-negative", "limit"
                )
            if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
                raise RefusalError(
                    "invalid_pagination", "limit must be between 1 and 200 and offset must be non-negative", "offset"
                )
        except RefusalError as exc:
            return exc.envelope()
        rows = list(self.config.acknowledgements.values())
        if notification_id is not None:
            rows = [ack for ack in rows if ack.notification_id == notification_id]
        if acknowledgement_id is not None:
            rows = [ack for ack in rows if ack.acknowledgement_id == acknowledgement_id]
        if status is not None:
            rows = [ack for ack in rows if ack.status == status]
        highest_per_ack: Dict[str, int] = {}
        for ack in self.config.acknowledgements.values():
            seen = highest_per_ack.get(ack.acknowledgement_id)
            if seen is None or ack.version > seen:
                highest_per_ack[ack.acknowledgement_id] = ack.version
        if current_only:
            rows = [ack for ack in rows if highest_per_ack.get(ack.acknowledgement_id) == ack.version]
        rows.sort(key=lambda ack: (_sort_instant(ack.issued_at), ack.acknowledgement_id, ack.version))
        total = len(rows)
        page = rows[offset: offset + limit]
        items = []
        for ack in page:
            item = _acknowledgement_wire(ack)
            item["is_current"] = highest_per_ack.get(ack.acknowledgement_id) == ack.version
            latest_notification = self._highest_notification_version(ack.notification_id)
            item["is_stale"] = latest_notification is not None and latest_notification > ack.notification_version
            items.append(item)
        return {"items": items, "total": total, "limit": limit, "offset": offset}


DATABASE_SCHEMA = [
    ReferenceRow,
    ReceivedAbatementNotification,
    NotificationReview,
    NotificationAcknowledgement,
    MainModel,
]

TOOL_CLASS = BayStateEnvironmental
