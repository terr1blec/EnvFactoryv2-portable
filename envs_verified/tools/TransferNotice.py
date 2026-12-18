"""TransferNotice — handover-notice desk of the PeopleTransferHub HR shared service."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

OPENING_TIME = "2026-07-20T14:00:00+00:00"

CASE_RE = re.compile(r"^HR-TRF-(\d{2})-(\d{4})-(\d{3})$")
STAFF_KEY_RE = re.compile(r"^SN-(\d{7})$")
APPROVAL_RE = re.compile(r"^APR-(\d{2})-(\d{4})-(\d{3})-(\d{2})$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NOTICE_RE = re.compile(r"^NOT-(\d{2})-(\d{4})-(\d{3})-(\d{2})$")

RETIRED_REASONS = (
    "RELAY_IDENTITY_CORRECTED",
    "RELAY_REFERENCE_CORRECTED",
    "RELAY_DATE_CORRECTED",
    "ISSUED_IN_ERROR",
)

ORIGIN_ROLE = "ORIGIN"
DESTINATION_ROLE = "DESTINATION"

# Static desk directory (code -> name), keyed by desk code.
DESK_DIRECTORY: Dict[str, str] = {
    "DESK-NQ-01": "North Quay HR Services Desk",
    "DESK-EM-01": "Elmfield People Desk",
}

ACTIVE_STATUSES = ("ISSUED", "ACKNOWLEDGED")


def _case_segment(case_reference: str) -> Optional[str]:
    m = CASE_RE.match(case_reference)
    if not m:
        return None
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def _valid_iso_date(value: str) -> bool:
    """Calendar-exact YYYY-MM-DD check (round-trips only for real dates)."""
    if not isinstance(value, str) or not DATE_RE.match(value):
        return False
    year, month, day = int(value[0:4]), int(value[5:7]), int(value[8:10])
    if year < 1 or not (1 <= month <= 12) or not (1 <= day <= 31):
        return False
    leap = (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)
    days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return day <= days


# --------------------------------------------------------------------------- #
# Entities
# --------------------------------------------------------------------------- #

class SelectionBasisEntry(BaseModel):
    slip_path: str = Field(description="Repository path of the slip version.")
    slip_date: str = Field(description="ISO date of the slip version.")
    status: Literal["SELECTED", "EXCLUDED"] = Field(
        description="Whether this slip version was selected as authority."
    )
    version_status: Literal["CURRENT", "SUPERSEDED"] = Field(
        description="Version state of the slip inside the case folder."
    )
    basis_note: str = Field(description="Short human note explaining the selection.")


class DeskAcknowledgement(BaseModel):
    desk_role: Literal["ORIGIN", "DESTINATION"] = Field(
        description="Desk role that acknowledged the notice."
    )
    desk_code: str = Field(description="Desk code resolved from the desk directory.")
    desk_name: str = Field(description="Desk display name.")
    acknowledged_at: str = Field(description="RFC 3339 UTC acknowledgement instant.")
    note: Optional[str] = Field(default=None, description="Optional desk remark.")
    authoritative: bool = Field(
        default=True, description="False once the parent notice is retired."
    )


class HandoverNotice(BaseModel):
    notice_id: str = Field(description="NOT-YY-MMDD-NNN-NN identifier.")
    case_reference: str = Field(description="Transfer case reference.")
    staff_key: str = Field(description="Relayed staff key SN-#######.")
    effective_date: str = Field(description="Relayed ISO effective date.")
    approval_id: str = Field(description="Relayed approval reference.")
    outcome: Literal["APPROVED", "DECLINED"] = Field(description="Relayed decision.")
    status: Literal["ISSUED", "ACKNOWLEDGED", "RETIRED"] = Field(
        default="ISSUED", description="Notice lifecycle status."
    )
    issued_at: str = Field(description="RFC 3339 UTC issue instant.")
    binding_mode: Literal["BOUND", "REBOUND"] = Field(
        default="BOUND", description="Which binding rule applied at relay."
    )
    origin_site: str = Field(description="Origin site display name.")
    destination_site: str = Field(description="Destination site display name.")
    origin_desk_code: str = Field(description="Origin desk code.")
    destination_desk_code: str = Field(description="Destination desk code.")
    selection_basis: List[SelectionBasisEntry] = Field(
        default_factory=list, description="Fixed evidence: current selected, superseded excluded."
    )
    acknowledgements: List[DeskAcknowledgement] = Field(
        default_factory=list, description="Desk acknowledgements in arrival order."
    )
    replaces_notice_id: Optional[str] = Field(
        default=None, description="Retired notice this one replaces."
    )
    retired_reason: Optional[
        Literal[
            "RELAY_IDENTITY_CORRECTED",
            "RELAY_REFERENCE_CORRECTED",
            "RELAY_DATE_CORRECTED",
            "ISSUED_IN_ERROR",
        ]
    ] = Field(default=None, description="Retirement reason code, null while live.")
    retired_at: Optional[str] = Field(default=None, description="RFC 3339 UTC retirement instant.")


class CaseHandoverFile(BaseModel):
    case_reference: str = Field(description="Transfer case reference.")
    expected_staff_key: str = Field(description="Registered staff key for the case.")
    expected_effective_date: str = Field(description="Registered ISO effective date.")
    origin_site: str = Field(description="Origin site display name.")
    destination_site: str = Field(description="Destination site display name.")
    origin_desk_code: Literal["DESK-NQ-01", "DESK-EM-01"] = Field(
        description="Origin desk code."
    )
    destination_desk_code: Literal["DESK-NQ-01", "DESK-EM-01"] = Field(
        description="Destination desk code."
    )
    current_slip_path: str = Field(description="Path of the current signed slip.")
    current_slip_date: str = Field(description="ISO date of the current slip.")
    superseded_slip_path: str = Field(description="Path of the superseded draft slip.")
    superseded_slip_date: str = Field(description="ISO date of the superseded slip.")
    next_notice_sequence: int = Field(
        default=1, ge=1, description="Next notice sequence number for the case."
    )
    binding_state: Literal["BOUND", "REBOUND"] = Field(
        default="BOUND", description="Whether the case is bound to its registered scope."
    )


class ServiceDesk(BaseModel):
    desk_code: Literal["DESK-NQ-01", "DESK-EM-01"] = Field(description="Desk code.")
    desk_name: str = Field(description="Desk display name.")
    site: str = Field(description="Site the desk serves.")


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Environment clock, RFC 3339 UTC.")
    notices: Dict[str, HandoverNotice] = Field(
        default_factory=dict, description="Handover notices keyed by notice ID."
    )
    case_files: Dict[str, CaseHandoverFile] = Field(
        default_factory=lambda: _default_case_files(),
        description="Case handover files keyed by case reference.",
    )
    desks: Dict[str, ServiceDesk] = Field(
        default_factory=lambda: _default_desks(),
        description="Static desk directory keyed by desk code.",
    )


DATABASE_SCHEMA = [
    SelectionBasisEntry,
    DeskAcknowledgement,
    HandoverNotice,
    CaseHandoverFile,
    ServiceDesk,
    MainModel,
]


# --------------------------------------------------------------------------- #
# Opening state
# --------------------------------------------------------------------------- #

CASE_REF = "HR-TRF-26-0716-042"
CURRENT_SLIP_PATH = f"Transfers/2026/{CASE_REF}/current/2026-07-16/transfer-slip.txt"
SUPERSEDED_SLIP_PATH = f"Transfers/2026/{CASE_REF}/superseded/2026-06-18/transfer-slip.txt"

AUTHORING_POLICY = {
    "seed": ["/desks"],
    "advance": [],
    "protected": [
        "/notices",
        "/case_files",
        "/current_time",
    ],
    "collections": {
        "/desks": {"key": "desk_code"},
    },
}


def _default_case_files() -> Dict[str, CaseHandoverFile]:
    case_file = CaseHandoverFile(
        case_reference=CASE_REF,
        expected_staff_key="SN-2849176",
        expected_effective_date="2026-08-03",
        origin_site="North Quay",
        destination_site="Elmfield",
        origin_desk_code="DESK-NQ-01",
        destination_desk_code="DESK-EM-01",
        current_slip_path=CURRENT_SLIP_PATH,
        current_slip_date="2026-07-16",
        superseded_slip_path=SUPERSEDED_SLIP_PATH,
        superseded_slip_date="2026-06-18",
        next_notice_sequence=1,
        binding_state="BOUND",
    )
    return {CASE_REF: case_file}


def _default_desks() -> Dict[str, ServiceDesk]:
    return {
        "DESK-NQ-01": ServiceDesk(
            desk_code="DESK-NQ-01", desk_name="North Quay HR Services Desk", site="North Quay"
        ),
        "DESK-EM-01": ServiceDesk(
            desk_code="DESK-EM-01", desk_name="Elmfield People Desk", site="Elmfield"
        ),
    }


def _refusal(code: str, message: str, field: str) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _desk(code: str, name: str) -> dict:
    return {"desk_code": code, "desk_name": name}


def _notice_payload(notice: HandoverNotice) -> dict:
    """Public serialization of one handover notice."""
    origin = DESK_DIRECTORY.get(notice.origin_desk_code, notice.origin_desk_code)
    destination = DESK_DIRECTORY.get(notice.destination_desk_code, notice.destination_desk_code)
    return {
        "success": True,
        "notice": {
            "notice_id": notice.notice_id,
            "case_reference": notice.case_reference,
            "staff_key": notice.staff_key,
            "effective_date": notice.effective_date,
            "approval_id": notice.approval_id,
            "outcome": notice.outcome,
            "status": notice.status,
            "issued_at": notice.issued_at,
            "binding_mode": notice.binding_mode,
            "origin_site": notice.origin_site,
            "destination_site": notice.destination_site,
            "origin_desk": _desk(notice.origin_desk_code, origin),
            "destination_desk": _desk(notice.destination_desk_code, destination),
            "selection_basis": [entry.model_dump() for entry in notice.selection_basis],
            "acknowledgements": [ack.model_dump() for ack in notice.acknowledgements],
            "replaces_notice_id": notice.replaces_notice_id,
            "retired_reason": notice.retired_reason,
            "retired_at": notice.retired_at,
        },
    }


def _iso_z(value: str) -> str:
    """Normalize an RFC 3339 instant to UTC with a Z suffix, preserving the instant."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class TransferNotice:
    """Handover-notice desk of the PeopleTransferHub HR shared service."""

    def __init__(self, config: dict):
        self.config = MainModel(**(config or {}))

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def _now(self) -> str:
        return _iso_z(self.config.current_time)

    def _case_file(self, case_reference: str) -> Optional[CaseHandoverFile]:
        return self.config.case_files.get(case_reference)

    def _case_notices(self, case_reference: str) -> List[HandoverNotice]:
        return [
            notice
            for notice in self.config.notices.values()
            if notice.case_reference == case_reference
        ]

    def _active_notice(self, case_reference: str) -> Optional[HandoverNotice]:
        for notice in self._case_notices(case_reference):
            if notice.status in ACTIVE_STATUSES:
                return notice
        return None

    def _last_retired_id(self, case_reference: str) -> Optional[str]:
        last = None
        for notice in self._case_notices(case_reference):
            if notice.status == "RETIRED":
                last = notice.notice_id
        return last

    def _selection_basis(self, case_file: CaseHandoverFile) -> List[SelectionBasisEntry]:
        return [
            SelectionBasisEntry(
                slip_path=case_file.current_slip_path,
                slip_date=case_file.current_slip_date,
                status="SELECTED",
                version_status="CURRENT",
                basis_note="signed current slip",
            ),
            SelectionBasisEntry(
                slip_path=case_file.superseded_slip_path,
                slip_date=case_file.superseded_slip_date,
                status="EXCLUDED",
                version_status="SUPERSEDED",
                basis_note="superseded draft with the earlier effective date",
            ),
        ]

    def _next_notice_id(self, case_reference: str, starting_sequence: int) -> Tuple[str, int]:
        segment = _case_segment(case_reference) or ""
        sequence = starting_sequence
        while True:
            candidate = f"NOT-{segment}-{sequence:02d}"
            if candidate not in self.config.notices:
                return candidate, sequence
            sequence += 1

    # ------------------------------------------------------------------ #
    # Tools
    # ------------------------------------------------------------------ #

    @tool
    def relay_decision(
        self,
        case_reference: str,
        staff_key: str,
        effective_date: str,
        approval_id: str,
        outcome: Literal["APPROVED", "DECLINED"],
    ) -> dict:
        """Create the case's single handover notice from a relayed approval decision.

        The relay payload is the authorising evidence: no approval or personnel record is
        read here and both outcomes are accepted. While the case is bound to its registered
        scope, a staff key or effective date that contradicts that scope is refused without
        disclosing the registered values. An identical repeat of the accepted payload returns
        the existing active notice unchanged; a differing repeat is refused.

        Args:
            case_reference: Exact case reference read from the inbox thread or approval, format
                HR-TRF-YY-MMDD-NNN; it must resolve to a case handover file on this desk.
            staff_key: Exact staff identifier relayed from the approval decision, format
                SN-#######, taken from the current signed transfer slip.
            effective_date: Relayed ISO local date YYYY-MM-DD transfer effective date; a future
                date is accepted and never expires the notice.
            approval_id: Exact approval reference relayed from the approval record, format
                APR-YY-MMDD-NNN-NN; its case segment must equal the case reference's segment.
                It is recorded as relayed so approval readback can expose a typo.
            outcome: Relayed decision, APPROVED or DECLINED. APPROVED requires origin and
                destination acknowledgements; DECLINED requires origin only.

        Returns:
            The full handover notice under `notice` (notice_id, payload, status, issued_at,
            binding_mode, sites, both desks, two-entry selection_basis, acknowledgements), or an
            `error` object with code UNKNOWN_CASE, VALIDATION_ERROR, SCOPE_MISMATCH or
            EXISTING_NOTICE.
        """
        if not isinstance(case_reference, str):
            return _refusal("VALIDATION_ERROR", "case_reference must be a string", "case_reference")
        if not isinstance(staff_key, str):
            return _refusal("VALIDATION_ERROR", "staff_key must be a string", "staff_key")
        if not isinstance(effective_date, str):
            return _refusal("VALIDATION_ERROR", "effective_date must be a string", "effective_date")
        if not isinstance(approval_id, str):
            return _refusal("VALIDATION_ERROR", "approval_id must be a string", "approval_id")
        if not isinstance(outcome, str):
            return _refusal("VALIDATION_ERROR", "outcome must be a string", "outcome")

        case_file = self._case_file(case_reference)
        if _case_segment(case_reference) is None or case_file is None:
            return _refusal(
                "UNKNOWN_CASE", "no handover file for that case reference", "case_reference"
            )

        if not STAFF_KEY_RE.match(staff_key):
            return _refusal(
                "VALIDATION_ERROR", "staff_key must be SN- followed by seven digits", "staff_key"
            )
        if not _valid_iso_date(effective_date):
            return _refusal(
                "VALIDATION_ERROR", "effective_date must be YYYY-MM-DD", "effective_date"
            )
        approval_match = APPROVAL_RE.match(approval_id)
        if approval_match is None:
            return _refusal(
                "SCOPE_MISMATCH",
                "relayed approval reference does not match the case scope",
                "approval_id",
            )
        approval_segment = f"{approval_match.group(1)}-{approval_match.group(2)}-{approval_match.group(3)}"
        if approval_segment != _case_segment(case_reference):
            return _refusal(
                "SCOPE_MISMATCH",
                "relayed approval reference does not match the case scope",
                "approval_id",
            )
        if outcome not in ("APPROVED", "DECLINED"):
            return _refusal(
                "VALIDATION_ERROR", "outcome must be APPROVED or DECLINED", "outcome"
            )

        if case_file.binding_state == "BOUND":
            if staff_key != case_file.expected_staff_key:
                return _refusal(
                    "SCOPE_MISMATCH",
                    "relayed staff key or effective date does not match the registered case scope",
                    "staff_key",
                )
            if effective_date != case_file.expected_effective_date:
                return _refusal(
                    "SCOPE_MISMATCH",
                    "relayed staff key or effective date does not match the registered case scope",
                    "effective_date",
                )

        existing = self._active_notice(case_reference)
        if existing is not None:
            identical = (
                existing.case_reference == case_reference
                and existing.staff_key == staff_key
                and existing.effective_date == effective_date
                and existing.approval_id == approval_id
                and existing.outcome == outcome
            )
            if identical:
                return _notice_payload(existing)
            refusal = _refusal(
                "EXISTING_NOTICE",
                "the case already has an active handover notice; read it by its exact notice ID",
                "case_reference",
            )
            refusal["error"]["notice_id"] = existing.notice_id
            return refusal

        candidate = MainModel(**self.config.model_dump())
        case_row = candidate.case_files[case_reference]
        notice_id, sequence = self._next_notice_id(case_reference, case_row.next_notice_sequence)
        binding_mode = case_row.binding_state
        notice = HandoverNotice(
            notice_id=notice_id,
            case_reference=case_reference,
            staff_key=staff_key,
            effective_date=effective_date,
            approval_id=approval_id,
            outcome=outcome,
            status="ISSUED",
            issued_at=self._now(),
            binding_mode="REBOUND" if binding_mode == "REBOUND" else "BOUND",
            origin_site=case_row.origin_site,
            destination_site=case_row.destination_site,
            origin_desk_code=case_row.origin_desk_code,
            destination_desk_code=case_row.destination_desk_code,
            selection_basis=self._selection_basis(case_row),
            acknowledgements=[],
            replaces_notice_id=self._last_retired_id(case_reference)
            if binding_mode == "REBOUND"
            else None,
            retired_reason=None,
            retired_at=None,
        )
        candidate.notices[notice_id] = notice
        case_row.next_notice_sequence = sequence + 1
        if binding_mode == "REBOUND":
            case_row.expected_staff_key = staff_key
            case_row.expected_effective_date = effective_date
            case_row.binding_state = "BOUND"
        self.config = candidate
        return _notice_payload(self.config.notices[notice_id])

    @tool
    def get_notice(self, notice_id: str) -> dict:
        """Read one handover notice back by its exact ID.

        Pure readback: it never advances a sequence, acknowledgement or retirement. Use it to
        confirm the bound identity, effective date, approval reference, outcome, the selected
        versus excluded slip versions, and every desk acknowledgement after a relay.

        Args:
            notice_id: Exact notice ID previously returned by relay_decision or listed by
                get_case_notice, format NOT-YY-MMDD-NNN-NN.

        Returns:
            The complete handover notice under `notice`, including status, issued_at,
            binding_mode, sites, both resolved desks, the two-entry selection_basis, all
            acknowledgements with their original timestamps, and any replacement or retirement
            linkage; otherwise an `error` object with code NOT_FOUND.
        """
        if not isinstance(notice_id, str):
            return _refusal("NOT_FOUND", "no handover notice with that exact ID", "notice_id")
        notice = self.config.notices.get(notice_id)
        if notice is None:
            return _refusal("NOT_FOUND", "no handover notice with that exact ID", "notice_id")
        return _notice_payload(notice)

    @tool
    def get_case_notice(self, case_reference: str) -> dict:
        """Check the referenced case's own notice state by exact case reference.

        Scoped to the one referenced case: it never lists notices across cases and never
        returns a staff key, effective date or approval reference. Use it to prove no notice
        exists before relaying, to recover a lost notice ID, and to confirm exactly one active
        notice after a retirement and replacement.

        Args:
            case_reference: Exact case reference obtained from the inbox thread or the approval
                record, format HR-TRF-YY-MMDD-NNN.

        Returns:
            `case_reference`, `notice_state` (NO_NOTICE or ACTIVE), `active_notice_id` and
            `active_notice_status` (both null when NO_NOTICE), and `retired_notice_ids` for the
            case oldest first; otherwise an `error` object with code UNKNOWN_CASE or
            VALIDATION_ERROR.
        """
        if not isinstance(case_reference, str):
            return _refusal("VALIDATION_ERROR", "case_reference must be a string", "case_reference")
        if _case_segment(case_reference) is None:
            return _refusal(
                "VALIDATION_ERROR",
                "case_reference must be HR-TRF-YY-MMDD-NNN",
                "case_reference",
            )
        if self._case_file(case_reference) is None:
            return _refusal(
                "UNKNOWN_CASE", "no handover file for that case reference", "case_reference"
            )
        notices = self._case_notices(case_reference)
        active = self._active_notice(case_reference)
        retired = [n.notice_id for n in notices if n.status == "RETIRED"]
        if active is None:
            return {
                "success": True,
                "case_reference": case_reference,
                "notice_state": "NO_NOTICE",
                "active_notice_id": None,
                "active_notice_status": None,
                "retired_notice_ids": retired,
            }
        return {
            "success": True,
            "case_reference": case_reference,
            "notice_state": "ACTIVE",
            "active_notice_id": active.notice_id,
            "active_notice_status": active.status,
            "retired_notice_ids": retired,
        }
    @tool
    def acknowledge_notice(
        self,
        notice_id: str,
        desk_role: Literal["ORIGIN", "DESTINATION"],
        note: Optional[str] = None,
    ) -> dict:
        """Record one desk's acknowledgement of a handover notice by exact notice ID.

        The origin desk acknowledges every notice; the destination desk acknowledges only an
        approved transfer, because a declined one issues no destination handover. The notice
        becomes ACKNOWLEDGED once the desk set required by its outcome is complete. A repeat
        acknowledgement from the same desk returns the original entry unchanged with its
        original timestamp. A retired notice never gains another acknowledgement.

        Args:
            notice_id: Exact notice ID returned by relay_decision or found through
                get_case_notice, format NOT-YY-MMDD-NNN-NN.
            desk_role: Desk acknowledging, ORIGIN or DESTINATION; it is resolved internally to
                the desk code and name shown on the notice.
            note: Optional short desk remark stored on the acknowledgement and returned by
                get_notice; null when omitted.

        Returns:
            The full handover notice under `notice`, including its status and every
            acknowledgement with desk code, desk name, timestamp, note and authority flag; or an
            `error` object with code NOT_FOUND, NOTICE_RETIRED, DESTINATION_NOT_APPLICABLE or
            VALIDATION_ERROR.
        """
        if not isinstance(notice_id, str):
            return _refusal("VALIDATION_ERROR", "notice_id must be a string", "notice_id")
        if not isinstance(desk_role, str) or desk_role not in (ORIGIN_ROLE, DESTINATION_ROLE):
            return _refusal(
                "VALIDATION_ERROR", "desk_role must be ORIGIN or DESTINATION", "desk_role"
            )
        if note is not None and not isinstance(note, str):
            return _refusal("VALIDATION_ERROR", "note must be a string when supplied", "note")

        notice = self.config.notices.get(notice_id)
        if notice is None:
            return _refusal("NOT_FOUND", "no handover notice with that exact ID", "notice_id")
        if notice.status == "RETIRED":
            return _refusal(
                "NOTICE_RETIRED",
                "a retired handover notice cannot gain another acknowledgement",
                "notice_id",
            )
        if desk_role == DESTINATION_ROLE and notice.outcome == "DECLINED":
            return _refusal(
                "DESTINATION_NOT_APPLICABLE",
                "a declined handover notice issues no destination handover",
                "desk_role",
            )
        for ack in notice.acknowledgements:
            if ack.desk_role == desk_role:
                return _notice_payload(notice)

        candidate = MainModel(**self.config.model_dump())
        row = candidate.notices[notice_id]
        acknowledged_at = self._now()
        if _instant(acknowledged_at) < _instant(row.issued_at):
            acknowledged_at = row.issued_at
        desk_code = (
            row.origin_desk_code if desk_role == ORIGIN_ROLE else row.destination_desk_code
        )
        row.acknowledgements.append(
            DeskAcknowledgement(
                desk_role=desk_role,
                desk_code=desk_code,
                desk_name=DESK_DIRECTORY.get(desk_code, desk_code),
                acknowledged_at=acknowledged_at,
                note=note,
                authoritative=True,
            )
        )
        acked_roles = [ack.desk_role for ack in row.acknowledgements]
        required = (
            [ORIGIN_ROLE, DESTINATION_ROLE] if row.outcome == "APPROVED" else [ORIGIN_ROLE]
        )
        if all(role in acked_roles for role in required):
            row.status = "ACKNOWLEDGED"
        self.config = candidate
        return _notice_payload(self.config.notices[notice_id])

    @tool
    def retire_notice(
        self,
        notice_id: str,
        reason_code: Literal[
            "RELAY_IDENTITY_CORRECTED",
            "RELAY_REFERENCE_CORRECTED",
            "RELAY_DATE_CORRECTED",
            "ISSUED_IN_ERROR",
        ],
    ) -> dict:
        """Retire a handover notice that carries a wrong identity, reference or date.

        Retirement makes the notice terminal and non-authoritative: its acknowledgements keep
        their timestamps and desks but stop being authoritative. The case then accepts one
        corrective relay, which adopts the corrected identity and effective date, takes the next
        notice sequence and links back through `replaces_notice_id`. The retired notice stays
        readable by its exact ID. Retiring an already retired notice changes nothing.

        Args:
            notice_id: Exact notice ID to retire, format NOT-YY-MMDD-NNN-NN, as returned by
                relay_decision or listed by get_case_notice.
            reason_code: Retirement reason: RELAY_IDENTITY_CORRECTED,
                RELAY_REFERENCE_CORRECTED, RELAY_DATE_CORRECTED or ISSUED_IN_ERROR.

        Returns:
            The full retired handover notice under `notice`, showing status RETIRED, the stored
            retired_reason and retired_at, its non-authoritative acknowledgements and its
            selection basis; or an `error` object with code NOT_FOUND or VALIDATION_ERROR.
        """
        if not isinstance(notice_id, str):
            return _refusal("VALIDATION_ERROR", "notice_id must be a string", "notice_id")
        if not isinstance(reason_code, str):
            return _refusal(
                "VALIDATION_ERROR", "reason_code must be a string", "reason_code"
            )

        notice = self.config.notices.get(notice_id)
        if notice is None:
            return _refusal("NOT_FOUND", "no handover notice with that exact ID", "notice_id")
        if notice.status == "RETIRED":
            return _notice_payload(notice)
        if reason_code not in RETIRED_REASONS:
            return _refusal(
                "VALIDATION_ERROR",
                "reason_code must be one of the retirement reason codes",
                "reason_code",
            )

        candidate = MainModel(**self.config.model_dump())
        row = candidate.notices[notice_id]
        row.status = "RETIRED"
        row.retired_reason = reason_code
        row.retired_at = self._now()
        for ack in row.acknowledgements:
            ack.authoritative = False
        case_row = candidate.case_files.get(row.case_reference)
        if case_row is not None:
            case_row.binding_state = "REBOUND"
        self.config = candidate
        return _notice_payload(self.config.notices[notice_id])


