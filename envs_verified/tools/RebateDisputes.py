"""RebateDisputes member environment.

Disputed-amount register for Halbrook Components' Q2 2026 Negley (NEG) rebate
close: the dispute analyst lists the cases, reads the vendor determination held
on DSP-2026-014, attests it upheld or rejected with an eligible-quantity figure
and server-stamped author/time, corrects a wrong decision by supersession, and
reads the reconciliation payload the rebate sheet consumes.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PROGRAM_CODE = "NRB-2026-Q2"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
VENDOR_CODES = ("NEG", "NEG-F", "HLX")
DISPUTE_STATUSES = ("open", "determination_received", "attested")
OUTCOMES = ("upheld", "rejected")

VendorCode = Literal["NEG", "NEG-F", "HLX"]
DisputeStatus = Literal["open", "determination_received", "attested"]
AttestedOutcome = Literal["upheld", "rejected"]


def _iso_z(raw: str) -> str:
    """Render an ISO-8601 instant as UTC with a trailing Z, preserving the instant."""
    try:
        moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return str(raw)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class VendorDetermination(BaseModel):
    """Immutable vendor evidence held on a dispute; the sole authorization to attest."""

    received_on: str = Field(description="ISO date the vendor determination arrived.")
    received_from_name: str = Field(description="Name of the determining party.")
    received_from_email: str = Field(description="Address of the determining party.")
    statement: str = Field(description="Verbatim determination text.")
    no_replacement_shipment: bool = Field(
        description="True when the determination states no replacement shipment follows."
    )


class Attestation(BaseModel):
    """Append-only record of the analyst's decision converting a determination into units."""

    attestation_id: str = Field(description="Register-issued identifier, ATT-0001 style.")
    attestation_seq: int = Field(ge=1, description="Register-wide increasing sequence.")
    dispute_id: str = Field(description="Owning dispute.")
    attested_outcome: AttestedOutcome = Field(description="upheld or rejected.")
    attested_eligible_qty: int = Field(
        ge=0, description="Whole eligible units on the line as typed by the analyst."
    )
    attested_by: str = Field(description="Author string, echoed verbatim.")
    attested_at: str = Field(description="Register clock stamp, UTC ISO-8601 with Z.")
    note: Optional[str] = Field(default=None, description="Optional rationale.")
    reason: Optional[str] = Field(
        default=None, description="Justification when created by supersession."
    )
    supersedes_attestation_id: Optional[str] = Field(
        default=None, description="Prior attestation this one replaces."
    )
    superseded_by_attestation_id: Optional[str] = Field(
        default=None, description="Attestation that replaced this one."
    )
    is_current: bool = Field(default=True, description="Whether this is the effective decision.")


class DisputeRecord(BaseModel):
    """One disputed rebate amount carried from vendor determination to attested eligibility."""

    dispute_id: str = Field(description="Primary key, pattern DSP-YYYY-NNN.")
    vendor_code: VendorCode = Field(description="NEG, NEG-F or HLX.")
    po_line: str = Field(description="PO line join key shared with orders, receipts and the sheet.")
    receipt_id: Optional[str] = Field(
        default=None, description="Globally unique inspection receipt the dispute cites."
    )
    invoice_no: Optional[str] = Field(
        default=None, description="Vendor invoice, per-vendor numbering; never joins alone."
    )
    program_code: Optional[str] = Field(
        default=None, description="Rebate program the dispute belongs to, if any."
    )
    disputed_qty: int = Field(ge=0, description="Whole units withheld from eligibility.")
    disputed_value_usd: float = Field(ge=0.0, description="Disputed value in USD, two decimals.")
    line_accepted_qty: int = Field(
        ge=0, description="Accepted quantity on the cited receipt at determination intake."
    )
    line_rejected_qty: int = Field(ge=0, description="Total rejected units on the cited receipt.")
    status: DisputeStatus = Field(description="open, determination_received or attested.")
    current_attestation_id: Optional[str] = Field(
        default=None, description="Effective attestation identifier, null until attested."
    )
    attested_outcome: Optional[AttestedOutcome] = Field(
        default=None, description="Mirror of the current attestation outcome; null while unattested."
    )
    determination: Optional[VendorDetermination] = Field(
        default=None, description="Vendor determination held on the dispute, if any."
    )


