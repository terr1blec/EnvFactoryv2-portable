from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:
    from zoneinfo import ZoneInfo

    BOISE = ZoneInfo("America/Boise")
except Exception:  # pragma: no cover - fallback for minimal runtimes
    BOISE = timezone(timedelta(hours=-6))

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

TaskCode = Literal[
    "ORIENTATION",
    "FOOD_HANDLER_VERIFY",
    "I9_SECTION1",
    "I9_SECTION2",
    "W4_FEDERAL",
    "W4_IDAHO",
    "EMERGENCY_CONTACT",
    "PRE_START_CONDITION",
]
DocumentCode = Literal[
    "form_i9", "form_w4_federal", "form_w4_idaho", "food_handler_card", "photo_id"
]
DocumentResult = Literal["verified", "rejected", "expired", "not_presented"]
OwnerType = Literal["hr_operator", "new_hire", "external_verifier"]
TaskStatus = Literal["open", "completed", "cancelled"]
OnboardingStatus = Literal["onboarding_started", "started", "cancelled"]
ReleaseLocalStatus = Literal["acknowledged", "superseded", "withdrawn", "voided"]
FirstDayOutcome = Literal["reported", "no_show", "deferred"]
EventType = Literal[
    "release_recorded",
    "release_superseded",
    "release_voided",
    "withdrawal_recorded",
    "employee_record_created",
    "employee_record_corrected",
    "employee_record_cancelled",
    "task_scheduled",
    "task_corrected",
    "task_completed",
    "task_cancelled",
    "task_reopened",
    "document_check_recorded",
    "first_day_recorded",
    "checks_completed",
]


class EmergencyContact(BaseModel):
    name: str = Field(description="Emergency contact name.")
    relationship: str = Field(description="Relationship to the hire.")
    phone: str = Field(description="Emergency contact phone.")


class FirstDayRecord(BaseModel):
    outcome: FirstDayOutcome
    recorded_at: str
    local_time: str
    note: Optional[str] = None


class Cancellation(BaseModel):
    reason_code: str
    note: Optional[str] = None
    effective_on: str
    withdrawal_reference: Optional[str] = None
    cancelled_at: str


class Completion(BaseModel):
    checks_complete_at: str


class TaskCompletion(BaseModel):
    completed_at: str
    evidence_check_reference: Optional[str] = None
    note: Optional[str] = None


class TaskCancellation(BaseModel):
    reason_code: str
    note: Optional[str] = None
    cancelled_at: str


class TaskCorrection(BaseModel):
    field: str
    previous_value: Optional[str] = None
    new_value: Optional[str] = None
    reason: str
    corrected_at: str


class PlacementReleaseReceipt(BaseModel):
    release_reference: str
    placement_reference: str
    version: int = Field(ge=1)
    released_at: str
    supersedes_release_reference: Optional[str] = None
    change_reason: Optional[str] = None
    candidate_reference: str
    employer_name: str
    start_date: str
    pay_rate: float
    pay_unit: Literal["hour", "year"]
    currency: Literal["USD"]
    shift: str
    pre_start_conditions: List[str] = Field(default_factory=list)
    status: Literal["active", "voided"]
    acknowledged_by_staff_records: bool
    received_at: str
    local_status: ReleaseLocalStatus
    is_current: bool
    employee_reference: Optional[str] = None
    unmapped_condition_codes: List[str] = Field(default_factory=list)
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None


class WithdrawalNoticeReceipt(BaseModel):
    withdrawal_reference: str
    placement_reference: str
    offer_reference: str
    application_reference: str
    reason_code: str
    withdrawn_by: str
    withdrawn_on: str
    effective_on: str
    noticed_at: str
    evidence_notice_reference: str
    received_at: str
    action_taken: str
    cancelled_task_references: List[str] = Field(default_factory=list)
    conflict_flag: bool = False


class EmployeeRecord(BaseModel):
    employee_reference: str
    placement_reference: str
    current_release_reference: str
    release_version: int = Field(ge=1)
    candidate_reference: str
    employer_name: str
    start_date: str
    pay_rate: float
    pay_unit: Literal["hour", "year"]
    currency: Literal["USD"]
    shift: str
    pre_start_conditions: List[str] = Field(default_factory=list)
    unmapped_condition_codes: List[str] = Field(default_factory=list)
    position_title: Optional[str] = None
    legal_name: str
    preferred_name: Optional[str] = None
    contact_email: str
    contact_phone: str
    emergency_contact: Optional[EmergencyContact] = None
    hr_owner: str
    created_at: str
    onboarding_status: OnboardingStatus
    status_changed_at: str
    first_day: Optional[FirstDayRecord] = None
    cancellation: Optional[Cancellation] = None
    completion: Optional[Completion] = None


class OnboardingTask(BaseModel):
    task_reference: str
    employee_reference: str
    task_code: TaskCode
    title: str
    owner_type: OwnerType
    due_date: Optional[str] = None
    scheduled_at: Optional[str] = None
    due_rule: str
    requires_document_code: Optional[DocumentCode] = None
    location_detail: Optional[str] = None
    status: TaskStatus = "open"
    completion: Optional[TaskCompletion] = None
    cancellation: Optional[TaskCancellation] = None
    corrections: List[TaskCorrection] = Field(default_factory=list)
    derived_from_release_version: int = Field(ge=1)
    created_at: str


class DocumentCheck(BaseModel):
    check_reference: str
    employee_reference: str
    task_reference: Optional[str] = None
    document_code: DocumentCode
    document_reference: str
    issued_on: Optional[str] = None
    expires_on: Optional[str] = None
    result: DocumentResult
    checked_at: str
    checked_by: str
    note: Optional[str] = None