TOOL_CLASS = TransferNotice


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored (Seed/Advance) state.

    The host owns path permissions, protected fields and the clock; this hook only checks the
    links and copies an author could break: desk rows must stay self-consistent, and the case
    handover file must reference desks that exist in the directory.
    """
    desks = after.get("desks") or {}
    for key, desk in desks.items():
        if not isinstance(desk, dict):
            raise ValueError(f"desks/{key} must be an object with desk_code, desk_name and site")
        code = desk.get("desk_code")
        if code != key:
            raise ValueError(
                f"desks/{key}: desk_code must equal the row key; accepted value is {key!r}"
            )
        if not (desk.get("desk_name") or "").strip():
            raise ValueError(f"desks/{key}.desk_name must be a non-blank desk name")
        if not (desk.get("site") or "").strip():
            raise ValueError(f"desks/{key}.site must be a non-blank site name")

    for key, case_file in (after.get("case_files") or {}).items():
        if not isinstance(case_file, dict):
            raise ValueError(f"case_files/{key} must be an object")
        if case_file.get("case_reference") != key:
            raise ValueError(
                "case_files/"
                f"{key}: case_reference must equal the row key; accepted value is {key!r}"
            )
        for field in ("origin_desk_code", "destination_desk_code"):
            code = case_file.get(field)
            if desks and code not in desks:
                raise ValueError(
                    f"case_files/{key}.{field}: {code!r} is not in the desk directory; "
                    f"accepted values are {sorted(desks)}"
                )

