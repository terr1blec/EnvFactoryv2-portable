"""TransferApproval member environment for the PeopleTransferHub shared service.

Scoped approval console for the approving HR manager: one transfer case scope is
bound to the exact case reference, staff key and effective date supplied by the
current dated transfer slip, receives exactly one terminal APPROVED or DECLINED
decision with a reason code, and is read back by exact approval ID for handover
relay to TransferNotice.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Dict, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Shared opening constants (PeopleTransferHub contract)
# ---------------------------------------------------------------------------

OPENING_CLOCK = "2026-07-20T14:00:00Z"
CURRENT_CASE_REFERENCE = "HR-TRF-26-0716-042"
CURRENT_STAFF_KEY = "SN-2849176"
CURRENT_EFFECTIVE_DATE = "2026-08-03"
OPENING_APPROVAL_ID = "APR-26-0716-042-01"

Outcome = Literal["APPROVED", "DECLINED"]
Reason = Literal[
    "DESTINATION_CONFIRMED",
    "DESTINATION_NO_VACANCY",
    "EFFECTIVE_DATE_CONFLICT",
]
ApprovalStatus = Literal["PENDING", "APPROVED", "DECLINED"]

OUTCOME_REASONS: Dict[str, tuple] = {
    "APPROVED": ("DESTINATION_CONFIRMED",),
    "DECLINED": ("DESTINATION_NO_VACANCY", "EFFECTIVE_DATE_CONFLICT"),
}


# ---------------------------------------------------------------------------
# Small helpers (instants, errors, payload serialisation)
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant into an aware UTC datetime, or None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_z(value: Optional[str]) -> Optional[str]:
    """Render a stored instant in the shared ``...Z`` UTC spelling."""
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    parsed = _parse_instant(value)
    if parsed is None:
        return value
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _real_iso_date(value: str, field_name: str) -> str:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"{field_name} must be a real calendar date in YYYY-MM-DD form; "
            f"got {value!r}"
        ) from exc
    if parsed.isoformat() != value:
        raise ValueError(
            f"{field_name} must be zero-padded YYYY-MM-DD; got {value!r}"
        )
    return value


def _record_payload(record: "ApprovalRecord") -> dict:
    """Public flat serialisation of one approval record."""
    return {
        "approval_id": record.approval_id,
        "case_reference": record.case_reference,
        "staff_key": record.staff_key,
        "effective_date": record.effective_date,
        "status": record.status,
        "outcome": record.outcome,
        "reason": record.reason,
        "created_at": _iso_z(record.created_at),
        "decided_at": _iso_z(record.decided_at),
    }


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class ApprovalRecord(BaseModel):
    """Authorising-evidence record for exactly one transfer case scope."""

    approval_id: str = Field(
        ...,
        pattern=r"^APR-\d{2}-\d{4}-\d{3}-\d{2}$",
        description="Exact identifier in APR-YY-MMDD-NNN-NN form, derived from the case serial and one scope sequence.",
    )
    case_reference: str = Field(
        ...,
        pattern=r"^HR-TRF-\d{2}-\d{4}-\d{3}$",
        description="Exact HR case reference in HR-TRF-YY-MMDD-NNN form; immutable third of the approval binding.",
    )
    staff_key: str = Field(
        ...,
        pattern=r"^SN-\d{7}$",
        description="Exact staff identity in SN-####### form from the nested current transfer slip; immutable third of the approval binding.",
    )
    effective_date: str = Field(
        ...,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="ISO local date YYYY-MM-DD of the transfer; immutable third of the approval binding and legitimately future at the opening clock.",
    )
    status: ApprovalStatus = Field(
        default="PENDING",
        description="Closed enum PENDING | APPROVED | DECLINED; starts PENDING and changes once to the decided outcome's status.",
    )
    outcome: Optional[Outcome] = Field(
        default=None,
        description="Closed enum APPROVED | DECLINED, or null while PENDING; used verbatim in the TransferNotice relay.",
    )
    reason: Optional[Reason] = Field(
        default=None,
        description="Closed enum DESTINATION_CONFIRMED | DESTINATION_NO_VACANCY | EFFECTIVE_DATE_CONFLICT, or null while PENDING; stored only with its compatible outcome.",
    )
    created_at: str = Field(
        ...,
        description="UTC ISO-8601 instant with Z; fixed at the opening seed and never changed.",
    )
    decided_at: Optional[str] = Field(
        default=None,
        description="UTC ISO-8601 instant with Z stamped from the environment current_time on the accepted decision, or null while PENDING.",
    )

    @field_validator("effective_date")
    @classmethod
    def _check_effective_date(cls, value: str) -> str:
        return _real_iso_date(value, "effective_date")

    @field_validator("created_at")
    @classmethod
    def _check_created_at(cls, value: str) -> str:
        if _parse_instant(value) is None:
            raise ValueError(
                "created_at must be an ISO-8601 instant such as 2026-07-20T14:00:00Z; "
                f"got {value!r}"
            )
        return value

    @field_validator("decided_at")
    @classmethod
    def _check_decided_at(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if _parse_instant(value) is None:
            raise ValueError(
                "decided_at must be null or an ISO-8601 instant such as 2026-07-20T14:00:00Z; "
                f"got {value!r}"
            )
        return value

    @model_validator(mode="after")
    def _check_decision_consistency(self) -> "ApprovalRecord":
        if self.status == "PENDING":
            if self.outcome is not None or self.reason is not None or self.decided_at is not None:
                raise ValueError(
                    "a PENDING record must keep outcome, reason and decided_at null; accepted "
                    "value: status PENDING with outcome=null, reason=null, decided_at=null"
                )
        else:
            if self.outcome != self.status:
                raise ValueError(
                    f"status {self.status!r} requires outcome {self.status!r}; got outcome "
                    f"{self.outcome!r}"
                )
            allowed = OUTCOME_REASONS[self.outcome]
            if self.reason not in allowed:
                raise ValueError(
                    f"outcome {self.outcome!r} requires reason one of {list(allowed)}; got "
                    f"reason {self.reason!r}"
                )
            if self.decided_at is None:
                raise ValueError(
                    f"a {self.status} record requires decided_at as an ISO-8601 instant; got null"
                )
        if self.decided_at is not None:
            created = _parse_instant(self.created_at)
            decided = _parse_instant(self.decided_at)
            if created is not None and decided is not None and decided < created:
                raise ValueError(
                    f"decided_at {self.decided_at!r} is earlier than created_at "
                    f"{self.created_at!r}; a decision cannot pre-date the record"
                )
        return self


def _opening_approvals() -> Dict[str, ApprovalRecord]:
    """The single scoped approval record present at the shared opening clock."""
    record = ApprovalRecord(
        approval_id=OPENING_APPROVAL_ID,
        case_reference=CURRENT_CASE_REFERENCE,
        staff_key=CURRENT_STAFF_KEY,
        effective_date=CURRENT_EFFECTIVE_DATE,
        status="PENDING",
        outcome=None,
        reason=None,
        created_at=OPENING_CLOCK,
        decided_at=None,
    )
    return {record.approval_id: record}


class TransferApprovalState(BaseModel):
    """Complete simulation state for the TransferApproval member."""

    current_time: str = Field(
        default=OPENING_CLOCK,
        description="Environment clock as an ISO-8601 UTC instant; decision timestamps are stamped from it.",
    )
    approvals: Dict[str, ApprovalRecord] = Field(
        default_factory=_opening_approvals,
        description="Approval records keyed by exact approval_id; no other scope is exposed by any tool.",
    )


# ---------------------------------------------------------------------------
# Authoring policy (Seed / Advance)
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/approvals"],
    "advance": [],
    "protected": [
        "/approvals/*/approval_id",
        "/approvals/*/case_reference",
        "/approvals/*/staff_key",
        "/approvals/*/effective_date",
        "/approvals/*/created_at",
    ],
    "collections": {"/approvals": {"key": "approval_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the WorldAuthor must not break when authoring state."""
    before_rows = before.get("approvals") or {}
    after_rows = after.get("approvals") or {}
    if not isinstance(after_rows, dict):
        raise ValueError(
            "/approvals must be an object keyed by approval_id; accepted value: "
            '{"APR-26-0716-042-01": {<one approval record>}}'
        )
    seen_triples: Dict[tuple, str] = {}
    for key in sorted(after_rows):
        row = after_rows[key]
        if not isinstance(row, dict):
            raise ValueError(
                f"/approvals/{key} must be one approval record object; got {type(row).__name__}"
            )
        if row.get("approval_id") != key:
            raise ValueError(
                f"/approvals/{key}/approval_id is {row.get('approval_id')!r}; it must equal "
                f"the collection key {key!r}"
            )
        previous = before_rows.get(key)
        if isinstance(previous, dict) and previous.get("status") in ("APPROVED", "DECLINED"):
            if row != previous:
                raise ValueError(
                    f"/approvals/{key} holds a terminal {previous.get('status')} decision and "
                    "cannot be edited; accepted value: the unchanged decided record"
                )
        try:
            ApprovalRecord.model_validate(row)
        except Exception as exc:  # pydantic ValidationError and friends
            raise ValueError(
                f"/approvals/{key} is not a valid approval record: {exc}"
            ) from exc
        triple = (
            row.get("case_reference"),
            row.get("staff_key"),
            row.get("effective_date"),
        )
        if triple in seen_triples:
            raise ValueError(
                f"/approvals/{key} repeats the case scope already bound to "
                f"{seen_triples[triple]}; accepted value: exactly one record per "
                "(case_reference, staff_key, effective_date) scope"
            )
        seen_triples[triple] = key


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class TransferApproval:
    """Scoped approval console for the approving HR manager."""

    def __init__(self, config: dict):
        self.config = TransferApprovalState(**config)

    # -- internals ---------------------------------------------------------

    def _matching_record(
        self, case_reference: str, staff_key: str, effective_date: str
    ) -> Optional[ApprovalRecord]:
        for approval_id in sorted(self.config.approvals):
            record = self.config.approvals[approval_id]
            if (
                record.case_reference == case_reference
                and record.staff_key == staff_key
                and record.effective_date == effective_date
            ):
                return record
        return None

    def _install(self, record: ApprovalRecord) -> None:
        approvals = dict(self.config.approvals)
        approvals[record.approval_id] = record
        candidate = self.config.model_copy(update={"approvals": approvals})
        self.config = TransferApprovalState.model_validate(candidate.model_dump())

    # -- tools -------------------------------------------------------------

    @tool
    def open_approval_scope(
        self, case_reference: str, staff_key: str, effective_date: str
    ) -> dict:
        """Open the single approval record scoped to one exact case reference, staff key and effective date.

        Args:
            case_reference: Exact case reference in HR-TRF-YY-MMDD-NNN form, taken from the HR correspondence and the nested current transfer slip.
            staff_key: Exact staff identity in SN-####### form, revealed only by the nested current transfer slip; name-only, partial, blank or wildcard values are refused.
            effective_date: Exact transfer effective date in YYYY-MM-DD form from the current slip; a superseded or unrelated date is refused.

        Returns:
            The approval record with approval_id, the bound case reference, staff key and effective date, status, outcome, reason, created_at and decided_at. Re-opening the same scope is read-only and returns the same ID; a non-matching scope returns SCOPE_MISMATCH without expected values.
        """
        supplied = (
            ("case_reference", case_reference),
            ("staff_key", staff_key),
            ("effective_date", effective_date),
        )
        for field_name, value in supplied:
            if not isinstance(value, str):
                return _error(
                    "VALIDATION_ERROR",
                    f"{field_name} must be a JSON string; accepted value: the exact "
                    f"{field_name} from the current transfer slip.",
                    field_name,
                )
        record = self._matching_record(case_reference, staff_key, effective_date)
        if record is None:
            return _error(
                "SCOPE_MISMATCH",
                "The supplied case scope does not match the approval record.",
                None,
            )
        return _record_payload(record)

    @tool
    def record_approval_decision(
        self, approval_id: str, outcome: Outcome, reason: Reason
    ) -> dict:
        """Record the approving manager's single terminal decision on one exact scoped approval.

        Args:
            approval_id: Exact identifier in APR-YY-MMDD-NNN-NN form returned by open_approval_scope; no pattern, list or wildcard lookup.
            outcome: APPROVED or DECLINED.
            reason: DESTINATION_CONFIRMED (APPROVED only), or DESTINATION_NO_VACANCY or EFFECTIVE_DATE_CONFLICT (DECLINED only).

        Returns:
            The decided record with status, outcome, reason, binding and decided_at stamped from the environment clock, ready to relay to TransferNotice. Replaying the identical decision changes nothing; a conflicting re-decision returns ALREADY_DECIDED.
        """
        for field_name, value in (
            ("approval_id", approval_id),
            ("outcome", outcome),
            ("reason", reason),
        ):
            if not isinstance(value, str):
                return _error(
                    "VALIDATION_ERROR",
                    f"{field_name} must be a JSON string.",
                    field_name,
                )
        if outcome not in OUTCOME_REASONS:
            return _error(
                "VALIDATION_ERROR",
                "outcome must be one of APPROVED or DECLINED.",
                "outcome",
            )
        allowed_reasons = (
            "DESTINATION_CONFIRMED",
            "DESTINATION_NO_VACANCY",
            "EFFECTIVE_DATE_CONFLICT",
        )
        if reason not in allowed_reasons:
            return _error(
                "VALIDATION_ERROR",
                "reason must be one of DESTINATION_CONFIRMED, "
                "DESTINATION_NO_VACANCY or EFFECTIVE_DATE_CONFLICT.",
                "reason",
            )
        record = self.config.approvals.get(approval_id)
        if record is None:
            return _error(
                "NOT_FOUND",
                "No approval record exists for the supplied approval ID.",
                "approval_id",
            )
        if reason not in OUTCOME_REASONS[outcome]:
            return _error(
                "INVALID_REASON_FOR_OUTCOME",
                f"outcome {outcome} does not accept reason {reason}; APPROVED accepts "
                "DESTINATION_CONFIRMED and DECLINED accepts DESTINATION_NO_VACANCY or "
                "EFFECTIVE_DATE_CONFLICT.",
                "reason",
            )
        if record.status != "PENDING":
            if record.outcome == outcome and record.reason == reason:
                return _record_payload(record)
            return _error(
                "ALREADY_DECIDED",
                "This approval record already has a terminal decision.",
                None,
            )
        stamp = _iso_z(self.config.current_time)
        if stamp is None:
            return _error(
                "VALIDATION_ERROR",
                "The environment clock is not a readable ISO-8601 instant.",
                None,
            )
        created = _parse_instant(record.created_at)
        decided = _parse_instant(stamp)
        if created is not None and decided is not None and decided < created:
            return _error(
                "VALIDATION_ERROR",
                "The environment clock is earlier than the approval record's created_at.",
                None,
            )
        updated = ApprovalRecord.model_validate(
            record.model_copy(
                update={
                    "status": outcome,
                    "outcome": outcome,
                    "reason": reason,
                    "decided_at": stamp,
                }
            ).model_dump()
        )
        self._install(updated)
        return _record_payload(self.config.approvals[approval_id])

    @tool
    def get_approval(self, approval_id: str) -> dict:
        """Read back one approval record by its exact approval ID, pending or decided.

        Args:
            approval_id: Exact identifier in APR-YY-MMDD-NNN-NN form from open_approval_scope or an earlier decision response; no pattern, list or wildcard lookup.

        Returns:
            The immutable record with approval_id, case reference, staff key, effective date, status, outcome, reason, created_at and decided_at for independent verification before and after relaying to TransferNotice.
        """
        if not isinstance(approval_id, str):
            return _error(
                "VALIDATION_ERROR",
                "approval_id must be a JSON string.",
                "approval_id",
            )
        record = self.config.approvals.get(approval_id)
        if record is None:
            return _error(
                "NOT_FOUND",
                "No approval record exists for the supplied approval ID.",
                "approval_id",
            )
        return _record_payload(record)


DATABASE_SCHEMA = [ApprovalRecord, TransferApprovalState]

TOOL_CLASS = TransferApproval
