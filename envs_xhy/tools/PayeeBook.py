"""PayeeBook: the household treasurer's payee directory for Maplewood, Minnesota."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PayeeType = Literal["UTILITY", "MUNICIPAL", "INSURANCE", "LOAN", "OTHER"]
PayeeStatus = Literal["ACTIVE", "ARCHIVED"]
BillerAccountStatus = Literal["ACTIVE", "RETIRED"]
PermissionStatus = Literal["ENROLLED", "REVOKED"]

# America/Chicago is CDT (UTC-5) throughout the shared July 2026 window.
CENTRAL_OFFSET = timedelta(hours=-5)

PAYEE_TYPES: List[str] = ["UTILITY", "MUNICIPAL", "INSURANCE", "LOAN", "OTHER"]
PAYEE_STATUSES: List[str] = ["ACTIVE", "ARCHIVED"]
BILLER_ACCOUNT_STATUSES: List[str] = ["ACTIVE", "RETIRED"]
PERMISSION_STATUSES: List[str] = ["ENROLLED", "REVOKED"]

DETAILS_REASONS: List[str] = [
    "NAME_CORRECTION",
    "BILLER_CLOSED_ACCOUNT",
    "PAYEE_NO_LONGER_USED",
    "DUPLICATE_PAYEE",
]
ACCOUNT_NUMBER_REASONS: List[str] = ["ACCOUNT_NUMBER_CORRECTION", "BILLER_CLOSED_ACCOUNT"]
FUNDING_REASONS: List[str] = ["FUNDING_ACCOUNT_CHANGE"]
GRANT_REASONS: List[str] = ["AUTOPAY_ENROLLED", "AUTOPAY_HOUSEHOLD_REQUEST"]
REVOKE_REASONS: List[str] = [
    "AUTOPAY_HOUSEHOLD_REQUEST",
    "PAYEE_NO_LONGER_USED",
    "BILLER_CLOSED_ACCOUNT",
]
ARCHIVE_REASONS: List[str] = [
    "PAYEE_NO_LONGER_USED",
    "BILLER_CLOSED_ACCOUNT",
    "DUPLICATE_PAYEE",
]
RESTORE_REASONS: List[str] = ["ARCHIVED_IN_ERROR"]

REASON_CODES: List[dict] = [
    {
        "code": "ACCOUNT_NUMBER_CORRECTION",
        "description": "Biller account number was mis-keyed or changed by the biller",
        "applicable_operations": ["update_biller_account_number"],
    },
    {
        "code": "NAME_CORRECTION",
        "description": "Display name was misspelled or should be corrected",
        "applicable_operations": ["update_payee_details"],
    },
    {
        "code": "FUNDING_ACCOUNT_CHANGE",
        "description": "Household chose a different default funding account",
        "applicable_operations": ["change_default_funding_account"],
    },
    {
        "code": "DUPLICATE_PAYEE",
        "description": "Biller was recorded more than once",
        "applicable_operations": ["update_payee_details", "archive_payee"],
    },
    {
        "code": "BILLER_CLOSED_ACCOUNT",
        "description": "Biller closed or transferred the account",
        "applicable_operations": [
            "update_payee_details",
            "update_biller_account_number",
            "revoke_autopay_permission",
            "archive_payee",
        ],
    },
    {
        "code": "AUTOPAY_ENROLLED",
        "description": "Household enrolled the biller in automatic payment",
        "applicable_operations": ["grant_autopay_permission"],
    },
    {
        "code": "AUTOPAY_HOUSEHOLD_REQUEST",
        "description": "Household requested an autopay change",
        "applicable_operations": ["grant_autopay_permission", "revoke_autopay_permission"],
    },
    {
        "code": "PAYEE_NO_LONGER_USED",
        "description": "Household no longer pays this biller",
        "applicable_operations": [
            "update_payee_details",
            "revoke_autopay_permission",
            "archive_payee",
        ],
    },
    {
        "code": "ARCHIVED_IN_ERROR",
        "description": "Payee was archived by mistake and must be restored",
        "applicable_operations": ["restore_payee"],
    },
]


class FundingAccount(BaseModel):
    funding_account_reference: str = Field(description="Catalog identifier.")
    label: str = Field(description="Display label.")
    account_type: Literal["CHECKING"] = Field(description="Account type.")
    last4: str = Field(description="Last four digits.")
    currency: Literal["USD"] = Field(description="Currency code.")
    status: Literal["ACTIVE"] = Field(description="Only ACTIVE accounts can fund payments.")


class MailingAddress(BaseModel):
    line1: str = Field(description="Street line 1.")
    line2: Optional[str] = Field(default=None, description="Street line 2.")
    city: str = Field(description="City.")
    region: str = Field(description="State or region code.")
    postal_code: str = Field(description="Postal code.")


class AutopayPermission(BaseModel):
    permission_reference: str = Field(description="Stable permission identifier.")
    payee_reference: str = Field(description="Payee this authorization is bound to.")
    status: PermissionStatus = Field(description="ENROLLED or REVOKED.")
    max_amount: Optional[float] = Field(default=None, description="Per-payment USD ceiling, null = no cap.")
    effective_from: str = Field(description="Calendar date the authorization applies from.")
    authorization_reference: str = Field(description="Evidence of the household's authorization.")
    enrolled_at: str = Field(description="Instant of the grant, UTC.")
    revoked_at: Optional[str] = Field(default=None, description="Instant of revocation, UTC.")
    revoke_reason_code: Optional[str] = Field(default=None, description="Closed-catalog revocation reason.")
    revoke_note: Optional[str] = Field(default=None, description="Free-text revocation detail.")


class PayeeRevision(BaseModel):
    revision_reference: str = Field(description="Unique trail entry identifier.")
    payee_reference: str = Field(description="Payee whose values changed.")
    payee_revision: int = Field(description="Payee revision produced by this entry.")
    change_type: str = Field(description="Which correction produced the entry.")
    changed_fields: List[str] = Field(description="Field names changed by this entry.")
    prior_values: Dict[str, Optional[Union[str, MailingAddress]]] = Field(
        description="Values before the change."
    )
    new_values: Dict[str, Optional[Union[str, MailingAddress]]] = Field(
        description="Values after the change."
    )
    reason_code: str = Field(description="Closed-catalog reason supplied by the caller.")
    reason_note: Optional[str] = Field(default=None, description="Caller-supplied explanation.")
    changed_at: str = Field(description="Instant of the change, UTC.")


class Payee(BaseModel):
    payee_reference: str = Field(description="Stable immutable payee identifier.")
    display_name: str = Field(description="Biller name.")
    payee_type: PayeeType = Field(default="OTHER", description="Closed payee type catalog value.")
    biller_account_number: str = Field(description="Merchant account number, printed as stored.")
    biller_account_status: BillerAccountStatus = Field(default="ACTIVE", description="ACTIVE or RETIRED.")
    default_funding_account_reference: str = Field(description="Default funding account reference.")
    contact_email: Optional[str] = Field(default=None, description="Biller email.")
    contact_phone: Optional[str] = Field(default=None, description="Biller phone.")
    mailing_address: Optional[MailingAddress] = Field(default=None, description="Structured mailing address.")
    status: PayeeStatus = Field(default="ACTIVE", description="ACTIVE or ARCHIVED.")
    revision: int = Field(default=1, description="Optimistic-concurrency token.")
    created_at: str = Field(description="Creation instant, UTC.")
    updated_at: str = Field(description="Last mutation instant, UTC.")
    archived_at: Optional[str] = Field(default=None, description="Most recent archive instant, UTC.")
    archive_reason_code: Optional[str] = Field(default=None, description="Reason for the current archive.")
    archive_note: Optional[str] = Field(default=None, description="Detail recorded with the archive.")


def _seed_funding_accounts() -> Dict[str, FundingAccount]:
    accounts = [
        FundingAccount(
            funding_account_reference="FA-CHK-2210",
            label="Household checking ...2210",
            account_type="CHECKING",
            last4="2210",
            currency="USD",
            status="ACTIVE",
        ),
        FundingAccount(
            funding_account_reference="FA-CHK-3310",
            label="Household reserve checking ...3310",
            account_type="CHECKING",
            last4="3310",
            currency="USD",
            status="ACTIVE",
        ),
    ]
    return {account.funding_account_reference: account for account in accounts}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant, UTC.")
    payee_seq: int = Field(default=0, description="Payee reference counter.")
    permission_seq: int = Field(default=0, description="Autopay permission reference counter.")
    revision_seq: int = Field(default=0, description="Payee revision reference counter.")
    payees: Dict[str, Payee] = Field(default_factory=dict, description="Payees keyed by payee_reference.")
    autopay_permissions: Dict[str, AutopayPermission] = Field(
        default_factory=dict, description="Autopay permissions keyed by permission_reference."
    )
    payee_revisions: Dict[str, PayeeRevision] = Field(
        default_factory=dict, description="Append-only correction trail keyed by revision_reference."
    )
    funding_accounts: Dict[str, FundingAccount] = Field(
        default_factory=_seed_funding_accounts,
        description="Seeded read-only funding account catalog.",
    )


DATABASE_SCHEMA = [FundingAccount, MailingAddress, AutopayPermission, PayeeRevision, Payee, MainModel]

AUTHORING_POLICY = {
    "seed": [
        "/payees",
        "/autopay_permissions",
        "/payee_revisions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/payee_seq",
        "/permission_seq",
        "/revision_seq",
        "/funding_accounts",
        "/payees/*/payee_reference",
        "/payees/*/created_at",
    ],
    "collections": {
        "/payees": {"key": "payee_reference", "counter": "/payee_seq"},
        "/autopay_permissions": {"key": "permission_reference", "counter": "/permission_seq"},
        "/payee_revisions": {"key": "revision_reference", "counter": "/revision_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authored states."""
    payees = after.get("payees") or {}
    permissions = after.get("autopay_permissions") or {}
    revisions = after.get("payee_revisions") or {}
    accounts = after.get("funding_accounts") or {}

    for ref, payee in payees.items():
        if payee.get("payee_reference") != ref:
            raise ValueError(
                f"payee {ref}: payee_reference field must equal its key; "
                f"accepted value is {ref}."
            )
        acct = payee.get("default_funding_account_reference")
        if acct not in accounts:
            raise ValueError(
                f"payee {ref}: default_funding_account_reference {acct!r} is not in the "
                f"funding_accounts catalog; accepted values are {sorted(accounts)}."
            )
        if payee.get("status") == "ARCHIVED" and payee.get("archived_at") is None:
            raise ValueError(
                f"payee {ref}: status ARCHIVED requires archived_at; supply the archive instant."
            )
        enrolled = [
            p
            for p in permissions.values()
            if p.get("payee_reference") == ref and p.get("status") == "ENROLLED"
        ]
        if payee.get("status") == "ARCHIVED" and enrolled:
            raise ValueError(
                f"payee {ref}: status ARCHIVED cannot coexist with an ENROLLED autopay "
                f"permission ({enrolled[0].get('permission_reference')}); revoke it first."
            )
        if len(enrolled) > 1:
            raise ValueError(
                f"payee {ref}: at most one ENROLLED autopay permission is allowed; found "
                f"{[p.get('permission_reference') for p in enrolled]}."
            )

    normalized = {}
    for ref, payee in payees.items():
        key = " ".join(str(payee.get("display_name", "")).split()).casefold()
        if key in normalized:
            raise ValueError(
                f"payee {ref}: display_name {payee.get('display_name')!r} duplicates payee "
                f"{normalized[key]}; display names must be unique ignoring case and spacing."
            )
        normalized[key] = ref

    for ref, permission in permissions.items():
        if permission.get("permission_reference") != ref:
            raise ValueError(
                f"autopay permission {ref}: permission_reference field must equal its key; "
                f"accepted value is {ref}."
            )
        if permission.get("payee_reference") not in payees:
            raise ValueError(
                f"autopay permission {ref}: payee_reference "
                f"{permission.get('payee_reference')!r} does not exist; accepted values are "
                f"{sorted(payees)}."
            )
        if permission.get("status") == "REVOKED" and permission.get("revoked_at") is None:
            raise ValueError(
                f"autopay permission {ref}: status REVOKED requires revoked_at."
            )

    for ref, entry in revisions.items():
        if entry.get("revision_reference") != ref:
            raise ValueError(
                f"payee revision {ref}: revision_reference field must equal its key; "
                f"accepted value is {ref}."
            )
        if entry.get("payee_reference") not in payees:
            raise ValueError(
                f"payee revision {ref}: payee_reference "
                f"{entry.get('payee_reference')!r} does not exist; accepted values are "
                f"{sorted(payees)}."
            )

    if mode == "replace":
        before_payees = before.get("payees") or {}
        before_revisions = before.get("payee_revisions") or {}
        before_permissions = before.get("autopay_permissions") or {}
        for ref, entry in before_revisions.items():
            if ref not in revisions:
                raise ValueError(
                    f"payee revision {ref}: the append-only trail cannot be deleted."
                )
        for ref, payee in before_payees.items():
            if ref not in payees:
                raise ValueError(
                    f"payee {ref}: payees are archived, never deleted."
                )
            now = payees[ref]
            if now.get("created_at") != payee.get("created_at"):
                raise ValueError(
                    f"payee {ref}: created_at is immutable; keep {payee.get('created_at')!r}."
                )
        for ref, permission in before_permissions.items():
            if ref not in permissions:
                raise ValueError(
                    f"autopay permission {ref}: permissions are never deleted."
                )
            if (
                permission.get("status") == "REVOKED"
                and permissions[ref].get("status") != "REVOKED"
            ):
                raise ValueError(
                    f"autopay permission {ref}: a revoked permission stays revoked."
                )


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class PayeeBook:
    """The household treasurer's payee directory."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)
        if not self.config.funding_accounts:
            self.config.funding_accounts = _seed_funding_accounts()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _error(code: str, message: str, field: Optional[str] = None) -> dict:
        error: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"success": False, "error": error}

    def _parse_instant(self, value: str) -> datetime:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _central(self, value: str) -> datetime:
        return self._parse_instant(value).astimezone(timezone(CENTRAL_OFFSET))

    def _render(self, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return self._central(value).isoformat()

    def _local_date(self) -> date:
        return self._central(self.config.current_time).date()

    def _now(self) -> str:
        return self.config.current_time

    @staticmethod
    def _normalize_name(value: str) -> str:
        return " ".join(value.split()).casefold()

    @staticmethod
    def _is_blank(value: str) -> bool:
        return value.strip() == ""

    def _taken_references(self) -> List[str]:
        refs = list(self.config.payees.keys())
        refs.extend(self.config.autopay_permissions.keys())
        refs.extend(self.config.payee_revisions.keys())
        return refs

    def _alloc_ref(self, field: str, prefix: str) -> str:
        taken = set(self._taken_references())
        counter = getattr(self.config, field)
        while True:
            counter += 1
            candidate = f"{prefix}-{counter:08d}"
            if candidate not in taken:
                break
        setattr(self.config, field, counter)
        return candidate

    def _enrolled_permission(self, payee_reference: str) -> Optional[AutopayPermission]:
        for ref in sorted(self.config.autopay_permissions):
            permission = self.config.autopay_permissions[ref]
            if permission.payee_reference == payee_reference and permission.status == "ENROLLED":
                return permission
        return None

    def _autopay_summary(self, payee_reference: str) -> Optional[dict]:
        permission = self._enrolled_permission(payee_reference)
        if permission is None:
            return None
        return {
            "permission_reference": permission.permission_reference,
            "status": permission.status,
            "max_amount": permission.max_amount,
            "effective_from": permission.effective_from,
        }

    def _payee_view(self, payee: Payee) -> dict:
        return {
            "payee_reference": payee.payee_reference,
            "display_name": payee.display_name,
            "payee_type": payee.payee_type,
            "biller_account_number": payee.biller_account_number,
            "biller_account_status": payee.biller_account_status,
            "default_funding_account_reference": payee.default_funding_account_reference,
            "contact_email": payee.contact_email,
            "contact_phone": payee.contact_phone,
            "mailing_address": (
                payee.mailing_address.model_dump() if payee.mailing_address is not None else None
            ),
            "status": payee.status,
            "revision": payee.revision,
            "current_autopay_permission": self._autopay_summary(payee.payee_reference),
            "created_at": self._render(payee.created_at),
            "updated_at": self._render(payee.updated_at),
            "archived_at": self._render(payee.archived_at),
            "archive_reason_code": payee.archive_reason_code,
            "archive_note": payee.archive_note,
        }

    def _permission_view(self, permission: AutopayPermission) -> dict:
        return {
            "permission_reference": permission.permission_reference,
            "payee_reference": permission.payee_reference,
            "status": permission.status,
            "max_amount": permission.max_amount,
            "effective_from": permission.effective_from,
            "authorization_reference": permission.authorization_reference,
            "enrolled_at": self._render(permission.enrolled_at),
            "revoked_at": self._render(permission.revoked_at),
            "revoke_reason_code": permission.revoke_reason_code,
            "revoke_note": permission.revoke_note,
        }

    def _revision_view(self, entry: PayeeRevision) -> dict:
        return {
            "revision_reference": entry.revision_reference,
            "payee_revision": entry.payee_revision,
            "change_type": entry.change_type,
            "changed_fields": list(entry.changed_fields),
            "prior_values": {
                key: (value.model_dump() if isinstance(value, MailingAddress) else value)
                for key, value in entry.prior_values.items()
            },
            "new_values": {
                key: (value.model_dump() if isinstance(value, MailingAddress) else value)
                for key, value in entry.new_values.items()
            },
            "reason_code": entry.reason_code,
            "reason_note": entry.reason_note,
            "changed_at": self._render(entry.changed_at),
        }

    def _append_revision(
        self,
        payee: Payee,
        change_type: str,
        changed_fields: List[str],
        prior_values: Dict[str, Optional[Union[str, MailingAddress]]],
        new_values: Dict[str, Optional[Union[str, MailingAddress]]],
        reason_code: str,
        reason_note: Optional[str],
    ) -> str:
        reference = self._alloc_ref("revision_seq", "RV")
        entry = PayeeRevision(
            revision_reference=reference,
            payee_reference=payee.payee_reference,
            payee_revision=payee.revision,
            change_type=change_type,
            changed_fields=list(changed_fields),
            prior_values=prior_values,
            new_values=new_values,
            reason_code=reason_code,
            reason_note=reason_note,
            changed_at=self._now(),
        )
        self.config.payee_revisions[reference] = entry
        return reference

    def _finalize(self, backup: MainModel) -> Optional[dict]:
        try:
            self.config = MainModel(**self.config.model_dump())
        except Exception:
            self.config = backup
            return self._error(
                "STATE_VALIDATION_FAILED",
                "The change could not be applied; no state was written.",
            )
        return None

    def _require_payee(self, payee_reference: object) -> Optional[Payee]:
        if not isinstance(payee_reference, str):
            return None
        return self.config.payees.get(payee_reference)

    def _check_revision(self, payee: Payee, revision: object) -> Optional[dict]:
        if not _is_int(revision):
            return self._error("INVALID_ARGUMENT", "revision must be an integer.", "revision")
        if revision != payee.revision:
            return self._error(
                "STALE_REVISION",
                f"Revision {revision} is stale; the payee is now at revision {payee.revision}.",
                "revision",
            )
        return None

    def _parse_address(
        self, value: object
    ) -> Tuple[Optional[MailingAddress], Optional[dict]]:
        if value is None:
            return None, None
        if not isinstance(value, dict):
            return None, self._error(
                "INVALID_MAILING_ADDRESS",
                "mailing_address must be an object with line1, city, region and postal_code.",
                "mailing_address",
            )
        allowed = {"line1", "line2", "city", "region", "postal_code"}
        extra = sorted(set(value.keys()) - allowed)
        if extra:
            return None, self._error(
                "INVALID_MAILING_ADDRESS",
                f"mailing_address has unsupported keys {extra}; accepted keys are "
                f"line1, line2, city, region, postal_code.",
                "mailing_address",
            )
        parts: Dict[str, str] = {}
        for key in ("line1", "city", "region", "postal_code"):
            raw = value.get(key)
            if not isinstance(raw, str) or self._is_blank(raw):
                return None, self._error(
                    "INVALID_MAILING_ADDRESS",
                    f"mailing_address.{key} must be a non-blank string.",
                    f"mailing_address.{key}",
                )
            parts[key] = raw
        line2 = value.get("line2")
        if line2 is not None and not isinstance(line2, str):
            return None, self._error(
                "INVALID_MAILING_ADDRESS",
                "mailing_address.line2 must be a string or null.",
                "mailing_address.line2",
            )
        return (
            MailingAddress(
                line1=parts["line1"],
                line2=line2,
                city=parts["city"],
                region=parts["region"],
                postal_code=parts["postal_code"],
            ),
            None,
        )

    def _name_conflict(self, display_name: str, ignore: Optional[str] = None) -> Optional[Payee]:
        key = self._normalize_name(display_name)
        for reference in sorted(self.config.payees):
            if reference == ignore:
                continue
            payee = self.config.payees[reference]
            if self._normalize_name(payee.display_name) == key:
                return payee
        return None

    # ------------------------------------------------------------------- tools
    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed catalogs, funding accounts and current clock for the payee directory.

        Returns:
            dict: current_time rendered in America/Chicago, timezone, currency, payee_types,
            payee_statuses, biller_account_statuses, permission_statuses, the seeded
            funding_accounts catalog and reason_codes with their applicable operations.
        """
        accounts = [
            self.config.funding_accounts[ref].model_dump()
            for ref in sorted(self.config.funding_accounts)
        ]
        return {
            "current_time": self._render(self.config.current_time),
            "timezone": "America/Chicago",
            "currency": "USD",
            "payee_types": list(PAYEE_TYPES),
            "payee_statuses": list(PAYEE_STATUSES),
            "biller_account_statuses": list(BILLER_ACCOUNT_STATUSES),
            "permission_statuses": list(PERMISSION_STATUSES),
            "funding_accounts": accounts,
            "reason_codes": [
                {
                    "code": entry["code"],
                    "description": entry["description"],
                    "applicable_operations": list(entry["applicable_operations"]),
                }
                for entry in REASON_CODES
            ],
        }

    @tool
    def create_payee(
        self,
        display_name: str,
        biller_account_number: str,
        default_funding_account_reference: str,
        payee_type: Optional[Literal["UTILITY", "MUNICIPAL", "INSURANCE", "LOAN", "OTHER"]] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        mailing_address: Optional[Dict[str, Optional[str]]] = None,
    ) -> dict:
        """Adds a biller to the payee directory and issues its stable payee_reference.

        Args:
            display_name: Biller name; required and unique ignoring case and spacing.
            biller_account_number: The biller's account number for the household, stored exactly as supplied.
            default_funding_account_reference: An ACTIVE funding account reference from get_reference_data, e.g. 'FA-CHK-2210'.
            payee_type: UTILITY, MUNICIPAL, INSURANCE, LOAN or OTHER; defaults to OTHER when omitted.
            contact_email: Biller email; optional, null when unknown.
            contact_phone: Biller phone; optional, null when unknown.
            mailing_address: Optional object with line1, line2 (nullable), city, region and postal_code.

        Returns:
            dict: the new payee record under 'payee' with payee_reference and revision 1, or a
            refusal naming the conflicting payee or invalid funding account.
        """
        if not isinstance(display_name, str) or self._is_blank(display_name):
            return self._error(
                "INVALID_DISPLAY_NAME", "display_name must be a non-blank string.", "display_name"
            )
        if not isinstance(biller_account_number, str) or self._is_blank(biller_account_number):
            return self._error(
                "INVALID_BILLER_ACCOUNT_NUMBER",
                "biller_account_number must be a non-blank string.",
                "biller_account_number",
            )
        if not isinstance(default_funding_account_reference, str):
            return self._error(
                "INVALID_ARGUMENT",
                "default_funding_account_reference must be a string.",
                "default_funding_account_reference",
            )
        account = self.config.funding_accounts.get(default_funding_account_reference)
        if account is None:
            return self._error(
                "FUNDING_ACCOUNT_NOT_FOUND",
                f"Funding account {default_funding_account_reference} is not in the catalog; "
                f"accepted values are {sorted(self.config.funding_accounts)}.",
                "default_funding_account_reference",
            )
        if account.status != "ACTIVE":
            return self._error(
                "FUNDING_ACCOUNT_NOT_ACTIVE",
                f"Funding account {default_funding_account_reference} is not an active funding source.",
                "default_funding_account_reference",
            )
        if payee_type is None:
            resolved_type = "OTHER"
        elif isinstance(payee_type, str) and payee_type in PAYEE_TYPES:
            resolved_type = payee_type
        else:
            return self._error(
                "INVALID_PAYEE_TYPE",
                f"payee_type {payee_type!r} is not a payee type.",
                "payee_type",
            )
        for name, value in (("contact_email", contact_email), ("contact_phone", contact_phone)):
            if value is not None and not isinstance(value, str):
                return self._error("INVALID_ARGUMENT", f"{name} must be a string or null.", name)
        address, address_error = self._parse_address(mailing_address)
        if address_error is not None:
            return address_error
        existing = self._name_conflict(display_name)
        if existing is not None:
            return self._error(
                "DUPLICATE_DISPLAY_NAME",
                f"A payee named '{display_name}' already exists with payee_reference "
                f"{existing.payee_reference}.",
                "display_name",
            )

        backup = self.config.model_copy(deep=True)
        reference = self._alloc_ref("payee_seq", "PY")
        payee = Payee(
            payee_reference=reference,
            display_name=display_name,
            payee_type=resolved_type,
            biller_account_number=biller_account_number,
            biller_account_status="ACTIVE",
            default_funding_account_reference=default_funding_account_reference,
            contact_email=contact_email,
            contact_phone=contact_phone,
            mailing_address=address,
            status="ACTIVE",
            revision=1,
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.payees[reference] = payee
        failure = self._finalize(backup)
        if failure is not None:
            return failure
        return {"payee": self._payee_view(self.config.payees[reference])}

    @tool
    def get_payee(self, payee_reference: str) -> dict:
        """Returns the complete current record of one payee, including its derived autopay summary.

        Args:
            payee_reference: The stable reference issued by create_payee, e.g. 'PY-00000001'; ARCHIVED payees resolve normally.

        Returns:
            dict: the payee under 'payee' with current values, revision, archive facts and
            current_autopay_permission, or a PAYEE_NOT_FOUND refusal.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {payee_reference}.",
                "payee_reference",
            )
        return {"payee": self._payee_view(payee)}

    @tool
    def list_payees(
        self,
        name_fragment: Optional[str] = None,
        biller_account_number: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "ARCHIVED"]] = None,
        payee_type: Optional[Literal["UTILITY", "MUNICIPAL", "INSURANCE", "LOAN", "OTHER"]] = None,
        funding_account_reference: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Searches the payee directory with optional AND-combined filters, newest listings last.

        Args:
            name_fragment: Optional case-insensitive substring of display_name.
            biller_account_number: Optional exact biller account number to match.
            status: Optional ACTIVE or ARCHIVED; omit to include both.
            payee_type: Optional UTILITY, MUNICIPAL, INSURANCE, LOAN or OTHER.
            funding_account_reference: Optional default funding account reference to match.
            page: Optional 1-based page number, default 1.
            per_page: Optional page size, default 25, maximum 100.

        Returns:
            dict: 'payees' for the requested page ordered by created_at then reference, plus
            page, per_page and total; an empty list means no biller matches.
        """
        if name_fragment is not None and not isinstance(name_fragment, str):
            return self._error("INVALID_ARGUMENT", "name_fragment must be a string.", "name_fragment")
        if biller_account_number is not None and not isinstance(biller_account_number, str):
            return self._error(
                "INVALID_ARGUMENT",
                "biller_account_number must be a string.",
                "biller_account_number",
            )
        if status is not None and status not in PAYEE_STATUSES:
            return self._error(
                "INVALID_STATUS",
                f"status {status!r} is not a payee status; accepted values are {PAYEE_STATUSES}.",
                "status",
            )
        if payee_type is not None and payee_type not in PAYEE_TYPES:
            return self._error(
                "INVALID_PAYEE_TYPE",
                f"payee_type {payee_type!r} is not a payee type; accepted values are {PAYEE_TYPES}.",
                "payee_type",
            )
        if funding_account_reference is not None and not isinstance(
            funding_account_reference, str
        ):
            return self._error(
                "INVALID_ARGUMENT",
                "funding_account_reference must be a string.",
                "funding_account_reference",
            )
        if page is None:
            resolved_page = 1
        elif _is_int(page) and page >= 1:
            resolved_page = page
        else:
            return self._error("INVALID_ARGUMENT", "page must be an integer of at least 1.", "page")
        if per_page is None:
            resolved_per_page = 25
        elif _is_int(per_page) and 1 <= per_page <= 100:
            resolved_per_page = per_page
        else:
            return self._error(
                "INVALID_ARGUMENT", "per_page must be an integer from 1 to 100.", "per_page"
            )

        matches: List[Payee] = []
        for reference in sorted(self.config.payees):
            payee = self.config.payees[reference]
            if name_fragment is not None:
                if name_fragment.casefold() not in payee.display_name.casefold():
                    continue
            if biller_account_number is not None:
                if payee.biller_account_number != biller_account_number:
                    continue
            if status is not None and payee.status != status:
                continue
            if payee_type is not None and payee.payee_type != payee_type:
                continue
            if funding_account_reference is not None:
                if payee.default_funding_account_reference != funding_account_reference:
                    continue
            matches.append(payee)

        matches.sort(key=lambda p: (self._parse_instant(p.created_at), p.payee_reference))
        total = len(matches)
        start = (resolved_page - 1) * resolved_per_page
        window = matches[start : start + resolved_per_page]
        return {
            "payees": [self._payee_view(payee) for payee in window],
            "page": resolved_page,
            "per_page": resolved_per_page,
            "total": total,
        }

    @tool
    def check_payee_reference(self, payee_reference: str) -> dict:
        """Validates a cited payee reference cheaply, for a bill or recurring-instruction handoff.

        Args:
            payee_reference: The payee reference to validate, e.g. 'PY-00000001'.

        Returns:
            dict: found, status, biller_account_status, biller_account_number,
            default_funding_account_reference and usable_for_new_bills; an unknown reference
            returns found false with null fields instead of a refusal.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return {
                "found": False,
                "payee_reference": payee_reference if isinstance(payee_reference, str) else None,
                "status": None,
                "biller_account_status": None,
                "biller_account_number": None,
                "default_funding_account_reference": None,
                "usable_for_new_bills": False,
            }
        usable = payee.status == "ACTIVE" and payee.biller_account_status == "ACTIVE"
        return {
            "found": True,
            "payee_reference": payee.payee_reference,
            "status": payee.status,
            "biller_account_status": payee.biller_account_status,
            "biller_account_number": payee.biller_account_number,
            "default_funding_account_reference": payee.default_funding_account_reference,
            "usable_for_new_bills": usable,
        }

    @tool
    def list_autopay_permissions(self, payee_reference: str) -> dict:
        """Reads every autopay authorization version recorded for one payee, oldest first.

        Args:
            payee_reference: The payee whose permission history is read, e.g. 'PY-00000001'.

        Returns:
            dict: payee_reference, enrolled_count (0 or 1) and 'permissions' ordered by
            enrolled_at then reference, each with status, cap, effective date, authorization
            evidence and revocation facts.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {payee_reference}.",
                "payee_reference",
            )
        rows = [
            self.config.autopay_permissions[ref]
            for ref in sorted(self.config.autopay_permissions)
            if self.config.autopay_permissions[ref].payee_reference == payee.payee_reference
        ]
        rows.sort(key=lambda p: (self._parse_instant(p.enrolled_at), p.permission_reference))
        return {
            "payee_reference": payee.payee_reference,
            "enrolled_count": sum(1 for row in rows if row.status == "ENROLLED"),
            "permissions": [self._permission_view(row) for row in rows],
        }

    # TOOLS_ANCHOR

    @tool
    def update_payee_details(
        self,
        payee_reference: str,
        revision: int,
        reason_code: Literal[
            "NAME_CORRECTION",
            "BILLER_CLOSED_ACCOUNT",
            "PAYEE_NO_LONGER_USED",
            "DUPLICATE_PAYEE",
        ],
        reason_note: str,
        display_name: Optional[str] = None,
        payee_type: Optional[Literal["UTILITY", "MUNICIPAL", "INSURANCE", "LOAN", "OTHER"]] = None,
        biller_account_status: Optional[Literal["ACTIVE", "RETIRED"]] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        mailing_address: Optional[Dict[str, Optional[str]]] = None,
    ) -> dict:
        """Corrects descriptive payee facts while keeping the payee_reference unchanged.

        Only supplied fields change; the prior values are retained in the revision trail.

        Args:
            payee_reference: The payee to correct, e.g. 'PY-00000001'.
            revision: The revision last read from get_payee; a stale value is refused.
            reason_code: NAME_CORRECTION, BILLER_CLOSED_ACCOUNT, PAYEE_NO_LONGER_USED or DUPLICATE_PAYEE.
            reason_note: Non-blank explanation retained in the revision trail.
            display_name: Optional new biller name, unique ignoring case and spacing.
            payee_type: Optional UTILITY, MUNICIPAL, INSURANCE, LOAN or OTHER.
            biller_account_status: Optional ACTIVE or RETIRED; RETIRED blocks new bills.
            contact_email: Optional new email; omit to keep it, or pass an empty string to clear it.
            contact_phone: Optional new phone; omit to keep it, or pass an empty string to clear it.
            mailing_address: Optional replacement address with line1, line2 (nullable), city, region and postal_code; omit to keep it, or pass an empty object to clear it.

        Returns:
            dict: the updated payee under 'payee' plus revision_reference, or a refusal such as
            STALE_REVISION or DUPLICATE_DISPLAY_NAME.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {payee_reference}.",
                "payee_reference",
            )
        stale = self._check_revision(payee, revision)
        if stale is not None:
            return stale
        if reason_code not in DETAILS_REASONS:
            return self._error(
                "INVALID_REASON_CODE",
                f"reason_code {reason_code!r} is not accepted by update_payee_details; "
                f"accepted values are {DETAILS_REASONS}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or self._is_blank(reason_note):
            return self._error(
                "INVALID_REASON_NOTE", "reason_note must be a non-blank string.", "reason_note"
            )

        prior: Dict[str, Optional[Union[str, MailingAddress]]] = {}
        new: Dict[str, Optional[Union[str, MailingAddress]]] = {}
        changes: List[Tuple[str, object]] = []

        if display_name is not None:
            if not isinstance(display_name, str) or self._is_blank(display_name):
                return self._error(
                    "INVALID_DISPLAY_NAME",
                    "display_name must be a non-blank string.",
                    "display_name",
                )
            if display_name != payee.display_name:
                conflict = self._name_conflict(display_name, ignore=payee.payee_reference)
                if conflict is not None:
                    return self._error(
                        "DUPLICATE_DISPLAY_NAME",
                        f"A payee named '{display_name}' already exists with payee_reference "
                        f"{conflict.payee_reference}.",
                        "display_name",
                    )
                prior["display_name"] = payee.display_name
                new["display_name"] = display_name
                changes.append(("display_name", display_name))
        if payee_type is not None:
            if payee_type not in PAYEE_TYPES:
                return self._error(
                    "INVALID_PAYEE_TYPE",
                    f"payee_type {payee_type!r} is not a payee type; accepted values are "
                    f"{PAYEE_TYPES}.",
                    "payee_type",
                )
            if payee_type != payee.payee_type:
                prior["payee_type"] = payee.payee_type
                new["payee_type"] = payee_type
                changes.append(("payee_type", payee_type))
        if biller_account_status is not None:
            if biller_account_status not in BILLER_ACCOUNT_STATUSES:
                return self._error(
                    "INVALID_BILLER_ACCOUNT_STATUS",
                    f"biller_account_status {biller_account_status!r} is not a biller account "
                    f"status; accepted values are {BILLER_ACCOUNT_STATUSES}.",
                    "biller_account_status",
                )
            if biller_account_status != payee.biller_account_status:
                prior["biller_account_status"] = payee.biller_account_status
                new["biller_account_status"] = biller_account_status
                changes.append(("biller_account_status", biller_account_status))
        for field, value in (("contact_email", contact_email), ("contact_phone", contact_phone)):
            if value is None:
                continue
            if not isinstance(value, str):
                return self._error("INVALID_ARGUMENT", f"{field} must be a string.", field)
            resolved = value if value.strip() != "" else None
            if resolved != getattr(payee, field):
                prior[field] = getattr(payee, field)
                new[field] = resolved
                changes.append((field, resolved))
        if mailing_address is not None:
            if not isinstance(mailing_address, dict):
                return self._error(
                    "INVALID_MAILING_ADDRESS",
                    "mailing_address must be an object with line1, city, region and "
                    "postal_code, or an empty object to clear it.",
                    "mailing_address",
                )
            if mailing_address:
                address, address_error = self._parse_address(mailing_address)
                if address_error is not None:
                    return address_error
            else:
                address = None
            current_address = payee.mailing_address
            current_dump = current_address.model_dump() if current_address is not None else None
            new_dump = address.model_dump() if address is not None else None
            if current_dump != new_dump:
                prior["mailing_address"] = current_address
                new["mailing_address"] = address
                changes.append(("mailing_address", address))

        if not changes:
            return self._error(
                "NO_CHANGES",
                "No supplied field differs from the current payee values; supply at least one "
                "field to change.",
                None,
            )

        backup = self.config.model_copy(deep=True)
        for field, value in changes:
            setattr(payee, field, value)
        payee.revision += 1
        payee.updated_at = self._now()
        revision_reference = self._append_revision(
            payee,
            "DETAILS_UPDATED",
            [field for field, _ in changes],
            prior,
            new,
            reason_code,
            reason_note,
        )
        failure = self._finalize(backup)
        if failure is not None:
            return failure
        return {
            "payee": self._payee_view(self.config.payees[payee.payee_reference]),
            "revision_reference": revision_reference,
        }

    @tool
    def update_biller_account_number(
        self,
        payee_reference: str,
        revision: int,
        biller_account_number: str,
        reason_code: Literal["ACCOUNT_NUMBER_CORRECTION", "BILLER_CLOSED_ACCOUNT"],
        reason_note: str,
    ) -> dict:
        """Corrects the biller account number of a payee, keeping its payee_reference fixed.

        The change applies to future payments only; bills and instructions already captured
        downstream keep the number they recorded.

        Args:
            payee_reference: The payee whose biller account number changes, e.g. 'PY-00000001'.
            revision: The revision last read from get_payee.
            biller_account_number: The corrected account number, stored exactly as supplied.
            reason_code: ACCOUNT_NUMBER_CORRECTION or BILLER_CLOSED_ACCOUNT.
            reason_note: Non-blank explanation retained in the revision trail.

        Returns:
            dict: the updated payee under 'payee', the prior_biller_account_number and the new
            revision_reference, or a refusal such as STALE_REVISION or UNCHANGED_VALUE.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {payee_reference}.",
                "payee_reference",
            )
        stale = self._check_revision(payee, revision)
        if stale is not None:
            return stale
        if reason_code not in ACCOUNT_NUMBER_REASONS:
            return self._error(
                "INVALID_REASON_CODE",
                f"reason_code {reason_code!r} is not accepted by update_biller_account_number; "
                f"accepted values are {ACCOUNT_NUMBER_REASONS}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or self._is_blank(reason_note):
            return self._error(
                "INVALID_REASON_NOTE", "reason_note must be a non-blank string.", "reason_note"
            )
        if not isinstance(biller_account_number, str) or self._is_blank(biller_account_number):
            return self._error(
                "INVALID_BILLER_ACCOUNT_NUMBER",
                "biller_account_number must be a non-blank string.",
                "biller_account_number",
            )
        if biller_account_number == payee.biller_account_number:
            return self._error(
                "UNCHANGED_VALUE",
                f"biller_account_number is already {biller_account_number}; supply the corrected "
                "number.",
                "biller_account_number",
            )

        backup = self.config.model_copy(deep=True)
        prior_number = payee.biller_account_number
        payee.biller_account_number = biller_account_number
        payee.revision += 1
        payee.updated_at = self._now()
        revision_reference = self._append_revision(
            payee,
            "BILLER_ACCOUNT_UPDATED",
            ["biller_account_number"],
            {"biller_account_number": prior_number},
            {"biller_account_number": biller_account_number},
            reason_code,
            reason_note,
        )
        failure = self._finalize(backup)
        if failure is not None:
            return failure
        return {
            "payee": self._payee_view(self.config.payees[payee.payee_reference]),
            "prior_biller_account_number": prior_number,
            "revision_reference": revision_reference,
        }

    @tool
    def change_default_funding_account(
        self,
        payee_reference: str,
        revision: int,
        funding_account_reference: str,
        reason_code: Literal["FUNDING_ACCOUNT_CHANGE"],
        reason_note: str,
    ) -> dict:
        """Switches the funding account future payments for this biller draw from.

        An ENROLLED autopay permission stays enrolled because it is bound to the payee, and no
        payment already released downstream is altered.

        Args:
            payee_reference: The payee whose default funding account changes, e.g. 'PY-00000001'.
            revision: The revision last read from get_payee.
            funding_account_reference: Reference of an ACTIVE account from get_reference_data, e.g. 'FA-CHK-2210'.
            reason_code: Must be FUNDING_ACCOUNT_CHANGE.
            reason_note: Non-blank explanation retained in the revision trail.

        Returns:
            dict: the updated payee under 'payee', the prior_default_funding_account_reference
            and the new revision_reference, or a refusal such as STALE_REVISION or
            FUNDING_ACCOUNT_NOT_FOUND.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {payee_reference}.",
                "payee_reference",
            )
        stale = self._check_revision(payee, revision)
        if stale is not None:
            return stale
        if reason_code not in FUNDING_REASONS:
            return self._error(
                "INVALID_REASON_CODE",
                f"reason_code {reason_code!r} is not accepted by "
                f"change_default_funding_account; accepted values are {FUNDING_REASONS}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or self._is_blank(reason_note):
            return self._error(
                "INVALID_REASON_NOTE", "reason_note must be a non-blank string.", "reason_note"
            )
        if not isinstance(funding_account_reference, str):
            return self._error(
                "INVALID_ARGUMENT",
                "funding_account_reference must be a string.",
                "funding_account_reference",
            )
        account = self.config.funding_accounts.get(funding_account_reference)
        if account is None:
            return self._error(
                "FUNDING_ACCOUNT_NOT_FOUND",
                f"Funding account {funding_account_reference} is not in the catalog; accepted "
                f"values are {sorted(self.config.funding_accounts)}.",
                "funding_account_reference",
            )
        if account.status != "ACTIVE":
            return self._error(
                "FUNDING_ACCOUNT_NOT_ACTIVE",
                f"Funding account {funding_account_reference} is not an active funding source.",
                "funding_account_reference",
            )
        if funding_account_reference == payee.default_funding_account_reference:
            return self._error(
                "UNCHANGED_VALUE",
                f"default funding account is already {funding_account_reference}; supply a "
                "different account.",
                "funding_account_reference",
            )

        backup = self.config.model_copy(deep=True)
        prior_account = payee.default_funding_account_reference
        payee.default_funding_account_reference = funding_account_reference
        payee.revision += 1
        payee.updated_at = self._now()
        revision_reference = self._append_revision(
            payee,
            "FUNDING_ACCOUNT_CHANGED",
            ["default_funding_account_reference"],
            {"default_funding_account_reference": prior_account},
            {"default_funding_account_reference": funding_account_reference},
            reason_code,
            reason_note,
        )
        failure = self._finalize(backup)
        if failure is not None:
            return failure
        return {
            "payee": self._payee_view(self.config.payees[payee.payee_reference]),
            "prior_default_funding_account_reference": prior_account,
            "revision_reference": revision_reference,
        }

    # TOOLS_ANCHOR

    @tool
    def grant_autopay_permission(
        self,
        payee_reference: str,
        revision: int,
        authorization_reference: str,
        effective_from: Annotated[str, Field(json_schema_extra={"format": "date"})],
        reason_code: Literal["AUTOPAY_ENROLLED", "AUTOPAY_HOUSEHOLD_REQUEST"],
        reason_note: str,
        max_amount: Optional[float] = None,
    ) -> dict:
        """Records the household's dated authorization for automatic payment of one biller.

        Refused when the payee is not ACTIVE, has no contact_email, already holds an ENROLLED
        permission, or when effective_from is before today in America/Chicago.

        Args:
            payee_reference: The payee being enrolled, e.g. 'PY-00000001'; must be ACTIVE with a contact_email.
            revision: The payee revision last read from get_payee.
            authorization_reference: Non-blank evidence of the household's authorization, e.g. the biller's confirmation number.
            effective_from: Calendar date YYYY-MM-DD in America/Chicago, today or later.
            reason_code: AUTOPAY_ENROLLED or AUTOPAY_HOUSEHOLD_REQUEST.
            reason_note: Non-blank explanation retained in the revision trail.
            max_amount: Optional USD ceiling on a single automatic payment, greater than zero with at most 2 decimals; omit or null for no cap.

        Returns:
            dict: the new 'permission' with permission_reference and status ENROLLED, plus
            payee_revision and revision_reference, or a refusal such as AUTOPAY_ALREADY_ENROLLED.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {payee_reference}.",
                "payee_reference",
            )
        stale = self._check_revision(payee, revision)
        if stale is not None:
            return stale
        if reason_code not in GRANT_REASONS:
            return self._error(
                "INVALID_REASON_CODE",
                f"reason_code {reason_code!r} is not accepted by grant_autopay_permission; "
                f"accepted values are {GRANT_REASONS}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or self._is_blank(reason_note):
            return self._error(
                "INVALID_REASON_NOTE", "reason_note must be a non-blank string.", "reason_note"
            )
        if payee.status != "ACTIVE":
            return self._error(
                "PAYEE_NOT_ACTIVE",
                f"Payee {payee.payee_reference} is {payee.status}; restore it before granting "
                "autopay.",
                "payee_reference",
            )
        if not isinstance(payee.contact_email, str) or self._is_blank(payee.contact_email):
            return self._error(
                "CONTACT_EMAIL_REQUIRED",
                f"Payee {payee.payee_reference} has no contact_email; an autopay confirmation "
                "needs a delivery address. Record one with update_payee_details first.",
                "contact_email",
            )
        if not isinstance(authorization_reference, str) or self._is_blank(
            authorization_reference
        ):
            return self._error(
                "INVALID_AUTHORIZATION_REFERENCE",
                "authorization_reference must be a non-blank string.",
                "authorization_reference",
            )
        existing = self._enrolled_permission(payee.payee_reference)
        if existing is not None:
            return self._error(
                "AUTOPAY_ALREADY_ENROLLED",
                f"Payee {payee.payee_reference} already has an enrolled autopay permission "
                f"{existing.permission_reference}; revoke it before granting another.",
                "payee_reference",
            )
        if not isinstance(effective_from, str):
            return self._error(
                "INVALID_EFFECTIVE_FROM",
                "effective_from must be a YYYY-MM-DD calendar date.",
                "effective_from",
            )
        try:
            parsed = date.fromisoformat(effective_from)
        except ValueError:
            return self._error(
                "INVALID_EFFECTIVE_FROM",
                "effective_from must be a YYYY-MM-DD calendar date.",
                "effective_from",
            )
        if parsed.isoformat() != effective_from:
            return self._error(
                "INVALID_EFFECTIVE_FROM",
                "effective_from must be a zero-padded YYYY-MM-DD calendar date.",
                "effective_from",
            )
        if parsed < self._local_date():
            return self._error(
                "EFFECTIVE_FROM_IN_PAST",
                f"effective_from {effective_from} is before today "
                f"{self._local_date().isoformat()} in America/Chicago.",
                "effective_from",
            )
        cap: Optional[float] = None
        if max_amount is not None:
            if not _is_number(max_amount):
                return self._error(
                    "INVALID_MAX_AMOUNT", "max_amount must be a number or null.", "max_amount"
                )
            try:
                decimals = Decimal(str(max_amount))
            except (InvalidOperation, ValueError):
                return self._error(
                    "INVALID_MAX_AMOUNT", "max_amount must be a number or null.", "max_amount"
                )
            if not decimals.is_finite():
                return self._error(
                    "INVALID_MAX_AMOUNT", "max_amount must be a finite number.", "max_amount"
                )
            if decimals <= 0:
                return self._error(
                    "INVALID_MAX_AMOUNT", "max_amount must be greater than zero.", "max_amount"
                )
            if decimals.as_tuple().exponent < -2:
                return self._error(
                    "INVALID_MAX_AMOUNT",
                    "max_amount must carry at most 2 decimal places of USD precision.",
                    "max_amount",
                )
            cap = float(decimals)

        backup = self.config.model_copy(deep=True)
        reference = self._alloc_ref("permission_seq", "AP")
        permission = AutopayPermission(
            permission_reference=reference,
            payee_reference=payee.payee_reference,
            status="ENROLLED",
            max_amount=cap,
            effective_from=effective_from,
            authorization_reference=authorization_reference,
            enrolled_at=self._now(),
        )
        self.config.autopay_permissions[reference] = permission
        payee.revision += 1
        payee.updated_at = self._now()
        revision_reference = self._append_revision(
            payee,
            "AUTOPAY_GRANTED",
            ["autopay_permission_reference", "max_amount", "effective_from"],
            {
                "autopay_permission_reference": None,
                "max_amount": None,
                "effective_from": None,
            },
            {
                "autopay_permission_reference": reference,
                "max_amount": None if cap is None else f"{cap:.2f}",
                "effective_from": effective_from,
            },
            reason_code,
            reason_note,
        )
        failure = self._finalize(backup)
        if failure is not None:
            return failure
        return {
            "permission": self._permission_view(self.config.autopay_permissions[reference]),
            "payee_revision": self.config.payees[payee.payee_reference].revision,
            "revision_reference": revision_reference,
        }

    @tool
    def revoke_autopay_permission(
        self,
        permission_reference: str,
        revision: int,
        revoke_reason_code: Literal[
            "AUTOPAY_HOUSEHOLD_REQUEST", "PAYEE_NO_LONGER_USED", "BILLER_CLOSED_ACCOUNT"
        ],
        revoke_note: Optional[str] = None,
    ) -> dict:
        """Ends an autopay authorization for future automatic payments and keeps it readable.

        Revocation cannot recall a payment already released downstream; the permission record,
        its authorization evidence and its revoked_at stay readable.

        Args:
            permission_reference: The ENROLLED permission to revoke, e.g. 'AP-00000001'.
            revision: The payee revision last read from get_payee.
            revoke_reason_code: AUTOPAY_HOUSEHOLD_REQUEST, PAYEE_NO_LONGER_USED or BILLER_CLOSED_ACCOUNT.
            revoke_note: Optional free-text detail recorded with the revocation.

        Returns:
            dict: the REVOKED 'permission' with revoked_at, plus payee_revision and
            revision_reference, or a refusal such as ALREADY_REVOKED or STALE_REVISION.
        """
        if not isinstance(permission_reference, str):
            return self._error(
                "PERMISSION_NOT_FOUND",
                f"No autopay permission exists with reference {permission_reference}.",
                "permission_reference",
            )
        permission = self.config.autopay_permissions.get(permission_reference)
        if permission is None:
            return self._error(
                "PERMISSION_NOT_FOUND",
                f"No autopay permission exists with reference {permission_reference}.",
                "permission_reference",
            )
        payee = self.config.payees.get(permission.payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {permission.payee_reference}.",
                "permission_reference",
            )
        stale = self._check_revision(payee, revision)
        if stale is not None:
            return stale
        if permission.status == "REVOKED":
            return self._error(
                "ALREADY_REVOKED",
                f"Permission {permission.permission_reference} was already revoked on "
                f"{self._render(permission.revoked_at)}.",
                "permission_reference",
            )
        if revoke_reason_code not in REVOKE_REASONS:
            return self._error(
                "INVALID_REASON_CODE",
                f"revoke_reason_code {revoke_reason_code!r} is not accepted by "
                f"revoke_autopay_permission; accepted values are {REVOKE_REASONS}.",
                "revoke_reason_code",
            )
        if revoke_note is not None and not isinstance(revoke_note, str):
            return self._error(
                "INVALID_ARGUMENT", "revoke_note must be a string or null.", "revoke_note"
            )
        note = revoke_note if (revoke_note is not None and revoke_note.strip() != "") else None

        backup = self.config.model_copy(deep=True)
        permission.status = "REVOKED"
        permission.revoked_at = self._now()
        permission.revoke_reason_code = revoke_reason_code
        permission.revoke_note = note
        payee.revision += 1
        payee.updated_at = self._now()
        revision_reference = self._append_revision(
            payee,
            "AUTOPAY_REVOKED",
            ["autopay_permission_status", "revoked_at"],
            {"autopay_permission_status": "ENROLLED", "revoked_at": None},
            {"autopay_permission_status": "REVOKED", "revoked_at": self._now()},
            revoke_reason_code,
            note,
        )
        failure = self._finalize(backup)
        if failure is not None:
            return failure
        return {
            "permission": self._permission_view(
                self.config.autopay_permissions[permission.permission_reference]
            ),
            "payee_revision": self.config.payees[payee.payee_reference].revision,
            "revision_reference": revision_reference,
        }

    @tool
    def archive_payee(
        self,
        payee_reference: str,
        revision: int,
        archive_reason_code: Literal[
            "PAYEE_NO_LONGER_USED", "BILLER_CLOSED_ACCOUNT", "DUPLICATE_PAYEE"
        ],
        archive_note: str,
    ) -> dict:
        """Retires a biller without deleting it, so references already cited keep resolving.

        Refused while an ENROLLED autopay permission exists; revoke it first. The archived payee
        stays readable and listable, and check_payee_reference reports it unusable for new bills.

        Args:
            payee_reference: The payee to archive, e.g. 'PY-00000001'.
            revision: The revision last read from get_payee.
            archive_reason_code: PAYEE_NO_LONGER_USED, BILLER_CLOSED_ACCOUNT or DUPLICATE_PAYEE.
            archive_note: Non-blank detail retained with the archive event.

        Returns:
            dict: the ARCHIVED payee under 'payee' with archived_at and archive reason, plus
            revision_reference, or a refusal such as AUTOPAY_ENROLLED or ALREADY_ARCHIVED.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {payee_reference}.",
                "payee_reference",
            )
        stale = self._check_revision(payee, revision)
        if stale is not None:
            return stale
        if payee.status == "ARCHIVED":
            return self._error(
                "ALREADY_ARCHIVED",
                f"Payee {payee.payee_reference} is already ARCHIVED.",
                "payee_reference",
            )
        if archive_reason_code not in ARCHIVE_REASONS:
            return self._error(
                "INVALID_REASON_CODE",
                f"archive_reason_code {archive_reason_code!r} is not accepted by archive_payee; "
                f"accepted values are {ARCHIVE_REASONS}.",
                "archive_reason_code",
            )
        if not isinstance(archive_note, str) or self._is_blank(archive_note):
            return self._error(
                "INVALID_ARCHIVE_NOTE",
                "archive_note must be a non-blank string.",
                "archive_note",
            )
        enrolled = self._enrolled_permission(payee.payee_reference)
        if enrolled is not None:
            return self._error(
                "AUTOPAY_ENROLLED",
                f"Payee {payee.payee_reference} has enrolled autopay permission "
                f"{enrolled.permission_reference}; revoke it before archiving.",
                "payee_reference",
            )

        backup = self.config.model_copy(deep=True)
        prior_status = payee.status
        prior_archived_at = payee.archived_at
        prior_reason = payee.archive_reason_code
        prior_note = payee.archive_note
        payee.status = "ARCHIVED"
        payee.archived_at = self._now()
        payee.archive_reason_code = archive_reason_code
        payee.archive_note = archive_note
        payee.revision += 1
        payee.updated_at = self._now()
        revision_reference = self._append_revision(
            payee,
            "ARCHIVED",
            ["status", "archived_at", "archive_reason_code", "archive_note"],
            {
                "status": prior_status,
                "archived_at": prior_archived_at,
                "archive_reason_code": prior_reason,
                "archive_note": prior_note,
            },
            {
                "status": "ARCHIVED",
                "archived_at": self._now(),
                "archive_reason_code": archive_reason_code,
                "archive_note": archive_note,
            },
            archive_reason_code,
            archive_note,
        )
        failure = self._finalize(backup)
        if failure is not None:
            return failure
        return {
            "payee": self._payee_view(self.config.payees[payee.payee_reference]),
            "revision_reference": revision_reference,
        }

    @tool
    def restore_payee(
        self,
        payee_reference: str,
        revision: int,
        reason_code: Literal["ARCHIVED_IN_ERROR"],
        reason_note: str,
    ) -> dict:
        """Reverses a mistaken archive, returning the same payee_reference to ACTIVE.

        The earlier archived_at and archive reason stay readable in the revision trail.

        Args:
            payee_reference: The archived payee to restore, e.g. 'PY-00000001'.
            revision: The revision last read from get_payee.
            reason_code: Must be ARCHIVED_IN_ERROR.
            reason_note: Non-blank explanation retained in the revision trail.

        Returns:
            dict: the ACTIVE payee under 'payee' plus revision_reference, or a refusal such as
            PAYEE_NOT_ARCHIVED or STALE_REVISION.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {payee_reference}.",
                "payee_reference",
            )
        stale = self._check_revision(payee, revision)
        if stale is not None:
            return stale
        if payee.status != "ARCHIVED":
            return self._error(
                "PAYEE_NOT_ARCHIVED",
                f"Payee {payee.payee_reference} is {payee.status} and cannot be restored.",
                "payee_reference",
            )
        if reason_code not in RESTORE_REASONS:
            return self._error(
                "INVALID_REASON_CODE",
                f"reason_code {reason_code!r} is not accepted by restore_payee; accepted values "
                f"are {RESTORE_REASONS}.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or self._is_blank(reason_note):
            return self._error(
                "INVALID_REASON_NOTE", "reason_note must be a non-blank string.", "reason_note"
            )

        backup = self.config.model_copy(deep=True)
        prior_status = payee.status
        payee.status = "ACTIVE"
        payee.revision += 1
        payee.updated_at = self._now()
        revision_reference = self._append_revision(
            payee,
            "RESTORED",
            ["status"],
            {"status": prior_status},
            {"status": "ACTIVE"},
            reason_code,
            reason_note,
        )
        failure = self._finalize(backup)
        if failure is not None:
            return failure
        return {
            "payee": self._payee_view(self.config.payees[payee.payee_reference]),
            "revision_reference": revision_reference,
        }

    @tool
    def list_payee_revisions(
        self,
        payee_reference: str,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Reads the append-only correction trail for one payee, oldest entry first.

        Args:
            payee_reference: The payee whose trail is read, e.g. 'PY-00000001'.
            page: Optional 1-based page number, default 1.
            per_page: Optional page size, default 25, maximum 100.

        Returns:
            dict: payee_reference, 'revisions' for the requested page with change_type,
            changed_fields, prior_values, new_values, reason and changed_at, plus page,
            per_page and total.
        """
        payee = self._require_payee(payee_reference)
        if payee is None:
            return self._error(
                "PAYEE_NOT_FOUND",
                f"No payee exists with reference {payee_reference}.",
                "payee_reference",
            )
        if page is None:
            resolved_page = 1
        elif _is_int(page) and page >= 1:
            resolved_page = page
        else:
            return self._error("INVALID_ARGUMENT", "page must be an integer of at least 1.", "page")
        if per_page is None:
            resolved_per_page = 25
        elif _is_int(per_page) and 1 <= per_page <= 100:
            resolved_per_page = per_page
        else:
            return self._error(
                "INVALID_ARGUMENT", "per_page must be an integer from 1 to 100.", "per_page"
            )

        rows = [
            self.config.payee_revisions[ref]
            for ref in sorted(self.config.payee_revisions)
            if self.config.payee_revisions[ref].payee_reference == payee.payee_reference
        ]
        rows.sort(key=lambda r: (r.payee_revision, r.revision_reference))
        total = len(rows)
        start = (resolved_page - 1) * resolved_per_page
        window = rows[start : start + resolved_per_page]
        return {
            "payee_reference": payee.payee_reference,
            "revisions": [self._revision_view(entry) for entry in window],
            "page": resolved_page,
            "per_page": resolved_per_page,
            "total": total,
        }


TOOL_CLASS = PayeeBook

