"""RevQuotes -- Harborline Software deal-desk quote approval ledger.

Priya Raman (senior revenue operations analyst) reads quote families and versions,
confirms which deal-desk approval covers the current version and USD amount, sets
aside cancelled prior quotes, and appends reconciliation or hold notes without
changing the approval block.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

QuoteStatus = Literal[
    "Draft", "InReview", "Approved", "Rejected", "Cancelled", "Superseded", "Expired"
]
ApprovalStatus = Literal["Pending", "Approved", "Rejected", "Recalled"]
NoteOutcome = Literal["reconciled", "consent_hold", "approval_hold"]

QUOTE_STATUSES = (
    "Draft",
    "InReview",
    "Approved",
    "Rejected",
    "Cancelled",
    "Superseded",
    "Expired",
)
INACTIVE_STATUSES = ("Cancelled", "Superseded", "Expired")
NOTE_OUTCOMES = ("reconciled", "consent_hold", "approval_hold")
OPERATOR = "Priya Raman"


# ---------------------------------------------------------------------------
# Entity models
# ---------------------------------------------------------------------------


class Quote(BaseModel):
    """Commercial document family; rolls up the status of its current version."""

    quote_number: str = Field(description="Ledger key and business reference, e.g. Q-2026-0412.")
    quote_type: Literal["Renewal", "New", "Amendment"] = Field(
        description="Commercial document kind; Renewal for every seeded family."
    )
    account_ref: str = Field(description="Opaque ACC business reference stored verbatim.")
    account_name: str = Field(description="Display-only account name; never an identity key.")
    primary_contact_ref: str = Field(description="Opaque CON business reference recorded on the quote.")
    currency_code: str = Field(description="ISO currency code for every amount on the family.")
    term_start: str = Field(description="Inclusive first day of the quoted term (YYYY-MM-DD).")
    term_end: str = Field(description="Inclusive last day of the quoted term (YYYY-MM-DD).")
    current_version_number: int = Field(ge=1, description="Version returned by default and targeted by a usable approval.")
    quote_status: QuoteStatus = Field(description="Family rollup of the current version's status.")
    created_on: str = Field(description="Instant the family entered the ledger, with offset.")


class QuoteVersion(BaseModel):
    """The exact document and amount a deal-desk approval authorises."""

    quote_number: str = Field(description="Owning quote family.")
    version_number: int = Field(ge=1, description="Version ordinal starting at 1.")
    version_status: QuoteStatus = Field(description="Status of this version.")
    net_amount: float = Field(ge=0, allow_inf_nan=False, description="Net-of-discount amount at 2 decimals.")
    currency_code: str = Field(description="Currency of net_amount.")
    amount_basis: str = Field(description="States that net_amount is the figure an approval authorises.")
    approval_ref: Optional[str] = Field(description="Attached approval ref, or null when none.")
    approved_on: Optional[str] = Field(description="Decision date of the attached approval, or null.")
    superseded_by_version_number: Optional[int] = Field(description="Replacing version, or null for the current one.")
    created_on: str = Field(description="Instant the version entered the ledger, with offset.")


class Approval(BaseModel):
    """The deal desk's immutable decision bound to one quote version."""

    approval_ref: str = Field(description="Ledger key of the decision, e.g. APR-7712.")
    target_quote_number: str = Field(description="Quote family the decision authorises.")
    target_version_number: int = Field(ge=1, description="Version inside the target family the decision authorises.")
    approval_status: ApprovalStatus = Field(description="Decision status.")
    submitted_on: str = Field(description="Calendar date the version was submitted to the deal desk.")
    decided_on: str = Field(description="Calendar date the decision was made.")
    approved_amount: float = Field(ge=0, allow_inf_nan=False, description="Amount the decision authorises.")
    currency_code: str = Field(description="Currency of approved_amount.")
    decided_by: str = Field(description="Deal-desk approver identity and role.")
    decision_note: str = Field(description="Free-text rationale recorded with the decision.")


