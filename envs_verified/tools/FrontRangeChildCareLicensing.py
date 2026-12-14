"""FrontRangeChildCareLicensing — Colorado state child care licensing inspector's desk.

Juniper County, Colorado licensing office for the 2026-27 program year. It receives
Maple Grove Early Learning's versioned license applications for provider site
MGEL-0142, records site/capacity review evidence, and exports versioned license
decisions (APPROVED / CONDITIONAL / DENIED / REVOKED) back to the center.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Set
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

DENVER = ZoneInfo("America/Denver")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SITE_ID = "MGEL-0142"
DECISIONS = ("APPROVED", "CONDITIONAL", "DENIED", "REVOKED")
TERMINAL_DECISIONS = ("DENIED", "REVOKED")


# --------------------------------------------------------------------------- #
# small pure helpers
# --------------------------------------------------------------------------- #
def _err(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _parse_ts(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def _format_ts(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    if dt.microsecond:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value):
    if not isinstance(value, str) or not DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _date_value(value, field: str):
    if value is None:
        return None, _err("missing_field", f"{field} is required for this decision.", field)
    if not isinstance(value, str):
        return None, _err("invalid_argument", f"{field} must be a YYYY-MM-DD string.", field)
    parsed = _parse_date(value)
    if parsed is None:
        return None, _err("invalid_date", f"{field} must be a valid YYYY-MM-DD date in America/Denver.", field)
    return parsed, None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class _UnsetType:
    """Sentinel distinguishing an omitted optional argument from an explicit null."""

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return "UNSET"


_UNSET = _UnsetType()


# --------------------------------------------------------------------------- #
# database schema
# --------------------------------------------------------------------------- #
class LicenseApplicationReceipt(BaseModel):
    application_id: str = Field(default="", description="Business ID supplied by the center; groups all versions of one application.")
    application_version: int = Field(default=1, ge=1, description="Version within application_id; the highest received version is current.")
    provider_site_id: Literal["MGEL-0142"] = Field(default="MGEL-0142", description="Provider site named on the wire; only MGEL-0142 is accepted.")
    provider_legal_name: str = Field(default="", description="Legal name supplied by the center on this application version.")
    license_type: Literal["CENTER-LICENSED"] = Field(default="CENTER-LICENSED", description="License type named on the wire; only CENTER-LICENSED is accepted.")
    requested_capacity: int = Field(default=0, ge=0, description="Children requested by the center; upper bound for licensed_capacity.")
    age_range: str = Field(default="", description="Free-text age range supplied by the center; no closed catalog is applied.")
    site_address: str = Field(default="", description="Site address supplied on this application version.")
    submitted_date: str = Field(default="", description="YYYY-MM-DD in America/Denver; the Denver calendar date of submitted_at.")
    application_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(default="SUBMITTED", description="SUBMITTED or WITHDRAWN as sent by the center.")
    submitted_at: str = Field(default="", description="ISO 8601 UTC version event time supplied by the center.")
    received_at: str = Field(default="", description="ISO 8601 UTC local receipt time; local audit only, not a wire field.")


class SiteCapacityReview(BaseModel):
    review_id: str = Field(default="", description="Local review identifier; not on the wire.")
    application_id: str = Field(default="", description="Application chain reviewed.")
    application_version: int = Field(default=1, ge=1, description="Exact application version reviewed; evidence does not carry to another version.")
    provider_site_id: Literal["MGEL-0142"] = Field(default="MGEL-0142", description="Derived from the application receipt; always MGEL-0142.")
    observed_site_address: str = Field(default="", description="Site address observed during the review.")
    indoor_play_space_sq_ft: float = Field(default=0.0, ge=0, description="Observed usable indoor space in decimal square feet; illustrative local evidence.")
    outdoor_play_space_sq_ft: float = Field(default=0.0, ge=0, description="Observed usable outdoor space in decimal square feet; illustrative local evidence.")
    capacity_finding: int = Field(default=0, ge=0, description="Children the reviewer finds supportable; upper bound for a grant's licensed_capacity.")
    reviewed_at: str = Field(default="", description="ISO 8601 UTC current_time when the review was recorded.")
    review_sequence: int = Field(default=0, ge=0, description="Local monotonic sequence; the highest sequence for an application version is the current review.")


class License(BaseModel):
    license_id: str = Field(default="", description="Agency business key shared by all decision versions of one license.")
    application_id: str = Field(default="", description="Application chain fixed at first export.")
    provider_site_id: Literal["MGEL-0142"] = Field(default="MGEL-0142", description="Always MGEL-0142.")
    license_type: Literal["CENTER-LICENSED"] = Field(default="CENTER-LICENSED", description="Always CENTER-LICENSED.")
    current_decision_version: int = Field(default=1, ge=1, description="Highest sent decision_version for this license_id.")


class LicenseDecisionVersion(BaseModel):
    draft_id: str = Field(default="", description="Local record identifier for a draft or sent version; not on the wire.")
    status: Literal["DRAFT", "SENT"] = Field(default="DRAFT", description="DRAFT (editable) or SENT (immutable).")
    license_id: str = Field(default="", description="Business license key shared by all versions of one license.")
    decision_version: Optional[int] = Field(default=None, ge=1, description="Assigned at export; null while DRAFT.")
    application_id: str = Field(default="", description="Application chain cited by the decision; matches the license application_id.")
    application_version: int = Field(default=1, ge=1, description="Exact application version this decision authorizes.")
    provider_site_id: Literal["MGEL-0142"] = Field(default="MGEL-0142", description="Derived from the cited application; always MGEL-0142.")
    decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"] = Field(default="APPROVED", description="APPROVED, CONDITIONAL, DENIED or REVOKED.")
    effective_date: Optional[str] = Field(default=None, description="YYYY-MM-DD in America/Denver; null while unset.")
    expiration_date: Optional[str] = Field(default=None, description="YYYY-MM-DD in America/Denver; equal to effective_date for DENIED and REVOKED.")
    licensed_capacity: Optional[int] = Field(default=None, ge=0, description="Children authorized; 0 for DENIED and REVOKED, null while unset.")
    conditions: List[str] = Field(default_factory=list, description="Free-text condition strings; non-empty for CONDITIONAL, empty otherwise.")
    decision_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export time; null while DRAFT.")
    review_id: Optional[str] = Field(default=None, description="Local review basis used for APPROVED, CONDITIONAL or DENIED; null for REVOKED.")


class ProviderSite(BaseModel):
    provider_site_id: str = Field(default="MGEL-0142", description="MGEL-0142.")
    name: str = Field(default="Maple Grove Early Learning", description="Maple Grove Early Learning.")
    county_code: str = Field(default="JUNIPER-CO", description="JUNIPER-CO.")


class County(BaseModel):
    county_code: str = Field(default="JUNIPER-CO", description="JUNIPER-CO.")
    name: str = Field(default="Juniper County", description="Juniper County.")
    state: str = Field(default="CO", description="CO.")
    time_zone: str = Field(default="America/Denver", description="America/Denver; governs all calendar-date calculations.")


class ProgramYear(BaseModel):
    program_code: str = Field(default="JCC-2026-27", description="JCC-2026-27.")
    start_date: str = Field(default="2026-07-01", description="2026-07-01.")
    end_date: str = Field(default="2027-06-30", description="2027-06-30.")
    time_zone: str = Field(default="America/Denver", description="America/Denver.")


class LicenseType(BaseModel):
    license_type: str = Field(default="CENTER-LICENSED", description="CENTER-LICENSED.")
    name: str = Field(default="Child Care Center License", description="Child Care Center License.")


def _seed_provider_sites() -> Dict[str, ProviderSite]:
    site = ProviderSite()
    return {site.provider_site_id: site}


def _seed_counties() -> Dict[str, County]:
    county = County()
    return {county.county_code: county}


def _seed_program_years() -> Dict[str, ProgramYear]:
    year = ProgramYear()
    return {year.program_code: year}


def _seed_license_types() -> Dict[str, LicenseType]:
    ltype = LicenseType()
    return {ltype.license_type: ltype}


class FrontRangeChildCareLicensingState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="ISO 8601 UTC clock owned by the runtime; tools read it and never advance it.")
    license_applications: Dict[str, LicenseApplicationReceipt] = Field(default_factory=dict, description="Received application versions keyed by application_id::application_version.")
    reviews: Dict[str, SiteCapacityReview] = Field(default_factory=dict, description="Recorded site and capacity reviews keyed by review_id.")
    licenses: Dict[str, License] = Field(default_factory=dict, description="Local license records keyed by license_id.")
    decisions: Dict[str, LicenseDecisionVersion] = Field(default_factory=dict, description="Decision drafts and sent versions keyed by draft_id.")
    provider_sites: Dict[str, ProviderSite] = Field(default_factory=_seed_provider_sites, description="Seeded provider site catalog keyed by provider_site_id.")
    counties: Dict[str, County] = Field(default_factory=_seed_counties, description="Seeded county catalog keyed by county_code.")
    program_years: Dict[str, ProgramYear] = Field(default_factory=_seed_program_years, description="Seeded program year catalog keyed by program_code.")
    license_types: Dict[str, LicenseType] = Field(default_factory=_seed_license_types, description="Seeded license type catalog keyed by license_type.")
    review_seq: int = Field(default=0, ge=0, description="Counter for local review identifiers.")
    draft_seq: int = Field(default=0, ge=0, description="Counter for local decision draft identifiers.")


DATABASE_SCHEMA = [
    LicenseApplicationReceipt,
    SiteCapacityReview,
    License,
    LicenseDecisionVersion,
    ProviderSite,
    County,
    ProgramYear,
    LicenseType,
    FrontRangeChildCareLicensingState,
]


AUTHORING_POLICY = {
    "seed": [
        "/provider_sites",
        "/counties",
        "/program_years",
        "/license_types",
    ],
    "advance": [],
    "protected": [
        "/license_applications",
        "/reviews",
        "/licenses",
        "/decisions",
        "/review_seq",
        "/draft_seq",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain link check for authored state; path permissions stay with the host."""
    apps = after.get("license_applications") or {}
    reviews = after.get("reviews") or {}
    licenses = after.get("licenses") or {}
    decisions = after.get("decisions") or {}

    app_sites = {}
    for app in apps.values():
        app_sites[(app.get("application_id"), app.get("application_version"))] = app.get("provider_site_id")
    held = set(app_sites)

    for review in reviews.values():
        pair = (review.get("application_id"), review.get("application_version"))
        if pair not in held:
            raise ValueError(
                f"review {review.get('review_id')} cites application {pair[0]} version {pair[1]} that is not held; "
                f"author that application version first."
            )
        expected = app_sites[pair]
        if review.get("provider_site_id") != expected:
            raise ValueError(
                f"review {review.get('review_id')} provider_site_id {review.get('provider_site_id')} does not match "
                f"application {pair[0]} v{pair[1]} site {expected}; use {expected}."
            )

    for lic in licenses.values():
        if not any(app.get("application_id") == lic.get("application_id") for app in apps.values()):
            raise ValueError(
                f"license {lic.get('license_id')} cites application {lic.get('application_id')} that is not held; "
                f"author at least one version of that application."
            )

    for dec in decisions.values():
        pair = (dec.get("application_id"), dec.get("application_version"))
        if pair not in held:
            raise ValueError(
                f"decision {dec.get('draft_id')} cites application {pair[0]} version {pair[1]} that is not held; "
                f"author that application version first."
            )
        expected = app_sites[pair]
        if dec.get("provider_site_id") != expected:
            raise ValueError(
                f"decision {dec.get('draft_id')} provider_site_id {dec.get('provider_site_id')} does not match "
                f"application {pair[0]} v{pair[1]} site {expected}; use {expected}."
            )
        if dec.get("status") == "SENT":
            lic = licenses.get(dec.get("license_id"))
            if lic is None:
                raise ValueError(
                    f"sent decision {dec.get('draft_id')} has no license {dec.get('license_id')}; "
                    f"author the license record for that license_id."
                )
            if lic.get("application_id") != dec.get("application_id"):
                raise ValueError(
                    f"sent decision {dec.get('draft_id')} cites application {dec.get('application_id')} but license "
                    f"{lic.get('license_id')} belongs to application {lic.get('application_id')}."
                )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class FrontRangeChildCareLicensing:
    """State child care licensing inspector's desk for Juniper County, Colorado."""

    def __init__(self, config: dict):
        self.config = FrontRangeChildCareLicensingState(**config)

    # ---------------------------- internal helpers ---------------------------- #
    def _now(self) -> datetime:
        parsed = _parse_ts(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
        return parsed

    def _now_wire(self) -> str:
        return _format_ts(self._now())

    def _denver_date(self, dt: Optional[datetime] = None) -> str:
        return (dt or self._now()).astimezone(DENVER).date().isoformat()

    @staticmethod
    def _app_key(application_id: str, application_version: int) -> str:
        return f"{application_id}::{application_version}"

    def _find_app(self, application_id: str, application_version: int) -> Optional[LicenseApplicationReceipt]:
        return self.config.license_applications.get(self._app_key(application_id, application_version))

    def _current_app_version(self, application_id: str) -> Optional[int]:
        versions = [
            r.application_version
            for r in self.config.license_applications.values()
            if r.application_id == application_id
        ]
        return max(versions) if versions else None

    def _is_current_app_version(self, application_id: str, application_version: int) -> bool:
        return self._current_app_version(application_id) == application_version

    def _current_review(self, application_id: str, application_version: int) -> Optional[SiteCapacityReview]:
        rows = [
            rv
            for rv in self.config.reviews.values()
            if rv.application_id == application_id and rv.application_version == application_version
        ]
        if not rows:
            return None
        return max(rows, key=lambda rv: (rv.review_sequence, rv.review_id))

    def _sent_decisions(self, license_id: str) -> List[LicenseDecisionVersion]:
        return [
            d
            for d in self.config.decisions.values()
            if d.license_id == license_id and d.status == "SENT" and d.decision_version is not None
        ]

    def _max_sent_version(self, license_id: str) -> int:
        versions = [d.decision_version for d in self._sent_decisions(license_id)]
        return max(versions) if versions else 0

    def _current_decision(self, license_id: str) -> Optional[LicenseDecisionVersion]:
        sent = self._sent_decisions(license_id)
        if not sent:
            return None
        return max(sent, key=lambda d: (d.decision_version, d.draft_id))

    def _license_terminal(self, license: License) -> bool:
        current = self._current_decision(license.license_id)
        return current is not None and current.decision in TERMINAL_DECISIONS

    def _next_local_id(self, prefix: str, seq_field: str, taken: Set[str]) -> str:
        number = getattr(self.config, seq_field)
        year = self._now().astimezone(DENVER).year
        while True:
            number += 1
            candidate = f"{prefix}-{year}-{number:04d}"
            if candidate not in taken:
                break
        setattr(self.config, seq_field, number)
        return candidate

    # ------------------------------- serializers ------------------------------ #
    def _app_row(self, receipt: LicenseApplicationReceipt) -> dict:
        return {
            "application_id": receipt.application_id,
            "application_version": receipt.application_version,
            "provider_site_id": receipt.provider_site_id,
            "provider_legal_name": receipt.provider_legal_name,
            "license_type": receipt.license_type,
            "requested_capacity": receipt.requested_capacity,
            "age_range": receipt.age_range,
            "site_address": receipt.site_address,
            "submitted_date": receipt.submitted_date,
            "application_status": receipt.application_status,
            "submitted_at": receipt.submitted_at,
            "received_at": receipt.received_at,
            "is_current_version": self._is_current_app_version(receipt.application_id, receipt.application_version),
        }

    def _review_row(self, review: SiteCapacityReview) -> dict:
        current = self._current_review(review.application_id, review.application_version)
        return {
            "review_id": review.review_id,
            "application_id": review.application_id,
            "application_version": review.application_version,
            "provider_site_id": review.provider_site_id,
            "observed_site_address": review.observed_site_address,
            "indoor_play_space_sq_ft": review.indoor_play_space_sq_ft,
            "outdoor_play_space_sq_ft": review.outdoor_play_space_sq_ft,
            "capacity_finding": review.capacity_finding,
            "reviewed_at": review.reviewed_at,
            "is_current_review": current is not None and current.review_id == review.review_id,
        }

    @staticmethod
    def _wire_decision(decision: LicenseDecisionVersion) -> dict:
        return {
            "license_id": decision.license_id,
            "decision_version": decision.decision_version,
            "application_id": decision.application_id,
            "application_version": decision.application_version,
            "provider_site_id": decision.provider_site_id,
            "decision": decision.decision,
            "effective_date": decision.effective_date,
            "expiration_date": decision.expiration_date,
            "licensed_capacity": decision.licensed_capacity,
            "conditions": list(decision.conditions),
            "decision_at": decision.decision_at,
        }

    def _decision_row(self, decision: LicenseDecisionVersion) -> dict:
        row = {
            "draft_id": decision.draft_id,
            "status": decision.status,
            "license_id": decision.license_id,
            "decision_version": decision.decision_version,
            "application_id": decision.application_id,
            "application_version": decision.application_version,
            "provider_site_id": decision.provider_site_id,
            "decision": decision.decision,
            "effective_date": decision.effective_date,
            "expiration_date": decision.expiration_date,
            "licensed_capacity": decision.licensed_capacity,
            "conditions": list(decision.conditions),
            "decision_at": decision.decision_at,
            "is_current_decision": (
                decision.status == "SENT"
                and decision.decision_version is not None
                and decision.decision_version == self._max_sent_version(decision.license_id)
            ),
            "application_version_is_current": self._is_current_app_version(
                decision.application_id, decision.application_version
            ),
            "review_id": decision.review_id,
        }
        return row

    def _draft_row(self, decision: LicenseDecisionVersion) -> dict:
        row = self._decision_row(decision)
        row["projected_decision_version"] = self._max_sent_version(decision.license_id) + 1
        return row

    # --------------------------- shared rule evaluator ------------------------ #
    def _evaluate_decision(
        self,
        license_id: str,
        application_id: str,
        application_version: int,
        decision: str,
        effective_date: Optional[str],
        expiration_date: Optional[str],
        licensed_capacity: Optional[int],
        conditions: List[str],
    ):
        """Validate one complete decision record. Returns (payload, error)."""
        if decision not in DECISIONS:
            return None, _err(
                "invalid_decision",
                "decision must be APPROVED, CONDITIONAL, DENIED or REVOKED.",
                "decision",
            )
        application = self._find_app(application_id, application_version)
        if application is None:
            return None, _err(
                "application_version_not_found",
                f"Application {application_id} version {application_version} has not been received.",
                "application_version",
            )
        if not self._is_current_app_version(application_id, application_version):
            return None, _err(
                "application_version_not_current",
                f"Application {application_id} version {application_version} is not current; "
                f"current version is {self._current_app_version(application_id)}.",
                "application_version",
            )

        license = self.config.licenses.get(license_id)
        if license is not None:
            if license.application_id != application_id:
                return None, _err(
                    "license_application_mismatch",
                    f"License {license_id} belongs to application {license.application_id}; "
                    f"a different application_id needs a different license_id.",
                    "application_id",
                )
            current = self._current_decision(license_id)
            if current is not None and current.decision in TERMINAL_DECISIONS:
                return None, _err(
                    "license_terminal",
                    f"License {license_id} is closed by decision version {current.decision_version} "
                    f"({current.decision}); no further decision version can be issued for it.",
                    "license_id",
                )
            if decision == "DENIED":
                return None, _err(
                    "decision_not_allowed",
                    f"DENIED can only be the first decision of a new license_id; license {license_id} "
                    f"already carries decision version {current.decision_version if current else 1}.",
                    "decision",
                )
        else:
            if decision == "REVOKED":
                return None, _err(
                    "license_not_found",
                    f"REVOKED requires an existing license_id carrying an APPROVED or CONDITIONAL decision; "
                    f"license {license_id} does not exist.",
                    "license_id",
                )
            active = [lic for lic in self.config.licenses.values() if not self._license_terminal(lic)]
            if active:
                return None, _err(
                    "active_license_exists",
                    f"Provider site {SITE_ID} already has non-terminal license {active[0].license_id}; "
                    f"a new license_id is allowed only after that license is terminal.",
                    "license_id",
                )
            for prior in self.config.licenses.values():
                if prior.application_id != application_id:
                    continue
                prior_current = self._current_decision(prior.license_id)
                if prior_current is not None and prior_current.decision == "DENIED":
                    return None, _err(
                        "application_closed",
                        f"Application {application_id} was denied under license {prior.license_id}; "
                        f"re-application requires a new application_id and a new license_id.",
                        "application_id",
                    )

        review_id: Optional[str] = None
        if decision in ("APPROVED", "CONDITIONAL", "DENIED"):
            if application.application_status != "SUBMITTED":
                return None, _err(
                    "application_withdrawn",
                    f"Application {application_id} version {application_version} is WITHDRAWN; "
                    f"only a REVOKED decision may cite it.",
                    "application_status",
                )
            review = self._current_review(application_id, application_version)
            if review is None:
                return None, _err(
                    "review_not_found",
                    f"A current site and capacity review is required for application {application_id} "
                    f"version {application_version}; record one with record_site_capacity_review.",
                    "application_version",
                )
            review_id = review.review_id
        else:
            review = None

        if decision in ("APPROVED", "CONDITIONAL"):
            effective, error = _date_value(effective_date, "effective_date")
            if error is not None:
                return None, error
            expiration, error = _date_value(expiration_date, "expiration_date")
            if error is not None:
                return None, error
            if effective > expiration:
                return None, _err(
                    "invalid_date_window",
                    f"effective_date {effective.isoformat()} must not be after expiration_date "
                    f"{expiration.isoformat()}.",
                    "expiration_date",
                )
            if licensed_capacity is None:
                return None, _err(
                    "licensed_capacity_required",
                    "licensed_capacity is required for APPROVED and CONDITIONAL decisions.",
                    "licensed_capacity",
                )
            if not _is_int(licensed_capacity):
                return None, _err(
                    "invalid_argument",
                    "licensed_capacity must be an integer number of children.",
                    "licensed_capacity",
                )
            if licensed_capacity < 0:
                return None, _err(
                    "invalid_capacity",
                    "licensed_capacity must be zero or greater.",
                    "licensed_capacity",
                )
            if licensed_capacity > application.requested_capacity:
                return None, _err(
                    "capacity_exceeds_requested",
                    f"licensed_capacity {licensed_capacity} exceeds requested_capacity "
                    f"{application.requested_capacity} on application {application_id} "
                    f"version {application_version}.",
                    "licensed_capacity",
                )
            if review is not None and licensed_capacity > review.capacity_finding:
                return None, _err(
                    "capacity_exceeds_review",
                    f"licensed_capacity {licensed_capacity} exceeds review {review.review_id} capacity_finding "
                    f"{review.capacity_finding}.",
                    "licensed_capacity",
                )
            if decision == "CONDITIONAL":
                if not conditions:
                    return None, _err(
                        "conditions_required",
                        "A CONDITIONAL decision requires a non-empty conditions array.",
                        "conditions",
                    )
                if any((not isinstance(item, str)) or not item.strip() for item in conditions):
                    return None, _err(
                        "invalid_conditions",
                        "Every condition must be a non-empty string.",
                        "conditions",
                    )
            else:
                if conditions:
                    return None, _err(
                        "invalid_conditions",
                        "An APPROVED decision must carry an empty conditions array.",
                        "conditions",
                    )
            revoked_dates = []
            for other in self.config.decisions.values():
                if other.status != "SENT" or other.decision != "REVOKED":
                    continue
                if other.license_id == license_id:
                    continue
                parsed = _parse_date(other.effective_date) if other.effective_date else None
                if parsed is not None:
                    revoked_dates.append(parsed)
            if revoked_dates and effective < max(revoked_dates):
                return None, _err(
                    "effective_date_before_prior_revocation",
                    f"effective_date {effective.isoformat()} must be on or after the latest prior REVOKED "
                    f"effective_date {max(revoked_dates).isoformat()} so licensed-capacity periods do not overlap.",
                    "effective_date",
                )
            return {
                "provider_site_id": application.provider_site_id,
                "decision": decision,
                "effective_date": effective.isoformat(),
                "expiration_date": expiration.isoformat(),
                "licensed_capacity": licensed_capacity,
                "conditions": list(conditions),
                "review_id": review_id,
            }, None

        if decision == "REVOKED":
            effective, error = _date_value(effective_date, "effective_date")
            if error is not None:
                return None, error
            if conditions:
                return None, _err(
                    "invalid_conditions",
                    "A REVOKED decision must carry an empty conditions array.",
                    "conditions",
                )
            return {
                "provider_site_id": application.provider_site_id,
                "decision": decision,
                "effective_date": effective.isoformat(),
                "expiration_date": effective.isoformat(),
                "licensed_capacity": 0,
                "conditions": [],
                "review_id": None,
            }, None

        # DENIED: dates and capacity are derived from decision_at at export time.
        if conditions:
            return None, _err(
                "invalid_conditions",
                "A DENIED decision must carry an empty conditions array.",
                "conditions",
            )
        return {
            "provider_site_id": application.provider_site_id,
            "decision": decision,
            "effective_date": None,
            "expiration_date": None,
            "licensed_capacity": None,
            "conditions": [],
            "review_id": review_id,
        }, None

    # --------------------------------- tools ---------------------------------- #
    @tool
    def import_license_application(
        self,
        application_id: str,
        application_version: int,
        provider_site_id: str,
        provider_legal_name: str,
        license_type: str,
        requested_capacity: int,
        age_range: str,
        site_address: str,
        submitted_date: str,
        application_status: str,
        submitted_at: str,
    ) -> dict:
        """Receive one versioned license application from Maple Grove Early Learning.

        Stores the application version verbatim as an immutable receipt for provider site
        MGEL-0142 and refuses an exact duplicate or a conflicting re-send of the same
        application_id/application_version without writing.

        Args:
            application_id: Business application ID from the center's wire; groups all versions.
            application_version: Integer version within application_id; at least 1.
            provider_site_id: Provider site ID; only MGEL-0142 is accepted.
            provider_legal_name: Legal name supplied by the center on this version.
            license_type: License type; only CENTER-LICENSED is accepted.
            requested_capacity: Children requested; non-negative integer.
            age_range: Free-text age range supplied by the center.
            site_address: Site address supplied by the center.
            submitted_date: YYYY-MM-DD in America/Denver; must equal the Denver date of submitted_at.
            application_status: SUBMITTED or WITHDRAWN.
            submitted_at: ISO 8601 UTC version event time; not after current_time and ordered by version.

        Returns:
            The stored receipt with every wire field, plus received_at and is_current_version;
            a refusal returns an error object and leaves all state unchanged.
        """
        text_fields = (
            ("application_id", application_id),
            ("provider_site_id", provider_site_id),
            ("provider_legal_name", provider_legal_name),
            ("license_type", license_type),
            ("age_range", age_range),
            ("site_address", site_address),
            ("submitted_date", submitted_date),
            ("application_status", application_status),
            ("submitted_at", submitted_at),
        )
        for name, value in text_fields:
            if not isinstance(value, str):
                return _err("invalid_argument", f"{name} must be a string.", name)
        if not _is_int(application_version):
            return _err("invalid_argument", "application_version must be an integer.", "application_version")
        if not _is_int(requested_capacity):
            return _err("invalid_argument", "requested_capacity must be an integer.", "requested_capacity")
        if provider_site_id != SITE_ID or provider_site_id not in self.config.provider_sites:
            return _err(
                "unknown_provider_site",
                f"provider_site_id must be {SITE_ID}.",
                "provider_site_id",
            )
        if license_type not in self.config.license_types:
            accepted = ", ".join(sorted(self.config.license_types))
            return _err(
                "unknown_license_type",
                f"license_type must be one of the seeded license types: {accepted}.",
                "license_type",
            )
        if application_version < 1:
            return _err("invalid_application_version", "application_version must be at least 1.", "application_version")
        if requested_capacity < 0:
            return _err("invalid_requested_capacity", "requested_capacity must be zero or greater.", "requested_capacity")
        if application_status not in ("SUBMITTED", "WITHDRAWN"):
            return _err(
                "invalid_application_status",
                "application_status must be SUBMITTED or WITHDRAWN.",
                "application_status",
            )
        parsed_date = _parse_date(submitted_date)
        if parsed_date is None:
            return _err("invalid_date", "submitted_date must be a valid YYYY-MM-DD date.", "submitted_date")
        parsed_at = _parse_ts(submitted_at)
        if parsed_at is None:
            return _err(
                "invalid_timestamp",
                "submitted_at must be an ISO 8601 UTC timestamp such as 2026-07-22T16:30:00Z.",
                "submitted_at",
            )
        if parsed_date.isoformat() != parsed_at.astimezone(DENVER).date().isoformat():
            return _err(
                "submitted_date_mismatch",
                f"submitted_date {submitted_date} must equal the America/Denver calendar date of submitted_at "
                f"({parsed_at.astimezone(DENVER).date().isoformat()}).",
                "submitted_date",
            )
        if parsed_at > self._now():
            return _err(
                "submitted_at_in_future",
                f"submitted_at {submitted_at} is after the office clock {self._now_wire()}.",
                "submitted_at",
            )

        received_at = self._now_wire()
        stored_at = _format_ts(parsed_at)
        existing = self.config.license_applications.get(self._app_key(application_id, application_version))
        if existing is not None:
            if (
                existing.provider_site_id == provider_site_id
                and existing.provider_legal_name == provider_legal_name
                and existing.license_type == license_type
                and existing.requested_capacity == requested_capacity
                and existing.age_range == age_range
                and existing.site_address == site_address
                and existing.submitted_date == submitted_date
                and existing.application_status == application_status
                and existing.submitted_at == stored_at
            ):
                return _err(
                    "duplicate_application_version",
                    f"Application {application_id} version {application_version} has already been received.",
                    "application_version",
                )
            return _err(
                "application_version_conflict",
                f"Application {application_id} version {application_version} was already received with different "
                f"values; the center must send a higher application_version to correct it.",
                "application_version",
            )

        for other in self.config.license_applications.values():
            if other.application_id != application_id:
                continue
            other_at = _parse_ts(other.submitted_at)
            if other_at is None:
                continue
            if other.application_version < application_version and parsed_at < other_at:
                return _err(
                    "version_time_conflict",
                    f"submitted_at {stored_at} of version {application_version} precedes version "
                    f"{other.application_version} ({other.submitted_at}); a higher version cannot predate a lower one.",
                    "submitted_at",
                )
            if other.application_version > application_version and parsed_at > other_at:
                return _err(
                    "version_time_conflict",
                    f"submitted_at {stored_at} of version {application_version} is later than version "
                    f"{other.application_version} ({other.submitted_at}); a lower version cannot postdate a higher one.",
                    "submitted_at",
                )

        receipt = LicenseApplicationReceipt(
            application_id=application_id,
            application_version=application_version,
            provider_site_id=provider_site_id,
            provider_legal_name=provider_legal_name,
            license_type=license_type,
            requested_capacity=requested_capacity,
            age_range=age_range,
            site_address=site_address,
            submitted_date=submitted_date,
            application_status=application_status,
            submitted_at=stored_at,
            received_at=received_at,
        )
        self.config.license_applications[self._app_key(application_id, application_version)] = receipt
        return self._app_row(receipt)

    @tool
    def list_license_applications(
        self,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
        provider_site_id: Optional[str] = None,
        application_status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List received license application versions with every wire value and currentness.

        Read-only. Rows are sorted by application_id then application_version ascending and
        carry is_current_version, which is true only for the highest received version of its
        application_id. Filters that match nothing return an empty list; a filter value outside
        its documented vocabulary is refused with invalid_filter and writes nothing.

        Args:
            application_id: Exact application ID to filter; omit for all applications.
            application_version: Exact application version to filter; omit for all versions.
            provider_site_id: Provider site filter; only MGEL-0142 is meaningful.
            application_status: SUBMITTED or WITHDRAWN filter; omit for both.
            current_only: When true, return only the highest received version per application_id.

        Returns:
            An object with applications (each with all wire fields, received_at and
            is_current_version) and count.
        """
        if application_id is not None and not isinstance(application_id, str):
            return _err("invalid_filter", "application_id must be a string.", "application_id")
        if application_version is not None and not _is_int(application_version):
            return _err("invalid_filter", "application_version must be an integer.", "application_version")
        if provider_site_id is not None and not isinstance(provider_site_id, str):
            return _err("invalid_filter", "provider_site_id must be a string.", "provider_site_id")
        if application_status is not None and not isinstance(application_status, str):
            return _err("invalid_filter", "application_status must be a string.", "application_status")
        if application_status is not None and application_status not in ("SUBMITTED", "WITHDRAWN"):
            return _err(
                "invalid_filter",
                "application_status must be SUBMITTED or WITHDRAWN.",
                "application_status",
            )
        if not isinstance(current_only, bool):
            return _err("invalid_filter", "current_only must be a boolean.", "current_only")

        rows = []
        for receipt in self.config.license_applications.values():
            if application_id is not None and receipt.application_id != application_id:
                continue
            if application_version is not None and receipt.application_version != application_version:
                continue
            if provider_site_id is not None and receipt.provider_site_id != provider_site_id:
                continue
            if application_status is not None and receipt.application_status != application_status:
                continue
            if current_only and not self._is_current_app_version(receipt.application_id, receipt.application_version):
                continue
            rows.append(receipt)
        rows.sort(key=lambda r: (r.application_id, r.application_version))
        payload = [self._app_row(r) for r in rows]
        return {"applications": payload, "count": len(payload)}

    @tool
    def record_site_capacity_review(
        self,
        application_id: str,
        application_version: int,
        observed_site_address: str,
        indoor_play_space_sq_ft: float,
        outdoor_play_space_sq_ft: float,
        capacity_finding: int,
    ) -> dict:
        """Record site and capacity review evidence for the current version of an application.

        The cited application version must already be received, must be the highest received
        version of its application_id, and must be SUBMITTED. The review is immutable, is
        stamped with the office clock, and becomes the current review and capacity bound for
        that exact application version.

        Args:
            application_id: Application ID from list_license_applications.
            application_version: Exact current application version from list_license_applications.
            observed_site_address: Site address observed during the review.
            indoor_play_space_sq_ft: Observed usable indoor space in decimal square feet; non-negative.
            outdoor_play_space_sq_ft: Observed usable outdoor space in decimal square feet; non-negative.
            capacity_finding: Children the reviewer finds supportable; non-negative integer.

        Returns:
            An object with review (review_id, application identity, observed site facts, space
            figures, capacity_finding, reviewed_at, is_current_review).
        """
        if not isinstance(application_id, str):
            return _err("invalid_argument", "application_id must be a string.", "application_id")
        if not _is_int(application_version):
            return _err("invalid_argument", "application_version must be an integer.", "application_version")
        if not isinstance(observed_site_address, str):
            return _err("invalid_argument", "observed_site_address must be a string.", "observed_site_address")
        for name, value in (
            ("indoor_play_space_sq_ft", indoor_play_space_sq_ft),
            ("outdoor_play_space_sq_ft", outdoor_play_space_sq_ft),
        ):
            if not _is_number(value) or not math.isfinite(float(value)):
                return _err("invalid_argument", f"{name} must be a finite number of square feet.", name)
            if float(value) < 0:
                return _err("invalid_space", f"{name} must be zero or greater.", name)
        if not _is_int(capacity_finding):
            return _err("invalid_argument", "capacity_finding must be an integer children count.", "capacity_finding")
        if capacity_finding < 0:
            return _err("invalid_capacity", "capacity_finding must be zero or greater.", "capacity_finding")

        application = self._find_app(application_id, application_version)
        if application is None:
            return _err(
                "application_version_not_found",
                f"Application {application_id} version {application_version} has not been received.",
                "application_version",
            )
        if not self._is_current_app_version(application_id, application_version):
            return _err(
                "application_version_not_current",
                f"Application {application_id} version {application_version} is not current; "
                f"current version is {self._current_app_version(application_id)}.",
                "application_version",
            )
        if application.application_status != "SUBMITTED":
            return _err(
                "application_withdrawn",
                f"Application {application_id} version {application_version} is WITHDRAWN; "
                f"no site and capacity review can be recorded for it.",
                "application_status",
            )

        review_id = self._next_local_id("REV", "review_seq", set(self.config.reviews))
        existing_sequences = [
            rv.review_sequence
            for rv in self.config.reviews.values()
            if rv.application_id == application_id and rv.application_version == application_version
        ]
        next_sequence = (max(existing_sequences) if existing_sequences else 0) + 1
        review = SiteCapacityReview(
            review_id=review_id,
            application_id=application_id,
            application_version=application_version,
            provider_site_id=application.provider_site_id,
            observed_site_address=observed_site_address,
            indoor_play_space_sq_ft=float(indoor_play_space_sq_ft),
            outdoor_play_space_sq_ft=float(outdoor_play_space_sq_ft),
            capacity_finding=capacity_finding,
            reviewed_at=self._now_wire(),
            review_sequence=next_sequence,
        )
        self.config.reviews[review_id] = review
        return {"review": self._review_row(review)}

    @tool
    def list_site_capacity_reviews(
        self,
        review_id: Optional[str] = None,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
    ) -> dict:
        """List recorded site and capacity reviews, including superseded reviews.

        Read-only. Rows are sorted by review_sequence ascending and mark is_current_review,
        true only for the latest review of its application_id/application_version. Filters
        that match nothing return an empty list.

        Args:
            review_id: Exact local review ID from record_site_capacity_review; omit for all reviews.
            application_id: Application ID filter; omit for all applications.
            application_version: Exact application version filter; omit for all versions.

        Returns:
            An object with reviews (review_id, application identity, observed site facts, space
            figures, capacity_finding, reviewed_at, is_current_review) and count.
        """
        if review_id is not None and not isinstance(review_id, str):
            return _err("invalid_filter", "review_id must be a string.", "review_id")
        if application_id is not None and not isinstance(application_id, str):
            return _err("invalid_filter", "application_id must be a string.", "application_id")
        if application_version is not None and not _is_int(application_version):
            return _err("invalid_filter", "application_version must be an integer.", "application_version")

        rows = []
        for review in self.config.reviews.values():
            if review_id is not None and review.review_id != review_id:
                continue
            if application_id is not None and review.application_id != application_id:
                continue
            if application_version is not None and review.application_version != application_version:
                continue
            rows.append(review)
        rows.sort(key=lambda rv: (rv.review_sequence, rv.review_id))
        payload = [self._review_row(rv) for rv in rows]
        return {"reviews": payload, "count": len(payload)}

    @tool
    def create_license_decision_draft(
        self,
        license_id: str,
        application_id: str,
        application_version: int,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"],
        effective_date: Optional[str] = None,
        expiration_date: Optional[str] = None,
        licensed_capacity: Optional[int] = None,
        conditions: Optional[List[str]] = None,
    ) -> dict:
        """Prepare an unsent license decision draft citing a held current application version.

        APPROVED, CONDITIONAL and DENIED require the current version to be SUBMITTED and to
        have a current site/capacity review; licensed_capacity is bounded by both the requested
        capacity and the review's capacity_finding. REVOKED requires an existing license whose
        current decision is a grant and may cite a WITHDRAWN version. A new license_id is allowed
        only while site MGEL-0142 has no non-terminal license; DENIED is first-decision only.
        The draft is editable until exported.

        Args:
            license_id: Agency business license ID; a new value creates a new license on export.
            application_id: Application ID from list_license_applications; must match an existing license.
            application_version: Current application version from list_license_applications.
            decision: APPROVED, CONDITIONAL, DENIED or REVOKED.
            effective_date: YYYY-MM-DD in America/Denver; required for APPROVED, CONDITIONAL and REVOKED.
            expiration_date: YYYY-MM-DD in America/Denver; required for APPROVED and CONDITIONAL.
            licensed_capacity: Children authorized; required for APPROVED and CONDITIONAL.
            conditions: Free-text condition strings; non-empty for CONDITIONAL, empty otherwise. Defaults to [].

        Returns:
            An object with draft (draft_id, status DRAFT, license and application identity, decision,
            dates, capacity, conditions, null decision_version and decision_at, review_id and
            projected_decision_version).
        """
        if not isinstance(license_id, str):
            return _err("invalid_argument", "license_id must be a string.", "license_id")
        if not isinstance(application_id, str):
            return _err("invalid_argument", "application_id must be a string.", "application_id")
        if not _is_int(application_version):
            return _err("invalid_argument", "application_version must be an integer.", "application_version")
        if conditions is None:
            conditions = []
        if not isinstance(conditions, list) or any(not isinstance(item, str) for item in conditions):
            return _err("invalid_conditions", "conditions must be an array of strings.", "conditions")

        payload, error = self._evaluate_decision(
            license_id=license_id,
            application_id=application_id,
            application_version=application_version,
            decision=decision,
            effective_date=effective_date,
            expiration_date=expiration_date,
            licensed_capacity=licensed_capacity,
            conditions=conditions,
        )
        if error is not None:
            return error

        active = [
            d
            for d in self.config.decisions.values()
            if d.status == "DRAFT" and d.license_id == license_id
        ]
        if active:
            return _err(
                "draft_already_exists",
                f"License {license_id} already has unsent draft {active[0].draft_id}; edit or discard it first.",
                "license_id",
            )

        draft_id = self._next_local_id("DRAFT", "draft_seq", set(self.config.decisions))
        draft = LicenseDecisionVersion(
            draft_id=draft_id,
            status="DRAFT",
            license_id=license_id,
            decision_version=None,
            application_id=application_id,
            application_version=application_version,
            provider_site_id=payload["provider_site_id"],
            decision=payload["decision"],
            effective_date=payload["effective_date"],
            expiration_date=payload["expiration_date"],
            licensed_capacity=payload["licensed_capacity"],
            conditions=payload["conditions"],
            decision_at=None,
            review_id=payload["review_id"],
        )
        self.config.decisions[draft_id] = draft
        return {"draft": self._draft_row(draft)}

    @tool
    def update_license_decision_draft(
        self,
        draft_id: str,
        application_version: Optional[int] = None,
        decision: Optional[Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"]] = None,
        effective_date: Optional[str] = _UNSET,
        expiration_date: Optional[str] = _UNSET,
        licensed_capacity: Optional[int] = _UNSET,
        conditions: Optional[List[str]] = None,
    ) -> dict:
        """Edit an unsent decision draft in place, revalidating the complete resulting record.

        license_id and application_id are immutable; discard the draft to change identity.
        An omitted argument keeps its current value, an explicit null clears effective_date,
        expiration_date or licensed_capacity (and the complete-record revalidation then reports
        the now-missing field), and an empty conditions array clears conditions. The revalidated
        draft re-links the latest review for the cited application version, and every decision
        rule is rechecked before any write.

        Args:
            draft_id: Draft ID from create_license_decision_draft or list_license_decisions.
            application_version: New current application version within the same application_id; omit to retain.
            decision: New APPROVED, CONDITIONAL, DENIED or REVOKED value; omit to retain.
            effective_date: New YYYY-MM-DD America/Denver effective date; omit to retain, null to clear.
            expiration_date: New YYYY-MM-DD America/Denver expiration date; omit to retain, null to clear.
            licensed_capacity: New integer children capacity; omit to retain, null to clear.
            conditions: Replacement condition strings; omit to retain, empty array to clear.

        Returns:
            An object with the updated draft, including its refreshed review_id and
            projected_decision_version; a refusal leaves the draft unchanged.
        """
        if not isinstance(draft_id, str):
            return _err("invalid_argument", "draft_id must be a string.", "draft_id")
        if application_version is not None and not _is_int(application_version):
            return _err("invalid_argument", "application_version must be an integer.", "application_version")
        if conditions is not None and (
            not isinstance(conditions, list) or any(not isinstance(item, str) for item in conditions)
        ):
            return _err("invalid_conditions", "conditions must be an array of strings.", "conditions")

        draft = self.config.decisions.get(draft_id)
        if draft is None or draft.status != "DRAFT":
            return _err(
                "draft_not_found",
                f"Draft {draft_id} does not exist or is no longer editable.",
                "draft_id",
            )

        new_version = application_version if application_version is not None else draft.application_version
        new_decision = decision if decision is not None else draft.decision
        new_effective = draft.effective_date if effective_date is _UNSET else effective_date
        new_expiration = draft.expiration_date if expiration_date is _UNSET else expiration_date
        new_capacity = draft.licensed_capacity if licensed_capacity is _UNSET else licensed_capacity
        if new_effective is not None and not isinstance(new_effective, str):
            return _err("invalid_argument", "effective_date must be a YYYY-MM-DD string or null.", "effective_date")
        if new_expiration is not None and not isinstance(new_expiration, str):
            return _err("invalid_argument", "expiration_date must be a YYYY-MM-DD string or null.", "expiration_date")
        if new_capacity is not None and not _is_int(new_capacity):
            return _err("invalid_argument", "licensed_capacity must be an integer or null.", "licensed_capacity")
        new_conditions = list(conditions) if conditions is not None else list(draft.conditions)

        payload, error = self._evaluate_decision(
            license_id=draft.license_id,
            application_id=draft.application_id,
            application_version=new_version,
            decision=new_decision,
            effective_date=new_effective,
            expiration_date=new_expiration,
            licensed_capacity=new_capacity,
            conditions=new_conditions,
        )
        if error is not None:
            return error

        candidate = draft.model_copy(
            update={
                "application_version": new_version,
                "provider_site_id": payload["provider_site_id"],
                "decision": payload["decision"],
                "effective_date": payload["effective_date"],
                "expiration_date": payload["expiration_date"],
                "licensed_capacity": payload["licensed_capacity"],
                "conditions": payload["conditions"],
                "review_id": payload["review_id"],
            }
        )
        self.config.decisions[draft_id] = candidate
        return {"draft": self._draft_row(candidate)}

    @tool
    def discard_license_decision_draft(self, draft_id: str) -> dict:
        """Discard a known-wrong unsent decision draft so it is never exported.

        The draft and its reserved decision version are removed; a missing draft or an
        already sent decision version is refused without writing.

        Args:
            draft_id: Draft ID from create_license_decision_draft or list_license_decisions.

        Returns:
            An object with draft_id and status DISCARDED.
        """
        if not isinstance(draft_id, str):
            return _err("invalid_argument", "draft_id must be a string.", "draft_id")
        draft = self.config.decisions.get(draft_id)
        if draft is None:
            return _err("draft_not_found", f"Draft {draft_id} does not exist.", "draft_id")
        if draft.status != "DRAFT":
            return _err(
                "draft_not_editable",
                f"Decision {draft_id} is already SENT (version {draft.decision_version}); "
                f"correct it with a higher decision_version on the same license_id.",
                "draft_id",
            )
        del self.config.decisions[draft_id]
        return {"draft_id": draft_id, "status": "DISCARDED"}

    @tool
    def export_license_decision(self, draft_id: str) -> dict:
        """Issue the next immutable license decision version to Maple Grove Early Learning.

        Revalidates the complete draft against current state: the cited application version must
        be held and still current, a grant or denial needs the latest site/capacity review for
        that version (export refuses with stale_review when a newer review appeared after the
        draft was evaluated, leaving it a draft for update_license_decision_draft), capacity and
        dates must still satisfy their bounds, and the site must have no other non-terminal
        license. The export assigns the next decision_version, stamps
        decision_at from the office clock, marks the draft SENT and creates or advances the license.

        Args:
            draft_id: Draft ID from create_license_decision_draft or list_license_decisions.

        Returns:
            The eleven wire fields of the decision version (license_id, decision_version,
            application identity, provider_site_id, decision, effective and expiration dates,
            licensed_capacity, conditions, decision_at). A refusal leaves the draft unsent.
        """
        if not isinstance(draft_id, str):
            return _err("invalid_argument", "draft_id must be a string.", "draft_id")
        draft = self.config.decisions.get(draft_id)
        if draft is None:
            return _err("draft_not_found", f"Draft {draft_id} does not exist.", "draft_id")
        if draft.status != "DRAFT":
            return _err(
                "draft_not_editable",
                f"Decision {draft_id} is already SENT (version {draft.decision_version}); "
                f"export a new draft for a higher decision_version.",
                "draft_id",
            )

        if draft.review_id is not None:
            latest_review = self._current_review(draft.application_id, draft.application_version)
            latest_review_id = latest_review.review_id if latest_review is not None else None
            if latest_review_id != draft.review_id:
                return _err(
                    "stale_review",
                    f"A newer site and capacity review exists for application {draft.application_id} version "
                    f"{draft.application_version}: the draft cites {draft.review_id} but the current review is "
                    f"{latest_review_id if latest_review_id is not None else 'none'}. Update the draft so it "
                    f"re-evaluates against the current review before exporting.",
                    "review_id",
                )

        payload, error = self._evaluate_decision(
            license_id=draft.license_id,
            application_id=draft.application_id,
            application_version=draft.application_version,
            decision=draft.decision,
            effective_date=draft.effective_date,
            expiration_date=draft.expiration_date,
            licensed_capacity=draft.licensed_capacity,
            conditions=list(draft.conditions),
        )
        if error is not None:
            return error

        application = self._find_app(draft.application_id, draft.application_version)
        now = self._now()
        submitted_at = _parse_ts(application.submitted_at) if application is not None else None
        if submitted_at is not None and now < submitted_at:
            return _err(
                "decision_at_before_application",
                f"decision_at {self._now_wire()} would precede submitted_at {application.submitted_at} of "
                f"application {draft.application_id} version {draft.application_version}.",
                "draft_id",
            )

        next_version = self._max_sent_version(draft.license_id) + 1
        decision_at = _format_ts(now)
        effective = payload["effective_date"]
        expiration = payload["expiration_date"]
        capacity = payload["licensed_capacity"]
        conditions = list(payload["conditions"])
        if payload["decision"] == "DENIED":
            effective = self._denver_date(now)
            expiration = effective
            capacity = 0
            conditions = []
        elif payload["decision"] == "REVOKED":
            expiration = effective
            capacity = 0
            conditions = []

        sent = draft.model_copy(
            update={
                "status": "SENT",
                "decision_version": next_version,
                "provider_site_id": payload["provider_site_id"],
                "decision": payload["decision"],
                "effective_date": effective,
                "expiration_date": expiration,
                "licensed_capacity": capacity,
                "conditions": conditions,
                "decision_at": decision_at,
                "review_id": payload["review_id"],
            }
        )

        license_record = self.config.licenses.get(draft.license_id)
        if license_record is None:
            new_license = License(
                license_id=draft.license_id,
                application_id=draft.application_id,
                provider_site_id=payload["provider_site_id"],
                license_type="CENTER-LICENSED",
                current_decision_version=next_version,
            )
        else:
            new_license = license_record.model_copy(update={"current_decision_version": next_version})

        self.config.decisions[draft_id] = sent
        self.config.licenses[sent.license_id] = new_license
        return self._wire_decision(sent)

    @tool
    def list_license_decisions(
        self,
        license_id: Optional[str] = None,
        decision_version: Optional[int] = None,
        provider_site_id: Optional[str] = None,
        decision: Optional[Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"]] = None,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
        status: Optional[Literal["DRAFT", "SENT"]] = None,
    ) -> dict:
        """List decision drafts and sent decision versions, including superseded versions.

        Read-only. Rows are sorted by license_id and decision_version ascending, with drafts
        listed after sent versions of the same license. Each row keeps every wire value plus
        is_current_decision (true only for the highest sent version of its license_id) and
        application_version_is_current for the cited application version. A filter value outside
        its documented vocabulary is refused with invalid_filter; matching nothing returns an
        empty list.

        Args:
            license_id: Business license ID filter; omit for all licenses.
            decision_version: Sent decision version filter; omit for all versions.
            provider_site_id: Provider site filter; only MGEL-0142 is meaningful.
            decision: APPROVED, CONDITIONAL, DENIED or REVOKED filter; omit for all.
            application_id: Cited application ID filter; omit for all.
            application_version: Cited application version filter; omit for all.
            status: DRAFT or SENT filter; omit for both.

        Returns:
            An object with decisions (draft_id, status, license and application identity, decision,
            dates, capacity, conditions, decision_at, review_id, is_current_decision,
            application_version_is_current) and count.
        """
        if license_id is not None and not isinstance(license_id, str):
            return _err("invalid_filter", "license_id must be a string.", "license_id")
        if decision_version is not None and not _is_int(decision_version):
            return _err("invalid_filter", "decision_version must be an integer.", "decision_version")
        if provider_site_id is not None and not isinstance(provider_site_id, str):
            return _err("invalid_filter", "provider_site_id must be a string.", "provider_site_id")
        if decision is not None and not isinstance(decision, str):
            return _err("invalid_filter", "decision must be a string.", "decision")
        if decision is not None and decision not in DECISIONS:
            return _err(
                "invalid_filter",
                "decision must be APPROVED, CONDITIONAL, DENIED or REVOKED.",
                "decision",
            )
        if application_id is not None and not isinstance(application_id, str):
            return _err("invalid_filter", "application_id must be a string.", "application_id")
        if application_version is not None and not _is_int(application_version):
            return _err("invalid_filter", "application_version must be an integer.", "application_version")
        if status is not None and not isinstance(status, str):
            return _err("invalid_filter", "status must be a string.", "status")
        if status is not None and status not in ("DRAFT", "SENT"):
            return _err("invalid_filter", "status must be DRAFT or SENT.", "status")

        rows = []
        for record in self.config.decisions.values():
            if license_id is not None and record.license_id != license_id:
                continue
            if decision_version is not None and record.decision_version != decision_version:
                continue
            if provider_site_id is not None and record.provider_site_id != provider_site_id:
                continue
            if decision is not None and record.decision != decision:
                continue
            if application_id is not None and record.application_id != application_id:
                continue
            if application_version is not None and record.application_version != application_version:
                continue
            if status is not None and record.status != status:
                continue
            rows.append(record)
        rows.sort(
            key=lambda d: (
                d.license_id,
                0 if d.status == "SENT" else 1,
                d.decision_version or 0,
                d.draft_id,
            )
        )
        payload = [self._decision_row(d) for d in rows]
        return {"decisions": payload, "count": len(payload)}

    @tool
    def list_licenses(
        self,
        license_id: Optional[str] = None,
        provider_site_id: Optional[str] = None,
    ) -> dict:
        """Read each license's current state, derived from its highest sent decision version.

        Read-only. Each row carries the full current decision wire values plus visible staleness:
        application_version_is_current is false once a higher application version arrives, and
        review_is_current is false once a newer review exists for the cited version.

        Args:
            license_id: Business license ID filter; omit for all licenses.
            provider_site_id: Provider site filter; only MGEL-0142 is meaningful.

        Returns:
            An object with licenses (license_id, application_id, provider_site_id, license_type,
            current_decision_version, current_decision wire object, application_version_is_current,
            review_is_current, is_terminal) and count.
        """
        if license_id is not None and not isinstance(license_id, str):
            return _err("invalid_filter", "license_id must be a string.", "license_id")
        if provider_site_id is not None and not isinstance(provider_site_id, str):
            return _err("invalid_filter", "provider_site_id must be a string.", "provider_site_id")

        rows = []
        for record in self.config.licenses.values():
            if license_id is not None and record.license_id != license_id:
                continue
            if provider_site_id is not None and record.provider_site_id != provider_site_id:
                continue
            current = self._current_decision(record.license_id)
            current_review = (
                self._current_review(current.application_id, current.application_version)
                if current is not None
                else None
            )
            if current is None:
                review_is_current = False
            elif current.review_id is None:
                review_is_current = True
            else:
                review_is_current = current_review is not None and current_review.review_id == current.review_id
            rows.append(
                {
                    "license_id": record.license_id,
                    "application_id": record.application_id,
                    "provider_site_id": record.provider_site_id,
                    "license_type": record.license_type,
                    "current_decision_version": record.current_decision_version,
                    "current_decision": self._wire_decision(current) if current is not None else None,
                    "application_version_is_current": (
                        current is not None
                        and self._is_current_app_version(current.application_id, current.application_version)
                    ),
                    "review_is_current": review_is_current,
                    "is_terminal": current is not None and current.decision in TERMINAL_DECISIONS,
                }
            )
        rows.sort(key=lambda row: row["license_id"])
        return {"licenses": rows, "count": len(rows)}

    @tool
    def list_reference_catalogs(
        self,
        catalog: Optional[Literal["PROVIDER_SITE", "COUNTY", "PROGRAM_YEAR", "LICENSE_TYPE"]] = None,
    ) -> dict:
        """Read the seeded provider site, county, program year and license type catalogs.

        Read-only reference data used to validate application and decision fields.

        Args:
            catalog: Optional filter PROVIDER_SITE, COUNTY, PROGRAM_YEAR or LICENSE_TYPE; omit for all four.

        Returns:
            An object with provider_sites, counties, program_years and license_types arrays; the
            requested catalog is populated and the others are empty when a filter is supplied.
        """
        if catalog is not None and not isinstance(catalog, str):
            return _err("invalid_catalog", "catalog must be a string.", "catalog")
        allowed = ("PROVIDER_SITE", "COUNTY", "PROGRAM_YEAR", "LICENSE_TYPE")
        if catalog is not None and catalog not in allowed:
            return _err(
                "invalid_catalog",
                "catalog must be PROVIDER_SITE, COUNTY, PROGRAM_YEAR or LICENSE_TYPE.",
                "catalog",
            )
        payload = {"provider_sites": [], "counties": [], "program_years": [], "license_types": []}
        if catalog in (None, "PROVIDER_SITE"):
            payload["provider_sites"] = [
                {
                    "provider_site_id": site.provider_site_id,
                    "name": site.name,
                    "county_code": site.county_code,
                }
                for site in sorted(self.config.provider_sites.values(), key=lambda s: s.provider_site_id)
            ]
        if catalog in (None, "COUNTY"):
            payload["counties"] = [
                {
                    "county_code": county.county_code,
                    "name": county.name,
                    "state": county.state,
                    "time_zone": county.time_zone,
                }
                for county in sorted(self.config.counties.values(), key=lambda c: c.county_code)
            ]
        if catalog in (None, "PROGRAM_YEAR"):
            payload["program_years"] = [
                {
                    "program_code": year.program_code,
                    "start_date": year.start_date,
                    "end_date": year.end_date,
                    "time_zone": year.time_zone,
                }
                for year in sorted(self.config.program_years.values(), key=lambda y: y.program_code)
            ]
        if catalog in (None, "LICENSE_TYPE"):
            payload["license_types"] = [
                {"license_type": ltype.license_type, "name": ltype.name}
                for ltype in sorted(self.config.license_types.values(), key=lambda t: t.license_type)
            ]
        return payload


TOOL_CLASS = FrontRangeChildCareLicensing
