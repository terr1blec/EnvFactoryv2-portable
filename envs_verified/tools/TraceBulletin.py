"""TraceBulletin — recall-coordinator workspace for the BatchTraceLab cold-chain workspace.

Northfield Foods, Dock 4 cold warehouse, Eagan, Minnesota (America/Chicago, USD).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata may be absent in a bare interpreter
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

WORKSPACE_TIMEZONE = "America/Chicago"
_CDT_FALLBACK = timezone(timedelta(hours=-5))

Disposition = Literal["undetermined", "hold", "cleared", "recall-issued"]
CertificateStatus = Literal["preliminary", "final", "superseded"]
RevisionStatus = Literal["effective", "superseded", "withdrawn"]
TestResult = Literal["not_detected", "presumptive_positive", "confirmed_positive", "inconclusive"]
RoleCode = Literal[
    "plant_quality_manager",
    "after_hours_line",
    "regulatory_affairs",
    "corporate_recall_coordinator",
]
Channel = Literal["E-Mail", "Telephone", "Letter", "Fax", "Visit", "Other"]
ApprovalStatus = Literal["approved", "suspended", "withdrawn"]
RecallClass = Literal["Class I", "Class II", "Class III"]
ExclusionReason = Literal[
    "superseded_revision_before_delivery",
    "final_test_not_detected",
    "different_production_run",
    "unapproved_supplier_entity",
    "no_matching_receipt",
    "duplicate_reference",
]
RetirementReason = Literal[
    "wrong_lot_from_superseded_revision",
    "wrong_supplier_entity",
    "wrong_case_reference",
    "duplicate_notice",
    "final_result_contradicts_notice",
]

ROLE_CODES = (
    "plant_quality_manager",
    "after_hours_line",
    "regulatory_affairs",
    "corporate_recall_coordinator",
)
REQUIRED_ROLE_CODES = ("plant_quality_manager", "after_hours_line", "regulatory_affairs")
CHANNELS = ("E-Mail", "Telephone", "Letter", "Fax", "Visit", "Other")
APPROVAL_STATUSES = ("approved", "suspended", "withdrawn")
REVISION_STATUSES = ("effective", "superseded", "withdrawn")
CERTIFICATE_STATUSES = ("preliminary", "final", "superseded")
TEST_RESULTS = ("not_detected", "presumptive_positive", "confirmed_positive", "inconclusive")
DISPOSITIONS = ("undetermined", "hold", "cleared", "recall-issued")
EXCLUSION_REASONS = (
    "superseded_revision_before_delivery",
    "final_test_not_detected",
    "different_production_run",
    "unapproved_supplier_entity",
    "no_matching_receipt",
    "duplicate_reference",
)
RETIREMENT_REASONS = (
    "wrong_lot_from_superseded_revision",
    "wrong_supplier_entity",
    "wrong_case_reference",
    "duplicate_notice",
    "final_result_contradicts_notice",
)
RECALL_CLASSES = ("Class I", "Class II", "Class III")
EVIDENCE_KEYS = (
    "report_reference",
    "report_revision",
    "revision_status",
    "certificate_reference",
    "certificate_status",
    "test_result",
)
SUPPLIER_KEYS = (
    "supplier_key",
    "legal_entity_name",
    "facility_registration",
    "approval_status",
    "approval_effective_date",
    "recipients",
    "read_at",
)
FRESHNESS_WINDOW_MINUTES = 60

JsonValue = Union[str, int, float, bool, None]
NestedRecord = Dict[str, Union[JsonValue, List[str], List[Dict[str, JsonValue]]]]


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def _parse_instant(value: Optional[str]) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _local_date(instant: datetime) -> date:
    if ZoneInfo is not None:
        try:
            return instant.astimezone(ZoneInfo(WORKSPACE_TIMEZONE)).date()
        except Exception:  # pragma: no cover - missing tz database
            pass
    return (instant.astimezone(timezone.utc) + timedelta(hours=-5)).date()


def _blank(value: object) -> bool:
    return not isinstance(value, str) or not value.strip()


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _looks_like_lookup(value: str) -> bool:
    return any(marker in value for marker in ("*", "%", "?"))


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #


class DistributionEntry(BaseModel):
    consignee_name: str = Field(description="Consignee that received part of the scope lot.")
    cases: int = Field(ge=0, description="Cases delivered to this consignee.")


class NoticeScope(BaseModel):
    lot_code: str = Field(description="Single lot code covered by the notice.")
    product_description: str = Field(description="Product description for the scope lot.")
    production_date: str = Field(description="Production date, YYYY-MM-DD.")
    best_before: str = Field(description="Best-before date, YYYY-MM-DD.")
    report_reference: str = Field(description="Quality report the lot was resolved from.")
    report_revision_number: int = Field(ge=1, description="Report revision number used.")
    revision_status_at_use: RevisionStatus = Field(description="Revision status at use.")
    affected_cases: int = Field(gt=0, description="Cases in the affected scope.")
    unit: Literal["cases"] = Field(default="cases", description="Volume unit.")
    distribution: List[DistributionEntry] = Field(
        default_factory=list, description="Operator-recorded consignee allocations."
    )


class NoticeRecipient(BaseModel):
    role_code: RoleCode = Field(description="Recipient role code.")
    name: str = Field(description="Recipient name as published.")
    channel: Channel = Field(description="Notification channel.")
    contact: str = Field(description="Contact value for the channel.")
    dispatched_at: Optional[str] = Field(
        default=None, description="Instant this recipient was dispatched, null when not dispatched."
    )


class SupplierNoticeSnapshot(BaseModel):
    stage: Literal["draft", "issue"] = Field(description="Capture point of the snapshot.")
    supplier_key: str = Field(description="Opaque supplier key as read.")
    legal_entity_name: str = Field(description="Legal entity name as published.")
    facility_registration: str = Field(description="Facility registration / site code.")
    approval_status: ApprovalStatus = Field(description="Approval status as read.")
    approval_effective_date: str = Field(description="Approval effective date, YYYY-MM-DD.")
    recipients: List[NoticeRecipient] = Field(
        default_factory=list, description="Notice recipients as read."
    )
    read_at: str = Field(description="Instant the block was read from the supplier directory.")
    captured_at: str = Field(description="Instant the snapshot was stored in the bulletin.")


class CertificateCitation(BaseModel):
    certificate_reference: str = Field(description="Laboratory certificate reference.")
    lot_code: str = Field(description="Lot the certificate covers.")
    certificate_status: CertificateStatus = Field(description="Certificate status.")
    test_name: str = Field(description="Analyte or organism tested.")
    test_result: TestResult = Field(description="Result exactly as reported by the lab.")
    sample_date: str = Field(description="Sample date, YYYY-MM-DD.")
    lab_reference: str = Field(description="Laboratory accession reference.")
    supersedes_certificate_reference: Optional[str] = Field(
        default=None, description="Earlier same-lot certificate this one supersedes."
    )
    cited_at: str = Field(description="Instant the citation was recorded.")
    replaced_at: Optional[str] = Field(
        default=None, description="Instant a later citation replaced this one."
    )
    is_current: bool = Field(default=True, description="True for the governing citation.")


class ExclusionEvidence(BaseModel):
    report_reference: Optional[str] = None
    report_revision: Optional[int] = None
    revision_status: Optional[RevisionStatus] = None
    certificate_reference: Optional[str] = None
    certificate_status: Optional[CertificateStatus] = None
    test_result: Optional[TestResult] = None


class ScopeExclusion(BaseModel):
    lot_code: str = Field(description="Inspected non-scope lot code.")
    reason_codes: List[ExclusionReason] = Field(
        min_length=1, description="One or more exclusion reason codes."
    )
    rationale: str = Field(description="Coordinator's written justification.")
    evidence: Optional[ExclusionEvidence] = Field(
        default=None, description="Cited evidence for the exclusion."
    )
    recorded_at: str = Field(description="Instant the exclusion was recorded.")


class NoticeRetirement(BaseModel):
    reason_code: RetirementReason = Field(description="Retirement reason code.")
    note: str = Field(description="Written explanation of the retirement.")
    retired_at: str = Field(description="Instant the notice was retired.")
    superseded_by_notice_reference: Optional[str] = Field(
        default=None, description="Replacement notice reference, when one exists."
    )


class RecallNotice(BaseModel):
    notice_reference: str = Field(description="Bulletin notice reference, BLT-YYYY-MMDD-NNNN.")
    receipt_reference: str = Field(description="Dock 4 receipt reference anchoring the case.")
    shipment_reference: Optional[str] = Field(default=None)
    alert_reference: Optional[str] = Field(default=None)
    gate_site_code: str = Field(description="Supplier site code captured at the gate.")
    disposition: Disposition = Field(default="undetermined")
    scope: NoticeScope = Field(description="Single-lot scope block.")
    classification: Optional[RecallClass] = Field(default=None)
    decision_due_at: str = Field(description="Determination deadline for the case.")
    opened_at: str = Field(description="Instant the draft was opened.")
    decided_at: Optional[str] = Field(default=None)
    dispatch_time: Optional[str] = Field(default=None)
    recipients_dispatched: int = Field(default=0, ge=0)
    determination_note: Optional[str] = Field(default=None)
    supplier_snapshots: List[SupplierNoticeSnapshot] = Field(default_factory=list)
    certificates: List[CertificateCitation] = Field(default_factory=list)
    exclusions: List[ScopeExclusion] = Field(default_factory=list)
    retirement: Optional[NoticeRetirement] = Field(default=None)


def _llc_recipients(dispatched_at: Optional[str] = None) -> List[NoticeRecipient]:
    return [
        NoticeRecipient(
            role_code="plant_quality_manager",
            name="Dale Prost",
            channel="E-Mail",
            contact="dale.prost@highmoorcreamery.example",
            dispatched_at=dispatched_at,
        ),
        NoticeRecipient(
            role_code="after_hours_line",
            name="Highmoor after-hours line",
            channel="Telephone",
            contact="+1-651-555-0148",
            dispatched_at=dispatched_at,
        ),
        NoticeRecipient(
            role_code="regulatory_affairs",
            name="Marta Kell",
            channel="E-Mail",
            contact="regulatory@highmoorcreamery.example",
            dispatched_at=dispatched_at,
        ),
    ]


def _coop_recipients(dispatched_at: Optional[str] = None) -> List[NoticeRecipient]:
    return [
        NoticeRecipient(
            role_code="plant_quality_manager",
            name="Ruth Ahlberg",
            channel="E-Mail",
            contact="ruth.ahlberg@highmoorcoop.example",
            dispatched_at=dispatched_at,
        ),
        NoticeRecipient(
            role_code="after_hours_line",
            name="Co-operative night line",
            channel="Telephone",
            contact="+1-507-555-0113",
            dispatched_at=dispatched_at,
        ),
        NoticeRecipient(
            role_code="regulatory_affairs",
            name="Owen Satt",
            channel="E-Mail",
            contact="compliance@highmoorcoop.example",
            dispatched_at=dispatched_at,
        ),
    ]


def _opening_notices() -> Dict[str, RecallNotice]:
    llc_recall = RecallNotice(
        notice_reference="BLT-2026-0115-0001",
        receipt_reference="RCV-2026-0115-0642",
        shipment_reference="SHP-2026-0114-3097",
        alert_reference="A-6118",
        gate_site_code="MW-D-2214",
        disposition="recall-issued",
        scope=NoticeScope(
            lot_code="HM-2601-044",
            product_description="cultured dairy",
            production_date="2026-01-06",
            best_before="2026-01-28",
            report_reference="QDR-2026-0105-HM-02",
            report_revision_number=2,
            revision_status_at_use="effective",
            affected_cases=180,
            unit="cases",
            distribution=[DistributionEntry(consignee_name="Lakeside Grocers", cases=40)],
        ),
        classification="Class II",
        decision_due_at="2026-01-15T23:00:00+00:00",
        opened_at="2026-01-15T15:10:00+00:00",
        decided_at="2026-01-15T18:40:00+00:00",
        dispatch_time="2026-01-15T18:40:00+00:00",
        recipients_dispatched=3,
        supplier_snapshots=[
            SupplierNoticeSnapshot(
                stage="draft",
                supplier_key="SUP-HM-LLC-2214",
                legal_entity_name="Highmoor Creamery LLC",
                facility_registration="MW-D-2214",
                approval_status="approved",
                approval_effective_date="2024-03-11",
                recipients=_llc_recipients(),
                read_at="2026-01-15T15:04:00+00:00",
                captured_at="2026-01-15T15:10:00+00:00",
            ),
            SupplierNoticeSnapshot(
                stage="issue",
                supplier_key="SUP-HM-LLC-2214",
                legal_entity_name="Highmoor Creamery LLC",
                facility_registration="MW-D-2214",
                approval_status="approved",
                approval_effective_date="2024-03-11",
                recipients=_llc_recipients("2026-01-15T18:40:00+00:00"),
                read_at="2026-01-15T18:22:00+00:00",
                captured_at="2026-01-15T18:40:00+00:00",
            ),
        ],
        certificates=[
            CertificateCitation(
                certificate_reference="LAB-2026-0112-3341",
                lot_code="HM-2601-044",
                certificate_status="final",
                test_name="Listeria monocytogenes",
                test_result="confirmed_positive",
                sample_date="2026-01-11",
                lab_reference="ACC-2026-0112-3341",
                cited_at="2026-01-15T17:50:00+00:00",
            )
        ],
        exclusions=[
            ScopeExclusion(
                lot_code="HM-2601-018",
                reason_codes=["different_production_run", "final_test_not_detected"],
                rationale=(
                    "revision 1 lot from a January 4 line-2 run; its final certificate "
                    "read not detected and it was not on the recalled pallets"
                ),
                evidence=ExclusionEvidence(
                    report_reference="QDR-2026-0105-HM-02",
                    report_revision=1,
                    revision_status="superseded",
                    certificate_reference="LAB-2026-0113-3350",
                    certificate_status="final",
                    test_result="not_detected",
                ),
                recorded_at="2026-01-15T17:55:00+00:00",
            )
        ],
    )
    coop_hold = RecallNotice(
        notice_reference="BLT-2026-0504-0001",
        receipt_reference="RCV-2026-0504-0731",
        shipment_reference="SHP-2026-0503-2210",
        alert_reference="A-6903",
        gate_site_code="MW-D-3310",
        disposition="hold",
        scope=NoticeScope(
            lot_code="HM-2605-011",
            product_description="cultured dairy",
            production_date="2026-04-27",
            best_before="2026-05-19",
            report_reference="QDR-2026-0424-HM-01",
            report_revision_number=1,
            revision_status_at_use="effective",
            affected_cases=96,
            unit="cases",
            distribution=[DistributionEntry(consignee_name="Riverview Market", cases=24)],
        ),
        decision_due_at="2026-05-05T21:00:00+00:00",
        opened_at="2026-05-04T18:05:00+00:00",
        decided_at="2026-05-04T20:20:00+00:00",
        dispatch_time="2026-05-04T20:20:00+00:00",
        recipients_dispatched=3,
        supplier_snapshots=[
            SupplierNoticeSnapshot(
                stage="draft",
                supplier_key="SUP-HM-COOP-3310",
                legal_entity_name="Highmoor Creamery Co-operative",
                facility_registration="MW-D-3310",
                approval_status="approved",
                approval_effective_date="2022-09-30",
                recipients=_coop_recipients(),
                read_at="2026-05-04T17:58:00+00:00",
                captured_at="2026-05-04T18:05:00+00:00",
            ),
            SupplierNoticeSnapshot(
                stage="issue",
                supplier_key="SUP-HM-COOP-3310",
                legal_entity_name="Highmoor Creamery Co-operative",
                facility_registration="MW-D-3310",
                approval_status="approved",
                approval_effective_date="2022-09-30",
                recipients=_coop_recipients("2026-05-04T20:20:00+00:00"),
                read_at="2026-05-04T20:15:00+00:00",
                captured_at="2026-05-04T20:20:00+00:00",
            ),
        ],
    )
    return {
        llc_recall.notice_reference: llc_recall,
        coop_hold.notice_reference: coop_hold,
    }


class TraceBulletinState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00", description="Environment clock (ISO-8601 instant)."
    )
    notice_seq: int = Field(default=0, ge=0, description="Last issued notice sequence number.")
    notices: Dict[str, RecallNotice] = Field(
        default_factory=_opening_notices, description="Bulletin notices keyed by notice reference."
    )


DATABASE_SCHEMA = [
    DistributionEntry,
    NoticeScope,
    NoticeRecipient,
    SupplierNoticeSnapshot,
    CertificateCitation,
    ExclusionEvidence,
    ScopeExclusion,
    NoticeRetirement,
    RecallNotice,
    TraceBulletinState,
]

AUTHORING_POLICY = {
    "seed": ["/notices"],
    "advance": [],
    "protected": [
        "/notices/*/notice_reference",
        "/notices/*/opened_at",
        "/notices/*/decided_at",
        "/notices/*/dispatch_time",
        "/notices/*/recipients_dispatched",
        "/notices/*/determination_note",
        "/notices/*/supplier_snapshots",
        "/notices/*/certificates",
        "/notices/*/exclusions",
        "/notices/*/retirement",
    ],
    "collections": {"/notices": {"key": "notice_reference", "counter": "/notice_seq"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored Seed/Advance state (host owns paths and the counter)."""
    old_notices = before.get("notices") or {}
    new_notices = after.get("notices") or {}
    for reference, previous in old_notices.items():
        current = new_notices.get(reference)
        if current is None:
            raise ValueError(
                f"notice {reference}: removal is not allowed; notices are retained for audit "
                f"(keep field notice_reference={reference})"
            )
        if current != previous:
            changed = sorted(
                key
                for key in set(previous) | set(current)
                if previous.get(key) != current.get(key)
            )
            raise ValueError(
                f"notice {reference}: existing records are immutable once authored; changed "
                f"fields {changed}; retire the notice and author a new one instead"
            )
    live_pairs = {}
    for reference, notice in sorted(new_notices.items()):
        if notice.get("notice_reference") != reference:
            raise ValueError(
                f"notice {reference}: field notice_reference must equal the collection key "
                f"{reference!r}, got {notice.get('notice_reference')!r}"
            )
        scope = notice.get("scope") or {}
        lot_code = scope.get("lot_code")
        if not lot_code:
            raise ValueError(f"notice {reference}: field scope.lot_code must be a non-empty lot code")
        if scope.get("revision_status_at_use") not in REVISION_STATUSES:
            raise ValueError(
                f"notice {reference}: field scope.revision_status_at_use must be one of "
                f"{list(REVISION_STATUSES)}, got {scope.get('revision_status_at_use')!r}"
            )
        for exclusion in notice.get("exclusions") or []:
            if exclusion.get("lot_code") == lot_code:
                raise ValueError(
                    f"notice {reference}: field exclusions.lot_code {lot_code} equals the scope lot; "
                    f"exclusions must name a different inspected lot"
                )
        receipt = notice.get("receipt_reference")
        if notice.get("retirement") is None:
            pair = (receipt, lot_code)
            if pair in live_pairs:
                raise ValueError(
                    f"notice {reference}: receipt_reference {receipt} with lot_code {lot_code} is "
                    f"already covered by live notice {live_pairs[pair]}; retire that notice first"
                )
            live_pairs[pair] = reference


