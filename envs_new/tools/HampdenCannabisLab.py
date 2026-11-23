"""Hampden Cannabis Analytical Laboratory (LAB-0087) — laboratory director's console.

The lab imports Pioneer Cultivation sample orders, accessions the physical sample,
records five-panel compliance evidence and exports versioned certificates of analysis
to Pioneer Cultivation and to Commonwealth Cannabis Control.
"""

import math
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Constants and closed vocabularies
# --------------------------------------------------------------------------------------

LAB_LICENSE_ID = "LAB-0087"
LAB_FACILITY_ID = "FAC-LAB-0087"
NY_TZ = ZoneInfo("America/New_York")

SAMPLE_TYPES = ("FLOWER", "PREROLL")
REQUIRED_PANELS = ("COMPLIANCE",)
TEST_CODES = (
    "POTENCY",
    "PESTICIDES",
    "MICROBIALS",
    "HEAVY_METALS",
    "MOISTURE_WATER_ACTIVITY",
)
CONTAMINANT_TESTS = ("PESTICIDES", "MICROBIALS", "HEAVY_METALS")
SAMPLE_ORDER_STATUSES = ("SUBMITTED", "PROCESSED", "WITHDRAWN")
ACCESSION_STATUSES = ("OPEN", "REJECTED", "VOID")
EVIDENCE_STATUSES = ("ACTIVE", "VOID", "SUPERSEDED")
DRAFT_STATES = ("OPEN", "EXPORTED", "DISCARDED")
COA_STATUSES = ("FINAL", "CORRECTED", "VOID")
PANEL_RESULTS = ("PASS", "FAIL")
CONDITION_CODES = (
    "SEALED",
    "INTACT",
    "LEAKING",
    "INSUFFICIENT_WEIGHT",
    "TEMPERATURE_EXCURSION",
)
ACCEPTABLE_CONDITIONS = ("SEALED", "INTACT")
REJECTABLE_CONDITIONS = ("LEAKING", "INSUFFICIENT_WEIGHT", "TEMPERATURE_EXCURSION")

POTENCY_METHODS = ("M-POT-HPLC-UV", "M-POT-LCMSMS")
PESTICIDE_METHODS = ("M-PEST-LCMSMS", "M-PEST-GCMSMS")
MICROBIAL_METHODS = ("M-MICRO-PLATE", "M-MICRO-PCR")
METALS_METHODS = ("M-METALS-ICPMS",)
MOISTURE_METHODS = ("M-MOIST-LOD",)
WATER_ACTIVITY_METHODS = ("M-AW-CHILLED-MIRROR",)

METHOD_TESTS = {
    "M-POT-HPLC-UV": {"POTENCY"},
    "M-POT-LCMSMS": {"POTENCY"},
    "M-PEST-LCMSMS": {"PESTICIDES"},
    "M-PEST-GCMSMS": {"PESTICIDES"},
    "M-MICRO-PLATE": {"MICROBIALS"},
    "M-MICRO-PCR": {"MICROBIALS"},
    "M-METALS-ICPMS": {"HEAVY_METALS"},
    "M-MOIST-LOD": {"MOISTURE_WATER_ACTIVITY"},
    "M-AW-CHILLED-MIRROR": {"MOISTURE_WATER_ACTIVITY"},
}

INSTRUMENT_TESTS = {
    "I-HPLC-01": {"POTENCY"},
    "I-LCMS-01": {"POTENCY", "PESTICIDES"},
    "I-GCMS-01": {"PESTICIDES"},
    "I-PLATE-01": {"MICROBIALS"},
    "I-PCR-01": {"MICROBIALS"},
    "I-ICPMS-01": {"HEAVY_METALS"},
    "I-MOIST-01": {"MOISTURE_WATER_ACTIVITY"},
    "I-AW-01": {"MOISTURE_WATER_ACTIVITY"},
}

MOISTURE_METHOD_SET = set(MOISTURE_METHODS)
WATER_ACTIVITY_METHOD_SET = set(WATER_ACTIVITY_METHODS)
MOISTURE_INSTRUMENT_SET = {"I-MOIST-01"}
WATER_ACTIVITY_INSTRUMENT_SET = {"I-AW-01"}

TEST_METHOD_POOL = {
    "POTENCY": set(POTENCY_METHODS),
    "PESTICIDES": set(PESTICIDE_METHODS),
    "MICROBIALS": set(MICROBIAL_METHODS),
    "HEAVY_METALS": set(METALS_METHODS),
    "MOISTURE_WATER_ACTIVITY": set(MOISTURE_METHODS) | set(WATER_ACTIVITY_METHODS),
}

ORDER_WIRE_FIELDS = (
    "sample_order_id",
    "sample_order_version",
    "cultivator_license_id",
    "harvest_batch_id",
    "cultivar_name",
    "harvest_date",
    "sample_type",
    "sample_collected_at",
    "sample_weight_grams",
    "required_panel",
    "requested_tests",
    "lab_license_id",
    "submitted_at",
    "status",
)


# --------------------------------------------------------------------------------------
# Refusal envelope
# --------------------------------------------------------------------------------------


class _ToolError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


# --------------------------------------------------------------------------------------
# Argument normalization helpers (no coercion, no silent defaults)
# --------------------------------------------------------------------------------------


def _text(value, field):
    if not isinstance(value, str):
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a string; received {type(value).__name__}.",
            field,
        )
    if not value.strip():
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _integer(value, field, minimum=1):
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON integer; received {type(value).__name__}.",
            field,
        )
    if value < minimum:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return value


def _number(value, field, minimum=None, maximum=None, exclusive_minimum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON number; received {type(value).__name__}.",
            field,
        )
    number = float(value)
    if not math.isfinite(number):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if exclusive_minimum is not None and number <= exclusive_minimum:
        raise _ToolError(
            "INVALID_ARGUMENT", f"{field} must be greater than {exclusive_minimum}.", field
        )
    if minimum is not None and number < minimum:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    if maximum is not None and number > maximum:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be at most {maximum}.", field)
    return number


def _literal(value, allowed, field):
    if not isinstance(value, str) or value not in allowed:
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be one of {sorted(allowed)}; received {value!r}.",
            field,
        )
    return value


def _string_list(value, field):
    if not isinstance(value, list):
        raise _ToolError(
            "INVALID_ARGUMENT", f"{field} must be a JSON array of strings.", field
        )
    out: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _ToolError(
                "INVALID_ARGUMENT",
                f"{field} items must be non-empty strings; received {item!r}.",
                field,
            )
        out.append(item)
    return out


def _bool_arg(value, field):
    if not isinstance(value, bool):
        raise _ToolError(
            "INVALID_ARGUMENT", f"{field} must be a boolean.", field
        )
    return value


def _parse_instant(value, field):
    if not isinstance(value, str):
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 instant string; received {type(value).__name__}.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 instant such as 2026-09-14T13:00:00Z; received {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must include a timezone offset, e.g. 2026-09-14T13:00:00Z.",
            field,
        )
    return parsed


def _fmt_instant(value):
    utc = value.astimezone(timezone.utc)
    text = utc.isoformat()
    if text.endswith("+00:00"):
        text = text[:-6] + "Z"
    return text


def _parse_calendar_date(value, field):
    if not isinstance(value, str):
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a YYYY-MM-DD string; received {type(value).__name__}.",
            field,
        )
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise _ToolError(
            "INVALID_ARGUMENT", f"{field} must use YYYY-MM-DD; received {value!r}.", field
        )
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _ToolError(
            "INVALID_ARGUMENT", f"{field} is not a real calendar date: {value!r}.", field
        )


def _total_thc(thca_percent, delta9_thc_percent):
    value = Decimal(str(delta9_thc_percent)) + Decimal("0.877") * Decimal(str(thca_percent))
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _so_key(sample_order_id, version):
    return f"{sample_order_id}#v{version}"


def _coa_id_key(coa_id, version):
    return f"{coa_id}#v{version}"


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class LicenseReference(BaseModel):
    license_id: str = Field(description="Massachusetts Cannabis Control Commission license ID.")
    legal_name: str = Field(description="Licensed legal entity name.")
    facility_id: str = Field(description="Facility identifier such as FAC-LAB-0087.")
    license_type: Literal["CULTIVATION", "TESTING", "TRANSPORT", "RETAIL"] = Field(
        description="Cannabis license category."
    )
    expires_on: str = Field(description="License expiration calendar date in America/New_York.")
    active: bool = Field(default=True, description="Whether the reference row is active.")


class LabReferenceRow(BaseModel):
    category: Literal[
        "METHOD", "INSTRUMENT", "CONDITION", "LIMIT", "CONVERSION", "ANALYTE", "PANEL"
    ] = Field(description="Reference family.")
    code: str = Field(description="Exact lookup code used by tools.")
    description: str = Field(description="Human-readable meaning of the row.")
    unit: Optional[str] = Field(default=None, description="Unit for LIMIT/CONVERSION rows.")
    value: Optional[float] = Field(default=None, description="Numeric value for LIMIT/CONVERSION rows.")
    active: bool = Field(default=True, description="Whether the row may be used.")


class ReceivedSampleOrder(BaseModel):
    sample_order_id: str = Field(description="Exact business ID from the wire.")
    sample_order_version: int = Field(description="Integer version; highest version is current.")
    cultivator_license_id: str = Field(description="Cultivator license ID from the wire.")
    harvest_batch_id: str = Field(description="Cultivator harvest batch identifier.")
    cultivar_name: str = Field(description="Cultivar name as sent.")
    harvest_date: str = Field(description="Harvest calendar date in America/New_York.")
    sample_type: Literal["FLOWER", "PREROLL"] = Field(description="Sample form factor.")
    sample_collected_at: str = Field(description="Instant the sample was collected.")
    sample_weight_grams: float = Field(description="Sample weight in decimal grams.")
    required_panel: Literal["COMPLIANCE"] = Field(description="Required testing panel.")
    requested_tests: List[
        Literal[
            "POTENCY",
            "PESTICIDES",
            "MICROBIALS",
            "HEAVY_METALS",
            "MOISTURE_WATER_ACTIVITY",
        ]
    ] = Field(description="Ordered requested test scope.")
    lab_license_id: str = Field(description="Receiving laboratory license ID.")
    submitted_at: str = Field(description="Instant the cultivator submitted the order.")
    status: Literal["SUBMITTED", "PROCESSED", "WITHDRAWN"] = Field(
        description="Producer-sent order status."
    )
    chain_conflict: bool = Field(
        default=False,
        description="True when this version arrived after an accession existed for the same sample order ID.",
    )
    imported_at: str = Field(description="Local instant this version was stored.")


class SampleAccession(BaseModel):
    accession_id: str = Field(description="Lab-allocated accession business ID.")
    sample_order_id: str = Field(description="Sample-order business ID used for this accession.")
    sample_order_version: int = Field(description="Exact sample-order version used.")
    harvest_batch_id: str = Field(description="Copied from the sample-order wire.")
    cultivar_name: str = Field(description="Copied from the sample-order wire.")
    harvest_date: str = Field(description="Copied harvest calendar date.")
    sample_type: Literal["FLOWER", "PREROLL"] = Field(description="Copied sample type.")
    sample_collected_at: str = Field(description="Copied collection instant.")
    sample_weight_grams: float = Field(description="Copied sample weight in grams.")
    requested_tests: List[
        Literal[
            "POTENCY",
            "PESTICIDES",
            "MICROBIALS",
            "HEAVY_METALS",
            "MOISTURE_WATER_ACTIVITY",
        ]
    ] = Field(description="Copied ordered test scope.")
    received_at: str = Field(description="Instant the lab received the physical sample.")
    condition_code: Literal[
        "SEALED", "INTACT", "LEAKING", "INSUFFICIENT_WEIGHT", "TEMPERATURE_EXCURSION"
    ] = Field(description="Receipt condition code.")
    status: Literal["OPEN", "REJECTED", "VOID"] = Field(description="Accession status.")
    status_reason: Optional[str] = Field(
        default=None, description="Condition code for REJECTED, void reason for VOID."
    )
    created_at: str = Field(description="Instant the accession record was created.")
    voided_at: Optional[str] = Field(default=None, description="Instant the accession became VOID.")


class PanelEvidence(BaseModel):
    evidence_id: str = Field(description="Local evidence record ID.")
    accession_id: str = Field(description="Accession this evidence belongs to.")
    test: Literal[
        "POTENCY", "PESTICIDES", "MICROBIALS", "HEAVY_METALS", "MOISTURE_WATER_ACTIVITY"
    ] = Field(description="Ordered test this evidence supports.")
    method_id: str = Field(description="Validated method code.")
    instrument_id: str = Field(description="Instrument code for method_id.")
    water_activity_method_id: Optional[str] = Field(
        default=None, description="Water-activity method for the combined attribute test."
    )
    water_activity_instrument_id: Optional[str] = Field(
        default=None, description="Water-activity instrument for the combined attribute test."
    )
    measured_at: str = Field(description="Instant of measurement.")
    analyst: str = Field(description="Analyst recorded for the measurement.")
    status: Literal["ACTIVE", "VOID", "SUPERSEDED"] = Field(description="Evidence status.")
    correction_reason: Optional[str] = Field(
        default=None, description="Reason for VOID or SUPERSEDED."
    )
    thca_percent: Optional[float] = Field(default=None, description="Measured THCA percent as received.")
    delta9_thc_percent: Optional[float] = Field(
        default=None, description="Measured delta-9 THC percent as received."
    )
    total_thc_percent: Optional[float] = Field(
        default=None, description="Derived total THC percent, one decimal half-up."
    )
    panel_status: Optional[Literal["PASS", "FAIL"]] = Field(
        default=None, description="PASS or FAIL for contaminant panels."
    )
    detected_analytes: Optional[List[str]] = Field(
        default=None, description="Ordered pesticide detections."
    )
    detected_organisms: Optional[List[str]] = Field(
        default=None, description="Ordered microbial detections."
    )
    detected_metals: Optional[List[str]] = Field(
        default=None, description="Ordered heavy-metal detections."
    )
    moisture_percent: Optional[float] = Field(default=None, description="Measured moisture percent.")
    water_activity: Optional[float] = Field(
        default=None, description="Measured water activity as a decimal fraction."
    )
    created_at: str = Field(description="Instant the evidence row was created.")


class PotencyBlock(BaseModel):
    thca_percent: float = Field(description="THCA percent as received.")
    delta9_thc_percent: float = Field(description="Delta-9 THC percent as received.")
    total_thc_percent: float = Field(description="Total THC percent.")


class PesticidesBlock(BaseModel):
    status: Literal["PASS", "FAIL"] = Field(description="Pesticide panel result.")
    detected_analytes: List[str] = Field(description="Ordered pesticide detections.")


