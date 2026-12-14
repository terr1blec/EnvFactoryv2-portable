from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator
from src.utils.decorator import tool

UTC = timezone.utc
CHICAGO = ZoneInfo("America/Chicago")

EVENT_REF = "DR-2026-0720-PEAK"
EVENT_FEEDER = "FDR-ATX-12KV-02"
EVENT_START = datetime(2026, 7, 20, 20, 0, tzinfo=UTC)
EVENT_END = datetime(2026, 7, 21, 0, 0, tzinfo=UTC)
OPENING_TIME = "2026-07-20T14:00:00+00:00"

PERMIT_SCOPES = (
    "bess_discharge",
    "feeder_curtailment",
    "der_isolation",
    "der_restoration",
)
ENERGY_SCOPES = ("bess_discharge", "feeder_curtailment")
AUTHORITY_SCOPES = ("der_isolation", "der_restoration")

CERTIFICATION_TYPES = (
    "transmission_operator",
    "operations_planning",
    "reliability_coordinator",
    "balancing_interchange_transmission_operator",
)
CERTIFICATION_STATUSES = ("active", "suspended", "expired")
ENDPOINT_TYPES = (
    "bess",
    "ev_charger_bank",
    "compute_cluster_aggregate",
    "hvac_aggregate",
)
CONNECTION_STATUSES = ("connected", "isolated")

ISOLATION_REASONS = (
    "planned_switching",
    "protective_trip",
    "ground_fault",
    "arc_flash",
    "thermal_derate",
    "maintenance",
)
EMERGENCY_ISOLATION_REASONS = (
    "protective_trip",
    "ground_fault",
    "arc_flash",
    "thermal_derate",
)
REVOCATION_REASONS = (
    "superseded_calculation",
    "derate_evidence",
    "clearance_withdrawn",
    "interlock_no_longer_met",
    "operator_reassigned",
    "window_change",
    "erroneous_grant",
)
LOG_ACTIONS = (
    "verification",
    "assessment",
    "grant",
    "extend",
    "revoke",
    "isolate",
    "restore",
)
LOG_OUTCOMES = (
    "verified",
    "failed",
    "passed",
    "granted",
    "extended",
    "revoked",
    "isolated",
    "restored",
)
DateTimeText = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


def _iso_z(value: datetime) -> str:
    text = value.astimezone(UTC).isoformat()
    if text.endswith("+00:00"):
        text = text[:-6] + "Z"
    return text


def _parse_datetime_text(value: str, field: str = "timestamp") -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO 8601 date-time string")
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO 8601 date-time") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a UTC offset")
    return parsed.astimezone(UTC)


