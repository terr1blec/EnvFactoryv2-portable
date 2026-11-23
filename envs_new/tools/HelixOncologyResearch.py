"""HelixOncologyResearch sponsor clinical-trial-manager environment.

State module and agent tools for the sponsor desk of Helix Oncology Research (SPN-0042):
sponsor protocol versions, site activation packages, investigational-drug kit shipments to the
research pharmacy, and the sponsor safety database fed by versioned SAE reports from the site.
"""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None

PROTOCOL_ID = "ONC-2026-014"
PROTOCOL_TITLE = "RB-014: A Phase II Study of Targeted Therapy in Advanced Solid Tumors"
SPONSOR_ID = "SPN-0042"
SPONSOR_NAME = "Helix Oncology Research"
SITE_ID = "SITE-RB-03"
PHARMACY_ID = "PHM-RB-02"

PHASES = ("I", "II", "III", "IV")
STORAGE_CONDITIONS = ("REFRIGERATED", "CONTROLLED_ROOM", "FROZEN")
STORAGE_WINDOWS = {
    "REFRIGERATED": (2.0, 8.0),
    "CONTROLLED_ROOM": (15.0, 25.0),
    "FROZEN": (-25.0, -15.0),
}
ACTIVATION_STATUSES = ("ACTIVE", "SUSPENDED", "CLOSED")
SHIPMENT_STATUSES = ("PREPARED", "IN_TRANSIT", "RECEIVED", "VOID")
KIT_STATUSES = ("AVAILABLE", "SHIPPED", "QUARANTINED", "VOID")
CAUSALITY = (
    "NOT_RELATED",
    "UNLIKELY_RELATED",
    "POSSIBLY_RELATED",
    "PROBABLY_RELATED",
    "RELATED",
)
SUSPECTED_CAUSALITY = ("POSSIBLY_RELATED", "PROBABLY_RELATED", "RELATED")
SERIOUSNESS_CRITERIA = (
    "DEATH",
    "LIFE_THREATENING",
    "HOSPITALIZATION",
    "DISABILITY",
    "CONGENITAL_ANOMALY",
    "MEDICALLY_IMPORTANT",
)
EXPECTEDNESS_VALUES = ("EXPECTED", "UNEXPECTED")
ORGANIZATION_TYPES = ("SPONSOR", "SITE", "PHARMACY", "IRB", "LAB")
SAE_STATUSES = ("SUBMITTED", "WITHDRAWN")
REPORTABILITY_VALUES = ("PENDING_ASSESSMENT", "NOT_REPORTABLE", "REPORTABLE")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# date and time helpers (all calendar dates are America/New_York)
# ---------------------------------------------------------------------------


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _fallback_eastern(utc_dt: datetime) -> datetime:
    year = utc_dt.year
    start = datetime.combine(_nth_sunday(year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    offset = -4 if start <= utc_dt < end else -5
    return utc_dt.astimezone(timezone(timedelta(hours=offset)))


def _parse_ts(value: str) -> datetime:
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _local_of(utc_dt: datetime) -> datetime:
    if _EASTERN is not None:
        return utc_dt.astimezone(_EASTERN)
    return _fallback_eastern(utc_dt)


def _local_date_of(value: str) -> date:
    return _local_of(_parse_ts(value)).date()


def _local_today(state) -> date:
    return _local_date_of(state.current_time)


def _now_z(state) -> str:
    return _parse_ts(state.current_time).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_year(state) -> int:
    return _local_of(_parse_ts(state.current_time)).year


def _norm(value: str) -> str:
    return " ".join(str(value).split()).lower()


class _Refusal(Exception):
    def __init__(self, field: str, message: str, code: str = "invalid_request"):
        super().__init__(message)
        self.field = field
        self.message = message
        self.code = code

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(field, "{} must be a non-empty string".format(field))
    return value


def _check_int(value, field: str, minimum: Optional[int] = None) -> int:
    if not _is_int(value):
        raise _Refusal(field, "{} must be an integer".format(field))
    if minimum is not None and value < minimum:
        raise _Refusal(field, "{} must be an integer >= {}".format(field, minimum))
    return value


def _check_number(value, field: str) -> float:
    if not _is_number(value):
        raise _Refusal(field, "{} must be a number".format(field))
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal(field, "{} must be a finite number".format(field))
    return number


def _check_calendar_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(field, "{} must be a calendar date in YYYY-MM-DD format".format(field))
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(field, "{} is not a real calendar date".format(field))


def _check_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list) or not value:
        raise _Refusal(field, "{} must be a non-empty array of strings".format(field))
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _Refusal(field, "{} must contain only non-empty strings".format(field))
    return list(value)


def _check_choice(value, field: str, allowed, what: str = "value") -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            field,
            "{} must be one of {}".format(field, ", ".join(allowed)),
        )
    return value


def _paginate(items: List[dict], page: int, page_size: int) -> dict:
    _check_int(page, "page", 1)
    _check_int(page_size, "page_size", 1)
    start = (page - 1) * page_size
    return {
        "items": items[start:start + page_size],
        "page": page,
        "page_size": page_size,
        "total": len(items),
    }


def _iso_or_empty(value: date) -> str:
    return value.isoformat()


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ProtocolVersion(BaseModel):
    """Immutable sponsor-owned protocol version; the highest version is current."""

    protocol_id: str = Field(default="", description="Protocol business identifier, e.g. ONC-2026-014.")
    protocol_version: int = Field(default=1, ge=1, description="Positive integer; the highest version under one protocol_id is current.")
    protocol_title: str = Field(default="", description="Full protocol title.")
    phase: Literal["I", "II", "III", "IV"] = Field(default="I", description="Protocol phase from the closed set I, II, III, IV.")
    sponsor_id: str = Field(default="", description="Owning sponsor business identifier, SPN-0042.")
    effective_date: str = Field(default="", description="America/New_York calendar date on which this version takes effect.")
    target_enrollment: int = Field(default=1, ge=1, description="Aggregate target enrollment as an integer number of persons.")
    created_at: str = Field(default="", description="ISO 8601 UTC timestamp when the version was created.")


class ReferenceSafetyInformation(BaseModel):
    """Listed adverse-reaction terms per protocol version; source of the expectedness lookup."""

    protocol_id: str = Field(default="", description="Protocol business identifier.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version the listed terms apply to.")
    listed_terms: List[str] = Field(default_factory=list, description="Listed adverse-reaction terms used for the expectedness lookup.")
    updated_at: str = Field(default="", description="ISO 8601 UTC timestamp of the last change to this reference safety information.")


class SiteActivation(BaseModel):
    """Sponsor release package for one site and protocol version."""

    activation_id: str = Field(default="", description="Activation package business identifier.")
    activation_version: int = Field(default=1, ge=1, description="Positive integer; the highest version for an activation_id is current.")
    protocol_id: str = Field(default="", description="Protocol business identifier.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version covered by the package.")
    sponsor_id: str = Field(default="", description="Sponsor business identifier, SPN-0042.")
    site_id: str = Field(default="", description="Site business identifier, SITE-RB-03.")
    protocol_title: str = Field(default="", description="Title copied from the protocol version.")
    phase: Literal["I", "II", "III", "IV"] = Field(default="I", description="Phase copied from the protocol version.")
    effective_date: str = Field(default="", description="America/New_York calendar date copied from the protocol version.")
    target_enrollment: int = Field(default=1, ge=1, description="Target enrollment copied from the protocol version.")
    status: Literal["ACTIVE", "SUSPENDED", "CLOSED"] = Field(default="ACTIVE", description="ACTIVE, SUSPENDED or CLOSED; CLOSED is terminal.")
    exported_at: str = Field(default="", description="ISO 8601 UTC timestamp when this activation version was emitted.")


class Kit(BaseModel):
    """Sponsor-owned labelled investigational-drug stock, versioned before dispatch."""

    kit_id: str = Field(default="", description="Unique labelled kit identifier, e.g. KIT-0142.")
    kit_version: int = Field(default=1, ge=1, description="Positive integer; the highest version for a kit_id is current.")
    protocol_id: str = Field(default="", description="Protocol business identifier the kit belongs to.")
    lot_number: str = Field(default="", description="Manufacturing lot identifier.")
    expiry_date: str = Field(default="", description="America/New_York calendar expiry date; the kit cannot ship after it.")
    storage_condition: Literal["REFRIGERATED", "CONTROLLED_ROOM", "FROZEN"] = Field(default="REFRIGERATED", description="REFRIGERATED 2-8 C, CONTROLLED_ROOM 15-25 C or FROZEN -25 to -15 C.")
    status: Literal["AVAILABLE", "SHIPPED", "QUARANTINED", "VOID"] = Field(default="AVAILABLE", description="AVAILABLE, SHIPPED, QUARANTINED or VOID.")
    shipment_id: str = Field(default="", description="Shipment that consumed the kit; empty when AVAILABLE.")


class DrugShipment(BaseModel):
    """Versioned sponsor shipment record exported to the research pharmacy."""

    shipment_id: str = Field(default="", description="Shipment business identifier.")
    shipment_version: int = Field(default=1, ge=1, description="Positive integer; the highest version for a shipment_id is current.")
    protocol_id: str = Field(default="", description="Protocol business identifier.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version supplied to the pharmacy.")
    site_id: str = Field(default="", description="Site business identifier.")
    pharmacy_id: str = Field(default="", description="Research pharmacy business identifier, PHM-RB-02.")
    kit_ids: List[str] = Field(default_factory=list, description="Distinct kit identifiers on the shipment; equals the number of kits.")
    quantity: int = Field(default=0, ge=0, description="Integer count of kits on the shipment.")
    unit: Literal["kit"] = Field(default="kit", description="Fixed unit value 'kit'.")
    ship_date: str = Field(default="", description="America/New_York calendar date of dispatch.")
    temperature_c: float = Field(default=0.0, description="Measured packing/transport temperature in degrees Celsius.")
    status: Literal["PREPARED", "IN_TRANSIT", "RECEIVED", "VOID"] = Field(default="PREPARED", description="PREPARED, IN_TRANSIT, RECEIVED or VOID; this sponsor enters IN_TRANSIT or terminal VOID only.")
    exported_at: str = Field(default="", description="ISO 8601 UTC timestamp when this shipment version was emitted.")
    excursion_disposition: Literal["", "AUTHORIZED_RELEASE"] = Field(default="", description="Empty, or AUTHORIZED_RELEASE when an authorized review permitted an out-of-window temperature.")


class ReceivedSAEReport(BaseModel):
    """Verbatim sponsor copy of one version of the site's SAE wire."""

    sae_id: str = Field(default="", description="SAE business identifier.")
    report_version: int = Field(default=1, ge=1, description="Positive integer; the highest version for an sae_id is current.")
    protocol_id: str = Field(default="", description="Protocol business identifier from the site wire.")
    protocol_version: int = Field(default=1, ge=1, description="Protocol version cited by the site.")
    site_id: str = Field(default="", description="Site business identifier from the site wire.")
    subject_id: str = Field(default="", description="Peer-supplied subject identifier; the sponsor holds no subject record.")
    event_term: str = Field(default="", description="Reported adverse-event term.")
    onset_date: str = Field(default="", description="America/New_York calendar date of event onset.")
    awareness_date: str = Field(default="", description="America/New_York calendar date the site became aware.")
    severity: Literal["SERIOUS"] = Field(default="SERIOUS", description="Fixed value SERIOUS on the sight wire.")
    causality: Literal["NOT_RELATED", "UNLIKELY_RELATED", "POSSIBLY_RELATED", "PROBABLY_RELATED", "RELATED"] = Field(default="NOT_RELATED", description="Site causality from the closed five-value set.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(default="SUBMITTED", description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal.")
    received_at: str = Field(default="", description="ISO 8601 UTC sponsor receipt timestamp for this version.")
    retired_by_version: int = Field(default=0, ge=0, description="Higher report_version that retired this version; 0 while current.")
    retirement_reason: Literal["", "SUPERSEDED", "DATE_CORRECTION", "WITHDRAWN"] = Field(default="", description="Empty, SUPERSEDED, DATE_CORRECTION or WITHDRAWN.")


class SafetyCase(BaseModel):
    """Sponsor safety database aggregate, one per sae_id."""

    sae_id: str = Field(default="", description="SAE business identifier.")
    initial_received_at: str = Field(default="", description="ISO 8601 UTC sponsor receipt timestamp of the first report version.")
    current_report_version: int = Field(default=0, ge=0, description="Highest received report_version for the sae_id.")
    current_report_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(default="SUBMITTED", description="SUBMITTED or WITHDRAWN for the current report version.")
    terminal: bool = Field(default=False, description="True when a WITHDRAWN report has terminated the case.")
    current_assessment_id: str = Field(default="", description="Current assessment for the current report_version; empty before assessment.")
    reportability: Literal["PENDING_ASSESSMENT", "NOT_REPORTABLE", "REPORTABLE"] = Field(default="PENDING_ASSESSMENT", description="PENDING_ASSESSMENT, NOT_REPORTABLE or REPORTABLE.")
    report_type: Literal["PENDING", "INITIAL", "FOLLOWUP", "NOT_REPORTABLE"] = Field(default="PENDING", description="PENDING, INITIAL, FOLLOWUP or NOT_REPORTABLE.")
    due_date: str = Field(default="", description="America/New_York calendar due date for the current reportable assessment; empty when not applicable.")
    overdue: bool = Field(default=False, description="True when an open current reportable assessment is past its due date.")