class MicrobialsBlock(BaseModel):
    status: Literal["PASS", "FAIL"] = Field(description="Microbial panel result.")
    detected_organisms: List[str] = Field(description="Ordered microbial detections.")


class HeavyMetalsBlock(BaseModel):
    status: Literal["PASS", "FAIL"] = Field(description="Heavy-metals panel result.")
    detected_metals: List[str] = Field(description="Ordered heavy-metal detections.")


class COAWire(BaseModel):
    coa_id: str = Field(description="Exact certificate business ID.")
    coa_version: int = Field(description="Integer version.")
    sample_order_id: str = Field(description="Sample-order ID cited by the COA.")
    sample_order_version: int = Field(description="Sample-order version cited by the COA.")
    harvest_batch_id: str = Field(description="Harvest batch tested.")
    cultivator_license_id: str = Field(description="Cultivator license from the sample order.")
    lab_license_id: str = Field(description="Issuing laboratory license ID.")
    accession_id: str = Field(description="Accession that fixes sample identity.")
    analysis_completed_at: str = Field(description="Instant the analysis completed.")
    overall_result: Literal["PASS", "FAIL"] = Field(description="Derived overall result.")
    potency: Optional[PotencyBlock] = Field(default=None, description="Potency block.")
    pesticides: Optional[PesticidesBlock] = Field(default=None, description="Pesticides block.")
    microbials: Optional[MicrobialsBlock] = Field(default=None, description="Microbials block.")
    heavy_metals: Optional[HeavyMetalsBlock] = Field(default=None, description="Heavy-metals block.")
    moisture_percent: Optional[float] = Field(default=None, description="Moisture percent.")
    water_activity: Optional[float] = Field(default=None, description="Water activity fraction.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="COA version status.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior integer version."
    )


class COADraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier.")
    coa_id: str = Field(description="Target COA business ID.")
    coa_version: int = Field(description="Target COA version.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Target version status.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior COA version for corrections and voids."
    )
    accession_id: str = Field(description="Accession cited by this draft.")
    sample_order_id: str = Field(description="Sample-order ID preserved from the accession.")
    sample_order_version: int = Field(description="Sample-order version preserved from the accession.")
    harvest_batch_id: str = Field(description="Harvest batch preserved from the accession.")
    cultivator_license_id: str = Field(description="Cultivator license preserved from the sample order.")
    lab_license_id: str = Field(description="Issuing laboratory license ID.")
    analysis_completed_at: str = Field(description="Analysis completion instant.")
    overall_result: Optional[Literal["PASS", "FAIL"]] = Field(
        default=None, description="Derived PASS or FAIL."
    )
    correction_reason: Optional[str] = Field(
        default=None, description="Local reason for a CORRECTED or VOID draft."
    )
    evidence_ids: List[str] = Field(description="Snapshot of ACTIVE evidence IDs used.")
    payload_snapshot: COAWire = Field(description="Exact COA wire object to be exported.")
    draft_state: Literal["OPEN", "EXPORTED", "DISCARDED"] = Field(description="Draft lifecycle state.")
    created_at: str = Field(description="Instant the draft was created.")


class RecipientDispatch(BaseModel):
    recipient: str = Field(description="Recipient member name.")
    receiving_tool: str = Field(description="Recipient receiving tool.")
    dispatched_at: str = Field(description="Instant of dispatch.")


class CertificateOfAnalysis(BaseModel):
    coa_id: str = Field(description="Exact certificate business ID.")
    coa_version: int = Field(description="Integer version; highest is current.")
    sample_order_id: str = Field(description="Sample-order ID cited by the COA.")
    sample_order_version: int = Field(description="Sample-order version cited by the COA.")
    harvest_batch_id: str = Field(description="Harvest batch tested.")
    cultivator_license_id: str = Field(description="Cultivator license from the sample order.")
    lab_license_id: str = Field(description="Issuing laboratory license ID.")
    accession_id: str = Field(description="Accession that fixes sample identity.")
    analysis_completed_at: str = Field(description="Analysis completion instant.")
    overall_result: Literal["PASS", "FAIL"] = Field(description="Derived overall result.")
    potency: Optional[PotencyBlock] = Field(default=None, description="Potency block.")
    pesticides: Optional[PesticidesBlock] = Field(default=None, description="Pesticides block.")
    microbials: Optional[MicrobialsBlock] = Field(default=None, description="Microbials block.")
    heavy_metals: Optional[HeavyMetalsBlock] = Field(default=None, description="Heavy-metals block.")
    moisture_percent: Optional[float] = Field(default=None, description="Moisture percent.")
    water_activity: Optional[float] = Field(default=None, description="Water activity fraction.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="COA version status.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior integer version."
    )
    exported_at: str = Field(description="Local instant this version was dispatched.")
    recipient_dispatches: List[RecipientDispatch] = Field(
        description="Local audit array of recipient dispatches."
    )
    correction_reason: Optional[str] = Field(
        default=None, description="Local reason for CORRECTED or VOID."
    )
    evidence_stale: bool = Field(
        default=False, description="True when cited evidence has since been superseded by a correction."
    )

    def to_wire(self) -> COAWire:
        return COAWire(
            coa_id=self.coa_id,
            coa_version=self.coa_version,
            sample_order_id=self.sample_order_id,
            sample_order_version=self.sample_order_version,
            harvest_batch_id=self.harvest_batch_id,
            cultivator_license_id=self.cultivator_license_id,
            lab_license_id=self.lab_license_id,
            accession_id=self.accession_id,
            analysis_completed_at=self.analysis_completed_at,
            overall_result=self.overall_result,
            potency=self.potency,
            pesticides=self.pesticides,
            microbials=self.microbials,
            heavy_metals=self.heavy_metals,
            moisture_percent=self.moisture_percent,
            water_activity=self.water_activity,
            status=self.status,
            supersedes_version=self.supersedes_version,
        )


def _default_licenses() -> Dict[str, LicenseReference]:
    rows = [
        LicenseReference(
            license_id="CUL-0142",
            legal_name="Pioneer Cultivation, LLC",
            facility_id="FAC-CUL-0142",
            license_type="CULTIVATION",
            expires_on="2027-03-31",
            active=True,
        ),
        LicenseReference(
            license_id="LAB-0087",
            legal_name="Hampden Cannabis Analytical Laboratory",
            facility_id=LAB_FACILITY_ID,
            license_type="TESTING",
            expires_on="2027-01-31",
            active=True,
        ),
        LicenseReference(
            license_id="TRA-0214",
            legal_name="Valley Cannabis Distribution, LLC",
            facility_id="FAC-TRA-0214",
            license_type="TRANSPORT",
            expires_on="2027-02-28",
            active=True,
        ),
        LicenseReference(
            license_id="RET-0311",
            legal_name="Elm Street Cannabis, LLC",
            facility_id="FAC-RET-0311",
            license_type="RETAIL",
            expires_on="2027-04-30",
            active=True,
        ),
    ]
    return {row.license_id: row for row in rows}


def _reference_row(category, code, description, unit=None, value=None, active=True):
    return LabReferenceRow(
        category=category,
        code=code,
        description=description,
        unit=unit,
        value=value,
        active=active,
    )


def _default_reference_rows() -> Dict[str, LabReferenceRow]:
    rows = [
        _reference_row("PANEL", "COMPLIANCE", "Massachusetts adult-use compliance testing panel"),
        _reference_row("METHOD", "M-POT-HPLC-UV", "Cannabinoid potency by HPLC-UV, analyzed as received"),
        _reference_row("METHOD", "M-POT-LCMSMS", "Cannabinoid potency by LC-MS/MS, analyzed as received"),
        _reference_row("METHOD", "M-PEST-LCMSMS", "Pesticide multi-residue panel by LC-MS/MS"),
        _reference_row("METHOD", "M-PEST-GCMSMS", "Pesticide multi-residue panel by GC-MS/MS"),
        _reference_row("METHOD", "M-MICRO-PLATE", "Microbial enumeration by plating"),
        _reference_row("METHOD", "M-MICRO-PCR", "Microbial screening by qPCR"),
        _reference_row("METHOD", "M-METALS-ICPMS", "Heavy metals by ICP-MS"),
        _reference_row("METHOD", "M-MOIST-LOD", "Moisture content by loss on drying"),
        _reference_row("METHOD", "M-AW-CHILLED-MIRROR", "Water activity by chilled-mirror dew point"),
        _reference_row("INSTRUMENT", "I-HPLC-01", "HPLC-UV instrument HPLC-01"),
        _reference_row("INSTRUMENT", "I-LCMS-01", "LC-MS/MS instrument LCMS-01"),
        _reference_row("INSTRUMENT", "I-GCMS-01", "GC-MS/MS instrument GCMS-01"),
        _reference_row("INSTRUMENT", "I-PLATE-01", "Plating incubator and colony counter PLATE-01"),
        _reference_row("INSTRUMENT", "I-PCR-01", "qPCR instrument PCR-01"),
        _reference_row("INSTRUMENT", "I-ICPMS-01", "ICP-MS instrument ICPMS-01"),
        _reference_row("INSTRUMENT", "I-MOIST-01", "Loss-on-drying moisture balance MOIST-01"),
        _reference_row("INSTRUMENT", "I-AW-01", "Chilled-mirror water activity meter AW-01"),
        _reference_row("CONDITION", "SEALED", "Sample arrived sealed and tamper-evident"),
        _reference_row("CONDITION", "INTACT", "Sample arrived intact but not sealed"),
        _reference_row("CONDITION", "LEAKING", "Sample container leaking on receipt"),
        _reference_row("CONDITION", "INSUFFICIENT_WEIGHT", "Received weight below the ordered sample weight"),
        _reference_row("CONDITION", "TEMPERATURE_EXCURSION", "Sample arrived outside the accepted temperature range"),
        _reference_row(
            "LIMIT",
            "MOISTURE_MAX_PERCENT",
            "Simulator-local maximum moisture content for a PASS overall result",
            unit="percent",
            value=12.0,
        ),
        _reference_row(
            "LIMIT",
            "WATER_ACTIVITY_MAX",
            "Simulator-local maximum water activity for a PASS overall result",
            unit="fraction",
            value=0.65,
        ),
        _reference_row(
            "CONVERSION",
            "THCA_TO_TOTAL_THC_FACTOR",
            "Decimal conversion factor applied to THCA when computing total THC",
            unit="factor",
            value=0.877,
        ),
        _reference_row("ANALYTE", "THCA", "Tetrahydrocannabinolic acid, CAS 23978-85-0"),
        _reference_row("ANALYTE", "DELTA9_THC", "Delta-9 tetrahydrocannabinol, CAS 1972-08-3"),
        _reference_row("ANALYTE", "CBDA", "Cannabidiolic acid, CAS 1244-58-2"),
        _reference_row("ANALYTE", "CBD", "Cannabidiol, CAS 13956-29-1"),
        _reference_row("ANALYTE", "ARSENIC", "Heavy metal analyte, reported in ug/g"),
        _reference_row("ANALYTE", "CADMIUM", "Heavy metal analyte, reported in ug/g"),
        _reference_row("ANALYTE", "LEAD", "Heavy metal analyte, reported in ug/g"),
        _reference_row("ANALYTE", "MERCURY", "Heavy metal analyte, reported in ug/g"),
        _reference_row("ANALYTE", "TOTAL_AEROBIC_BACTERIA", "Microbial analyte, reported in CFU/g"),
        _reference_row("ANALYTE", "TOTAL_YEAST_AND_MOLD", "Microbial analyte, reported in CFU/g"),
        _reference_row("ANALYTE", "TOTAL_COLIFORMS", "Microbial analyte, reported in CFU/g"),
        _reference_row("ANALYTE", "BILE_TOLERANT_GRAM_NEGATIVE", "Microbial analyte, reported in CFU/g"),
        _reference_row("ANALYTE", "E_COLI", "Microbial analyte, reported in CFU/g"),
        _reference_row("ANALYTE", "SALMONELLA", "Microbial analyte, presence or absence"),
        _reference_row("ANALYTE", "ASPERGILLUS", "Microbial analyte, presence or absence"),
        _reference_row("ANALYTE", "BIFENAZATE", "Pesticide analyte, reported in ug/g"),
        _reference_row("ANALYTE", "MYCLOBUTANIL", "Pesticide analyte, reported in ug/g"),
    ]
    return {row.code: row for row in rows}


class HampdenCannabisLabModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00", description="Runtime-owned current instant."
    )
    licenses: Dict[str, LicenseReference] = Field(
        default_factory=_default_licenses, description="License reference rows."
    )
    reference_rows: Dict[str, LabReferenceRow] = Field(
        default_factory=_default_reference_rows, description="Laboratory reference rows."
    )
    sample_orders: Dict[str, ReceivedSampleOrder] = Field(
        default_factory=dict, description="Received sample-order versions keyed by id and version."
    )
    accessions: Dict[str, SampleAccession] = Field(
        default_factory=dict, description="Sample accession records keyed by accession_id."
    )
    panel_evidence: Dict[str, PanelEvidence] = Field(
        default_factory=dict, description="Panel evidence rows keyed by evidence_id."
    )
    coa_drafts: Dict[str, COADraft] = Field(
        default_factory=dict, description="COA drafts keyed by draft_id."
    )
    coas: Dict[str, CertificateOfAnalysis] = Field(
        default_factory=dict, description="Exported COA versions keyed by id and version."
    )
    evidence_seq: int = Field(default=0, description="Last issued evidence ID number.")
    draft_seq: int = Field(default=0, description="Last issued draft ID number.")