def _validate_calendar_date(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("date must be a valid YYYY-MM-DD calendar date") from exc
    if parsed.isoformat() != value:
        raise ValueError("date must be a zero-padded YYYY-MM-DD calendar date")
    return value


def _as_decimal(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number")
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field} must be a finite number")
    return parsed


def _as_int_param(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    return value


def _strict_keys(value, expected: tuple, field: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    missing = [key for key in expected if key not in value]
    if missing:
        raise ValueError(f"{field} is missing key(s): {', '.join(missing)}")
    extra = [key for key in value.keys() if key not in expected]
    if extra:
        raise ValueError(f"{field} has unsupported key(s): {', '.join(str(key) for key in extra)}")
    return value


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Certification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    certification_type: Literal[
        "transmission_operator",
        "operations_planning",
        "reliability_coordinator",
        "balancing_interchange_transmission_operator",
    ] = Field(description="NERC certification type.")
    certification_id: str = Field(description="Certification identifier from the certificate.")
    status: Literal["active", "suspended", "expired"] = Field(description="Certification status.")
    expires_on: str = Field(description="Calendar expiry date in YYYY-MM-DD form.")

    @field_validator("expires_on")
    @classmethod
    def _expiry_is_calendar_date(cls, value: str) -> str:
        return _validate_calendar_date(value)


class SwitchingAuthorization(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_kv: float = Field(ge=0, description="Maximum authorized switching voltage in kV.")
    stations: List[str] = Field(description="Substation identifiers in the operator's authorization.")


class SwitchingOperator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operator_id: str = Field(description="Roster identifier.")
    name: str = Field(description="Display name.")
    role: str = Field(description="Business role.")
    certifications: List[Certification] = Field(description="Certification records.")
    switching_authorization: SwitchingAuthorization = Field(
        description="Authorized voltage and station scope."
    )


class CertificationSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    certification_type: Literal[
        "transmission_operator",
        "operations_planning",
        "reliability_coordinator",
        "balancing_interchange_transmission_operator",
    ] = Field(description="Certification type at check time.")
    status: Literal["active", "suspended", "expired"] = Field(
        description="Certification status at check time."
    )
    expires_on: str = Field(description="Certification expiry date at check time.")

    @field_validator("expires_on")
    @classmethod
    def _expiry_is_calendar_date(cls, value: str) -> str:
        return _validate_calendar_date(value)


class RequestedScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feeder_id: str = Field(description="Feeder named in the proposed switching scope.")
    station: str = Field(description="Substation named in the proposed switching scope.")
    endpoint_ids: List[str] = Field(description="DER endpoints named in the proposed scope.")
    voltage_kv: float = Field(ge=0, description="Switching voltage in kV.")
    permit_scope: Literal[
        "bess_discharge",
        "feeder_curtailment",
        "der_isolation",
        "der_restoration",
    ] = Field(description="Permit scope sought.")
    valid_from: str = Field(description="Proposed UTC start of the switching window.")
    valid_until: str = Field(description="Proposed UTC end of the switching window.")


class ClearanceVerification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_id: str = Field(description="Clearance verification identifier.")
    operator_id: str = Field(description="Operator whose clearance was checked.")
    event_ref: str = Field(description="Demand-response event reference.")
    requested_scope: RequestedScope = Field(description="Proposed switching scope checked.")
    stated_certification_id: str = Field(description="Certification identifier supplied for the check.")
    result: Literal["verified", "failed"] = Field(description="Adjudication result.")
    failed_check: Optional[
        Literal[
            "unknown_operator",
            "certification_mismatch",
            "certification_inactive",
            "certification_expires_before_window",
            "scope_outside_authorization",
            "window_outside_event",
        ]
    ] = Field(default=None, description="Single failed check, null when verified.")
    certification_snapshot: Optional[CertificationSnapshot] = Field(
        default=None, description="Certification facts captured at check time."
    )
    checked_at: str = Field(description="UTC timestamp of the check.")
    valid_until: str = Field(description="UTC freshness horizon of the verification.")


class FeederFacility(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feeder_id: str = Field(description="Feeder identifier.")
    substation: str = Field(description="Parent substation.")
    nominal_kv: float = Field(ge=0, description="Nominal voltage in kV.")
    normal_rating_mw: float = Field(ge=0, description="Normal thermal rating in MW.")
    emergency_rating_mw: float = Field(ge=0, description="Emergency thermal rating in MW.")
    reverse_power_limit_mw: float = Field(ge=0, description="Allowed export in MW.")
    relay_loadability_mw: float = Field(ge=0, description="Relay loadability in MW.")
    protection_last_maintained_on: str = Field(description="Last protection maintenance date.")
    protection_interval_years: int = Field(ge=0, description="Protection maintenance interval in years.")
    rating_basis: str = Field(description="Facility rating basis.")
    baseline_load_mw: float = Field(ge=0, description="Baseline feeder load for the event in MW.")

    @field_validator("protection_last_maintained_on")
    @classmethod
    def _maintained_is_calendar_date(cls, value: str) -> str:
        return _validate_calendar_date(value)


class DerEndpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    endpoint_id: str = Field(description="DER endpoint identifier.")
    name: str = Field(description="Display name used by endpoint search.")
    endpoint_type: Literal[
        "bess",
        "ev_charger_bank",
        "compute_cluster_aggregate",
        "hvac_aggregate",
    ] = Field(description="Controllable resource type.")
    feeder_id: str = Field(description="Parent feeder identifier.")
    connection_status: Literal["connected", "isolated"] = Field(description="Connection state.")
    curtailable_mw: Optional[float] = Field(default=None, ge=0, description="Curtailable block in MW.")
    capacity_mwh: Optional[float] = Field(default=None, ge=0, description="Nameplate BESS energy in MWh.")
    current_soc_mwh: Optional[float] = Field(default=None, ge=0, description="Current BESS energy in MWh.")
    max_discharge_mw: Optional[float] = Field(default=None, ge=0, description="BESS continuous discharge cap in MW.")
    min_reserve_pct: Optional[float] = Field(default=None, ge=0, le=100, description="BESS reserve percentage.")
    min_reserve_mwh: Optional[float] = Field(default=None, ge=0, description="Derived BESS reserve floor in MWh.")
    efficiency_pct: Optional[float] = Field(default=None, ge=0, le=100, description="Delivered discharge efficiency.")
    reconnect_delay_s: int = Field(ge=0, description="Required reconnection delay in seconds.")
    isolated_at: Optional[str] = Field(default=None, description="UTC timestamp of the latest isolation.")
    earliest_reconnect_at: Optional[str] = Field(default=None, description="UTC earliest reconnect timestamp.")
    last_state_change_ref: Optional[str] = Field(default=None, description="Permit or log identifier of the last change.")


class EndpointLimit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    endpoint_id: str = Field(description="DER endpoint identifier.")
    mw: float = Field(ge=0, description="Requested or permitted power in MW.")


class RequestedLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    per_endpoint_mw: List[EndpointLimit] = Field(description="Power limit for each requested endpoint.")
    total_mwh: float = Field(ge=0, description="Aggregate requested energy in MWh.")
    valid_from: str = Field(description="UTC start of the assessed window.")
    valid_until: str = Field(description="UTC end of the assessed window.")


class EvidenceRefs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calculation_ref: str = Field(description="PowerCalc calculation version reference.")
    telemetry_refs: List[str] = Field(description="ScadaBox telemetry file references.")


class InterlockCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_name: Literal[
        "feeder_thermal",
        "bess_reserve",
        "endpoint_connectivity",
        "clearance_currency",
        "protection_maintenance_currency",
        "rating_record_integrity",
        "evidence_presence",
    ] = Field(description="Named safety check.")
    result: Literal["pass", "fail"] = Field(description="Check result.")
    observed: float = Field(description="Observed value.")
    limit: float = Field(description="Limit value.")


class InterlockAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assessment_id: str = Field(description="Assessment identifier.")
    event_ref: str = Field(description="Demand-response event reference.")
    feeder_id: str = Field(description="Assessed feeder.")
    permit_scope: Literal[
        "bess_discharge",
        "feeder_curtailment",
        "der_isolation",
        "der_restoration",
    ] = Field(description="Scope assessed.")
    endpoints: List[str] = Field(description="Assessed endpoint identifiers.")
    requested_limits: RequestedLimits = Field(description="Frozen requested limits and window.")
    evidence_refs: EvidenceRefs = Field(description="Recorded calculation and telemetry references.")
    checks: List[InterlockCheck] = Field(description="Ordered safety checks.")
    verdict: Literal["passed", "failed"] = Field(description="Assessment verdict.")
    assessed_at: str = Field(description="UTC assessment timestamp.")
    valid_until: str = Field(description="UTC freshness horizon of the assessment.")
    clearance_verification_id: str = Field(description="Clearance verification cited by the assessment.")
    consumed_by_permit_id: Optional[str] = Field(default=None, description="Permit that consumed this assessment.")


class PermitLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    per_endpoint_mw: List[EndpointLimit] = Field(description="Permitted power per endpoint.")
    total_mwh: float = Field(ge=0, description="Permitted aggregate energy in MWh.")


class PermitExtension(BaseModel):
    model_config = ConfigDict(extra="forbid")

    extended_at: str = Field(description="UTC extension timestamp.")
    previous_valid_until: str = Field(description="Previous UTC end of authorization.")
    new_valid_until: str = Field(description="New UTC end of authorization.")
    reason: str = Field(description="Recorded extension reason.")


class PermitRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revoked_at: str = Field(description="UTC revocation timestamp.")
    reason_code: Literal[
        "superseded_calculation",
        "derate_evidence",
        "clearance_withdrawn",
        "interlock_no_longer_met",
        "operator_reassigned",
        "window_change",
        "erroneous_grant",
    ] = Field(description="Revocation reason code.")


class SwitchingPermit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permit_id: str = Field(description="Permit identifier.")
    version: int = Field(ge=1, description="Permit version, incremented by extensions.")
    permit_scope: Literal[
        "bess_discharge",
        "feeder_curtailment",
        "der_isolation",
        "der_restoration",
    ] = Field(description="Authorized permit scope.")
    event_ref: str = Field(description="Demand-response event reference.")
    feeder_id: str = Field(description="Authorized feeder.")
    holder_operator_id: str = Field(description="Operator authorized to act.")
    limits: PermitLimits = Field(description="Immutable permitted limits.")
    valid_from: str = Field(description="UTC start of authorization.")
    valid_until: str = Field(description="UTC end of authorization.")
    status: Literal["granted", "revoked"] = Field(description="Stored permit status.")
    granted_at: str = Field(description="UTC grant timestamp.")
    interlock_assessment_id: str = Field(description="Assessment consumed by this permit.")
    clearance_verification_id: str = Field(description="Clearance verification cited by this permit.")
    calculation_ref: str = Field(description="PowerCalc reference inherited from the assessment.")
    telemetry_refs: List[str] = Field(description="ScadaBox references inherited from the assessment.")
    supersedes_permit_id: Optional[str] = Field(default=None, description="Revoked permit replaced by this grant.")
    revocation: Optional[PermitRevocation] = Field(default=None, description="Revocation record once withdrawn.")
    extensions: List[PermitExtension] = Field(default_factory=list, description="Ordered extension history.")


class SwitchingLogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    log_id: str = Field(description="Audit identifier.")
    at: str = Field(description="UTC timestamp of the accepted action.")
    actor_role: Literal["protection_compliance_officer"] = Field(
        description="Signed-in console role."
    )
    action: Literal[
        "verification",
        "assessment",
        "grant",
        "extend",
        "revoke",
        "isolate",
        "restore",
    ] = Field(description="Action recorded.")
    subject_ref: str = Field(description="Verification, assessment, permit or endpoint identifier.")
    event_ref: str = Field(description="Demand-response event reference.")
    outcome: Literal[
        "verified",
        "failed",
        "passed",
        "granted",
        "extended",
        "revoked",
        "isolated",
        "restored",
    ] = Field(description="Action outcome.")
    reason_code: Optional[str] = Field(default=None, description="Revocation or isolation reason code.")
    emergency: bool = Field(description="True only for emergency isolation reasons.")


def _seed_operators() -> Dict[str, SwitchingOperator]:
    rows = [
        SwitchingOperator(
            operator_id="OPR-GRID-311",
            name="M. Rivera",
            role="field switching engineer",
            certifications=[
                Certification(
                    certification_type="transmission_operator",
                    certification_id="NERC-TO-311",
                    status="active",
                    expires_on="2027-12-31",
                )
            ],
            switching_authorization=SwitchingAuthorization(
                max_kv=34.5, stations=["SUB-ATX-NORTH"]
            ),
        ),
        SwitchingOperator(
            operator_id="OPR-GRID-207",
            name="D. Okafor",
            role="field switching engineer",
            certifications=[
                Certification(
                    certification_type="transmission_operator",
                    certification_id="NERC-TO-207",
                    status="expired",
                    expires_on="2026-02-28",
                )
            ],
            switching_authorization=SwitchingAuthorization(
                max_kv=34.5, stations=["SUB-ATX-NORTH"]
            ),
        ),
        SwitchingOperator(
            operator_id="OPR-GRID-118",
            name="L. Chen",
            role="substation technician",
            certifications=[
                Certification(
                    certification_type="operations_planning",
                    certification_id="NERC-OP-118",
                    status="active",
                    expires_on="2028-06-30",
                )
            ],
            switching_authorization=SwitchingAuthorization(
                max_kv=4.16, stations=["SUB-ATX-SOUTH"]
            ),
        ),
    ]
    return {row.operator_id: row for row in rows}


def _seed_feeders() -> Dict[str, FeederFacility]:
    rows = [
        FeederFacility(
            feeder_id="FDR-ATX-12KV-02",
            substation="SUB-ATX-NORTH",
            nominal_kv=12.47,
            normal_rating_mw=21.60,
            emergency_rating_mw=23.50,
            reverse_power_limit_mw=8.00,
            relay_loadability_mw=22.40,
            protection_last_maintained_on="2024-04-15",
            protection_interval_years=6,
            rating_basis="summer normal, ambient-adjusted",
            baseline_load_mw=18.20,
        ),
        FeederFacility(
            feeder_id="FDR-ATX-12KV-01",
            substation="SUB-ATX-NORTH",
            nominal_kv=12.47,
            normal_rating_mw=19.80,
            emergency_rating_mw=21.50,
            reverse_power_limit_mw=6.00,
            relay_loadability_mw=20.50,
            protection_last_maintained_on="2023-09-30",
            protection_interval_years=6,
            rating_basis="summer normal, ambient-adjusted",
            baseline_load_mw=12.40,
        ),
    ]
    return {row.feeder_id: row for row in rows}


def _seed_endpoints() -> Dict[str, DerEndpoint]:
    rows = [
        DerEndpoint(
            endpoint_id="BESS-ATX-01",
            name="Battery Energy Storage System ATX-01",
            endpoint_type="bess",
            feeder_id="FDR-ATX-12KV-02",
            connection_status="connected",
            curtailable_mw=None,
            capacity_mwh=8.00,
            current_soc_mwh=6.24,
            max_discharge_mw=2.00,
            min_reserve_pct=20.0,
            min_reserve_mwh=1.60,
            efficiency_pct=95.0,
            reconnect_delay_s=300,
        ),
        DerEndpoint(
            endpoint_id="GPU-POOL-B",
            name="Deferrable GPU Training Cluster Pool B",
            endpoint_type="compute_cluster_aggregate",
            feeder_id="FDR-ATX-12KV-02",
            connection_status="connected",
            curtailable_mw=1.80,
            capacity_mwh=None,
            current_soc_mwh=None,
            max_discharge_mw=None,
            min_reserve_pct=None,
            min_reserve_mwh=None,
            efficiency_pct=None,
            reconnect_delay_s=300,
        ),
        DerEndpoint(
            endpoint_id="DEPOT-EV-01",
            name="Fleet Depot EV Charger Bank 01",
            endpoint_type="ev_charger_bank",
            feeder_id="FDR-ATX-12KV-02",
            connection_status="connected",
            curtailable_mw=1.10,
            capacity_mwh=None,
            current_soc_mwh=None,
            max_discharge_mw=None,
            min_reserve_pct=None,
            min_reserve_mwh=None,
            efficiency_pct=None,
            reconnect_delay_s=300,
        ),
        DerEndpoint(
            endpoint_id="HVAC-ZONE-WEST",
            name="West HVAC Curtailable Aggregate",
            endpoint_type="hvac_aggregate",
            feeder_id="FDR-ATX-12KV-02",
            connection_status="connected",
            curtailable_mw=0.50,
            capacity_mwh=None,
            current_soc_mwh=None,
            max_discharge_mw=None,
            min_reserve_pct=None,
            min_reserve_mwh=None,
            efficiency_pct=None,
            reconnect_delay_s=300,
        ),
    ]
    return {row.endpoint_id: row for row in rows}


class SwitchyardGateState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_time: str = Field(default=OPENING_TIME, description="Authoritative current instant.")
    operators: Dict[str, SwitchingOperator] = Field(default_factory=_seed_operators)
    feeders: Dict[str, FeederFacility] = Field(default_factory=_seed_feeders)
    der_endpoints: Dict[str, DerEndpoint] = Field(default_factory=_seed_endpoints)
    clearance_verifications: Dict[str, ClearanceVerification] = Field(default_factory=dict)
    interlock_assessments: Dict[str, InterlockAssessment] = Field(default_factory=dict)
    switching_permits: Dict[str, SwitchingPermit] = Field(default_factory=dict)
    switching_log: Dict[str, SwitchingLogEntry] = Field(default_factory=dict)
    verification_seq: int = Field(default=0, ge=0)
    assessment_seq: int = Field(default=0, ge=0)
    permit_seq: int = Field(default=0, ge=0)
    log_seq: int = Field(default=0, ge=0)

    @field_validator("current_time")
    @classmethod
    def _current_time_is_datetime(cls, value: str) -> str:
        _parse_datetime_text(value, "current_time")
        return value


DATABASE_SCHEMA = [
    Certification,
    SwitchingAuthorization,
    SwitchingOperator,
    CertificationSnapshot,
    RequestedScope,
    ClearanceVerification,
    FeederFacility,
    DerEndpoint,
    EndpointLimit,
    RequestedLimits,
    EvidenceRefs,
    InterlockCheck,
    InterlockAssessment,
    PermitLimits,
    PermitExtension,
    PermitRevocation,
    SwitchingPermit,
    SwitchingLogEntry,
    SwitchyardGateState,
]


AUTHORING_POLICY = {
    "seed": ["/operators", "/feeders", "/der_endpoints"],
    "advance": [],
    "protected": [
        "/current_time",
        "/verification_seq",
        "/assessment_seq",
        "/permit_seq",
        "/log_seq",
        "/clearance_verifications",
        "/interlock_assessments",
        "/switching_permits",
        "/switching_log",
    ],
    "collections": {
        "/operators": {"key": "operator_id"},
        "/feeders": {"key": "feeder_id"},
        "/der_endpoints": {"key": "endpoint_id"},
        "/clearance_verifications": {
            "key": "verification_id",
            "counter": "/verification_seq",
            "counter_prefix": "CV-20260720-",
            "counter_offset": 0,
        },
        "/interlock_assessments": {
            "key": "assessment_id",
            "counter": "/assessment_seq",
            "counter_prefix": "IA-20260720-",
            "counter_offset": 0,
        },
        "/switching_permits": {
            "key": "permit_id",
            "counter": "/permit_seq",
            "counter_prefix": "SP-20260720-",
            "counter_offset": 0,
        },
        "/switching_log": {
            "key": "log_id",
            "counter": "/log_seq",
            "counter_prefix": "SL-20260720-",
            "counter_offset": 0,
        },
    },
}


def _feeder_due_date(feeder: FeederFacility) -> date:
    start = date.fromisoformat(feeder.protection_last_maintained_on)
    try:
        return start.replace(year=start.year + feeder.protection_interval_years)
    except ValueError:
        return start.replace(year=start.year + feeder.protection_interval_years, day=28)


def _bess_ceiling(endpoint: DerEndpoint) -> Optional[Decimal]:
    if (
        endpoint.current_soc_mwh is None
        or endpoint.min_reserve_mwh is None
        or endpoint.efficiency_pct is None
    ):
        return None
    soc = _as_decimal(endpoint.current_soc_mwh, "current_soc_mwh")
    reserve = _as_decimal(endpoint.min_reserve_mwh, "min_reserve_mwh")
    efficiency = _as_decimal(endpoint.efficiency_pct, "efficiency_pct")
    return (soc - reserve) * efficiency / Decimal("100")


def _endpoint_capability_mw(endpoint: DerEndpoint) -> Optional[Decimal]:
    if endpoint.endpoint_type == "bess":
        if endpoint.max_discharge_mw is None:
            return None
        return _as_decimal(endpoint.max_discharge_mw, "max_discharge_mw")
    if endpoint.curtailable_mw is None:
        return None
    return _as_decimal(endpoint.curtailable_mw, "curtailable_mw")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    if not isinstance(after, dict):
        raise ValueError("state must be an object")
    try:
        state = SwitchyardGateState(**after)
    except Exception as exc:
        raise ValueError(f"invalid SwitchyardGate state: {exc}") from exc

    collections = (
        ("operators", "operator_id"),
        ("feeders", "feeder_id"),
        ("der_endpoints", "endpoint_id"),
        ("clearance_verifications", "verification_id"),
        ("interlock_assessments", "assessment_id"),
        ("switching_permits", "permit_id"),
        ("switching_log", "log_id"),
    )
    for collection_name, identity_field in collections:
        collection = getattr(state, collection_name)
        for key, row in collection.items():
            row_id = getattr(row, identity_field)
            if row_id != key:
                raise ValueError(
                    f"{collection_name}[{key}].{identity_field} must equal the record key {key}"
                )

    if mode in ("seed", "advance"):
        for history_name in (
            "clearance_verifications",
            "interlock_assessments",
            "switching_permits",
            "switching_log",
        ):
            before_rows = before.get(history_name, {}) if isinstance(before, dict) else {}
            after_rows = after.get(history_name, {})
            for key, row in before_rows.items():
                if after_rows.get(key) != row:
                    raise ValueError(
                        f"{history_name}[{key}] is tool-committed history and cannot be changed by {mode}"
                    )
            for key in after_rows:
                if key not in before_rows:
                    raise ValueError(
                        f"{history_name}[{key}] can only be created by a public SwitchyardGate tool"
                    )

    for endpoint in state.der_endpoints.values():
        if endpoint.feeder_id not in state.feeders:
            known = ", ".join(sorted(state.feeders.keys()))
            raise ValueError(
                f"der_endpoints[{endpoint.endpoint_id}].feeder_id '{endpoint.feeder_id}' is not a known feeder; accepted: {known}"
            )
        if endpoint.endpoint_type == "bess":
            if (
                endpoint.capacity_mwh is None
                or endpoint.current_soc_mwh is None
                or endpoint.max_discharge_mw is None
                or endpoint.min_reserve_pct is None
                or endpoint.min_reserve_mwh is None
                or endpoint.efficiency_pct is None
            ):
                raise ValueError(
                    f"der_endpoints[{endpoint.endpoint_id}] is a BESS and requires capacity_mwh, current_soc_mwh, max_discharge_mw, min_reserve_pct, min_reserve_mwh and efficiency_pct"
                )
            expected_reserve = (
                _as_decimal(endpoint.capacity_mwh, "capacity_mwh")
                * _as_decimal(endpoint.min_reserve_pct, "min_reserve_pct")
                / Decimal("100")
            )
            if _as_decimal(endpoint.min_reserve_mwh, "min_reserve_mwh") != expected_reserve:
                raise ValueError(
                    f"der_endpoints[{endpoint.endpoint_id}].min_reserve_mwh must equal capacity_mwh * min_reserve_pct / 100 ({expected_reserve})"
                )
            if _as_decimal(endpoint.current_soc_mwh, "current_soc_mwh") > _as_decimal(
                endpoint.capacity_mwh, "capacity_mwh"
            ):
                raise ValueError(
                    f"der_endpoints[{endpoint.endpoint_id}].current_soc_mwh cannot exceed capacity_mwh"
                )
        else:
            if endpoint.curtailable_mw is None:
                raise ValueError(
                    f"der_endpoints[{endpoint.endpoint_id}].curtailable_mw is required for a non-BESS endpoint"
                )

    for assessment in state.interlock_assessments.values():
        if assessment.feeder_id not in state.feeders:
            raise ValueError(
                f"interlock_assessments[{assessment.assessment_id}].feeder_id '{assessment.feeder_id}' is not a known feeder"
            )
        if assessment.clearance_verification_id not in state.clearance_verifications:
            raise ValueError(
                f"interlock_assessments[{assessment.assessment_id}].clearance_verification_id '{assessment.clearance_verification_id}' does not exist"
            )
        for endpoint_id in assessment.endpoints:
            endpoint = state.der_endpoints.get(endpoint_id)
            if endpoint is None:
                raise ValueError(
                    f"interlock_assessments[{assessment.assessment_id}].endpoints contains unknown endpoint '{endpoint_id}'"
                )
            if endpoint.feeder_id != assessment.feeder_id:
                raise ValueError(
                    f"interlock_assessments[{assessment.assessment_id}].endpoints endpoint '{endpoint_id}' is on '{endpoint.feeder_id}', not '{assessment.feeder_id}'"
                )
        if assessment.consumed_by_permit_id is not None:
            permit = state.switching_permits.get(assessment.consumed_by_permit_id)
            if permit is None:
                raise ValueError(
                    f"interlock_assessments[{assessment.assessment_id}].consumed_by_permit_id '{assessment.consumed_by_permit_id}' does not exist"
                )
            if permit.interlock_assessment_id != assessment.assessment_id:
                raise ValueError(
                    f"interlock_assessments[{assessment.assessment_id}].consumed_by_permit_id must name the permit that cites this assessment"
                )

    for permit in state.switching_permits.values():
        assessment = state.interlock_assessments.get(permit.interlock_assessment_id)
        if assessment is None:
            raise ValueError(
                f"switching_permits[{permit.permit_id}].interlock_assessment_id '{permit.interlock_assessment_id}' does not exist"
            )
        if assessment.verdict != "passed":
            raise ValueError(
                f"switching_permits[{permit.permit_id}] cites a failed assessment and cannot be a valid grant"
            )
        if assessment.consumed_by_permit_id != permit.permit_id:
            raise ValueError(
                f"switching_permits[{permit.permit_id}] is an incomplete effect: assessment[{assessment.assessment_id}].consumed_by_permit_id is {assessment.consumed_by_permit_id}"
            )
        if permit.clearance_verification_id not in state.clearance_verifications:
            raise ValueError(
                f"switching_permits[{permit.permit_id}].clearance_verification_id '{permit.clearance_verification_id}' does not exist"
            )
        verification = state.clearance_verifications[permit.clearance_verification_id]
        if verification.result != "verified":
            raise ValueError(
                f"switching_permits[{permit.permit_id}].clearance_verification_id must cite a verified clearance"
            )
        if verification.operator_id != permit.holder_operator_id:
            raise ValueError(
                f"switching_permits[{permit.permit_id}].holder_operator_id must equal the verified operator {verification.operator_id}"
            )
        if permit.holder_operator_id not in state.operators:
            raise ValueError(
                f"switching_permits[{permit.permit_id}].holder_operator_id '{permit.holder_operator_id}' does not exist"
            )
        if permit.feeder_id not in state.feeders:
            raise ValueError(
                f"switching_permits[{permit.permit_id}].feeder_id '{permit.feeder_id}' is not a known feeder"
            )
        if permit.permit_scope != assessment.permit_scope or permit.feeder_id != assessment.feeder_id:
            raise ValueError(
                f"switching_permits[{permit.permit_id}] scope/feeder must match assessment[{assessment.assessment_id}]"
            )
        if permit.event_ref != EVENT_REF:
            raise ValueError(
                f"switching_permits[{permit.permit_id}].event_ref must be {EVENT_REF}"
            )
        approved_mw = {
            item.endpoint_id: _as_decimal(item.mw, "mw")
            for item in assessment.requested_limits.per_endpoint_mw
        }
        for item in permit.limits.per_endpoint_mw:
            approved = approved_mw.get(item.endpoint_id)
            if approved is None or _as_decimal(item.mw, "mw") > approved:
                raise ValueError(
                    f"switching_permits[{permit.permit_id}].limits for '{item.endpoint_id}' exceed assessment[{assessment.assessment_id}] approved MW"
                )
        if _as_decimal(permit.limits.total_mwh, "total_mwh") > _as_decimal(
            assessment.requested_limits.total_mwh, "total_mwh"
        ):
            raise ValueError(
                f"switching_permits[{permit.permit_id}].limits.total_mwh exceeds assessment[{assessment.assessment_id}] approved MWh"
            )
        permit_endpoints = sorted(item.endpoint_id for item in permit.limits.per_endpoint_mw)
        assessment_endpoints = sorted(assessment.endpoints)
        if permit_endpoints != assessment_endpoints:
            raise ValueError(
                f"switching_permits[{permit.permit_id}].limits endpoint set must match assessment[{assessment.assessment_id}] endpoints"
            )
        for item in permit.limits.per_endpoint_mw:
            endpoint = state.der_endpoints.get(item.endpoint_id)
            if endpoint is None:
                raise ValueError(
                    f"switching_permits[{permit.permit_id}].limits contains unknown endpoint '{item.endpoint_id}'"
                )
            if endpoint.feeder_id != permit.feeder_id:
                raise ValueError(
                    f"switching_permits[{permit.permit_id}].limits endpoint '{item.endpoint_id}' is on '{endpoint.feeder_id}', not '{permit.feeder_id}'"
                )
        try:
            permit_from = _parse_datetime_text(permit.valid_from, "valid_from")
            permit_until = _parse_datetime_text(permit.valid_until, "valid_until")
            assessment_from = _parse_datetime_text(
                assessment.requested_limits.valid_from, "assessment.valid_from"
            )
            assessment_until = _parse_datetime_text(
                assessment.requested_limits.valid_until, "assessment.valid_until"
            )
        except ValueError as exc:
            raise ValueError(f"switching_permits[{permit.permit_id}] has an invalid window: {exc}") from exc
        if permit_until <= permit_from:
            raise ValueError(
                f"switching_permits[{permit.permit_id}].valid_until must be after valid_from"
            )
        if permit_from < assessment_from or permit_until > assessment_until:
            raise ValueError(
                f"switching_permits[{permit.permit_id}] window must be inside assessment[{assessment.assessment_id}] window"
            )
        if permit.permit_scope in ENERGY_SCOPES:
            if permit_from < EVENT_START or permit_until > EVENT_END:
                raise ValueError(
                    f"switching_permits[{permit.permit_id}] energy window must be inside {EVENT_START.isoformat()} to {EVENT_END.isoformat()}"
                )
        elif permit_until > EVENT_END:
            raise ValueError(
                f"switching_permits[{permit.permit_id}].valid_until cannot exceed event end {EVENT_END.isoformat()}"
            )
        if permit.supersedes_permit_id is not None:
            replaced = state.switching_permits.get(permit.supersedes_permit_id)
            if replaced is None:
                raise ValueError(
                    f"switching_permits[{permit.permit_id}].supersedes_permit_id '{permit.supersedes_permit_id}' does not exist"
                )
            if replaced.status != "revoked":
                raise ValueError(
                    f"switching_permits[{permit.permit_id}].supersedes_permit_id must name a revoked permit"
                )
            if replaced.permit_scope != permit.permit_scope or sorted(
                item.endpoint_id for item in replaced.limits.per_endpoint_mw
            ) != permit_endpoints:
                raise ValueError(
                    f"switching_permits[{permit.permit_id}].supersedes_permit_id must name a revoked permit with the same scope and endpoint set"
                )

    for log in state.switching_log.values():
        if log.event_ref != EVENT_REF:
            raise ValueError(
                f"switching_log[{log.log_id}].event_ref must be {EVENT_REF}"
            )
        if log.action == "verification":
            if log.subject_ref not in state.clearance_verifications:
                raise ValueError(
                    f"switching_log[{log.log_id}].subject_ref '{log.subject_ref}' does not name a clearance verification"
                )
        elif log.action == "assessment":
            if log.subject_ref not in state.interlock_assessments:
                raise ValueError(
                    f"switching_log[{log.log_id}].subject_ref '{log.subject_ref}' does not name an interlock assessment"
                )
        elif log.action in ("grant", "extend", "revoke"):
            if log.subject_ref not in state.switching_permits:
                raise ValueError(
                    f"switching_log[{log.log_id}].subject_ref '{log.subject_ref}' does not name a switching permit"
                )
        elif log.action in ("isolate", "restore"):
            if log.subject_ref not in state.der_endpoints:
                raise ValueError(
                    f"switching_log[{log.log_id}].subject_ref '{log.subject_ref}' does not name a DER endpoint"
                )
        if log.action == "isolate":
            if log.reason_code not in ISOLATION_REASONS:
                raise ValueError(
                    f"switching_log[{log.log_id}].reason_code '{log.reason_code}' is not an isolation reason"
                )
            expected_emergency = log.reason_code in EMERGENCY_ISOLATION_REASONS
            if log.emergency != expected_emergency:
                raise ValueError(
                    f"switching_log[{log.log_id}].emergency must be {expected_emergency} for reason_code '{log.reason_code}'"
                )
        elif log.emergency:
            raise ValueError(
                f"switching_log[{log.log_id}].emergency is only valid for an isolate action"
            )


class SwitchyardGate:
    domain = "energy"

    def __init__(self, config: dict):
        self.config = SwitchyardGateState(**config)

    # ----- internal helpers -------------------------------------------------

    def _refusal(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _now_dt(self) -> datetime:
        return _parse_datetime_text(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return _iso_z(self._now_dt())

    def _peek_id(self, seq_field: str, prefix: str, collection: dict) -> tuple:
        number = getattr(self.config, seq_field) + 1
        while True:
            candidate = f"{prefix}{number:04d}"
            if candidate not in collection:
                return number, candidate
            number += 1

    def _operator_summary(self, operator: SwitchingOperator) -> dict:
        certification_types: List[str] = []
        for certification in operator.certifications:
            if certification.certification_type not in certification_types:
                certification_types.append(certification.certification_type)
        return {
            "operator_id": operator.operator_id,
            "name": operator.name,
            "role": operator.role,
            "certification_types": certification_types,
            "max_kv": operator.switching_authorization.max_kv,
            "stations": list(operator.switching_authorization.stations),
        }

    def _endpoint_row(self, endpoint: DerEndpoint) -> dict:
        return {
            "endpoint_id": endpoint.endpoint_id,
            "name": endpoint.name,
            "endpoint_type": endpoint.endpoint_type,
            "feeder_id": endpoint.feeder_id,
            "connection_status": endpoint.connection_status,
            "curtailable_mw": endpoint.curtailable_mw,
            "capacity_mwh": endpoint.capacity_mwh,
            "current_soc_mwh": endpoint.current_soc_mwh,
            "max_discharge_mw": endpoint.max_discharge_mw,
            "min_reserve_mwh": endpoint.min_reserve_mwh,
            "efficiency_pct": endpoint.efficiency_pct,
            "reconnect_delay_s": endpoint.reconnect_delay_s,
        }

    def _permit_effective_state(self, permit: SwitchingPermit, now: datetime) -> str:
        if permit.status == "revoked" or permit.revocation is not None:
            return "revoked"
        valid_until = _parse_datetime_text(permit.valid_until, "valid_until")
        valid_from = _parse_datetime_text(permit.valid_from, "valid_from")
        if now >= valid_until:
            return "expired"
        if now < valid_from:
            return "granted"
        if permit.version > 1 or len(permit.extensions) > 0:
            return "extended"
        return "active"

    def _permit_is_live(self, permit: SwitchingPermit, now: datetime) -> bool:
        if permit.status != "granted" or permit.revocation is not None:
            return False
        return now < _parse_datetime_text(permit.valid_until, "valid_until")

    def _permit_active_now(self, permit: SwitchingPermit, now: datetime) -> bool:
        if permit.status != "granted" or permit.revocation is not None:
            return False
        valid_from = _parse_datetime_text(permit.valid_from, "valid_from")
        valid_until = _parse_datetime_text(permit.valid_until, "valid_until")
        return valid_from <= now < valid_until

    def _permit_view(self, permit: SwitchingPermit) -> dict:
        data = permit.model_dump()
        now = self._now_dt()
        data["effective_state"] = self._permit_effective_state(permit, now)
        data["is_live"] = self._permit_is_live(permit, now)
        return data

    def _permit_covers(self, permit: SwitchingPermit, endpoint_id: str) -> bool:
        return any(item.endpoint_id == endpoint_id for item in permit.limits.per_endpoint_mw)

    def _permit_endpoint_ids(self, permit: SwitchingPermit) -> List[str]:
        return [item.endpoint_id for item in permit.limits.per_endpoint_mw]

    def _make_check(
        self, name: str, passed: bool, observed: Decimal, limit: Decimal
    ) -> InterlockCheck:
        observed_float = float(observed)
        limit_float = float(limit)
        if not math.isfinite(observed_float) or not math.isfinite(limit_float):
            raise ValueError(f"{name} produced a non-finite observed or limit value")
        return InterlockCheck(
            check_name=name,
            result="pass" if passed else "fail",
            observed=observed_float,
            limit=limit_float,
        )

    def _parse_requested_scope(self, raw) -> tuple:
        scope = _strict_keys(
            raw,
            (
                "feeder_id",
                "station",
                "endpoint_ids",
                "voltage_kv",
                "permit_scope",
                "valid_from",
                "valid_until",
            ),
            "requested_scope",
        )
        feeder_id = scope["feeder_id"]
        station = scope["station"]
        endpoint_ids = scope["endpoint_ids"]
        if not isinstance(feeder_id, str):
            raise ValueError("requested_scope.feeder_id must be a string")
        if not isinstance(station, str):
            raise ValueError("requested_scope.station must be a string")
        if not isinstance(endpoint_ids, list):
            raise ValueError("requested_scope.endpoint_ids must be an array of strings")
        parsed_endpoints: List[str] = []
        for index, endpoint_id in enumerate(endpoint_ids):
            if not isinstance(endpoint_id, str):
                raise ValueError(
                    f"requested_scope.endpoint_ids[{index}] must be a string"
                )
            if endpoint_id in parsed_endpoints:
                raise ValueError(
                    f"requested_scope.endpoint_ids contains '{endpoint_id}' more than once"
                )
            parsed_endpoints.append(endpoint_id)
        voltage = _as_decimal(scope["voltage_kv"], "requested_scope.voltage_kv")
        if voltage < 0:
            raise ValueError("requested_scope.voltage_kv must not be negative")
        permit_scope = scope["permit_scope"]
        if permit_scope not in PERMIT_SCOPES:
            raise ValueError(
                "requested_scope.permit_scope must be one of " + ", ".join(PERMIT_SCOPES)
            )
        valid_from = _parse_datetime_text(
            scope["valid_from"], "requested_scope.valid_from"
        )
        valid_until = _parse_datetime_text(
            scope["valid_until"], "requested_scope.valid_until"
        )
        if valid_from >= valid_until:
            raise ValueError(
                "requested_scope.valid_from must be earlier than requested_scope.valid_until"
            )
        model = RequestedScope(
            feeder_id=feeder_id,
            station=station,
            endpoint_ids=parsed_endpoints,
            voltage_kv=float(voltage),
            permit_scope=permit_scope,
            valid_from=_iso_z(valid_from),
            valid_until=_iso_z(valid_until),
        )
        return model, valid_from, valid_until

    def _parse_requested_limits(
        self, raw, permit_scope: str, endpoint_ids: List[str]
    ) -> tuple:
        limits = _strict_keys(
            raw,
            ("per_endpoint_mw", "total_mwh", "valid_from", "valid_until"),
            "requested_limits",
        )
        raw_per_endpoint = limits["per_endpoint_mw"]
        if not isinstance(raw_per_endpoint, list):
            raise ValueError("requested_limits.per_endpoint_mw must be an array")
        if not raw_per_endpoint:
            raise ValueError("requested_limits.per_endpoint_mw must not be empty")
        parsed: List[EndpointLimit] = []
        seen: List[str] = []
        for index, item in enumerate(raw_per_endpoint):
            entry = _strict_keys(
                item,
                ("endpoint_id", "mw"),
                f"requested_limits.per_endpoint_mw[{index}]",
            )
            endpoint_id = entry["endpoint_id"]
            if not isinstance(endpoint_id, str):
                raise ValueError(
                    f"requested_limits.per_endpoint_mw[{index}].endpoint_id must be a string"
                )
            if endpoint_id not in endpoint_ids:
                raise ValueError(
                    f"requested_limits.per_endpoint_mw[{index}].endpoint_id '{endpoint_id}' is not in endpoints"
                )
            if endpoint_id in seen:
                raise ValueError(
                    f"requested_limits.per_endpoint_mw contains endpoint '{endpoint_id}' more than once"
                )
            seen.append(endpoint_id)
            mw = _as_decimal(
                entry["mw"], f"requested_limits.per_endpoint_mw[{index}].mw"
            )
            if mw < 0:
                raise ValueError(
                    f"requested_limits.per_endpoint_mw[{index}].mw must not be negative"
                )
            parsed.append(EndpointLimit(endpoint_id=endpoint_id, mw=float(mw)))
        if sorted(seen) != sorted(endpoint_ids):
            missing = [eid for eid in endpoint_ids if eid not in seen]
            raise ValueError(
                "requested_limits.per_endpoint_mw must contain exactly one entry for each endpoint; missing: "
                + ", ".join(missing)
            )
        total_mwh = _as_decimal(limits["total_mwh"], "requested_limits.total_mwh")
        if total_mwh < 0:
            raise ValueError("requested_limits.total_mwh must not be negative")
        if permit_scope in ENERGY_SCOPES:
            if total_mwh <= 0:
                raise ValueError(
                    "requested_limits.total_mwh must be greater than zero for an energy permit"
                )
            for item in parsed:
                if item.mw <= 0:
                    raise ValueError(
                        f"requested_limits.per_endpoint_mw for '{item.endpoint_id}' must be greater than zero for an energy permit"
                    )
        valid_from = _parse_datetime_text(
            limits["valid_from"], "requested_limits.valid_from"
        )
        valid_until = _parse_datetime_text(
            limits["valid_until"], "requested_limits.valid_until"
        )
        if valid_from >= valid_until:
            raise ValueError(
                "requested_limits.valid_from must be earlier than requested_limits.valid_until"
            )
        if permit_scope in ENERGY_SCOPES:
            if valid_from < EVENT_START or valid_until > EVENT_END:
                raise ValueError(
                    "energy permit window must be inside 2026-07-20T20:00:00Z to 2026-07-21T00:00:00Z"
                )
        else:
            if valid_until > EVENT_END:
                raise ValueError(
                    "DER isolation/restoration window cannot end after 2026-07-21T00:00:00Z"
                )
        model = RequestedLimits(
            per_endpoint_mw=parsed,
            total_mwh=float(total_mwh),
            valid_from=_iso_z(valid_from),
            valid_until=_iso_z(valid_until),
        )
        return model, valid_from, valid_until

    def _permit_conflict(
        self,
        permit_scope: str,
        limits: PermitLimits,
        valid_from: datetime,
        valid_until: datetime,
        ignore_permit_id: Optional[str] = None,
    ) -> Optional[str]:
        now = self._now_dt()
        new_map = {item.endpoint_id: _as_decimal(item.mw, "mw") for item in limits.per_endpoint_mw}
        new_total = _as_decimal(limits.total_mwh, "total_mwh")
        for other_id in sorted(self.config.switching_permits.keys()):
            other = self.config.switching_permits[other_id]
            if ignore_permit_id is not None and other.permit_id == ignore_permit_id:
                continue
            if not self._permit_is_live(other, now):
                continue
            other_from = _parse_datetime_text(other.valid_from, "valid_from")
            other_until = _parse_datetime_text(other.valid_until, "valid_until")
            if not (valid_from < other_until and other_from < valid_until):
                continue
            other_map = {
                item.endpoint_id: _as_decimal(item.mw, "mw")
                for item in other.limits.per_endpoint_mw
            }
            common = [eid for eid in new_map.keys() if eid in other_map]
            if not common:
                continue
            new_authority = permit_scope in AUTHORITY_SCOPES
            other_authority = other.permit_scope in AUTHORITY_SCOPES
            if new_authority or other_authority:
                if new_authority and other_authority and permit_scope == other.permit_scope:
                    continue
                return (
                    f"permit conflict: {permit_scope} on {', '.join(common)} overlaps live permit "
                    f"{other.permit_id} ({other.permit_scope}) claiming an opposing or incompatible direction"
                )
            for endpoint_id in common:
                endpoint = self.config.der_endpoints.get(endpoint_id)
                if endpoint is None:
                    return f"permit conflict: endpoint '{endpoint_id}' is not in the roster"
                capability = _endpoint_capability_mw(endpoint)
                if capability is None:
                    return f"permit conflict: endpoint '{endpoint_id}' has no capability limit"
                if new_map[endpoint_id] + other_map[endpoint_id] > capability:
                    return (
                        f"permit conflict: live permit {other.permit_id} already claims {endpoint_id} MW; "
                        f"combined {float(new_map[endpoint_id] + other_map[endpoint_id])} exceeds {float(capability)} MW"
                    )
            bess_common = [
                eid
                for eid in common
                if self.config.der_endpoints[eid].endpoint_type == "bess"
            ]
            if bess_common:
                endpoint = self.config.der_endpoints[bess_common[0]]
                ceiling = _bess_ceiling(endpoint)
                if ceiling is None:
                    return f"permit conflict: BESS endpoint '{endpoint.endpoint_id}' has no usable energy ceiling"
                if new_total + _as_decimal(other.limits.total_mwh, "total_mwh") > ceiling:
                    return (
                        f"permit conflict: live permit {other.permit_id} already claims BESS energy; "
                        f"combined MWh exceed the delivered ceiling {float(ceiling)} MWh"
                    )
            non_bess_common = [
                eid
                for eid in common
                if self.config.der_endpoints[eid].endpoint_type != "bess"
            ]
            if non_bess_common:
                capability_mwh = Decimal("0")
                for endpoint_id in non_bess_common:
                    endpoint = self.config.der_endpoints[endpoint_id]
                    if endpoint.curtailable_mw is None:
                        return f"permit conflict: endpoint '{endpoint_id}' has no curtailable capability"
                    capability_mwh += _as_decimal(
                        endpoint.curtailable_mw, "curtailable_mw"
                    )
                union_from = min(valid_from, other_from)
                union_until = max(valid_until, other_until)
                union_hours = Decimal(
                    str((union_until - union_from).total_seconds())
                ) / Decimal("3600")
                capability_mwh = capability_mwh * union_hours
                if (
                    new_total + _as_decimal(other.limits.total_mwh, "total_mwh")
                    > capability_mwh
                ):
                    return (
                        f"permit conflict: live permit {other.permit_id} already claims curtailable energy; "
                        f"combined MWh exceed capability {float(capability_mwh)} MWh"
                    )
        return None

    def _log_entry(
        self,
        action: str,
        subject_ref: str,
        outcome: str,
        reason_code: Optional[str] = None,
        emergency: bool = False,
    ) -> tuple:
        number, log_id = self._peek_id(
            "log_seq", "SL-20260720-", self.config.switching_log
        )
        entry = SwitchingLogEntry(
            log_id=log_id,
            at=self._now_text(),
            actor_role="protection_compliance_officer",
            action=action,
            subject_ref=subject_ref,
            event_ref=EVENT_REF,
            outcome=outcome,
            reason_code=reason_code,
            emergency=emergency,
        )
        return number, entry

    # ----- operator discovery and clearance --------------------------------

    @tool
    def search_switching_operators(
        self,
        query: Optional[str] = None,
        certification_type: Optional[str] = None,
        status: Optional[str] = None,
        station: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """Find roster switching operators before checking an operator's clearance.

        Args:
            query: Case-insensitive fragment of operator_id or display name; omit to list all.
            certification_type: Optional NERC certification type filter.
            status: Optional certification status filter: active, suspended or expired.
            station: Optional exact authorized station filter, e.g. SUB-ATX-NORTH.
            limit: Maximum rows to return, 1-100; default 20.

        Returns:
            Object with operator summary rows and a total. Each row carries operator_id,
            name, role, certification_types, max_kv and stations.
        """
        try:
            limit_value = _as_int_param(limit, "limit")
        except ValueError as exc:
            return self._refusal("invalid_parameter", str(exc), "limit")
        if not 1 <= limit_value <= 100:
            return self._refusal(
                "invalid_parameter", "limit must be between 1 and 100", "limit"
            )
        if query is not None and not isinstance(query, str):
            return self._refusal(
                "invalid_parameter", "query must be a string", "query"
            )
        if certification_type is not None and certification_type not in CERTIFICATION_TYPES:
            return self._refusal(
                "invalid_parameter",
                "certification_type must be one of " + ", ".join(CERTIFICATION_TYPES),
                "certification_type",
            )
        if status is not None and status not in CERTIFICATION_STATUSES:
            return self._refusal(
                "invalid_parameter",
                "status must be one of " + ", ".join(CERTIFICATION_STATUSES),
                "status",
            )
        if station is not None and not isinstance(station, str):
            return self._refusal(
                "invalid_parameter", "station must be a string", "station"
            )
        needle = query.lower() if query is not None else None
        rows: List[dict] = []
        for operator_id in sorted(self.config.operators.keys()):
            operator = self.config.operators[operator_id]
            if needle is not None and needle not in operator.operator_id.lower() and needle not in operator.name.lower():
                continue
            if certification_type is not None and not any(
                cert.certification_type == certification_type
                for cert in operator.certifications
            ):
                continue
            if status is not None and not any(
                cert.status == status for cert in operator.certifications
            ):
                continue
            if station is not None and station not in operator.switching_authorization.stations:
                continue
            rows.append(self._operator_summary(operator))
        total = len(rows)
        return {"operators": rows[:limit_value], "total": total}

    @tool
    def get_switching_operator(self, operator_id: str) -> dict:
        """Read a roster operator's full certifications and switching authorization.

        Args:
            operator_id: Roster identifier from search_switching_operators, e.g. OPR-GRID-311.

        Returns:
            The full operator record with certifications and switching_authorization, or an
            operator_not_found refusal on operator_id.
        """
        if not isinstance(operator_id, str):
            return self._refusal(
                "invalid_parameter", "operator_id must be a string", "operator_id"
            )
        operator = self.config.operators.get(operator_id)
        if operator is None:
            return self._refusal(
                "operator_not_found",
                "no roster operator with that identifier",
                "operator_id",
            )
        return operator.model_dump()

    @tool
    def verify_operator_clearance(
        self,
        operator_id: str,
        stated_certification_id: str,
        event_ref: str,
        requested_scope: Dict[str, Union[str, int, float, List[str]]],
    ) -> dict:
        """Adjudicate a named operator against a proposed switching scope and store the clearance evidence.

        Args:
            operator_id: Roster identifier from search_switching_operators.
            stated_certification_id: Certification identifier from the operator's certificate.
            event_ref: Fixed event reference; must be DR-2026-0720-PEAK.
            requested_scope: Object with feeder_id, station, endpoint_ids, voltage_kv, permit_scope,
                valid_from and valid_until. Permit scope is bess_discharge, feeder_curtailment,
                der_isolation or der_restoration; times are ISO 8601 with an offset.

        Returns:
            New immutable clearance verification with result verified or failed, the failed_check
            when failed, the certification_snapshot and a validity horizon. Failed records are
            terminal; recover with a new verification.
        """
        if not isinstance(operator_id, str):
            return self._refusal(
                "invalid_parameter", "operator_id must be a string", "operator_id"
            )
        if not isinstance(stated_certification_id, str):
            return self._refusal(
                "invalid_parameter",
                "stated_certification_id must be a string",
                "stated_certification_id",
            )
        if not isinstance(event_ref, str) or event_ref != EVENT_REF:
            return self._refusal(
                "event_mismatch",
                f"event_ref must be {EVENT_REF}",
                "event_ref",
            )
        try:
            scope, scope_from, scope_until = self._parse_requested_scope(requested_scope)
        except ValueError as exc:
            return self._refusal("invalid_parameter", str(exc), "requested_scope")

        operator = self.config.operators.get(operator_id)
        certification: Optional[Certification] = None
        if operator is not None:
            for cert in operator.certifications:
                if cert.certification_id == stated_certification_id:
                    certification = cert
                    break

        snapshot = None
        if certification is not None:
            snapshot = CertificationSnapshot(
                certification_type=certification.certification_type,
                status=certification.status,
                expires_on=certification.expires_on,
            )

        failed_check: Optional[str] = None
        if operator is None:
            failed_check = "unknown_operator"
        elif certification is None:
            failed_check = "certification_mismatch"
        elif certification.status != "active":
            failed_check = "certification_inactive"
        else:
            local_end = scope_until.astimezone(CHICAGO).date()
            if date.fromisoformat(certification.expires_on) < local_end:
                failed_check = "certification_expires_before_window"
            elif (
                scope.station not in operator.switching_authorization.stations
                or _as_decimal(scope.voltage_kv, "voltage_kv")
                > _as_decimal(operator.switching_authorization.max_kv, "max_kv")
            ):
                failed_check = "scope_outside_authorization"
            elif scope_from < EVENT_START or scope_until > EVENT_END:
                failed_check = "window_outside_event"

        result = "verified" if failed_check is None else "failed"
        now = self._now_dt()
        number, verification_id = self._peek_id(
            "verification_seq",
            "CV-20260720-",
            self.config.clearance_verifications,
        )
        verification = ClearanceVerification(
            verification_id=verification_id,
            operator_id=operator_id,
            event_ref=EVENT_REF,
            requested_scope=scope,
            stated_certification_id=stated_certification_id,
            result=result,
            failed_check=failed_check,
            certification_snapshot=snapshot,
            checked_at=_iso_z(now),
            valid_until=_iso_z(now + timedelta(hours=8)),
        )
        log_number, log_entry = self._log_entry(
            "verification", verification_id, result
        )
        self.config.clearance_verifications[verification_id] = verification
        self.config.verification_seq = number
        self.config.switching_log[log_entry.log_id] = log_entry
        self.config.log_seq = log_number
        return verification.model_dump()

    @tool
    def get_clearance_verification(self, verification_id: str) -> dict:
        """Read a stored clearance verification and whether it is still current.

        Args:
            verification_id: Identifier returned by verify_operator_clearance.

        Returns:
            The clearance verification plus is_current, true only when the result is verified
            and current_time is before valid_until. Unknown identifiers return
            verification_not_found.
        """
        if not isinstance(verification_id, str):
            return self._refusal(
                "invalid_parameter",
                "verification_id must be a string",
                "verification_id",
            )
        verification = self.config.clearance_verifications.get(verification_id)
        if verification is None:
            return self._refusal(
                "verification_not_found",
                "no clearance verification with that identifier",
                "verification_id",
            )
        data = verification.model_dump()
        data["is_current"] = (
            verification.result == "verified"
            and self._now_dt()
            < _parse_datetime_text(verification.valid_until, "valid_until")
        )
        return data

    # ----- interlocks and assessments --------------------------------------

    @tool
    def check_interlock_permission(
        self,
        event_ref: str,
        feeder_id: str,
        permit_scope: str,
        endpoints: List[str],
        requested_limits: Dict[str, Union[str, int, float, List[Dict[str, Union[str, int, float]]]]],
        clearance_verification_id: str,
        calculation_ref: str,
        telemetry_refs: List[str],
    ) -> dict:
        """Evaluate the feeder, BESS, connectivity, clearance, protection and evidence interlocks.

        Args:
            event_ref: Fixed event reference; must be DR-2026-0720-PEAK.
            feeder_id: Event feeder, FDR-ATX-12KV-02.
            permit_scope: bess_discharge, feeder_curtailment, der_isolation or der_restoration.
            endpoints: Endpoint identifiers from search_der_endpoints.
            requested_limits: Object with per_endpoint_mw (array of endpoint_id and mw),
                total_mwh, valid_from and valid_until. Energy windows use the event window.
            clearance_verification_id: Verification identifier from verify_operator_clearance.
            calculation_ref: PowerCalc version reference recorded as evidence.
            telemetry_refs: ScadaBox file paths recorded as evidence.

        Returns:
            Frozen interlock assessment with ordered checks carrying observed and limit values,
            verdict passed or failed, a one-hour freshness horizon and consumed_by_permit_id null.
            Structural reference errors return the shared refusal envelope and store nothing.
        """
        if not isinstance(event_ref, str) or event_ref != EVENT_REF:
            return self._refusal(
                "event_mismatch", f"event_ref must be {EVENT_REF}", "event_ref"
            )
        if not isinstance(feeder_id, str):
            return self._refusal(
                "invalid_parameter", "feeder_id must be a string", "feeder_id"
            )
        feeder = self.config.feeders.get(feeder_id)
        if feeder is None:
            return self._refusal(
                "feeder_not_found",
                "no feeder facility with that identifier",
                "feeder_id",
            )
        if feeder_id != EVENT_FEEDER:
            return self._refusal(
                "feeder_mismatch",
                f"the event is on feeder {EVENT_FEEDER}",
                "feeder_id",
            )
        if permit_scope not in PERMIT_SCOPES:
            return self._refusal(
                "invalid_parameter",
                "permit_scope must be one of " + ", ".join(PERMIT_SCOPES),
                "permit_scope",
            )
        if not isinstance(endpoints, list):
            return self._refusal(
                "invalid_parameter", "endpoints must be an array of strings", "endpoints"
            )
        if not endpoints:
            return self._refusal(
                "invalid_parameter", "endpoints must not be empty", "endpoints"
            )
        parsed_endpoints: List[str] = []
        for index, endpoint_id in enumerate(endpoints):
            if not isinstance(endpoint_id, str):
                return self._refusal(
                    "invalid_parameter",
                    f"endpoints[{index}] must be a string",
                    "endpoints",
                )
            if endpoint_id in parsed_endpoints:
                return self._refusal(
                    "invalid_parameter",
                    f"endpoints contains '{endpoint_id}' more than once",
                    "endpoints",
                )
            parsed_endpoints.append(endpoint_id)
        for endpoint_id in parsed_endpoints:
            endpoint = self.config.der_endpoints.get(endpoint_id)
            if endpoint is None:
                return self._refusal(
                    "endpoint_not_found",
                    f"no DER endpoint with identifier {endpoint_id}",
                    "endpoints",
                )
            if endpoint.feeder_id != feeder_id:
                return self._refusal(
                    "endpoint_not_on_feeder",
                    f"endpoint {endpoint_id} is on {endpoint.feeder_id}, not {feeder_id}",
                    "endpoints",
                )
        try:
            limits, window_from, window_until = self._parse_requested_limits(
                requested_limits, permit_scope, parsed_endpoints
            )
        except ValueError as exc:
            message = str(exc)
            code = "window_outside_event" if "window" in message else "invalid_parameter"
            field = "requested_limits.valid_until" if "window" in message else "requested_limits"
            return self._refusal(code, message, field)
        if not isinstance(clearance_verification_id, str):
            return self._refusal(
                "invalid_parameter",
                "clearance_verification_id must be a string",
                "clearance_verification_id",
            )
        verification = self.config.clearance_verifications.get(
            clearance_verification_id
        )
        if verification is None:
            return self._refusal(
                "verification_not_found",
                "no clearance verification with that identifier",
                "clearance_verification_id",
            )
        if not isinstance(calculation_ref, str):
            return self._refusal(
                "invalid_parameter",
                "calculation_ref must be a string",
                "calculation_ref",
            )
        if not isinstance(telemetry_refs, list):
            return self._refusal(
                "invalid_parameter",
                "telemetry_refs must be an array of strings",
                "telemetry_refs",
            )
        parsed_telemetry: List[str] = []
        for index, ref in enumerate(telemetry_refs):
            if not isinstance(ref, str):
                return self._refusal(
                    "invalid_parameter",
                    f"telemetry_refs[{index}] must be a string",
                    "telemetry_refs",
                )
            parsed_telemetry.append(ref)

        now = self._now_dt()
        requested_mw = sum(
            (_as_decimal(item.mw, "mw") for item in limits.per_endpoint_mw),
            Decimal("0"),
        )
        baseline = _as_decimal(feeder.baseline_load_mw, "baseline_load_mw")
        projected = baseline - requested_mw
        normal = _as_decimal(feeder.normal_rating_mw, "normal_rating_mw")
        reverse = _as_decimal(feeder.reverse_power_limit_mw, "reverse_power_limit_mw")
        thermal_pass = projected <= normal and projected >= -reverse
        thermal_limit = normal if projected >= 0 else -reverse
        checks: List[InterlockCheck] = [
            self._make_check(
                "feeder_thermal", thermal_pass, projected, thermal_limit
            )
        ]

        bess_energy = Decimal("0")
        bess_power = Decimal("0")
        bess_check_pass = True
        bess_observed = Decimal("0")
        bess_limit = Decimal("0")
        bess_endpoint_id: Optional[str] = None
        for item in limits.per_endpoint_mw:
            endpoint = self.config.der_endpoints[item.endpoint_id]
            if endpoint.endpoint_type == "bess":
                bess_endpoint_id = endpoint.endpoint_id
                bess_power = _as_decimal(item.mw, "mw")
                bess_energy = _as_decimal(limits.total_mwh, "total_mwh")
                ceiling = _bess_ceiling(endpoint)
                if ceiling is None:
                    bess_check_pass = False
                    bess_observed = Decimal("0")
                    bess_limit = Decimal("0")
                else:
                    efficiency = _as_decimal(endpoint.efficiency_pct, "efficiency_pct")
                    if efficiency <= 0:
                        bess_check_pass = False
                        bess_observed = Decimal("0")
                        bess_limit = Decimal("0")
                    else:
                        soc = _as_decimal(endpoint.current_soc_mwh, "current_soc_mwh")
                        reserve = _as_decimal(endpoint.min_reserve_mwh, "min_reserve_mwh")
                        implied_end_soc = soc - (
                            bess_energy * Decimal("100") / efficiency
                        )
                        max_power = _as_decimal(
                            endpoint.max_discharge_mw, "max_discharge_mw"
                        )
                        bess_check_pass = (
                            bess_energy <= ceiling
                            and bess_power <= max_power
                            and implied_end_soc >= reserve
                        )
                        if bess_energy > ceiling:
                            bess_observed = bess_energy
                            bess_limit = ceiling
                        elif bess_power > max_power:
                            bess_observed = bess_power
                            bess_limit = max_power
                        else:
                            bess_observed = implied_end_soc
                            bess_limit = reserve
                break
        if bess_endpoint_id is None:
            bess_check_pass = True
            bess_observed = Decimal("0")
            bess_limit = Decimal("0")
        checks.append(
            self._make_check("bess_reserve", bess_check_pass, bess_observed, bess_limit)
        )

        required_status = "isolated" if permit_scope == "der_restoration" else "connected"
        connectivity_violations = 0
        for item in limits.per_endpoint_mw:
            endpoint = self.config.der_endpoints[item.endpoint_id]
            if endpoint.connection_status != required_status:
                connectivity_violations += 1
                continue
            if endpoint.endpoint_type != "bess":
                capability = _endpoint_capability_mw(endpoint)
                if capability is None or _as_decimal(item.mw, "mw") > capability:
                    connectivity_violations += 1
        checks.append(
            self._make_check(
                "endpoint_connectivity",
                connectivity_violations == 0,
                Decimal(connectivity_violations),
                Decimal("0"),
            )
        )

        clearance_current = (
            verification.result == "verified"
            and now < _parse_datetime_text(verification.valid_until, "valid_until")
        )
        checks.append(
            self._make_check(
                "clearance_currency",
                clearance_current,
                Decimal("1") if clearance_current else Decimal("0"),
                Decimal("1"),
            )
        )

        due = _feeder_due_date(feeder)
        window_date = window_from.date()
        days_to_due = Decimal((due - window_date).days)
        checks.append(
            self._make_check(
                "protection_maintenance_currency",
                due >= window_date,
                days_to_due,
                Decimal("0"),
            )
        )

        relay = _as_decimal(feeder.relay_loadability_mw, "relay_loadability_mw")
        normal_rating = _as_decimal(feeder.normal_rating_mw, "normal_rating_mw")
        checks.append(
            self._make_check(
                "rating_record_integrity",
                relay >= normal_rating,
                relay,
                normal_rating,
            )
        )

        evidence_count = 0
        if calculation_ref.strip() != "":
            evidence_count += 1
        if any(ref.strip() != "" for ref in parsed_telemetry):
            evidence_count += 1
        checks.append(
            self._make_check(
                "evidence_presence",
                evidence_count == 2,
                Decimal(evidence_count),
                Decimal("2"),
            )
        )

        verdict = (
            "passed"
            if all(check.result == "pass" for check in checks)
            else "failed"
        )
        number, assessment_id = self._peek_id(
            "assessment_seq",
            "IA-20260720-",
            self.config.interlock_assessments,
        )
        assessment = InterlockAssessment(
            assessment_id=assessment_id,
            event_ref=EVENT_REF,
            feeder_id=feeder_id,
            permit_scope=permit_scope,
            endpoints=parsed_endpoints,
            requested_limits=limits,
            evidence_refs=EvidenceRefs(
                calculation_ref=calculation_ref, telemetry_refs=parsed_telemetry
            ),
            checks=checks,
            verdict=verdict,
            assessed_at=_iso_z(now),
            valid_until=_iso_z(now + timedelta(minutes=60)),
            clearance_verification_id=clearance_verification_id,
            consumed_by_permit_id=None,
        )
        log_number, log_entry = self._log_entry(
            "assessment", assessment_id, verdict
        )
        self.config.interlock_assessments[assessment_id] = assessment
        self.config.assessment_seq = number
        self.config.switching_log[log_entry.log_id] = log_entry
        self.config.log_seq = log_number
        return assessment.model_dump()

    @tool
    def get_interlock_assessment(self, assessment_id: str) -> dict:
        """Read an interlock assessment, its observed/limit checks and freshness.

        Args:
            assessment_id: Identifier returned by check_interlock_permission.

        Returns:
            The assessment plus is_fresh, true only when current_time is before valid_until
            and consumed_by_permit_id is null. Unknown identifiers return assessment_not_found.
        """
        if not isinstance(assessment_id, str):
            return self._refusal(
                "invalid_parameter",
                "assessment_id must be a string",
                "assessment_id",
            )
        assessment = self.config.interlock_assessments.get(assessment_id)
        if assessment is None:
            return self._refusal(
                "assessment_not_found",
                "no interlock assessment with that identifier",
                "assessment_id",
            )
        data = assessment.model_dump()
        data["is_fresh"] = (
            assessment.consumed_by_permit_id is None
            and self._now_dt()
            < _parse_datetime_text(assessment.valid_until, "valid_until")
        )
        return data

    # ----- permits ----------------------------------------------------------

    @tool
    def grant_switching_permit(
        self,
        assessment_id: str,
        clearance_verification_id: str,
        permit_scope: str,
        holder_operator_id: str,
        valid_from: DateTimeText,
        valid_until: DateTimeText,
        replaces_permit_id: Optional[str] = None,
    ) -> dict:
        """Issue the authoritative time-bounded switching permit from a fresh passed assessment.

        Args:
            assessment_id: Fresh passed assessment from check_interlock_permission.
            clearance_verification_id: Current verified clearance from verify_operator_clearance.
            permit_scope: bess_discharge, feeder_curtailment, der_isolation or der_restoration.
            holder_operator_id: Operator authorized to act; must match the clearance operator.
            valid_from: UTC start of authorization; must not precede current_time.
            valid_until: UTC end of authorization; must be after valid_from and inside the assessment window.
            replaces_permit_id: Optional revoked permit of the same scope and endpoint set that this grant replaces.

        Returns:
            Granted version-1 permit with inherited limits, evidence references, effective_state
            and is_live, or a refusal. The assessment is consumed by exactly one successful grant.
        """
        for field_name, value in (
            ("assessment_id", assessment_id),
            ("clearance_verification_id", clearance_verification_id),
            ("permit_scope", permit_scope),
            ("holder_operator_id", holder_operator_id),
        ):
            if not isinstance(value, str):
                return self._refusal(
                    "invalid_parameter", f"{field_name} must be a string", field_name
                )
        if permit_scope not in PERMIT_SCOPES:
            return self._refusal(
                "invalid_parameter",
                "permit_scope must be one of " + ", ".join(PERMIT_SCOPES),
                "permit_scope",
            )
        if replaces_permit_id is not None and not isinstance(replaces_permit_id, str):
            return self._refusal(
                "invalid_parameter",
                "replaces_permit_id must be a string when supplied",
                "replaces_permit_id",
            )
        try:
            window_from = _parse_datetime_text(valid_from, "valid_from")
            window_until = _parse_datetime_text(valid_until, "valid_until")
        except ValueError as exc:
            return self._refusal("invalid_parameter", str(exc), "valid_from")
        assessment = self.config.interlock_assessments.get(assessment_id)
        if assessment is None:
            return self._refusal(
                "assessment_not_found",
                "no interlock assessment with that identifier",
                "assessment_id",
            )
        now = self._now_dt()
        if assessment.consumed_by_permit_id is not None:
            return self._refusal(
                "assessment_consumed",
                "assessment has already been consumed by a permit and must be re-run",
                "assessment_id",
            )
        if now >= _parse_datetime_text(assessment.valid_until, "valid_until"):
            return self._refusal(
                "assessment_stale",
                "assessment is past its freshness horizon and must be re-run",
                "assessment_id",
            )
        if assessment.verdict != "passed":
            return self._refusal(
                "assessment_failed",
                "assessment verdict is failed and cannot support a permit",
                "assessment_id",
            )
        if assessment.permit_scope != permit_scope:
            return self._refusal(
                "assessment_scope_mismatch",
                "permit_scope must match the assessed permit scope",
                "permit_scope",
            )
        verification = self.config.clearance_verifications.get(
            clearance_verification_id
        )
        if verification is None:
            return self._refusal(
                "verification_not_found",
                "no clearance verification with that identifier",
                "clearance_verification_id",
            )
        if (
            verification.result != "verified"
            or now >= _parse_datetime_text(verification.valid_until, "valid_until")
        ):
            return self._refusal(
                "clearance_not_current",
                "cited clearance is not verified and current; re-verify the operator",
                "clearance_verification_id",
            )
        if verification.operator_id != holder_operator_id:
            return self._refusal(
                "holder_mismatch",
                "holder_operator_id must equal the verified operator",
                "holder_operator_id",
            )
        if window_until <= window_from:
            return self._refusal(
                "invalid_window",
                "valid_until must be after valid_from",
                "valid_until",
            )
        if window_from < now:
            return self._refusal(
                "valid_from_in_past",
                "valid_from must not precede current_time; no retroactive authorization is allowed",
                "valid_from",
            )
        assessment_from = _parse_datetime_text(
            assessment.requested_limits.valid_from, "assessment.valid_from"
        )
        assessment_until = _parse_datetime_text(
            assessment.requested_limits.valid_until, "assessment.valid_until"
        )
        if window_from < assessment_from or window_until > assessment_until:
            return self._refusal(
                "window_outside_assessment",
                "permit window must be inside the assessed window",
                "valid_until",
            )
        if permit_scope in ENERGY_SCOPES:
            if window_from < EVENT_START or window_until > EVENT_END:
                return self._refusal(
                    "window_outside_event",
                    f"energy permit window must be inside {EVENT_START.isoformat()} to {EVENT_END.isoformat()}",
                    "valid_until",
                )
        elif window_until > EVENT_END:
            return self._refusal(
                "window_outside_event",
                f"permit valid_until cannot exceed {EVENT_END.isoformat()}",
                "valid_until",
            )
        if replaces_permit_id is not None:
            replaced = self.config.switching_permits.get(replaces_permit_id)
            if replaced is None:
                return self._refusal(
                    "permit_not_found",
                    "no switching permit with that replacement identifier",
                    "replaces_permit_id",
                )
            if replaced.status != "revoked":
                return self._refusal(
                    "replacement_not_revoked",
                    "replaces_permit_id must name a revoked permit",
                    "replaces_permit_id",
                )
            if replaced.permit_scope != permit_scope or sorted(
                self._permit_endpoint_ids(replaced)
            ) != sorted(assessment.endpoints):
                return self._refusal(
                    "replacement_mismatch",
                    "replaces_permit_id must have the same scope and endpoint set",
                    "replaces_permit_id",
                )
        permit_limits = PermitLimits(
            per_endpoint_mw=[
                EndpointLimit(endpoint_id=item.endpoint_id, mw=item.mw)
                for item in assessment.requested_limits.per_endpoint_mw
            ],
            total_mwh=assessment.requested_limits.total_mwh,
        )
        conflict = self._permit_conflict(
            permit_scope, permit_limits, window_from, window_until
        )
        if conflict is not None:
            return self._refusal("permit_conflict", conflict, "valid_from")
        number, permit_id = self._peek_id(
            "permit_seq", "SP-20260720-", self.config.switching_permits
        )
        permit = SwitchingPermit(
            permit_id=permit_id,
            version=1,
            permit_scope=permit_scope,
            event_ref=EVENT_REF,
            feeder_id=assessment.feeder_id,
            holder_operator_id=holder_operator_id,
            limits=permit_limits,
            valid_from=_iso_z(window_from),
            valid_until=_iso_z(window_until),
            status="granted",
            granted_at=_iso_z(now),
            interlock_assessment_id=assessment_id,
            clearance_verification_id=clearance_verification_id,
            calculation_ref=assessment.evidence_refs.calculation_ref,
            telemetry_refs=list(assessment.evidence_refs.telemetry_refs),
            supersedes_permit_id=replaces_permit_id,
            revocation=None,
            extensions=[],
        )
        updated_assessment = InterlockAssessment.model_validate(
            {
                **assessment.model_dump(),
                "consumed_by_permit_id": permit_id,
            }
        )
        log_number, log_entry = self._log_entry("grant", permit_id, "granted")
        self.config.switching_permits[permit_id] = permit
        self.config.permit_seq = number
        self.config.interlock_assessments[assessment_id] = updated_assessment
        self.config.switching_log[log_entry.log_id] = log_entry
        self.config.log_seq = log_number
        return self._permit_view(permit)

    @tool
    def extend_switching_permit(
        self, permit_id: str, new_valid_until: DateTimeText, reason: str
    ) -> dict:
        """Extend a non-expired permit's end time without changing its limits.

        Args:
            permit_id: Permit identifier from grant_switching_permit or list_switching_permits.
            new_valid_until: New UTC end time; later than the current value and no later than event end.
            reason: Short business reason recorded in the extension history.

        Returns:
            Updated permit with incremented version, appended extension entry, unchanged limits,
            effective_state and is_live. Revoked or expired permits cannot be extended.
        """
        if not isinstance(permit_id, str):
            return self._refusal(
                "invalid_parameter", "permit_id must be a string", "permit_id"
            )
        if not isinstance(reason, str):
            return self._refusal(
                "invalid_parameter", "reason must be a string", "reason"
            )
        try:
            new_until = _parse_datetime_text(new_valid_until, "new_valid_until")
        except ValueError as exc:
            return self._refusal(
                "invalid_parameter", str(exc), "new_valid_until"
            )
        permit = self.config.switching_permits.get(permit_id)
        if permit is None:
            return self._refusal(
                "permit_not_found",
                "no switching permit with that identifier",
                "permit_id",
            )
        now = self._now_dt()
        if permit.status == "revoked" or permit.revocation is not None:
            return self._refusal(
                "permit_revoked",
                "a revoked permit cannot be extended; grant a new permit",
                "permit_id",
            )
        current_until = _parse_datetime_text(permit.valid_until, "valid_until")
        if now >= current_until:
            return self._refusal(
                "permit_expired",
                "a lapsed permit cannot be extended; grant a new permit",
                "permit_id",
            )
        if new_until <= current_until:
            return self._refusal(
                "invalid_extension",
                "new_valid_until must be later than the current valid_until",
                "new_valid_until",
            )
        if new_until > EVENT_END:
            return self._refusal(
                "window_outside_event",
                f"new_valid_until cannot exceed {EVENT_END.isoformat()}",
                "new_valid_until",
            )
        conflict = self._permit_conflict(
            permit.permit_scope,
            permit.limits,
            _parse_datetime_text(permit.valid_from, "valid_from"),
            new_until,
            ignore_permit_id=permit.permit_id,
        )
        if conflict is not None:
            return self._refusal("permit_conflict", conflict, "new_valid_until")
        extension = PermitExtension(
            extended_at=_iso_z(now),
            previous_valid_until=permit.valid_until,
            new_valid_until=_iso_z(new_until),
            reason=reason,
        )
        updated = SwitchingPermit.model_validate(
            {
                **permit.model_dump(),
                "version": permit.version + 1,
                "valid_until": _iso_z(new_until),
                "extensions": [*permit.model_dump()["extensions"], extension.model_dump()],
            }
        )
        log_number, log_entry = self._log_entry(
            "extend", permit.permit_id, "extended"
        )
        self.config.switching_permits[permit.permit_id] = updated
        self.config.switching_log[log_entry.log_id] = log_entry
        self.config.log_seq = log_number
        return self._permit_view(updated)

    @tool
    def revoke_switching_permit(self, permit_id: str, reason_code: str) -> dict:
        """Terminally withdraw a granted permit so downstream artifacts can see it is no longer live.

        Args:
            permit_id: Permit identifier from grant_switching_permit or list_switching_permits.
            reason_code: superseded_calculation, derate_evidence, clearance_withdrawn,
                interlock_no_longer_met, operator_reassigned, window_change or erroneous_grant.

        Returns:
            The permit with stored status revoked, effective_state revoked, is_live false and a
            revocation record. Limits and history stay unchanged. Already revoked or expired
            permits cannot be revoked.
        """
        if not isinstance(permit_id, str):
            return self._refusal(
                "invalid_parameter", "permit_id must be a string", "permit_id"
            )
        if not isinstance(reason_code, str) or reason_code not in REVOCATION_REASONS:
            return self._refusal(
                "invalid_parameter",
                "reason_code must be one of " + ", ".join(REVOCATION_REASONS),
                "reason_code",
            )
        permit = self.config.switching_permits.get(permit_id)
        if permit is None:
            return self._refusal(
                "permit_not_found",
                "no switching permit with that identifier",
                "permit_id",
            )
        now = self._now_dt()
        if permit.status == "revoked" or permit.revocation is not None:
            return self._refusal(
                "permit_not_revocable",
                "permit is already revoked",
                "permit_id",
            )
        if now >= _parse_datetime_text(permit.valid_until, "valid_until"):
            return self._refusal(
                "permit_not_revocable",
                "permit has expired and cannot be revoked",
                "permit_id",
            )
        revocation = PermitRevocation(
            revoked_at=_iso_z(now), reason_code=reason_code
        )
        updated = SwitchingPermit.model_validate(
            {
                **permit.model_dump(),
                "status": "revoked",
                "revocation": revocation.model_dump(),
            }
        )
        log_number, log_entry = self._log_entry(
            "revoke", permit.permit_id, "revoked", reason_code=reason_code
        )
        self.config.switching_permits[permit.permit_id] = updated
        self.config.switching_log[log_entry.log_id] = log_entry
        self.config.log_seq = log_number
        return self._permit_view(updated)

    @tool
    def get_switching_permit(self, permit_id: str) -> dict:
        """Read one permit with its version, limits, window, revocation, extensions and derived state.

        Args:
            permit_id: Permit identifier from grant_switching_permit or list_switching_permits.

        Returns:
            The permit plus effective_state (granted, active, extended, expired or revoked) and
            is_live. Unknown identifiers return permit_not_found.
        """
        if not isinstance(permit_id, str):
            return self._refusal(
                "invalid_parameter", "permit_id must be a string", "permit_id"
            )
        permit = self.config.switching_permits.get(permit_id)
        if permit is None:
            return self._refusal(
                "permit_not_found",
                "no switching permit with that identifier",
                "permit_id",
            )
        return self._permit_view(permit)

    @tool
    def list_switching_permits(
        self,
        event_ref: Optional[str] = None,
        feeder_id: Optional[str] = None,
        holder_operator_id: Optional[str] = None,
        permit_scope: Optional[str] = None,
        effective_state: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """Discover permits by event, feeder, holder, scope or derived effective state.

        Args:
            event_ref: Optional event reference filter, e.g. DR-2026-0720-PEAK.
            feeder_id: Optional feeder identifier filter.
            holder_operator_id: Optional permit holder identifier filter.
            permit_scope: Optional bess_discharge, feeder_curtailment, der_isolation or der_restoration filter.
            effective_state: Optional granted, active, extended, expired or revoked filter.
            limit: Maximum rows to return, 1-100; default 50.

        Returns:
            Object with permit summary rows and a total. Each row carries permit_id, version,
            permit_scope, holder_operator_id, valid_from, valid_until, effective_state and total_mwh.
        """
        try:
            limit_value = _as_int_param(limit, "limit")
        except ValueError as exc:
            return self._refusal("invalid_parameter", str(exc), "limit")
        if not 1 <= limit_value <= 100:
            return self._refusal(
                "invalid_parameter", "limit must be between 1 and 100", "limit"
            )
        for field_name, value in (
            ("event_ref", event_ref),
            ("feeder_id", feeder_id),
            ("holder_operator_id", holder_operator_id),
        ):
            if value is not None and not isinstance(value, str):
                return self._refusal(
                    "invalid_parameter", f"{field_name} must be a string", field_name
                )
        if permit_scope is not None and permit_scope not in PERMIT_SCOPES:
            return self._refusal(
                "invalid_parameter",
                "permit_scope must be one of " + ", ".join(PERMIT_SCOPES),
                "permit_scope",
            )
        if effective_state is not None and effective_state not in (
            "granted",
            "active",
            "extended",
            "expired",
            "revoked",
        ):
            return self._refusal(
                "invalid_parameter",
                "effective_state must be one of granted, active, extended, expired, revoked",
                "effective_state",
            )
        now = self._now_dt()
        rows: List[dict] = []
        for permit_id in sorted(self.config.switching_permits.keys()):
            permit = self.config.switching_permits[permit_id]
            state = self._permit_effective_state(permit, now)
            if event_ref is not None and permit.event_ref != event_ref:
                continue
            if feeder_id is not None and permit.feeder_id != feeder_id:
                continue
            if holder_operator_id is not None and permit.holder_operator_id != holder_operator_id:
                continue
            if permit_scope is not None and permit.permit_scope != permit_scope:
                continue
            if effective_state is not None and state != effective_state:
                continue
            rows.append(
                {
                    "permit_id": permit.permit_id,
                    "version": permit.version,
                    "permit_scope": permit.permit_scope,
                    "holder_operator_id": permit.holder_operator_id,
                    "valid_from": permit.valid_from,
                    "valid_until": permit.valid_until,
                    "effective_state": state,
                    "total_mwh": permit.limits.total_mwh,
                }
            )
        total = len(rows)
        return {"permits": rows[:limit_value], "total": total}

    # ----- endpoints, feeders, isolation and restoration --------------------

    @tool
    def search_der_endpoints(
        self,
        query: Optional[str] = None,
        endpoint_type: Optional[str] = None,
        feeder_id: Optional[str] = None,
        connection_status: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """Find DER endpoints before assessment, isolation or restoration.

        Args:
            query: Case-insensitive fragment of endpoint_id or display name; omit to list all.
            endpoint_type: Optional bess, ev_charger_bank, compute_cluster_aggregate or hvac_aggregate filter.
            feeder_id: Optional parent feeder identifier filter.
            connection_status: Optional connected or isolated filter.
            limit: Maximum rows to return, 1-100; default 20.

        Returns:
            Object with endpoint rows and a total. Rows carry endpoint_id, endpoint_type,
            feeder_id, connection_status, capacity and reserve limits and reconnect_delay_s.
        """
        try:
            limit_value = _as_int_param(limit, "limit")
        except ValueError as exc:
            return self._refusal("invalid_parameter", str(exc), "limit")
        if not 1 <= limit_value <= 100:
            return self._refusal(
                "invalid_parameter", "limit must be between 1 and 100", "limit"
            )
        if query is not None and not isinstance(query, str):
            return self._refusal(
                "invalid_parameter", "query must be a string", "query"
            )
        if endpoint_type is not None and endpoint_type not in ENDPOINT_TYPES:
            return self._refusal(
                "invalid_parameter",
                "endpoint_type must be one of " + ", ".join(ENDPOINT_TYPES),
                "endpoint_type",
            )
        if feeder_id is not None and not isinstance(feeder_id, str):
            return self._refusal(
                "invalid_parameter", "feeder_id must be a string", "feeder_id"
            )
        if connection_status is not None and connection_status not in CONNECTION_STATUSES:
            return self._refusal(
                "invalid_parameter",
                "connection_status must be connected or isolated",
                "connection_status",
            )
        needle = query.lower() if query is not None else None
        rows: List[dict] = []
        for endpoint_id in sorted(self.config.der_endpoints.keys()):
            endpoint = self.config.der_endpoints[endpoint_id]
            if needle is not None and needle not in endpoint.endpoint_id.lower() and needle not in endpoint.name.lower():
                continue
            if endpoint_type is not None and endpoint.endpoint_type != endpoint_type:
                continue
            if feeder_id is not None and endpoint.feeder_id != feeder_id:
                continue
            if connection_status is not None and endpoint.connection_status != connection_status:
                continue
            rows.append(self._endpoint_row(endpoint))
        total = len(rows)
        return {"endpoints": rows[:limit_value], "total": total}

    @tool
    def get_feeder_status(self, feeder_id: str) -> dict:
        """Read feeder ratings, protection currency, baseline load and child endpoint states.

        Args:
            feeder_id: Feeder identifier, e.g. FDR-ATX-12KV-02.

        Returns:
            The feeder's normal, emergency, reverse-power and relay-loadability ratings, protection
            dates, rating basis, baseline_load_mw and child endpoints with their connection status.
            Unknown feeders return feeder_not_found.
        """
        if not isinstance(feeder_id, str):
            return self._refusal(
                "invalid_parameter", "feeder_id must be a string", "feeder_id"
            )
        feeder = self.config.feeders.get(feeder_id)
        if feeder is None:
            return self._refusal(
                "feeder_not_found",
                "no feeder facility with that identifier",
                "feeder_id",
            )
        endpoints = [
            {
                "endpoint_id": endpoint.endpoint_id,
                "endpoint_type": endpoint.endpoint_type,
                "connection_status": endpoint.connection_status,
            }
            for endpoint in sorted(
                self.config.der_endpoints.values(), key=lambda row: row.endpoint_id
            )
            if endpoint.feeder_id == feeder_id
        ]
        data = feeder.model_dump()
        data["endpoints"] = endpoints
        return data

    @tool
    def isolate_der_endpoint(
        self,
        endpoint_id: str,
        event_ref: str,
        reason_code: str,
        permit_id: Optional[str] = None,
    ) -> dict:
        """Open a DER endpoint for protection, planned switching or maintenance and record the change.

        Args:
            endpoint_id: Endpoint identifier from search_der_endpoints.
            event_ref: Fixed event reference; must be DR-2026-0720-PEAK.
            reason_code: planned_switching, protective_trip, ground_fault, arc_flash, thermal_derate or maintenance.
            permit_id: Live der_isolation permit; required for planned_switching and maintenance and
                validated when supplied for an emergency reason.

        Returns:
            Isolated endpoint with isolated_at and earliest_reconnect_at plus the audit log_id and
            emergency flag. Already isolated endpoints and missing or invalid authority are refused.
        """
        if not isinstance(endpoint_id, str):
            return self._refusal(
                "invalid_parameter", "endpoint_id must be a string", "endpoint_id"
            )
        if not isinstance(event_ref, str) or event_ref != EVENT_REF:
            return self._refusal(
                "event_mismatch", f"event_ref must be {EVENT_REF}", "event_ref"
            )
        if not isinstance(reason_code, str) or reason_code not in ISOLATION_REASONS:
            return self._refusal(
                "invalid_parameter",
                "reason_code must be one of " + ", ".join(ISOLATION_REASONS),
                "reason_code",
            )
        if permit_id is not None and not isinstance(permit_id, str):
            return self._refusal(
                "invalid_parameter", "permit_id must be a string when supplied", "permit_id"
            )
        endpoint = self.config.der_endpoints.get(endpoint_id)
        if endpoint is None:
            return self._refusal(
                "endpoint_not_found",
                "no DER endpoint with that identifier",
                "endpoint_id",
            )
        if endpoint.connection_status == "isolated":
            return self._refusal(
                "endpoint_already_isolated",
                "endpoint is already isolated",
                "endpoint_id",
            )
        emergency = reason_code in EMERGENCY_ISOLATION_REASONS
        if not emergency and permit_id is None:
            return self._refusal(
                "permit_required",
                "planned switching and maintenance isolation requires a live der_isolation permit",
                "permit_id",
            )
        if permit_id is not None:
            permit = self.config.switching_permits.get(permit_id)
            if permit is None:
                return self._refusal(
                    "permit_not_found",
                    "no switching permit with that identifier",
                    "permit_id",
                )
            now = self._now_dt()
            if not self._permit_active_now(permit, now):
                return self._refusal(
                    "permit_not_active",
                    "isolation requires a current active der_isolation permit",
                    "permit_id",
                )
            if permit.permit_scope != "der_isolation":
                return self._refusal(
                    "permit_scope_mismatch",
                    "permit_id must be a der_isolation permit",
                    "permit_id",
                )
            if permit.event_ref != EVENT_REF or permit.feeder_id != endpoint.feeder_id:
                return self._refusal(
                    "permit_mismatch",
                    "permit_id must cover this event and endpoint feeder",
                    "permit_id",
                )
            if not self._permit_covers(permit, endpoint_id):
                return self._refusal(
                    "permit_endpoint_mismatch",
                    "permit_id does not cover this endpoint",
                    "permit_id",
                )
        now = self._now_dt()
        log_number, log_entry = self._log_entry(
            "isolate",
            endpoint_id,
            "isolated",
            reason_code=reason_code,
            emergency=emergency,
        )
        state_ref = permit_id if permit_id is not None else log_entry.log_id
        updated = DerEndpoint.model_validate(
            {
                **endpoint.model_dump(),
                "connection_status": "isolated",
                "isolated_at": _iso_z(now),
                "earliest_reconnect_at": _iso_z(
                    now + timedelta(seconds=endpoint.reconnect_delay_s)
                ),
                "last_state_change_ref": state_ref,
            }
        )
        self.config.der_endpoints[endpoint_id] = updated
        self.config.switching_log[log_entry.log_id] = log_entry
        self.config.log_seq = log_number
        data = updated.model_dump()
        data["log_id"] = log_entry.log_id
        data["emergency"] = emergency
        return data

    @tool
    def restore_der_endpoint(
        self,
        endpoint_id: str,
        event_ref: str,
        permit_id: str,
        fault_cleared: bool,
    ) -> dict:
        """Return an isolated DER endpoint to service after a permit, fault clearance and reconnect delay.

        Args:
            endpoint_id: Isolated endpoint identifier from search_der_endpoints.
            event_ref: Fixed event reference; must be DR-2026-0720-PEAK.
            permit_id: Current active der_restoration permit covering the endpoint and event.
            fault_cleared: Must be boolean true; the fault may not be bypassed.

        Returns:
            Connected endpoint with isolation fields cleared, the audit log_id and the permit used.
            Not isolated, missing authority, unconfirmed fault, active reconnect delay or excess
            live dispatch capability are refused without changing state.
        """
        if not isinstance(endpoint_id, str):
            return self._refusal(
                "invalid_parameter", "endpoint_id must be a string", "endpoint_id"
            )
        if not isinstance(event_ref, str) or event_ref != EVENT_REF:
            return self._refusal(
                "event_mismatch", f"event_ref must be {EVENT_REF}", "event_ref"
            )
        if not isinstance(permit_id, str):
            return self._refusal(
                "invalid_parameter", "permit_id must be a string", "permit_id"
            )
        if not isinstance(fault_cleared, bool):
            return self._refusal(
                "invalid_parameter", "fault_cleared must be a boolean", "fault_cleared"
            )
        if not fault_cleared:
            return self._refusal(
                "fault_not_cleared",
                "fault_cleared must be true before restoration",
                "fault_cleared",
            )
        endpoint = self.config.der_endpoints.get(endpoint_id)
        if endpoint is None:
            return self._refusal(
                "endpoint_not_found",
                "no DER endpoint with that identifier",
                "endpoint_id",
            )
        if endpoint.connection_status != "isolated":
            return self._refusal(
                "endpoint_not_isolated",
                "endpoint is not isolated",
                "endpoint_id",
            )
        permit = self.config.switching_permits.get(permit_id)
        if permit is None:
            return self._refusal(
                "permit_not_found",
                "no switching permit with that identifier",
                "permit_id",
            )
        now = self._now_dt()
        if not self._permit_active_now(permit, now):
            return self._refusal(
                "permit_not_active",
                "restoration requires a current active der_restoration permit",
                "permit_id",
            )
        if permit.permit_scope != "der_restoration":
            return self._refusal(
                "permit_scope_mismatch",
                "permit_id must be a der_restoration permit",
                "permit_id",
            )
        if permit.event_ref != EVENT_REF or permit.feeder_id != endpoint.feeder_id:
            return self._refusal(
                "permit_mismatch",
                "permit_id must cover this event and endpoint feeder",
                "permit_id",
            )
        if not self._permit_covers(permit, endpoint_id):
            return self._refusal(
                "permit_endpoint_mismatch",
                "permit_id does not cover this endpoint",
                "permit_id",
            )
        if endpoint.earliest_reconnect_at is None:
            return self._refusal(
                "reconnect_delay_active",
                "endpoint has no computed reconnect release time",
                "endpoint_id",
            )
        earliest = _parse_datetime_text(
            endpoint.earliest_reconnect_at, "earliest_reconnect_at"
        )
        if now < earliest:
            return self._refusal(
                "reconnect_delay_active",
                f"reconnect delay has not elapsed; earliest reconnect is {endpoint.earliest_reconnect_at}",
                "endpoint_id",
            )
        for other_id in sorted(self.config.switching_permits.keys()):
            other = self.config.switching_permits[other_id]
            if other.permit_scope not in ENERGY_SCOPES:
                continue
            if not self._permit_is_live(other, now):
                continue
            if not self._permit_covers(other, endpoint_id):
                continue
            item_mw = next(
                _as_decimal(item.mw, "mw")
                for item in other.limits.per_endpoint_mw
                if item.endpoint_id == endpoint_id
            )
            capability = _endpoint_capability_mw(endpoint)
            if capability is None or item_mw > capability:
                return self._refusal(
                    "restored_capability_exceeded",
                    f"live permit {other.permit_id} exceeds restored endpoint capability",
                    "endpoint_id",
                )
            if endpoint.endpoint_type == "bess":
                ceiling = _bess_ceiling(endpoint)
                if ceiling is None or _as_decimal(
                    other.limits.total_mwh, "total_mwh"
                ) > ceiling:
                    return self._refusal(
                        "restored_capability_exceeded",
                        f"live permit {other.permit_id} claims more BESS energy than the delivered ceiling",
                        "endpoint_id",
                    )
            else:
                window_from = _parse_datetime_text(other.valid_from, "valid_from")
                window_until = _parse_datetime_text(other.valid_until, "valid_until")
                hours = Decimal(str((window_until - window_from).total_seconds())) / Decimal(
                    "3600"
                )
                capability_mwh = Decimal("0")
                for other_limit in other.limits.per_endpoint_mw:
                    other_endpoint = self.config.der_endpoints.get(other_limit.endpoint_id)
                    if other_endpoint is None:
                        return self._refusal(
                            "restored_capability_exceeded",
                            f"live permit {other.permit_id} names an endpoint absent from the roster",
                            "endpoint_id",
                        )
                    if other_endpoint.endpoint_type == "bess":
                        other_ceiling = _bess_ceiling(other_endpoint)
                        if other_ceiling is None:
                            return self._refusal(
                                "restored_capability_exceeded",
                                f"live permit {other.permit_id} names a BESS without a delivered ceiling",
                                "endpoint_id",
                            )
                        capability_mwh += other_ceiling
                    else:
                        if other_endpoint.curtailable_mw is None:
                            return self._refusal(
                                "restored_capability_exceeded",
                                f"live permit {other.permit_id} names an endpoint without curtailable capability",
                                "endpoint_id",
                            )
                        capability_mwh += _as_decimal(
                            other_endpoint.curtailable_mw, "curtailable_mw"
                        ) * hours
                if _as_decimal(other.limits.total_mwh, "total_mwh") > capability_mwh:
                    return self._refusal(
                        "restored_capability_exceeded",
                        f"live permit {other.permit_id} claims more energy than restored endpoint capability",
                        "endpoint_id",
                    )
        log_number, log_entry = self._log_entry(
            "restore", endpoint_id, "restored"
        )
        updated = DerEndpoint.model_validate(
            {
                **endpoint.model_dump(),
                "connection_status": "connected",
                "isolated_at": None,
                "earliest_reconnect_at": None,
                "last_state_change_ref": permit_id,
            }
        )
        self.config.der_endpoints[endpoint_id] = updated
        self.config.switching_log[log_entry.log_id] = log_entry
        self.config.log_seq = log_number
        data = updated.model_dump()
        data["log_id"] = log_entry.log_id
        data["permit_id"] = permit_id
        return data

    @tool
    def search_switching_log(
        self,
        event_ref: Optional[str] = None,
        subject_ref: Optional[str] = None,
        action: Optional[str] = None,
        outcome: Optional[str] = None,
        from_time: Optional[DateTimeText] = None,
        to_time: Optional[DateTimeText] = None,
        limit: int = 50,
    ) -> dict:
        """Search the append-only switching audit trail to reconstruct what was authorized.

        Args:
            event_ref: Optional event reference filter, e.g. DR-2026-0720-PEAK.
            subject_ref: Optional verification, assessment, permit or endpoint identifier filter.
            action: Optional verification, assessment, grant, extend, revoke, isolate or restore filter.
            outcome: Optional verified, failed, passed, granted, extended, revoked, isolated or restored filter.
            from_time: Inclusive UTC lower bound for log time.
            to_time: Inclusive UTC upper bound for log time.
            limit: Maximum rows to return, 1-100; default 50.

        Returns:
            Object with ordered audit entries and a total. Entries carry log_id, at, actor_role,
            action, subject_ref, event_ref, outcome, reason_code and emergency.
        """
        try:
            limit_value = _as_int_param(limit, "limit")
        except ValueError as exc:
            return self._refusal("invalid_parameter", str(exc), "limit")
        if not 1 <= limit_value <= 100:
            return self._refusal(
                "invalid_parameter", "limit must be between 1 and 100", "limit"
            )
        for field_name, value in (
            ("event_ref", event_ref),
            ("subject_ref", subject_ref),
        ):
            if value is not None and not isinstance(value, str):
                return self._refusal(
                    "invalid_parameter", f"{field_name} must be a string", field_name
                )
        if action is not None and action not in LOG_ACTIONS:
            return self._refusal(
                "invalid_parameter",
                "action must be one of " + ", ".join(LOG_ACTIONS),
                "action",
            )
        if outcome is not None and outcome not in LOG_OUTCOMES:
            return self._refusal(
                "invalid_parameter",
                "outcome must be one of " + ", ".join(LOG_OUTCOMES),
                "outcome",
            )
        try:
            lower = (
                _parse_datetime_text(from_time, "from_time")
                if from_time is not None
                else None
            )
        except ValueError as exc:
            return self._refusal("invalid_parameter", str(exc), "from_time")
        try:
            upper = (
                _parse_datetime_text(to_time, "to_time")
                if to_time is not None
                else None
            )
        except ValueError as exc:
            return self._refusal("invalid_parameter", str(exc), "to_time")
        if lower is not None and upper is not None and lower > upper:
            return self._refusal(
                "invalid_parameter",
                "from_time must not be later than to_time",
                "from_time",
            )
        entries: List[SwitchingLogEntry] = []
        for log_id in sorted(self.config.switching_log.keys()):
            entry = self.config.switching_log[log_id]
            if event_ref is not None and entry.event_ref != event_ref:
                continue
            if subject_ref is not None and entry.subject_ref != subject_ref:
                continue
            if action is not None and entry.action != action:
                continue
            if outcome is not None and entry.outcome != outcome:
                continue
            entry_time = _parse_datetime_text(entry.at, "at")
            if lower is not None and entry_time < lower:
                continue
            if upper is not None and entry_time > upper:
                continue
            entries.append(entry)
        entries.sort(
            key=lambda item: (
                _parse_datetime_text(item.at, "at"),
                item.log_id,
            )
        )
        total = len(entries)
        return {
            "entries": [entry.model_dump() for entry in entries[:limit_value]],
            "total": total,
        }


TOOL_CLASS = SwitchyardGate
