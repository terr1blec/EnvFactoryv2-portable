"""VaultIdentity - identity verification console of Harborline Bank's BankAuthVault sandbox.

Owns the customer-on-file index, the purpose/strength policy slice, the append-only
verification attempt history, the short-lived verification references handed to the
authorization desk, and VaultIdentity's own outbox copy of the VerificationRecorded
receipt it publishes. It never grants authority, releases a lock or moves money.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


AUTHORING_POLICY = {
    "seed": [
        "/subjects",
        "/case_index",
        "/purpose_policies",
        "/strength_policies",
        "/attempts",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/attempt_seq",
        "/receipt_seq",
        "/verifications",
        "/receipts",
    ],
    "collections": {
        "/attempts": {"key": "attempt_id", "counter": "/attempt_seq"},
        "/receipts": {"key": "receipt_id", "counter": "/receipt_seq"},
    },
}

DEFAULT_CURRENT_TIME = "2026-07-20T14:00:00+00:00"

PURPOSES = ("DisputeReview", "BalanceReview")
STRENGTHS = ("Standard", "Enhanced")
METHODS = ("OneTimeCode", "GovernmentIdDocument", "SelfieLivenessMatch")
RESULTS = ("Verified", "Failed")
ORDERS = ("newest_first", "oldest_first")

FAILURE_BY_METHOD = {
    "OneTimeCode": "OneTimeCodeNotConfirmed",
    "GovernmentIdDocument": "DocumentUnreadable",
    "SelfieLivenessMatch": "SelfieMatchFailed",
}

BASE36_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

ACCOUNT_ENDING_PATTERN = re.compile(r"^\d{4}$")


class EvidenceEntry(BaseModel):
    method: Literal["OneTimeCode", "GovernmentIdDocument", "SelfieLivenessMatch"] = Field(
        description="Evidence method evaluated: OneTimeCode, GovernmentIdDocument or SelfieLivenessMatch."
    )
    outcome: Literal["Passed", "Failed"] = Field(
        description="Outcome of that evidence step."
    )
    detail: Optional[str] = Field(
        default=None,
        description="Optional operator detail retained verbatim, e.g. 'one-time code not confirmed'.",
    )


class IdentitySubject(BaseModel):
    customer_reference: str = Field(description="Bank customer key used for matching, e.g. CUS-482913.")
    legal_name: str = Field(description="Customer legal name on file.")
    account_endings: List[str] = Field(
        description="Last-four-digit strings of every account on file for this customer."
    )


class CaseIdentityIndex(BaseModel):
    case_reference: str = Field(description="Servicing case identifier, e.g. CB-2026-0714-08.")
    customer_reference: str = Field(description="Customer the case belongs to.")
    account_ending: str = Field(description="Subject account ending of the case.")
    requested_purpose: Literal["DisputeReview", "BalanceReview"] = Field(
        description="Purpose the case was opened for; displayed for context only."
    )


class PurposePolicy(BaseModel):
    purpose: Literal["DisputeReview", "BalanceReview"] = Field(description="Closed-set purpose code.")
    required_strength: Literal["Standard", "Enhanced"] = Field(
        description="Minimum verification strength this purpose demands."
    )
    verification_ttl_minutes: int = Field(
        ge=1, description="Minutes from issued_at to expires_at for a reference of this purpose."
    )


class StrengthPolicy(BaseModel):
    strength: Literal["Standard", "Enhanced"] = Field(description="Closed-set strength code.")
    rank: int = Field(ge=1, description="Ordering used for sufficiency; a higher rank satisfies a lower requirement.")
    required_methods: List[Literal["OneTimeCode", "GovernmentIdDocument", "SelfieLivenessMatch"]] = Field(
        description="Evidence methods that must all be Passed to achieve this strength."
    )


class VerificationAttempt(BaseModel):
    attempt_id: str = Field(description="Stable attempt identifier, format att_YYYYMMDD_NNNNNN.")
    case_reference: str = Field(description="Servicing case supplied by the operator.")
    customer_reference: str = Field(description="Customer key validated against the account on file.")
    account_ending: str = Field(description="Last four digits of the account the attempt was bound to.")
    purpose: Literal["DisputeReview", "BalanceReview"] = Field(description="Purpose verified for.")
    requested_strength: Literal["Standard", "Enhanced"] = Field(description="Strength the analyst asked for.")
    evidence: List[EvidenceEntry] = Field(description="Ordered evidence entries exactly as submitted.")
    achieved_strength: Optional[Literal["Standard", "Enhanced"]] = Field(
        default=None, description="Highest strength whose full required method set passed, or null."
    )
    result: Literal["Verified", "Failed"] = Field(description="Verified when the achieved strength meets the request.")
    failure_reason: Optional[
        Literal[
            "OneTimeCodeNotConfirmed",
            "DocumentUnreadable",
            "SelfieMatchFailed",
            "EvidenceDoesNotSupportRequestedStrength",
        ]
    ] = Field(default=None, description="Null on Verified; otherwise the recorded evidence failure.")
    occurred_at: str = Field(description="Server clock time in UTC with Z, never operator-supplied.")
    recorded_by: str = Field(description="Signed-in console operator, always Priya Raman in this sandbox.")
    verification_id: Optional[str] = Field(default=None, description="Reference issued by a Verified attempt, or null.")
    supersedes_attempt_id: Optional[str] = Field(
        default=None, description="On a Verified attempt, the most recent earlier Failed attempt for the same triple."
    )


class VerificationReference(BaseModel):
    verification_id: str = Field(description="Opaque reference carried to VaultGrants, format vid_YYYYMMDD_XXXXXXXX.")
    case_reference: str = Field(description="Servicing case the reference is recorded against.")
    customer_reference: str = Field(description="The one customer the reference proves.")
    account_ending: str = Field(description="The one account ending the reference is bound to.")
    purpose: Literal["DisputeReview", "BalanceReview"] = Field(description="The one purpose the reference is bound to.")
    achieved_strength: Literal["Standard", "Enhanced"] = Field(description="Strength actually evidenced.")
    evidence_methods: List[str] = Field(description="Methods that produced the pass.")
    issued_at: str = Field(description="UTC timestamp of the passing attempt.")
    expires_at: str = Field(description="issued_at plus the purpose policy TTL, in UTC.")
    issuing_attempt_id: str = Field(description="Attempt that produced the reference.")
    superseded_attempt_id: Optional[str] = Field(
        default=None, description="Earlier Failed attempt this pass followed, or null."
    )


class VerificationReceiptOutbox(BaseModel):
    receipt_id: str = Field(description="Outbox identifier, format rcpt_YYYYMMDD_NNNNNN.")
    kind: Literal["VerificationRecorded"] = Field(description="Always VerificationRecorded.")
    case_reference: str = Field(description="Shared case reference the receipt is filed under.")
    account_ending: str = Field(description="Shared account reference the receipt is filed under.")
    purpose: Literal["DisputeReview", "BalanceReview"] = Field(description="Purpose of the verification recorded.")
    verification_id: str = Field(description="Reference this receipt announces to VaultReceipts.")
    posted_at: str = Field(description="UTC time the receipt was produced, equal to the reference issued_at.")


def _default_subjects() -> Dict[str, IdentitySubject]:
    return {
        "CUS-482913": IdentitySubject(
            customer_reference="CUS-482913",
            legal_name="Rowan Ellery",
            account_endings=["4471"],
        ),
        "CUS-771206": IdentitySubject(
            customer_reference="CUS-771206",
            legal_name="Devon Ellery",
            account_endings=["8902"],
        ),
    }


def _default_case_index() -> Dict[str, CaseIdentityIndex]:
    return {
        "CB-2026-0714-08": CaseIdentityIndex(
            case_reference="CB-2026-0714-08",
            customer_reference="CUS-482913",
            account_ending="4471",
            requested_purpose="DisputeReview",
        )
    }


def _default_purpose_policies() -> Dict[str, PurposePolicy]:
    return {
        "DisputeReview": PurposePolicy(
            purpose="DisputeReview", required_strength="Enhanced", verification_ttl_minutes=60
        ),
        "BalanceReview": PurposePolicy(
            purpose="BalanceReview", required_strength="Standard", verification_ttl_minutes=30
        ),
    }


def _default_strength_policies() -> Dict[str, StrengthPolicy]:
    return {
        "Standard": StrengthPolicy(strength="Standard", rank=1, required_methods=["OneTimeCode"]),
        "Enhanced": StrengthPolicy(
            strength="Enhanced",
            rank=2,
            required_methods=["GovernmentIdDocument", "SelfieLivenessMatch"],
        ),
    }


def _default_attempts() -> Dict[str, VerificationAttempt]:
    return {
        "att_20260718_000001": VerificationAttempt(
            attempt_id="att_20260718_000001",
            case_reference="CB-2026-0714-08",
            customer_reference="CUS-482913",
            account_ending="4471",
            purpose="DisputeReview",
            requested_strength="Standard",
            evidence=[
                EvidenceEntry(
                    method="OneTimeCode",
                    outcome="Failed",
                    detail="one-time code not confirmed",
                )
            ],
            achieved_strength=None,
            result="Failed",
            failure_reason="OneTimeCodeNotConfirmed",
            occurred_at="2026-07-18T15:20:00Z",
            recorded_by="Priya Raman",
            verification_id=None,
            supersedes_attempt_id=None,
        )
    }


class VaultIdentityState(BaseModel):
    current_time: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Deterministic sandbox clock, ISO-8601 UTC; only an explicit operator advance moves it.",
    )
    subjects: Dict[str, IdentitySubject] = Field(
        default_factory=_default_subjects, description="Read-only customer-on-file index keyed by customer reference."
    )
    case_index: Dict[str, CaseIdentityIndex] = Field(
        default_factory=_default_case_index, description="Read-only case identity index keyed by case reference."
    )
    purpose_policies: Dict[str, PurposePolicy] = Field(
        default_factory=_default_purpose_policies, description="Purpose policy slice keyed by purpose."
    )
    strength_policies: Dict[str, StrengthPolicy] = Field(
        default_factory=_default_strength_policies, description="Ordered strength catalogue keyed by strength."
    )
    attempts: Dict[str, VerificationAttempt] = Field(
        default_factory=_default_attempts, description="Append-only verification attempt history keyed by attempt id."
    )
    verifications: Dict[str, VerificationReference] = Field(
        default_factory=dict, description="Issued verification references keyed by verification id."
    )
    receipts: Dict[str, VerificationReceiptOutbox] = Field(
        default_factory=dict, description="Outbox copies of published VerificationRecorded receipts."
    )
    attempt_seq: int = Field(default=1, ge=0, description="Last attempt id number issued.")
    receipt_seq: int = Field(default=0, ge=0, description="Last outbox receipt number issued.")


DATABASE_SCHEMA = [
    EvidenceEntry,
    IdentitySubject,
    CaseIdentityIndex,
    PurposePolicy,
    StrengthPolicy,
    VerificationAttempt,
    VerificationReference,
    VerificationReceiptOutbox,
    VaultIdentityState,
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (links, append-only history, receipts)."""
    before_attempts = before.get("attempts", {}) or {}
    before_verifications = before.get("verifications", {}) or {}
    attempts = after.get("attempts", {}) or {}
    subjects = after.get("subjects", {}) or {}
    case_index = after.get("case_index", {}) or {}
    purposes = after.get("purpose_policies", {}) or {}
    verifications = after.get("verifications", {}) or {}
    receipts = after.get("receipts", {}) or {}

    owner: Dict[str, str] = {}
    for key, subject in subjects.items():
        if subject.get("customer_reference") != key:
            raise ValueError(
                f"subject {key}.customer_reference must equal the row key {key}; "
                f"got {subject.get('customer_reference')}"
            )
        for ending in subject.get("account_endings", []):
            if ending in owner and owner[ending] != key:
                raise ValueError(
                    f"subject {key}.account_endings lists account ending {ending}, which already belongs to "
                    f"{owner[ending]}; each account ending belongs to exactly one customer key"
                )
            owner[ending] = key

    for key, case in case_index.items():
        if case.get("case_reference") != key:
            raise ValueError(f"case {key}.case_reference must equal the row key {key}")
        subject = subjects.get(case.get("customer_reference"))
        if subject is None:
            raise ValueError(
                f"case {key}.customer_reference {case.get('customer_reference')} is not on file; "
                f"accepted values are {sorted(subjects)}"
            )
        if case.get("account_ending") not in subject.get("account_endings", []):
            raise ValueError(
                f"case {key}.account_ending {case.get('account_ending')} is not an account of "
                f"{case.get('customer_reference')}; accepted values are {list(subject.get('account_endings', []))}"
            )
        if case.get("requested_purpose") not in purposes:
            raise ValueError(
                f"case {key}.requested_purpose {case.get('requested_purpose')} is not a known purpose; "
                f"accepted values are {sorted(purposes)}"
            )

    for attempt_id, attempt in attempts.items():
        if attempt_id in before_attempts and before_attempts[attempt_id] != attempt:
            raise ValueError(f"attempt {attempt_id} is append-only; its recorded fields cannot change")
        if attempt.get("attempt_id") != attempt_id:
            raise ValueError(f"attempt {attempt_id}.attempt_id must equal the row key {attempt_id}")
        subject = subjects.get(attempt.get("customer_reference"))
        if subject is None or attempt.get("account_ending") not in subject.get("account_endings", []):
            raise ValueError(
                f"attempt {attempt_id}.account_ending {attempt.get('account_ending')} is not on file for "
                f"customer {attempt.get('customer_reference')}"
            )
        case = case_index.get(attempt.get("case_reference"))
        if case is not None and (
            case.get("customer_reference") != attempt.get("customer_reference")
            or case.get("account_ending") != attempt.get("account_ending")
        ):
            raise ValueError(
                f"attempt {attempt_id}.account_ending {attempt.get('account_ending')} does not match case "
                f"{attempt.get('case_reference')}, which belongs to {case.get('customer_reference')} "
                f"account ending {case.get('account_ending')}"
            )
        if attempt.get("purpose") not in purposes:
            raise ValueError(
                f"attempt {attempt_id}.purpose {attempt.get('purpose')} is not a known purpose; "
                f"accepted values are {sorted(purposes)}"
            )
        verification_id = attempt.get("verification_id")
        if verification_id:
            reference = verifications.get(verification_id)
            if reference is None:
                raise ValueError(
                    f"attempt {attempt_id}.verification_id {verification_id} has no verification record"
                )
            if reference.get("issuing_attempt_id") != attempt_id:
                raise ValueError(
                    f"verification {verification_id}.issuing_attempt_id must be {attempt_id}; "
                    f"got {reference.get('issuing_attempt_id')}"
                )
        elif attempt.get("result") == "Verified":
            raise ValueError(
                f"attempt {attempt_id}.verification_id must name the reference issued by a Verified attempt"
            )

    for verification_id, reference in verifications.items():
        if verification_id in before_verifications and before_verifications[verification_id] != reference:
            raise ValueError(f"verification {verification_id} is immutable once issued")
        if reference.get("verification_id") != verification_id:
            raise ValueError(f"verification {verification_id}.verification_id must equal the row key")
        issuing = attempts.get(reference.get("issuing_attempt_id"))
        if issuing is None or issuing.get("result") != "Verified":
            raise ValueError(
                f"verification {verification_id}.issuing_attempt_id {reference.get('issuing_attempt_id')} "
                f"must be a Verified attempt"
            )
        matching = [
            receipt
            for receipt in receipts.values()
            if receipt.get("verification_id") == verification_id
            and receipt.get("kind") == "VerificationRecorded"
        ]
        if len(matching) != 1:
            raise ValueError(
                f"verification {verification_id} needs exactly one VerificationRecorded outbox receipt; "
                f"found {len(matching)}"
            )

    for receipt_id, receipt in receipts.items():
        if receipt.get("kind") != "VerificationRecorded":
            raise ValueError(
                f"receipt {receipt_id}.kind {receipt.get('kind')} is not owned here; "
                f"accepted value is VerificationRecorded"
            )
        reference = verifications.get(receipt.get("verification_id"))
        if reference is None:
            raise ValueError(
                f"receipt {receipt_id}.verification_id {receipt.get('verification_id')} has no verification record"
            )
        if receipt.get("posted_at") != reference.get("issued_at"):
            raise ValueError(
                f"receipt {receipt_id}.posted_at must equal verification {reference.get('verification_id')} "
                f"issued_at {reference.get('issued_at')}"
            )
        for shared in ("case_reference", "account_ending", "purpose"):
            if receipt.get(shared) != reference.get(shared):
                raise ValueError(
                    f"receipt {receipt_id}.{shared} must equal verification "
                    f"{reference.get('verification_id')} {shared} {reference.get(shared)}"
                )


