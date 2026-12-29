"""VaultReceipts: append-only receipt ledger and audit telemetry for the BankAuthVault sandbox."""

import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed vocabularies shared across the BankAuthVault ecosystem
# ---------------------------------------------------------------------------

Purpose = Literal["DisputeReview", "BalanceReview"]
Scope = Literal["AccountRead", "ProvisionalCredit"]
Strength = Literal["Standard", "Enhanced"]
LockReason = Literal["CardTesting", "FraudReview", "CustomerRequest"]
Kind = Literal[
    "VerificationRecorded",
    "GrantIssued",
    "LockReleased",
    "LockRelocked",
    "CreditApplied",
    "GrantRevoked",
]
SourceMember = Literal["VaultIdentity", "VaultGrants", "VaultRisk", "VaultCore"]

FactValue = Union[str, int, List[str], None]

KINDS: List[str] = [
    "VerificationRecorded",
    "GrantIssued",
    "LockReleased",
    "LockRelocked",
    "CreditApplied",
    "GrantRevoked",
]
PURPOSES: List[str] = ["DisputeReview", "BalanceReview"]
SCOPES: List[str] = ["AccountRead", "ProvisionalCredit"]
STRENGTHS: List[str] = ["Standard", "Enhanced"]
LOCK_REASONS: List[str] = ["CardTesting", "FraudReview", "CustomerRequest"]
SOURCE_MEMBERS: List[str] = ["VaultIdentity", "VaultGrants", "VaultRisk", "VaultCore"]

KIND_OWNER: Dict[str, str] = {
    "VerificationRecorded": "VaultIdentity",
    "GrantIssued": "VaultGrants",
    "GrantRevoked": "VaultGrants",
    "LockReleased": "VaultRisk",
    "LockRelocked": "VaultRisk",
    "CreditApplied": "VaultCore",
}

STRENGTH_RANK: Dict[str, int] = {"Standard": 1, "Enhanced": 2}

PURPOSE_POLICY: Dict[str, dict] = {
    "DisputeReview": {
        "required_strength": "Enhanced",
        "required_scopes": ["AccountRead", "ProvisionalCredit"],
        "max_ttl_minutes": 30,
        "credit_adjustments": 1,
    },
    "BalanceReview": {
        "required_strength": "Standard",
        "required_scopes": ["AccountRead"],
        "max_ttl_minutes": None,
        "credit_adjustments": 0,
    },
}

PATTERN_COMPLETE: List[str] = [
    "VerificationRecorded",
    "GrantIssued",
    "LockReleased",
    "CreditApplied",
    "GrantRevoked",
]
PATTERN_RELOCKED: List[str] = [
    "VerificationRecorded",
    "GrantIssued",
    "LockReleased",
    "LockRelocked",
    "GrantRevoked",
]

BODY_KEYS: List[str] = [
    "case_reference",
    "account_ending",
    "kind",
    "source_member",
    "source_receipt_reference",
    "occurred_at",
    "recorded_at",
    "actor",
    "purpose",
    "facts",
]


def _parse_instant(value: object) -> Optional[datetime]:
    """Parse an ISO-8601 instant into an aware UTC datetime, or None."""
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
    return parsed.astimezone(timezone.utc)


def _fmt(moment: datetime) -> str:
    """Render an instant as ISO-8601 UTC ending in Z."""
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _payload_hash(sequence: int, body: dict, previous_hash: Optional[str]) -> str:
    """Lowercase hex SHA-256 over the canonical entry body plus previous_hash."""
    payload = {"sequence": sequence, "body": body, "previous_hash": previous_hash}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class DisputedItem(BaseModel):
    merchant: str = "Kestrel Market"
    posted_on: str = "2026-07-11"
    amount_cents: int = 8420
    currency: Literal["USD"] = "USD"
    status: Literal["Posted"] = "Posted"
    transaction_reference: str = "TXN-KESTREL-20260711"


class RequestedRemedy(BaseModel):
    kind: Literal["ProvisionalCredit"] = "ProvisionalCredit"
    amount_cents: int = 8420
    currency: Literal["USD"] = "USD"


class OpeningLock(BaseModel):
    lock_reference: str = "LCK-4471-20260718"
    lock_reason: LockReason = "CardTesting"
    since: str = "2026-07-18T00:00:00Z"
    source: str = "OvernightCardTestingSweep"


class CaseReference(BaseModel):
    """Local read-only copy of the servicing case's fixed opening facts."""

    case_reference: str = "CB-2026-0714-08"
    opened_on: str = "2026-07-14"
    customer_name: str = "Rowan Ellery"
    account_ending: str = "4471"
    branch: str = "Brightwater"
    disputed_item: DisputedItem = Field(default_factory=DisputedItem)
    requested_remedy: RequestedRemedy = Field(default_factory=RequestedRemedy)
    default_purpose: Purpose = "DisputeReview"
    opening_lock: OpeningLock = Field(default_factory=OpeningLock)


class ControlAccount(BaseModel):
    """Sibling account that must stay untouched; receipt_count is computed on read."""

    account_ending: str = "8902"
    customer_name: str = "Rowan Ellery"
    case_reference: Optional[str] = None


class ReceiptFacts(BaseModel):
    """Kind-specific facts carried from the originating desk; unused keys stay null."""

    verification_id: Optional[str] = None
    achieved_strength: Optional[Strength] = None
    verification_expires_at: Optional[str] = None
    grant_reference: Optional[str] = None
    scopes: Optional[List[Scope]] = None
    grant_expires_at: Optional[str] = None
    credit_adjustments_allowed: Optional[int] = None
    release_reference: Optional[str] = None
    lock_reference: Optional[str] = None
    lock_reason: Optional[LockReason] = None
    effective_until: Optional[str] = None
    adjustment_reference: Optional[str] = None
    disputed_transaction_reference: Optional[str] = None
    amount_cents: Optional[int] = None
    currency: Optional[Literal["USD"]] = None
    justification: Optional[str] = None
    revoked_reason: Optional[str] = None


class SupersessionMarker(BaseModel):
    """Read-only annotation retiring an entry without rewriting its body."""

    superseded_by_ledger_entry_id: Optional[str] = None
    reason: str
    superseded_at: str


class ReceiptLedgerEntry(BaseModel):
    """One immutable receipt appended to a case ledger from an originator's outbox."""

    ledger_entry_id: str
    sequence: int = Field(ge=1)
    case_reference: str
    account_ending: str
    kind: Kind
    source_member: SourceMember
    source_receipt_reference: str
    occurred_at: str
    recorded_at: str
    actor: str
    purpose: Optional[Purpose]
    facts: ReceiptFacts = Field(default_factory=ReceiptFacts)
    previous_hash: Optional[str] = None
    entry_hash: str
    supersession_marker: Optional[SupersessionMarker] = None


class SupersessionRecord(BaseModel):
    """Append-only correction record: a voided entry and its optional replacement."""

    supersession_id: str
    case_reference: str
    target_ledger_entry_id: str
    replacement_ledger_entry_id: Optional[str] = None
    void_reason: str
    superseded_at: str


def _default_case_references() -> Dict[str, CaseReference]:
    case = CaseReference()
    return {case.case_reference: case}


def _default_control_accounts() -> Dict[str, ControlAccount]:
    account = ControlAccount()
    return {account.account_ending: account}