class ReconciliationNote(BaseModel):
    """Append-only, attributed operator note; superseded_by_note_ref is computed at read time."""

    note_id: str = Field(description="Ledger-allocated identifier, RN-0001 upward.")
    quote_ref: str = Field(description="Quote family the note was written against, stored exactly as sent.")
    quote_version_number: Optional[int] = Field(default=None, description="Version examined, when supplied.")
    author: str = Field(description="Attributed author; always the signed-in operator.")
    created_at: str = Field(description="Creation instant rendered with the Chicago offset.")
    outcome: Optional[NoteOutcome] = Field(default=None, description="Operator-claimed outcome when supplied.")
    note_text: Optional[str] = Field(default=None, description="Free text stored verbatim when supplied.")
    approval_checked: Optional[bool] = Field(default=None, description="Operator assertion, stored only when supplied.")
    consent_checked: Optional[bool] = Field(default=None, description="Operator assertion, stored only when supplied.")
    sent_message_ref: Optional[str] = Field(default=None, description="Opaque RevMailbox reference, not validated.")
    clean_grid_row_ref: Optional[str] = Field(default=None, description="Opaque RevCleanGrid row reference, not validated.")
    supersedes_note_ref: Optional[str] = Field(default=None, description="Earlier note this one retires.")


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _seed_quotes() -> Dict[str, Quote]:
    return {
        "Q-2026-0412": Quote(
            quote_number="Q-2026-0412",
            quote_type="Renewal",
            account_ref="ACC-10482",
            account_name="Cobalt Ridge Logistics",
            primary_contact_ref="CON-7781",
            currency_code="USD",
            term_start="2026-07-01",
            term_end="2026-07-31",
            current_version_number=3,
            quote_status="Approved",
            created_on="2026-06-24T11:15:00-05:00",
        ),
        "Q-2025-1187": Quote(
            quote_number="Q-2025-1187",
            quote_type="Renewal",
            account_ref="ACC-10482",
            account_name="Cobalt Ridge Logistics",
            primary_contact_ref="CON-7781",
            currency_code="USD",
            term_start="2026-01-01",
            term_end="2026-12-31",
            current_version_number=1,
            quote_status="Cancelled",
            created_on="2025-11-20T15:30:00-06:00",
        ),
        "Q-2026-0419": Quote(
            quote_number="Q-2026-0419",
            quote_type="Renewal",
            account_ref="ACC-10489",
            account_name="Cobalt Ridge Logistics Group",
            primary_contact_ref="CON-7782",
            currency_code="USD",
            term_start="2026-08-01",
            term_end="2026-08-31",
            current_version_number=1,
            quote_status="Draft",
            created_on="2026-07-14T09:20:00-05:00",
        ),
    }


def _seed_quote_versions() -> Dict[str, QuoteVersion]:
    rows: List[QuoteVersion] = [
        QuoteVersion(
            quote_number="Q-2026-0412",
            version_number=1,
            version_status="Superseded",
            net_amount=52000.00,
            currency_code="USD",
            amount_basis="net",
            approval_ref=None,
            approved_on=None,
            superseded_by_version_number=2,
            created_on="2026-05-12T09:40:00-05:00",
        ),
        QuoteVersion(
            quote_number="Q-2026-0412",
            version_number=2,
            version_status="Superseded",
            net_amount=50000.00,
            currency_code="USD",
            amount_basis="net",
            approval_ref=None,
            approved_on=None,
            superseded_by_version_number=3,
            created_on="2026-06-10T14:20:00-05:00",
        ),
        QuoteVersion(
            quote_number="Q-2026-0412",
            version_number=3,
            version_status="Approved",
            net_amount=48000.00,
            currency_code="USD",
            amount_basis="net",
            approval_ref="APR-7712",
            approved_on="2026-07-08",
            superseded_by_version_number=None,
            created_on="2026-07-01T10:05:00-05:00",
        ),
        QuoteVersion(
            quote_number="Q-2025-1187",
            version_number=1,
            version_status="Cancelled",
            net_amount=45000.00,
            currency_code="USD",
            amount_basis="net",
            approval_ref="APR-6620",
            approved_on="2025-12-15",
            superseded_by_version_number=None,
            created_on="2025-11-20T15:35:00-06:00",
        ),
        QuoteVersion(
            quote_number="Q-2026-0419",
            version_number=1,
            version_status="Draft",
            net_amount=21500.00,
            currency_code="USD",
            amount_basis="net",
            approval_ref=None,
            approved_on=None,
            superseded_by_version_number=None,
            created_on="2026-07-14T09:20:00-05:00",
        ),
    ]
    return {f"{v.quote_number}:{v.version_number}": v for v in rows}


def _seed_approvals() -> Dict[str, Approval]:
    return {
        "APR-7712": Approval(
            approval_ref="APR-7712",
            target_quote_number="Q-2026-0412",
            target_version_number=3,
            approval_status="Approved",
            submitted_on="2026-07-01",
            decided_on="2026-07-08",
            approved_amount=48000.00,
            currency_code="USD",
            decided_by="Deal Desk Approver - M. Okafor",
            decision_note="Approved at 48,000.00 USD net for the July 2026 renewal term.",
        ),
        "APR-6620": Approval(
            approval_ref="APR-6620",
            target_quote_number="Q-2025-1187",
            target_version_number=1,
            approval_status="Approved",
            submitted_on="2025-12-09",
            decided_on="2025-12-15",
            approved_amount=45000.00,
            currency_code="USD",
            decided_by="Deal Desk Approver - M. Okafor",
            decision_note="Approved at 45,000.00 USD net for the 2026 annual term; the quote was later cancelled.",
        ),
    }


