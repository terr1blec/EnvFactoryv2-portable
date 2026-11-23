"""Ridge Mechanical Inc (SUB-001) project-accountant workspace for the Harborview redevelopment.

The member drafts and version-controls monthly subcontractor pay applications for subcontract
SC-2026-017, exports them to Lakeside Builders, imports remittance advices, and signs and exports
unconditional lien waivers to Beacon Title only after a current PAID advice.
"""

import calendar
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


PROJECT_ID = "HRB-2026"
CONTRACT_ID = "SC-2026-017"
SUBCONTRACTOR_ID = "SUB-001"
TIME_ZONE = "America/Chicago"


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_utc(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO 8601 UTC string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(None):
        raise ValueError("timestamp must be an ISO 8601 UTC instant")
    return parsed.astimezone(timezone.utc)


def _format_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"error": code, "message": message}
    if field is not None:
        payload["field"] = field
    return payload


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------


class LineCompletion(BaseModel):
    item_no: int = Field(default=1, ge=1, description="Schedule-of-values item number.")
    completed_cents: int = Field(
        default=0, ge=0, description="Cumulative completed value for the line in integer USD cents."
    )


class ScheduleOfValuesLine(BaseModel):
    item_no: int = Field(default=1, ge=1, description="Schedule-of-values item number.")
    description: str = Field(default="", description="Scope description of the line item.")
    scheduled_value_cents: int = Field(
        default=0, ge=0, description="Scheduled value of the line in integer USD cents."
    )


def _default_schedule_of_values() -> List[ScheduleOfValuesLine]:
    return [
        ScheduleOfValuesLine(item_no=1, description="Chilled/hot water piping", scheduled_value_cents=150000000),
        ScheduleOfValuesLine(item_no=2, description="Air handling units and RTUs", scheduled_value_cents=145000000),
        ScheduleOfValuesLine(item_no=3, description="Ductwork and terminal devices", scheduled_value_cents=110000000),
        ScheduleOfValuesLine(item_no=4, description="Building automation controls", scheduled_value_cents=55000000),
        ScheduleOfValuesLine(
            item_no=5, description="Testing, adjusting and commissioning", scheduled_value_cents=25000000
        ),
    ]


class Subcontract(BaseModel):
    contract_id: str = Field(default=CONTRACT_ID, description="Subcontract identifier SC-2026-017.")
    project_id: str = Field(default=PROJECT_ID, description="Project HRB-2026 Harborview.")
    subcontractor_id: str = Field(default=SUBCONTRACTOR_ID, description="Ridge Mechanical Inc, SUB-001.")
    contract_sum_cents: int = Field(
        default=485000000, ge=0, description="Contract sum in integer USD cents; completed value may not exceed it."
    )
    retainage_bps: int = Field(
        default=500,
        ge=0,
        description="Retainage held per schedule-of-values line in basis points; 500 means 5.00 percent.",
    )
    schedule_of_values: List[ScheduleOfValuesLine] = Field(
        default_factory=_default_schedule_of_values,
        description="Schedule-of-values rows; the scheduled values sum to contract_sum_cents.",
    )