def _parse_ts(value: str) -> datetime:
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_ts(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _scramble(number: int) -> str:
    value = (number * 2654435761 + 1013904223) % (36 ** 8)
    digits: List[str] = []
    for _ in range(8):
        value, remainder = divmod(value, 36)
        digits.append(BASE36_ALPHABET[remainder])
    return "".join(reversed(digits))


def _purpose_sort(purpose: str) -> int:
    return PURPOSES.index(purpose) if purpose in PURPOSES else len(PURPOSES)


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


class VaultIdentity:
    """Identity verification console for Harborline Bank's temporary-authorization sandbox."""

    def __init__(self, config: dict):
        self.config = VaultIdentityState(**config)

    # -- internal helpers -------------------------------------------------

    def _now(self) -> datetime:
        try:
            return _parse_ts(self.config.current_time)
        except (TypeError, ValueError):
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)

    def _receipt_view(self, receipt: VerificationReceiptOutbox) -> dict:
        return {
            "receipt_id": receipt.receipt_id,
            "kind": receipt.kind,
            "case_reference": receipt.case_reference,
            "account_ending": receipt.account_ending,
            "purpose": receipt.purpose,
            "verification_id": receipt.verification_id,
            "posted_at": receipt.posted_at,
        }

    def _receipt_for(self, verification_id: str) -> Optional[dict]:
        matches = [
            receipt
            for receipt in self.config.receipts.values()
            if receipt.verification_id == verification_id
        ]
        if not matches:
            return None
        matches.sort(key=lambda receipt: receipt.receipt_id)
        return self._receipt_view(matches[0])

    def _attempt_view(self, attempt: VerificationAttempt) -> dict:
        return {
            "attempt_id": attempt.attempt_id,
            "case_reference": attempt.case_reference,
            "customer_reference": attempt.customer_reference,
            "account_ending": attempt.account_ending,
            "purpose": attempt.purpose,
            "requested_strength": attempt.requested_strength,
            "achieved_strength": attempt.achieved_strength,
            "result": attempt.result,
            "failure_reason": attempt.failure_reason,
            "evidence": [
                {"method": entry.method, "outcome": entry.outcome, "detail": entry.detail}
                for entry in attempt.evidence
            ],
            "occurred_at": attempt.occurred_at,
            "recorded_by": attempt.recorded_by,
            "verification_id": attempt.verification_id,
            "supersedes_attempt_id": attempt.supersedes_attempt_id,
        }

    def _verification_view(self, reference: VerificationReference) -> dict:
        now = self._now()
        expires = _parse_ts(reference.expires_at)
        usable = now < expires
        seconds_remaining = int((expires - now).total_seconds()) if usable else 0
        subject = self.config.subjects.get(reference.customer_reference)
        return {
            "verification_id": reference.verification_id,
            "case_reference": reference.case_reference,
            "customer_reference": reference.customer_reference,
            "customer_name": subject.legal_name if subject is not None else None,
            "account_ending": reference.account_ending,
            "purpose": reference.purpose,
            "achieved_strength": reference.achieved_strength,
            "evidence_methods": list(reference.evidence_methods),
            "issued_at": reference.issued_at,
            "expires_at": reference.expires_at,
            "status": "Usable" if usable else "Expired",
            "usable": usable,
            "seconds_remaining": seconds_remaining,
            "issuing_attempt_id": reference.issuing_attempt_id,
            "superseded_attempt_id": reference.superseded_attempt_id,
            "receipt": self._receipt_for(reference.verification_id),
        }

    def _allocate_attempt_id(self, date_part: str) -> Tuple[str, int]:
        seq = self.config.attempt_seq
        while True:
            seq += 1
            candidate = f"att_{date_part}_{seq:06d}"
            if candidate not in self.config.attempts:
                return candidate, seq

    def _allocate_verification_id(self, date_part: str, number: int) -> str:
        candidate_number = number
        while True:
            candidate = f"vid_{date_part}_{_scramble(candidate_number)}"
            if candidate not in self.config.verifications:
                return candidate
            candidate_number += 1

    def _allocate_receipt_id(self, date_part: str) -> Tuple[str, int]:
        seq = self.config.receipt_seq
        while True:
            seq += 1
            candidate = f"rcpt_{date_part}_{seq:06d}"
            if candidate not in self.config.receipts:
                return candidate, seq

    def _strength_rank(self, strength: str) -> int:
        policy = self.config.strength_policies.get(strength)
        if policy is None:
            return 0
        return policy.rank

    # -- public tools -----------------------------------------------------

    @tool
    def get_purpose_policy(self) -> dict:
        """List the legal purpose/strength pairs and the validity window each yields.

        Discovery read with no side effects and no clock dependency: call it before an attempt so
        the case, purpose and strength are legal rather than learned from a refusal.

        Returns:
            A dict with `purposes` (purpose, required_strength, verification_ttl_minutes), `strengths`
            ordered weakest first (strength, rank, required_methods) and the flat `methods` catalogue.
        """
        purposes = sorted(
            self.config.purpose_policies.values(),
            key=lambda policy: (_purpose_sort(policy.purpose), policy.purpose),
        )
        strengths = sorted(
            self.config.strength_policies.values(),
            key=lambda policy: (policy.rank, policy.strength),
        )
        methods: List[str] = []
        for policy in strengths:
            for method in policy.required_methods:
                if method not in methods:
                    methods.append(method)
        return {
            "purposes": [
                {
                    "purpose": policy.purpose,
                    "required_strength": policy.required_strength,
                    "verification_ttl_minutes": policy.verification_ttl_minutes,
                }
                for policy in purposes
            ],
            "strengths": [
                {
                    "strength": policy.strength,
                    "rank": policy.rank,
                    "required_methods": list(policy.required_methods),
                }
                for policy in strengths
            ],
            "methods": methods,
        }

    @tool
    def attempt_verification(
        self,
        case_reference: str,
        customer_reference: str,
        account_ending: str,
        purpose: Literal["DisputeReview", "BalanceReview"],
        requested_strength: Literal["Standard", "Enhanced"],
        evidence: List[Dict[str, str]],
    ) -> dict:
        """Record one evaluated verification attempt and, on a clean pass, issue the short-lived reference.

        A passing attempt appends exactly one Verified attempt, one immutable verification reference
        and one VerificationRecorded outbox entry at the sandbox clock instant. An evidence failure
        appends exactly one Failed attempt with no reference and no receipt. A refusal (strength below
        the purpose policy, unknown case, customer/account/case mismatch, malformed evidence, or a
        still-usable reference for the same case, account and purpose) writes nothing at all.

        Args:
            case_reference: Servicing case, e.g. "CB-2026-0714-08"; it must belong to the supplied customer and account.
            customer_reference: Customer key on file, e.g. "CUS-482913".
            account_ending: Last four digits of the subject account, e.g. "4471"; the reference binds exactly this account.
            purpose: "DisputeReview" or "BalanceReview"; see get_purpose_policy for its required strength and validity window.
            requested_strength: "Standard" or "Enhanced"; must meet or exceed the purpose's required strength.
            evidence: Ordered objects with method ("OneTimeCode", "GovernmentIdDocument" or "SelfieLivenessMatch"),
                outcome ("Passed" or "Failed") and an optional detail string; a method may appear only once.

        Returns:
            On a pass, {"attempt", "verification"} where verification carries verification_id, the binding,
            achieved_strength, issued_at, expires_at, clock-evaluated status and the outbox receipt to hand to
            VaultGrants. On an evidence failure, the Failed attempt with verification null; refusals return
            {"error": {"code", "message", "field"}} with no write.
        """
        for field_name, value in (
            ("case_reference", case_reference),
            ("customer_reference", customer_reference),
            ("account_ending", account_ending),
            ("purpose", purpose),
            ("requested_strength", requested_strength),
        ):
            if not isinstance(value, str):
                return _refusal("invalid_argument", f"{field_name} must be a string", field_name)

        if purpose not in self.config.purpose_policies:
            return _refusal(
                "unknown_purpose",
                f"purpose {purpose} is not in the purpose catalogue; accepted values are "
                f"{', '.join(sorted(self.config.purpose_policies))}",
                "purpose",
            )
        if requested_strength not in self.config.strength_policies:
            return _refusal(
                "invalid_strength",
                f"requested_strength {requested_strength} is not in the strength catalogue; accepted values "
                f"are {', '.join(sorted(self.config.strength_policies))}",
                "requested_strength",
            )

        if not isinstance(evidence, list):
            return _refusal("invalid_evidence", "evidence must be an array of evidence objects", "evidence")
        if not evidence:
            return _refusal("invalid_evidence", "evidence must contain at least one entry", "evidence")
        parsed_evidence: List[EvidenceEntry] = []
        seen_methods: List[str] = []
        for index, item in enumerate(evidence):
            if not isinstance(item, dict):
                return _refusal(
                    "invalid_evidence",
                    f"evidence[{index}] must be an object with method, outcome and optional detail",
                    "evidence",
                )
            method = item.get("method")
            outcome = item.get("outcome")
            detail = item.get("detail", None)
            if not isinstance(method, str) or method not in METHODS:
                return _refusal(
                    "invalid_evidence",
                    f"evidence[{index}].method must be one of {', '.join(METHODS)}",
                    "evidence",
                )
            if not isinstance(outcome, str) or outcome not in ("Passed", "Failed"):
                return _refusal(
                    "invalid_evidence",
                    f"evidence[{index}].outcome must be Passed or Failed",
                    "evidence",
                )
            if detail is not None and not isinstance(detail, str):
                return _refusal(
                    "invalid_evidence",
                    f"evidence[{index}].detail must be a string when supplied",
                    "evidence",
                )
            if method in seen_methods:
                return _refusal(
                    "invalid_evidence",
                    f"evidence[{index}].method {method} appears more than once; each method may appear once",
                    "evidence",
                )
            seen_methods.append(method)
            parsed_evidence.append(EvidenceEntry(method=method, outcome=outcome, detail=detail))

        case = self.config.case_index.get(case_reference)
        if case is None:
            return _refusal(
                "unknown_case",
                f"no servicing case is indexed as {case_reference}; accepted cases are "
                f"{', '.join(sorted(self.config.case_index))}",
                "case_reference",
            )
        subject = self.config.subjects.get(customer_reference)
        if subject is None or account_ending not in subject.account_endings:
            return _refusal(
                "customer_account_mismatch",
                f"customer {customer_reference} has no account ending {account_ending} on file",
                "account_ending",
            )
        if case.customer_reference != customer_reference or case.account_ending != account_ending:
            return _refusal(
                "case_subject_mismatch",
                f"case {case_reference} belongs to customer {case.customer_reference} account ending "
                f"{case.account_ending}, not {customer_reference} account ending {account_ending}",
                "case_reference",
            )

        policy = self.config.purpose_policies[purpose]
        requested_rank = self._strength_rank(requested_strength)
        if requested_rank < self._strength_rank(policy.required_strength):
            return _refusal(
                "strength_below_policy",
                f"purpose {purpose} requires {policy.required_strength}; {requested_strength} was requested",
                "requested_strength",
            )

        now = self._now()
        for existing_id in sorted(self.config.verifications):
            existing = self.config.verifications[existing_id]
            if (
                existing.case_reference == case_reference
                and existing.account_ending == account_ending
                and existing.purpose == purpose
                and now < _parse_ts(existing.expires_at)
            ):
                return _refusal(
                    "verification_already_active",
                    f"verification {existing_id} for case {case_reference} account ending {account_ending} purpose "
                    f"{purpose} is still usable until {existing.expires_at}; reuse it instead of verifying again",
                    "purpose",
                )

        passed_methods = [entry.method for entry in parsed_evidence if entry.outcome == "Passed"]
        achieved_strength: Optional[str] = None
        achieved_rank = 0
        for strength_policy in sorted(
            self.config.strength_policies.values(), key=lambda item: (item.rank, item.strength)
        ):
            if not strength_policy.required_methods:
                continue
            if all(method in passed_methods for method in strength_policy.required_methods):
                if strength_policy.rank >= achieved_rank:
                    achieved_rank = strength_policy.rank
                    achieved_strength = strength_policy.strength

        verified = achieved_strength is not None and achieved_rank >= requested_rank
        failure_reason: Optional[str] = None
        if not verified:
            failure_reason = "EvidenceDoesNotSupportRequestedStrength"
            for method in self.config.strength_policies[requested_strength].required_methods:
                entry = next(
                    (candidate for candidate in parsed_evidence if candidate.method == method), None
                )
                if entry is not None and entry.outcome == "Failed":
                    failure_reason = FAILURE_BY_METHOD[method]
                    break

        date_part = now.strftime("%Y%m%d")
        occurred_at = _fmt_ts(now)
        attempt_id, attempt_seq = self._allocate_attempt_id(date_part)

        superseded_id: Optional[str] = None
        if verified:
            earlier = [
                attempt
                for attempt in self.config.attempts.values()
                if attempt.case_reference == case_reference
                and attempt.account_ending == account_ending
                and attempt.purpose == purpose
                and attempt.result == "Failed"
            ]
            if earlier:
                earlier.sort(key=lambda attempt: (attempt.occurred_at, attempt.attempt_id))
                superseded_id = earlier[-1].attempt_id

        verification_id: Optional[str] = None
        reference: Optional[VerificationReference] = None
        receipt: Optional[VerificationReceiptOutbox] = None
        if verified:
            verification_id = self._allocate_verification_id(date_part, attempt_seq)
            evidence_methods = list(self.config.strength_policies[achieved_strength].required_methods)
            expires_at = _fmt_ts(now + timedelta(minutes=policy.verification_ttl_minutes))
            reference = VerificationReference(
                verification_id=verification_id,
                case_reference=case_reference,
                customer_reference=customer_reference,
                account_ending=account_ending,
                purpose=purpose,
                achieved_strength=achieved_strength,
                evidence_methods=evidence_methods,
                issued_at=occurred_at,
                expires_at=expires_at,
                issuing_attempt_id=attempt_id,
                superseded_attempt_id=superseded_id,
            )
            receipt_id, receipt_seq = self._allocate_receipt_id(date_part)
            receipt = VerificationReceiptOutbox(
                receipt_id=receipt_id,
                kind="VerificationRecorded",
                case_reference=case_reference,
                account_ending=account_ending,
                purpose=purpose,
                verification_id=verification_id,
                posted_at=occurred_at,
            )

        attempt = VerificationAttempt(
            attempt_id=attempt_id,
            case_reference=case_reference,
            customer_reference=customer_reference,
            account_ending=account_ending,
            purpose=purpose,
            requested_strength=requested_strength,
            evidence=parsed_evidence,
            achieved_strength=achieved_strength,
            result="Verified" if verified else "Failed",
            failure_reason=failure_reason,
            occurred_at=occurred_at,
            recorded_by="Priya Raman",
            verification_id=verification_id,
            supersedes_attempt_id=superseded_id,
        )

        self.config.attempts[attempt_id] = attempt
        self.config.attempt_seq = attempt_seq
        if reference is not None and receipt is not None:
            self.config.verifications[reference.verification_id] = reference
            self.config.receipts[receipt.receipt_id] = receipt
            self.config.receipt_seq = receipt_seq

        return {
            "attempt": self._attempt_view(attempt),
            "verification": self._verification_view(reference) if reference is not None else None,
        }

    @tool
    def get_verification(self, verification_id: str) -> dict:
        """Read one issued verification reference with its binding and clock-evaluated usability.

        Pure read: it never extends, consumes or mutates a reference, and it is always available
        regardless of any peer member's lock state.

        Args:
            verification_id: Reference to read, e.g. "vid_20260720_XXXXXXXX", from an attempt response
                or from list_verification_attempts.

        Returns:
            The reference with customer_name, the one customer/account/purpose/strength binding, issued_at,
            expires_at, status Usable or Expired, usable, seconds_remaining (0 once expired) and the outbox
            VerificationRecorded receipt. An unknown id returns an error envelope with code verification_not_found.
        """
        if not isinstance(verification_id, str):
            return _refusal("invalid_argument", "verification_id must be a string", "verification_id")
        reference = self.config.verifications.get(verification_id)
        if reference is None:
            return _refusal(
                "verification_not_found",
                f"no verification reference exists with id {verification_id}",
                "verification_id",
            )
        return self._verification_view(reference)

    @tool
    def list_verification_attempts(
        self,
        case_reference: Optional[str] = None,
        customer_reference: Optional[str] = None,
        account_ending: Optional[str] = None,
        purpose: Optional[Literal["DisputeReview", "BalanceReview"]] = None,
        result: Optional[Literal["Verified", "Failed"]] = None,
        order: Literal["newest_first", "oldest_first"] = "newest_first",
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List recorded verification attempts, including failures, newest first by default.

        Pure read over the append-only history, so the 2026-07-18 failed Standard attempt stays visible
        after a later Enhanced pass. Every supplied filter is ANDed.

        Args:
            case_reference: Restrict to one servicing case, e.g. "CB-2026-0714-08".
            customer_reference: Restrict to one customer key, e.g. "CUS-482913".
            account_ending: Restrict to one account ending, exactly four digits, e.g. "4471".
            purpose: Restrict to "DisputeReview" or "BalanceReview".
            result: Restrict to "Verified" or "Failed".
            order: "newest_first" (default) or "oldest_first", by occurred_at.
            limit: Page size, 1-200; default 50.
            offset: Rows to skip, 0 or more; default 0.

        Returns:
            {"attempts", "total_count", "limit", "offset", "order"}; total_count is the full match count
            before paging and each row carries the attempt record plus the verification_id it issued, if any.
            Invalid filters or pagination return an error envelope and nothing is read or written.
        """
        for field_name, value in (
            ("case_reference", case_reference),
            ("customer_reference", customer_reference),
            ("account_ending", account_ending),
        ):
            if value is not None and not isinstance(value, str):
                return _refusal("invalid_filter", f"{field_name} must be a string", field_name)
        if account_ending is not None and ACCOUNT_ENDING_PATTERN.fullmatch(account_ending) is None:
            return _refusal(
                "invalid_filter",
                "account_ending must be exactly four digits",
                "account_ending",
            )
        if purpose is not None and (not isinstance(purpose, str) or purpose not in PURPOSES):
            return _refusal(
                "invalid_filter", f"purpose must be one of {', '.join(PURPOSES)}", "purpose"
            )
        if result is not None and (not isinstance(result, str) or result not in RESULTS):
            return _refusal("invalid_filter", "result must be Verified or Failed", "result")
        if not isinstance(order, str) or order not in ORDERS:
            return _refusal("invalid_filter", f"order must be one of {', '.join(ORDERS)}", "order")
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _refusal("invalid_pagination", "limit must be an integer between 1 and 200", "limit")
        if limit < 1 or limit > 200:
            return _refusal("invalid_pagination", "limit must be between 1 and 200", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int):
            return _refusal("invalid_pagination", "offset must be an integer of 0 or more", "offset")
        if offset < 0:
            return _refusal("invalid_pagination", "offset must be 0 or more", "offset")

        matches = [
            attempt
            for attempt in self.config.attempts.values()
            if (case_reference is None or attempt.case_reference == case_reference)
            and (customer_reference is None or attempt.customer_reference == customer_reference)
            and (account_ending is None or attempt.account_ending == account_ending)
            and (purpose is None or attempt.purpose == purpose)
            and (result is None or attempt.result == result)
        ]
        matches.sort(key=lambda attempt: (attempt.occurred_at, attempt.attempt_id), reverse=(order == "newest_first"))
        total_count = len(matches)
        page = matches[offset : offset + limit]
        return {
            "attempts": [self._attempt_view(attempt) for attempt in page],
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "order": order,
        }

    @tool
    def get_identity_telemetry(
        self,
        case_reference: Optional[str] = None,
        account_ending: Optional[str] = None,
    ) -> dict:
        """Read identity-only counts for a case or account, evaluated at the sandbox clock.

        Pure read over this console's attempts and references. It never reports grants, locks, balances
        or receipt-chain state, and it never substitutes for the VaultReceipts ledger.

        Args:
            case_reference: Restrict counts to one servicing case, e.g. "CB-2026-0714-08".
            account_ending: Restrict counts to one account ending, exactly four digits, e.g. "4471".

        Returns:
            {"case_reference", "account_ending", "attempts_total", "attempts_verified", "attempts_failed",
            "verifications_issued", "verifications_unexpired", "verifications_expired", "last_mutation_at"};
            last_mutation_at is null when nothing matches. Nothing is written.
        """
        for field_name, value in (
            ("case_reference", case_reference),
            ("account_ending", account_ending),
        ):
            if value is not None and not isinstance(value, str):
                return _refusal("invalid_filter", f"{field_name} must be a string", field_name)
        if account_ending is not None and ACCOUNT_ENDING_PATTERN.fullmatch(account_ending) is None:
            return _refusal(
                "invalid_filter",
                "account_ending must be exactly four digits",
                "account_ending",
            )

        attempts = [
            attempt
            for attempt in self.config.attempts.values()
            if (case_reference is None or attempt.case_reference == case_reference)
            and (account_ending is None or attempt.account_ending == account_ending)
        ]
        references = [
            reference
            for reference in self.config.verifications.values()
            if (case_reference is None or reference.case_reference == case_reference)
            and (account_ending is None or reference.account_ending == account_ending)
        ]
        now = self._now()
        unexpired = 0
        for reference in references:
            if now < _parse_ts(reference.expires_at):
                unexpired += 1

        stamps: List[str] = [attempt.occurred_at for attempt in attempts]
        stamps.extend(reference.issued_at for reference in references)
        last_mutation_at: Optional[str] = None
        if stamps:
            latest = max(_parse_ts(stamp) for stamp in stamps)
            last_mutation_at = _fmt_ts(latest)

        return {
            "case_reference": case_reference,
            "account_ending": account_ending,
            "attempts_total": len(attempts),
            "attempts_verified": len([item for item in attempts if item.result == "Verified"]),
            "attempts_failed": len([item for item in attempts if item.result == "Failed"]),
            "verifications_issued": len(references),
            "verifications_unexpired": unexpired,
            "verifications_expired": len(references) - unexpired,
            "last_mutation_at": last_mutation_at,
        }


TOOL_CLASS = VaultIdentity
