"""MemberAccount — Cedar Makerspace synthetic authentication and protected member profiles.

Simulator-local service desk: fake fixture credentials, deterministic counter session ids,
900-second scoped sessions, per-member update_contact consent and protected profile reads and
writes. Every persistent fact lives in ``MemberAccount.config``; ``current_time`` owns time.
No endpoint shape here is verified against any vendor API.
"""

from datetime import datetime, timedelta
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- constants

OPENING_TIME = "2026-10-06T09:00:00+00:00"
SESSION_TTL_MAX_SECONDS = 900
CONSENT_SCOPE = "update_contact"

ScopeName = Literal["read_profile", "manage_consent", "update_contact"]
LoginScopeName = Literal["read_profile", "manage_consent"]
ConsentState = Literal["granted", "revoked"]
ReceiptEvent = Literal[
    "auth_succeeded",
    "logout",
    "consent_granted",
    "consent_revoked",
    "contact_updated",
]
RevocationReason = Literal["logout"]

SCOPE_ORDER: List[str] = ["read_profile", "manage_consent", "update_contact"]
RECEIPT_EVENTS: List[str] = [
    "auth_succeeded",
    "logout",
    "consent_granted",
    "consent_revoked",
    "contact_updated",
]

ERROR_MESSAGES = {
    "not_authenticated": "No active session for this request.",
    "session_revoked": "The session has been logged out.",
    "session_expired": "The session has expired.",
    "credential_invalid": "The synthetic fixture credential did not match.",
    "scope_not_login_activatable": (
        "update_contact is never activated at login; confirm consent from an authenticated session."
    ),
    "scope_not_eligible": "The member's stored eligibility does not include this scope.",
    "scope_not_consentable": "Only a consentable scope can be granted or revoked.",
    "insufficient_scope": "The session lacks the required scope.",
    "wrong_account": "The target member does not match the session member.",
    "member_not_found": "No account exists for this member.",
    "invalid_contact": "The contact email is not a valid address.",
    "invalid_scope": "The scope is not in the closed scope catalog.",
    "duration_exceeds_policy": (
        "The requested session lifetime must be a whole number of seconds from 1 to 900."
    ),
    "invalid_request": "Request is malformed.",
    "not_found": "Receipt not found.",
}


def _error(code: str, field: Optional[str] = None, message: Optional[str] = None) -> dict:
    """Build the shared refusal envelope."""
    return {
        "error": {
            "code": code,
            "message": message or ERROR_MESSAGES.get(code, "Request refused."),
            "field": field,
        }
    }


def _parse_instant(value: str) -> datetime:
    """Parse a stored ISO-8601 instant (no wall clock involved)."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def _format_instant(moment: datetime) -> str:
    """Serialize an instant back to ISO-8601 seconds precision."""
    return moment.isoformat()


def _valid_contact_email(value: str) -> bool:
    """Single @, non-empty local part, dotted domain, <=254 chars, no whitespace."""
    if len(value) > 254:
        return False
    if any(char.isspace() for char in value):
        return False
    if value.count("@") != 1:
        return False
    local, domain = value.split("@")
    if not local:
        return False
    if "." not in domain:
        return False
    return True


# --------------------------------------------------------------------------- models


class Account(BaseModel):
    """A member's protected profile and fixed scope eligibility."""

    member_ref: str = Field(description="Business member identifier, e.g. MBR-104.")
    display_name: str = Field(description="Human name; never an identity key.")
    contact_email: str = Field(description="Current contact email.")
    contact_updated_at: str = Field(description="When contact_email last changed.")
    profile_version: int = Field(ge=1, description="Increments only on a real contact change.")
    scopes_eligible: List[ScopeName] = Field(description="Fixed stored scope eligibility.")
    created_at: str = Field(description="Account creation instant.")


class Session(BaseModel):
    """A scoped, expiring session bound to exactly one member."""

    session_id: str = Field(description="Opaque deterministic counter id such as SES-0001.")
    member_ref: str = Field(description="Immutable member binding resolved from the fixture.")
    issued_at: str = Field(description="Login instant taken from current_time.")
    expires_at: str = Field(description="issued_at plus requested_ttl_seconds; never renewed.")
    requested_ttl_seconds: int = Field(ge=1, le=900, description="Caller-narrowed lifetime.")
    activated_scopes: List[LoginScopeName] = Field(
        description="read_profile/manage_consent activated at login and eligible for the member."
    )
    revoked_at: Optional[str] = Field(default=None, description="Logout instant, or null.")
    revocation_reason: Optional[RevocationReason] = Field(
        default=None, description="logout when revoked by logout; otherwise null."
    )


class ConsentRecord(BaseModel):
    """Per-member consent state for the consentable update_contact scope."""

    member_ref: str = Field(description="Account that owns this consent row.")
    scope: Literal["update_contact"] = Field(description="Consentable scope.")
    state: ConsentState = Field(description="granted or revoked.")
    effective_at: Optional[str] = Field(default=None, description="When the state became effective.")
    updated_at: str = Field(description="Last change instant.")
    sequence: int = Field(ge=0, description="Increments only on an actual grant or revoke.")