class PayApplicationDraft(BaseModel):
    application_id: str = Field(default="", description="Business identifier scoped by contract_id.")
    proposed_version: int = Field(default=1, ge=1, description="Version this draft becomes when exported.")
    prior_version: Optional[int] = Field(
        default=None, description="Null for proposed_version 1; otherwise the preceding exported version."
    )
    project_id: str = Field(default=PROJECT_ID, description="Project identifier HRB-2026.")
    contract_id: str = Field(default=CONTRACT_ID, description="Subcontract identifier SC-2026-017.")
    subcontractor_id: str = Field(default=SUBCONTRACTOR_ID, description="Subcontractor identifier SUB-001.")
    billing_period_start: str = Field(default="2026-06-01", description="First day of the billing month, YYYY-MM-DD.")
    billing_period_end: str = Field(default="2026-06-30", description="Last day of the billing month, YYYY-MM-DD.")
    completed_to_date_cents: int = Field(default=0, ge=0, description="Cumulative completed and stored value.")
    retainage_to_date_cents: int = Field(default=0, ge=0, description="Retainage held on the completed value.")
    previously_paid_cents: int = Field(default=0, ge=0, description="Sum of current submitted earlier applications.")
    current_payment_due_cents: int = Field(default=0, ge=0, description="Completed less retainage less prior submitted.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(default="SUBMITTED", description="SUBMITTED or WITHDRAWN.")
    line_completions: List[LineCompletion] = Field(
        default_factory=list, description="Local-only cumulative completion per schedule-of-values line."
    )


class PayApplicationVersion(BaseModel):
    application_id: str = Field(default="", description="Business identifier scoped by contract_id.")
    application_version: int = Field(default=1, ge=1, description="Integer version starting at 1.")
    prior_version: Optional[int] = Field(
        default=None, description="Null at version 1; otherwise the immediately preceding version."
    )
    project_id: str = Field(default=PROJECT_ID, description="Project identifier HRB-2026.")
    contract_id: str = Field(default=CONTRACT_ID, description="Subcontract identifier SC-2026-017.")
    subcontractor_id: str = Field(default=SUBCONTRACTOR_ID, description="Subcontractor identifier SUB-001.")
    billing_period_start: str = Field(default="2026-06-01", description="First day of the billing month, YYYY-MM-DD.")
    billing_period_end: str = Field(default="2026-06-30", description="Last day of the billing month, YYYY-MM-DD.")
    completed_to_date_cents: int = Field(default=0, ge=0, description="Cumulative completed and stored value.")
    retainage_to_date_cents: int = Field(default=0, ge=0, description="Retainage held on the completed value.")
    previously_paid_cents: int = Field(default=0, ge=0, description="Prior submitted amount from earlier periods.")
    current_payment_due_cents: int = Field(default=0, ge=0, description="Net payable after retainage and priors.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(default="SUBMITTED", description="SUBMITTED or WITHDRAWN.")
    submitted_at: str = Field(default="2026-06-30T21:45:00Z", description="ISO 8601 UTC export instant.")
    line_completions: List[LineCompletion] = Field(
        default_factory=list, description="Local-only cumulative completion per schedule-of-values line."
    )


class RemittanceAdvice(BaseModel):
    remittance_id: str = Field(default="", description="Remittance-advice identifier scoped by project_id.")
    remittance_version: int = Field(default=1, ge=1, description="Integer version starting at 1.")
    prior_version: Optional[int] = Field(
        default=None, description="Null at version 1; otherwise the immediately preceding version."
    )
    project_id: str = Field(default=PROJECT_ID, description="Project identifier HRB-2026.")
    contract_id: str = Field(default=CONTRACT_ID, description="Subcontract identifier SC-2026-017.")
    application_id: str = Field(default="", description="Pay application paid by this advice, as received.")
    application_version: int = Field(default=1, ge=1, description="Pay-application version paid, as received.")
    draw_id: str = Field(default="", description="Draw identifier supplied by the producer, stored as received.")
    draw_version: int = Field(default=1, ge=1, description="Draw version supplied by the producer, stored as received.")
    amount_paid_cents: int = Field(default=0, ge=0, description="Amount paid in integer USD cents.")
    payment_reference: str = Field(default="", description="Opaque payment identifier supplied by the producer.")
    status: Literal["PAID", "VOID"] = Field(default="PAID", description="PAID or VOID.")
    paid_at: str = Field(default="", description="ISO 8601 UTC payment instant supplied by the producer.")
    variance_cents: Optional[int] = Field(
        default=None,
        description="Local-only difference between the paid amount and the cited exported application's amount due.",
    )


class LienWaiverDraft(BaseModel):
    waiver_id: str = Field(default="", description="Lien-waiver identifier scoped by project_id.")
    proposed_version: int = Field(default=1, ge=1, description="Version this draft becomes when exported.")
    prior_version: Optional[int] = Field(
        default=None, description="Null for proposed_version 1; otherwise the preceding exported version."
    )
    project_id: str = Field(default=PROJECT_ID, description="Project identifier HRB-2026.")
    contract_id: str = Field(default=CONTRACT_ID, description="Subcontract identifier SC-2026-017.")
    application_id: str = Field(default="", description="Paid pay application covered by the waiver.")
    application_version: int = Field(default=1, ge=1, description="Paid pay-application version covered.")
    waiver_type: Literal["UNCONDITIONAL"] = Field(default="UNCONDITIONAL", description="Always UNCONDITIONAL.")
    through_date: str = Field(default="2026-06-30", description="Work period covered through, YYYY-MM-DD.")
    amount_cents: int = Field(default=0, ge=0, description="Paid amount released in integer USD cents.")
    status: Literal["EFFECTIVE", "VOID"] = Field(default="EFFECTIVE", description="EFFECTIVE or VOID.")
    signed_at: str = Field(default="", description="ISO 8601 UTC signing instant.")
    basis_remittance_id: Optional[str] = Field(
        default=None, description="Local-only audit link to the supporting remittance_id."
    )
    basis_remittance_version: Optional[int] = Field(
        default=None, description="Local-only audit link to the supporting remittance_version."
    )


class LienWaiverVersion(BaseModel):
    waiver_id: str = Field(default="", description="Lien-waiver identifier scoped by project_id.")
    waiver_version: int = Field(default=1, ge=1, description="Integer version starting at 1.")
    prior_version: Optional[int] = Field(
        default=None, description="Null at version 1; otherwise the immediately preceding version."
    )
    project_id: str = Field(default=PROJECT_ID, description="Project identifier HRB-2026.")
    contract_id: str = Field(default=CONTRACT_ID, description="Subcontract identifier SC-2026-017.")
    application_id: str = Field(default="", description="Paid pay application covered by the waiver.")
    application_version: int = Field(default=1, ge=1, description="Paid pay-application version covered.")
    waiver_type: Literal["UNCONDITIONAL"] = Field(default="UNCONDITIONAL", description="Always UNCONDITIONAL.")
    through_date: str = Field(default="2026-06-30", description="Work period covered through, YYYY-MM-DD.")
    amount_cents: int = Field(default=0, ge=0, description="Paid amount released in integer USD cents.")
    status: Literal["EFFECTIVE", "VOID"] = Field(default="EFFECTIVE", description="EFFECTIVE or VOID.")
    signed_at: str = Field(default="", description="ISO 8601 UTC signing instant.")
    basis_remittance_id: Optional[str] = Field(
        default=None, description="Local-only audit link to the supporting remittance_id."
    )
    basis_remittance_version: Optional[int] = Field(
        default=None, description="Local-only audit link to the supporting remittance_version."
    )


def _default_pay_applications() -> Dict[str, PayApplicationVersion]:
    opening = PayApplicationVersion(
        application_id="PA-2026-001",
        application_version=1,
        prior_version=None,
        project_id=PROJECT_ID,
        contract_id=CONTRACT_ID,
        subcontractor_id=SUBCONTRACTOR_ID,
        billing_period_start="2026-06-01",
        billing_period_end="2026-06-30",
        completed_to_date_cents=187450000,
        retainage_to_date_cents=9372500,
        previously_paid_cents=0,
        current_payment_due_cents=178077500,
        status="SUBMITTED",
        submitted_at="2026-06-30T21:45:00Z",
        line_completions=[
            LineCompletion(item_no=1, completed_cents=60000000),
            LineCompletion(item_no=2, completed_cents=55000000),
            LineCompletion(item_no=3, completed_cents=45000000),
            LineCompletion(item_no=4, completed_cents=17450000),
            LineCompletion(item_no=5, completed_cents=10000000),
        ],
    )
    return {"PA-2026-001:v1": opening}


class RidgeMechanicalState(BaseModel):
    current_time: str = Field(
        default="2026-07-01T14:00:00Z",
        description="Shared workspace clock; ISO 8601 UTC. Tools read it, the runtime advances it.",
    )
    project_id: str = Field(default=PROJECT_ID, description="Project identifier HRB-2026 Harborview.")
    time_zone: str = Field(
        default=TIME_ZONE,
        description="IANA time zone used to evaluate billing periods and the 5:00 p.m. pay-application deadline.",
    )
    subcontract: Subcontract = Field(
        default_factory=Subcontract, description="Seeded subcontract SC-2026-017 and its schedule of values."
    )
    pay_applications: Dict[str, PayApplicationVersion] = Field(
        default_factory=_default_pay_applications,
        description="Exported pay-application wire versions keyed by '<application_id>:v<version>'.",
    )
    pay_application_drafts: Dict[str, PayApplicationDraft] = Field(
        default_factory=dict, description="Unsent pay-application drafts keyed by application_id."
    )
    remittance_advices: Dict[str, RemittanceAdvice] = Field(
        default_factory=dict,
        description="Received remittance-advice wire versions keyed by '<remittance_id>:v<version>'.",
    )
    lien_waiver_drafts: Dict[str, LienWaiverDraft] = Field(
        default_factory=dict, description="Unsent lien-waiver drafts keyed by waiver_id."
    )
    lien_waivers: Dict[str, LienWaiverVersion] = Field(
        default_factory=dict,
        description="Exported lien-waiver wire versions keyed by '<waiver_id>:v<version>'.",
    )


DATABASE_SCHEMA = [
    LineCompletion,
    ScheduleOfValuesLine,
    Subcontract,
    PayApplicationDraft,
    PayApplicationVersion,
    RemittanceAdvice,
    LienWaiverDraft,
    LienWaiverVersion,
    RidgeMechanicalState,
]


AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/subcontract",
        "/pay_applications",
        "/pay_application_drafts",
        "/remittance_advices",
        "/lien_waiver_drafts",
        "/lien_waivers",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/subcontract/contract_id",
        "/subcontract/project_id",
        "/subcontract/subcontractor_id",
        "/subcontract/contract_sum_cents",
        "/subcontract/retainage_bps",
    ],
    "collections": {
        "/pay_application_drafts": {"key": "application_id"},
        "/lien_waiver_drafts": {"key": "waiver_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance writes to Ridge Mechanical's state without mutating the inputs."""
    subcontract = after.get("subcontract") or {}
    schedule = subcontract.get("schedule_of_values") or []
    contract_sum = int(subcontract.get("contract_sum_cents") or 0)
    retainage_bps = int(subcontract.get("retainage_bps") or 0)
    scheduled_total = sum(int(line.get("scheduled_value_cents") or 0) for line in schedule)
    if scheduled_total != contract_sum:
        raise ValueError(
            "subcontract.schedule_of_values scheduled values must sum to contract_sum_cents "
            f"({contract_sum}); the supplied lines sum to {scheduled_total}."
        )

    applications = after.get("pay_applications") or {}
    application_groups: Dict[str, List[dict]] = {}
    application_index: Dict[Tuple[str, int], dict] = {}
    for row in applications.values():
        application_groups.setdefault(row.get("application_id"), []).append(row)
        application_index[(row.get("application_id"), row.get("application_version"))] = row

    for application_id in sorted(application_groups, key=lambda value: str(value)):
        rows = sorted(application_groups[application_id], key=lambda row: row.get("application_version") or 0)
        for position, row in enumerate(rows, start=1):
            version = row.get("application_version")
            if version != position:
                raise ValueError(
                    f"pay_applications {application_id} versions must run 1..n without gaps; "
                    f"found version {version} where version {position} was expected."
                )
            expected_prior = None if version == 1 else version - 1
            if row.get("prior_version") != expected_prior:
                raise ValueError(
                    f"pay_applications {application_id} v{version} prior_version must be {expected_prior}, "
                    f"got {row.get('prior_version')}."
                )
            completions = {
                int(line.get("item_no")): int(line.get("completed_cents") or 0)
                for line in (row.get("line_completions") or [])
            }
            completed = sum(completions.values())
            if completed != row.get("completed_to_date_cents"):
                raise ValueError(
                    f"pay_applications {application_id} v{version} line_completions sum to {completed} but "
                    f"completed_to_date_cents is {row.get('completed_to_date_cents')}."
                )
            if completed > contract_sum:
                raise ValueError(
                    f"pay_applications {application_id} v{version} completed_to_date_cents {completed} exceeds "
                    f"contract_sum_cents {contract_sum}."
                )
            retainage = 0
            for line in schedule:
                value = completions.get(int(line.get("item_no")), 0)
                retainage += (value * retainage_bps + 5000) // 10000
            if retainage != row.get("retainage_to_date_cents"):
                raise ValueError(
                    f"pay_applications {application_id} v{version} retainage_to_date_cents must be {retainage} "
                    f"(per-line half-up retainage), got {row.get('retainage_to_date_cents')}."
                )
            expected_due = completed - retainage - int(row.get("previously_paid_cents") or 0)
            if expected_due != row.get("current_payment_due_cents"):
                raise ValueError(
                    f"pay_applications {application_id} v{version} current_payment_due_cents must be "
                    f"{expected_due} = {completed} - {retainage} - {row.get('previously_paid_cents')}, "
                    f"got {row.get('current_payment_due_cents')}."
                )
            if row.get("status") == "WITHDRAWN" and position != len(rows):
                raise ValueError(
                    f"pay_applications {application_id} v{version} is WITHDRAWN but a later version exists; "
                    "WITHDRAWN is terminal for the application_id."
                )

    waivers = after.get("lien_waivers") or {}
    waiver_groups: Dict[str, List[dict]] = {}
    for row in waivers.values():
        waiver_groups.setdefault(row.get("waiver_id"), []).append(row)
    for waiver_id in sorted(waiver_groups, key=lambda value: str(value)):
        rows = sorted(waiver_groups[waiver_id], key=lambda row: row.get("waiver_version") or 0)
        for position, row in enumerate(rows, start=1):
            version = row.get("waiver_version")
            if version != position:
                raise ValueError(
                    f"lien_waivers {waiver_id} versions must run 1..n without gaps; found version {version} "
                    f"where version {position} was expected."
                )
            expected_prior = None if version == 1 else version - 1
            if row.get("prior_version") != expected_prior:
                raise ValueError(
                    f"lien_waivers {waiver_id} v{version} prior_version must be {expected_prior}, "
                    f"got {row.get('prior_version')}."
                )
            if row.get("waiver_type") != "UNCONDITIONAL":
                raise ValueError(
                    f"lien_waivers {waiver_id} v{version} waiver_type must be UNCONDITIONAL, "
                    f"got {row.get('waiver_type')}."
                )
            if row.get("contract_id") != subcontract.get("contract_id"):
                raise ValueError(
                    f"lien_waivers {waiver_id} v{version} contract_id must be "
                    f"{subcontract.get('contract_id')}, got {row.get('contract_id')}."
                )
            cited = application_index.get((row.get("application_id"), row.get("application_version")))
            if cited is None:
                raise ValueError(
                    f"lien_waivers {waiver_id} v{version} cites pay application {row.get('application_id')} "
                    f"v{row.get('application_version')}, which is not among the exported pay-application versions."
                )
            if row.get("through_date") != cited.get("billing_period_end"):
                raise ValueError(
                    f"lien_waivers {waiver_id} v{version} through_date must equal the cited application's "
                    f"billing_period_end {cited.get('billing_period_end')}, got {row.get('through_date')}."
                )
            if row.get("status") == "VOID" and position != len(rows):
                raise ValueError(
                    f"lien_waivers {waiver_id} v{version} is VOID but a later version exists; VOID is terminal "
                    "for the waiver_id."
                )

    # Received remittance wires may arrive out of version order (the highest version received is
    # current regardless of arrival order), so gaps in the received version sequence are legal; only
    # each version's own declared predecessor and version uniqueness are checked here.
    remittances = after.get("remittance_advices") or {}
    remittance_groups: Dict[str, List[dict]] = {}
    for row in remittances.values():
        remittance_groups.setdefault(row.get("remittance_id"), []).append(row)
    for remittance_id in sorted(remittance_groups, key=lambda value: str(value)):
        rows = sorted(remittance_groups[remittance_id], key=lambda row: row.get("remittance_version") or 0)
        seen_versions = [row.get("remittance_version") for row in rows]
        if len(seen_versions) != len(set(seen_versions)):
            raise ValueError(
                f"remittance_advices {remittance_id} holds more than one record for the same remittance_version; "
                f"received versions are {seen_versions}."
            )
        for row in rows:
            version = row.get("remittance_version")
            if not _is_int(version) or version < 1:
                raise ValueError(
                    f"remittance_advices {remittance_id} remittance_version must be an integer >= 1, "
                    f"got {version}."
                )
            expected_prior = None if version == 1 else version - 1
            if row.get("prior_version") != expected_prior:
                raise ValueError(
                    f"remittance_advices {remittance_id} v{version} prior_version must be {expected_prior}, "
                    f"got {row.get('prior_version')}."
                )

    for key, draft in (after.get("pay_application_drafts") or {}).items():
        if key != draft.get("application_id"):
            raise ValueError(
                f"pay_application_drafts key {key} must equal its application_id {draft.get('application_id')}."
            )
        rows = sorted(application_groups.get(key, []), key=lambda row: row.get("application_version") or 0)
        expected_version = (rows[-1].get("application_version") + 1) if rows else 1
        if draft.get("proposed_version") != expected_version:
            raise ValueError(
                f"pay_application_drafts {key} proposed_version must be {expected_version}, "
                f"got {draft.get('proposed_version')}."
            )
        expected_prior = None if expected_version == 1 else expected_version - 1
        if draft.get("prior_version") != expected_prior:
            raise ValueError(
                f"pay_application_drafts {key} prior_version must be {expected_prior}, "
                f"got {draft.get('prior_version')}."
            )

    for key, draft in (after.get("lien_waiver_drafts") or {}).items():
        if key != draft.get("waiver_id"):
            raise ValueError(f"lien_waiver_drafts key {key} must equal its waiver_id {draft.get('waiver_id')}.")
        rows = sorted(waiver_groups.get(key, []), key=lambda row: row.get("waiver_version") or 0)
        expected_version = (rows[-1].get("waiver_version") + 1) if rows else 1
        if draft.get("proposed_version") != expected_version:
            raise ValueError(
                f"lien_waiver_drafts {key} proposed_version must be {expected_version}, "
                f"got {draft.get('proposed_version')}."
            )
        expected_prior = None if expected_version == 1 else expected_version - 1
        if draft.get("prior_version") != expected_prior:
            raise ValueError(
                f"lien_waiver_drafts {key} prior_version must be {expected_prior}, "
                f"got {draft.get('prior_version')}."
            )

    if mode != "seed":
        for pointer in ("pay_applications", "lien_waivers", "remittance_advices"):
            old = before.get(pointer) or {}
            new = after.get(pointer) or {}
            for key, row in old.items():
                if new.get(key) != row:
                    raise ValueError(
                        f"{pointer}[{key}] is an immutable committed record and cannot be changed or removed."
                    )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class RidgeMechanical:
    """Ridge Mechanical Inc's project-accountant workspace for Harborview project HRB-2026."""

    def __init__(self, config: dict):
        self.config = RidgeMechanicalState(**config)

    # -- internal helpers ---------------------------------------------------

    def _install(self, candidate: RidgeMechanicalState) -> None:
        self.config = RidgeMechanicalState(**candidate.model_dump())

    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time)

    def _now_iso(self) -> str:
        return _format_utc(self._now())

    def _deadline(self, period_end: str) -> datetime:
        local = datetime.fromisoformat(period_end).replace(hour=17, minute=0, second=0, microsecond=0)
        return local.replace(tzinfo=ZoneInfo(self.config.time_zone)).astimezone(timezone.utc)

    def _app_groups(self) -> Dict[str, List[PayApplicationVersion]]:
        groups: Dict[str, List[PayApplicationVersion]] = {}
        for key in sorted(self.config.pay_applications):
            row = self.config.pay_applications[key]
            groups.setdefault(row.application_id, []).append(row)
        for rows in groups.values():
            rows.sort(key=lambda row: row.application_version)
        return groups

    def _waiver_groups(self) -> Dict[str, List[LienWaiverVersion]]:
        groups: Dict[str, List[LienWaiverVersion]] = {}
        for key in sorted(self.config.lien_waivers):
            row = self.config.lien_waivers[key]
            groups.setdefault(row.waiver_id, []).append(row)
        for rows in groups.values():
            rows.sort(key=lambda row: row.waiver_version)
        return groups

    def _remittance_groups(self) -> Dict[str, List[RemittanceAdvice]]:
        groups: Dict[str, List[RemittanceAdvice]] = {}
        for key in sorted(self.config.remittance_advices):
            row = self.config.remittance_advices[key]
            groups.setdefault(row.remittance_id, []).append(row)
        for rows in groups.values():
            rows.sort(key=lambda row: row.remittance_version)
        return groups

    def _current_advices(self) -> List[RemittanceAdvice]:
        groups = self._remittance_groups()
        return [groups[remittance_id][-1] for remittance_id in sorted(groups)]

    def _previously_paid(self, period_start: str, exclude_application_id: Optional[str]) -> int:
        contract_id = self.config.subcontract.contract_id
        start = _parse_date(period_start)
        total = 0
        for application_id, rows in self._app_groups().items():
            if application_id == exclude_application_id:
                continue
            current = rows[-1]
            if current.status != "SUBMITTED" or current.contract_id != contract_id:
                continue
            if _parse_date(current.billing_period_start) < start:
                total += current.current_payment_due_cents
        return total

    def _compute_amounts(
        self, completions: Dict[int, int], period_start: str, exclude_application_id: Optional[str]
    ) -> Dict[str, int]:
        subcontract = self.config.subcontract
        completed = 0
        retainage = 0
        for line in subcontract.schedule_of_values:
            value = completions.get(line.item_no, 0)
            completed += value
            retainage += (value * subcontract.retainage_bps + 5000) // 10000
        previously_paid = self._previously_paid(period_start, exclude_application_id)
        return {
            "completed_to_date_cents": completed,
            "retainage_to_date_cents": retainage,
            "previously_paid_cents": previously_paid,
            "current_payment_due_cents": completed - retainage - previously_paid,
        }

    def _parse_lines(self, line_completions) -> Tuple[Optional[Dict[int, int]], Optional[dict]]:
        if not isinstance(line_completions, list):
            return None, _error(
                "invalid_argument",
                "line_completions must be an array of {item_no, completed_cents} objects.",
                "line_completions",
            )
        allowed = {line.item_no: line.scheduled_value_cents for line in self.config.subcontract.schedule_of_values}
        parsed: Dict[int, int] = {}
        for index, row in enumerate(line_completions):
            if not isinstance(row, dict):
                return None, _error(
                    "invalid_argument",
                    f"line_completions[{index}] must be an object with item_no and completed_cents.",
                    "line_completions",
                )
            item_no = row.get("item_no")
            completed = row.get("completed_cents")
            if not _is_int(item_no) or item_no not in allowed:
                return None, _error(
                    "invalid_argument",
                    f"line_completions[{index}].item_no must be one of {sorted(allowed)}.",
                    "line_completions",
                )
            if not _is_int(completed):
                return None, _error(
                    "invalid_argument",
                    f"line_completions[{index}].completed_cents must be an integer number of USD cents.",
                    "line_completions",
                )
            if completed < 0 or completed > allowed[item_no]:
                return None, _error(
                    "invalid_argument",
                    f"line_completions[{index}].completed_cents must be between 0 and {allowed[item_no]} "
                    f"for item_no {item_no}.",
                    "line_completions",
                )
            if item_no in parsed:
                return None, _error(
                    "invalid_argument",
                    f"line_completions names item_no {item_no} more than once.",
                    "line_completions",
                )
            parsed[item_no] = completed
        return parsed, None

    def _validate_period(self, period_start, period_end) -> Optional[dict]:
        if not isinstance(period_start, str) or not isinstance(period_end, str):
            return _error(
                "invalid_date",
                "billing_period_start and billing_period_end must be YYYY-MM-DD dates.",
                "billing_period_start",
            )
        try:
            start = _parse_date(period_start)
            end = _parse_date(period_end)
        except ValueError:
            return _error(
                "invalid_date",
                f"Billing period {period_start} to {period_end} is not a valid YYYY-MM-DD date range.",
                "billing_period_start",
            )
        if start.day != 1:
            return _error(
                "invalid_period",
                f"billing_period_start {period_start} must be the first day of a calendar month.",
                "billing_period_start",
            )
        if start.year != end.year or start.month != end.month:
            return _error(
                "invalid_period",
                f"billing_period_start {period_start} and billing_period_end {period_end} must be in the same "
                "calendar month.",
                "billing_period_end",
            )
        last_day = calendar.monthrange(start.year, start.month)[1]
        if end.day != last_day:
            return _error(
                "invalid_period",
                f"billing_period_end must be the last day of the billing month ({last_day}), got {period_end}.",
                "billing_period_end",
            )
        return None

    def _draft_summary(self, draft: PayApplicationDraft) -> dict:
        return {
            "application_id": draft.application_id,
            "proposed_version": draft.proposed_version,
            "prior_version": draft.prior_version,
            "project_id": draft.project_id,
            "contract_id": draft.contract_id,
            "subcontractor_id": draft.subcontractor_id,
            "billing_period_start": draft.billing_period_start,
            "billing_period_end": draft.billing_period_end,
            "completed_to_date_cents": draft.completed_to_date_cents,
            "retainage_to_date_cents": draft.retainage_to_date_cents,
            "previously_paid_cents": draft.previously_paid_cents,
            "current_payment_due_cents": draft.current_payment_due_cents,
            "status": draft.status,
        }

    def _wire_application(self, row: PayApplicationVersion) -> dict:
        return {
            "application_id": row.application_id,
            "application_version": row.application_version,
            "prior_version": row.prior_version,
            "project_id": row.project_id,
            "contract_id": row.contract_id,
            "subcontractor_id": row.subcontractor_id,
            "billing_period_start": row.billing_period_start,
            "billing_period_end": row.billing_period_end,
            "completed_to_date_cents": row.completed_to_date_cents,
            "retainage_to_date_cents": row.retainage_to_date_cents,
            "previously_paid_cents": row.previously_paid_cents,
            "current_payment_due_cents": row.current_payment_due_cents,
            "status": row.status,
            "submitted_at": row.submitted_at,
        }

    def _wire_waiver(self, row: LienWaiverVersion) -> dict:
        return {
            "waiver_id": row.waiver_id,
            "waiver_version": row.waiver_version,
            "prior_version": row.prior_version,
            "project_id": row.project_id,
            "contract_id": row.contract_id,
            "application_id": row.application_id,
            "application_version": row.application_version,
            "waiver_type": row.waiver_type,
            "through_date": row.through_date,
            "amount_cents": row.amount_cents,
            "status": row.status,
            "signed_at": row.signed_at,
        }

    def _wire_remittance(self, row: RemittanceAdvice) -> dict:
        return {
            "remittance_id": row.remittance_id,
            "remittance_version": row.remittance_version,
            "prior_version": row.prior_version,
            "project_id": row.project_id,
            "contract_id": row.contract_id,
            "application_id": row.application_id,
            "application_version": row.application_version,
            "draw_id": row.draw_id,
            "draw_version": row.draw_version,
            "amount_paid_cents": row.amount_paid_cents,
            "payment_reference": row.payment_reference,
            "status": row.status,
            "paid_at": row.paid_at,
        }

    def _waiver_draft_summary(self, draft: LienWaiverDraft) -> dict:
        return {
            "waiver_id": draft.waiver_id,
            "proposed_version": draft.proposed_version,
            "prior_version": draft.prior_version,
            "project_id": draft.project_id,
            "contract_id": draft.contract_id,
            "application_id": draft.application_id,
            "application_version": draft.application_version,
            "waiver_type": draft.waiver_type,
            "through_date": draft.through_date,
            "amount_cents": draft.amount_cents,
            "status": draft.status,
            "signed_at": draft.signed_at,
            "basis_remittance_id": draft.basis_remittance_id,
            "basis_remittance_version": draft.basis_remittance_version,
        }

    def _select_paid_advice(
        self, application_id: str, application_version: int
    ) -> Tuple[Optional[RemittanceAdvice], Optional[str]]:
        matching = [
            advice
            for advice in self._current_advices()
            if advice.application_id == application_id and advice.application_version == application_version
        ]
        paid = [advice for advice in matching if advice.status == "PAID" and advice.amount_paid_cents > 0]
        if paid:
            paid.sort(key=lambda advice: (_parse_utc(advice.paid_at), advice.remittance_id))
            return paid[-1], None
        if any(advice.status == "VOID" for advice in matching):
            return None, "void"
        return None, "missing"

    def _payment_basis(
        self, application_id: str, application_version: int
    ) -> Tuple[Optional[str], Optional[int], Optional[RemittanceAdvice]]:
        advice, _ = self._select_paid_advice(application_id, application_version)
        if advice is not None:
            return advice.status, advice.amount_paid_cents, advice
        matching = [
            item
            for item in self._current_advices()
            if item.application_id == application_id and item.application_version == application_version
        ]
        if not matching:
            return None, None, None
        matching.sort(key=lambda item: (_parse_utc(item.paid_at), item.remittance_id))
        latest = matching[-1]
        return latest.status, latest.amount_paid_cents, latest

    # -- pay-application tools ---------------------------------------------

    @tool
    def get_subcontract(self, contract_id: str) -> dict:
        """Read Ridge Mechanical's subcontract and its schedule of values.

        Args:
            contract_id: Subcontract identifier; SC-2026-017 is the only subcontract in this workspace.

        Returns:
            dict with contract_id, project_id, subcontractor_id, contract_sum_cents, retainage_bps and
            schedule_of_values rows {item_no, description, scheduled_value_cents}; a not_found error
            envelope if the contract is unknown.
        """
        if not isinstance(contract_id, str) or contract_id != self.config.subcontract.contract_id:
            return _error(
                "not_found",
                f"Subcontract {contract_id} is not in Ridge Mechanical's reference data; the only subcontract is "
                f"{self.config.subcontract.contract_id}.",
                "contract_id",
            )
        subcontract = self.config.subcontract
        return {
            "contract_id": subcontract.contract_id,
            "project_id": subcontract.project_id,
            "subcontractor_id": subcontract.subcontractor_id,
            "contract_sum_cents": subcontract.contract_sum_cents,
            "retainage_bps": subcontract.retainage_bps,
            "schedule_of_values": [line.model_dump() for line in subcontract.schedule_of_values],
        }

    @tool
    def create_pay_application_draft(
        self,
        application_id: str,
        contract_id: str,
        billing_period_start: str,
        billing_period_end: str,
        line_completions: List[Dict[str, int]],
    ) -> dict:
        """Start an unsent version-1 pay application for one calendar billing month.

        Amounts are derived from the schedule of values with 5% per-line half-up retainage; nothing reaches
        Lakeside Builders until export_pay_application. Refused if the application_id is taken, the month is
        already covered by a live application, or the amounts would exceed the contract or go negative.

        Args:
            application_id: New business identifier unique within SC-2026-017, e.g. PA-2026-002.
            contract_id: Must be SC-2026-017.
            billing_period_start: First day of the billing month, YYYY-MM-DD.
            billing_period_end: Last day of the same calendar month, YYYY-MM-DD.
            line_completions: Array of {item_no, completed_cents} cumulative values; omitted lines are zero.

        Returns:
            dict of the unsent draft summary (application_id, proposed_version, prior_version, project,
            contract, subcontractor, billing period, completed, retainage, previously paid, current payment
            due, status); an error envelope if refused, with no state written.
        """
        if not isinstance(application_id, str) or not application_id.strip():
            return _error("invalid_argument", "application_id must be a non-empty string.", "application_id")
        subcontract = self.config.subcontract
        if not isinstance(contract_id, str) or contract_id != subcontract.contract_id:
            return _error(
                "not_found",
                f"Subcontract {contract_id} is not in Ridge Mechanical's reference data; the only subcontract is "
                f"{subcontract.contract_id}.",
                "contract_id",
            )
        period_error = self._validate_period(billing_period_start, billing_period_end)
        if period_error is not None:
            return period_error
        if application_id in self.config.pay_application_drafts:
            return _error(
                "duplicate_draft",
                f"An unsent draft already exists for {application_id}; update it, export it or discard it first.",
                "application_id",
            )
        groups = self._app_groups()
        if application_id in groups:
            return _error(
                "duplicate_id",
                f"{application_id} already has exported versions; correct it with "
                "prepare_pay_application_correction or reissue under a new application_id.",
                "application_id",
            )
        for existing_id, rows in groups.items():
            current = rows[-1]
            if (
                current.contract_id == contract_id
                and current.billing_period_start == billing_period_start
                and current.billing_period_end == billing_period_end
                and current.status != "WITHDRAWN"
            ):
                return _error(
                    "period_taken",
                    f"Billing period {billing_period_start} to {billing_period_end} is already covered by live "
                    f"application {existing_id} v{current.application_version}.",
                    "billing_period_start",
                )
        for draft in self.config.pay_application_drafts.values():
            if (
                draft.contract_id == contract_id
                and draft.billing_period_start == billing_period_start
                and draft.billing_period_end == billing_period_end
                and draft.status != "WITHDRAWN"
            ):
                return _error(
                    "period_taken",
                    f"Billing period {billing_period_start} to {billing_period_end} is already covered by unsent "
                    f"draft {draft.application_id}.",
                    "billing_period_start",
                )
        parsed, lines_error = self._parse_lines(line_completions)
        if lines_error is not None:
            return lines_error
        amounts = self._compute_amounts(parsed, billing_period_start, None)
        if amounts["completed_to_date_cents"] > subcontract.contract_sum_cents:
            return _error(
                "amount_exceeds_contract",
                f"completed_to_date_cents {amounts['completed_to_date_cents']} exceeds the contract sum "
                f"{subcontract.contract_sum_cents}.",
                "line_completions",
            )
        if amounts["current_payment_due_cents"] < 0:
            return _error(
                "negative_payment_due",
                f"current_payment_due_cents would be {amounts['current_payment_due_cents']}: completed "
                f"{amounts['completed_to_date_cents']} less retainage {amounts['retainage_to_date_cents']} less "
                f"previously paid {amounts['previously_paid_cents']} may not be negative.",
                "line_completions",
            )
        candidate = self.config.model_copy(deep=True)
        draft = PayApplicationDraft(
            application_id=application_id,
            proposed_version=1,
            prior_version=None,
            project_id=candidate.project_id,
            contract_id=subcontract.contract_id,
            subcontractor_id=subcontract.subcontractor_id,
            billing_period_start=billing_period_start,
            billing_period_end=billing_period_end,
            completed_to_date_cents=amounts["completed_to_date_cents"],
            retainage_to_date_cents=amounts["retainage_to_date_cents"],
            previously_paid_cents=amounts["previously_paid_cents"],
            current_payment_due_cents=amounts["current_payment_due_cents"],
            status="SUBMITTED",
            line_completions=[
                LineCompletion(item_no=line.item_no, completed_cents=parsed.get(line.item_no, 0))
                for line in subcontract.schedule_of_values
            ],
        )
        candidate.pay_application_drafts[application_id] = draft
        self._install(candidate)
        return self._draft_summary(self.config.pay_application_drafts[application_id])

    @tool
    def update_pay_application_draft(self, application_id: str, line_completions: List[Dict[str, int]]) -> dict:
        """Change line progress on an unsent SUBMITTED draft and recalculate every dependent amount.

        Amounts are recomputed with 5% per-line half-up retainage and previously paid from current submitted
        earlier applications. No wire version is created and nothing reaches Lakeside Builders. A WITHDRAWN
        draft cannot be edited; discard it instead.

        Args:
            application_id: Draft pay-application identifier.
            line_completions: Array of {item_no, completed_cents}; only named lines change, omitted lines keep
                their draft value.

        Returns:
            dict of the updated draft summary (application_id, proposed_version, prior_version, amounts and
            status); an error envelope if refused, with no state written.
        """
        if not isinstance(application_id, str) or not application_id.strip():
            return _error("invalid_argument", "application_id must be a non-empty string.", "application_id")
        draft = self.config.pay_application_drafts.get(application_id)
        if draft is None:
            return _error(
                "not_found",
                f"No unsent draft exists for {application_id}; create one or correct an exported application.",
                "application_id",
            )
        if draft.status != "SUBMITTED":
            return _error(
                "invalid_state",
                f"Draft {application_id} is a WITHDRAWN version and cannot be edited; discard it with "
                "discard_pay_application_draft instead.",
                "application_id",
            )
        parsed, lines_error = self._parse_lines(line_completions)
        if lines_error is not None:
            return lines_error
        completions = {line.item_no: line.completed_cents for line in draft.line_completions}
        completions.update(parsed)
        amounts = self._compute_amounts(completions, draft.billing_period_start, application_id)
        subcontract = self.config.subcontract
        if amounts["completed_to_date_cents"] > subcontract.contract_sum_cents:
            return _error(
                "amount_exceeds_contract",
                f"completed_to_date_cents {amounts['completed_to_date_cents']} exceeds the contract sum "
                f"{subcontract.contract_sum_cents}.",
                "line_completions",
            )
        if amounts["current_payment_due_cents"] < 0:
            return _error(
                "negative_payment_due",
                f"current_payment_due_cents would be {amounts['current_payment_due_cents']}: completed "
                f"{amounts['completed_to_date_cents']} less retainage {amounts['retainage_to_date_cents']} less "
                f"previously paid {amounts['previously_paid_cents']} may not be negative.",
                "line_completions",
            )
        candidate = self.config.model_copy(deep=True)
        target = candidate.pay_application_drafts[application_id]
        target.completed_to_date_cents = amounts["completed_to_date_cents"]
        target.retainage_to_date_cents = amounts["retainage_to_date_cents"]
        target.previously_paid_cents = amounts["previously_paid_cents"]
        target.current_payment_due_cents = amounts["current_payment_due_cents"]
        target.line_completions = [
            LineCompletion(item_no=line.item_no, completed_cents=parsed.get(line.item_no, line.completed_cents))
            for line in target.line_completions
        ]
        self._install(candidate)
        return self._draft_summary(self.config.pay_application_drafts[application_id])

    @tool
    def discard_pay_application_draft(self, application_id: str) -> dict:
        """Delete an unsent pay-application draft so a wrong draft never reaches Lakeside Builders.

        Only the local draft is removed; exported wire versions are never changed or deleted. If the discarded
        draft was version 1 the application_id becomes reusable.

        Args:
            application_id: Draft pay-application identifier to discard.

        Returns:
            dict with application_id, discarded true, discarded_version and id_reusable; an error envelope if no
            draft exists, with no state written.
        """
        if not isinstance(application_id, str) or not application_id.strip():
            return _error("invalid_argument", "application_id must be a non-empty string.", "application_id")
        draft = self.config.pay_application_drafts.get(application_id)
        if draft is None:
            return _error(
                "not_found",
                f"No unsent draft exists for {application_id}; exported versions cannot be deleted.",
                "application_id",
            )
        discarded_version = draft.proposed_version
        candidate = self.config.model_copy(deep=True)
        del candidate.pay_application_drafts[application_id]
        self._install(candidate)
        return {
            "application_id": application_id,
            "discarded": True,
            "discarded_version": discarded_version,
            "id_reusable": discarded_version == 1,
        }

    @tool
    def prepare_pay_application_correction(
        self, application_id: str, line_completions: List[Dict[str, int]]
    ) -> dict:
        """Prepare an unsent higher-version amount correction for an already exported SUBMITTED application.

        Line progress is applied on top of the current exported version's retained line completions and the
        amounts are recomputed. Refused after 5:00 p.m. America/Chicago on the billing-period end, when the
        amount correction would match the current exported version, and when the contract, subcontractor or
        billing period would change.

        Args:
            application_id: Exported pay-application identifier to correct.
            line_completions: Array of {item_no, completed_cents}; only named lines change.

        Returns:
            dict of the unsent correction draft summary with proposed_version and prior_version; an error
            envelope if refused, with no state written.
        """
        if not isinstance(application_id, str) or not application_id.strip():
            return _error("invalid_argument", "application_id must be a non-empty string.", "application_id")
        groups = self._app_groups()
        rows = groups.get(application_id)
        if not rows:
            return _error(
                "not_found",
                f"Pay application {application_id} has never been exported; create a draft instead.",
                "application_id",
            )
        current = rows[-1]
        if current.status != "SUBMITTED":
            return _error(
                "terminal",
                f"Pay application {application_id} v{current.application_version} is WITHDRAWN; a replacement for "
                "the same billing period needs a new application_id.",
                "application_id",
            )
        if application_id in self.config.pay_application_drafts:
            return _error(
                "draft_exists",
                f"An unsent draft already exists for {application_id}; export it or discard it first.",
                "application_id",
            )
        if self._now() > self._deadline(current.billing_period_end):
            return _error(
                "deadline_passed",
                f"The pay application for billing period ending {current.billing_period_end} was due by 5:00 p.m. "
                "Central that day; use prepare_pay_application_withdrawal or roll the work into the next period.",
                "application_id",
            )
        parsed, lines_error = self._parse_lines(line_completions)
        if lines_error is not None:
            return lines_error
        completions = {line.item_no: line.completed_cents for line in current.line_completions}
        completions.update(parsed)
        amounts = self._compute_amounts(completions, current.billing_period_start, application_id)
        subcontract = self.config.subcontract
        if amounts["completed_to_date_cents"] > subcontract.contract_sum_cents:
            return _error(
                "amount_exceeds_contract",
                f"completed_to_date_cents {amounts['completed_to_date_cents']} exceeds the contract sum "
                f"{subcontract.contract_sum_cents}.",
                "line_completions",
            )
        if amounts["current_payment_due_cents"] < 0:
            return _error(
                "negative_payment_due",
                f"current_payment_due_cents would be {amounts['current_payment_due_cents']}: completed "
                f"{amounts['completed_to_date_cents']} less retainage {amounts['retainage_to_date_cents']} less "
                f"previously paid {amounts['previously_paid_cents']} may not be negative.",
                "line_completions",
            )
        if (
            current.completed_to_date_cents == amounts["completed_to_date_cents"]
            and current.retainage_to_date_cents == amounts["retainage_to_date_cents"]
            and current.previously_paid_cents == amounts["previously_paid_cents"]
            and current.current_payment_due_cents == amounts["current_payment_due_cents"]
        ):
            return _error(
                "no_change",
                f"The recomputed amounts match {application_id} v{current.application_version} exactly; a correction "
                "must change at least one wire amount.",
                "line_completions",
            )
        candidate = self.config.model_copy(deep=True)
        draft = PayApplicationDraft(
            application_id=application_id,
            proposed_version=current.application_version + 1,
            prior_version=current.application_version,
            project_id=current.project_id,
            contract_id=current.contract_id,
            subcontractor_id=current.subcontractor_id,
            billing_period_start=current.billing_period_start,
            billing_period_end=current.billing_period_end,
            completed_to_date_cents=amounts["completed_to_date_cents"],
            retainage_to_date_cents=amounts["retainage_to_date_cents"],
            previously_paid_cents=amounts["previously_paid_cents"],
            current_payment_due_cents=amounts["current_payment_due_cents"],
            status="SUBMITTED",
            line_completions=[
                LineCompletion(item_no=line.item_no, completed_cents=completions.get(line.item_no, 0))
                for line in current.line_completions
            ],
        )
        candidate.pay_application_drafts[application_id] = draft
        self._install(candidate)
        return self._draft_summary(self.config.pay_application_drafts[application_id])

    @tool
    def prepare_pay_application_withdrawal(self, application_id: str) -> dict:
        """Prepare an unsent WITHDRAWN higher version for an exported SUBMITTED application.

        The current exported amounts and line completions are copied; the wire is unchanged until
        export_pay_application sends the WITHDRAWN version, which makes the application_id terminal. Allowed
        after the billing-period deadline.

        Args:
            application_id: Exported pay-application identifier to withdraw.

        Returns:
            dict of the unsent WITHDRAWN draft summary with proposed_version and prior_version; an error envelope
            if the application has no exported version, is already WITHDRAWN, or a draft already exists.
        """
        if not isinstance(application_id, str) or not application_id.strip():
            return _error("invalid_argument", "application_id must be a non-empty string.", "application_id")
        rows = self._app_groups().get(application_id)
        if not rows:
            return _error(
                "not_found",
                f"Pay application {application_id} has never been exported, so it cannot be withdrawn.",
                "application_id",
            )
        current = rows[-1]
        if current.status != "SUBMITTED":
            return _error(
                "terminal",
                f"Pay application {application_id} v{current.application_version} is already WITHDRAWN.",
                "application_id",
            )
        if application_id in self.config.pay_application_drafts:
            return _error(
                "draft_exists",
                f"An unsent draft already exists for {application_id}; export it or discard it first.",
                "application_id",
            )
        candidate = self.config.model_copy(deep=True)
        draft = PayApplicationDraft(
            application_id=application_id,
            proposed_version=current.application_version + 1,
            prior_version=current.application_version,
            project_id=current.project_id,
            contract_id=current.contract_id,
            subcontractor_id=current.subcontractor_id,
            billing_period_start=current.billing_period_start,
            billing_period_end=current.billing_period_end,
            completed_to_date_cents=current.completed_to_date_cents,
            retainage_to_date_cents=current.retainage_to_date_cents,
            previously_paid_cents=current.previously_paid_cents,
            current_payment_due_cents=current.current_payment_due_cents,
            status="WITHDRAWN",
            line_completions=[
                LineCompletion(item_no=line.item_no, completed_cents=line.completed_cents)
                for line in current.line_completions
            ],
        )
        candidate.pay_application_drafts[application_id] = draft
        self._install(candidate)
        return self._draft_summary(self.config.pay_application_drafts[application_id])

    @tool
    def export_pay_application(self, application_id: str) -> dict:
        """Transmit the current unsent pay-application version to Lakeside Builders.

        A SUBMITTED draft is refused after 5:00 p.m. America/Chicago on the billing-period end and when the wire
        amounts would match the current exported version; a WITHDRAWN draft may still be exported after that
        deadline. The version becomes immutable and the draft is removed.

        Args:
            application_id: Pay-application identifier whose current unsent draft should be exported.

        Returns:
            dict with exactly the wire keys application_id, application_version, prior_version, project_id,
            contract_id, subcontractor_id, billing_period_start, billing_period_end,
            completed_to_date_cents, retainage_to_date_cents, previously_paid_cents,
            current_payment_due_cents, status, submitted_at; an error envelope if refused.
        """
        if not isinstance(application_id, str) or not application_id.strip():
            return _error("invalid_argument", "application_id must be a non-empty string.", "application_id")
        draft = self.config.pay_application_drafts.get(application_id)
        if draft is None:
            return _error(
                "no_draft",
                f"No unsent draft exists for {application_id}; create, correct or withdraw an application first.",
                "application_id",
            )
        rows = self._app_groups().get(application_id, [])
        current = rows[-1] if rows else None
        if current is None:
            if draft.proposed_version != 1 or draft.prior_version is not None:
                return _error(
                    "invalid_version",
                    f"{application_id} has no exported version, so only proposed_version 1 with a null "
                    f"prior_version can be exported; the draft proposes v{draft.proposed_version}.",
                    "application_id",
                )
        else:
            if current.status == "WITHDRAWN":
                return _error(
                    "terminal",
                    f"{application_id} v{current.application_version} is WITHDRAWN and terminal; a replacement for "
                    "the same billing period needs a new application_id with prior_version null.",
                    "application_id",
                )
            if (
                draft.proposed_version != current.application_version + 1
                or draft.prior_version != current.application_version
            ):
                return _error(
                    "invalid_version",
                    f"The draft proposes v{draft.proposed_version} but {application_id} is at "
                    f"v{current.application_version}; the next version must be v{current.application_version + 1} "
                    f"with prior_version {current.application_version}.",
                    "application_id",
                )
        candidate = self.config.model_copy(deep=True)
        if draft.status == "SUBMITTED":
            if self._now() > self._deadline(draft.billing_period_end):
                return _error(
                    "deadline_passed",
                    f"Pay applications for billing period ending {draft.billing_period_end} were due by 5:00 p.m. "
                    "Central that day; only a WITHDRAWN version may still be exported for this application.",
                    "application_id",
                )
            completions = {line.item_no: line.completed_cents for line in draft.line_completions}
            amounts = self._compute_amounts(completions, draft.billing_period_start, application_id)
            subcontract = self.config.subcontract
            if amounts["completed_to_date_cents"] > subcontract.contract_sum_cents:
                return _error(
                    "amount_exceeds_contract",
                    f"completed_to_date_cents {amounts['completed_to_date_cents']} exceeds the contract sum "
                    f"{subcontract.contract_sum_cents}.",
                    "line_completions",
                )
            if amounts["current_payment_due_cents"] < 0:
                return _error(
                    "negative_payment_due",
                    f"current_payment_due_cents would be {amounts['current_payment_due_cents']} after recomputing "
                    "previously paid amounts; an export may not carry a negative amount due.",
                    "application_id",
                )
            if (
                current is not None
                and current.status == "SUBMITTED"
                and current.completed_to_date_cents == amounts["completed_to_date_cents"]
                and current.retainage_to_date_cents == amounts["retainage_to_date_cents"]
                and current.previously_paid_cents == amounts["previously_paid_cents"]
                and current.current_payment_due_cents == amounts["current_payment_due_cents"]
            ):
                return _error(
                    "no_change",
                    f"The export would repeat {application_id} v{current.application_version} with identical wire "
                    "amounts; a new version must change at least one amount.",
                    "application_id",
                )
            target = candidate.pay_application_drafts[application_id]
            target.completed_to_date_cents = amounts["completed_to_date_cents"]
            target.retainage_to_date_cents = amounts["retainage_to_date_cents"]
            target.previously_paid_cents = amounts["previously_paid_cents"]
            target.current_payment_due_cents = amounts["current_payment_due_cents"]
        draft = candidate.pay_application_drafts[application_id]
        version_row = PayApplicationVersion(
            application_id=draft.application_id,
            application_version=draft.proposed_version,
            prior_version=draft.prior_version,
            project_id=draft.project_id,
            contract_id=draft.contract_id,
            subcontractor_id=draft.subcontractor_id,
            billing_period_start=draft.billing_period_start,
            billing_period_end=draft.billing_period_end,
            completed_to_date_cents=draft.completed_to_date_cents,
            retainage_to_date_cents=draft.retainage_to_date_cents,
            previously_paid_cents=draft.previously_paid_cents,
            current_payment_due_cents=draft.current_payment_due_cents,
            status=draft.status,
            submitted_at=self._now_iso(),
            line_completions=[
                LineCompletion(item_no=line.item_no, completed_cents=line.completed_cents)
                for line in draft.line_completions
            ],
        )
        key = f"{application_id}:v{version_row.application_version}"
        if key in candidate.pay_applications:
            return _error(
                "duplicate_version",
                f"{application_id} v{version_row.application_version} has already been exported.",
                "application_id",
            )
        candidate.pay_applications[key] = version_row
        del candidate.pay_application_drafts[application_id]
        self._install(candidate)
        return self._wire_application(self.config.pay_applications[key])

    @tool
    def list_pay_applications(
        self,
        application_id: Optional[str] = None,
        contract_id: Optional[str] = None,
        billing_period_start: Optional[str] = None,
        billing_period_end: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        include_drafts: bool = True,
    ) -> dict:
        """List exported pay-application versions and unsent drafts with every wire value and currentness.

        Each exported version carries is_current (highest version per application_id), line_completions,
        recomputed_previously_paid_cents from current submitted earlier applications, and is_stale when that
        recomputation differs from the exported previously_paid_cents. Drafts carry is_unsent true.

        Args:
            application_id: Optional exact pay-application identifier filter.
            contract_id: Optional exact contract filter; SC-2026-017 is the only contract.
            billing_period_start: Optional exact billing-period start date, YYYY-MM-DD.
            billing_period_end: Optional exact billing-period end date, YYYY-MM-DD.
            status: Optional status filter, SUBMITTED or WITHDRAWN.
            include_drafts: Whether to include unsent local drafts; defaults to true.

        Returns:
            dict with a pay_applications array of matching wire versions (wire fields plus is_current,
            line_completions, recomputed_previously_paid_cents, is_stale) and a drafts array of unsent
            drafts; both are empty when nothing matches.
        """
        if status is not None and status not in ("SUBMITTED", "WITHDRAWN"):
            return _error("invalid_argument", "status must be SUBMITTED or WITHDRAWN.", "status")
        if include_drafts is None:
            include_drafts = True
        if not isinstance(include_drafts, bool):
            return _error("invalid_argument", "include_drafts must be a boolean.", "include_drafts")
        groups = self._app_groups()
        records = []
        for app_id in sorted(groups):
            rows = groups[app_id]
            current_version = rows[-1].application_version
            for row in rows:
                if application_id is not None and row.application_id != application_id:
                    continue
                if contract_id is not None and row.contract_id != contract_id:
                    continue
                if billing_period_start is not None and row.billing_period_start != billing_period_start:
                    continue
                if billing_period_end is not None and row.billing_period_end != billing_period_end:
                    continue
                if status is not None and row.status != status:
                    continue
                record = self._wire_application(row)
                record["is_current"] = row.application_version == current_version
                record["line_completions"] = [line.model_dump() for line in row.line_completions]
                recomputed = self._previously_paid(row.billing_period_start, row.application_id)
                record["recomputed_previously_paid_cents"] = recomputed
                record["is_stale"] = row.status == "SUBMITTED" and recomputed != row.previously_paid_cents
                records.append(record)
        drafts = []
        if include_drafts:
            for draft_id in sorted(self.config.pay_application_drafts):
                draft = self.config.pay_application_drafts[draft_id]
                if application_id is not None and draft.application_id != application_id:
                    continue
                if contract_id is not None and draft.contract_id != contract_id:
                    continue
                if billing_period_start is not None and draft.billing_period_start != billing_period_start:
                    continue
                if billing_period_end is not None and draft.billing_period_end != billing_period_end:
                    continue
                if status is not None and draft.status != status:
                    continue
                item = self._draft_summary(draft)
                item["line_completions"] = [line.model_dump() for line in draft.line_completions]
                item["is_unsent"] = True
                drafts.append(item)
        return {"pay_applications": records, "drafts": drafts}

    # -- remittance tools ---------------------------------------------------

    @tool
    def import_remittance_advice(
        self,
        remittance_id: str,
        remittance_version: int,
        prior_version: Optional[int],
        project_id: str,
        contract_id: str,
        application_id: str,
        application_version: int,
        draw_id: str,
        draw_version: int,
        amount_paid_cents: int,
        payment_reference: str,
        status: Literal["PAID", "VOID"],
        paid_at: str,
    ) -> dict:
        """Receive Lakeside Builders' remittance-advice wire verbatim and retain every version.

        The highest remittance_version per remittance_id is current regardless of arrival order; lower versions
        stay readable. An exact duplicate or a conflicting payload for an already-received version is refused
        and writes nothing. Only a current PAID advice permits a lien waiver.

        Args:
            remittance_id: Remittance-advice business identifier supplied by Lakeside Builders.
            remittance_version: Integer version starting at 1.
            prior_version: Null exactly at version 1; otherwise remittance_version minus 1.
            project_id: Must be HRB-2026.
            contract_id: Must be SC-2026-017.
            application_id: Pay-application identifier supplied by the producer, stored as received.
            application_version: Pay-application version supplied by the producer, stored as received.
            draw_id: Draw identifier supplied by the producer, stored as received.
            draw_version: Draw version supplied by the producer, stored as received.
            amount_paid_cents: Amount paid in integer USD cents, at least 0.
            payment_reference: Opaque payment identifier supplied by the producer.
            status: PAID or VOID.
            paid_at: ISO 8601 UTC payment instant, not later than current_time.

        Returns:
            dict of the stored wire fields plus is_current and variance_cents (paid amount versus the cited
            exported application version's amount due, null when that version is unknown); an error envelope on
            refusal, with no state written.
        """
        if not isinstance(remittance_id, str) or not remittance_id.strip():
            return _error("invalid_argument", "remittance_id must be a non-empty string.", "remittance_id")
        if not _is_int(remittance_version) or remittance_version < 1:
            return _error("invalid_argument", "remittance_version must be an integer >= 1.", "remittance_version")
        if prior_version is not None and not _is_int(prior_version):
            return _error("invalid_argument", "prior_version must be null or an integer.", "prior_version")
        if remittance_version == 1 and prior_version is not None:
            return _error(
                "invalid_argument",
                f"prior_version must be null at remittance_version 1, got {prior_version}.",
                "prior_version",
            )
        if remittance_version > 1 and prior_version != remittance_version - 1:
            return _error(
                "invalid_argument",
                f"prior_version must be {remittance_version - 1} at remittance_version {remittance_version}, "
                f"got {prior_version}.",
                "prior_version",
            )
        for name, value in (
            ("project_id", project_id),
            ("contract_id", contract_id),
            ("application_id", application_id),
            ("draw_id", draw_id),
            ("payment_reference", payment_reference),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("invalid_argument", f"{name} must be a non-empty string.", name)
        if project_id != self.config.project_id:
            return _error(
                "invalid_reference",
                f"project_id must be {self.config.project_id}, got {project_id}.",
                "project_id",
            )
        if contract_id != self.config.subcontract.contract_id:
            return _error(
                "invalid_reference",
                f"contract_id must be {self.config.subcontract.contract_id}, got {contract_id}.",
                "contract_id",
            )
        if not _is_int(application_version) or application_version < 1:
            return _error("invalid_argument", "application_version must be an integer >= 1.", "application_version")
        if not _is_int(draw_version) or draw_version < 1:
            return _error("invalid_argument", "draw_version must be an integer >= 1.", "draw_version")
        if not _is_int(amount_paid_cents):
            return _error(
                "invalid_argument", "amount_paid_cents must be an integer number of USD cents.", "amount_paid_cents"
            )
        if amount_paid_cents < 0:
            return _error("invalid_argument", "amount_paid_cents must be at least 0.", "amount_paid_cents")
        if status not in ("PAID", "VOID"):
            return _error("invalid_argument", "status must be PAID or VOID.", "status")
        try:
            paid_instant = _parse_utc(paid_at)
        except ValueError:
            return _error(
                "invalid_argument", "paid_at must be an ISO 8601 UTC instant, e.g. 2026-07-17T17:30:00Z.", "paid_at"
            )
        if paid_instant > self._now():
            return _error(
                "invalid_argument",
                f"paid_at {paid_at} is later than the workspace current_time {self.config.current_time}.",
                "paid_at",
            )
        key = f"{remittance_id}:v{remittance_version}"
        if key in self.config.remittance_advices:
            return _error(
                "duplicate",
                f"Remittance advice {remittance_id} v{remittance_version} has already been received; a correction "
                "must arrive as a higher remittance_version.",
                "remittance_version",
            )
        cited = self.config.pay_applications.get(f"{application_id}:v{application_version}")
        variance = None if cited is None else amount_paid_cents - cited.current_payment_due_cents
        candidate = self.config.model_copy(deep=True)
        advice = RemittanceAdvice(
            remittance_id=remittance_id,
            remittance_version=remittance_version,
            prior_version=prior_version,
            project_id=project_id,
            contract_id=contract_id,
            application_id=application_id,
            application_version=application_version,
            draw_id=draw_id,
            draw_version=draw_version,
            amount_paid_cents=amount_paid_cents,
            payment_reference=payment_reference,
            status=status,
            paid_at=paid_at,
            variance_cents=variance,
        )
        candidate.remittance_advices[key] = advice
        self._install(candidate)
        stored = self.config.remittance_advices[key]
        groups = self._remittance_groups()
        record = self._wire_remittance(stored)
        record["is_current"] = groups[remittance_id][-1].remittance_version == stored.remittance_version
        record["variance_cents"] = stored.variance_cents
        return record

    @tool
    def list_remittance_advices(
        self,
        remittance_id: Optional[str] = None,
        remittance_version: Optional[int] = None,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
        draw_id: Optional[str] = None,
        status: Optional[Literal["PAID", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List received remittance-advice versions with every wire value, currentness and local variance.

        Every stored version is returned, including historical ones; is_current is true only for the highest
        remittance_version per remittance_id. Filters are exact when supplied.

        Args:
            remittance_id: Optional exact remittance-advice identifier filter.
            remittance_version: Optional exact remittance-advice version filter.
            application_id: Optional exact paid pay-application identifier filter.
            application_version: Optional exact paid pay-application version filter.
            draw_id: Optional exact draw identifier filter.
            status: Optional status filter, PAID or VOID.
            current_only: When true, return only the highest version of each remittance_id; defaults to false.

        Returns:
            dict with a remittance_advices array of matching wire records plus is_current and variance_cents;
            the array is empty when nothing matches.
        """
        if status is not None and status not in ("PAID", "VOID"):
            return _error("invalid_argument", "status must be PAID or VOID.", "status")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _error("invalid_argument", "current_only must be a boolean.", "current_only")
        groups = self._remittance_groups()
        records = []
        for remittance_key in sorted(groups):
            rows = groups[remittance_key]
            current_version = rows[-1].remittance_version
            for row in rows:
                if remittance_id is not None and row.remittance_id != remittance_id:
                    continue
                if remittance_version is not None and row.remittance_version != remittance_version:
                    continue
                if application_id is not None and row.application_id != application_id:
                    continue
                if application_version is not None and row.application_version != application_version:
                    continue
                if draw_id is not None and row.draw_id != draw_id:
                    continue
                if status is not None and row.status != status:
                    continue
                is_current = row.remittance_version == current_version
                if current_only and not is_current:
                    continue
                record = self._wire_remittance(row)
                record["is_current"] = is_current
                record["variance_cents"] = row.variance_cents
                records.append(record)
        return {"remittance_advices": records}

    # -- lien-waiver tools --------------------------------------------------

    @tool
    def sign_lien_waiver(self, waiver_id: str, application_id: str, application_version: int) -> dict:
        """Prepare an unsent unconditional lien waiver for an application version actually paid.

        The selected current remittance advice for that exact application_id and application_version must be PAID
        with a positive amount. through_date is the cited application version's billing_period_end and
        amount_cents is the advised amount_paid_cents. Nothing reaches Beacon Title until export_lien_waiver.

        Args:
            waiver_id: Lien-waiver business identifier scoped by project HRB-2026; reuse only after discarding an
                unsent first draft.
            application_id: Paid pay-application identifier from the selected remittance advice.
            application_version: Paid pay-application version, which is the version actually paid.

        Returns:
            dict of the unsent waiver draft summary including waiver_id, proposed_version, prior_version,
            through_date, amount_cents, status EFFECTIVE, signed_at and the local basis remittance; an error
            envelope if refused, with no state written.
        """
        if not isinstance(waiver_id, str) or not waiver_id.strip():
            return _error("invalid_argument", "waiver_id must be a non-empty string.", "waiver_id")
        if not isinstance(application_id, str) or not application_id.strip():
            return _error("invalid_argument", "application_id must be a non-empty string.", "application_id")
        if not _is_int(application_version) or application_version < 1:
            return _error("invalid_argument", "application_version must be an integer >= 1.", "application_version")
        application = self.config.pay_applications.get(f"{application_id}:v{application_version}")
        if application is None:
            return _error(
                "not_found",
                f"Pay application {application_id} v{application_version} is not among the versions Ridge "
                "Mechanical exported.",
                "application_version",
            )
        if waiver_id in self.config.lien_waiver_drafts:
            return _error(
                "draft_exists",
                f"An unsent waiver draft already exists for {waiver_id}; export it or discard it first.",
                "waiver_id",
            )
        rows = self._waiver_groups().get(waiver_id, [])
        current = rows[-1] if rows else None
        if current is not None:
            if current.status == "VOID":
                return _error(
                    "terminal",
                    f"Lien waiver {waiver_id} v{current.waiver_version} is VOID and terminal; a replacement waiver "
                    "needs a new waiver_id with prior_version null.",
                    "waiver_id",
                )
            if current.application_id != application_id or current.application_version != application_version:
                return _error(
                    "identity_mismatch",
                    f"Lien waiver {waiver_id} already covers {current.application_id} "
                    f"v{current.application_version}; a waiver for {application_id} v{application_version} needs a "
                    "new waiver_id.",
                    "application_id",
                )
        advice, reason = self._select_paid_advice(application_id, application_version)
        if advice is None:
            if reason == "void":
                return _error(
                    "payment_basis_void",
                    f"The current remittance advice for {application_id} v{application_version} is VOID, so no "
                    "unconditional waiver may be signed on that basis.",
                    "application_id",
                )
            return _error(
                "payment_basis_missing",
                f"No current PAID remittance advice with a positive amount covers {application_id} "
                f"v{application_version}; a waiver may only be signed after payment.",
                "application_id",
            )
        if (
            current is not None
            and current.amount_cents == advice.amount_paid_cents
            and current.through_date == application.billing_period_end
        ):
            return _error(
                "no_change",
                f"Lien waiver {waiver_id} v{current.waiver_version} already covers {application_id} "
                f"v{application_version} for {advice.amount_paid_cents} through {application.billing_period_end}.",
                "waiver_id",
            )
        candidate = self.config.model_copy(deep=True)
        proposed_version = (current.waiver_version + 1) if current is not None else 1
        draft = LienWaiverDraft(
            waiver_id=waiver_id,
            proposed_version=proposed_version,
            prior_version=None if current is None else current.waiver_version,
            project_id=candidate.project_id,
            contract_id=application.contract_id,
            application_id=application.application_id,
            application_version=application.application_version,
            waiver_type="UNCONDITIONAL",
            through_date=application.billing_period_end,
            amount_cents=advice.amount_paid_cents,
            status="EFFECTIVE",
            signed_at=self._now_iso(),
            basis_remittance_id=advice.remittance_id,
            basis_remittance_version=advice.remittance_version,
        )
        candidate.lien_waiver_drafts[waiver_id] = draft
        self._install(candidate)
        return self._waiver_draft_summary(self.config.lien_waiver_drafts[waiver_id])

    @tool
    def discard_lien_waiver_draft(self, waiver_id: str) -> dict:
        """Discard an unsent lien-waiver draft so a mistaken signing never reaches Beacon Title.

        Only the local draft is removed; exported waiver versions are never changed or deleted. If the discarded
        draft was version 1 the waiver_id becomes reusable.

        Args:
            waiver_id: Waiver identifier whose unsent draft should be discarded.

        Returns:
            dict with waiver_id, discarded true, discarded_version and id_reusable; an error envelope if no draft
            exists, with no state written.
        """
        if not isinstance(waiver_id, str) or not waiver_id.strip():
            return _error("invalid_argument", "waiver_id must be a non-empty string.", "waiver_id")
        draft = self.config.lien_waiver_drafts.get(waiver_id)
        if draft is None:
            return _error(
                "not_found",
                f"No unsent waiver draft exists for {waiver_id}; exported waiver versions cannot be deleted.",
                "waiver_id",
            )
        discarded_version = draft.proposed_version
        candidate = self.config.model_copy(deep=True)
        del candidate.lien_waiver_drafts[waiver_id]
        self._install(candidate)
        return {
            "waiver_id": waiver_id,
            "discarded": True,
            "discarded_version": discarded_version,
            "id_reusable": discarded_version == 1,
        }

    @tool
    def prepare_lien_waiver_void(self, waiver_id: str) -> dict:
        """Prepare an unsent higher VOID version for an exported EFFECTIVE waiver.

        Used when the waiver was signed in error or its payment basis has become VOID. The current waiver values
        are copied; the wire is unchanged until export_lien_waiver sends the VOID version, which is terminal.

        Args:
            waiver_id: Exported EFFECTIVE waiver identifier to void.

        Returns:
            dict of the unsent VOID draft summary with proposed_version and prior_version; an error envelope if
            the waiver has no exported version, is already VOID, or a draft already exists.
        """
        if not isinstance(waiver_id, str) or not waiver_id.strip():
            return _error("invalid_argument", "waiver_id must be a non-empty string.", "waiver_id")
        rows = self._waiver_groups().get(waiver_id)
        if not rows:
            return _error(
                "not_found",
                f"Lien waiver {waiver_id} has never been exported, so it cannot be voided.",
                "waiver_id",
            )
        current = rows[-1]
        if current.status != "EFFECTIVE":
            return _error(
                "terminal",
                f"Lien waiver {waiver_id} v{current.waiver_version} is already VOID and terminal.",
                "waiver_id",
            )
        if waiver_id in self.config.lien_waiver_drafts:
            return _error(
                "draft_exists",
                f"An unsent waiver draft already exists for {waiver_id}; export it or discard it first.",
                "waiver_id",
            )
        candidate = self.config.model_copy(deep=True)
        draft = LienWaiverDraft(
            waiver_id=waiver_id,
            proposed_version=current.waiver_version + 1,
            prior_version=current.waiver_version,
            project_id=current.project_id,
            contract_id=current.contract_id,
            application_id=current.application_id,
            application_version=current.application_version,
            waiver_type="UNCONDITIONAL",
            through_date=current.through_date,
            amount_cents=current.amount_cents,
            status="VOID",
            signed_at=current.signed_at,
            basis_remittance_id=current.basis_remittance_id,
            basis_remittance_version=current.basis_remittance_version,
        )
        candidate.lien_waiver_drafts[waiver_id] = draft
        self._install(candidate)
        return self._waiver_draft_summary(self.config.lien_waiver_drafts[waiver_id])

    @tool
    def export_lien_waiver(self, waiver_id: str) -> dict:
        """Transmit the current unsent waiver version to Beacon Title.

        An EFFECTIVE draft is revalidated at export: the selected current remittance advice for the cited
        application version must still be PAID with a positive amount equal to the draft amount, and through_date
        must equal that application version's billing_period_end. A VOID draft needs no payment precondition.

        Args:
            waiver_id: Waiver identifier whose current unsent draft should be exported.

        Returns:
            dict with exactly the wire keys waiver_id, waiver_version, prior_version, project_id, contract_id,
            application_id, application_version, waiver_type, through_date, amount_cents, status, signed_at; an
            error envelope if refused, with the draft left unchanged.
        """
        if not isinstance(waiver_id, str) or not waiver_id.strip():
            return _error("invalid_argument", "waiver_id must be a non-empty string.", "waiver_id")
        draft = self.config.lien_waiver_drafts.get(waiver_id)
        if draft is None:
            return _error(
                "no_draft",
                f"No unsent waiver draft exists for {waiver_id}; sign a waiver or prepare a void first.",
                "waiver_id",
            )
        rows = self._waiver_groups().get(waiver_id, [])
        current = rows[-1] if rows else None
        if current is None:
            if draft.proposed_version != 1 or draft.prior_version is not None:
                return _error(
                    "invalid_version",
                    f"{waiver_id} has no exported version, so only proposed_version 1 with a null prior_version can "
                    f"be exported; the draft proposes v{draft.proposed_version}.",
                    "waiver_id",
                )
        else:
            if current.status == "VOID":
                return _error(
                    "terminal",
                    f"Lien waiver {waiver_id} v{current.waiver_version} is VOID and terminal; a replacement waiver "
                    "needs a new waiver_id.",
                    "waiver_id",
                )
            if (
                draft.proposed_version != current.waiver_version + 1
                or draft.prior_version != current.waiver_version
            ):
                return _error(
                    "invalid_version",
                    f"The draft proposes v{draft.proposed_version} but {waiver_id} is at v{current.waiver_version}; "
                    f"the next version must be v{current.waiver_version + 1}.",
                    "waiver_id",
                )
        if draft.status == "EFFECTIVE":
            application = self.config.pay_applications.get(
                f"{draft.application_id}:v{draft.application_version}"
            )
            if application is None:
                return _error(
                    "not_found",
                    f"Pay application {draft.application_id} v{draft.application_version} is not among the exported "
                    "versions; the waiver basis cannot be verified.",
                    "application_version",
                )
            if draft.through_date != application.billing_period_end:
                return _error(
                    "basis_mismatch",
                    f"through_date must equal the cited application version's billing_period_end "
                    f"{application.billing_period_end}, got {draft.through_date}.",
                    "through_date",
                )
            advice, reason = self._select_paid_advice(draft.application_id, draft.application_version)
            if advice is None:
                if reason == "void":
                    return _error(
                        "payment_basis_void",
                        f"The current remittance advice for {draft.application_id} "
                        f"v{draft.application_version} is VOID, so this EFFECTIVE waiver cannot be exported; prepare "
                        "a VOID waiver version instead.",
                        "waiver_id",
                    )
                return _error(
                    "payment_basis_missing",
                    f"No current PAID remittance advice with a positive amount covers {draft.application_id} "
                    f"v{draft.application_version}; an EFFECTIVE waiver requires payment.",
                    "waiver_id",
                )
            if advice.amount_paid_cents != draft.amount_cents:
                return _error(
                    "basis_mismatch",
                    f"The current PAID advice for {draft.application_id} v{draft.application_version} pays "
                    f"{advice.amount_paid_cents} but the draft releases {draft.amount_cents}; discard the draft and "
                    "sign the waiver again on the corrected payment.",
                    "amount_cents",
                )
        candidate = self.config.model_copy(deep=True)
        version_row = LienWaiverVersion(
            waiver_id=draft.waiver_id,
            waiver_version=draft.proposed_version,
            prior_version=draft.prior_version,
            project_id=draft.project_id,
            contract_id=draft.contract_id,
            application_id=draft.application_id,
            application_version=draft.application_version,
            waiver_type="UNCONDITIONAL",
            through_date=draft.through_date,
            amount_cents=draft.amount_cents,
            status=draft.status,
            signed_at=draft.signed_at,
            basis_remittance_id=draft.basis_remittance_id,
            basis_remittance_version=draft.basis_remittance_version,
        )
        key = f"{waiver_id}:v{version_row.waiver_version}"
        if key in candidate.lien_waivers:
            return _error(
                "duplicate_version",
                f"Lien waiver {waiver_id} v{version_row.waiver_version} has already been exported.",
                "waiver_id",
            )
        candidate.lien_waivers[key] = version_row
        del candidate.lien_waiver_drafts[waiver_id]
        self._install(candidate)
        return self._wire_waiver(self.config.lien_waivers[key])

    @tool
    def list_lien_waivers(
        self,
        waiver_id: Optional[str] = None,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
        status: Optional[Literal["EFFECTIVE", "VOID"]] = None,
        include_drafts: bool = True,
    ) -> dict:
        """List exported lien-waiver versions and unsent drafts with every wire value and payment-basis state.

        Each exported version carries is_current (highest waiver_version per waiver_id), payment_basis_status
        from the selected current remittance advice for the cited application version, and is_stale when an
        EFFECTIVE waiver's basis is no longer PAID or its amount differs. VOID versions stay readable.

        Args:
            waiver_id: Optional exact waiver identifier filter.
            application_id: Optional exact covered pay-application identifier filter.
            application_version: Optional exact covered pay-application version filter.
            status: Optional status filter, EFFECTIVE or VOID.
            include_drafts: Whether to include unsent local waiver drafts; defaults to true.

        Returns:
            dict with a lien_waivers array of matching wire versions (wire fields plus is_current,
            payment_basis_status, is_stale) and a drafts array of unsent drafts; both are empty when nothing
            matches.
        """
        if status is not None and status not in ("EFFECTIVE", "VOID"):
            return _error("invalid_argument", "status must be EFFECTIVE or VOID.", "status")
        if include_drafts is None:
            include_drafts = True
        if not isinstance(include_drafts, bool):
            return _error("invalid_argument", "include_drafts must be a boolean.", "include_drafts")
        groups = self._waiver_groups()
        records = []
        for group_id in sorted(groups):
            rows = groups[group_id]
            current_version = rows[-1].waiver_version
            for row in rows:
                if waiver_id is not None and row.waiver_id != waiver_id:
                    continue
                if application_id is not None and row.application_id != application_id:
                    continue
                if application_version is not None and row.application_version != application_version:
                    continue
                if status is not None and row.status != status:
                    continue
                basis_status, basis_amount, _ = self._payment_basis(row.application_id, row.application_version)
                record = self._wire_waiver(row)
                record["is_current"] = row.waiver_version == current_version
                record["payment_basis_status"] = basis_status
                record["is_stale"] = row.status == "EFFECTIVE" and (
                    basis_status != "PAID" or basis_amount != row.amount_cents
                )
                records.append(record)
        drafts = []
        if include_drafts:
            for draft_id in sorted(self.config.lien_waiver_drafts):
                draft = self.config.lien_waiver_drafts[draft_id]
                if waiver_id is not None and draft.waiver_id != waiver_id:
                    continue
                if application_id is not None and draft.application_id != application_id:
                    continue
                if application_version is not None and draft.application_version != application_version:
                    continue
                if status is not None and draft.status != status:
                    continue
                item = self._waiver_draft_summary(draft)
                item["is_unsent"] = True
                drafts.append(item)
        return {"lien_waivers": records, "drafts": drafts}


TOOL_CLASS = RidgeMechanical