class OnboardingEvent(BaseModel):
    event_reference: str
    employee_reference: Optional[str] = None
    placement_reference: str
    event_type: EventType
    at: str
    local_time: str
    actor: str
    reason: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    peer_reference: Optional[str] = None


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    operator_name: str = "J. Alvarez"
    employee_seq: int = 4415
    event_seq: int = 0
    placement_releases: Dict[str, PlacementReleaseReceipt] = Field(default_factory=dict)
    withdrawals: Dict[str, WithdrawalNoticeReceipt] = Field(default_factory=dict)
    employees: Dict[str, EmployeeRecord] = Field(default_factory=dict)
    tasks: Dict[str, OnboardingTask] = Field(default_factory=dict)
    checks: Dict[str, DocumentCheck] = Field(default_factory=dict)
    events: Dict[str, OnboardingEvent] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    EmergencyContact,
    FirstDayRecord,
    Cancellation,
    Completion,
    TaskCompletion,
    TaskCancellation,
    TaskCorrection,
    PlacementReleaseReceipt,
    WithdrawalNoticeReceipt,
    EmployeeRecord,
    OnboardingTask,
    DocumentCheck,
    OnboardingEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/placement_releases",
        "/withdrawals",
        "/employees",
        "/tasks",
        "/checks",
        "/events",
        "/employee_seq",
        "/event_seq",
    ],
    "collections": {
        "/employees": {
            "key": "employee_reference",
            "counter": "/employee_seq",
            "counter_prefix": "EMP-",
            "counter_offset": 0,
        },
        "/placement_releases": {"key": "release_reference"},
        "/withdrawals": {"key": "withdrawal_reference"},
        "/tasks": {"key": "task_reference"},
        "/checks": {"key": "check_reference"},
        "/events": {"key": "event_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for authoring; the host owns path permissions and counters."""
    releases = after.get("placement_releases", {})
    employees = after.get("employees", {})
    tasks = after.get("tasks", {})
    checks = after.get("checks", {})
    withdrawals = after.get("withdrawals", {})

    for ref, emp in employees.items():
        if emp.get("employee_reference") != ref:
            raise ValueError(f"Employee row key {ref} must equal employee_reference.")
        rel = releases.get(emp.get("current_release_reference"))
        if not rel:
            raise ValueError(
                f"Employee {ref} cites release {emp.get('current_release_reference')} that does not exist."
            )
        if rel.get("placement_reference") != emp.get("placement_reference"):
            raise ValueError(f"Employee {ref} placement does not match its release.")
        for field in ("start_date", "pay_rate", "pay_unit", "currency", "shift", "employer_name"):
            if emp.get(field) != rel.get(field):
                raise ValueError(
                    f"Employee {ref} {field} must mirror release {rel.get('release_reference')}."
                )

    for ref, task in tasks.items():
        if task.get("task_reference") != ref:
            raise ValueError(f"Task row key {ref} must equal task_reference.")
        if task.get("employee_reference") not in employees:
            raise ValueError(f"Task {ref} cites unknown employee {task.get('employee_reference')}.")

    for ref, check in checks.items():
        if check.get("check_reference") != ref:
            raise ValueError(f"Check row key {ref} must equal check_reference.")
        if check.get("employee_reference") not in employees:
            raise ValueError(f"Check {ref} cites unknown employee {check.get('employee_reference')}.")
        task_ref = check.get("task_reference")
        if task_ref and task_ref not in tasks:
            raise ValueError(f"Check {ref} cites unknown task {task_ref}.")

    for ref, notice in withdrawals.items():
        if notice.get("withdrawal_reference") != ref:
            raise ValueError(f"Withdrawal row key {ref} must equal withdrawal_reference.")
        if notice.get("placement_reference") not in {
            r.get("placement_reference") for r in releases.values()
        }:
            raise ValueError(
                f"Withdrawal {ref} cites placement {notice.get('placement_reference')} with no release."
            )


TASK_CATALOG: Dict[str, dict] = {
    "ORIENTATION": {
        "title": "First-day orientation",
        "owner_type": "hr_operator",
        "due_rule": "on_start_date_before_shift_start",
        "requires_document_code": None,
    },
    "FOOD_HANDLER_VERIFY": {
        "title": "Food-handler card verification",
        "owner_type": "hr_operator",
        "due_rule": "on_or_before_start_date",
        "requires_document_code": "food_handler_card",
    },
    "I9_SECTION1": {
        "title": "Form I-9 Section 1 employee information",
        "owner_type": "new_hire",
        "due_rule": "on_start_date",
        "requires_document_code": "form_i9",
    },
    "I9_SECTION2": {
        "title": "Form I-9 Section 2 employer review",
        "owner_type": "hr_operator",
        "due_rule": "within_3_business_days_of_start_date",
        "requires_document_code": "form_i9",
    },
    "W4_FEDERAL": {
        "title": "Federal Form W-4 withholding election",
        "owner_type": "new_hire",
        "due_rule": "on_or_before_start_date",
        "requires_document_code": "form_w4_federal",
    },
    "W4_IDAHO": {
        "title": "Idaho Form W-4 withholding election",
        "owner_type": "new_hire",
        "due_rule": "on_or_before_start_date",
        "requires_document_code": "form_w4_idaho",
    },
    "EMERGENCY_CONTACT": {
        "title": "Emergency contact details",
        "owner_type": "new_hire",
        "due_rule": "on_or_before_start_date",
        "requires_document_code": None,
    },
    "PRE_START_CONDITION": {
        "title": "Unmapped PlacementDesk pre-start condition",
        "owner_type": "hr_operator",
        "due_rule": "unmapped_condition",
        "requires_document_code": None,
    },
}

REFERENCE_DATA = {
    "task_catalog": [
        {"task_code": code, **TASK_CATALOG[code]} for code in TASK_CATALOG
    ],
    "document_codes": [
        "form_i9",
        "form_w4_federal",
        "form_w4_idaho",
        "food_handler_card",
        "photo_id",
    ],
    "document_results": ["verified", "rejected", "expired", "not_presented"],
    "onboarding_statuses": ["onboarding_started", "started", "cancelled"],
    "owner_types": ["hr_operator", "new_hire", "external_verifier"],
    "task_statuses": ["open", "completed", "cancelled"],
    "release_local_statuses": ["acknowledged", "superseded", "withdrawn", "voided"],
    "first_day_outcomes": ["reported", "no_show", "deferred"],
    "cancellation_reason_codes": [
        "offer_withdrawn",
        "placement_voided",
        "no_show",
        "start_deferred",
        "condition_not_applicable",
        "duplicate_record",
        "mis_keyed_placement",
        "mis_keyed_candidate",
    ],
    "event_types": list(EventType.__args__),
}


class _Refuse(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


class StaffRecords:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _error(code: str, message: str, field: Optional[str] = None) -> dict:
        err = {"code": code, "message": message}
        if field is not None:
            err["field"] = field
        return {"error": err}

    def _now_dt(self) -> datetime:
        return self._parse_instant(self.config.current_time, "current_time")

    @staticmethod
    def _parse_instant(value: str, field: str) -> datetime:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be an ISO-8601 date-time string.")
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO-8601 date-time string.") from exc
        if parsed.tzinfo is None:
            raise ValueError(f"{field} must include a timezone offset.")
        return parsed

    @staticmethod
    def _utc_iso(value: datetime) -> str:
        return value.astimezone(timezone.utc).isoformat()

    @staticmethod
    def _parse_date(value: str, field: str) -> date:
        if not isinstance(value, str):
            raise ValueError(f"{field} must be YYYY-MM-DD.")
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{field} must be YYYY-MM-DD.") from exc
        if parsed.isoformat() != value:
            raise ValueError(f"{field} must be YYYY-MM-DD.")
        return parsed

    @staticmethod
    def _parse_hhmm(value: str, field: str) -> time:
        if not isinstance(value, str):
            raise ValueError(f"{field} must be HH:MM.")
        try:
            parsed = datetime.strptime(value, "%H:%M").time()
        except ValueError as exc:
            raise ValueError(f"{field} must be HH:MM (24-hour).") from exc
        return parsed

    def _boise_date_now(self) -> str:
        return self._now_dt().astimezone(BOISE).date().isoformat()

    def _local_time_text(self, instant: str) -> str:
        dt = self._parse_instant(instant, "instant").astimezone(BOISE)
        return dt.strftime("%Y-%m-%d %H:%M %Z")

    @staticmethod
    def _shift_start(shift: str) -> Optional[time]:
        if not isinstance(shift, str):
            return None
        parts = shift.split("-")
        if len(parts) != 2:
            return None
        try:
            return datetime.strptime(parts[0].strip(), "%H:%M").time()
        except ValueError:
            return None

    def _local_datetime_utc(self, date_text: str, hhmm: str) -> str:
        d = self._parse_date(date_text, "date")
        t = self._parse_hhmm(hhmm, "local_time")
        return self._utc_iso(datetime.combine(d, t, tzinfo=BOISE))

    @staticmethod
    def _add_business_days(start: date, days: int) -> date:
        current = start
        added = 0
        while added < days:
            current = current + timedelta(days=1)
            if current.weekday() < 5:
                added += 1
        return current

    def _event(
        self,
        event_type: EventType,
        placement_reference: str,
        employee_reference: Optional[str] = None,
        reason: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
        peer_reference: Optional[str] = None,
    ) -> OnboardingEvent:
        seq = self.config.event_seq
        while True:
            seq += 1
            ref = f"EVT-{seq:06d}"
            if ref not in self.config.events:
                break
        self.config.event_seq = seq
        at = self._utc_iso(self._now_dt())
        event = OnboardingEvent(
            event_reference=ref,
            employee_reference=employee_reference,
            placement_reference=placement_reference,
            event_type=event_type,
            at=at,
            local_time=self._local_time_text(at),
            actor=self.config.operator_name,
            reason=reason,
            changed_fields=changed_fields or [],
            peer_reference=peer_reference,
        )
        self.config.events[ref] = event
        return event

    def _receipts_for_placement(self, placement_reference: str) -> List[PlacementReleaseReceipt]:
        return [
            r
            for r in self.config.placement_releases.values()
            if r.placement_reference == placement_reference and r.local_status != "voided"
        ]

    def _current_receipt(self, placement_reference: str) -> Optional[PlacementReleaseReceipt]:
        for receipt in self._receipts_for_placement(placement_reference):
            if receipt.is_current:
                return receipt
        return None

    def _employee_for_placement(self, placement_reference: str) -> Optional[EmployeeRecord]:
        for employee in self.config.employees.values():
            if employee.placement_reference == placement_reference:
                return employee
        return None

    def _tasks_for_employee(self, employee_reference: str) -> List[OnboardingTask]:
        return [
            t for t in self.config.tasks.values() if t.employee_reference == employee_reference
        ]

    def _checks_for_employee(self, employee_reference: str) -> List[DocumentCheck]:
        return [
            c for c in self.config.checks.values() if c.employee_reference == employee_reference
        ]

    def _open_task_count(self, employee_reference: str) -> int:
        return sum(1 for t in self._tasks_for_employee(employee_reference) if t.status == "open")

    def _new_employee_reference(self) -> str:
        while True:
            self.config.employee_seq += 1
            ref = f"EMP-{self.config.employee_seq}"
            if ref not in self.config.employees:
                return ref

    def _new_task_reference(self, employee_reference: str) -> str:
        suffix = employee_reference.split("-")[-1]
        highest = 0
        for ref in self.config.tasks:
            if ref.startswith(f"TSK-{suffix}-"):
                try:
                    highest = max(highest, int(ref.rsplit("-", 1)[1]))
                except (ValueError, IndexError):
                    pass
        n = highest + 1
        while f"TSK-{suffix}-{n:02d}" in self.config.tasks:
            n += 1
        return f"TSK-{suffix}-{n:02d}"

    def _new_check_reference(self, employee_reference: str) -> str:
        suffix = employee_reference.split("-")[-1]
        highest = 0
        for ref in self.config.checks:
            if ref.startswith(f"CHK-{suffix}-"):
                try:
                    highest = max(highest, int(ref.rsplit("-", 1)[1]))
                except (ValueError, IndexError):
                    pass
        n = highest + 1
        while f"CHK-{suffix}-{n:02d}" in self.config.checks:
            n += 1
        return f"CHK-{suffix}-{n:02d}"

    def _derive_due(self, task_code: TaskCode, start_date: str) -> Optional[str]:
        start = self._parse_date(start_date, "start_date")
        if task_code in ("ORIENTATION", "I9_SECTION1"):
            return start.isoformat()
        if task_code in (
            "FOOD_HANDLER_VERIFY",
            "W4_FEDERAL",
            "W4_IDAHO",
            "EMERGENCY_CONTACT",
        ):
            return start.isoformat()
        if task_code == "I9_SECTION2":
            return self._add_business_days(start, 3).isoformat()
        return None

    def _validate_due_for_code(self, task_code: TaskCode, due_text: str, start_date: str) -> Optional[str]:
        try:
            due = self._parse_date(due_text, "due_date")
        except ValueError as exc:
            return str(exc)
        start = self._parse_date(start_date, "start_date")
        if task_code in ("ORIENTATION", "I9_SECTION1"):
            if due != start:
                return f"{task_code} must be due on the start date {start_date}."
        elif task_code in (
            "FOOD_HANDLER_VERIFY",
            "W4_FEDERAL",
            "W4_IDAHO",
            "EMERGENCY_CONTACT",
        ):
            if due > start:
                return f"{task_code} must be due on or before the start date {start_date}."
        elif task_code == "I9_SECTION2":
            end = self._add_business_days(start, 3)
            if due < start or due > end:
                return (
                    f"I9_SECTION2 for start_date {start_date} must be due on or before "
                    f"{end.isoformat()}."
                )
        return None

    def _validate_scheduled(self, scheduled_at: str, due_date: Optional[str], shift: str) -> Optional[str]:
        if due_date is None:
            return "scheduled_at requires a due_date."
        try:
            dt = self._parse_instant(scheduled_at, "scheduled_at").astimezone(BOISE)
            due = self._parse_date(due_date, "due_date")
        except ValueError as exc:
            return str(exc)
        if dt.date() != due:
            return f"scheduled_at must fall on due_date {due_date} in America/Boise."
        if dt.time() < time(8, 0) or dt.time() > time(17, 0):
            return "scheduled_at must fall inside 08:00-17:00 America/Boise."
        start = self._shift_start(shift)
        if start is not None and dt.time() >= start:
            return "scheduled_at must be before the shift start."
        return None

    def _add_task(
        self,
        record: EmployeeRecord,
        task_code: TaskCode,
        title: str,
        owner_type: OwnerType,
        due_date: Optional[str],
        scheduled_at: Optional[str],
        due_rule: str,
        requires_document_code: Optional[DocumentCode],
        location_detail: Optional[str],
        reason: Optional[str] = None,
    ) -> OnboardingTask:
        ref = self._new_task_reference(record.employee_reference)
        now = self._utc_iso(self._now_dt())
        task = OnboardingTask(
            task_reference=ref,
            employee_reference=record.employee_reference,
            task_code=task_code,
            title=title,
            owner_type=owner_type,
            due_date=due_date,
            scheduled_at=scheduled_at,
            due_rule=due_rule,
            requires_document_code=requires_document_code,
            location_detail=location_detail,
            status="open",
            derived_from_release_version=record.release_version,
            created_at=now,
        )
        self.config.tasks[ref] = task
        self._event(
            "task_scheduled",
            record.placement_reference,
            record.employee_reference,
            reason,
            ["task_reference", "task_code"],
            record.current_release_reference,
        )
        return task

    def _cancel_open_tasks(self, record: EmployeeRecord, reason_code: str, note: str) -> List[str]:
        cancelled: List[str] = []
        now = self._utc_iso(self._now_dt())
        for task in self._tasks_for_employee(record.employee_reference):
            if task.status != "open":
                continue
            task.status = "cancelled"
            task.cancellation = TaskCancellation(
                reason_code=reason_code, note=note, cancelled_at=now
            )
            self._event(
                "task_cancelled",
                record.placement_reference,
                record.employee_reference,
                reason_code,
                ["status"],
                task.task_reference,
            )
            cancelled.append(task.task_reference)
        self._refresh_completion(record)
        return cancelled

    def _refresh_completion(self, record: EmployeeRecord) -> None:
        if record.onboarding_status == "cancelled":
            record.completion = None
            return
        tasks = self._tasks_for_employee(record.employee_reference)
        active = [t for t in tasks if t.status != "cancelled"]
        if active and all(t.status == "completed" for t in active):
            if record.completion is None:
                record.completion = Completion(checks_complete_at=self._utc_iso(self._now_dt()))
                self._event(
                    "checks_completed",
                    record.placement_reference,
                    record.employee_reference,
                    None,
                    ["completion"],
                    record.current_release_reference,
                )
        elif record.completion is not None:
            record.completion = None

    def _latest_check(self, task_reference: str, document_code: Optional[str]) -> Optional[DocumentCheck]:
        checks = [
            c
            for c in self.config.checks.values()
            if c.task_reference == task_reference
            and (document_code is None or c.document_code == document_code)
        ]
        if not checks:
            return None
        return sorted(
            checks,
            key=lambda c: (self._parse_instant(c.checked_at, "checked_at"), c.check_reference),
        )[-1]

    # ------------------------------------------------------------- serializers
    @staticmethod
    def _task_dict(task: OnboardingTask) -> dict:
        return task.model_dump()

    @staticmethod
    def _check_dict(check: DocumentCheck) -> dict:
        return check.model_dump()

    @staticmethod
    def _event_dict(event: OnboardingEvent) -> dict:
        return event.model_dump()

    def _employee_dict(self, record: EmployeeRecord) -> dict:
        data = record.model_dump()
        tasks = sorted(
            self._tasks_for_employee(record.employee_reference),
            key=lambda t: (len(t.task_reference), t.task_reference),
        )
        checks = sorted(
            self._checks_for_employee(record.employee_reference),
            key=lambda c: (len(c.check_reference), c.check_reference),
        )
        data["tasks"] = [self._task_dict(t) for t in tasks]
        data["document_checks"] = [self._check_dict(c) for c in checks]
        data["open_task_count"] = self._open_task_count(record.employee_reference)
        return data

    def _employee_summary(self, record: EmployeeRecord) -> dict:
        tasks = self._tasks_for_employee(record.employee_reference)
        return {
            "employee_reference": record.employee_reference,
            "placement_reference": record.placement_reference,
            "candidate_reference": record.candidate_reference,
            "employer_name": record.employer_name,
            "legal_name": record.legal_name,
            "start_date": record.start_date,
            "shift": record.shift,
            "onboarding_status": record.onboarding_status,
            "status_changed_at": record.status_changed_at,
            "open_task_count": sum(1 for t in tasks if t.status == "open"),
            "cancelled_task_count": sum(1 for t in tasks if t.status == "cancelled"),
            "cancelled_reason": record.cancellation.reason_code if record.cancellation else None,
        }

    # --------------------------------------------------------- input validation
    @staticmethod
    def _require_str(value, field: str, required: bool = True) -> Optional[str]:
        if value is None:
            if required:
                raise _Refuse("invalid_request", f"{field} is required.", field)
            return None
        if not isinstance(value, str):
            raise _Refuse("invalid_request", f"{field} must be a string.", field)
        return value

    @staticmethod
    def _require_int(value, field: str, required: bool = True) -> Optional[int]:
        if value is None:
            if required:
                raise _Refuse("invalid_request", f"{field} is required.", field)
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refuse("invalid_request", f"{field} must be an integer.", field)
        return value

    @staticmethod
    def _require_number(value, field: str, required: bool = True) -> Optional[float]:
        if value is None:
            if required:
                raise _Refuse("invalid_request", f"{field} is required.", field)
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _Refuse("invalid_request", f"{field} must be a number.", field)
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            raise _Refuse("invalid_request", f"{field} must be a finite number.", field)
        return number

    @staticmethod
    def _require_str_list(value, field: str, required: bool = True) -> Optional[List[str]]:
        if value is None:
            if required:
                raise _Refuse("invalid_request", f"{field} is required.", field)
            return None
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise _Refuse("invalid_request", f"{field} must be a list of strings.", field)
        return list(value)

    def _require_date(self, value, field: str, required: bool = True) -> Optional[str]:
        text = self._require_str(value, field, required)
        if text is None:
            return None
        try:
            self._parse_date(text, field)
        except ValueError as exc:
            raise _Refuse("invalid_request", str(exc), field) from exc
        return text

    def _require_instant(self, value, field: str, required: bool = True) -> Optional[datetime]:
        text = self._require_str(value, field, required)
        if text is None:
            return None
        try:
            return self._parse_instant(text, field)
        except ValueError as exc:
            raise _Refuse("invalid_request", str(exc), field) from exc

    def _receipts_sorted(self, placement_reference: str) -> List[PlacementReleaseReceipt]:
        return sorted(
            self._receipts_for_placement(placement_reference),
            key=lambda r: (r.version, r.released_at, r.release_reference),
        )

    def _notices_for_placement(self, placement_reference: str) -> List[WithdrawalNoticeReceipt]:
        return sorted(
            [
                n
                for n in self.config.withdrawals.values()
                if n.placement_reference == placement_reference
            ],
            key=lambda n: (n.noticed_at, n.withdrawal_reference),
        )

    # --------------------------------------------------------------- first tool
    @tool
    def get_reference_data(self) -> dict:
        """Return every closed catalog used by StaffRecords.

        Returns the task catalog with due rules, document codes and results, onboarding
        statuses, owner types, task statuses, release statuses, first-day outcomes,
        cancellation reason codes and event types.
        """
        return REFERENCE_DATA

    @tool
    def list_placement_releases(
        self,
        placement_reference: Optional[str] = None,
        candidate_reference: Optional[str] = None,
        employer_name: Optional[str] = None,
        local_status: Optional[ReleaseLocalStatus] = None,
        start_date_from: Optional[str] = None,
        start_date_to: Optional[str] = None,
    ) -> dict:
        """List recorded PlacementDesk handoffs, one bundle per placement.

        Args:
            placement_reference: Placement case id, e.g. PLC-903; omit to search all.
            candidate_reference: Peer candidate id carried on the release; omit to ignore.
            employer_name: Exact employer name, e.g. Cedar Bench Kitchen.
            local_status: Filter on the placement's latest receipt: acknowledged,
                superseded, withdrawn or voided.
            start_date_from: Inclusive earliest start_date (YYYY-MM-DD) on the current release.
            start_date_to: Inclusive latest start_date (YYYY-MM-DD) on the current release.

        Returns:
            count plus placements, each with every received version, its withdrawal notices
            and the linked employee summary (employee_reference, onboarding_status).
        """
        try:
            self._require_str(placement_reference, "placement_reference", False)
            self._require_str(candidate_reference, "candidate_reference", False)
            self._require_str(employer_name, "employer_name", False)
            if local_status is not None and local_status not in REFERENCE_DATA["release_local_statuses"]:
                raise _Refuse(
                    "invalid_request",
                    "local_status must be one of acknowledged, superseded, withdrawn, voided.",
                    "local_status",
                )
            if start_date_from is not None:
                self._require_date(start_date_from, "start_date_from")
            if start_date_to is not None:
                self._require_date(start_date_to, "start_date_to")

            groups: Dict[str, List[PlacementReleaseReceipt]] = {}
            for receipt in self.config.placement_releases.values():
                groups.setdefault(receipt.placement_reference, []).append(receipt)

            placements: List[dict] = []
            for pref in sorted(groups):
                receipts = sorted(
                    groups[pref],
                    key=lambda r: (r.version, r.released_at, r.release_reference),
                )
                live = [r for r in receipts if r.local_status != "voided"]
                current = next((r for r in live if r.is_current), None)
                latest = current or (live[-1] if live else receipts[-1])
                if placement_reference is not None and pref != placement_reference:
                    continue
                if candidate_reference is not None and latest.candidate_reference != candidate_reference:
                    continue
                if employer_name is not None and latest.employer_name != employer_name:
                    continue
                if local_status is not None and latest.local_status != local_status:
                    continue
                if start_date_from is not None and latest.start_date < start_date_from:
                    continue
                if start_date_to is not None and latest.start_date > start_date_to:
                    continue
                record = self._employee_for_placement(pref)
                placements.append(
                    {
                        "placement_reference": pref,
                        "current_release_reference": current.release_reference if current else None,
                        "latest_local_status": latest.local_status,
                        "versions": [r.model_dump() for r in receipts],
                        "withdrawal_notices": [n.model_dump() for n in self._notices_for_placement(pref)],
                        "employee": (
                            {
                                "employee_reference": record.employee_reference,
                                "onboarding_status": record.onboarding_status,
                                "cancelled_reason": (
                                    record.cancellation.reason_code if record.cancellation else None
                                ),
                            }
                            if record
                            else None
                        ),
                    }
                )
            return {"count": len(placements), "placements": placements}
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def get_onboarding_status(self, placement_reference: str) -> dict:
        """Read the peer-facing onboarding status for one placement.

        Args:
            placement_reference: Placement to report on, e.g. PLC-903.

        Returns:
            employee_reference, onboarding_status (or no_employee_record before a record
            exists), status_changed_at, open_task_count, cancelled_reason and
            cancelled_effective_on; unknown_record when the placement was never recorded.
        """
        try:
            pref = self._require_str(placement_reference, "placement_reference")
            receipts = self._receipts_sorted(pref)
            if not receipts:
                raise _Refuse(
                    "unknown_record",
                    f"No placement {pref} has been recorded in StaffRecords.",
                    "placement_reference",
                )
            current = next((r for r in receipts if r.is_current), None)
            latest_status = current.local_status if current else receipts[-1].local_status
            record = self._employee_for_placement(pref)
            if record is None:
                return {
                    "placement_reference": pref,
                    "employee_reference": None,
                    "onboarding_status": "no_employee_record",
                    "status_changed_at": None,
                    "open_task_count": 0,
                    "cancelled_reason": None,
                    "cancelled_effective_on": None,
                    "latest_release_status": latest_status,
                }
            cancellation = record.cancellation
            return {
                "placement_reference": pref,
                "employee_reference": record.employee_reference,
                "onboarding_status": record.onboarding_status,
                "status_changed_at": record.status_changed_at,
                "open_task_count": self._open_task_count(record.employee_reference),
                "cancelled_reason": cancellation.reason_code if cancellation else None,
                "cancelled_effective_on": cancellation.effective_on if cancellation else None,
                "latest_release_status": latest_status,
            }
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def list_employee_records(
        self,
        employer_name: Optional[str] = None,
        onboarding_status: Optional[OnboardingStatus] = None,
        start_date_from: Optional[str] = None,
        start_date_to: Optional[str] = None,
        candidate_reference: Optional[str] = None,
        placement_reference: Optional[str] = None,
    ) -> dict:
        """List employee records by employer, status, start-date window or case ids.

        Args:
            employer_name: Exact employer name, e.g. Cedar Bench Kitchen.
            onboarding_status: onboarding_started, started or cancelled.
            start_date_from: Inclusive earliest start_date (YYYY-MM-DD, America/Boise).
            start_date_to: Inclusive latest start_date (YYYY-MM-DD, America/Boise).
            candidate_reference: Peer candidate id, e.g. CAND-88.
            placement_reference: Placement id, e.g. PLC-903.

        Returns:
            count plus summary rows sorted by start_date (employee_reference,
            onboarding_status, open_task_count, cancelled_reason); empty array when none match.
        """
        try:
            self._require_str(employer_name, "employer_name", False)
            self._require_str(candidate_reference, "candidate_reference", False)
            self._require_str(placement_reference, "placement_reference", False)
            if onboarding_status is not None and onboarding_status not in REFERENCE_DATA["onboarding_statuses"]:
                raise _Refuse(
                    "invalid_request",
                    "onboarding_status must be one of onboarding_started, started, cancelled.",
                    "onboarding_status",
                )
            if start_date_from is not None:
                self._require_date(start_date_from, "start_date_from")
            if start_date_to is not None:
                self._require_date(start_date_to, "start_date_to")

            rows: List[dict] = []
            for record in sorted(
                self.config.employees.values(),
                key=lambda e: (e.start_date, e.employee_reference),
            ):
                if employer_name is not None and record.employer_name != employer_name:
                    continue
                if onboarding_status is not None and record.onboarding_status != onboarding_status:
                    continue
                if candidate_reference is not None and record.candidate_reference != candidate_reference:
                    continue
                if placement_reference is not None and record.placement_reference != placement_reference:
                    continue
                if start_date_from is not None and record.start_date < start_date_from:
                    continue
                if start_date_to is not None and record.start_date > start_date_to:
                    continue
                rows.append(self._employee_summary(record))
            return {"count": len(rows), "records": rows}
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def get_employee_record(self, employee_reference: str) -> dict:
        """Read one employee record in full with tasks, checks and cancellation.

        Args:
            employee_reference: Record to read, e.g. EMP-4416.

        Returns:
            The record with mirrored placement terms, onboarding_status, first_day,
            cancellation, completion, every task (open, completed and cancelled),
            document_checks and open_task_count; unknown_record when absent.
        """
        try:
            ref = self._require_str(employee_reference, "employee_reference")
            record = self.config.employees.get(ref)
            if record is None:
                raise _Refuse("unknown_record", f"No employee record {ref}.", "employee_reference")
            return self._employee_dict(record)
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def list_onboarding_events(
        self,
        employee_reference: Optional[str] = None,
        placement_reference: Optional[str] = None,
        event_type: Optional[EventType] = None,
        date_from: Optional[DateTimeStr] = None,
        date_to: Optional[DateTimeStr] = None,
    ) -> dict:
        """Read the append-only onboarding event trail, newest first.

        Args:
            employee_reference: Record whose trail to read, e.g. EMP-4416.
            placement_reference: Placement whose trail to read, including pre-record events.
            event_type: One catalogued event type, e.g. withdrawal_recorded; omit for all.
            date_from: Inclusive earliest event instant, ISO-8601.
            date_to: Inclusive latest event instant, ISO-8601.

        Returns:
            count plus events sorted newest first, each with event_type, at, local_time,
            actor, reason, changed_fields and peer_reference.
        """
        try:
            self._require_str(employee_reference, "employee_reference", False)
            self._require_str(placement_reference, "placement_reference", False)
            if event_type is not None and event_type not in REFERENCE_DATA["event_types"]:
                raise _Refuse(
                    "invalid_request",
                    "event_type must be a catalogued event type.",
                    "event_type",
                )
            from_dt = self._require_instant(date_from, "date_from", False)
            to_dt = self._require_instant(date_to, "date_to", False)

            rows: List[OnboardingEvent] = []
            for event in self.config.events.values():
                if employee_reference is not None and event.employee_reference != employee_reference:
                    continue
                if placement_reference is not None and event.placement_reference != placement_reference:
                    continue
                if event_type is not None and event.event_type != event_type:
                    continue
                moment = self._parse_instant(event.at, "at")
                if from_dt is not None and moment < from_dt:
                    continue
                if to_dt is not None and moment > to_dt:
                    continue
                rows.append(event)
            rows.sort(key=lambda e: (self._parse_instant(e.at, "at"), e.event_reference), reverse=True)
            return {"count": len(rows), "events": [self._event_dict(e) for e in rows]}
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    # --------------------------------------------------------------- releases
    def _validate_release_payload(
        self,
        released_at,
        currency,
        pay_unit,
        status,
        pre_start_conditions,
        start_date,
        pay_rate,
        employer_name,
        candidate_reference,
        shift,
    ) -> dict:
        released = self._require_instant(released_at, "released_at")
        if released > self._now_dt():
            raise _Refuse(
                "future_dated",
                f"released_at {released_at} is later than the current time.",
                "released_at",
            )
        cur = self._require_str(currency, "currency")
        if cur != "USD":
            raise _Refuse("invalid_request", "currency must be USD.", "currency")
        unit = self._require_str(pay_unit, "pay_unit")
        if unit not in ("hour", "year"):
            raise _Refuse("invalid_request", "pay_unit must be hour or year.", "pay_unit")
        st = self._require_str(status, "status")
        if st not in ("active", "voided"):
            raise _Refuse("invalid_request", "status must be active or voided.", "status")
        conditions = self._require_str_list(pre_start_conditions, "pre_start_conditions") or []
        deduped: List[str] = []
        for code in conditions:
            if code not in deduped:
                deduped.append(code)
        start = self._require_date(start_date, "start_date")
        rate = self._require_number(pay_rate, "pay_rate")
        if rate is None or rate <= 0:
            raise _Refuse("invalid_request", "pay_rate must be greater than zero.", "pay_rate")
        employer = self._require_str(employer_name, "employer_name")
        candidate = self._require_str(candidate_reference, "candidate_reference")
        shift_text = self._require_str(shift, "shift")
        return {
            "released_at": released,
            "currency": cur,
            "pay_unit": unit,
            "status": st,
            "pre_start_conditions": deduped,
            "start_date": start,
            "pay_rate": rate,
            "employer_name": employer,
            "candidate_reference": candidate,
            "shift": shift_text,
            "unmapped": [c for c in deduped if c != "food_handler_card"],
        }

    @staticmethod
    def _receipt_view(receipt: PlacementReleaseReceipt) -> dict:
        return receipt.model_dump()

    @tool
    def record_placement_release(
        self,
        release_reference: str,
        placement_reference: str,
        version: int,
        released_at: DateTimeStr,
        candidate_reference: str,
        employer_name: str,
        start_date: str,
        pay_rate: float,
        pay_unit: Literal["hour", "year"],
        currency: Literal["USD"],
        shift: str,
        pre_start_conditions: List[str],
        status: Literal["active", "voided"],
        supersedes_release_reference: Optional[str] = None,
        change_reason: Optional[str] = None,
    ) -> dict:
        """Record PlacementDesk's first release for a placement and acknowledge it.

        Args:
            release_reference: Peer release id, e.g. REL-903-V1; reusable once voided.
            placement_reference: Peer placement id, e.g. PLC-903; the key for later reads.
            version: Peer version number, 1 for a first release.
            released_at: ISO-8601 UTC instant the peer released it; not in the future.
            candidate_reference: Peer candidate id, e.g. CAND-88.
            employer_name: Employer name as stated by the peer, e.g. Cedar Bench Kitchen.
            start_date: Employment start date YYYY-MM-DD in America/Boise, e.g. 2026-08-17.
            pay_rate: Decimal pay amount per pay_unit, e.g. 22.5.
            pay_unit: hour or year.
            currency: USD.
            shift: Shift text, e.g. 15:00-23:00.
            pre_start_conditions: Peer condition codes, e.g. ["food_handler_card"].
            status: Peer placement status: active or voided.
            supersedes_release_reference: Must be omitted for a first release.
            change_reason: Peer reason for a later version; not used for a first release.

        Returns:
            The stored receipt (release_reference, version, local_status acknowledged,
            is_current true, unmapped_condition_codes, employee_reference null) ready for
            create_employee_record; duplicate_release or future_dated on refusal.
        """
        try:
            release_ref = self._require_str(release_reference, "release_reference")
            placement_ref = self._require_str(placement_reference, "placement_reference")
            ver = self._require_int(version, "version")
            if ver < 1:
                raise _Refuse("invalid_request", "version must be 1 or greater.", "version")
            self._require_str(supersedes_release_reference, "supersedes_release_reference", False)
            self._require_str(change_reason, "change_reason", False)
            payload = self._validate_release_payload(
                released_at,
                currency,
                pay_unit,
                status,
                pre_start_conditions,
                start_date,
                pay_rate,
                employer_name,
                candidate_reference,
                shift,
            )
            existing = self.config.placement_releases.get(release_ref)
            if existing is not None and existing.local_status != "voided":
                raise _Refuse(
                    "duplicate_release",
                    f"Release {release_ref} is already recorded for placement "
                    f"{existing.placement_reference}.",
                    "release_reference",
                )
            live = self._receipts_for_placement(placement_ref)
            if live:
                raise _Refuse(
                    "release_exists",
                    f"Placement {placement_ref} already has release {live[0].release_reference} "
                    "recorded; use record_superseding_release for a later version.",
                    "placement_reference",
                )
            receipt = PlacementReleaseReceipt(
                release_reference=release_ref,
                placement_reference=placement_ref,
                version=ver,
                released_at=self._utc_iso(payload["released_at"]),
                supersedes_release_reference=supersedes_release_reference,
                change_reason=change_reason,
                candidate_reference=payload["candidate_reference"],
                employer_name=payload["employer_name"],
                start_date=payload["start_date"],
                pay_rate=payload["pay_rate"],
                pay_unit=payload["pay_unit"],
                currency=payload["currency"],
                shift=payload["shift"],
                pre_start_conditions=payload["pre_start_conditions"],
                status=payload["status"],
                acknowledged_by_staff_records=True,
                received_at=self._utc_iso(self._now_dt()),
                local_status="acknowledged",
                is_current=True,
                employee_reference=None,
                unmapped_condition_codes=payload["unmapped"],
            )
            self.config.placement_releases[release_ref] = receipt
            self._event(
                "release_recorded",
                placement_ref,
                None,
                change_reason,
                ["local_status"],
                release_ref,
            )
            return self._receipt_view(receipt)
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def record_superseding_release(
        self,
        release_reference: str,
        placement_reference: str,
        version: int,
        released_at: DateTimeStr,
        supersedes_release_reference: str,
        change_reason: str,
        candidate_reference: str,
        employer_name: str,
        start_date: str,
        pay_rate: float,
        pay_unit: Literal["hour", "year"],
        currency: Literal["USD"],
        shift: str,
        pre_start_conditions: List[str],
        status: Literal["active", "voided"],
    ) -> dict:
        """Record a later PlacementDesk release version and refresh mirrored terms.

        Args:
            release_reference: New peer release id, e.g. REL-903-V2.
            placement_reference: Placement already received, e.g. PLC-903.
            version: Peer version number strictly greater than the version held.
            released_at: ISO-8601 UTC instant the peer released it; not in the future.
            supersedes_release_reference: Must equal the placement's current release id.
            change_reason: Peer reason, e.g. start_date_change.
            candidate_reference: Peer candidate id on the new version.
            employer_name: Employer name on the new version.
            start_date: Start date on the new version, YYYY-MM-DD America/Boise.
            pay_rate: Pay amount per pay_unit on the new version.
            pay_unit: hour or year.
            currency: USD.
            shift: Shift text, e.g. 15:00-23:00.
            pre_start_conditions: Condition codes on the new version.
            status: Peer status on the new version: active or voided.

        Returns:
            release (new current receipt), superseded_release_reference, rescheduled_tasks
            (task_reference, task_code, previous_due_date, due_date) and employee_record
            summary when a record exists.
        """
        try:
            release_ref = self._require_str(release_reference, "release_reference")
            placement_ref = self._require_str(placement_reference, "placement_reference")
            ver = self._require_int(version, "version")
            supersedes = self._require_str(
                supersedes_release_reference, "supersedes_release_reference"
            )
            reason = self._require_str(change_reason, "change_reason")
            payload = self._validate_release_payload(
                released_at,
                currency,
                pay_unit,
                status,
                pre_start_conditions,
                start_date,
                pay_rate,
                employer_name,
                candidate_reference,
                shift,
            )
            existing = self.config.placement_releases.get(release_ref)
            if existing is not None and existing.local_status != "voided":
                raise _Refuse(
                    "duplicate_release",
                    f"Release {release_ref} is already recorded.",
                    "release_reference",
                )
            live = self._receipts_for_placement(placement_ref)
            if not live:
                raise _Refuse(
                    "unknown_record",
                    f"No release has been recorded for placement {placement_ref}; use "
                    "record_placement_release for the first version.",
                    "placement_reference",
                )
            current = next((r for r in live if r.is_current), None)
            if current is None or current.local_status != "acknowledged":
                raise _Refuse(
                    "release_terminal",
                    f"Placement {placement_ref} is terminal ({current.local_status if current else 'none'}); "
                    "a re-offer must arrive as a new placement_reference.",
                    "placement_reference",
                )
            if current.release_reference != supersedes:
                raise _Refuse(
                    "invalid_supersession",
                    f"Release {supersedes} is not the current release "
                    f"{current.release_reference} for {placement_ref}.",
                    "supersedes_release_reference",
                )
            if ver <= current.version:
                raise _Refuse(
                    "stale_version",
                    f"Version {ver} is not newer than the version already recorded for "
                    f"{placement_ref} ({current.version}).",
                    "version",
                )
            record = self._employee_for_placement(placement_ref)
            if record is not None and record.onboarding_status == "cancelled":
                raise _Refuse(
                    "record_cancelled",
                    f"Employee record {record.employee_reference} is cancelled; a new version "
                    "cannot revive it.",
                    "placement_reference",
                )
            previous_unmapped = list(current.unmapped_condition_codes)
            receipt = PlacementReleaseReceipt(
                release_reference=release_ref,
                placement_reference=placement_ref,
                version=ver,
                released_at=self._utc_iso(payload["released_at"]),
                supersedes_release_reference=supersedes,
                change_reason=reason,
                candidate_reference=payload["candidate_reference"],
                employer_name=payload["employer_name"],
                start_date=payload["start_date"],
                pay_rate=payload["pay_rate"],
                pay_unit=payload["pay_unit"],
                currency=payload["currency"],
                shift=payload["shift"],
                pre_start_conditions=payload["pre_start_conditions"],
                status=payload["status"],
                acknowledged_by_staff_records=True,
                received_at=self._utc_iso(self._now_dt()),
                local_status="acknowledged",
                is_current=True,
                employee_reference=record.employee_reference if record else None,
                unmapped_condition_codes=payload["unmapped"],
            )
            current.local_status = "superseded"
            current.is_current = False
            self.config.placement_releases[release_ref] = receipt
            self._event(
                "release_superseded",
                placement_ref,
                record.employee_reference if record else None,
                reason,
                ["local_status", "is_current"],
                supersedes,
            )
            self._event(
                "release_recorded",
                placement_ref,
                record.employee_reference if record else None,
                reason,
                ["version", "start_date"],
                release_ref,
            )
            rescheduled: List[dict] = []
            if record is not None:
                record.current_release_reference = release_ref
                record.release_version = ver
                record.candidate_reference = receipt.candidate_reference
                record.employer_name = receipt.employer_name
                record.start_date = receipt.start_date
                record.pay_rate = receipt.pay_rate
                record.pay_unit = receipt.pay_unit
                record.currency = receipt.currency
                record.shift = receipt.shift
                record.pre_start_conditions = list(receipt.pre_start_conditions)
                record.unmapped_condition_codes = list(receipt.unmapped_condition_codes)
                for task in self._tasks_for_employee(record.employee_reference):
                    if task.status != "open":
                        continue
                    if task.due_rule == "unmapped_condition":
                        continue
                    new_due = self._derive_due(task.task_code, record.start_date)
                    previous_due = task.due_date
                    if new_due is not None and new_due != previous_due:
                        task.due_date = new_due
                        task.derived_from_release_version = ver
                        if task.scheduled_at:
                            local = self._parse_instant(task.scheduled_at, "scheduled_at").astimezone(BOISE)
                            task.scheduled_at = self._local_datetime_utc(
                                new_due, local.strftime("%H:%M")
                            )
                        rescheduled.append(
                            {
                                "task_reference": task.task_reference,
                                "task_code": task.task_code,
                                "previous_due_date": previous_due,
                                "due_date": new_due,
                            }
                        )
                for code in receipt.unmapped_condition_codes:
                    if code in previous_unmapped:
                        continue
                    self._add_task(
                        record,
                        "PRE_START_CONDITION",
                        code,
                        "hr_operator",
                        None,
                        None,
                        "unmapped_condition",
                        None,
                        record.employer_name,
                        "New unmapped pre-start condition on " + release_ref,
                    )
            return {
                "release": self._receipt_view(receipt),
                "superseded_release_reference": supersedes,
                "rescheduled_tasks": rescheduled,
                "employee_record": (
                    {
                        "employee_reference": record.employee_reference,
                        "start_date": record.start_date,
                        "release_version": record.release_version,
                        "onboarding_status": record.onboarding_status,
                    }
                    if record
                    else None
                ),
            }
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def void_placement_receipt(
        self,
        release_reference: str,
        reason_code: Literal["mis_keyed_placement", "mis_keyed_candidate"],
        note: str,
    ) -> dict:
        """Void a mis-keyed release receipt so the reference can be recorded correctly.

        Args:
            release_reference: Receipt to void, e.g. REL-903-V1.
            reason_code: mis_keyed_placement or mis_keyed_candidate.
            note: Short explanation of the mis-key, kept on the receipt and event trail.

        Returns:
            release_reference, placement_reference, local_status voided, is_current false,
            acknowledged_by_staff_records false, the void reason and the linked
            employee_reference. The release id may be recorded again, and voiding a later
            version makes the release it superseded current again so the corrected version
            can be re-recorded; record_exists when a live record blocks the void.
        """
        try:
            ref = self._require_str(release_reference, "release_reference")
            if reason_code not in ("mis_keyed_placement", "mis_keyed_candidate"):
                raise _Refuse(
                    "invalid_request",
                    "reason_code must be mis_keyed_placement or mis_keyed_candidate.",
                    "reason_code",
                )
            explanation = self._require_str(note, "note")
            receipt = self.config.placement_releases.get(ref)
            if receipt is None:
                raise _Refuse("unknown_record", f"No release receipt {ref}.", "release_reference")
            if receipt.local_status == "voided":
                raise _Refuse(
                    "already_voided", f"Release {ref} is already voided.", "release_reference"
                )
            record = self._employee_for_placement(receipt.placement_reference)
            if record is not None and record.onboarding_status != "cancelled":
                raise _Refuse(
                    "record_exists",
                    f"Employee record {record.employee_reference} was opened from this release and "
                    "is not cancelled; void is not available.",
                    "release_reference",
                )
            receipt.local_status = "voided"
            receipt.is_current = False
            receipt.acknowledged_by_staff_records = False
            receipt.void_reason_code = reason_code
            receipt.void_note = explanation
            predecessor_ref = receipt.supersedes_release_reference
            if predecessor_ref:
                predecessor = self.config.placement_releases.get(predecessor_ref)
                if (
                    predecessor is not None
                    and predecessor.placement_reference == receipt.placement_reference
                    and predecessor.local_status == "superseded"
                ):
                    predecessor.local_status = "acknowledged"
                    predecessor.is_current = True
            self._event(
                "release_voided",
                receipt.placement_reference,
                record.employee_reference if record else None,
                reason_code,
                ["local_status", "is_current", "acknowledged_by_staff_records"],
                ref,
            )
            return {
                "release_reference": receipt.release_reference,
                "placement_reference": receipt.placement_reference,
                "local_status": receipt.local_status,
                "is_current": receipt.is_current,
                "acknowledged_by_staff_records": receipt.acknowledged_by_staff_records,
                "void_reason_code": receipt.void_reason_code,
                "void_note": receipt.void_note,
                "employee_reference": receipt.employee_reference,
            }
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def record_withdrawal_notice(
        self,
        withdrawal_reference: str,
        placement_reference: str,
        offer_reference: str,
        application_reference: str,
        reason_code: Literal["offer_withdrawn", "placement_voided"],
        withdrawn_by: str,
        withdrawn_on: str,
        effective_on: str,
        noticed_at: DateTimeStr,
        evidence_notice_reference: str,
    ) -> dict:
        """Record PlacementDesk's withdrawal notice and apply its cancellation effect.

        Args:
            withdrawal_reference: Peer notice id, e.g. WDR-903-1; unique per notice.
            placement_reference: Placement the notice retires, e.g. PLC-903.
            offer_reference: Offer the notice retires, e.g. OFF-2071.
            application_reference: Upstream application, e.g. APP-3107.
            reason_code: offer_withdrawn or placement_voided.
            withdrawn_by: Party recorded by PlacementDesk as withdrawing.
            withdrawn_on: Business date the withdrawal took effect, YYYY-MM-DD.
            effective_on: Date from which the placement no longer stands, YYYY-MM-DD.
            noticed_at: ISO-8601 UTC instant the notice was issued; not in the future.
            evidence_notice_reference: Peer document backing the notice.

        Returns:
            withdrawal_notice with action_taken, cancelled_task_references,
            retained_completed_task_references and conflict_flag, plus employee_record
            (employee_reference, onboarding_status, cancelled_reason) when one exists.
        """
        try:
            wref = self._require_str(withdrawal_reference, "withdrawal_reference")
            pref = self._require_str(placement_reference, "placement_reference")
            offer = self._require_str(offer_reference, "offer_reference")
            application = self._require_str(application_reference, "application_reference")
            if reason_code not in ("offer_withdrawn", "placement_voided"):
                raise _Refuse(
                    "invalid_request",
                    "reason_code must be offer_withdrawn or placement_voided.",
                    "reason_code",
                )
            by = self._require_str(withdrawn_by, "withdrawn_by")
            withdrawn_date = self._require_date(withdrawn_on, "withdrawn_on")
            effective_date = self._require_date(effective_on, "effective_on")
            noticed = self._require_instant(noticed_at, "noticed_at")
            evidence = self._require_str(
                evidence_notice_reference, "evidence_notice_reference"
            )
            if wref in self.config.withdrawals:
                raise _Refuse(
                    "duplicate_notice",
                    f"Withdrawal notice {wref} has already been recorded.",
                    "withdrawal_reference",
                )
            if noticed > self._now_dt():
                raise _Refuse(
                    "future_dated",
                    f"noticed_at {noticed_at} is later than the current time.",
                    "noticed_at",
                )
            receipts = self._receipts_for_placement(pref)
            if not receipts:
                raise _Refuse(
                    "unknown_record",
                    f"No release has been recorded for placement {pref}.",
                    "placement_reference",
                )
            record = self._employee_for_placement(pref)
            cancelled_tasks: List[str] = []
            retained: List[str] = []
            conflict = False
            if record is None:
                action = "release_withdrawn_no_record"
            elif record.onboarding_status == "cancelled":
                action = "no_action_already_cancelled"
            elif record.first_day is not None and record.first_day.outcome == "reported":
                action = "recorded_after_start_conflict"
                conflict = True
            else:
                action = "record_cancelled_and_tasks_cancelled"
            now = self._utc_iso(self._now_dt())
            if action == "record_cancelled_and_tasks_cancelled":
                cancelled_tasks = self._cancel_open_tasks(record, reason_code, by)
                retained = sorted(
                    t.task_reference
                    for t in self._tasks_for_employee(record.employee_reference)
                    if t.status == "completed"
                )
                record.onboarding_status = "cancelled"
                record.status_changed_at = now
                record.completion = None
                record.cancellation = Cancellation(
                    reason_code=reason_code,
                    note=f"Withdrawal notice {wref} from {by}.",
                    effective_on=effective_date,
                    withdrawal_reference=wref,
                    cancelled_at=now,
                )
                self._event(
                    "employee_record_cancelled",
                    pref,
                    record.employee_reference,
                    reason_code,
                    ["onboarding_status", "cancellation"],
                    wref,
                )
            elif record is not None:
                retained = sorted(
                    t.task_reference
                    for t in self._tasks_for_employee(record.employee_reference)
                    if t.status == "completed"
                )
            if action != "recorded_after_start_conflict":
                for receipt in receipts:
                    if receipt.local_status == "acknowledged":
                        receipt.local_status = "withdrawn"
            notice = WithdrawalNoticeReceipt(
                withdrawal_reference=wref,
                placement_reference=pref,
                offer_reference=offer,
                application_reference=application,
                reason_code=reason_code,
                withdrawn_by=by,
                withdrawn_on=withdrawn_date,
                effective_on=effective_date,
                noticed_at=self._utc_iso(noticed),
                evidence_notice_reference=evidence,
                received_at=now,
                action_taken=action,
                cancelled_task_references=cancelled_tasks,
                conflict_flag=conflict,
            )
            self.config.withdrawals[wref] = notice
            self._event(
                "withdrawal_recorded",
                pref,
                record.employee_reference if record else None,
                reason_code,
                ["onboarding_status"] if record else ["local_status"],
                wref,
            )
            result: dict = {
                "withdrawal_notice": notice.model_dump(),
                "retained_completed_task_references": retained,
            }
            if record is not None:
                result["employee_record"] = {
                    "employee_reference": record.employee_reference,
                    "onboarding_status": record.onboarding_status,
                    "cancelled_reason": (
                        record.cancellation.reason_code if record.cancellation else None
                    ),
                    "status_changed_at": record.status_changed_at,
                }
            else:
                result["employee_record"] = None
            return result
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)
    # --------------------------------------------------------------- employees
    PLACEMENT_TERM_FIELDS = (
        "pay_rate",
        "pay_unit",
        "currency",
        "shift",
        "start_date",
        "employer_name",
        "pre_start_conditions",
        "candidate_reference",
        "placement_reference",
        "release_version",
        "current_release_reference",
        "unmapped_condition_codes",
    )

    def _plan_entries(self, receipt: PlacementReleaseReceipt) -> List[dict]:
        entries: List[dict] = []
        if "food_handler_card" in receipt.pre_start_conditions:
            entries.append(("FOOD_HANDLER_VERIFY", None))
        for code in (
            "I9_SECTION1",
            "I9_SECTION2",
            "W4_FEDERAL",
            "W4_IDAHO",
            "EMERGENCY_CONTACT",
        ):
            entries.append((code, None))
        plan = []
        for code, _ in entries:
            catalog = TASK_CATALOG[code]
            plan.append(
                {
                    "task_code": code,
                    "title": catalog["title"],
                    "owner_type": catalog["owner_type"],
                    "due_rule": catalog["due_rule"],
                    "requires_document_code": catalog["requires_document_code"],
                    "due_date": self._derive_due(code, receipt.start_date),
                    "scheduled_at": None,
                }
            )
        return plan

    @tool
    def create_employee_record(
        self,
        placement_reference: str,
        legal_name: str,
        contact_email: str,
        contact_phone: str,
        hr_owner: str,
        preferred_name: Optional[str] = None,
        position_title: Optional[str] = None,
        orientation_start_local_time: Optional[str] = "09:00",
        orientation_location: Optional[str] = None,
    ) -> dict:
        """Open the employee record from a current active recorded placement release.

        Args:
            placement_reference: Placement whose current release the record opens from, e.g. PLC-903.
            legal_name: New hire's legal name from their identification; HR-owned.
            contact_email: Work-contact email supplied at onboarding.
            contact_phone: Contact phone supplied at onboarding.
            hr_owner: HR operator accountable for this onboarding.
            preferred_name: Name the hire prefers; omit for null.
            position_title: HR-entered local job label from the hire's paperwork; never derived
                from the release, which carries no job title.
            orientation_start_local_time: HH:MM America/Boise orientation start on the start date;
                defaults to 09:00 and must fall inside 08:00-17:00 and before the shift start.
            orientation_location: Where orientation happens; defaults to the employer name.

        Returns:
            The new employee record (employee_reference, onboarding_status onboarding_started,
            mirrored placement terms) with its generated tasks and open_task_count; refuses
            release_not_received, release_not_current, release_not_active, withdrawal_recorded,
            record_exists or invalid_orientation_time.
        """
        try:
            pref = self._require_str(placement_reference, "placement_reference")
            name = self._require_str(legal_name, "legal_name")
            email = self._require_str(contact_email, "contact_email")
            phone = self._require_str(contact_phone, "contact_phone")
            owner = self._require_str(hr_owner, "hr_owner")
            preferred = self._require_str(preferred_name, "preferred_name", False)
            title = self._require_str(position_title, "position_title", False)
            orientation_hhmm = self._require_str(
                orientation_start_local_time, "orientation_start_local_time", False
            ) or "09:00"
            try:
                self._parse_hhmm(orientation_hhmm, "orientation_start_local_time")
            except ValueError as exc:
                raise _Refuse("invalid_request", str(exc), "orientation_start_local_time") from exc

            live = self._receipts_for_placement(pref)
            if not live:
                raise _Refuse(
                    "release_not_received",
                    f"No release for placement {pref} has been recorded; record the "
                    "PlacementDesk release first.",
                    "placement_reference",
                )
            if self._notices_for_placement(pref):
                raise _Refuse(
                    "withdrawal_recorded",
                    f"A withdrawal notice is recorded for {pref}; no employee record can be opened.",
                    "placement_reference",
                )
            current = next((r for r in live if r.is_current), None)
            if current is None or current.local_status != "acknowledged":
                raise _Refuse(
                    "release_not_current",
                    f"Placement {pref} has no current acknowledged release; the held release is "
                    f"{(current.local_status if current else 'none')}.",
                    "placement_reference",
                )
            if current.status != "active":
                raise _Refuse(
                    "release_not_active",
                    f"Release {current.release_reference} for {pref} is {current.status}; only an "
                    "active placement can open an employee record.",
                    "placement_reference",
                )
            if self._notices_for_placement(pref):
                raise _Refuse(
                    "withdrawal_recorded",
                    f"A withdrawal notice is recorded for {pref}; no employee record can be opened.",
                    "placement_reference",
                )
            if self._employee_for_placement(pref) is not None:
                existing = self._employee_for_placement(pref)
                raise _Refuse(
                    "record_exists",
                    f"Employee record {existing.employee_reference} already exists for {pref}.",
                    "placement_reference",
                )
            start = self._parse_date(current.start_date, "start_date")
            shift_start = self._shift_start(current.shift)
            orientation_time = self._parse_hhmm(
                orientation_hhmm, "orientation_start_local_time"
            )
            if orientation_time < time(8, 0) or orientation_time > time(17, 0):
                raise _Refuse(
                    "invalid_orientation_time",
                    "orientation_start_local_time must fall inside 08:00-17:00 America/Boise.",
                    "orientation_start_local_time",
                )
            if shift_start is not None and orientation_time >= shift_start:
                raise _Refuse(
                    "invalid_orientation_time",
                    f"orientation_start_local_time {orientation_hhmm} must be before the shift "
                    f"start of {current.shift}.",
                    "orientation_start_local_time",
                )
            location = orientation_location or current.employer_name
            location = self._require_str(location, "orientation_location")

            ref = self._new_employee_reference()
            now = self._utc_iso(self._now_dt())
            record = EmployeeRecord(
                employee_reference=ref,
                placement_reference=current.placement_reference,
                current_release_reference=current.release_reference,
                release_version=current.version,
                candidate_reference=current.candidate_reference,
                employer_name=current.employer_name,
                start_date=start.isoformat(),
                pay_rate=current.pay_rate,
                pay_unit=current.pay_unit,
                currency=current.currency,
                shift=current.shift,
                pre_start_conditions=list(current.pre_start_conditions),
                unmapped_condition_codes=list(current.unmapped_condition_codes),
                position_title=title,
                legal_name=name,
                preferred_name=preferred,
                contact_email=email,
                contact_phone=phone,
                emergency_contact=None,
                hr_owner=owner,
                created_at=now,
                onboarding_status="onboarding_started",
                status_changed_at=now,
            )
            self.config.employees[ref] = record
            current.employee_reference = ref
            orientation_slot = self._local_datetime_utc(record.start_date, orientation_hhmm)
            self._add_task(
                record,
                "ORIENTATION",
                TASK_CATALOG["ORIENTATION"]["title"],
                "hr_operator",
                record.start_date,
                orientation_slot,
                TASK_CATALOG["ORIENTATION"]["due_rule"],
                None,
                location,
                "Default onboarding plan",
            )
            for entry in self._plan_entries(current):
                self._add_task(
                    record,
                    entry["task_code"],
                    entry["title"],
                    entry["owner_type"],
                    entry["due_date"],
                    None,
                    entry["due_rule"],
                    entry["requires_document_code"],
                    location,
                    "Default onboarding plan",
                )
            for code in current.unmapped_condition_codes:
                self._add_task(
                    record,
                    "PRE_START_CONDITION",
                    code,
                    "hr_operator",
                    None,
                    None,
                    "unmapped_condition",
                    None,
                    location,
                    "Unmapped pre-start condition " + code,
                )
            self._event(
                "employee_record_created",
                pref,
                ref,
                "Default onboarding plan",
                ["onboarding_status"],
                current.release_reference,
            )
            return self._employee_dict(record)
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def correct_employee_record(
        self,
        employee_reference: str,
        reason: str,
        legal_name: Optional[str] = None,
        preferred_name: Optional[str] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        emergency_contact: Optional[Dict[str, str]] = None,
        hr_owner: Optional[str] = None,
        position_title: Optional[str] = None,
        placement_term_edits: Optional[Dict[str, Union[str, float, List[str]]]] = None,
    ) -> dict:
        """Correct HR-owned identity and contact fields on an employee record.

        Args:
            employee_reference: Record to correct, e.g. EMP-4416.
            reason: Why the correction is made; retained on the event trail.
            legal_name: Replacement legal name; omit to leave unchanged.
            preferred_name: Replacement preferred name; omit to leave unchanged.
            contact_email: Replacement contact email; omit to leave unchanged.
            contact_phone: Replacement contact phone; omit to leave unchanged.
            emergency_contact: Replacement object with name, relationship and phone.
            hr_owner: Replacement accountable HR operator.
            position_title: Replacement HR-entered job label.
            placement_term_edits: Not editable here; supplying pay_rate, pay_unit, currency,
                shift, start_date, employer_name or pre_start_conditions is refused.

        Returns:
            employee_reference, changed_fields, the reason and the updated record summary
            (legal_name, emergency_contact, onboarding_status, start_date, pay_rate, shift);
            terms_not_editable or nothing_to_correct on refusal.
        """
        try:
            ref = self._require_str(employee_reference, "employee_reference")
            why = self._require_str(reason, "reason")
            record = self.config.employees.get(ref)
            if record is None:
                raise _Refuse("unknown_record", f"No employee record {ref}.", "employee_reference")
            if placement_term_edits:
                if not isinstance(placement_term_edits, dict):
                    raise _Refuse(
                        "invalid_request",
                        "placement_term_edits must be an object.",
                        "placement_term_edits",
                    )
                for key in placement_term_edits:
                    if key in self.PLACEMENT_TERM_FIELDS:
                        raise _Refuse(
                            "terms_not_editable",
                            f"{key} is owned by PlacementDesk; record its new release version "
                            "instead of editing the record.",
                            f"placement_term_edits.{key}",
                        )
                raise _Refuse(
                    "terms_not_editable",
                    "placement_term_edits may not be used here; only PlacementDesk changes "
                    "placement terms through a new release version.",
                    "placement_term_edits",
                )

            updates: Dict[str, Union[str, EmergencyContact]] = {}
            if legal_name is not None:
                updates["legal_name"] = self._require_str(legal_name, "legal_name")
            if preferred_name is not None:
                updates["preferred_name"] = self._require_str(preferred_name, "preferred_name")
            if contact_email is not None:
                updates["contact_email"] = self._require_str(contact_email, "contact_email")
            if contact_phone is not None:
                updates["contact_phone"] = self._require_str(contact_phone, "contact_phone")
            if hr_owner is not None:
                updates["hr_owner"] = self._require_str(hr_owner, "hr_owner")
            if position_title is not None:
                updates["position_title"] = self._require_str(position_title, "position_title")
            if emergency_contact is not None:
                if not isinstance(emergency_contact, dict):
                    raise _Refuse(
                        "invalid_request",
                        "emergency_contact must be an object with name, relationship and phone.",
                        "emergency_contact",
                    )
                for key in ("name", "relationship", "phone"):
                    if not isinstance(emergency_contact.get(key), str):
                        raise _Refuse(
                            "invalid_request",
                            f"emergency_contact.{key} must be a string.",
                            f"emergency_contact.{key}",
                        )
                updates["emergency_contact"] = EmergencyContact(**emergency_contact)
            if not updates:
                raise _Refuse(
                    "nothing_to_correct",
                    "Supply at least one HR-owned field to correct.",
                    "employee_reference",
                )
            candidate = record.model_copy(deep=True)
            for key, value in updates.items():
                setattr(candidate, key, value)
            self.config.employees[ref] = candidate
            changed = sorted(updates)
            self._event(
                "employee_record_corrected",
                candidate.placement_reference,
                ref,
                why,
                changed,
                candidate.current_release_reference,
            )
            return {
                "employee_reference": ref,
                "changed_fields": changed,
                "reason": why,
                "employee_record": {
                    "employee_reference": candidate.employee_reference,
                    "legal_name": candidate.legal_name,
                    "preferred_name": candidate.preferred_name,
                    "contact_email": candidate.contact_email,
                    "contact_phone": candidate.contact_phone,
                    "emergency_contact": (
                        candidate.emergency_contact.model_dump()
                        if candidate.emergency_contact
                        else None
                    ),
                    "hr_owner": candidate.hr_owner,
                    "position_title": candidate.position_title,
                    "onboarding_status": candidate.onboarding_status,
                    "start_date": candidate.start_date,
                    "pay_rate": candidate.pay_rate,
                    "shift": candidate.shift,
                },
            }
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def cancel_employee_record(
        self,
        employee_reference: str,
        reason_code: Literal[
            "start_deferred",
            "condition_not_applicable",
            "duplicate_record",
            "mis_keyed_placement",
            "mis_keyed_candidate",
        ],
        note: str,
        effective_on: Optional[str] = None,
    ) -> dict:
        """Cancel onboarding on HR's own grounds, cancelling open tasks but keeping evidence.

        Args:
            employee_reference: Record to cancel, e.g. EMP-4416.
            reason_code: start_deferred, condition_not_applicable, duplicate_record,
                mis_keyed_placement or mis_keyed_candidate.
            note: Explanation retained on the record and every cancelled task.
            effective_on: YYYY-MM-DD date the cancellation takes effect; defaults to the
                current America/Boise date.

        Returns:
            employee_reference, onboarding_status cancelled, status_changed_at, the
            cancellation block, cancelled_task_references and retained_completed_task_references;
            already_cancelled when the record is terminal.
        """
        try:
            ref = self._require_str(employee_reference, "employee_reference")
            allowed = (
                "start_deferred",
                "condition_not_applicable",
                "duplicate_record",
                "mis_keyed_placement",
                "mis_keyed_candidate",
            )
            if reason_code not in allowed:
                raise _Refuse(
                    "invalid_reason",
                    "reason_code must be start_deferred, condition_not_applicable, "
                    "duplicate_record, mis_keyed_placement or mis_keyed_candidate.",
                    "reason_code",
                )
            explanation = self._require_str(note, "note")
            effective = self._require_date(effective_on, "effective_on", False)
            if effective is None:
                effective = self._boise_date_now()
            record = self.config.employees.get(ref)
            if record is None:
                raise _Refuse("unknown_record", f"No employee record {ref}.", "employee_reference")
            if record.onboarding_status == "cancelled":
                existing = record.cancellation.reason_code if record.cancellation else "cancelled"
                raise _Refuse(
                    "already_cancelled",
                    f"Employee record {ref} is already cancelled with reason {existing}.",
                    "employee_reference",
                )
            now = self._utc_iso(self._now_dt())
            cancelled = self._cancel_open_tasks(record, reason_code, explanation)
            retained = sorted(
                t.task_reference
                for t in self._tasks_for_employee(ref)
                if t.status == "completed"
            )
            record.onboarding_status = "cancelled"
            record.status_changed_at = now
            record.completion = None
            record.cancellation = Cancellation(
                reason_code=reason_code,
                note=explanation,
                effective_on=effective,
                withdrawal_reference=None,
                cancelled_at=now,
            )
            self._event(
                "employee_record_cancelled",
                record.placement_reference,
                ref,
                reason_code,
                ["onboarding_status", "cancellation"],
                record.current_release_reference,
            )
            return {
                "employee_reference": ref,
                "onboarding_status": record.onboarding_status,
                "status_changed_at": record.status_changed_at,
                "cancellation": record.cancellation.model_dump(),
                "cancelled_task_references": cancelled,
                "retained_completed_task_references": retained,
            }
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)
    # ------------------------------------------------------------------- tasks
    def _task_by_reference(self, task_reference: str) -> OnboardingTask:
        task = self.config.tasks.get(task_reference)
        if task is None:
            raise _Refuse("unknown_task", f"No onboarding task {task_reference}.", "task_reference")
        return task

    def _record_for_task(self, task: OnboardingTask) -> EmployeeRecord:
        record = self.config.employees.get(task.employee_reference)
        if record is None:
            raise _Refuse(
                "unknown_record",
                f"Task {task.task_reference} cites unknown employee {task.employee_reference}.",
                "task_reference",
            )
        return record

    def _task_public(self, task: OnboardingTask) -> dict:
        return task.model_dump()

    @tool
    def schedule_onboarding_task(
        self,
        employee_reference: str,
        task_code: TaskCode,
        condition_code: Optional[str] = None,
        due_date: Optional[str] = None,
        scheduled_at: Optional[DateTimeStr] = None,
        owner_type: Optional[OwnerType] = None,
        location_detail: Optional[str] = None,
    ) -> dict:
        """Add a dated onboarding obligation from the task catalog or an unmapped condition.

        Args:
            employee_reference: Record the task belongs to, e.g. EMP-4416.
            task_code: ORIENTATION, FOOD_HANDLER_VERIFY, I9_SECTION1, I9_SECTION2, W4_FEDERAL,
                W4_IDAHO, EMERGENCY_CONTACT or PRE_START_CONDITION.
            condition_code: Required only for PRE_START_CONDITION; the unmapped PlacementDesk
                condition code to track verbatim.
            due_date: YYYY-MM-DD America/Boise override; must still satisfy the catalog rule
                against the current start date; omit to use the derived date.
            scheduled_at: ISO-8601 instant of a booked slot; must fall inside 08:00-17:00
                America/Boise on the due date and before the shift start.
            owner_type: hr_operator, new_hire or external_verifier; defaults to the catalog owner.
            location_detail: Where the task happens, e.g. Cedar Bench Kitchen, Boise.

        Returns:
            The created task (task_reference, task_code, due_date, scheduled_at, due_rule,
            requires_document_code, status open); duplicate_task, invalid_due_date or
            record_cancelled on refusal.
        """
        try:
            ref = self._require_str(employee_reference, "employee_reference")
            if task_code not in TASK_CATALOG:
                raise _Refuse(
                    "unknown_task_code",
                    "task_code must be a catalogued task code.",
                    "task_code",
                )
            record = self.config.employees.get(ref)
            if record is None:
                raise _Refuse("unknown_record", f"No employee record {ref}.", "employee_reference")
            if record.onboarding_status == "cancelled":
                raise _Refuse(
                    "record_cancelled",
                    f"Employee record {ref} is cancelled; no new tasks can be scheduled.",
                    "employee_reference",
                )
            catalog = TASK_CATALOG[task_code]
            condition = self._require_str(condition_code, "condition_code", False)
            if task_code == "PRE_START_CONDITION":
                if not condition:
                    raise _Refuse(
                        "invalid_request",
                        "condition_code is required for PRE_START_CONDITION.",
                        "condition_code",
                    )
                title = condition
                derived_due = None
                rule = "unmapped_condition"
            else:
                if condition is not None:
                    raise _Refuse(
                        "invalid_request",
                        "condition_code applies only to PRE_START_CONDITION.",
                        "condition_code",
                    )
                title = catalog["title"]
                derived_due = self._derive_due(task_code, record.start_date)
                rule = catalog["due_rule"]
            for existing in self._tasks_for_employee(ref):
                if existing.status == "cancelled":
                    continue
                if existing.task_code != task_code:
                    continue
                if task_code == "PRE_START_CONDITION" and existing.title != title:
                    continue
                raise _Refuse(
                    "duplicate_task",
                    f"Task {existing.task_reference} already covers {title} on {ref} "
                    f"({existing.status}).",
                    "task_code",
                )
            if due_date is not None:
                final_due = self._require_date(due_date, "due_date")
                if task_code != "PRE_START_CONDITION":
                    problem = self._validate_due_for_code(task_code, final_due, record.start_date)
                    if problem:
                        raise _Refuse("invalid_due_date", problem, "due_date")
            else:
                final_due = derived_due
            owner = self._require_str(owner_type, "owner_type", False) or catalog["owner_type"]
            if owner not in REFERENCE_DATA["owner_types"]:
                raise _Refuse(
                    "invalid_request",
                    "owner_type must be hr_operator, new_hire or external_verifier.",
                    "owner_type",
                )
            location = self._require_str(location_detail, "location_detail", False)
            if scheduled_at is not None:
                slot = self._require_str(scheduled_at, "scheduled_at")
                problem = self._validate_scheduled(slot, final_due, record.shift)
                if problem:
                    raise _Refuse("invalid_scheduled_at", problem, "scheduled_at")
                slot_value = self._utc_iso(self._parse_instant(slot, "scheduled_at"))
            else:
                slot_value = None
            task = self._add_task(
                record,
                task_code,
                title,
                owner,  # type: ignore[arg-type]
                final_due,
                slot_value,
                rule,
                catalog["requires_document_code"],
                location,
                "Scheduled by operator",
            )
            return self._task_public(task)
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def correct_onboarding_task(
        self,
        task_reference: str,
        reason: str,
        due_date: Optional[str] = None,
        scheduled_at: Optional[DateTimeStr] = None,
        owner_type: Optional[OwnerType] = None,
        location_detail: Optional[str] = None,
    ) -> dict:
        """Correct a still-open task's date, slot, owner or location, keeping prior values.

        Args:
            task_reference: Open task to correct, e.g. TSK-4416-01.
            reason: Why the correction is made; retained in the corrections list.
            due_date: Replacement YYYY-MM-DD America/Boise date; must still satisfy the
                task's catalog rule against the record's current start date.
            scheduled_at: Replacement ISO-8601 instant inside 08:00-17:00 America/Boise on
                the due date and before the shift start.
            owner_type: Replacement owner: hr_operator, new_hire or external_verifier.
            location_detail: Replacement location text.

        Returns:
            The updated task (due_date, scheduled_at, owner_type, location_detail,
            corrections) with one correction entry per changed field; task_not_open when the
            task is completed or cancelled.
        """
        try:
            ref = self._require_str(task_reference, "task_reference")
            why = self._require_str(reason, "reason")
            task = self._task_by_reference(ref)
            record = self._record_for_task(task)
            if record.onboarding_status == "cancelled":
                raise _Refuse(
                    "record_cancelled",
                    f"Employee record {record.employee_reference} is cancelled.",
                    "task_reference",
                )
            if task.status != "open":
                raise _Refuse(
                    "task_not_open",
                    f"Task {ref} is {task.status} and cannot be corrected; record a new document "
                    "check instead.",
                    "task_reference",
                )
            candidate = task.model_copy(deep=True)
            changes: List[TaskCorrection] = []
            now = self._utc_iso(self._now_dt())
            if due_date is not None:
                new_due = self._require_date(due_date, "due_date")
                if candidate.task_code != "PRE_START_CONDITION":
                    problem = self._validate_due_for_code(
                        candidate.task_code, new_due, record.start_date
                    )
                    if problem:
                        raise _Refuse("invalid_due_date", problem, "due_date")
                if new_due != candidate.due_date:
                    changes.append(
                        TaskCorrection(
                            field="due_date",
                            previous_value=candidate.due_date,
                            new_value=new_due,
                            reason=why,
                            corrected_at=now,
                        )
                    )
                    candidate.due_date = new_due
            if scheduled_at is not None:
                slot = self._require_str(scheduled_at, "scheduled_at")
                problem = self._validate_scheduled(slot, candidate.due_date, record.shift)
                if problem:
                    raise _Refuse("invalid_scheduled_at", problem, "scheduled_at")
                slot_value = self._utc_iso(self._parse_instant(slot, "scheduled_at"))
                if slot_value != candidate.scheduled_at:
                    changes.append(
                        TaskCorrection(
                            field="scheduled_at",
                            previous_value=candidate.scheduled_at,
                            new_value=slot_value,
                            reason=why,
                            corrected_at=now,
                        )
                    )
                    candidate.scheduled_at = slot_value
            if owner_type is not None:
                owner = self._require_str(owner_type, "owner_type")
                if owner not in REFERENCE_DATA["owner_types"]:
                    raise _Refuse(
                        "invalid_request",
                        "owner_type must be hr_operator, new_hire or external_verifier.",
                        "owner_type",
                    )
                if owner != candidate.owner_type:
                    changes.append(
                        TaskCorrection(
                            field="owner_type",
                            previous_value=candidate.owner_type,
                            new_value=owner,
                            reason=why,
                            corrected_at=now,
                        )
                    )
                    candidate.owner_type = owner  # type: ignore[assignment]
            if location_detail is not None:
                location = self._require_str(location_detail, "location_detail")
                if location != candidate.location_detail:
                    changes.append(
                        TaskCorrection(
                            field="location_detail",
                            previous_value=candidate.location_detail,
                            new_value=location,
                            reason=why,
                            corrected_at=now,
                        )
                    )
                    candidate.location_detail = location
            if not changes:
                raise _Refuse(
                    "nothing_to_correct",
                    "Supply at least one field whose value actually changes.",
                    "task_reference",
                )
            candidate.corrections = list(task.corrections) + changes
            self.config.tasks[ref] = candidate
            self._event(
                "task_corrected",
                record.placement_reference,
                record.employee_reference,
                why,
                [c.field for c in changes],
                ref,
            )
            return self._task_public(candidate)
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)
    @tool
    def record_document_check(
        self,
        employee_reference: str,
        document_code: DocumentCode,
        document_reference: str,
        result: DocumentResult,
        checked_at: DateTimeStr,
        checked_by: str,
        task_reference: Optional[str] = None,
        issued_on: Optional[str] = None,
        expires_on: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record one immutable document verification attempt for a hire.

        Args:
            employee_reference: Record the evidence belongs to, e.g. EMP-4416.
            document_code: form_i9, form_w4_federal, form_w4_idaho, food_handler_card or photo_id.
            document_reference: Card number, form title or other identifier of the document.
            result: verified, rejected, expired or not_presented.
            checked_at: ISO-8601 instant the evidence was examined; not in the future.
            checked_by: Operator or external verifier who examined the evidence.
            task_reference: Task the check was gathered for, e.g. TSK-4416-02; omit for standalone.
            issued_on: Document issue date YYYY-MM-DD, or omit when unknown.
            expires_on: Expiry YYYY-MM-DD; mandatory for food_handler_card, which must expire
                after the start date to be verified; an earlier card is recorded only as expired,
                rejected or not_presented.
            note: Remark on the outcome, e.g. why a card was rejected; omit for none.

        Returns:
            The stored check (check_reference, result, checked_at) plus task_status and
            task_reopened; expiry_precludes_verification when a card expiring on or before the
            start date is presented as verified, while expired, rejected and not_presented
            results are stored; record_cancelled or unknown_task when the case forbids it.
        """
        try:
            ref = self._require_str(employee_reference, "employee_reference")
            if document_code not in REFERENCE_DATA["document_codes"]:
                raise _Refuse(
                    "invalid_request",
                    "document_code must be a catalogued document code.",
                    "document_code",
                )
            if result not in REFERENCE_DATA["document_results"]:
                raise _Refuse(
                    "invalid_request",
                    "result must be verified, rejected, expired or not_presented.",
                    "result",
                )
            doc_ref = self._require_str(document_reference, "document_reference")
            checked = self._require_instant(checked_at, "checked_at")
            by = self._require_str(checked_by, "checked_by")
            issued = self._require_date(issued_on, "issued_on", False)
            expires = self._require_date(expires_on, "expires_on", False)
            remark = self._require_str(note, "note", False)
            record = self.config.employees.get(ref)
            if record is None:
                raise _Refuse("unknown_record", f"No employee record {ref}.", "employee_reference")
            if record.onboarding_status == "cancelled":
                raise _Refuse(
                    "record_cancelled",
                    f"Employee record {ref} is cancelled; no further checks are recorded.",
                    "employee_reference",
                )
            if checked > self._now_dt():
                raise _Refuse(
                    "future_dated",
                    f"checked_at {checked_at} is later than the current time.",
                    "checked_at",
                )
            task: Optional[OnboardingTask] = None
            task_ref = self._require_str(task_reference, "task_reference", False)
            if task_ref is not None:
                task = self.config.tasks.get(task_ref)
                if task is None or task.employee_reference != ref:
                    raise _Refuse(
                        "unknown_task",
                        f"Task {task_ref} does not belong to employee record {ref}.",
                        "task_reference",
                    )
            if document_code == "food_handler_card":
                if expires is None:
                    raise _Refuse(
                        "invalid_request",
                        "food_handler_card requires expires_on.",
                        "expires_on",
                    )
                start = self._parse_date(record.start_date, "start_date")
                expiry = self._parse_date(expires, "expires_on")
                if expiry <= start and result == "verified":
                    raise _Refuse(
                        "expiry_precludes_verification",
                        f"Card expiring {expires} on or before start_date {record.start_date} "
                        "cannot be recorded as verified; record it as expired instead.",
                        "expires_on",
                    )
            check_ref = self._new_check_reference(ref)
            check = DocumentCheck(
                check_reference=check_ref,
                employee_reference=ref,
                task_reference=task_ref,
                document_code=document_code,
                document_reference=doc_ref,
                issued_on=issued,
                expires_on=expires,
                result=result,
                checked_at=self._utc_iso(checked),
                checked_by=by,
                note=remark,
            )
            reopened = False
            task_status: Optional[str] = None
            if task is not None:
                if task.status == "completed" and result != "verified":
                    task.status = "open"
                    task.completion = None
                    reopened = True
                    self._event(
                        "task_reopened",
                        record.placement_reference,
                        ref,
                        f"New {result} check {check_ref}",
                        ["status", "completion"],
                        check_ref,
                    )
                    self._refresh_completion(record)
                task_status = task.status
            self.config.checks[check_ref] = check
            self._event(
                "document_check_recorded",
                record.placement_reference,
                ref,
                result,
                ["result"],
                check_ref,
            )
            return {
                "check_reference": check_ref,
                "employee_reference": ref,
                "task_reference": task_ref,
                "document_code": document_code,
                "document_reference": doc_ref,
                "issued_on": issued,
                "expires_on": expires,
                "result": result,
                "checked_at": check.checked_at,
                "checked_by": by,
                "note": remark,
                "task_status": task_status,
                "task_reopened": reopened,
            }
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def complete_onboarding_task(self, task_reference: str, note: Optional[str] = None) -> dict:
        """Close an open onboarding task against its recorded evidence.

        Args:
            task_reference: Open task to close, e.g. TSK-4416-02.
            note: Completion note; mandatory when the task requires no document check.

        Returns:
            The completed task (task_reference, task_code, status, completion with
            evidence_check_reference) plus the record summary (onboarding_status,
            open_task_count, completion); evidence_missing, evidence_rejected,
            evidence_expired or note_required on refusal.
        """
        try:
            ref = self._require_str(task_reference, "task_reference")
            remark = self._require_str(note, "note", False)
            task = self._task_by_reference(ref)
            record = self._record_for_task(task)
            if record.onboarding_status == "cancelled":
                raise _Refuse(
                    "record_cancelled",
                    f"Employee record {record.employee_reference} is cancelled.",
                    "task_reference",
                )
            if task.status != "open":
                raise _Refuse(
                    "task_not_open",
                    f"Task {ref} is {task.status} and cannot be completed.",
                    "task_reference",
                )
            evidence_ref: Optional[str] = None
            if task.requires_document_code is not None:
                latest = self._latest_check(ref, task.requires_document_code)
                if latest is None:
                    raise _Refuse(
                        "evidence_missing",
                        f"{task.task_code} requires a verified {task.requires_document_code} check "
                        "before it can be completed.",
                        "task_reference",
                    )
                if latest.result == "rejected":
                    raise _Refuse(
                        "evidence_rejected",
                        f"The latest {task.requires_document_code} check {latest.check_reference} was "
                        "rejected; record a verified check first.",
                        "task_reference",
                    )
                if latest.result == "expired":
                    raise _Refuse(
                        "evidence_expired",
                        f"The latest {task.requires_document_code} check {latest.check_reference} is "
                        "expired; record a valid check first.",
                        "task_reference",
                    )
                if latest.result != "verified":
                    raise _Refuse(
                        "evidence_missing",
                        f"The latest {task.requires_document_code} check {latest.check_reference} is "
                        f"{latest.result}; a verified check is required.",
                        "task_reference",
                    )
                evidence_ref = latest.check_reference
            elif not remark:
                raise _Refuse(
                    "note_required",
                    f"{task.task_code} requires a completion note.",
                    "note",
                )
            task.status = "completed"
            task.completion = TaskCompletion(
                completed_at=self._utc_iso(self._now_dt()),
                evidence_check_reference=evidence_ref,
                note=remark,
            )
            self._event(
                "task_completed",
                record.placement_reference,
                record.employee_reference,
                None,
                ["status", "completion"],
                ref,
            )
            self._refresh_completion(record)
            return {
                "task_reference": task.task_reference,
                "employee_reference": record.employee_reference,
                "task_code": task.task_code,
                "status": task.status,
                "completion": task.completion.model_dump() if task.completion else None,
                "record": {
                    "employee_reference": record.employee_reference,
                    "onboarding_status": record.onboarding_status,
                    "open_task_count": self._open_task_count(record.employee_reference),
                    "completion": record.completion.model_dump() if record.completion else None,
                },
            }
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def cancel_onboarding_task(
        self,
        task_reference: str,
        reason_code: Literal["condition_not_applicable", "start_deferred"],
        note: str,
    ) -> dict:
        """Cancel one open onboarding task that does not apply, keeping it readable.

        Args:
            task_reference: Open task to cancel, e.g. TSK-4416-07.
            reason_code: condition_not_applicable or start_deferred.
            note: Explanation retained on the task.

        Returns:
            The cancelled task (task_reference, task_code, status, cancellation) plus the record
            summary (open_task_count, completion); task_not_open or invalid_reason on refusal.
        """
        try:
            ref = self._require_str(task_reference, "task_reference")
            if reason_code not in ("condition_not_applicable", "start_deferred"):
                raise _Refuse(
                    "invalid_reason",
                    "reason_code must be condition_not_applicable or start_deferred.",
                    "reason_code",
                )
            explanation = self._require_str(note, "note")
            task = self._task_by_reference(ref)
            record = self._record_for_task(task)
            if record.onboarding_status == "cancelled":
                raise _Refuse(
                    "record_cancelled",
                    f"Employee record {record.employee_reference} is cancelled.",
                    "task_reference",
                )
            if task.status != "open":
                raise _Refuse(
                    "task_not_open",
                    f"Task {ref} is {task.status} and cannot be cancelled.",
                    "task_reference",
                )
            task.status = "cancelled"
            task.cancellation = TaskCancellation(
                reason_code=reason_code,
                note=explanation,
                cancelled_at=self._utc_iso(self._now_dt()),
            )
            self._event(
                "task_cancelled",
                record.placement_reference,
                record.employee_reference,
                reason_code,
                ["status", "cancellation"],
                ref,
            )
            self._refresh_completion(record)
            return {
                "task_reference": task.task_reference,
                "employee_reference": record.employee_reference,
                "task_code": task.task_code,
                "status": task.status,
                "cancellation": task.cancellation.model_dump(),
                "record": {
                    "employee_reference": record.employee_reference,
                    "open_task_count": self._open_task_count(record.employee_reference),
                    "completion": record.completion.model_dump() if record.completion else None,
                },
            }
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)

    @tool
    def record_first_day_attendance(
        self,
        employee_reference: str,
        outcome: FirstDayOutcome,
        attendance_date: str,
        local_time: str,
        recorded_at: Optional[DateTimeStr] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record whether the hire reported on the placement start date.

        Args:
            employee_reference: Record whose first day is recorded, e.g. EMP-4416.
            outcome: reported, no_show or deferred.
            attendance_date: YYYY-MM-DD America/Boise date; must equal the record's start_date.
            local_time: HH:MM America/Boise time the hire was seen or the no-show determined.
            recorded_at: ISO-8601 UTC instant of the observation; defaults to the current time.
            note: Context for the outcome, e.g. which manager met the hire; omit for none.

        Returns:
            employee_reference, placement_reference, onboarding_status, status_changed_at,
            first_day, open_task_count, cancelled_task_references and
            start_confirmed_for_peers; start_date_mismatch or already_started on refusal.
        """
        try:
            ref = self._require_str(employee_reference, "employee_reference")
            if outcome not in REFERENCE_DATA["first_day_outcomes"]:
                raise _Refuse(
                    "invalid_request",
                    "outcome must be reported, no_show or deferred.",
                    "outcome",
                )
            day = self._require_date(attendance_date, "attendance_date")
            clock = self._require_str(local_time, "local_time")
            try:
                self._parse_hhmm(clock, "local_time")
            except ValueError as exc:
                raise _Refuse("invalid_local_time", str(exc), "local_time") from exc
            remark = self._require_str(note, "note", False)
            record = self.config.employees.get(ref)
            if record is None:
                raise _Refuse("unknown_record", f"No employee record {ref}.", "employee_reference")
            if record.onboarding_status == "cancelled":
                raise _Refuse(
                    "record_cancelled",
                    f"Employee record {ref} is cancelled; attendance cannot be recorded.",
                    "employee_reference",
                )
            if record.onboarding_status == "started":
                raise _Refuse(
                    "already_started",
                    f"Employee record {ref} is already started.",
                    "employee_reference",
                )
            if day != record.start_date:
                raise _Refuse(
                    "start_date_mismatch",
                    f"Attendance date {day} does not match the current start_date "
                    f"{record.start_date}; record the new release version first.",
                    "attendance_date",
                )
            if recorded_at is not None:
                recorded = self._require_instant(recorded_at, "recorded_at")
            else:
                recorded = self._now_dt()
            if recorded > self._now_dt():
                raise _Refuse(
                    "future_dated",
                    "recorded_at is later than the current time.",
                    "recorded_at",
                )
            local_dt = recorded.astimezone(BOISE)
            if local_dt.date().isoformat() != day:
                raise _Refuse(
                    "invalid_local_time",
                    f"recorded_at falls on {local_dt.date().isoformat()} in America/Boise, not "
                    f"{day}.",
                    "recorded_at",
                )
            day_start = datetime.combine(
                self._parse_date(day, "attendance_date"), time(0, 0), tzinfo=BOISE
            )
            if local_dt < day_start:
                raise _Refuse(
                    "invalid_local_time",
                    "recorded_at is before the start of the attendance date in America/Boise.",
                    "recorded_at",
                )
            now = self._utc_iso(self._now_dt())
            record.first_day = FirstDayRecord(
                outcome=outcome,
                recorded_at=self._utc_iso(recorded),
                local_time=clock,
                note=remark,
            )
            cancelled: List[str] = []
            if outcome == "reported":
                record.onboarding_status = "started"
                record.status_changed_at = now
            elif outcome == "no_show":
                cancelled = self._cancel_open_tasks(record, "no_show", remark or "No-show")
                record.onboarding_status = "cancelled"
                record.status_changed_at = now
                record.completion = None
                record.cancellation = Cancellation(
                    reason_code="no_show",
                    note=remark,
                    effective_on=day,
                    withdrawal_reference=None,
                    cancelled_at=now,
                )
            self._event(
                "first_day_recorded",
                record.placement_reference,
                ref,
                outcome,
                ["first_day", "onboarding_status"],
                record.current_release_reference,
            )
            return {
                "employee_reference": ref,
                "placement_reference": record.placement_reference,
                "onboarding_status": record.onboarding_status,
                "status_changed_at": record.status_changed_at,
                "first_day": record.first_day.model_dump(),
                "open_task_count": self._open_task_count(ref),
                "cancelled_task_references": cancelled,
                "start_confirmed_for_peers": {
                    "placement_reference": record.placement_reference,
                    "start_date": record.start_date,
                    "onboarding_status": record.onboarding_status,
                },
            }
        except _Refuse as exc:
            return self._error(exc.code, exc.message, exc.field)


TOOL_CLASS = StaffRecords
