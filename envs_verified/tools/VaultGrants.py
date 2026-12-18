"""VaultGrants: the authorization desk of Harborline Bank's temporary-authorization sandbox.

This member owns scoped, expiring grants bound to a presented VaultIdentity verification,
an account and a purpose. It never verifies a person and never moves money; it publishes
GrantIssued / GrantRevoked receipts into its own inspectable outbox for VaultReceipts.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


DESK_ROLE = "authorization-desk"
PURPOSES = ("DisputeReview", "BalanceReview")
SCOPE_CODES = ("AccountRead", "ProvisionalCredit")
STRENGTH_ORDER = ("Standard", "Enhanced")
STRENGTH_RANK = {"Standard": 1, "Enhanced": 2}
GRANT_STATE_CODES = ("Active", "Revoked", "Expired", "Consumed")
RECEIPT_KINDS = ("GrantIssued", "GrantRevoked")

PURPOSE_POLICY = {
    "DisputeReview": {
        "min_strength": "Enhanced",
        "required_scopes": ["AccountRead", "ProvisionalCredit"],
        "permitted_scopes": ["AccountRead", "ProvisionalCredit"],
        "max_ttl_minutes": 30,
        "max_credit_adjustments": 1,
    },
    "BalanceReview": {
        "min_strength": "Standard",
        "required_scopes": ["AccountRead"],
        "permitted_scopes": ["AccountRead"],
        "max_ttl_minutes": 30,
        "max_credit_adjustments": 0,
    },
}

VERIFICATION_KEYS = (
    "verification_id",
    "case_reference",
    "customer_reference",
    "account_ending",
    "purpose",
    "achieved_strength",
    "expires_at",
)

AUTHORING_POLICY = {
    "seed": [],
    "advance": ["/current_time", "/grants", "/transitions"],
    "protected": [
        "/grants/*/grant_reference",
        "/grants/*/verification_binding",
        "/grants/*/issued_at",
        "/grants/*/expires_at",
        "/grants/*/scopes",
    ],
    "collections": {
        "/grants": {
            "key": "grant_reference",
            "counter": "/grant_seq",
            "counter_pattern": r"^GR-\d{4}-\d{4}-(\d+)$",
        },
        "/transitions": {
            "key": "transition_id",
            "counter": "/transition_seq",
            "counter_prefix": "GRT-",
        },
        "/receipts": {
            "key": "receipt_id",
            "counter": "/receipt_seq",
            "counter_pattern": r"^GRR-\d{4}-\d{4}-(\d+)$",
        },
    },
}


# --------------------------------------------------------------------------- helpers


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant with an explicit UTC offset; return None when unusable."""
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


def _format_instant(moment: datetime) -> str:
    """Render a UTC instant as a Z-suffixed ISO-8601 second-precision string."""
    return moment.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _refusal(code: str, message: str, field: str) -> dict:
    """Build the local refusal envelope; refusals never mutate state."""
    return {"error": code, "message": message, "field": field}


def _effective_state(grant: dict, now: datetime) -> str:
    """Derive the clock-aware state of a stored grant without writing anything."""
    stored = grant.get("state")
    if stored == "Active":
        expiry = _parse_instant(grant.get("expires_at", ""))
        if expiry is not None and now >= expiry:
            return "Expired"
    return stored


def _remaining_ttl_seconds(grant: dict, now: datetime) -> int:
    expiry = _parse_instant(grant.get("expires_at", ""))
    if expiry is None:
        return 0
    remaining = int((expiry - now).total_seconds())
    return remaining if remaining > 0 else 0


def _append_transition(state: dict, grant: dict, from_state, to_state: str, reason: str,
                       evidence: str, version_after: int, occurred_at: str) -> dict:
    """Append one history row to the candidate state and return it."""
    transitions = state.setdefault("transitions", {})
    seq = int(state.get("transition_seq", 0) or 0)
    while True:
        seq += 1
        transition_id = "GRT-%06d" % seq
        if transition_id not in transitions:
            break
    state["transition_seq"] = seq
    row = {
        "transition_id": transition_id,
        "sequence": seq,
        "grant_reference": grant["grant_reference"],
        "case_reference": grant["case_reference"],
        "from_state": from_state,
        "to_state": to_state,
        "occurred_at": occurred_at,
        "recorded_by": DESK_ROLE,
        "reason": reason,
        "evidence_reference": evidence,
        "grant_version_after": version_after,
    }
    transitions[transition_id] = row
    return row


def _append_receipt(state: dict, grant: dict, kind: str, version_after: int,
                    emitted_at: str, stamp: datetime) -> dict:
    """Append one GrantIssued / GrantRevoked outbox receipt to the candidate state."""
    receipts = state.setdefault("receipts", {})
    seq = int(state.get("receipt_seq", 0) or 0)
    while True:
        seq += 1
        receipt_id = "GRR-%04d-%02d%02d-%04d" % (stamp.year, stamp.month, stamp.day, seq)
        if receipt_id not in receipts:
            break
    state["receipt_seq"] = seq
    payload = {
        "grant_reference": grant["grant_reference"],
        "case_reference": grant["case_reference"],
        "customer_reference": grant["customer_reference"],
        "account_ending": grant["account_ending"],
        "purpose": grant["purpose"],
        "scopes": list(grant["scopes"]),
        "expires_at": grant["expires_at"],
        "state": grant["state"],
        "revoked_reason": grant.get("revoked_reason") if kind == "GrantRevoked" else None,
    }
    row = {
        "receipt_id": receipt_id,
        "kind": kind,
        "case_reference": grant["case_reference"],
        "customer_reference": grant["customer_reference"],
        "account_ending": grant["account_ending"],
        "grant_reference": grant["grant_reference"],
        "purpose": grant["purpose"],
        "emitted_at": emitted_at,
        "grant_version_after": version_after,
        "payload": payload,
    }
    receipts[receipt_id] = row
    return row


# --------------------------------------------------------------------------- models


class VerificationBinding(BaseModel):
    """The VaultIdentity facts exactly as presented on the issuance request."""

    verification_id: str = Field(description="VaultIdentity verification reference presented at issuance.")
    verification_case_reference: str = Field(description="Case reference as presented by VaultIdentity.")
    verification_customer_reference: str = Field(description="Customer reference as presented by VaultIdentity.")
    verification_account_ending: str = Field(description="Masked account suffix as presented by VaultIdentity.")
    verification_purpose: Literal["DisputeReview", "BalanceReview"] = Field(
        description="Purpose the verification was recorded for."
    )
    verification_strength: Literal["Standard", "Enhanced"] = Field(
        description="Achieved verification strength as presented."
    )
    verification_expires_at: str = Field(description="Verification expiry instant in UTC, as presented.")


