"""DepositLedger: WorkshopHire accounts-desk deposit, hire-charge and settlement ledger."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CATEGORY_CODES: Tuple[str, ...] = ("SCAFF", "POWER", "LIGHT")
CONDITION_CODES: Tuple[str, ...] = ("CLEAN", "WORN", "DAMAGED", "MISSING")
DISPATCH_STATES: Tuple[str, ...] = ("RELEASED", "DELIVERED", "COLLECTED", "BLOCKED")
DISPATCH_RANK: Dict[str, int] = {"RELEASED": 1, "DELIVERED": 2, "COLLECTED": 3}
DEFAULT_DEDUCTION_CENTS: Dict[str, int] = {
    "CLEAN": 0,
    "WORN": 0,
    "DAMAGED": 12000,
    "MISSING": 50000,
}
VOID_REASONS: Tuple[str, ...] = ("booking_cancelled", "mistaken_reference")
REFERENCE_PATTERN = re.compile(r"WH-\d{4}-\d{4}")
MAX_CENTS = 100_000_000_000
DEPOSIT_HOLD_DAYS = 7

CategoryCode = Literal["SCAFF", "POWER", "LIGHT"]
ConditionCode = Literal["CLEAN", "WORN", "DAMAGED", "MISSING"]
DispatchStateCode = Literal["RELEASED", "DELIVERED", "COLLECTED", "BLOCKED"]
CaseStatusCode = Literal["BASIS_RECORDED", "AUTHORIZED", "HIRE_STARTED", "SETTLED", "VOIDED"]
PurposeCode = Literal["DEPOSIT_HOLD", "HIRE_CHARGE"]
AuthorizationStatus = Literal["requires_capture", "succeeded", "canceled"]
CancellationReason = Literal[
    "superseded",
    "booking_cancelled",
    "dispatch_blocked",
    "mistaken_reference",
    "deposit_released",
]
JournalKind = Literal[
    "DEPOSIT_HELD",
    "DEPOSIT_RELEASED",
    "DEPOSIT_DEDUCTED",
    "HIRE_CHARGE_AUTHORIZED",
    "HIRE_CHARGE_CAPTURED",
    "AUTHORIZATION_VOIDED",
]
CashEffect = Literal["none", "debit"]
JournalSource = Literal["booking_basis", "dispatch_claim", "settlement", "correction"]


def _is_int(value: object) -> bool:
    """True only for a JSON integer (Python bool is not accepted as an integer)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_instant(value: object) -> Optional[datetime]:
    """Parse an ISO-8601 date-time that carries an explicit UTC offset."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _refuse(code: str, param: Optional[str], message: str, err_type: str = "invalid_request_error") -> dict:
    """Build the native refusal envelope; nothing is written when one is returned."""
    body = {"type": err_type, "code": code, "message": message}
    if param is not None:
        body["param"] = param
    return {"error": body}


def _default_condition_assessments() -> Dict[str, "ConditionAssessment"]:
    return {
        "CLEAN": ConditionAssessment(condition_code="CLEAN", deduction_cents=0),
        "WORN": ConditionAssessment(condition_code="WORN", deduction_cents=0),
        "DAMAGED": ConditionAssessment(condition_code="DAMAGED", deduction_cents=12000),
        "MISSING": ConditionAssessment(condition_code="MISSING", deduction_cents=50000),
    }


class ConditionAssessment(BaseModel):
    """Deposit-deduction policy line for one shared return condition code."""

    condition_code: ConditionCode = Field(description="Return condition code from the shared set.")
    deduction_cents: int = Field(ge=0, description="Deposit deduction applied by settle_ledger, in USD cents.")
    cap_rule: str = Field(
        default="Deduction is capped at the deposit hold's uncaptured cents.",
        description="Human-readable cap rule applied on settlement.",
    )


class LedgerCase(BaseModel):
    """Money-side aggregate for one WorkshopHire booking reference."""

    ledger_case_id: str = Field(description="DepositLedger-issued local id (lc_...), never shared with peers.")
    booking_reference: str = Field(
        pattern=r"^WH-\d{4}-\d{4}$",
        description="Shared business reference claimed from BenchBook, e.g. WH-2026-0718.",
    )
    current_version: int = Field(ge=1, description="BenchBook booking version this ledger currently prices.")
    client_name: str = Field(description="Hiring client from the BenchBook version.")
    site_address: str = Field(description="Hire site from the BenchBook version.")
    hire_start_at: str = Field(description="Hire window start, ISO-8601 with the local offset.")
    hire_end_at: str = Field(description="Hire window end, ISO-8601 with the local offset.")
    category_codes: List[CategoryCode] = Field(description="Equipment category codes of the version, for readback only.")
    deposit_amount_cents: int = Field(ge=0, description="Refundable deposit basis in USD cents.")
    hire_charge_cents: int = Field(ge=0, description="Hire charge basis of the current version in USD cents.")
    status: CaseStatusCode = Field(description="Lifecycle status of the ledger case.")
    basis_recorded_at: str = Field(description="When the case was first created, ISO-8601 local.")
    updated_at: str = Field(description="When the case last changed through an accepted write, ISO-8601 local.")
    dispatch_state: Optional[DispatchStateCode] = Field(
        default=None, description="Latest accepted YardDispatch claim for the current version."
    )
    return_condition_code: Optional[ConditionCode] = Field(
        default=None, description="Return condition recorded with a COLLECTED claim for the current version."
    )


class Authorization(BaseModel):
    """Simulator-local manual-capture authorization: one deposit hold or one hire charge."""

    authorization_id: str = Field(description="DepositLedger-issued id (dl_pi_...).")
    ledger_case_id: str = Field(description="Owning ledger case.")
    purpose: PurposeCode = Field(description="DEPOSIT_HOLD or HIRE_CHARGE.")
    booking_version: int = Field(ge=1, description="Version that placed the hold, or the version a charge prices.")
    amount_cents: int = Field(ge=0, description="Authorized amount in USD cents.")
    amount_capturable_cents: int = Field(ge=0, description="Still capturable cents of this authorization.")
    amount_captured_cents: int = Field(ge=0, description="Cents actually captured.")
    amount_released_cents: int = Field(ge=0, description="Cents released without capture.")
    status: AuthorizationStatus = Field(description="requires_capture, succeeded or canceled.")
    cancellation_reason: Optional[CancellationReason] = Field(
        default=None, description="Reason recorded when the authorization was canceled."
    )
    currency: Literal["usd"] = Field(default="usd", description="Always usd; amounts are integer cents.")
    created_at: str = Field(description="When the authorization was raised, ISO-8601 local.")
    expires_at: str = Field(description="Informational created_at + 7 days; no expiry is enforced.")
    settled_at: Optional[str] = Field(default=None, description="When the authorization was captured or canceled.")


class LedgerEntry(BaseModel):
    """Immutable journal line recording one money event of a case."""

    entry_id: str = Field(description="DepositLedger-issued journal line id (le_...).")
    ledger_case_id: str = Field(description="Owning ledger case.")
    booking_version: int = Field(ge=1, description="Booking version in force when the line was written.")
    authorization_id: Optional[str] = Field(default=None, description="Authorization the line refers to, if any.")
    kind: JournalKind = Field(description="Journal line kind.")
    amount_cents: int = Field(ge=0, description="Amount the line moves or records, in USD cents.")
    cash_effect: CashEffect = Field(description="none for holds, authorizations, releases and voids; debit for captures.")
    source: JournalSource = Field(description="Evidence that caused the line.")
    occurred_at: str = Field(description="When the line was written, ISO-8601 local.")


class DispatchClaim(BaseModel):
    """Recorded copy of one YardDispatch standing claim for one booking version."""

    claim_id: str = Field(description="DepositLedger-issued claim id (dc_...).")
    booking_reference: str = Field(
        pattern=r"^WH-\d{4}-\d{4}$", description="Shared business reference the claim was recorded against."
    )
    booking_version: int = Field(ge=1, description="Booking version the claim was published for.")
    state: DispatchStateCode = Field(description="RELEASED, DELIVERED, COLLECTED or BLOCKED as claimed by YardDispatch.")
    condition_code: Optional[ConditionCode] = Field(
        default=None, description="Return condition, only on COLLECTED claims."
    )
    reported_at: str = Field(description="When the clerk recorded the claim, ISO-8601 local.")
    supersedes_claim_id: Optional[str] = Field(default=None, description="Earlier COLLECTED claim this one corrects.")
    superseded_by_claim_id: Optional[str] = Field(
        default=None, description="Later COLLECTED claim that replaced this one; null while authoritative."
    )


class MainModel(BaseModel):
    """Complete DepositLedger state."""

    timezone: str = Field(default="America/New_York", description="Local time zone every record is stamped in.")
    fallback_utc_offset_hours: int = Field(
        default=-4, description="Offset used only when the named time zone database is unavailable."
    )
    current_time: str = Field(default="2026-07-20T13:00:00+00:00", description="Runtime clock, ISO-8601 instant.")
    cases: Dict[str, LedgerCase] = Field(default_factory=dict, description="Ledger cases keyed by booking reference.")
    authorizations: Dict[str, Authorization] = Field(
        default_factory=dict, description="Deposit holds and hire charges keyed by authorization id."
    )
    entries: Dict[str, LedgerEntry] = Field(default_factory=dict, description="Journal lines keyed by entry id.")
    dispatch_claims: Dict[str, DispatchClaim] = Field(
        default_factory=dict, description="Received YardDispatch claims keyed by claim id."
    )
    condition_assessments: Dict[ConditionCode, ConditionAssessment] = Field(
        default_factory=_default_condition_assessments,
        description="Fixed condition-to-deduction policy used by settle_ledger.",
    )
    case_seq: int = Field(default=0, ge=0, description="Last issued local case id number.")
    authorization_seq: int = Field(default=0, ge=0, description="Last issued authorization id number.")
    entry_seq: int = Field(default=0, ge=0, description="Last issued journal entry id number.")
    claim_seq: int = Field(default=0, ge=0, description="Last issued dispatch claim id number.")


DATABASE_SCHEMA = [ConditionAssessment, LedgerCase, Authorization, LedgerEntry, DispatchClaim, MainModel]

AUTHORING_POLICY = {
    "seed": ["/cases", "/authorizations", "/entries", "/dispatch_claims"],
    "advance": [],
    "protected": [
        "/current_time",
        "/timezone",
        "/fallback_utc_offset_hours",
        "/condition_assessments",
        "/case_seq",
        "/authorization_seq",
        "/entry_seq",
        "/claim_seq",
    ],
    "collections": {
        "/cases": {"key": "booking_reference"},
        "/authorizations": {"key": "authorization_id", "counter": "/authorization_seq", "counter_prefix": "dl_pi_"},
        "/entries": {"key": "entry_id", "counter": "/entry_seq", "counter_prefix": "le_"},
        "/dispatch_claims": {"key": "claim_id", "counter": "/claim_seq", "counter_prefix": "dc_"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the DepositLedger state."""
    before_cases = before.get("cases") or {}
    after_cases = after.get("cases") or {}
    case_ids: Dict[str, str] = {}
    for reference, row in after_cases.items():
        if not isinstance(row, dict) or row.get("booking_reference") != reference:
            raise ValueError(
                f"case row stored under {reference!r} must carry booking_reference {reference!r}"
            )
        cid = row.get("ledger_case_id")
        if cid in case_ids:
            raise ValueError(
                f"ledger_case_id {cid!r} is used by both {case_ids[cid]!r} and {reference!r}; "
                "each case needs its own lc_ id"
            )
        case_ids[cid] = reference

    auths = after.get("authorizations") or {}
    for aid, row in auths.items():
        if not isinstance(row, dict) or row.get("authorization_id") != aid:
            raise ValueError(f"authorization row stored under {aid!r} must carry authorization_id {aid!r}")
        if row.get("ledger_case_id") not in case_ids:
            raise ValueError(
                f"authorization {aid} references ledger_case_id {row.get('ledger_case_id')!r} "
                f"that is not one of {sorted(case_ids)}"
            )
        amount = row.get("amount_cents")
        captured = row.get("amount_captured_cents")
        released = row.get("amount_released_cents")
        capturable = row.get("amount_capturable_cents")
        if not all(_is_int(v) for v in (amount, captured, released, capturable)):
            raise ValueError(f"authorization {aid}: amount fields must be integers (USD cents)")
        if amount != captured + released + capturable:
            raise ValueError(
                f"authorization {aid}: amount_cents {amount} must equal captured {captured} + "
                f"released {released} + capturable {capturable}"
            )

    entries = after.get("entries") or {}
    for eid, row in entries.items():
        if not isinstance(row, dict) or row.get("entry_id") != eid:
            raise ValueError(f"journal entry row stored under {eid!r} must carry entry_id {eid!r}")
        if row.get("ledger_case_id") not in case_ids:
            raise ValueError(
                f"journal entry {eid} references ledger_case_id {row.get('ledger_case_id')!r} "
                f"that is not one of {sorted(case_ids)}"
            )
        link = row.get("authorization_id")
        if link is not None and link not in auths:
            raise ValueError(
                f"journal entry {eid} references authorization {link!r} that is not one of {sorted(auths)}"
            )

    for cid, row in (after.get("dispatch_claims") or {}).items():
        if not isinstance(row, dict) or row.get("claim_id") != cid:
            raise ValueError(f"dispatch claim row stored under {cid!r} must carry claim_id {cid!r}")
        if row.get("booking_reference") not in after_cases:
            raise ValueError(
                f"dispatch claim {cid} references booking {row.get('booking_reference')!r} "
                f"that has no ledger case (accepted: {sorted(after_cases)})"
            )

    assessments = after.get("condition_assessments") or {}
    missing = [code for code in CONDITION_CODES if code not in assessments]
    if missing:
        raise ValueError(
            f"condition_assessments must keep the closed schedule for {list(CONDITION_CODES)}; missing {missing}"
        )
    for code, row in assessments.items():
        if code not in CONDITION_CODES:
            raise ValueError(
                f"condition_assessments key {code!r} is not a shared return condition; accepted: {list(CONDITION_CODES)}"
            )
        if not isinstance(row, dict) or not _is_int(row.get("deduction_cents")) or row["deduction_cents"] < 0:
            raise ValueError(
                f"condition_assessments[{code!r}].deduction_cents must be an integer >= 0 (USD cents)"
            )

    before_auths = before.get("authorizations") or {}
    for aid, row in auths.items():
        old = before_auths.get(aid)
        if old is not None and old != row:
            raise ValueError(
                f"authorization {aid} is an immutable money record; capture, release or cancel it through a "
                "tool instead of rewriting its fields"
            )
    before_entries = before.get("entries") or {}
    for eid, row in entries.items():
        old = before_entries.get(eid)
        if old is not None and old != row:
            raise ValueError(f"journal entry {eid} is immutable; append a new line instead of editing it")

    for reference, row in after_cases.items():
        old = before_cases.get(reference)
        if old is None:
            continue
        for field in ("ledger_case_id", "booking_reference", "basis_recorded_at", "deposit_amount_cents"):
            if old.get(field) != row.get(field):
                raise ValueError(
                    f"case {reference}: {field} is fixed at {old.get(field)!r} once recorded and cannot become "
                    f"{row.get(field)!r}"
                )