def _seed_disputes() -> Dict[str, DisputeRecord]:
    """Opening register rows at the fixed shared clock."""
    neg_determination = VendorDetermination(
        received_on="2026-07-16",
        received_from_name="Mariam Okafor",
        received_from_email="m.okafor@negley-industrial.example",
        statement=(
            "The 60 units rejected as damaged on RCV-90025 count as accepted volume for "
            "NRB-2026-Q2 with no replacement shipment."
        ),
        no_replacement_shipment=True,
    )
    neg_case = DisputeRecord(
        dispute_id="DSP-2026-014",
        vendor_code="NEG",
        po_line="POL-4471-03",
        receipt_id="RCV-90025",
        invoice_no="INV-88121",
        program_code=PROGRAM_CODE,
        disputed_qty=60,
        disputed_value_usd=750.00,
        line_accepted_qty=1010,
        line_rejected_qty=190,
        status="determination_received",
        current_attestation_id=None,
        attested_outcome=None,
        determination=neg_determination,
    )
    hlx_decoy = DisputeRecord(
        dispute_id="DSP-2026-011",
        vendor_code="HLX",
        po_line="POL-HX-2201-02",
        receipt_id="RCV-92007",
        invoice_no="INV-88120",
        program_code=None,
        disputed_qty=40,
        disputed_value_usd=216.00,
        line_accepted_qty=960,
        line_rejected_qty=40,
        status="open",
        current_attestation_id=None,
        attested_outcome=None,
        determination=None,
    )
    return {row.dispute_id: row for row in (neg_case, hlx_decoy)}


class RebateDisputesState(BaseModel):
    """Complete isolated state of the disputed-amount register."""

    disputes: Dict[str, DisputeRecord] = Field(
        default_factory=_seed_disputes, description="Dispute rows keyed by dispute_id."
    )
    attestations: Dict[str, Attestation] = Field(
        default_factory=dict, description="Append-only attestations keyed by attestation_id."
    )
    attestation_seq: int = Field(default=0, ge=0, description="Last issued attestation sequence.")
    current_time: str = Field(default=OPENING_TIME, description="Register clock, ISO-8601.")


DATABASE_SCHEMA = [VendorDetermination, Attestation, DisputeRecord, RebateDisputesState]

AUTHORING_POLICY = {
    "seed": ["/disputes"],
    "advance": [],
    "protected": ["/attestations", "/attestation_seq", "/current_time"],
    "collections": {
        "/disputes": {"key": "dispute_id"},
        "/attestations": {"key": "attestation_id"},
    },
}