class MainModel(BaseModel):
    """Complete RevQuotes ledger state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Member clock.")
    time_zone: str = Field(default="America/Chicago", description="Zone used to render note timestamps.")
    note_seq: int = Field(default=0, ge=0, description="Last allocated reconciliation note sequence number.")
    quotes: Dict[str, Quote] = Field(default_factory=_seed_quotes, description="Quote families by quote number.")
    quote_versions: Dict[str, QuoteVersion] = Field(
        default_factory=_seed_quote_versions, description="Quote versions keyed quoteNumber:versionNumber."
    )
    approvals: Dict[str, Approval] = Field(default_factory=_seed_approvals, description="Deal-desk approvals by ref.")
    reconciliation_notes: Dict[str, ReconciliationNote] = Field(
        default_factory=dict, description="Append-only reconciliation notes by note id."
    )


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/quotes", "/quote_versions", "/approvals"],
    "advance": ["/quotes", "/quote_versions", "/approvals"],
    "protected": [
        "/current_time",
        "/time_zone",
        "/reconciliation_notes",
        "/quotes/*/quote_number",
        "/quotes/*/quote_type",
        "/quotes/*/account_ref",
        "/quotes/*/primary_contact_ref",
        "/quotes/*/currency_code",
        "/quotes/*/term_start",
        "/quotes/*/term_end",
        "/quotes/*/created_on",
        "/quote_versions/*/quote_number",
        "/quote_versions/*/version_number",
        "/quote_versions/*/net_amount",
        "/quote_versions/*/currency_code",
        "/quote_versions/*/amount_basis",
        "/quote_versions/*/created_on",
        "/approvals/*/approval_ref",
        "/approvals/*/target_quote_number",
        "/approvals/*/target_version_number",
        "/approvals/*/approved_amount",
        "/approvals/*/currency_code",
        "/approvals/*/decided_on",
    ],
    "collections": {
        "/quotes": {"key": "quote_number"},
        "/approvals": {"key": "approval_ref"},
        "/reconciliation_notes": {"key": "note_id", "counter": "/note_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (raises ValueError)."""
    quotes = after.get("quotes") or {}
    versions = after.get("quote_versions") or {}
    approvals = after.get("approvals") or {}

    for qn, old in (before.get("quotes") or {}).items():
        new = quotes.get(qn)
        if new is None:
            raise ValueError(f"quote {qn}: quote families cannot be deleted from the ledger.")
        for field in (
            "quote_number",
            "quote_type",
            "account_ref",
            "primary_contact_ref",
            "currency_code",
            "term_start",
            "term_end",
            "created_on",
        ):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"quote {qn} field {field}: immutable; keep {old.get(field)!r} instead of {new.get(field)!r}."
                )

    for key, old in (before.get("quote_versions") or {}).items():
        new = versions.get(key)
        if new is None:
            raise ValueError(f"quote version {key}: versions cannot be deleted from the ledger.")
        for field in ("quote_number", "version_number", "net_amount", "currency_code", "amount_basis", "created_on"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"quote version {key} field {field}: immutable; keep {old.get(field)!r} instead of {new.get(field)!r}."
                )

    if mode == "advance":
        for qn in quotes:
            if qn not in (before.get("quotes") or {}):
                raise ValueError(f"quote {qn}: Advance cannot create quote families; Seed one instead.")

    for qn, quote in quotes.items():
        family = {k: v for k, v in versions.items() if v.get("quote_number") == qn}
        if not family:
            raise ValueError(f"quote {qn}: must have at least one version in /quote_versions.")
        numbers = sorted(v["version_number"] for v in family.values())
        current = quote.get("current_version_number")
        if current not in numbers:
            raise ValueError(
                f"quote {qn} field current_version_number: {current!r} is not one of its versions {numbers}."
            )
        current_row = next(v for v in family.values() if v["version_number"] == current)
        if quote.get("quote_status") != current_row.get("version_status"):
            raise ValueError(
                f"quote {qn} field quote_status: must equal version {current} status "
                f"{current_row.get('version_status')!r}, not {quote.get('quote_status')!r}."
            )

    for key, version in versions.items():
        qn = version.get("quote_number")
        if qn not in quotes:
            raise ValueError(f"quote version {key} field quote_number: no quote family {qn!r} exists.")
        family_numbers = sorted(
            v["version_number"] for v in versions.values() if v.get("quote_number") == qn
        )
        superseded_by = version.get("superseded_by_version_number")
        if superseded_by is not None:
            if superseded_by not in family_numbers:
                raise ValueError(
                    f"quote version {key} field superseded_by_version_number: {superseded_by!r} is not in "
                    f"{family_numbers}."
                )
            if version.get("version_status") != "Superseded":
                raise ValueError(
                    f"quote version {key} field version_status: must be 'Superseded' because version "
                    f"{superseded_by} replaced it, not {version.get('version_status')!r}."
                )
        elif quotes[qn].get("current_version_number") != version.get("version_number"):
            raise ValueError(
                f"quote version {key} field superseded_by_version_number: only current version "
                f"{quotes[qn].get('current_version_number')} may be null; give {superseded_by!r} a successor."
            )
        approval_ref = version.get("approval_ref")
        if approval_ref is not None:
            approval = approvals.get(approval_ref)
            if approval is None:
                raise ValueError(
                    f"quote version {key} field approval_ref: no approval {approval_ref!r} exists in /approvals."
                )
            if (
                approval.get("target_quote_number") != qn
                or approval.get("target_version_number") != version.get("version_number")
            ):
                raise ValueError(
                    f"quote version {key} field approval_ref: {approval_ref} targets "
                    f"{approval.get('target_quote_number')} v{approval.get('target_version_number')}, "
                    f"not {qn} v{version.get('version_number')}."
                )
            if approval.get("approved_amount") != version.get("net_amount") or approval.get(
                "currency_code"
            ) != version.get("currency_code"):
                raise ValueError(
                    f"quote version {key} field net_amount: {version.get('net_amount')!r} "
                    f"{version.get('currency_code')} must equal approval {approval_ref} amount "
                    f"{approval.get('approved_amount')!r} {approval.get('currency_code')}."
                )
            if version.get("approved_on") != approval.get("decided_on"):
                raise ValueError(
                    f"quote version {key} field approved_on: must equal {approval_ref} decided_on "
                    f"{approval.get('decided_on')!r}, not {version.get('approved_on')!r}."
                )

    for ref, approval in approvals.items():
        tq = approval.get("target_quote_number")
        if tq not in quotes:
            raise ValueError(f"approval {ref} field target_quote_number: no quote family {tq!r} exists.")
        target_key = f"{tq}:{approval.get('target_version_number')}"
        if target_key not in versions:
            raise ValueError(
                f"approval {ref} field target_version_number: quote {tq} has no version "
                f"{approval.get('target_version_number')!r}."
            )

    notes = after.get("reconciliation_notes") or {}
    superseded = set()
    for note_id, note in notes.items():
        qref = note.get("quote_ref")
        if qref not in quotes:
            raise ValueError(f"note {note_id} field quote_ref: no quote family {qref!r} exists.")
        vnum = note.get("quote_version_number")
        if vnum is not None and f"{qref}:{vnum}" not in versions:
            raise ValueError(
                f"note {note_id} field quote_version_number: quote {qref} has no version {vnum!r}."
            )
        target = note.get("supersedes_note_ref")
        if target is not None:
            if target not in notes:
                raise ValueError(
                    f"note {note_id} field supersedes_note_ref: no note {target!r} exists; use an existing note id."
                )
            if target in superseded:
                raise ValueError(
                    f"note {note_id} field supersedes_note_ref: note {target} is already superseded."
                )
            superseded.add(target)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _error(status: int, code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "status": status, "error": error}


