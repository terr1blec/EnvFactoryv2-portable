"""Northgate Lending construction loan administrator workspace for HarborviewBuild.

Receives Calloway Architects' versioned certificates and Beacon Title's versioned
lien-status reports, checks the Draw 1 closing-policy / Draw 2+ prior-draw lien
prerequisite, and exports versioned funding authorizations to Beacon Title.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Static reference data (read-only lookups, never peer-owned wires)
# ---------------------------------------------------------------------------

_PROJECT = {
    "project_id": "HRB-2026",
    "project_name": "Harborview",
    "site_id": "SITE-001",
    "site_address": "400 Quarry Street, Duluth, Minnesota, United States",
    "time_zone": "America/Chicago",
    "currency": "USD",
    "retainage_bps": 500,
}

_PARTIES = {
    "OWN-001": {"party_id": "OWN-001", "name": "Harborview Partners LLC", "role": "Owner"},
    "GC-001": {
        "party_id": "GC-001",
        "name": "Lakeside Builders Inc",
        "role": "General contractor; fixed funding payee",
    },
    "SUB-001": {
        "party_id": "SUB-001",
        "name": "Ridge Mechanical Inc",
        "role": "Mechanical subcontractor",
    },
    "AR-001": {
        "party_id": "AR-001",
        "name": "Calloway Architects PA",
        "role": "Architect of record",
    },
    "LN-001": {
        "party_id": "LN-001",
        "name": "Northgate Lending",
        "role": "Construction lender; workspace operator",
    },
    "TI-001": {
        "party_id": "TI-001",
        "name": "Beacon Title & Escrow",
        "role": "Title agent and disbursing agent",
    },
}

_CONTRACTS = {
    "GMP-2026-001": {
        "contract_id": "GMP-2026-001",
        "project_id": "HRB-2026",
        "party_id": "GC-001",
        "type": "GMP",
        "contract_sum_cents": 2840000000,
        "retainage_bps": 500,
    },
    "SC-2026-017": {
        "contract_id": "SC-2026-017",
        "project_id": "HRB-2026",
        "party_id": "SUB-001",
        "type": "Subcontract",
        "contract_sum_cents": 485000000,
        "retainage_bps": 500,
    },
}

_CLOSING_POLICIES = {
    "TL-2026-0001": {
        "policy_id": "TL-2026-0001",
        "project_id": "HRB-2026",
        "type": "Closing title policy",
        "prerequisite_for": "Draw 1 / sequence 1",
    }
}

# 14 monthly draws; sequence 1 is the June 2026 billing period (May 2026 is
# season context only). pay_app_due_at is 5:00 p.m. America/Chicago on the last
# day of the billing period, expressed in UTC.
_DRAW_SPECS = [
    ("DRW-2026-001", 1, "2026-06-01", "2026-06-30", "2026-06-30T22:00:00Z"),
    ("DRW-2026-002", 2, "2026-07-01", "2026-07-31", "2026-07-31T22:00:00Z"),
    ("DRW-2026-003", 3, "2026-08-01", "2026-08-31", "2026-08-31T22:00:00Z"),
    ("DRW-2026-004", 4, "2026-09-01", "2026-09-30", "2026-09-30T22:00:00Z"),
    ("DRW-2026-005", 5, "2026-10-01", "2026-10-31", "2026-10-31T22:00:00Z"),
    ("DRW-2026-006", 6, "2026-11-01", "2026-11-30", "2026-11-30T23:00:00Z"),
    ("DRW-2026-007", 7, "2026-12-01", "2026-12-31", "2026-12-31T23:00:00Z"),
    ("DRW-2027-008", 8, "2027-01-01", "2027-01-31", "2027-01-31T23:00:00Z"),
    ("DRW-2027-009", 9, "2027-02-01", "2027-02-28", "2027-02-28T23:00:00Z"),
    ("DRW-2027-010", 10, "2027-03-01", "2027-03-31", "2027-03-31T22:00:00Z"),
    ("DRW-2027-011", 11, "2027-04-01", "2027-04-30", "2027-04-30T22:00:00Z"),
    ("DRW-2027-012", 12, "2027-05-01", "2027-05-31", "2027-05-31T22:00:00Z"),
    ("DRW-2027-013", 13, "2027-06-01", "2027-06-30", "2027-06-30T22:00:00Z"),
    ("DRW-2027-014", 14, "2027-07-01", "2027-07-31", "2027-07-31T22:00:00Z"),
]

_CERT_STATUSES = ("CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED")
_REPORT_STATUSES = ("CLEAR", "EXCEPTIONS")
_AUTH_STATUSES = ("AUTHORIZED", "REVOKED")
_REVOCATION_REASONS = (
    "CERTIFICATE_SUPERSEDED",
    "CERTIFICATE_REJECTED",
    "PRIOR_LIEN_EXCEPTIONS",
    "WRONG_REFERENCE",
)

_FIXED_PAYEE = "GC-001"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ProjectSite(BaseModel):
    project_id: str = Field(default="", description="Project business ID; HRB-2026 for Harborview.")
    project_name: str = Field(default="", description="Project display name.")
    site_id: str = Field(default="", description="Site reference ID.")
    site_address: str = Field(default="", description="Site street address.")
    time_zone: str = Field(
        default="America/Chicago", description="IANA time zone for calendar-date evaluation."
    )
    currency: str = Field(default="USD", description="Currency code; USD.")
    retainage_bps: int = Field(
        default=0, ge=0, description="Contractual retainage rate in basis points; 500."
    )


class Party(BaseModel):
    party_id: str = Field(default="", description="Party business ID, such as GC-001 or LN-001.")
    name: str = Field(default="", description="Legal party name.")
    role: str = Field(default="", description="Party role in the project.")


class Contract(BaseModel):
    contract_id: str = Field(default="", description="Contract business ID.")
    project_id: str = Field(default="", description="Project that owns the contract.")
    party_id: str = Field(default="", description="Contracting party ID.")
    type: str = Field(default="", description="Contract type, such as GMP or Subcontract.")
    contract_sum_cents: int = Field(default=0, ge=0, description="Contract sum in USD cents.")
    retainage_bps: int = Field(default=0, ge=0, description="Contract retainage rate in basis points.")


class DrawScheduleEntry(BaseModel):
    draw_id: str = Field(default="", description="Draw business ID, project-scoped.")
    sequence: int = Field(default=1, ge=1, le=14, description="Draw sequence from 1 through 14.")
    period_start: str = Field(default="", description="Billing period start date, YYYY-MM-DD.")
    period_end: str = Field(default="", description="Billing period end date, YYYY-MM-DD.")
    pay_app_due_at: str = Field(
        default="", description="Pay-application due timestamp, ISO 8601 UTC; reference data only."
    )


class ClosingTitlePolicy(BaseModel):
    policy_id: str = Field(default="", description="Policy business ID; TL-2026-0001.")
    project_id: str = Field(default="", description="Project covered by the policy.")
    type: str = Field(default="", description="Policy type; Closing title policy.")
    prerequisite_for: str = Field(default="", description="Draw prerequisite served; Draw 1 / sequence 1.")


class WaiverEntry(BaseModel):
    contract_id: str = Field(default="", description="Subcontract ID covered by the waiver.")
    waiver_id: str = Field(default="", description="Waiver business ID from the title agent record.")
    waiver_version: int = Field(default=1, ge=1, description="Waiver wire version.")
    amount_cents: int = Field(default=0, ge=0, description="Waived amount in USD cents.")


class CertificateVersion(BaseModel):
    certificate_id: str = Field(default="", description="Certificate business ID, project-scoped.")
    certificate_version: int = Field(default=1, ge=1, description="Wire version starting at 1.")
    prior_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null exactly at version 1."
    )
    project_id: str = Field(default="", description="Project ID from the wire.")
    draw_id: str = Field(default="", description="Draw ID certified by the architect.")
    draw_version: int = Field(default=1, ge=1, description="Draw-request wire version carried as received.")
    approved_completed_cents: int = Field(
        default=0, ge=0, description="Completed value approved by the architect, USD cents."
    )
    retainage_cents: int = Field(
        default=0, ge=0, description="Retainage recalculated on the approved value, USD cents."
    )
    certified_amount_cents: int = Field(
        default=0, ge=0, description="Net payable after retainage, USD cents."
    )
    reduction_cents: int = Field(default=0, ge=0, description="Gross reduction from the draw request, USD cents.")
    reduction_reason: Optional[str] = Field(
        default=None, description="Reason for reduction; null exactly when reduction_cents is 0."
    )
    status: Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"] = Field(
        default="CERTIFIED", description="Certificate status."
    )
    certified_at: str = Field(default="", description="Certification event timestamp, ISO 8601 UTC.")
    received_at: str = Field(default="", description="Local import timestamp, ISO 8601 UTC; not a wire field.")


class LienStatusReportVersion(BaseModel):
    report_id: str = Field(default="", description="Report business ID, project-scoped.")
    report_version: int = Field(default=1, ge=1, description="Wire version starting at 1.")
    prior_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null exactly at version 1."
    )
    project_id: str = Field(default="", description="Project ID from the wire.")
    draw_id: str = Field(default="", description="Draw covered by the report.")
    draw_version: int = Field(default=1, ge=1, description="Draw-request wire version carried as received.")
    waivers_received: List[WaiverEntry] = Field(
        default_factory=list, description="Waivers reported by the title agent, preserved exactly."
    )
    open_lien_count: int = Field(default=0, ge=0, description="Reported open lien count, integer >= 0.")
    report_date: str = Field(default="", description="Report date, YYYY-MM-DD America/Chicago basis.")
    status: Literal["CLEAR", "EXCEPTIONS"] = Field(
        default="CLEAR", description="Reported lien status; CLEAR is the Draw 2+ prerequisite."
    )
    issued_at: str = Field(default="", description="Report issuance timestamp, ISO 8601 UTC.")
    received_at: str = Field(default="", description="Local import timestamp, ISO 8601 UTC; not a wire field.")


class AuthorizationBasis(BaseModel):
    prerequisite_type: Literal["CLOSING_POLICY", "PRIOR_LIEN_STATUS"] = Field(
        default="CLOSING_POLICY",
        description="CLOSING_POLICY for Draw 1 or PRIOR_LIEN_STATUS for Draw 2 onward.",
    )
    closing_policy_id: Optional[str] = Field(
        default=None, description="Closing policy ID for Draw 1; null otherwise."
    )
    prior_draw_id: Optional[str] = Field(
        default=None, description="Immediately preceding draw ID for Draw 2 onward; null for Draw 1."
    )
    prior_report_id: Optional[str] = Field(
        default=None, description="Prior-draw lien-status report ID used as evidence; null for Draw 1."
    )
    prior_report_version: Optional[int] = Field(
        default=None, description="Prior-draw report version used as evidence; null for Draw 1."
    )
    prior_report_status: Optional[Literal["CLEAR", "EXCEPTIONS"]] = Field(
        default=None, description="Status of the prior-draw report used as evidence; CLEAR is required."
    )
    checked_at: str = Field(default="", description="Evidence-check timestamp, ISO 8601 UTC.")
    stale_reason: Optional[str] = Field(
        default=None, description="Local reason when the basis no longer supports the record; null when valid."
    )


class FundingAuthorizationDraft(BaseModel):
    authorization_id: str = Field(default="", description="Authorization business ID the exported version will use.")
    authorization_version: int = Field(
        default=1, ge=1, description="Next unsent wire version for that authorization_id."
    )
    prior_version: Optional[int] = Field(
        default=None, description="Exported version being replaced; null for a version-1 authorization."
    )
    project_id: str = Field(default="", description="Project ID carried from the selected certificate.")
    draw_id: str = Field(default="", description="Draw ID carried from the selected certificate.")
    draw_version: int = Field(default=1, ge=1, description="Draw-version carried from the selected certificate.")
    certificate_id: str = Field(default="", description="Certificate business ID relied upon.")
    certificate_version: int = Field(default=1, ge=1, description="Explicit certificate version relied upon.")
    amount_cents: int = Field(
        default=0, ge=0, description="Derived amount in USD cents, equal to certificate certified_amount_cents."
    )
    payee_party_id: str = Field(default=_FIXED_PAYEE, description="Derived fixed funding payee GC-001.")
    status: Literal["AUTHORIZED", "REVOKED"] = Field(
        default="AUTHORIZED", description="AUTHORIZED for a funding draft or REVOKED for a revocation draft."
    )
    authorized_at: str = Field(default="", description="Authorization event timestamp written on export, ISO 8601 UTC.")
    prepared_at: str = Field(default="", description="Local draft creation timestamp, ISO 8601 UTC.")
    basis: AuthorizationBasis = Field(
        default_factory=AuthorizationBasis, description="Captured prerequisite evidence snapshot."
    )
    revocation_reason: Optional[str] = Field(
        default=None, description="Local revocation reason for a REVOKED draft; not a wire field."
    )
    revocation_recorded_at: Optional[str] = Field(
        default=None, description="Local revocation decision timestamp; not a wire field."
    )


class FundingAuthorizationVersion(BaseModel):
    authorization_id: str = Field(default="", description="Authorization business ID, project-scoped.")
    authorization_version: int = Field(default=1, ge=1, description="Wire version starting at 1.")
    prior_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null exactly at version 1."
    )
    project_id: str = Field(default="", description="Project ID from the wire.")
    draw_id: str = Field(default="", description="Draw being funded.")
    draw_version: int = Field(default=1, ge=1, description="Draw-version carried from the certificate.")
    certificate_id: str = Field(default="", description="Certificate business ID relied upon.")
    certificate_version: int = Field(default=1, ge=1, description="Explicit certificate version relied upon.")
    amount_cents: int = Field(
        default=0, ge=0, description="Authorized amount in USD cents; equals certificate certified_amount_cents."
    )
    payee_party_id: str = Field(default=_FIXED_PAYEE, description="Funding payee; always GC-001.")
    status: Literal["AUTHORIZED", "REVOKED"] = Field(default="AUTHORIZED", description="Authorization status.")
    authorized_at: str = Field(
        default="", description="Authorization event timestamp, ISO 8601 UTC; a REVOKED version preserves it."
    )
    exported_at: str = Field(default="", description="Local export timestamp, ISO 8601 UTC; not a wire field.")
    basis: AuthorizationBasis = Field(
        default_factory=AuthorizationBasis, description="Local prerequisite evidence snapshot; not a wire field."
    )
    revocation_reason: Optional[str] = Field(
        default=None, description="Local audit reason on a REVOKED version; not a wire field."
    )
    revocation_recorded_at: Optional[str] = Field(
        default=None, description="Local revocation decision timestamp; not a wire field."
    )


def _default_parties() -> Dict[str, Party]:
    return {key: Party(**value) for key, value in _PARTIES.items()}


def _default_contracts() -> Dict[str, Contract]:
    return {key: Contract(**value) for key, value in _CONTRACTS.items()}


def _default_closing_policies() -> Dict[str, ClosingTitlePolicy]:
    return {key: ClosingTitlePolicy(**value) for key, value in _CLOSING_POLICIES.items()}


def _default_draw_schedule() -> Dict[str, DrawScheduleEntry]:
    schedule: Dict[str, DrawScheduleEntry] = {}
    for draw_id, sequence, start, end, due_at in _DRAW_SPECS:
        schedule[draw_id] = DrawScheduleEntry(
            draw_id=draw_id,
            sequence=sequence,
            period_start=start,
            period_end=end,
            pay_app_due_at=due_at,
        )
    return schedule


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-01T14:00:00Z", description="Current instant, ISO 8601 UTC (2026-07-01T14:00:00Z opening)."
    )
    project: ProjectSite = Field(
        default_factory=lambda: ProjectSite(**_PROJECT),
        description="Static project and site reference record.",
    )
    parties: Dict[str, Party] = Field(
        default_factory=_default_parties, description="Static party directory keyed by party_id."
    )
    contracts: Dict[str, Contract] = Field(
        default_factory=_default_contracts, description="Static contract references keyed by contract_id."
    )
    closing_policies: Dict[str, ClosingTitlePolicy] = Field(
        default_factory=_default_closing_policies,
        description="Static closing title policies keyed by policy_id.",
    )
    draw_schedule: Dict[str, DrawScheduleEntry] = Field(
        default_factory=_default_draw_schedule,
        description="Static 14-entry monthly draw schedule keyed by draw_id.",
    )
    certificates: Dict[str, CertificateVersion] = Field(
        default_factory=dict,
        description="Received certificate wire versions keyed by 'certificate_id#version'.",
    )
    lien_statuses: Dict[str, LienStatusReportVersion] = Field(
        default_factory=dict,
        description="Received lien-status report wire versions keyed by 'report_id#version'.",
    )
    funding_authorizations: Dict[str, FundingAuthorizationVersion] = Field(
        default_factory=dict,
        description="Exported funding-authorization wire versions keyed by 'authorization_id#version'.",
    )
    authorization_drafts: Dict[str, FundingAuthorizationDraft] = Field(
        default_factory=dict,
        description="Unsent local authorization drafts keyed by 'authorization_id#version'.",
    )


DATABASE_SCHEMA = [
    ProjectSite,
    Party,
    Contract,
    DrawScheduleEntry,
    ClosingTitlePolicy,
    WaiverEntry,
    CertificateVersion,
    LienStatusReportVersion,
    AuthorizationBasis,
    FundingAuthorizationDraft,
    FundingAuthorizationVersion,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/project", "/parties", "/contracts", "/closing_policies", "/draw_schedule"],
    "advance": ["/certificates", "/lien_statuses"],
    "protected": ["/current_time", "/funding_authorizations", "/authorization_drafts"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states whose wire records contradict their own evidence."""
    if mode not in ("seed", "advance"):
        raise ValueError("authoring mode must be 'seed' or 'advance'")
    project_id = (after.get("project") or {}).get("project_id")
    if not project_id:
        raise ValueError("project.project_id must be set to a project ID such as HRB-2026")

    draws = after.get("draw_schedule") or {}
    certificates = after.get("certificates") or {}
    reports = after.get("lien_statuses") or {}

    for key, cert in certificates.items():
        if cert.get("project_id") != project_id:
            raise ValueError(
                f"certificate {cert.get('certificate_id')} v{cert.get('certificate_version')} project_id "
                f"{cert.get('project_id')!r} must be {project_id!r}"
            )
        if cert.get("draw_id") not in draws:
            raise ValueError(
                f"certificate {cert.get('certificate_id')} v{cert.get('certificate_version')} draw_id "
                f"{cert.get('draw_id')!r} must be a draw_id present in draw_schedule"
            )

    for key, report in reports.items():
        if report.get("project_id") != project_id:
            raise ValueError(
                f"lien-status report {report.get('report_id')} v{report.get('report_version')} project_id "
                f"{report.get('project_id')!r} must be {project_id!r}"
            )
        if report.get("draw_id") not in draws:
            raise ValueError(
                f"lien-status report {report.get('report_id')} v{report.get('report_version')} draw_id "
                f"{report.get('draw_id')!r} must be a draw_id present in draw_schedule"
            )

    for pointer, label in (
        ("funding_authorizations", "funding authorization"),
        ("authorization_drafts", "authorization draft"),
    ):
        for key, record in (after.get(pointer) or {}).items():
            cert_id = record.get("certificate_id")
            cert_version = record.get("certificate_version")
            evidence = certificates.get(f"{cert_id}#{cert_version}")
            if evidence is None:
                raise ValueError(
                    f"{label} {record.get('authorization_id')} v{record.get('authorization_version')} references "
                    f"certificate {cert_id} version {cert_version}, which is not stored; import that certificate "
                    f"version first"
                )
            if record.get("amount_cents") != evidence.get("certified_amount_cents"):
                raise ValueError(
                    f"{label} {record.get('authorization_id')} v{record.get('authorization_version')} amount_cents "
                    f"{record.get('amount_cents')} must equal certificate {cert_id} v{cert_version} "
                    f"certified_amount_cents {evidence.get('certified_amount_cents')}"
                )
            if record.get("project_id") != project_id:
                raise ValueError(
                    f"{label} {record.get('authorization_id')} v{record.get('authorization_version')} project_id "
                    f"{record.get('project_id')!r} must be {project_id!r}"
                )
            if record.get("payee_party_id") != _FIXED_PAYEE:
                raise ValueError(
                    f"{label} {record.get('authorization_id')} v{record.get('authorization_version')} "
                    f"payee_party_id {record.get('payee_party_id')!r} must be {_FIXED_PAYEE!r}"
                )
            if key in (after.get("funding_authorizations") or {}) and pointer == "authorization_drafts":
                raise ValueError(
                    f"authorization draft {record.get('authorization_id')} v{record.get('authorization_version')} "
                    f"duplicates an already exported wire version; prepare the next version instead"
                )