_IMMUTABLE_DISPUTE_FIELDS = (
    "dispute_id",
    "vendor_code",
    "po_line",
    "receipt_id",
    "invoice_no",
    "program_code",
    "disputed_qty",
    "disputed_value_usd",
    "line_accepted_qty",
    "line_rejected_qty",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the dispute register."""
    prior = before or {}
    nxt = after or {}
    prior_rows = prior.get("disputes") or {}
    next_rows = nxt.get("disputes") or {}

    for dispute_id, old_row in prior_rows.items():
        if dispute_id not in next_rows:
            raise ValueError(
                f"Dispute {dispute_id}: rows are never deleted; keep the record and, if it was "
                f"keyed wrongly, correct it through supersede_attestation."
            )
        new_row = next_rows[dispute_id]
        for field in _IMMUTABLE_DISPUTE_FIELDS:
            if new_row.get(field) != old_row.get(field):
                raise ValueError(
                    f"Dispute {dispute_id}: field {field} is immutable evidence "
                    f"({old_row.get(field)!r}); accepted value {old_row.get(field)!r}."
                )
        if new_row.get("determination") != old_row.get("determination"):
            raise ValueError(
                f"Dispute {dispute_id}: field determination is immutable vendor evidence and must "
                f"stay {old_row.get('determination')!r}."
            )
        old_state = (
            old_row.get("status"),
            old_row.get("current_attestation_id"),
            old_row.get("attested_outcome"),
        )
        new_state = (
            new_row.get("status"),
            new_row.get("current_attestation_id"),
            new_row.get("attested_outcome"),
        )
        if new_state != old_state:
            raise ValueError(
                f"Dispute {dispute_id}: status, current_attestation_id and attested_outcome may only "
                f"change through attest_determination or supersede_attestation; accepted "
                f"(status={old_state[0]!r}, current_attestation_id={old_state[1]!r}, "
                f"attested_outcome={old_state[2]!r})."
            )

    if (prior.get("attestations") or {}) != (nxt.get("attestations") or {}):
        raise ValueError(
            "Attestations are append-only and register-owned; author attestations only through "
            "attest_determination or supersede_attestation."
        )
    if int(nxt.get("attestation_seq") or 0) < int(prior.get("attestation_seq") or 0):
        raise ValueError(
            f"attestation_seq is register-owned and may not decrease from "
            f"{prior.get('attestation_seq')!r}."
        )

    attestations = nxt.get("attestations") or {}
    for dispute_id, row in next_rows.items():
        status = row.get("status")
        determination = row.get("determination")
        current_id = row.get("current_attestation_id")
        outcome = row.get("attested_outcome")
        if status == "open" and determination is not None:
            raise ValueError(
                f"Dispute {dispute_id}: status 'open' means no determination on file; accepted "
                f"determination None or status 'determination_received'."
            )
        if status == "determination_received":
            if determination is None:
                raise ValueError(
                    f"Dispute {dispute_id}: status 'determination_received' requires a determination "
                    f"on file; accepted status 'open' when there is none."
                )
            if current_id is not None or outcome is not None:
                raise ValueError(
                    f"Dispute {dispute_id}: status 'determination_received' must stay unattested "
                    f"(current_attestation_id None, attested_outcome None); accepted status "
                    f"'attested' only through the analyst attestation tools."
                )
        if status == "attested":
            attestation = attestations.get(current_id or "")
            if attestation is None:
                raise ValueError(
                    f"Dispute {dispute_id}: status 'attested' requires current_attestation_id to name "
                    f"an existing attestation; accepted status 'determination_received' otherwise."
                )
            if attestation.get("dispute_id") != dispute_id:
                raise ValueError(
                    f"Dispute {dispute_id}: current_attestation_id {current_id!r} belongs to dispute "
                    f"{attestation.get('dispute_id')!r}."
                )
            if not attestation.get("is_current"):
                raise ValueError(
                    f"Dispute {dispute_id}: current_attestation_id {current_id!r} is superseded; "
                    f"point it at the current attestation."
                )
            if attestation.get("attested_outcome") != outcome:
                raise ValueError(
                    f"Dispute {dispute_id}: attested_outcome {outcome!r} must mirror the current "
                    f"attestation outcome {attestation.get('attested_outcome')!r}."
                )
        elif outcome is not None:
            raise ValueError(
                f"Dispute {dispute_id}: attested_outcome is null while status is {status!r}; only an "
                f"attestation may set it."
            )


class RebateDisputes:
    """Isolated disputed-amount register for the NRB-2026-Q2 Negley rebate close."""

    def __init__(self, config: dict):
        self.config = RebateDisputesState(**config)

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _error(code: str, message: str, field: Optional[str] = None) -> dict:
        error: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"success": False, "error": error}

    def _install(self, candidate: RebateDisputesState) -> RebateDisputesState:
        """Validate and serialize a complete candidate state before installing it."""
        validated = RebateDisputesState.model_validate(candidate.model_dump())
        validated.model_dump()
        self.config = validated
        return validated

    def _lookup(self, dispute_id: str) -> Optional[DisputeRecord]:
        return self.config.disputes.get(dispute_id)

    @staticmethod
    def _expected_eligible(record: DisputeRecord) -> Dict[str, int]:
        return {
            "upheld": record.line_accepted_qty + record.disputed_qty,
            "rejected": record.line_accepted_qty,
        }

    def _current_attestation(self, record: DisputeRecord) -> Optional[Attestation]:
        if not record.current_attestation_id:
            return None
        attestation = self.config.attestations.get(record.current_attestation_id)
        if attestation is None or not attestation.is_current:
            return None
        return attestation

    def _history(self, dispute_id: str) -> List[Attestation]:
        rows = [a for a in self.config.attestations.values() if a.dispute_id == dispute_id]
        return sorted(rows, key=lambda a: a.attestation_seq)

    def _qty_matches(self, record: DisputeRecord) -> Optional[bool]:
        current = self._current_attestation(record)
        if current is None:
            return None
        expected = self._expected_eligible(record)[current.attested_outcome]
        return current.attested_eligible_qty == expected

    def _summary_row(self, record: DisputeRecord) -> dict:
        current = self._current_attestation(record)
        return {
            "dispute_id": record.dispute_id,
            "vendor_code": record.vendor_code,
            "po_line": record.po_line,
            "receipt_id": record.receipt_id,
            "invoice_no": record.invoice_no,
            "program_code": record.program_code,
            "disputed_qty": record.disputed_qty,
            "disputed_value_usd": record.disputed_value_usd,
            "status": record.status,
            "attested_outcome": record.attested_outcome,
            "current_attestation_id": record.current_attestation_id,
            "attested_eligible_qty": current.attested_eligible_qty if current else None,
        }

    def _decision_summary(self, record: DisputeRecord) -> dict:
        current = self._current_attestation(record)
        return {
            "dispute_id": record.dispute_id,
            "status": record.status,
            "current_attestation_id": record.current_attestation_id,
            "attested_outcome": record.attested_outcome,
            "attested_eligible_qty": current.attested_eligible_qty if current else None,
            "expected_eligible_qty": self._expected_eligible(record),
            "qty_matches_expected": self._qty_matches(record),
        }

    def _validate_decision_args(
        self,
        attested_outcome: object,
        attested_eligible_qty: object,
        attested_by: object,
    ) -> Optional[dict]:
        if not isinstance(attested_outcome, str) or attested_outcome not in OUTCOMES:
            return self._error(
                "invalid_outcome",
                "attested_outcome must be upheld or rejected.",
                "attested_outcome",
            )
        if not _is_int(attested_eligible_qty) or int(attested_eligible_qty) < 0:
            return self._error(
                "invalid_eligible_qty",
                "attested_eligible_qty must be a whole number of units, zero or greater.",
                "attested_eligible_qty",
            )
        if not isinstance(attested_by, str) or len(attested_by) == 0:
            return self._error(
                "invalid_attested_by",
                "attested_by must be a non-empty author string of at most 120 characters.",
                "attested_by",
            )
        if len(attested_by) > 120:
            return self._error(
                "invalid_attested_by",
                "attested_by must be a non-empty author string of at most 120 characters.",
                "attested_by",
            )
        return None

    # -------------------------------------------------------------------- tools

    @tool
    def list_disputes(
        self,
        vendor_code: Optional[VendorCode] = None,
        status: Optional[DisputeStatus] = None,
        po_line: Optional[str] = None,
        program_code: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List dispute register rows, ordered by dispute_id, for case discovery.

        Read-only. Filters are ANDed against the stored rows; the register holds DSP-2026-014
        (NEG, determination on file, unattested at open) and the HLX decoy DSP-2026-011 (open,
        no determination).

        Args:
            vendor_code: Optional vendor filter, one of NEG, NEG-F, HLX.
            status: Optional status filter, one of open, determination_received, attested.
            po_line: Optional exact PO line filter, e.g. POL-4471-03.
            program_code: Optional program filter, e.g. NRB-2026-Q2; the out-of-program HLX row
                has no program code and is excluded by this filter.
            limit: Page size, 1 to 100; defaults to 20.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            {object: "list", data: [row], total, limit, offset, has_more}; each row carries
            dispute_id, vendor_code, po_line, receipt_id, invoice_no, program_code, disputed_qty,
            disputed_value_usd, status, attested_outcome, current_attestation_id and
            attested_eligible_qty (null while unattested). dispute_id feeds every other tool.
        """
        if vendor_code is not None and (
            not isinstance(vendor_code, str) or vendor_code not in VENDOR_CODES
        ):
            return self._error(
                "invalid_filter",
                "vendor_code must be one of NEG, NEG-F, HLX.",
                "vendor_code",
            )
        if status is not None and (
            not isinstance(status, str) or status not in DISPUTE_STATUSES
        ):
            return self._error(
                "invalid_filter",
                "status must be one of open, determination_received, attested.",
                "status",
            )
        if po_line is not None and not isinstance(po_line, str):
            return self._error(
                "invalid_filter", "po_line must be a string PO line such as POL-4471-03.", "po_line"
            )
        if program_code is not None and not isinstance(program_code, str):
            return self._error(
                "invalid_filter", "program_code must be a program code string.", "program_code"
            )
        if not _is_int(limit) or int(limit) < 1 or int(limit) > 100:
            return self._error("invalid_filter", "limit must be a whole number from 1 to 100.", "limit")
        if not _is_int(offset) or int(offset) < 0:
            return self._error(
                "invalid_filter", "offset must be a whole number, zero or greater.", "offset"
            )

        rows = [self.config.disputes[key] for key in sorted(self.config.disputes)]
        if vendor_code is not None:
            rows = [row for row in rows if row.vendor_code == vendor_code]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if po_line is not None:
            rows = [row for row in rows if row.po_line == po_line]
        if program_code is not None:
            rows = [row for row in rows if row.program_code == program_code]

        total = len(rows)
        page = rows[int(offset): int(offset) + int(limit)]
        return {
            "object": "list",
            "data": [self._summary_row(row) for row in page],
            "total": total,
            "limit": int(limit),
            "offset": int(offset),
            "has_more": int(offset) + int(limit) < total,
        }

    @tool
    def get_dispute(self, dispute_id: str) -> dict:
        """Read one dispute with its determination, full attestation history and evidence flags.

        Read-only. Use it to tell an unattested determination or a wrongly keyed decision from a
        correct one: the expected eligible quantities are computed at read time from the case's
        recorded accepted and disputed quantities.

        Args:
            dispute_id: Register id from list_disputes, e.g. DSP-2026-014 or DSP-2026-011.

        Returns:
            {object: "dispute", ...record fields..., determination (or null), attestations ordered by
            attestation_seq with is_current markers, expected_eligible_qty {upheld, rejected} and
            qty_matches_expected (null while unattested). Unknown ids are refused with not_found.
        """
        if not isinstance(dispute_id, str):
            return self._error("invalid_argument", "dispute_id must be a string.", "dispute_id")
        record = self._lookup(dispute_id)
        if record is None:
            return self._error(
                "not_found", f"No dispute with id {dispute_id} in the register.", "dispute_id"
            )
        payload = {
            "object": "dispute",
            "dispute_id": record.dispute_id,
            "vendor_code": record.vendor_code,
            "po_line": record.po_line,
            "receipt_id": record.receipt_id,
            "invoice_no": record.invoice_no,
            "program_code": record.program_code,
            "disputed_qty": record.disputed_qty,
            "disputed_value_usd": record.disputed_value_usd,
            "line_accepted_qty": record.line_accepted_qty,
            "line_rejected_qty": record.line_rejected_qty,
            "status": record.status,
            "attested_outcome": record.attested_outcome,
            "current_attestation_id": record.current_attestation_id,
            "determination": record.determination.model_dump() if record.determination else None,
            "attestations": [a.model_dump() for a in self._history(dispute_id)],
            "expected_eligible_qty": self._expected_eligible(record),
            "qty_matches_expected": self._qty_matches(record),
        }
        return payload

    @tool
    def attest_determination(
        self,
        dispute_id: str,
        attested_outcome: AttestedOutcome,
        attested_eligible_qty: int,
        attested_by: str,
        note: Optional[str] = None,
    ) -> dict:
        """Attest the vendor determination on file, converting disputed units into eligibility.

        Preconditions: the dispute must hold a vendor determination and must not already be
        attested, so DSP-2026-011 (no determination) stays open and a wrong decision is corrected
        only with supersede_attestation. The eligible quantity is stored exactly as supplied and
        never recomputed; attested_at is stamped from the register clock, never from the caller.

        Args:
            dispute_id: Dispute being decided, e.g. DSP-2026-014.
            attested_outcome: upheld when the disputed units count as accepted volume, otherwise
                rejected.
            attested_eligible_qty: Whole eligible units on the disputed PO line as keyed by the
                analyst (1070 upheld / 1010 rejected on DSP-2026-014); zero or greater.
            attested_by: Author string, echoed verbatim, non-empty and at most 120 characters.
            note: Optional rationale retained on the attestation, at most 500 characters.

        Returns:
            {object: "attestation", attestation: {...}, dispute: {dispute_id, status,
            current_attestation_id, attested_outcome, attested_eligible_qty, expected_eligible_qty,
            qty_matches_expected}}; get_dispute is the independent readback of correctness.
        """
        if not isinstance(dispute_id, str):
            return self._error("invalid_argument", "dispute_id must be a string.", "dispute_id")
        invalid = self._validate_decision_args(
            attested_outcome, attested_eligible_qty, attested_by
        )
        if invalid is not None:
            return invalid
        if note is not None:
            if not isinstance(note, str):
                return self._error("invalid_note", "note must be a string.", "note")
            if len(note) > 500:
                return self._error(
                    "note_too_long", "note must be at most 500 characters.", "note"
                )
        record = self._lookup(dispute_id)
        if record is None:
            return self._error(
                "not_found", f"No dispute with id {dispute_id} in the register.", "dispute_id"
            )
        if record.determination is None:
            return self._error(
                "determination_required",
                f"{dispute_id} has no vendor determination on file, so nothing can be attested.",
                "dispute_id",
            )
        if record.current_attestation_id is not None:
            return self._error(
                "already_attested",
                f"{dispute_id} already carries current attestation "
                f"{record.current_attestation_id}; correct it with supersede_attestation.",
                "dispute_id",
            )

        candidate = self.config.model_copy(deep=True)
        seq = candidate.attestation_seq
        while True:
            seq += 1
            attestation_id = f"ATT-{seq:04d}"
            if attestation_id not in candidate.attestations:
                break
        candidate.attestations[attestation_id] = Attestation(
            attestation_id=attestation_id,
            attestation_seq=seq,
            dispute_id=dispute_id,
            attested_outcome=attested_outcome,
            attested_eligible_qty=int(attested_eligible_qty),
            attested_by=attested_by,
            attested_at=_iso_z(candidate.current_time),
            note=note,
            reason=None,
            supersedes_attestation_id=None,
            superseded_by_attestation_id=None,
            is_current=True,
        )
        candidate.attestation_seq = seq
        row = candidate.disputes[dispute_id]
        row.status = "attested"
        row.current_attestation_id = attestation_id
        row.attested_outcome = attested_outcome

        state = self._install(candidate)
        return {
            "object": "attestation",
            "attestation": state.attestations[attestation_id].model_dump(),
            "dispute": self._decision_summary(state.disputes[dispute_id]),
        }

    @tool
    def supersede_attestation(
        self,
        dispute_id: str,
        prior_attestation_id: str,
        attested_outcome: AttestedOutcome,
        attested_eligible_qty: int,
        attested_by: str,
        reason: str,
    ) -> dict:
        """Replace a dispute's current attestation with a corrected one, keeping the original.

        Use this recovery path for a wrong outcome or a wrong eligible-quantity figure. The prior
        attestation stays readable and is marked non-current; the replacement becomes effective by
        is_current and the increasing attestation_seq even when both share the register timestamp.

        Args:
            dispute_id: Dispute whose current attestation is being replaced, e.g. DSP-2026-014.
            prior_attestation_id: attestation_id of the current attestation being replaced, read
                from get_dispute (e.g. ATT-0001), not from a stale success message.
            attested_outcome: Corrected decision, upheld or rejected.
            attested_eligible_qty: Corrected whole eligible units, stored verbatim, zero or greater.
            attested_by: Author of the corrective attestation, non-empty, at most 120 characters.
            reason: Required justification for the replacement, at most 500 characters.

        Returns:
            {object: "attestation", attestation: {...new...}, superseded_attestation: {...stub...},
            dispute: {dispute_id, status, current_attestation_id, attested_outcome,
            attested_eligible_qty, expected_eligible_qty, qty_matches_expected}}.
        """
        if not isinstance(dispute_id, str):
            return self._error("invalid_argument", "dispute_id must be a string.", "dispute_id")
        if not isinstance(prior_attestation_id, str):
            return self._error(
                "invalid_argument", "prior_attestation_id must be a string.", "prior_attestation_id"
            )
        invalid = self._validate_decision_args(
            attested_outcome, attested_eligible_qty, attested_by
        )
        if invalid is not None:
            return invalid
        if reason is None:
            return self._error(
                "reason_required",
                "reason is required when superseding an attestation.",
                "reason",
            )
        if not isinstance(reason, str):
            return self._error("reason_required", "reason must be a string.", "reason")
        if len(reason) > 500:
            return self._error(
                "reason_too_long", "reason must be at most 500 characters.", "reason"
            )
        record = self._lookup(dispute_id)
        if record is None:
            return self._error(
                "not_found", f"No dispute with id {dispute_id} in the register.", "dispute_id"
            )
        prior = self.config.attestations.get(prior_attestation_id)
        if prior is None or prior.dispute_id != dispute_id:
            return self._error(
                "prior_attestation_not_found",
                f"No attestation {prior_attestation_id} on dispute {dispute_id}.",
                "prior_attestation_id",
            )
        if prior.superseded_by_attestation_id is not None or not prior.is_current:
            replacement = prior.superseded_by_attestation_id or "a newer attestation"
            return self._error(
                "prior_attestation_already_superseded",
                f"Attestation {prior_attestation_id} was already replaced by {replacement}; "
                f"supersede the current attestation.",
                "prior_attestation_id",
            )

        candidate = self.config.model_copy(deep=True)
        seq = candidate.attestation_seq
        while True:
            seq += 1
            attestation_id = f"ATT-{seq:04d}"
            if attestation_id not in candidate.attestations:
                break
        candidate.attestations[prior_attestation_id].is_current = False
        candidate.attestations[prior_attestation_id].superseded_by_attestation_id = attestation_id
        candidate.attestations[attestation_id] = Attestation(
            attestation_id=attestation_id,
            attestation_seq=seq,
            dispute_id=dispute_id,
            attested_outcome=attested_outcome,
            attested_eligible_qty=int(attested_eligible_qty),
            attested_by=attested_by,
            attested_at=_iso_z(candidate.current_time),
            note=None,
            reason=reason,
            supersedes_attestation_id=prior_attestation_id,
            superseded_by_attestation_id=None,
            is_current=True,
        )
        candidate.attestation_seq = seq
        row = candidate.disputes[dispute_id]
        row.status = "attested"
        row.current_attestation_id = attestation_id
        row.attested_outcome = attested_outcome

        state = self._install(candidate)
        superseded = state.attestations[prior_attestation_id]
        return {
            "object": "attestation",
            "attestation": state.attestations[attestation_id].model_dump(),
            "superseded_attestation": {
                "attestation_id": superseded.attestation_id,
                "attested_outcome": superseded.attested_outcome,
                "attested_eligible_qty": superseded.attested_eligible_qty,
                "attested_at": superseded.attested_at,
                "is_current": superseded.is_current,
                "superseded_by_attestation_id": superseded.superseded_by_attestation_id,
            },
            "dispute": self._decision_summary(state.disputes[dispute_id]),
        }

    @tool
    def get_reconciliation_handoff(self, dispute_id: str) -> dict:
        """Emit the portable payload the rebate sheet uses for the disputed PO line's eligible units.

        Read-only and refuses an unattested dispute, so eligibility can only be sourced from a
        current attestation. Nothing is written here and no peer record changes: a payload fetched
        before a supersession keeps the older attested_at and figure and must be refetched.

        Args:
            dispute_id: Dispute whose current attestation supplies the payload, e.g. DSP-2026-014.

        Returns:
            Exactly dispute_id, po_line, receipt_id, disputed_qty, attested_outcome,
            attested_eligible_qty, attested_by and attested_at, e.g. DSP-2026-014 / POL-4471-03 /
            RCV-90025 / 60 / upheld / 1070 / dispute analyst / 2026-07-20T14:00:00Z.
        """
        if not isinstance(dispute_id, str):
            return self._error("invalid_argument", "dispute_id must be a string.", "dispute_id")
        record = self._lookup(dispute_id)
        if record is None:
            return self._error(
                "not_found", f"No dispute with id {dispute_id} in the register.", "dispute_id"
            )
        current = self._current_attestation(record)
        if current is None:
            return self._error(
                "attestation_required",
                f"{dispute_id} has no current attestation; eligibility cannot be handed to the "
                f"rebate sheet yet.",
                "dispute_id",
            )
        return {
            "dispute_id": record.dispute_id,
            "po_line": record.po_line,
            "receipt_id": record.receipt_id,
            "disputed_qty": record.disputed_qty,
            "attested_outcome": current.attested_outcome,
            "attested_eligible_qty": current.attested_eligible_qty,
            "attested_by": current.attested_by,
            "attested_at": current.attested_at,
        }


TOOL_CLASS = RebateDisputes