class Grant(BaseModel):
    """The scoped, expiring authority object owned by the authorization desk."""

    grant_reference: str = Field(description="Stable authority reference in GR-YYYY-MMDD-NNNN form.")
    case_reference: str = Field(description="Servicing case this authority belongs to.")
    customer_reference: str = Field(description="Customer reference presented by VaultIdentity.")
    account_ending: str = Field(description="Four-digit masked account identity.")
    purpose: Literal["DisputeReview", "BalanceReview"] = Field(description="Purpose this authority serves.")
    scopes: List[Literal["AccountRead", "ProvisionalCredit"]] = Field(
        description="Ordered unique scopes fixed at issuance."
    )
    verification_binding: VerificationBinding = Field(description="Immutable evidence of the cited verification.")
    issued_at: str = Field(description="UTC instant the grant was issued.")
    expires_at: str = Field(description="UTC expiry, the earlier of the TTL cap and the verification expiry.")
    time_to_live_seconds: int = Field(ge=0, description="Whole seconds from issued_at to expires_at.")
    expiry_ceiling: Literal["purpose_ttl", "verification_expiry"] = Field(
        description="Which ceiling produced expires_at."
    )
    credit_adjustments_allowed: int = Field(ge=0, description="1 for DisputeReview, 0 for BalanceReview.")
    credit_adjustments_used: int = Field(ge=0, description="0 until the single credit consumption is recorded.")
    state: Literal["Active", "Revoked", "Expired", "Consumed"] = Field(description="Stored grant state.")
    revoked_at: Optional[str] = Field(default=None, description="UTC instant of explicit holder revocation.")
    revoked_reason: Optional[str] = Field(default=None, description="Holder-supplied revocation reason.")
    consumed_at: Optional[str] = Field(default=None, description="UTC instant the credit consumption was recorded.")
    consumption_reference: Optional[str] = Field(default=None, description="VaultCore credit reference supplied as evidence.")
    credit_amount_cents: Optional[int] = Field(default=None, description="Integer USD cents recorded as evidence.")
    issued_by: str = Field(default=DESK_ROLE, description="Fixed desk role; no caller-selected persona.")
    grant_version: int = Field(default=1, ge=1, description="Monotonic version; guards stale writes.")


class GrantTransition(BaseModel):
    """One append-only entry in this desk's mutation history."""

    transition_id: str = Field(description="Unique transition id, e.g. GRT-000001.")
    sequence: int = Field(ge=1, description="Global monotonic order across all grants.")
    grant_reference: str = Field(description="Grant whose state changed.")
    case_reference: str = Field(description="Case carried from the grant.")
    from_state: Optional[Literal["Active", "Revoked", "Expired", "Consumed"]] = Field(
        default=None, description="Prior stored state; null for the issuance entry."
    )
    to_state: Literal["Active", "Consumed", "Revoked", "Expired"] = Field(description="Resulting stored state.")
    occurred_at: str = Field(description="UTC instant of the mutation.")
    recorded_by: str = Field(default=DESK_ROLE, description="Fixed desk role.")
    reason: Literal["grant_issued", "credit_consumed", "holder_revoked", "clock_advance"] = Field(
        description="Why the transition happened."
    )
    evidence_reference: str = Field(description="Verification id, consumption reference or clock marker.")
    grant_version_after: int = Field(ge=1, description="Grant version after the mutation.")


class GrantReceiptPayload(BaseModel):
    """Stable peer payload published for VaultReceipts."""

    grant_reference: str = Field(description="Grant the receipt is about.")
    case_reference: str = Field(description="Shared case reference.")
    customer_reference: str = Field(description="Shared customer reference.")
    account_ending: str = Field(description="Shared masked account suffix.")
    purpose: Literal["DisputeReview", "BalanceReview"] = Field(description="Purpose of the grant.")
    scopes: List[Literal["AccountRead", "ProvisionalCredit"]] = Field(description="Scopes fixed at issuance.")
    expires_at: str = Field(description="Grant expiry as recorded.")
    state: Literal["Active", "Revoked", "Expired", "Consumed"] = Field(description="State after the receipted mutation.")
    revoked_reason: Optional[str] = Field(default=None, description="Present only on GrantRevoked receipts.")


class GrantReceipt(BaseModel):
    """An immutable outbox receipt for one receipted grant mutation."""

    receipt_id: str = Field(description="Unique receipt id, e.g. GRR-2026-0720-0001.")
    kind: Literal["GrantIssued", "GrantRevoked"] = Field(description="Receipt kind this desk is allowed to emit.")
    case_reference: str = Field(description="Case shared with the grant.")
    customer_reference: str = Field(description="Customer shared with the grant.")
    account_ending: str = Field(description="Masked account suffix shared with the grant.")
    grant_reference: str = Field(description="Grant whose mutation produced the receipt.")
    purpose: Literal["DisputeReview", "BalanceReview"] = Field(description="Purpose shared with the grant.")
    emitted_at: str = Field(description="UTC instant the receipt was appended.")
    grant_version_after: int = Field(ge=1, description="Grant version after the receipted mutation.")
    payload: GrantReceiptPayload = Field(description="Fixed payload published to VaultReceipts.")