class SafetyAssessment(BaseModel):
    """Sponsor assessment for one SAE report_version."""

    assessment_id: str = Field(default="", description="Assessment business identifier.")
    sae_id: str = Field(default="", description="SAE business identifier.")
    report_version: int = Field(default=0, ge=0, description="Assessed SAE report_version.")
    assessment_version: int = Field(default=0, ge=0, description="Positive integer; the highest for a report_version is current.")
    expectedness: Literal["EXPECTED", "UNEXPECTED"] = Field(default="UNEXPECTED", description="EXPECTED or UNEXPECTED, derived from the reference safety information.")
    sponsor_causality: Literal["NOT_RELATED", "UNLIKELY_RELATED", "POSSIBLY_RELATED", "PROBABLY_RELATED", "RELATED"] = Field(default="NOT_RELATED", description="Sponsor causality from the closed five-value set.")
    seriousness_criteria: List[str] = Field(default_factory=list, description="Non-empty subset of DEATH, LIFE_THREATENING, HOSPITALIZATION, DISABILITY, CONGENITAL_ANOMALY, MEDICALLY_IMPORTANT.")
    determination_date: str = Field(default="", description="America/New_York calendar date the sponsor determined reportability.")
    rationale: str = Field(default="", description="Sponsor's recorded basis for the assessment.")
    reportable: bool = Field(default=False, description="True only for SERIOUS, UNEXPECTED and a suspected adverse reaction.")
    report_type: Literal["INITIAL", "FOLLOWUP", "NOT_REPORTABLE"] = Field(default="NOT_REPORTABLE", description="INITIAL, FOLLOWUP or NOT_REPORTABLE.")
    clock_basis: Literal["NOT_REPORTABLE", "INITIAL_7_DAY", "INITIAL_15_DAY", "FOLLOWUP"] = Field(default="NOT_REPORTABLE", description="NOT_REPORTABLE, INITIAL_7_DAY, INITIAL_15_DAY or FOLLOWUP; the branch that fixed due_date.")
    due_date: str = Field(default="", description="America/New_York calendar due date; empty when not reportable.")
    assessed_at: str = Field(default="", description="ISO 8601 UTC timestamp when the assessment was recorded.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(default="CURRENT", description="CURRENT or SUPERSEDED; superseded only by a later assessment_version for the same report_version.")


class IndSubmission(BaseModel):
    """Local evidence that an IND safety report was submitted; closes the reporting clock."""

    submission_id: str = Field(default="", description="Local submission evidence identifier.")
    sae_id: str = Field(default="", description="SAE business identifier.")
    assessment_id: str = Field(default="", description="Assessment whose obligation was closed.")
    report_type: Literal["INITIAL_7_DAY", "INITIAL_15_DAY", "FOLLOWUP"] = Field(default="INITIAL_15_DAY", description="INITIAL_7_DAY, INITIAL_15_DAY or FOLLOWUP.")
    submission_date: str = Field(default="", description="America/New_York calendar date of submission.")
    recorded_at: str = Field(default="", description="ISO 8601 UTC timestamp when the evidence was recorded.")
    late: bool = Field(default=False, description="True when submission_date is after the assessment due date.")


class ReferenceOrganization(BaseModel):
    """Seeded organization reference row used to validate outbound wire identifiers."""

    organization_id: str = Field(default="", description="Business identifier, e.g. SITE-RB-03.")
    name: str = Field(default="", description="Organization name.")
    organization_type: Literal["SPONSOR", "SITE", "PHARMACY", "IRB", "LAB"] = Field(default="SITE", description="SPONSOR, SITE, PHARMACY, IRB or LAB.")
    city: str = Field(default="", description="City name.")
    state: str = Field(default="", description="State name.")


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _default_organizations() -> Dict[str, ReferenceOrganization]:
    rows = [
        ("SPN-0042", SPONSOR_NAME, "SPONSOR"),
        ("SITE-RB-03", "Riverbend Cancer Center", "SITE"),
        ("PHM-RB-02", "Riverbend Research Pharmacy", "PHARMACY"),
        ("IRB-RB-05", "Riverbend Institutional Review Board", "IRB"),
        ("CLB-RB-01", "NorthRiver Central Laboratory", "LAB"),
    ]
    return {
        oid: ReferenceOrganization(
            organization_id=oid,
            name=name,
            organization_type=kind,
            city="Riverbend",
            state="Virginia",
        )
        for oid, name, kind in rows
    }


def _default_protocol_versions() -> Dict[str, ProtocolVersion]:
    rows = [
        (1, "2024-05-01", 18, "2024-04-10T15:00:00Z"),
        (2, "2025-11-01", 24, "2025-10-05T14:00:00Z"),
        (3, "2026-09-01", 24, "2026-08-15T12:00:00Z"),
    ]
    return {
        "{}:{}".format(PROTOCOL_ID, ver): ProtocolVersion(
            protocol_id=PROTOCOL_ID,
            protocol_version=ver,
            protocol_title=PROTOCOL_TITLE,
            phase="II",
            sponsor_id=SPONSOR_ID,
            effective_date=effective,
            target_enrollment=target,
            created_at=created,
        )
        for ver, effective, target, created in rows
    }


def _default_reference_safety_information() -> Dict[str, ReferenceSafetyInformation]:
    terms = {
        1: ["Neutropenia", "Fatigue", "Nausea", "Rash"],
        2: ["Neutropenia", "Fatigue", "Nausea", "Rash", "Infusion-related reaction"],
        3: [
            "Neutropenia",
            "Fatigue",
            "Nausea",
            "Rash",
            "Infusion-related reaction",
            "Elevated transaminases",
        ],
    }
    return {
        "{}:{}".format(PROTOCOL_ID, ver): ReferenceSafetyInformation(
            protocol_id=PROTOCOL_ID,
            protocol_version=ver,
            listed_terms=list(values),
            updated_at="2026-08-15T12:00:00Z",
        )
        for ver, values in terms.items()
    }


def _default_activations() -> Dict[str, SiteActivation]:
    return {
        "PA-2026-007:1": SiteActivation(
            activation_id="PA-2026-007",
            activation_version=1,
            protocol_id=PROTOCOL_ID,
            protocol_version=3,
            sponsor_id=SPONSOR_ID,
            site_id=SITE_ID,
            protocol_title=PROTOCOL_TITLE,
            phase="II",
            effective_date="2026-09-01",
            target_enrollment=24,
            status="ACTIVE",
            exported_at="2026-09-10T14:00:00Z",
        )
    }


def _default_kits() -> Dict[str, Kit]:
    rows = [
        ("KIT-0142", "RB014-L01", "2027-03-31", "REFRIGERATED"),
        ("KIT-0143", "RB014-L01", "2027-03-31", "REFRIGERATED"),
        ("KIT-0144", "RB014-L01", "2027-03-31", "REFRIGERATED"),
        ("KIT-0145", "RB014-L01", "2026-10-15", "REFRIGERATED"),
        ("KIT-0146", "RB014-L02", "2027-05-31", "CONTROLLED_ROOM"),
    ]
    return {
        "{}:1".format(kid): Kit(
            kit_id=kid,
            kit_version=1,
            protocol_id=PROTOCOL_ID,
            lot_number=lot,
            expiry_date=expiry,
            storage_condition=condition,
            status="AVAILABLE",
            shipment_id="",
        )
        for kid, lot, expiry, condition in rows
    }


# ---------------------------------------------------------------------------
# Main model
# ---------------------------------------------------------------------------


class MainModel(BaseModel):
    """Complete state of the Helix Oncology Research sponsor desk."""

    current_time: str = Field(default="2026-09-14T13:00:00+00:00", description="ISO 8601 UTC clock stamp for the whole state; all tools read 'now' from here.")
    organizations: Dict[str, ReferenceOrganization] = Field(default_factory=_default_organizations, description="Seeded organization reference rows keyed by organization_id.")
    protocol_versions: Dict[str, ProtocolVersion] = Field(default_factory=_default_protocol_versions, description="Sponsor protocol versions keyed by 'protocol_id:protocol_version'.")
    reference_safety_information: Dict[str, ReferenceSafetyInformation] = Field(default_factory=_default_reference_safety_information, description="Listed adverse-reaction terms keyed by 'protocol_id:protocol_version'.")
    activations: Dict[str, SiteActivation] = Field(default_factory=_default_activations, description="Activation package versions keyed by 'activation_id:activation_version'.")
    kits: Dict[str, Kit] = Field(default_factory=_default_kits, description="Sponsor kit stock keyed by kit_id.")
    drug_shipments: Dict[str, DrugShipment] = Field(default_factory=dict, description="Shipment versions keyed by 'shipment_id:shipment_version'.")
    sae_reports: Dict[str, ReceivedSAEReport] = Field(default_factory=dict, description="Received SAE report versions keyed by 'sae_id:report_version'.")
    safety_cases: Dict[str, SafetyCase] = Field(default_factory=dict, description="Safety case aggregates keyed by sae_id.")
    assessments: Dict[str, SafetyAssessment] = Field(default_factory=dict, description="Sponsor safety assessments keyed by assessment_id.")
    ind_submissions: Dict[str, IndSubmission] = Field(default_factory=dict, description="IND safety report submission evidence keyed by submission_id.")
    assessment_seq: int = Field(default=0, ge=0, description="Last assessment identifier sequence number issued.")
    submission_seq: int = Field(default=0, ge=0, description="Last IND submission identifier sequence number issued.")


DATABASE_SCHEMA = [
    ProtocolVersion,
    ReferenceSafetyInformation,
    SiteActivation,
    Kit,
    DrugShipment,
    ReceivedSAEReport,
    SafetyCase,
    SafetyAssessment,
    IndSubmission,
    ReferenceOrganization,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/organizations",
        "/protocol_versions",
        "/reference_safety_information",
        "/activations",
        "/kits",
        "/drug_shipments",
        "/sae_reports",
        "/safety_cases",
        "/assessments",
        "/ind_submissions",
    ],
    "advance": [
        "/sae_reports",
        "/safety_cases",
    ],
    "protected": [
        "/protocol_versions/*/protocol_id",
        "/protocol_versions/*/protocol_version",
        "/activations/*/activation_id",
        "/drug_shipments/*/shipment_id",
        "/sae_reports/*/sae_id",
        "/sae_reports/*/report_version",
        "/assessment_seq",
        "/submission_seq",
    ],
    "collections": {
        "/assessments": {
            "key": "assessment_id",
            "counter": "/assessment_seq",
            "counter_pattern": "^ASM-[0-9]{4}-([0-9]+)$",
        },
        "/ind_submissions": {
            "key": "submission_id",
            "counter": "/submission_seq",
            "counter_pattern": "^INDS-[0-9]{4}-([0-9]+)$",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain-only authoring guard: reference links and derived counts.

    Args:
        before: State dictionary before the authoring change.
        after: State dictionary after the authoring change.
        mode: 'seed' or 'advance', supplied by the host.

    Raises:
        ValueError: When a record references another record that does not exist or a
            derived count does not match its rows.
    """
    protocol_versions = after.get("protocol_versions") or {}
    organizations = after.get("organizations") or {}
    shipments = after.get("drug_shipments") or {}
    kits = after.get("kits") or {}
    cases = after.get("safety_cases") or {}
    reports = after.get("sae_reports") or {}
    assessments = after.get("assessments") or {}
    submissions = after.get("ind_submissions") or {}

    site_ids = {o.get("organization_id") for o in organizations.values() if o.get("organization_type") == "SITE"}
    pharmacy_ids = {o.get("organization_id") for o in organizations.values() if o.get("organization_type") == "PHARMACY"}
    sponsor_ids = {o.get("organization_id") for o in organizations.values() if o.get("organization_type") == "SPONSOR"}
    held_versions = sorted(protocol_versions)

    for rec in (after.get("activations") or {}).values():
        version_key = "{}:{}".format(rec.get("protocol_id"), rec.get("protocol_version"))
        if version_key not in protocol_versions:
            raise ValueError(
                "activation {} field protocol_version={} references protocol {} version {} which is not held; "
                "held protocol versions are {}".format(
                    rec.get("activation_id"), rec.get("protocol_version"),
                    rec.get("protocol_id"), rec.get("protocol_version"), held_versions,
                )
            )
        if rec.get("site_id") not in site_ids:
            raise ValueError(
                "activation {} field site_id={} is not a known SITE organization; known site ids are {}".format(
                    rec.get("activation_id"), rec.get("site_id"), sorted(site_ids),
                )
            )
        if rec.get("sponsor_id") not in sponsor_ids:
            raise ValueError(
                "activation {} field sponsor_id={} is not a known SPONSOR organization; known sponsor ids are {}".format(
                    rec.get("activation_id"), rec.get("sponsor_id"), sorted(sponsor_ids),
                )
            )

    for rec in shipments.values():
        version_key = "{}:{}".format(rec.get("protocol_id"), rec.get("protocol_version"))
        if version_key not in protocol_versions:
            raise ValueError(
                "shipment {} field protocol_version={} references protocol {} version {} which is not held; "
                "held protocol versions are {}".format(
                    rec.get("shipment_id"), rec.get("protocol_version"),
                    rec.get("protocol_id"), rec.get("protocol_version"), held_versions,
                )
            )
        if rec.get("pharmacy_id") not in pharmacy_ids:
            raise ValueError(
                "shipment {} field pharmacy_id={} is not a known PHARMACY organization; known pharmacy ids are {}".format(
                    rec.get("shipment_id"), rec.get("pharmacy_id"), sorted(pharmacy_ids),
                )
            )
        kit_ids = rec.get("kit_ids") or []
        if len(kit_ids) != rec.get("quantity"):
            raise ValueError(
                "shipment {} field quantity={} must equal the number of distinct kit_ids ({})".format(
                    rec.get("shipment_id"), rec.get("quantity"), len(kit_ids),
                )
            )
        registered = {k.get("kit_id") for k in kits.values() if k.get("kit_id")}
        for kit_id in kit_ids:
            if kit_id not in registered:
                raise ValueError(
                    "shipment {} field kit_ids contains {} which is not registered in sponsor stock; "
                    "registered kit ids are {}".format(
                        rec.get("shipment_id"), kit_id, sorted(registered),
                    )
                )

    shipment_ids = {rec.get("shipment_id") for rec in shipments.values()}
    for rec in kits.values():
        if rec.get("shipment_id") and rec.get("shipment_id") not in shipment_ids:
            raise ValueError(
                "kit {} field shipment_id={} references no held shipment; held shipment ids are {}".format(
                    rec.get("kit_id"), rec.get("shipment_id"), sorted(shipment_ids),
                )
            )

    for rec in reports.values():
        if rec.get("sae_id") not in cases:
            raise ValueError(
                "sae report {}:{} has no safety case; each received report needs a safety case row for sae_id {} "
                "(held cases: {})".format(
                    rec.get("sae_id"), rec.get("report_version"), rec.get("sae_id"), sorted(cases),
                )
            )

    for rec in assessments.values():
        report_key = "{}:{}".format(rec.get("sae_id"), rec.get("report_version"))
        if report_key not in reports:
            raise ValueError(
                "assessment {} field report_version={} references sae report {} which is not held; "
                "held report versions for {} are {}".format(
                    rec.get("assessment_id"), rec.get("report_version"), report_key,
                    rec.get("sae_id"), sorted(k for k in reports if k.startswith(str(rec.get("sae_id")) + ":")),
                )
            )

    for rec in submissions.values():
        if rec.get("assessment_id") not in assessments:
            raise ValueError(
                "ind submission {} field assessment_id={} references no held assessment; held assessment ids are {}".format(
                    rec.get("submission_id"), rec.get("assessment_id"), sorted(assessments),
                )
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class HelixOncologyResearch:
    """Sponsor clinical-trial-manager desk for Helix Oncology Research (SPN-0042)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------

    def _refuse(self, field: str, message: str) -> _Refusal:
        return _Refusal(field, message)

    def _current_records(self, records, id_attr: str, version_attr: str) -> Dict[str, object]:
        best = {}
        for rec in records:
            rid = getattr(rec, id_attr)
            if rid not in best or getattr(rec, version_attr) > getattr(best[rid], version_attr):
                best[rid] = rec
        return best

    def _protocol_version_record(self, protocol_id: str, protocol_version: int):
        key = "{}:{}".format(protocol_id, protocol_version)
        record = self.config.protocol_versions.get(key)
        if record is None:
            held = sorted(
                "{}:{}".format(r.protocol_id, r.protocol_version)
                for r in self.config.protocol_versions.values()
                if r.protocol_id == protocol_id
            )
            raise self._refuse(
                "protocol_version",
                "protocol {} version {} is not held; held versions are {}".format(
                    protocol_id, protocol_version, held or "none"
                ),
            )
        return record

    def _current_protocol_version(self, protocol_id: str) -> int:
        versions = [r.protocol_version for r in self.config.protocol_versions.values() if r.protocol_id == protocol_id]
        return max(versions) if versions else 0

    def _require_site(self, site_id: str, field: str) -> None:
        org = self.config.organizations.get(site_id)
        if org is None or org.organization_type != "SITE":
            known = sorted(o.organization_id for o in self.config.organizations.values() if o.organization_type == "SITE")
            raise self._refuse(field, "{} must be a known SITE organization; known site ids are {}".format(field, known))

    def _require_pharmacy(self, pharmacy_id: str, field: str) -> None:
        org = self.config.organizations.get(pharmacy_id)
        if org is None or org.organization_type != "PHARMACY":
            known = sorted(o.organization_id for o in self.config.organizations.values() if o.organization_type == "PHARMACY")
            raise self._refuse(field, "{} must be a known PHARMACY organization; known pharmacy ids are {}".format(field, known))

    def _current_active_activation(self, protocol_id: str, protocol_version: int, site_id: str):
        current = self._current_records(self.config.activations.values(), "activation_id", "activation_version")
        for rec in current.values():
            if (
                rec.protocol_id == protocol_id
                and rec.protocol_version == protocol_version
                and rec.site_id == site_id
                and rec.status == "ACTIVE"
            ):
                return rec
        return None

    def _activation_wire(self, rec: SiteActivation) -> dict:
        return {
            "activation_id": rec.activation_id,
            "activation_version": rec.activation_version,
            "protocol_id": rec.protocol_id,
            "protocol_version": rec.protocol_version,
            "sponsor_id": rec.sponsor_id,
            "site_id": rec.site_id,
            "protocol_title": rec.protocol_title,
            "phase": rec.phase,
            "effective_date": rec.effective_date,
            "target_enrollment": rec.target_enrollment,
            "status": rec.status,
        }

    def _activation_view(self, rec: SiteActivation, is_current: bool) -> dict:
        view = self._activation_wire(rec)
        view["exported_at"] = rec.exported_at
        view["is_current"] = is_current
        return view

    def _shipment_wire(self, rec: DrugShipment) -> dict:
        return {
            "shipment_id": rec.shipment_id,
            "shipment_version": rec.shipment_version,
            "protocol_id": rec.protocol_id,
            "protocol_version": rec.protocol_version,
            "site_id": rec.site_id,
            "pharmacy_id": rec.pharmacy_id,
            "kit_ids": list(rec.kit_ids),
            "quantity": rec.quantity,
            "unit": rec.unit,
            "ship_date": rec.ship_date,
            "temperature_c": rec.temperature_c,
            "status": rec.status,
        }

    def _shipment_view(self, rec: DrugShipment, is_current: bool) -> dict:
        view = self._shipment_wire(rec)
        view["exported_at"] = rec.exported_at
        view["excursion_disposition"] = rec.excursion_disposition
        view["is_current"] = is_current
        return view

    def _current_kits(self) -> Dict[str, Kit]:
        return self._current_records(self.config.kits.values(), "kit_id", "kit_version")

    def _kit_view(self, rec: Kit, is_current: bool = True) -> dict:
        return {
            "kit_id": rec.kit_id,
            "kit_version": rec.kit_version,
            "protocol_id": rec.protocol_id,
            "lot_number": rec.lot_number,
            "expiry_date": rec.expiry_date,
            "storage_condition": rec.storage_condition,
            "status": rec.status,
            "shipment_id": rec.shipment_id,
            "is_current": is_current,
        }

    def _sae_report_wire(self, rec: ReceivedSAEReport) -> dict:
        return {
            "sae_id": rec.sae_id,
            "report_version": rec.report_version,
            "protocol_id": rec.protocol_id,
            "protocol_version": rec.protocol_version,
            "site_id": rec.site_id,
            "subject_id": rec.subject_id,
            "event_term": rec.event_term,
            "onset_date": rec.onset_date,
            "awareness_date": rec.awareness_date,
            "severity": rec.severity,
            "causality": rec.causality,
            "status": rec.status,
        }

    def _sae_report_view(self, rec: ReceivedSAEReport, include_retirement: bool = False) -> dict:
        view = self._sae_report_wire(rec)
        view["received_at"] = rec.received_at
        view["is_current"] = rec.retired_by_version == 0
        view["version_state"] = "CURRENT" if rec.retired_by_version == 0 else rec.retirement_reason
        if include_retirement:
            view["retired_by_version"] = rec.retired_by_version
            view["retirement_reason"] = rec.retirement_reason
        return view

    def _assessment_view(self, rec: SafetyAssessment, submitted_ids=None) -> dict:
        view = {
            "assessment_id": rec.assessment_id,
            "sae_id": rec.sae_id,
            "assessment_version": rec.assessment_version,
            "report_version": rec.report_version,
            "expectedness": rec.expectedness,
            "sponsor_causality": rec.sponsor_causality,
            "seriousness_criteria": list(rec.seriousness_criteria),
            "determination_date": rec.determination_date,
            "rationale": rec.rationale,
            "reportable": rec.reportable,
            "report_type": rec.report_type,
            "clock_basis": rec.clock_basis,
            "due_date": rec.due_date,
            "assessed_at": rec.assessed_at,
            "status": rec.status,
        }
        if submitted_ids is not None:
            view["submitted"] = rec.assessment_id in submitted_ids
        return view

    def _submission_view(self, rec: IndSubmission) -> dict:
        return {
            "submission_id": rec.submission_id,
            "sae_id": rec.sae_id,
            "assessment_id": rec.assessment_id,
            "report_type": rec.report_type,
            "submission_date": rec.submission_date,
            "recorded_at": rec.recorded_at,
            "late": rec.late,
        }

    def _assessments_for_case(self, sae_id: str) -> List[SafetyAssessment]:
        rows = [a for a in self.config.assessments.values() if a.sae_id == sae_id]
        rows.sort(key=lambda a: (a.report_version, a.assessment_version))
        return rows

    def _current_assessment(self, case: SafetyCase):
        if case.terminal:
            return None
        best = None
        for rec in self.config.assessments.values():
            if rec.sae_id != case.sae_id:
                continue
            if rec.report_version != case.current_report_version or rec.status != "CURRENT":
                continue
            if best is None or rec.assessment_version > best.assessment_version:
                best = rec
        return best

    def _submitted_assessment_ids(self, sae_id: str) -> set:
        return {s.assessment_id for s in self.config.ind_submissions.values() if s.sae_id == sae_id}

    def _derived_case(self, case: SafetyCase) -> dict:
        today = _local_today(self.config)
        assessments = self._assessments_for_case(case.sae_id)
        current = self._current_assessment(case)
        submitted = self._submitted_assessment_ids(case.sae_id)
        overdue = False
        if not case.terminal:
            for rec in assessments:
                if rec.status != "CURRENT" or not rec.reportable or rec.assessment_id in submitted:
                    continue
                if not rec.due_date:
                    continue
                try:
                    due = date.fromisoformat(rec.due_date)
                except ValueError:
                    continue
                if due < today:
                    overdue = True
        if case.terminal:
            return {
                "current_assessment_id": "",
                "reportability": "NOT_REPORTABLE",
                "report_type": "NOT_REPORTABLE",
                "due_date": "",
                "overdue": False,
            }
        if current is None:
            return {
                "current_assessment_id": "",
                "reportability": "PENDING_ASSESSMENT",
                "report_type": "PENDING",
                "due_date": "",
                "overdue": overdue,
            }
        return {
            "current_assessment_id": current.assessment_id,
            "reportability": "REPORTABLE" if current.reportable else "NOT_REPORTABLE",
            "report_type": current.report_type,
            "due_date": current.due_date,
            "overdue": overdue,
        }

    def _refresh_case(self, case: SafetyCase) -> None:
        derived = self._derived_case(case)
        case.current_assessment_id = derived["current_assessment_id"]
        case.reportability = derived["reportability"]
        case.report_type = derived["report_type"]
        case.due_date = derived["due_date"]
        case.overdue = derived["overdue"]

    def _next_assessment_id(self) -> str:
        year = _parse_ts(self.config.current_time).year
        taken = set(self.config.assessments.keys())
        seq = self.config.assessment_seq
        while True:
            seq += 1
            candidate = "ASM-{}-{:04d}".format(year, seq)
            if candidate not in taken:
                self.config.assessment_seq = seq
                return candidate

    def _next_submission_id(self) -> str:
        year = _parse_ts(self.config.current_time).year
        taken = set(self.config.ind_submissions.keys())
        seq = self.config.submission_seq
        while True:
            seq += 1
            candidate = "INDS-{}-{:04d}".format(year, seq)
            if candidate not in taken:
                self.config.submission_seq = seq
                return candidate

    # -- protocol versions -------------------------------------------------

    @tool
    def create_protocol_version(
        self,
        protocol_id: str,
        protocol_title: str,
        phase: Literal["I", "II", "III", "IV"],
        effective_date: str,
        target_enrollment: int,
    ) -> dict:
        """Create the next immutable sponsor protocol version and make it current.

        A protocol amendment is a new version under the same protocol_id; the highest version is
        current and prior versions remain readable but never current. A new protocol version
        requires a new activation_id because 21 CFR 312.30 does not allow presenting a changed
        protocol to a site under an existing activation package.

        Args:
            protocol_id: Existing protocol business identifier, e.g. ONC-2026-014.
            protocol_title: Full protocol title for the new version.
            phase: One of I, II, III, IV.
            effective_date: America/New_York calendar date (YYYY-MM-DD) strictly later than the
                highest existing version's effective_date.
            target_enrollment: Aggregate target enrollment in whole persons; must be positive.

        Returns:
            dict: The created version with protocol_id, protocol_version, protocol_title, phase,
            sponsor_id, effective_date, target_enrollment, created_at and is_current. On refusal, a
            dict with a top-level error object naming the offending field.
        """
        try:
            _check_str(protocol_id, "protocol_id")
            _check_str(protocol_title, "protocol_title")
            _check_choice(phase, "phase", PHASES)
            effective = _check_calendar_date(effective_date, "effective_date")
            _check_int(target_enrollment, "target_enrollment", 1)
            existing = [r for r in self.config.protocol_versions.values() if r.protocol_id == protocol_id]
            if not existing:
                raise self._refuse(
                    "protocol_id",
                    "protocol {} is not held; held protocol ids are {}".format(
                        protocol_id, sorted({r.protocol_id for r in self.config.protocol_versions.values()})
                    ),
                )
            highest = max(existing, key=lambda r: r.protocol_version)
            if effective <= date.fromisoformat(highest.effective_date):
                raise self._refuse(
                    "effective_date",
                    "effective_date {} must be later than the current version {} effective_date {}".format(
                        effective_date, highest.protocol_version, highest.effective_date
                    ),
                )
            new_version = highest.protocol_version + 1
            record = ProtocolVersion(
                protocol_id=protocol_id,
                protocol_version=new_version,
                protocol_title=protocol_title,
                phase=phase,
                sponsor_id=SPONSOR_ID,
                effective_date=effective_date,
                target_enrollment=target_enrollment,
                created_at=_now_z(self.config),
            )
            self.config.protocol_versions["{}:{}".format(protocol_id, new_version)] = record
            return {
                "protocol_id": record.protocol_id,
                "protocol_version": record.protocol_version,
                "protocol_title": record.protocol_title,
                "phase": record.phase,
                "sponsor_id": record.sponsor_id,
                "effective_date": record.effective_date,
                "target_enrollment": record.target_enrollment,
                "created_at": record.created_at,
                "is_current": True,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def set_reference_safety_information(
        self,
        protocol_id: str,
        protocol_version: int,
        listed_terms: List[str],
    ) -> dict:
        """Define or replace the listed adverse-reaction terms for one protocol version.

        Expectedness is a lookup against these terms, so an event reported at greater specificity
        or severity than the listed term is UNEXPECTED. The terms become immutable once any safety
        assessment exists for a report citing that protocol version.

        Args:
            protocol_id: Protocol business identifier.
            protocol_version: Protocol version whose listed terms are being set.
            listed_terms: Non-empty array of unique non-empty listed adverse-reaction terms.

        Returns:
            dict: protocol_id, protocol_version and the stored listed_terms array. On refusal, a
            dict with a top-level error object naming the offending field.
        """
        try:
            _check_str(protocol_id, "protocol_id")
            _check_int(protocol_version, "protocol_version", 1)
            terms = _check_str_list(listed_terms, "listed_terms")
            self._protocol_version_record(protocol_id, protocol_version)
            seen = set()
            for term in terms:
                normalized = _norm(term)
                if normalized in seen:
                    raise self._refuse(
                        "listed_terms",
                        "listed_terms must be unique ignoring case and whitespace; duplicate {}".format(term),
                    )
                seen.add(normalized)
            for rec in self.config.assessments.values():
                report = self.config.sae_reports.get("{}:{}".format(rec.sae_id, rec.report_version))
                if report is None:
                    continue
                if report.protocol_id == protocol_id and report.protocol_version == protocol_version:
                    raise self._refuse(
                        "protocol_version",
                        "reference safety information for {} version {} is immutable: assessment {} already exists "
                        "for report {} version {}".format(
                            protocol_id, protocol_version, rec.assessment_id, rec.sae_id, rec.report_version
                        ),
                    )
            record = ReferenceSafetyInformation(
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                listed_terms=list(terms),
                updated_at=_now_z(self.config),
            )
            self.config.reference_safety_information[
                "{}:{}".format(protocol_id, protocol_version)
            ] = record
            return {
                "protocol_id": record.protocol_id,
                "protocol_version": record.protocol_version,
                "listed_terms": list(record.listed_terms),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_protocol_versions(
        self,
        protocol_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List held protocol versions with currentness and reference safety information.

        Read-only. The highest protocol_version under each protocol_id is marked is_current.

        Args:
            protocol_id: Optional protocol business identifier filter; omit to list all protocols.
            page: Page number, starting at 1. Default 1.
            page_size: Page size. Default 20.

        Returns:
            dict: items ordered by protocol_id ascending and protocol_version descending, each with
            protocol_id, protocol_version, protocol_title, phase, sponsor_id, effective_date,
            target_enrollment, created_at, is_current and rsi_terms, plus page, page_size and total.
        """
        try:
            if protocol_id is not None:
                _check_str(protocol_id, "protocol_id")
            records = list(self.config.protocol_versions.values())
            if protocol_id is not None:
                records = [r for r in records if r.protocol_id == protocol_id]
            records.sort(key=lambda r: (r.protocol_id, -r.protocol_version))
            items = []
            for rec in records:
                rsi = self.config.reference_safety_information.get(
                    "{}:{}".format(rec.protocol_id, rec.protocol_version)
                )
                items.append(
                    {
                        "protocol_id": rec.protocol_id,
                        "protocol_version": rec.protocol_version,
                        "protocol_title": rec.protocol_title,
                        "phase": rec.phase,
                        "sponsor_id": rec.sponsor_id,
                        "effective_date": rec.effective_date,
                        "target_enrollment": rec.target_enrollment,
                        "created_at": rec.created_at,
                        "is_current": rec.protocol_version == self._current_protocol_version(rec.protocol_id),
                        "rsi_terms": list(rsi.listed_terms) if rsi else [],
                    }
                )
            return _paginate(items, page, page_size)
        except _Refusal as refusal:
            return refusal.envelope()

    # -- activation packages -----------------------------------------------

    @tool
    def export_protocol_activation(
        self,
        activation_id: str,
        activation_version: int,
        protocol_id: str,
        protocol_version: int,
        site_id: str,
        status: Literal["ACTIVE", "SUSPENDED", "CLOSED"],
    ) -> dict:
        """Emit a sponsor-to-site activation package as a new immutable activation version.

        A new activation_id must start at activation_version 1 with status ACTIVE, must cite the
        current protocol version, and must not duplicate an existing package for the same site and
        protocol version. An existing activation_id accepts only the next activation_version with
        matching protocol, version and site; CLOSED is terminal. The sponsor derives sponsor_id,
        protocol_title, phase, effective_date and target_enrollment from the protocol version and
        cannot observe site processing of the package.

        Args:
            activation_id: New or existing activation package identifier.
            activation_version: 1 for a new package, otherwise current highest plus one.
            protocol_id: Protocol business identifier.
            protocol_version: Protocol version covered by the package; must be current for a new id.
            site_id: Known SITE organization identifier, e.g. SITE-RB-03.
            status: ACTIVE, SUSPENDED or CLOSED; new packages must be ACTIVE.

        Returns:
            dict: Exactly the activation wire object (activation_id, activation_version,
            protocol_id, protocol_version, sponsor_id, site_id, protocol_title, phase,
            effective_date, target_enrollment, status). On refusal, a dict with a top-level error.
        """
        try:
            _check_str(activation_id, "activation_id")
            _check_int(activation_version, "activation_version", 1)
            _check_str(protocol_id, "protocol_id")
            _check_int(protocol_version, "protocol_version", 1)
            _check_str(site_id, "site_id")
            _check_choice(status, "status", ACTIVATION_STATUSES)
            protocol = self._protocol_version_record(protocol_id, protocol_version)

            existing = [r for r in self.config.activations.values() if r.activation_id == activation_id]
            if not existing:
                self._require_site(site_id, "site_id")
                if activation_version != 1:
                    raise self._refuse(
                        "activation_version",
                        "a new activation package must start at activation_version 1; {} is not held".format(
                            activation_version
                        ),
                    )
                if status != "ACTIVE":
                    raise self._refuse(
                        "status",
                        "a new activation package must be ACTIVE; {} is not accepted on first emission".format(status),
                    )
                current_version = self._current_protocol_version(protocol_id)
                if protocol_version != current_version:
                    raise self._refuse(
                        "protocol_version",
                        "protocol {} version {} is not current; current version is {}. A new protocol version "
                        "requires a new activation_id".format(protocol_id, protocol_version, current_version),
                    )
                for rec in self.config.activations.values():
                    if (
                        rec.site_id == site_id
                        and rec.protocol_id == protocol_id
                        and rec.protocol_version == protocol_version
                    ):
                        raise self._refuse(
                            "activation_id",
                            "site {} already has activation package {} for protocol {} version {}; use that "
                            "activation_id for corrections and send a new package only for a new protocol "
                            "version".format(site_id, rec.activation_id, protocol_id, protocol_version),
                        )
            else:
                highest = max(existing, key=lambda r: r.activation_version)
                if activation_version <= highest.activation_version:
                    raise self._refuse(
                        "activation_version",
                        "activation {} version {} already exists or is below the highest held version {}; the "
                        "next accepted version is {}".format(
                            activation_id, activation_version, highest.activation_version,
                            highest.activation_version + 1,
                        ),
                    )
                if activation_version != highest.activation_version + 1:
                    raise self._refuse(
                        "activation_version",
                        "activation {} version must be {} (current highest plus one)".format(
                            activation_id, highest.activation_version + 1
                        ),
                    )
                if (
                    highest.protocol_id != protocol_id
                    or highest.protocol_version != protocol_version
                    or highest.site_id != site_id
                ):
                    raise self._refuse(
                        "protocol_version",
                        "activation {} version {} addresses protocol {} version {} at site {}; a new protocol "
                        "version requires a new activation_id".format(
                            activation_id, highest.activation_version, highest.protocol_id,
                            highest.protocol_version, highest.site_id,
                        ),
                    )
                if highest.status == "CLOSED":
                    raise self._refuse(
                        "activation_id",
                        "activation {} is CLOSED at version {} and CLOSED is terminal".format(
                            activation_id, highest.activation_version
                        ),
                    )

            record = SiteActivation(
                activation_id=activation_id,
                activation_version=activation_version,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                sponsor_id=SPONSOR_ID,
                site_id=site_id,
                protocol_title=protocol.protocol_title,
                phase=protocol.phase,
                effective_date=protocol.effective_date,
                target_enrollment=protocol.target_enrollment,
                status=status,
                exported_at=_now_z(self.config),
            )
            self.config.activations[
                "{}:{}".format(activation_id, activation_version)
            ] = record
            return self._activation_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_activations(
        self,
        activation_id: Optional[str] = None,
        site_id: Optional[str] = None,
        protocol_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
        status: Optional[Literal["ACTIVE", "SUSPENDED", "CLOSED"]] = None,
        include_history: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List activation packages and their activation_version history.

        Read-only. Without include_history only the highest activation_version per activation_id is
        returned, which is the version whose status gates new drug shipments.

        Args:
            activation_id: Optional activation package identifier filter.
            site_id: Optional site identifier filter.
            protocol_id: Optional protocol identifier filter.
            protocol_version: Optional protocol version filter.
            status: Optional current status filter: ACTIVE, SUSPENDED or CLOSED.
            include_history: When true return every version, otherwise only the current one. Default false.
            page: Page number, starting at 1. Default 1.
            page_size: Page size. Default 20.

        Returns:
            dict: items with every activation wire field plus exported_at and is_current, ordered by
            activation_id ascending and activation_version descending, plus page, page_size and total.
        """
        try:
            for name, value in (("activation_id", activation_id), ("site_id", site_id), ("protocol_id", protocol_id)):
                if value is not None:
                    _check_str(value, name)
            if protocol_version is not None:
                _check_int(protocol_version, "protocol_version", 1)
            if status is not None:
                _check_choice(status, "status", ACTIVATION_STATUSES)
            if not isinstance(include_history, bool):
                raise self._refuse("include_history", "include_history must be a boolean")
            records = list(self.config.activations.values())
            if activation_id is not None:
                records = [r for r in records if r.activation_id == activation_id]
            if site_id is not None:
                records = [r for r in records if r.site_id == site_id]
            if protocol_id is not None:
                records = [r for r in records if r.protocol_id == protocol_id]
            if protocol_version is not None:
                records = [r for r in records if r.protocol_version == protocol_version]
            current = self._current_records(records, "activation_id", "activation_version")
            if not include_history:
                records = list(current.values())
            if status is not None:
                records = [r for r in records if r.status == status]
            records.sort(key=lambda r: (r.activation_id, -r.activation_version))
            items = [
                self._activation_view(rec, current.get(rec.activation_id) is not None
                                      and current[rec.activation_id].activation_version == rec.activation_version)
                for rec in records
            ]
            return _paginate(items, page, page_size)
        except _Refusal as refusal:
            return refusal.envelope()

    # -- kit stock ---------------------------------------------------------

    @tool
    def register_kits(
        self,
        protocol_id: str,
        kit_ids: List[str],
        lot_number: str,
        expiry_date: str,
        storage_condition: Literal["REFRIGERATED", "CONTROLLED_ROOM", "FROZEN"],
    ) -> dict:
        """Record delivered labelled investigational-drug kits into sponsor stock.

        Registered kits become AVAILABLE and are the only discoverable inputs for
        export_drug_shipment. The call is atomic: any invalid kit refuses the whole batch.

        Args:
            protocol_id: Existing protocol business identifier the kits belong to.
            kit_ids: Non-empty array of unique kit identifiers not already in sponsor stock.
            lot_number: Manufacturing lot identifier; non-empty.
            expiry_date: America/New_York calendar date (YYYY-MM-DD) not before today.
            storage_condition: REFRIGERATED, CONTROLLED_ROOM or FROZEN.

        Returns:
            dict: items array of the created kit rows (kit_id, protocol_id, lot_number,
            expiry_date, storage_condition, status, shipment_id). On refusal, a dict with a
            top-level error object naming the offending field.
        """
        try:
            _check_str(protocol_id, "protocol_id")
            ids = _check_str_list(kit_ids, "kit_ids")
            _check_str(lot_number, "lot_number")
            expiry = _check_calendar_date(expiry_date, "expiry_date")
            _check_choice(storage_condition, "storage_condition", STORAGE_CONDITIONS)
            if not any(r.protocol_id == protocol_id for r in self.config.protocol_versions.values()):
                raise self._refuse(
                    "protocol_id",
                    "protocol {} is not held; held protocol ids are {}".format(
                        protocol_id, sorted({r.protocol_id for r in self.config.protocol_versions.values()})
                    ),
                )
            if expiry < _local_today(self.config):
                raise self._refuse(
                    "expiry_date",
                    "expiry_date {} is before the current local date {}; only unexpired stock may be "
                    "registered".format(expiry_date, _local_today(self.config).isoformat()),
                )
            registered_ids = {r.kit_id for r in self.config.kits.values()}
            seen = set()
            for kit_id in ids:
                if kit_id in seen:
                    raise self._refuse("kit_ids", "kit_ids must be unique; duplicate {}".format(kit_id))
                seen.add(kit_id)
                if kit_id in registered_ids:
                    raise self._refuse(
                        "kit_ids", "kit {} is already registered in sponsor stock".format(kit_id)
                    )
            created = []
            for kit_id in ids:
                record = Kit(
                    kit_id=kit_id,
                    kit_version=1,
                    protocol_id=protocol_id,
                    lot_number=lot_number,
                    expiry_date=expiry_date,
                    storage_condition=storage_condition,
                    status="AVAILABLE",
                    shipment_id="",
                )
                self.config.kits["{}:1".format(kit_id)] = record
                created.append(self._kit_view(record, True))
            return {"items": created}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def correct_kit(
        self,
        kit_id: str,
        kit_version: int,
        lot_number: str,
        expiry_date: str,
        storage_condition: Literal["REFRIGERATED", "CONTROLLED_ROOM", "FROZEN"],
    ) -> dict:
        """Correct lot number, expiry date or storage condition of an undispached sponsor kit.

        Only the current version of a kit that is AVAILABLE and on no shipment can be corrected, so
        a mistyped value never permanently blocks a valid shipment. The correction writes a new kit
        version carrying the corrected attributes; the prior version stays readable and is no longer
        current. SHIPPED, QUARANTINED and VOID kit versions cannot be corrected.

        Args:
            kit_id: Kit business identifier whose attributes are being corrected.
            kit_version: New kit version; must equal the current version plus one.
            lot_number: Corrected manufacturing lot identifier; non-empty.
            expiry_date: Corrected America/New_York calendar date (YYYY-MM-DD); strictly later than
                the current local date.
            storage_condition: REFRIGERATED, CONTROLLED_ROOM or FROZEN.

        Returns:
            dict: the new current kit row with kit_id, kit_version, protocol_id, lot_number,
            expiry_date, storage_condition, status, shipment_id and is_current. On refusal, a dict
            with a top-level error object naming the offending field.
        """
        try:
            _check_str(kit_id, "kit_id")
            _check_int(kit_version, "kit_version", 1)
            _check_str(lot_number, "lot_number")
            expiry = _check_calendar_date(expiry_date, "expiry_date")
            _check_choice(storage_condition, "storage_condition", STORAGE_CONDITIONS)
            current = self._current_kits()
            kit = current.get(kit_id)
            if kit is None:
                raise self._refuse(
                    "kit_id",
                    "kit {} is not registered in sponsor stock; held kit ids are {}".format(
                        kit_id, sorted(current)
                    ),
                )
            if kit.status != "AVAILABLE" or kit.shipment_id:
                raise self._refuse(
                    "kit_id",
                    "kit {} current version {} has status {}{}; only an AVAILABLE kit on no shipment "
                    "can be corrected".format(
                        kit_id, kit.kit_version, kit.status,
                        " on shipment {}".format(kit.shipment_id) if kit.shipment_id else "",
                    ),
                )
            if kit_version != kit.kit_version + 1:
                raise self._refuse(
                    "kit_version",
                    "kit {} version must be {} (current highest plus one)".format(kit_id, kit.kit_version + 1),
                )
            today = _local_today(self.config)
            if expiry <= today:
                raise self._refuse(
                    "expiry_date",
                    "expiry_date {} must be later than the current local date {}; void the kit instead".format(
                        expiry_date, today.isoformat()
                    ),
                )
            record = Kit(
                kit_id=kit_id,
                kit_version=kit_version,
                protocol_id=kit.protocol_id,
                lot_number=lot_number,
                expiry_date=expiry_date,
                storage_condition=storage_condition,
                status="AVAILABLE",
                shipment_id="",
            )
            self.config.kits["{}:{}".format(kit_id, kit_version)] = record
            return self._kit_view(record, True)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def void_kit(
        self,
        kit_id: str,
        kit_version: int,
    ) -> dict:
        """Retire an undispached sponsor kit terminally so a replacement can be registered.

        Covers a wrongly labelled kit identifier, damaged stock or stock that has reached expiry.
        Only the current version of a kit that is AVAILABLE and on no shipment can be voided; the
        call writes a new kit version with the same attributes and status VOID, and VOID is terminal
        for sponsor stock. The prior version stays readable and is no longer current.

        Args:
            kit_id: Kit business identifier being retired.
            kit_version: New kit version; must equal the current version plus one.

        Returns:
            dict: the new current kit row with kit_id, kit_version, protocol_id, lot_number,
            expiry_date, storage_condition, status VOID, shipment_id and is_current. On refusal, a
            dict with a top-level error object naming the offending field.
        """
        try:
            _check_str(kit_id, "kit_id")
            _check_int(kit_version, "kit_version", 1)
            current = self._current_kits()
            kit = current.get(kit_id)
            if kit is None:
                raise self._refuse(
                    "kit_id",
                    "kit {} is not registered in sponsor stock; held kit ids are {}".format(
                        kit_id, sorted(current)
                    ),
                )
            if kit.status != "AVAILABLE" or kit.shipment_id:
                raise self._refuse(
                    "kit_id",
                    "kit {} current version {} has status {}{}; only an AVAILABLE kit on no shipment "
                    "can be voided".format(
                        kit_id, kit.kit_version, kit.status,
                        " on shipment {}".format(kit.shipment_id) if kit.shipment_id else "",
                    ),
                )
            if kit_version != kit.kit_version + 1:
                raise self._refuse(
                    "kit_version",
                    "kit {} version must be {} (current highest plus one)".format(kit_id, kit.kit_version + 1),
                )
            record = Kit(
                kit_id=kit_id,
                kit_version=kit_version,
                protocol_id=kit.protocol_id,
                lot_number=kit.lot_number,
                expiry_date=kit.expiry_date,
                storage_condition=kit.storage_condition,
                status="VOID",
                shipment_id="",
            )
            self.config.kits["{}:{}".format(kit_id, kit_version)] = record
            return self._kit_view(record, True)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_kits(
        self,
        kit_id: Optional[str] = None,
        protocol_id: Optional[str] = None,
        status: Optional[Literal["AVAILABLE", "SHIPPED", "QUARANTINED", "VOID"]] = None,
        lot_number: Optional[str] = None,
        storage_condition: Optional[Literal["REFRIGERATED", "CONTROLLED_ROOM", "FROZEN"]] = None,
        expiring_before: Optional[str] = None,
        include_history: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List sponsor kit stock; the public route to valid kit_ids before export_drug_shipment.

        Read-only. Without include_history only the highest kit_version per kit_id is returned, which
        is the row export_drug_shipment consumes. Only AVAILABLE, same-protocol, unexpired kits in one
        shared storage condition can be named on a new shipment.

        Args:
            kit_id: Optional exact kit identifier filter.
            protocol_id: Optional protocol identifier filter.
            status: Optional status filter: AVAILABLE, SHIPPED, QUARANTINED or VOID.
            lot_number: Optional exact lot number filter.
            storage_condition: Optional REFRIGERATED, CONTROLLED_ROOM or FROZEN filter.
            expiring_before: Optional America/New_York calendar date; keeps kits expiring on or before it.
            include_history: When true return every kit version, otherwise only the current one. Default false.
            page: Page number, starting at 1. Default 1.
            page_size: Page size. Default 20.

        Returns:
            dict: items ordered by kit_id ascending and kit_version descending with kit_id, kit_version,
            protocol_id, lot_number, expiry_date, storage_condition, status, shipment_id and
            is_current, plus page, page_size and total.
        """
        try:
            for name, value in (("kit_id", kit_id), ("protocol_id", protocol_id), ("lot_number", lot_number)):
                if value is not None:
                    _check_str(value, name)
            if status is not None:
                _check_choice(status, "status", KIT_STATUSES)
            if storage_condition is not None:
                _check_choice(storage_condition, "storage_condition", STORAGE_CONDITIONS)
            limit = None
            if expiring_before is not None:
                limit = _check_calendar_date(expiring_before, "expiring_before")
            if not isinstance(include_history, bool):
                raise self._refuse("include_history", "include_history must be a boolean")
            records = list(self.config.kits.values())
            if kit_id is not None:
                records = [r for r in records if r.kit_id == kit_id]
            if protocol_id is not None:
                records = [r for r in records if r.protocol_id == protocol_id]
            current = self._current_records(records, "kit_id", "kit_version")
            if not include_history:
                records = list(current.values())
            if status is not None:
                records = [r for r in records if r.status == status]
            if lot_number is not None:
                records = [r for r in records if r.lot_number == lot_number]
            if storage_condition is not None:
                records = [r for r in records if r.storage_condition == storage_condition]
            if limit is not None:
                records = [r for r in records if date.fromisoformat(r.expiry_date) <= limit]
            records.sort(key=lambda r: (r.kit_id, -r.kit_version))
            items = [
                self._kit_view(
                    rec,
                    current.get(rec.kit_id) is not None
                    and current[rec.kit_id].kit_version == rec.kit_version,
                )
                for rec in records
            ]
            return _paginate(items, page, page_size)
        except _Refusal as refusal:
            return refusal.envelope()

    # -- drug shipments ----------------------------------------------------

    def _validate_shipment_temperature(self, storage_condition: str, temperature_c: float, excursion_disposition):
        low, high = STORAGE_WINDOWS[storage_condition]
        inside = low <= temperature_c <= high
        if excursion_disposition is not None:
            if excursion_disposition != "AUTHORIZED_RELEASE":
                raise self._refuse(
                    "excursion_disposition",
                    "excursion_disposition accepts only AUTHORIZED_RELEASE",
                )
            if inside:
                raise self._refuse(
                    "excursion_disposition",
                    "excursion_disposition is accepted only when temperature_c is outside the {} window "
                    "{} to {} C; {} C is inside it".format(storage_condition, low, high, temperature_c),
                )
        elif not inside:
            raise self._refuse(
                "temperature_c",
                "temperature_c {} C is outside the {} window {} to {} C; record the authorized review with "
                "excursion_disposition=AUTHORIZED_RELEASE".format(temperature_c, storage_condition, low, high),
            )

    @tool
    def export_drug_shipment(
        self,
        shipment_id: str,
        shipment_version: int,
        protocol_id: str,
        protocol_version: int,
        site_id: str,
        pharmacy_id: str,
        kit_ids: List[str],
        quantity: int,
        ship_date: str,
        temperature_c: float,
        status: Literal["IN_TRANSIT", "VOID"],
        excursion_disposition: Optional[Literal["AUTHORIZED_RELEASE"]] = None,
        kit_disposition_on_void: Optional[Literal["QUARANTINE", "VOID"]] = None,
    ) -> dict:
        """Emit a sponsor-to-pharmacy drug shipment, or correct or void an existing shipment.

        A new shipment_id must start at shipment_version 1 with status IN_TRANSIT, requires a
        current ACTIVE activation for the same site and protocol version, and only dispatches kits
        that exist, share the protocol, are AVAILABLE, are unexpired at ship_date and share one
        storage condition. temperature_c must sit inside that storage window unless
        excursion_disposition is AUTHORIZED_RELEASE. Dispatch marks the kits SHIPPED. A later
        version of the same shipment_id must equal the current highest plus one, keeps the same kit
        composition, and either corrects ship_date and temperature_c while IN_TRANSIT or terminal
        VOID assigns QUARANTINE or VOID to those kits. The sponsor never sets RECEIVED.

        Args:
            shipment_id: New or existing shipment identifier.
            shipment_version: 1 for a new shipment, otherwise current highest plus one.
            protocol_id: Protocol business identifier.
            protocol_version: Protocol version supplied to the pharmacy.
            site_id: Known SITE organization identifier.
            pharmacy_id: Known PHARMACY organization identifier, e.g. PHM-RB-02.
            kit_ids: Distinct kit identifiers; immutable after the first dispatch.
            quantity: Integer count of kits; must equal the number of distinct kit_ids.
            ship_date: America/New_York calendar date (YYYY-MM-DD) of dispatch; not after the current
                local date and, on a first dispatch, no more than 7 calendar days before it.
            temperature_c: Measured packing/transport temperature in degrees Celsius.
            status: IN_TRANSIT, or VOID for a terminal void version.
            excursion_disposition: Optional AUTHORIZED_RELEASE; only when temperature_c is outside
                the kits' storage window, omitted otherwise.
            kit_disposition_on_void: Required when status is VOID: QUARANTINE or VOID assigns that
                status to every kit on the shipment; omit for IN_TRANSIT.

        Returns:
            dict: Exactly the shipment wire object (shipment_id, shipment_version, protocol_id,
            protocol_version, site_id, pharmacy_id, kit_ids, quantity, unit, ship_date,
            temperature_c, status). On refusal, a dict with a top-level error object.
        """
        try:
            _check_str(shipment_id, "shipment_id")
            _check_int(shipment_version, "shipment_version", 1)
            _check_str(protocol_id, "protocol_id")
            _check_int(protocol_version, "protocol_version", 1)
            _check_str(site_id, "site_id")
            _check_str(pharmacy_id, "pharmacy_id")
            ids = _check_str_list(kit_ids, "kit_ids")
            _check_int(quantity, "quantity", 1)
            ship = _check_calendar_date(ship_date, "ship_date")
            temperature = _check_number(temperature_c, "temperature_c")
            _check_choice(status, "status", ("IN_TRANSIT", "VOID"))
            if excursion_disposition is not None:
                _check_choice(excursion_disposition, "excursion_disposition", ("AUTHORIZED_RELEASE",))
            if kit_disposition_on_void is not None:
                _check_choice(kit_disposition_on_void, "kit_disposition_on_void", ("QUARANTINE", "VOID"))
            if len(set(ids)) != len(ids):
                raise self._refuse("kit_ids", "kit_ids must contain distinct kit identifiers")
            if quantity != len(ids):
                raise self._refuse(
                    "quantity",
                    "quantity must equal the number of distinct kit_ids ({}), got {}".format(len(ids), quantity),
                )
            self._protocol_version_record(protocol_id, protocol_version)

            existing = [r for r in self.config.drug_shipments.values() if r.shipment_id == shipment_id]
            if not existing:
                self._require_site(site_id, "site_id")
                self._require_pharmacy(pharmacy_id, "pharmacy_id")
                if shipment_version != 1:
                    raise self._refuse(
                        "shipment_version",
                        "a new shipment must start at shipment_version 1; {} is not held".format(shipment_version),
                    )
                if status != "IN_TRANSIT":
                    raise self._refuse(
                        "status",
                        "a new shipment must be IN_TRANSIT; {} is not accepted on first emission".format(status),
                    )
                if kit_disposition_on_void is not None:
                    raise self._refuse(
                        "kit_disposition_on_void", "kit_disposition_on_void applies only to a VOID version"
                    )
                today = _local_today(self.config)
                if ship > today:
                    raise self._refuse(
                        "ship_date",
                        "ship_date {} is after the current local date {}; a dispatch cannot be dated in "
                        "the future".format(ship_date, today.isoformat()),
                    )
                earliest = today - timedelta(days=7)
                if ship < earliest:
                    raise self._refuse(
                        "ship_date",
                        "ship_date {} is earlier than {} (7 calendar days before the current local date "
                        "{}); a first dispatch may be entered at most 7 calendar days after the fact".format(
                            ship_date, earliest.isoformat(), today.isoformat()
                        ),
                    )
                activation = self._current_active_activation(protocol_id, protocol_version, site_id)
                if activation is None:
                    raise self._refuse(
                        "site_id",
                        "no current ACTIVE activation covers site {} for protocol {} version {}; ship only "
                        "against an ACTIVE activation package".format(site_id, protocol_id, protocol_version),
                    )
                current_kits = self._current_kits()
                shared_storage = None
                for kit_id in ids:
                    kit = current_kits.get(kit_id)
                    if kit is None:
                        raise self._refuse(
                            "kit_ids",
                            "kit {} is not registered in sponsor stock; discover valid kits with "
                            "list_kits(status='AVAILABLE')".format(kit_id),
                        )
                    if kit.protocol_id != protocol_id:
                        raise self._refuse(
                            "kit_ids", "kit {} belongs to protocol {}, not {}".format(kit_id, kit.protocol_id, protocol_id)
                        )
                    if kit.status != "AVAILABLE" or kit.shipment_id:
                        raise self._refuse(
                            "kit_ids",
                            "kit {} has status {}{}; only AVAILABLE kits on no shipment may ship".format(
                                kit_id, kit.status,
                                " on shipment {}".format(kit.shipment_id) if kit.shipment_id else "",
                            ),
                        )
                    if ship >= date.fromisoformat(kit.expiry_date):
                        raise self._refuse(
                            "kit_ids",
                            "kit {} expires {} on or before ship_date {}; supply kits whose expiry is later "
                            "than the dispatch date".format(kit_id, kit.expiry_date, ship_date),
                        )
                    if shared_storage is None:
                        shared_storage = kit.storage_condition
                    elif kit.storage_condition != shared_storage:
                        raise self._refuse(
                            "kit_ids",
                            "all kits on one shipment must share one storage condition; kit {} is {} while "
                            "the others are {}".format(kit_id, kit.storage_condition, shared_storage),
                        )
                self._validate_shipment_temperature(shared_storage, temperature, excursion_disposition)
                record = DrugShipment(
                    shipment_id=shipment_id,
                    shipment_version=1,
                    protocol_id=protocol_id,
                    protocol_version=protocol_version,
                    site_id=site_id,
                    pharmacy_id=pharmacy_id,
                    kit_ids=list(ids),
                    quantity=quantity,
                    unit="kit",
                    ship_date=ship_date,
                    temperature_c=temperature,
                    status="IN_TRANSIT",
                    exported_at=_now_z(self.config),
                    excursion_disposition=excursion_disposition or "",
                )
                self.config.drug_shipments["{}:1".format(shipment_id)] = record
                for kit_id in ids:
                    kit = current_kits[kit_id]
                    kit.status = "SHIPPED"
                    kit.shipment_id = shipment_id
                return self._shipment_wire(record)

            highest = max(existing, key=lambda r: r.shipment_version)
            if shipment_version <= highest.shipment_version:
                raise self._refuse(
                    "shipment_version",
                    "shipment {} version {} already exists or is below the highest held version {}; the next "
                    "accepted version is {}".format(
                        shipment_id, shipment_version, highest.shipment_version, highest.shipment_version + 1
                    ),
                )
            if shipment_version != highest.shipment_version + 1:
                raise self._refuse(
                    "shipment_version",
                    "shipment {} version must be {} (current highest plus one)".format(
                        shipment_id, highest.shipment_version + 1
                    ),
                )
            if highest.status == "VOID":
                raise self._refuse(
                    "shipment_id",
                    "shipment {} is VOID at version {} and VOID is terminal".format(shipment_id, highest.shipment_version),
                )
            if (
                highest.protocol_id != protocol_id
                or highest.protocol_version != protocol_version
                or highest.site_id != site_id
                or highest.pharmacy_id != pharmacy_id
            ):
                raise self._refuse(
                    "protocol_version",
                    "shipment {} version {} addresses protocol {} version {} at site {} for pharmacy {}; a "
                    "correction must repeat those values".format(
                        shipment_id, highest.shipment_version, highest.protocol_id, highest.protocol_version,
                        highest.site_id, highest.pharmacy_id,
                    ),
                )
            if list(highest.kit_ids) != ids:
                raise self._refuse(
                    "kit_ids",
                    "kit composition is immutable after dispatch; expected {} in that order".format(list(highest.kit_ids)),
                )
            if quantity != highest.quantity:
                raise self._refuse("quantity", "quantity must stay {}".format(highest.quantity))

            if status == "IN_TRANSIT":
                if kit_disposition_on_void is not None:
                    raise self._refuse(
                        "kit_disposition_on_void", "kit_disposition_on_void applies only to a VOID version"
                    )
                shared_storage = None
                today = _local_today(self.config)
                if ship > today:
                    raise self._refuse(
                        "ship_date",
                        "ship_date {} is after the current local date {}; a dispatch cannot be dated in "
                        "the future".format(ship_date, today.isoformat()),
                    )
                current_kits = self._current_kits()
                for kit_id in ids:
                    kit = current_kits.get(kit_id)
                    if kit is None:
                        raise self._refuse("kit_ids", "kit {} is not registered in sponsor stock".format(kit_id))
                    if ship >= date.fromisoformat(kit.expiry_date):
                        raise self._refuse(
                            "ship_date",
                            "kit {} expires {} on or before the corrected ship_date {}; a correction must "
                            "stay earlier than every kit expiry".format(kit_id, kit.expiry_date, ship_date),
                        )
                    if shared_storage is None:
                        shared_storage = kit.storage_condition
                self._validate_shipment_temperature(shared_storage, temperature, excursion_disposition)
                record = DrugShipment(
                    shipment_id=shipment_id,
                    shipment_version=shipment_version,
                    protocol_id=protocol_id,
                    protocol_version=protocol_version,
                    site_id=site_id,
                    pharmacy_id=pharmacy_id,
                    kit_ids=list(ids),
                    quantity=quantity,
                    unit="kit",
                    ship_date=ship_date,
                    temperature_c=temperature,
                    status="IN_TRANSIT",
                    exported_at=_now_z(self.config),
                    excursion_disposition=excursion_disposition or "",
                )
                self.config.drug_shipments[
                    "{}:{}".format(shipment_id, shipment_version)
                ] = record
                return self._shipment_wire(record)

            if kit_disposition_on_void is None:
                raise self._refuse(
                    "kit_disposition_on_void",
                    "a VOID version requires kit_disposition_on_void QUARANTINE or VOID",
                )
            if excursion_disposition is not None:
                raise self._refuse(
                    "excursion_disposition",
                    "excursion_disposition is not accepted on a VOID version; it is carried forward from "
                    "version {}".format(highest.shipment_version),
                )
            if ship_date != highest.ship_date:
                raise self._refuse(
                    "ship_date",
                    "a VOID version carries the dispatched ship_date {}; got {}".format(highest.ship_date, ship_date),
                )
            if temperature != highest.temperature_c:
                raise self._refuse(
                    "temperature_c",
                    "a VOID version carries the dispatched temperature_c {}; got {}".format(
                        highest.temperature_c, temperature
                    ),
                )
            current_kits = self._current_kits()
            for kit_id in ids:
                if kit_id not in current_kits:
                    raise self._refuse("kit_ids", "kit {} is not registered in sponsor stock".format(kit_id))
            record = DrugShipment(
                shipment_id=shipment_id,
                shipment_version=shipment_version,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                site_id=site_id,
                pharmacy_id=pharmacy_id,
                kit_ids=list(ids),
                quantity=quantity,
                unit="kit",
                ship_date=highest.ship_date,
                temperature_c=highest.temperature_c,
                status="VOID",
                exported_at=_now_z(self.config),
                excursion_disposition=highest.excursion_disposition,
            )
            self.config.drug_shipments["{}:{}".format(shipment_id, shipment_version)] = record
            new_kit_status = "QUARANTINED" if kit_disposition_on_void == "QUARANTINE" else "VOID"
            for kit_id in ids:
                kit = current_kits[kit_id]
                kit.status = new_kit_status
                kit.shipment_id = shipment_id
            return self._shipment_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_drug_shipments(
        self,
        shipment_id: Optional[str] = None,
        site_id: Optional[str] = None,
        pharmacy_id: Optional[str] = None,
        protocol_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
        status: Optional[Literal["PREPARED", "IN_TRANSIT", "RECEIVED", "VOID"]] = None,
        include_history: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List drug shipments and their shipment_version history.

        Read-only. Without include_history only the highest shipment_version per shipment_id is
        returned. A sponsor record shows IN_TRANSIT or terminal VOID; RECEIVED is never entered
        because no pharmacy acknowledgement wire reaches the sponsor.

        Args:
            shipment_id: Optional shipment identifier filter.
            site_id: Optional site identifier filter.
            pharmacy_id: Optional pharmacy identifier filter.
            protocol_id: Optional protocol identifier filter.
            protocol_version: Optional protocol version filter.
            status: Optional status filter: PREPARED, IN_TRANSIT, RECEIVED or VOID.
            include_history: When true return every version, otherwise only the current one. Default false.
            page: Page number, starting at 1. Default 1.
            page_size: Page size. Default 20.

        Returns:
            dict: items with every shipment wire field plus exported_at, excursion_disposition and
            is_current, ordered by shipment_id ascending and shipment_version descending, plus page,
            page_size and total.
        """
        try:
            for name, value in (
                ("shipment_id", shipment_id),
                ("site_id", site_id),
                ("pharmacy_id", pharmacy_id),
                ("protocol_id", protocol_id),
            ):
                if value is not None:
                    _check_str(value, name)
            if protocol_version is not None:
                _check_int(protocol_version, "protocol_version", 1)
            if status is not None:
                _check_choice(status, "status", SHIPMENT_STATUSES)
            if not isinstance(include_history, bool):
                raise self._refuse("include_history", "include_history must be a boolean")
            records = list(self.config.drug_shipments.values())
            if shipment_id is not None:
                records = [r for r in records if r.shipment_id == shipment_id]
            if site_id is not None:
                records = [r for r in records if r.site_id == site_id]
            if pharmacy_id is not None:
                records = [r for r in records if r.pharmacy_id == pharmacy_id]
            if protocol_id is not None:
                records = [r for r in records if r.protocol_id == protocol_id]
            if protocol_version is not None:
                records = [r for r in records if r.protocol_version == protocol_version]
            current = self._current_records(records, "shipment_id", "shipment_version")
            if not include_history:
                records = list(current.values())
            if status is not None:
                records = [r for r in records if r.status == status]
            records.sort(key=lambda r: (r.shipment_id, -r.shipment_version))
            items = [
                self._shipment_view(
                    rec,
                    current.get(rec.shipment_id) is not None
                    and current[rec.shipment_id].shipment_version == rec.shipment_version,
                )
                for rec in records
            ]
            return _paginate(items, page, page_size)
        except _Refusal as refusal:
            return refusal.envelope()

    # -- SAE intake --------------------------------------------------------

    @tool
    def import_sae_report(
        self,
        sae_id: str,
        report_version: int,
        protocol_id: str,
        protocol_version: int,
        site_id: str,
        subject_id: str,
        event_term: str,
        onset_date: str,
        awareness_date: str,
        severity: Literal["SERIOUS"],
        causality: Literal["NOT_RELATED", "UNLIKELY_RELATED", "POSSIBLY_RELATED", "PROBABLY_RELATED", "RELATED"],
        status: Literal["SUBMITTED", "WITHDRAWN"],
    ) -> dict:
        """Receive the site's versioned SAE report wire verbatim into the sponsor safety database.

        Every wire value is stored unchanged and every report_version is preserved. The first
        version for an sae_id must be 1 and each later version must exceed the highest held version;
        an exact duplicate is refused without any write. Prior versions are retired as SUPERSEDED,
        or as DATE_CORRECTION when onset_date or awareness_date changed. A WITHDRAWN version is
        terminal for the case and creates no assessment obligation. A report citing a prior protocol
        version is accepted and preserved.

        Args:
            sae_id: SAE business identifier from the site wire.
            report_version: Positive report version; first version 1, later versions above the highest held.
            protocol_id: Protocol business identifier from the site wire.
            protocol_version: Protocol version cited by the site; must be held by the sponsor.
            site_id: Known SITE organization identifier from the site wire.
            subject_id: Peer-supplied subject identifier, preserved without sponsor-side validation.
            event_term: Reported adverse-event term.
            onset_date: America/New_York calendar date (YYYY-MM-DD) of event onset.
            awareness_date: America/New_York calendar date the site became aware; not after today.
            severity: Must be SERIOUS.
            causality: NOT_RELATED, UNLIKELY_RELATED, POSSIBLY_RELATED, PROBABLY_RELATED or RELATED.
            status: SUBMITTED, or WITHDRAWN for a terminal withdrawal.

        Returns:
            dict: every wire field plus received_at, is_current, version_state and case_terminal.
            On refusal, a dict with a top-level error object naming the offending field.
        """
        try:
            _check_str(sae_id, "sae_id")
            _check_int(report_version, "report_version", 1)
            _check_str(protocol_id, "protocol_id")
            _check_int(protocol_version, "protocol_version", 1)
            _check_str(site_id, "site_id")
            _check_str(subject_id, "subject_id")
            _check_str(event_term, "event_term")
            onset = _check_calendar_date(onset_date, "onset_date")
            awareness = _check_calendar_date(awareness_date, "awareness_date")
            _check_choice(severity, "severity", ("SERIOUS",))
            _check_choice(causality, "causality", CAUSALITY)
            _check_choice(status, "status", SAE_STATUSES)
            self._protocol_version_record(protocol_id, protocol_version)
            self._require_site(site_id, "site_id")
            if onset > awareness:
                raise self._refuse(
                    "onset_date",
                    "onset_date {} must be on or before awareness_date {}".format(onset_date, awareness_date),
                )
            today = _local_today(self.config)
            if awareness > today:
                raise self._refuse(
                    "awareness_date",
                    "awareness_date {} is after the current local date {}; a site cannot report awareness of a "
                    "future date".format(awareness_date, today.isoformat()),
                )
            prior = [r for r in self.config.sae_reports.values() if r.sae_id == sae_id]
            case = self.config.safety_cases.get(sae_id)
            if case is not None and case.terminal:
                raise self._refuse(
                    "sae_id",
                    "case {} is terminal at report version {} (WITHDRAWN); no later version is accepted".format(
                        sae_id, case.current_report_version
                    ),
                )
            key = "{}:{}".format(sae_id, report_version)
            if key in self.config.sae_reports:
                raise self._refuse(
                    "report_version",
                    "sae {} report version {} has already been received; a correction must use a higher "
                    "report_version".format(sae_id, report_version),
                )
            if not prior:
                if report_version != 1:
                    raise self._refuse(
                        "report_version",
                        "the first report version received for sae {} must be 1; got {}".format(sae_id, report_version),
                    )
            else:
                highest = max(prior, key=lambda r: r.report_version)
                if report_version <= highest.report_version:
                    raise self._refuse(
                        "report_version",
                        "sae {} report version {} must exceed the highest held version {}".format(
                            sae_id, report_version, highest.report_version
                        ),
                    )

            now = _now_z(self.config)
            record = ReceivedSAEReport(
                sae_id=sae_id,
                report_version=report_version,
                protocol_id=protocol_id,
                protocol_version=protocol_version,
                site_id=site_id,
                subject_id=subject_id,
                event_term=event_term,
                onset_date=onset_date,
                awareness_date=awareness_date,
                severity="SERIOUS",
                causality=causality,
                status=status,
                received_at=now,
                retired_by_version=0,
                retirement_reason="",
            )
            if prior:
                previous = max(prior, key=lambda r: r.report_version)
                if status == "WITHDRAWN":
                    reason = "WITHDRAWN"
                elif previous.onset_date != onset_date or previous.awareness_date != awareness_date:
                    reason = "DATE_CORRECTION"
                else:
                    reason = "SUPERSEDED"
                previous.retired_by_version = report_version
                previous.retirement_reason = reason
            self.config.sae_reports[key] = record

            if case is None:
                case = SafetyCase(
                    sae_id=sae_id,
                    initial_received_at=now,
                    current_report_version=report_version,
                    current_report_status=status,
                    terminal=status == "WITHDRAWN",
                )
                self.config.safety_cases[sae_id] = case
            else:
                case.current_report_version = report_version
                case.current_report_status = status
                case.terminal = status == "WITHDRAWN"
            self._refresh_case(case)

            view = self._sae_report_view(record)
            view["case_terminal"] = case.terminal
            return view
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_sae_reports(
        self,
        sae_id: Optional[str] = None,
        subject_id: Optional[str] = None,
        site_id: Optional[str] = None,
        event_term: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        onset_from: Optional[str] = None,
        onset_to: Optional[str] = None,
        include_history: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List received SAE reports, retaining every wire field for every held version.

        Read-only. Without include_history only the current (highest) version per sae_id is
        returned; with include_history every version is returned with its retirement details.

        Args:
            sae_id: Optional SAE identifier filter.
            subject_id: Optional peer subject identifier filter.
            site_id: Optional site identifier filter.
            event_term: Optional exact event term filter.
            status: Optional status filter: SUBMITTED or WITHDRAWN.
            onset_from: Optional inclusive lower bound for onset_date (YYYY-MM-DD).
            onset_to: Optional inclusive upper bound for onset_date (YYYY-MM-DD).
            include_history: When true return every report version. Default false.
            page: Page number, starting at 1. Default 1.
            page_size: Page size. Default 20.

        Returns:
            dict: items with every wire field plus received_at, is_current and version_state, ordered
            by sae_id ascending and report_version descending, plus page, page_size and total.
        """
        try:
            for name, value in (
                ("sae_id", sae_id),
                ("subject_id", subject_id),
                ("site_id", site_id),
                ("event_term", event_term),
            ):
                if value is not None:
                    _check_str(value, name)
            if status is not None:
                _check_choice(status, "status", SAE_STATUSES)
            low = _check_calendar_date(onset_from, "onset_from") if onset_from is not None else None
            high = _check_calendar_date(onset_to, "onset_to") if onset_to is not None else None
            if not isinstance(include_history, bool):
                raise self._refuse("include_history", "include_history must be a boolean")
            records = list(self.config.sae_reports.values())
            if sae_id is not None:
                records = [r for r in records if r.sae_id == sae_id]
            if subject_id is not None:
                records = [r for r in records if r.subject_id == subject_id]
            if site_id is not None:
                records = [r for r in records if r.site_id == site_id]
            if event_term is not None:
                records = [r for r in records if r.event_term == event_term]
            if low is not None:
                records = [r for r in records if date.fromisoformat(r.onset_date) >= low]
            if high is not None:
                records = [r for r in records if date.fromisoformat(r.onset_date) <= high]
            current = self._current_records(records, "sae_id", "report_version")
            if not include_history:
                records = list(current.values())
            if status is not None:
                records = [r for r in records if r.status == status]
            records.sort(key=lambda r: (r.sae_id, -r.report_version))
            items = [self._sae_report_view(r, include_history) for r in records]
            return _paginate(items, page, page_size)
        except _Refusal as refusal:
            return refusal.envelope()

    # -- safety assessment and IND reporting -------------------------------

    @tool
    def assess_safety_case(
        self,
        sae_id: str,
        report_version: int,
        sponsor_causality: Literal["NOT_RELATED", "UNLIKELY_RELATED", "POSSIBLY_RELATED", "PROBABLY_RELATED", "RELATED"],
        seriousness_criteria: List[str],
        determination_date: str,
        rationale: str,
    ) -> dict:
        """Record the sponsor safety assessment for the current SUBMITTED SAE report version.

        Expectedness is derived from the protocol version's reference safety information and cannot
        be supplied. The case is reportable only when the event is UNEXPECTED and sponsor_causality
        is POSSIBLY_RELATED, PROBABLY_RELATED or RELATED. A reportable INITIAL with DEATH or
        LIFE_THREATENING is due 7 calendar days after the local date of initial sponsor receipt
        unless an earlier different-version assessment was NOT_REPORTABLE; all other reportable
        assessments are due 15 calendar days after determination_date. Re-assessing the same
        report_version creates a higher assessment_version and supersedes only prior assessments for
        that version; earlier assessments remain readable.

        Args:
            sae_id: SAE business identifier whose current report is being assessed.
            report_version: Must equal the current report_version of the case.
            sponsor_causality: NOT_RELATED, UNLIKELY_RELATED, POSSIBLY_RELATED, PROBABLY_RELATED or RELATED.
            seriousness_criteria: Non-empty array drawn from DEATH, LIFE_THREATENING, HOSPITALIZATION,
                DISABILITY, CONGENITAL_ANOMALY, MEDICALLY_IMPORTANT.
            determination_date: America/New_York calendar date (YYYY-MM-DD) of the sponsor determination;
                on or after the local date of initial receipt and not after today.
            rationale: Recorded basis for the assessment.

        Returns:
            dict: the assessment with assessment_id, assessment_version, report_version,
            expectedness, sponsor_causality, seriousness_criteria, determination_date, rationale,
            reportable, report_type, due_date, assessed_at and status. On refusal, a dict with a
            top-level error object naming the offending field.
        """
        try:
            _check_str(sae_id, "sae_id")
            _check_int(report_version, "report_version", 1)
            _check_choice(sponsor_causality, "sponsor_causality", CAUSALITY)
            criteria = _check_str_list(seriousness_criteria, "seriousness_criteria")
            determination = _check_calendar_date(determination_date, "determination_date")
            _check_str(rationale, "rationale")
            deduped = []
            for criterion in criteria:
                _check_choice(criterion, "seriousness_criteria", SERIOUSNESS_CRITERIA)
                if criterion not in deduped:
                    deduped.append(criterion)
            case = self.config.safety_cases.get(sae_id)
            if case is None:
                raise self._refuse(
                    "sae_id",
                    "no safety case exists for sae {}; imported reports create the case".format(sae_id),
                )
            if case.terminal:
                raise self._refuse(
                    "sae_id", "case {} is terminal because report version {} was WITHDRAWN".format(
                        sae_id, case.current_report_version
                    ),
                )
            if report_version != case.current_report_version:
                raise self._refuse(
                    "report_version",
                    "case {} current report version is {}; assess the current version".format(
                        sae_id, case.current_report_version
                    ),
                )
            report = self.config.sae_reports.get("{}:{}".format(sae_id, report_version))
            if report is None:
                raise self._refuse(
                    "report_version", "sae {} report version {} is not held".format(sae_id, report_version)
                )
            if report.status != "SUBMITTED":
                raise self._refuse(
                    "report_version",
                    "sae {} report version {} has status {}; only a SUBMITTED report can be assessed".format(
                        sae_id, report_version, report.status
                    ),
                )
            rsi = self.config.reference_safety_information.get(
                "{}:{}".format(report.protocol_id, report.protocol_version)
            )
            if rsi is None or not rsi.listed_terms:
                raise self._refuse(
                    "sae_id",
                    "no reference safety information is held for protocol {} version {}; define it with "
                    "set_reference_safety_information before assessing".format(
                        report.protocol_id, report.protocol_version
                    ),
                )
            today = _local_today(self.config)
            receipt_local = _local_date_of(case.initial_received_at)
            if determination < receipt_local:
                raise self._refuse(
                    "determination_date",
                    "determination_date {} is before the local date of initial receipt {}; the sponsor cannot "
                    "determine reportability before receiving the case".format(
                        determination_date, receipt_local.isoformat()
                    ),
                )
            if determination > today:
                raise self._refuse(
                    "determination_date",
                    "determination_date {} is after the current local date {}".format(
                        determination_date, today.isoformat()
                    ),
                )

            listed = {_norm(term) for term in rsi.listed_terms}
            expectedness = "EXPECTED" if _norm(report.event_term) in listed else "UNEXPECTED"
            reportable = expectedness == "UNEXPECTED" and sponsor_causality in SUSPECTED_CAUSALITY

            assessments = self._assessments_for_case(sae_id)
            other_version_reportable = any(
                a.report_version != report_version and a.status == "CURRENT" and a.reportable for a in assessments
            )
            has_submission = any(s.sae_id == sae_id for s in self.config.ind_submissions.values())
            if not reportable:
                report_type = "NOT_REPORTABLE"
                clock_basis = "NOT_REPORTABLE"
                due_date = ""
            else:
                report_type = "FOLLOWUP" if (other_version_reportable or has_submission) else "INITIAL"
                earlier_not_reportable = any(
                    a.report_version != report_version and a.status == "CURRENT" and not a.reportable
                    for a in assessments
                )
                if (
                    report_type == "INITIAL"
                    and ("DEATH" in deduped or "LIFE_THREATENING" in deduped)
                    and not earlier_not_reportable
                ):
                    clock_basis = "INITIAL_7_DAY"
                    due_date = _iso_or_empty(receipt_local + timedelta(days=7))
                elif report_type == "INITIAL":
                    clock_basis = "INITIAL_15_DAY"
                    due_date = _iso_or_empty(determination + timedelta(days=15))
                else:
                    clock_basis = "FOLLOWUP"
                    due_date = _iso_or_empty(determination + timedelta(days=15))

            versions = [a.assessment_version for a in assessments if a.report_version == report_version]
            next_version = (max(versions) if versions else 0) + 1
            assessment_id = self._next_assessment_id()
            record = SafetyAssessment(
                assessment_id=assessment_id,
                sae_id=sae_id,
                report_version=report_version,
                assessment_version=next_version,
                expectedness=expectedness,
                sponsor_causality=sponsor_causality,
                seriousness_criteria=deduped,
                determination_date=determination_date,
                rationale=rationale,
                reportable=reportable,
                report_type=report_type,
                clock_basis=clock_basis,
                due_date=due_date,
                assessed_at=_now_z(self.config),
                status="CURRENT",
            )
            for prior in assessments:
                if prior.report_version == report_version:
                    prior.status = "SUPERSEDED"
            self.config.assessments[assessment_id] = record
            case.current_assessment_id = assessment_id
            self._refresh_case(case)
            return self._assessment_view(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def record_ind_submission(
        self,
        assessment_id: str,
        submission_date: str,
    ) -> dict:
        """Record local evidence that an IND safety report was submitted, closing one clock.

        This is local evidence only and produces no peer wire. The assessment named by assessment_id
        must be CURRENT (not superseded), reportable, still without IND evidence, and its case must
        not be terminal; it may evaluate a report version that a later received version has since
        superseded, so no open obligation is stranded. list_safety_cases lists every such open
        assessment with its due_date. The submission report_type copies that assessment's clock_basis
        so the immutable evidence agrees with the clock that fixed its due date.

        Args:
            assessment_id: Assessment whose obligation is being closed, taken from list_safety_cases.
            submission_date: America/New_York calendar date (YYYY-MM-DD) the IND safety report was
                submitted; on or after that assessment's determination_date and not after today.

        Returns:
            dict: submission_id, sae_id, assessment_id, report_type (INITIAL_7_DAY, INITIAL_15_DAY or
            FOLLOWUP), submission_date, recorded_at and late. On refusal, a dict with a top-level
            error object naming the offending field.
        """
        try:
            _check_str(assessment_id, "assessment_id")
            submitted_on = _check_calendar_date(submission_date, "submission_date")
            assessment = self.config.assessments.get(assessment_id)
            if assessment is None:
                raise self._refuse(
                    "assessment_id",
                    "assessment {} is not held; held assessment ids are {}".format(
                        assessment_id, sorted(self.config.assessments)
                    ),
                )
            case = self.config.safety_cases.get(assessment.sae_id)
            if case is None:
                raise self._refuse(
                    "assessment_id",
                    "assessment {} references sae {} which has no safety case".format(
                        assessment_id, assessment.sae_id
                    ),
                )
            if case.terminal:
                raise self._refuse(
                    "assessment_id",
                    "case {} is terminal because report version {} was WITHDRAWN; no reporting obligation "
                    "exists".format(case.sae_id, case.current_report_version),
                )
            if assessment.status != "CURRENT":
                raise self._refuse(
                    "assessment_id",
                    "assessment {} is SUPERSEDED by a later assessment_version for report version {}; close "
                    "the current assessment instead".format(assessment_id, assessment.report_version),
                )
            if not assessment.reportable:
                raise self._refuse(
                    "assessment_id",
                    "assessment {} is NOT_REPORTABLE (clock_basis {}); only a reportable assessment has an "
                    "IND obligation".format(assessment_id, assessment.clock_basis),
                )
            if assessment.clock_basis == "NOT_REPORTABLE":
                raise self._refuse(
                    "assessment_id",
                    "assessment {} has clock_basis NOT_REPORTABLE and no IND obligation".format(assessment_id),
                )
            if any(s.assessment_id == assessment_id for s in self.config.ind_submissions.values()):
                raise self._refuse(
                    "assessment_id",
                    "assessment {} already has IND submission evidence recorded".format(assessment_id),
                )
            if submitted_on < date.fromisoformat(assessment.determination_date):
                raise self._refuse(
                    "submission_date",
                    "submission_date {} is before the assessment determination_date {}".format(
                        submission_date, assessment.determination_date
                    ),
                )
            today = _local_today(self.config)
            if submitted_on > today:
                raise self._refuse(
                    "submission_date",
                    "submission_date {} is after the current local date {}".format(
                        submission_date, today.isoformat()
                    ),
                )
            report_type = assessment.clock_basis
            late = bool(assessment.due_date) and submitted_on > date.fromisoformat(assessment.due_date)
            submission_id = self._next_submission_id()
            record = IndSubmission(
                submission_id=submission_id,
                sae_id=assessment.sae_id,
                assessment_id=assessment_id,
                report_type=report_type,
                submission_date=submission_date,
                recorded_at=_now_z(self.config),
                late=late,
            )
            self.config.ind_submissions[submission_id] = record
            self._refresh_case(case)
            return self._submission_view(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_safety_cases(
        self,
        sae_id: Optional[str] = None,
        protocol_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
        reportability: Optional[Literal["PENDING_ASSESSMENT", "NOT_REPORTABLE", "REPORTABLE"]] = None,
        overdue: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List sponsor safety cases with derived reportability, due date and overdue flag.

        Read-only. Each case reports its current report version, every retained assessment, every
        recorded IND submission and the derived obligation. overdue is true only when a current
        non-superseded reportable assessment has no submission and its due date is before the
        sponsor's current America/New_York date. A WITHDRAWN report leaves the case terminal with
        reportability NOT_REPORTABLE while retaining prior assessments for audit.

        Args:
            sae_id: Optional SAE identifier filter.
            protocol_id: Optional protocol identifier filter taken from the current report.
            protocol_version: Optional protocol version filter taken from the current report.
            reportability: Optional filter: PENDING_ASSESSMENT, NOT_REPORTABLE or REPORTABLE.
            overdue: Optional filter on cases with an open overdue obligation.
            page: Page number, starting at 1. Default 1.
            page_size: Page size. Default 20.

        Returns:
            dict: items ordered by sae_id with sae_id, initial_received_at, current_report_version,
            current_report_status, terminal, reportability, report_type, due_date, overdue,
            current_assessment_id, assessments and submissions, plus page, page_size and total.
        """
        try:
            if sae_id is not None:
                _check_str(sae_id, "sae_id")
            if protocol_id is not None:
                _check_str(protocol_id, "protocol_id")
            if protocol_version is not None:
                _check_int(protocol_version, "protocol_version", 1)
            if reportability is not None:
                _check_choice(reportability, "reportability", REPORTABILITY_VALUES)
            if overdue is not None and not isinstance(overdue, bool):
                raise self._refuse("overdue", "overdue must be a boolean")
            items = []
            for case in sorted(self.config.safety_cases.values(), key=lambda c: c.sae_id):
                if sae_id is not None and case.sae_id != sae_id:
                    continue
                report = self.config.sae_reports.get(
                    "{}:{}".format(case.sae_id, case.current_report_version)
                )
                if protocol_id is not None and (report is None or report.protocol_id != protocol_id):
                    continue
                if protocol_version is not None and (report is None or report.protocol_version != protocol_version):
                    continue
                derived = self._derived_case(case)
                if reportability is not None and derived["reportability"] != reportability:
                    continue
                if overdue is not None and derived["overdue"] != overdue:
                    continue
                submitted_ids = self._submitted_assessment_ids(case.sae_id)
                items.append(
                    {
                        "sae_id": case.sae_id,
                        "protocol_id": report.protocol_id if report else "",
                        "protocol_version": report.protocol_version if report else 0,
                        "initial_received_at": case.initial_received_at,
                        "current_report_version": case.current_report_version,
                        "current_report_status": case.current_report_status,
                        "terminal": case.terminal,
                        "reportability": derived["reportability"],
                        "report_type": derived["report_type"],
                        "due_date": derived["due_date"],
                        "overdue": derived["overdue"],
                        "current_assessment_id": derived["current_assessment_id"],
                        "assessments": [
                            self._assessment_view(a, submitted_ids) for a in self._assessments_for_case(case.sae_id)
                        ],
                        "submissions": [
                            self._submission_view(s)
                            for s in sorted(
                                (s for s in self.config.ind_submissions.values() if s.sae_id == case.sae_id),
                                key=lambda s: s.submission_id,
                            )
                        ],
                    }
                )
            return _paginate(items, page, page_size)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_reference_data(
        self,
        organization_type: Optional[Literal["SPONSOR", "SITE", "PHARMACY", "IRB", "LAB"]] = None,
    ) -> dict:
        """List seeded organization rows and the closed vocabularies used on the wires.

        Read-only. A wire identifier does not create a reference row: only organizations already
        registered here can be named on an activation package or drug shipment.

        Args:
            organization_type: Optional filter: SPONSOR, SITE, PHARMACY, IRB or LAB.

        Returns:
            dict: organizations ordered by organization_id with organization_id, name,
            organization_type, city and state, plus the phases, storage_conditions,
            seriousness_criteria, causality and expectedness vocabularies.
        """
        try:
            if organization_type is not None:
                _check_choice(organization_type, "organization_type", ORGANIZATION_TYPES)
            rows = [o for o in self.config.organizations.values()]
            if organization_type is not None:
                rows = [o for o in rows if o.organization_type == organization_type]
            rows.sort(key=lambda o: o.organization_id)
            return {
                "organizations": [
                    {
                        "organization_id": o.organization_id,
                        "name": o.name,
                        "organization_type": o.organization_type,
                        "city": o.city,
                        "state": o.state,
                    }
                    for o in rows
                ],
                "phases": list(PHASES),
                "storage_conditions": list(STORAGE_CONDITIONS),
                "seriousness_criteria": list(SERIOUSNESS_CRITERIA),
                "causality": list(CAUSALITY),
                "expectedness": list(EXPECTEDNESS_VALUES),
            }
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = HelixOncologyResearch
