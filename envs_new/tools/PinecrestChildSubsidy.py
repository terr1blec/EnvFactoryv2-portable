"""PinecrestChildSubsidy.

Child care subsidy claims adjudicator console for the 2026-27 Colorado program year.
Receives Maple Grove Early Learning's versioned attendance claims, adjudicates them
against the office's own CCDF-CO-2026 rate schedule and authorized hours, and exports
versioned PAID / DENIED / VOID remittance advices naming the exact claim version.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

INITIAL_TIME = "2026-07-20T14:00:00+00:00"
PROGRAM_YEAR_START = "2026-07-01"
PROGRAM_YEAR_END = "2027-06-30"
RATE_SCHEDULE_CODE = "CCDF-CO-2026"
COUNTY_CODE = "JUNIPER-CO"
PROVIDER_SITE_ID = "MGEL-0142"

_ONE_CENT = Decimal("0.01")
_QUARTER_HOUR = Decimal("0.25")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

DENY_REASON_CODES = ("NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE")
DECISIONS = ("PAID", "DENIED", "VOID")
CARE_LEVELS = ("INFANT", "TODDLER", "PRESCHOOL")
CLAIM_STATUSES = ("SUBMITTED", "WITHDRAWN")


# --------------------------------------------------------------------------- #
# Small pure helpers
# --------------------------------------------------------------------------- #


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the shared success-false error envelope."""
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_finite(value) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _round_money(value: Decimal) -> float:
    return float(value.quantize(_ONE_CENT, rounding=ROUND_HALF_UP))


def _money_ok(value) -> bool:
    """Nonnegative, finite, at most two decimal places."""
    if not _is_number(value) or not _is_finite(value):
        return False
    try:
        amount = _dec(value)
        if amount < 0:
            return False
        return amount == amount.quantize(_ONE_CENT)
    except (InvalidOperation, ValueError):
        return False


def _hours_ok(value) -> bool:
    """Nonnegative, finite, multiple of 0.25 hours."""
    if not _is_number(value) or not _is_finite(value):
        return False
    try:
        hours = _dec(value)
    except (InvalidOperation, ValueError):
        return False
    if hours < 0:
        return False
    try:
        return hours % _QUARTER_HOUR == 0
    except InvalidOperation:
        return False