# ---------------------------------------------------------------------------
# Tool class
# ---------------------------------------------------------------------------


class NorthgateLending:
    """Construction loan administrator workspace for the Harborview redevelopment."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**(config or {}))

    # -- internal helpers ---------------------------------------------------

    @staticmethod
    def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    @staticmethod
    def _cert_key(certificate_id: str, version: int) -> str:
        return f"{certificate_id}#{version}"

    @staticmethod
    def _report_key(report_id: str, version: int) -> str:
        return f"{report_id}#{version}"

    @staticmethod
    def _auth_key(authorization_id: str, version: int) -> str:
        return f"{authorization_id}#{version}"

    def _int_error(self, value, field: str, minimum: Optional[int] = 0) -> Optional[dict]:
        if isinstance(value, bool) or not isinstance(value, int):
            return self._refuse("invalid_type", f"{field} must be an integer", field)
        if minimum is not None and value < minimum:
            return self._refuse("invalid_value", f"{field} must be >= {minimum}", field)
        return None

    def _str_error(self, value, field: str) -> Optional[dict]:
        if not isinstance(value, str) or not value.strip():
            return self._refuse("invalid_type", f"{field} must be a non-empty string", field)
        return None

    def _parse_ts(self, value, field: str) -> Tuple[Optional[datetime], Optional[dict]]:
        if not isinstance(value, str) or not value.strip():
            return None, self._refuse(
                "invalid_type", f"{field} must be an ISO 8601 UTC timestamp string", field
            )
        text = value.strip()
        if text.endswith("Z") or text.endswith("z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None, self._refuse(
                "invalid_timestamp",
                f"{field} must be an ISO 8601 timestamp such as 2026-07-13T18:00:00Z",
                field,
            )
        if parsed.tzinfo is None:
            return None, self._refuse(
                "invalid_timestamp", f"{field} must carry a UTC designator or offset", field
            )
        return parsed.astimezone(timezone.utc), None

    def _parse_date(self, value, field: str) -> Optional[dict]:
        if not isinstance(value, str) or not _DATE_RE.match(value):
            return self._refuse("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form", field)
        try:
            date.fromisoformat(value)
        except ValueError:
            return self._refuse("invalid_date", f"{field} must be a real calendar date in YYYY-MM-DD form", field)
        return None

    @staticmethod
    def _ts_value(text: str) -> datetime:
        stripped = (text or "").strip()
        if stripped.endswith("Z") or stripped.endswith("z"):
            stripped = stripped[:-1] + "+00:00"
        parsed = datetime.fromisoformat(stripped)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _now(self) -> datetime:
        return self._ts_value(self.config.current_time)

    def _paging(self, limit, offset) -> Tuple[Optional[int], Optional[int], Optional[dict]]:
        real_limit = 50 if limit is None else limit
        real_offset = 0 if offset is None else offset
        if isinstance(real_limit, bool) or not isinstance(real_limit, int) or real_limit < 1 or real_limit > 100:
            return None, None, self._refuse("invalid_parameter", "limit must be an integer between 1 and 100", "limit")
        if isinstance(real_offset, bool) or not isinstance(real_offset, int) or real_offset < 0:
            return None, None, self._refuse("invalid_parameter", "offset must be an integer >= 0", "offset")
        return real_limit, real_offset, None

    def _commit(self, dump: dict) -> None:
        self.config = MainModel(**dump)

    # -- currentness -------------------------------------------------------

    def _cert_current(self, certificate_id: str) -> Optional[CertificateVersion]:
        best: Optional[CertificateVersion] = None
        for record in self.config.certificates.values():
            if record.certificate_id != certificate_id:
                continue
            if best is None or record.certificate_version > best.certificate_version:
                best = record
        return best

    def _report_current(self, report_id: str) -> Optional[LienStatusReportVersion]:
        best: Optional[LienStatusReportVersion] = None
        for record in self.config.lien_statuses.values():
            if record.report_id != report_id:
                continue
            if best is None or record.report_version > best.report_version:
                best = record
        return best

    def _auth_current(self, authorization_id: str) -> Optional[FundingAuthorizationVersion]:
        best: Optional[FundingAuthorizationVersion] = None
        for record in self.config.funding_authorizations.values():
            if record.authorization_id != authorization_id:
                continue
            if best is None or record.authorization_version > best.authorization_version:
                best = record
        return best

    def _current_reports(self) -> List[LienStatusReportVersion]:
        ids = sorted({record.report_id for record in self.config.lien_statuses.values()})
        found = [self._report_current(report_id) for report_id in ids]
        return [record for record in found if record is not None]

    def _current_report_for_draw(self, draw_id: str) -> Optional[LienStatusReportVersion]:
        candidates = [record for record in self._current_reports() if record.draw_id == draw_id]
        if not candidates:
            return None
        candidates.sort(key=lambda record: (self._ts_value(record.issued_at), record.report_id))
        return candidates[-1]

    def _current_authorized_for_draw(
        self, draw_id: str, exclude_id: Optional[str] = None
    ) -> Optional[FundingAuthorizationVersion]:
        ids = sorted({record.authorization_id for record in self.config.funding_authorizations.values()})
        for authorization_id in ids:
            if exclude_id is not None and authorization_id == exclude_id:
                continue
            current = self._auth_current(authorization_id)
            if current is not None and current.status == "AUTHORIZED" and current.draw_id == draw_id:
                return current
        return None

    def _entry_by_sequence(self, sequence: int) -> Optional[DrawScheduleEntry]:
        for entry in self.config.draw_schedule.values():
            if entry.sequence == sequence:
                return entry
        return None

    # -- prerequisite evaluation -------------------------------------------

    def _prerequisite(
        self, draw_id: str
    ) -> Tuple[dict, Optional[str], Optional[datetime]]:
        """Return (evidence snapshot, blocking reason, required evidence timestamp)."""
        project_id = self.config.project.project_id
        entry = self.config.draw_schedule.get(draw_id)
        if entry is None:
            return (
                {
                    "prerequisite_type": None,
                    "closing_policy_id": None,
                    "prior_draw_id": None,
                    "prior_report_id": None,
                    "prior_report_version": None,
                    "prior_report_status": None,
                },
                "UNKNOWN_DRAW",
                None,
            )

        if entry.sequence == 1:
            policy = None
            for candidate in sorted(self.config.closing_policies.values(), key=lambda item: item.policy_id):
                if candidate.project_id == project_id:
                    policy = candidate
                    break
            snapshot = {
                "prerequisite_type": "CLOSING_POLICY",
                "closing_policy_id": policy.policy_id if policy is not None else None,
                "prior_draw_id": None,
                "prior_report_id": None,
                "prior_report_version": None,
                "prior_report_status": None,
            }
            if policy is None:
                return snapshot, "MISSING_CLOSING_POLICY", None
            return snapshot, None, None

        prior_entry = self._entry_by_sequence(entry.sequence - 1)
        snapshot = {
            "prerequisite_type": "PRIOR_LIEN_STATUS",
            "closing_policy_id": None,
            "prior_draw_id": prior_entry.draw_id if prior_entry is not None else None,
            "prior_report_id": None,
            "prior_report_version": None,
            "prior_report_status": None,
        }
        if prior_entry is None:
            return snapshot, "MISSING_PRIOR_LIEN_REPORT", None
        report = self._current_report_for_draw(prior_entry.draw_id)
        if report is None:
            return snapshot, "MISSING_PRIOR_LIEN_REPORT", None
        snapshot["prior_report_id"] = report.report_id
        snapshot["prior_report_version"] = report.report_version
        snapshot["prior_report_status"] = report.status
        if report.project_id != project_id:
            return snapshot, "PRIOR_LIEN_WRONG_PROJECT", None
        if report.status != "CLEAR":
            return snapshot, "PRIOR_LIEN_EXCEPTIONS", None
        return snapshot, None, self._ts_value(report.issued_at)

    def _basis_evidence_ts(self, basis: AuthorizationBasis) -> Optional[datetime]:
        if basis is None or basis.prior_report_id is None or basis.prior_report_version is None:
            return None
        record = self.config.lien_statuses.get(
            self._report_key(basis.prior_report_id, basis.prior_report_version)
        )
        if record is None:
            return None
        return self._ts_value(record.issued_at)

    def _evaluate(self, certificate_id: str, certificate_version: int) -> dict:
        certificate = self.config.certificates.get(self._cert_key(certificate_id, certificate_version))
        if certificate is None:
            return {
                "certificate": None,
                "reasons": ["CERTIFICATE_NOT_FOUND"],
                "prerequisite": None,
                "evidence_at": None,
            }
        reasons: List[str] = []

        def add(reason: str) -> None:
            if reason not in reasons:
                reasons.append(reason)

        current = self._cert_current(certificate_id)
        if current is None or current.certificate_version != certificate_version:
            add("CERTIFICATE_NOT_CURRENT")
        if certificate.status == "REJECTED":
            add("CERTIFICATE_REJECTED")
        if certificate.project_id != self.config.project.project_id:
            add("UNKNOWN_PROJECT")
        if certificate.draw_id not in self.config.draw_schedule:
            add("UNKNOWN_DRAW")
        snapshot, blocking, evidence_at = self._prerequisite(certificate.draw_id)
        if blocking is not None:
            add(blocking)
        now = self._now()
        if self._ts_value(certificate.certified_at) > now:
            add("CERTIFICATE_TIMESTAMP_AFTER_CURRENT_TIME")
        if evidence_at is not None and evidence_at > now:
            add("EVIDENCE_TIMESTAMP_AFTER_CURRENT_TIME")
        return {
            "certificate": certificate,
            "reasons": reasons,
            "prerequisite": snapshot,
            "evidence_at": evidence_at,
        }

    def _stale(self, record: FundingAuthorizationVersion) -> Tuple[bool, Optional[str], dict]:
        snapshot, blocking, _evidence_at = self._prerequisite(record.draw_id)
        if record.status == "REVOKED":
            return False, None, snapshot
        reason: Optional[str] = None
        current_cert = self._cert_current(record.certificate_id)
        if current_cert is None:
            reason = "CERTIFICATE_SUPERSEDED"
        elif current_cert.status == "REJECTED":
            reason = "CERTIFICATE_REJECTED"
        elif current_cert.certificate_version > record.certificate_version:
            reason = "CERTIFICATE_SUPERSEDED"
        if reason is None and blocking is not None:
            reason = blocking
        if reason is None:
            authorized_at = self._ts_value(record.authorized_at)
            referenced = self.config.certificates.get(
                self._cert_key(record.certificate_id, record.certificate_version)
            )
            if referenced is not None and self._ts_value(referenced.certified_at) > authorized_at:
                reason = "EVIDENCE_TIMESTAMP_AFTER_AUTHORIZATION"
            else:
                evidence_at = self._basis_evidence_ts(record.basis)
                if evidence_at is not None and evidence_at > authorized_at:
                    reason = "EVIDENCE_TIMESTAMP_AFTER_AUTHORIZATION"
        return (reason is not None), reason, snapshot

    # -- serializers -------------------------------------------------------

    @staticmethod
    def _cert_wire(record: CertificateVersion) -> dict:
        return {
            "certificate_id": record.certificate_id,
            "certificate_version": record.certificate_version,
            "prior_version": record.prior_version,
            "project_id": record.project_id,
            "draw_id": record.draw_id,
            "draw_version": record.draw_version,
            "approved_completed_cents": record.approved_completed_cents,
            "retainage_cents": record.retainage_cents,
            "certified_amount_cents": record.certified_amount_cents,
            "reduction_cents": record.reduction_cents,
            "reduction_reason": record.reduction_reason,
            "status": record.status,
            "certified_at": record.certified_at,
        }

    def _cert_item(self, record: CertificateVersion) -> dict:
        item = self._cert_wire(record)
        current = self._cert_current(record.certificate_id)
        item["is_current"] = current is not None and current.certificate_version == record.certificate_version
        item["received_at"] = record.received_at
        return item

    @staticmethod
    def _report_wire(record: LienStatusReportVersion) -> dict:
        return {
            "report_id": record.report_id,
            "report_version": record.report_version,
            "prior_version": record.prior_version,
            "project_id": record.project_id,
            "draw_id": record.draw_id,
            "draw_version": record.draw_version,
            "waivers_received": [waiver.model_dump() for waiver in record.waivers_received],
            "open_lien_count": record.open_lien_count,
            "report_date": record.report_date,
            "status": record.status,
            "issued_at": record.issued_at,
        }

    def _report_item(self, record: LienStatusReportVersion) -> dict:
        item = self._report_wire(record)
        current = self._report_current(record.report_id)
        item["is_current"] = current is not None and current.report_version == record.report_version
        item["received_at"] = record.received_at
        return item

    @staticmethod
    def _auth_wire(record: FundingAuthorizationVersion) -> dict:
        return {
            "authorization_id": record.authorization_id,
            "authorization_version": record.authorization_version,
            "prior_version": record.prior_version,
            "project_id": record.project_id,
            "draw_id": record.draw_id,
            "draw_version": record.draw_version,
            "certificate_id": record.certificate_id,
            "certificate_version": record.certificate_version,
            "amount_cents": record.amount_cents,
            "payee_party_id": record.payee_party_id,
            "status": record.status,
            "authorized_at": record.authorized_at,
        }

    def _auth_item(self, record: FundingAuthorizationVersion) -> dict:
        item = self._auth_wire(record)
        stale, stale_reason, snapshot = self._stale(record)
        current = self._auth_current(record.authorization_id)
        item["exported_at"] = record.exported_at
        item["is_current"] = current is not None and current.authorization_version == record.authorization_version
        item["basis"] = record.basis.model_dump()
        item["stale"] = stale
        item["stale_reason"] = stale_reason
        item["current_prerequisite"] = snapshot
        item["revocation_reason"] = record.revocation_reason
        item["revocation_recorded_at"] = record.revocation_recorded_at
        return item

    @staticmethod
    def _draft_item(draft: FundingAuthorizationDraft) -> dict:
        return {
            "authorization_id": draft.authorization_id,
            "authorization_version": draft.authorization_version,
            "prior_version": draft.prior_version,
            "project_id": draft.project_id,
            "draw_id": draft.draw_id,
            "draw_version": draft.draw_version,
            "certificate_id": draft.certificate_id,
            "certificate_version": draft.certificate_version,
            "amount_cents": draft.amount_cents,
            "payee_party_id": draft.payee_party_id,
            "status": draft.status,
            "authorized_at": draft.authorized_at,
            "prepared_at": draft.prepared_at,
            "basis": draft.basis.model_dump(),
            "revocation_reason": draft.revocation_reason,
            "revocation_recorded_at": draft.revocation_recorded_at,
        }

    def _next_authorization_id(self, draw_id: str) -> str:
        entry = self.config.draw_schedule[draw_id]
        year = entry.period_start[:4]
        used = {record.authorization_id for record in self.config.funding_authorizations.values()}
        used |= {draft.authorization_id for draft in self.config.authorization_drafts.values()}
        pattern = re.compile(r"^FA-" + re.escape(year) + r"-(\d+)$")
        highest = 0
        for candidate in sorted(used):
            match = pattern.match(candidate)
            if match is not None:
                highest = max(highest, int(match.group(1)))
        number = highest + 1
        while f"FA-{year}-{number:03d}" in used:
            number += 1
        return f"FA-{year}-{number:03d}"

    # -- import tools -------------------------------------------------------

    @tool
    def import_certificate(
        self,
        certificate_id: str,
        certificate_version: int,
        prior_version: Optional[int],
        project_id: str,
        draw_id: str,
        draw_version: int,
        approved_completed_cents: int,
        retainage_cents: int,
        certified_amount_cents: int,
        reduction_cents: int,
        reduction_reason: Optional[str],
        status: Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"],
        certified_at: str,
    ) -> dict:
        """Receive one Calloway Architects certificate wire version and retain it immutably.

        Every received version is stored; the highest version per certificate_id is
        current even when versions arrive out of order, and lower versions stay
        available for audit but never become current. An exact duplicate, a
        conflicting same-version payload, or a higher version after a REJECTED
        current version is refused without any write.

        Args:
            certificate_id: Certificate business ID, project-scoped.
            certificate_version: Wire version, integer >= 1.
            prior_version: Immediately preceding version; null exactly at version 1.
            project_id: Project ID; must be HRB-2026.
            draw_id: Draw ID; must exist in the draw schedule.
            draw_version: Draw-request version carried as received; not verified here.
            approved_completed_cents: Architect-approved completed value, USD cents.
            retainage_cents: Retainage on the approved value, USD cents.
            certified_amount_cents: Net payable, USD cents; must equal approved minus retainage.
            reduction_cents: Gross reduction from the draw request value, USD cents.
            reduction_reason: Reason text; null exactly when reduction_cents is 0.
            status: CERTIFIED, CERTIFIED_AS_REDUCED or REJECTED.
            certified_at: Certification event timestamp, ISO 8601 UTC with offset or Z.

        Returns:
            The stored wire record with all thirteen certificate wire fields; feed
            certificate_id and certificate_version to get_funding_readiness. Errors
            return an error envelope with code duplicate_import,
            conflicting_version, certificate_terminal or a validation code.
        """
        for field_name, value in (
            ("certificate_id", certificate_id),
            ("project_id", project_id),
            ("draw_id", draw_id),
        ):
            error = self._str_error(value, field_name)
            if error is not None:
                return error
        for field_name, value, minimum in (
            ("certificate_version", certificate_version, 1),
            ("draw_version", draw_version, 1),
            ("approved_completed_cents", approved_completed_cents, 0),
            ("retainage_cents", retainage_cents, 0),
            ("certified_amount_cents", certified_amount_cents, 0),
            ("reduction_cents", reduction_cents, 0),
        ):
            error = self._int_error(value, field_name, minimum)
            if error is not None:
                return error
        if prior_version is not None:
            error = self._int_error(prior_version, "prior_version", 1)
            if error is not None:
                return error
        if reduction_reason is not None:
            error = self._str_error(reduction_reason, "reduction_reason")
            if error is not None:
                return error
        if status not in _CERT_STATUSES:
            return self._refuse(
                "invalid_status",
                "status must be CERTIFIED, CERTIFIED_AS_REDUCED or REJECTED",
                "status",
            )
        _, error = self._parse_ts(certified_at, "certified_at")
        if error is not None:
            return error

        if certificate_version == 1 and prior_version is not None:
            return self._refuse(
                "invalid_version_arithmetic",
                f"prior_version must be null for certificate {certificate_id} version 1",
                "prior_version",
            )
        if certificate_version > 1 and prior_version != certificate_version - 1:
            return self._refuse(
                "invalid_version_arithmetic",
                f"prior_version must be {certificate_version - 1} for certificate {certificate_id} "
                f"version {certificate_version}",
                "prior_version",
            )
        if project_id != self.config.project.project_id:
            return self._refuse(
                "unknown_project",
                f"project_id must be {self.config.project.project_id}",
                "project_id",
            )
        if draw_id not in self.config.draw_schedule:
            return self._refuse(
                "unknown_draw",
                f"draw_id {draw_id} is not present in the draw schedule; use get_reference_data to list draw IDs",
                "draw_id",
            )
        if certified_amount_cents != approved_completed_cents - retainage_cents:
            return self._refuse(
                "amount_inconsistent",
                f"certified_amount_cents {certified_amount_cents} must equal approved_completed_cents "
                f"{approved_completed_cents} minus retainage_cents {retainage_cents}",
                "certified_amount_cents",
            )
        if reduction_cents == 0 and reduction_reason is not None:
            return self._refuse(
                "invalid_reduction_reason",
                "reduction_reason must be null when reduction_cents is 0",
                "reduction_reason",
            )
        if reduction_cents > 0 and reduction_reason is None:
            return self._refuse(
                "invalid_reduction_reason",
                f"reduction_reason is required when reduction_cents is {reduction_cents}",
                "reduction_reason",
            )
        if status == "CERTIFIED" and reduction_cents != 0:
            return self._refuse(
                "status_reduction_conflict",
                "a CERTIFIED certificate must carry reduction_cents 0; use CERTIFIED_AS_REDUCED for a reduction",
                "status",
            )
        if status == "CERTIFIED_AS_REDUCED" and reduction_cents == 0:
            return self._refuse(
                "status_reduction_conflict",
                "a CERTIFIED_AS_REDUCED certificate must carry reduction_cents greater than 0",
                "status",
            )

        key = self._cert_key(certificate_id, certificate_version)
        candidate = CertificateVersion(
            certificate_id=certificate_id,
            certificate_version=certificate_version,
            prior_version=prior_version,
            project_id=project_id,
            draw_id=draw_id,
            draw_version=draw_version,
            approved_completed_cents=approved_completed_cents,
            retainage_cents=retainage_cents,
            certified_amount_cents=certified_amount_cents,
            reduction_cents=reduction_cents,
            reduction_reason=reduction_reason,
            status=status,
            certified_at=certified_at,
            received_at=self.config.current_time,
        )
        existing = self.config.certificates.get(key)
        if existing is not None:
            same = existing.model_dump(exclude={"received_at"}) == candidate.model_dump(exclude={"received_at"})
            if same:
                return self._refuse(
                    "duplicate_import",
                    f"Certificate {certificate_id} version {certificate_version} already exists",
                    "certificate_version",
                )
            return self._refuse(
                "conflicting_version",
                f"Certificate {certificate_id} version {certificate_version} was already received with different "
                f"values; corrections require a higher certificate_version",
                "certificate_version",
            )
        current = self._cert_current(certificate_id)
        if (
            current is not None
            and current.status == "REJECTED"
            and certificate_version > current.certificate_version
        ):
            return self._refuse(
                "certificate_terminal",
                f"Certificate {certificate_id} version {current.certificate_version} is REJECTED and terminal; "
                f"a replacement requires a new certificate_id with prior_version null",
                "certificate_id",
            )

        dump = self.config.model_dump()
        dump["certificates"][key] = candidate.model_dump()
        self._commit(dump)
        return self._cert_wire(self.config.certificates[key])

    @tool
    def import_lien_status(
        self,
        report_id: str,
        report_version: int,
        prior_version: Optional[int],
        project_id: str,
        draw_id: str,
        draw_version: int,
        waivers_received: List[dict],
        open_lien_count: int,
        report_date: str,
        status: Literal["CLEAR", "EXCEPTIONS"],
        issued_at: str,
    ) -> dict:
        """Receive one Beacon Title lien-status report wire version and retain it immutably.

        Every version is stored; the highest version per report_id is current even
        when versions arrive out of order, and reports are never terminal because a
        higher version supersedes a lower one. Waiver entries and open_lien_count are
        preserved as reported and are not re-derived. Exact duplicates and
        conflicting same-version payloads are refused without any write.

        Args:
            report_id: Report business ID, project-scoped.
            report_version: Wire version, integer >= 1.
            prior_version: Immediately preceding version; null exactly at version 1.
            project_id: Project ID; must be HRB-2026.
            draw_id: Draw ID covered by the report; must exist in the draw schedule.
            draw_version: Draw-request version carried as received.
            waivers_received: List of objects with contract_id (str), waiver_id (str),
                waiver_version (int >= 1) and amount_cents (int >= 0).
            open_lien_count: Reported open lien count, integer >= 0.
            report_date: Report date, YYYY-MM-DD.
            status: CLEAR or EXCEPTIONS.
            issued_at: Report issuance timestamp, ISO 8601 UTC with offset or Z.

        Returns:
            The stored wire record with all report wire fields including the full
            waivers_received array; feed report_id to list_lien_statuses. Errors return
            an error envelope with code duplicate_import, conflicting_version,
            invalid_waivers_received or a validation code.
        """
        for field_name, value in (
            ("report_id", report_id),
            ("project_id", project_id),
            ("draw_id", draw_id),
        ):
            error = self._str_error(value, field_name)
            if error is not None:
                return error
        for field_name, value, minimum in (
            ("report_version", report_version, 1),
            ("draw_version", draw_version, 1),
            ("open_lien_count", open_lien_count, 0),
        ):
            error = self._int_error(value, field_name, minimum)
            if error is not None:
                return error
        if prior_version is not None:
            error = self._int_error(prior_version, "prior_version", 1)
            if error is not None:
                return error
        if status not in _REPORT_STATUSES:
            return self._refuse("invalid_status", "status must be CLEAR or EXCEPTIONS", "status")
        error = self._parse_date(report_date, "report_date")
        if error is not None:
            return error
        _, error = self._parse_ts(issued_at, "issued_at")
        if error is not None:
            return error
        if not isinstance(waivers_received, list):
            return self._refuse(
                "invalid_waivers_received", "waivers_received must be a list of waiver objects", "waivers_received"
            )
        waivers: List[WaiverEntry] = []
        for index, raw in enumerate(waivers_received):
            if not isinstance(raw, dict):
                return self._refuse(
                    "invalid_waivers_received",
                    f"waivers_received[{index}] must be an object with contract_id, waiver_id, "
                    f"waiver_version and amount_cents",
                    "waivers_received",
                )
            unknown = sorted(set(raw) - {"contract_id", "waiver_id", "waiver_version", "amount_cents"})
            if unknown:
                return self._refuse(
                    "invalid_waivers_received",
                    f"waivers_received[{index}] carries unsupported keys {unknown}; allowed keys are "
                    f"contract_id, waiver_id, waiver_version and amount_cents",
                    "waivers_received",
                )
            for field_name in ("contract_id", "waiver_id"):
                value = raw.get(field_name)
                if not isinstance(value, str) or not value.strip():
                    return self._refuse(
                        "invalid_waivers_received",
                        f"waivers_received[{index}].{field_name} must be a non-empty string",
                        "waivers_received",
                    )
            error = self._int_error(raw.get("waiver_version"), f"waivers_received[{index}].waiver_version", 1)
            if error is not None:
                return error
            error = self._int_error(raw.get("amount_cents"), f"waivers_received[{index}].amount_cents", 0)
            if error is not None:
                return error
            waivers.append(
                WaiverEntry(
                    contract_id=raw["contract_id"],
                    waiver_id=raw["waiver_id"],
                    waiver_version=raw["waiver_version"],
                    amount_cents=raw["amount_cents"],
                )
            )

        if report_version == 1 and prior_version is not None:
            return self._refuse(
                "invalid_version_arithmetic",
                f"prior_version must be null for report {report_id} version 1",
                "prior_version",
            )
        if report_version > 1 and prior_version != report_version - 1:
            return self._refuse(
                "invalid_version_arithmetic",
                f"prior_version must be {report_version - 1} for report {report_id} version {report_version}",
                "prior_version",
            )
        if project_id != self.config.project.project_id:
            return self._refuse(
                "unknown_project", f"project_id must be {self.config.project.project_id}", "project_id"
            )
        if draw_id not in self.config.draw_schedule:
            return self._refuse(
                "unknown_draw",
                f"draw_id {draw_id} is not present in the draw schedule; use get_reference_data to list draw IDs",
                "draw_id",
            )

        key = self._report_key(report_id, report_version)
        candidate = LienStatusReportVersion(
            report_id=report_id,
            report_version=report_version,
            prior_version=prior_version,
            project_id=project_id,
            draw_id=draw_id,
            draw_version=draw_version,
            waivers_received=waivers,
            open_lien_count=open_lien_count,
            report_date=report_date,
            status=status,
            issued_at=issued_at,
            received_at=self.config.current_time,
        )
        existing = self.config.lien_statuses.get(key)
        if existing is not None:
            same = existing.model_dump(exclude={"received_at"}) == candidate.model_dump(exclude={"received_at"})
            if same:
                return self._refuse(
                    "duplicate_import",
                    f"Lien-status report {report_id} version {report_version} already exists",
                    "report_version",
                )
            return self._refuse(
                "conflicting_version",
                f"Lien-status report {report_id} version {report_version} was already received with different "
                f"values; corrections require a higher report_version",
                "report_version",
            )

        dump = self.config.model_dump()
        dump["lien_statuses"][key] = candidate.model_dump()
        self._commit(dump)
        return self._report_wire(self.config.lien_statuses[key])

    # -- read tools ---------------------------------------------------------

    @tool
    def list_certificates(
        self,
        certificate_id: Optional[str] = None,
        draw_id: Optional[str] = None,
        status: Optional[Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"]] = None,
        current_only: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List imported certificate wire versions with every wire field and currentness.

        Filters are conjunctive. Rows are ordered by certificate_id ascending and
        certificate_version descending.

        Args:
            certificate_id: Optional exact certificate business ID filter.
            draw_id: Optional exact draw ID filter.
            status: Optional status filter: CERTIFIED, CERTIFIED_AS_REDUCED or REJECTED.
            current_only: When true, return only the highest stored version per certificate_id.
            limit: Maximum rows to return, 1-100. Default 50.
            offset: Zero-based row offset. Default 0.

        Returns:
            An object with items (wire fields plus is_current and received_at), total,
            limit and offset; pass certificate_id and certificate_version to
            get_funding_readiness or prepare_funding_authorization.
        """
        real_limit, real_offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        if certificate_id is not None:
            error = self._str_error(certificate_id, "certificate_id")
            if error is not None:
                return error
        if draw_id is not None:
            error = self._str_error(draw_id, "draw_id")
            if error is not None:
                return error
        if status is not None and status not in _CERT_STATUSES:
            return self._refuse(
                "invalid_parameter",
                "status must be CERTIFIED, CERTIFIED_AS_REDUCED or REJECTED",
                "status",
            )
        if current_only is not None and not isinstance(current_only, bool):
            return self._refuse("invalid_parameter", "current_only must be a boolean", "current_only")

        rows = list(self.config.certificates.values())
        if certificate_id is not None:
            rows = [row for row in rows if row.certificate_id == certificate_id]
        if draw_id is not None:
            rows = [row for row in rows if row.draw_id == draw_id]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if current_only:
            kept = []
            for row in rows:
                current = self._cert_current(row.certificate_id)
                if current is not None and current.certificate_version == row.certificate_version:
                    kept.append(row)
            rows = kept
        rows.sort(key=lambda row: (row.certificate_id, -row.certificate_version))
        page = rows[real_offset : real_offset + real_limit]
        return {
            "items": [self._cert_item(row) for row in page],
            "total": len(rows),
            "limit": real_limit,
            "offset": real_offset,
        }

    @tool
    def list_lien_statuses(
        self,
        report_id: Optional[str] = None,
        draw_id: Optional[str] = None,
        status: Optional[Literal["CLEAR", "EXCEPTIONS"]] = None,
        current_only: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List imported lien-status report versions with every field and currentness.

        Filters are conjunctive. Rows are ordered by report_id ascending and
        report_version descending, and each item carries the full waivers_received
        array exactly as reported.

        Args:
            report_id: Optional exact report business ID filter.
            draw_id: Optional exact draw ID filter.
            status: Optional status filter: CLEAR or EXCEPTIONS.
            current_only: When true, return only the highest stored version per report_id.
            limit: Maximum rows to return, 1-100. Default 50.
            offset: Zero-based row offset. Default 0.

        Returns:
            An object with items (report wire fields plus is_current and received_at),
            total, limit and offset; current_only true shows the report version that
            gates the next draw's authorization.
        """
        real_limit, real_offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        if report_id is not None:
            error = self._str_error(report_id, "report_id")
            if error is not None:
                return error
        if draw_id is not None:
            error = self._str_error(draw_id, "draw_id")
            if error is not None:
                return error
        if status is not None and status not in _REPORT_STATUSES:
            return self._refuse("invalid_parameter", "status must be CLEAR or EXCEPTIONS", "status")
        if current_only is not None and not isinstance(current_only, bool):
            return self._refuse("invalid_parameter", "current_only must be a boolean", "current_only")

        rows = list(self.config.lien_statuses.values())
        if report_id is not None:
            rows = [row for row in rows if row.report_id == report_id]
        if draw_id is not None:
            rows = [row for row in rows if row.draw_id == draw_id]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if current_only:
            kept = []
            for row in rows:
                current = self._report_current(row.report_id)
                if current is not None and current.report_version == row.report_version:
                    kept.append(row)
            rows = kept
        rows.sort(key=lambda row: (row.report_id, -row.report_version))
        page = rows[real_offset : real_offset + real_limit]
        return {
            "items": [self._report_item(row) for row in page],
            "total": len(rows),
            "limit": real_limit,
            "offset": real_offset,
        }

    @tool
    def list_funding_authorizations(
        self,
        authorization_id: Optional[str] = None,
        draw_id: Optional[str] = None,
        certificate_id: Optional[str] = None,
        status: Optional[Literal["AUTHORIZED", "REVOKED"]] = None,
        current_only: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List exported funding-authorization wire versions with basis and computed staleness.

        Filters are conjunctive. Rows are ordered by authorization_id ascending and
        authorization_version descending. Staleness is recomputed on every read from
        stored evidence: a superseded or REJECTED certificate, a missing or
        EXCEPTIONS prior-draw report, or evidence dated after authorized_at.

        Args:
            authorization_id: Optional exact authorization business ID filter.
            draw_id: Optional exact draw ID filter.
            certificate_id: Optional exact certificate ID filter.
            status: Optional status filter: AUTHORIZED or REVOKED.
            current_only: When true, return only the highest stored version per authorization_id.
            limit: Maximum rows to return, 1-100. Default 50.
            offset: Zero-based row offset. Default 0.

        Returns:
            An object with items (wire fields plus exported_at, is_current, basis, stale,
            stale_reason, current_prerequisite, revocation_reason, revocation_recorded_at),
            total, limit and offset. stale_reason names why a revocation is required.
        """
        real_limit, real_offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        for field_name, value in (
            ("authorization_id", authorization_id),
            ("draw_id", draw_id),
            ("certificate_id", certificate_id),
        ):
            if value is not None:
                error = self._str_error(value, field_name)
                if error is not None:
                    return error
        if status is not None and status not in _AUTH_STATUSES:
            return self._refuse("invalid_parameter", "status must be AUTHORIZED or REVOKED", "status")
        if current_only is not None and not isinstance(current_only, bool):
            return self._refuse("invalid_parameter", "current_only must be a boolean", "current_only")

        rows = list(self.config.funding_authorizations.values())
        if authorization_id is not None:
            rows = [row for row in rows if row.authorization_id == authorization_id]
        if draw_id is not None:
            rows = [row for row in rows if row.draw_id == draw_id]
        if certificate_id is not None:
            rows = [row for row in rows if row.certificate_id == certificate_id]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if current_only:
            kept = []
            for row in rows:
                current = self._auth_current(row.authorization_id)
                if current is not None and current.authorization_version == row.authorization_version:
                    kept.append(row)
            rows = kept
        rows.sort(key=lambda row: (row.authorization_id, -row.authorization_version))
        page = rows[real_offset : real_offset + real_limit]
        return {
            "items": [self._auth_item(row) for row in page],
            "total": len(rows),
            "limit": real_limit,
            "offset": real_offset,
        }

    @tool
    def list_authorization_drafts(
        self,
        authorization_id: Optional[str] = None,
        draw_id: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List unsent authorization drafts so the operator can export or discard them.

        Filters are conjunctive. Rows are ordered by authorization_id ascending and
        authorization_version descending.

        Args:
            authorization_id: Optional exact authorization business ID filter.
            draw_id: Optional exact draw ID filter.
            limit: Maximum rows to return, 1-100. Default 50.
            offset: Zero-based row offset. Default 0.

        Returns:
            An object with items (draft wire-mirroring fields plus prepared_at, basis,
            revocation_reason and revocation_recorded_at), total, limit and offset; pass
            authorization_id and authorization_version to export_funding_authorization
            or discard_authorization_draft.
        """
        real_limit, real_offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        for field_name, value in (("authorization_id", authorization_id), ("draw_id", draw_id)):
            if value is not None:
                error = self._str_error(value, field_name)
                if error is not None:
                    return error
        rows = list(self.config.authorization_drafts.values())
        if authorization_id is not None:
            rows = [row for row in rows if row.authorization_id == authorization_id]
        if draw_id is not None:
            rows = [row for row in rows if row.draw_id == draw_id]
        rows.sort(key=lambda row: (row.authorization_id, -row.authorization_version))
        page = rows[real_offset : real_offset + real_limit]
        return {
            "items": [self._draft_item(row) for row in page],
            "total": len(rows),
            "limit": real_limit,
            "offset": real_offset,
        }

    @tool
    def get_funding_readiness(self, certificate_id: str, certificate_version: int) -> dict:
        """Preview whether one explicit certificate version can be authorized, without writing.

        Checks currentness, project and draw validity, the certificate status, and the
        lien prerequisite: closing policy TL-2026-0001 for Draw 1, or the current
        highest lien-status report of the immediately preceding draw being CLEAR for
        Draw 2 onward. No pay-application deadline cutoff is applied.

        Args:
            certificate_id: Certificate business ID; discoverable through list_certificates.
            certificate_version: Explicit certificate version to evaluate.

        Returns:
            An object with eligible, blocking_reasons (codes such as
            CERTIFICATE_NOT_CURRENT, CERTIFICATE_REJECTED, MISSING_PRIOR_LIEN_REPORT,
            PRIOR_LIEN_EXCEPTIONS), the derived amount_cents and payee_party_id, the
            prerequisite evidence, and the draw's current AUTHORIZED authorization or null.
        """
        error = self._str_error(certificate_id, "certificate_id")
        if error is not None:
            return error
        error = self._int_error(certificate_version, "certificate_version", 1)
        if error is not None:
            return error

        evaluation = self._evaluate(certificate_id, certificate_version)
        certificate = evaluation["certificate"]
        snapshot = evaluation["prerequisite"]
        reasons = evaluation["reasons"]
        active = None
        draw_id = None
        if certificate is not None:
            draw_id = certificate.draw_id
            active = self._current_authorized_for_draw(certificate.draw_id)

        current_authorization = None
        if active is not None:
            stale, stale_reason, _snapshot = self._stale(active)
            current_authorization = {
                "authorization_id": active.authorization_id,
                "authorization_version": active.authorization_version,
                "status": active.status,
                "amount_cents": active.amount_cents,
                "certificate_id": active.certificate_id,
                "certificate_version": active.certificate_version,
                "authorized_at": active.authorized_at,
                "stale": stale,
                "stale_reason": stale_reason,
            }

        return {
            "eligible": not reasons,
            "blocking_reasons": reasons,
            "certificate_id": certificate_id,
            "certificate_version": certificate_version,
            "certificate_status": certificate.status if certificate is not None else None,
            "draw_id": draw_id,
            "draw_version": certificate.draw_version if certificate is not None else None,
            "amount_cents": certificate.certified_amount_cents if certificate is not None else None,
            "payee_party_id": _FIXED_PAYEE,
            "prerequisite": snapshot,
            "current_authorization": current_authorization,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Return the static project, party, contract, closing-policy and draw-schedule records.

        Read-only. The reference set is fixed, so no pagination or filtering applies.

        Returns:
            An object with project (including time_zone, currency and retainage_bps),
            parties, contracts, closing_policy and draw_schedule (14 monthly entries,
            sequence 1 being the June 2026 billing period with DRW-2026-001); use the
            draw IDs here when reading readiness or importing peer wires.
        """
        project = self.config.project
        closing_policy = None
        for candidate in sorted(self.config.closing_policies.values(), key=lambda item: item.policy_id):
            if candidate.project_id == project.project_id:
                closing_policy = candidate.model_dump()
                break
        return {
            "project": project.model_dump(),
            "parties": [
                self.config.parties[key].model_dump() for key in sorted(self.config.parties)
            ],
            "contracts": [
                self.config.contracts[key].model_dump() for key in sorted(self.config.contracts)
            ],
            "closing_policy": closing_policy,
            "draw_schedule": [
                entry.model_dump()
                for entry in sorted(self.config.draw_schedule.values(), key=lambda item: item.sequence)
            ],
        }

    # -- prepare / export / discard ----------------------------------------

    @tool
    def prepare_funding_authorization(
        self,
        certificate_id: str,
        certificate_version: int,
        authorization_id: Optional[str] = None,
        authorized_at: Optional[str] = None,
    ) -> dict:
        """Prepare an unsent funding-authorization draft for a current eligible certificate.

        The amount is derived from the certificate's certified_amount_cents and the
        payee is fixed at GC-001. Omitting authorization_id allocates the next unused
        FA-YYYY-NNN for a new version 1; supplying an existing non-terminal ID that
        names the same certificate and draw prepares the next higher version; a change
        of certificate_id or draw_id is refused and needs a REVOKED record plus a new
        ID. A new ID is refused while another current AUTHORIZED record exists for the
        draw. Nothing is sent until export_funding_authorization is called.

        Args:
            certificate_id: Certificate business ID to authorize; discoverable through
                list_certificates.
            certificate_version: Explicit current certificate version to authorize.
            authorization_id: Optional. Omit to allocate a new FA-YYYY-NNN; supply an
                unused ID to reuse a discarded draft identifier, or an existing
                non-terminal ID to prepare a reissue.
            authorized_at: Optional ISO 8601 UTC timestamp; omit to use current_time.
                Must not precede certified_at or the prior-draw report issued_at and
                must not be later than current_time.

        Returns:
            The stored draft with its wire-mirroring fields, prepared_at and the captured
            basis; pass its authorization_id and authorization_version to
            export_funding_authorization or discard_authorization_draft. Refusals return
            an error envelope and write nothing.
        """
        error = self._str_error(certificate_id, "certificate_id")
        if error is not None:
            return error
        error = self._int_error(certificate_version, "certificate_version", 1)
        if error is not None:
            return error
        if authorization_id is not None:
            error = self._str_error(authorization_id, "authorization_id")
            if error is not None:
                return error

        evaluation = self._evaluate(certificate_id, certificate_version)
        certificate = evaluation["certificate"]
        if certificate is None:
            return self._refuse(
                "certificate_not_found",
                f"Certificate {certificate_id} version {certificate_version} has not been received; "
                f"import it with import_certificate first",
                "certificate_version",
            )
        reasons = evaluation["reasons"]
        if "CERTIFICATE_NOT_CURRENT" in reasons:
            current = self._cert_current(certificate_id)
            current_version = current.certificate_version if current is not None else None
            return self._refuse(
                "certificate_not_current",
                f"Certificate {certificate_id} version {certificate_version} is not current; "
                f"version {current_version} is current and must be authorized instead",
                "certificate_version",
            )
        if "CERTIFICATE_REJECTED" in reasons:
            return self._refuse(
                "certificate_rejected",
                f"Certificate {certificate_id} version {certificate_version} is REJECTED and cannot be authorized",
                "certificate_version",
            )
        if "UNKNOWN_PROJECT" in reasons:
            return self._refuse(
                "unknown_project",
                f"Certificate {certificate_id} names project {certificate.project_id}; "
                f"only {self.config.project.project_id} can be funded",
                "project_id",
            )
        if "UNKNOWN_DRAW" in reasons:
            return self._refuse(
                "unknown_draw",
                f"Certificate {certificate_id} names draw {certificate.draw_id}, which is not in the draw schedule",
                "draw_id",
            )
        snapshot = evaluation["prerequisite"]
        blocking = next(
            (
                reason
                for reason in reasons
                if reason
                in ("MISSING_CLOSING_POLICY", "MISSING_PRIOR_LIEN_REPORT", "PRIOR_LIEN_EXCEPTIONS", "PRIOR_LIEN_WRONG_PROJECT")
            ),
            None,
        )
        if blocking is not None:
            code = blocking.lower()
            if blocking == "MISSING_CLOSING_POLICY":
                message = (
                    f"Draw {certificate.draw_id} is Draw 1 and requires closing title policy TL-2026-0001 "
                    f"in the reference data"
                )
            else:
                message = (
                    f"Draw {certificate.draw_id} requires the current highest lien-status report for the "
                    f"immediately preceding draw {snapshot.get('prior_draw_id')} with status CLEAR; "
                    f"current evidence is {blocking}"
                )
            return self._refuse(code, message, "draw_id")

        now = self._now()
        certified_at_value = self._ts_value(certificate.certified_at)
        evidence_at = evaluation["evidence_at"]
        if authorized_at is None:
            authorized_text = self.config.current_time
            authorized_value = now
        else:
            authorized_value, error = self._parse_ts(authorized_at, "authorized_at")
            if error is not None:
                return error
            authorized_text = authorized_at
        if authorized_value < certified_at_value:
            return self._refuse(
                "authorized_at_before_evidence",
                f"authorized_at {authorized_text} must not precede certificate {certificate_id} "
                f"version {certificate_version} certified_at {certificate.certified_at}",
                "authorized_at",
            )
        if evidence_at is not None and authorized_value < evidence_at:
            return self._refuse(
                "authorized_at_before_evidence",
                f"authorized_at {authorized_text} must not precede prior-draw lien-status report "
                f"{snapshot.get('prior_report_id')} version {snapshot.get('prior_report_version')} issued_at",
                "authorized_at",
            )
        if authorized_value > now:
            return self._refuse(
                "authorized_at_in_future",
                f"authorized_at {authorized_text} must not be later than current_time {self.config.current_time}",
                "authorized_at",
            )

        existing_current = None
        if authorization_id is None:
            target_id = self._next_authorization_id(certificate.draw_id)
            version = 1
            prior = None
        else:
            target_id = authorization_id
            for draft in self.config.authorization_drafts.values():
                if draft.authorization_id == target_id:
                    return self._refuse(
                        "draft_exists",
                        f"Authorization {target_id} already has unsent draft version {draft.authorization_version}; "
                        f"export or discard it before preparing another version",
                        "authorization_id",
                    )
            existing_current = self._auth_current(target_id)
            if existing_current is None:
                version = 1
                prior = None
            else:
                if existing_current.status == "REVOKED":
                    return self._refuse(
                        "authorization_terminal",
                        f"Authorization {target_id} version {existing_current.authorization_version} is REVOKED and "
                        f"terminal; a replacement requires a new authorization_id with prior_version null",
                        "authorization_id",
                    )
                if (
                    existing_current.certificate_id != certificate.certificate_id
                    or existing_current.draw_id != certificate.draw_id
                ):
                    return self._refuse(
                        "reference_change_requires_new_id",
                        f"Authorization {target_id} names certificate {existing_current.certificate_id} and draw "
                        f"{existing_current.draw_id}; changing certificate_id or draw_id requires a higher-version "
                        f"REVOKED record and a new authorization_id",
                        "authorization_id",
                    )
                version = existing_current.authorization_version + 1
                prior = existing_current.authorization_version

        other_active = self._current_authorized_for_draw(certificate.draw_id, exclude_id=target_id)
        if other_active is not None:
            return self._refuse(
                "active_authorization_exists",
                f"Draw {certificate.draw_id} already has current AUTHORIZED authorization "
                f"{other_active.authorization_id} version {other_active.authorization_version}; revoke it before "
                f"preparing another authorization_id",
                "draw_id",
            )

        key = self._auth_key(target_id, version)
        if key in self.config.authorization_drafts or key in self.config.funding_authorizations:
            return self._refuse(
                "version_already_used",
                f"Authorization {target_id} version {version} already exists; a new version number is required",
                "authorization_id",
            )

        basis = AuthorizationBasis(
            prerequisite_type=snapshot.get("prerequisite_type") or "CLOSING_POLICY",
            closing_policy_id=snapshot.get("closing_policy_id"),
            prior_draw_id=snapshot.get("prior_draw_id"),
            prior_report_id=snapshot.get("prior_report_id"),
            prior_report_version=snapshot.get("prior_report_version"),
            prior_report_status=snapshot.get("prior_report_status"),
            checked_at=self.config.current_time,
            stale_reason=None,
        )
        draft = FundingAuthorizationDraft(
            authorization_id=target_id,
            authorization_version=version,
            prior_version=prior,
            project_id=certificate.project_id,
            draw_id=certificate.draw_id,
            draw_version=certificate.draw_version,
            certificate_id=certificate.certificate_id,
            certificate_version=certificate.certificate_version,
            amount_cents=certificate.certified_amount_cents,
            payee_party_id=_FIXED_PAYEE,
            status="AUTHORIZED",
            authorized_at=authorized_text,
            prepared_at=self.config.current_time,
            basis=basis,
            revocation_reason=None,
            revocation_recorded_at=None,
        )
        dump = self.config.model_dump()
        dump["authorization_drafts"][key] = draft.model_dump()
        self._commit(dump)
        return self._draft_item(self.config.authorization_drafts[key])

    @tool
    def prepare_funding_authorization_revocation(
        self,
        authorization_id: str,
        reason_code: Literal[
            "CERTIFICATE_SUPERSEDED", "CERTIFICATE_REJECTED", "PRIOR_LIEN_EXCEPTIONS", "WRONG_REFERENCE"
        ],
    ) -> dict:
        """Prepare an unsent higher-version REVOKED draft for a current AUTHORIZED record.

        The REVOKED version preserves the authorization's amount, certificate and draw
        references and its original authorized_at, because the fixed wire has no
        revocation timestamp; the reason and decision time are kept in local audit.
        The record is not sent until export_funding_authorization is called, and
        REVOKED is terminal once exported.

        Args:
            authorization_id: Exported AUTHORIZED business ID to revoke; discoverable
                through list_funding_authorizations.
            reason_code: Local revocation reason: CERTIFICATE_SUPERSEDED,
                CERTIFICATE_REJECTED, PRIOR_LIEN_EXCEPTIONS or WRONG_REFERENCE.

        Returns:
            The stored REVOKED draft including basis (with the recorded stale_reason) and
            revocation_reason; export it with its authorization_id and
            authorization_version. Refusals return an error envelope and write nothing.
        """
        error = self._str_error(authorization_id, "authorization_id")
        if error is not None:
            return error
        if reason_code not in _REVOCATION_REASONS:
            return self._refuse(
                "invalid_reason_code",
                "reason_code must be CERTIFICATE_SUPERSEDED, CERTIFICATE_REJECTED, PRIOR_LIEN_EXCEPTIONS "
                "or WRONG_REFERENCE",
                "reason_code",
            )
        current = self._auth_current(authorization_id)
        if current is None:
            return self._refuse(
                "authorization_not_found",
                f"Authorization {authorization_id} has never been exported; prepare and export it first, or "
                f"discard any unsent draft instead of revoking",
                "authorization_id",
            )
        if current.status == "REVOKED":
            return self._refuse(
                "authorization_terminal",
                f"Authorization {authorization_id} version {current.authorization_version} is already REVOKED and "
                f"terminal; a replacement requires a new authorization_id",
                "authorization_id",
            )
        for draft in self.config.authorization_drafts.values():
            if draft.authorization_id == authorization_id:
                return self._refuse(
                    "draft_exists",
                    f"Authorization {authorization_id} already has unsent draft version {draft.authorization_version}; "
                    f"export or discard it before preparing a revocation",
                    "authorization_id",
                )

        version = current.authorization_version + 1
        key = self._auth_key(authorization_id, version)
        basis = current.basis.model_copy(update={"stale_reason": reason_code})
        draft = FundingAuthorizationDraft(
            authorization_id=current.authorization_id,
            authorization_version=version,
            prior_version=current.authorization_version,
            project_id=current.project_id,
            draw_id=current.draw_id,
            draw_version=current.draw_version,
            certificate_id=current.certificate_id,
            certificate_version=current.certificate_version,
            amount_cents=current.amount_cents,
            payee_party_id=current.payee_party_id,
            status="REVOKED",
            authorized_at=current.authorized_at,
            prepared_at=self.config.current_time,
            basis=basis,
            revocation_reason=reason_code,
            revocation_recorded_at=self.config.current_time,
        )
        dump = self.config.model_dump()
        dump["authorization_drafts"][key] = draft.model_dump()
        self._commit(dump)
        return self._draft_item(self.config.authorization_drafts[key])

    @tool
    def export_funding_authorization(self, authorization_id: str, authorization_version: int) -> dict:
        """Export the selected unsent draft to Beacon Title as the fixed funding-authorization wire.

        For an AUTHORIZED draft the full evidence is revalidated: the certificate
        version must still be current and eligible, the Draw 1 closing policy or the
        prior-draw CLEAR report must still hold, amount_cents must equal the
        certificate's certified_amount_cents, the payee must be GC-001, authorized_at
        must not precede certified_at or the recorded prior report issued_at nor exceed
        current_time, and no other current AUTHORIZED record may exist for the draw. A
        REVOKED draft must reverse the current AUTHORIZED version of the same
        authorization_id with unchanged amount and references. Refusal leaves the draft
        and every wire unchanged.

        Args:
            authorization_id: Draft authorization business ID; discoverable through
                list_authorization_drafts.
            authorization_version: Explicit unsent draft version to export.

        Returns:
            The immutable wire record with exactly the funding-authorization wire keys
            (authorization_id, authorization_version, prior_version, project_id, draw_id,
            draw_version, certificate_id, certificate_version, amount_cents,
            payee_party_id, status, authorized_at). Errors return an error envelope.
        """
        error = self._str_error(authorization_id, "authorization_id")
        if error is not None:
            return error
        error = self._int_error(authorization_version, "authorization_version", 1)
        if error is not None:
            return error
        key = self._auth_key(authorization_id, authorization_version)
        draft = self.config.authorization_drafts.get(key)
        if draft is None:
            return self._refuse(
                "draft_not_found",
                f"No unsent draft exists for authorization {authorization_id} version {authorization_version}; "
                f"prepare it with prepare_funding_authorization first",
                "authorization_version",
            )
        current = self._auth_current(authorization_id)
        expected_next = 1 if current is None else current.authorization_version + 1
        if authorization_version != expected_next:
            return self._refuse(
                "stale_draft",
                f"Draft version {authorization_version} of authorization {authorization_id} is not the next unsent "
                f"version {expected_next}; discard it or prepare version {expected_next}",
                "authorization_version",
            )

        if draft.status == "AUTHORIZED":
            certificate = self.config.certificates.get(
                self._cert_key(draft.certificate_id, draft.certificate_version)
            )
            if certificate is None:
                return self._refuse(
                    "certificate_not_found",
                    f"Certificate {draft.certificate_id} version {draft.certificate_version} is no longer stored; "
                    f"discard this draft",
                    "certificate_id",
                )
            current_cert = self._cert_current(draft.certificate_id)
            if current_cert is None or current_cert.certificate_version != draft.certificate_version:
                current_version = current_cert.certificate_version if current_cert is not None else None
                return self._refuse(
                    "certificate_not_current",
                    f"Certificate {draft.certificate_id} version {draft.certificate_version} is no longer current "
                    f"(version {current_version} is); prepare a new authorization version",
                    "certificate_version",
                )
            if certificate.status == "REJECTED":
                return self._refuse(
                    "certificate_rejected",
                    f"Certificate {draft.certificate_id} version {draft.certificate_version} is REJECTED; prepare a "
                    f"revocation instead",
                    "certificate_version",
                )
            if certificate.project_id != self.config.project.project_id:
                return self._refuse(
                    "unknown_project",
                    f"Certificate {draft.certificate_id} names project {certificate.project_id}; only "
                    f"{self.config.project.project_id} can be funded",
                    "project_id",
                )
            if certificate.draw_id not in self.config.draw_schedule:
                return self._refuse(
                    "unknown_draw",
                    f"Certificate {draft.certificate_id} names draw {certificate.draw_id}, which is not in the draw "
                    f"schedule",
                    "draw_id",
                )
            snapshot, blocking, _evidence_at = self._prerequisite(certificate.draw_id)
            if blocking is not None:
                return self._refuse(
                    blocking.lower(),
                    f"Draw {certificate.draw_id} lien prerequisite no longer holds; current evidence is {blocking}",
                    "draw_id",
                )
            if draft.amount_cents != certificate.certified_amount_cents:
                return self._refuse(
                    "amount_mismatch",
                    f"Draft amount_cents {draft.amount_cents} must equal certificate {draft.certificate_id} version "
                    f"{draft.certificate_version} certified_amount_cents {certificate.certified_amount_cents}",
                    "amount_cents",
                )
            if draft.payee_party_id != _FIXED_PAYEE:
                return self._refuse(
                    "invalid_payee",
                    f"payee_party_id must be {_FIXED_PAYEE}",
                    "payee_party_id",
                )
            authorized_value = self._ts_value(draft.authorized_at)
            certified_value = self._ts_value(certificate.certified_at)
            if authorized_value < certified_value:
                return self._refuse(
                    "authorized_at_before_evidence",
                    f"authorized_at {draft.authorized_at} precedes certificate {draft.certificate_id} version "
                    f"{draft.certificate_version} certified_at {certificate.certified_at}; prepare a corrected draft",
                    "authorized_at",
                )
            evidence_at = self._basis_evidence_ts(draft.basis)
            if evidence_at is not None and authorized_value < evidence_at:
                return self._refuse(
                    "authorized_at_before_evidence",
                    f"authorized_at {draft.authorized_at} precedes the prior-draw lien-status report "
                    f"{draft.basis.prior_report_id} version {draft.basis.prior_report_version} issued_at",
                    "authorized_at",
                )
            if authorized_value > self._now():
                return self._refuse(
                    "authorized_at_in_future",
                    f"authorized_at {draft.authorized_at} is later than current_time {self.config.current_time}",
                    "authorized_at",
                )
            other_active = self._current_authorized_for_draw(certificate.draw_id, exclude_id=authorization_id)
            if other_active is not None:
                return self._refuse(
                    "active_authorization_exists",
                    f"Draw {certificate.draw_id} already has current AUTHORIZED authorization "
                    f"{other_active.authorization_id} version {other_active.authorization_version}; revoke it first",
                    "draw_id",
                )
        else:
            if current is None or current.status != "AUTHORIZED":
                return self._refuse(
                    "invalid_revocation_target",
                    f"Revocation draft for {authorization_id} does not reverse a current AUTHORIZED record; discard it",
                    "authorization_id",
                )
            if draft.prior_version != current.authorization_version:
                return self._refuse(
                    "stale_draft",
                    f"Revocation draft must reverse authorization {authorization_id} version "
                    f"{current.authorization_version}",
                    "authorization_version",
                )
            preserved = (
                draft.project_id == current.project_id
                and draft.draw_id == current.draw_id
                and draft.draw_version == current.draw_version
                and draft.certificate_id == current.certificate_id
                and draft.certificate_version == current.certificate_version
                and draft.amount_cents == current.amount_cents
                and draft.payee_party_id == current.payee_party_id
                and draft.authorized_at == current.authorized_at
            )
            if not preserved:
                return self._refuse(
                    "revocation_mismatch",
                    f"A REVOKED version must preserve authorization {authorization_id} version "
                    f"{current.authorization_version} project, draw, certificate, amount, payee and authorized_at",
                    "authorization_id",
                )

        record = FundingAuthorizationVersion(
            authorization_id=draft.authorization_id,
            authorization_version=draft.authorization_version,
            prior_version=draft.prior_version,
            project_id=draft.project_id,
            draw_id=draft.draw_id,
            draw_version=draft.draw_version,
            certificate_id=draft.certificate_id,
            certificate_version=draft.certificate_version,
            amount_cents=draft.amount_cents,
            payee_party_id=draft.payee_party_id,
            status=draft.status,
            authorized_at=draft.authorized_at,
            exported_at=self.config.current_time,
            basis=draft.basis,
            revocation_reason=draft.revocation_reason,
            revocation_recorded_at=draft.revocation_recorded_at,
        )
        dump = self.config.model_dump()
        dump["funding_authorizations"][key] = record.model_dump()
        del dump["authorization_drafts"][key]
        self._commit(dump)
        return self._auth_wire(self.config.funding_authorizations[key])

    @tool
    def discard_authorization_draft(self, authorization_id: str, authorization_version: int) -> dict:
        """Discard an unsent authorization draft without changing any received or exported wire.

        If the discarded version is 1 and nothing was exported under that ID, the
        identifier may be reused by a later prepare call; otherwise the last exported
        version remains current.

        Args:
            authorization_id: Draft authorization business ID to discard.
            authorization_version: Explicit draft version to discard.

        Returns:
            An object with authorization_id, authorization_version and discarded true;
            a missing draft returns an error envelope and writes nothing.
        """
        error = self._str_error(authorization_id, "authorization_id")
        if error is not None:
            return error
        error = self._int_error(authorization_version, "authorization_version", 1)
        if error is not None:
            return error
        key = self._auth_key(authorization_id, authorization_version)
        if key not in self.config.authorization_drafts:
            return self._refuse(
                "draft_not_found",
                f"No unsent draft exists for authorization {authorization_id} version {authorization_version}",
                "authorization_version",
            )
        dump = self.config.model_dump()
        del dump["authorization_drafts"][key]
        self._commit(dump)
        return {
            "authorization_id": authorization_id,
            "authorization_version": authorization_version,
            "discarded": True,
        }


TOOL_CLASS = NorthgateLending
