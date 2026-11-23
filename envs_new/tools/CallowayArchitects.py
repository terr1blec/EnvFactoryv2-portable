import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CHICAGO = ZoneInfo("America/Chicago")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DRAW_STATUSES = ("SUBMITTED", "WITHDRAWN")
OBSERVATION_STATUSES = ("ACTIVE", "SUPERSEDED")
CERT_STATUSES = ("CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED")


# ---------------------------------------------------------------------------
# refusals and small validation helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Raised inside a tool to abort with a native error envelope and no write."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}; got {value}.", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_argument", f"{field} must be a boolean.", field)
    return value


def _require_enum(value, allowed, field: str) -> str:
    options = sorted(allowed)
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_enum",
            f"{field} must be one of {options}; got {value!r}.",
            field,
        )
    return value


def _require_date(value, field: str) -> date:
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise _Refusal("invalid_date", f"{field} must be a YYYY-MM-DD date; got {value!r}.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_date", f"{field} must be a real calendar date in YYYY-MM-DD form; got {value!r}.", field)


def _require_timestamp(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp string.", field)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 timestamp such as 2026-07-09T20:00:00Z; got {value!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must carry a UTC offset, e.g. 2026-07-09T20:00:00Z; got {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _half_up_retainage(approved_cents: int, bps: int) -> int:
    """Retainage at bps basis points of the approved value, rounded half-up on cents."""
    return (approved_cents * bps + 5000) // 10000


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class ApplicationRef(BaseModel):
    contract_id: str = Field(default="", description="Contract the supporting application belongs to, e.g. SC-2026-017.")
    application_id: str = Field(default="", description="Subcontractor application business id referenced by the draw request, e.g. PA-2026-001.")
    application_version: int = Field(default=1, ge=1, description="Application version referenced by the draw request.")
    amount_cents: int = Field(default=0, ge=0, description="USD cents that application contributes to the draw request.")


class DrawPeriod(BaseModel):
    period_index: int = Field(default=1, ge=1, description="Monthly billing-period sequence, 1 = May 2026 through 14 = June 2027.")
    period_start: str = Field(default="", description="First day of the billing period, YYYY-MM-DD in America/Chicago.")
    period_end: str = Field(default="", description="Last day of the billing period, YYYY-MM-DD in America/Chicago.")


class ScheduleLine(BaseModel):
    line_id: str = Field(default="", description="Schedule-of-values line identifier.")
    description: str = Field(default="", description="Line description used to name affected scope in a reduction reason.")
    scheduled_value_cents: int = Field(default=0, ge=0, description="Scheduled value of the line in USD cents.")


class ProjectReference(BaseModel):
    project_id: str = Field(default="HRB-2026", description="Project business id.")
    project_name: str = Field(default="Harborview", description="Project name.")
    site_id: str = Field(default="SITE-001", description="Site business id.")
    site_address: str = Field(default="", description="Street address of the site.")
    time_zone: str = Field(default="America/Chicago", description="IANA time zone used for billing-period and observation-date boundaries.")
    retainage_bps: int = Field(default=500, ge=0, description="Retainage rate in basis points applied to approved completed work (500 = 5%).")
    party_ids: Dict[str, str] = Field(default_factory=dict, description="Party ids for owner, gc, subcontractor, architect, lender and title_agent.")
    draw_schedule: List[DrawPeriod] = Field(default_factory=list, description="The 14 monthly billing periods from May 2026 through June 2027.")


class ContractReference(BaseModel):
    contract_id: str = Field(default="", description="Contract business id.")
    project_id: str = Field(default="HRB-2026", description="Project the contract belongs to.")
    contract_type: Literal["GMP", "SUBCONTRACT"] = Field(default="SUBCONTRACT", description="GMP or SUBCONTRACT.")
    original_contract_sum_cents: Optional[int] = Field(default=None, ge=0, description="USD cents of the original contract sum; null when the shared brief supplies none.")
    retainage_bps: int = Field(default=500, ge=0, description="Retainage rate in basis points for this contract.")
    schedule_of_values: List[ScheduleLine] = Field(default_factory=list, description="Schedule-of-values lines; empty for non-member subcontracts.")


class DrawRequestVersion(BaseModel):
    draw_id: str = Field(default="", description="Draw business identifier scoped by project_id, from the LakesideBuilders wire.")
    draw_version: int = Field(default=1, ge=1, description="Integer version; the highest version received for a draw_id is current.")
    prior_version: Optional[int] = Field(default=None, ge=1, description="Null at draw_version 1, otherwise the immediately preceding draw_version.")
    project_id: str = Field(default="HRB-2026", description="Project id from the wire.")
    period_start: str = Field(default="", description="Billing period start, YYYY-MM-DD in America/Chicago.")
    period_end: str = Field(default="", description="Billing period end, YYYY-MM-DD in America/Chicago.")
    requested_amount_cents: int = Field(default=0, ge=0, description="USD cents requested by the draw; not adjudicated at import.")
    retainage_cents: int = Field(default=0, ge=0, description="USD cents of GC draw retainage; used only to derive the draw completed value.")
    applications: List[ApplicationRef] = Field(default_factory=list, description="Supporting application references stored verbatim from the wire.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(default="SUBMITTED", description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal for the draw_id.")
    submitted_at: str = Field(default="", description="ISO 8601 UTC submission timestamp from the wire.")


class SiteObservation(BaseModel):
    observation_id: str = Field(default="", description="Local observation identifier assigned by record_site_observation.")
    project_id: str = Field(default="HRB-2026", description="Project observed.")
    site_id: str = Field(default="SITE-001", description="Site observed.")
    period_start: str = Field(default="", description="Billing period start this observation supports, YYYY-MM-DD in America/Chicago.")
    period_end: str = Field(default="", description="Billing period end this observation supports, YYYY-MM-DD in America/Chicago.")
    observation_date: str = Field(default="", description="Date of the site visit, YYYY-MM-DD in America/Chicago.")
    observer_party_id: str = Field(default="AR-001", description="Observing party, fixed AR-001 Calloway Architects PA.")
    findings: str = Field(default="", description="Non-empty architect findings on progress and quality, including any withheld scope.")
    status: Literal["ACTIVE", "SUPERSEDED"] = Field(default="ACTIVE", description="ACTIVE or SUPERSEDED; only ACTIVE observations support a certificate.")
    supersedes_observation_id: Optional[str] = Field(default=None, description="Id of the ACTIVE observation this record replaced, or null.")


class CertificateDraft(BaseModel):
    draft_id: str = Field(default="", description="Local draft identifier.")
    certificate_id: str = Field(default="", description="Business identifier the draft will export under.")
    proposed_version: int = Field(default=1, ge=1, description="Certificate version the draft will export as.")
    prior_version: Optional[int] = Field(default=None, ge=1, description="Null for a new certificate, otherwise the exported version being corrected.")
    project_id: str = Field(default="HRB-2026", description="Project id derived from the draw.")
    draw_id: str = Field(default="", description="Draw request business identifier the draft certifies.")
    draw_version: int = Field(default=1, ge=1, description="Draw request version the draft pins; it must remain current until export.")
    approved_completed_cents: int = Field(default=0, ge=0, description="Completed value approved by the architect, USD cents.")
    retainage_cents: int = Field(default=0, ge=0, description="Recalculated retainage at 500 bps of the approved value, rounded half-up on cents.")
    certified_amount_cents: int = Field(default=0, ge=0, description="Net amount certified: approved completed value minus retainage.")
    reduction_cents: int = Field(default=0, ge=0, description="Gross reduction from the draw's completed value, USD cents.")
    reduction_reason: Optional[str] = Field(default=None, description="Null exactly when reduction_cents is 0, otherwise a written reason.")
    status: Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"] = Field(default="CERTIFIED", description="CERTIFIED, CERTIFIED_AS_REDUCED or REJECTED.")
    certified_at: str = Field(default="", description="ISO 8601 UTC certification event the draft will export with.")
    basis_observation_id: str = Field(default="", description="ACTIVE SiteObservation used as the certification evidence.")


class CertificateVersion(BaseModel):
    certificate_id: str = Field(default="", description="Certificate business identifier scoped by project_id.")
    certificate_version: int = Field(default=1, ge=1, description="Integer version; the highest exported version is current.")
    prior_version: Optional[int] = Field(default=None, ge=1, description="Null at version 1, otherwise the immediately preceding certificate_version.")
    project_id: str = Field(default="HRB-2026", description="Project id.")
    draw_id: str = Field(default="", description="Draw request business identifier certified.")
    draw_version: int = Field(default=1, ge=1, description="Explicit draw request version certified.")
    approved_completed_cents: int = Field(default=0, ge=0, description="Architect-approved completed value in USD cents.")
    retainage_cents: int = Field(default=0, ge=0, description="Recalculated 500 bps retainage on the approved value, USD cents.")
    certified_amount_cents: int = Field(default=0, ge=0, description="Net amount certified, approved minus retainage.")
    reduction_cents: int = Field(default=0, ge=0, description="Gross reduction from the draw's completed value, USD cents.")
    reduction_reason: Optional[str] = Field(default=None, description="Null exactly when reduction_cents is 0.")
    status: Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"] = Field(default="CERTIFIED", description="CERTIFIED, CERTIFIED_AS_REDUCED or REJECTED; REJECTED is terminal.")
    certified_at: str = Field(default="", description="ISO 8601 UTC certification event.")


def _build_schedule() -> List[DrawPeriod]:
    rows: List[DrawPeriod] = []
    year, month = 2026, 5
    for index in range(1, 15):
        start = date(year, month, 1)
        if month == 12:
            following = date(year + 1, 1, 1)
        else:
            following = date(year, month + 1, 1)
        rows.append(
            DrawPeriod(
                period_index=index,
                period_start=start.isoformat(),
                period_end=(following - timedelta(days=1)).isoformat(),
            )
        )
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1
    return rows


def _default_project() -> ProjectReference:
    return ProjectReference(
        project_id="HRB-2026",
        project_name="Harborview",
        site_id="SITE-001",
        site_address="400 Quarry Street, Duluth, Minnesota, United States",
        time_zone="America/Chicago",
        retainage_bps=500,
        party_ids={
            "owner": "OWN-001",
            "gc": "GC-001",
            "subcontractor": "SUB-001",
            "architect": "AR-001",
            "lender": "LN-001",
            "title_agent": "TI-001",
        },
        draw_schedule=_build_schedule(),
    )


CONTRACT_ORDER = ["GMP-2026-001", "SC-2026-017", "SC-2026-004", "SC-2026-009"]


def _default_contracts() -> Dict[str, ContractReference]:
    return {
        "GMP-2026-001": ContractReference(
            contract_id="GMP-2026-001",
            project_id="HRB-2026",
            contract_type="GMP",
            original_contract_sum_cents=2840000000,
            retainage_bps=500,
            schedule_of_values=[
                ScheduleLine(
                    line_id="GMP-2026-001-01",
                    description="Summary schedule line for the GMP contract sum",
                    scheduled_value_cents=2840000000,
                )
            ],
        ),
        "SC-2026-017": ContractReference(
            contract_id="SC-2026-017",
            project_id="HRB-2026",
            contract_type="SUBCONTRACT",
            original_contract_sum_cents=485000000,
            retainage_bps=500,
            schedule_of_values=[
                ScheduleLine(
                    line_id="SC-2026-017-01",
                    description="Summary schedule line for Ridge Mechanical Inc",
                    scheduled_value_cents=485000000,
                )
            ],
        ),
        "SC-2026-004": ContractReference(
            contract_id="SC-2026-004",
            project_id="HRB-2026",
            contract_type="SUBCONTRACT",
            original_contract_sum_cents=None,
            retainage_bps=500,
            schedule_of_values=[],
        ),
        "SC-2026-009": ContractReference(
            contract_id="SC-2026-009",
            project_id="HRB-2026",
            contract_type="SUBCONTRACT",
            original_contract_sum_cents=None,
            retainage_bps=500,
            schedule_of_values=[],
        ),
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-01T14:00:00+00:00",
        description="Workspace clock, ISO 8601 UTC; the runtime advances it and tools read it.",
    )
    reference: ProjectReference = Field(
        default_factory=_default_project,
        description="Static project, site, party, retainage and draw-schedule lookup.",
    )
    contracts: Dict[str, ContractReference] = Field(
        default_factory=_default_contracts,
        description="Static contract and schedule-of-values lookup keyed by contract_id.",
    )
    draw_requests: Dict[str, DrawRequestVersion] = Field(
        default_factory=dict,
        description="Received draw-request wire versions keyed by '<draw_id>#v<draw_version>'.",
    )
    site_observations: Dict[str, SiteObservation] = Field(
        default_factory=dict,
        description="Architect site observations keyed by observation_id, including superseded audit rows.",
    )
    certificate_drafts: Dict[str, CertificateDraft] = Field(
        default_factory=dict,
        description="Unsent certificate drafts keyed by draft_id.",
    )
    certificates: Dict[str, CertificateVersion] = Field(
        default_factory=dict,
        description="Exported certificate wire versions keyed by '<certificate_id>#v<certificate_version>'.",
    )
    observation_seq: int = Field(default=0, ge=0, description="Last allocated OBS-#### number.")
    draft_seq: int = Field(default=0, ge=0, description="Last allocated DRAFT-#### number.")


# ---------------------------------------------------------------------------
# authoring policy and hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/reference",
        "/contracts",
        "/draw_requests",
        "/site_observations",
        "/certificate_drafts",
        "/certificates",
        "/observation_seq",
        "/draft_seq",
    ],
    "collections": {
        "/site_observations": {"key": "observation_id", "counter": "/observation_seq"},
        "/certificate_drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authored state (Seed/Advance). Pure: never mutates its inputs."""
    if not isinstance(after, dict):
        raise ValueError("authored state must be a JSON object matching the CallowayArchitects schema")
    if before:
        for key in ("reference", "contracts"):
            if before.get(key) != after.get(key):
                raise ValueError(
                    f"'{key}' is read-only reference data; it must keep its loaded project, site, draw-schedule and contract rows."
                )
    reference = after.get("reference") or {}
    bps = reference.get("retainage_bps", 500)
    contracts = after.get("contracts") or {}
    draws = after.get("draw_requests") or {}
    observations = after.get("site_observations") or {}
    drafts = after.get("certificate_drafts") or {}
    certificates = after.get("certificates") or {}

    for key, rec in draws.items():
        draw_id = rec.get("draw_id")
        version = rec.get("draw_version")
        if key != f"{draw_id}#v{version}":
            raise ValueError(
                f"draw_requests['{key}'] must be stored under '{draw_id}#v{version}' (draw_id + '#v' + draw_version)."
            )
        prior = rec.get("prior_version")
        if version == 1 and prior is not None:
            raise ValueError(f"draw_requests['{key}'].prior_version must be null at version 1; accepted value is null.")
        if version > 1 and prior != version - 1:
            raise ValueError(f"draw_requests['{key}'].prior_version must be {version - 1}; got {prior!r}.")
        apps = rec.get("applications") or []
        if not apps:
            raise ValueError(f"draw_requests['{key}'].applications must list at least one supporting application reference.")
        for app in apps:
            cid = app.get("contract_id")
            if cid not in contracts:
                raise ValueError(
                    f"draw_requests['{key}'].applications references unknown contract_id '{cid}'; accepted ids are {sorted(contracts)}."
                )

    for oid, obs in observations.items():
        if oid != obs.get("observation_id"):
            raise ValueError(f"site_observations['{oid}'].observation_id must be '{oid}'.")
        superseded = obs.get("supersedes_observation_id")
        if superseded is not None:
            target = observations.get(superseded)
            if target is None:
                raise ValueError(
                    f"site_observations['{oid}'].supersedes_observation_id '{superseded}' does not exist in site_observations."
                )
            if target.get("status") != "SUPERSEDED":
                raise ValueError(
                    f"site_observations['{oid}'].supersedes_observation_id '{superseded}' must reference a record whose status is 'SUPERSEDED'; got '{target.get('status')}'."
                )
            if (
                target.get("project_id"),
                target.get("site_id"),
                target.get("period_start"),
                target.get("period_end"),
            ) != (
                obs.get("project_id"),
                obs.get("site_id"),
                obs.get("period_start"),
                obs.get("period_end"),
            ):
                raise ValueError(
                    f"site_observations['{oid}'] must supersede an observation for the same project, site and billing period."
                )

    def check_amounts(label: str, record: dict, draw: dict) -> None:
        completed = (draw.get("requested_amount_cents") or 0) + (draw.get("retainage_cents") or 0)
        reduction = record.get("reduction_cents")
        if isinstance(reduction, bool) or not isinstance(reduction, int) or reduction < 0 or reduction > completed:
            raise ValueError(
                f"{label}.reduction_cents must be an integer between 0 and the draw completed value {completed}; got {reduction!r}."
            )
        approved = completed - reduction
        retainage = _half_up_retainage(approved, bps)
        observed = (
            record.get("approved_completed_cents"),
            record.get("retainage_cents"),
            record.get("certified_amount_cents"),
        )
        if observed != (approved, retainage, approved - retainage):
            raise ValueError(
                f"{label} amounts must be approved_completed_cents={approved}, retainage_cents={retainage}, "
                f"certified_amount_cents={approved - retainage} for reduction_cents={reduction} at {bps} bps "
                f"on the draw completed value {completed}; got {observed}."
            )
        reason = record.get("reduction_reason")
        status = record.get("status")
        if reduction == 0:
            if reason is not None:
                raise ValueError(f"{label}.reduction_reason must be null when reduction_cents is 0.")
            if status != "CERTIFIED":
                raise ValueError(f"{label}.status must be 'CERTIFIED' when reduction_cents is 0; got '{status}'.")
        else:
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(
                    f"{label}.reduction_reason must be a non-empty written reason when reduction_cents is {reduction}."
                )
            if status == "CERTIFIED_AS_REDUCED" and not 0 < reduction < completed:
                raise ValueError(
                    f"{label}.status 'CERTIFIED_AS_REDUCED' requires 0 < reduction_cents < {completed}; use 'REJECTED' for the full completed value."
                )
            if status == "REJECTED" and reduction != completed:
                raise ValueError(
                    f"{label}.status 'REJECTED' requires reduction_cents equal to the draw completed value {completed}."
                )

    for draft_id, draft in drafts.items():
        if draft_id != draft.get("draft_id"):
            raise ValueError(f"certificate_drafts['{draft_id}'].draft_id must be '{draft_id}'.")
        draw_key = f"{draft.get('draw_id')}#v{draft.get('draw_version')}"
        draw = draws.get(draw_key)
        if draw is None:
            raise ValueError(
                f"certificate_drafts['{draft_id}'] must reference a received draw request version; '{draw_key}' is not stored."
            )
        check_amounts(f"certificate_drafts['{draft_id}']", draft, draw)
        # A draft keeps its basis observation id even after that observation is superseded: the draft
        # then simply cannot be exported until it is repointed at a current ACTIVE observation.
        basis = observations.get(draft.get("basis_observation_id"))
        if basis is None:
            raise ValueError(
                f"certificate_drafts['{draft_id}'].basis_observation_id '{draft.get('basis_observation_id')}' must reference a stored site observation."
            )
        if (basis.get("period_start"), basis.get("period_end")) != (draw.get("period_start"), draw.get("period_end")):
            raise ValueError(
                f"certificate_drafts['{draft_id}'].basis_observation_id must cover the draw's billing period "
                f"{draw.get('period_start')}..{draw.get('period_end')}; got "
                f"{basis.get('period_start')}..{basis.get('period_end')}."
            )

    by_certificate: Dict[str, List[dict]] = {}
    for key, cert in certificates.items():
        certificate_id = cert.get("certificate_id")
        version = cert.get("certificate_version")
        if key != f"{certificate_id}#v{version}":
            raise ValueError(
                f"certificates['{key}'] must be stored under '{certificate_id}#v{version}' (certificate_id + '#v' + certificate_version)."
            )
        prior = cert.get("prior_version")
        if version == 1 and prior is not None:
            raise ValueError(f"certificates['{key}'].prior_version must be null at version 1.")
        if version > 1 and prior != version - 1:
            raise ValueError(f"certificates['{key}'].prior_version must be {version - 1}; got {prior!r}.")
        draw_key = f"{cert.get('draw_id')}#v{cert.get('draw_version')}"
        draw = draws.get(draw_key)
        if draw is None:
            raise ValueError(
                f"certificates['{key}'] must reference a received draw request version; '{draw_key}' is not stored."
            )
        check_amounts(f"certificates['{key}']", cert, draw)
        by_certificate.setdefault(certificate_id, []).append(cert)

    active_by_draw: Dict[str, str] = {}
    for certificate_id, rows in by_certificate.items():
        current = max(rows, key=lambda r: r.get("certificate_version") or 0)
        if current.get("status") in ("CERTIFIED", "CERTIFIED_AS_REDUCED"):
            draw_id = current.get("draw_id")
            other = active_by_draw.get(draw_id)
            if other is not None:
                raise ValueError(
                    f"certificates '{other}' and '{certificate_id}' are both current with status '{current.get('status')}' "
                    f"for draw_id '{draw_id}'; at most one current CERTIFIED/CERTIFIED_AS_REDUCED certificate per draw_id is allowed."
                )
            active_by_draw[draw_id] = certificate_id


# ---------------------------------------------------------------------------
# wire serializers
# ---------------------------------------------------------------------------


def _draw_wire(rec: DrawRequestVersion) -> dict:
    return {
        "draw_id": rec.draw_id,
        "draw_version": rec.draw_version,
        "prior_version": rec.prior_version,
        "project_id": rec.project_id,
        "period_start": rec.period_start,
        "period_end": rec.period_end,
        "requested_amount_cents": rec.requested_amount_cents,
        "retainage_cents": rec.retainage_cents,
        "applications": [
            {
                "contract_id": app.contract_id,
                "application_id": app.application_id,
                "application_version": app.application_version,
                "amount_cents": app.amount_cents,
            }
            for app in rec.applications
        ],
        "status": rec.status,
        "submitted_at": rec.submitted_at,
    }


def _observation_wire(rec: SiteObservation) -> dict:
    return {
        "observation_id": rec.observation_id,
        "project_id": rec.project_id,
        "site_id": rec.site_id,
        "period_start": rec.period_start,
        "period_end": rec.period_end,
        "observation_date": rec.observation_date,
        "observer_party_id": rec.observer_party_id,
        "findings": rec.findings,
        "status": rec.status,
        "supersedes_observation_id": rec.supersedes_observation_id,
    }


def _draft_wire(rec: CertificateDraft) -> dict:
    return {
        "draft_id": rec.draft_id,
        "certificate_id": rec.certificate_id,
        "proposed_version": rec.proposed_version,
        "prior_version": rec.prior_version,
        "project_id": rec.project_id,
        "draw_id": rec.draw_id,
        "draw_version": rec.draw_version,
        "approved_completed_cents": rec.approved_completed_cents,
        "retainage_cents": rec.retainage_cents,
        "certified_amount_cents": rec.certified_amount_cents,
        "reduction_cents": rec.reduction_cents,
        "reduction_reason": rec.reduction_reason,
        "status": rec.status,
        "certified_at": rec.certified_at,
        "basis_observation_id": rec.basis_observation_id,
    }


def _certificate_wire(rec: CertificateVersion) -> dict:
    return {
        "certificate_id": rec.certificate_id,
        "certificate_version": rec.certificate_version,
        "prior_version": rec.prior_version,
        "project_id": rec.project_id,
        "draw_id": rec.draw_id,
        "draw_version": rec.draw_version,
        "approved_completed_cents": rec.approved_completed_cents,
        "retainage_cents": rec.retainage_cents,
        "certified_amount_cents": rec.certified_amount_cents,
        "reduction_cents": rec.reduction_cents,
        "reduction_reason": rec.reduction_reason,
        "status": rec.status,
        "certified_at": rec.certified_at,
    }


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class CallowayArchitects:
    """Architect-of-record certification desk for the Harborview monthly draw."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _commit(self, state: dict) -> None:
        self.config = MainModel(**state)

    def _now(self) -> datetime:
        return _require_timestamp(self.config.current_time, "current_time")

    def _today_chicago(self) -> date:
        return self._now().astimezone(CHICAGO).date()

    def _draw_versions(self, draw_id: str) -> List[DrawRequestVersion]:
        return [rec for rec in self.config.draw_requests.values() if rec.draw_id == draw_id]

    def _current_draw(self, draw_id: str) -> Optional[DrawRequestVersion]:
        rows = self._draw_versions(draw_id)
        if not rows:
            return None
        return max(rows, key=lambda rec: rec.draw_version)

    def _require_scheduled_period(self, period_start: str, period_end: str) -> DrawPeriod:
        for row in self.config.reference.draw_schedule:
            if row.period_start == period_start and row.period_end == period_end:
                return row
        raise _Refusal(
            "unscheduled_period",
            f"Billing period {period_start}..{period_end} does not match a scheduled monthly period; "
            "call list_reference_data for the 14 periods from 2026-05-01 through 2027-06-30.",
            "period_end",
        )

    def _validate_applications(self, applications) -> List[ApplicationRef]:
        if not isinstance(applications, list) or not applications:
            raise _Refusal(
                "invalid_applications",
                "applications must be a non-empty array of objects with contract_id, application_id, application_version and amount_cents.",
                "applications",
            )
        parsed: List[ApplicationRef] = []
        for index, item in enumerate(applications):
            if not isinstance(item, dict):
                raise _Refusal(
                    "invalid_applications",
                    f"applications[{index}] must be an object with contract_id, application_id, application_version and amount_cents.",
                    "applications",
                )
            contract_id = _require_str(item.get("contract_id"), f"applications[{index}].contract_id")
            if contract_id not in self.config.contracts:
                raise _Refusal(
                    "unknown_contract",
                    f"applications[{index}].contract_id {contract_id!r} is not a known contract; "
                    f"accepted ids are {sorted(self.config.contracts)}.",
                    "applications",
                )
            parsed.append(
                ApplicationRef(
                    contract_id=contract_id,
                    application_id=_require_str(item.get("application_id"), f"applications[{index}].application_id"),
                    application_version=_require_int(
                        item.get("application_version"), f"applications[{index}].application_version", minimum=1
                    ),
                    amount_cents=_require_int(item.get("amount_cents"), f"applications[{index}].amount_cents", minimum=0),
                )
            )
        return parsed

    def _resolve_current_draw(self, draw_id: str, draw_version: int) -> DrawRequestVersion:
        rows = self._draw_versions(draw_id)
        if not rows:
            raise _Refusal(
                "draw_not_found",
                f"Draw request {draw_id} has not been received; import it with import_draw_request first.",
                "draw_id",
            )
        current = max(rows, key=lambda rec: rec.draw_version)
        if draw_version != current.draw_version:
            raise _Refusal(
                "draw_version_not_current",
                f"Draw request {draw_id} version {draw_version} is not current; current version is {current.draw_version}. "
                "Discard a stale draft with discard_certificate_draft and prepare against the current version "
                "(or prepare_certificate_correction when a certificate was already exported).",
                "draw_version",
            )
        if current.status == "WITHDRAWN":
            raise _Refusal(
                "draw_withdrawn",
                f"Draw request {draw_id} version {current.draw_version} is WITHDRAWN, which is terminal; "
                "no new certification can be prepared against it.",
                "draw_id",
            )
        return current

    def _require_active_observation(self, observation_id: str, draw: DrawRequestVersion) -> SiteObservation:
        observation = self.config.site_observations.get(observation_id)
        if observation is None:
            raise _Refusal(
                "observation_not_found",
                f"Site observation {observation_id} does not exist; record one with record_site_observation or list them with list_site_observations.",
                "basis_observation_id",
            )
        if observation.project_id != draw.project_id or observation.site_id != self.config.reference.site_id:
            raise _Refusal(
                "observation_mismatch",
                f"Site observation {observation_id} covers {observation.project_id}/{observation.site_id}; "
                f"expected {draw.project_id}/{self.config.reference.site_id}.",
                "basis_observation_id",
            )
        if observation.period_start != draw.period_start or observation.period_end != draw.period_end:
            raise _Refusal(
                "observation_period_mismatch",
                f"Site observation {observation_id} covers {observation.period_start}..{observation.period_end} but draw "
                f"{draw.draw_id} version {draw.draw_version} covers {draw.period_start}..{draw.period_end}.",
                "basis_observation_id",
            )
        if observation.status != "ACTIVE":
            raise _Refusal(
                "observation_not_active",
                f"Site observation {observation_id} is SUPERSEDED; use the current ACTIVE observation for that billing period.",
                "basis_observation_id",
            )
        return observation

    def _decision(
        self,
        draw: DrawRequestVersion,
        observation: SiteObservation,
        reduction_cents: int,
        reduction_reason: Optional[str],
        status: str,
        certified_at: datetime,
    ) -> Tuple[int, int, int, Optional[str]]:
        completed = draw.requested_amount_cents + draw.retainage_cents
        if reduction_cents > completed:
            raise _Refusal(
                "invalid_reduction",
                f"reduction_cents {reduction_cents} exceeds the draw's completed value of {completed} cents "
                f"(requested {draw.requested_amount_cents} + retainage {draw.retainage_cents}).",
                "reduction_cents",
            )
        if reduction_reason is not None and not isinstance(reduction_reason, str):
            raise _Refusal("invalid_argument", "reduction_reason must be a string or null.", "reduction_reason")
        reason = reduction_reason
        has_reason = reason is not None and reason.strip() != ""
        if status == "CERTIFIED":
            if reduction_cents != 0:
                raise _Refusal(
                    "invalid_status",
                    "status CERTIFIED requires reduction_cents 0; use CERTIFIED_AS_REDUCED when part of the draw is withheld.",
                    "status",
                )
            if reason is not None:
                raise _Refusal(
                    "invalid_reduction_reason",
                    "reduction_reason must be null when reduction_cents is 0.",
                    "reduction_reason",
                )
        elif status == "CERTIFIED_AS_REDUCED":
            if not 0 < reduction_cents < completed:
                raise _Refusal(
                    "invalid_status",
                    f"status CERTIFIED_AS_REDUCED requires 0 < reduction_cents < {completed}; "
                    "use CERTIFIED for 0 and REJECTED for the full completed value.",
                    "status",
                )
            if not has_reason:
                raise _Refusal(
                    "reduction_reason_required",
                    "A non-empty written reduction_reason is required when reduction_cents is greater than 0.",
                    "reduction_reason",
                )
        else:
            if completed <= 0:
                raise _Refusal(
                    "invalid_status",
                    "A draw whose completed value is 0 cannot be rejected; certify it with reduction_cents 0 and status CERTIFIED.",
                    "status",
                )
            if reduction_cents != completed:
                raise _Refusal(
                    "invalid_status",
                    f"status REJECTED requires reduction_cents equal to the draw's completed value {completed} cents.",
                    "status",
                )
            if not has_reason:
                raise _Refusal(
                    "reduction_reason_required",
                    "A non-empty written reduction_reason is required when the draw is rejected.",
                    "reduction_reason",
                )
        if certified_at > self._now():
            raise _Refusal(
                "certified_at_in_future",
                f"certified_at must not be after the workspace current time {self.config.current_time}.",
                "certified_at",
            )
        submitted_at = _require_timestamp(draw.submitted_at, "submitted_at")
        if certified_at < submitted_at:
            raise _Refusal(
                "certified_at_before_draw",
                f"certified_at must be at or after the draw request's submitted_at {draw.submitted_at}.",
                "certified_at",
            )
        observation_date = _require_date(observation.observation_date, "observation_date")
        if certified_at.astimezone(CHICAGO).date() < observation_date:
            raise _Refusal(
                "certified_at_before_observation",
                f"certified_at must fall on or after the basis observation date {observation.observation_date} in America/Chicago.",
                "certified_at",
            )
        approved = completed - reduction_cents
        bps = self.config.reference.retainage_bps
        retainage = _half_up_retainage(approved, bps)
        return approved, retainage, approved - retainage, reason

    def _allocate_id(self, prefix: str, last_seq: int, taken) -> Tuple[str, int]:
        seq = last_seq
        while True:
            seq += 1
            candidate = f"{prefix}-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _draft_conflict(self, certificate_id: str, draw_id: str) -> None:
        for draft in self.config.certificate_drafts.values():
            if draft.certificate_id == certificate_id:
                raise _Refusal(
                    "draft_already_exists",
                    f"An unsent draft {draft.draft_id} already exists for certificate {certificate_id}; "
                    "export it with export_certificate or remove it with discard_certificate_draft first.",
                    "certificate_id",
                )
            if draft.draw_id == draw_id:
                raise _Refusal(
                    "draft_already_exists",
                    f"An unsent draft {draft.draft_id} already exists for draw {draw_id}; "
                    "export it with export_certificate or remove it with discard_certificate_draft first.",
                    "draw_id",
                )

    # -- inbound draw request ----------------------------------------------

    @tool
    def import_draw_request(
        self,
        draw_id: str,
        draw_version: int,
        prior_version: Optional[int],
        project_id: str,
        period_start: str,
        period_end: str,
        requested_amount_cents: int,
        retainage_cents: int,
        applications: List[dict],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        submitted_at: str,
    ) -> dict:
        """Import a LakesideBuilders draw-request wire version into the architect's immutable custody.

        Stores every wire value verbatim and makes the highest draw_version for a draw_id current.
        Validates the scheduled billing period, the version chain, contract references and that
        submitted_at is a past UTC event dated on or after period_end in America/Chicago. An exact
        duplicate is refused with no write, as is the same id/version carrying different values or a
        higher version after the draw is WITHDRAWN.

        Args:
            draw_id: Draw business identifier from the LakesideBuilders wire.
            draw_version: Integer version from the wire; the highest received version becomes current.
            prior_version: Null at version 1, otherwise the immediately preceding draw_version.
            project_id: Fixed HRB-2026 from the wire.
            period_start: Billing period start, YYYY-MM-DD America/Chicago; must match a scheduled period.
            period_end: Billing period end, YYYY-MM-DD America/Chicago; must match a scheduled period.
            requested_amount_cents: USD cents requested; stored verbatim without arithmetic adjudication.
            retainage_cents: USD cents of GC draw retainage; stored verbatim.
            applications: Non-empty array of objects with contract_id, application_id, application_version and amount_cents.
            status: SUBMITTED or WITHDRAWN.
            submitted_at: ISO 8601 UTC submission timestamp, not after the workspace current time.

        Returns:
            The stored draw-request wire with every received field; use list_draw_requests for currentness
            or prepare_certificate against the current draw_version.
        """
        try:
            draw_id = _require_str(draw_id, "draw_id")
            draw_version = _require_int(draw_version, "draw_version", minimum=1)
            if prior_version is not None:
                prior_version = _require_int(prior_version, "prior_version", minimum=1)
            project_id = _require_str(project_id, "project_id")
            if project_id != self.config.reference.project_id:
                raise _Refusal(
                    "unknown_project",
                    f"project_id must be {self.config.reference.project_id}; got {project_id!r}.",
                    "project_id",
                )
            start = _require_date(period_start, "period_start")
            end = _require_date(period_end, "period_end")
            self._require_scheduled_period(start.isoformat(), end.isoformat())
            requested_amount_cents = _require_int(requested_amount_cents, "requested_amount_cents", minimum=0)
            retainage_cents = _require_int(retainage_cents, "retainage_cents", minimum=0)
            status = _require_enum(status, DRAW_STATUSES, "status")
            submitted = _require_timestamp(submitted_at, "submitted_at")
            parsed_applications = self._validate_applications(applications)
            if draw_version == 1:
                if prior_version is not None:
                    raise _Refusal(
                        "invalid_prior_version",
                        "prior_version must be null at draw_version 1.",
                        "prior_version",
                    )
            elif prior_version != draw_version - 1:
                raise _Refusal(
                    "invalid_prior_version",
                    f"prior_version must be {draw_version - 1} at draw_version {draw_version}; got {prior_version!r}.",
                    "prior_version",
                )
            if submitted > self._now():
                raise _Refusal(
                    "submitted_at_in_future",
                    f"submitted_at must not be after the workspace current time {self.config.current_time}.",
                    "submitted_at",
                )
            if submitted.astimezone(CHICAGO).date() < end:
                raise _Refusal(
                    "submitted_before_period_end",
                    f"submitted_at must fall on or after period_end {end.isoformat()} in America/Chicago.",
                    "submitted_at",
                )
            record = DrawRequestVersion(
                draw_id=draw_id,
                draw_version=draw_version,
                prior_version=prior_version,
                project_id=project_id,
                period_start=start.isoformat(),
                period_end=end.isoformat(),
                requested_amount_cents=requested_amount_cents,
                retainage_cents=retainage_cents,
                applications=parsed_applications,
                status=status,
                submitted_at=submitted_at,
            )
            payload = _draw_wire(record)
            key = f"{draw_id}#v{draw_version}"
            existing = self.config.draw_requests.get(key)
            if existing is not None:
                if _draw_wire(existing) == payload:
                    raise _Refusal(
                        "duplicate_draw_request",
                        f"Draw request {draw_id} version {draw_version} already exists with identical values.",
                        "draw_id",
                    )
                raise _Refusal(
                    "draw_version_conflict",
                    f"Draw request {draw_id} version {draw_version} already exists with different values; "
                    "a correction must be sent as a higher draw_version.",
                    "draw_version",
                )
            current = self._current_draw(draw_id)
            if current is not None and current.status == "WITHDRAWN" and draw_version > current.draw_version:
                raise _Refusal(
                    "draw_withdrawn",
                    f"Draw request {draw_id} version {current.draw_version} is WITHDRAWN, which is terminal; "
                    "a replacement draw must use a new draw_id.",
                    "draw_id",
                )
            state = self.config.model_dump()
            state["draw_requests"][key] = record.model_dump()
            self._commit(state)
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_draw_requests(
        self,
        draw_id: Optional[str] = None,
        draw_version: Optional[int] = None,
        period_start: Optional[str] = None,
        period_end: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List received draw-request versions with every wire field plus an is_current flag.

        Filters combine with AND; results are ordered by draw_id then draw_version descending. Reads
        never write state.

        Args:
            draw_id: Optional draw business id filter.
            draw_version: Optional exact draw version filter.
            period_start: Optional billing period start filter, YYYY-MM-DD America/Chicago.
            period_end: Optional billing period end filter, YYYY-MM-DD America/Chicago.
            status: Optional status filter, SUBMITTED or WITHDRAWN.
            current_only: When true, return only the highest draw_version per draw_id. Default false.

        Returns:
            Object with items (each wire field plus is_current) and total; use draw_id and draw_version
            from an item for prepare_certificate.
        """
        try:
            if draw_id is not None:
                draw_id = _require_str(draw_id, "draw_id")
            if draw_version is not None:
                draw_version = _require_int(draw_version, "draw_version", minimum=1)
            start = None if period_start is None else _require_date(period_start, "period_start").isoformat()
            end = None if period_end is None else _require_date(period_end, "period_end").isoformat()
            if status is not None:
                status = _require_enum(status, DRAW_STATUSES, "status")
            current_only = _require_bool(current_only, "current_only")
            highest: Dict[str, int] = {}
            for rec in self.config.draw_requests.values():
                if rec.draw_version > highest.get(rec.draw_id, 0):
                    highest[rec.draw_id] = rec.draw_version
            items: List[dict] = []
            for rec in self.config.draw_requests.values():
                if draw_id is not None and rec.draw_id != draw_id:
                    continue
                if draw_version is not None and rec.draw_version != draw_version:
                    continue
                if start is not None and rec.period_start != start:
                    continue
                if end is not None and rec.period_end != end:
                    continue
                if status is not None and rec.status != status:
                    continue
                is_current = rec.draw_version == highest.get(rec.draw_id)
                if current_only and not is_current:
                    continue
                payload = _draw_wire(rec)
                payload["is_current"] = is_current
                items.append(payload)
            items.sort(key=lambda row: (row["draw_id"], -row["draw_version"]))
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload()

    # -- site observation ---------------------------------------------------

    @tool
    def record_site_observation(
        self,
        project_id: str,
        site_id: str,
        period_start: str,
        period_end: str,
        observation_date: str,
        findings: str,
        supersedes_observation_id: Optional[str] = None,
    ) -> dict:
        """Record the architect's site observation and evaluation for a billing period.

        The observation is the evidence a certificate representation needs. The period must be a
        scheduled monthly period and the observation date must not precede period_start or fall after
        today's America/Chicago date. Supplying supersedes_observation_id marks that ACTIVE record
        SUPERSEDED and keeps it for audit.

        Args:
            project_id: HRB-2026 from list_reference_data.
            site_id: SITE-001 from list_reference_data.
            period_start: Billing period start, YYYY-MM-DD America/Chicago; must match a scheduled period.
            period_end: Billing period end, YYYY-MM-DD America/Chicago; must match a scheduled period.
            observation_date: Site visit date, YYYY-MM-DD America/Chicago.
            findings: Non-empty progress and quality findings, including any stored materials or work not in place.
            supersedes_observation_id: Optional ACTIVE observation id this record replaces; omit or null for a new one.

        Returns:
            The created observation including observation_id, which prepare_certificate takes as
            basis_observation_id.
        """
        try:
            project_id = _require_str(project_id, "project_id")
            if project_id != self.config.reference.project_id:
                raise _Refusal(
                    "unknown_project",
                    f"project_id must be {self.config.reference.project_id}; got {project_id!r}.",
                    "project_id",
                )
            site_id = _require_str(site_id, "site_id")
            if site_id != self.config.reference.site_id:
                raise _Refusal(
                    "unknown_site",
                    f"site_id must be {self.config.reference.site_id}; got {site_id!r}.",
                    "site_id",
                )
            start = _require_date(period_start, "period_start")
            end = _require_date(period_end, "period_end")
            self._require_scheduled_period(start.isoformat(), end.isoformat())
            observed = _require_date(observation_date, "observation_date")
            findings = _require_str(findings, "findings")
            if observed < start:
                raise _Refusal(
                    "invalid_observation_date",
                    f"observation_date {observed.isoformat()} precedes the billing period start {start.isoformat()}.",
                    "observation_date",
                )
            today = self._today_chicago()
            if observed > today:
                raise _Refusal(
                    "observation_date_in_future",
                    f"observation_date {observed.isoformat()} is after the current America/Chicago date {today.isoformat()}.",
                    "observation_date",
                )
            supersedes: Optional[str] = None
            if supersedes_observation_id is not None:
                supersedes = _require_str(supersedes_observation_id, "supersedes_observation_id")
                target = self.config.site_observations.get(supersedes)
                if target is None:
                    raise _Refusal(
                        "observation_not_found",
                        f"supersedes_observation_id {supersedes!r} does not exist; call list_site_observations.",
                        "supersedes_observation_id",
                    )
                if target.status != "ACTIVE":
                    raise _Refusal(
                        "observation_not_active",
                        f"Observation {supersedes} is already SUPERSEDED and cannot be superseded again.",
                        "supersedes_observation_id",
                    )
                if (
                    target.project_id,
                    target.site_id,
                    target.period_start,
                    target.period_end,
                ) != (project_id, site_id, start.isoformat(), end.isoformat()):
                    raise _Refusal(
                        "observation_mismatch",
                        f"Observation {supersedes} covers {target.project_id}/{target.site_id} "
                        f"{target.period_start}..{target.period_end}; a replacement must cover "
                        f"{project_id}/{site_id} {start.isoformat()}..{end.isoformat()}.",
                        "supersedes_observation_id",
                    )
            observation_id, seq = self._allocate_id(
                "OBS", self.config.observation_seq, set(self.config.site_observations.keys())
            )
            record = SiteObservation(
                observation_id=observation_id,
                project_id=project_id,
                site_id=site_id,
                period_start=start.isoformat(),
                period_end=end.isoformat(),
                observation_date=observed.isoformat(),
                observer_party_id=self.config.reference.party_ids.get("architect", "AR-001"),
                findings=findings,
                status="ACTIVE",
                supersedes_observation_id=supersedes,
            )
            state = self.config.model_dump()
            if supersedes is not None:
                state["site_observations"][supersedes]["status"] = "SUPERSEDED"
            state["site_observations"][observation_id] = record.model_dump()
            state["observation_seq"] = seq
            self._commit(state)
            return _observation_wire(record)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_site_observations(
        self,
        project_id: Optional[str] = None,
        site_id: Optional[str] = None,
        period_start: Optional[str] = None,
        period_end: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "SUPERSEDED"]] = None,
    ) -> dict:
        """List architect site observations, including superseded audit records.

        Filters combine with AND; results are ordered by period_end and observation_date descending.

        Args:
            project_id: Optional project id filter, normally HRB-2026.
            site_id: Optional site id filter, normally SITE-001.
            period_start: Optional billing period start filter, YYYY-MM-DD America/Chicago.
            period_end: Optional billing period end filter, YYYY-MM-DD America/Chicago.
            status: Optional status filter, ACTIVE or SUPERSEDED.

        Returns:
            Object with items (every observation field) and total; take an ACTIVE observation_id as
            basis_observation_id for prepare_certificate.
        """
        try:
            if project_id is not None:
                project_id = _require_str(project_id, "project_id")
            if site_id is not None:
                site_id = _require_str(site_id, "site_id")
            start = None if period_start is None else _require_date(period_start, "period_start").isoformat()
            end = None if period_end is None else _require_date(period_end, "period_end").isoformat()
            if status is not None:
                status = _require_enum(status, OBSERVATION_STATUSES, "status")
            items: List[dict] = []
            for rec in self.config.site_observations.values():
                if project_id is not None and rec.project_id != project_id:
                    continue
                if site_id is not None and rec.site_id != site_id:
                    continue
                if start is not None and rec.period_start != start:
                    continue
                if end is not None and rec.period_end != end:
                    continue
                if status is not None and rec.status != status:
                    continue
                items.append(_observation_wire(rec))
            items.sort(key=lambda row: row["observation_id"])
            items.sort(key=lambda row: (row["period_end"], row["observation_date"]), reverse=True)
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload()

    # -- certificate drafts -------------------------------------------------

    @tool
    def prepare_certificate(
        self,
        certificate_id: str,
        draw_id: str,
        draw_version: int,
        reduction_cents: int,
        reduction_reason: Optional[str],
        status: Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"],
        certified_at: str,
        basis_observation_id: str,
    ) -> dict:
        """Prepare an unsent certificate version 1 draft for the current draw request.

        Requires the current draw version with status SUBMITTED and an ACTIVE observation for the same
        billing period. Computes the draw completed value (requested plus retainage), subtracts the
        reduction, recalculates retainage at 500 bps of the approved value with half-up cents rounding,
        and nets the certified amount. CERTIFIED requires reduction 0 and a null reason;
        CERTIFIED_AS_REDUCED requires a partial reduction with a written reason; REJECTED requires the
        full completed value with a written reason.

        Args:
            certificate_id: New business id chosen by the architect; must be unused by any draft or exported version.
            draw_id: Draw business id from list_draw_requests.
            draw_version: Draw version from list_draw_requests; must be current for draw_id.
            reduction_cents: Gross reduction from the draw completed value in USD cents; 0 for full certification.
            reduction_reason: Null exactly when reduction_cents is 0, otherwise a non-empty written reason.
            status: CERTIFIED, CERTIFIED_AS_REDUCED, or REJECTED; must match reduction_cents.
            certified_at: ISO 8601 UTC timestamp, not after current_time and not before the draw submission or observation date.
            basis_observation_id: ACTIVE observation id for this draw's site and billing period.

        Returns:
            The draft including draft_id and the computed approved_completed_cents, retainage_cents and
            certified_amount_cents; pass draft_id to export_certificate, update_certificate_draft or
            discard_certificate_draft.
        """
        try:
            certificate_id = _require_str(certificate_id, "certificate_id")
            draw_id = _require_str(draw_id, "draw_id")
            draw_version = _require_int(draw_version, "draw_version", minimum=1)
            reduction_cents = _require_int(reduction_cents, "reduction_cents", minimum=0)
            status = _require_enum(status, CERT_STATUSES, "status")
            certified_at = _require_timestamp(certified_at, "certified_at")
            basis_observation_id = _require_str(basis_observation_id, "basis_observation_id")
            draw = self._resolve_current_draw(draw_id, draw_version)
            observation = self._require_active_observation(basis_observation_id, draw)
            if any(
                draft.certificate_id == certificate_id for draft in self.config.certificate_drafts.values()
            ) or any(rec.certificate_id == certificate_id for rec in self.config.certificates.values()):
                raise _Refusal(
                    "certificate_id_in_use",
                    f"certificate_id {certificate_id} is already used by a draft or an exported certificate version; "
                    "choose a new business id.",
                    "certificate_id",
                )
            self._draft_conflict(certificate_id, draw_id)
            approved, retainage, certified_amount, reason = self._decision(
                draw, observation, reduction_cents, reduction_reason, status, certified_at
            )
            draft_id, seq = self._allocate_id(
                "DRAFT", self.config.draft_seq, set(self.config.certificate_drafts.keys())
            )
            draft = CertificateDraft(
                draft_id=draft_id,
                certificate_id=certificate_id,
                proposed_version=1,
                prior_version=None,
                project_id=draw.project_id,
                draw_id=draw.draw_id,
                draw_version=draw.draw_version,
                approved_completed_cents=approved,
                retainage_cents=retainage,
                certified_amount_cents=certified_amount,
                reduction_cents=reduction_cents,
                reduction_reason=reason,
                status=status,
                certified_at=certified_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                basis_observation_id=observation.observation_id,
            )
            state = self.config.model_dump()
            state["certificate_drafts"][draft_id] = draft.model_dump()
            state["draft_seq"] = seq
            self._commit(state)
            return _draft_wire(draft)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def update_certificate_draft(
        self,
        draft_id: str,
        reduction_cents: Optional[int] = None,
        reduction_reason: Optional[str] = None,
        status: Optional[Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"]] = None,
        certified_at: Optional[str] = None,
        basis_observation_id: Optional[str] = None,
    ) -> dict:
        """Correct an unsent certificate draft, recomputing the derived amounts in place.

        The draft's draw version must still be current and SUBMITTED. Supplied values replace the prior
        ones; omitted values are unchanged. Status and reduction consistency, the ACTIVE matching
        observation and the certification time bounds are revalidated before anything is written, so an
        invalid update leaves the draft untouched.

        Args:
            draft_id: Draft id from list_certificate_drafts or a prepare response.
            reduction_cents: Optional replacement gross reduction in USD cents.
            reduction_reason: Optional replacement written reason; null clears it, which is valid only when reduction_cents is 0.
            status: Optional replacement status, CERTIFIED, CERTIFIED_AS_REDUCED, or REJECTED.
            certified_at: Optional replacement ISO 8601 UTC certification timestamp.
            basis_observation_id: Optional replacement ACTIVE observation id.

        Returns:
            The updated draft with recomputed approved_completed_cents, retainage_cents and
            certified_amount_cents; pass draft_id to export_certificate when the decision is final.
        """
        try:
            draft_id = _require_str(draft_id, "draft_id")
            draft = self.config.certificate_drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "draft_not_found",
                    f"Certificate draft {draft_id} does not exist; call list_certificate_drafts.",
                    "draft_id",
                )
            draw = self._resolve_current_draw(draft.draw_id, draft.draw_version)
            new_reduction = draft.reduction_cents
            if reduction_cents is not None:
                new_reduction = _require_int(reduction_cents, "reduction_cents", minimum=0)
            new_status = draft.status
            if status is not None:
                new_status = _require_enum(status, CERT_STATUSES, "status")
            new_certified_at = draft.certified_at
            if certified_at is not None:
                new_certified_at = certified_at
            certified_dt = _require_timestamp(new_certified_at, "certified_at")
            new_observation_id = draft.basis_observation_id
            if basis_observation_id is not None:
                new_observation_id = _require_str(basis_observation_id, "basis_observation_id")
            if reduction_reason is not None:
                if not isinstance(reduction_reason, str):
                    raise _Refusal("invalid_argument", "reduction_reason must be a string or null.", "reduction_reason")
                new_reason: Optional[str] = reduction_reason
            elif new_reduction == 0:
                new_reason = None
            else:
                new_reason = draft.reduction_reason
            observation = self._require_active_observation(new_observation_id, draw)
            approved, retainage, certified_amount, reason = self._decision(
                draw, observation, new_reduction, new_reason, new_status, certified_dt
            )
            updated = CertificateDraft(
                draft_id=draft.draft_id,
                certificate_id=draft.certificate_id,
                proposed_version=draft.proposed_version,
                prior_version=draft.prior_version,
                project_id=draft.project_id,
                draw_id=draft.draw_id,
                draw_version=draft.draw_version,
                approved_completed_cents=approved,
                retainage_cents=retainage,
                certified_amount_cents=certified_amount,
                reduction_cents=new_reduction,
                reduction_reason=reason,
                status=new_status,
                certified_at=certified_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                basis_observation_id=observation.observation_id,
            )
            state = self.config.model_dump()
            state["certificate_drafts"][draft_id] = updated.model_dump()
            self._commit(state)
            return _draft_wire(updated)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def discard_certificate_draft(self, draft_id: str) -> dict:
        """Discard an unsent certificate draft so a mistaken decision never reaches the lender.

        Exported certificate versions are never deleted, and the freed certificate_id/version may be
        reused by a later prepare_certificate or prepare_certificate_correction.

        Args:
            draft_id: Draft id from list_certificate_drafts or a prepare response.

        Returns:
            Object identifying the discarded draft (draft_id, certificate_id, proposed_version) with
            discarded true; call list_certificate_drafts to confirm removal.
        """
        try:
            draft_id = _require_str(draft_id, "draft_id")
            draft = self.config.certificate_drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "draft_not_found",
                    f"Certificate draft {draft_id} does not exist; call list_certificate_drafts.",
                    "draft_id",
                )
            state = self.config.model_dump()
            state["certificate_drafts"].pop(draft_id, None)
            self._commit(state)
            return {
                "draft_id": draft.draft_id,
                "certificate_id": draft.certificate_id,
                "proposed_version": draft.proposed_version,
                "discarded": True,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def prepare_certificate_correction(
        self,
        certificate_id: str,
        draw_version: int,
        reduction_cents: int,
        reduction_reason: Optional[str],
        status: Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"],
        certified_at: str,
        basis_observation_id: str,
    ) -> dict:
        """Prepare an unsent higher-version draft correcting an already exported certificate.

        The certificate's current version must be CERTIFIED or CERTIFIED_AS_REDUCED; REJECTED is
        terminal and a replacement needs a new certificate_id. The supplied draw_version must be the
        current draw version for that certificate's draw; a WITHDRAWN current draw may only be answered
        with a REJECTED nullification draft. Amounts, reason and certification time are validated with
        the same rules as prepare_certificate.

        Args:
            certificate_id: Existing certificate id whose current version is not REJECTED.
            draw_version: Current draw version for the certificate's draw_id.
            reduction_cents: Gross reduction from the draw completed value in USD cents; full value for REJECTED.
            reduction_reason: Null exactly when reduction_cents is 0, otherwise a non-empty written reason.
            status: CERTIFIED, CERTIFIED_AS_REDUCED, or REJECTED.
            certified_at: ISO 8601 UTC timestamp, not after current_time and not before the draw submission or observation date.
            basis_observation_id: ACTIVE observation id for the draw's site and billing period.

        Returns:
            The correction draft with proposed_version one above the current exported version and
            prior_version equal to it; pass draft_id to export_certificate or discard_certificate_draft.
        """
        try:
            certificate_id = _require_str(certificate_id, "certificate_id")
            draw_version = _require_int(draw_version, "draw_version", minimum=1)
            reduction_cents = _require_int(reduction_cents, "reduction_cents", minimum=0)
            status = _require_enum(status, CERT_STATUSES, "status")
            certified_at = _require_timestamp(certified_at, "certified_at")
            basis_observation_id = _require_str(basis_observation_id, "basis_observation_id")
            rows = [rec for rec in self.config.certificates.values() if rec.certificate_id == certificate_id]
            if not rows:
                raise _Refusal(
                    "certificate_not_found",
                    f"Certificate {certificate_id} has no exported version; use prepare_certificate for a new certificate.",
                    "certificate_id",
                )
            current_certificate = max(rows, key=lambda rec: rec.certificate_version)
            if current_certificate.status == "REJECTED":
                raise _Refusal(
                    "certificate_terminal",
                    f"Certificate {certificate_id} version {current_certificate.certificate_version} is REJECTED, "
                    "which is terminal for that certificate_id; a replacement certification requires a new certificate_id.",
                    "certificate_id",
                )
            draw = self._current_draw(current_certificate.draw_id)
            if draw is None:
                raise _Refusal(
                    "draw_not_found",
                    f"Draw request {current_certificate.draw_id} is not in custody; import it with import_draw_request first.",
                    "draw_id",
                )
            if draw_version != draw.draw_version:
                raise _Refusal(
                    "draw_version_not_current",
                    f"Draw request {current_certificate.draw_id} version {draw_version} is not current; "
                    f"current version is {draw.draw_version}.",
                    "draw_version",
                )
            if draw.status == "WITHDRAWN" and status != "REJECTED":
                raise _Refusal(
                    "draw_withdrawn",
                    f"Draw request {draw.draw_id} version {draw.draw_version} is WITHDRAWN; the only permitted "
                    "certificate correction is a REJECTED nullification.",
                    "status",
                )
            observation = self._require_active_observation(basis_observation_id, draw)
            self._draft_conflict(certificate_id, draw.draw_id)
            approved, retainage, certified_amount, reason = self._decision(
                draw, observation, reduction_cents, reduction_reason, status, certified_at
            )
            draft_id, seq = self._allocate_id(
                "DRAFT", self.config.draft_seq, set(self.config.certificate_drafts.keys())
            )
            draft = CertificateDraft(
                draft_id=draft_id,
                certificate_id=certificate_id,
                proposed_version=current_certificate.certificate_version + 1,
                prior_version=current_certificate.certificate_version,
                project_id=draw.project_id,
                draw_id=draw.draw_id,
                draw_version=draw.draw_version,
                approved_completed_cents=approved,
                retainage_cents=retainage,
                certified_amount_cents=certified_amount,
                reduction_cents=reduction_cents,
                reduction_reason=reason,
                status=status,
                certified_at=certified_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                basis_observation_id=observation.observation_id,
            )
            state = self.config.model_dump()
            state["certificate_drafts"][draft_id] = draft.model_dump()
            state["draft_seq"] = seq
            self._commit(state)
            return _draft_wire(draft)
        except _Refusal as exc:
            return exc.payload()

    # -- export -------------------------------------------------------------

    @tool
    def export_certificate(self, draft_id: str) -> dict:
        """Export a draft as the immutable certificate wire to NorthgateLending.

        Revalidates that the draft's draw version is still current (SUBMITTED, or WITHDRAWN only for a
        REJECTED correction), that the basis observation is still ACTIVE and matches the period, that
        the stored amounts equal a fresh calculation, and that the certification time is a past event
        not before the draw submission or observation date. A version-1 export needs an unused
        certificate_id and no other current CERTIFIED/CERTIFIED_AS_REDUCED certificate for the draw; a
        correction must follow the current exported version by exactly one. On refusal nothing is
        written and the draft remains.

        Args:
            draft_id: Draft id from list_certificate_drafts or a prepare response.

        Returns:
            The exported certificate wire (certificate_id, certificate_version, prior_version, project_id,
            draw reference, amounts, reason, status, certified_at); use list_certificates for currentness.
        """
        try:
            draft_id = _require_str(draft_id, "draft_id")
            draft = self.config.certificate_drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "draft_not_found",
                    f"Certificate draft {draft_id} does not exist; call list_certificate_drafts.",
                    "draft_id",
                )
            draw = self._current_draw(draft.draw_id)
            if draw is None:
                raise _Refusal(
                    "draw_not_found",
                    f"Draw request {draft.draw_id} is not in custody; import it with import_draw_request first.",
                    "draw_id",
                )
            if draft.draw_version != draw.draw_version:
                raise _Refusal(
                    "draw_version_not_current",
                    f"Certificate draft {draft_id} pins draw {draft.draw_id} version {draft.draw_version}, but the "
                    f"current version is {draw.draw_version}; discard the draft and prepare a fresh one "
                    "(or prepare_certificate_correction when this certificate was already exported).",
                    "draft_id",
                )
            if draft.proposed_version == 1:
                if draw.status != "SUBMITTED":
                    raise _Refusal(
                        "draw_withdrawn",
                        f"Draw request {draft.draw_id} version {draw.draw_version} is WITHDRAWN; a new certificate cannot be exported.",
                        "draft_id",
                    )
            elif draw.status == "WITHDRAWN" and draft.status != "REJECTED":
                raise _Refusal(
                    "draw_withdrawn",
                    f"Draw request {draft.draw_id} version {draw.draw_version} is WITHDRAWN; only a REJECTED "
                    "nullification certificate can be exported.",
                    "draft_id",
                )
            observation = self._require_active_observation(draft.basis_observation_id, draw)
            certified_dt = _require_timestamp(draft.certified_at, "certified_at")
            approved, retainage, certified_amount, reason = self._decision(
                draw, observation, draft.reduction_cents, draft.reduction_reason, draft.status, certified_dt
            )
            if (
                approved,
                retainage,
                certified_amount,
            ) != (draft.approved_completed_cents, draft.retainage_cents, draft.certified_amount_cents):
                raise _Refusal(
                    "draft_amounts_stale",
                    f"Certificate draft {draft_id} stores approved {draft.approved_completed_cents}, retainage "
                    f"{draft.retainage_cents} and certified {draft.certified_amount_cents}, but the current draw "
                    f"yields approved {approved}, retainage {retainage} and certified {certified_amount}; "
                    "discard the draft and prepare a fresh one.",
                    "draft_id",
                )
            existing = [rec for rec in self.config.certificates.values() if rec.certificate_id == draft.certificate_id]
            if draft.proposed_version == 1:
                if existing:
                    raise _Refusal(
                        "certificate_id_in_use",
                        f"Certificate {draft.certificate_id} already has exported versions; choose a new certificate_id.",
                        "certificate_id",
                    )
                if draft.prior_version is not None:
                    raise _Refusal(
                        "invalid_prior_version",
                        "A version 1 certificate must have prior_version null.",
                        "prior_version",
                    )
                highest: Dict[str, CertificateVersion] = {}
                for rec in self.config.certificates.values():
                    if rec.draw_id != draft.draw_id:
                        continue
                    kept = highest.get(rec.certificate_id)
                    if kept is None or rec.certificate_version > kept.certificate_version:
                        highest[rec.certificate_id] = rec
                for other_id, other in highest.items():
                    if other_id != draft.certificate_id and other.status in ("CERTIFIED", "CERTIFIED_AS_REDUCED"):
                        raise _Refusal(
                            "certificate_already_active",
                            f"Draw {draft.draw_id} already has current certificate {other_id} version "
                            f"{other.certificate_version} with status {other.status}; a further certification of "
                            "this draw must be a correction of that certificate.",
                            "draw_id",
                        )
            else:
                if not existing:
                    raise _Refusal(
                        "certificate_not_found",
                        f"Certificate {draft.certificate_id} has no exported version; a correction cannot be exported.",
                        "certificate_id",
                    )
                current_certificate = max(existing, key=lambda rec: rec.certificate_version)
                if current_certificate.status == "REJECTED":
                    raise _Refusal(
                        "certificate_terminal",
                        f"Certificate {draft.certificate_id} version {current_certificate.certificate_version} is "
                        "REJECTED, which is terminal; a replacement certification requires a new certificate_id.",
                        "certificate_id",
                    )
                if draft.prior_version != current_certificate.certificate_version:
                    raise _Refusal(
                        "prior_version_mismatch",
                        f"prior_version must equal the current exported version {current_certificate.certificate_version}; "
                        f"got {draft.prior_version!r}.",
                        "prior_version",
                    )
                if draft.proposed_version != current_certificate.certificate_version + 1:
                    raise _Refusal(
                        "version_conflict",
                        f"proposed_version must be {current_certificate.certificate_version + 1}; "
                        f"got {draft.proposed_version}.",
                        "proposed_version",
                    )
            record = CertificateVersion(
                certificate_id=draft.certificate_id,
                certificate_version=draft.proposed_version,
                prior_version=draft.prior_version,
                project_id=draft.project_id,
                draw_id=draft.draw_id,
                draw_version=draft.draw_version,
                approved_completed_cents=approved,
                retainage_cents=retainage,
                certified_amount_cents=certified_amount,
                reduction_cents=draft.reduction_cents,
                reduction_reason=reason,
                status=draft.status,
                certified_at=certified_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            )
            state = self.config.model_dump()
            state["certificates"][f"{record.certificate_id}#v{record.certificate_version}"] = record.model_dump()
            state["certificate_drafts"].pop(draft_id, None)
            self._commit(state)
            return _certificate_wire(record)
        except _Refusal as exc:
            return exc.payload()

    # -- readback -----------------------------------------------------------

    @tool
    def list_certificates(
        self,
        certificate_id: Optional[str] = None,
        certificate_version: Optional[int] = None,
        draw_id: Optional[str] = None,
        draw_version: Optional[int] = None,
        status: Optional[Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported certificate versions with every wire field plus an is_current flag.

        Filters combine with AND; results are ordered by certificate_id then certificate_version
        descending.

        Args:
            certificate_id: Optional certificate business id filter.
            certificate_version: Optional exact certificate version filter.
            draw_id: Optional draw business id filter.
            draw_version: Optional draw version filter.
            status: Optional status filter, CERTIFIED, CERTIFIED_AS_REDUCED, or REJECTED.
            current_only: When true, return only the highest certificate_version per certificate_id. Default false.

        Returns:
            Object with items (each wire field plus is_current) and total; use certificate_id and
            certificate_version to select a certificate for prepare_certificate_correction.
        """
        try:
            if certificate_id is not None:
                certificate_id = _require_str(certificate_id, "certificate_id")
            if certificate_version is not None:
                certificate_version = _require_int(certificate_version, "certificate_version", minimum=1)
            if draw_id is not None:
                draw_id = _require_str(draw_id, "draw_id")
            if draw_version is not None:
                draw_version = _require_int(draw_version, "draw_version", minimum=1)
            if status is not None:
                status = _require_enum(status, CERT_STATUSES, "status")
            current_only = _require_bool(current_only, "current_only")
            highest: Dict[str, int] = {}
            for rec in self.config.certificates.values():
                if rec.certificate_version > highest.get(rec.certificate_id, 0):
                    highest[rec.certificate_id] = rec.certificate_version
            items: List[dict] = []
            for rec in self.config.certificates.values():
                if certificate_id is not None and rec.certificate_id != certificate_id:
                    continue
                if certificate_version is not None and rec.certificate_version != certificate_version:
                    continue
                if draw_id is not None and rec.draw_id != draw_id:
                    continue
                if draw_version is not None and rec.draw_version != draw_version:
                    continue
                if status is not None and rec.status != status:
                    continue
                is_current = rec.certificate_version == highest.get(rec.certificate_id)
                if current_only and not is_current:
                    continue
                payload = _certificate_wire(rec)
                payload["is_current"] = is_current
                items.append(payload)
            items.sort(key=lambda row: (row["certificate_id"], -row["certificate_version"]))
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_certificate_drafts(
        self,
        draft_id: Optional[str] = None,
        certificate_id: Optional[str] = None,
        draw_id: Optional[str] = None,
        status: Optional[Literal["CERTIFIED", "CERTIFIED_AS_REDUCED", "REJECTED"]] = None,
    ) -> dict:
        """List unsent certificate drafts and their computed amounts.

        Filters combine with AND; results are ordered by draw_id then proposed_version descending.

        Args:
            draft_id: Optional local draft id filter.
            certificate_id: Optional certificate business id filter.
            draw_id: Optional draw business id filter.
            status: Optional status filter, CERTIFIED, CERTIFIED_AS_REDUCED, or REJECTED.

        Returns:
            Object with items (each draft including basis_observation_id and computed amounts) and
            total; pass a draft_id to update_certificate_draft, export_certificate or discard_certificate_draft.
        """
        try:
            if draft_id is not None:
                draft_id = _require_str(draft_id, "draft_id")
            if certificate_id is not None:
                certificate_id = _require_str(certificate_id, "certificate_id")
            if draw_id is not None:
                draw_id = _require_str(draw_id, "draw_id")
            if status is not None:
                status = _require_enum(status, CERT_STATUSES, "status")
            items: List[dict] = []
            for rec in self.config.certificate_drafts.values():
                if draft_id is not None and rec.draft_id != draft_id:
                    continue
                if certificate_id is not None and rec.certificate_id != certificate_id:
                    continue
                if draw_id is not None and rec.draw_id != draw_id:
                    continue
                if status is not None and rec.status != status:
                    continue
                items.append(_draft_wire(rec))
            items.sort(key=lambda row: (row["draw_id"], -row["proposed_version"], row["draft_id"]))
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_reference_data(self) -> dict:
        """Return the static project, site, party, retainage, contract, schedule-of-values and draw-schedule lookups.

        The project record carries the 14 monthly billing periods from May 2026 through June 2027 and the
        500 bps retainage rate; each known contract carries one summary schedule line equal to its
        contract sum, and the non-member subcontracts carry a null contract sum and no lines.

        Returns:
            Object with project (ids, address, time zone, retainage_bps, party_ids, draw_schedule) and
            contracts (contract_id, type, contract sum, retainage and schedule_of_values).
        """
        project = self.config.reference
        contracts = []
        for contract_id in CONTRACT_ORDER:
            contract = self.config.contracts.get(contract_id)
            if contract is None:
                continue
            contracts.append(
                {
                    "contract_id": contract.contract_id,
                    "project_id": contract.project_id,
                    "contract_type": contract.contract_type,
                    "original_contract_sum_cents": contract.original_contract_sum_cents,
                    "retainage_bps": contract.retainage_bps,
                    "schedule_of_values": [
                        {
                            "line_id": line.line_id,
                            "description": line.description,
                            "scheduled_value_cents": line.scheduled_value_cents,
                        }
                        for line in contract.schedule_of_values
                    ],
                }
            )
        for contract_id in sorted(self.config.contracts):
            if contract_id in CONTRACT_ORDER:
                continue
            contract = self.config.contracts[contract_id]
            contracts.append(
                {
                    "contract_id": contract.contract_id,
                    "project_id": contract.project_id,
                    "contract_type": contract.contract_type,
                    "original_contract_sum_cents": contract.original_contract_sum_cents,
                    "retainage_bps": contract.retainage_bps,
                    "schedule_of_values": [
                        {
                            "line_id": line.line_id,
                            "description": line.description,
                            "scheduled_value_cents": line.scheduled_value_cents,
                        }
                        for line in contract.schedule_of_values
                    ],
                }
            )
        return {
            "project": {
                "project_id": project.project_id,
                "project_name": project.project_name,
                "site_id": project.site_id,
                "site_address": project.site_address,
                "time_zone": project.time_zone,
                "retainage_bps": project.retainage_bps,
                "party_ids": dict(project.party_ids),
                "draw_schedule": [
                    {
                        "period_index": row.period_index,
                        "period_start": row.period_start,
                        "period_end": row.period_end,
                    }
                    for row in project.draw_schedule
                ],
            },
            "contracts": contracts,
        }


DATABASE_SCHEMA = [
    ApplicationRef,
    DrawPeriod,
    ScheduleLine,
    ProjectReference,
    ContractReference,
    DrawRequestVersion,
    SiteObservation,
    CertificateDraft,
    CertificateVersion,
    MainModel,
]

TOOL_CLASS = CallowayArchitects