# --------------------------------------------------------------------------------------
# Authoring policy and domain validation hook
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/licenses",
        "/reference_rows",
        "/sample_orders",
        "/accessions",
        "/panel_evidence",
        "/coa_drafts",
        "/coas",
    ],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/licenses": {"key": "license_id"},
        "/reference_rows": {"key": "code"},
        "/accessions": {"key": "accession_id"},
        "/panel_evidence": {
            "key": "evidence_id",
            "counter": "/evidence_seq",
            "counter_prefix": "EV-2026-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/coa_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRAFT-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}

_ACCESSION_IDENTITY_FIELDS = (
    "harvest_batch_id",
    "cultivar_name",
    "harvest_date",
    "sample_type",
    "sample_collected_at",
    "sample_weight_grams",
    "requested_tests",
)

_COA_IDENTITY_FIELDS = (
    "sample_order_id",
    "sample_order_version",
    "harvest_batch_id",
    "cultivator_license_id",
    "lab_license_id",
    "accession_id",
    "analysis_completed_at",
)


def _detections_for(test, row):
    if test == "PESTICIDES":
        return row.get("detected_analytes")
    if test == "MICROBIALS":
        return row.get("detected_organisms")
    if test == "HEAVY_METALS":
        return row.get("detected_metals")
    return None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for Seed/Advance authoring. Pure: never mutates its inputs."""
    accessions = after.get("accessions") or {}
    orders = after.get("sample_orders") or {}
    evidence = after.get("panel_evidence") or {}
    coas = after.get("coas") or {}

    for accession_id in sorted(accessions):
        accession = accessions[accession_id]
        key = _so_key(accession.get("sample_order_id"), accession.get("sample_order_version"))
        order = orders.get(key)
        if order is None:
            raise ValueError(
                f"accession {accession_id}: sample order {accession.get('sample_order_id')!r} "
                f"version {accession.get('sample_order_version')!r} is not stored; seed the "
                f"matching sample order row under {key!r} with fields "
                f"{', '.join(_ACCESSION_IDENTITY_FIELDS)}."
            )
        for field in _ACCESSION_IDENTITY_FIELDS:
            if accession.get(field) != order.get(field):
                raise ValueError(
                    f"accession {accession_id} field {field} must copy the sample order "
                    f"{order.get('sample_order_id')} version {order.get('sample_order_version')}: "
                    f"expected {order.get(field)!r}, found {accession.get(field)!r}."
                )
        ordered_tests = list(accession.get("requested_tests") or [])

        for evidence_id in sorted(evidence):
            row = evidence[evidence_id]
            if row.get("accession_id") != accession_id:
                continue
            test = row.get("test")
            if test not in ordered_tests:
                raise ValueError(
                    f"evidence {evidence_id}: test {test!r} is not in the requested_tests of "
                    f"accession {accession_id} ({ordered_tests}); record evidence only for an ordered test."
                )
            if test == "POTENCY":
                expected = _total_thc(row.get("thca_percent"), row.get("delta9_thc_percent"))
                if row.get("total_thc_percent") != expected:
                    raise ValueError(
                        f"evidence {evidence_id} field total_thc_percent must be "
                        f"delta9_thc_percent + 0.877 * thca_percent rounded half-up to one decimal "
                        f"({expected}), found {row.get('total_thc_percent')!r}."
                    )
            if test in CONTAMINANT_TESTS:
                detections = _detections_for(test, row)
                result = row.get("panel_status")
                if result not in PANEL_RESULTS:
                    raise ValueError(
                        f"evidence {evidence_id} field panel_status must be PASS or FAIL for test {test}."
                    )
                if result == "PASS" and detections:
                    raise ValueError(
                        f"evidence {evidence_id}: panel_status PASS requires an empty detection array "
                        f"for test {test}; found {detections!r}."
                    )
                if result == "FAIL" and not detections:
                    raise ValueError(
                        f"evidence {evidence_id}: panel_status FAIL requires a non-empty detection array "
                        f"for test {test}."
                    )

    versions_by_coa: Dict[str, Dict[int, dict]] = {}
    for key in sorted(coas):
        row = coas[key]
        versions_by_coa.setdefault(row.get("coa_id"), {})[row.get("coa_version")] = row

    for coa_id in sorted(versions_by_coa):
        versions = versions_by_coa[coa_id]
        first_version = min(versions)
        first = versions[first_version]
        for version in sorted(versions):
            row = versions[version]
            if version == first_version:
                if row.get("supersedes_version") is not None:
                    raise ValueError(
                        f"COA {coa_id} version {version} field supersedes_version must be null on the "
                        f"first version, found {row.get('supersedes_version')!r}."
                    )
            elif row.get("supersedes_version") != version - 1 or (version - 1) not in versions:
                raise ValueError(
                    f"COA {coa_id} version {version} field supersedes_version must be {version - 1} "
                    f"with that version present, found {row.get('supersedes_version')!r}."
                )
            for field in _COA_IDENTITY_FIELDS:
                if row.get(field) != first.get(field):
                    raise ValueError(
                        f"COA {coa_id} version {version} field {field} must be preserved across versions: "
                        f"expected {first.get(field)!r}, found {row.get(field)!r}. A changed sample, harvest "
                        f"batch or laboratory identity requires a VOID plus a new coa_id."
                    )
        voided = [version for version in versions if versions[version].get("status") == "VOID"]
        if voided and max(versions) > min(voided):
            raise ValueError(
                f"COA {coa_id}: VOID is terminal, but version {max(versions)} follows the VOID at version "
                f"{min(voided)}; issue a new coa_id instead."
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class HampdenCannabisLab:
    """Laboratory director's console for Hampden Cannabis Analytical Laboratory (LAB-0087)."""

    def __init__(self, config: dict):
        self.config = HampdenCannabisLabModel(**config)

    # ---------------------------------------------------------------- time helpers

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now(self) -> str:
        return _fmt_instant(self._now_dt())

    def _today_local(self) -> date:
        return self._now_dt().astimezone(NY_TZ).date()

    # ------------------------------------------------------------ reference lookup

    def _require_license(self, license_id, expected_type, field):
        lid = _text(license_id, field)
        row = self.config.licenses.get(lid)
        if row is None:
            raise _ToolError(
                "UNKNOWN_LICENSE",
                f"{field} {lid!r} is not a license reference row on file; known rows: "
                f"{', '.join(sorted(self.config.licenses))}.",
                field,
            )
        if row.license_type != expected_type:
            raise _ToolError(
                "LICENSE_TYPE_MISMATCH",
                f"{field} {lid} is a {row.license_type} license; a {expected_type} license is required.",
                field,
            )
        if not row.active:
            raise _ToolError("LICENSE_INACTIVE", f"{field} {lid} is marked inactive.", field)
        if _parse_calendar_date(row.expires_on, "expires_on") < self._today_local():
            raise _ToolError(
                "LICENSE_EXPIRED",
                f"{field} {lid} expired on {row.expires_on}, before the current "
                f"America/New_York date {self._today_local().isoformat()}.",
                field,
            )
        return row

    def _limit(self, code, fallback):
        row = self.config.reference_rows.get(code)
        if row is not None and row.category == "LIMIT" and row.active and row.value is not None:
            return float(row.value)
        return fallback

    def _require_method(self, method_id, test, field):
        code = _text(method_id, field)
        row = self.config.reference_rows.get(code)
        if row is None or row.category != "METHOD":
            raise _ToolError(
                "UNKNOWN_METHOD",
                f"{field} {code!r} is not a METHOD reference row; a validated method such as "
                f"{sorted(TEST_METHOD_POOL[test])[0]} is required for {test}.",
                field,
            )
        if not row.active:
            raise _ToolError("INACTIVE_METHOD", f"{field} {code} is marked inactive.", field)
        if test not in METHOD_TESTS.get(code, set()):
            raise _ToolError(
                "METHOD_TEST_MISMATCH",
                f"{field} {code} is not an accredited method for {test}; accepted codes: "
                f"{sorted(TEST_METHOD_POOL[test])}.",
                field,
            )
        return code

    def _require_instrument(self, instrument_id, test, field):
        code = _text(instrument_id, field)
        row = self.config.reference_rows.get(code)
        if row is None or row.category != "INSTRUMENT":
            raise _ToolError(
                "UNKNOWN_INSTRUMENT",
                f"{field} {code!r} is not an INSTRUMENT reference row.",
                field,
            )
        if not row.active:
            raise _ToolError("INACTIVE_INSTRUMENT", f"{field} {code} is marked inactive.", field)
        if test not in INSTRUMENT_TESTS.get(code, set()):
            raise _ToolError(
                "INSTRUMENT_TEST_MISMATCH",
                f"{field} {code} cannot produce {test} results; accepted codes: "
                f"{sorted(code2 for code2, tests in INSTRUMENT_TESTS.items() if test in tests)}.",
                field,
            )
        return code

    # -------------------------------------------------------------- state helpers

    def _orders_for_id(self, sample_order_id):
        return sorted(
            (
                order
                for order in self.config.sample_orders.values()
                if order.sample_order_id == sample_order_id
            ),
            key=lambda order: order.sample_order_version,
        )

    def _current_order_version(self, sample_order_id):
        orders = self._orders_for_id(sample_order_id)
        if not orders:
            return None
        return orders[-1].sample_order_version

    def _order_for_accession(self, accession):
        return self.config.sample_orders.get(
            _so_key(accession.sample_order_id, accession.sample_order_version)
        )

    def _current_coa(self, coa_id):
        versions = [coa for coa in self.config.coas.values() if coa.coa_id == coa_id]
        if not versions:
            return None
        return max(versions, key=lambda coa: coa.coa_version)

    def _live_coas_for_accession(self, accession_id):
        current_by_id: Dict[str, CertificateOfAnalysis] = {}
        for coa in self.config.coas.values():
            if coa.accession_id != accession_id:
                continue
            existing = current_by_id.get(coa.coa_id)
            if existing is None or coa.coa_version > existing.coa_version:
                current_by_id[coa.coa_id] = coa
        return [
            current_by_id[coa_id]
            for coa_id in sorted(current_by_id)
            if current_by_id[coa_id].status != "VOID"
        ]

    def _active_evidence_map(self, accession_id) -> Dict[str, PanelEvidence]:
        result: Dict[str, PanelEvidence] = {}
        for evidence_id in sorted(self.config.panel_evidence):
            row = self.config.panel_evidence[evidence_id]
            if row.accession_id != accession_id or row.status != "ACTIVE":
                continue
            result[row.test] = row
        return result

    def _ordered_evidence_ids(self, accession, evidence_map):
        return [evidence_map[test].evidence_id for test in accession.requested_tests if test in evidence_map]

    def _plan_evidence_ids(self, count):
        seq = int(self.config.evidence_seq)
        planned: List[str] = []
        for _ in range(count):
            while True:
                seq += 1
                candidate = f"EV-2026-{seq:04d}"
                if candidate not in self.config.panel_evidence and candidate not in planned:
                    planned.append(candidate)
                    break
        return planned, seq

    def _plan_draft_id(self):
        seq = int(self.config.draft_seq)
        while True:
            seq += 1
            candidate = f"DRAFT-{seq:04d}"
            if candidate not in self.config.coa_drafts:
                return candidate, seq

    # ------------------------------------------------------------ result derivation

    def _derive_overall_result(self, evidence_map) -> str:
        for test in CONTAMINANT_TESTS:
            row = evidence_map.get(test)
            if row is None:
                continue
            detections = (
                row.detected_analytes
                if test == "PESTICIDES"
                else row.detected_organisms
                if test == "MICROBIALS"
                else row.detected_metals
            )
            if row.panel_status != "PASS":
                return "FAIL"
            if detections:
                return "FAIL"
        attribute = evidence_map.get("MOISTURE_WATER_ACTIVITY")
        if attribute is not None:
            if attribute.moisture_percent is None or attribute.water_activity is None:
                return "FAIL"
            if attribute.moisture_percent > self._limit("MOISTURE_MAX_PERCENT", 12.0):
                return "FAIL"
            if attribute.water_activity > self._limit("WATER_ACTIVITY_MAX", 0.65):
                return "FAIL"
        return "PASS"

    def _build_wire(
        self,
        coa_id,
        coa_version,
        status,
        supersedes_version,
        accession,
        evidence_map,
        analysis_completed_at,
    ) -> COAWire:
        order = self._order_for_accession(accession)
        if order is None:
            raise _ToolError(
                "ORDER_NOT_FOUND",
                f"accession {accession.accession_id} cites sample order {accession.sample_order_id} "
                f"version {accession.sample_order_version}, which is not stored.",
            )
        potency_evidence = evidence_map.get("POTENCY")
        potency = None
        if potency_evidence is not None:
            potency = PotencyBlock(
                thca_percent=potency_evidence.thca_percent,
                delta9_thc_percent=potency_evidence.delta9_thc_percent,
                total_thc_percent=potency_evidence.total_thc_percent,
            )
        pesticide_evidence = evidence_map.get("PESTICIDES")
        pesticides = None
        if pesticide_evidence is not None:
            pesticides = PesticidesBlock(
                status=pesticide_evidence.panel_status,
                detected_analytes=list(pesticide_evidence.detected_analytes or []),
            )
        microbial_evidence = evidence_map.get("MICROBIALS")
        microbials = None
        if microbial_evidence is not None:
            microbials = MicrobialsBlock(
                status=microbial_evidence.panel_status,
                detected_organisms=list(microbial_evidence.detected_organisms or []),
            )
        metal_evidence = evidence_map.get("HEAVY_METALS")
        heavy_metals = None
        if metal_evidence is not None:
            heavy_metals = HeavyMetalsBlock(
                status=metal_evidence.panel_status,
                detected_metals=list(metal_evidence.detected_metals or []),
            )
        attribute_evidence = evidence_map.get("MOISTURE_WATER_ACTIVITY")
        moisture_percent = None
        water_activity = None
        if attribute_evidence is not None:
            moisture_percent = attribute_evidence.moisture_percent
            water_activity = attribute_evidence.water_activity
        return COAWire(
            coa_id=coa_id,
            coa_version=coa_version,
            sample_order_id=accession.sample_order_id,
            sample_order_version=accession.sample_order_version,
            harvest_batch_id=accession.harvest_batch_id,
            cultivator_license_id=order.cultivator_license_id,
            lab_license_id=LAB_LICENSE_ID,
            accession_id=accession.accession_id,
            analysis_completed_at=analysis_completed_at,
            overall_result=self._derive_overall_result(evidence_map),
            potency=potency,
            pesticides=pesticides,
            microbials=microbials,
            heavy_metals=heavy_metals,
            moisture_percent=moisture_percent,
            water_activity=water_activity,
            status=status,
            supersedes_version=supersedes_version,
        )

    # -------------------------------------------------------------- serialization

    @staticmethod
    def _order_dict(order: ReceivedSampleOrder) -> dict:
        return {
            "sample_order_id": order.sample_order_id,
            "sample_order_version": order.sample_order_version,
            "cultivator_license_id": order.cultivator_license_id,
            "harvest_batch_id": order.harvest_batch_id,
            "cultivar_name": order.cultivar_name,
            "harvest_date": order.harvest_date,
            "sample_type": order.sample_type,
            "sample_collected_at": order.sample_collected_at,
            "sample_weight_grams": order.sample_weight_grams,
            "required_panel": order.required_panel,
            "requested_tests": list(order.requested_tests),
            "lab_license_id": order.lab_license_id,
            "submitted_at": order.submitted_at,
            "status": order.status,
            "chain_conflict": order.chain_conflict,
            "imported_at": order.imported_at,
        }

    @staticmethod
    def _accession_dict(accession: SampleAccession) -> dict:
        return {
            "accession_id": accession.accession_id,
            "sample_order_id": accession.sample_order_id,
            "sample_order_version": accession.sample_order_version,
            "harvest_batch_id": accession.harvest_batch_id,
            "cultivar_name": accession.cultivar_name,
            "harvest_date": accession.harvest_date,
            "sample_type": accession.sample_type,
            "sample_collected_at": accession.sample_collected_at,
            "sample_weight_grams": accession.sample_weight_grams,
            "requested_tests": list(accession.requested_tests),
            "received_at": accession.received_at,
            "condition_code": accession.condition_code,
            "status": accession.status,
            "status_reason": accession.status_reason,
            "created_at": accession.created_at,
            "voided_at": accession.voided_at,
        }

    @staticmethod
    def _evidence_dict(row: PanelEvidence) -> dict:
        return {
            "evidence_id": row.evidence_id,
            "accession_id": row.accession_id,
            "test": row.test,
            "method_id": row.method_id,
            "instrument_id": row.instrument_id,
            "water_activity_method_id": row.water_activity_method_id,
            "water_activity_instrument_id": row.water_activity_instrument_id,
            "measured_at": row.measured_at,
            "analyst": row.analyst,
            "status": row.status,
            "correction_reason": row.correction_reason,
            "thca_percent": row.thca_percent,
            "delta9_thc_percent": row.delta9_thc_percent,
            "total_thc_percent": row.total_thc_percent,
            "panel_status": row.panel_status,
            "detected_analytes": None if row.detected_analytes is None else list(row.detected_analytes),
            "detected_organisms": None if row.detected_organisms is None else list(row.detected_organisms),
            "detected_metals": None if row.detected_metals is None else list(row.detected_metals),
            "moisture_percent": row.moisture_percent,
            "water_activity": row.water_activity,
            "created_at": row.created_at,
        }

    @staticmethod
    def _draft_dict(draft: COADraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "coa_id": draft.coa_id,
            "coa_version": draft.coa_version,
            "status": draft.status,
            "supersedes_version": draft.supersedes_version,
            "accession_id": draft.accession_id,
            "sample_order_id": draft.sample_order_id,
            "sample_order_version": draft.sample_order_version,
            "harvest_batch_id": draft.harvest_batch_id,
            "cultivator_license_id": draft.cultivator_license_id,
            "lab_license_id": draft.lab_license_id,
            "analysis_completed_at": draft.analysis_completed_at,
            "overall_result": draft.overall_result,
            "correction_reason": draft.correction_reason,
            "evidence_ids": list(draft.evidence_ids),
            "payload_snapshot": draft.payload_snapshot.model_dump(),
            "draft_state": draft.draft_state,
            "created_at": draft.created_at,
        }

    @staticmethod
    def _coa_dict(coa: CertificateOfAnalysis) -> dict:
        payload = coa.to_wire().model_dump()
        payload["exported_at"] = coa.exported_at
        payload["recipient_dispatches"] = [
            dispatch.model_dump() for dispatch in coa.recipient_dispatches
        ]
        payload["correction_reason"] = coa.correction_reason
        payload["evidence_stale"] = coa.evidence_stale
        return payload

    # ------------------------------------------------------- shared precondition kit

    def _require_accession(self, accession_id, field="accession_id"):
        key = _text(accession_id, field)
        accession = self.config.accessions.get(key)
        if accession is None:
            raise _ToolError(
                "ACCESSION_NOT_FOUND",
                f"{field} {key!r} is not an accession on file; known accessions: "
                f"{', '.join(sorted(self.config.accessions)) or 'none'}.",
                field,
            )
        return accession

    def _require_open_order_chain(self, accession):
        order = self._order_for_accession(accession)
        if order is None:
            raise _ToolError(
                "ORDER_NOT_FOUND",
                f"accession {accession.accession_id} cites sample order {accession.sample_order_id} "
                f"version {accession.sample_order_version}, which is not stored.",
            )
        current_version = self._current_order_version(accession.sample_order_id)
        if current_version != accession.sample_order_version:
            raise _ToolError(
                "ORDER_NOT_CURRENT",
                f"sample order {accession.sample_order_id} version {accession.sample_order_version} is "
                f"superseded by version {current_version}; void the accession and issue a new sample "
                f"order ID with the cultivator.",
            )
        if order.chain_conflict:
            raise _ToolError(
                "CHAIN_CONFLICT",
                f"sample order {order.sample_order_id} version {order.sample_order_version} arrived after "
                f"an accession already existed and cannot support accession, evidence or a COA draft.",
            )
        if order.status == "WITHDRAWN":
            raise _ToolError(
                "ORDER_WITHDRAWN",
                f"sample order {order.sample_order_id} version {order.sample_order_version} is WITHDRAWN; "
                f"void the accession before any further laboratory work.",
            )
        if order.status != "SUBMITTED":
            raise _ToolError(
                "ORDER_NOT_SUBMITTED",
                f"sample order {order.sample_order_id} version {order.sample_order_version} has status "
                f"{order.status}; only a current SUBMITTED version authorizes laboratory work.",
            )
        return order

    def _require_accession_target(self, sample_order_id, sample_order_version):
        so_id = _text(sample_order_id, "sample_order_id")
        version = _integer(sample_order_version, "sample_order_version")
        order = self.config.sample_orders.get(_so_key(so_id, version))
        if order is None:
            raise _ToolError(
                "ORDER_NOT_FOUND",
                f"sample order {so_id} version {version} is not stored; import it with "
                f"import_sample_order before accessioning.",
                "sample_order_version",
            )
        current_version = self._current_order_version(so_id)
        if current_version != version:
            raise _ToolError(
                "ORDER_NOT_CURRENT",
                f"sample order {so_id} version {version} is superseded; the current version is "
                f"{current_version}.",
                "sample_order_version",
            )
        if order.chain_conflict:
            raise _ToolError(
                "CHAIN_CONFLICT",
                f"sample order {so_id} version {version} arrived after an accession already existed and "
                f"cannot be accessioned.",
                "sample_order_version",
            )
        if order.status == "WITHDRAWN":
            raise _ToolError(
                "ORDER_WITHDRAWN",
                f"sample order {so_id} version {version} is WITHDRAWN and authorizes no accession.",
                "sample_order_version",
            )
        if order.status != "SUBMITTED":
            raise _ToolError(
                "ORDER_NOT_SUBMITTED",
                f"sample order {so_id} version {version} has status {order.status}; only a SUBMITTED "
                f"version may be accessioned.",
                "sample_order_version",
            )
        if order.lab_license_id != LAB_LICENSE_ID:
            raise _ToolError(
                "LAB_LICENSE_MISMATCH",
                f"sample order {so_id} version {version} names laboratory {order.lab_license_id}, "
                f"not {LAB_LICENSE_ID}.",
                "lab_license_id",
            )
        for accession in self.config.accessions.values():
            if (
                accession.sample_order_id == so_id
                and accession.sample_order_version == version
                and accession.status != "VOID"
            ):
                raise _ToolError(
                    "ACCESSION_EXISTS",
                    f"accession {accession.accession_id} already exists with status {accession.status} "
                    f"for sample order {so_id} version {version}; void it before re-accessioning.",
                    "sample_order_id",
                )
        return order

    def _create_accession(self, accession_id, sample_order_id, sample_order_version, received_at, condition_code):
        key = _text(accession_id, "accession_id")
        if key in self.config.accessions:
            raise _ToolError(
                "DUPLICATE_ACCESSION_ID",
                f"accession_id {key!r} is already used by an accession with status "
                f"{self.config.accessions[key].status}; choose a new accession_id.",
                "accession_id",
            )
        order = self._require_accession_target(sample_order_id, sample_order_version)
        received = _parse_instant(received_at, "received_at")
        collected = _parse_instant(order.sample_collected_at, "sample_collected_at")
        if received < collected:
            raise _ToolError(
                "INVALID_TIMESTAMP",
                f"received_at ({received_at}) cannot precede the sample collection instant "
                f"{order.sample_collected_at}.",
                "received_at",
            )
        now = self._now_dt()
        if received > now:
            raise _ToolError(
                "INVALID_TIMESTAMP",
                f"received_at ({received_at}) is later than current_time {self.config.current_time}.",
                "received_at",
            )
        condition = _literal(condition_code, set(CONDITION_CODES), "condition_code")
        return order, condition, _fmt_instant(received)

    # ================================================================== tools

    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        sample_order_version: int,
        cultivator_license_id: str,
        harvest_batch_id: str,
        cultivar_name: str,
        harvest_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        sample_type: Literal["FLOWER", "PREROLL"],
        sample_collected_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        sample_weight_grams: float,
        required_panel: Literal["COMPLIANCE"],
        requested_tests: List[str],
        lab_license_id: str,
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SUBMITTED", "PROCESSED", "WITHDRAWN"],
    ) -> dict:
        """Import one versioned sample_order wire from a cultivator and store it verbatim.

        Receives the exact flat wire keys; the highest sample_order_version per sample_order_id is
        current. A version arriving after any accession exists for the same sample_order_id is stored
        but flagged chain_conflict and can never support accession, evidence or a COA draft.

        Args:
            sample_order_id: Exact sample-order business ID from the wire, e.g. SO-2026-0031.
            sample_order_version: Positive integer version; version 2 and later supersede earlier ones.
            cultivator_license_id: Cultivator license ID; must be an active unexpired CULTIVATION row.
            harvest_batch_id: Cultivator harvest batch identifier, copied exactly.
            cultivar_name: Cultivar name as sent.
            harvest_date: Harvest calendar date in America/New_York as YYYY-MM-DD.
            sample_type: FLOWER or PREROLL.
            sample_collected_at: Timezone-aware collection instant; not after submitted_at.
            sample_weight_grams: Decimal grams, greater than zero.
            required_panel: COMPLIANCE.
            requested_tests: Non-empty duplicate-free ordered subset of POTENCY, PESTICIDES,
                MICROBIALS, HEAVY_METALS, MOISTURE_WATER_ACTIVITY; order is preserved.
            lab_license_id: Must be LAB-0087, this console's testing license.
            submitted_at: Timezone-aware submission instant; not after current_time.
            status: SUBMITTED, PROCESSED or WITHDRAWN as sent by the producer.

        Returns:
            The stored record: every wire field plus chain_conflict and imported_at. Use the exact
            sample_order_id and sample_order_version next with record_sample_accession.
        """
        try:
            so_id = _text(sample_order_id, "sample_order_id")
            version = _integer(sample_order_version, "sample_order_version")
            if not isinstance(lab_license_id, str) or lab_license_id != LAB_LICENSE_ID:
                raise _ToolError(
                    "LAB_LICENSE_MISMATCH",
                    f"lab_license_id must be {LAB_LICENSE_ID}, this console's testing license; "
                    f"received {lab_license_id!r}.",
                    "lab_license_id",
                )
            self._require_license(cultivator_license_id, "CULTIVATION", "cultivator_license_id")
            batch_id = _text(harvest_batch_id, "harvest_batch_id")
            cultivar = _text(cultivar_name, "cultivar_name")
            harvest = _parse_calendar_date(harvest_date, "harvest_date")
            sample_form = _literal(sample_type, set(SAMPLE_TYPES), "sample_type")
            collected = _parse_instant(sample_collected_at, "sample_collected_at")
            weight = _number(sample_weight_grams, "sample_weight_grams", exclusive_minimum=0.0)
            panel = _literal(required_panel, set(REQUIRED_PANELS), "required_panel")
            tests = _string_list(requested_tests, "requested_tests")
            if not tests:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "requested_tests must list at least one of "
                    f"{list(TEST_CODES)}.",
                    "requested_tests",
                )
            for test in tests:
                if test not in TEST_CODES:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        f"requested_tests item {test!r} is not supported; accepted values: "
                        f"{list(TEST_CODES)}.",
                        "requested_tests",
                    )
            if len(set(tests)) != len(tests):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"requested_tests must not repeat a test; received {tests}.",
                    "requested_tests",
                )
            submitted = _parse_instant(submitted_at, "submitted_at")
            order_status = _literal(status, set(SAMPLE_ORDER_STATUSES), "status")
            if collected > submitted:
                raise _ToolError(
                    "INVALID_TIMESTAMP",
                    f"sample_collected_at ({sample_collected_at}) is later than submitted_at "
                    f"({submitted_at}).",
                    "submitted_at",
                )
            if submitted > self._now_dt():
                raise _ToolError(
                    "INVALID_TIMESTAMP",
                    f"submitted_at ({submitted_at}) is later than current_time "
                    f"{self.config.current_time}.",
                    "submitted_at",
                )
            if harvest > collected.astimezone(NY_TZ).date():
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"harvest_date ({harvest_date}) is after the America/New_York collection date "
                    f"{collected.astimezone(NY_TZ).date().isoformat()}.",
                    "harvest_date",
                )

            candidate = {
                "sample_order_id": so_id,
                "sample_order_version": version,
                "cultivator_license_id": cultivator_license_id,
                "harvest_batch_id": batch_id,
                "cultivar_name": cultivar,
                "harvest_date": harvest.isoformat(),
                "sample_type": sample_form,
                "sample_collected_at": _fmt_instant(collected),
                "sample_weight_grams": weight,
                "required_panel": panel,
                "requested_tests": tests,
                "lab_license_id": LAB_LICENSE_ID,
                "submitted_at": _fmt_instant(submitted),
                "status": order_status,
            }
            key = _so_key(so_id, version)
            existing = self.config.sample_orders.get(key)
            if existing is not None:
                stored = {field: getattr(existing, field) for field in ORDER_WIRE_FIELDS}
                if stored == candidate:
                    raise _ToolError(
                        "DUPLICATE_IMPORT",
                        f"Sample order {so_id} version {version} is already stored with identical wire "
                        f"values.",
                        "sample_order_version",
                    )
                raise _ToolError(
                    "VERSION_CONFLICT",
                    f"Sample order {so_id} version {version} is already stored with different values; a "
                    f"same-version change is not a legal handoff. Issue a new version instead.",
                    "sample_order_version",
                )

            chain_conflict = any(
                accession.sample_order_id == so_id for accession in self.config.accessions.values()
            )
            now = self._now()
            order = ReceivedSampleOrder(
                chain_conflict=chain_conflict,
                imported_at=now,
                **candidate,
            )
            self.config.sample_orders[key] = order
            return self._order_dict(order)
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError("INVALID_ARGUMENT", f"Sample order refused: {exc.errors()[0]['msg']}.").envelope()

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "PROCESSED", "WITHDRAWN"]] = None,
        current_only: bool = True,
    ) -> dict:
        """List imported sample-order versions with every retained wire value.

        Read-only. Use it to confirm which version is current before accessioning.

        Args:
            sample_order_id: Optional exact business ID filter.
            status: Optional SUBMITTED, PROCESSED or WITHDRAWN filter, applied after currentness.
            current_only: When true (the default) return only the highest version per
                sample_order_id; when false return every stored version.

        Returns:
            sample_orders, all wire fields plus chain_conflict and imported_at, ordered by business ID
            and ascending version, and total (the number of matching rows).
        """
        try:
            orders = list(self.config.sample_orders.values())
            if sample_order_id is not None:
                so_id = _text(sample_order_id, "sample_order_id")
                orders = [order for order in orders if order.sample_order_id == so_id]
            if current_only is not None:
                current_flag = _bool_arg(current_only, "current_only")
            else:
                current_flag = True
            if current_flag:
                latest: Dict[str, int] = {}
                for order in orders:
                    seen = latest.get(order.sample_order_id)
                    if seen is None or order.sample_order_version > seen:
                        latest[order.sample_order_id] = order.sample_order_version
                orders = [
                    order
                    for order in orders
                    if order.sample_order_version == latest[order.sample_order_id]
                ]
            if status is not None:
                wanted = _literal(status, set(SAMPLE_ORDER_STATUSES), "status")
                orders = [order for order in orders if order.status == wanted]
            orders.sort(key=lambda order: (order.sample_order_id, order.sample_order_version))
            return {
                "sample_orders": [self._order_dict(order) for order in orders],
                "total": len(orders),
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def record_sample_accession(
        self,
        accession_id: str,
        sample_order_id: str,
        sample_order_version: int,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        condition_code: Literal["SEALED", "INTACT", "LEAKING", "INSUFFICIENT_WEIGHT", "TEMPERATURE_EXCURSION"],
    ) -> dict:
        """Accession a physical sample against the exact current SUBMITTED sample-order version.

        Creates an OPEN accession copying the ordered sample identity; evidence and COA drafts require
        an OPEN accession. Only SEALED or INTACT samples may be accessioned open.

        Args:
            accession_id: Lab-allocated unique accession business ID, e.g. AC-2026-0087.
            sample_order_id: Exact sample-order ID being accessioned.
            sample_order_version: Exact version; must be the current, SUBMITTED, non-conflicting version.
            received_at: Timezone-aware instant the lab received the sample; at or after
                sample_collected_at and not after current_time.
            condition_code: SEALED or INTACT; use record_sample_rejection for LEAKING,
                INSUFFICIENT_WEIGHT or TEMPERATURE_EXCURSION.

        Returns:
            The OPEN accession with copied identity, requested_tests, received_at, condition_code,
            status and created_at. Pass accession_id next to the record_* evidence tools.
        """
        try:
            order, condition, received = self._create_accession(
                accession_id, sample_order_id, sample_order_version, received_at, condition_code
            )
            if condition not in ACCEPTABLE_CONDITIONS:
                raise _ToolError(
                    "CONDITION_NOT_ACCEPTABLE",
                    f"condition_code {condition} cannot be accessioned OPEN; acceptable codes are "
                    f"{list(ACCEPTABLE_CONDITIONS)}. Use record_sample_rejection for "
                    f"{list(REJECTABLE_CONDITIONS)}.",
                    "condition_code",
                )
            now = self._now()
            accession = SampleAccession(
                accession_id=accession_id,
                sample_order_id=order.sample_order_id,
                sample_order_version=order.sample_order_version,
                harvest_batch_id=order.harvest_batch_id,
                cultivar_name=order.cultivar_name,
                harvest_date=order.harvest_date,
                sample_type=order.sample_type,
                sample_collected_at=order.sample_collected_at,
                sample_weight_grams=order.sample_weight_grams,
                requested_tests=list(order.requested_tests),
                received_at=received,
                condition_code=condition,
                status="OPEN",
                status_reason=None,
                created_at=now,
                voided_at=None,
            )
            self.config.accessions[accession.accession_id] = accession
            return self._accession_dict(accession)
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError("INVALID_ARGUMENT", f"Accession refused: {exc.errors()[0]['msg']}.").envelope()

    @tool
    def record_sample_rejection(
        self,
        accession_id: str,
        sample_order_id: str,
        sample_order_version: int,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        condition_code: Literal["SEALED", "INTACT", "LEAKING", "INSUFFICIENT_WEIGHT", "TEMPERATURE_EXCURSION"],
    ) -> dict:
        """Record a rejected receipt because the sample arrived in an unacceptable condition.

        A rejection is a completed negative outcome, not an error: it preserves the receipt evidence
        for readback and authorizes no evidence or COA work.

        Args:
            accession_id: Lab-allocated unique accession business ID for the rejected receipt.
            sample_order_id: Exact sample-order ID presented for receipt.
            sample_order_version: Exact version; must be the current, SUBMITTED, non-conflicting version.
            received_at: Timezone-aware instant the lab received the sample; at or after
                sample_collected_at and not after current_time.
            condition_code: LEAKING, INSUFFICIENT_WEIGHT or TEMPERATURE_EXCURSION; SEALED or INTACT
                belong to record_sample_accession.

        Returns:
            The REJECTED accession with status_reason set to the condition code, copied sample identity
            and voided_at null; void it with void_sample_accession before re-accessioning the order.
        """
        try:
            order, condition, received = self._create_accession(
                accession_id, sample_order_id, sample_order_version, received_at, condition_code
            )
            if condition not in REJECTABLE_CONDITIONS:
                raise _ToolError(
                    "CONDITION_NOT_REJECTABLE",
                    f"condition_code {condition} is an acceptable receipt condition; rejected accessions "
                    f"require one of {list(REJECTABLE_CONDITIONS)}. Use record_sample_accession instead.",
                    "condition_code",
                )
            now = self._now()
            accession = SampleAccession(
                accession_id=accession_id,
                sample_order_id=order.sample_order_id,
                sample_order_version=order.sample_order_version,
                harvest_batch_id=order.harvest_batch_id,
                cultivar_name=order.cultivar_name,
                harvest_date=order.harvest_date,
                sample_type=order.sample_type,
                sample_collected_at=order.sample_collected_at,
                sample_weight_grams=order.sample_weight_grams,
                requested_tests=list(order.requested_tests),
                received_at=received,
                condition_code=condition,
                status="REJECTED",
                status_reason=condition,
                created_at=now,
                voided_at=None,
            )
            self.config.accessions[accession.accession_id] = accession
            return self._accession_dict(accession)
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError(
                "INVALID_ARGUMENT", f"Rejection refused: {exc.errors()[0]['msg']}."
            ).envelope()

    @tool
    def void_sample_accession(self, accession_id: str, reason: str) -> dict:
        """Retire a mistaken or rejected accession before any COA export.

        Releases the exact sample-order version for a fresh accession once the order is still current,
        SUBMITTED and non-conflicting. Refused while a COA exists for the accession or ACTIVE evidence
        remains.

        Args:
            accession_id: Accession to retire; must be OPEN or REJECTED.
            reason: Non-empty reason stored as status_reason on the VOID record.

        Returns:
            The VOID accession with status_reason, voided_at and every copied sample identity field
            retained; re-accession with record_sample_accession using a new accession_id.
        """
        try:
            accession = self._require_accession(accession_id)
            if not isinstance(reason, str) or not reason.strip():
                raise _ToolError(
                    "INVALID_ARGUMENT", "reason must be a non-empty string.", "reason"
                )
            if accession.status == "VOID":
                raise _ToolError(
                    "ACCESSION_NOT_VOIDABLE",
                    f"accession {accession.accession_id} is already VOID (reason: "
                    f"{accession.status_reason!r}).",
                    "accession_id",
                )
            if any(coa.accession_id == accession.accession_id for coa in self.config.coas.values()):
                raise _ToolError(
                    "COA_EXISTS",
                    f"accession {accession.accession_id} already has an exported COA version; use "
                    f"prepare_coa_void plus a new coa_id instead of voiding the accession.",
                    "accession_id",
                )
            active = self._active_evidence_map(accession.accession_id)
            if active:
                raise _ToolError(
                    "EVIDENCE_ACTIVE",
                    f"accession {accession.accession_id} still has ACTIVE evidence "
                    f"({', '.join(sorted(active))}); void those rows with void_panel_evidence first.",
                    "accession_id",
                )
            accession.status = "VOID"
            accession.status_reason = reason
            accession.voided_at = self._now()
            return self._accession_dict(accession)
        except _ToolError as exc:
            return exc.envelope()

    # ------------------------------------------------------------- evidence tools

    def _evidence_preconditions(self, accession_id, test):
        accession = self._require_accession(accession_id)
        if accession.status != "OPEN":
            raise _ToolError(
                "ACCESSION_NOT_OPEN",
                f"accession {accession.accession_id} has status {accession.status}; only an OPEN "
                f"accession supports laboratory work.",
                "accession_id",
            )
        if test not in accession.requested_tests:
            raise _ToolError(
                "TEST_NOT_ORDERED",
                f"accession {accession.accession_id} ordered {list(accession.requested_tests)}; "
                f"{test} is not in scope and cannot be reported.",
                "test",
            )
        self._require_open_order_chain(accession)
        prior = self._active_evidence_map(accession.accession_id).get(test)
        if prior is not None:
            live = self._live_coas_for_accession(accession.accession_id)
            has_coa = any(
                coa.accession_id == accession.accession_id for coa in self.config.coas.values()
            )
            if live or not has_coa:
                raise _ToolError(
                    "DUPLICATE_EVIDENCE",
                    f"accession {accession.accession_id} already has ACTIVE {test} evidence "
                    f"{prior.evidence_id}; void it with void_panel_evidence, or void the current COA "
                    f"first when reanalysis is required.",
                    "test",
                )
        return accession, prior

    def _measured_at(self, accession, measured_at):
        measured = _parse_instant(measured_at, "measured_at")
        received = _parse_instant(accession.received_at, "received_at")
        if measured < received:
            raise _ToolError(
                "INVALID_TIMESTAMP",
                f"measured_at ({measured_at}) cannot precede the accession received_at "
                f"{accession.received_at}.",
                "measured_at",
            )
        if measured > self._now_dt():
            raise _ToolError(
                "INVALID_TIMESTAMP",
                f"measured_at ({measured_at}) is later than current_time {self.config.current_time}.",
                "measured_at",
            )
        return measured

    @tool
    def record_potency(
        self,
        accession_id: str,
        thca_percent: float,
        delta9_thc_percent: float,
        method_id: str,
        instrument_id: str,
        measured_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        analyst: str,
    ) -> dict:
        """Record measured as-received THCA and delta-9 THC and derive total THC.

        Total THC is computed as delta9_thc_percent + 0.877 * thca_percent rounded half-up to one
        decimal; it is never caller-supplied and is not moisture-corrected. Zero is a real measurement.

        Args:
            accession_id: OPEN accession receiving the potency evidence.
            thca_percent: Measured THCA percent as received, zero or greater.
            delta9_thc_percent: Measured delta-9 THC percent as received, zero or greater.
            method_id: Active POTENCY method code from the reference rows, e.g. M-POT-HPLC-UV.
            instrument_id: Active instrument code able to run potency, e.g. I-HPLC-01.
            measured_at: Timezone-aware measurement instant; at or after the accession received_at and
                not after current_time.
            analyst: Analyst recorded for the measurement.

        Returns:
            The ACTIVE evidence row with thca_percent, delta9_thc_percent and derived
            total_thc_percent; its evidence_id is later cited by the COA draft.
        """
        try:
            accession, prior = self._evidence_preconditions(accession_id, "POTENCY")
            thca = _number(thca_percent, "thca_percent", minimum=0.0)
            delta9 = _number(delta9_thc_percent, "delta9_thc_percent", minimum=0.0)
            method = self._require_method(method_id, "POTENCY", "method_id")
            instrument = self._require_instrument(instrument_id, "POTENCY", "instrument_id")
            measured = self._measured_at(accession, measured_at)
            name = _text(analyst, "analyst")
            planned, seq_after = self._plan_evidence_ids(1)
            now = self._now()
            row = PanelEvidence(
                evidence_id=planned[0],
                accession_id=accession.accession_id,
                test="POTENCY",
                method_id=method,
                instrument_id=instrument,
                water_activity_method_id=None,
                water_activity_instrument_id=None,
                measured_at=_fmt_instant(measured),
                analyst=name,
                status="ACTIVE",
                correction_reason=None,
                thca_percent=thca,
                delta9_thc_percent=delta9,
                total_thc_percent=_total_thc(thca, delta9),
                panel_status=None,
                detected_analytes=None,
                detected_organisms=None,
                detected_metals=None,
                moisture_percent=None,
                water_activity=None,
                created_at=now,
            )
            if prior is not None:
                prior.status = "SUPERSEDED"
                prior.correction_reason = "REANALYSIS_AFTER_VOID"
            self.config.evidence_seq = seq_after
            self.config.panel_evidence[row.evidence_id] = row
            return self._evidence_dict(row)
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError("INVALID_ARGUMENT", f"Evidence refused: {exc.errors()[0]['msg']}.").envelope()

    @tool
    def record_contaminant_panel(
        self,
        accession_id: str,
        test: Literal["PESTICIDES", "MICROBIALS", "HEAVY_METALS"],
        status: Literal["PASS", "FAIL"],
        detected: List[str],
        method_id: str,
        instrument_id: str,
        measured_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        analyst: str,
    ) -> dict:
        """Record a pesticides, microbials or heavy-metals panel result for an open accession.

        PASS requires an empty detection array and FAIL requires a non-empty one; FAIL is a recorded
        outcome, not an error. Detection order is preserved into the matching COA block.

        Args:
            accession_id: OPEN accession receiving the panel evidence.
            test: PESTICIDES, MICROBIALS or HEAVY_METALS; must appear in the accession requested_tests.
            status: PASS or FAIL.
            detected: Ordered detection codes; empty on PASS, non-empty on FAIL.
            method_id: Active method code for the test, e.g. M-PEST-LCMSMS or M-METALS-ICPMS.
            instrument_id: Active instrument code able to run the method, e.g. I-LCMS-01.
            measured_at: Timezone-aware measurement instant; at or after received_at, not after
                current_time.
            analyst: Analyst recorded for the measurement.

        Returns:
            The ACTIVE evidence row with panel_status and the ordered detections mapped to
            detected_analytes, detected_organisms or detected_metals; its evidence_id feeds the COA draft.
        """
        try:
            selected = _literal(test, set(CONTAMINANT_TESTS), "test")
            accession, prior = self._evidence_preconditions(accession_id, selected)
            panel_status = _literal(status, set(PANEL_RESULTS), "status")
            detections = _string_list(detected, "detected")
            if panel_status == "PASS" and detections:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"status PASS for {selected} requires an empty detected array; received {detections}.",
                    "detected",
                )
            if panel_status == "FAIL" and not detections:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"status FAIL for {selected} requires a non-empty detected array naming the "
                    f"detections.",
                    "detected",
                )
            method = self._require_method(method_id, selected, "method_id")
            instrument = self._require_instrument(instrument_id, selected, "instrument_id")
            measured = self._measured_at(accession, measured_at)
            name = _text(analyst, "analyst")
            planned, seq_after = self._plan_evidence_ids(1)
            now = self._now()
            row = PanelEvidence(
                evidence_id=planned[0],
                accession_id=accession.accession_id,
                test=selected,
                method_id=method,
                instrument_id=instrument,
                water_activity_method_id=None,
                water_activity_instrument_id=None,
                measured_at=_fmt_instant(measured),
                analyst=name,
                status="ACTIVE",
                correction_reason=None,
                thca_percent=None,
                delta9_thc_percent=None,
                total_thc_percent=None,
                panel_status=panel_status,
                detected_analytes=list(detections) if selected == "PESTICIDES" else None,
                detected_organisms=list(detections) if selected == "MICROBIALS" else None,
                detected_metals=list(detections) if selected == "HEAVY_METALS" else None,
                moisture_percent=None,
                water_activity=None,
                created_at=now,
            )
            if prior is not None:
                prior.status = "SUPERSEDED"
                prior.correction_reason = "REANALYSIS_AFTER_VOID"
            self.config.evidence_seq = seq_after
            self.config.panel_evidence[row.evidence_id] = row
            return self._evidence_dict(row)
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError("INVALID_ARGUMENT", f"Evidence refused: {exc.errors()[0]['msg']}.").envelope()

    @tool
    def record_moisture_water_activity(
        self,
        accession_id: str,
        moisture_percent: float,
        water_activity: float,
        moisture_method_id: str,
        moisture_instrument_id: str,
        water_activity_method_id: str,
        water_activity_instrument_id: str,
        measured_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        analyst: str,
    ) -> dict:
        """Record moisture content and water activity as one attribute panel for the COA.

        Both measurements travel together as MOISTURE_WATER_ACTIVITY evidence; moisture is a decimal
        percent and water activity a decimal fraction. Zero is a real measurement.

        Args:
            accession_id: OPEN accession receiving the attribute evidence.
            moisture_percent: Measured moisture percent, 0 to 100.
            water_activity: Measured water activity as a decimal fraction, 0 to 1.
            moisture_method_id: Active moisture method code, e.g. M-MOIST-LOD.
            moisture_instrument_id: Active moisture instrument code, e.g. I-MOIST-01.
            water_activity_method_id: Active water-activity method code, e.g. M-AW-CHILLED-MIRROR.
            water_activity_instrument_id: Active water-activity instrument code, e.g. I-AW-01.
            measured_at: Timezone-aware measurement instant; at or after received_at, not after
                current_time.
            analyst: Analyst recorded for the measurement.

        Returns:
            The ACTIVE evidence row with moisture_percent, water_activity and both method pairs; its
            evidence_id feeds the COA draft.
        """
        try:
            accession, prior = self._evidence_preconditions(accession_id, "MOISTURE_WATER_ACTIVITY")
            moisture = _number(moisture_percent, "moisture_percent", minimum=0.0, maximum=100.0)
            activity = _number(water_activity, "water_activity", minimum=0.0, maximum=1.0)
            moisture_method = _text(moisture_method_id, "moisture_method_id")
            if moisture_method not in MOISTURE_METHOD_SET:
                raise _ToolError(
                    "METHOD_TEST_MISMATCH",
                    f"moisture_method_id {moisture_method} is not a moisture method; accepted codes: "
                    f"{sorted(MOISTURE_METHOD_SET)}.",
                    "moisture_method_id",
                )
            moisture_instrument = _text(moisture_instrument_id, "moisture_instrument_id")
            if moisture_instrument not in MOISTURE_INSTRUMENT_SET:
                raise _ToolError(
                    "INSTRUMENT_TEST_MISMATCH",
                    f"moisture_instrument_id {moisture_instrument} cannot measure moisture; accepted "
                    f"codes: {sorted(MOISTURE_INSTRUMENT_SET)}.",
                    "moisture_instrument_id",
                )
            activity_method = _text(water_activity_method_id, "water_activity_method_id")
            if activity_method not in WATER_ACTIVITY_METHOD_SET:
                raise _ToolError(
                    "METHOD_TEST_MISMATCH",
                    f"water_activity_method_id {activity_method} is not a water-activity method; "
                    f"accepted codes: {sorted(WATER_ACTIVITY_METHOD_SET)}.",
                    "water_activity_method_id",
                )
            activity_instrument = _text(
                water_activity_instrument_id, "water_activity_instrument_id"
            )
            if activity_instrument not in WATER_ACTIVITY_INSTRUMENT_SET:
                raise _ToolError(
                    "INSTRUMENT_TEST_MISMATCH",
                    f"water_activity_instrument_id {activity_instrument} cannot measure water activity; "
                    f"accepted codes: {sorted(WATER_ACTIVITY_INSTRUMENT_SET)}.",
                    "water_activity_instrument_id",
                )
            self._require_method(moisture_method, "MOISTURE_WATER_ACTIVITY", "moisture_method_id")
            self._require_instrument(
                moisture_instrument, "MOISTURE_WATER_ACTIVITY", "moisture_instrument_id"
            )
            self._require_method(activity_method, "MOISTURE_WATER_ACTIVITY", "water_activity_method_id")
            self._require_instrument(
                activity_instrument, "MOISTURE_WATER_ACTIVITY", "water_activity_instrument_id"
            )
            measured = self._measured_at(accession, measured_at)
            name = _text(analyst, "analyst")
            planned, seq_after = self._plan_evidence_ids(1)
            now = self._now()
            row = PanelEvidence(
                evidence_id=planned[0],
                accession_id=accession.accession_id,
                test="MOISTURE_WATER_ACTIVITY",
                method_id=moisture_method,
                instrument_id=moisture_instrument,
                water_activity_method_id=activity_method,
                water_activity_instrument_id=activity_instrument,
                measured_at=_fmt_instant(measured),
                analyst=name,
                status="ACTIVE",
                correction_reason=None,
                thca_percent=None,
                delta9_thc_percent=None,
                total_thc_percent=None,
                panel_status=None,
                detected_analytes=None,
                detected_organisms=None,
                detected_metals=None,
                moisture_percent=moisture,
                water_activity=activity,
                created_at=now,
            )
            if prior is not None:
                prior.status = "SUPERSEDED"
                prior.correction_reason = "REANALYSIS_AFTER_VOID"
            self.config.evidence_seq = seq_after
            self.config.panel_evidence[row.evidence_id] = row
            return self._evidence_dict(row)
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError("INVALID_ARGUMENT", f"Evidence refused: {exc.errors()[0]['msg']}.").envelope()

    @tool
    def void_panel_evidence(self, evidence_id: str, reason: str) -> dict:
        """Retract wrong bench evidence before any COA has been exported for its accession.

        After a COA exists the COA correction or VOID path is the only route; the retired row stays
        readable with its status and reason.

        Args:
            evidence_id: ACTIVE evidence row to retire.
            reason: Non-empty reason stored as correction_reason on the VOID evidence.

        Returns:
            The VOID evidence row with correction_reason set and all measured values retained; record
            replacement evidence for the same test afterwards.
        """
        try:
            key = _text(evidence_id, "evidence_id")
            row = self.config.panel_evidence.get(key)
            if row is None:
                raise _ToolError(
                    "EVIDENCE_NOT_FOUND",
                    f"evidence_id {key!r} is not on file; known evidence: "
                    f"{', '.join(sorted(self.config.panel_evidence)) or 'none'}.",
                    "evidence_id",
                )
            if not isinstance(reason, str) or not reason.strip():
                raise _ToolError(
                    "INVALID_ARGUMENT", "reason must be a non-empty string.", "reason"
                )
            if row.status != "ACTIVE":
                raise _ToolError(
                    "EVIDENCE_NOT_ACTIVE",
                    f"evidence {row.evidence_id} has status {row.status} and cannot be voided again.",
                    "evidence_id",
                )
            accession = self.config.accessions.get(row.accession_id)
            if accession is None:
                raise _ToolError(
                    "ACCESSION_NOT_FOUND",
                    f"evidence {row.evidence_id} cites accession {row.accession_id}, which is not on file.",
                    "evidence_id",
                )
            if accession.status != "OPEN":
                raise _ToolError(
                    "ACCESSION_NOT_OPEN",
                    f"accession {accession.accession_id} has status {accession.status}; evidence on it "
                    f"cannot be voided through this tool.",
                    "evidence_id",
                )
            if any(coa.accession_id == accession.accession_id for coa in self.config.coas.values()):
                raise _ToolError(
                    "COA_EXISTS",
                    f"accession {accession.accession_id} already has an exported COA; use "
                    f"prepare_coa_correction to repair a value or prepare_coa_void plus a new coa_id "
                    f"when the test is invalid.",
                    "evidence_id",
                )
            row.status = "VOID"
            row.correction_reason = reason
            return self._evidence_dict(row)
        except _ToolError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ COA tools

    @tool
    def create_coa_draft(
        self,
        coa_id: str,
        accession_id: str,
        analysis_completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Assemble an unsent first-version COA draft from an accession's ACTIVE evidence.

        Requires exactly one ACTIVE evidence row for every requested test, an OPEN accession and no
        live COA for it. overall_result is derived: PASS only when every requested contaminant panel is
        PASS with empty detections and moisture is at most 12.0 percent with water activity at most
        0.65; otherwise FAIL, which is still a successful draft. Potency never gates PASS.

        Args:
            coa_id: New COA business ID, e.g. COA-2026-0142. It must not match an exported COA or an
                OPEN draft; the ID of a DISCARDED draft holds no claim and may be reused and exported as
                version 1.
            accession_id: OPEN accession supplying sample identity and active evidence.
            analysis_completed_at: Timezone-aware completion instant; at or after every measured_at and
                not after current_time.

        Returns:
            The OPEN draft with coa_version 1, status FINAL, supersedes_version null, derived
            overall_result, evidence_ids and the exact payload_snapshot; export it with export_coa.
        """
        try:
            new_coa_id = _text(coa_id, "coa_id")
            if any(coa.coa_id == new_coa_id for coa in self.config.coas.values()) or any(
                draft.coa_id == new_coa_id
                and draft.draft_state != "DISCARDED"
                for draft in self.config.coa_drafts.values()
            ):
                raise _ToolError(
                    "DUPLICATE_COA_ID",
                    f"coa_id {new_coa_id!r} is already held by an exported COA or an OPEN draft; "
                    f"choose a new COA ID.",
                    "coa_id",
                )
            accession = self._require_accession(accession_id)
            if accession.status != "OPEN":
                raise _ToolError(
                    "ACCESSION_NOT_OPEN",
                    f"accession {accession.accession_id} has status {accession.status}; only an OPEN "
                    f"accession supports a COA draft.",
                    "accession_id",
                )
            live = self._live_coas_for_accession(accession.accession_id)
            if live:
                raise _ToolError(
                    "COA_EXISTS",
                    f"accession {accession.accession_id} already has a live COA "
                    f"({', '.join(f'{coa.coa_id} v{coa.coa_version}' for coa in live)}); correct or void "
                    f"it, or void it before issuing a new coa_id.",
                    "accession_id",
                )
            for draft in self.config.coa_drafts.values():
                if draft.draft_state != "OPEN":
                    continue
                if draft.accession_id == accession.accession_id or draft.coa_id == new_coa_id:
                    raise _ToolError(
                        "DRAFT_OPEN",
                        f"draft {draft.draft_id} is already OPEN for accession "
                        f"{draft.accession_id} (COA {draft.coa_id} v{draft.coa_version}); export or "
                        f"discard it first.",
                        "accession_id",
                    )
            self._require_open_order_chain(accession)
            evidence_map = self._active_evidence_map(accession.accession_id)
            missing = [test for test in accession.requested_tests if test not in evidence_map]
            if missing:
                raise _ToolError(
                    "MISSING_EVIDENCE",
                    f"accession {accession.accession_id} has no ACTIVE evidence for {missing}; record it "
                    f"before drafting the COA.",
                    "accession_id",
                )
            completed = _parse_instant(analysis_completed_at, "analysis_completed_at")
            latest = max(
                _parse_instant(evidence_map[test].measured_at, "measured_at")
                for test in accession.requested_tests
            )
            if completed < latest:
                raise _ToolError(
                    "INVALID_TIMESTAMP",
                    f"analysis_completed_at ({analysis_completed_at}) cannot precede the latest "
                    f"measurement instant {_fmt_instant(latest)}.",
                    "analysis_completed_at",
                )
            if completed > self._now_dt():
                raise _ToolError(
                    "INVALID_TIMESTAMP",
                    f"analysis_completed_at ({analysis_completed_at}) is later than current_time "
                    f"{self.config.current_time}.",
                    "analysis_completed_at",
                )
            wire = self._build_wire(
                coa_id=new_coa_id,
                coa_version=1,
                status="FINAL",
                supersedes_version=None,
                accession=accession,
                evidence_map=evidence_map,
                analysis_completed_at=_fmt_instant(completed),
            )
            draft_id, seq_after = self._plan_draft_id()
            draft = COADraft(
                draft_id=draft_id,
                coa_id=new_coa_id,
                coa_version=1,
                status="FINAL",
                supersedes_version=None,
                accession_id=accession.accession_id,
                sample_order_id=accession.sample_order_id,
                sample_order_version=accession.sample_order_version,
                harvest_batch_id=accession.harvest_batch_id,
                cultivator_license_id=wire.cultivator_license_id,
                lab_license_id=LAB_LICENSE_ID,
                analysis_completed_at=wire.analysis_completed_at,
                overall_result=wire.overall_result,
                correction_reason=None,
                evidence_ids=self._ordered_evidence_ids(accession, evidence_map),
                payload_snapshot=wire,
                draft_state="OPEN",
                created_at=self._now(),
            )
            self.config.draft_seq = seq_after
            self.config.coa_drafts[draft.draft_id] = draft
            return self._draft_dict(draft)
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError("INVALID_ARGUMENT", f"Draft refused: {exc.errors()[0]['msg']}.").envelope()

    @tool
    def discard_coa_draft(self, draft_id: str) -> dict:
        """Discard an unsent COA draft without consuming a version or changing any peer-visible COA.

        Replacement evidence created by prepare_coa_correction stays ACTIVE and the prior COA stays
        flagged evidence_stale, so the correction can be prepared again.

        Args:
            draft_id: OPEN draft to discard.

        Returns:
            The discarded draft with draft_state DISCARDED; no exported COA and no version number is
            consumed by the discard.
        """
        try:
            key = _text(draft_id, "draft_id")
            draft = self.config.coa_drafts.get(key)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND",
                    f"draft_id {key!r} is not on file; known drafts: "
                    f"{', '.join(sorted(self.config.coa_drafts)) or 'none'}.",
                    "draft_id",
                )
            if draft.draft_state != "OPEN":
                raise _ToolError(
                    "DRAFT_NOT_OPEN",
                    f"draft {draft.draft_id} has draft_state {draft.draft_state} and cannot be discarded.",
                    "draft_id",
                )
            draft.draft_state = "DISCARDED"
            return self._draft_dict(draft)
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def prepare_coa_correction(
        self,
        coa_id: str,
        correction_reason: str,
        thca_percent: Optional[float] = None,
        delta9_thc_percent: Optional[float] = None,
        pesticides_status: Optional[Literal["PASS", "FAIL"]] = None,
        detected_analytes: Optional[List[str]] = None,
        microbials_status: Optional[Literal["PASS", "FAIL"]] = None,
        detected_organisms: Optional[List[str]] = None,
        heavy_metals_status: Optional[Literal["PASS", "FAIL"]] = None,
        detected_metals: Optional[List[str]] = None,
        moisture_percent: Optional[float] = None,
        water_activity: Optional[float] = None,
    ) -> dict:
        """Create the next CORRECTED COA draft, repairing panel values while preserving identity.

        Supplied panels get replacement ACTIVE evidence on the same accession (prior rows become
        SUPERSEDED and the prior COA is flagged evidence_stale); omitted panels carry forward. Total THC
        is recomputed from the resulting THCA and delta-9 pair. Sample, harvest batch and laboratory
        identity and analysis_completed_at are never changed by a correction.

        Args:
            coa_id: Current COA business ID to correct; its current version must be FINAL or CORRECTED.
            correction_reason: Non-empty local reason for the corrected version, stored outside the wire.
            thca_percent: Optional corrected THCA percent, zero or greater; omit to carry forward.
            delta9_thc_percent: Optional corrected delta-9 THC percent, zero or greater.
            pesticides_status: Optional corrected pesticides PASS or FAIL.
            detected_analytes: Optional ordered pesticide detections; empty on PASS, non-empty on FAIL.
            microbials_status: Optional corrected microbials PASS or FAIL.
            detected_organisms: Optional ordered microbial detections; empty on PASS, non-empty on FAIL.
            heavy_metals_status: Optional corrected heavy-metals PASS or FAIL.
            detected_metals: Optional ordered metal detections; empty on PASS, non-empty on FAIL.
            moisture_percent: Optional corrected moisture percent, 0 to 100.
            water_activity: Optional corrected water activity, 0 to 1.

        Returns:
            The OPEN CORRECTED draft with coa_version current+1, supersedes_version set to the current
            version, corrected payload_snapshot and recomputed overall_result; export it with export_coa.
        """
        try:
            target = _text(coa_id, "coa_id")
            if not isinstance(correction_reason, str) or not correction_reason.strip():
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "correction_reason must be a non-empty string describing the correction.",
                    "correction_reason",
                )
            current = self._current_coa(target)
            if current is None:
                raise _ToolError(
                    "COA_NOT_FOUND",
                    f"coa_id {target!r} has no exported version; create the first version with "
                    f"create_coa_draft.",
                    "coa_id",
                )
            if current.status == "VOID":
                raise _ToolError(
                    "COA_VOID_TERMINAL",
                    f"COA {target} version {current.coa_version} is VOID, which is terminal for this "
                    f"coa_id; void the accession alternatives and issue a new coa_id with "
                    f"create_coa_draft.",
                    "coa_id",
                )
            for draft in self.config.coa_drafts.values():
                if draft.draft_state == "OPEN" and draft.coa_id == target:
                    raise _ToolError(
                        "DRAFT_OPEN",
                        f"draft {draft.draft_id} for COA {target} is OPEN; export or discard it first.",
                        "coa_id",
                    )
            accession = self.config.accessions.get(current.accession_id)
            if accession is None:
                raise _ToolError(
                    "ACCESSION_NOT_FOUND",
                    f"COA {target} citations accession {current.accession_id}, which is not on file.",
                    "coa_id",
                )
            if accession.status != "OPEN":
                raise _ToolError(
                    "ACCESSION_NOT_OPEN",
                    f"accession {accession.accession_id} has status {accession.status}; corrected "
                    f"evidence cannot be recorded on it.",
                    "coa_id",
                )
            evidence_map = self._active_evidence_map(accession.accession_id)

            touched_potency = thca_percent is not None or delta9_thc_percent is not None
            touched_pesticides = pesticides_status is not None or detected_analytes is not None
            touched_microbials = microbials_status is not None or detected_organisms is not None
            touched_metals = heavy_metals_status is not None or detected_metals is not None
            touched_attribute = moisture_percent is not None or water_activity is not None

            planned_tests: List[str] = []
            if touched_potency:
                planned_tests.append("POTENCY")
            if touched_pesticides:
                planned_tests.append("PESTICIDES")
            if touched_microbials:
                planned_tests.append("MICROBIALS")
            if touched_metals:
                planned_tests.append("HEAVY_METALS")
            if touched_attribute:
                planned_tests.append("MOISTURE_WATER_ACTIVITY")
            for test in planned_tests:
                if test not in accession.requested_tests:
                    raise _ToolError(
                        "TEST_NOT_ORDERED",
                        f"accession {accession.accession_id} ordered "
                        f"{list(accession.requested_tests)}; {test} is out of scope and cannot be "
                        f"reported on a correction.",
                        "coa_id",
                    )
                if test not in evidence_map:
                    raise _ToolError(
                        "MISSING_EVIDENCE",
                        f"accession {accession.accession_id} has no ACTIVE {test} evidence to correct; "
                        f"record evidence first.",
                        "coa_id",
                    )

            planned_ids, seq_after = self._plan_evidence_ids(len(planned_tests))
            replacements: Dict[str, PanelEvidence] = {}
            superseded: List[PanelEvidence] = []
            now = self._now()
            slot = 0

            if touched_potency:
                prior = evidence_map["POTENCY"]
                thca = (
                    _number(thca_percent, "thca_percent", minimum=0.0)
                    if thca_percent is not None
                    else prior.thca_percent
                )
                delta9 = (
                    _number(delta9_thc_percent, "delta9_thc_percent", minimum=0.0)
                    if delta9_thc_percent is not None
                    else prior.delta9_thc_percent
                )
                replacements["POTENCY"] = PanelEvidence(
                    evidence_id=planned_ids[slot],
                    accession_id=prior.accession_id,
                    test="POTENCY",
                    method_id=prior.method_id,
                    instrument_id=prior.instrument_id,
                    measured_at=prior.measured_at,
                    analyst=prior.analyst,
                    status="ACTIVE",
                    correction_reason=None,
                    thca_percent=thca,
                    delta9_thc_percent=delta9,
                    total_thc_percent=_total_thc(thca, delta9),
                    created_at=now,
                )
                superseded.append(prior)
                slot += 1

            contaminant_inputs = (
                (
                    "PESTICIDES",
                    touched_pesticides,
                    pesticides_status,
                    detected_analytes,
                    "pesticides_status",
                    "detected_analytes",
                ),
                (
                    "MICROBIALS",
                    touched_microbials,
                    microbials_status,
                    detected_organisms,
                    "microbials_status",
                    "detected_organisms",
                ),
                (
                    "HEAVY_METALS",
                    touched_metals,
                    heavy_metals_status,
                    detected_metals,
                    "heavy_metals_status",
                    "detected_metals",
                ),
            )
            for (
                test,
                touched,
                supplied_status,
                supplied_detected,
                status_field,
                detected_field,
            ) in contaminant_inputs:
                if not touched:
                    continue
                prior = evidence_map[test]
                prior_detected = (
                    prior.detected_analytes
                    if test == "PESTICIDES"
                    else prior.detected_organisms
                    if test == "MICROBIALS"
                    else prior.detected_metals
                )
                result = (
                    _literal(supplied_status, set(PANEL_RESULTS), status_field)
                    if supplied_status is not None
                    else prior.panel_status
                )
                detections = (
                    _string_list(supplied_detected, detected_field)
                    if supplied_detected is not None
                    else list(prior_detected or [])
                )
                if result == "PASS" and detections:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        f"{test} status PASS requires an empty detection array; received {detections}.",
                        detected_field,
                    )
                if result == "FAIL" and not detections:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        f"{test} status FAIL requires a non-empty detection array naming the detections.",
                        detected_field,
                    )
                replacements[test] = PanelEvidence(
                    evidence_id=planned_ids[slot],
                    accession_id=prior.accession_id,
                    test=test,
                    method_id=prior.method_id,
                    instrument_id=prior.instrument_id,
                    measured_at=prior.measured_at,
                    analyst=prior.analyst,
                    status="ACTIVE",
                    correction_reason=None,
                    panel_status=result,
                    detected_analytes=list(detections) if test == "PESTICIDES" else None,
                    detected_organisms=list(detections) if test == "MICROBIALS" else None,
                    detected_metals=list(detections) if test == "HEAVY_METALS" else None,
                    created_at=now,
                )
                superseded.append(prior)
                slot += 1

            if touched_attribute:
                prior = evidence_map["MOISTURE_WATER_ACTIVITY"]
                moisture = (
                    _number(moisture_percent, "moisture_percent", minimum=0.0, maximum=100.0)
                    if moisture_percent is not None
                    else prior.moisture_percent
                )
                activity = (
                    _number(water_activity, "water_activity", minimum=0.0, maximum=1.0)
                    if water_activity is not None
                    else prior.water_activity
                )
                replacements["MOISTURE_WATER_ACTIVITY"] = PanelEvidence(
                    evidence_id=planned_ids[slot],
                    accession_id=prior.accession_id,
                    test="MOISTURE_WATER_ACTIVITY",
                    method_id=prior.method_id,
                    instrument_id=prior.instrument_id,
                    water_activity_method_id=prior.water_activity_method_id,
                    water_activity_instrument_id=prior.water_activity_instrument_id,
                    measured_at=prior.measured_at,
                    analyst=prior.analyst,
                    status="ACTIVE",
                    correction_reason=None,
                    moisture_percent=moisture,
                    water_activity=activity,
                    created_at=now,
                )
                superseded.append(prior)
                slot += 1

            evidence_after = dict(evidence_map)
            evidence_after.update(replacements)
            missing = [test for test in accession.requested_tests if test not in evidence_after]
            if missing:
                raise _ToolError(
                    "MISSING_EVIDENCE",
                    f"accession {accession.accession_id} still lacks ACTIVE evidence for {missing}; a "
                    f"COA cannot be corrected without the full ordered scope.",
                    "coa_id",
                )
            wire = self._build_wire(
                coa_id=target,
                coa_version=current.coa_version + 1,
                status="CORRECTED",
                supersedes_version=current.coa_version,
                accession=accession,
                evidence_map=evidence_after,
                analysis_completed_at=current.analysis_completed_at,
            )
            draft_id, draft_seq_after = self._plan_draft_id()
            draft = COADraft(
                draft_id=draft_id,
                coa_id=target,
                coa_version=current.coa_version + 1,
                status="CORRECTED",
                supersedes_version=current.coa_version,
                accession_id=current.accession_id,
                sample_order_id=current.sample_order_id,
                sample_order_version=current.sample_order_version,
                harvest_batch_id=current.harvest_batch_id,
                cultivator_license_id=current.cultivator_license_id,
                lab_license_id=current.lab_license_id,
                analysis_completed_at=current.analysis_completed_at,
                overall_result=wire.overall_result,
                correction_reason=correction_reason,
                evidence_ids=self._ordered_evidence_ids(accession, evidence_after),
                payload_snapshot=wire,
                draft_state="OPEN",
                created_at=self._now(),
            )

            for prior in superseded:
                prior.status = "SUPERSEDED"
                prior.correction_reason = correction_reason
            for test, row in replacements.items():
                self.config.panel_evidence[row.evidence_id] = row
            self.config.evidence_seq = seq_after
            if superseded:
                current.evidence_stale = True
            self.config.draft_seq = draft_seq_after
            self.config.coa_drafts[draft.draft_id] = draft
            return self._draft_dict(draft)
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError("INVALID_ARGUMENT", f"Correction refused: {exc.errors()[0]['msg']}.").envelope()

    @tool
    def prepare_coa_void(self, coa_id: str, reason: str) -> dict:
        """Create a terminal VOID COA version draft preserving the prior report identity and content.

        Does not change evidence. After export, no later version may use the same coa_id; a new COA ID
        may be created for the same accession with create_coa_draft.

        Args:
            coa_id: Current COA business ID to void; its current version must be FINAL or CORRECTED.
            reason: Non-empty local reason for the terminal void, stored outside the wire.

        Returns:
            The OPEN VOID draft with coa_version current+1, supersedes_version set to the current
            version and the prior payload content unchanged; export it with export_coa.
        """
        try:
            target = _text(coa_id, "coa_id")
            if not isinstance(reason, str) or not reason.strip():
                raise _ToolError("INVALID_ARGUMENT", "reason must be a non-empty string.", "reason")
            current = self._current_coa(target)
            if current is None:
                raise _ToolError(
                    "COA_NOT_FOUND",
                    f"coa_id {target!r} has no exported version; there is nothing to void.",
                    "coa_id",
                )
            if current.status == "VOID":
                raise _ToolError(
                    "COA_VOID_TERMINAL",
                    f"COA {target} version {current.coa_version} is already VOID, which is terminal for "
                    f"this coa_id; issue a new coa_id instead.",
                    "coa_id",
                )
            for draft in self.config.coa_drafts.values():
                if draft.draft_state == "OPEN" and draft.coa_id == target:
                    raise _ToolError(
                        "DRAFT_OPEN",
                        f"draft {draft.draft_id} for COA {target} is OPEN; export or discard it first.",
                        "coa_id",
                    )
            prior_wire = current.to_wire()
            wire = prior_wire.model_copy(
                update={
                    "coa_version": current.coa_version + 1,
                    "status": "VOID",
                    "supersedes_version": current.coa_version,
                }
            )
            draft_id, draft_seq_after = self._plan_draft_id()
            draft = COADraft(
                draft_id=draft_id,
                coa_id=target,
                coa_version=current.coa_version + 1,
                status="VOID",
                supersedes_version=current.coa_version,
                accession_id=current.accession_id,
                sample_order_id=current.sample_order_id,
                sample_order_version=current.sample_order_version,
                harvest_batch_id=current.harvest_batch_id,
                cultivator_license_id=current.cultivator_license_id,
                lab_license_id=current.lab_license_id,
                analysis_completed_at=current.analysis_completed_at,
                overall_result=current.overall_result,
                correction_reason=reason,
                evidence_ids=self._prior_evidence_ids(current),
                payload_snapshot=wire,
                draft_state="OPEN",
                created_at=self._now(),
            )
            self.config.draft_seq = draft_seq_after
            self.config.coa_drafts[draft.draft_id] = draft
            return self._draft_dict(draft)
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError("INVALID_ARGUMENT", f"Void draft refused: {exc.errors()[0]['msg']}.").envelope()

    def _prior_evidence_ids(self, current):
        evidence_map = self._active_evidence_map(current.accession_id)
        accession = self.config.accessions.get(current.accession_id)
        if accession is None:
            return []
        ordered = self._ordered_evidence_ids(accession, evidence_map)
        return ordered

    @tool
    def export_coa(self, draft_id: str) -> dict:
        """Dispatch a prepared COA draft to both recipients and store the version for readback.

        The identical wire goes to Pioneer Cultivation (import_coa) and Commonwealth Cannabis Control
        (import_lab_result). A FINAL draft must be version 1; a CORRECTED or VOID draft must be exactly
        one greater than the current version and supersede it, and no version may follow a VOID.

        Args:
            draft_id: OPEN COA draft to dispatch.

        Returns:
            The exported COA wire object only — coa_id, coa_version, sample identity, accession_id,
            analysis_completed_at, overall_result, potency, the three panel blocks, moisture_percent,
            water_activity, status and supersedes_version. A FAIL result is still a successful export.
        """
        try:
            key = _text(draft_id, "draft_id")
            draft = self.config.coa_drafts.get(key)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND",
                    f"draft_id {key!r} is not on file; known drafts: "
                    f"{', '.join(sorted(self.config.coa_drafts)) or 'none'}.",
                    "draft_id",
                )
            if draft.draft_state != "OPEN":
                raise _ToolError(
                    "DRAFT_NOT_OPEN",
                    f"draft {draft.draft_id} has draft_state {draft.draft_state}; only an OPEN draft can "
                    f"be exported.",
                    "draft_id",
                )
            self._require_license(LAB_LICENSE_ID, "TESTING", "lab_license_id")
            current = self._current_coa(draft.coa_id)
            if draft.status == "FINAL":
                if draft.coa_version != 1 or current is not None:
                    raise _ToolError(
                        "VERSION_MISMATCH",
                        f"a FINAL draft must carry coa_version 1 for an unused coa_id; "
                        f"{draft.coa_id} has "
                        f"{'version ' + str(current.coa_version) if current else 'no version'}.",
                        "draft_id",
                    )
            else:
                if current is None:
                    raise _ToolError(
                        "VERSION_MISMATCH",
                        f"{draft.status} draft {draft.draft_id} targets coa_id {draft.coa_id}, which has "
                        f"no exported version to supersede.",
                        "draft_id",
                    )
                if current.status == "VOID":
                    raise _ToolError(
                        "COA_VOID_TERMINAL",
                        f"COA {draft.coa_id} version {current.coa_version} is VOID and terminal; no later "
                        f"version may be exported for this coa_id.",
                        "draft_id",
                    )
                if (
                    draft.coa_version != current.coa_version + 1
                    or draft.supersedes_version != current.coa_version
                ):
                    raise _ToolError(
                        "VERSION_MISMATCH",
                        f"{draft.status} draft must be version {current.coa_version + 1} superseding "
                        f"{current.coa_version}; draft {draft.draft_id} has version {draft.coa_version} "
                        f"superseding {draft.supersedes_version}.",
                        "draft_id",
                    )

            if draft.status == "VOID":
                wire = draft.payload_snapshot
            else:
                accession = self.config.accessions.get(draft.accession_id)
                if accession is None:
                    raise _ToolError(
                        "ACCESSION_NOT_FOUND",
                        f"draft {draft.draft_id} cites accession {draft.accession_id}, which is not on "
                        f"file.",
                        "draft_id",
                    )
                if accession.status != "OPEN":
                    raise _ToolError(
                        "ACCESSION_NOT_OPEN",
                        f"accession {accession.accession_id} has status {accession.status}; its COA cannot "
                        f"be exported.",
                        "draft_id",
                    )
                evidence_map = self._active_evidence_map(accession.accession_id)
                missing = [test for test in accession.requested_tests if test not in evidence_map]
                if missing:
                    raise _ToolError(
                        "MISSING_EVIDENCE",
                        f"accession {accession.accession_id} has no ACTIVE evidence for {missing}; export "
                        f"requires the full ordered scope.",
                        "draft_id",
                    )
                current_ids = self._ordered_evidence_ids(accession, evidence_map)
                if current_ids != list(draft.evidence_ids):
                    raise _ToolError(
                        "EVIDENCE_STALE",
                        f"draft {draft.draft_id} cites evidence {list(draft.evidence_ids)} but the "
                        f"accession ACTIVE evidence is now {current_ids}; prepare a new draft.",
                        "draft_id",
                    )
                expected = self._build_wire(
                    coa_id=draft.coa_id,
                    coa_version=draft.coa_version,
                    status=draft.status,
                    supersedes_version=draft.supersedes_version,
                    accession=accession,
                    evidence_map=evidence_map,
                    analysis_completed_at=draft.analysis_completed_at,
                )
                if expected.model_dump() != draft.payload_snapshot.model_dump():
                    raise _ToolError(
                        "EVIDENCE_STALE",
                        f"draft {draft.draft_id} no longer matches the ACTIVE evidence or the derived "
                        f"overall_result; discard it and prepare a new draft.",
                        "draft_id",
                    )
                self._require_license(draft.cultivator_license_id, "CULTIVATION", "cultivator_license_id")
                wire = expected

            now = self._now()
            certificate = CertificateOfAnalysis(
                coa_id=wire.coa_id,
                coa_version=wire.coa_version,
                sample_order_id=wire.sample_order_id,
                sample_order_version=wire.sample_order_version,
                harvest_batch_id=wire.harvest_batch_id,
                cultivator_license_id=wire.cultivator_license_id,
                lab_license_id=wire.lab_license_id,
                accession_id=wire.accession_id,
                analysis_completed_at=wire.analysis_completed_at,
                overall_result=wire.overall_result,
                potency=wire.potency,
                pesticides=wire.pesticides,
                microbials=wire.microbials,
                heavy_metals=wire.heavy_metals,
                moisture_percent=wire.moisture_percent,
                water_activity=wire.water_activity,
                status=wire.status,
                supersedes_version=wire.supersedes_version,
                exported_at=now,
                recipient_dispatches=[
                    RecipientDispatch(
                        recipient="PioneerCultivation",
                        receiving_tool="import_coa",
                        dispatched_at=now,
                    ),
                    RecipientDispatch(
                        recipient="CommonwealthCannabisControl",
                        receiving_tool="import_lab_result",
                        dispatched_at=now,
                    ),
                ],
                correction_reason=draft.correction_reason,
                evidence_stale=False,
            )
            self.config.coas[_coa_id_key(wire.coa_id, wire.coa_version)] = certificate
            draft.draft_state = "EXPORTED"
            return wire.model_dump()
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError("INVALID_ARGUMENT", f"Export refused: {exc.errors()[0]['msg']}.").envelope()

    @tool
    def list_coas(
        self,
        coa_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = True,
    ) -> dict:
        """List exported COA versions with every wire value, both dispatches and local flags.

        Read-only, and the only place the lab can confirm what a peer received.

        Args:
            coa_id: Optional exact COA business ID filter.
            sample_order_id: Optional sample-order ID filter.
            harvest_batch_id: Optional harvest batch filter.
            status: Optional FINAL, CORRECTED or VOID filter, applied after currentness selection.
            current_only: When true (the default) return only the highest version per coa_id; when false
                return every stored version including superseded ones.

        Returns:
            coas with all wire fields plus exported_at, recipient_dispatches, correction_reason and
            evidence_stale, ordered by coa_id and ascending version, and total matching rows.
        """
        try:
            coas = list(self.config.coas.values())
            if coa_id is not None:
                wanted_id = _text(coa_id, "coa_id")
                coas = [coa for coa in coas if coa.coa_id == wanted_id]
            if sample_order_id is not None:
                wanted_order = _text(sample_order_id, "sample_order_id")
                coas = [coa for coa in coas if coa.sample_order_id == wanted_order]
            if harvest_batch_id is not None:
                wanted_batch = _text(harvest_batch_id, "harvest_batch_id")
                coas = [coa for coa in coas if coa.harvest_batch_id == wanted_batch]
            current_flag = True if current_only is None else _bool_arg(current_only, "current_only")
            if current_flag:
                latest: Dict[str, int] = {}
                for coa in coas:
                    seen = latest.get(coa.coa_id)
                    if seen is None or coa.coa_version > seen:
                        latest[coa.coa_id] = coa.coa_version
                coas = [coa for coa in coas if coa.coa_version == latest[coa.coa_id]]
            if status is not None:
                wanted_status = _literal(status, set(COA_STATUSES), "status")
                coas = [coa for coa in coas if coa.status == wanted_status]
            coas.sort(key=lambda coa: (coa.coa_id, coa.coa_version))
            return {"coas": [self._coa_dict(coa) for coa in coas], "total": len(coas)}
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_lab_records(
        self,
        record_type: Literal["ACCESSION", "PANEL_EVIDENCE", "COA_DRAFT", "REFERENCE", "LICENSE"],
        record_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        coa_id: Optional[str] = None,
        status: Optional[str] = None,
        test: Optional[str] = None,
    ) -> dict:
        """Read local accessions, panel evidence, COA drafts, lab reference rows or license rows.

        Read-only discovery for the identifiers needed by recording, correction and void tools.

        Args:
            record_type: ACCESSION, PANEL_EVIDENCE, COA_DRAFT, REFERENCE or LICENSE.
            record_id: Optional exact accession_id, evidence_id, draft_id, reference code or license_id
                depending on record_type.
            sample_order_id: Optional sample-order ID filter for accessions.
            accession_id: Optional accession filter for evidence and drafts.
            coa_id: Optional COA ID filter for drafts.
            status: Optional status filter: accession OPEN/REJECTED/VOID; evidence
                ACTIVE/VOID/SUPERSEDED; draft OPEN/EXPORTED/DISCARDED; reference or license
                active/inactive.
            test: Optional evidence test filter: POTENCY, PESTICIDES, MICROBIALS, HEAVY_METALS or
                MOISTURE_WATER_ACTIVITY.

        Returns:
            record_type, records (the matching rows with every retained value) and total; all matches
            are returned without pagination, ordered by their local identifier.
        """
        try:
            selected = _literal(
                record_type,
                {"ACCESSION", "PANEL_EVIDENCE", "COA_DRAFT", "REFERENCE", "LICENSE"},
                "record_type",
            )
            records: List[dict] = []
            if selected == "ACCESSION":
                allowed = set(ACCESSION_STATUSES)
                wanted_status = _literal(status, allowed, "status") if status is not None else None
                wanted_id = _text(record_id, "record_id") if record_id is not None else None
                wanted_order = (
                    _text(sample_order_id, "sample_order_id") if sample_order_id is not None else None
                )
                for accession_key in sorted(self.config.accessions):
                    accession = self.config.accessions[accession_key]
                    if wanted_id is not None and accession.accession_id != wanted_id:
                        continue
                    if wanted_order is not None and accession.sample_order_id != wanted_order:
                        continue
                    if wanted_status is not None and accession.status != wanted_status:
                        continue
                    records.append(self._accession_dict(accession))
            elif selected == "PANEL_EVIDENCE":
                allowed = set(EVIDENCE_STATUSES)
                wanted_status = _literal(status, allowed, "status") if status is not None else None
                wanted_id = _text(record_id, "record_id") if record_id is not None else None
                wanted_accession = (
                    _text(accession_id, "accession_id") if accession_id is not None else None
                )
                wanted_test = _literal(test, set(TEST_CODES), "test") if test is not None else None
                for evidence_key in sorted(self.config.panel_evidence):
                    row = self.config.panel_evidence[evidence_key]
                    if wanted_id is not None and row.evidence_id != wanted_id:
                        continue
                    if wanted_accession is not None and row.accession_id != wanted_accession:
                        continue
                    if wanted_status is not None and row.status != wanted_status:
                        continue
                    if wanted_test is not None and row.test != wanted_test:
                        continue
                    records.append(self._evidence_dict(row))
            elif selected == "COA_DRAFT":
                allowed = set(DRAFT_STATES)
                wanted_status = _literal(status, allowed, "status") if status is not None else None
                wanted_id = _text(record_id, "record_id") if record_id is not None else None
                wanted_accession = (
                    _text(accession_id, "accession_id") if accession_id is not None else None
                )
                wanted_coa = _text(coa_id, "coa_id") if coa_id is not None else None
                for draft_key in sorted(self.config.coa_drafts):
                    draft = self.config.coa_drafts[draft_key]
                    if wanted_id is not None and draft.draft_id != wanted_id:
                        continue
                    if wanted_accession is not None and draft.accession_id != wanted_accession:
                        continue
                    if wanted_coa is not None and draft.coa_id != wanted_coa:
                        continue
                    if wanted_status is not None and draft.draft_state != wanted_status:
                        continue
                    records.append(self._draft_dict(draft))
            elif selected == "REFERENCE":
                allowed = {"active", "inactive"}
                wanted_status = _literal(status, allowed, "status") if status is not None else None
                wanted_id = _text(record_id, "record_id") if record_id is not None else None
                for code in sorted(self.config.reference_rows):
                    row = self.config.reference_rows[code]
                    if wanted_id is not None and row.code != wanted_id:
                        continue
                    row_state = "active" if row.active else "inactive"
                    if wanted_status is not None and row_state != wanted_status:
                        continue
                    records.append(row.model_dump())
            else:
                allowed = {"active", "inactive"}
                wanted_status = _literal(status, allowed, "status") if status is not None else None
                wanted_id = _text(record_id, "record_id") if record_id is not None else None
                for license_key in sorted(self.config.licenses):
                    row = self.config.licenses[license_key]
                    if wanted_id is not None and row.license_id != wanted_id:
                        continue
                    row_state = "active" if row.active else "inactive"
                    if wanted_status is not None and row_state != wanted_status:
                        continue
                    records.append(row.model_dump())
            return {"record_type": selected, "records": records, "total": len(records)}
        except _ToolError as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    LicenseReference,
    LabReferenceRow,
    ReceivedSampleOrder,
    SampleAccession,
    PanelEvidence,
    PotencyBlock,
    PesticidesBlock,
    MicrobialsBlock,
    HeavyMetalsBlock,
    COAWire,
    COADraft,
    RecipientDispatch,
    CertificateOfAnalysis,
    HampdenCannabisLabModel,
]

TOOL_CLASS = HampdenCannabisLab