def _parse_utc(value) -> Optional[datetime]:
    """Parse an ISO 8601 UTC timestamp; returns None when not UTC-designated."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    if parsed.utcoffset() != timedelta(0):
        return None
    return parsed.astimezone(timezone.utc)


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _parse_month(value) -> Optional[str]:
    """Validate a YYYY-MM month string."""
    if not isinstance(value, str):
        return None
    parts = value.split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2:
        return None
    if not parts[0].isdigit() or not parts[1].isdigit():
        return None
    if not 1 <= int(parts[1]) <= 12:
        return None
    if int(parts[0]) < 1900:
        return None
    return value


def _nth_sunday_utc(year: int, month: int, n: int, hour_utc: int) -> datetime:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    day = 1 + offset + 7 * (n - 1)
    return datetime(year, month, day, hour_utc, 0, 0)


def _denver_date_from_utc(moment: datetime) -> date:
    """America/Denver calendar date for a UTC instant (US DST rules)."""
    naive = moment.astimezone(timezone.utc).replace(tzinfo=None)
    dst_start = _nth_sunday_utc(naive.year, 3, 2, 9)  # 02:00 MST
    dst_end = _nth_sunday_utc(naive.year, 11, 1, 8)  # 02:00 MDT
    offset_hours = 6 if dst_start <= naive < dst_end else 7
    return (naive - timedelta(hours=offset_hours)).date()


def _claim_key(claim_id: str, claim_version: int) -> str:
    return f"{claim_id}#v{claim_version}"


def _remittance_key(remittance_id: str, remittance_version: int) -> str:
    return f"{remittance_id}#v{remittance_version}"


# --------------------------------------------------------------------------- #
# Seeded reference catalogs
# --------------------------------------------------------------------------- #


def _seed_rate_schedule() -> Dict[str, "RateScheduleEntry"]:
    rows: List[RateScheduleEntry] = []
    for care_level, maximum in (
        ("INFANT", 15.0),
        ("TODDLER", 13.75),
        ("PRESCHOOL", 12.5),
    ):
        entry_key = f"{RATE_SCHEDULE_CODE}:{COUNTY_CODE}:{care_level}:{PROGRAM_YEAR_START}"
        rows.append(
            RateScheduleEntry(
                entry_key=entry_key,
                schedule_code=RATE_SCHEDULE_CODE,
                county_code=COUNTY_CODE,
                care_level=care_level,
                effective_start_date=PROGRAM_YEAR_START,
                effective_end_date=PROGRAM_YEAR_END,
                max_hourly_rate=maximum,
            )
        )
    return {row.entry_key: row for row in rows}


def _seed_provider_sites() -> Dict[str, "ProviderSite"]:
    site = ProviderSite(
        provider_site_id=PROVIDER_SITE_ID,
        legal_name="Maple Grove Early Learning",
        county_code=COUNTY_CODE,
        in_network=True,
        effective_start_date=PROGRAM_YEAR_START,
        effective_end_date=PROGRAM_YEAR_END,
    )
    return {site.provider_site_id: site}


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #


class AttendanceClaim(BaseModel):
    """Peer-owned attendance claim version, stored verbatim with local receipt metadata."""

    claim_version_key: str = Field(..., description="Internal row key claim_id#vclaim_version.")
    claim_id: str = Field(..., description="Peer-owned attendance claim business ID.")
    claim_version: int = Field(..., ge=1, description="Peer version integer; highest held version is current.")
    claim_type: Literal["ORIGINAL", "ADJUSTMENT"] = Field(..., description="ORIGINAL or ADJUSTMENT.")
    prior_claim_id: Optional[str] = Field(
        default=None, description="Null for ORIGINAL; earlier claim ID for ADJUSTMENT."
    )
    provider_site_id: str = Field(..., description="Provider site ID from the claim wire.")
    child_id: str = Field(..., description="Peer child ID.")
    billing_month: str = Field(..., description="America/Denver billing month, YYYY-MM.")
    authorized_hours: float = Field(..., ge=0.0, description="Authorized decimal hours in 0.25 increments.")
    attended_hours: float = Field(..., ge=0.0, description="Attended decimal hours in 0.25 increments.")
    hourly_rate: float = Field(..., ge=0.0, description="Claimed USD hourly rate.")
    claimed_amount: float = Field(..., ge=0.0, description="Claimed USD amount, two decimals.")
    claim_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(..., description="SUBMITTED or WITHDRAWN.")
    submitted_at: str = Field(..., description="Source submission timestamp, ISO 8601 UTC.")
    received_at: str = Field(..., description="Local receipt timestamp equal to current_time at import.")
    import_sequence: int = Field(..., ge=1, description="Local monotonic receipt sequence.")


class RemittanceAdvice(BaseModel):
    """Pinecrest-owned versioned payment decision naming an exact claim version."""

    remittance_version_key: str = Field(..., description="Internal row key remittance_id#vremittance_version.")
    remittance_id: str = Field(..., description="Pinecrest business ID REM-YYYY-MM-NNN.")
    remittance_version: int = Field(..., ge=1, description="Integer version; highest held version is current.")
    claim_id: str = Field(..., description="Exact attendance claim ID authorized.")
    claim_version: int = Field(..., ge=1, description="Exact attendance claim version authorized.")
    provider_site_id: str = Field(..., description="Provider site ID copied from the attendance claim.")
    decision: Literal["PAID", "DENIED", "VOID"] = Field(..., description="PAID, DENIED, or VOID.")
    paid_amount: float = Field(..., ge=0.0, description="USD two decimals; 0.00 for DENIED and VOID.")
    reason_code: Optional[Literal["NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE", "VOIDED"]] = Field(
        default=None, description="Null for PAID; deny or void reason otherwise."
    )
    paid_date: str = Field(..., description="America/Denver calendar date of the decision.")
    remittance_at: str = Field(..., description="ISO 8601 UTC export timestamp.")


class ChildRateBasis(BaseModel):
    """Operator-maintained child to county and care level mapping."""

    child_id: str = Field(..., description="Child whose rate basis is administered; unique key.")
    county_code: Literal["JUNIPER-CO"] = Field(..., description="County served by this office.")
    care_level: Literal["INFANT", "TODDLER", "PRESCHOOL"] = Field(..., description="Care level selecting the rate row.")
    effective_start_date: Optional[str] = Field(default=None, description="First covered Denver date; null is open.")
    effective_end_date: Optional[str] = Field(default=None, description="Last covered Denver date; null is open.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(..., description="Only ACTIVE supports eligibility.")


class RateScheduleEntry(BaseModel):
    """Seeded CCDF-CO-2026 maximum hourly rate for a county and care level."""

    entry_key: str = Field(..., description="Internal row key for the schedule entry.")
    schedule_code: str = Field(..., description="CCDF-CO-2026.")
    county_code: str = Field(..., description="JUNIPER-CO for the seeded rows.")
    care_level: Literal["INFANT", "TODDLER", "PRESCHOOL"] = Field(..., description="Care level of the rate row.")
    effective_start_date: str = Field(..., description="First covered Denver date.")
    effective_end_date: str = Field(..., description="Last covered Denver date.")
    max_hourly_rate: float = Field(..., ge=0.0, description="Maximum USD hourly rate with two decimals.")


class ProviderSite(BaseModel):
    """Seeded provider site reference used for in-network and county checks."""

    provider_site_id: str = Field(..., description="Provider site business ID.")
    legal_name: str = Field(..., description="Provider legal name.")
    county_code: str = Field(..., description="JUNIPER-CO.")
    in_network: bool = Field(..., description="True when the site is in this office's network.")
    effective_start_date: str = Field(..., description="First covered Denver date.")
    effective_end_date: str = Field(..., description="Last covered Denver date.")


class PinecrestChildSubsidyState(BaseModel):
    """Complete state of the Pinecrest subsidy adjudication console."""

    current_time: str = Field(default=INITIAL_TIME, description="ISO 8601 UTC clock owned by the runtime.")
    attendance_claims: Dict[str, AttendanceClaim] = Field(
        default_factory=dict, description="Received attendance claim versions keyed by claim_id#vversion."
    )
    remittance_advices: Dict[str, RemittanceAdvice] = Field(
        default_factory=dict, description="Produced remittance versions keyed by remittance_id#vversion."
    )
    child_rate_bases: Dict[str, ChildRateBasis] = Field(
        default_factory=dict, description="Child rate bases keyed by child_id."
    )
    rate_schedule_entries: Dict[str, RateScheduleEntry] = Field(
        default_factory=_seed_rate_schedule, description="Seeded CCDF-CO-2026 rate rows keyed by entry_key."
    )
    provider_sites: Dict[str, ProviderSite] = Field(
        default_factory=_seed_provider_sites, description="Seeded provider sites keyed by provider_site_id."
    )
    remittance_seq: int = Field(default=0, ge=0, description="Last issued REM sequence number.")
    import_sequence: int = Field(default=0, ge=0, description="Last issued local receipt sequence.")


# --------------------------------------------------------------------------- #
# Authoring policy and domain invariants
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": ["/rate_schedule_entries", "/provider_sites"],
    "advance": [],
    "protected": [
        "/current_time",
        "/attendance_claims",
        "/remittance_advices",
        "/remittance_seq",
        "/import_sequence",
    ],
    "collections": {
        "/rate_schedule_entries": {"key": "entry_key"},
        "/provider_sites": {"key": "provider_site_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authoring invariants without mutating either snapshot."""
    claims = after.get("attendance_claims") or {}
    for key, row in claims.items():
        claim_id = row.get("claim_id")
        version = row.get("claim_version")
        expected = _claim_key(claim_id, version)
        if key != expected:
            raise ValueError(
                f"attendance claim row {key!r} must be stored under claim_id#vclaim_version {expected!r}"
            )
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError(
                f"attendance claim {claim_id} has claim_version {version!r}; accepted values are integers of at least 1"
            )

    remittances = after.get("remittance_advices") or {}
    for key, row in remittances.items():
        remittance_id = row.get("remittance_id")
        version = row.get("remittance_version")
        expected = _remittance_key(remittance_id, version)
        if key != expected:
            raise ValueError(
                f"remittance row {key!r} must be stored under remittance_id#vremittance_version {expected!r}"
            )
        claim_ref = _claim_key(row.get("claim_id"), row.get("claim_version"))
        if claim_ref not in claims:
            raise ValueError(
                f"remittance {remittance_id} version {version} names claim {row.get('claim_id')} "
                f"version {row.get('claim_version')} which is not held; import the named claim version first"
            )
        claim_row = claims[claim_ref]
        if row.get("provider_site_id") != claim_row.get("provider_site_id"):
            raise ValueError(
                f"remittance {remittance_id} version {version} carries provider_site_id "
                f"{row.get('provider_site_id')!r} but claim {claim_ref} carries "
                f"{claim_row.get('provider_site_id')!r}; copy it from the claim"
            )
        decision = row.get("decision")
        reason = row.get("reason_code")
        if decision == "PAID" and reason is not None:
            raise ValueError(
                f"remittance {remittance_id} version {version} is PAID and must carry reason_code null, got {reason!r}"
            )
        if decision == "DENIED" and reason not in DENY_REASON_CODES:
            raise ValueError(
                f"remittance {remittance_id} version {version} is DENIED and must carry one of "
                f"{list(DENY_REASON_CODES)}, got {reason!r}"
            )
        if decision == "VOID" and reason != "VOIDED":
            raise ValueError(
                f"remittance {remittance_id} version {version} is VOID and must carry reason_code 'VOIDED', got {reason!r}"
            )
        if decision in ("DENIED", "VOID") and float(row.get("paid_amount") or 0.0) != 0.0:
            raise ValueError(
                f"remittance {remittance_id} version {version} is {decision} and must carry paid_amount 0.00, "
                f"got {row.get('paid_amount')!r}"
            )

    for key, row in (after.get("child_rate_bases") or {}).items():
        if key != row.get("child_id"):
            raise ValueError(f"child rate basis row {key!r} must be stored under its child_id")
        start = row.get("effective_start_date")
        end = row.get("effective_end_date")
        if start and end and start > end:
            raise ValueError(
                f"child rate basis {key} has effective_start_date {start} after effective_end_date {end}; "
                "accepted input needs start on or before end"
            )

    if mode in ("seed", "advance"):
        for collection in ("attendance_claims", "remittance_advices"):
            if (before.get(collection) or {}) != (after.get(collection) or {}):
                raise ValueError(
                    f"{collection} hold peer wire records; {mode} may not create or change them, "
                    "they arrive only through the declared handoff tools"
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class PinecrestChildSubsidy:
    """Adjudicator console that pays eligible attendance claims for MGEL-0142."""

    def __init__(self, config: dict):
        self.config = PinecrestChildSubsidyState(**config)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _now(self) -> datetime:
        moment = _parse_utc(self.config.current_time)
        if moment is None:
            raise ValueError("state current_time is not a valid ISO 8601 UTC timestamp")
        return moment

    def _today_denver(self) -> str:
        return _denver_date_from_utc(self._now()).isoformat()

    def _current_month_denver(self) -> str:
        return _denver_date_from_utc(self._now()).strftime("%Y-%m")

    # -- claim helpers -------------------------------------------------- #

    def _claims_for(self, claim_id: str) -> List[AttendanceClaim]:
        return [c for c in self.config.attendance_claims.values() if c.claim_id == claim_id]

    def _current_claim(self, claim_id: str) -> Optional[AttendanceClaim]:
        rows = self._claims_for(claim_id)
        if not rows:
            return None
        return max(rows, key=lambda c: c.claim_version)

    def _is_current_claim(self, claim: AttendanceClaim) -> bool:
        rows = self._claims_for(claim.claim_id)
        if not rows:
            return False
        return claim.claim_version == max(c.claim_version for c in rows)

    # -- remittance helpers --------------------------------------------- #

    def _remittance_rows(self, remittance_id: str) -> List[RemittanceAdvice]:
        return [r for r in self.config.remittance_advices.values() if r.remittance_id == remittance_id]

    def _current_remittance(self, remittance_id: str) -> Optional[RemittanceAdvice]:
        rows = self._remittance_rows(remittance_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.remittance_version)

    def _is_current_remittance(self, row: RemittanceAdvice) -> bool:
        rows = self._remittance_rows(row.remittance_id)
        if not rows:
            return False
        return row.remittance_version == max(r.remittance_version for r in rows)

    def _current_remittance_for_claim_version(
        self, claim_id: str, claim_version: int
    ) -> Optional[RemittanceAdvice]:
        """Current version per remittance_id among advices naming this exact claim version."""
        candidates = [
            r
            for r in self.config.remittance_advices.values()
            if r.claim_id == claim_id and r.claim_version == claim_version
        ]
        if not candidates:
            return None
        newest: Dict[str, RemittanceAdvice] = {}
        for row in candidates:
            held = newest.get(row.remittance_id)
            if held is None or row.remittance_version > held.remittance_version:
                newest[row.remittance_id] = row
        ordered = sorted(newest.values(), key=lambda r: (r.remittance_at, r.remittance_id))
        return ordered[-1]

    def _latest_remittance_ref(self, claim_id: str, claim_version: int) -> Optional[dict]:
        row = self._current_remittance_for_claim_version(claim_id, claim_version)
        if row is None:
            return None
        return {
            "remittance_id": row.remittance_id,
            "remittance_version": row.remittance_version,
            "decision": row.decision,
            "is_current": self._is_current_remittance(row),
        }

    def _claim_has_current_nonvoid_remittance(self, claim_id: str) -> bool:
        remittance_ids = sorted(
            {r.remittance_id for r in self.config.remittance_advices.values() if r.claim_id == claim_id}
        )
        for remittance_id in remittance_ids:
            current = self._current_remittance(remittance_id)
            if current is not None and current.decision != "VOID":
                return True
        return False

    def _current_paid_remittance_for_claim_id(self, claim_id: str) -> Optional[RemittanceAdvice]:
        """Current (highest) version of each remittance_id naming this claim_id, when PAID.

        Only the highest stored version per remittance_id counts, so a VOID or DENIED
        correction retires the earlier PAID version it supersedes.
        """
        remittance_ids = sorted(
            {r.remittance_id for r in self.config.remittance_advices.values() if r.claim_id == claim_id}
        )
        for remittance_id in remittance_ids:
            current = self._current_remittance(remittance_id)
            if current is not None and current.decision == "PAID":
                return current
        return None

    def _has_current_paid_remittance(self, claim_id: str) -> bool:
        return self._current_paid_remittance_for_claim_id(claim_id) is not None

    # -- reference helpers ---------------------------------------------- #

    def _basis_for_month(self, child_id: str, billing_month: str) -> Optional[ChildRateBasis]:
        basis = self.config.child_rate_bases.get(child_id)
        if basis is None or basis.status != "ACTIVE":
            return None
        first_of_month = f"{billing_month}-01"
        if basis.effective_start_date and basis.effective_start_date > first_of_month:
            return None
        if basis.effective_end_date and basis.effective_end_date < first_of_month:
            return None
        return basis

    def _applicable_rate(self, child_id: str, billing_month: str) -> Optional[RateScheduleEntry]:
        basis = self._basis_for_month(child_id, billing_month)
        if basis is None:
            return None
        first_of_month = f"{billing_month}-01"
        covering = [
            entry
            for entry in self.config.rate_schedule_entries.values()
            if entry.county_code == basis.county_code
            and entry.care_level == basis.care_level
            and entry.effective_start_date <= first_of_month <= entry.effective_end_date
        ]
        if not covering:
            return None
        covering.sort(key=lambda e: (e.effective_start_date, e.schedule_code))
        return covering[-1]

    def _site_covers(self, claim: AttendanceClaim) -> bool:
        site = self.config.provider_sites.get(claim.provider_site_id)
        if site is None or not site.in_network or site.county_code != COUNTY_CODE:
            return False
        first_of_month = f"{claim.billing_month}-01"
        if site.effective_start_date and site.effective_start_date > first_of_month:
            return False
        if site.effective_end_date and site.effective_end_date < first_of_month:
            return False
        return True

    # -- adjudication helpers ------------------------------------------- #

    def _has_duplicate_coverage(self, claim: AttendanceClaim) -> bool:
        """True when another claim_id holds an ORIGINAL version covering the same child,
        provider site and billing month and still carries a current PAID remittance.

        Coverage is judged from every stored ORIGINAL version of another claim_id, not
        just its current version, so a producer correction that reclassifies an existing
        claim_id as ADJUSTMENT cannot hide the still-current payment of its ORIGINAL
        version. A VOID, DENIED or superseded-but-not-paid advice does not block.
        """
        for other in self.config.attendance_claims.values():
            if other.claim_type != "ORIGINAL" or other.claim_id == claim.claim_id:
                continue
            if other.child_id != claim.child_id:
                continue
            if other.provider_site_id != claim.provider_site_id:
                continue
            if other.billing_month != claim.billing_month:
                continue
            if self._has_current_paid_remittance(other.claim_id):
                return True
        return False

    def _amount_consistent(self, claim: AttendanceClaim) -> bool:
        expected = (
            _dec(claim.attended_hours) * _dec(claim.hourly_rate)
        ).quantize(_ONE_CENT, rounding=ROUND_HALF_UP)
        return expected == _dec(claim.claimed_amount)

    def _prior_claim_paid(self, claim: AttendanceClaim) -> bool:
        if not claim.prior_claim_id:
            return False
        prior = self._current_claim(claim.prior_claim_id)
        if prior is None:
            return False
        if prior.child_id != claim.child_id:
            return False
        if prior.provider_site_id != claim.provider_site_id:
            return False
        if prior.billing_month != claim.billing_month:
            return False
        return self._has_current_paid_remittance(prior.claim_id)

    def _evaluate(self, claim: AttendanceClaim) -> dict:
        """Deterministic adjudication of one stored claim version."""
        rate = self._applicable_rate(claim.child_id, claim.billing_month)
        allowed_hours: Optional[float] = None
        paid_amount = 0.0
        if rate is not None:
            allowed_hours = min(claim.attended_hours, claim.authorized_hours)
            paid_amount = _round_money(_dec(allowed_hours) * _dec(claim.hourly_rate))

        result = {
            "decision": None,
            "reason_code": None,
            "rate": rate,
            "allowed_hours": allowed_hours,
            "paid_amount": paid_amount,
        }
        if claim.claim_status == "WITHDRAWN":
            result["decision"] = "WITHDRAWN"
            return result
        if claim.claim_type == "ORIGINAL" and self._has_duplicate_coverage(claim):
            result["decision"] = "DENIED"
            result["reason_code"] = "DUPLICATE"
            return result
        if rate is None or not self._site_covers(claim):
            result["decision"] = "DENIED"
            result["reason_code"] = "NOT_ELIGIBLE"
            return result
        if _dec(claim.hourly_rate) > _dec(rate.max_hourly_rate) or not self._amount_consistent(claim):
            result["decision"] = "DENIED"
            result["reason_code"] = "RATE_MISMATCH"
            return result
        if claim.claim_type == "ADJUSTMENT" and not self._prior_claim_paid(claim):
            result["decision"] = "DENIED"
            result["reason_code"] = "NOT_ELIGIBLE"
            return result
        result["decision"] = "PAID"
        return result

    # -- serializers ----------------------------------------------------- #

    def _claim_payload(self, claim: AttendanceClaim) -> dict:
        return {
            "claim_id": claim.claim_id,
            "claim_version": claim.claim_version,
            "claim_type": claim.claim_type,
            "prior_claim_id": claim.prior_claim_id,
            "provider_site_id": claim.provider_site_id,
            "child_id": claim.child_id,
            "billing_month": claim.billing_month,
            "authorized_hours": claim.authorized_hours,
            "attended_hours": claim.attended_hours,
            "hourly_rate": claim.hourly_rate,
            "claimed_amount": claim.claimed_amount,
            "claim_status": claim.claim_status,
            "submitted_at": claim.submitted_at,
            "received_at": claim.received_at,
            "import_sequence": claim.import_sequence,
            "is_current": self._is_current_claim(claim),
            "latest_remittance": self._latest_remittance_ref(claim.claim_id, claim.claim_version),
        }

    def _wire_payload(self, row: RemittanceAdvice) -> dict:
        return {
            "remittance_id": row.remittance_id,
            "remittance_version": row.remittance_version,
            "claim_id": row.claim_id,
            "claim_version": row.claim_version,
            "provider_site_id": row.provider_site_id,
            "decision": row.decision,
            "paid_amount": row.paid_amount,
            "reason_code": row.reason_code,
            "paid_date": row.paid_date,
            "remittance_at": row.remittance_at,
        }

    def _staleness(self, row: RemittanceAdvice) -> tuple:
        if not self._is_current_remittance(row):
            return False, None
        if row.decision == "VOID":
            return False, None
        current = self._current_claim(row.claim_id)
        if current is None:
            return False, None
        if current.claim_version > row.claim_version:
            return True, "CLAIM_VERSION_SUPERSEDED"
        stored = self.config.attendance_claims.get(_claim_key(row.claim_id, row.claim_version))
        if stored is None:
            return True, "EVIDENCE_CHANGED"
        evaluation = self._evaluate(stored)
        if row.decision == "PAID":
            if evaluation["decision"] != "PAID":
                return True, "EVIDENCE_CHANGED"
            if _dec(evaluation["paid_amount"]) != _dec(row.paid_amount):
                return True, "EVIDENCE_CHANGED"
        elif row.decision == "DENIED":
            if evaluation["decision"] != "DENIED":
                return True, "EVIDENCE_CHANGED"
            if evaluation["reason_code"] != row.reason_code:
                return True, "EVIDENCE_CHANGED"
        return False, None

    def _remittance_payload(self, row: RemittanceAdvice) -> dict:
        payload = self._wire_payload(row)
        stale, stale_reason = self._staleness(row)
        payload["is_current"] = self._is_current_remittance(row)
        payload["stale"] = stale
        payload["stale_reason"] = stale_reason
        return payload

    def _rate_payload(self, entry: Optional[RateScheduleEntry]) -> Optional[dict]:
        if entry is None:
            return None
        return {
            "schedule_code": entry.schedule_code,
            "county_code": entry.county_code,
            "care_level": entry.care_level,
            "effective_start_date": entry.effective_start_date,
            "effective_end_date": entry.effective_end_date,
            "max_hourly_rate": entry.max_hourly_rate,
        }

    def _basis_payload(self, basis: ChildRateBasis) -> dict:
        return {
            "child_id": basis.child_id,
            "county_code": basis.county_code,
            "care_level": basis.care_level,
            "effective_start_date": basis.effective_start_date,
            "effective_end_date": basis.effective_end_date,
            "status": basis.status,
        }

    def _site_payload(self, site: ProviderSite) -> dict:
        return {
            "provider_site_id": site.provider_site_id,
            "legal_name": site.legal_name,
            "county_code": site.county_code,
            "in_network": site.in_network,
            "effective_start_date": site.effective_start_date,
            "effective_end_date": site.effective_end_date,
        }

    def _allocate_remittance_id(self, billing_month: str) -> tuple:
        taken = {r.remittance_id for r in self.config.remittance_advices.values()}
        sequence = self.config.remittance_seq
        while True:
            sequence += 1
            candidate = f"REM-{billing_month}-{sequence:03d}"
            if candidate not in taken:
                return candidate, sequence

    # ------------------------------------------------------------------ #
    # Inbound handoff
    # ------------------------------------------------------------------ #

    @tool
    def import_attendance_claim(
        self,
        claim_id: str,
        claim_version: int,
        claim_type: Literal["ORIGINAL", "ADJUSTMENT"],
        prior_claim_id: Optional[str],
        provider_site_id: str,
        child_id: str,
        billing_month: str,
        authorized_hours: float,
        attended_hours: float,
        hourly_rate: float,
        claimed_amount: float,
        claim_status: Literal["SUBMITTED", "WITHDRAWN"],
        submitted_at: str,
    ) -> dict:
        """Store Maple Grove Early Learning's versioned attendance claim exactly as sent.

        Accepts the 13 flat wire keys of the declared attendance-claim handoff with no
        wrapper and no extra fields. The billing month must already be complete in
        America/Denver, submitted_at must be ISO 8601 UTC at or before the current time,
        hours must be nonnegative 0.25-hour increments, and money must be nonnegative with
        at most two decimals. A repeated claim_id/claim_version is refused (identical
        values: DUPLICATE_IMPORT; different values: CLAIM_VERSION_CONFLICT), as is a higher
        version that changes child_id, provider_site_id, or billing_month. A well-formed
        claim that will later be denied is still accepted.

        Args:
            claim_id: Peer-owned claim business ID, stable across versions.
            claim_version: Peer integer version, at least 1; highest held version is current.
            claim_type: ORIGINAL or ADJUSTMENT.
            prior_claim_id: Null for ORIGINAL; the earlier claim ID for ADJUSTMENT.
            provider_site_id: Provider site from the wire; MGEL-0142 is the in-network site.
            child_id: Peer child ID used for rate basis and duplicate coverage.
            billing_month: America/Denver billing month, YYYY-MM, strictly before the current month.
            authorized_hours: Authorized decimal hours in 0.25 increments; caps payable hours.
            attended_hours: Attended decimal hours in 0.25 increments.
            hourly_rate: Claimed USD hourly rate, at most two decimals.
            claimed_amount: Claimed USD amount, at most two decimals; must equal round(attended x rate, 2).
            claim_status: SUBMITTED or WITHDRAWN.
            submitted_at: Source submission timestamp, ISO 8601 UTC with Z or +00:00.

        Returns:
            The stored claim with all wire values plus received_at, import_sequence,
            is_current and latest_remittance; otherwise a success-false error envelope.
        """
        if not isinstance(claim_id, str) or not claim_id.strip():
            return _error("VALIDATION_ERROR", "claim_id must be a non-empty string.", "claim_id")
        if not isinstance(claim_version, int) or isinstance(claim_version, bool) or claim_version < 1:
            return _error("VALIDATION_ERROR", "claim_version must be an integer of at least 1.", "claim_version")
        if claim_type not in ("ORIGINAL", "ADJUSTMENT"):
            return _error("VALIDATION_ERROR", "claim_type must be ORIGINAL or ADJUSTMENT.", "claim_type")
        if claim_type == "ORIGINAL":
            if prior_claim_id is not None:
                return _error(
                    "VALIDATION_ERROR",
                    "prior_claim_id must be null for an ORIGINAL claim.",
                    "prior_claim_id",
                )
        else:
            if not isinstance(prior_claim_id, str) or not prior_claim_id.strip():
                return _error(
                    "VALIDATION_ERROR",
                    "prior_claim_id is required for an ADJUSTMENT claim and must name the earlier claim.",
                    "prior_claim_id",
                )
        if not isinstance(provider_site_id, str) or not provider_site_id.strip():
            return _error(
                "VALIDATION_ERROR", "provider_site_id must be a non-empty string.", "provider_site_id"
            )
        if not isinstance(child_id, str):
            return _error("VALIDATION_ERROR", "child_id must be a string.", "child_id")

        month = _parse_month(billing_month)
        if month is None:
            return _error("VALIDATION_ERROR", "billing_month must be a YYYY-MM month.", "billing_month")

        if not _hours_ok(authorized_hours):
            return _error(
                "VALIDATION_ERROR",
                "authorized_hours must be a finite nonnegative number of hours in 0.25 increments.",
                "authorized_hours",
            )
        if not _hours_ok(attended_hours):
            return _error(
                "VALIDATION_ERROR",
                "attended_hours must be a finite nonnegative number of hours in 0.25 increments.",
                "attended_hours",
            )
        if not _money_ok(hourly_rate):
            return _error(
                "VALIDATION_ERROR",
                "hourly_rate must be a finite nonnegative USD amount with at most two decimals.",
                "hourly_rate",
            )
        if not _money_ok(claimed_amount):
            return _error(
                "VALIDATION_ERROR",
                "claimed_amount must be a finite nonnegative USD amount with at most two decimals.",
                "claimed_amount",
            )
        if claim_status not in CLAIM_STATUSES:
            return _error("VALIDATION_ERROR", "claim_status must be SUBMITTED or WITHDRAWN.", "claim_status")

        submitted = _parse_utc(submitted_at)
        if submitted is None:
            return _error(
                "VALIDATION_ERROR",
                "submitted_at must be an ISO 8601 UTC timestamp such as 2026-08-03T15:00:00Z.",
                "submitted_at",
            )
        if submitted > self._now():
            return _error(
                "VALIDATION_ERROR",
                f"submitted_at {submitted_at} is after the current time {self.config.current_time}.",
                "submitted_at",
            )
        current_month = self._current_month_denver()
        if not month < current_month:
            return _error(
                "BILLING_MONTH_NOT_COMPLETE",
                f"billing_month {month} is not a completed America/Denver month; the current month is "
                f"{current_month} and only earlier months can be claimed.",
                "billing_month",
            )

        incoming = {
            "claim_id": claim_id,
            "claim_version": claim_version,
            "claim_type": claim_type,
            "prior_claim_id": prior_claim_id if claim_type == "ADJUSTMENT" else None,
            "provider_site_id": provider_site_id,
            "child_id": child_id,
            "billing_month": month,
            "authorized_hours": authorized_hours,
            "attended_hours": attended_hours,
            "hourly_rate": hourly_rate,
            "claimed_amount": claimed_amount,
            "claim_status": claim_status,
            "submitted_at": submitted_at,
        }

        held = self.config.attendance_claims.get(_claim_key(claim_id, claim_version))
        if held is not None:
            held_wire = {
                "claim_id": held.claim_id,
                "claim_version": held.claim_version,
                "claim_type": held.claim_type,
                "prior_claim_id": held.prior_claim_id,
                "provider_site_id": held.provider_site_id,
                "child_id": held.child_id,
                "billing_month": held.billing_month,
                "authorized_hours": held.authorized_hours,
                "attended_hours": held.attended_hours,
                "hourly_rate": held.hourly_rate,
                "claimed_amount": held.claimed_amount,
                "claim_status": held.claim_status,
                "submitted_at": held.submitted_at,
            }
            if held_wire == incoming:
                return _error(
                    "DUPLICATE_IMPORT",
                    f"Attendance claim {claim_id} version {claim_version} is already held with identical wire values.",
                    "claim_id",
                )
            return _error(
                "CLAIM_VERSION_CONFLICT",
                f"Attendance claim {claim_id} version {claim_version} is already held with different wire values; "
                f"a correction must arrive as a higher claim_version than {claim_version}.",
                "claim_version",
            )

        current = self._current_claim(claim_id)
        if current is not None:
            changed = []
            if current.child_id != child_id:
                changed.append(f"child_id {current.child_id!r} -> {child_id!r}")
            if current.provider_site_id != provider_site_id:
                changed.append(f"provider_site_id {current.provider_site_id!r} -> {provider_site_id!r}")
            if current.billing_month != month:
                changed.append(f"billing_month {current.billing_month!r} -> {month!r}")
            if changed:
                return _error(
                    "CLAIM_IDENTITY_CHANGED",
                    f"Attendance claim {claim_id} may not be versioned across claim identity; "
                    f"{'; '.join(changed)}. Send a new claim_id for a different child, provider site, or month.",
                    "claim_id",
                )

        held_sequences = [c.import_sequence for c in self.config.attendance_claims.values()]
        next_sequence = max([self.config.import_sequence] + held_sequences) + 1

        row = AttendanceClaim(
            claim_version_key=_claim_key(claim_id, claim_version),
            claim_id=claim_id,
            claim_version=claim_version,
            claim_type=claim_type,
            prior_claim_id=incoming["prior_claim_id"],
            provider_site_id=provider_site_id,
            child_id=child_id,
            billing_month=month,
            authorized_hours=float(authorized_hours),
            attended_hours=float(attended_hours),
            hourly_rate=float(hourly_rate),
            claimed_amount=float(claimed_amount),
            claim_status=claim_status,
            submitted_at=submitted_at,
            received_at=self.config.current_time,
            import_sequence=next_sequence,
        )

        self.config.attendance_claims[row.claim_version_key] = row
        self.config.import_sequence = next_sequence
        return self._claim_payload(row)

    # ------------------------------------------------------------------ #
    # Claim readback
    # ------------------------------------------------------------------ #

    @tool
    def get_attendance_claim(self, claim_id: str, claim_version: Optional[int] = None) -> dict:
        """Read one stored attendance claim version with its local receipt metadata.

        Args:
            claim_id: Attendance claim business ID whose stored version is read.
            claim_version: Exact peer version; omit for the highest held version for claim_id.

        Returns:
            Every wire field plus received_at, import_sequence, is_current and
            latest_remittance (remittance_id, remittance_version, decision, is_current, or
            null); otherwise a success-false CLAIM_NOT_FOUND envelope.
        """
        if not isinstance(claim_id, str) or not claim_id.strip():
            return _error("VALIDATION_ERROR", "claim_id must be a non-empty string.", "claim_id")
        if claim_version is None:
            claim = self._current_claim(claim_id)
        else:
            if not isinstance(claim_version, int) or isinstance(claim_version, bool) or claim_version < 1:
                return _error(
                    "VALIDATION_ERROR", "claim_version must be an integer of at least 1.", "claim_version"
                )
            claim = self.config.attendance_claims.get(_claim_key(claim_id, claim_version))
        if claim is None:
            suffix = "" if claim_version is None else f" version {claim_version}"
            return _error(
                "CLAIM_NOT_FOUND",
                f"No attendance claim {claim_id}{suffix} is held by this office.",
                "claim_id",
            )
        return self._claim_payload(claim)

    @tool
    def list_attendance_claims(
        self,
        child_id: Optional[str] = None,
        provider_site_id: Optional[str] = None,
        billing_month: Optional[str] = None,
        claim_status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        decision: Optional[Literal["PAID", "DENIED", "VOID"]] = None,
        current_only: bool = True,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List stored attendance claim versions with filters, paging and currentness.

        Filters combine with AND; the decision filter matches the current remittance
        decision naming that exact claim version. Rows are sorted by receipt time
        descending, then receipt sequence descending.

        Args:
            child_id: Optional child ID filter.
            provider_site_id: Optional provider site ID filter.
            billing_month: Optional America/Denver YYYY-MM filter.
            claim_status: Optional SUBMITTED or WITHDRAWN filter.
            decision: Optional PAID, DENIED or VOID filter on the current remittance.
            current_only: When true (default) return only the highest version per claim_id.
            page: One-based page number, default 1.
            page_size: Rows per page, 1 through 100, default 20.

        Returns:
            items (each shaped like get_attendance_claim) plus page, page_size and total;
            otherwise a success-false error envelope for invalid filters or paging.
        """
        if child_id is not None and not isinstance(child_id, str):
            return _error("VALIDATION_ERROR", "child_id filter must be a string.", "child_id")
        if provider_site_id is not None and not isinstance(provider_site_id, str):
            return _error(
                "VALIDATION_ERROR", "provider_site_id filter must be a string.", "provider_site_id"
            )
        if billing_month is not None and _parse_month(billing_month) is None:
            return _error(
                "VALIDATION_ERROR", "billing_month filter must be a YYYY-MM month.", "billing_month"
            )
        if claim_status is not None and claim_status not in CLAIM_STATUSES:
            return _error(
                "VALIDATION_ERROR", "claim_status filter must be SUBMITTED or WITHDRAWN.", "claim_status"
            )
        if decision is not None and decision not in DECISIONS:
            return _error("VALIDATION_ERROR", "decision filter must be PAID, DENIED or VOID.", "decision")
        if not isinstance(current_only, bool):
            return _error("VALIDATION_ERROR", "current_only must be a boolean.", "current_only")
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return _error("VALIDATION_ERROR", "page must be an integer of at least 1.", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
            return _error("VALIDATION_ERROR", "page_size must be an integer from 1 through 100.", "page_size")

        rows = list(self.config.attendance_claims.values())
        if current_only:
            rows = [c for c in rows if self._is_current_claim(c)]
        if child_id is not None:
            rows = [c for c in rows if c.child_id == child_id]
        if provider_site_id is not None:
            rows = [c for c in rows if c.provider_site_id == provider_site_id]
        if billing_month is not None:
            rows = [c for c in rows if c.billing_month == billing_month]
        if claim_status is not None:
            rows = [c for c in rows if c.claim_status == claim_status]
        if decision is not None:
            def _matches(row: AttendanceClaim) -> bool:
                ref = self._current_remittance_for_claim_version(row.claim_id, row.claim_version)
                return ref is not None and ref.decision == decision

            rows = [c for c in rows if _matches(c)]

        rows.sort(key=lambda c: (c.claim_id, c.claim_version))
        rows.sort(key=lambda c: c.import_sequence, reverse=True)
        rows.sort(key=lambda c: _parse_utc(c.received_at) or _EPOCH, reverse=True)

        total = len(rows)
        start = (page - 1) * page_size
        page_rows = rows[start : start + page_size]
        return {
            "items": [self._claim_payload(c) for c in page_rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    # ------------------------------------------------------------------ #
    # Preview
    # ------------------------------------------------------------------ #

    @tool
    def preview_attendance_claim_adjudication(
        self, claim_id: str, claim_version: Optional[int] = None
    ) -> dict:
        """Preview, without writing, the decision and amount an export would use.

        Computes from the stored claim version, the child rate basis, the provider site
        reference and the CCDF-CO-2026 rate rows as they stand now.

        Args:
            claim_id: Attendance claim business ID to preview.
            claim_version: Exact held peer version; omit for the highest held version.

        Returns:
            claim_id, claim_version, is_current, exportable, proposed_decision, reason_code,
            applicable_rate, allowed_hours, calculated_paid_amount, voidable_remittance and
            block_reason (SUPERSEDED_CLAIM_VERSION, CLAIM_WITHDRAWN, REMITTANCE_VOID_TERMINAL
            or null); otherwise a success-false CLAIM_NOT_FOUND envelope. A WITHDRAWN claim
            proposes VOID and reports the current PAID remittance on that claim_id as
            voidable, whichever claim version it cites.
        """
        if not isinstance(claim_id, str) or not claim_id.strip():
            return _error("VALIDATION_ERROR", "claim_id must be a non-empty string.", "claim_id")
        if claim_version is None:
            claim = self._current_claim(claim_id)
        else:
            if not isinstance(claim_version, int) or isinstance(claim_version, bool) or claim_version < 1:
                return _error(
                    "VALIDATION_ERROR", "claim_version must be an integer of at least 1.", "claim_version"
                )
            claim = self.config.attendance_claims.get(_claim_key(claim_id, claim_version))
        if claim is None:
            suffix = "" if claim_version is None else f" version {claim_version}"
            return _error(
                "CLAIM_NOT_FOUND",
                f"No attendance claim {claim_id}{suffix} is held by this office.",
                "claim_id",
            )

        evaluation = self._evaluate(claim)
        is_current = self._is_current_claim(claim)
        current_advice = self._current_remittance_for_claim_version(claim.claim_id, claim.claim_version)
        paid_advice = self._current_paid_remittance_for_claim_id(claim.claim_id)
        voidable = None
        if paid_advice is not None:
            voidable = {
                "remittance_id": paid_advice.remittance_id,
                "remittance_version": paid_advice.remittance_version,
                "decision": paid_advice.decision,
            }

        exportable = True
        block_reason: Optional[str] = None
        proposed_decision: Optional[str] = None
        proposed_reason: Optional[str] = None

        if not is_current:
            exportable = False
            block_reason = "SUPERSEDED_CLAIM_VERSION"
        elif claim.claim_status == "WITHDRAWN":
            if voidable is not None:
                proposed_decision = "VOID"
                proposed_reason = "VOIDED"
            else:
                exportable = False
                block_reason = "CLAIM_WITHDRAWN"
        elif current_advice is not None and current_advice.decision == "VOID":
            exportable = False
            block_reason = "REMITTANCE_VOID_TERMINAL"
        else:
            proposed_decision = evaluation["decision"]
            proposed_reason = evaluation["reason_code"]

        calculated = evaluation["paid_amount"] if evaluation["decision"] == "PAID" else 0.0
        return {
            "claim_id": claim.claim_id,
            "claim_version": claim.claim_version,
            "is_current": is_current,
            "exportable": exportable,
            "proposed_decision": proposed_decision,
            "reason_code": proposed_reason,
            "applicable_rate": self._rate_payload(evaluation["rate"]),
            "allowed_hours": evaluation["allowed_hours"],
            "calculated_paid_amount": calculated,
            "voidable_remittance": voidable,
            "block_reason": block_reason,
        }

    # ------------------------------------------------------------------ #
    # Outbound handoff
    # ------------------------------------------------------------------ #

    @tool
    def export_remittance_advice(
        self,
        claim_id: str,
        claim_version: int,
        decision: Literal["PAID", "DENIED", "VOID"],
        reason_code: Optional[str] = None,
        remittance_id: Optional[str] = None,
    ) -> dict:
        """Export the versioned remittance advice to Maple Grove Early Learning.

        The named claim version must be held and be the highest received version for that
        claim_id, and the decision must match the current stored evidence: a current
        WITHDRAWN claim allows only a VOID of an existing current PAID remittance; PAID
        requires a null reason_code; DENIED requires NOT_ELIGIBLE, RATE_MISMATCH or
        DUPLICATE matching the adjudication; VOID requires VOIDED and an existing
        remittance_id whose current decision is PAID, and it is terminal. Omit
        remittance_id to create a new REM-YYYY-MM-NNN remittance; supply it to add a
        correction version naming this claim version.

        Args:
            claim_id: Held attendance claim business ID being adjudicated.
            claim_version: Exact held claim version; must be the current highest version.
            decision: PAID, DENIED, or VOID.
            reason_code: Omit or null for PAID; NOT_ELIGIBLE, RATE_MISMATCH or DUPLICATE for
                DENIED; VOIDED for VOID.
            remittance_id: Existing remittance to version; omit to create a new one.

        Returns:
            The ten wire keys remittance_id, remittance_version, claim_id, claim_version,
            provider_site_id, decision, paid_amount, reason_code, paid_date and
            remittance_at; otherwise a success-false error envelope with no state change.
        """
        if not isinstance(claim_id, str) or not claim_id.strip():
            return _error("VALIDATION_ERROR", "claim_id must be a non-empty string.", "claim_id")
        if not isinstance(claim_version, int) or isinstance(claim_version, bool) or claim_version < 1:
            return _error("VALIDATION_ERROR", "claim_version must be an integer of at least 1.", "claim_version")
        if decision not in DECISIONS:
            return _error("VALIDATION_ERROR", "decision must be PAID, DENIED or VOID.", "decision")
        if reason_code is not None and not isinstance(reason_code, str):
            return _error("VALIDATION_ERROR", "reason_code must be a string or null.", "reason_code")
        if remittance_id is not None and (
            not isinstance(remittance_id, str) or not remittance_id.strip()
        ):
            return _error(
                "VALIDATION_ERROR",
                "remittance_id must be a non-empty string when supplied; omit it to create a new remittance.",
                "remittance_id",
            )

        claim = self.config.attendance_claims.get(_claim_key(claim_id, claim_version))
        if claim is None:
            return _error(
                "CLAIM_NOT_FOUND",
                f"No attendance claim {claim_id} version {claim_version} is held by this office.",
                "claim_version",
            )
        if not self._is_current_claim(claim):
            newest = self._current_claim(claim_id)
            newest_version = newest.claim_version if newest is not None else claim_version
            return _error(
                "CLAIM_VERSION_NOT_CURRENT",
                f"Attendance claim {claim_id} version {claim_version} is superseded; the current version is "
                f"{newest_version}. Adjudicate the current version.",
                "claim_version",
            )

        if claim.claim_status == "WITHDRAWN":
            if decision != "VOID":
                return _error(
                    "CLAIM_WITHDRAWN",
                    f"Claim {claim_id} version {claim_version} is WITHDRAWN; only a VOID of an existing PAID "
                    "remittance can be exported for it.",
                    "claim_id",
                )
            if remittance_id is None:
                return _error(
                    "VOID_NOT_ALLOWED",
                    f"Claim {claim_id} version {claim_version} is WITHDRAWN; a VOID needs the existing PAID "
                    "remittance_id it retires.",
                    "remittance_id",
                )

        existing: Optional[RemittanceAdvice] = None
        if remittance_id is not None:
            rows = self._remittance_rows(remittance_id)
            if not rows:
                return _error(
                    "REMITTANCE_NOT_FOUND",
                    f"No remittance advice {remittance_id} is held by this office; omit remittance_id to create one.",
                    "remittance_id",
                )
            existing = max(rows, key=lambda r: r.remittance_version)
            if existing.claim_id != claim_id:
                return _error(
                    "CLAIM_ID_MISMATCH",
                    f"Remittance {remittance_id} authorizes claim {existing.claim_id}, not {claim_id}; "
                    "a different claim needs its own remittance_id.",
                    "remittance_id",
                )
            if existing.decision == "VOID":
                return _error(
                    "REMITTANCE_VOID_TERMINAL",
                    f"Remittance {remittance_id} version {existing.remittance_version} is VOID and terminal; "
                    "no further version can be exported for it.",
                    "remittance_id",
                )
        else:
            current_for_version = self._current_remittance_for_claim_version(claim_id, claim_version)
            if current_for_version is not None:
                if current_for_version.decision == "VOID":
                    return _error(
                        "REMITTANCE_VOID_TERMINAL",
                        f"Claim {claim_id} version {claim_version} already carries current VOID remittance "
                        f"{current_for_version.remittance_id}; a new remittance needs a newer claim version from the center.",
                        "claim_id",
                    )
                return _error(
                    "REMITTANCE_EXISTS",
                    f"Claim {claim_id} version {claim_version} already carries current remittance "
                    f"{current_for_version.remittance_id} version {current_for_version.remittance_version}; "
                    "supply that remittance_id to export a corrected version.",
                    "remittance_id",
                )
            if self._claim_has_current_nonvoid_remittance(claim_id):
                return _error(
                    "REMITTANCE_EXISTS",
                    f"Claim {claim_id} already has a current non-VOID remittance; supply its remittance_id "
                    "to export a new version instead of creating a new remittance.",
                    "remittance_id",
                )

        paid_amount = 0.0
        stored_reason: Optional[str] = None

        if decision == "VOID":
            if existing is None:
                return _error(
                    "VOID_NOT_ALLOWED",
                    f"Claim {claim_id} version {claim_version} was never paid; a VOID requires an existing "
                    "remittance_id whose current decision is PAID.",
                    "remittance_id",
                )
            if existing.decision != "PAID":
                return _error(
                    "VOID_NOT_ALLOWED",
                    f"Remittance {existing.remittance_id} version {existing.remittance_version} is "
                    f"{existing.decision}; only a current PAID remittance can be voided.",
                    "remittance_id",
                )
            if reason_code != "VOIDED":
                return _error(
                    "REASON_CONFLICT",
                    f"A VOID remittance must carry reason_code 'VOIDED'; got {reason_code!r}.",
                    "reason_code",
                )
            stored_reason = "VOIDED"
            paid_amount = 0.0
        elif decision == "PAID":
            if reason_code is not None:
                return _error(
                    "REASON_CONFLICT",
                    f"A PAID remittance must carry reason_code null; got {reason_code!r}.",
                    "reason_code",
                )
            evaluation = self._evaluate(claim)
            if evaluation["decision"] != "PAID":
                return _error(
                    "DECISION_CONFLICT",
                    f"Current evidence for claim {claim_id} version {claim_version} requires "
                    f"{evaluation['decision']}"
                    + (f" with reason_code {evaluation['reason_code']}" if evaluation["reason_code"] else "")
                    + "; PAID is not supported.",
                    "decision",
                )
            paid_amount = evaluation["paid_amount"]
            stored_reason = None
        else:  # DENIED
            if reason_code not in DENY_REASON_CODES:
                return _error(
                    "REASON_CONFLICT",
                    f"A DENIED remittance must carry one of {list(DENY_REASON_CODES)}; got {reason_code!r}.",
                    "reason_code",
                )
            evaluation = self._evaluate(claim)
            if evaluation["decision"] != "DENIED":
                return _error(
                    "DECISION_CONFLICT",
                    f"Current evidence for claim {claim_id} version {claim_version} supports "
                    f"{evaluation['decision']}; DENIED is not supported.",
                    "decision",
                )
            if evaluation["reason_code"] != reason_code:
                return _error(
                    "REASON_CONFLICT",
                    f"Current evidence for claim {claim_id} version {claim_version} requires reason_code "
                    f"{evaluation['reason_code']}; got {reason_code!r}.",
                    "reason_code",
                )
            paid_amount = 0.0
            stored_reason = reason_code

        if existing is not None:
            target_id = existing.remittance_id
            next_version = max(r.remittance_version for r in self._remittance_rows(target_id)) + 1
            next_sequence = self.config.remittance_seq
        else:
            target_id, next_sequence = self._allocate_remittance_id(claim.billing_month)
            next_version = 1

        row = RemittanceAdvice(
            remittance_version_key=_remittance_key(target_id, next_version),
            remittance_id=target_id,
            remittance_version=next_version,
            claim_id=claim.claim_id,
            claim_version=claim.claim_version,
            provider_site_id=claim.provider_site_id,
            decision=decision,
            paid_amount=paid_amount,
            reason_code=stored_reason,
            paid_date=self._today_denver(),
            remittance_at=self.config.current_time,
        )

        self.config.remittance_advices[row.remittance_version_key] = row
        self.config.remittance_seq = max(self.config.remittance_seq, next_sequence)
        return self._wire_payload(row)

    # ------------------------------------------------------------------ #
    # Remittance readback
    # ------------------------------------------------------------------ #

    @tool
    def get_remittance_advice(
        self, remittance_id: str, remittance_version: Optional[int] = None
    ) -> dict:
        """Read one produced remittance advice version with currentness and staleness.

        Args:
            remittance_id: Remittance advice business ID to read.
            remittance_version: Exact version; omit for the highest held version.

        Returns:
            The ten wire keys plus is_current, stale and stale_reason
            (CLAIM_VERSION_SUPERSEDED or EVIDENCE_CHANGED); otherwise a success-false
            REMITTANCE_NOT_FOUND envelope.
        """
        if not isinstance(remittance_id, str) or not remittance_id.strip():
            return _error("VALIDATION_ERROR", "remittance_id must be a non-empty string.", "remittance_id")
        if remittance_version is None:
            row = self._current_remittance(remittance_id)
        else:
            if (
                not isinstance(remittance_version, int)
                or isinstance(remittance_version, bool)
                or remittance_version < 1
            ):
                return _error(
                    "VALIDATION_ERROR",
                    "remittance_version must be an integer of at least 1.",
                    "remittance_version",
                )
            row = self.config.remittance_advices.get(_remittance_key(remittance_id, remittance_version))
        if row is None:
            suffix = "" if remittance_version is None else f" version {remittance_version}"
            return _error(
                "REMITTANCE_NOT_FOUND",
                f"No remittance advice {remittance_id}{suffix} is held by this office.",
                "remittance_id",
            )
        return self._remittance_payload(row)

    @tool
    def list_remittance_advices(
        self,
        claim_id: Optional[str] = None,
        provider_site_id: Optional[str] = None,
        decision: Optional[Literal["PAID", "DENIED", "VOID"]] = None,
        current_only: bool = True,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List produced remittance advice versions with filters, paging and staleness.

        Filters combine with AND. Rows are sorted by remittance_at descending, then
        remittance_id ascending, then remittance_version descending.

        Args:
            claim_id: Optional attendance claim ID filter.
            provider_site_id: Optional provider site ID filter.
            decision: Optional PAID, DENIED or VOID filter.
            current_only: When true (default) return only the highest version per remittance_id.
            page: One-based page number, default 1.
            page_size: Rows per page, 1 through 100, default 20.

        Returns:
            items (each shaped like get_remittance_advice) plus page, page_size and total;
            otherwise a success-false error envelope for invalid filters or paging.
        """
        if claim_id is not None and not isinstance(claim_id, str):
            return _error("VALIDATION_ERROR", "claim_id filter must be a string.", "claim_id")
        if provider_site_id is not None and not isinstance(provider_site_id, str):
            return _error(
                "VALIDATION_ERROR", "provider_site_id filter must be a string.", "provider_site_id"
            )
        if decision is not None and decision not in DECISIONS:
            return _error("VALIDATION_ERROR", "decision filter must be PAID, DENIED or VOID.", "decision")
        if not isinstance(current_only, bool):
            return _error("VALIDATION_ERROR", "current_only must be a boolean.", "current_only")
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return _error("VALIDATION_ERROR", "page must be an integer of at least 1.", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
            return _error("VALIDATION_ERROR", "page_size must be an integer from 1 through 100.", "page_size")

        rows = list(self.config.remittance_advices.values())
        if current_only:
            rows = [r for r in rows if self._is_current_remittance(r)]
        if claim_id is not None:
            rows = [r for r in rows if r.claim_id == claim_id]
        if provider_site_id is not None:
            rows = [r for r in rows if r.provider_site_id == provider_site_id]
        if decision is not None:
            rows = [r for r in rows if r.decision == decision]

        rows.sort(key=lambda r: (r.remittance_id, -r.remittance_version))
        rows.sort(key=lambda r: r.remittance_at, reverse=True)

        total = len(rows)
        start = (page - 1) * page_size
        page_rows = rows[start : start + page_size]
        return {
            "items": [self._remittance_payload(r) for r in page_rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    # ------------------------------------------------------------------ #
    # Local case administration
    # ------------------------------------------------------------------ #

    @tool
    def set_child_rate_basis(
        self,
        child_id: str,
        county_code: Literal["JUNIPER-CO"],
        care_level: Literal["INFANT", "TODDLER", "PRESCHOOL"],
        status: Literal["ACTIVE", "INACTIVE"],
        effective_start_date: Optional[str] = None,
        effective_end_date: Optional[str] = None,
    ) -> dict:
        """Create or replace the local child rate basis used for eligibility and rate lookup.

        This is this office's own case administration, not enrollment or a peer wire. It
        never rewrites or voids existing claims or remittances, but can make a current
        remittance stale on read.

        Args:
            child_id: Child whose rate basis is created or replaced; unique local key.
            county_code: JUNIPER-CO, the only county served by this office.
            care_level: INFANT, TODDLER or PRESCHOOL; selects the CCDF-CO-2026 rate row.
            status: ACTIVE or INACTIVE; only ACTIVE supports eligibility.
            effective_start_date: First covered Denver date YYYY-MM-DD; omit for open start.
            effective_end_date: Last covered Denver date YYYY-MM-DD; omit for open end.

        Returns:
            The stored basis with child_id, county_code, care_level, both effective dates
            and status; otherwise a success-false error envelope with no state change.
        """
        if not isinstance(child_id, str) or not child_id.strip():
            return _error("VALIDATION_ERROR", "child_id must be a non-empty string.", "child_id")
        if county_code != COUNTY_CODE:
            return _error(
                "VALIDATION_ERROR",
                f"county_code must be {COUNTY_CODE}, the only county served by this office.",
                "county_code",
            )
        if care_level not in CARE_LEVELS:
            return _error(
                "VALIDATION_ERROR", f"care_level must be one of {list(CARE_LEVELS)}.", "care_level"
            )
        if status not in ("ACTIVE", "INACTIVE"):
            return _error("VALIDATION_ERROR", "status must be ACTIVE or INACTIVE.", "status")

        start_text: Optional[str] = None
        end_text: Optional[str] = None
        if effective_start_date is not None:
            parsed_start = _parse_date(effective_start_date)
            if parsed_start is None:
                return _error(
                    "VALIDATION_ERROR",
                    "effective_start_date must be a calendar date in YYYY-MM-DD form.",
                    "effective_start_date",
                )
            start_text = parsed_start.isoformat()
        if effective_end_date is not None:
            parsed_end = _parse_date(effective_end_date)
            if parsed_end is None:
                return _error(
                    "VALIDATION_ERROR",
                    "effective_end_date must be a calendar date in YYYY-MM-DD form.",
                    "effective_end_date",
                )
            end_text = parsed_end.isoformat()
        if start_text is not None and end_text is not None and start_text > end_text:
            return _error(
                "VALIDATION_ERROR",
                f"effective_start_date {start_text} is after effective_end_date {end_text}; "
                "accepted input needs start on or before end.",
                "effective_start_date",
            )

        basis = ChildRateBasis(
            child_id=child_id,
            county_code=county_code,
            care_level=care_level,
            effective_start_date=start_text,
            effective_end_date=end_text,
            status=status,
        )
        self.config.child_rate_bases[child_id] = basis
        return self._basis_payload(basis)

    @tool
    def list_child_rate_bases(
        self,
        child_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "INACTIVE"]] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List local child rate bases for audit and discovery.

        Args:
            child_id: Optional child ID filter.
            status: Optional ACTIVE or INACTIVE filter.
            page: One-based page number, default 1.
            page_size: Rows per page, 1 through 100, default 50.

        Returns:
            items (child_id, county_code, care_level, effective_start_date,
            effective_end_date, status) plus page, page_size and total; otherwise a
            success-false error envelope for invalid filters or paging.
        """
        if child_id is not None and not isinstance(child_id, str):
            return _error("VALIDATION_ERROR", "child_id filter must be a string.", "child_id")
        if status is not None and status not in ("ACTIVE", "INACTIVE"):
            return _error("VALIDATION_ERROR", "status filter must be ACTIVE or INACTIVE.", "status")
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return _error("VALIDATION_ERROR", "page must be an integer of at least 1.", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
            return _error("VALIDATION_ERROR", "page_size must be an integer from 1 through 100.", "page_size")

        rows = list(self.config.child_rate_bases.values())
        if child_id is not None:
            rows = [b for b in rows if b.child_id == child_id]
        if status is not None:
            rows = [b for b in rows if b.status == status]
        rows.sort(key=lambda b: b.child_id)

        total = len(rows)
        start = (page - 1) * page_size
        page_rows = rows[start : start + page_size]
        return {
            "items": [self._basis_payload(b) for b in page_rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    # ------------------------------------------------------------------ #
    # Reference reads
    # ------------------------------------------------------------------ #

    @tool
    def list_rate_schedule(
        self,
        county_code: Literal["JUNIPER-CO"],
        care_level: Optional[Literal["INFANT", "TODDLER", "PRESCHOOL"]] = None,
        billing_month: Optional[str] = None,
    ) -> dict:
        """Read the seeded CCDF-CO-2026 rate rows used for rate checks and payment math.

        Args:
            county_code: JUNIPER-CO, the only county served by this office.
            care_level: Optional INFANT, TODDLER or PRESCHOOL filter.
            billing_month: Optional YYYY-MM month; selects rows effective on its first day.

        Returns:
            items with schedule_code, county_code, care_level, both effective dates and
            max_hourly_rate; otherwise a success-false error envelope for invalid filters.
        """
        if county_code != COUNTY_CODE:
            return _error(
                "VALIDATION_ERROR",
                f"county_code must be {COUNTY_CODE}, the only county served by this office.",
                "county_code",
            )
        if care_level is not None and care_level not in CARE_LEVELS:
            return _error(
                "VALIDATION_ERROR", f"care_level filter must be one of {list(CARE_LEVELS)}.", "care_level"
            )
        first_of_month: Optional[str] = None
        if billing_month is not None:
            month = _parse_month(billing_month)
            if month is None:
                return _error(
                    "VALIDATION_ERROR", "billing_month must be a YYYY-MM month.", "billing_month"
                )
            first_of_month = f"{month}-01"

        rows = list(self.config.rate_schedule_entries.values())
        rows = [e for e in rows if e.county_code == county_code]
        if care_level is not None:
            rows = [e for e in rows if e.care_level == care_level]
        if first_of_month is not None:
            rows = [
                e
                for e in rows
                if e.effective_start_date <= first_of_month <= e.effective_end_date
            ]
        rows.sort(key=lambda e: (e.care_level, e.effective_start_date))
        return {"items": [self._rate_payload(e) for e in rows]}

    @tool
    def list_provider_sites(self, provider_site_id: Optional[str] = None) -> dict:
        """Read the seeded provider site reference for network and county checks.

        Args:
            provider_site_id: Optional provider site ID filter; MGEL-0142 is the seeded site.

        Returns:
            items with provider_site_id, legal_name, county_code, in_network and both
            effective dates; otherwise a success-false error envelope for an invalid filter.
        """
        if provider_site_id is not None and not isinstance(provider_site_id, str):
            return _error(
                "VALIDATION_ERROR", "provider_site_id filter must be a string.", "provider_site_id"
            )
        rows = list(self.config.provider_sites.values())
        if provider_site_id is not None:
            rows = [s for s in rows if s.provider_site_id == provider_site_id]
        rows.sort(key=lambda s: s.provider_site_id)
        return {"items": [self._site_payload(s) for s in rows]}


DATABASE_SCHEMA = [
    AttendanceClaim,
    RemittanceAdvice,
    ChildRateBasis,
    RateScheduleEntry,
    ProviderSite,
    PinecrestChildSubsidyState,
]

TOOL_CLASS = PinecrestChildSubsidy