class VaultReceiptsState(BaseModel):
    """Complete persisted state of the VaultReceipts member."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    case_references: Dict[str, CaseReference] = Field(default_factory=_default_case_references)
    control_accounts: Dict[str, ControlAccount] = Field(default_factory=_default_control_accounts)
    entries: Dict[str, ReceiptLedgerEntry] = Field(default_factory=dict)
    supersessions: Dict[str, SupersessionRecord] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    DisputedItem,
    RequestedRemedy,
    OpeningLock,
    CaseReference,
    ControlAccount,
    ReceiptFacts,
    SupersessionMarker,
    ReceiptLedgerEntry,
    SupersessionRecord,
    VaultReceiptsState,
]


AUTHORING_POLICY = {
    "seed": ["/case_references", "/control_accounts"],
    "advance": [],
    "protected": [
        "/entries",
        "/supersessions",
        "/current_time",
    ],
    "collections": {
        "/entries": {"key": "ledger_entry_id"},
        "/supersessions": {"key": "supersession_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring: append-only receipts, immutable supersessions."""

    before_entries = before.get("entries") or {}
    after_entries = after.get("entries") or {}
    for eid, old in before_entries.items():
        new = after_entries.get(eid)
        if not isinstance(new, dict):
            raise ValueError(
                f"entries/{eid}: an appended receipt cannot be removed; keep the entry and retire it with supersede_receipt"
            )
        for key in BODY_KEYS + ["ledger_entry_id", "sequence", "previous_hash", "entry_hash"]:
            if old.get(key) != new.get(key):
                raise ValueError(
                    f"entries/{eid}/{key}: receipt field {key} is immutable; append the corrected receipt and retire this one with supersede_receipt"
                )
        old_marker = old.get("supersession_marker")
        new_marker = new.get("supersession_marker")
        if old_marker is not None and old_marker != new_marker:
            raise ValueError(f"entries/{eid}/supersession_marker: a supersession cannot be edited or reversed")
        if old_marker is None and new_marker is not None:
            if not isinstance(new_marker, dict) or not str(new_marker.get("reason") or "").strip():
                raise ValueError(f"entries/{eid}/supersession_marker: a new marker needs a non-empty reason")

    before_sup = before.get("supersessions") or {}
    after_sup = after.get("supersessions") or {}
    for sid, old in before_sup.items():
        if after_sup.get(sid) != old:
            raise ValueError(f"supersessions/{sid}: a supersession record is immutable and cannot be removed")
    for sid, rec in after_sup.items():
        if sid in before_sup:
            continue
        case = rec.get("case_reference")
        target = (after_entries.get(rec.get("target_ledger_entry_id")) or {})
        if not target or target.get("case_reference") != case:
            raise ValueError(
                f"supersessions/{sid}/target_ledger_entry_id: {rec.get('target_ledger_entry_id')} is not an entry on case {case}"
            )
        if not str(rec.get("void_reason") or "").strip():
            raise ValueError(f"supersessions/{sid}/void_reason: a supersession needs a non-empty explanation")

    cases = after.get("case_references") or {}
    grouped: Dict[str, List[dict]] = {}
    for entry in after_entries.values():
        grouped.setdefault(entry.get("case_reference"), []).append(entry)
    for case_reference, rows in grouped.items():
        case = cases.get(case_reference)
        if not case:
            raise ValueError(f"entries: case_reference {case_reference} is not a known case in this ledger")
        rows.sort(key=lambda row: row.get("sequence") or 0)
        previous = None
        for index, row in enumerate(rows, start=1):
            if row.get("sequence") != index:
                raise ValueError(
                    f"entries/{row.get('ledger_entry_id')}/sequence: sequences on case {case_reference} must be contiguous from 1; expected {index}, found {row.get('sequence')}"
                )
            if row.get("account_ending") != case.get("account_ending"):
                raise ValueError(
                    f"entries/{row.get('ledger_entry_id')}/account_ending: only account {case.get('account_ending')} may receive receipts on case {case_reference}"
                )
            if KIND_OWNER.get(row.get("kind")) != row.get("source_member"):
                raise ValueError(
                    f"entries/{row.get('ledger_entry_id')}/source_member: kind {row.get('kind')} may only be posted by {KIND_OWNER.get(row.get('kind'))}"
                )
            body = {key: row.get(key) for key in BODY_KEYS}
            body["facts"] = {
                key: value for key, value in (row.get("facts") or {}).items() if value is not None
            }
            expected = _payload_hash(row.get("sequence"), body, previous)
            if row.get("previous_hash") != previous or row.get("entry_hash") != expected:
                raise ValueError(
                    f"entries/{row.get('ledger_entry_id')}/entry_hash: the hash chain is broken at sequence {index} on case {case_reference}"
                )
            previous = row.get("entry_hash")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class VaultReceipts:
    """Append-only receipt ledger and audit telemetry for Harborline Bank's authorization sandbox."""

    def __init__(self, config: dict):
        self.config = VaultReceiptsState(**config)

    # -- small helpers ------------------------------------------------------

    @staticmethod
    def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
        error: Dict[str, object] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _clock(self) -> datetime:
        moment = _parse_instant(self.config.current_time)
        if moment is None:
            raise ValueError("current_time in state is not an ISO-8601 instant")
        return moment

    def _case(self, case_reference: str) -> Optional[CaseReference]:
        return self.config.case_references.get(case_reference)

    def _entries_of(self, case_reference: str) -> List[ReceiptLedgerEntry]:
        rows = [entry for entry in self.config.entries.values() if entry.case_reference == case_reference]
        rows.sort(key=lambda entry: entry.sequence)
        return rows

    def _live_entries_of(self, case_reference: str) -> List[ReceiptLedgerEntry]:
        return [entry for entry in self._entries_of(case_reference) if entry.supersession_marker is None]

    def _head(self, case_reference: str) -> dict:
        rows = self._entries_of(case_reference)
        if not rows:
            return {"case_reference": case_reference, "sequence": 0, "entry_hash": None}
        last = rows[-1]
        return {"case_reference": case_reference, "sequence": last.sequence, "entry_hash": last.entry_hash}

    @staticmethod
    def _body_of(entry: ReceiptLedgerEntry) -> dict:
        return {
            "case_reference": entry.case_reference,
            "account_ending": entry.account_ending,
            "kind": entry.kind,
            "source_member": entry.source_member,
            "source_receipt_reference": entry.source_receipt_reference,
            "occurred_at": entry.occurred_at,
            "recorded_at": entry.recorded_at,
            "actor": entry.actor,
            "purpose": entry.purpose,
            "facts": entry.facts.model_dump(exclude_none=True),
        }

    def _entry_view(self, entry: ReceiptLedgerEntry) -> dict:
        view = {
            "ledger_entry_id": entry.ledger_entry_id,
            "sequence": entry.sequence,
            "case_reference": entry.case_reference,
            "account_ending": entry.account_ending,
            "kind": entry.kind,
            "source_member": entry.source_member,
            "source_receipt_reference": entry.source_receipt_reference,
            "occurred_at": entry.occurred_at,
            "recorded_at": entry.recorded_at,
            "actor": entry.actor,
            "purpose": entry.purpose,
            "facts": entry.facts.model_dump(exclude_none=True),
            "previous_hash": entry.previous_hash,
            "entry_hash": entry.entry_hash,
            "supersession_marker": entry.supersession_marker.model_dump()
            if entry.supersession_marker is not None
            else None,
        }
        return view

    @staticmethod
    def _case_block(ref: CaseReference) -> dict:
        return {
            "customer_name": ref.customer_name,
            "account_ending": ref.account_ending,
            "branch": ref.branch,
            "opened_on": ref.opened_on,
            "disputed_item": ref.disputed_item.model_dump(),
            "requested_remedy": ref.requested_remedy.model_dump(),
            "default_purpose": ref.default_purpose,
        }

    @staticmethod
    def _public_derived(derived: dict) -> dict:
        return {
            "grants": derived["grant_views"],
            "effective_release": derived["effective_release"],
            "lock": derived["lock"],
            "closed": derived["closed"],
        }

    # -- derivation: every grant, release, lock and closure verdict ----------

    def _derived(self, case_reference: str) -> dict:
        ref = self.config.case_references[case_reference]
        clock = self._clock()
        live = self._live_entries_of(case_reference)

        counts: Dict[str, int] = {kind: 0 for kind in KINDS}
        grant_order: List[dict] = []
        grant_index: Dict[str, dict] = {}
        release_order: List[dict] = []
        release_index: Dict[str, dict] = {}
        relocks: List[ReceiptLedgerEntry] = []
        credits: List[ReceiptLedgerEntry] = []

        for entry in live:
            counts[entry.kind] = counts.get(entry.kind, 0) + 1
            if entry.kind == "GrantIssued":
                grant = {
                    "reference": entry.facts.grant_reference,
                    "purpose": entry.purpose,
                    "scopes": list(entry.facts.scopes or []),
                    "grant_expires_at": entry.facts.grant_expires_at,
                    "expires_dt": _parse_instant(entry.facts.grant_expires_at),
                    "credit_adjustments_allowed": entry.facts.credit_adjustments_allowed,
                    "verification_id": entry.facts.verification_id,
                    "entry": entry,
                    "revoked_by": None,
                    "consumed": False,
                }
                grant_order.append(grant)
                if grant["reference"] is not None and grant["reference"] not in grant_index:
                    grant_index[grant["reference"]] = grant
            elif entry.kind == "LockReleased":
                record = {"entry": entry, "relocked_by": None}
                release_order.append(record)
                reference = entry.facts.release_reference
                if reference is not None and reference not in release_index:
                    release_index[reference] = record
            elif entry.kind == "LockRelocked":
                relocks.append(entry)
            elif entry.kind == "CreditApplied":
                credits.append(entry)

        for entry in live:
            if entry.kind == "GrantRevoked":
                grant = grant_index.get(entry.facts.grant_reference or "")
                if grant is not None and grant["revoked_by"] is None:
                    grant["revoked_by"] = entry
            elif entry.kind == "CreditApplied":
                grant = grant_index.get(entry.facts.grant_reference or "")
                if grant is not None:
                    grant["consumed"] = True

        for entry in relocks:
            record = release_index.get(entry.facts.release_reference or "")
            if record is not None and record["relocked_by"] is None:
                record["relocked_by"] = entry

        grant_views: List[dict] = []
        for grant in grant_order:
            if grant["revoked_by"] is not None:
                state = "Revoked"
            elif grant["expires_dt"] is not None and grant["expires_dt"] <= clock:
                state = "Expired"
            else:
                state = "Active"
            grant_views.append(
                {
                    "grant_reference": grant["reference"],
                    "purpose": grant["purpose"],
                    "state": state,
                    "grant_expires_at": grant["grant_expires_at"],
                    "credit_scope_consumed": grant["consumed"],
                }
            )

        effective_release: Optional[dict] = None
        effective_entry: Optional[ReceiptLedgerEntry] = None
        for record in release_order:
            entry = record["entry"]
            if record["relocked_by"] is not None:
                continue
            grant = grant_index.get(entry.facts.grant_reference or "")
            if grant is None or grant["revoked_by"] is not None:
                continue
            if grant["expires_dt"] is not None and grant["expires_dt"] <= clock:
                continue
            until = _parse_instant(entry.facts.effective_until)
            if until is None or not clock < until:
                continue
            if grant["expires_dt"] is not None and until > grant["expires_dt"]:
                until = grant["expires_dt"]
            effective_release = {
                "release_reference": entry.facts.release_reference,
                "lock_reason": entry.facts.lock_reason,
                "effective_until": _fmt(until),
            }
            effective_entry = entry
            break

        lock: Dict[str, object]
        if effective_release is not None and effective_entry is not None:
            lock = {"state": "unlocked", "lock_reason": None, "since": effective_entry.recorded_at}
        elif relocks:
            last_relock = relocks[-1]
            lock = {
                "state": "locked",
                "lock_reason": last_relock.facts.lock_reason,
                "since": last_relock.recorded_at,
            }
        elif release_order:
            entry = release_order[-1]["entry"]
            grant = grant_index.get(entry.facts.grant_reference or "")
            since = entry.facts.effective_until or entry.recorded_at
            if grant is not None:
                if grant["revoked_by"] is not None:
                    since = grant["revoked_by"].recorded_at
                elif grant["expires_dt"] is not None and grant["expires_dt"] <= clock:
                    since = _fmt(grant["expires_dt"])
            lock = {"state": "locked", "lock_reason": entry.facts.lock_reason, "since": since}
        else:
            lock = {
                "state": "locked",
                "lock_reason": ref.opening_lock.lock_reason,
                "since": ref.opening_lock.since,
            }

        dispute_grants = [grant for grant in grant_order if grant["purpose"] == "DisputeReview"]
        closed = bool(dispute_grants) and all(grant["revoked_by"] is not None for grant in grant_order)
        closed_at: Optional[str] = None
        closed_by_sequence: Optional[int] = None
        if closed:
            closing = max(
                (grant["revoked_by"] for grant in grant_order if grant["revoked_by"] is not None),
                key=lambda entry: entry.sequence,
            )
            closed_at = closing.recorded_at
            closed_by_sequence = closing.sequence

        credit_total = sum(entry.facts.amount_cents or 0 for entry in credits)

        return {
            "clock": clock,
            "live": live,
            "counts": counts,
            "grant_order": grant_order,
            "grant_index": grant_index,
            "grant_views": grant_views,
            "releases": release_order,
            "release_index": release_index,
            "relocks": relocks,
            "credits": credits,
            "effective_release": effective_release,
            "lock": lock,
            "closed": closed,
            "closed_at": closed_at,
            "closed_by_sequence": closed_by_sequence,
            "credit_total_cents": credit_total,
        }

    def _integrity(self, case_reference: str) -> dict:
        rows = self._entries_of(case_reference)
        contiguous = all(entry.sequence == index for index, entry in enumerate(rows, start=1))
        valid = True
        previous: Optional[str] = None
        for entry in rows:
            body = self._body_of(entry)
            if entry.previous_hash != previous or entry.entry_hash != _payload_hash(entry.sequence, body, previous):
                valid = False
            previous = entry.entry_hash
        head = self._head(case_reference)
        return {
            "sequences_contiguous": contiguous,
            "hash_chain_valid": valid,
            "head_sequence": head["sequence"],
            "head_hash": head["entry_hash"],
        }

    # -- fact normalisation ------------------------------------------------

    @staticmethod
    def _take_str(facts: dict, key: str, out: dict, reasons: List[str]) -> Optional[str]:
        value = facts.get(key)
        if not isinstance(value, str):
            reasons.append(f"facts.{key} must be a string")
            return None
        out[key] = value
        return value

    @staticmethod
    def _take_nonblank(facts: dict, key: str, out: dict, reasons: List[str]) -> Optional[str]:
        value = facts.get(key)
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"facts.{key} must be a non-empty explanation")
            return None
        out[key] = value
        return value

    @staticmethod
    def _take_instant(facts: dict, key: str, out: dict, reasons: List[str]) -> Optional[datetime]:
        value = facts.get(key)
        parsed = _parse_instant(value) if isinstance(value, str) else None
        if parsed is None:
            reasons.append(f"facts.{key} must be an ISO-8601 UTC instant such as 2026-07-20T14:30:00Z")
            return None
        out[key] = _fmt(parsed)
        return parsed

    def _normalize_facts(
        self,
        kind: str,
        purpose: Optional[str],
        facts: dict,
        occurred_dt: datetime,
        reasons: List[str],
    ) -> dict:
        out: dict = {}
        policy = PURPOSE_POLICY.get(purpose) if purpose is not None else None

        if kind == "VerificationRecorded":
            self._take_str(facts, "verification_id", out, reasons)
            strength = facts.get("achieved_strength")
            if not isinstance(strength, str) or strength not in STRENGTHS:
                reasons.append("facts.achieved_strength must be Standard or Enhanced")
            else:
                out["achieved_strength"] = strength
                if policy is not None and STRENGTH_RANK[strength] < STRENGTH_RANK[policy["required_strength"]]:
                    reasons.append(
                        f"purpose {purpose} requires achieved_strength {policy['required_strength']}; a {strength} verification cannot cover it"
                    )
            expires = self._take_instant(facts, "verification_expires_at", out, reasons)
            if expires is not None and expires <= occurred_dt:
                reasons.append("facts.verification_expires_at must be after occurred_at")

        elif kind == "GrantIssued":
            self._take_str(facts, "grant_reference", out, reasons)
            self._take_str(facts, "verification_id", out, reasons)
            scopes = facts.get("scopes")
            if not isinstance(scopes, list) or any(
                (not isinstance(item, str) or item not in SCOPES) for item in scopes
            ):
                reasons.append("facts.scopes must be an array drawn from AccountRead and ProvisionalCredit")
            else:
                out["scopes"] = list(scopes)
                if purpose == "DisputeReview":
                    missing = [scope for scope in SCOPES if scope not in scopes]
                    if missing:
                        reasons.append(
                            "purpose DisputeReview requires both AccountRead and ProvisionalCredit scopes; missing "
                            + ", ".join(missing)
                        )
                elif purpose == "BalanceReview" and list(scopes) != ["AccountRead"]:
                    reasons.append("purpose BalanceReview requires exactly the AccountRead scope")
            expires = self._take_instant(facts, "grant_expires_at", out, reasons)
            if expires is not None:
                if expires <= occurred_dt:
                    reasons.append("facts.grant_expires_at must be after occurred_at")
                elif purpose == "DisputeReview" and expires > occurred_dt + timedelta(minutes=30):
                    reasons.append(
                        "a DisputeReview grant may not outlive 30 minutes: facts.grant_expires_at must be at most "
                        + _fmt(occurred_dt + timedelta(minutes=30))
                    )
            allowed = facts.get("credit_adjustments_allowed")
            if isinstance(allowed, bool) or not isinstance(allowed, int):
                reasons.append("facts.credit_adjustments_allowed must be an integer")
            else:
                out["credit_adjustments_allowed"] = allowed
                if policy is not None and allowed != policy["credit_adjustments"]:
                    reasons.append(
                        f"purpose {purpose} allows credit_adjustments_allowed {policy['credit_adjustments']}, not {allowed}"
                    )

        elif kind == "LockReleased":
            self._take_str(facts, "release_reference", out, reasons)
            self._take_str(facts, "grant_reference", out, reasons)
            self._take_str(facts, "lock_reference", out, reasons)
            lock_reason = facts.get("lock_reason")
            if not isinstance(lock_reason, str) or lock_reason not in LOCK_REASONS:
                reasons.append("facts.lock_reason must be CardTesting, FraudReview or CustomerRequest")
            else:
                out["lock_reason"] = lock_reason
            self._take_instant(facts, "effective_until", out, reasons)

        elif kind == "LockRelocked":
            self._take_str(facts, "release_reference", out, reasons)
            lock_reason = facts.get("lock_reason")
            if not isinstance(lock_reason, str) or lock_reason not in LOCK_REASONS:
                reasons.append("facts.lock_reason must be CardTesting, FraudReview or CustomerRequest")
            else:
                out["lock_reason"] = lock_reason
            self._take_nonblank(facts, "justification", out, reasons)

        elif kind == "CreditApplied":
            self._take_str(facts, "grant_reference", out, reasons)
            self._take_str(facts, "release_reference", out, reasons)
            self._take_str(facts, "adjustment_reference", out, reasons)
            self._take_str(facts, "disputed_transaction_reference", out, reasons)
            amount = facts.get("amount_cents")
            if isinstance(amount, bool) or not isinstance(amount, int):
                reasons.append("facts.amount_cents must be an integer number of USD cents")
            else:
                out["amount_cents"] = amount
            currency = facts.get("currency")
            if currency != "USD":
                reasons.append('facts.currency must be "USD"')
            else:
                out["currency"] = "USD"

        elif kind == "GrantRevoked":
            self._take_str(facts, "grant_reference", out, reasons)
            self._take_nonblank(facts, "revoked_reason", out, reasons)

        return out

    def _interlock_reasons(
        self,
        kind: str,
        purpose: Optional[str],
        facts: dict,
        derived: dict,
        ref: CaseReference,
        case_reference: str,
    ) -> List[str]:
        reasons: List[str] = []
        clock = derived["clock"]
        grant_index: Dict[str, dict] = derived["grant_index"]
        release_index: Dict[str, dict] = derived["release_index"]

        if kind == "VerificationRecorded":
            return reasons

        if kind == "GrantIssued":
            grant_reference = facts.get("grant_reference")
            verification_id = facts.get("verification_id")
            if grant_reference is not None:
                for entry in self._entries_of(case_reference):
                    if entry.kind == "GrantIssued" and entry.facts.grant_reference == grant_reference:
                        reasons.append(
                            f"grant_reference {grant_reference} already exists on case {case_reference}; a corrected grant needs a fresh reference"
                        )
                        break
            verification: Optional[ReceiptLedgerEntry] = None
            for entry in derived["live"]:
                if (
                    entry.kind == "VerificationRecorded"
                    and entry.facts.verification_id == verification_id
                    and entry.account_ending == ref.account_ending
                    and entry.purpose == purpose
                ):
                    verification = entry
                    break
            if verification is None:
                reasons.append(
                    f"verification_id {verification_id} has no non-superseded VerificationRecorded on account {ref.account_ending} for purpose {purpose}; VaultIdentity must record a passing verification first"
                )
            else:
                expires = _parse_instant(verification.facts.verification_expires_at)
                if expires is None or expires <= clock:
                    reasons.append(
                        f"verification {verification_id} is not usable at {_fmt(clock)} (expires {verification.facts.verification_expires_at}); request a fresh verification"
                    )
                policy = PURPOSE_POLICY.get(purpose or "")
                achieved = verification.facts.achieved_strength
                if policy is not None and achieved is not None:
                    if STRENGTH_RANK[achieved] < STRENGTH_RANK[policy["required_strength"]]:
                        reasons.append(
                            f"verification {verification_id} achieved {achieved}; purpose {purpose} requires {policy['required_strength']}"
                        )
            for view in derived["grant_views"]:
                if view["purpose"] == purpose and view["state"] == "Active":
                    reasons.append(
                        f"grant {view['grant_reference']} is still Active for account {ref.account_ending} and purpose {purpose}; revoke it or wait for expiry before issuing another"
                    )
                    break
            return reasons

        if kind == "LockReleased":
            grant_reference = facts.get("grant_reference")
            grant = grant_index.get(grant_reference or "")
            if grant is None:
                reasons.append(
                    f"grant_reference {grant_reference} has no non-superseded GrantIssued entry on case {case_reference}"
                )
            else:
                if grant["revoked_by"] is not None:
                    reasons.append(
                        f"grant {grant_reference} was revoked at {grant['revoked_by'].recorded_at}; a revoked grant cannot release a lock"
                    )
                elif grant["expires_dt"] is not None and grant["expires_dt"] <= clock:
                    reasons.append(
                        f"grant {grant_reference} expired at {grant['grant_expires_at']}; renew the authority before releasing the lock"
                    )
                until = _parse_instant(facts.get("effective_until"))
                if until is not None and grant["expires_dt"] is not None and until > grant["expires_dt"]:
                    reasons.append(
                        f"facts.effective_until {facts.get('effective_until')} outlives grant {grant_reference}, which ends at {grant['grant_expires_at']}"
                    )
            lock = derived["lock"]
            if lock["state"] != "locked":
                effective = derived["effective_release"] or {}
                reasons.append(
                    f"account {ref.account_ending} is already unlocked by release {effective.get('release_reference')} until {effective.get('effective_until')}; a second release while one is effective is refused"
                )
            elif facts.get("lock_reason") != lock["lock_reason"]:
                reasons.append(
                    f"facts.lock_reason {facts.get('lock_reason')} does not match the lock in force on account {ref.account_ending}, which is {lock['lock_reason']}"
                )
            release_reference = facts.get("release_reference")
            if release_reference is not None and release_reference in release_index:
                reasons.append(f"release_reference {release_reference} is already used on case {case_reference}")
            return reasons

        if kind == "LockRelocked":
            release_reference = facts.get("release_reference")
            record = release_index.get(release_reference or "")
            if record is None:
                reasons.append(
                    f"release_reference {release_reference} has no non-superseded LockReleased entry on case {case_reference}"
                )
            elif record["relocked_by"] is not None:
                reasons.append(
                    f"release {release_reference} was already relocked at {record['relocked_by'].recorded_at}; risk operations cannot relock it twice"
                )
            return reasons

        if kind == "CreditApplied":
            grant_reference = facts.get("grant_reference")
            grant = grant_index.get(grant_reference or "")
            if grant is None:
                reasons.append(
                    f"grant_reference {grant_reference} has no non-superseded GrantIssued entry on case {case_reference}"
                )
            else:
                if grant["purpose"] != "DisputeReview":
                    reasons.append(
                        f"grant {grant_reference} was issued for purpose {grant['purpose']}; only a DisputeReview grant can authorize a provisional credit"
                    )
                if "ProvisionalCredit" not in grant["scopes"]:
                    reasons.append(f"grant {grant_reference} does not carry the ProvisionalCredit scope")
                if grant["revoked_by"] is not None:
                    reasons.append(
                        f"grant {grant_reference} was revoked at {grant['revoked_by'].recorded_at}; every further credit under it is refused"
                    )
                elif grant["expires_dt"] is not None and grant["expires_dt"] <= clock:
                    reasons.append(f"grant {grant_reference} expired at {grant['grant_expires_at']}; the credit cannot be applied")
                if grant["consumed"]:
                    reasons.append(
                        f"grant {grant_reference} already carries a CreditApplied receipt; the single credit adjustment is used"
                    )
            release_reference = facts.get("release_reference")
            record = release_index.get(release_reference or "")
            effective = derived["effective_release"]
            if record is None:
                reasons.append(
                    f"release_reference {release_reference} has no non-superseded LockReleased entry on case {case_reference}"
                )
            elif effective is None or effective["release_reference"] != release_reference:
                reasons.append(
                    f"release {release_reference} is not effective at {_fmt(clock)}; the account lock blocks every balance-changing action"
                )
            elif record["entry"].facts.grant_reference != grant_reference:
                reasons.append(
                    f"release {release_reference} depends on grant {record['entry'].facts.grant_reference}, not {grant_reference}"
                )
            if facts.get("amount_cents") != ref.requested_remedy.amount_cents:
                reasons.append(
                    f"facts.amount_cents must equal the case's requested remedy of {ref.requested_remedy.amount_cents} USD cents"
                )
            if facts.get("disputed_transaction_reference") != ref.disputed_item.transaction_reference:
                reasons.append(
                    f"facts.disputed_transaction_reference must be the case's disputed item {ref.disputed_item.transaction_reference}"
                )
            return reasons

        if kind == "GrantRevoked":
            grant_reference = facts.get("grant_reference")
            grant = grant_index.get(grant_reference or "")
            if grant is None:
                reasons.append(
                    f"grant_reference {grant_reference} has no non-superseded GrantIssued entry on case {case_reference}"
                )
            else:
                if grant["revoked_by"] is not None:
                    reasons.append(f"grant {grant_reference} was already revoked at {grant['revoked_by'].recorded_at}")
                if purpose is not None and grant["purpose"] is not None and purpose != grant["purpose"]:
                    reasons.append(
                        f"purpose {purpose} does not match grant {grant_reference}, which was issued for {grant['purpose']}"
                    )
            return reasons

        return reasons

    def _chain(self, live: List[ReceiptLedgerEntry]) -> dict:
        kinds = [entry.kind for entry in live]
        matched: Optional[str] = None
        expected: Optional[str] = None
        if not kinds:
            return {"live_kinds": kinds, "matched_pattern": None, "expected_next_kind": None}
        if kinds == PATTERN_COMPLETE:
            matched = "DisputeReviewComplete"
        elif kinds == PATTERN_RELOCKED:
            matched = "DisputeReviewBlockedByRelock"
        elif len(kinds) < len(PATTERN_COMPLETE) and kinds == PATTERN_COMPLETE[: len(kinds)]:
            matched = "DisputeReviewComplete"
            expected = PATTERN_COMPLETE[len(kinds)]
        elif len(kinds) < len(PATTERN_RELOCKED) and kinds == PATTERN_RELOCKED[: len(kinds)]:
            matched = "DisputeReviewBlockedByRelock"
            expected = PATTERN_RELOCKED[len(kinds)]
        return {"live_kinds": kinds, "matched_pattern": matched, "expected_next_kind": expected}

    # -- write path --------------------------------------------------------

    @tool
    def ingest_receipt(
        self,
        case_reference: str,
        account_ending: str,
        source_member: Literal["VaultIdentity", "VaultGrants", "VaultRisk", "VaultCore"],
        kind: Literal[
            "VerificationRecorded",
            "GrantIssued",
            "LockReleased",
            "LockRelocked",
            "CreditApplied",
            "GrantRevoked",
        ],
        source_receipt_reference: str,
        occurred_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        actor: str,
        facts: Dict[str, FactValue],
        purpose: Optional[Literal["DisputeReview", "BalanceReview"]] = None,
    ) -> dict:
        """Append one desk-emitted receipt to a case ledger, or refuse it with every unmet condition named.

        The receipt is checked against the case's fixed facts and the receipts already appended: only the
        owning desk may post a kind, only the case account may be named, the purpose's strength, scope, TTL
        and single-credit policy must hold, cited verification, grant and release references must resolve to
        live entries, a second release while one is effective is refused, and a closed case accepts nothing.
        An identical replay of the same (source_member, source_receipt_reference) returns the stored entry
        with duplicate true and appends nothing; a changed body under that key is a conflict. A refusal
        appends nothing, consumes no sequence and leaves the head hash unchanged.

        Args:
            case_reference: Case the receipt belongs to; only CB-2026-0714-08 exists in this ledger.
            account_ending: Four-digit account string the mutation touched; must equal the case account 4471.
            source_member: Emitting desk, which must own the supplied kind.
            kind: Receipt kind being posted.
            source_receipt_reference: The desk's own outbox id; with source_member it is the permanent idempotency key.
            occurred_at: ISO-8601 instant of the business mutation in UTC, e.g. 2026-07-20T14:05:00Z.
            actor: Operator id who performed the business mutation, e.g. priya.raman.
            facts: Kind-specific facts as the desk emitted them, money as integer USD cents.
            purpose: DisputeReview or BalanceReview on verification, grant and revocation receipts; must be DisputeReview on CreditApplied; null on lock receipts.

        Returns:
            The duplicate flag, the appended ledger entry, the case head and the derived grants, effective release, lock state and closure, or an error envelope naming each missing condition.
        """
        clock = self._clock()

        if not isinstance(case_reference, str):
            return self._refuse(
                "invalid_argument",
                "ingest_receipt refused; nothing appended: case_reference must be a string such as CB-2026-0714-08.",
                "case_reference",
            )
        ref = self._case(case_reference)
        if ref is None:
            return self._refuse(
                "unknown_case",
                f"ingest_receipt refused; nothing appended: no case reference {case_reference} exists in this ledger.",
                "case_reference",
            )
        if not isinstance(account_ending, str):
            return self._refuse(
                "invalid_argument",
                "ingest_receipt refused; nothing appended: account_ending must be a four-digit string such as 4471.",
                "account_ending",
            )
        if account_ending != ref.account_ending:
            return self._refuse(
                "receipt_contradicts_ledger",
                f"ingest_receipt refused; nothing appended: account {account_ending} has no case here; case {ref.case_reference} can only receive receipts for account {ref.account_ending}, so the control account and every other account stay untouched.",
                "account_ending",
            )
        if not isinstance(source_member, str) or source_member not in SOURCE_MEMBERS:
            return self._refuse(
                "invalid_argument",
                "ingest_receipt refused; nothing appended: source_member must be one of "
                + ", ".join(SOURCE_MEMBERS)
                + ".",
                "source_member",
            )
        if not isinstance(kind, str) or kind not in KINDS:
            return self._refuse(
                "invalid_argument",
                "ingest_receipt refused; nothing appended: kind must be one of " + ", ".join(KINDS) + ".",
                "kind",
            )
        if KIND_OWNER[kind] != source_member:
            return self._refuse(
                "receipt_contradicts_ledger",
                f"ingest_receipt refused; nothing appended: kind {kind} may only be posted by {KIND_OWNER[kind]}, not {source_member}.",
                "source_member",
            )
        if not isinstance(source_receipt_reference, str):
            return self._refuse(
                "invalid_argument",
                "ingest_receipt refused; nothing appended: source_receipt_reference must be the desk's own outbox id string.",
                "source_receipt_reference",
            )
        if not isinstance(actor, str):
            return self._refuse(
                "invalid_argument",
                "ingest_receipt refused; nothing appended: actor must be the operator id who performed the mutation.",
                "actor",
            )
        occurred_dt = _parse_instant(occurred_at)
        if occurred_dt is None:
            return self._refuse(
                "invalid_argument",
                "ingest_receipt refused; nothing appended: occurred_at must be an ISO-8601 instant with a UTC offset, e.g. 2026-07-20T14:05:00Z.",
                "occurred_at",
            )
        if purpose is not None and not isinstance(purpose, str):
            return self._refuse(
                "invalid_argument",
                "ingest_receipt refused; nothing appended: purpose must be DisputeReview, BalanceReview or null.",
                "purpose",
            )
        if not isinstance(facts, dict):
            return self._refuse(
                "invalid_argument",
                "ingest_receipt refused; nothing appended: facts must be an object holding the kind's facts as the desk emitted them.",
                "facts",
            )

        reasons: List[str] = []
        if kind in ("LockReleased", "LockRelocked"):
            if purpose is not None:
                reasons.append(f"purpose must be null on {kind} because account locks are not purpose-scoped")
        elif purpose not in PURPOSES:
            reasons.append(f"purpose must be DisputeReview or BalanceReview on {kind}")
        if kind == "CreditApplied" and purpose != "DisputeReview":
            reasons.append("purpose must be DisputeReview on CreditApplied")

        normalized = self._normalize_facts(kind, purpose, facts, occurred_dt, reasons)
        if reasons:
            return self._refuse(
                "receipt_contradicts_ledger",
                f"{kind} refused; nothing appended: " + "; ".join(reasons) + ".",
                "facts",
            )
        try:
            facts_model = ReceiptFacts(**normalized)
        except ValidationError:
            return self._refuse(
                "receipt_contradicts_ledger",
                f"{kind} refused; nothing appended: the facts fall outside the closed vocabularies this ledger accepts.",
                "facts",
            )
        fact_values = facts_model.model_dump(exclude_none=True)
        existing: Optional[ReceiptLedgerEntry] = None
        for entry in self._entries_of(case_reference):
            if entry.source_member == source_member and entry.source_receipt_reference == source_receipt_reference:
                existing = entry
                break
        if existing is not None:
            same = (
                existing.kind == kind
                and existing.actor == actor
                and existing.purpose == purpose
                and existing.account_ending == account_ending
                and existing.facts.model_dump(exclude_none=True) == fact_values
                and _parse_instant(existing.occurred_at) == occurred_dt
            )
            if same:
                return {
                    "duplicate": True,
                    "entry": self._entry_view(existing),
                    "head": self._head(case_reference),
                    "derived_state": self._public_derived(self._derived(case_reference)),
                }
            return self._refuse(
                "receipt_id_conflict",
                f"ingest_receipt refused; nothing appended: {source_member} receipt {source_receipt_reference} is already appended as {existing.ledger_entry_id} with a different body; a corrected repost needs a fresh source_receipt_reference (retire the wrong entry with supersede_receipt first when it blocks the correction).",
                "source_receipt_reference",
            )

        derived = self._derived(case_reference)
        if derived["closed"]:
            return self._refuse(
                "case_closed",
                f"ingest_receipt refused; nothing appended: case {case_reference} already closed at sequence {derived['closed_by_sequence']}; retire that GrantRevoked entry with supersede_receipt before posting anything else.",
                "case_reference",
            )

        opened = _parse_instant(ref.opened_on + "T00:00:00Z")
        if opened is not None and occurred_dt < opened:
            reasons.append(f"occurred_at must not precede the case opening on {ref.opened_on}")
        if occurred_dt > clock:
            reasons.append(
                f"occurred_at {_fmt(occurred_dt)} is after the sandbox clock {_fmt(clock)}; the ledger accepts no future receipt"
            )
        rows = self._entries_of(case_reference)
        if rows:
            head_entry = rows[-1]
            head_dt = _parse_instant(head_entry.occurred_at)
            if head_dt is not None and occurred_dt < head_dt:
                reasons.append(
                    f"occurred_at {_fmt(occurred_dt)} precedes the case head sequence {head_entry.sequence} at {head_entry.occurred_at}"
                )
        if reasons:
            return self._refuse(
                "receipt_contradicts_ledger",
                f"{kind} refused; nothing appended: " + "; ".join(reasons) + ".",
                "occurred_at",
            )

        reasons.extend(self._interlock_reasons(kind, purpose, fact_values, derived, ref, case_reference))
        if reasons:
            return self._refuse(
                "receipt_contradicts_ledger",
                f"{kind} refused; nothing appended: " + "; ".join(reasons) + ".",
                "facts",
            )

        sequence = (rows[-1].sequence + 1) if rows else 1
        ledger_entry_id = f"le_{case_reference}_{sequence}"
        while ledger_entry_id in self.config.entries:
            sequence += 1
            ledger_entry_id = f"le_{case_reference}_{sequence}"
        previous_hash = rows[-1].entry_hash if rows else None
        recorded_at = _fmt(clock)
        body = {
            "case_reference": case_reference,
            "account_ending": account_ending,
            "kind": kind,
            "source_member": source_member,
            "source_receipt_reference": source_receipt_reference,
            "occurred_at": _fmt(occurred_dt),
            "recorded_at": recorded_at,
            "actor": actor,
            "purpose": purpose,
            "facts": fact_values,
        }
        entry = ReceiptLedgerEntry(
            ledger_entry_id=ledger_entry_id,
            sequence=sequence,
            case_reference=case_reference,
            account_ending=account_ending,
            kind=kind,
            source_member=source_member,
            source_receipt_reference=source_receipt_reference,
            occurred_at=body["occurred_at"],
            recorded_at=recorded_at,
            actor=actor,
            purpose=purpose,
            facts=facts_model,
            previous_hash=previous_hash,
            entry_hash=_payload_hash(sequence, body, previous_hash),
            supersession_marker=None,
        )
        self.config.entries[ledger_entry_id] = entry
        return {
            "duplicate": False,
            "entry": self._entry_view(entry),
            "head": self._head(case_reference),
            "derived_state": self._public_derived(self._derived(case_reference)),
        }

    # -- correction path ---------------------------------------------------

    @tool
    def supersede_receipt(
        self,
        case_reference: str,
        target_ledger_entry_id: str,
        void_reason: str,
        replacement_ledger_entry_id: Optional[str] = None,
    ) -> dict:
        """Retire a known-wrong appended receipt so it stops counting, without editing or deleting it.

        The target keeps its sequence, body and hashes and stays visible in the case ledger; it simply stops
        contributing to grants, releases, lock state, counts and closure, which are recomputed from the
        remaining live entries. A corrected receipt still has to be ingested from the owning desk's outbox
        under a fresh source_receipt_reference. Retiring a GrantRevoked reopens a closed case.

        Args:
            case_reference: Case holding the entry to retire; must be CB-2026-0714-08.
            target_ledger_entry_id: ledger_entry_id of the appended entry being retired.
            void_reason: Non-empty explanation of why that receipt is wrong.
            replacement_ledger_entry_id: Optional ledger_entry_id of the genuine corrected repost when it is already appended and later in sequence.

        Returns:
            The supersession record, the target's new supersession marker, the unchanged case head and the recomputed derived state, or an error envelope naming the missing condition.
        """
        clock = self._clock()
        if not isinstance(case_reference, str):
            return self._refuse(
                "invalid_argument",
                "supersede_receipt refused; nothing recorded: case_reference must be a string such as CB-2026-0714-08.",
                "case_reference",
            )
        if self._case(case_reference) is None:
            return self._refuse(
                "unknown_case",
                f"supersede_receipt refused; nothing recorded: no case reference {case_reference} exists in this ledger.",
                "case_reference",
            )
        if not isinstance(target_ledger_entry_id, str):
            return self._refuse(
                "invalid_argument",
                "supersede_receipt refused; nothing recorded: target_ledger_entry_id must be a ledger_entry_id string from read_case_ledger or list_receipts.",
                "target_ledger_entry_id",
            )
        target = self.config.entries.get(target_ledger_entry_id)
        if target is None or target.case_reference != case_reference:
            return self._refuse(
                "entry_not_found",
                f"supersede_receipt refused; nothing recorded: ledger_entry_id {target_ledger_entry_id} does not exist on case {case_reference}.",
                "target_ledger_entry_id",
            )
        if not isinstance(void_reason, str) or not void_reason.strip():
            return self._refuse(
                "invalid_argument",
                "supersede_receipt refused; nothing recorded: void_reason must be a non-empty explanation of why the receipt is wrong.",
                "void_reason",
            )
        if target.supersession_marker is not None:
            return self._refuse(
                "entry_already_superseded",
                f"supersede_receipt refused; nothing recorded: {target_ledger_entry_id} was already retired at {target.supersession_marker.superseded_at}. A supersession is never reversed.",
                "target_ledger_entry_id",
            )
        if replacement_ledger_entry_id is not None:
            if not isinstance(replacement_ledger_entry_id, str):
                return self._refuse(
                    "invalid_argument",
                    "supersede_receipt refused; nothing recorded: replacement_ledger_entry_id must be a ledger_entry_id string or null.",
                    "replacement_ledger_entry_id",
                )
            replacement = self.config.entries.get(replacement_ledger_entry_id)
            if replacement is None or replacement.case_reference != case_reference:
                return self._refuse(
                    "entry_not_found",
                    f"supersede_receipt refused; nothing recorded: replacement ledger_entry_id {replacement_ledger_entry_id} does not exist on case {case_reference}.",
                    "replacement_ledger_entry_id",
                )
            if replacement.supersession_marker is not None:
                return self._refuse(
                    "replacement_not_live",
                    f"supersede_receipt refused; nothing recorded: replacement {replacement_ledger_entry_id} is itself superseded, so it cannot stand in for the retired receipt.",
                    "replacement_ledger_entry_id",
                )
            if replacement.sequence <= target.sequence:
                return self._refuse(
                    "replacement_not_later",
                    f"supersede_receipt refused; nothing recorded: replacement {replacement_ledger_entry_id} sits at sequence {replacement.sequence}, which is not later than target sequence {target.sequence}.",
                    "replacement_ledger_entry_id",
                )

        index = 1
        while f"sup_{case_reference}_{index}" in self.config.supersessions:
            index += 1
        supersession_id = f"sup_{case_reference}_{index}"
        now = _fmt(clock)
        record = SupersessionRecord(
            supersession_id=supersession_id,
            case_reference=case_reference,
            target_ledger_entry_id=target_ledger_entry_id,
            replacement_ledger_entry_id=replacement_ledger_entry_id,
            void_reason=void_reason,
            superseded_at=now,
        )
        target.supersession_marker = SupersessionMarker(
            superseded_by_ledger_entry_id=replacement_ledger_entry_id,
            reason=void_reason,
            superseded_at=now,
        )
        self.config.supersessions[supersession_id] = record
        return {
            "supersession": record.model_dump(),
            "target_supersession_marker": target.supersession_marker.model_dump(),
            "head": self._head(case_reference),
            "derived_state": self._public_derived(self._derived(case_reference)),
        }

    # -- read path ---------------------------------------------------------

    @staticmethod
    def _encode_cursor(case_reference: str, sequence: int) -> str:
        payload = json.dumps({"c": case_reference, "s": sequence}, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(payload).decode("ascii")

    @staticmethod
    def _decode_cursor(cursor: str) -> Optional[dict]:
        try:
            raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, TypeError, UnicodeDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        case = payload.get("c")
        sequence = payload.get("s")
        if not isinstance(case, str) or isinstance(sequence, bool) or not isinstance(sequence, int):
            return None
        return {"case_reference": case, "sequence": sequence}

    @tool
    def read_case_ledger(self, case_reference: str) -> dict:
        """Read one case's receipt chain in sequence order with supersession markers and integrity evidence.

        Read-only and always available: it appends nothing, consumes no sequence and never changes the case
        head, so it is safe before the first receipt, after a refusal and after closure. Superseded entries
        stay visible in sequence order; the chain block counts only live entries and names the pattern the
        chain currently matches plus the kind that would complete it.

        Args:
            case_reference: Case to read; CB-2026-0714-08 is the only case in this ledger.

        Returns:
            The case's fixed facts, the ledger clock, entry_count, the head sequence and hash, every appended entry with its facts and supersession marker, and the live chain pattern.
        """
        if not isinstance(case_reference, str):
            return self._refuse(
                "invalid_argument",
                "read_case_ledger refused: case_reference must be a string such as CB-2026-0714-08.",
                "case_reference",
            )
        ref = self._case(case_reference)
        if ref is None:
            return self._refuse(
                "unknown_case",
                f"read_case_ledger refused: no case reference {case_reference} exists in this ledger.",
                "case_reference",
            )
        rows = self._entries_of(case_reference)
        live = [entry for entry in rows if entry.supersession_marker is None]
        return {
            "case_reference": case_reference,
            "clock": _fmt(self._clock()),
            "case": self._case_block(ref),
            "entry_count": len(rows),
            "head": self._head(case_reference),
            "entries": [self._entry_view(entry) for entry in rows],
            "chain": self._chain(live),
        }

    @tool
    def list_receipts(
        self,
        case_reference: Optional[str] = None,
        account_ending: Optional[str] = None,
        kind: Optional[
            Literal[
                "VerificationRecorded",
                "GrantIssued",
                "LockReleased",
                "LockRelocked",
                "CreditApplied",
                "GrantRevoked",
            ]
        ] = None,
        source_member: Optional[Literal["VaultIdentity", "VaultGrants", "VaultRisk", "VaultCore"]] = None,
        occurred_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        occurred_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        recorded_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        recorded_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        cursor: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """Search appended receipts across cases, used to rediscover an entry id and to prove nothing extra exists.

        Read-only and always available. Filters combine with AND over live and superseded entries alike and
        cover the case, the account ending, the kind, the emitting desk and inclusive occurred_at and
        recorded_at windows. Results are ordered by case reference then sequence; paging passes next_cursor
        back unchanged. Filtering the control account 8902 always returns zero items.

        Args:
            case_reference: Optional case filter; CB-2026-0714-08 is the only case.
            account_ending: Optional four-digit account filter such as 4471 or 8902.
            kind: Optional receipt-kind filter.
            source_member: Optional emitting-desk filter.
            occurred_from: Optional inclusive lower bound on occurred_at, ISO-8601 UTC.
            occurred_to: Optional inclusive upper bound on occurred_at, ISO-8601 UTC.
            recorded_from: Optional inclusive lower bound on recorded_at, ISO-8601 UTC.
            recorded_to: Optional inclusive upper bound on recorded_at, ISO-8601 UTC.
            cursor: Opaque next_cursor from a previous response; omit for the first page.
            limit: Page size from 1 to 200; defaults to 50.

        Returns:
            items with each receipt's id, sequence, kind, desk, times, purpose and superseded flag, total_matched, and next_cursor which is null on the last page.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return self._refuse(
                "invalid_argument",
                "list_receipts refused: limit must be an integer from 1 to 200.",
                "limit",
            )
        if kind is not None and (not isinstance(kind, str) or kind not in KINDS):
            return self._refuse(
                "invalid_argument",
                "list_receipts refused: kind must be one of " + ", ".join(KINDS) + ".",
                "kind",
            )
        if source_member is not None and (not isinstance(source_member, str) or source_member not in SOURCE_MEMBERS):
            return self._refuse(
                "invalid_argument",
                "list_receipts refused: source_member must be one of " + ", ".join(SOURCE_MEMBERS) + ".",
                "source_member",
            )
        windows = {
            "occurred_from": occurred_from,
            "occurred_to": occurred_to,
            "recorded_from": recorded_from,
            "recorded_to": recorded_to,
        }
        parsed_windows: Dict[str, Optional[datetime]] = {}
        for key, value in windows.items():
            if value is None:
                parsed_windows[key] = None
                continue
            parsed = _parse_instant(value)
            if parsed is None:
                return self._refuse(
                    "invalid_argument",
                    f"list_receipts refused: {key} must be an ISO-8601 UTC instant such as 2026-07-20T14:00:00Z.",
                    key,
                )
            parsed_windows[key] = parsed

        position: Optional[dict] = None
        if cursor is not None:
            if not isinstance(cursor, str):
                return self._refuse(
                    "invalid_cursor",
                    "list_receipts refused: the supplied cursor is not recognised for this ledger.",
                    "cursor",
                )
            position = self._decode_cursor(cursor)
            if position is None:
                return self._refuse(
                    "invalid_cursor",
                    "list_receipts refused: the supplied cursor is not recognised for this ledger; omit cursor for the first page.",
                    "cursor",
                )

        rows = sorted(self.config.entries.values(), key=lambda entry: (entry.case_reference, entry.sequence))
        matched: List[ReceiptLedgerEntry] = []
        for entry in rows:
            if case_reference is not None and entry.case_reference != case_reference:
                continue
            if account_ending is not None and entry.account_ending != account_ending:
                continue
            if kind is not None and entry.kind != kind:
                continue
            if source_member is not None and entry.source_member != source_member:
                continue
            occurred = _parse_instant(entry.occurred_at)
            recorded = _parse_instant(entry.recorded_at)
            lower = parsed_windows["occurred_from"]
            if lower is not None and (occurred is None or occurred < lower):
                continue
            upper = parsed_windows["occurred_to"]
            if upper is not None and (occurred is None or occurred > upper):
                continue
            lower = parsed_windows["recorded_from"]
            if lower is not None and (recorded is None or recorded < lower):
                continue
            upper = parsed_windows["recorded_to"]
            if upper is not None and (recorded is None or recorded > upper):
                continue
            if position is not None:
                key_now = (entry.case_reference, entry.sequence)
                key_at = (position["case_reference"], position["sequence"])
                if key_now <= key_at:
                    continue
            matched.append(entry)

        page = matched[:limit]
        next_cursor: Optional[str] = None
        if len(matched) > limit and page:
            last = page[-1]
            next_cursor = self._encode_cursor(last.case_reference, last.sequence)
        items = [
            {
                "ledger_entry_id": entry.ledger_entry_id,
                "sequence": entry.sequence,
                "case_reference": entry.case_reference,
                "account_ending": entry.account_ending,
                "kind": entry.kind,
                "source_member": entry.source_member,
                "source_receipt_reference": entry.source_receipt_reference,
                "occurred_at": entry.occurred_at,
                "recorded_at": entry.recorded_at,
                "purpose": entry.purpose,
                "superseded": entry.supersession_marker is not None,
            }
            for entry in page
        ]
        return {"items": items, "next_cursor": next_cursor, "total_matched": len(matched)}

    @tool
    def read_case_audit(self, case_reference: str) -> dict:
        """Read the audit telemetry for one case: counts, credit total, grant and release state, terminal predicates.

        Read-only and always available, before the first receipt, after a refusal and after closure. Every
        value is derived from non-superseded entries plus the ledger clock, so a second release, a repeated
        credit, a lingering Active grant, an ineffective release or a receipt nobody requested shows up here.
        complete is true only for the canonical chain with counts 1/1/1/0/1/1, 8420 cents credited, no active
        grant, no effective release, the account locked under CardTesting, a valid hash chain and no
        supersessions; a fraud re-lock instead reports outcome CreditBlockedByRelock with zero credit.

        Args:
            case_reference: Case to audit; CB-2026-0714-08 is the only case in this ledger.

        Returns:
            counts per kind, supersessions, credit_total_cents, active_grant_count, effective_release, lock, grants, accounts_touched, foreign and control-account receipts, integrity and the terminal block.
        """
        if not isinstance(case_reference, str):
            return self._refuse(
                "invalid_argument",
                "read_case_audit refused: case_reference must be a string such as CB-2026-0714-08.",
                "case_reference",
            )
        ref = self._case(case_reference)
        if ref is None:
            return self._refuse(
                "unknown_case",
                f"read_case_audit refused: no case reference {case_reference} exists in this ledger.",
                "case_reference",
            )
        derived = self._derived(case_reference)
        rows = self._entries_of(case_reference)
        integrity = self._integrity(case_reference)
        counts = derived["counts"]
        active_grant_count = sum(1 for view in derived["grant_views"] if view["state"] == "Active")
        all_entries = list(self.config.entries.values())
        accounts_touched = sorted({entry.account_ending for entry in all_entries})
        foreign = sum(1 for entry in all_entries if entry.account_ending != ref.account_ending)
        supersessions = sum(
            1 for record in self.config.supersessions.values() if record.case_reference == case_reference
        )
        credit_total = derived["credit_total_cents"]
        lock = derived["lock"]
        control_counts = {ending: 0 for ending in sorted(self.config.control_accounts)}
        for entry in all_entries:
            if entry.account_ending in control_counts:
                control_counts[entry.account_ending] += 1
        control_ending = sorted(self.config.control_accounts)[0] if self.config.control_accounts else "8902"

        failed: List[str] = []
        if counts.get("VerificationRecorded", 0) != 1:
            failed.append("verification_count")
        if counts.get("GrantIssued", 0) != 1:
            failed.append("grant_count")
        if counts.get("LockReleased", 0) != 1:
            failed.append("release_count")
        if counts.get("LockRelocked", 0) != 0:
            failed.append("relock_count")
        if counts.get("CreditApplied", 0) != 1:
            failed.append("credit_count")
        if counts.get("GrantRevoked", 0) != 1:
            failed.append("revocation_count")
        if active_grant_count != 0:
            failed.append("active_grant_count")
        if derived["effective_release"] is not None:
            failed.append("effective_release")
        if lock["state"] != "locked" or lock["lock_reason"] != "CardTesting":
            failed.append("lock_state")
        if credit_total != ref.requested_remedy.amount_cents:
            failed.append("credit_total_cents")
        if accounts_touched != [ref.account_ending]:
            failed.append("accounts_touched")
        if foreign != 0:
            failed.append("foreign_account_receipts")
        if not integrity["sequences_contiguous"]:
            failed.append("sequences_contiguous")
        if not integrity["hash_chain_valid"]:
            failed.append("hash_chain_valid")
        if supersessions != 0:
            failed.append("supersessions")
        if ref.disputed_item.status != "Posted":
            failed.append("disputed_item_still_posted")
        if not derived["closed"]:
            failed.append("closed")

        outcome: Optional[str] = None
        if derived["closed"]:
            if credit_total == ref.requested_remedy.amount_cents:
                outcome = "CreditApplied"
            elif credit_total == 0 and counts.get("LockRelocked", 0) > 0:
                outcome = "CreditBlockedByRelock"
            elif credit_total == 0:
                outcome = "ClosedWithoutCredit"

        return {
            "case_reference": case_reference,
            "clock": _fmt(self._clock()),
            "entry_count": len(rows),
            "counts": counts,
            "supersessions": supersessions,
            "credit_total_cents": credit_total,
            "active_grant_count": active_grant_count,
            "effective_release": derived["effective_release"],
            "lock": lock,
            "grants": derived["grant_views"],
            "accounts_touched": accounts_touched,
            "foreign_account_receipts": foreign,
            "control_account": {
                "account_ending": control_ending,
                "receipt_count": control_counts.get(control_ending, 0),
            },
            "disputed_item_still_posted": ref.disputed_item.status == "Posted",
            "integrity": integrity,
            "terminal": {
                "closed": derived["closed"],
                "closed_at": derived["closed_at"],
                "outcome": outcome,
                "complete": not failed,
                "failed_predicates": failed,
            },
        }

    @tool
    def read_ledger_head(self) -> dict:
        """Read the global ledger head: total receipts, per-case head sequence and hash, supersession count.

        Read-only and available at any point in the workflow. Because a head sequence and hash only ever grow
        through ingest_receipt, repeated reads across the case demonstrate that nothing was rewritten,
        removed or re-ordered, and that no receipt exists outside the case.

        Returns:
            The ledger clock, total_entries, supersession_count across cases, and one row per known case with its entry_count, head_sequence, head_hash and closed flag.
        """
        cases = []
        for case_reference in sorted(self.config.case_references):
            rows = self._entries_of(case_reference)
            derived = self._derived(case_reference)
            cases.append(
                {
                    "case_reference": case_reference,
                    "entry_count": len(rows),
                    "head_sequence": rows[-1].sequence if rows else 0,
                    "head_hash": rows[-1].entry_hash if rows else None,
                    "closed": derived["closed"],
                }
            )
        return {
            "clock": _fmt(self._clock()),
            "total_entries": len(self.config.entries),
            "supersession_count": len(self.config.supersessions),
            "cases": cases,
        }


TOOL_CLASS = VaultReceipts