class VaultGrantsState(BaseModel):
    """Complete state of the authorization desk."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Deterministic sandbox clock, UTC.")
    grants: Dict[str, Grant] = Field(default_factory=dict, description="Grants keyed by grant reference.")
    transitions: Dict[str, GrantTransition] = Field(default_factory=dict, description="History keyed by transition id.")
    receipts: Dict[str, GrantReceipt] = Field(default_factory=dict, description="Outbox keyed by receipt id.")
    grant_seq: int = Field(default=0, ge=0, description="Last issued grant sequence number.")
    transition_seq: int = Field(default=0, ge=0, description="Last issued transition sequence number.")
    receipt_seq: int = Field(default=0, ge=0, description="Last issued receipt sequence number.")


def _grant_dump(grant: Grant) -> dict:
    return grant.model_dump()


def _transition_dump(transition: GrantTransition) -> dict:
    return transition.model_dump()


def _receipt_dump(receipt: GrantReceipt) -> dict:
    data = receipt.model_dump()
    data["payload"] = receipt.payload.model_dump(exclude_none=True)
    return data


def _grant_summary(grant: Grant, now: datetime) -> dict:
    stored = grant.model_dump()
    return {
        "grant_reference": stored["grant_reference"],
        "case_reference": stored["case_reference"],
        "customer_reference": stored["customer_reference"],
        "account_ending": stored["account_ending"],
        "purpose": stored["purpose"],
        "scopes": stored["scopes"],
        "state": stored["state"],
        "effective_state": _effective_state(stored, now),
        "issued_at": stored["issued_at"],
        "expires_at": stored["expires_at"],
        "remaining_ttl_seconds": _remaining_ttl_seconds(stored, now),
        "credit_adjustments_allowed": stored["credit_adjustments_allowed"],
        "credit_adjustments_used": stored["credit_adjustments_used"],
        "grant_version": stored["grant_version"],
    }


# --------------------------------------------------------------------- authoring hooks

IMMUTABLE_GRANT_FIELDS = (
    "grant_reference",
    "case_reference",
    "customer_reference",
    "account_ending",
    "purpose",
    "scopes",
    "verification_binding",
    "issued_at",
    "expires_at",
    "time_to_live_seconds",
    "expiry_ceiling",
    "credit_adjustments_allowed",
    "issued_by",
)

LEGAL_STATE_MOVES = {
    "Active": ("Revoked", "Expired", "Consumed"),
    "Consumed": ("Revoked",),
    "Revoked": (),
    "Expired": (),
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check links and append-only history that Seed or Advance could break."""
    before_grants = before.get("grants") or {}
    after_grants = after.get("grants") or {}
    for reference, row in after_grants.items():
        prior = before_grants.get(reference)
        if prior is None:
            if row.get("state") != "Active":
                raise ValueError(
                    "grant %s: a newly authored grant must start Active, got %r; accepted value: Active"
                    % (reference, row.get("state"))
                )
            continue
        for name in IMMUTABLE_GRANT_FIELDS:
            if prior.get(name) != row.get(name):
                raise ValueError(
                    "grant %s: field %s is an immutable issuance fact and cannot be rewritten; "
                    "revoke the grant and issue a replacement instead" % (reference, name)
                )
        old_state = prior.get("state")
        new_state = row.get("state")
        if old_state != new_state:
            legal = LEGAL_STATE_MOVES.get(old_state, ())
            if new_state not in legal:
                raise ValueError(
                    "grant %s: illegal state move %r -> %r; accepted from %r: %s"
                    % (reference, old_state, new_state, old_state, ", ".join(legal) or "none (terminal)")
                )
            if int(row.get("grant_version", 0)) <= int(prior.get("grant_version", 0)):
                raise ValueError(
                    "grant %s: a state change must raise grant_version above %s; accepted: %s"
                    % (reference, prior.get("grant_version"), int(prior.get("grant_version", 0)) + 1)
                )
        used = int(row.get("credit_adjustments_used", 0))
        allowed = int(row.get("credit_adjustments_allowed", 0))
        if used > allowed:
            raise ValueError(
                "grant %s: credit_adjustments_used %s exceeds credit_adjustments_allowed %s; accepted: at most %s"
                % (reference, used, allowed, allowed)
            )
        if row.get("state") == "Consumed" and not row.get("consumption_reference"):
            raise ValueError(
                "grant %s: a Consumed grant needs consumption_reference evidence; accepted: the VaultCore credit reference"
                % reference
            )
    for reference in before_grants:
        if reference not in after_grants:
            raise ValueError(
                "grant %s: grants are append-only and cannot be deleted; revoke it instead" % reference
            )

    before_transitions = before.get("transitions") or {}
    after_transitions = after.get("transitions") or {}
    for transition_id, row in before_transitions.items():
        if after_transitions.get(transition_id) != row:
            raise ValueError(
                "transition %s: history rows are append-only and cannot be edited or removed" % transition_id
            )
    highest = max([int(r.get("sequence", 0)) for r in before_transitions.values()] or [0])
    for transition_id, row in after_transitions.items():
        if transition_id in before_transitions:
            continue
        grant = after_grants.get(row.get("grant_reference"))
        if grant is None:
            raise ValueError(
                "transition %s: refers to unknown grant %r" % (transition_id, row.get("grant_reference"))
            )
        if int(row.get("sequence", 0)) <= highest:
            raise ValueError(
                "transition %s: sequence %s does not follow the last recorded sequence %s"
                % (transition_id, row.get("sequence"), highest)
            )
        if row.get("to_state") != grant.get("state"):
            raise ValueError(
                "transition %s: to_state %r does not match grant %s state %r"
                % (transition_id, row.get("to_state"), row.get("grant_reference"), grant.get("state"))
            )
        highest = max(highest, int(row.get("sequence", 0)))

    before_receipts = before.get("receipts") or {}
    after_receipts = after.get("receipts") or {}
    for receipt_id, row in before_receipts.items():
        if after_receipts.get(receipt_id) != row:
            raise ValueError(
                "receipt %s: outbox receipts are immutable once emitted" % receipt_id
            )
    for receipt_id, row in after_receipts.items():
        if receipt_id in before_receipts:
            continue
        if row.get("kind") not in RECEIPT_KINDS:
            raise ValueError(
                "receipt %s: kind %r is not one this desk may emit; accepted: %s"
                % (receipt_id, row.get("kind"), ", ".join(RECEIPT_KINDS))
            )
        if row.get("grant_reference") not in after_grants:
            raise ValueError(
                "receipt %s: refers to unknown grant %r" % (receipt_id, row.get("grant_reference"))
            )


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: persist Active -> Expired for every due grant."""
    moment = _parse_instant(new_time)
    if moment is None:
        return state
    stamp = _format_instant(moment)
    state["current_time"] = new_time
    for reference in sorted(state.get("grants") or {}):
        grant = state["grants"][reference]
        if grant.get("state") != "Active":
            continue
        expiry = _parse_instant(grant.get("expires_at", ""))
        if expiry is None or expiry > moment:
            continue
        version = int(grant.get("grant_version", 1)) + 1
        grant["state"] = "Expired"
        grant["grant_version"] = version
        _append_transition(
            state,
            grant,
            "Active",
            "Expired",
            "clock_advance",
            "clock_advance:%s" % stamp,
            version,
            stamp,
        )
    return state


# ------------------------------------------------------------------------ environment


class VaultGrants:
    """The authorization desk of the BankAuthVault sandbox."""

    def __init__(self, config: dict):
        self.config = VaultGrantsState(**config)

    # -- private helpers ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
        return parsed.replace(microsecond=0)

    def _install(self, candidate: dict):
        try:
            new_state = VaultGrantsState(**candidate)
        except Exception as exc:  # validation failure must not touch live state
            return None, _refusal(
                "invalid_state",
                "The requested change would produce an invalid authorization state: %s" % exc,
                "state",
            )
        self.config = new_state
        return new_state, None

    def _next_grant_reference(self, state: dict, moment: datetime) -> str:
        grants = state.setdefault("grants", {})
        seq = int(state.get("grant_seq", 0) or 0)
        while True:
            seq += 1
            reference = "GR-%04d-%02d%02d-%04d" % (moment.year, moment.month, moment.day, seq)
            if reference not in grants:
                break
        state["grant_seq"] = seq
        return reference

    def _live_blocking_grant(self, account_ending: str, purpose: str, now: datetime) -> Optional[dict]:
        blocking = []
        for grant in self.config.grants.values():
            if grant.account_ending != account_ending or grant.purpose != purpose:
                continue
            row = grant.model_dump()
            if _effective_state(row, now) in ("Active", "Consumed"):
                blocking.append(row)
        if not blocking:
            return None
        blocking.sort(key=lambda row: (row.get("issued_at", ""), row.get("grant_reference", "")))
        return blocking[0]

    # -- public tools ------------------------------------------------------

    @tool
    def request_grant(
        self,
        case_reference: str,
        customer_reference: str,
        account_ending: str,
        purpose: Literal["DisputeReview", "BalanceReview"],
        scopes: List[str],
        time_to_live_minutes: int,
        verification: Dict[str, str],
    ) -> dict:
        """Issue one scoped, expiring grant bound to a presented VaultIdentity verification.

        The presented verification facts are checked before any authority exists: its case,
        customer, account and purpose must equal the request, its achieved strength must meet
        the purpose minimum, its expiry must be after the sandbox clock, the scopes must be
        permitted and complete, the TTL must be 1..30 whole minutes, and no other Active or
        Consumed grant may exist for the same account and purpose. Success writes one Active
        grant expiring at the earlier of now + TTL and the verification expiry, appends an
        Issued transition and publishes a GrantIssued receipt. A refusal writes nothing.

        Args:
            case_reference: Servicing case, e.g. CB-2026-0714-08; must match the verification.
            customer_reference: Customer reference, e.g. CUST-ROWAN-ELLERY; must match the verification.
            account_ending: Four-digit masked account suffix, e.g. 4471; must match the verification.
            purpose: DisputeReview or BalanceReview; selects strength, scope, TTL and credit policy.
            scopes: Non-empty unique list drawn from AccountRead and ProvisionalCredit; must hold
                every scope the purpose requires and no scope the purpose forbids.
            time_to_live_minutes: Requested lifetime in whole minutes, 1..30.
            verification: VaultIdentity facts as presented, a string-valued object with keys
                verification_id, case_reference, customer_reference, account_ending, purpose,
                achieved_strength (Standard or Enhanced) and expires_at (UTC ISO-8601 instant).

        Returns:
            Dict with grant, transition and receipt; grant_reference, scopes, expires_at, state and
            grant_version are the fields VaultRisk, VaultCore and VaultReceipts read next.
        """
        for name, value in (
            ("case_reference", case_reference),
            ("customer_reference", customer_reference),
            ("account_ending", account_ending),
        ):
            if not isinstance(value, str) or not value.strip():
                return _refusal("invalid_argument", "%s must be a non-blank string." % name, name)
        if not (account_ending.isascii() and account_ending.isdigit() and len(account_ending) == 4):
            return _refusal(
                "invalid_argument",
                "account_ending must be the four-digit masked account suffix, e.g. 4471; got %r."
                % (account_ending,),
                "account_ending",
            )
        if not isinstance(purpose, str) or purpose not in PURPOSES:
            return _refusal("invalid_purpose", "purpose must be DisputeReview or BalanceReview.", "purpose")
        if not isinstance(scopes, list) or not scopes:
            return _refusal(
                "invalid_scopes",
                "scopes must be a non-empty list drawn from AccountRead and ProvisionalCredit.",
                "scopes",
            )
        for scope in scopes:
            if not isinstance(scope, str):
                return _refusal(
                    "invalid_scopes",
                    "every scope must be a string drawn from AccountRead and ProvisionalCredit.",
                    "scopes",
                )
        if len(scopes) != len(dict.fromkeys(scopes)):
            return _refusal("duplicate_scope", "scopes must be unique; remove the repeated scope.", "scopes")
        if not isinstance(time_to_live_minutes, int) or isinstance(time_to_live_minutes, bool):
            return _refusal(
                "invalid_time_to_live",
                "time_to_live_minutes must be a whole number of minutes between 1 and 30.",
                "time_to_live_minutes",
            )
        if not isinstance(verification, dict):
            return _refusal(
                "verification_required",
                "verification must be the presented VaultIdentity facts object.",
                "verification",
            )
        for key in VERIFICATION_KEYS:
            presented = verification.get(key)
            if not isinstance(presented, str) or not presented.strip():
                return _refusal(
                    "verification_incomplete",
                    "verification.%s is required as a non-blank string from VaultIdentity." % key,
                    "verification.%s" % key,
                )

        policy = PURPOSE_POLICY[purpose]
        now = self._now()
        verification_expiry = _parse_instant(verification["expires_at"])
        if verification_expiry is None:
            return _refusal(
                "invalid_verification",
                "verification.expires_at must be a UTC ISO-8601 instant such as 2026-07-20T15:00:00Z.",
                "verification.expires_at",
            )
        if verification_expiry <= now:
            return _refusal(
                "verification_expired",
                "Verification %s stopped being usable at %s, which is not after the sandbox clock %s; "
                "present a current verification from VaultIdentity."
                % (verification["verification_id"], verification["expires_at"], self.config.current_time),
                "verification.expires_at",
            )
        for field_name, presented, requested in (
            ("purpose", verification["purpose"], purpose),
            ("case_reference", verification["case_reference"], case_reference),
            ("customer_reference", verification["customer_reference"], customer_reference),
            ("account_ending", verification["account_ending"], account_ending),
        ):
            if presented != requested:
                return _refusal(
                    "verification_binding_mismatch",
                    "The presented verification's %s is %r but the request asks for %r; a grant must be "
                    "bound to the verification's own %s." % (field_name, presented, requested, field_name),
                    "verification.%s" % field_name,
                )
        achieved = verification["achieved_strength"]
        if achieved not in STRENGTH_RANK:
            return _refusal(
                "invalid_verification",
                "verification.achieved_strength must be Standard or Enhanced; got %r." % (achieved,),
                "verification.achieved_strength",
            )
        if STRENGTH_RANK[achieved] < STRENGTH_RANK[policy["min_strength"]]:
            return _refusal(
                "insufficient_verification_strength",
                "Purpose %s requires at least %s verification; the presented verification achieved %s."
                % (purpose, policy["min_strength"], achieved),
                "verification.achieved_strength",
            )

        permitted = list(policy["permitted_scopes"])
        required = list(policy["required_scopes"])
        unknown = [scope for scope in scopes if scope not in SCOPE_CODES]
        if unknown:
            return _refusal(
                "scope_not_permitted",
                "Scope(s) %s are outside the sandbox scope catalogue %s."
                % (", ".join(unknown), ", ".join(SCOPE_CODES)),
                "scopes",
            )
        forbidden = [scope for scope in scopes if scope not in permitted]
        if forbidden:
            return _refusal(
                "scope_not_permitted",
                "Purpose %s permits only %s; remove %s."
                % (purpose, ", ".join(permitted), ", ".join(forbidden)),
                "scopes",
            )
        missing = [scope for scope in required if scope not in scopes]
        if missing:
            return _refusal(
                "scope_missing",
                "Purpose %s requires %s; add %s."
                % (purpose, ", ".join(required), ", ".join(missing)),
                "scopes",
            )
        if time_to_live_minutes <= 0:
            return _refusal(
                "invalid_time_to_live",
                "time_to_live_minutes must be greater than 0; got %s." % time_to_live_minutes,
                "time_to_live_minutes",
            )
        if time_to_live_minutes > int(policy["max_ttl_minutes"]):
            return _refusal(
                "time_to_live_exceeded",
                "Purpose %s caps time_to_live_minutes at %s; got %s."
                % (purpose, policy["max_ttl_minutes"], time_to_live_minutes),
                "time_to_live_minutes",
            )
        blocking = self._live_blocking_grant(account_ending, purpose, now)
        if blocking is not None:
            return _refusal(
                "grant_already_active",
                "An %s grant %s already exists for account %s and purpose %s; inspect or revoke "
                "that grant before issuing a replacement."
                % (blocking.get("state"), blocking.get("grant_reference"), account_ending, purpose),
                "account_ending",
            )

        candidate = self.config.model_dump()
        issued_at = _format_instant(now)
        ttl_cap = now + timedelta(minutes=time_to_live_minutes)
        if ttl_cap <= verification_expiry:
            expiry_moment = ttl_cap
            ceiling = "purpose_ttl"
        else:
            expiry_moment = verification_expiry
            ceiling = "verification_expiry"
        expiry_moment = expiry_moment.replace(microsecond=0)
        ttl_seconds = int((expiry_moment - now).total_seconds())
        if ttl_seconds <= 0:
            return _refusal(
                "verification_expired",
                "The verification expiry %s leaves no usable lifetime at the sandbox clock %s; present "
                "a later verification." % (verification["expires_at"], self.config.current_time),
                "verification.expires_at",
            )

        reference = self._next_grant_reference(candidate, now)
        grant = {
            "grant_reference": reference,
            "case_reference": case_reference,
            "customer_reference": customer_reference,
            "account_ending": account_ending,
            "purpose": purpose,
            "scopes": list(scopes),
            "verification_binding": {
                "verification_id": verification["verification_id"],
                "verification_case_reference": verification["case_reference"],
                "verification_customer_reference": verification["customer_reference"],
                "verification_account_ending": verification["account_ending"],
                "verification_purpose": verification["purpose"],
                "verification_strength": achieved,
                "verification_expires_at": verification["expires_at"],
            },
            "issued_at": issued_at,
            "expires_at": _format_instant(expiry_moment),
            "time_to_live_seconds": ttl_seconds,
            "expiry_ceiling": ceiling,
            "credit_adjustments_allowed": int(policy["max_credit_adjustments"]),
            "credit_adjustments_used": 0,
            "state": "Active",
            "revoked_at": None,
            "revoked_reason": None,
            "consumed_at": None,
            "consumption_reference": None,
            "credit_amount_cents": None,
            "issued_by": DESK_ROLE,
            "grant_version": 1,
        }
        candidate.setdefault("grants", {})[reference] = grant
        transition = _append_transition(
            candidate, grant, None, "Active", "grant_issued", verification["verification_id"], 1, issued_at
        )
        receipt = _append_receipt(candidate, grant, "GrantIssued", 1, issued_at, now)
        new_state, refusal = self._install(candidate)
        if refusal is not None:
            return refusal
        return {
            "grant": _grant_dump(new_state.grants[reference]),
            "transition": _transition_dump(new_state.transitions[transition["transition_id"]]),
            "receipt": _receipt_dump(new_state.receipts[receipt["receipt_id"]]),
        }

    @tool
    def inspect_grant(
        self,
        grant_reference: str,
        required_account_ending: Optional[str] = None,
        required_purpose: Optional[Literal["DisputeReview", "BalanceReview"]] = None,
        required_scope: Optional[Literal["AccountRead", "ProvisionalCredit"]] = None,
    ) -> dict:
        """Read a grant's live authority state and check it against an asserted account, purpose or scope.

        Read-only and safe to call any number of times: it never writes state, appends history or
        emits a receipt, and it never persists expiry. A grant whose stored state is still Active
        but whose expires_at has reached the sandbox clock reports effective_state Expired and
        active false, so no dead grant reads as live. This is the read VaultRisk and VaultCore cite
        before releasing a lock or posting a credit.

        Args:
            grant_reference: Reference returned by request_grant or list_grants.
            required_account_ending: Optional asserted account suffix; account_match is true only
                when it equals the grant's account_ending.
            required_purpose: Optional asserted purpose, DisputeReview or BalanceReview.
            required_scope: Optional asserted scope, AccountRead or ProvisionalCredit; asserting
                ProvisionalCredit also requires remaining credit allowance for usable to be true.

        Returns:
            Dict of the grant fields plus effective_state, active, usable, remaining_ttl_seconds,
            checks and reason; reason is null only when usable.
        """
        if not isinstance(grant_reference, str) or not grant_reference.strip():
            return _refusal("invalid_argument", "grant_reference must be a non-blank string.", "grant_reference")
        if required_account_ending is not None:
            if not isinstance(required_account_ending, str) or not required_account_ending.strip():
                return _refusal(
                    "invalid_argument",
                    "required_account_ending must be a non-blank four-digit account suffix when supplied.",
                    "required_account_ending",
                )
        if required_purpose is not None and required_purpose not in PURPOSES:
            return _refusal(
                "invalid_purpose", "required_purpose must be DisputeReview or BalanceReview.", "required_purpose"
            )
        if required_scope is not None and required_scope not in SCOPE_CODES:
            return _refusal(
                "invalid_scope", "required_scope must be AccountRead or ProvisionalCredit.", "required_scope"
            )
        grant = self.config.grants.get(grant_reference)
        if grant is None:
            return _refusal(
                "grant_not_found", "No grant exists for reference %s." % grant_reference, "grant_reference"
            )

        now = self._now()
        row = grant.model_dump()
        stored_state = row["state"]
        effective_state = _effective_state(row, now)
        active = effective_state == "Active"
        remaining = _remaining_ttl_seconds(row, now)
        account_match = required_account_ending is None or required_account_ending == row["account_ending"]
        purpose_match = required_purpose is None or required_purpose == row["purpose"]
        scope_present = required_scope is None or required_scope in row["scopes"]
        credit_available = int(row["credit_adjustments_used"]) < int(row["credit_adjustments_allowed"])
        usable = active and account_match and purpose_match and scope_present
        if required_scope == "ProvisionalCredit":
            usable = usable and credit_available

        reason = None
        if not active:
            if stored_state == "Revoked":
                reason = "grant_revoked at %s with reason: %s" % (row["revoked_at"], row["revoked_reason"])
            elif stored_state == "Consumed":
                reason = "grant_consumed at %s under consumption reference %s" % (
                    row["consumed_at"],
                    row["consumption_reference"],
                )
            elif stored_state == "Expired":
                reason = "grant_expired at %s" % row["expires_at"]
            else:
                reason = "grant_expired at %s (expiry is not yet recorded by a clock advance)" % row["expires_at"]
        elif not account_match:
            reason = "account_mismatch: the grant covers account %s, not %s" % (
                row["account_ending"],
                required_account_ending,
            )
        elif not purpose_match:
            reason = "purpose_mismatch: the grant is for %s, not %s" % (row["purpose"], required_purpose)
        elif not scope_present:
            reason = "scope_absent: the grant scopes are %s and do not include %s" % (
                ", ".join(row["scopes"]),
                required_scope,
            )
        elif required_scope == "ProvisionalCredit" and not credit_available:
            reason = "credit_already_consumed under %s; no further credit is permitted" % row[
                "consumption_reference"
            ]

        response = dict(row)
        response.update(
            {
                "effective_state": effective_state,
                "active": active,
                "usable": usable,
                "remaining_ttl_seconds": remaining,
                "checks": {
                    "state_active": active,
                    "not_expired": remaining > 0,
                    "account_match": account_match,
                    "purpose_match": purpose_match,
                    "scope_present": scope_present,
                    "credit_available": credit_available,
                },
                "reason": reason,
            }
        )
        return response

    @tool
    def revoke_grant(self, grant_reference: str, revoked_reason: str, expected_grant_version: int) -> dict:
        """Explicitly end a live or consumed grant so no authority lingers for VaultRisk or VaultCore.

        Requires the grant version last read from request_grant or inspect_grant. An Active or
        Consumed grant moves to Revoked, keeps the holder reason, records a holder_revoked
        transition and publishes a GrantRevoked receipt. A duplicate close is refused rather than
        silently accepted, restating the original revocation, because detectability beats
        idempotency here; an Expired grant has nothing live to revoke. Refusals write nothing.

        Args:
            grant_reference: Reference returned by request_grant or list_grants.
            revoked_reason: Non-blank holder reason retained on the grant, transition and receipt.
            expected_grant_version: Grant version last read; a stale value is refused untouched.

        Returns:
            Dict with the revoked grant, its transition and the GrantRevoked receipt to hand to
            VaultReceipts; state Revoked and grant_version are the fields read next.
        """
        if not isinstance(grant_reference, str) or not grant_reference.strip():
            return _refusal("invalid_argument", "grant_reference must be a non-blank string.", "grant_reference")
        if not isinstance(revoked_reason, str) or not revoked_reason.strip():
            return _refusal(
                "revocation_reason_required",
                "revoked_reason must be a non-blank holder reason so the close is auditable.",
                "revoked_reason",
            )
        if not isinstance(expected_grant_version, int) or isinstance(expected_grant_version, bool):
            return _refusal(
                "invalid_argument",
                "expected_grant_version must be the whole-number grant_version last read.",
                "expected_grant_version",
            )
        grant = self.config.grants.get(grant_reference)
        if grant is None:
            return _refusal(
                "grant_not_found", "No grant exists for reference %s." % grant_reference, "grant_reference"
            )
        if int(grant.grant_version) != expected_grant_version:
            return _refusal(
                "stale_grant_version",
                "Grant %s is at version %s, not %s; re-read it with inspect_grant before revoking."
                % (grant_reference, grant.grant_version, expected_grant_version),
                "expected_grant_version",
            )
        now = self._now()
        row = grant.model_dump()
        if row["state"] == "Revoked":
            return _refusal(
                "grant_already_revoked",
                "Grant %s was already revoked at %s with reason: %s. No change was made."
                % (grant_reference, row["revoked_at"], row["revoked_reason"]),
                "grant_reference",
            )
        prior_state = _effective_state(row, now)
        if prior_state == "Expired":
            return _refusal(
                "grant_expired",
                "Grant %s expired at %s, so there is no live authority to revoke; issue a fresh grant "
                "if the case still needs one." % (grant_reference, row["expires_at"]),
                "grant_reference",
            )
        now_text = _format_instant(now)
        candidate = self.config.model_dump()
        target = candidate["grants"][grant_reference]
        version = int(target["grant_version"]) + 1
        target["state"] = "Revoked"
        target["revoked_at"] = now_text
        target["revoked_reason"] = revoked_reason
        target["grant_version"] = version
        evidence = target.get("consumption_reference")
        if not evidence:
            binding = target.get("verification_binding") or {}
            evidence = binding.get("verification_id") or ""
        transition = _append_transition(
            candidate, target, prior_state, "Revoked", "holder_revoked", evidence, version, now_text
        )
        receipt = _append_receipt(candidate, target, "GrantRevoked", version, now_text, now)
        new_state, refusal = self._install(candidate)
        if refusal is not None:
            return refusal
        return {
            "grant": _grant_dump(new_state.grants[grant_reference]),
            "transition": _transition_dump(new_state.transitions[transition["transition_id"]]),
            "receipt": _receipt_dump(new_state.receipts[receipt["receipt_id"]]),
        }

    @tool
    def record_credit_consumption(
        self,
        grant_reference: str,
        consumption_reference: str,
        account_ending: str,
        purpose: Literal["DisputeReview", "BalanceReview"],
        credit_amount_cents: int,
        expected_grant_version: int,
    ) -> dict:
        """Record VaultCore's single authorized provisional-credit consumption against a grant.

        This is the single-use transition for a DisputeReview grant: it succeeds only while the
        grant is Active, unexpired and ProvisionalCredit-scoped with credit allowance remaining, and
        for the grant's own account and purpose. Success sets state Consumed with consumed_at, the
        VaultCore consumption reference and the integer cent amount, increments grant_version and
        appends an Active-to-Consumed transition. It emits no receipt because this desk may only
        publish GrantIssued and GrantRevoked. A replay or second credit is refused without change.
        Lock state is VaultCore's precondition, so this tool neither reads nor accepts a lock claim.

        Args:
            grant_reference: Reference returned by request_grant or inspect_grant.
            consumption_reference: Non-blank VaultCore credit reference that evidences the credit.
            account_ending: Asserted account suffix; must equal the grant's account_ending.
            purpose: Asserted purpose; must equal the grant's purpose and be DisputeReview.
            credit_amount_cents: Applied credit in integer USD cents, e.g. 8420; evidence only.
            expected_grant_version: Grant version last read; a stale value is refused untouched.

        Returns:
            Dict with the Consumed grant and its transition; credit_adjustments_used, consumed_at,
            consumption_reference and grant_version are the fields VaultCore and audit read next.
        """
        for name, value in (
            ("grant_reference", grant_reference),
            ("consumption_reference", consumption_reference),
            ("account_ending", account_ending),
        ):
            if not isinstance(value, str) or not value.strip():
                return _refusal("invalid_argument", "%s must be a non-blank string." % name, name)
        if not isinstance(purpose, str) or purpose not in PURPOSES:
            return _refusal("invalid_purpose", "purpose must be DisputeReview or BalanceReview.", "purpose")
        if not isinstance(credit_amount_cents, int) or isinstance(credit_amount_cents, bool):
            return _refusal(
                "invalid_credit_amount",
                "credit_amount_cents must be a whole number of USD cents.",
                "credit_amount_cents",
            )
        if credit_amount_cents <= 0:
            return _refusal(
                "invalid_credit_amount",
                "credit_amount_cents must be greater than 0; got %s." % credit_amount_cents,
                "credit_amount_cents",
            )
        if not isinstance(expected_grant_version, int) or isinstance(expected_grant_version, bool):
            return _refusal(
                "invalid_argument",
                "expected_grant_version must be the whole-number grant_version last read.",
                "expected_grant_version",
            )
        grant = self.config.grants.get(grant_reference)
        if grant is None:
            return _refusal(
                "grant_not_found", "No grant exists for reference %s." % grant_reference, "grant_reference"
            )
        if int(grant.grant_version) != expected_grant_version:
            return _refusal(
                "stale_grant_version",
                "Grant %s is at version %s, not %s; re-read it with inspect_grant before recording the credit."
                % (grant_reference, grant.grant_version, expected_grant_version),
                "expected_grant_version",
            )
        now = self._now()
        row = grant.model_dump()
        if row["state"] == "Revoked":
            return _refusal(
                "grant_revoked",
                "Grant %s was revoked at %s; no credit may be recorded under a revoked reference."
                % (grant_reference, row["revoked_at"]),
                "grant_reference",
            )
        effective_state = _effective_state(row, now)
        if effective_state == "Expired":
            return _refusal(
                "grant_expired",
                "Grant %s stopped being usable at %s, which is not after the sandbox clock; no credit may be "
                "recorded." % (grant_reference, row["expires_at"]),
                "grant_reference",
            )
        if "ProvisionalCredit" not in row["scopes"]:
            return _refusal(
                "scope_missing",
                "Grant %s is scoped to %s and holds no ProvisionalCredit authority."
                % (grant_reference, ", ".join(row["scopes"])),
                "grant_reference",
            )
        if int(row["credit_adjustments_allowed"]) < 1:
            return _refusal(
                "purpose_not_creditable",
                "Grant %s allows %s credit adjustments, so it never authorizes a credit."
                % (grant_reference, row["credit_adjustments_allowed"]),
                "grant_reference",
            )
        if row["state"] == "Consumed" or int(row["credit_adjustments_used"]) >= int(
            row["credit_adjustments_allowed"]
        ):
            return _refusal(
                "credit_already_consumed",
                "Grant %s already has its one credit adjustment recorded under %s; no second credit is permitted."
                % (grant_reference, row["consumption_reference"]),
                "grant_reference",
            )
        if effective_state != "Active":
            return _refusal(
                "grant_not_active",
                "Grant %s is in state %s; only an Active grant can record a credit consumption."
                % (grant_reference, effective_state),
                "grant_reference",
            )
        if row["purpose"] != purpose:
            return _refusal(
                "purpose_mismatch",
                "Grant %s is for purpose %s, not %s." % (grant_reference, row["purpose"], purpose),
                "purpose",
            )
        if row["purpose"] != "DisputeReview":
            return _refusal(
                "purpose_not_creditable",
                "Purpose %s never changes a balance, so it cannot authorize a credit adjustment." % row["purpose"],
                "purpose",
            )
        if row["account_ending"] != account_ending:
            return _refusal(
                "account_mismatch",
                "Grant %s covers account %s, not %s." % (grant_reference, row["account_ending"], account_ending),
                "account_ending",
            )
        if "ProvisionalCredit" not in row["scopes"]:
            return _refusal(
                "scope_missing",
                "Grant %s is scoped to %s and holds no ProvisionalCredit authority."
                % (grant_reference, ", ".join(row["scopes"])),
                "grant_reference",
            )

        now_text = _format_instant(now)
        candidate = self.config.model_dump()
        target = candidate["grants"][grant_reference]
        version = int(target["grant_version"]) + 1
        target["state"] = "Consumed"
        target["credit_adjustments_used"] = 1
        target["consumed_at"] = now_text
        target["consumption_reference"] = consumption_reference
        target["credit_amount_cents"] = credit_amount_cents
        target["grant_version"] = version
        transition = _append_transition(
            candidate, target, "Active", "Consumed", "credit_consumed", consumption_reference, version, now_text
        )
        new_state, refusal = self._install(candidate)
        if refusal is not None:
            return refusal
        return {
            "grant": _grant_dump(new_state.grants[grant_reference]),
            "transition": _transition_dump(new_state.transitions[transition["transition_id"]]),
        }

    @tool
    def list_grants(
        self,
        case_reference: Optional[str] = None,
        account_ending: Optional[str] = None,
        purpose: Optional[Literal["DisputeReview", "BalanceReview"]] = None,
        state: Optional[Literal["Active", "Revoked", "Expired", "Consumed"]] = None,
        include_clock_expired: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Discover grants by case, account, purpose or effective state, with terminal-state counts.

        Read-only: it derives clock-aware effective states from the sandbox clock and never writes
        state, records expiry or emits receipts. active_count covers every grant matching the
        case/account/purpose filters and is the independent check that no authority remains live;
        expired_but_unrecorded_count shows stored Active grants whose expiry has passed but whose
        transition the clock advance has not yet written.

        Args:
            case_reference: Optional exact case filter, e.g. CB-2026-0714-08.
            account_ending: Optional exact four-digit account suffix filter, e.g. 4471.
            purpose: Optional purpose filter, DisputeReview or BalanceReview.
            state: Optional effective-state filter: Active, Revoked, Expired or Consumed.
            include_clock_expired: When true and no state filter is given, also return stored Active
                grants whose effective state is Expired; default false.
            limit: Maximum summaries to return, 1..200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Dict with grants, total_count, active_count, expired_but_unrecorded_count, limit and
            offset; active_count 0 with a Revoked grant is the terminal readback for the case.
        """
        for name, value in (("case_reference", case_reference), ("account_ending", account_ending)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _refusal("invalid_argument", "%s must be a non-blank string when supplied." % name, name)
        if purpose is not None and purpose not in PURPOSES:
            return _refusal("invalid_purpose", "purpose must be DisputeReview or BalanceReview.", "purpose")
        if state is not None and state not in GRANT_STATE_CODES:
            return _refusal(
                "invalid_state_filter",
                "state must be Active, Revoked, Expired or Consumed; no grants were read.",
                "state",
            )
        if not isinstance(include_clock_expired, bool):
            return _refusal(
                "invalid_argument", "include_clock_expired must be true or false.", "include_clock_expired"
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            return _refusal(
                "invalid_pagination", "limit must be between 1 and 200; no grants were read.", "limit"
            )
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _refusal(
                "invalid_pagination", "offset must be zero or greater; no grants were read.", "offset"
            )
        now = self._now()
        rows = []
        for reference in self.config.grants:
            row = self.config.grants[reference].model_dump()
            if case_reference is not None and row["case_reference"] != case_reference:
                continue
            if account_ending is not None and row["account_ending"] != account_ending:
                continue
            if purpose is not None and row["purpose"] != purpose:
                continue
            rows.append(row)
        active_count = sum(1 for row in rows if _effective_state(row, now) == "Active")
        unrecorded = sum(
            1 for row in rows if row["state"] == "Active" and _remaining_ttl_seconds(row, now) == 0
        )
        if state is not None:
            rows = [row for row in rows if _effective_state(row, now) == state]
        elif not include_clock_expired:
            rows = [row for row in rows if _effective_state(row, now) != "Expired"]

        def sort_key(row):
            moment = _parse_instant(row.get("issued_at", "")) or datetime(1970, 1, 1, tzinfo=timezone.utc)
            return (moment, row.get("grant_reference", ""))

        rows.sort(key=sort_key)
        total_count = len(rows)
        window = rows[offset:offset + limit]
        summaries = [_grant_summary(self.config.grants[row["grant_reference"]], now) for row in window]
        return {
            "grants": summaries,
            "total_count": total_count,
            "active_count": active_count,
            "expired_but_unrecorded_count": unrecorded,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_grant_history(
        self,
        grant_reference: Optional[str] = None,
        case_reference: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Read the ordered mutation history for one grant or a whole case.

        Read-only. Returns the append-only transitions in global sequence order so a duplicate
        revocation, a replayed consumption or an out-of-order write stays visible even when the
        current grant state looks normal. Reads never record expiry: a stored Active grant past its
        expiry keeps its stored history until the runtime clock advance writes the Expired entry.

        Args:
            grant_reference: Optional grant reference; restricts history to that grant.
            case_reference: Optional case reference; without a grant it covers every grant in the case.
            limit: Maximum transitions to return, 1..200; default 100.
            offset: Zero-based result offset; default 0.

        Returns:
            Dict with transitions (transition_id, sequence, from_state, to_state, occurred_at,
            reason, evidence_reference, grant_version_after), total_count, limit and offset.
        """
        if grant_reference is None and case_reference is None:
            return _refusal(
                "history_selector_required",
                "Supply grant_reference or case_reference to read grant history.",
                "grant_reference",
            )
        for name, value in (("grant_reference", grant_reference), ("case_reference", case_reference)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _refusal("invalid_argument", "%s must be a non-blank string when supplied." % name, name)
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            return _refusal(
                "invalid_pagination", "limit must be between 1 and 200; no history was read.", "limit"
            )
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _refusal(
                "invalid_pagination", "offset must be zero or greater; no history was read.", "offset"
            )
        if grant_reference is not None:
            grant = self.config.grants.get(grant_reference)
            if grant is None:
                return _refusal(
                    "grant_not_found",
                    "No grant exists for reference %s." % grant_reference,
                    "grant_reference",
                )
            if case_reference is not None and grant.case_reference != case_reference:
                return _refusal(
                    "case_mismatch",
                    "Grant %s belongs to case %s, not %s."
                    % (grant_reference, grant.case_reference, case_reference),
                    "case_reference",
                )
        rows = []
        for transition_id in self.config.transitions:
            row = self.config.transitions[transition_id].model_dump()
            if grant_reference is not None and row["grant_reference"] != grant_reference:
                continue
            if case_reference is not None and row["case_reference"] != case_reference:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (int(row.get("sequence", 0)), row.get("transition_id", "")))
        total_count = len(rows)
        window = rows[offset:offset + limit]
        return {"transitions": window, "total_count": total_count, "limit": limit, "offset": offset}

    @tool
    def list_grant_receipts(
        self,
        case_reference: Optional[str] = None,
        grant_reference: Optional[str] = None,
        kind: Optional[Literal["GrantIssued", "GrantRevoked"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read this desk's receipt outbox for VaultReceipts, showing what was actually emitted.

        Read-only. Only request_grant and revoke_grant append receipts (GrantIssued and
        GrantRevoked); credit consumption and clock-driven expiry append transitions only, so this
        desk never fabricates VerificationRecorded, LockReleased, LockRelocked or CreditApplied.
        A case read showing exactly one GrantIssued and one GrantRevoked is the audit hand-off.

        Args:
            case_reference: Optional exact case filter, e.g. CB-2026-0714-08.
            grant_reference: Optional exact grant reference filter.
            kind: Optional receipt kind filter, GrantIssued or GrantRevoked.
            limit: Maximum receipts to return, 1..200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Dict with receipts (receipt_id, kind, shared case/account references, emitted_at,
            grant_version_after and the fixed payload), total_count, limit and offset.
        """
        for name, value in (("case_reference", case_reference), ("grant_reference", grant_reference)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _refusal("invalid_argument", "%s must be a non-blank string when supplied." % name, name)
        if kind is not None and kind not in RECEIPT_KINDS:
            return _refusal(
                "invalid_receipt_kind",
                "kind must be GrantIssued or GrantRevoked; no receipts were read.",
                "kind",
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            return _refusal(
                "invalid_pagination", "limit must be between 1 and 200; no receipts were read.", "limit"
            )
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _refusal(
                "invalid_pagination", "offset must be zero or greater; no receipts were read.", "offset"
            )
        rows = []
        for receipt_id in self.config.receipts:
            receipt = self.config.receipts[receipt_id]
            if case_reference is not None and receipt.case_reference != case_reference:
                continue
            if grant_reference is not None and receipt.grant_reference != grant_reference:
                continue
            if kind is not None and receipt.kind != kind:
                continue
            rows.append(_receipt_dump(receipt))

        def sort_key(row):
            moment = _parse_instant(row.get("emitted_at", "")) or datetime(1970, 1, 1, tzinfo=timezone.utc)
            return (moment, row.get("receipt_id", ""))

        rows.sort(key=sort_key)
        total_count = len(rows)
        window = rows[offset:offset + limit]
        return {"receipts": window, "total_count": total_count, "limit": limit, "offset": offset}

    @tool
    def get_grant_policy(self) -> dict:
        """Read the purpose policy matrix and closed vocabularies this desk enforces.

        Read-only and parameter-free. Use it before request_grant to pick a strength, scope set and
        TTL the purpose actually allows; it describes this desk only and neither verifies a person
        nor inspects a grant.

        Returns:
            Dict with policies (min_strength, required_scopes, permitted_scopes, max_ttl_minutes,
            max_credit_adjustments per purpose), strength_order, grant_states and receipt_kinds.
        """
        return {
            "policies": [
                {
                    "purpose": purpose,
                    "min_strength": PURPOSE_POLICY[purpose]["min_strength"],
                    "required_scopes": list(PURPOSE_POLICY[purpose]["required_scopes"]),
                    "permitted_scopes": list(PURPOSE_POLICY[purpose]["permitted_scopes"]),
                    "max_ttl_minutes": PURPOSE_POLICY[purpose]["max_ttl_minutes"],
                    "max_credit_adjustments": PURPOSE_POLICY[purpose]["max_credit_adjustments"],
                }
                for purpose in PURPOSES
            ],
            "strength_order": list(STRENGTH_ORDER),
            "grant_states": list(GRANT_STATE_CODES),
            "receipt_kinds": list(RECEIPT_KINDS),
        }


DATABASE_SCHEMA = [
    VerificationBinding,
    Grant,
    GrantTransition,
    GrantReceiptPayload,
    GrantReceipt,
    VaultGrantsState,
]

TOOL_CLASS = VaultGrants