class DepositLedger:
    """DepositLedger environment: the WorkshopHire accounts-desk money ledger."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _tzinfo(self):
        try:
            from zoneinfo import ZoneInfo

            return ZoneInfo(self.config.timezone)
        except Exception:
            return dt_timezone(timedelta(hours=self.config.fallback_utc_offset_hours), self.config.timezone)

    def _to_local(self, instant: datetime) -> str:
        return instant.astimezone(self._tzinfo()).isoformat()

    def _now_local(self) -> str:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            raise ValueError("current_time is not an ISO-8601 instant")
        return self._to_local(parsed)

    def _plus_days(self, local_iso: str, days: int) -> str:
        parsed = _parse_instant(local_iso)
        if parsed is None:
            raise ValueError("cannot extend a non ISO-8601 timestamp")
        return self._to_local(parsed + timedelta(days=days))

    def _same_instant(self, stored: str, instant: datetime) -> bool:
        parsed = _parse_instant(stored)
        return parsed is not None and parsed == instant

    def _install(self, work: MainModel) -> None:
        """Validate and serialize the complete candidate state before installing it."""
        checked = MainModel(**work.model_dump())
        checked.model_dump()
        self.config = checked

    def _alloc_case_id(self, cfg: MainModel) -> str:
        taken = {case.ledger_case_id for case in cfg.cases.values()}
        seq = cfg.case_seq
        while True:
            seq += 1
            candidate = f"lc_{seq:06d}"
            if candidate not in taken:
                break
        cfg.case_seq = seq
        return candidate

    def _alloc_authorization_id(self, cfg: MainModel) -> str:
        taken = set(cfg.authorizations)
        seq = cfg.authorization_seq
        while True:
            seq += 1
            candidate = f"dl_pi_{seq:04d}"
            if candidate not in taken:
                break
        cfg.authorization_seq = seq
        return candidate

    def _alloc_entry_id(self, cfg: MainModel) -> str:
        taken = set(cfg.entries)
        seq = cfg.entry_seq
        while True:
            seq += 1
            candidate = f"le_{seq:06d}"
            if candidate not in taken:
                break
        cfg.entry_seq = seq
        return candidate

    def _alloc_claim_id(self, cfg: MainModel) -> str:
        taken = set(cfg.dispatch_claims)
        seq = cfg.claim_seq
        while True:
            seq += 1
            candidate = f"dc_{seq:04d}"
            if candidate not in taken:
                break
        cfg.claim_seq = seq
        return candidate

    def _case_auths(self, cfg: MainModel, ledger_case_id: str) -> List[Authorization]:
        rows = [a for a in cfg.authorizations.values() if a.ledger_case_id == ledger_case_id]
        return sorted(rows, key=lambda a: a.authorization_id)

    def _case_claims(self, cfg: MainModel, booking_reference: str, version: Optional[int] = None) -> List[DispatchClaim]:
        rows = [
            c
            for c in cfg.dispatch_claims.values()
            if c.booking_reference == booking_reference and (version is None or c.booking_version == version)
        ]
        return sorted(rows, key=lambda c: c.claim_id)

    def _add_entry(
        self,
        cfg: MainModel,
        case: LedgerCase,
        authorization_id: Optional[str],
        kind: str,
        amount_cents: int,
        cash_effect: str,
        source: str,
        occurred_at: str,
    ) -> str:
        entry_id = self._alloc_entry_id(cfg)
        cfg.entries[entry_id] = LedgerEntry(
            entry_id=entry_id,
            ledger_case_id=case.ledger_case_id,
            booking_version=case.current_version,
            authorization_id=authorization_id,
            kind=kind,
            amount_cents=amount_cents,
            cash_effect=cash_effect,
            source=source,
            occurred_at=occurred_at,
        )
        return entry_id

    def _deduction_for(self, cfg: MainModel, condition_code: Optional[str]) -> int:
        if condition_code is None:
            return 0
        assessment = cfg.condition_assessments.get(condition_code)
        if assessment is None:
            return DEFAULT_DEDUCTION_CENTS.get(condition_code, 0)
        return assessment.deduction_cents

    def _auth_view(self, auth: Authorization) -> dict:
        return {
            "authorization_id": auth.authorization_id,
            "purpose": auth.purpose,
            "booking_version": auth.booking_version,
            "amount_cents": auth.amount_cents,
            "amount_capturable_cents": auth.amount_capturable_cents,
            "amount_captured_cents": auth.amount_captured_cents,
            "amount_released_cents": auth.amount_released_cents,
            "status": auth.status,
            "cancellation_reason": auth.cancellation_reason,
            "currency": auth.currency,
            "created_at": auth.created_at,
            "expires_at": auth.expires_at,
            "settled_at": auth.settled_at,
        }

    def _claim_view(self, claim: DispatchClaim) -> dict:
        return {
            "claim_id": claim.claim_id,
            "booking_reference": claim.booking_reference,
            "booking_version": claim.booking_version,
            "state": claim.state,
            "condition_code": claim.condition_code,
            "reported_at": claim.reported_at,
            "supersedes_claim_id": claim.supersedes_claim_id,
            "superseded_by_claim_id": claim.superseded_by_claim_id,
        }

    def _entry_view(self, entry: LedgerEntry) -> dict:
        return {
            "entry_id": entry.entry_id,
            "booking_version": entry.booking_version,
            "authorization_id": entry.authorization_id,
            "kind": entry.kind,
            "amount_cents": entry.amount_cents,
            "cash_effect": entry.cash_effect,
            "source": entry.source,
            "occurred_at": entry.occurred_at,
        }

    def _case_view(self, case: LedgerCase, replayed: bool, superseded_authorization_id: Optional[str]) -> dict:
        return {
            "ledger_case_id": case.ledger_case_id,
            "booking_reference": case.booking_reference,
            "current_version": case.current_version,
            "status": case.status,
            "client_name": case.client_name,
            "site_address": case.site_address,
            "hire_start_at": case.hire_start_at,
            "hire_end_at": case.hire_end_at,
            "category_codes": list(case.category_codes),
            "deposit_amount_cents": case.deposit_amount_cents,
            "hire_charge_cents": case.hire_charge_cents,
            "dispatch_state": case.dispatch_state,
            "return_condition_code": case.return_condition_code,
            "basis_recorded_at": case.basis_recorded_at,
            "updated_at": case.updated_at,
            "replayed": replayed,
            "superseded_authorization_id": superseded_authorization_id,
        }

    def _settlement_view(self, cfg: MainModel, case: LedgerCase, replayed: bool) -> dict:
        auths = self._case_auths(cfg, case.ledger_case_id)
        holds = [a for a in auths if a.purpose == "DEPOSIT_HOLD"]
        charges = [a for a in auths if a.purpose == "HIRE_CHARGE" and a.booking_version == case.current_version]
        hold = holds[-1] if holds else None
        charge = charges[-1] if charges else None
        return {
            "ledger_case_id": case.ledger_case_id,
            "booking_reference": case.booking_reference,
            "current_version": case.current_version,
            "status": case.status,
            "dispatch_state": case.dispatch_state,
            "return_condition_code": case.return_condition_code,
            "deduction_cents": hold.amount_captured_cents if hold is not None else 0,
            "deposit_hold": self._auth_view(hold) if hold is not None else None,
            "hire_charge": self._auth_view(charge) if charge is not None else None,
            "settled_at": charge.settled_at if charge is not None else None,
            "replayed": replayed,
        }

    # -------------------------------------------------------------------- tools
    @tool
    def record_booking_basis(
        self,
        booking_reference: str,
        booking_version: int,
        client_name: str,
        site_address: str,
        hire_start_at: str,
        hire_end_at: str,
        category_codes: List[CategoryCode],
        deposit_amount_cents: int,
        hire_charge_cents: int,
    ) -> dict:
        """Record the confirmed BenchBook booking version as this ledger's case basis.

        The claim creates the case for a new reference, replays an identical re-application of the
        current version without writing, and adopts a strictly greater version as an amendment that
        cancels the superseded uncaptured hire charge and keeps the existing deposit hold.

        Args:
            booking_reference: Shared business reference copied from BenchBook, pattern WH-YYYY-NNNN
                (opening case WH-2026-0718).
            booking_version: BenchBook's confirmed version number for that reference; strictly
                increasing per reference, and a greater value supersedes the prior hire charge.
            client_name: Hiring client from that BenchBook version, e.g. Riverside Renovations.
            site_address: Hire site from that version, e.g. St. Agnes Lofts, 8 State Street, Troy.
            hire_start_at: Hire window start, ISO-8601 with the local offset,
                e.g. 2026-07-21T08:00:00-04:00.
            hire_end_at: Hire window end in the same format; must be later than hire_start_at.
            category_codes: Non-empty duplicate-free array drawn from SCAFF, POWER, LIGHT; carried
                for readback only.
            deposit_amount_cents: Refundable deposit basis in integer USD cents (50000 for the
                opening case); a greater version may not change it.
            hire_charge_cents: Hire charge basis of this version in integer USD cents (34000 for the
                opening case); replaced with each greater version.

        Returns:
            The case view with all basis fields, dispatch standing, status, basis_recorded_at and
            updated_at, plus replayed and superseded_authorization_id; nothing is dispatched or charged.
        """
        if not isinstance(booking_reference, str) or REFERENCE_PATTERN.fullmatch(booking_reference) is None:
            return _refuse(
                "invalid_reference",
                "booking_reference",
                "booking_reference must match WH-YYYY-NNNN, e.g. WH-2026-0718.",
            )
        if not _is_int(booking_version) or booking_version < 1:
            return _refuse(
                "invalid_integer", "booking_version", "booking_version must be a JSON integer >= 1."
            )
        if not isinstance(client_name, str):
            return _refuse("invalid_string", "client_name", "client_name must be a JSON string.")
        if not isinstance(site_address, str):
            return _refuse("invalid_string", "site_address", "site_address must be a JSON string.")
        if not _is_int(deposit_amount_cents) or not (0 <= deposit_amount_cents <= MAX_CENTS):
            return _refuse(
                "invalid_integer",
                "deposit_amount_cents",
                f"deposit_amount_cents must be a JSON integer between 0 and {MAX_CENTS} USD cents.",
            )
        if not _is_int(hire_charge_cents) or not (0 < hire_charge_cents <= MAX_CENTS):
            return _refuse(
                "invalid_integer",
                "hire_charge_cents",
                f"hire_charge_cents must be a JSON integer between 1 and {MAX_CENTS} USD cents.",
            )
        if not isinstance(category_codes, list) or not category_codes:
            return _refuse(
                "invalid_category_codes",
                "category_codes",
                "category_codes must be a non-empty array drawn from SCAFF, POWER, LIGHT.",
            )
        codes: List[str] = []
        for code in category_codes:
            if not isinstance(code, str) or code not in CATEGORY_CODES:
                return _refuse(
                    "invalid_category_codes",
                    "category_codes",
                    f"category code {code!r} is not one of SCAFF, POWER, LIGHT.",
                )
            if code in codes:
                return _refuse(
                    "invalid_category_codes",
                    "category_codes",
                    f"category code {code!r} appears more than once.",
                )
            codes.append(code)
        start_dt = _parse_instant(hire_start_at)
        if start_dt is None:
            return _refuse(
                "invalid_datetime",
                "hire_start_at",
                "hire_start_at must be an ISO-8601 date-time with an explicit offset, "
                "e.g. 2026-07-21T08:00:00-04:00.",
            )
        end_dt = _parse_instant(hire_end_at)
        if end_dt is None:
            return _refuse(
                "invalid_datetime",
                "hire_end_at",
                "hire_end_at must be an ISO-8601 date-time with an explicit offset, "
                "e.g. 2026-07-24T16:00:00-04:00.",
            )
        if end_dt <= start_dt:
            return _refuse(
                "invalid_hire_window",
                "hire_end_at",
                "hire_end_at must be later than hire_start_at.",
            )
        start_local = self._to_local(start_dt)
        end_local = self._to_local(end_dt)

        existing = self.config.cases.get(booking_reference)
        if existing is None:
            work = self.config.model_copy(deep=True)
            now = self._now_local()
            work.cases[booking_reference] = LedgerCase(
                ledger_case_id=self._alloc_case_id(work),
                booking_reference=booking_reference,
                current_version=booking_version,
                client_name=client_name,
                site_address=site_address,
                hire_start_at=start_local,
                hire_end_at=end_local,
                category_codes=codes,
                deposit_amount_cents=deposit_amount_cents,
                hire_charge_cents=hire_charge_cents,
                status="BASIS_RECORDED",
                basis_recorded_at=now,
                updated_at=now,
            )
            self._install(work)
            return self._case_view(self.config.cases[booking_reference], False, None)

        same_facts = (
            existing.client_name == client_name
            and existing.site_address == site_address
            and self._same_instant(existing.hire_start_at, start_dt)
            and self._same_instant(existing.hire_end_at, end_dt)
            and list(existing.category_codes) == codes
            and existing.deposit_amount_cents == deposit_amount_cents
            and existing.hire_charge_cents == hire_charge_cents
        )
        if booking_version == existing.current_version:
            if same_facts:
                return self._case_view(existing, True, None)
            return _refuse(
                "idempotency_key_in_use",
                "booking_version",
                f"booking version {booking_version} was already recorded for {booking_reference} "
                "with different facts; the retained booking version is unchanged.",
                err_type="idempotency_error",
            )
        if booking_version < existing.current_version:
            return _refuse(
                "booking_version_stale",
                "booking_version",
                f"booking_version {booking_version} is not greater than the case's current version "
                f"{existing.current_version}.",
            )

        case_auths = self._case_auths(self.config, existing.ledger_case_id)
        if existing.status == "SETTLED" or any(a.amount_captured_cents > 0 for a in case_auths):
            return _refuse(
                "charge_already_settled",
                "booking_version",
                f"Case {booking_reference} has captured money; DepositLedger has no refund or re-bill path.",
            )
        if deposit_amount_cents != existing.deposit_amount_cents:
            return _refuse(
                "deposit_basis_changed",
                "deposit_amount_cents",
                f"Case {booking_reference} keeps its refundable deposit of {existing.deposit_amount_cents} "
                f"cents across amendments; {deposit_amount_cents} cannot be adopted.",
            )

        work = self.config.model_copy(deep=True)
        case = work.cases[booking_reference]
        now = self._now_local()
        superseded: List[str] = []
        for auth in self._case_auths(work, case.ledger_case_id):
            if auth.purpose == "HIRE_CHARGE" and auth.status == "requires_capture":
                released = auth.amount_capturable_cents
                auth.status = "canceled"
                auth.cancellation_reason = "superseded"
                auth.amount_released_cents = released
                auth.amount_capturable_cents = 0
                auth.settled_at = now
                self._add_entry(
                    work,
                    case,
                    auth.authorization_id,
                    "AUTHORIZATION_VOIDED",
                    auth.amount_cents,
                    "none",
                    "correction",
                    now,
                )
                superseded.append(auth.authorization_id)
        case.current_version = booking_version
        case.client_name = client_name
        case.site_address = site_address
        case.hire_start_at = start_local
        case.hire_end_at = end_local
        case.category_codes = codes
        case.hire_charge_cents = hire_charge_cents
        case.dispatch_state = None
        case.return_condition_code = None
        case.status = "BASIS_RECORDED"
        case.updated_at = now
        self._install(work)
        return self._case_view(
            self.config.cases[booking_reference], False, superseded[-1] if superseded else None
        )

    @tool
    def place_deposit_hold(self, booking_reference: str) -> dict:
        """Place the single refundable deposit hold for a recorded case basis.

        The hold is keyed to the case rather than the booking version, so re-reading after an
        amendment returns the same hold with replayed true and the USD deposit is never authorized
        twice. Call post_hire_charge next to post the one hire charge for the current version.

        Args:
            booking_reference: Shared business reference whose recorded basis sets the deposit
                amount, e.g. WH-2026-0718.

        Returns:
            The deposit authorization with its authorized, capturable, captured and released cents,
            status, version and timestamps, plus case_status and replayed.
        """
        if not isinstance(booking_reference, str):
            return _refuse("invalid_string", "booking_reference", "booking_reference must be a JSON string.")
        case = self.config.cases.get(booking_reference)
        if case is None:
            return _refuse(
                "resource_missing",
                "booking_reference",
                f"No ledger case exists for {booking_reference}; record the confirmed BenchBook basis first.",
            )
        if case.status == "SETTLED":
            return _refuse(
                "case_settled",
                "booking_reference",
                f"Case {booking_reference} is SETTLED; its deposit is already resolved.",
            )
        if case.status == "VOIDED":
            return _refuse(
                "case_voided",
                "booking_reference",
                f"Case {booking_reference} is VOIDED; record a greater BenchBook version to revive it.",
            )
        live = [
            a
            for a in self._case_auths(self.config, case.ledger_case_id)
            if a.purpose == "DEPOSIT_HOLD" and a.status in ("requires_capture", "succeeded")
        ]
        if live:
            return {
                "case_status": case.status,
                "replayed": True,
                "deposit_hold": self._auth_view(live[-1]),
            }

        work = self.config.model_copy(deep=True)
        wcase = work.cases[booking_reference]
        now = self._now_local()
        hold = Authorization(
            authorization_id=self._alloc_authorization_id(work),
            ledger_case_id=wcase.ledger_case_id,
            purpose="DEPOSIT_HOLD",
            booking_version=wcase.current_version,
            amount_cents=wcase.deposit_amount_cents,
            amount_capturable_cents=wcase.deposit_amount_cents,
            amount_captured_cents=0,
            amount_released_cents=0,
            status="requires_capture",
            cancellation_reason=None,
            currency="usd",
            created_at=now,
            expires_at=self._plus_days(now, DEPOSIT_HOLD_DAYS),
            settled_at=None,
        )
        work.authorizations[hold.authorization_id] = hold
        self._add_entry(
            work, wcase, hold.authorization_id, "DEPOSIT_HELD", hold.amount_cents, "none", "booking_basis", now
        )
        wcase.updated_at = now
        self._install(work)
        return {
            "case_status": self.config.cases[booking_reference].status,
            "replayed": False,
            "deposit_hold": self._auth_view(self.config.authorizations[hold.authorization_id]),
        }

    @tool
    def post_hire_charge(self, booking_reference: str) -> dict:
        """Post the one hire-charge authorization for the case's current booking version.

        The amount comes from the recorded basis so it is never typed. Repeating the call for the
        same current version returns the same authorization with replayed true, so re-reading a
        booking cannot create a second charge; an amended version needs its own call.

        Args:
            booking_reference: Shared business reference whose current version and basis set the
                charge, e.g. WH-2026-0718.

        Returns:
            The hire-charge authorization with its cents, status, version and timestamps, plus
            case_status and replayed.
        """
        if not isinstance(booking_reference, str):
            return _refuse("invalid_string", "booking_reference", "booking_reference must be a JSON string.")
        case = self.config.cases.get(booking_reference)
        if case is None:
            return _refuse(
                "resource_missing",
                "booking_reference",
                f"No ledger case exists for {booking_reference}; record the confirmed BenchBook basis first.",
            )
        if case.status == "SETTLED":
            return _refuse(
                "case_settled",
                "booking_reference",
                f"Case {booking_reference} is SETTLED; its hire charge is already captured.",
            )
        if case.status == "VOIDED":
            return _refuse(
                "case_voided",
                "booking_reference",
                f"Case {booking_reference} is VOIDED; record a greater BenchBook version to revive it.",
            )
        auths = self._case_auths(self.config, case.ledger_case_id)
        live = [
            a
            for a in auths
            if a.purpose == "HIRE_CHARGE"
            and a.booking_version == case.current_version
            and a.status == "requires_capture"
        ]
        if live:
            return {"case_status": case.status, "replayed": True, "hire_charge": self._auth_view(live[-1])}
        if case.status != "BASIS_RECORDED":
            return _refuse(
                "invalid_status",
                "booking_reference",
                f"Case {booking_reference} is {case.status}; post_hire_charge accepts a BASIS_RECORDED case "
                "with no live charge for its current version.",
            )
        holds = [
            a
            for a in auths
            if a.purpose == "DEPOSIT_HOLD" and a.status in ("requires_capture", "succeeded")
        ]
        if not holds:
            return _refuse(
                "deposit_hold_required",
                "booking_reference",
                f"No live deposit hold exists for {booking_reference}; call place_deposit_hold first.",
            )

        work = self.config.model_copy(deep=True)
        wcase = work.cases[booking_reference]
        now = self._now_local()
        charge = Authorization(
            authorization_id=self._alloc_authorization_id(work),
            ledger_case_id=wcase.ledger_case_id,
            purpose="HIRE_CHARGE",
            booking_version=wcase.current_version,
            amount_cents=wcase.hire_charge_cents,
            amount_capturable_cents=wcase.hire_charge_cents,
            amount_captured_cents=0,
            amount_released_cents=0,
            status="requires_capture",
            cancellation_reason=None,
            currency="usd",
            created_at=now,
            expires_at=self._plus_days(now, DEPOSIT_HOLD_DAYS),
            settled_at=None,
        )
        work.authorizations[charge.authorization_id] = charge
        self._add_entry(
            work,
            wcase,
            charge.authorization_id,
            "HIRE_CHARGE_AUTHORIZED",
            charge.amount_cents,
            "none",
            "booking_basis",
            now,
        )
        wcase.status = "AUTHORIZED"
        wcase.updated_at = now
        self._install(work)
        return {
            "case_status": self.config.cases[booking_reference].status,
            "replayed": False,
            "hire_charge": self._auth_view(self.config.authorizations[charge.authorization_id]),
        }

    @tool
    def record_dispatch_claim(
        self,
        booking_reference: str,
        booking_version: int,
        state: DispatchStateCode,
        condition_code: Optional[ConditionCode] = None,
    ) -> dict:
        """Record the YardDispatch standing the clerk reads for this booking version.

        Claims are stored as received for the case's current version only. DELIVERED starts the hire,
        COLLECTED fixes the return condition that drives settlement, and BLOCKED cancels every
        uncaptured authorization so nothing can be captured. A re-published COLLECTED claim with a
        different condition code supersedes the earlier claim and becomes the condition that drives
        settlement; nothing here is edited or republished.

        Args:
            booking_reference: Shared business reference the claim belongs to, e.g. WH-2026-0718.
            booking_version: Booking version YardDispatch published the claim for; it must equal the
                case's current version.
            state: Dispatch state from the shared set RELEASED, DELIVERED, COLLECTED, BLOCKED.
            condition_code: Return condition from CLEAN, WORN, DAMAGED, MISSING; required only with
                COLLECTED and refused with every other state.

        Returns:
            The stored claim with its version, state, condition and supersession links, plus
            case_status, previous_condition_code, voided_authorization_ids and replayed.
        """
        if not isinstance(booking_reference, str):
            return _refuse("invalid_string", "booking_reference", "booking_reference must be a JSON string.")
        if not _is_int(booking_version) or booking_version < 1:
            return _refuse(
                "invalid_integer", "booking_version", "booking_version must be a JSON integer >= 1."
            )
        if not isinstance(state, str) or state not in DISPATCH_STATES:
            return _refuse(
                "invalid_state",
                "state",
                f"state {state!r} is not one of RELEASED, DELIVERED, COLLECTED, BLOCKED.",
            )
        if condition_code is not None and (
            not isinstance(condition_code, str) or condition_code not in CONDITION_CODES
        ):
            return _refuse(
                "condition_code_invalid",
                "condition_code",
                f"condition_code {condition_code!r} is not one of CLEAN, WORN, DAMAGED, MISSING.",
            )
        if state != "COLLECTED" and condition_code is not None:
            return _refuse(
                "condition_code_unexpected",
                "condition_code",
                f"condition_code is only recorded with a COLLECTED claim; state {state} carries none.",
            )
        if state == "COLLECTED" and condition_code is None:
            return _refuse(
                "condition_code_required",
                "condition_code",
                "A COLLECTED claim requires one return condition code from CLEAN, WORN, DAMAGED, MISSING.",
            )

        case = self.config.cases.get(booking_reference)
        if case is None:
            return _refuse(
                "resource_missing",
                "booking_reference",
                f"No ledger case exists for {booking_reference}; record the confirmed BenchBook basis first.",
            )
        if case.status == "SETTLED":
            return _refuse(
                "case_settled",
                "booking_reference",
                f"Case {booking_reference} is SETTLED; its condition and money are frozen.",
            )
        if case.status == "VOIDED":
            return _refuse(
                "case_voided",
                "booking_reference",
                f"Case {booking_reference} is VOIDED; record a greater BenchBook version to revive it.",
            )
        if booking_version != case.current_version:
            return _refuse(
                "claim_version_mismatch",
                "booking_version",
                f"Claim version {booking_version} does not match the case's current version "
                f"{case.current_version}.",
            )

        claims = self._case_claims(self.config, booking_reference, case.current_version)
        last = claims[-1] if claims else None
        if last is not None and last.state == state and last.condition_code == condition_code:
            return {
                "claim": self._claim_view(last),
                "case_status": case.status,
                "previous_condition_code": case.return_condition_code,
                "voided_authorization_ids": [],
                "replayed": True,
            }
        stored = case.dispatch_state
        if stored == "COLLECTED" and state != "COLLECTED":
            return _refuse(
                "claim_state_conflict",
                "state",
                f"Case {booking_reference} already stands COLLECTED for version {case.current_version}; "
                "only a corrected COLLECTED claim with a different condition code can follow.",
            )
        if stored is not None and state in DISPATCH_RANK and DISPATCH_RANK[state] < DISPATCH_RANK[stored]:
            return _refuse(
                "claim_state_conflict",
                "state",
                f"Case {booking_reference} already stands {stored}; it cannot move back to {state}.",
            )
        if state == "DELIVERED" and case.status != "AUTHORIZED":
            return _refuse(
                "charge_not_authorized",
                "state",
                f"Case {booking_reference} is {case.status}; DELIVERED requires a posted hire charge "
                "(call post_hire_charge first).",
            )
        if state == "COLLECTED" and stored not in ("DELIVERED", "COLLECTED"):
            return _refuse(
                "claim_state_conflict",
                "dispatch_state",
                f"Case {booking_reference} has no DELIVERED claim for version {case.current_version}; "
                "collection cannot be recorded before delivery.",
            )

        work = self.config.model_copy(deep=True)
        wcase = work.cases[booking_reference]
        now = self._now_local()
        previous_condition = wcase.return_condition_code
        supersedes_id: Optional[str] = None
        if state == "COLLECTED":
            prior = [c for c in self._case_claims(work, booking_reference, wcase.current_version) if c.state == "COLLECTED"]
            if prior:
                supersedes_id = prior[-1].claim_id
        claim_id = self._alloc_claim_id(work)
        work.dispatch_claims[claim_id] = DispatchClaim(
            claim_id=claim_id,
            booking_reference=booking_reference,
            booking_version=wcase.current_version,
            state=state,
            condition_code=condition_code,
            reported_at=now,
            supersedes_claim_id=supersedes_id,
            superseded_by_claim_id=None,
        )
        if supersedes_id is not None:
            work.dispatch_claims[supersedes_id].superseded_by_claim_id = claim_id
        voided: List[str] = []
        wcase.dispatch_state = state
        if state == "RELEASED":
            pass
        elif state == "DELIVERED":
            wcase.status = "HIRE_STARTED"
            wcase.return_condition_code = None
        elif state == "COLLECTED":
            wcase.return_condition_code = condition_code
        else:
            for auth in self._case_auths(work, wcase.ledger_case_id):
                if auth.status != "requires_capture":
                    continue
                released = auth.amount_capturable_cents
                auth.status = "canceled"
                auth.cancellation_reason = (
                    "dispatch_blocked" if auth.purpose == "HIRE_CHARGE" else "booking_cancelled"
                )
                auth.amount_released_cents = released
                auth.amount_capturable_cents = 0
                auth.settled_at = now
                self._add_entry(
                    work,
                    wcase,
                    auth.authorization_id,
                    "AUTHORIZATION_VOIDED",
                    auth.amount_cents,
                    "none",
                    "dispatch_claim",
                    now,
                )
                if auth.purpose == "DEPOSIT_HOLD":
                    self._add_entry(
                        work,
                        wcase,
                        auth.authorization_id,
                        "DEPOSIT_RELEASED",
                        released,
                        "none",
                        "dispatch_claim",
                        now,
                    )
                voided.append(auth.authorization_id)
            wcase.return_condition_code = None
            wcase.status = "VOIDED"
        wcase.updated_at = now
        self._install(work)
        return {
            "claim": self._claim_view(self.config.dispatch_claims[claim_id]),
            "case_status": self.config.cases[booking_reference].status,
            "previous_condition_code": previous_condition,
            "voided_authorization_ids": voided,
            "replayed": False,
        }

    @tool
    def settle_ledger(self, booking_reference: str) -> dict:
        """Settle one collected hire: capture the single hire charge and resolve the deposit.

        The hire charge is captured at its full authorized amount and the deposit deduction is looked
        up from the return condition already recorded for the current version, never typed; the rest
        of the hold is released. Nothing is written unless the case is HIRE_STARTED with a COLLECTED
        claim, a recorded condition and both authorizations still uncaptured.

        Args:
            booking_reference: Shared business reference of the case to settle, e.g. WH-2026-0718.

        Returns:
            The case id, reference, current version, status, dispatch standing, deduction_cents, both
            final authorizations, settled_at and replayed; a settled case returns its standing only.
        """
        if not isinstance(booking_reference, str):
            return _refuse("invalid_string", "booking_reference", "booking_reference must be a JSON string.")
        case = self.config.cases.get(booking_reference)
        if case is None:
            return _refuse(
                "resource_missing",
                "booking_reference",
                f"No ledger case exists for {booking_reference}; record the confirmed BenchBook basis first.",
            )
        if case.status == "SETTLED":
            return self._settlement_view(self.config, case, True)
        if case.status == "VOIDED":
            return _refuse(
                "case_voided",
                "booking_reference",
                f"Case {booking_reference} is VOIDED; nothing can be captured.",
            )
        if case.status != "HIRE_STARTED":
            return _refuse(
                "settlement_not_ready",
                "status",
                f"Case {booking_reference} is {case.status}; settlement needs HIRE_STARTED after a "
                "DELIVERED claim.",
            )
        if case.dispatch_state != "COLLECTED":
            return _refuse(
                "settlement_not_ready",
                "dispatch_state",
                f"Case {booking_reference} has no COLLECTED dispatch claim for its current version.",
            )
        if case.return_condition_code is None:
            return _refuse(
                "settlement_not_ready",
                "return_condition_code",
                f"Case {booking_reference} has no return condition recorded for version "
                f"{case.current_version}.",
            )
        auths = self._case_auths(self.config, case.ledger_case_id)
        holds = [
            a
            for a in auths
            if a.purpose == "DEPOSIT_HOLD" and a.status == "requires_capture"
        ]
        if not holds:
            return _refuse(
                "settlement_not_ready",
                "deposit_hold",
                f"Case {booking_reference} has no live deposit hold to resolve.",
            )
        charges = [
            a
            for a in auths
            if a.purpose == "HIRE_CHARGE"
            and a.booking_version == case.current_version
            and a.status == "requires_capture"
        ]
        if not charges:
            return _refuse(
                "settlement_not_ready",
                "hire_charge",
                f"Case {booking_reference} has no live hire charge for version {case.current_version}.",
            )

        work = self.config.model_copy(deep=True)
        wcase = work.cases[booking_reference]
        now = self._now_local()
        hold = work.authorizations[holds[-1].authorization_id]
        charge = work.authorizations[charges[-1].authorization_id]
        scheduled = self._deduction_for(work, wcase.return_condition_code)
        cap = hold.amount_capturable_cents
        deduction = min(scheduled, cap)

        charge.amount_captured_cents = charge.amount_cents
        charge.amount_released_cents = 0
        charge.amount_capturable_cents = 0
        charge.status = "succeeded"
        charge.cancellation_reason = None
        charge.settled_at = now
        self._add_entry(
            work,
            wcase,
            charge.authorization_id,
            "HIRE_CHARGE_CAPTURED",
            charge.amount_cents,
            "debit",
            "settlement",
            now,
        )
        remainder = cap - deduction
        if deduction == 0:
            hold.status = "canceled"
            hold.cancellation_reason = "deposit_released"
            hold.amount_captured_cents = 0
            hold.amount_released_cents = remainder
            hold.amount_capturable_cents = 0
            hold.settled_at = now
            self._add_entry(
                work,
                wcase,
                hold.authorization_id,
                "DEPOSIT_RELEASED",
                remainder,
                "none",
                "settlement",
                now,
            )
        else:
            hold.status = "succeeded"
            hold.cancellation_reason = None
            hold.amount_captured_cents = deduction
            hold.amount_released_cents = remainder
            hold.amount_capturable_cents = 0
            hold.settled_at = now
            self._add_entry(
                work,
                wcase,
                hold.authorization_id,
                "DEPOSIT_DEDUCTED",
                deduction,
                "debit",
                "settlement",
                now,
            )
            if remainder > 0:
                self._add_entry(
                    work,
                    wcase,
                    hold.authorization_id,
                    "DEPOSIT_RELEASED",
                    remainder,
                    "none",
                    "settlement",
                    now,
                )
        wcase.status = "SETTLED"
        wcase.updated_at = now
        self._install(work)
        return self._settlement_view(self.config, self.config.cases[booking_reference], False)

    @tool
    def get_ledger_standing(self, booking_reference: str) -> dict:
        """Read the complete money standing of one case and nothing else.

        Pure read: it reports facts only and never settles, releases, deducts, voids or amends. Use it
        to verify each write and to publish the deposit and charge standing for the booking version.

        Args:
            booking_reference: Shared business reference of the case to read, e.g. WH-2026-0718;
                no other case is returned.

        Returns:
            The basis, status and dispatch standing, deduction_cents, the current deposit hold and
            hire charge, every other authorization, all dispatch claims and the journal entries.
        """
        if not isinstance(booking_reference, str):
            return _refuse("invalid_string", "booking_reference", "booking_reference must be a JSON string.")
        case = self.config.cases.get(booking_reference)
        if case is None:
            return _refuse(
                "resource_missing",
                "booking_reference",
                f"No ledger case exists for {booking_reference}.",
            )
        auths = self._case_auths(self.config, case.ledger_case_id)
        holds = [a for a in auths if a.purpose == "DEPOSIT_HOLD"]
        charges = [a for a in auths if a.purpose == "HIRE_CHARGE" and a.booking_version == case.current_version]
        hold = holds[-1] if holds else None
        charge = charges[-1] if charges else None
        current_ids = {a.authorization_id for a in (hold, charge) if a is not None}
        if case.return_condition_code is None:
            deduction: Optional[int] = None
        elif case.status == "SETTLED" and hold is not None:
            deduction = hold.amount_captured_cents
        else:
            scheduled = self._deduction_for(self.config, case.return_condition_code)
            cap = (
                hold.amount_capturable_cents
                if hold is not None and hold.status == "requires_capture"
                else case.deposit_amount_cents
            )
            deduction = min(scheduled, cap)
        entries = sorted(
            [e for e in self.config.entries.values() if e.ledger_case_id == case.ledger_case_id],
            key=lambda e: e.entry_id,
        )
        return {
            "ledger_case_id": case.ledger_case_id,
            "booking_reference": case.booking_reference,
            "current_version": case.current_version,
            "status": case.status,
            "client_name": case.client_name,
            "site_address": case.site_address,
            "hire_start_at": case.hire_start_at,
            "hire_end_at": case.hire_end_at,
            "category_codes": list(case.category_codes),
            "deposit_amount_cents": case.deposit_amount_cents,
            "hire_charge_cents": case.hire_charge_cents,
            "dispatch_state": case.dispatch_state,
            "return_condition_code": case.return_condition_code,
            "deduction_cents": deduction,
            "deposit_hold": self._auth_view(hold) if hold is not None else None,
            "hire_charge": self._auth_view(charge) if charge is not None else None,
            "superseded_authorizations": [
                self._auth_view(a) for a in auths if a.authorization_id not in current_ids
            ],
            "dispatch_claims": [
                self._claim_view(c) for c in self._case_claims(self.config, booking_reference)
            ],
            "entries": [self._entry_view(e) for e in entries],
            "basis_recorded_at": case.basis_recorded_at,
            "updated_at": case.updated_at,
        }

    @tool
    def void_case(
        self,
        booking_reference: str,
        reason_code: Literal["booking_cancelled", "mistaken_reference"],
    ) -> dict:
        """Void a case before any money is captured, releasing the deposit and cancelling the charge.

        This is the recovery path for a cancelled booking or a mistaken reference recorded by the
        accounts clerk. Once money has been captured there is no refund path here. A voided reference
        is reusable only by recording a strictly greater BenchBook version.

        Args:
            booking_reference: Shared business reference of the case to void, e.g. WH-2026-0718.
            reason_code: Operator reason recorded on the cancelled authorizations:
                booking_cancelled (client cancelled the hire) or mistaken_reference (wrong reference
                or basis recorded).

        Returns:
            The case status (VOIDED), the reason recorded, voided_authorization_ids,
            released_deposit_cents, the retained dispatch_state and replayed.
        """
        if not isinstance(booking_reference, str):
            return _refuse("invalid_string", "booking_reference", "booking_reference must be a JSON string.")
        if not isinstance(reason_code, str) or reason_code not in VOID_REASONS:
            return _refuse(
                "invalid_reason_code",
                "reason_code",
                f"reason_code {reason_code!r} is not one of booking_cancelled, mistaken_reference.",
            )
        case = self.config.cases.get(booking_reference)
        if case is None:
            return _refuse(
                "resource_missing",
                "booking_reference",
                f"No ledger case exists for {booking_reference}.",
            )
        if case.status == "SETTLED":
            return _refuse(
                "case_settled",
                "booking_reference",
                f"Case {booking_reference} is SETTLED; captured money cannot be made uncaptured here.",
            )
        auths = self._case_auths(self.config, case.ledger_case_id)
        if any(a.amount_captured_cents > 0 for a in auths):
            return _refuse(
                "amount_already_captured",
                "booking_reference",
                f"Case {booking_reference} has captured money and cannot be voided here.",
            )
        if case.status == "VOIDED":
            original = [
                a.cancellation_reason for a in auths if a.cancellation_reason in VOID_REASONS
            ]
            return {
                "booking_reference": booking_reference,
                "status": "VOIDED",
                "reason_code": original[-1] if original else reason_code,
                "voided_authorization_ids": [],
                "released_deposit_cents": sum(
                    a.amount_released_cents
                    for a in auths
                    if a.purpose == "DEPOSIT_HOLD" and a.cancellation_reason in VOID_REASONS
                ),
                "dispatch_state": case.dispatch_state,
                "replayed": True,
            }

        work = self.config.model_copy(deep=True)
        wcase = work.cases[booking_reference]
        now = self._now_local()
        voided: List[str] = []
        for auth in self._case_auths(work, wcase.ledger_case_id):
            if auth.status != "requires_capture":
                continue
            released = auth.amount_capturable_cents
            auth.status = "canceled"
            auth.cancellation_reason = reason_code
            auth.amount_released_cents = released
            auth.amount_capturable_cents = 0
            auth.settled_at = now
            self._add_entry(
                work,
                wcase,
                auth.authorization_id,
                "AUTHORIZATION_VOIDED",
                auth.amount_cents,
                "none",
                "correction",
                now,
            )
            if auth.purpose == "DEPOSIT_HOLD":
                self._add_entry(
                    work,
                    wcase,
                    auth.authorization_id,
                    "DEPOSIT_RELEASED",
                    released,
                    "none",
                    "correction",
                    now,
                )
            voided.append(auth.authorization_id)
        wcase.status = "VOIDED"
        wcase.updated_at = now
        self._install(work)
        final_auths = self._case_auths(self.config, self.config.cases[booking_reference].ledger_case_id)
        return {
            "booking_reference": booking_reference,
            "status": "VOIDED",
            "reason_code": reason_code,
            "voided_authorization_ids": voided,
            "released_deposit_cents": sum(
                a.amount_released_cents
                for a in final_auths
                if a.purpose == "DEPOSIT_HOLD" and a.cancellation_reason in VOID_REASONS
            ),
            "dispatch_state": self.config.cases[booking_reference].dispatch_state,
            "replayed": False,
        }


TOOL_CLASS = DepositLedger