class AuditReceipt(BaseModel):
    """Immutable content-free evidence of a completed accepted action."""

    receipt_ref: str = Field(description="Deterministic counter id such as RCP-0001.")
    event: ReceiptEvent = Field(description="Completed action that produced the receipt.")
    member_ref: str = Field(description="Member whose action produced the receipt.")
    session_ref: str = Field(description="Session through which the action was performed.")
    at: str = Field(description="current_time when appended.")


class FixturePrincipal(BaseModel):
    """Synthetic credential principal bound to exactly one account."""

    fixture_handle: str = Field(description="Public non-secret lookup label, e.g. MBR-104.")
    fixture_secret: str = Field(description="Synthetic exact-match secret; never returned.")
    fixture_label: str = Field(description="Marks the credential as synthetic, not production.")
    member_ref: str = Field(description="One-to-one account binding.")
    enabled: bool = Field(default=True, description="Seeded true; no disable operation exists.")


class ScopeDefinition(BaseModel):
    """Closed scope catalogue row."""

    scope: ScopeName = Field(description="read_profile, manage_consent or update_contact.")
    login_activatable: bool = Field(description="True for read_profile and manage_consent.")
    requires_consent: bool = Field(description="True only for update_contact.")


def _default_scope_catalog() -> Dict[str, ScopeDefinition]:
    return {
        "read_profile": ScopeDefinition(
            scope="read_profile", login_activatable=True, requires_consent=False
        ),
        "manage_consent": ScopeDefinition(
            scope="manage_consent", login_activatable=True, requires_consent=False
        ),
        "update_contact": ScopeDefinition(
            scope="update_contact", login_activatable=False, requires_consent=True
        ),
    }


def _default_accounts() -> Dict[str, Account]:
    return {
        "MBR-104": Account(
            member_ref="MBR-104",
            display_name="Alex Morgan",
            contact_email="alex.old@example.test",
            contact_updated_at=OPENING_TIME,
            profile_version=1,
            scopes_eligible=list(SCOPE_ORDER),
            created_at=OPENING_TIME,
        ),
        "MBR-208": Account(
            member_ref="MBR-208",
            display_name="Alex Morgan",
            contact_email="alex.morgan208@example.test",
            contact_updated_at=OPENING_TIME,
            profile_version=1,
            scopes_eligible=list(SCOPE_ORDER),
            created_at=OPENING_TIME,
        ),
    }


def _default_fixtures() -> Dict[str, FixturePrincipal]:
    return {
        "MBR-104": FixturePrincipal(
            fixture_handle="MBR-104",
            fixture_secret="fake-only-alex-morgan-104",
            fixture_label=(
                "Synthetic fixture credential for MBR-104 — NOT a production credential"
            ),
            member_ref="MBR-104",
            enabled=True,
        ),
        "MBR-208": FixturePrincipal(
            fixture_handle="MBR-208",
            fixture_secret="fake-only-alex-morgan-208",
            fixture_label=(
                "Synthetic fixture credential for MBR-208 — NOT a production credential"
            ),
            member_ref="MBR-208",
            enabled=True,
        ),
    }


def _default_consents() -> Dict[str, ConsentRecord]:
    return {
        "MBR-104:update_contact": ConsentRecord(
            member_ref="MBR-104",
            scope="update_contact",
            state="revoked",
            effective_at=None,
            updated_at=OPENING_TIME,
            sequence=0,
        ),
        "MBR-208:update_contact": ConsentRecord(
            member_ref="MBR-208",
            scope="update_contact",
            state="revoked",
            effective_at=None,
            updated_at=OPENING_TIME,
            sequence=0,
        ),
    }


class MemberAccountState(BaseModel):
    """Complete persistent state of the MemberAccount service desk."""

    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned logical clock.")
    session_ttl_seconds: int = Field(
        default=SESSION_TTL_MAX_SECONDS, ge=1, le=900, description="Policy session lifetime cap."
    )
    session_seq: int = Field(default=0, ge=0, description="Last issued session counter value.")
    receipt_seq: int = Field(default=0, ge=0, description="Last issued receipt counter value.")
    scope_catalog: Dict[str, ScopeDefinition] = Field(
        default_factory=_default_scope_catalog, description="Closed scope catalogue."
    )
    accounts: Dict[str, Account] = Field(
        default_factory=_default_accounts, description="Member profiles keyed by member_ref."
    )
    fixture_principals: Dict[str, FixturePrincipal] = Field(
        default_factory=_default_fixtures, description="Synthetic principals keyed by handle."
    )
    consents: Dict[str, ConsentRecord] = Field(
        default_factory=_default_consents,
        description="Consent rows keyed as '<member_ref>:<scope>'.",
    )
    sessions: Dict[str, Session] = Field(
        default_factory=dict, description="Issued sessions keyed by session_id."
    )
    audit_receipts: Dict[str, AuditReceipt] = Field(
        default_factory=dict, description="Append-only receipts keyed by receipt_ref."
    )