def _invalid(message: str, field: str) -> dict:
    return _error(400, "INVALID_INPUT", message, field)


def _instant(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _version_payload(version: QuoteVersion) -> dict:
    return {
        "versionNumber": version.version_number,
        "versionStatus": version.version_status,
        "netAmount": version.net_amount,
        "currencyCode": version.currency_code,
        "amountBasis": version.amount_basis,
        "approvalRef": version.approval_ref,
        "approvedOn": version.approved_on,
        "supersededByVersionNumber": version.superseded_by_version_number,
        "createdOn": version.created_on,
    }


def _version_compact(version: QuoteVersion) -> dict:
    return {
        "versionNumber": version.version_number,
        "versionStatus": version.version_status,
        "netAmount": version.net_amount,
        "approvalRef": version.approval_ref,
        "approvedOn": version.approved_on,
        "supersededByVersionNumber": version.superseded_by_version_number,
    }


def _approval_payload(approval: Approval) -> dict:
    return {
        "approvalRef": approval.approval_ref,
        "targetQuoteNumber": approval.target_quote_number,
        "targetVersionNumber": approval.target_version_number,
        "approvalStatus": approval.approval_status,
        "submittedOn": approval.submitted_on,
        "decidedOn": approval.decided_on,
        "approvedAmount": approval.approved_amount,
        "currencyCode": approval.currency_code,
        "decidedBy": approval.decided_by,
        "decisionNote": approval.decision_note,
    }


def _approval_block(approval: Approval) -> dict:
    return {
        "approvalRef": approval.approval_ref,
        "approvalStatus": approval.approval_status,
        "decidedOn": approval.decided_on,
        "approvedAmount": approval.approved_amount,
        "currencyCode": approval.currency_code,
    }


def _note_payload(note: ReconciliationNote, superseded_by: Optional[str] = None) -> dict:
    payload = {
        "noteId": note.note_id,
        "quoteRef": note.quote_ref,
    }
    if note.quote_version_number is not None:
        payload["quoteVersionNumber"] = note.quote_version_number
    payload["author"] = note.author
    payload["createdAt"] = note.created_at
    if note.outcome is not None:
        payload["outcome"] = note.outcome
    if note.note_text is not None:
        payload["noteText"] = note.note_text
    if note.approval_checked is not None:
        payload["approvalChecked"] = note.approval_checked
    if note.consent_checked is not None:
        payload["consentChecked"] = note.consent_checked
    if note.sent_message_ref is not None:
        payload["sentMessageRef"] = note.sent_message_ref
    if note.clean_grid_row_ref is not None:
        payload["cleanGridRowRef"] = note.clean_grid_row_ref
    if note.supersedes_note_ref is not None:
        payload["supersedesNoteRef"] = note.supersedes_note_ref
    if superseded_by is not None:
        payload["supersededByNoteRef"] = superseded_by
    return payload


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class RevQuotes:
    """Deal-desk quote approval ledger."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _family_versions(self, quote_number: str) -> List[QuoteVersion]:
        return sorted(
            (v for v in self.config.quote_versions.values() if v.quote_number == quote_number),
            key=lambda v: v.version_number,
        )

    def _find_version(self, quote_number: str, version_number: int) -> Optional[QuoteVersion]:
        return self.config.quote_versions.get(f"{quote_number}:{version_number}")

    def _approval_for(self, version: Optional[QuoteVersion]) -> Optional[Approval]:
        if version is None or version.approval_ref is None:
            return None
        return self.config.approvals.get(version.approval_ref)

    def _now_in_zone(self) -> str:
        stamp = _instant(self.config.current_time)
        try:
            zone = ZoneInfo(self.config.time_zone)
        except Exception:
            zone = timezone(timedelta(hours=-5))
        return stamp.astimezone(zone).isoformat()

    def _superseders(self) -> Dict[str, str]:
        links: Dict[str, str] = {}
        for note in self.config.reconciliation_notes.values():
            if note.supersedes_note_ref is not None:
                links.setdefault(note.supersedes_note_ref, note.note_id)
        return links

    def validate_authoring(self, before: dict, after: dict, mode: str) -> None:
        validate_authoring(before, after, mode)

    # -- tools --------------------------------------------------------------

    @tool
    def search_quotes(
        self,
        account_ref: Optional[str] = None,
        primary_contact_ref: Optional[str] = None,
        quote_number: Optional[str] = None,
        quote_status: Optional[str] = None,
        include_inactive: object = False,
    ) -> dict:
        """Search quote families by the business references carried from other systems.

        Every supplied filter is an exact, case-sensitive match on the stored value and
        filters combine with AND; account names and contact names are never matched.
        Cancelled, Superseded and Expired families are omitted unless include_inactive is
        true, while a supplied quote_status filters exactly and overrides include_inactive.

        Args:
            account_ref: Opaque ACC reference, e.g. ACC-10482.
            primary_contact_ref: Opaque CON reference recorded on the quote, e.g. CON-7781.
            quote_number: Full quote number, e.g. Q-2026-0412.
            quote_status: Exact family status: Draft, InReview, Approved, Rejected,
                Cancelled, Superseded or Expired.
            include_inactive: JSON boolean (true/false); when true, also return Cancelled,
                Superseded and Expired families. Defaults to false. A JSON string, number
                or other non-boolean type is refused with 400 INVALID_INPUT.

        Returns:
            {"totalSize", "done", "records"} ordered by quoteNumber ascending, each row
            carrying quoteNumber, currentVersionNumber, quoteStatus, netAmount, currencyCode,
            accountRef, primaryContactRef and the current version's approvalRef/approvalStatus.
        """
        for field, value in (
            ("account_ref", account_ref),
            ("primary_contact_ref", primary_contact_ref),
            ("quote_number", quote_number),
            ("quote_status", quote_status),
        ):
            if value is not None and not isinstance(value, str):
                return _invalid(f"{field} must be a string.", field)
        if not isinstance(include_inactive, bool):
            return _invalid(
                "include_inactive must be a JSON boolean (true or false), not a string or number.",
                "include_inactive",
            )
        if quote_status is not None and quote_status not in QUOTE_STATUSES:
            return _invalid(
                "quote_status must be one of " + ", ".join(QUOTE_STATUSES) + ".",
                "quote_status",
            )

        rows = []
        for quote in sorted(self.config.quotes.values(), key=lambda q: q.quote_number):
            if account_ref is not None and quote.account_ref != account_ref:
                continue
            if primary_contact_ref is not None and quote.primary_contact_ref != primary_contact_ref:
                continue
            if quote_number is not None and quote.quote_number != quote_number:
                continue
            if quote_status is not None:
                if quote.quote_status != quote_status:
                    continue
            elif not include_inactive and quote.quote_status in INACTIVE_STATUSES:
                continue
            current = self._find_version(quote.quote_number, quote.current_version_number)
            approval = self._approval_for(current)
            rows.append(
                {
                    "quoteNumber": quote.quote_number,
                    "quoteType": quote.quote_type,
                    "accountRef": quote.account_ref,
                    "accountName": quote.account_name,
                    "primaryContactRef": quote.primary_contact_ref,
                    "currencyCode": quote.currency_code,
                    "termStart": quote.term_start,
                    "termEnd": quote.term_end,
                    "currentVersionNumber": quote.current_version_number,
                    "quoteStatus": quote.quote_status,
                    "netAmount": current.net_amount if current is not None else None,
                    "approvalRef": current.approval_ref if current is not None else None,
                    "approvalStatus": approval.approval_status if approval is not None else None,
                }
            )
        return {"totalSize": len(rows), "done": True, "records": rows}

    @tool
    def get_quote(
        self,
        quote_number: str,
        version_number: object = None,
    ) -> dict:
        """Read one quote family with a chosen version, its approval block and the version list.

        The read is factual: no usability verdict, staleness or expiry is computed. The
        requested version's approval block reports only the approval attached to that
        version, so the older APR-6620 on another quote must be read with get_approval.

        Args:
            quote_number: Quote family key, e.g. Q-2026-0412.
            version_number: JSON integer version to read (>= 1); defaults to the family's
                currentVersionNumber. Any non-integer JSON type, including a numeric string
                or a boolean, is refused with 400 INVALID_INPUT naming the field and nothing
                is read.

        Returns:
            The family fields plus "version" (status, netAmount, currencyCode, amountBasis,
            approvalRef, approvedOn, supersededByVersionNumber), "approval" (compact block or
            null) and "versions" (compact ascending history).
        """
        if not isinstance(quote_number, str):
            return _invalid("quote_number must be a string.", "quote_number")
        if version_number is not None:
            if isinstance(version_number, bool) or not isinstance(version_number, int):
                return _invalid(
                    "version_number must be a JSON integer, not a string, boolean or other type.",
                    "version_number",
                )
        quote = self.config.quotes.get(quote_number)
        if quote is None:
            return _error(
                404,
                "NOT_FOUND",
                f"No quote with quoteNumber {quote_number} exists in the ledger.",
                "quote_number",
            )
        family = self._family_versions(quote_number)
        wanted = quote.current_version_number if version_number is None else version_number
        version = self._find_version(quote_number, wanted)
        if version is None:
            return _error(
                404,
                "NOT_FOUND",
                f"Quote {quote_number} has no version {wanted}.",
                "version_number",
            )
        approval = self._approval_for(version)
        return {
            "quoteNumber": quote.quote_number,
            "quoteType": quote.quote_type,
            "accountRef": quote.account_ref,
            "accountName": quote.account_name,
            "primaryContactRef": quote.primary_contact_ref,
            "currencyCode": quote.currency_code,
            "termStart": quote.term_start,
            "termEnd": quote.term_end,
            "currentVersionNumber": quote.current_version_number,
            "quoteStatus": quote.quote_status,
            "createdOn": quote.created_on,
            "version": _version_payload(version),
            "approval": _approval_block(approval) if approval is not None else None,
            "versions": [_version_compact(v) for v in family],
        }


    @tool
    def list_quote_versions(self, quote_number: str) -> dict:
        """List the full version history of one quote family, ascending by version number.

        Superseded and Draft versions are always included so the approved current version
        can be told apart from its predecessors and an approval's target version is
        visible. No verdict about which approval is usable is computed.

        Args:
            quote_number: Quote family key, e.g. Q-2026-0412.

        Returns:
            {"quoteNumber", "currentVersionNumber", "totalSize", "done", "versions"} where
            each version carries versionNumber, versionStatus, netAmount, currencyCode,
            amountBasis, approvalRef, approvedOn, supersededByVersionNumber and createdOn.
        """
        if not isinstance(quote_number, str):
            return _invalid("quote_number must be a string.", "quote_number")
        quote = self.config.quotes.get(quote_number)
        if quote is None:
            return _error(
                404,
                "NOT_FOUND",
                f"No quote with quoteNumber {quote_number} exists in the ledger.",
                "quote_number",
            )
        family = self._family_versions(quote_number)
        return {
            "quoteNumber": quote.quote_number,
            "currentVersionNumber": quote.current_version_number,
            "totalSize": len(family),
            "done": True,
            "versions": [_version_payload(v) for v in family],
        }

    @tool
    def get_approval(self, approval_ref: str) -> dict:
        """Read one deal-desk approval: its target quote and version, status, dates and amount.

        The read is deliberately factual and returns no usability, staleness or expiry
        verdict. Compare targetQuoteNumber/targetVersionNumber with get_quote's
        quoteNumber/currentVersionNumber and approvedAmount with the version netAmount.

        Args:
            approval_ref: Approval ledger key, e.g. APR-7712 or the older APR-6620 taken
                from get_quote or search_quotes.

        Returns:
            The approval object with approvalRef, targetQuoteNumber, targetVersionNumber,
            approvalStatus, submittedOn, decidedOn, approvedAmount, currencyCode, decidedBy
            and decisionNote.
        """
        if not isinstance(approval_ref, str):
            return _invalid("approval_ref must be a string.", "approval_ref")
        approval = self.config.approvals.get(approval_ref)
        if approval is None:
            return _error(
                404,
                "NOT_FOUND",
                f"No approval with approvalRef {approval_ref} exists in the ledger.",
                "approval_ref",
            )
        return _approval_payload(approval)

    @tool
    def record_reconciliation_note(
        self,
        quote_ref: str,
        quote_version_number: object = None,
        outcome: Optional[str] = None,
        note_text: Optional[str] = None,
        approval_checked: object = None,
        consent_checked: object = None,
        sent_message_ref: Optional[str] = None,
        clean_grid_row_ref: Optional[str] = None,
        supersedes_note_ref: Optional[str] = None,
    ) -> dict:
        """Append one immutable reconciliation or hold note to a quote family's note log.

        The note is stored exactly as sent against whatever existing quote is named, so a
        wrong-but-existing quote or omitted business fields still commit with status 200;
        only list_reconciliation_notes reveals the target and the omissions. Recording a
        note never approves, rejects, issues, cancels or re-targets anything and never
        touches a quote, version or approval field.

        Args:
            quote_ref: Quote family the note is written against, e.g. Q-2026-0412; must
                already exist in the ledger.
            quote_version_number: JSON integer version examined, e.g. 3; must exist in that
                family and is not defaulted when omitted. Any non-integer JSON type, including
                a numeric string or a boolean, is refused with 400 INVALID_INPUT naming the
                field and no note is written.
            outcome: One of reconciled, consent_hold, approval_hold; omitted stays absent.
            note_text: Free-text account of what was checked, stored verbatim.
            approval_checked: JSON boolean operator assertion that the internal approval was
                checked; stored only when supplied, and a string, number or other non-boolean
                type is refused with 400 INVALID_INPUT and no note is written.
            consent_checked: JSON boolean operator assertion that the separate opt-out check
                was done; stored only when supplied, and a string, number or other non-boolean
                type is refused with 400 INVALID_INPUT and no note is written.
            sent_message_ref: Opaque RevMailbox message reference, stored verbatim.
            clean_grid_row_ref: Opaque RevCleanGrid row reference, stored verbatim.
            supersedes_note_ref: Existing note id this note retires, possibly on another
                quote; a note already superseded cannot be superseded twice.

        Returns:
            {"success": true, "status": 200, "note": {...}} with the ledger-allocated noteId,
            author, createdAt in the Chicago offset and only the fields that were supplied.
        """
        if not isinstance(quote_ref, str):
            return _invalid("quote_ref must be a string.", "quote_ref")
        version_value: Optional[int] = None
        if quote_version_number is not None:
            if isinstance(quote_version_number, bool) or not isinstance(quote_version_number, int):
                return _invalid(
                    "quote_version_number must be a JSON integer, not a string, boolean or other type.",
                    "quote_version_number",
                )
            version_value = quote_version_number
        for field, value in (
            ("outcome", outcome),
            ("note_text", note_text),
            ("sent_message_ref", sent_message_ref),
            ("clean_grid_row_ref", clean_grid_row_ref),
            ("supersedes_note_ref", supersedes_note_ref),
        ):
            if value is not None and not isinstance(value, str):
                return _invalid(f"{field} must be a string.", field)
        for field, value in (
            ("approval_checked", approval_checked),
            ("consent_checked", consent_checked),
        ):
            if value is not None and not isinstance(value, bool):
                return _invalid(
                    f"{field} must be a JSON boolean (true or false), not a string or number.",
                    field,
                )

        quote = self.config.quotes.get(quote_ref)
        if quote is None:
            return _error(
                404,
                "NOT_FOUND",
                f"No quote with quoteNumber {quote_ref} exists in the ledger.",
                "quote_ref",
            )
        if version_value is not None and self._find_version(quote_ref, version_value) is None:
            return _error(
                404,
                "NOT_FOUND",
                f"Quote {quote_ref} has no version {version_value}.",
                "quote_version_number",
            )
        if outcome is not None and outcome not in NOTE_OUTCOMES:
            return _invalid(
                "outcome must be one of " + ", ".join(NOTE_OUTCOMES) + ".",
                "outcome",
            )
        if supersedes_note_ref is not None:
            if supersedes_note_ref not in self.config.reconciliation_notes:
                return _error(
                    404,
                    "NOT_FOUND",
                    f"No reconciliation note with noteId {supersedes_note_ref} exists.",
                    "supersedes_note_ref",
                )
            if supersedes_note_ref in self._superseders():
                return _error(
                    409,
                    "ALREADY_SUPERSEDED",
                    f"Note {supersedes_note_ref} is already superseded; name the current note instead.",
                    "supersedes_note_ref",
                )

        sequence = self.config.note_seq
        while True:
            sequence += 1
            note_id = f"RN-{sequence:04d}"
            if note_id not in self.config.reconciliation_notes:
                break

        note_fields = {
            "note_id": note_id,
            "quote_ref": quote_ref,
            "author": OPERATOR,
            "created_at": self._now_in_zone(),
        }
        if version_value is not None:
            note_fields["quote_version_number"] = version_value
        if outcome is not None:
            note_fields["outcome"] = outcome
        if note_text is not None:
            note_fields["note_text"] = note_text
        if approval_checked is not None:
            note_fields["approval_checked"] = approval_checked
        if consent_checked is not None:
            note_fields["consent_checked"] = consent_checked
        if sent_message_ref is not None:
            note_fields["sent_message_ref"] = sent_message_ref
        if clean_grid_row_ref is not None:
            note_fields["clean_grid_row_ref"] = clean_grid_row_ref
        if supersedes_note_ref is not None:
            note_fields["supersedes_note_ref"] = supersedes_note_ref

        try:
            note = ReconciliationNote(**note_fields)
            candidate = self.config.model_dump()
            candidate["note_seq"] = sequence
            candidate["reconciliation_notes"][note.note_id] = note.model_dump()
            new_state = MainModel(**candidate)
        except Exception as exc:  # pragma: no cover - defensive
            return _invalid(f"The note could not be recorded: {exc}", "note_text")
        self.config = new_state
        return {"success": True, "status": 200, "note": _note_payload(note)}

    @tool
    def list_reconciliation_notes(
        self,
        quote_ref: str,
        include_superseded: object = True,
    ) -> dict:
        """Read one quote family's reconciliation note log, oldest first.

        A retired note stays readable with its supersededByNoteRef, so a note that landed
        on the wrong quote, or a later corrective note, remains visible. Fields omitted when
        the note was written are absent here rather than null or defaulted.

        Args:
            quote_ref: Quote family whose note log is read, e.g. Q-2026-0412 or the
                wrong-target Q-2025-1187; must exist in the ledger.
            include_superseded: JSON boolean; when true (default) notes retired by a later
                note are shown with their supersededByNoteRef, when false only current notes
                are returned. A string, number or other non-boolean type is refused with 400
                INVALID_INPUT.

        Returns:
            {"totalSize", "done", "records"} ordered oldest to newest, each record carrying
            noteId, quoteRef, author, createdAt, the supplied outcome, noteText, check flags
            and opaque refs, plus supersedesNoteRef/supersededByNoteRef when present.
        """
        if not isinstance(quote_ref, str):
            return _invalid("quote_ref must be a string.", "quote_ref")
        if not isinstance(include_superseded, bool):
            return _invalid(
                "include_superseded must be a JSON boolean (true or false), not a string or number.",
                "include_superseded",
            )
        if quote_ref not in self.config.quotes:
            return _error(
                404,
                "NOT_FOUND",
                f"No quote with quoteNumber {quote_ref} exists in the ledger.",
                "quote_ref",
            )
        links = self._superseders()
        notes = [n for n in self.config.reconciliation_notes.values() if n.quote_ref == quote_ref]
        notes.sort(key=lambda n: (_instant(n.created_at), n.note_id))
        records = []
        for note in notes:
            retired_by = links.get(note.note_id)
            if not include_superseded and retired_by is not None:
                continue
            records.append(_note_payload(note, retired_by))
        return {"totalSize": len(records), "done": True, "records": records}


DATABASE_SCHEMA = [Quote, QuoteVersion, Approval, ReconciliationNote, MainModel]

TOOL_CLASS = RevQuotes
