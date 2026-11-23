"""BeaconTitle environment: title officer and construction disbursing agent for Harborview."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Internal refusal carrier
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """Internal carrier for the native error envelope."""

    def __init__(self, payload: dict) -> None:
        super().__init__(payload["error"]["message"])
        self.payload = payload


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


# --------------------------------------------------------------------------- #
# Pure shared helpers
# --------------------------------------------------------------------------- #
def _vkey(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


def _covkey(draw_id: str, draw_version: int) -> str:
    return f"{draw_id}#{draw_version}"


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            _err("INVALID_ARGUMENT", f"{field} must be a non-empty string; received {type(value).__name__}", field)
        )
    if not value.strip():
        raise _Refusal(_err("INVALID_ARGUMENT", f"{field} must be a non-empty string", field))
    return value


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            _err(
                "INVALID_ARGUMENT",
                f"{field} must be an integer (USD cents and version numbers are integers, never floats or numeric strings); received {type(value).__name__} {value!r}",
                field,
            )
        )
    if minimum is not None and value < minimum:
        raise _Refusal(_err("INVALID_ARGUMENT", f"{field} must be an integer >= {minimum}; received {value}", field))
    return value


def _norm_ts(value: object, field: str):
    """Validate an ISO 8601 UTC timestamp and return (aware datetime, canonical text)."""
    if not isinstance(value, str):
        raise _Refusal(
            _err("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC timestamp string; received {type(value).__name__}", field)
        )
    text = value.strip()
    if not text:
        raise _Refusal(_err("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC timestamp", field))
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal(
            _err("INVALID_TIMESTAMP", f"{field} '{value}' is not a valid ISO 8601 timestamp; expected for example 2026-07-13T18:00:00Z", field)
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            _err("INVALID_TIMESTAMP", f"{field} '{value}' has no UTC offset; wire timestamps are ISO 8601 UTC such as 2026-07-13T18:00:00Z", field)
        )
    utc = parsed.astimezone(timezone.utc)
    return utc, utc.isoformat().replace("+00:00", "Z")


def _as_dt(value: str) -> datetime:
    text = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal(
            _err("INVALID_DATE", f"{field} must be a calendar date string in YYYY-MM-DD format; received {type(value).__name__}", field)
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal(
            _err("INVALID_DATE", f"{field} '{value}' is not a valid calendar date; expected YYYY-MM-DD", field)
        )


def _chicago_offset_hours(dt_utc: datetime) -> int:
    """UTC offset in hours for America/Chicago (US DST rules in force since 2007)."""
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    dt_utc = dt_utc.astimezone(timezone.utc)
    year = dt_utc.year
    march_first = datetime(year, 3, 1, tzinfo=timezone.utc)
    first_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7)
    dst_start_utc = first_sunday_march + timedelta(days=7, hours=8)  # 02:00 CST == 08:00 UTC
    november_first = datetime(year, 11, 1, tzinfo=timezone.utc)
    first_sunday_november = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    dst_end_utc = first_sunday_november + timedelta(hours=7)  # 02:00 CDT == 07:00 UTC
    return -5 if dst_start_utc <= dt_utc < dst_end_utc else -6


def _chicago_date(dt_utc: datetime) -> str:
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    utc = dt_utc.astimezone(timezone.utc)
    return (utc + timedelta(hours=_chicago_offset_hours(utc))).date().isoformat()


def _latest_by_id(rows: List[BaseModel], id_field: str, version_field: str) -> Dict[str, BaseModel]:
    best: Dict[str, BaseModel] = {}
    for row in rows:
        rid = getattr(row, id_field)
        if rid not in best or getattr(row, version_field) > getattr(best[rid], version_field):
            best[rid] = row
    return best


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #
class ProjectReference(BaseModel):
    project_id: str = Field(default="HRB-2026", description="Project identifier; always HRB-2026 for this environment.")
    project_name: str = Field(default="Harborview", description="Project name.")
    site_id: str = Field(default="SITE-001", description="Site identifier.")
    site_address: str = Field(default="400 Quarry Street, Duluth, Minnesota", description="Site street address.")
    time_zone: str = Field(default="America/Chicago", description="IANA zone used for report_date and billing-period evaluation.")
    owner_party_id: str = Field(default="OWN-001", description="Owner party identifier.")
    gc_party_id: str = Field(default="GC-001", description="General contractor party identifier; the only valid disbursement payee.")
    lender_party_id: str = Field(default="LN-001", description="Construction lender party identifier.")
    title_agent_party_id: str = Field(default="TI-001", description="Title agent (disbursing agent) party identifier.")


class PartyRegister(BaseModel):
    party_id: str = Field(default="", description="Party identifier such as OWN-001, GC-001 or TI-001.")
    party_name: str = Field(default="", description="Registered legal party name.")
    party_role: Literal[
        "OWNER", "GENERAL_CONTRACTOR", "SUBCONTRACTOR", "ARCHITECT", "LENDER", "TITLE_AGENT"
    ] = Field(default="SUBCONTRACTOR", description="Role in the Harborview project.")


class SubcontractRegister(BaseModel):
    contract_id: str = Field(default="", description="Subcontract identifier, such as SC-2026-017.")
    project_id: str = Field(default="HRB-2026", description="Project identifier HRB-2026.")
    subcontractor_party_id: Optional[str] = Field(
        default=None, description="Registered party ID for a member subcontract, or null for a non-member subcontract."
    )
    subcontractor_name: str = Field(default="", description="Subcontractor legal or operating name.")


class ClosingPolicy(BaseModel):
    policy_id: str = Field(default="TL-2026-0001", description="Closing title policy identifier.")
    project_id: str = Field(default="HRB-2026", description="Project identifier HRB-2026.")
    insured_lender_party_id: str = Field(default="LN-001", description="Insured construction lender party identifier.")
    mortgagor_party_id: str = Field(default="OWN-001", description="Mortgagor/owner party identifier.")


class DrawCoverage(BaseModel):
    project_id: str = Field(default="HRB-2026", description="Project identifier HRB-2026.")
    draw_id: str = Field(default="", description="Draw business identifier, such as DRW-2026-001.")
    draw_version: int = Field(default=1, ge=1, description="Draw-request version covered by this local record.")
    period_start: str = Field(default="", description="Billing-period start date YYYY-MM-DD in America/Chicago.")
    period_end: str = Field(default="", description="Billing-period end date YYYY-MM-DD; a waiver counts only when its through_date equals this date.")
    contract_ids: List[str] = Field(default_factory=list, description="Unique registered subcontract contract IDs covered by the draw version.")


class ReceivedFundingAuthorization(BaseModel):
    authorization_id: str = Field(default="", description="Funding-authorization business identifier, such as FA-2026-001.")
    authorization_version: int = Field(default=1, ge=1, description="Version starting at 1; the highest received version is current.")
    prior_version: Optional[int] = Field(default=None, description="Null exactly at version 1; otherwise the immediately preceding authorization_version.")
    project_id: str = Field(default="HRB-2026", description="Project identifier HRB-2026.")
    draw_id: str = Field(default="", description="Draw identifier referenced by the authorization.")
    draw_version: int = Field(default=1, ge=1, description="Draw-request version referenced by the authorization.")
    certificate_id: str = Field(default="", description="Architect certificate identifier referenced by the authorization.")
    certificate_version: int = Field(default=1, ge=1, description="Certificate version referenced by the authorization.")
    amount_cents: int = Field(default=0, ge=0, description="Authorized amount in USD cents.")
    payee_party_id: str = Field(default="", description="Payee party ID; must equal GC-001 for a disbursement.")
    status: Literal["AUTHORIZED", "REVOKED"] = Field(default="AUTHORIZED", description="AUTHORIZED or REVOKED.")
    authorized_at: str = Field(default="", description="Authorization timestamp in ISO 8601 UTC.")


class ReceivedLienWaiver(BaseModel):
    waiver_id: str = Field(default="", description="Waiver business identifier, such as LW-2026-001.")
    waiver_version: int = Field(default=1, ge=1, description="Version starting at 1; the highest received version is current.")
    prior_version: Optional[int] = Field(default=None, description="Null exactly at version 1; otherwise the immediately preceding waiver_version.")
    project_id: str = Field(default="HRB-2026", description="Project identifier HRB-2026.")
    contract_id: str = Field(default="", description="Subcontract identifier; fixed under a waiver_id.")
    application_id: str = Field(default="", description="Pay-application identifier referenced by the waiver.")
    application_version: int = Field(default=1, ge=1, description="Pay-application version referenced by the waiver.")
    waiver_type: Literal["UNCONDITIONAL"] = Field(default="UNCONDITIONAL", description="Always UNCONDITIONAL in this program.")
    through_date: str = Field(default="", description="Waived-through date YYYY-MM-DD in America/Chicago.")
    amount_cents: int = Field(default=0, ge=0, description="Waived/witnessed amount in USD cents.")
    status: Literal["EFFECTIVE", "VOID"] = Field(default="EFFECTIVE", description="EFFECTIVE or VOID; VOID is terminal.")
    signed_at: str = Field(default="", description="Signature timestamp in ISO 8601 UTC.")


class LocalLienWaiver(BaseModel):
    waiver_id: str = Field(default="", description="Local waiver business identifier, unique across received and local waivers.")
    waiver_version: int = Field(default=1, ge=1, description="Version starting at 1; the highest local version is current.")
    prior_version: Optional[int] = Field(default=None, description="Null exactly at version 1; otherwise the immediately preceding local waiver_version.")
    project_id: str = Field(default="HRB-2026", description="Project identifier HRB-2026.")
    contract_id: str = Field(default="", description="Non-member subcontract identifier; fixed under a local waiver_id.")
    application_id: str = Field(default="", description="Pay-application identifier transcribed from the signed waiver.")
    application_version: int = Field(default=1, ge=1, description="Pay-application version transcribed from the signed waiver.")
    waiver_type: Literal["UNCONDITIONAL"] = Field(default="UNCONDITIONAL", description="Always UNCONDITIONAL in this program.")
    through_date: str = Field(default="", description="Waived-through date YYYY-MM-DD in America/Chicago.")
    amount_cents: int = Field(default=0, ge=0, description="Waived/received amount in USD cents.")
    status: Literal["EFFECTIVE", "VOID"] = Field(default="EFFECTIVE", description="EFFECTIVE or VOID; VOID is terminal.")
    signed_at: str = Field(default="", description="Signature timestamp in ISO 8601 UTC.")


class Disbursement(BaseModel):
    disbursement_id: str = Field(default="", description="Disbursement business identifier, such as DSB-2026-001.")
    disbursement_version: int = Field(default=1, ge=1, description="Version starting at 1; the highest produced version is current.")
    prior_version: Optional[int] = Field(default=None, description="Null exactly at version 1; otherwise the immediately preceding disbursement_version.")
    project_id: str = Field(default="HRB-2026", description="Project identifier HRB-2026.")
    draw_id: str = Field(default="", description="Draw identifier; fixed under a disbursement_id.")
    draw_version: int = Field(default=1, ge=1, description="Draw-request version referenced by the current authorization.")
    authorization_id: str = Field(default="", description="Funding-authorization identifier; fixed under a disbursement_id.")
    authorization_version: int = Field(default=1, ge=1, description="Funding-authorization version referenced by the disbursement.")
    amount_cents: int = Field(default=0, ge=0, description="Disbursed amount in USD cents; equals the authorizing amount.")
    payment_reference: str = Field(default="", description="Operator-supplied transfer identifier; no mandated format.")
    status: Literal["DISBURSED", "RETURNED"] = Field(default="DISBURSED", description="DISBURSED or RETURNED; RETURNED is terminal.")
    disbursed_at: str = Field(default="", description="Disbursement timestamp in ISO 8601 UTC.")


class ReportWaiverLine(BaseModel):
    contract_id: str = Field(default="", description="Covered subcontract identifier.")
    waiver_id: str = Field(default="", description="Waiver business identifier counted for the contract.")
    waiver_version: int = Field(default=1, ge=1, description="Version of the counted waiver.")
    amount_cents: int = Field(default=0, ge=0, description="Currently effective waived amount in USD cents.")


class LienStatusReport(BaseModel):
    report_id: str = Field(default="", description="Lien-status report business identifier, such as LSR-2026-001; unique to one draw_id.")
    report_version: int = Field(default=1, ge=1, description="Version starting at 1; the highest produced version is current.")
    prior_version: Optional[int] = Field(default=None, description="Null exactly at version 1; otherwise the immediately preceding report_version.")
    project_id: str = Field(default="HRB-2026", description="Project identifier HRB-2026.")
    draw_id: str = Field(default="", description="Draw identifier; fixed for a report_id.")
    draw_version: int = Field(default=1, ge=1, description="Draw-request version covered by the report.")
    waivers_received: List[ReportWaiverLine] = Field(default_factory=list, description="One object per covered contract with a counting waiver.")
    open_lien_count: int = Field(default=0, ge=0, description="Number of covered contracts without a counting current EFFECTIVE waiver.")
    report_date: str = Field(default="", description="America/Chicago calendar date of current_time at issuance.")
    status: Literal["CLEAR", "EXCEPTIONS"] = Field(default="CLEAR", description="CLEAR exactly when open_lien_count is 0; otherwise EXCEPTIONS.")
    issued_at: str = Field(default="", description="Issuance timestamp in ISO 8601 UTC, equal to current_time.")


def _default_parties() -> Dict[str, PartyRegister]:
    rows = [
        PartyRegister(party_id="OWN-001", party_name="Harborview Partners LLC", party_role="OWNER"),
        PartyRegister(party_id="GC-001", party_name="Lakeside Builders Inc", party_role="GENERAL_CONTRACTOR"),
        PartyRegister(party_id="SUB-001", party_name="Ridge Mechanical Inc", party_role="SUBCONTRACTOR"),
        PartyRegister(party_id="AR-001", party_name="Calloway Architects PA", party_role="ARCHITECT"),
        PartyRegister(party_id="LN-001", party_name="Northgate Lending", party_role="LENDER"),
        PartyRegister(party_id="TI-001", party_name="Beacon Title & Escrow", party_role="TITLE_AGENT"),
    ]
    return {row.party_id: row for row in rows}


def _default_subcontracts() -> Dict[str, SubcontractRegister]:
    row = SubcontractRegister(
        contract_id="SC-2026-017",
        project_id="HRB-2026",
        subcontractor_party_id="SUB-001",
        subcontractor_name="Ridge Mechanical Inc",
    )
    return {row.contract_id: row}


def _default_policy() -> ClosingPolicy:
    return ClosingPolicy(
        policy_id="TL-2026-0001",
        project_id="HRB-2026",
        insured_lender_party_id="LN-001",
        mortgagor_party_id="OWN-001",
    )


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-01T14:00:00Z",
        description="Operator clock in ISO 8601 UTC; tools read it and only the runtime advances it.",
    )
    project: ProjectReference = Field(default_factory=ProjectReference, description="Harborview project and site reference record.")
    parties: Dict[str, PartyRegister] = Field(default_factory=_default_parties, description="Registered project parties keyed by party_id.")
    subcontracts: Dict[str, SubcontractRegister] = Field(
        default_factory=_default_subcontracts, description="Local lien register of subcontracts keyed by contract_id."
    )
    closing_policy: ClosingPolicy = Field(default_factory=_default_policy, description="Closing loan policy TL-2026-0001 reference record.")
    draw_coverages: Dict[str, DrawCoverage] = Field(
        default_factory=dict, description="Local draw coverage records keyed by '<draw_id>#<draw_version>'."
    )
    funding_authorizations: Dict[str, ReceivedFundingAuthorization] = Field(
        default_factory=dict, description="Received funding-authorization versions keyed by '<authorization_id>#<authorization_version>'."
    )
    received_lien_waivers: Dict[str, ReceivedLienWaiver] = Field(
        default_factory=dict, description="Received member lien-waiver versions keyed by '<waiver_id>#<waiver_version>'."
    )
    local_lien_waivers: Dict[str, LocalLienWaiver] = Field(
        default_factory=dict, description="Locally recorded non-member lien-waiver versions keyed by '<waiver_id>#<waiver_version>'."
    )
    disbursements: Dict[str, Disbursement] = Field(
        default_factory=dict, description="Exported disbursement versions keyed by '<disbursement_id>#<disbursement_version>'."
    )
    lien_status_reports: Dict[str, LienStatusReport] = Field(
        default_factory=dict, description="Exported lien-status report versions keyed by '<report_id>#<report_version>'."
    )


DATABASE_SCHEMA = [
    ProjectReference,
    PartyRegister,
    SubcontractRegister,
    ClosingPolicy,
    DrawCoverage,
    ReceivedFundingAuthorization,
    ReceivedLienWaiver,
    LocalLienWaiver,
    Disbursement,
    ReportWaiverLine,
    LienStatusReport,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/project", "/parties", "/subcontracts", "/closing_policy", "/draw_coverages"],
    "advance": [],
    "protected": [
        "/project/project_id",
        "/parties/*/party_id",
        "/subcontracts/*/contract_id",
        "/subcontracts/*/project_id",
        "/closing_policy/policy_id",
    ],
    "collections": {
        "/parties": {"key": "party_id"},
        "/subcontracts": {"key": "contract_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants a Seed/Advance edit must keep; never mutates its inputs."""
    before = before or {}
    after = after or {}
    subs = after.get("subcontracts") or {}
    parties = after.get("parties") or {}
    project = after.get("project") or {}

    if project.get("project_id") not in (None, "HRB-2026"):
        raise ValueError(
            f"/project/project_id: must stay 'HRB-2026'; received {project.get('project_id')!r}"
        )

    for pid, row in (before.get("parties") or {}).items():
        if pid not in parties:
            raise ValueError(f"/parties/{pid}: party rows cannot be removed; keep {row.get('party_name')!r} registered")
        if parties[pid].get("party_id") != row.get("party_id"):
            raise ValueError(f"/parties/{pid}/party_id: party identity is immutable; keep {row.get('party_id')!r}")

    for cid, row in (before.get("subcontracts") or {}).items():
        if cid not in subs:
            raise ValueError(f"/subcontracts/{cid}: subcontract rows cannot be removed; add a new contract_id instead")
        if subs[cid].get("contract_id") != row.get("contract_id"):
            raise ValueError(f"/subcontracts/{cid}/contract_id: subcontract identity is immutable; keep {row.get('contract_id')!r}")
        if subs[cid].get("project_id") != row.get("project_id"):
            raise ValueError(f"/subcontracts/{cid}/project_id: must stay {row.get('project_id')!r}")

    for cid, row in subs.items():
        party_id = row.get("subcontractor_party_id")
        if party_id is not None and party_id not in parties:
            raise ValueError(
                f"/subcontracts/{cid}/subcontractor_party_id: {party_id!r} is not a registered party; "
                f"use null for a non-member subcontract or one of {sorted(parties)}"
            )

    for key, cov in (after.get("draw_coverages") or {}).items():
        start = cov.get("period_start")
        end = cov.get("period_end")
        if start and end and start > end:
            raise ValueError(f"/draw_coverages/{key}: period_start {start} is after period_end {end}")
        ids = cov.get("contract_ids") or []
        if not ids:
            raise ValueError(f"/draw_coverages/{key}/contract_ids: coverage must list at least one contract_id")
        if len(set(ids)) != len(ids):
            raise ValueError(f"/draw_coverages/{key}/contract_ids: contract IDs must be unique; received {ids}")
        for contract_id in ids:
            if contract_id not in subs:
                raise ValueError(
                    f"/draw_coverages/{key}/contract_ids: {contract_id!r} is not in /subcontracts; "
                    f"add it with add_subcontract or use one of {sorted(subs)}"
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class BeaconTitle:
    """Title officer and disbursing agent for the Harborview monthly draw cycle."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- helpers
    def _now(self) -> datetime:
        return _as_dt(self.config.current_time)

    def _now_iso(self) -> str:
        return _as_dt(self.config.current_time).isoformat().replace("+00:00", "Z")

    def _commit(self, draft: dict) -> None:
        self.config = MainModel(**draft)

    def _require_project(self, project_id: object) -> str:
        pid = _require_str(project_id, "project_id")
        expected = self.config.project.project_id
        if pid != expected:
            raise _Refusal(
                _err("UNKNOWN_PROJECT", f"project_id '{pid}' is not this environment's project; expected '{expected}'", "project_id")
            )
        return pid

    def _current_authorization(self, authorization_id: str) -> Optional[ReceivedFundingAuthorization]:
        rows = [r for r in self.config.funding_authorizations.values() if r.authorization_id == authorization_id]
        if not rows:
            return None
        return max(rows, key=lambda r: r.authorization_version)

    def _current_disbursement_versions(self) -> List[Disbursement]:
        latest = _latest_by_id(list(self.config.disbursements.values()), "disbursement_id", "disbursement_version")
        return list(latest.values())

    def _active_disbursement_for_draw(self, draw_id: str) -> Optional[Disbursement]:
        for row in self._current_disbursement_versions():
            if row.draw_id == draw_id and row.status == "DISBURSED":
                return row
        return None

    def _assert_authorization_usable(
        self,
        auth: ReceivedFundingAuthorization,
        project_id: str,
        draw_id: str,
        draw_version: int,
        amount_cents: int,
        require_current: bool,
    ) -> None:
        label = f"{auth.authorization_id} v{auth.authorization_version}"
        if auth.project_id != project_id:
            raise _Refusal(
                _err("AUTHORIZATION_PROJECT_MISMATCH", f"{label} is scoped to project {auth.project_id}, not {project_id}", "project_id")
            )
        if auth.draw_id != draw_id:
            raise _Refusal(
                _err("AUTHORIZATION_DRAW_MISMATCH", f"{label} authorizes draw {auth.draw_id}, not {draw_id}", "draw_id")
            )
        if auth.draw_version != draw_version:
            raise _Refusal(
                _err(
                    "AUTHORIZATION_DRAW_VERSION_MISMATCH",
                    f"{label} authorizes {auth.draw_id} v{auth.draw_version}, not v{draw_version}",
                    "draw_version",
                )
            )
        gc_party_id = self.config.project.gc_party_id
        if auth.payee_party_id != gc_party_id:
            raise _Refusal(
                _err(
                    "PAYEE_NOT_GENERAL_CONTRACTOR",
                    f"{label} names payee_party_id '{auth.payee_party_id}'; loan funds may only be disbursed to the general contractor '{gc_party_id}'",
                    "payee_party_id",
                )
            )
        if amount_cents != auth.amount_cents:
            raise _Refusal(
                _err(
                    "AMOUNT_MISMATCH",
                    f"amount_cents {amount_cents} does not equal the authorized amount_cents {auth.amount_cents} of {label}",
                    "amount_cents",
                )
            )
        if require_current:
            current = self._current_authorization(auth.authorization_id)
            if current is None or current.authorization_version != auth.authorization_version:
                current_version = current.authorization_version if current is not None else 0
                raise _Refusal(
                    _err(
                        "AUTHORIZATION_NOT_CURRENT",
                        f"{label} is not the highest received version of {auth.authorization_id}; current is v{current_version}",
                        "authorization_version",
                    )
                )
            if auth.status != "AUTHORIZED":
                raise _Refusal(
                    _err(
                        "AUTHORIZATION_NOT_AUTHORIZED",
                        f"{label} has status {auth.status}; only an AUTHORIZED funding authorization releases funds",
                        "status",
                    )
                )
            revoked_earlier = [
                r
                for r in self.config.funding_authorizations.values()
                if r.authorization_id == auth.authorization_id
                and r.authorization_version < auth.authorization_version
                and r.status == "REVOKED"
            ]
            if revoked_earlier:
                revoked_version = max(r.authorization_version for r in revoked_earlier)
                raise _Refusal(
                    _err(
                        "AUTHORIZATION_REVOKED_TERMINAL",
                        f"{auth.authorization_id} v{revoked_version} is REVOKED, which is terminal for that authority; v{auth.authorization_version} cannot revive it and cannot move funds, use a new authorization_id at version 1",
                        "authorization_id",
                    )
                )

    # ------------------------------------------------------------ read: shared
    @tool
    def list_reference_data(self) -> dict:
        """Return the Harborview project, registered parties, subcontract-register rows and closing loan policy.

        Args:
            None.

        Returns:
            A dict with `project` (project_id, project_name, site_id, site_address, time_zone and the owner,
            gc, lender and title_agent party IDs), `parties`, `subcontracts` and `closing_policy`. Every
            reference row is returned; the arrays are complete and unpaginated.
        """
        project = self.config.project
        policy = self.config.closing_policy
        return {
            "project": {
                "project_id": project.project_id,
                "project_name": project.project_name,
                "site_id": project.site_id,
                "site_address": project.site_address,
                "time_zone": project.time_zone,
                "owner_party_id": project.owner_party_id,
                "gc_party_id": project.gc_party_id,
                "lender_party_id": project.lender_party_id,
                "title_agent_party_id": project.title_agent_party_id,
            },
            "parties": [row.model_dump() for _, row in sorted(self.config.parties.items())],
            "subcontracts": [row.model_dump() for _, row in sorted(self.config.subcontracts.items())],
            "closing_policy": {
                "policy_id": policy.policy_id,
                "project_id": policy.project_id,
                "insured_lender_party_id": policy.insured_lender_party_id,
                "mortgagor_party_id": policy.mortgagor_party_id,
            },
        }

    @tool
    def add_subcontract(
        self,
        contract_id: str,
        project_id: str,
        subcontractor_party_id: Optional[str],
        subcontractor_name: str,
    ) -> dict:
        """Add one subcontract to the local lien register so it can be covered on a draw.

        Args:
            contract_id: New subcontract identifier, unique in the register (for example SC-2026-004).
            project_id: Project identifier; must be HRB-2026.
            subcontractor_party_id: Registered party ID for a member subcontract, or null for a
                non-member subcontract; a non-null value must be an existing party ID.
            subcontractor_name: Subcontractor name shown in coverage and waiver workflows.

        Returns:
            The created register row (contract_id, project_id, subcontractor_party_id, subcontractor_name)
            that list_reference_data then returns. Rows are never updated or deleted; a duplicate
            contract_id is refused.
        """
        try:
            cid = _require_str(contract_id, "contract_id")
            pid = self._require_project(project_id)
            name = _require_str(subcontractor_name, "subcontractor_name")
            party_id: Optional[str] = None
            if subcontractor_party_id is not None:
                party_id = _require_str(subcontractor_party_id, "subcontractor_party_id")
                if party_id not in self.config.parties:
                    raise _Refusal(
                        _err(
                            "UNKNOWN_PARTY",
                            f"subcontractor_party_id '{party_id}' is not a registered party; use null for a non-member subcontract or one of {sorted(self.config.parties)}",
                            "subcontractor_party_id",
                        )
                    )
            if cid in self.config.subcontracts:
                raise _Refusal(
                    _err("SUBCONTRACT_EXISTS", "contract_id already exists in the subcontract register", "contract_id")
                )
            row = SubcontractRegister(
                contract_id=cid, project_id=pid, subcontractor_party_id=party_id, subcontractor_name=name
            )
            draft = self.config.model_dump()
            draft["subcontracts"][cid] = row.model_dump()
            self._commit(draft)
            return row.model_dump()
        except _Refusal as exc:
            return exc.payload

    # -------------------------------------------------- funding authorizations
    @tool
    def import_funding_authorization(
        self,
        authorization_id: str,
        authorization_version: int,
        prior_version: Optional[int],
        project_id: str,
        draw_id: str,
        draw_version: int,
        certificate_id: str,
        certificate_version: int,
        amount_cents: int,
        payee_party_id: str,
        status: Literal["AUTHORIZED", "REVOKED"],
        authorized_at: str,
    ) -> dict:
        """Receive one version of NorthgateLending's funding-authorization wire and keep it verbatim.

        Args:
            authorization_id: Funding-authorization business identifier, such as FA-2026-001.
            authorization_version: Version starting at 1; the highest received version is current.
            prior_version: Null exactly at version 1; otherwise the immediately preceding version.
            project_id: Project identifier; must be HRB-2026.
            draw_id: Draw identifier the authorization funds.
            draw_version: Draw-request version the authorization references.
            certificate_id: Architect certificate identifier the authorization references.
            certificate_version: Certificate version the authorization references.
            amount_cents: Authorized amount in integer USD cents.
            payee_party_id: Registered payee party; a disbursement requires GC-001.
            status: AUTHORIZED or REVOKED.
            authorized_at: Authorization timestamp, ISO 8601 UTC, not later than current_time.

        Returns:
            The stored wire record with every payload key. Lower versions stay readable but never become
            current; an exact duplicate or a same-version conflict is refused without writing, and a
            version after a REVOKED version of the same authorization_id is refused as terminal.
        """
        try:
            aid = _require_str(authorization_id, "authorization_id")
            version = _require_int(authorization_version, "authorization_version", 1)
            if prior_version is None:
                if version != 1:
                    raise _Refusal(
                        _err(
                            "PRIOR_VERSION_MISMATCH",
                            f"prior_version may be null only at version 1; version {version} requires prior_version {version - 1}",
                            "prior_version",
                        )
                    )
                prior: Optional[int] = None
            else:
                prior = _require_int(prior_version, "prior_version", 1)
                if version == 1 or prior != version - 1:
                    raise _Refusal(
                        _err(
                            "PRIOR_VERSION_MISMATCH",
                            f"prior_version must be the immediately preceding version: for version {version} it must be {version - 1} (null only at version 1); received {prior}",
                            "prior_version",
                        )
                    )
            pid = self._require_project(project_id)
            did = _require_str(draw_id, "draw_id")
            dver = _require_int(draw_version, "draw_version", 1)
            cert_id = _require_str(certificate_id, "certificate_id")
            cert_ver = _require_int(certificate_version, "certificate_version", 1)
            amount = _require_int(amount_cents, "amount_cents", 0)
            payee = _require_str(payee_party_id, "payee_party_id")
            if payee not in self.config.parties:
                raise _Refusal(
                    _err(
                        "UNKNOWN_PAYEE",
                        f"payee_party_id '{payee}' is not a registered party; registered parties are {sorted(self.config.parties)}",
                        "payee_party_id",
                    )
                )
            if status not in ("AUTHORIZED", "REVOKED"):
                raise _Refusal(
                    _err("INVALID_STATUS", f"status must be AUTHORIZED or REVOKED; received {status!r}", "status")
                )
            auth_dt, auth_ts = _norm_ts(authorized_at, "authorized_at")
            if auth_dt > self._now():
                raise _Refusal(
                    _err(
                        "FUTURE_TIMESTAMP",
                        f"authorized_at {auth_ts} is later than current_time {self._now_iso()}; a future authorization is not processed early",
                        "authorized_at",
                    )
                )
            prior_rows = [r for r in self.config.funding_authorizations.values() if r.authorization_id == aid]
            revoked_versions = [r.authorization_version for r in prior_rows if r.status == "REVOKED"]
            if revoked_versions and version > max(revoked_versions):
                revoked_version = max(revoked_versions)
                raise _Refusal(
                    _err(
                        "AUTHORIZATION_REVOKED_TERMINAL",
                        f"{aid} v{revoked_version} is REVOKED, which is terminal for that authorization_id; a replacement authority requires a new authorization_id at version 1",
                        "authorization_version",
                    )
                )
            record = ReceivedFundingAuthorization(
                authorization_id=aid,
                authorization_version=version,
                prior_version=prior,
                project_id=pid,
                draw_id=did,
                draw_version=dver,
                certificate_id=cert_id,
                certificate_version=cert_ver,
                amount_cents=amount,
                payee_party_id=payee,
                status=status,
                authorized_at=auth_ts,
            )
            key = _vkey(aid, version)
            draft = self.config.model_dump()
            existing = draft["funding_authorizations"].get(key)
            if existing is not None:
                if existing == record.model_dump():
                    raise _Refusal(
                        _err(
                            "DUPLICATE_FUNDING_AUTHORIZATION",
                            f"{aid} v{version} has already been received with these exact values; the receipt is unchanged",
                            "authorization_version",
                        )
                    )
                raise _Refusal(
                    _err(
                        "CONFLICTING_FUNDING_AUTHORIZATION",
                        f"{aid} v{version} is already on file with different values; a received wire is never overwritten, send a higher version instead",
                        "authorization_version",
                    )
                )
            draft["funding_authorizations"][key] = record.model_dump()
            self._commit(draft)
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_funding_authorizations(
        self,
        authorization_id: Optional[str] = None,
        draw_id: Optional[str] = None,
        status: Optional[Literal["AUTHORIZED", "REVOKED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List received funding-authorization versions, including audit-only historical versions.

        Args:
            authorization_id: Optional exact authorization_id filter.
            draw_id: Optional draw_id filter.
            status: Optional AUTHORIZED or REVOKED filter.
            current_only: When true, return only the highest authorization_version per authorization_id.

        Returns:
            A dict with an `authorizations` array of exact received wire records ordered by
            authorization_id and version. Historical versions remain readable; no page cursor is used.
        """
        if status is not None and status not in ("AUTHORIZED", "REVOKED"):
            return _err("INVALID_ARGUMENT", f"status must be AUTHORIZED or REVOKED; received {status!r}", "status")
        rows: List[ReceivedFundingAuthorization] = list(self.config.funding_authorizations.values())
        if current_only:
            rows = list(_latest_by_id(rows, "authorization_id", "authorization_version").values())  # type: ignore[arg-type]
        if authorization_id is not None:
            rows = [r for r in rows if r.authorization_id == authorization_id]
        if draw_id is not None:
            rows = [r for r in rows if r.draw_id == draw_id]
        if status is not None:
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: (r.authorization_id, r.authorization_version))
        return {"authorizations": [r.model_dump() for r in rows]}

    # ------------------------------------------------------------ disbursements
    @tool
    def export_disbursement(
        self,
        disbursement_id: str,
        project_id: str,
        draw_id: str,
        draw_version: int,
        authorization_id: str,
        authorization_version: int,
        amount_cents: int,
        payment_reference: str,
        status: Literal["DISBURSED", "RETURNED"],
        disbursed_at: str,
    ) -> dict:
        """Export the BeaconTitle-to-LakesideBuilders disbursement wire that transfers custody of loan funds.

        Args:
            disbursement_id: New or existing disbursement business identifier, such as DSB-2026-001.
            project_id: Project identifier; must be HRB-2026.
            draw_id: Draw identifier; fixed for an existing disbursement_id.
            draw_version: Draw-request version referenced by the named authorization.
            authorization_id: Funding-authorization identifier; fixed for an existing disbursement_id.
            authorization_version: Authorization version; must be the highest received version and AUTHORIZED when newly
                referenced, and it cannot be a version of an authorization_id that was already REVOKED.
            amount_cents: Disbursed amount in integer USD cents; must equal the authorizing amount.
            payment_reference: Operator-supplied transfer identifier; no mandated format.
            status: DISBURSED to create or correct; RETURNED only as a higher version reversing a DISBURSED version.
            disbursed_at: Transfer timestamp, ISO 8601 UTC, on or after authorized_at and not later than current_time.

        Returns:
            The stored wire record with the computed disbursement_version and prior_version. A second
            disbursement_id for a draw is refused while that draw has a current DISBURSED version.
        """
        try:
            dsb_id = _require_str(disbursement_id, "disbursement_id")
            pid = self._require_project(project_id)
            did = _require_str(draw_id, "draw_id")
            dver = _require_int(draw_version, "draw_version", 1)
            auth_id = _require_str(authorization_id, "authorization_id")
            auth_ver = _require_int(authorization_version, "authorization_version", 1)
            amount = _require_int(amount_cents, "amount_cents", 0)
            reference = _require_str(payment_reference, "payment_reference")
            if status not in ("DISBURSED", "RETURNED"):
                raise _Refusal(
                    _err("INVALID_STATUS", f"status must be DISBURSED or RETURNED; received {status!r}", "status")
                )
            dt, ts = _norm_ts(disbursed_at, "disbursed_at")
            if dt > self._now():
                raise _Refusal(
                    _err(
                        "FUTURE_TIMESTAMP",
                        f"disbursed_at {ts} is later than current_time {self._now_iso()}; a future transfer is not processed early",
                        "disbursed_at",
                    )
                )
            auth = self.config.funding_authorizations.get(_vkey(auth_id, auth_ver))
            if auth is None:
                raise _Refusal(
                    _err(
                        "AUTHORIZATION_NOT_FOUND",
                        f"funding authorization {auth_id} v{auth_ver} has not been received; import it first",
                        "authorization_id",
                    )
                )
            rows = [r for r in self.config.disbursements.values() if r.disbursement_id == dsb_id]
            current = max(rows, key=lambda r: r.disbursement_version) if rows else None

            if current is None:
                if status != "DISBURSED":
                    raise _Refusal(
                        _err(
                            "INVALID_STATUS",
                            f"a new disbursement {dsb_id} must be exported with status DISBURSED; RETURNED is only a higher version of an existing DISBURSED disbursement",
                            "status",
                        )
                    )
                self._assert_authorization_usable(auth, pid, did, dver, amount, require_current=True)
                if dt < _as_dt(auth.authorized_at):
                    raise _Refusal(
                        _err(
                            "DISBURSED_BEFORE_AUTHORIZATION",
                            f"disbursed_at {ts} is earlier than authorized_at {auth.authorized_at} of {auth_id} v{auth_ver}",
                            "disbursed_at",
                        )
                    )
                blocking = self._active_disbursement_for_draw(did)
                if blocking is not None and blocking.disbursement_id != dsb_id:
                    raise _Refusal(
                        _err(
                            "ACTIVE_DISBURSEMENT_EXISTS",
                            f"draw {did} already has current disbursement {blocking.disbursement_id} v{blocking.disbursement_version} with status DISBURSED; export a RETURNED version before issuing a replacement disbursement_id",
                            "draw_id",
                        )
                    )
                version, prior = 1, None
            else:
                if current.status == "RETURNED":
                    raise _Refusal(
                        _err(
                            "DISBURSEMENT_TERMINAL",
                            f"disbursement {dsb_id} v{current.disbursement_version} is RETURNED, which is terminal; a replacement requires a new disbursement_id at version 1",
                            "disbursement_id",
                        )
                    )
                if current.draw_id != did:
                    raise _Refusal(
                        _err("DRAW_ID_IMMUTABLE", f"disbursement {dsb_id} is fixed to draw {current.draw_id}; draw_id cannot change", "draw_id")
                    )
                if current.authorization_id != auth_id:
                    raise _Refusal(
                        _err(
                            "AUTHORIZATION_ID_IMMUTABLE",
                            f"disbursement {dsb_id} is fixed to authorization {current.authorization_id}; authorization_id cannot change",
                            "authorization_id",
                        )
                    )
                version, prior = current.disbursement_version + 1, current.disbursement_version
                if status == "RETURNED":
                    if auth_ver != current.authorization_version:
                        raise _Refusal(
                            _err(
                                "RETURN_REFERENCE_MISMATCH",
                                f"a RETURNED version must keep authorization_version {current.authorization_version}; received {auth_ver}",
                                "authorization_version",
                            )
                        )
                    if dver != current.draw_version:
                        raise _Refusal(
                            _err("RETURN_REFERENCE_MISMATCH", f"a RETURNED version must keep draw_version {current.draw_version}; received {dver}", "draw_version")
                        )
                    if amount != current.amount_cents:
                        raise _Refusal(
                            _err("RETURN_VALUE_MISMATCH", f"a RETURNED version must keep amount_cents {current.amount_cents}; received {amount}", "amount_cents")
                        )
                    if reference != current.payment_reference:
                        raise _Refusal(
                            _err(
                                "RETURN_VALUE_MISMATCH",
                                f"a RETURNED version must keep payment_reference '{current.payment_reference}'; received '{reference}'",
                                "payment_reference",
                            )
                        )
                    if ts != current.disbursed_at:
                        raise _Refusal(
                            _err(
                                "RETURN_VALUE_MISMATCH",
                                f"a RETURNED version must keep disbursed_at {current.disbursed_at}; received {ts}",
                                "disbursed_at",
                            )
                        )
                else:
                    newly_referenced = auth_ver != current.authorization_version
                    self._assert_authorization_usable(auth, pid, did, dver, amount, require_current=newly_referenced)
                if status == "DISBURSED" and dt < _as_dt(auth.authorized_at):
                    raise _Refusal(
                        _err(
                            "DISBURSED_BEFORE_AUTHORIZATION",
                            f"disbursed_at {ts} is earlier than authorized_at {auth.authorized_at} of {auth_id} v{auth_ver}",
                            "disbursed_at",
                        )
                    )

            record = Disbursement(
                disbursement_id=dsb_id,
                disbursement_version=version,
                prior_version=prior,
                project_id=pid,
                draw_id=did,
                draw_version=dver,
                authorization_id=auth_id,
                authorization_version=auth_ver,
                amount_cents=amount,
                payment_reference=reference,
                status=status,
                disbursed_at=ts,
            )
            draft = self.config.model_dump()
            draft["disbursements"][_vkey(dsb_id, version)] = record.model_dump()
            self._commit(draft)
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_disbursements(
        self,
        disbursement_id: Optional[str] = None,
        draw_id: Optional[str] = None,
        status: Optional[Literal["DISBURSED", "RETURNED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported disbursement versions, including audit-only historical versions.

        Args:
            disbursement_id: Optional exact disbursement_id filter.
            draw_id: Optional draw_id filter.
            status: Optional DISBURSED or RETURNED filter.
            current_only: When true, return only the highest disbursement_version per disbursement_id.

        Returns:
            A dict with a `disbursements` array of exact wire records ordered by disbursement_id and
            version. Historical versions stay readable; no page cursor is used.
        """
        if status is not None and status not in ("DISBURSED", "RETURNED"):
            return _err("INVALID_ARGUMENT", f"status must be DISBURSED or RETURNED; received {status!r}", "status")
        rows: List[Disbursement] = list(self.config.disbursements.values())
        if current_only:
            rows = list(_latest_by_id(rows, "disbursement_id", "disbursement_version").values())  # type: ignore[arg-type]
        if disbursement_id is not None:
            rows = [r for r in rows if r.disbursement_id == disbursement_id]
        if draw_id is not None:
            rows = [r for r in rows if r.draw_id == draw_id]
        if status is not None:
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: (r.disbursement_id, r.disbursement_version))
        return {"disbursements": [r.model_dump() for r in rows]}

    # ------------------------------------------------------------ lien waivers
    @tool
    def import_lien_waiver(
        self,
        waiver_id: str,
        waiver_version: int,
        prior_version: Optional[int],
        project_id: str,
        contract_id: str,
        application_id: str,
        application_version: int,
        waiver_type: Literal["UNCONDITIONAL"],
        through_date: str,
        amount_cents: int,
        status: Literal["EFFECTIVE", "VOID"],
        signed_at: str,
    ) -> dict:
        """Receive one version of RidgeMechanical's unconditional lien-waiver wire and keep it verbatim.

        Args:
            waiver_id: Waiver business identifier, such as LW-2026-001.
            waiver_version: Version starting at 1; the highest received version is current.
            prior_version: Null exactly at version 1; otherwise the immediately preceding version.
            project_id: Project identifier; must be HRB-2026.
            contract_id: Subcontract identifier; fixed under a waiver_id.
            application_id: Pay-application identifier referenced by the waiver.
            application_version: Pay-application version referenced by the waiver.
            waiver_type: Must be UNCONDITIONAL.
            through_date: Waived-through date YYYY-MM-DD in America/Chicago.
            amount_cents: Waived/received amount in integer USD cents.
            status: EFFECTIVE or VOID; VOID is terminal for the waiver_id.
            signed_at: Signature timestamp, ISO 8601 UTC, not later than current_time.

        Returns:
            The stored wire record with every payload key. Lower versions stay readable but never become
            current; an exact duplicate or a same-version conflict is refused without writing.
        """
        try:
            wid = _require_str(waiver_id, "waiver_id")
            version = _require_int(waiver_version, "waiver_version", 1)
            if prior_version is None:
                if version != 1:
                    raise _Refusal(
                        _err(
                            "PRIOR_VERSION_MISMATCH",
                            f"prior_version may be null only at version 1; version {version} requires prior_version {version - 1}",
                            "prior_version",
                        )
                    )
                prior: Optional[int] = None
            else:
                prior = _require_int(prior_version, "prior_version", 1)
                if version == 1 or prior != version - 1:
                    raise _Refusal(
                        _err(
                            "PRIOR_VERSION_MISMATCH",
                            f"prior_version must be the immediately preceding version: for version {version} it must be {version - 1} (null only at version 1); received {prior}",
                            "prior_version",
                        )
                    )
            pid = self._require_project(project_id)
            cid = _require_str(contract_id, "contract_id")
            app_id = _require_str(application_id, "application_id")
            app_ver = _require_int(application_version, "application_version", 1)
            if waiver_type != "UNCONDITIONAL":
                raise _Refusal(_err("INVALID_WAIVER_TYPE", f"waiver_type must be UNCONDITIONAL; received {waiver_type!r}", "waiver_type"))
            through = _parse_date(through_date, "through_date").isoformat()
            amount = _require_int(amount_cents, "amount_cents", 0)
            if status not in ("EFFECTIVE", "VOID"):
                raise _Refusal(_err("INVALID_STATUS", f"status must be EFFECTIVE or VOID; received {status!r}", "status"))
            signed_dt, signed_ts = _norm_ts(signed_at, "signed_at")
            if signed_dt > self._now():
                raise _Refusal(
                    _err(
                        "FUTURE_TIMESTAMP",
                        f"signed_at {signed_ts} is later than current_time {self._now_iso()}; a future waiver is not processed early",
                        "signed_at",
                    )
                )
            existing_rows = [r for r in self.config.received_lien_waivers.values() if r.waiver_id == wid]
            if existing_rows:
                current = max(existing_rows, key=lambda r: r.waiver_version)
                if current.project_id != pid:
                    raise _Refusal(_err("PROJECT_IMMUTABLE", f"waiver {wid} is fixed to project {current.project_id}", "project_id"))
                if current.contract_id != cid:
                    raise _Refusal(
                        _err(
                            "CONTRACT_IMMUTABLE",
                            f"waiver {wid} is fixed to contract {current.contract_id}; a different contract requires a new waiver_id at version 1",
                            "contract_id",
                        )
                    )
                if current.status == "VOID":
                    raise _Refusal(
                        _err(
                            "WAIVER_TERMINAL",
                            f"waiver {wid} v{current.waiver_version} is VOID, which is terminal; a replacement requires a new waiver_id at version 1",
                            "waiver_id",
                        )
                    )
            record = ReceivedLienWaiver(
                waiver_id=wid,
                waiver_version=version,
                prior_version=prior,
                project_id=pid,
                contract_id=cid,
                application_id=app_id,
                application_version=app_ver,
                waiver_type="UNCONDITIONAL",
                through_date=through,
                amount_cents=amount,
                status=status,
                signed_at=signed_ts,
            )
            key = _vkey(wid, version)
            draft = self.config.model_dump()
            existing = draft["received_lien_waivers"].get(key)
            if existing is not None:
                if existing == record.model_dump():
                    raise _Refusal(
                        _err(
                            "DUPLICATE_LIEN_WAIVER",
                            f"{wid} v{version} has already been received with these exact values; the receipt is unchanged",
                            "waiver_version",
                        )
                    )
                raise _Refusal(
                    _err(
                        "CONFLICTING_LIEN_WAIVER",
                        f"{wid} v{version} is already on file with different values; a received wire is never overwritten, send a higher version instead",
                        "waiver_version",
                    )
                )
            draft["received_lien_waivers"][key] = record.model_dump()
            self._commit(draft)
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def record_local_lien_waiver(
        self,
        waiver_id: str,
        project_id: str,
        contract_id: str,
        application_id: str,
        application_version: int,
        through_date: str,
        amount_cents: int,
        status: Literal["EFFECTIVE", "VOID"],
        signed_at: str,
    ) -> dict:
        """Record, correct or void a non-member subcontractor's unconditional lien waiver locally.

        Args:
            waiver_id: New local waiver identifier, unique across received and local waiver records.
            project_id: Project identifier; must be HRB-2026.
            contract_id: Registered subcontract identifier whose subcontractor_party_id is null.
            application_id: Pay-application identifier transcribed from the signed waiver.
            application_version: Pay-application version transcribed from the signed waiver.
            through_date: Waived-through date YYYY-MM-DD in America/Chicago.
            amount_cents: Waived/received amount in integer USD cents.
            status: EFFECTIVE to record or correct; VOID only as a higher version of an existing EFFECTIVE waiver.
            signed_at: Signature timestamp, ISO 8601 UTC, not later than current_time.

        Returns:
            The stored local waiver record with computed waiver_version and prior_version. A first version
            is always EFFECTIVE at version 1; VOID is terminal and keeps the current application, date,
            amount and signature values.
        """
        try:
            wid = _require_str(waiver_id, "waiver_id")
            pid = self._require_project(project_id)
            cid = _require_str(contract_id, "contract_id")
            app_id = _require_str(application_id, "application_id")
            app_ver = _require_int(application_version, "application_version", 1)
            through = _parse_date(through_date, "through_date").isoformat()
            amount = _require_int(amount_cents, "amount_cents", 0)
            if status not in ("EFFECTIVE", "VOID"):
                raise _Refusal(_err("INVALID_STATUS", f"status must be EFFECTIVE or VOID; received {status!r}", "status"))
            signed_dt, signed_ts = _norm_ts(signed_at, "signed_at")
            if signed_dt > self._now():
                raise _Refusal(
                    _err(
                        "FUTURE_TIMESTAMP",
                        f"signed_at {signed_ts} is later than current_time {self._now_iso()}; a future waiver is not recorded as received",
                        "signed_at",
                    )
                )
            subcontract = self.config.subcontracts.get(cid)
            if subcontract is None:
                raise _Refusal(
                    _err(
                        "UNKNOWN_SUBCONTRACT",
                        f"contract_id '{cid}' is not in the subcontract register; add it with add_subcontract or use one of {sorted(self.config.subcontracts)}",
                        "contract_id",
                    )
                )
            if subcontract.subcontractor_party_id is not None:
                raise _Refusal(
                    _err(
                        "MEMBER_SUBCONTRACT",
                        f"contract {cid} belongs to member subcontractor {subcontract.subcontractor_party_id}; its waivers arrive through import_lien_waiver, not a local record",
                        "contract_id",
                    )
                )
            existing_rows = [r for r in self.config.local_lien_waivers.values() if r.waiver_id == wid]
            if not existing_rows:
                if any(r.waiver_id == wid for r in self.config.received_lien_waivers.values()):
                    raise _Refusal(
                        _err(
                            "WAIVER_ID_CONFLICT",
                            f"waiver_id {wid} is already used by a received member waiver; record this local waiver under a different waiver_id",
                            "waiver_id",
                        )
                    )
                if status != "EFFECTIVE":
                    raise _Refusal(
                        _err(
                            "INVALID_STATUS",
                            f"a new local waiver {wid} starts at version 1 with status EFFECTIVE; VOID is only a higher version of an existing EFFECTIVE local waiver",
                            "status",
                        )
                    )
                version, prior = 1, None
            else:
                current = max(existing_rows, key=lambda r: r.waiver_version)
                if current.project_id != pid:
                    raise _Refusal(_err("PROJECT_IMMUTABLE", f"local waiver {wid} is fixed to project {current.project_id}", "project_id"))
                if current.contract_id != cid:
                    raise _Refusal(
                        _err(
                            "CONTRACT_IMMUTABLE",
                            f"local waiver {wid} is fixed to contract {current.contract_id}; a different contract requires a new waiver_id at version 1",
                            "contract_id",
                        )
                    )
                if current.status == "VOID":
                    raise _Refusal(
                        _err(
                            "WAIVER_TERMINAL",
                            f"local waiver {wid} v{current.waiver_version} is VOID, which is terminal; a replacement requires a new waiver_id at version 1",
                            "waiver_id",
                        )
                    )
                if status == "VOID":
                    if app_id != current.application_id:
                        raise _Refusal(
                            _err("VOID_VALUE_MISMATCH", f"a VOID version must keep application_id '{current.application_id}'; received '{app_id}'", "application_id")
                        )
                    if app_ver != current.application_version:
                        raise _Refusal(
                            _err("VOID_VALUE_MISMATCH", f"a VOID version must keep application_version {current.application_version}; received {app_ver}", "application_version")
                        )
                    if through != current.through_date:
                        raise _Refusal(
                            _err("VOID_VALUE_MISMATCH", f"a VOID version must keep through_date {current.through_date}; received {through}", "through_date")
                        )
                    if amount != current.amount_cents:
                        raise _Refusal(
                            _err("VOID_VALUE_MISMATCH", f"a VOID version must keep amount_cents {current.amount_cents}; received {amount}", "amount_cents")
                        )
                    if signed_ts != current.signed_at:
                        raise _Refusal(
                            _err("VOID_VALUE_MISMATCH", f"a VOID version must keep signed_at {current.signed_at}; received {signed_ts}", "signed_at")
                        )
                version, prior = current.waiver_version + 1, current.waiver_version

            record = LocalLienWaiver(
                waiver_id=wid,
                waiver_version=version,
                prior_version=prior,
                project_id=pid,
                contract_id=cid,
                application_id=app_id,
                application_version=app_ver,
                waiver_type="UNCONDITIONAL",
                through_date=through,
                amount_cents=amount,
                status=status,
                signed_at=signed_ts,
            )
            draft = self.config.model_dump()
            draft["local_lien_waivers"][_vkey(wid, version)] = record.model_dump()
            self._commit(draft)
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_lien_waivers(
        self,
        waiver_id: Optional[str] = None,
        contract_id: Optional[str] = None,
        application_id: Optional[str] = None,
        status: Optional[Literal["EFFECTIVE", "VOID"]] = None,
        source: Optional[Literal["MEMBER", "LOCAL"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List received member waivers and local non-member waivers together, with every wire value.

        Args:
            waiver_id: Optional exact waiver_id filter.
            contract_id: Optional contract_id filter.
            application_id: Optional application_id filter.
            status: Optional EFFECTIVE or VOID filter.
            source: Optional MEMBER (RidgeMechanical import) or LOCAL (non-member record) filter.
            current_only: When true, return only the highest version per source plus waiver_id.

        Returns:
            A dict with a `waivers` array ordered by source, waiver_id and version; each row keeps every
            wire key and adds a `source` label. Historical versions remain readable.
        """
        if status is not None and status not in ("EFFECTIVE", "VOID"):
            return _err("INVALID_ARGUMENT", f"status must be EFFECTIVE or VOID; received {status!r}", "status")
        if source is not None and source not in ("MEMBER", "LOCAL"):
            return _err("INVALID_ARGUMENT", f"source must be MEMBER or LOCAL; received {source!r}", "source")
        collected: List[tuple] = []
        member_rows: List[BaseModel] = list(self.config.received_lien_waivers.values())
        local_rows: List[BaseModel] = list(self.config.local_lien_waivers.values())
        if current_only:
            member_rows = list(_latest_by_id(member_rows, "waiver_id", "waiver_version").values())
            local_rows = list(_latest_by_id(local_rows, "waiver_id", "waiver_version").values())
        for row in member_rows:
            collected.append(("MEMBER", row))
        for row in local_rows:
            collected.append(("LOCAL", row))
        if source is not None:
            collected = [item for item in collected if item[0] == source]
        filtered: List[tuple] = []
        for label, row in collected:
            if waiver_id is not None and row.waiver_id != waiver_id:
                continue
            if contract_id is not None and row.contract_id != contract_id:
                continue
            if application_id is not None and row.application_id != application_id:
                continue
            if status is not None and row.status != status:
                continue
            filtered.append((label, row))
        filtered.sort(key=lambda item: (item[0], item[1].waiver_id, item[1].waiver_version))
        waivers: List[dict] = []
        for label, row in filtered:
            entry: Dict[str, object] = {"source": label}
            entry.update(row.model_dump())
            waivers.append(entry)
        return {"waivers": waivers}

    # ------------------------------------------------------------ draw coverage
    @tool
    def set_draw_coverage(
        self,
        project_id: str,
        draw_id: str,
        draw_version: int,
        period_start: str,
        period_end: str,
        contract_ids: List[str],
    ) -> dict:
        """Create or replace the local contract coverage for a draw version; the open-lien denominator.

        Args:
            project_id: Project identifier; must be HRB-2026.
            draw_id: Draw identifier, such as DRW-2026-001.
            draw_version: Draw-request version covered by this record; at least 1.
            period_start: Billing-period start date YYYY-MM-DD in America/Chicago.
            period_end: Billing-period end date YYYY-MM-DD; a waiver counts only when through_date equals it.
            contract_ids: Non-empty array of unique registered subcontract contract IDs.

        Returns:
            The stored coverage record (project_id, draw_id, draw_version, period_start, period_end,
            contract_ids). Coverage is not evidence of any waiver, and replacing it makes an issued
            report stale until a higher report version is exported.
        """
        try:
            pid = self._require_project(project_id)
            did = _require_str(draw_id, "draw_id")
            dver = _require_int(draw_version, "draw_version", 1)
            start = _parse_date(period_start, "period_start").isoformat()
            end = _parse_date(period_end, "period_end").isoformat()
            if start > end:
                raise _Refusal(
                    _err("INVALID_PERIOD", f"period_start {start} is after period_end {end}", "period_start")
                )
            if not isinstance(contract_ids, list):
                raise _Refusal(
                    _err("INVALID_ARGUMENT", f"contract_ids must be an array of contract_id strings; received {type(contract_ids).__name__}", "contract_ids")
                )
            if not contract_ids:
                raise _Refusal(_err("EMPTY_COVERAGE", "contract_ids must list at least one registered contract_id", "contract_ids"))
            seen: List[str] = []
            for index, raw in enumerate(contract_ids):
                cid = _require_str(raw, f"contract_ids[{index}]")
                if cid in seen:
                    raise _Refusal(
                        _err("DUPLICATE_CONTRACT_ID", f"contract_ids lists {cid} more than once; each covered contract appears once", "contract_ids")
                    )
                if cid not in self.config.subcontracts:
                    raise _Refusal(
                        _err(
                            "UNKNOWN_SUBCONTRACT",
                            f"contract_ids entry '{cid}' is not in the subcontract register; add it with add_subcontract or use one of {sorted(self.config.subcontracts)}",
                            "contract_ids",
                        )
                    )
                seen.append(cid)
            coverage = DrawCoverage(
                project_id=pid,
                draw_id=did,
                draw_version=dver,
                period_start=start,
                period_end=end,
                contract_ids=seen,
            )
            draft = self.config.model_dump()
            draft["draw_coverages"][_covkey(did, dver)] = coverage.model_dump()
            self._commit(draft)
            return coverage.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_draw_coverage(
        self,
        draw_id: Optional[str] = None,
        draw_version: Optional[int] = None,
        project_id: Optional[str] = None,
    ) -> dict:
        """List local draw coverage records before setting up or reissuing a lien-status report.

        Args:
            draw_id: Optional draw_id filter.
            draw_version: Optional draw_version filter.
            project_id: Optional project_id filter; use HRB-2026.

        Returns:
            A dict with a `coverages` array ordered by draw_id and draw_version, each carrying project_id,
            draw_id, draw_version, period_start, period_end and contract_ids. No page cursor is used.
        """
        rows = list(self.config.draw_coverages.values())
        if draw_id is not None:
            rows = [r for r in rows if r.draw_id == draw_id]
        if draw_version is not None:
            rows = [r for r in rows if r.draw_version == draw_version]
        if project_id is not None:
            rows = [r for r in rows if r.project_id == project_id]
        rows.sort(key=lambda r: (r.draw_id, r.draw_version))
        return {"coverages": [r.model_dump() for r in rows]}

    # --------------------------------------------------------- lien-status report
    @tool
    def export_lien_status(self, report_id: str, project_id: str, draw_id: str, draw_version: int) -> dict:
        """Export the BeaconTitle-to-NorthgateLending lien-status wire for a draw version.

        Args:
            report_id: New report identifier for the draw, or the existing identifier when superseding
                it with a higher version; one report_id is fixed to one draw_id.
            project_id: Project identifier; must be HRB-2026.
            draw_id: Draw identifier being reported.
            draw_version: Draw-request version to report; must match the current DISBURSED disbursement.

        Returns:
            The stored wire record (waivers_received lines, open_lien_count, report_date, status, issued_at).
            CLEAR issues once every covered contract counts; EXCEPTIONS only on or after 30 days from the
            disbursement, and superseding versions are higher versions of the same report_id.
        """
        try:
            rid = _require_str(report_id, "report_id")
            pid = self._require_project(project_id)
            did = _require_str(draw_id, "draw_id")
            dver = _require_int(draw_version, "draw_version", 1)
            coverage = self.config.draw_coverages.get(_covkey(did, dver))
            if coverage is None:
                raise _Refusal(
                    _err(
                        "COVERAGE_NOT_FOUND",
                        f"no draw coverage is recorded for {did} v{dver}; call set_draw_coverage with the covered contract IDs first",
                        "draw_id",
                    )
                )
            active = self._active_disbursement_for_draw(did)
            if active is None:
                raise _Refusal(
                    _err(
                        "DISBURSEMENT_REQUIRED",
                        f"draw {did} has no current DISBURSED disbursement; the lien-status report anchors on the disbursement date",
                        "draw_id",
                    )
                )
            if active.draw_version != dver:
                raise _Refusal(
                    _err(
                        "DRAW_VERSION_MISMATCH",
                        f"current DISBURSED disbursement {active.disbursement_id} v{active.disbursement_version} covers {did} v{active.draw_version}, not v{dver}",
                        "draw_version",
                    )
                )
            now = self._now()
            now_iso = self._now_iso()
            pool: List[BaseModel] = list(
                _latest_by_id(list(self.config.received_lien_waivers.values()), "waiver_id", "waiver_version").values()
            ) + list(
                _latest_by_id(list(self.config.local_lien_waivers.values()), "waiver_id", "waiver_version").values()
            )
            lines: List[ReportWaiverLine] = []
            for cid in coverage.contract_ids:
                matches = [
                    w
                    for w in pool
                    if w.contract_id == cid
                    and w.status == "EFFECTIVE"
                    and w.through_date == coverage.period_end
                    and _as_dt(w.signed_at) <= now
                ]
                if len(matches) > 1:
                    waiver_ids = sorted(w.waiver_id for w in matches)
                    raise _Refusal(
                        _err(
                            "AMBIGUOUS_WAIVER_COVERAGE",
                            f"covered contract {cid} has {len(matches)} current EFFECTIVE waivers ({', '.join(waiver_ids)}); exactly one waiver per contract may count",
                            "contract_id",
                        )
                    )
                if matches:
                    waiver = matches[0]
                    lines.append(
                        ReportWaiverLine(
                            contract_id=cid,
                            waiver_id=waiver.waiver_id,
                            waiver_version=waiver.waiver_version,
                            amount_cents=waiver.amount_cents,
                        )
                    )
            open_count = len(coverage.contract_ids) - len(lines)
            status: str = "CLEAR" if open_count == 0 else "EXCEPTIONS"
            if status == "EXCEPTIONS":
                anchor = _as_dt(active.disbursed_at) + timedelta(days=30)
                if now < anchor:
                    raise _Refusal(
                        _err(
                            "EXCEPTIONS_NOT_YET_ISSUABLE",
                            f"open_lien_count is {open_count}; an EXCEPTIONS report may issue only on or after {anchor.isoformat().replace('+00:00', 'Z')}, 30 days after disbursement {active.disbursement_id} v{active.disbursement_version}",
                            "report_id",
                        )
                    )
            existing_rows = [r for r in self.config.lien_status_reports.values() if r.report_id == rid]
            if existing_rows:
                current = max(existing_rows, key=lambda r: r.report_version)
                if current.draw_id != did:
                    raise _Refusal(
                        _err("REPORT_DRAW_IMMUTABLE", f"report {rid} is fixed to draw {current.draw_id}; draw_id cannot change", "draw_id")
                    )
                if current.project_id != pid:
                    raise _Refusal(_err("PROJECT_IMMUTABLE", f"report {rid} is fixed to project {current.project_id}", "project_id"))
                version, prior = current.report_version + 1, current.report_version
            else:
                for row in self.config.lien_status_reports.values():
                    if row.draw_id == did:
                        raise _Refusal(
                            _err(
                                "REPORT_EXISTS_FOR_DRAW",
                                f"draw {did} is already reported under report_id {row.report_id}; supersede it with a higher version of that same report_id",
                                "report_id",
                            )
                        )
                version, prior = 1, None
            record = LienStatusReport(
                report_id=rid,
                report_version=version,
                prior_version=prior,
                project_id=pid,
                draw_id=did,
                draw_version=dver,
                waivers_received=lines,
                open_lien_count=open_count,
                report_date=_chicago_date(now),
                status="CLEAR" if status == "CLEAR" else "EXCEPTIONS",
                issued_at=now_iso,
            )
            draft = self.config.model_dump()
            draft["lien_status_reports"][_vkey(rid, version)] = record.model_dump()
            self._commit(draft)
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_lien_status_reports(
        self,
        report_id: Optional[str] = None,
        draw_id: Optional[str] = None,
        status: Optional[Literal["CLEAR", "EXCEPTIONS"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List issued lien-status report versions, including superseded historical versions.

        Args:
            report_id: Optional exact report_id filter.
            draw_id: Optional draw_id filter.
            status: Optional CLEAR or EXCEPTIONS filter.
            current_only: When true, return only the highest report_version per report_id.

        Returns:
            A dict with a `reports` array of exact wire records ordered by report_id and version, each
            carrying waivers_received, open_lien_count, report_date, status and issued_at.
        """
        if status is not None and status not in ("CLEAR", "EXCEPTIONS"):
            return _err("INVALID_ARGUMENT", f"status must be CLEAR or EXCEPTIONS; received {status!r}", "status")
        rows: List[LienStatusReport] = list(self.config.lien_status_reports.values())
        if current_only:
            rows = list(_latest_by_id(rows, "report_id", "report_version").values())  # type: ignore[arg-type]
        if report_id is not None:
            rows = [r for r in rows if r.report_id == report_id]
        if draw_id is not None:
            rows = [r for r in rows if r.draw_id == draw_id]
        if status is not None:
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: (r.report_id, r.report_version))
        return {"reports": [r.model_dump() for r in rows]}


TOOL_CLASS = BeaconTitle