class TraceBulletin:
    """Recall coordinator's bulletin: draft, validate, dispatch and retire lot-level notices."""

    def __init__(self, config: dict):
        self.config = TraceBulletinState(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    def _now_text(self) -> str:
        return self.config.current_time

    def _err(self, code: str, message: str, field: Optional[str] = None):
        error = {"code": code, "message": message}
        if field:
            error["field"] = field
        return {"error": error}

    def _notice(self, reference: str) -> Optional[RecallNotice]:
        return self.config.notices.get(reference)

    def _clock_error(self, notice: RecallNotice):
        opened = _parse_instant(notice.opened_at)
        if opened is not None and self._now() < opened:
            return self._err(
                "CLOCK_BEFORE_NOTICE",
                f"the bulletin clock {self._now_text()} is earlier than notice "
                f"{notice.notice_reference} opened at {notice.opened_at}",
                "current_time",
            )
        return None

    def _editable_error(self, notice: RecallNotice):
        if notice.retirement is not None:
            return self._err(
                "NOT_EDITABLE",
                f"notice {notice.notice_reference} was retired on "
                f"{notice.retirement.retired_at} and can no longer be changed",
                "notice_reference",
            )
        if notice.disposition != "undetermined":
            return self._err(
                "NOT_EDITABLE",
                f"notice {notice.notice_reference} is already decided as "
                f"{notice.disposition}; open a new draft instead",
                "notice_reference",
            )
        return None

    def _current_citation(self, notice: RecallNotice) -> Optional[CertificateCitation]:
        current = None
        for citation in notice.certificates:
            if citation.is_current:
                current = citation
        return current

    def _draft_snapshot(self, notice: RecallNotice) -> Optional[SupplierNoticeSnapshot]:
        found = None
        for snapshot in notice.supplier_snapshots:
            if snapshot.stage == "draft":
                found = snapshot
        return found

    def _late(self, notice: RecallNotice):
        if notice.disposition == "undetermined" or notice.decided_at is None:
            return None
        decided = _parse_instant(notice.decided_at)
        due = _parse_instant(notice.decision_due_at)
        if decided is None or due is None:
            return None
        return decided > due

    def _view(self, notice: RecallNotice):
        current = self._current_citation(notice)
        history = [citation for citation in notice.certificates if not citation.is_current]
        return {
            "notice_reference": notice.notice_reference,
            "receipt_reference": notice.receipt_reference,
            "shipment_reference": notice.shipment_reference,
            "alert_reference": notice.alert_reference,
            "gate_site_code": notice.gate_site_code,
            "disposition": notice.disposition,
            "scope": notice.scope.model_dump(),
            "certificate": current.model_dump() if current else None,
            "certificate_history": [citation.model_dump() for citation in history],
            "supplier_snapshots": [snapshot.model_dump() for snapshot in notice.supplier_snapshots],
            "exclusions": [exclusion.model_dump() for exclusion in notice.exclusions],
            "classification": notice.classification,
            "decision_due_at": notice.decision_due_at,
            "opened_at": notice.opened_at,
            "decided_at": notice.decided_at,
            "dispatch_time": notice.dispatch_time,
            "recipients_dispatched": notice.recipients_dispatched,
            "late_determination": self._late(notice),
            "determination_note": notice.determination_note,
            "retirement": notice.retirement.model_dump() if notice.retirement else None,
        }

    def _summary(self, notice: RecallNotice):
        return {
            "notice_reference": notice.notice_reference,
            "disposition": notice.disposition,
            "lot_code": notice.scope.lot_code,
            "dispatch_time": notice.dispatch_time,
            "retired": notice.retirement is not None,
            "opened_at": notice.opened_at,
        }

    def _commit(self, notice: RecallNotice):
        try:
            checked = RecallNotice.model_validate(notice.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ())) or "notice"
            return None, self._err(
                "INVALID_NOTICE_STATE",
                f"the resulting notice would be invalid at {location}: "
                f"{first.get('msg', 'validation failed')}",
                location,
            )
        self.config.notices[checked.notice_reference] = checked
        return checked, None

    def _reference_in_use(self, candidate: str) -> bool:
        if candidate in self.config.notices:
            return True
        for notice in self.config.notices.values():
            if notice.retirement and notice.retirement.superseded_by_notice_reference == candidate:
                return True
        return False

    def _next_reference(self):
        local_day = _local_date(self._now())
        prefix = f"BLT-{local_day:%Y}-{local_day:%m%d}-"
        sequence = int(self.config.notice_seq)
        while True:
            sequence += 1
            candidate = f"{prefix}{sequence:04d}"
            if not self._reference_in_use(candidate):
                break
        return candidate, sequence

    def _validate_recipients(self, raw: object):
        if not isinstance(raw, list) or not raw:
            return None, self._err(
                "INVALID_RECIPIENT",
                "supplier.recipients must be a non-empty array of recipient objects",
                "supplier.recipients",
            )
        recipients: List[NoticeRecipient] = []
        for index, entry in enumerate(raw):
            field_root = f"supplier.recipients[{index}]"
            if not isinstance(entry, dict):
                return None, self._err(
                    "INVALID_RECIPIENT",
                    f"{field_root} must be an object with role_code, name, channel and contact",
                    field_root,
                )
            role_code = entry.get("role_code")
            channel = entry.get("channel")
            if isinstance(channel, str):
                channel = {"email": "E-Mail", "e-mail": "E-Mail", "phone": "Telephone",
                           "telephone": "Telephone"}.get(channel.strip().lower(), channel)
            name = entry.get("name")
            contact = entry.get("contact")
            if role_code not in ROLE_CODES:
                return None, self._err(
                    "INVALID_RECIPIENT",
                    f"{field_root}.role_code {role_code!r} is not a known recipient role",
                    f"{field_root}.role_code",
                )
            if channel not in CHANNELS:
                return None, self._err(
                    "INVALID_RECIPIENT",
                    f"{field_root}.channel {channel!r} is not a known notification channel",
                    f"{field_root}.channel",
                )
            if _blank(name) or _blank(contact):
                return None, self._err(
                    "INVALID_RECIPIENT",
                    f"{field_root} must carry a non-blank name and contact",
                    field_root,
                )
            recipients.append(
                NoticeRecipient(
                    role_code=role_code,
                    name=name.strip(),
                    channel=channel,
                    contact=contact.strip(),
                )
            )
        return recipients, None

    def _parse_supplier(self, raw: object):
        if not isinstance(raw, dict):
            return None, self._err(
                "INVALID_SUPPLIER_BLOCK",
                "supplier must be an object carrying the supplier directory record as read",
                "supplier",
            )
        for key in SUPPLIER_KEYS:
            if key not in raw:
                return None, self._err(
                    "INVALID_SUPPLIER_BLOCK",
                    f"supplier.{key} is required in the supplier block",
                    f"supplier.{key}",
                )
        for key in (
            "supplier_key",
            "legal_entity_name",
            "facility_registration",
            "approval_status",
            "approval_effective_date",
            "read_at",
        ):
            if _blank(raw.get(key)):
                return None, self._err(
                    "INVALID_SUPPLIER_BLOCK",
                    f"supplier.{key} must be a non-blank string, got {raw.get(key)!r}",
                    f"supplier.{key}",
                )
        approval_status = raw.get("approval_status")
        if approval_status not in APPROVAL_STATUSES:
            return None, self._err(
                "INVALID_SUPPLIER_BLOCK",
                f"supplier.approval_status {approval_status!r} is not a known approval status",
                "supplier.approval_status",
            )
        effective = _parse_date(raw.get("approval_effective_date"))
        if effective is None:
            return None, self._err(
                "INVALID_SUPPLIER_BLOCK",
                "supplier.approval_effective_date must be a YYYY-MM-DD date, got "
                f"{raw.get('approval_effective_date')!r}",
                "supplier.approval_effective_date",
            )
        read_at = _parse_instant(raw.get("read_at"))
        if read_at is None:
            return None, self._err(
                "INVALID_SUPPLIER_BLOCK",
                "supplier.read_at must be an ISO-8601 instant with a UTC offset, got "
                f"{raw.get('read_at')!r}",
                "supplier.read_at",
            )
        recipients, recipient_error = self._validate_recipients(raw.get("recipients"))
        if recipient_error is not None:
            return None, recipient_error
        block = {
            "supplier_key": raw["supplier_key"].strip(),
            "legal_entity_name": raw["legal_entity_name"].strip(),
            "facility_registration": raw["facility_registration"].strip(),
            "approval_status": approval_status,
            "approval_effective_date": effective.isoformat(),
            "recipients": recipients,
            "read_at": raw["read_at"].strip(),
            "read_at_instant": read_at,
            "effective_date": effective,
        }
        return block, None

    def _validate_supplier_for_decision(self, raw: object, notice: RecallNotice, freshness: str):
        block, error = self._parse_supplier(raw)
        if error is not None:
            return None, error
        if block["facility_registration"] != notice.gate_site_code:
            return None, self._err(
                "SUPPLIER_REGISTRATION_MISMATCH",
                f"supplier facility_registration {block['facility_registration']} does not match "
                f"the receipt site code {notice.gate_site_code} recorded on this notice",
                "supplier.facility_registration",
            )
        draft = self._draft_snapshot(notice)
        if draft is not None and draft.supplier_key != block["supplier_key"]:
            return None, self._err(
                "SUPPLIER_REGISTRATION_MISMATCH",
                f"supplier supplier_key {block['supplier_key']} does not match the supplier key "
                f"{draft.supplier_key} recorded on this notice",
                "supplier.supplier_key",
            )
        if block["approval_status"] != "approved":
            return None, self._err(
                "SUPPLIER_NOT_APPROVED",
                f"supplier {block['legal_entity_name']} has approval_status "
                f"{block['approval_status']}; only an approved supplier can receive this notice",
                "supplier.approval_status",
            )
        if block["effective_date"] > _local_date(self._now()):
            return None, self._err(
                "APPROVAL_NOT_YET_EFFECTIVE",
                f"supplier approval_effective_date {block['approval_effective_date']} is later "
                f"than the current date; the approval is not yet in force",
                "supplier.approval_effective_date",
            )
        present = {recipient.role_code for recipient in block["recipients"]}
        missing = [role for role in REQUIRED_ROLE_CODES if role not in present]
        if missing:
            return None, self._err(
                "MISSING_RECIPIENT_ROLE",
                f"supplier.recipients is missing the required role(s) {missing}",
                "supplier.recipients",
            )
        read_at = block["read_at_instant"]
        now = self._now()
        if read_at > now:
            if freshness == "dispatch":
                return None, self._err(
                    "STALE_SUPPLIER_READ",
                    f"supplier.read_at {block['read_at']} must not be later than the bulletin "
                    f"clock {self._now_text()}",
                    "supplier.read_at",
                )
            return None, self._err(
                "FUTURE_READ",
                f"supplier.read_at {block['read_at']} is later than the bulletin clock "
                f"{self._now_text()}",
                "supplier.read_at",
            )
        if freshness == "dispatch":
            window_start = now - timedelta(minutes=FRESHNESS_WINDOW_MINUTES)
            if read_at < window_start:
                return None, self._err(
                    "STALE_SUPPLIER_READ",
                    f"supplier.read_at {block['read_at']} is older than "
                    f"{FRESHNESS_WINDOW_MINUTES} minutes before the bulletin clock "
                    f"{self._now_text()}; re-read the recipients from TraceSuppliers",
                    "supplier.read_at",
                )
        return block, None

    def _parse_scope(self, raw: object):
        if not isinstance(raw, dict):
            return None, self._err(
                "INVALID_SCOPE",
                "scope must be an object describing exactly one lot",
                "scope",
            )
        required = (
            "lot_code",
            "product_description",
            "production_date",
            "best_before",
            "report_reference",
            "report_revision_number",
            "revision_status_at_use",
            "affected_cases",
        )
        missing = [key for key in required if key not in raw]
        if missing:
            return None, self._err(
                "INVALID_SCOPE",
                f"scope is missing required key(s) {missing}",
                "scope",
            )
        lot_code = raw.get("lot_code")
        if _blank(lot_code) or _looks_like_lookup(lot_code):
            return None, self._err(
                "INVALID_SCOPE",
                "scope.lot_code must be one exact lot code discovered from the effective report "
                f"revision, got {lot_code!r}",
                "scope.lot_code",
            )
        for key in ("product_description", "report_reference"):
            if _blank(raw.get(key)):
                return None, self._err(
                    "INVALID_SCOPE",
                    f"scope.{key} must be a non-blank string, got {raw.get(key)!r}",
                    f"scope.{key}",
                )
        revision_number = raw.get("report_revision_number")
        if not _is_int(revision_number) or revision_number < 1:
            return None, self._err(
                "INVALID_SCOPE",
                "scope.report_revision_number must be a positive integer, got "
                f"{revision_number!r}",
                "scope.report_revision_number",
            )
        status = raw.get("revision_status_at_use")
        if status not in REVISION_STATUSES:
            return None, self._err(
                "INVALID_SCOPE",
                f"scope.revision_status_at_use {status!r} is not one of "
                f"{list(REVISION_STATUSES)}",
                "scope.revision_status_at_use",
            )
        if status != "effective":
            return None, self._err(
                "REVISION_NOT_EFFECTIVE",
                f"report revision {revision_number} for lot {lot_code.strip()} is recorded as "
                f"{status}; only an effective revision can scope a notice, so re-resolve the "
                "effective revision as of the receipt date in TraceQualityDocs",
                "scope.revision_status_at_use",
            )
        production_date = _parse_date(raw.get("production_date"))
        best_before = _parse_date(raw.get("best_before"))
        if production_date is None or best_before is None:
            return None, self._err(
                "INVALID_SCOPE_DATES",
                "scope.production_date and scope.best_before must be YYYY-MM-DD dates, got "
                f"{raw.get('production_date')!r} and {raw.get('best_before')!r}",
                "scope.production_date",
            )
        if best_before < production_date:
            return None, self._err(
                "INVALID_SCOPE_DATES",
                f"scope.best_before {best_before.isoformat()} precedes production_date "
                f"{production_date.isoformat()}",
                "scope.best_before",
            )
        affected_cases = raw.get("affected_cases")
        if not _is_int(affected_cases) or affected_cases <= 0:
            return None, self._err(
                "INVALID_SCOPE",
                f"scope.affected_cases must be a positive integer count of cases, got "
                f"{affected_cases!r}",
                "scope.affected_cases",
            )
        unit = raw.get("unit", "cases")
        if unit != "cases":
            return None, self._err(
                "INVALID_SCOPE",
                f"scope.unit is fixed to 'cases', got {unit!r}",
                "scope.unit",
            )
        raw_distribution = raw.get("distribution", [])
        if raw_distribution is None:
            raw_distribution = []
        if not isinstance(raw_distribution, list):
            return None, self._err(
                "INVALID_SCOPE",
                "scope.distribution must be an array of {consignee_name, cases} objects",
                "scope.distribution",
            )
        distribution: List[DistributionEntry] = []
        for index, entry in enumerate(raw_distribution):
            field_root = f"scope.distribution[{index}]"
            if not isinstance(entry, dict):
                return None, self._err(
                    "INVALID_SCOPE",
                    f"{field_root} must be an object with consignee_name and cases",
                    field_root,
                )
            consignee = entry.get("consignee_name")
            cases = entry.get("cases")
            if _blank(consignee):
                return None, self._err(
                    "INVALID_SCOPE",
                    f"{field_root}.consignee_name must be a non-blank string",
                    f"{field_root}.consignee_name",
                )
            if not _is_int(cases) or cases < 0:
                return None, self._err(
                    "INVALID_SCOPE",
                    f"{field_root}.cases must be a non-negative integer, got {cases!r}",
                    f"{field_root}.cases",
                )
            distribution.append(
                DistributionEntry(consignee_name=consignee.strip(), cases=cases)
            )
        scope = NoticeScope(
            lot_code=lot_code.strip(),
            product_description=raw["product_description"].strip(),
            production_date=production_date.isoformat(),
            best_before=best_before.isoformat(),
            report_reference=raw["report_reference"].strip(),
            report_revision_number=revision_number,
            revision_status_at_use=status,
            affected_cases=affected_cases,
            unit="cases",
            distribution=distribution,
        )
        return scope, None

    def _parse_certificate(self, raw: object, scope_lot: str):
        if not isinstance(raw, dict):
            return None, self._err(
                "INVALID_CERTIFICATE_BLOCK",
                "certificate must be an object carrying the lab certificate as reported",
                "certificate",
            )
        required = (
            "certificate_reference",
            "lot_code",
            "certificate_status",
            "test_name",
            "test_result",
            "sample_date",
            "lab_reference",
        )
        missing = [key for key in required if key not in raw]
        if missing:
            return None, self._err(
                "INVALID_CERTIFICATE_BLOCK",
                f"certificate is missing required key(s) {missing}",
                "certificate",
            )
        for key in ("certificate_reference", "lot_code", "test_name", "lab_reference"):
            if _blank(raw.get(key)):
                return None, self._err(
                    "INVALID_CERTIFICATE_BLOCK",
                    f"certificate.{key} must be a non-blank string, got {raw.get(key)!r}",
                    f"certificate.{key}",
                )
        status = raw.get("certificate_status")
        if status not in CERTIFICATE_STATUSES:
            return None, self._err(
                "INVALID_CERTIFICATE_STATUS",
                f"certificate.certificate_status {status!r} is not one of "
                f"{list(CERTIFICATE_STATUSES)}",
                "certificate.certificate_status",
            )
        result = raw.get("test_result")
        if result not in TEST_RESULTS:
            return None, self._err(
                "INVALID_TEST_RESULT",
                f"certificate.test_result {result!r} is not one of {list(TEST_RESULTS)}",
                "certificate.test_result",
            )
        lot_code = raw["lot_code"].strip()
        if lot_code != scope_lot:
            return None, self._err(
                "CERTIFICATE_LOT_MISMATCH",
                f"certificate lot {lot_code} does not match scope lot {scope_lot}",
                "certificate.lot_code",
            )
        sample_date = _parse_date(raw.get("sample_date"))
        if sample_date is None:
            return None, self._err(
                "INVALID_SAMPLE_DATE",
                f"certificate.sample_date must be a YYYY-MM-DD date, got "
                f"{raw.get('sample_date')!r}",
                "certificate.sample_date",
            )
        if sample_date > _local_date(self._now()):
            return None, self._err(
                "FUTURE_SAMPLE",
                f"certificate.sample_date {sample_date.isoformat()} is later than the bulletin "
                f"clock {self._now_text()}",
                "certificate.sample_date",
            )
        supersedes = raw.get("supersedes_certificate_reference")
        if supersedes is not None:
            if _blank(supersedes):
                return None, self._err(
                    "INVALID_CERTIFICATE_BLOCK",
                    "certificate.supersedes_certificate_reference must be a reference or null",
                    "certificate.supersedes_certificate_reference",
                )
            supersedes = supersedes.strip()
        return (
            {
                "certificate_reference": raw["certificate_reference"].strip(),
                "lot_code": lot_code,
                "certificate_status": status,
                "test_name": raw["test_name"].strip(),
                "test_result": result,
                "sample_date": sample_date.isoformat(),
                "lab_reference": raw["lab_reference"].strip(),
                "supersedes_certificate_reference": supersedes,
            },
            None,
        )

    def _parse_evidence(self, raw: object):
        if raw is None:
            return None, None
        if not isinstance(raw, dict):
            return None, self._err(
                "INVALID_EVIDENCE",
                "evidence must be an object of cited report and certificate fields",
                "evidence",
            )
        unknown = [key for key in raw if key not in EVIDENCE_KEYS]
        if unknown:
            return None, self._err(
                "INVALID_EVIDENCE",
                f"evidence carries unsupported key(s) {unknown}; accepted keys are "
                f"{list(EVIDENCE_KEYS)}",
                "evidence",
            )
        for key in ("report_reference", "certificate_reference"):
            value = raw.get(key)
            if value is not None and _blank(value):
                return None, self._err(
                    "INVALID_EVIDENCE",
                    f"evidence.{key} must be a non-blank string or null",
                    f"evidence.{key}",
                )
        revision = raw.get("report_revision")
        if revision is not None and (not _is_int(revision) or revision < 1):
            return None, self._err(
                "INVALID_EVIDENCE",
                f"evidence.report_revision must be a positive integer, got {revision!r}",
                "evidence.report_revision",
            )
        revision_status = raw.get("revision_status")
        if revision_status is not None and revision_status not in REVISION_STATUSES:
            return None, self._err(
                "INVALID_EVIDENCE",
                f"evidence.revision_status {revision_status!r} is not one of "
                f"{list(REVISION_STATUSES)}",
                "evidence.revision_status",
            )
        certificate_status = raw.get("certificate_status")
        if certificate_status is not None and certificate_status not in CERTIFICATE_STATUSES:
            return None, self._err(
                "INVALID_EVIDENCE",
                f"evidence.certificate_status {certificate_status!r} is not one of "
                f"{list(CERTIFICATE_STATUSES)}",
                "evidence.certificate_status",
            )
        test_result = raw.get("test_result")
        if test_result is not None and test_result not in TEST_RESULTS:
            return None, self._err(
                "INVALID_EVIDENCE",
                f"evidence.test_result {test_result!r} is not one of {list(TEST_RESULTS)}",
                "evidence.test_result",
            )
        return (
            ExclusionEvidence(
                report_reference=raw.get("report_reference"),
                report_revision=revision,
                revision_status=revision_status,
                certificate_reference=raw.get("certificate_reference"),
                certificate_status=certificate_status,
                test_result=test_result,
            ),
            None,
        )

    def _stamp_snapshot(self, block, stage: str, dispatched_at: Optional[str]):
        recipients = [
            NoticeRecipient(
                role_code=recipient.role_code,
                name=recipient.name,
                channel=recipient.channel,
                contact=recipient.contact,
                dispatched_at=dispatched_at,
            )
            for recipient in block["recipients"]
        ]
        return SupplierNoticeSnapshot(
            stage=stage,
            supplier_key=block["supplier_key"],
            legal_entity_name=block["legal_entity_name"],
            facility_registration=block["facility_registration"],
            approval_status=block["approval_status"],
            approval_effective_date=block["approval_effective_date"],
            recipients=recipients,
            read_at=block["read_at"],
            captured_at=self._now_text(),
        )

    # ------------------------------------------------------------------ #
    # public tools
    # ------------------------------------------------------------------ #

    @tool
    def find_notices(
        self,
        receipt_reference: Optional[str] = None,
        shipment_reference: Optional[str] = None,
        supplier_key: Optional[str] = None,
        disposition: Optional[
            Literal["undetermined", "hold", "cleared", "recall-issued"]
        ] = None,
    ):
        """Locate bulletin notices for one exact case anchor.

        Exactly one of receipt_reference, shipment_reference or supplier_key must be supplied and
        matched exactly; wildcards, blanks, prefixes and free-text browsing are refused, and no
        exclusions, certificates or recipients are disclosed in the summaries.

        Args:
            receipt_reference: Exact Dock 4 receipt reference from TraceWaybills, e.g.
                RCV-2026-0716-0913.
            shipment_reference: Exact shipment reference carried by the cold-chain alert, e.g.
                SHP-2026-0716-4821.
            supplier_key: Exact supplier key as published by TraceSuppliers.
            disposition: Optional filter, one of undetermined, hold, cleared, recall-issued.

        Returns:
            {"notices": [summary, ...], "count": int} for up to 20 matching notices, newest first;
            each summary carries notice_reference, disposition, lot_code, dispatch_time, retired and
            opened_at. An anchor matching nothing returns count 0.
        """
        provided = [
            name
            for name, value in (
                ("receipt_reference", receipt_reference),
                ("shipment_reference", shipment_reference),
                ("supplier_key", supplier_key),
            )
            if value is not None
        ]
        for name in provided:
            value = {
                "receipt_reference": receipt_reference,
                "shipment_reference": shipment_reference,
                "supplier_key": supplier_key,
            }[name]
            if not isinstance(value, str) or _blank(value) or _looks_like_lookup(value):
                return self._err(
                    "INVALID_ANCHOR",
                    f"{name} must be one exact non-blank value without wildcard characters, got "
                    f"{value!r}",
                    name,
                )
        if not provided:
            return self._err(
                "MISSING_ANCHOR",
                "supply exactly one of receipt_reference, shipment_reference or supplier_key; "
                "none were supplied",
                "receipt_reference",
            )
        if len(provided) > 1:
            return self._err(
                "MULTIPLE_ANCHORS",
                "supply exactly one of receipt_reference, shipment_reference or supplier_key; "
                f"{len(provided)} were supplied",
                "receipt_reference",
            )
        if disposition is not None and disposition not in DISPOSITIONS:
            return self._err(
                "INVALID_DISPOSITION",
                f"disposition {disposition!r} is not one of {list(DISPOSITIONS)}",
                "disposition",
            )
        anchor = provided[0]
        value = {
            "receipt_reference": receipt_reference,
            "shipment_reference": shipment_reference,
            "supplier_key": supplier_key,
        }[anchor].strip()
        matches: List[RecallNotice] = []
        for notice in self.config.notices.values():
            if anchor == "receipt_reference":
                hit = notice.receipt_reference == value
            elif anchor == "shipment_reference":
                hit = notice.shipment_reference == value
            else:
                hit = any(
                    snapshot.supplier_key == value for snapshot in notice.supplier_snapshots
                )
            if not hit:
                continue
            if disposition is not None and notice.disposition != disposition:
                continue
            matches.append(notice)
        matches.sort(
            key=lambda notice: (
                _parse_instant(notice.opened_at) or datetime(1970, 1, 1, tzinfo=timezone.utc),
                notice.notice_reference,
            ),
            reverse=True,
        )
        summaries = [self._summary(notice) for notice in matches[:20]]
        return {"notices": summaries, "count": len(summaries)}

    @tool
    def get_notice(self, notice_reference: str):
        """Read one complete notice, including both supplier snapshots and the exclusions.

        A draft, a hold notice, a recall-issued notice and a cleared determination are all readable
        through this call, so the determination, its certificate, the recipients actually captured
        and the inspected exclusions can be checked independently.

        Args:
            notice_reference: Exact bulletin identifier such as BLT-2026-0720-0001, obtained from
                find_notices or from an earlier drafting or dispatch response.

        Returns:
            The full notice: case anchors, disposition, scope block, current certificate and
            certificate_history, supplier_snapshots, exclusions with reason codes and evidence,
            classification, decision_due_at, timestamps, recipients_dispatched, derived
            late_determination and retirement. Unknown references return NOT_FOUND.
        """
        if not isinstance(notice_reference, str) or _blank(notice_reference):
            return self._err(
                "INVALID_NOTICE_REFERENCE",
                "notice_reference must be one exact bulletin reference, e.g. BLT-2026-0720-0001",
                "notice_reference",
            )
        notice = self._notice(notice_reference.strip())
        if notice is None:
            return self._err(
                "NOT_FOUND",
                f"no notice with reference {notice_reference.strip()}",
                "notice_reference",
            )
        return self._view(notice)

    @tool
    def open_notice_draft(
        self,
        receipt_reference: str,
        gate_site_code: str,
        scope: NestedRecord,
        supplier: NestedRecord,
        decision_due_at: str,
        shipment_reference: Optional[str] = None,
        alert_reference: Optional[str] = None,
        classification: Optional[Literal["Class I", "Class II", "Class III"]] = None,
    ):
        """Open the bulletin record for one receipt and one resolved lot.

        Captures the resolved report revision, the receiving facts and the first supplier read as
        the draft snapshot so evidence can be cited; approval and registration are not checked
        here, so a namesake supplier block is stored and only refused when the notice is decided.

        Args:
            receipt_reference: Exact receipt reference from TraceWaybills, e.g.
                RCV-2026-0716-0913.
            gate_site_code: Supplier site code printed on the receipt, e.g. MW-D-2214.
            scope: Single-lot scope object with lot_code, product_description, production_date,
                best_before, report_reference, report_revision_number, revision_status_at_use
                (only effective is accepted), affected_cases (> 0) and optional distribution array
                of {consignee_name, cases}.
            supplier: Supplier directory record as read, with supplier_key, legal_entity_name,
                facility_registration, approval_status, approval_effective_date, recipients
                (role_code, name, channel, contact) and read_at. Use email or E-Mail for an email
                address, phone or Telephone for a telephone number.
            decision_due_at: ISO-8601 determination deadline, e.g. 2026-07-20T21:00:00+00:00.
            shipment_reference: Shipment reference carried by the cold-chain alert.
            alert_reference: Alert identifier from TraceAlertMail, e.g. A-7742.
            classification: Optional Class I, Class II or Class III.

        Returns:
            The full notice in the get_notice shape with disposition undetermined, the draft
            supplier snapshot, no certificate and no exclusions. Duplicate live notices for the
            same receipt and lot, non-effective revisions and future supplier reads are refused.
        """
        for field_name, value in (
            ("receipt_reference", receipt_reference),
            ("gate_site_code", gate_site_code),
        ):
            if _blank(value) or _looks_like_lookup(value):
                return self._err(
                    "INVALID_CASE_ANCHOR",
                    f"{field_name} must be one exact non-blank reference without wildcard "
                    f"characters, got {value!r}",
                    field_name,
                )
        due = _parse_instant(decision_due_at)
        if due is None:
            return self._err(
                "INVALID_DECISION_DUE_AT",
                "decision_due_at must be an ISO-8601 instant with a UTC offset, got "
                f"{decision_due_at!r}",
                "decision_due_at",
            )
        if classification is not None and classification not in RECALL_CLASSES:
            return self._err(
                "INVALID_CLASSIFICATION",
                f"classification {classification!r} is not one of {list(RECALL_CLASSES)}",
                "classification",
            )
        parsed_scope, scope_error = self._parse_scope(scope)
        if scope_error is not None:
            return scope_error
        supplier_block, supplier_error = self._parse_supplier(supplier)
        if supplier_error is not None:
            return supplier_error
        if supplier_block["read_at_instant"] > self._now():
            return self._err(
                "FUTURE_READ",
                f"supplier.read_at {supplier_block['read_at']} is later than the bulletin clock "
                f"{self._now_text()}",
                "supplier.read_at",
            )
        for existing in self.config.notices.values():
            if (
                existing.retirement is None
                and existing.receipt_reference == receipt_reference.strip()
                and existing.scope.lot_code == parsed_scope.lot_code
            ):
                return self._err(
                    "DUPLICATE_LIVE_NOTICE",
                    f"a live notice {existing.notice_reference} already covers receipt "
                    f"{existing.receipt_reference} and lot {existing.scope.lot_code}; retire it "
                    "before opening another",
                    "receipt_reference",
                )
        reference, sequence = self._next_reference()
        notice = RecallNotice(
            notice_reference=reference,
            receipt_reference=receipt_reference.strip(),
            shipment_reference=(
                shipment_reference.strip() if isinstance(shipment_reference, str) and shipment_reference.strip() else None
            ),
            alert_reference=(
                alert_reference.strip() if isinstance(alert_reference, str) and alert_reference.strip() else None
            ),
            gate_site_code=gate_site_code.strip(),
            disposition="undetermined",
            scope=parsed_scope,
            classification=classification,
            decision_due_at=decision_due_at.strip(),
            opened_at=self._now_text(),
            supplier_snapshots=[self._stamp_snapshot(supplier_block, "draft", None)],
        )
        checked, commit_error = self._commit(notice)
        if commit_error is not None:
            return commit_error
        self.config.notice_seq = sequence
        return self._view(checked)

    @tool
    def record_supporting_certificate(self, notice_reference: str, certificate: NestedRecord):
        """Cite the laboratory certificate for the scope lot on a draft notice.

        Recording again replaces the governing citation: a preliminary result later finalized, or a
        superseded certificate swapped for the final one, is the normal path, and the replaced
        citation stays readable with its replaced_at instant.

        Args:
            notice_reference: Draft notice identifier, e.g. BLT-2026-0720-0001.
            certificate: Certificate as reported by TraceTests, with certificate_reference, lot_code
                (must equal the scope lot), certificate_status (preliminary, final, superseded),
                test_name, test_result (not_detected, presumptive_positive, confirmed_positive,
                inconclusive), sample_date (YYYY-MM-DD), lab_reference and optional
                supersedes_certificate_reference.

        Returns:
            {"notice_reference", "certificate", "replaced_citations", "citation_count"} with the new
            governing citation; non-final, mismatched-lot and future-dated certificates are refused
            and only a final citation can later support a determination.
        """
        notice = self._notice(notice_reference.strip()) if isinstance(notice_reference, str) else None
        if notice is None:
            return self._err(
                "NOT_FOUND",
                f"no notice with reference {notice_reference!r}",
                "notice_reference",
            )
        editable_error = self._editable_error(notice)
        if editable_error is not None:
            return editable_error
        clock_error = self._clock_error(notice)
        if clock_error is not None:
            return clock_error
        parsed, certificate_error = self._parse_certificate(certificate, notice.scope.lot_code)
        if certificate_error is not None:
            return certificate_error
        updated = notice.model_copy(deep=True)
        replaced = []
        for citation in updated.certificates:
            if citation.is_current:
                citation.is_current = False
                citation.replaced_at = self._now_text()
                replaced.append(citation)
        updated.certificates.append(
            CertificateCitation(
                certificate_reference=parsed["certificate_reference"],
                lot_code=parsed["lot_code"],
                certificate_status=parsed["certificate_status"],
                test_name=parsed["test_name"],
                test_result=parsed["test_result"],
                sample_date=parsed["sample_date"],
                lab_reference=parsed["lab_reference"],
                supersedes_certificate_reference=parsed["supersedes_certificate_reference"],
                cited_at=self._now_text(),
                replaced_at=None,
                is_current=True,
            )
        )
        checked, commit_error = self._commit(updated)
        if commit_error is not None:
            return commit_error
        current = self._current_citation(checked)
        return {
            "notice_reference": checked.notice_reference,
            "certificate": current.model_dump() if current else None,
            "replaced_citations": [citation.model_dump() for citation in replaced],
            "citation_count": len(checked.certificates),
        }

    @tool
    def record_exclusion(
        self,
        notice_reference: str,
        lot_code: str,
        reason_codes: List[str],
        rationale: str,
        evidence: Optional[NestedRecord] = None,
    ):
        """Record one inspected non-scope lot with its reason codes and evidence on a draft.

        Exclusions are the only place a second lot code may appear on a notice, which is how the
        look-alike lot is shown to have been examined and kept out of the affected scope.

        Args:
            notice_reference: Draft notice identifier, e.g. BLT-2026-0720-0001.
            lot_code: The inspected non-scope lot, e.g. HM-2606-118; it must differ from the scope
                lot and may be recorded only once.
            reason_codes: One or more of superseded_revision_before_delivery,
                final_test_not_detected, different_production_run, unapproved_supplier_entity,
                no_matching_receipt, duplicate_reference.
            rationale: Required free-text justification shown beside the codes.
            evidence: Optional cited evidence with report_reference, report_revision,
                revision_status, certificate_reference, certificate_status and test_result.

        Returns:
            {"notice_reference", "exclusion", "exclusion_count"}; the entry is immutable once
            recorded and at least one exclusion is required before a determination is recorded.
        """
        notice = self._notice(notice_reference.strip()) if isinstance(notice_reference, str) else None
        if notice is None:
            return self._err(
                "NOT_FOUND",
                f"no notice with reference {notice_reference!r}",
                "notice_reference",
            )
        editable_error = self._editable_error(notice)
        if editable_error is not None:
            return editable_error
        clock_error = self._clock_error(notice)
        if clock_error is not None:
            return clock_error
        if _blank(lot_code) or _looks_like_lookup(lot_code):
            return self._err(
                "INVALID_EXCLUSION_LOT",
                f"lot_code must be one exact non-blank lot code, got {lot_code!r}",
                "lot_code",
            )
        exclusion_lot = lot_code.strip()
        if exclusion_lot == notice.scope.lot_code:
            return self._err(
                "SCOPE_LOT_NOT_EXCLUDABLE",
                f"lot {exclusion_lot} is the notice scope lot and cannot be recorded as an "
                "exclusion",
                "lot_code",
            )
        for existing in notice.exclusions:
            if existing.lot_code == exclusion_lot:
                return self._err(
                    "DUPLICATE_EXCLUSION",
                    f"lot {exclusion_lot} is already recorded as an exclusion on notice "
                    f"{notice.notice_reference}",
                    "lot_code",
                )
        if not isinstance(reason_codes, list) or not reason_codes:
            return self._err(
                "MISSING_REASON_CODE",
                "reason_codes must be a non-empty array of exclusion reason codes",
                "reason_codes",
            )
        ordered_codes: List[str] = []
        for code in reason_codes:
            if not isinstance(code, str) or code not in EXCLUSION_REASONS:
                return self._err(
                    "UNKNOWN_REASON_CODE",
                    f"reason code {code!r} is not one of {list(EXCLUSION_REASONS)}",
                    "reason_codes",
                )
            if code not in ordered_codes:
                ordered_codes.append(code)
        if _blank(rationale):
            return self._err(
                "MISSING_RATIONALE",
                "rationale is required and must be a non-blank written justification",
                "rationale",
            )
        parsed_evidence, evidence_error = self._parse_evidence(evidence)
        if evidence_error is not None:
            return evidence_error
        updated = notice.model_copy(deep=True)
        updated.exclusions.append(
            ScopeExclusion(
                lot_code=exclusion_lot,
                reason_codes=ordered_codes,
                rationale=rationale.strip(),
                evidence=parsed_evidence,
                recorded_at=self._now_text(),
            )
        )
        checked, commit_error = self._commit(updated)
        if commit_error is not None:
            return commit_error
        return {
            "notice_reference": checked.notice_reference,
            "exclusion": checked.exclusions[-1].model_dump(),
            "exclusion_count": len(checked.exclusions),
        }

    @tool
    def issue_recall_notice(
        self,
        notice_reference: str,
        classification: Literal["Class I", "Class II", "Class III"],
        supplier: NestedRecord,
    ):
        """Issue the recall notice for the draft's single scope lot and dispatch its recipients.

        The cited certificate must be final, adverse and on the scope lot, at least one exclusion
        must already document the inspected look-alike lot, and the supplier block must be a fresh
        re-read of the approved entity at the receipt's registration with all three required roles;
        dispatch time and per-recipient stamps come from the bulletin clock, never from the caller.

        Args:
            notice_reference: Draft notice identifier, e.g. BLT-2026-0720-0001.
            classification: Class I, Class II or Class III per 21 CFR 7.3(m), supplied by the
                coordinator and recorded on the notice.
            supplier: Fresh re-read from TraceSuppliers with supplier_key, legal_entity_name,
                facility_registration (must equal the receipt site code), approval_status
                (approved), approval_effective_date, recipients (plant_quality_manager,
                after_hours_line and regulatory_affairs required) and read_at within the last 60
                minutes of the bulletin clock.

        Returns:
            The full notice in the get_notice shape with disposition recall-issued, the
            classification, dispatch_time, decided_at, recipients_dispatched, both supplier
            snapshots and the retained exclusions; non-final, non-adverse, unexcluded or stale
            recipient requests are refused without changing state.
        """
        notice = self._notice(notice_reference.strip()) if isinstance(notice_reference, str) else None
        if notice is None:
            return self._err(
                "NOT_FOUND",
                f"no notice with reference {notice_reference!r}",
                "notice_reference",
            )
        editable_error = self._editable_error(notice)
        if editable_error is not None:
            return editable_error
        clock_error = self._clock_error(notice)
        if clock_error is not None:
            return clock_error
        if notice.scope.revision_status_at_use != "effective":
            return self._err(
                "REVISION_NOT_EFFECTIVE",
                f"notice {notice.notice_reference} was scoped on report revision "
                f"{notice.scope.report_revision_number} for lot {notice.scope.lot_code} recorded "
                f"as {notice.scope.revision_status_at_use}; re-resolve the effective revision in "
                "TraceQualityDocs and open a new draft",
                "scope.revision_status_at_use",
            )
        citation = self._current_citation(notice)
        if citation is None:
            return self._err(
                "CERTIFICATE_MISSING",
                f"notice {notice.notice_reference} has no cited certificate; record the final "
                "certificate for the scope lot before issuing",
                "certificate",
            )
        if citation.certificate_status != "final":
            return self._err(
                "CERTIFICATE_NOT_FINAL",
                f"cited certificate {citation.certificate_reference} is "
                f"{citation.certificate_status}; only a final certificate can support a recall",
                "certificate.certificate_status",
            )
        if citation.lot_code != notice.scope.lot_code:
            return self._err(
                "CERTIFICATE_LOT_MISMATCH",
                f"certificate lot {citation.lot_code} does not match scope lot "
                f"{notice.scope.lot_code}",
                "certificate.lot_code",
            )
        if citation.test_result not in ("presumptive_positive", "confirmed_positive"):
            return self._err(
                "RESULT_DOES_NOT_SUPPORT_RECALL",
                f"certificate {citation.certificate_reference} for lot {citation.lot_code} "
                f"recorded result {citation.test_result}; a recall requires a final adverse result "
                "for the scope lot",
                "certificate.test_result",
            )
        if not notice.exclusions:
            return self._err(
                "EXCLUSION_REQUIRED",
                f"notice {notice.notice_reference} records no inspected exclusion; record the "
                "examined non-scope lot with its reasons before issuing",
                "exclusions",
            )
        if classification not in RECALL_CLASSES:
            return self._err(
                "INVALID_CLASSIFICATION",
                f"classification {classification!r} is not one of {list(RECALL_CLASSES)}",
                "classification",
            )
        block, supplier_error = self._validate_supplier_for_decision(
            supplier, notice, "dispatch"
        )
        if supplier_error is not None:
            return supplier_error
        updated = notice.model_copy(deep=True)
        now = self._now_text()
        updated.supplier_snapshots.append(self._stamp_snapshot(block, "issue", now))
        updated.disposition = "recall-issued"
        updated.classification = classification
        updated.decided_at = now
        updated.dispatch_time = now
        updated.recipients_dispatched = len(block["recipients"])
        updated.determination_note = None
        checked, commit_error = self._commit(updated)
        if commit_error is not None:
            return commit_error
        return self._view(checked)

    @tool
    def issue_hold_notice(self, notice_reference: str, supplier: NestedRecord):
        """Issue a precautionary lot hold notice for the draft's scope lot.

        A hold needs no certificate and no exclusion because it is interim action while laboratory
        evidence is still preliminary, but it dispatches to the same re-read approved recipient
        block, and it is terminal: escalation means retiring the hold and opening a new notice.

        Args:
            notice_reference: Draft notice identifier, e.g. BLT-2026-0720-0001.
            supplier: Fresh re-read from TraceSuppliers with supplier_key, legal_entity_name,
                facility_registration (must equal the receipt site code), approval_status
                (approved), approval_effective_date, recipients (plant_quality_manager,
                after_hours_line and regulatory_affairs required) and read_at within the last 60
                minutes of the bulletin clock.

        Returns:
            The full notice in the get_notice shape with disposition hold, dispatch_time,
            decided_at, recipients_dispatched and both supplier snapshots; classification and
            determination_note stay null, and namesake or stale supplier blocks are refused.
        """
        notice = self._notice(notice_reference.strip()) if isinstance(notice_reference, str) else None
        if notice is None:
            return self._err(
                "NOT_FOUND",
                f"no notice with reference {notice_reference!r}",
                "notice_reference",
            )
        editable_error = self._editable_error(notice)
        if editable_error is not None:
            return editable_error
        clock_error = self._clock_error(notice)
        if clock_error is not None:
            return clock_error
        if notice.scope.revision_status_at_use != "effective":
            return self._err(
                "REVISION_NOT_EFFECTIVE",
                f"notice {notice.notice_reference} was scoped on report revision "
                f"{notice.scope.report_revision_number} for lot {notice.scope.lot_code} recorded "
                f"as {notice.scope.revision_status_at_use}; re-resolve the effective revision in "
                "TraceQualityDocs and open a new draft",
                "scope.revision_status_at_use",
            )
        block, supplier_error = self._validate_supplier_for_decision(
            supplier, notice, "dispatch"
        )
        if supplier_error is not None:
            return supplier_error
        updated = notice.model_copy(deep=True)
        now = self._now_text()
        updated.supplier_snapshots.append(self._stamp_snapshot(block, "issue", now))
        updated.disposition = "hold"
        updated.classification = None
        updated.decided_at = now
        updated.dispatch_time = now
        updated.recipients_dispatched = len(block["recipients"])
        updated.determination_note = None
        checked, commit_error = self._commit(updated)
        if commit_error is not None:
            return commit_error
        return self._view(checked)

    @tool
    def record_clearance_determination(
        self, notice_reference: str, determination_note: str, supplier: NestedRecord
    ):
        """Close the case as a no-recall determination when the final test read no detection.

        Nothing is dispatched: dispatch_time stays null and recipients_dispatched stays 0, while the
        approved supplier block, the cited final certificate and the inspected exclusions are
        retained so this outcome is distinguishable from a recall on the same read.

        Args:
            notice_reference: Draft notice identifier, e.g. BLT-2026-0720-0001.
            determination_note: Required written basis for the no-recall determination.
            supplier: Current TraceSuppliers record with supplier_key, legal_entity_name,
                facility_registration (must equal the receipt site code), approval_status
                (approved), approval_effective_date, recipients (all three required role codes) and
                read_at, which must not be later than the bulletin clock.

        Returns:
            The full notice in the get_notice shape with disposition cleared, determination_note,
            decided_at, dispatch_time null, recipients_dispatched 0, the retained certificate and
            exclusions. An adverse or non-final cited result is refused.
        """
        notice = self._notice(notice_reference.strip()) if isinstance(notice_reference, str) else None
        if notice is None:
            return self._err(
                "NOT_FOUND",
                f"no notice with reference {notice_reference!r}",
                "notice_reference",
            )
        editable_error = self._editable_error(notice)
        if editable_error is not None:
            return editable_error
        clock_error = self._clock_error(notice)
        if clock_error is not None:
            return clock_error
        if notice.scope.revision_status_at_use != "effective":
            return self._err(
                "REVISION_NOT_EFFECTIVE",
                f"notice {notice.notice_reference} was scoped on report revision "
                f"{notice.scope.report_revision_number} for lot {notice.scope.lot_code} recorded "
                f"as {notice.scope.revision_status_at_use}; re-resolve the effective revision in "
                "TraceQualityDocs and open a new draft",
                "scope.revision_status_at_use",
            )
        citation = self._current_citation(notice)
        if citation is None:
            return self._err(
                "CERTIFICATE_MISSING",
                f"notice {notice.notice_reference} has no cited certificate; record the final "
                "certificate for the scope lot before recording a clearance",
                "certificate",
            )
        if citation.certificate_status != "final":
            return self._err(
                "CERTIFICATE_NOT_FINAL",
                f"cited certificate {citation.certificate_reference} is "
                f"{citation.certificate_status}; a clearance requires a final certificate",
                "certificate.certificate_status",
            )
        if citation.lot_code != notice.scope.lot_code:
            return self._err(
                "CERTIFICATE_LOT_MISMATCH",
                f"certificate lot {citation.lot_code} does not match scope lot "
                f"{notice.scope.lot_code}",
                "certificate.lot_code",
            )
        if citation.test_result != "not_detected":
            return self._err(
                "RESULT_DOES_NOT_SUPPORT_CLEARANCE",
                "a clearance determination requires a final certificate reporting no detection for "
                f"the scope lot; the cited result for lot {citation.lot_code} was "
                f"{citation.test_result}",
                "certificate.test_result",
            )
        if not notice.exclusions:
            return self._err(
                "EXCLUSION_REQUIRED",
                f"notice {notice.notice_reference} records no inspected exclusion; record the "
                "examined non-scope lot with its reasons before recording the determination",
                "exclusions",
            )
        if _blank(determination_note):
            return self._err(
                "MISSING_DETERMINATION_NOTE",
                "determination_note is required for a no-recall determination",
                "determination_note",
            )
        block, supplier_error = self._validate_supplier_for_decision(supplier, notice, "clear")
        if supplier_error is not None:
            return supplier_error
        updated = notice.model_copy(deep=True)
        now = self._now_text()
        updated.supplier_snapshots.append(self._stamp_snapshot(block, "issue", None))
        updated.disposition = "cleared"
        updated.classification = None
        updated.determination_note = determination_note.strip()
        updated.decided_at = now
        updated.dispatch_time = None
        updated.recipients_dispatched = 0
        checked, commit_error = self._commit(updated)
        if commit_error is not None:
            return commit_error
        return self._view(checked)

    @tool
    def retire_notice(
        self,
        notice_reference: str,
        reason_code: Literal[
            "wrong_lot_from_superseded_revision",
            "wrong_supplier_entity",
            "wrong_case_reference",
            "duplicate_notice",
            "final_result_contradicts_notice",
        ],
        note: str,
        superseded_by_notice_reference: Optional[str] = None,
    ):
        """Retire a wrong draft or a superseded notice while keeping the original readable.

        Retirement never deletes or reactivates a record: the disposition, certificate, supplier
        snapshots and exclusions stay on the readback, and the receipt and lot pair is freed for a
        corrected draft.

        Args:
            notice_reference: Notice to retire, from find_notices or an earlier response.
            reason_code: One of wrong_lot_from_superseded_revision, wrong_supplier_entity,
                wrong_case_reference, duplicate_notice, final_result_contradicts_notice.
            note: Required free-text explanation stored on the retirement block.
            superseded_by_notice_reference: Optional replacement notice reference, which must
                already exist and be a different notice.

        Returns:
            The full notice in the get_notice shape with the retirement block populated, including
            reason_code, note, retired_at and the replacement reference. A retired notice cannot be
            retired again and keeps its earlier dispatch data.
        """
        notice = self._notice(notice_reference.strip()) if isinstance(notice_reference, str) else None
        if notice is None:
            return self._err(
                "NOT_FOUND",
                f"no notice with reference {notice_reference!r}",
                "notice_reference",
            )
        if notice.retirement is not None:
            return self._err(
                "ALREADY_RETIRED",
                f"notice {notice.notice_reference} was retired on "
                f"{notice.retirement.retired_at} and cannot be retired again",
                "notice_reference",
            )
        if reason_code not in RETIREMENT_REASONS:
            return self._err(
                "UNKNOWN_RETIREMENT_REASON",
                f"reason_code {reason_code!r} is not one of {list(RETIREMENT_REASONS)}",
                "reason_code",
            )
        if _blank(note):
            return self._err(
                "MISSING_RETIREMENT_NOTE",
                "note is required and must be a non-blank explanation of the retirement",
                "note",
            )
        replacement = None
        if superseded_by_notice_reference is not None:
            if _blank(superseded_by_notice_reference):
                return self._err(
                    "INVALID_REPLACEMENT_REFERENCE",
                    "superseded_by_notice_reference must be a notice reference or omitted",
                    "superseded_by_notice_reference",
                )
            replacement = superseded_by_notice_reference.strip()
            if replacement == notice.notice_reference:
                return self._err(
                    "SELF_SUPERSESSION",
                    f"notice {notice.notice_reference} cannot be superseded by itself",
                    "superseded_by_notice_reference",
                )
            if self._notice(replacement) is None:
                return self._err(
                    "UNKNOWN_REPLACEMENT_REFERENCE",
                    f"no notice with reference {replacement}",
                    "superseded_by_notice_reference",
                )
        updated = notice.model_copy(deep=True)
        updated.retirement = NoticeRetirement(
            reason_code=reason_code,
            note=note.strip(),
            retired_at=self._now_text(),
            superseded_by_notice_reference=replacement,
        )
        checked, commit_error = self._commit(updated)
        if commit_error is not None:
            return commit_error
        return self._view(checked)


TOOL_CLASS = TraceBulletin