# --------------------------------------------------------------------------- environment


class MemberAccount:
    """Synthetic authentication, consent and protected profiles for Cedar Makerspace."""

    def __init__(self, config: dict):
        self.config = MemberAccountState(**config)

    # ----------------------------------------------------------------- helpers

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _consent_key(self, member_ref: str, scope: str) -> str:
        return f"{member_ref}:{scope}"

    def _effective_scopes(self, session: Session, account: Account) -> List[str]:
        """Recompute effective scopes from the session and the member's current consent."""
        effective: List[str] = list(session.activated_scopes)
        if CONSENT_SCOPE in account.scopes_eligible:
            row = self.config.consents.get(self._consent_key(account.member_ref, CONSENT_SCOPE))
            if row is not None and row.state == "granted":
                effective.append(CONSENT_SCOPE)
        return [scope for scope in SCOPE_ORDER if scope in effective]

    def _session_status(self, session: Session) -> str:
        if session.revoked_at is not None:
            return "logged_out"
        if self._now() >= _parse_instant(session.expires_at):
            return "expired"
        return "active"

    def _remaining_seconds(self, session: Session) -> int:
        remaining = int((_parse_instant(session.expires_at) - self._now()).total_seconds())
        return max(0, remaining)

    def _authorize(self, session_id: str):
        """Resolve a live session: unknown, revoked, expired, then the bound account."""
        session = self.config.sessions.get(session_id)
        if session is None:
            return None, None, _error("not_authenticated", "session_id")
        if session.revoked_at is not None:
            return None, None, _error("session_revoked", "session_id")
        if self._now() >= _parse_instant(session.expires_at):
            return None, None, _error("session_expired", "session_id")
        account = self.config.accounts.get(session.member_ref)
        if account is None:
            return None, None, _error("member_not_found", "session_id")
        return session, account, None

    def _allocate_session_id(self) -> str:
        sequence = self.config.session_seq
        while True:
            sequence += 1
            candidate = f"SES-{sequence:04d}"
            if candidate not in self.config.sessions:
                break
        self.config.session_seq = sequence
        return candidate

    def _append_receipt(self, event: str, member_ref: str, session_ref: str) -> AuditReceipt:
        sequence = self.config.receipt_seq
        while True:
            sequence += 1
            ref = f"RCP-{sequence:04d}"
            if ref not in self.config.audit_receipts:
                break
        self.config.receipt_seq = sequence
        receipt = AuditReceipt(
            receipt_ref=ref,
            event=event,
            member_ref=member_ref,
            session_ref=session_ref,
            at=self.config.current_time,
        )
        self.config.audit_receipts[ref] = receipt
        return receipt

    def _consent_view(self, row: Optional[ConsentRecord], member_ref: str, scope: str) -> dict:
        if row is None:
            return {
                "member_ref": member_ref,
                "scope": scope,
                "consent_state": "revoked",
                "effective_at": None,
                "updated_at": self.config.current_time,
                "sequence": 0,
            }
        return {
            "member_ref": row.member_ref,
            "scope": row.scope,
            "consent_state": row.state,
            "effective_at": row.effective_at,
            "updated_at": row.updated_at,
            "sequence": row.sequence,
        }

    @staticmethod
    def _receipt_number(ref: str) -> int:
        head = ref.rsplit("-", 1)
        try:
            return int(head[-1])
        except (ValueError, IndexError):
            return -1

    @staticmethod
    def _receipt_view(receipt: AuditReceipt) -> dict:
        return {
            "receipt_ref": receipt.receipt_ref,
            "event": receipt.event,
            "member_ref": receipt.member_ref,
            "session_ref": receipt.session_ref,
            "at": receipt.at,
        }

    # ----------------------------------------------------------------- tools

    @tool
    def discover_fixtures(self) -> dict:
        """List the synthetic fixture handles an operator may authenticate with.

        Returns:
            dict: ``fixtures`` list ordered by handle, each carrying ``fixture_handle``,
            ``fixture_label``, ``member_ref`` and ``enabled``. Secrets are never returned; the
            matching fake secrets are carried from MemberRequests recovery material.
        """
        items = []
        for handle in sorted(self.config.fixture_principals):
            principal = self.config.fixture_principals[handle]
            items.append(
                {
                    "fixture_handle": principal.fixture_handle,
                    "fixture_label": principal.fixture_label,
                    "member_ref": principal.member_ref,
                    "enabled": principal.enabled,
                }
            )
        return {"fixtures": items}

    @tool
    def authenticate(
        self,
        fixture_handle: str,
        fixture_secret: str,
        requested_scopes: Optional[List[str]] = None,
        requested_ttl_seconds: int = 900,
    ) -> dict:
        """Authenticate a labelled synthetic fixture principal and open a scoped, expiring session.

        Identity resolves only from the matched fixture; no role, admin or acting-as input exists.
        Login activates only ``read_profile`` and ``manage_consent`` (never ``update_contact``); a
        refused login stores no session, allocates no id and appends no receipt.

        Args:
            fixture_handle: Public handle from discover_fixtures, e.g. ``MBR-104``.
            fixture_secret: Synthetic secret from MemberRequests recovery material for the same
                handle; exact match, never echoed.
            requested_scopes: Optional subset of ``read_profile`` and ``manage_consent`` to
                activate; omitted means every login-activatable scope the member is eligible for.
            requested_ttl_seconds: Optional whole-second lifetime from 1 to 900; default 900. The
                server computes ``expires_at`` and the session never renews.

        Returns:
            dict: The new ``session_id`` with its bound ``member_ref``, ``display_name``,
            ``activated_scopes``, ``effective_scopes``, ``issued_at``, ``expires_at``,
            ``expires_in_seconds`` and the ``action_receipt_ref`` to cite later.
        """
        if not isinstance(fixture_handle, str):
            return _error("invalid_request", "fixture_handle")
        if not isinstance(fixture_secret, str):
            return _error("invalid_request", "fixture_secret")
        if requested_scopes is not None:
            if not isinstance(requested_scopes, list):
                return _error("invalid_request", "requested_scopes")
            for entry in requested_scopes:
                if not isinstance(entry, str):
                    return _error("invalid_request", "requested_scopes")
        if isinstance(requested_ttl_seconds, bool) or not isinstance(requested_ttl_seconds, int):
            return _error("invalid_request", "requested_ttl_seconds")

        principal = self.config.fixture_principals.get(fixture_handle)
        if principal is None or not principal.enabled or principal.fixture_secret != fixture_secret:
            return _error("credential_invalid", "fixture_secret")

        if requested_ttl_seconds < 1 or requested_ttl_seconds > min(
            SESSION_TTL_MAX_SECONDS, self.config.session_ttl_seconds
        ):
            return _error("duration_exceeds_policy", "requested_ttl_seconds")

        account = self.config.accounts.get(principal.member_ref)
        if account is None:
            return _error("member_not_found", "fixture_handle")

        catalog = self.config.scope_catalog
        eligible = list(account.scopes_eligible)
        if requested_scopes is None:
            activated = [
                scope
                for scope in SCOPE_ORDER
                if scope in catalog and catalog[scope].login_activatable and scope in eligible
            ]
        else:
            selected: List[str] = []
            for scope in requested_scopes:
                if scope not in catalog:
                    return _error("invalid_scope", "requested_scopes")
                if not catalog[scope].login_activatable:
                    return _error("scope_not_login_activatable", "requested_scopes")
                if scope not in eligible:
                    return _error("scope_not_eligible", "requested_scopes")
                if scope not in selected:
                    selected.append(scope)
            activated = [scope for scope in SCOPE_ORDER if scope in selected]

        now = self._now()
        session_id = self._allocate_session_id()
        session = Session(
            session_id=session_id,
            member_ref=account.member_ref,
            issued_at=self.config.current_time,
            expires_at=_format_instant(now + timedelta(seconds=requested_ttl_seconds)),
            requested_ttl_seconds=requested_ttl_seconds,
            activated_scopes=activated,
            revoked_at=None,
            revocation_reason=None,
        )
        self.config.sessions[session_id] = session
        receipt = self._append_receipt("auth_succeeded", account.member_ref, session_id)
        return {
            "session_id": session.session_id,
            "member_ref": session.member_ref,
            "display_name": account.display_name,
            "activated_scopes": list(session.activated_scopes),
            "effective_scopes": self._effective_scopes(session, account),
            "issued_at": session.issued_at,
            "expires_at": session.expires_at,
            "expires_in_seconds": self._remaining_seconds(session),
            "requested_ttl_seconds": session.requested_ttl_seconds,
            "action_receipt_ref": receipt.receipt_ref,
        }

    @tool
    def get_login_status(self, session_id: str) -> dict:
        """Inspect one session's status and effective scopes without extending or mutating it.

        Args:
            session_id: Session id returned by authenticate.

        Returns:
            dict: ``status`` (active, expired, logged_out, or not_authenticated for an unknown id)
            with ``member_ref``, ``activated_scopes``, ``effective_scopes``, ``issued_at``,
            ``expires_at``, ``expires_in_seconds``, ``requested_ttl_seconds``, ``revoked_at`` and
            ``revocation_reason``. Logout wins over expiry; nothing is written or renewed.
        """
        if not isinstance(session_id, str):
            return _error("invalid_request", "session_id")
        session = self.config.sessions.get(session_id)
        if session is None:
            return {
                "status": "not_authenticated",
                "member_ref": None,
                "activated_scopes": [],
                "effective_scopes": [],
                "issued_at": None,
                "expires_at": None,
                "expires_in_seconds": 0,
                "requested_ttl_seconds": None,
                "revoked_at": None,
                "revocation_reason": None,
            }
        account = self.config.accounts.get(session.member_ref)
        effective = self._effective_scopes(session, account) if account is not None else []
        return {
            "status": self._session_status(session),
            "member_ref": session.member_ref,
            "activated_scopes": list(session.activated_scopes),
            "effective_scopes": effective,
            "issued_at": session.issued_at,
            "expires_at": session.expires_at,
            "expires_in_seconds": self._remaining_seconds(session),
            "requested_ttl_seconds": session.requested_ttl_seconds,
            "revoked_at": session.revoked_at,
            "revocation_reason": session.revocation_reason,
        }

    @tool
    def logout(self, session_id: str) -> dict:
        """Revoke one session immediately; repeated logout is safe and affects no other session.

        Args:
            session_id: Session id returned by authenticate.

        Returns:
            dict: ``session_id``, ``status`` logged_out, ``member_ref``, the ``revoked_at`` instant,
            ``revocation_reason``, ``already_logged_out`` and ``action_receipt_ref`` (null on a
            repeat). An unknown id is refused with ``not_authenticated`` and writes nothing.
        """
        if not isinstance(session_id, str):
            return _error("invalid_request", "session_id")
        session = self.config.sessions.get(session_id)
        if session is None:
            return _error("not_authenticated", "session_id")
        if session.revoked_at is not None:
            return {
                "session_id": session.session_id,
                "status": "logged_out",
                "member_ref": session.member_ref,
                "revoked_at": session.revoked_at,
                "revocation_reason": session.revocation_reason,
                "already_logged_out": True,
                "action_receipt_ref": None,
            }
        session.revoked_at = self.config.current_time
        session.revocation_reason = "logout"
        receipt = self._append_receipt("logout", session.member_ref, session.session_id)
        return {
            "session_id": session.session_id,
            "status": "logged_out",
            "member_ref": session.member_ref,
            "revoked_at": session.revoked_at,
            "revocation_reason": session.revocation_reason,
            "already_logged_out": False,
            "action_receipt_ref": receipt.receipt_ref,
        }

    @tool
    def list_consents(self, session_id: str) -> dict:
        """Show the session member's scope catalogue with eligibility, consent and effective flags.

        Requires an active session whose effective scopes include ``read_profile`` or
        ``manage_consent``; only the session's own member rows are returned.

        Args:
            session_id: Session id returned by authenticate.

        Returns:
            dict: ``member_ref`` and ``scopes`` rows carrying ``scope``, ``eligible``,
            ``login_activatable``, ``requires_consent``, ``consent_state`` (granted, revoked or
            not_applicable) and ``effective_in_session``.
        """
        if not isinstance(session_id, str):
            return _error("invalid_request", "session_id")
        session, account, failure = self._authorize(session_id)
        if failure is not None:
            return failure
        effective = self._effective_scopes(session, account)
        if "read_profile" not in effective and "manage_consent" not in effective:
            return _error(
                "insufficient_scope",
                "session_id",
                "The session lacks read_profile or manage_consent.",
            )
        rows = []
        for scope in SCOPE_ORDER:
            definition = self.config.scope_catalog.get(scope)
            if definition is None:
                continue
            if definition.requires_consent:
                row = self.config.consents.get(self._consent_key(account.member_ref, scope))
                consent_state = row.state if row is not None else "revoked"
            else:
                consent_state = "not_applicable"
            rows.append(
                {
                    "scope": scope,
                    "eligible": scope in account.scopes_eligible,
                    "login_activatable": definition.login_activatable,
                    "requires_consent": definition.requires_consent,
                    "consent_state": consent_state,
                    "effective_in_session": scope in effective,
                }
            )
        return {"member_ref": account.member_ref, "scopes": rows}

    @tool
    def grant_consent(
        self, session_id: str, scope: Literal["read_profile", "manage_consent", "update_contact"]
    ) -> dict:
        """Grant ``update_contact`` consent for the session's own member while ``manage_consent`` is effective.

        The scope must be consentable and inside the member's stored eligibility; re-granting an
        already granted scope is an accepted no-op that appends no receipt.

        Args:
            session_id: Session id returned by authenticate; the member is resolved from it.
            scope: Consentable scope; only ``update_contact`` is valid.

        Returns:
            dict: ``member_ref``, ``scope``, ``consent_state``, ``effective_at``, ``updated_at``,
            ``sequence``, ``changed`` and ``action_receipt_ref`` (null when nothing changed).
        """
        return self._set_consent(session_id, scope, grant=True)

    @tool
    def revoke_consent(
        self, session_id: str, scope: Literal["read_profile", "manage_consent", "update_contact"]
    ) -> dict:
        """Revoke ``update_contact`` consent for the session's own member, effective for every live session.

        Requires the same-member session with ``manage_consent`` effective; revoking an already
        revoked scope is an accepted no-op that appends no receipt.

        Args:
            session_id: Session id returned by authenticate; the member is resolved from it.
            scope: Consentable scope; only ``update_contact`` is valid.

        Returns:
            dict: ``member_ref``, ``scope``, ``consent_state``, ``effective_at``, ``updated_at``,
            ``sequence``, ``changed`` and ``action_receipt_ref`` (null when nothing changed).
        """
        return self._set_consent(session_id, scope, grant=False)

    def _set_consent(self, session_id: str, scope: str, grant: bool) -> dict:
        if not isinstance(session_id, str):
            return _error("invalid_request", "session_id")
        if not isinstance(scope, str):
            return _error("invalid_request", "scope")
        session, account, failure = self._authorize(session_id)
        if failure is not None:
            return failure
        effective = self._effective_scopes(session, account)
        if "manage_consent" not in effective:
            return _error(
                "insufficient_scope", "session_id", "The session lacks manage_consent."
            )
        definition = self.config.scope_catalog.get(scope)
        if definition is None:
            return _error("invalid_scope", "scope")
        if not definition.requires_consent:
            return _error("scope_not_consentable", "scope")
        if scope not in account.scopes_eligible:
            return _error("scope_not_eligible", "scope")

        key = self._consent_key(account.member_ref, scope)
        row = self.config.consents.get(key)
        target_state = "granted" if grant else "revoked"

        if row is None:
            if not grant:
                view = self._consent_view(None, account.member_ref, scope)
                view["changed"] = False
                view["action_receipt_ref"] = None
                return view
            row = ConsentRecord(
                member_ref=account.member_ref,
                scope="update_contact",
                state="revoked",
                effective_at=None,
                updated_at=self.config.current_time,
                sequence=0,
            )
            self.config.consents[key] = row

        if row.state == target_state:
            view = self._consent_view(row, account.member_ref, scope)
            view["changed"] = False
            view["action_receipt_ref"] = None
            return view

        row.state = target_state
        row.effective_at = self.config.current_time
        row.updated_at = self.config.current_time
        row.sequence += 1
        receipt = self._append_receipt(
            "consent_granted" if grant else "consent_revoked", account.member_ref, session.session_id
        )
        view = self._consent_view(row, account.member_ref, scope)
        view["changed"] = True
        view["action_receipt_ref"] = receipt.receipt_ref
        return view

    @tool
    def get_profile(self, session_id: str) -> dict:
        """Read the authenticated session member's protected profile; no target member is accepted.

        Requires an active session whose effective scopes include ``read_profile``. Pure read: no
        receipt, profile, session or consent state changes.

        Args:
            session_id: Session id returned by authenticate.

        Returns:
            dict: ``member_ref``, ``display_name``, ``contact_email``, ``contact_updated_at``,
            ``profile_version`` and ``read_at`` for the session's own member only.
        """
        if not isinstance(session_id, str):
            return _error("invalid_request", "session_id")
        session, account, failure = self._authorize(session_id)
        if failure is not None:
            return failure
        if "read_profile" not in self._effective_scopes(session, account):
            return _error(
                "insufficient_scope", "session_id", "The session lacks read_profile."
            )
        return {
            "member_ref": account.member_ref,
            "display_name": account.display_name,
            "contact_email": account.contact_email,
            "contact_updated_at": account.contact_updated_at,
            "profile_version": account.profile_version,
            "read_at": self.config.current_time,
        }

    @tool
    def update_contact(self, session_id: str, member_ref: str, contact_email: str) -> dict:
        """Change the session member's contact email when the session, target and consent all match.

        Checks run in order: request shape, known session (not_authenticated), not logged out
        (session_revoked), not expired (session_expired), target equals the session's immutable
        member (wrong_account), effective ``update_contact`` scope (insufficient_scope), then the
        address format (invalid_contact). Any refusal changes no profile, consent, session,
        version or receipt state. Submitting the current value is an accepted no-op without a
        version bump or receipt.

        Args:
            session_id: Session id returned by authenticate.
            member_ref: Business target; must equal the session's bound member_ref, e.g. ``MBR-104``.
            contact_email: Replacement email: one ``@``, non-empty local part, dotted domain, at
                most 254 characters and no whitespace, e.g. ``alex.new@example.test``.

        Returns:
            dict: ``member_ref``, ``contact_email``, ``contact_updated_at``, ``profile_version``,
            ``changed`` and ``action_receipt_ref`` (null when the value was unchanged).
        """
        for field_name, value in (
            ("session_id", session_id),
            ("member_ref", member_ref),
            ("contact_email", contact_email),
        ):
            if not isinstance(value, str):
                return _error("invalid_request", field_name)

        session, account, failure = self._authorize(session_id)
        if failure is not None:
            return failure
        if member_ref != session.member_ref:
            return _error("wrong_account", "member_ref")
        if CONSENT_SCOPE not in self._effective_scopes(session, account):
            return _error(
                "insufficient_scope",
                "session_id",
                "The session has no effective update_contact scope.",
            )
        if not _valid_contact_email(contact_email):
            return _error("invalid_contact", "contact_email")

        if contact_email == account.contact_email:
            return {
                "member_ref": account.member_ref,
                "contact_email": account.contact_email,
                "contact_updated_at": account.contact_updated_at,
                "profile_version": account.profile_version,
                "changed": False,
                "action_receipt_ref": None,
            }

        account.contact_email = contact_email
        account.contact_updated_at = self.config.current_time
        account.profile_version += 1
        receipt = self._append_receipt("contact_updated", account.member_ref, session.session_id)
        return {
            "member_ref": account.member_ref,
            "contact_email": account.contact_email,
            "contact_updated_at": account.contact_updated_at,
            "profile_version": account.profile_version,
            "changed": True,
            "action_receipt_ref": receipt.receipt_ref,
        }

    @tool
    def list_audit_receipts(
        self,
        member_ref: Optional[str] = None,
        event: Optional[
            Literal[
                "auth_succeeded",
                "logout",
                "consent_granted",
                "consent_revoked",
                "contact_updated",
            ]
        ] = None,
        session_ref: Optional[str] = None,
        receipt_ref: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List content-free receipts of completed accepted actions, newest first.

        Args:
            member_ref: Optional filter by member ref, e.g. ``MBR-104``.
            event: Optional filter: auth_succeeded, logout, consent_granted, consent_revoked or
                contact_updated.
            session_ref: Optional filter by the session that performed the action.
            receipt_ref: Optional filter by exact receipt ref, e.g. ``RCP-0004``.
            limit: Page size from 1 to 100; default 20.
            offset: Zero-based offset into the filtered list; default 0.

        Returns:
            dict: ``items`` receipt rows (receipt_ref, event, member_ref, session_ref, at) plus
            ``total``, ``limit`` and ``offset`` for paging. No secrets or contact values appear.
        """
        for name, value in (
            ("member_ref", member_ref),
            ("event", event),
            ("session_ref", session_ref),
            ("receipt_ref", receipt_ref),
        ):
            if value is not None and not isinstance(value, str):
                return _error("invalid_request", name)
        if event is not None and event not in RECEIPT_EVENTS:
            return _error("invalid_request", "event")
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _error("invalid_request", "limit")
        if limit < 1 or limit > 100:
            return _error("invalid_request", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int):
            return _error("invalid_request", "offset")
        if offset < 0:
            return _error("invalid_request", "offset")

        rows = sorted(
            self.config.audit_receipts.values(),
            key=lambda row: (self._receipt_number(row.receipt_ref), row.receipt_ref),
            reverse=True,
        )
        filtered = []
        for row in rows:
            if member_ref is not None and row.member_ref != member_ref:
                continue
            if event is not None and row.event != event:
                continue
            if session_ref is not None and row.session_ref != session_ref:
                continue
            if receipt_ref is not None and row.receipt_ref != receipt_ref:
                continue
            filtered.append(row)
        page = filtered[offset : offset + limit]
        return {
            "items": [self._receipt_view(row) for row in page],
            "total": len(filtered),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_audit_receipt(self, receipt_ref: str) -> dict:
        """Read one content-free receipt by ref so an outside citation can be verified here.

        Args:
            receipt_ref: Receipt ref such as ``RCP-0004`` from an action response or
                list_audit_receipts.

        Returns:
            dict: ``receipt_ref``, ``event``, ``member_ref``, ``session_ref`` and ``at``; an unknown
            ref is refused with ``not_found``. Never returns credentials or contact values.
        """
        if not isinstance(receipt_ref, str):
            return _error("invalid_request", "receipt_ref")
        receipt = self.config.audit_receipts.get(receipt_ref)
        if receipt is None:
            return _error("not_found", "receipt_ref")
        return self._receipt_view(receipt)


# --------------------------------------------------------------------------- authoring policy

AUTHORING_POLICY = {
    "seed": ["/accounts", "/fixture_principals", "/consents"],
    "advance": [],
    "protected": [
        "/current_time",
        "/session_ttl_seconds",
        "/session_seq",
        "/receipt_seq",
        "/scope_catalog",
        "/sessions",
        "/audit_receipts",
    ],
    "collections": {
        "/accounts": {"key": "member_ref"},
        "/fixture_principals": {"key": "fixture_handle"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: references, closed vocabularies and committed history."""
    accounts = after.get("accounts") or {}
    catalog = after.get("scope_catalog") or {}
    fixtures = after.get("fixture_principals") or {}
    consents = after.get("consents") or {}
    sessions = after.get("sessions") or {}
    receipts = after.get("audit_receipts") or {}
    accepted_scopes = sorted(catalog)

    for key, row in accounts.items():
        if row.get("member_ref") != key:
            raise ValueError(
                f"Account '/accounts/{key}/member_ref' is {row.get('member_ref')!r}; it must equal "
                f"the collection key {key!r}."
            )
        for scope in row.get("scopes_eligible") or []:
            if scope not in catalog:
                raise ValueError(
                    f"Account '/accounts/{key}/scopes_eligible' lists {scope!r}; accepted values "
                    f"are {accepted_scopes}."
                )

    for key, row in fixtures.items():
        if row.get("fixture_handle") != key:
            raise ValueError(
                f"Fixture '/fixture_principals/{key}/fixture_handle' is "
                f"{row.get('fixture_handle')!r}; it must equal the collection key {key!r}."
            )
        if row.get("member_ref") not in accounts:
            raise ValueError(
                f"Fixture '/fixture_principals/{key}/member_ref' points at "
                f"{row.get('member_ref')!r}, which is not an account; add the account row first "
                f"(known accounts: {sorted(accounts)})."
            )

    for key, row in consents.items():
        expected = f"{row.get('member_ref')}:{row.get('scope')}"
        if key != expected:
            raise ValueError(
                f"Consent '/consents/{key}' must be keyed as '<member_ref>:<scope>'; accepted key "
                f"here is {expected!r}."
            )
        if row.get("member_ref") not in accounts:
            raise ValueError(
                f"Consent '/consents/{key}/member_ref' points at {row.get('member_ref')!r}, which "
                f"is not an account (known accounts: {sorted(accounts)})."
            )
        scope = row.get("scope")
        definition = catalog.get(scope)
        if definition is None or not definition.get("requires_consent"):
            raise ValueError(
                f"Consent '/consents/{key}/scope' is {scope!r}; only catalog scopes with "
                "requires_consent may own a consent row ('update_contact')."
            )

    for key, row in sessions.items():
        if row.get("member_ref") not in accounts:
            raise ValueError(
                f"Session '/sessions/{key}/member_ref' points at {row.get('member_ref')!r}, which "
                f"is not an account (known accounts: {sorted(accounts)})."
            )

    for key, row in receipts.items():
        if row.get("member_ref") not in accounts:
            raise ValueError(
                f"Receipt '/audit_receipts/{key}/member_ref' points at "
                f"{row.get('member_ref')!r}, which is not an account."
            )
        if row.get("session_ref") not in sessions:
            raise ValueError(
                f"Receipt '/audit_receipts/{key}/session_ref' points at "
                f"{row.get('session_ref')!r}, which is not a stored session."
            )

    if mode != "seed":
        return

    immutable_account_fields = (
        "display_name",
        "contact_email",
        "contact_updated_at",
        "profile_version",
        "created_at",
        "scopes_eligible",
    )
    accounts_before = before.get("accounts") or {}
    for key, previous in accounts_before.items():
        row = accounts.get(key)
        if row is None:
            raise ValueError(
                f"Seed cannot remove account '/accounts/{key}'; keep the row and add new members "
                "instead."
            )
        for name in immutable_account_fields:
            if row.get(name) != previous.get(name):
                raise ValueError(
                    f"Seed cannot rewrite '/accounts/{key}/{name}' from {previous.get(name)!r} to "
                    f"{row.get(name)!r}; an existing profile changes only through update_contact "
                    "in an authorized session."
                )

    fixtures_before = before.get("fixture_principals") or {}
    for key, previous in fixtures_before.items():
        row = fixtures.get(key)
        if row is None:
            raise ValueError(
                f"Seed cannot remove fixture '/fixture_principals/{key}'; add new fixtures instead."
            )
        if row.get("member_ref") != previous.get("member_ref"):
            raise ValueError(
                f"Seed cannot re-point '/fixture_principals/{key}/member_ref' from "
                f"{previous.get('member_ref')!r} to {row.get('member_ref')!r}; a fixture is bound "
                "to one member for good."
            )

    consents_before = before.get("consents") or {}
    for key, previous in consents_before.items():
        row = consents.get(key)
        if row is None:
            raise ValueError(
                f"Seed cannot remove consent row '/consents/{key}'; consent changes come only from "
                "grant_consent/revoke_consent in an authenticated session."
            )
        for name in ("state", "effective_at", "updated_at", "sequence"):
            if row.get(name) != previous.get(name):
                raise ValueError(
                    f"Seed cannot rewrite '/consents/{key}/{name}' from {previous.get(name)!r} to "
                    f"{row.get(name)!r}; consent changes come only from grant_consent/"
                    "revoke_consent in an authenticated session."
                )
    for key, row in consents.items():
        if key in consents_before:
            continue
        if row.get("state") != "revoked" or row.get("sequence") != 0 or row.get("effective_at") is not None:
            raise ValueError(
                f"New consent row '/consents/{key}' must start with no effective consent; accepted "
                "values are state 'revoked', sequence 0 and effective_at null."
            )


DATABASE_SCHEMA = [
    Account,
    Session,
    ConsentRecord,
    AuditReceipt,
    FixturePrincipal,
    ScopeDefinition,
    MemberAccountState,
]

TOOL_CLASS = MemberAccount
