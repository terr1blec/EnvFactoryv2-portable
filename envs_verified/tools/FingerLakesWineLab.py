"""FingerLakesWineLab — sample accession and lab-result console for KeukaHarvest 2026.

The laboratory director receives Keuka Crush House sample orders, accessions juice or
wine aliquots, records BRIX/TA/PH/YAN bench evidence and exports FINAL, CORRECTED or
VOID lab_result versions as lot evidence only. No release, registration, sale or
custody authority is held here.
"""

import math
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Closed vocabulary and derived catalogs (static reference data)
# --------------------------------------------------------------------------- #
AnalyteCode = Literal["BRIX", "TA", "PH", "YAN"]
AnalyteUnit = Literal["BRIX", "G_PER_L", "PH", "MG_PER_L"]
AnalyteMethod = Literal["DENSITOMETRY", "TITRATION", "PH_METER", "ENZYMATIC"]
Numeric = Union[int, float]

ANALYTE_CODES: Tuple[str, ...] = ("BRIX", "TA", "PH", "YAN")
ANALYTE_UNIT: Dict[str, str] = {
    "BRIX": "BRIX",
    "TA": "G_PER_L",
    "PH": "PH",
    "YAN": "MG_PER_L",
}
ANALYTE_METHOD: Dict[str, str] = {
    "BRIX": "DENSITOMETRY",
    "TA": "TITRATION",
    "PH": "PH_METER",
    "YAN": "ENZYMATIC",
}
ANALYTE_PLACES: Dict[str, int] = {"BRIX": 1, "TA": 2, "PH": 2, "YAN": 1}


# --------------------------------------------------------------------------- #
# Refusal envelope and small validators
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope content."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def order_key(sample_order_id: str, order_version: int) -> str:
    """Storage key for one received sample-order version."""
    return "%s::v%s" % (sample_order_id, order_version)


def result_key(result_id: str, result_version: int) -> str:
    """Storage key for one exported result version."""
    return "%s::v%s" % (result_id, result_version)


def require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_TYPE", "%s must be a JSON integer." % field, field)
    return value


def require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TYPE", "%s must be a string." % field, field)
    if not value.strip():
        raise _Refusal("INVALID_TYPE", "%s must be a non-empty string." % field, field)
    return value


def require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_TYPE", "%s must be a JSON boolean." % field, field)
    return value


def parse_instant(value, field: str) -> datetime:
    """Parse a timezone-aware ISO 8601 instant; naive values are refused."""
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "%s must be a timezone-aware ISO 8601 date-time string." % field,
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "%s must be an ISO 8601 instant such as 2026-09-09T08:30:00-04:00; got %r."
            % (field, value),
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "%s must carry a UTC offset or Z, e.g. 2026-09-09T08:30:00-04:00; got %r."
            % (field, value),
            field,
        )
    return parsed


def validate_analyte_code(code, field: str = "analyte_code") -> str:
    if not isinstance(code, str) or code not in ANALYTE_UNIT:
        raise _Refusal(
            "INVALID_ANALYTE_CODE",
            "analyte %r is not supported; accepted codes are BRIX, TA, PH and YAN."
            % (code,),
            field,
        )
    return code


def validate_analyte_list(analytes, field: str = "analytes") -> List[str]:
    if not isinstance(analytes, list):
        raise _Refusal(
            "INVALID_ANALYTES",
            "%s must be a JSON array of BRIX, TA, PH and/or YAN codes." % field,
            field,
        )
    codes: List[str] = []
    for raw in analytes:
        code = validate_analyte_code(raw, field)
        if code in codes:
            raise _Refusal(
                "DUPLICATE_ANALYTE",
                "analyte %s appears more than once; each code may be ordered at most once."
                % code,
                field,
            )
        codes.append(code)
    if not codes:
        raise _Refusal(
            "INVALID_ANALYTES",
            "%s must list at least one of BRIX, TA, PH or YAN." % field,
            field,
        )
    return codes


def validate_analyte_value(code: str, value, field: str = "value") -> Numeric:
    """Type, finiteness, house-method precision and range checks for bench values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_VALUE",
            "%s for %s must be a JSON number; got %r." % (field, code, value),
            field,
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal(
            "INVALID_VALUE",
            "%s for %s must be a finite number; got %r." % (field, code, value),
            field,
        )
    try:
        decimal_value = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise _Refusal(
            "INVALID_VALUE",
            "%s for %s must be a finite decimal number; got %r." % (field, code, value),
            field,
        )
    if not decimal_value.is_finite():
        raise _Refusal(
            "INVALID_VALUE",
            "%s for %s must be a finite number; got %r." % (field, code, value),
            field,
        )
    places = ANALYTE_PLACES[code]
    try:
        quantized = decimal_value.quantize(Decimal(1).scaleb(-places))
    except InvalidOperation:
        raise _Refusal(
            "VALUE_OUT_OF_RANGE",
            "%s for %s is too large to record at %d decimal place(s); got %r."
            % (field, code, places, value),
            field,
        )
    if quantized != decimal_value:
        raise _Refusal(
            "PRECISION_ERROR",
            "%s for %s must be recorded to at most %d decimal place(s) in %s; accepted example: %s."
            % (field, code, places, ANALYTE_UNIT[code], quantized),
            field,
        )
    if code == "PH":
        if decimal_value < 0 or decimal_value > 14:
            raise _Refusal(
                "VALUE_OUT_OF_RANGE",
                "%s for PH must be between 0 and 14 pH units; got %r." % (field, value),
                field,
            )
    elif decimal_value < 0:
        raise _Refusal(
            "VALUE_OUT_OF_RANGE",
            "%s for %s must be non-negative in %s; got %r."
            % (field, code, ANALYTE_UNIT[code], value),
            field,
        )
    return value


def paginate(items: List[dict], limit, offset) -> dict:
    lim = require_int(limit, "limit")
    off = require_int(offset, "offset")
    if lim < 1 or lim > 200:
        raise _Refusal(
            "INVALID_PAGINATION", "limit must be an integer from 1 to 200.", "limit"
        )
    if off < 0:
        raise _Refusal(
            "INVALID_PAGINATION", "offset must be an integer of at least 0.", "offset"
        )
    total = len(items)
    if off > 0 and off >= total:
        raise _Refusal(
            "INVALID_PAGINATION",
            "offset must be less than the total row count (%d)." % total,
            "offset",
        )
    return {"items": items[off : off + lim], "total": total, "limit": lim, "offset": off}


# --------------------------------------------------------------------------- #
# Pydantic state models
# --------------------------------------------------------------------------- #
class ResultAnalyte(BaseModel):
    """One reported analyte of a result draft or exported lab result."""

    code: AnalyteCode = Field(
        default="BRIX", description="Analyte code: BRIX, TA, PH or YAN."
    )
    value: Numeric = Field(
        default=0, description="Reported numeric value in the unit fixed for the code."
    )
    unit: AnalyteUnit = Field(
        default="BRIX",
        description="Unit derived from the code: BRIX, G_PER_L, PH or MG_PER_L.",
    )
    method: AnalyteMethod = Field(
        default="DENSITOMETRY",
        description="Method derived from the code: DENSITOMETRY, TITRATION, PH_METER or ENZYMATIC.",
    )


class ReceivedSampleOrder(BaseModel):
    """One peer-owned Keuka Crush House sample_order version, held verbatim."""

    sample_order_id: str = Field(
        default="", description="Exact peer business key shared by all versions of the order."
    )
    order_version: int = Field(
        default=1,
        ge=1,
        description="Integer version number, at least 1; the highest received version is current.",
    )
    previous_version: Optional[int] = Field(
        default=None,
        description="Null only on version 1; otherwise the immediately preceding order_version.",
    )
    status: Literal["SUBMITTED", "CANCELLED"] = Field(
        default="SUBMITTED",
        description="SUBMITTED or CANCELLED; CANCELLED is terminal for the sample_order_id.",
    )
    lot_id: str = Field(
        default="",
        description="Opaque Keuka Crush House lot reference; immutable across versions of the order.",
    )
    ticket_id: str = Field(
        default="", description="Opaque harvest-ticket reference supplied by the crush house."
    )
    sample_type: Literal["JUICE", "WINE"] = Field(
        default="JUICE", description="JUICE or WINE."
    )
    collected_at: str = Field(
        default="",
        description="Timezone-aware ISO 8601 instant of sample collection, preserved as received.",
    )
    analytes: List[AnalyteCode] = Field(
        default_factory=list,
        description="Ordered reportable analyte scope, without duplicates.",
    )
    rush: bool = Field(
        default=False,
        description="Recorded exactly as received; never changes result content or bypasses a rule.",
    )


class SampleAccession(BaseModel):
    """Local laboratory receipt record for one exact received order version."""

    accession_id: str = Field(default="", description="Local laboratory accession identifier.")
    sample_order_id: str = Field(default="", description="Received sample-order business key.")
    order_version: int = Field(
        default=1,
        ge=1,
        description="Exact received order_version accessioned; never placed on the result wire.",
    )
    lot_id: str = Field(default="", description="Copied exactly from the accessioned order version.")
    ticket_id: str = Field(
        default="", description="Copied exactly from the accessioned order version."
    )
    sample_type: Literal["JUICE", "WINE"] = Field(
        default="JUICE", description="Copied exactly from the accessioned order version."
    )
    collected_at: str = Field(
        default="", description="Copied exactly from the accessioned order version."
    )
    received_at: str = Field(
        default="",
        description="Laboratory receipt instant; at or after collected_at and at or before current_time.",
    )
    condition: Literal["ACCEPTABLE", "ABNORMAL", "REJECTED"] = Field(
        default="ACCEPTABLE", description="Condition of the aliquot on receipt."
    )
    condition_note: Optional[str] = Field(
        default=None,
        description="Required when condition is ABNORMAL; otherwise null or omitted.",
    )
    status: Literal["ACCEPTED", "REJECTED", "VOIDED"] = Field(
        default="ACCEPTED",
        description="ACCEPTED feeds measurements and drafts, REJECTED feeds neither, VOIDED is terminal.",
    )


class Measurement(BaseModel):
    """Bench evidence for one ordered analyte on one accepted accession."""

    measurement_id: str = Field(default="", description="Local measurement identifier.")
    accession_id: str = Field(
        default="", description="Accepted accession that produced this bench evidence."
    )
    analyte_code: AnalyteCode = Field(
        default="BRIX", description="BRIX, TA, PH or YAN; must be in the ordered analyte set."
    )
    value: Numeric = Field(
        default=0,
        description="Bench value at house method precision: BRIX 1, TA 2, PH 2, YAN 1 decimals.",
    )
    unit: AnalyteUnit = Field(default="BRIX", description="Unit derived from the analyte code.")
    method: AnalyteMethod = Field(
        default="DENSITOMETRY", description="Method derived from the analyte code."
    )
    measured_at: str = Field(
        default="",
        description="Bench measurement instant; at or after received_at and at or before current_time.",
    )
    determination_count: int = Field(
        default=1,
        ge=1,
        description="Number of determinations averaged; at least 2 for PH.",
    )
    status: Literal["ACTIVE", "VOIDED"] = Field(
        default="ACTIVE", description="Only ACTIVE measurements feed a FINAL draft."
    )


class ResultDraft(BaseModel):
    """Local unsent assembly for the next lab_result wire version."""

    draft_id: str = Field(default="", description="Local draft identifier.")
    kind: Literal["FINAL", "CORRECTION", "VOID"] = Field(
        default="FINAL", description="FINAL, CORRECTION or VOID; export maps CORRECTION to CORRECTED."
    )
    result_id: str = Field(
        default="", description="Laboratory-owned result identifier the exported version will carry."
    )
    base_result_version: Optional[int] = Field(
        default=None,
        description="Null for FINAL; otherwise the preceding exported result_version superseded.",
    )
    accession_id: Optional[str] = Field(
        default=None, description="Accession that furnished the result, copied forward."
    )
    sample_order_id: str = Field(default="", description="Peer sample order cited by the result.")
    lot_id: str = Field(default="", description="Peer lot cited by the result.")
    completed_at: str = Field(
        default="", description="Analysis-completion instant, preserved in corrections and voids."
    )
    analytes: List[ResultAnalyte] = Field(
        default_factory=list, description="Code, value, unit and method staged for the wire."
    )
    status: Literal["DRAFT", "EXPORTED"] = Field(
        default="DRAFT", description="DRAFT or EXPORTED; an exported draft cannot change."
    )
    exported_result_version: Optional[int] = Field(
        default=None, description="Set when exported; links the draft to the emitted result version."
    )


class LabResult(BaseModel):
    """One exported laboratory-owned result version and the only laboratory wire record."""

    result_id: str = Field(default="", description="Laboratory-owned result identifier.")
    result_version: int = Field(
        default=1, ge=1, description="Contiguous integer version starting at 1."
    )
    previous_version: Optional[int] = Field(
        default=None,
        description="Null only on version 1; otherwise the immediately preceding result_version.",
    )
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        default="FINAL", description="FINAL, CORRECTED or VOID; VOID repeats retired values and is terminal."
    )
    sample_order_id: str = Field(
        default="", description="Peer sample order cited by the result; immutable across versions."
    )
    lot_id: str = Field(
        default="", description="Peer lot cited by the result; immutable across versions."
    )
    completed_at: str = Field(
        default="", description="Analysis-completion instant preserved across corrections and voids."
    )
    reported_at: str = Field(
        default="", description="Export instant renewed on every exported version."
    )
    analytes: List[ResultAnalyte] = Field(
        default_factory=list,
        description="Every ordered analyte for FINAL/CORRECTED; the retired values for VOID.",
    )


def _opening_sample_orders() -> Dict[str, ReceivedSampleOrder]:
    order = ReceivedSampleOrder(
        sample_order_id="SO-2026-0112",
        order_version=1,
        previous_version=None,
        status="SUBMITTED",
        lot_id="LOT-2026-031",
        ticket_id="HT-2026-0040",
        sample_type="JUICE",
        collected_at="2026-09-08T15:05:00-04:00",
        analytes=["BRIX", "TA", "PH", "YAN"],
        rush=False,
    )
    return {order_key(order.sample_order_id, order.order_version): order}


class MainModel(BaseModel):
    """Complete FingerLakesWineLab state."""

    current_time: str = Field(
        default="2026-09-09T13:00:00+00:00",
        description="Current timezone-aware ISO 8601 instant; the runtime advances it only.",
    )
    sample_orders: Dict[str, ReceivedSampleOrder] = Field(
        default_factory=_opening_sample_orders,
        description="Received sample-order versions keyed by '<sample_order_id>::v<order_version>'.",
    )
    accessions: Dict[str, SampleAccession] = Field(
        default_factory=dict, description="Local sample accessions keyed by accession_id."
    )
    measurements: Dict[str, Measurement] = Field(
        default_factory=dict, description="Bench measurements keyed by measurement_id."
    )
    result_drafts: Dict[str, ResultDraft] = Field(
        default_factory=dict, description="Local result drafts keyed by draft_id."
    )
    lab_results: Dict[str, LabResult] = Field(
        default_factory=dict,
        description="Exported result versions keyed by '<result_id>::v<result_version>'.",
    )
    accession_seq: int = Field(
        default=0, ge=0, description="Next accession number to issue (ACC-2026-####)."
    )
    measurement_seq: int = Field(
        default=0, ge=0, description="Next measurement number to issue (MEA-2026-####)."
    )
    draft_seq: int = Field(
        default=0, ge=0, description="Next draft number to issue (DRF-2026-####)."
    )


# --------------------------------------------------------------------------- #
# Authoring policy and domain invariant hook
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/sample_orders",
        "/accessions",
        "/measurements",
        "/result_drafts",
        "/lab_results",
    ],
    "advance": ["/sample_orders"],
    "protected": [
        "/current_time",
        "/sample_orders/*/sample_order_id",
        "/sample_orders/*/order_version",
        "/lab_results/*/result_id",
        "/lab_results/*/result_version",
    ],
    "collections": {
        "/accessions": {
            "key": "accession_id",
            "counter": "/accession_seq",
            "counter_prefix": "ACC-2026-",
        },
        "/measurements": {
            "key": "measurement_id",
            "counter": "/measurement_seq",
            "counter_prefix": "MEA-2026-",
        },
        "/result_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check laboratory domain invariants on a Seed/Advance edit without mutating inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance', got %r" % (mode,))

    orders_before = before.get("sample_orders") or {}
    orders_after = after.get("sample_orders") or {}
    accessions_after = after.get("accessions") or {}
    results_before = before.get("lab_results") or {}
    results_after = after.get("lab_results") or {}

    for key, row in orders_before.items():
        if key not in orders_after:
            raise ValueError(
                "sample_orders['%s']: received order versions are peer-owned history and cannot be "
                "deleted; keep it and import a later order_version instead" % key
            )
        if orders_after[key] != row:
            raise ValueError(
                "sample_orders['%s']: a received order version is immutable; keep %r and import a "
                "later order_version instead of rewriting it" % (key, row)
            )

    by_id: Dict[str, List[dict]] = {}
    for key, row in orders_after.items():
        sample_order_id = row.get("sample_order_id", "")
        version = row.get("order_version", 0)
        expected = order_key(sample_order_id, version)
        if key != expected:
            raise ValueError(
                "sample_orders['%s']: row key must be '%s' (sample_order_id + '::v' + order_version)"
                % (key, expected)
            )
        previous = row.get("previous_version")
        if (version == 1 and previous is not None) or (version > 1 and previous != version - 1):
            raise ValueError(
                "sample_orders['%s'].previous_version: must be null on version 1 and otherwise %s; "
                "got %r" % (key, version - 1, previous)
            )
        codes = row.get("analytes") or []
        if len(set(codes)) != len(codes) or any(c not in ANALYTE_UNIT for c in codes):
            raise ValueError(
                "sample_orders['%s'].analytes: must list unique codes from BRIX, TA, PH, YAN; got %r"
                % (key, codes)
            )
        by_id.setdefault(sample_order_id, []).append(row)

    for sample_order_id, rows in by_id.items():
        rows.sort(key=lambda r: r.get("order_version", 0))
        lots = [r.get("lot_id") for r in rows]
        if len(set(lots)) > 1:
            raise ValueError(
                "sample_orders['%s'].lot_id: every version of one sample order must keep lot_id %r; "
                "got %r (a different lot needs a new sample_order_id)"
                % (sample_order_id, lots[0], lots)
            )
        cancelled = [r for r in rows if r.get("status") == "CANCELLED"]
        if cancelled and cancelled[0].get("order_version") != rows[-1].get("order_version"):
            raise ValueError(
                "sample_orders['%s'].status: CANCELLED (v%s) is terminal; no later version may exist, "
                "got v%s"
                % (
                    sample_order_id,
                    cancelled[0].get("order_version"),
                    rows[-1].get("order_version"),
                )
            )

    for accession_id, acc in accessions_after.items():
        key = order_key(acc.get("sample_order_id", ""), acc.get("order_version", 0))
        order = orders_after.get(key)
        if order is None:
            raise ValueError(
                "accessions['%s'].order_version: no received sample order %r v%s exists; import the "
                "order version before accessioning"
                % (accession_id, acc.get("sample_order_id"), acc.get("order_version"))
            )
        for field in ("lot_id", "ticket_id", "sample_type", "collected_at"):
            if acc.get(field) != order.get(field):
                raise ValueError(
                    "accessions['%s'].%s: must copy %r from %s; got %r"
                    % (accession_id, field, order.get(field), key, acc.get(field))
                )
        if acc.get("condition") == "ABNORMAL" and not (acc.get("condition_note") or "").strip():
            raise ValueError(
                "accessions['%s'].condition_note: required when condition is ABNORMAL; got %r"
                % (accession_id, acc.get("condition_note"))
            )

    for measurement_id, measurement in (after.get("measurements") or {}).items():
        if measurement.get("accession_id") not in accessions_after:
            raise ValueError(
                "measurements['%s'].accession_id: accession %r does not exist; record the accession "
                "first" % (measurement_id, measurement.get("accession_id"))
            )
        code = measurement.get("analyte_code")
        if code not in ANALYTE_UNIT:
            raise ValueError(
                "measurements['%s'].analyte_code: must be BRIX, TA, PH or YAN; got %r"
                % (measurement_id, code)
            )
        if (
            measurement.get("unit") != ANALYTE_UNIT[code]
            or measurement.get("method") != ANALYTE_METHOD[code]
        ):
            raise ValueError(
                "measurements['%s']: unit/method must be %s/%s for %s; got %s/%s"
                % (
                    measurement_id,
                    ANALYTE_UNIT[code],
                    ANALYTE_METHOD[code],
                    code,
                    measurement.get("unit"),
                    measurement.get("method"),
                )
            )

    for draft_id, draft in (after.get("result_drafts") or {}).items():
        if draft.get("accession_id") is not None and draft.get("accession_id") not in accessions_after:
            raise ValueError(
                "result_drafts['%s'].accession_id: accession %r does not exist; drafts need a "
                "recorded accession" % (draft_id, draft.get("accession_id"))
            )
        rows = by_id.get(draft.get("sample_order_id") or "")
        if not rows:
            raise ValueError(
                "result_drafts['%s'].sample_order_id: no received sample orders for %r"
                % (draft_id, draft.get("sample_order_id"))
            )
        if draft.get("lot_id") != rows[0].get("lot_id"):
            raise ValueError(
                "result_drafts['%s'].lot_id: must be %r for sample order %r; got %r"
                % (
                    draft_id,
                    rows[0].get("lot_id"),
                    draft.get("sample_order_id"),
                    draft.get("lot_id"),
                )
            )
        if draft.get("kind") == "FINAL" and draft.get("base_result_version") is not None:
            raise ValueError(
                "result_drafts['%s'].base_result_version: must be null for a FINAL draft; got %r"
                % (draft_id, draft.get("base_result_version"))
            )

    for key, row in results_before.items():
        if results_after.get(key) != row:
            raise ValueError(
                "lab_results['%s']: exported result versions are immutable and cannot be removed or "
                "rewritten; export a new CORRECTED or VOID version instead" % key
            )

    results_by_id: Dict[str, List[dict]] = {}
    for key, row in results_after.items():
        result_id = row.get("result_id", "")
        version = row.get("result_version", 0)
        expected = result_key(result_id, version)
        if key != expected:
            raise ValueError(
                "lab_results['%s']: row key must be '%s' (result_id + '::v' + result_version)"
                % (key, expected)
            )
        previous = row.get("previous_version")
        if version == 1 and (previous is not None or row.get("status") != "FINAL"):
            raise ValueError(
                "lab_results['%s']: version 1 must be FINAL with previous_version null; got status %r, "
                "previous_version %r" % (key, row.get("status"), previous)
            )
        if version > 1 and previous != version - 1:
            raise ValueError(
                "lab_results['%s'].previous_version: must name the immediately preceding version %s; "
                "got %r" % (key, version - 1, previous)
            )
        results_by_id.setdefault(result_id, []).append(row)

    for result_id, rows in results_by_id.items():
        rows.sort(key=lambda r: r.get("result_version", 0))
        versions = [r.get("result_version") for r in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                "lab_results['%s'].result_version: versions must be contiguous from 1; got %r"
                % (result_id, versions)
            )
        voided = [r for r in rows if r.get("status") == "VOID"]
        if voided and voided[0].get("result_version") != rows[-1].get("result_version"):
            raise ValueError(
                "lab_results['%s'].status: VOID (v%s) is terminal; no later version may exist, got v%s"
                % (result_id, voided[0].get("result_version"), rows[-1].get("result_version"))
            )
        first = rows[0]
        for row in rows:
            codes = [a.get("code") for a in (row.get("analytes") or [])]
            if len(set(codes)) != len(codes):
                raise ValueError(
                    "lab_results['%s'] v%s.analytes: each analyte code may appear once; got %r"
                    % (result_id, row.get("result_version"), codes)
                )
            order_rows = by_id.get(row.get("sample_order_id") or "")
            if not order_rows:
                raise ValueError(
                    "lab_results['%s'] v%s.sample_order_id: no received sample orders for %r"
                    % (result_id, row.get("result_version"), row.get("sample_order_id"))
                )
            if row.get("lot_id") != order_rows[0].get("lot_id"):
                raise ValueError(
                    "lab_results['%s'] v%s.lot_id: must be %r for sample order %r; got %r"
                    % (
                        result_id,
                        row.get("result_version"),
                        order_rows[0].get("lot_id"),
                        row.get("sample_order_id"),
                        row.get("lot_id"),
                    )
                )
            for analyte in row.get("analytes") or []:
                code = analyte.get("code")
                if code not in ANALYTE_UNIT:
                    raise ValueError(
                        "lab_results['%s'] v%s.analytes: code must be BRIX, TA, PH or YAN; got %r"
                        % (result_id, row.get("result_version"), code)
                    )
                if (
                    analyte.get("unit") != ANALYTE_UNIT[code]
                    or analyte.get("method") != ANALYTE_METHOD[code]
                ):
                    raise ValueError(
                        "lab_results['%s'] v%s.analytes[%s]: unit/method must be %s/%s; got %s/%s"
                        % (
                            result_id,
                            row.get("result_version"),
                            code,
                            ANALYTE_UNIT[code],
                            ANALYTE_METHOD[code],
                            analyte.get("unit"),
                            analyte.get("method"),
                        )
                    )
        for row in rows[1:]:
            for field in ("sample_order_id", "lot_id", "completed_at"):
                if row.get(field) != first.get(field):
                    raise ValueError(
                        "lab_results['%s'] v%s.%s: must preserve %r from v%s; got %r"
                        % (
                            result_id,
                            row.get("result_version"),
                            field,
                            first.get(field),
                            first.get("result_version"),
                            row.get(field),
                        )
                    )


# --------------------------------------------------------------------------- #
# Response serializers (public wire shapes only)
# --------------------------------------------------------------------------- #
def order_wire(rec: ReceivedSampleOrder) -> dict:
    return {
        "sample_order_id": rec.sample_order_id,
        "order_version": rec.order_version,
        "previous_version": rec.previous_version,
        "status": rec.status,
        "lot_id": rec.lot_id,
        "ticket_id": rec.ticket_id,
        "sample_type": rec.sample_type,
        "collected_at": rec.collected_at,
        "analytes": list(rec.analytes),
        "rush": rec.rush,
    }


def analyte_wire(analyte: ResultAnalyte) -> dict:
    return {
        "code": analyte.code,
        "value": analyte.value,
        "unit": analyte.unit,
        "method": analyte.method,
    }


def accession_wire(rec: SampleAccession) -> dict:
    return {
        "accession_id": rec.accession_id,
        "sample_order_id": rec.sample_order_id,
        "order_version": rec.order_version,
        "lot_id": rec.lot_id,
        "ticket_id": rec.ticket_id,
        "sample_type": rec.sample_type,
        "collected_at": rec.collected_at,
        "received_at": rec.received_at,
        "condition": rec.condition,
        "condition_note": rec.condition_note,
        "status": rec.status,
    }


def measurement_wire(rec: Measurement) -> dict:
    return {
        "measurement_id": rec.measurement_id,
        "accession_id": rec.accession_id,
        "analyte_code": rec.analyte_code,
        "value": rec.value,
        "unit": rec.unit,
        "method": rec.method,
        "measured_at": rec.measured_at,
        "determination_count": rec.determination_count,
        "status": rec.status,
    }


def draft_wire(rec: ResultDraft) -> dict:
    return {
        "draft_id": rec.draft_id,
        "kind": rec.kind,
        "result_id": rec.result_id,
        "base_result_version": rec.base_result_version,
        "accession_id": rec.accession_id,
        "sample_order_id": rec.sample_order_id,
        "lot_id": rec.lot_id,
        "completed_at": rec.completed_at,
        "analytes": [analyte_wire(a) for a in rec.analytes],
        "status": rec.status,
        "exported_result_version": rec.exported_result_version,
    }


def result_wire(rec: LabResult) -> dict:
    return {
        "result_id": rec.result_id,
        "result_version": rec.result_version,
        "previous_version": rec.previous_version,
        "status": rec.status,
        "sample_order_id": rec.sample_order_id,
        "lot_id": rec.lot_id,
        "completed_at": rec.completed_at,
        "reported_at": rec.reported_at,
        "analytes": [analyte_wire(a) for a in rec.analytes],
    }


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class FingerLakesWineLab:
    """Laboratory console for the 2026 KeukaHarvest crush network."""

    def __init__(self, config: dict):
        if isinstance(config, MainModel):
            self.config = config
        else:
            self.config = MainModel(**config)

    # ---------------- internal helpers (never exposed as tools) ----------------
    def _now(self) -> datetime:
        return parse_instant(self.config.current_time, "current_time")

    def _install(self, candidate: dict) -> None:
        self.config = MainModel(**candidate)

    def _safe(self, func, *args, **kwargs) -> dict:
        try:
            return func(*args, **kwargs)
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError:
            return {
                "success": False,
                "error": {
                    "code": "INVALID_RECORD",
                    "message": "The resulting state failed schema validation, so nothing was written.",
                },
            }

    @staticmethod
    def _allocate_id(state: dict, counter_field: str, prefix: str, taken_keys) -> str:
        seq = state.get(counter_field)
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            seq = 0
        number = seq if seq >= 1 else 1
        taken = set(taken_keys)
        while ("%s%04d" % (prefix, number)) in taken:
            number += 1
        state[counter_field] = number + 1
        return "%s%04d" % (prefix, number)

    @staticmethod
    def _current_order(state: dict, sample_order_id: str) -> Optional[dict]:
        rows = [
            r
            for r in state["sample_orders"].values()
            if r["sample_order_id"] == sample_order_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda r: r["order_version"])

    @staticmethod
    def _current_result(state: dict, result_id: str) -> Optional[dict]:
        rows = [r for r in state["lab_results"].values() if r["result_id"] == result_id]
        if not rows:
            return None
        return max(rows, key=lambda r: r["result_version"])

    @staticmethod
    def _sourced_result_ids(state: dict, accession_id: str) -> List[str]:
        ids: List[str] = []
        for draft in state["result_drafts"].values():
            if draft["accession_id"] == accession_id and draft["exported_result_version"] is not None:
                if draft["result_id"] not in ids:
                    ids.append(draft["result_id"])
        return ids

    @staticmethod
    def _active_measurements(state: dict, accession_id: str) -> Dict[str, dict]:
        active: Dict[str, dict] = {}
        for measurement in state["measurements"].values():
            if measurement["accession_id"] == accession_id and measurement["status"] == "ACTIVE":
                active[measurement["analyte_code"]] = measurement
        return active

    @staticmethod
    def _applicable_scope(state: dict, current_result: dict) -> List[str]:
        current_order = FingerLakesWineLab._current_order(
            state, current_result["sample_order_id"]
        )
        if (
            current_order is not None
            and current_order["status"] == "SUBMITTED"
            and current_order["lot_id"] == current_result["lot_id"]
        ):
            return list(current_order["analytes"])
        return [a["code"] for a in current_result["analytes"]]

    @staticmethod
    def _accession_for_result(state: dict, current_result: dict) -> Optional[str]:
        matches = [
            d
            for d in state["result_drafts"].values()
            if d["result_id"] == current_result["result_id"]
            and d["exported_result_version"] is not None
        ]
        if matches:
            matches.sort(key=lambda d: (d["exported_result_version"], d["draft_id"]))
            return matches[-1]["accession_id"]
        candidates = [
            a
            for a in state["accessions"].values()
            if a["sample_order_id"] == current_result["sample_order_id"]
            and a["lot_id"] == current_result["lot_id"]
            and a["status"] == "ACCEPTED"
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda a: (a["received_at"], a["accession_id"]))
        return candidates[-1]["accession_id"]

    @staticmethod
    def _assert_no_active_result(state: dict, accession_id: str) -> None:
        for result_id in FingerLakesWineLab._sourced_result_ids(state, accession_id):
            current = FingerLakesWineLab._current_result(state, result_id)
            if current is not None and current["status"] != "VOID":
                raise _Refusal(
                    "ACTIVE_RESULT_EXISTS",
                    "result %s sourced from accession %s is currently %s (v%s); export a VOID version "
                    "before retiring the accession or its measurements"
                    % (result_id, accession_id, current["status"], current["result_version"]),
                    "accession_id",
                )

    def _require_accepted_accession(self, state: dict, accession_id) -> dict:
        aid = require_text(accession_id, "accession_id")
        accession = state["accessions"].get(aid)
        if accession is None:
            raise _Refusal(
                "ACCESSION_NOT_FOUND",
                "accession %r does not exist; use list_accessions to discover accession IDs." % aid,
                "accession_id",
            )
        if accession["status"] != "ACCEPTED":
            raise _Refusal(
                "ACCESSION_NOT_ACCEPTED",
                "accession %s is %s; measurements, drafts and results require an ACCEPTED accession."
                % (aid, accession["status"]),
                "accession_id",
            )
        return accession

    def _draftable_order(self, state: dict, accession: dict) -> dict:
        current_order = self._current_order(state, accession["sample_order_id"])
        if current_order is None:
            raise _Refusal(
                "ORDER_NOT_FOUND",
                "sample order %s has no received version." % accession["sample_order_id"],
                "sample_order_id",
            )
        if current_order["status"] == "CANCELLED":
            raise _Refusal(
                "ORDER_CANCELLED",
                "sample order %s v%s is CANCELLED; no new accession, measurement, draft or FINAL "
                "export is possible for a cancelled order."
                % (accession["sample_order_id"], current_order["order_version"]),
                "sample_order_id",
            )
        if current_order["lot_id"] != accession["lot_id"]:
            raise _Refusal(
                "LOT_MISMATCH",
                "sample order %s v%s now cites lot_id %s but accession %s holds lot_id %s."
                % (
                    accession["sample_order_id"],
                    current_order["order_version"],
                    current_order["lot_id"],
                    accession["accession_id"],
                    accession["lot_id"],
                ),
                "lot_id",
            )
        return current_order

    # ---------------- handoff: receive sample orders ----------------
    @tool
    def import_sample_order(
        self,
        sample_order_id: str,
        order_version: int,
        previous_version: Optional[int],
        status: Literal["SUBMITTED", "CANCELLED"],
        lot_id: str,
        ticket_id: str,
        sample_type: Literal["JUICE", "WINE"],
        collected_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        analytes: List[Literal["BRIX", "TA", "PH", "YAN"]],
        rush: bool,
    ) -> dict:
        """Receive one Keuka Crush House sample_order version verbatim.

        Args:
            sample_order_id: Exact peer sample-order business key shared by all versions.
            order_version: Integer version number, at least 1; the highest received version becomes current.
            previous_version: Null on version 1, otherwise exactly order_version - 1.
            status: SUBMITTED or CANCELLED; CANCELLED is terminal for the sample order.
            lot_id: Opaque crush-house lot reference; must match the lot of the first stored version.
            ticket_id: Opaque harvest-ticket reference.
            sample_type: JUICE or WINE.
            collected_at: Timezone-aware ISO 8601 collection instant, e.g. 2026-09-08T15:05:00-04:00.
            analytes: Ordered reportable scope as BRIX, TA, PH and/or YAN without duplicates.
            rush: JSON boolean recorded exactly; never changes result content or bypasses a rule.

        Returns:
            The stored wire sample_order object with sample_order_id, order_version,
            previous_version, status, lot_id, ticket_id, sample_type, collected_at, analytes and
            rush; accessioning uses sample_order_id plus order_version.
        """
        return self._safe(
            self._import_sample_order,
            sample_order_id,
            order_version,
            previous_version,
            status,
            lot_id,
            ticket_id,
            sample_type,
            collected_at,
            analytes,
            rush,
        )

    def _import_sample_order(
        self,
        sample_order_id,
        order_version,
        previous_version,
        status,
        lot_id,
        ticket_id,
        sample_type,
        collected_at,
        analytes,
        rush,
    ) -> dict:
        sid = require_text(sample_order_id, "sample_order_id")
        version = require_int(order_version, "order_version")
        if version < 1:
            raise _Refusal(
                "INVALID_VERSION", "order_version must be an integer of at least 1.", "order_version"
            )
        if previous_version is None:
            if version != 1:
                raise _Refusal(
                    "INVALID_PREVIOUS_VERSION",
                    "previous_version must be null only on version 1; for order_version %s it must be "
                    "%s." % (version, version - 1),
                    "previous_version",
                )
            previous = None
        else:
            previous = require_int(previous_version, "previous_version")
            if previous != version - 1:
                raise _Refusal(
                    "INVALID_PREVIOUS_VERSION",
                    "previous_version must be null on version 1 and otherwise equal order_version - 1 "
                    "(%s); got %s." % (version - 1, previous),
                    "previous_version",
                )
        if status not in ("SUBMITTED", "CANCELLED"):
            raise _Refusal(
                "INVALID_STATUS",
                "status %r is not accepted; use SUBMITTED or CANCELLED." % (status,),
                "status",
            )
        lot = require_text(lot_id, "lot_id")
        ticket = require_text(ticket_id, "ticket_id")
        if sample_type not in ("JUICE", "WINE"):
            raise _Refusal(
                "INVALID_SAMPLE_TYPE",
                "sample_type %r is not accepted; use JUICE or WINE." % (sample_type,),
                "sample_type",
            )
        collected = require_text(collected_at, "collected_at")
        parse_instant(collected, "collected_at")
        codes = validate_analyte_list(analytes)
        if not isinstance(rush, bool):
            raise _Refusal("INVALID_TYPE", "rush must be a JSON boolean.", "rush")

        payload = {
            "sample_order_id": sid,
            "order_version": version,
            "previous_version": previous,
            "status": status,
            "lot_id": lot,
            "ticket_id": ticket,
            "sample_type": sample_type,
            "collected_at": collected,
            "analytes": codes,
            "rush": rush,
        }

        candidate = self.config.model_dump()
        existing = candidate["sample_orders"]
        key = order_key(sid, version)
        if key in existing:
            if existing[key] == payload:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    "Exact sample order version already imported.",
                    "sample_order_id",
                )
            raise _Refusal(
                "ILLEGAL_REWRITE",
                "sample order %s v%s is already received with different values; a stored version is "
                "immutable. Send a higher order_version instead." % (sid, version),
                "order_version",
            )
        versions = [r for r in existing.values() if r["sample_order_id"] == sid]
        if any(r["status"] == "CANCELLED" for r in versions):
            raise _Refusal(
                "ORDER_CANCELLED",
                "sample order %s already holds a CANCELLED version, which is terminal; no further "
                "version is accepted. Submit a new sample_order_id instead." % sid,
                "sample_order_id",
            )
        if versions:
            first = min(versions, key=lambda r: r["order_version"])
            if lot != first["lot_id"]:
                raise _Refusal(
                    "LOT_MISMATCH",
                    "sample order %s v%s already records lot_id %s; lot_id cannot be corrected through "
                    "import. Cancel this order and submit a new sample_order_id for a different lot."
                    % (sid, first["order_version"], first["lot_id"]),
                    "lot_id",
                )

        candidate["sample_orders"][key] = payload
        self._install(candidate)
        return order_wire(self.config.sample_orders[key])

    # ---------------- read: received sample orders ----------------
    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received sample-order versions with their exact wire values.

        Args:
            sample_order_id: Optional exact sample-order ID filter.
            order_version: Optional exact order_version filter.
            current_only: When true, return only the highest received order_version per sample order.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items with the full sample_order wire fields ordered by sample_order_id then
            order_version, plus total, limit and offset for paging.
        """
        return self._safe(
            self._list_sample_orders,
            sample_order_id,
            order_version,
            current_only,
            limit,
            offset,
        )

    def _list_sample_orders(self, sample_order_id, order_version, current_only, limit, offset):
        rows = list(self.config.sample_orders.values())
        if sample_order_id is not None:
            sid = require_text(sample_order_id, "sample_order_id")
            rows = [r for r in rows if r.sample_order_id == sid]
        if order_version is not None:
            version = require_int(order_version, "order_version")
            rows = [r for r in rows if r.order_version == version]
        current_flag = require_bool(current_only, "current_only")
        rows.sort(key=lambda r: (r.sample_order_id, r.order_version))
        if current_flag:
            latest: Dict[str, ReceivedSampleOrder] = {}
            for row in rows:
                latest[row.sample_order_id] = row
            rows = [latest[sid] for sid in sorted(latest)]
        return paginate([order_wire(r) for r in rows], limit, offset)

    # ---------------- accession ----------------
    @tool
    def record_sample_accession(
        self,
        sample_order_id: str,
        order_version: int,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        condition: Literal["ACCEPTABLE", "ABNORMAL", "REJECTED"],
        condition_note: Optional[str] = None,
    ) -> dict:
        """Accession one current submitted sample-order version as received.

        Args:
            sample_order_id: Exact received sample-order ID; use list_sample_orders to discover it.
            order_version: Exact current order version being accessioned.
            received_at: Timezone-aware receipt instant, at or after collected_at and at or before current time.
            condition: ACCEPTABLE, ABNORMAL (needs condition_note) or REJECTED (a completed negative receipt).
            condition_note: Required when condition is ABNORMAL; otherwise null or omitted.

        Returns:
            The SampleAccession with accession_id, copied lot_id, ticket_id, sample_type,
            collected_at, received_at, condition and status; ACCEPTED accessions feed
            record_measurement and create_result_draft.
        """
        return self._safe(
            self._record_sample_accession,
            sample_order_id,
            order_version,
            received_at,
            condition,
            condition_note,
        )

    def _record_sample_accession(
        self, sample_order_id, order_version, received_at, condition, condition_note
    ) -> dict:
        sid = require_text(sample_order_id, "sample_order_id")
        version = require_int(order_version, "order_version")
        if condition not in ("ACCEPTABLE", "ABNORMAL", "REJECTED"):
            raise _Refusal(
                "INVALID_CONDITION",
                "condition %r is not accepted; use ACCEPTABLE, ABNORMAL or REJECTED." % (condition,),
                "condition",
            )
        note: Optional[str] = None
        if condition_note is not None:
            if not isinstance(condition_note, str):
                raise _Refusal(
                    "INVALID_TYPE", "condition_note must be a string or null.", "condition_note"
                )
            note = condition_note
        if condition == "ABNORMAL" and not (note or "").strip():
            raise _Refusal(
                "CONDITION_NOTE_REQUIRED",
                "condition_note is required when condition is ABNORMAL; describe the observed "
                "abnormality.",
                "condition_note",
            )
        received = require_text(received_at, "received_at")
        received_instant = parse_instant(received, "received_at")
        now = self._now()

        candidate = self.config.model_dump()
        key = order_key(sid, version)
        record = candidate["sample_orders"].get(key)
        if record is None:
            raise _Refusal(
                "ORDER_VERSION_NOT_FOUND",
                "sample order %s v%s has not been received; import it before accessioning." % (sid, version),
                "order_version",
            )
        current_order = self._current_order(candidate, sid)
        if current_order is None or current_order["order_version"] != version:
            raise _Refusal(
                "STALE_ORDER_VERSION",
                "sample order %s current version is v%s; only the current version may be accessioned."
                % (sid, current_order["order_version"] if current_order else 0),
                "order_version",
            )
        if current_order["status"] == "CANCELLED":
            raise _Refusal(
                "ORDER_CANCELLED",
                "sample order %s v%s is CANCELLED; no accession is possible for a cancelled order."
                % (sid, version),
                "sample_order_id",
            )
        collected_instant = parse_instant(record["collected_at"], "collected_at")
        if received_instant < collected_instant:
            raise _Refusal(
                "RECEIPT_BEFORE_COLLECTION",
                "received_at %s is before collected_at %s; the aliquot cannot be received before it was "
                "collected." % (received, record["collected_at"]),
                "received_at",
            )
        if received_instant > now:
            raise _Refusal(
                "FUTURE_RECEIPT",
                "received_at %s is after the current time %s; record the receipt when it happens."
                % (received, self.config.current_time),
                "received_at",
            )
        for accession in candidate["accessions"].values():
            if (
                accession["sample_order_id"] == sid
                and accession["order_version"] == version
                and accession["status"] != "VOIDED"
            ):
                raise _Refusal(
                    "DUPLICATE_ACCESSION",
                    "accession %s already exists for sample order %s v%s with status %s; void it before "
                    "re-accessioning."
                    % (accession["accession_id"], sid, version, accession["status"]),
                    "sample_order_id",
                )

        accession_id = self._allocate_id(
            candidate, "accession_seq", "ACC-2026-", candidate["accessions"].keys()
        )
        payload = {
            "accession_id": accession_id,
            "sample_order_id": sid,
            "order_version": version,
            "lot_id": record["lot_id"],
            "ticket_id": record["ticket_id"],
            "sample_type": record["sample_type"],
            "collected_at": record["collected_at"],
            "received_at": received,
            "condition": condition,
            "condition_note": note,
            "status": "REJECTED" if condition == "REJECTED" else "ACCEPTED",
        }
        candidate["accessions"][accession_id] = payload
        self._install(candidate)
        return accession_wire(self.config.accessions[accession_id])

    @tool
    def void_sample_accession(self, accession_id: str) -> dict:
        """Retire a mistaken accession so the correct order version can be accessioned again.

        Args:
            accession_id: Local accession ID from record_sample_accession or list_accessions.

        Returns:
            The SampleAccession with status VOIDED and all of its active measurements voided and its
            unsent drafts deleted. Refused while any result_id sourced from the accession is not
            currently VOID.
        """
        return self._safe(self._void_sample_accession, accession_id)

    def _void_sample_accession(self, accession_id) -> dict:
        aid = require_text(accession_id, "accession_id")
        candidate = self.config.model_dump()
        accession = candidate["accessions"].get(aid)
        if accession is None:
            raise _Refusal(
                "ACCESSION_NOT_FOUND",
                "accession %r does not exist; use list_accessions to discover accession IDs." % aid,
                "accession_id",
            )
        if accession["status"] == "VOIDED":
            return accession_wire(self.config.accessions[aid])
        self._assert_no_active_result(candidate, aid)
        accession["status"] = "VOIDED"
        for measurement in candidate["measurements"].values():
            if measurement["accession_id"] == aid and measurement["status"] == "ACTIVE":
                measurement["status"] = "VOIDED"
        for draft_id in [
            did
            for did, draft in candidate["result_drafts"].items()
            if draft["accession_id"] == aid and draft["status"] == "DRAFT"
        ]:
            del candidate["result_drafts"][draft_id]
        self._install(candidate)
        return accession_wire(self.config.accessions[aid])

    # ---------------- measurements ----------------
    @tool
    def record_measurement(
        self,
        accession_id: str,
        analyte_code: Literal["BRIX", "TA", "PH", "YAN"],
        value: float,
        measured_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        determination_count: int = 1,
    ) -> dict:
        """Record one active bench measurement for an ordered analyte on an accepted accession.

        Args:
            accession_id: ACCEPTED accession ID from list_accessions.
            analyte_code: BRIX, TA, PH or YAN; must be in the current order's ordered analyte set.
            value: Bench value in the fixed unit (BRIX one decimal, TA g/L two, PH two, YAN mg N/L one).
            measured_at: Timezone-aware instant at or after received_at and at or before current time.
            determination_count: Determinations averaged; defaults to 1 and must be at least 2 for PH.

        Returns:
            The Measurement with measurement_id, derived unit and method, value, measured_at,
            determination_count and ACTIVE status; measurement_id feeds create_result_draft
            indirectly through its accession.
        """
        return self._safe(
            self._record_measurement,
            accession_id,
            analyte_code,
            value,
            measured_at,
            determination_count,
        )

    def _record_measurement(
        self, accession_id, analyte_code, value, measured_at, determination_count
    ) -> dict:
        candidate = self.config.model_dump()
        accession = self._require_accepted_accession(candidate, accession_id)
        code = validate_analyte_code(analyte_code)
        checked_value = validate_analyte_value(code, value)
        measured = require_text(measured_at, "measured_at")
        measured_instant = parse_instant(measured, "measured_at")
        count = require_int(determination_count, "determination_count")
        if count < 1:
            raise _Refusal(
                "INVALID_DETERMINATIONS",
                "determination_count must be at least 1; got %s." % count,
                "determination_count",
            )
        if code == "PH" and count < 2:
            raise _Refusal(
                "INSUFFICIENT_DETERMINATIONS",
                "PH requires at least two determinations averaged (OIV-MA-AS313-15); got %s." % count,
                "determination_count",
            )
        received_instant = parse_instant(accession["received_at"], "received_at")
        if measured_instant < received_instant:
            raise _Refusal(
                "MEASUREMENT_BEFORE_RECEIPT",
                "measured_at %s is before the accession receipt %s; no bench work precedes receipt."
                % (measured, accession["received_at"]),
                "measured_at",
            )
        if measured_instant > self._now():
            raise _Refusal(
                "FUTURE_MEASUREMENT",
                "measured_at %s is after the current time %s; record evidence when it is obtained."
                % (measured, self.config.current_time),
                "measured_at",
            )
        current_order = self._draftable_order(candidate, accession)
        if code not in current_order["analytes"]:
            raise _Refusal(
                "ANALYTE_NOT_ORDERED",
                "sample order %s v%s orders %s; analyte %s cannot be reported for this accession."
                % (
                    accession["sample_order_id"],
                    current_order["order_version"],
                    ", ".join(current_order["analytes"]),
                    code,
                ),
                "analyte_code",
            )
        for measurement in candidate["measurements"].values():
            if (
                measurement["accession_id"] == accession["accession_id"]
                and measurement["analyte_code"] == code
                and measurement["status"] == "ACTIVE"
            ):
                raise _Refusal(
                    "DUPLICATE_MEASUREMENT",
                    "measurement %s is already ACTIVE for %s on accession %s; void it before "
                    "re-recording." % (measurement["measurement_id"], code, accession["accession_id"]),
                    "analyte_code",
                )
        measurement_id = self._allocate_id(
            candidate, "measurement_seq", "MEA-2026-", candidate["measurements"].keys()
        )
        payload = {
            "measurement_id": measurement_id,
            "accession_id": accession["accession_id"],
            "analyte_code": code,
            "value": checked_value,
            "unit": ANALYTE_UNIT[code],
            "method": ANALYTE_METHOD[code],
            "measured_at": measured,
            "determination_count": count,
            "status": "ACTIVE",
        }
        candidate["measurements"][measurement_id] = payload
        self._install(candidate)
        return measurement_wire(self.config.measurements[measurement_id])

    @tool
    def void_measurement(self, measurement_id: str) -> dict:
        """Retract a wrong active measurement before export so it can be re-recorded.

        Args:
            measurement_id: Local measurement ID from record_measurement or list_measurements.

        Returns:
            The Measurement with status VOIDED. Refused while any result_id sourced from its
            accession is currently FINAL or CORRECTED; after export use prepare_result_correction or
            prepare_result_void instead.
        """
        return self._safe(self._void_measurement, measurement_id)

    def _void_measurement(self, measurement_id) -> dict:
        mid = require_text(measurement_id, "measurement_id")
        candidate = self.config.model_dump()
        measurement = candidate["measurements"].get(mid)
        if measurement is None:
            raise _Refusal(
                "MEASUREMENT_NOT_FOUND",
                "measurement %r does not exist; use list_measurements to discover measurement IDs." % mid,
                "measurement_id",
            )
        if measurement["status"] == "VOIDED":
            return measurement_wire(self.config.measurements[mid])
        self._assert_no_active_result(candidate, measurement["accession_id"])
        measurement["status"] = "VOIDED"
        self._install(candidate)
        return measurement_wire(self.config.measurements[mid])

    # ---------------- drafts ----------------
    @tool
    def create_result_draft(
        self,
        result_id: str,
        accession_id: str,
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Assemble an unsent FINAL result version from an accepted accession.

        Args:
            result_id: Laboratory-assigned result identifier for the eventual FINAL version.
            accession_id: ACCEPTED accession ID whose active measurements populate the draft.
            completed_at: Analysis-completion instant, at or after every measurement and at or before current time.

        Returns:
            The ResultDraft with draft_id, kind FINAL, base_result_version null, copied
            sample_order_id and lot_id, staged analytes and DRAFT status; pass draft_id to
            export_lab_result after verification.
        """
        return self._safe(
            self._create_result_draft, result_id, accession_id, completed_at
        )

    def _create_result_draft(self, result_id, accession_id, completed_at) -> dict:
        rid = require_text(result_id, "result_id")
        completed = require_text(completed_at, "completed_at")
        completed_instant = parse_instant(completed, "completed_at")
        candidate = self.config.model_dump()
        accession = self._require_accepted_accession(candidate, accession_id)
        if completed_instant > self._now():
            raise _Refusal(
                "FUTURE_COMPLETION",
                "completed_at %s is after the current time %s." % (completed, self.config.current_time),
                "completed_at",
            )
        self._assert_no_active_result(candidate, accession["accession_id"])
        for draft in candidate["result_drafts"].values():
            if draft["result_id"] == rid:
                raise _Refusal(
                    "RESULT_ID_EXISTS",
                    "result_id %s is already used by draft %s with status %s; choose a new result "
                    "identifier." % (rid, draft["draft_id"], draft["status"]),
                    "result_id",
                )
            if draft["accession_id"] == accession["accession_id"] and draft["status"] == "DRAFT" and draft["kind"] == "FINAL":
                raise _Refusal(
                    "DRAFT_EXISTS",
                    "draft %s is already an active FINAL draft for accession %s; update or discard it "
                    "before creating another." % (draft["draft_id"], accession["accession_id"]),
                    "accession_id",
                )
        for result in candidate["lab_results"].values():
            if result["result_id"] == rid:
                raise _Refusal(
                    "RESULT_ID_EXISTS",
                    "result_id %s is already exported at version %s; a new result_id is required."
                    % (rid, result["result_version"]),
                    "result_id",
                )
        current_order = self._draftable_order(candidate, accession)
        active = self._active_measurements(candidate, accession["accession_id"])
        missing = [code for code in current_order["analytes"] if code not in active]
        if missing:
            raise _Refusal(
                "MISSING_MEASUREMENTS",
                "ordered analytes %s have no ACTIVE measurement on accession %s; record them before "
                "drafting." % (", ".join(missing), accession["accession_id"]),
                "accession_id",
            )
        for code in current_order["analytes"]:
            measured_instant = parse_instant(active[code]["measured_at"], "measured_at")
            if completed_instant < measured_instant:
                raise _Refusal(
                    "COMPLETION_BEFORE_MEASUREMENT",
                    "completed_at %s is before the %s measurement at %s."
                    % (completed, code, active[code]["measured_at"]),
                    "completed_at",
                )
        analytes = [
            {
                "code": code,
                "value": active[code]["value"],
                "unit": ANALYTE_UNIT[code],
                "method": ANALYTE_METHOD[code],
            }
            for code in current_order["analytes"]
        ]
        draft_id = self._allocate_id(
            candidate, "draft_seq", "DRF-2026-", candidate["result_drafts"].keys()
        )
        payload = {
            "draft_id": draft_id,
            "kind": "FINAL",
            "result_id": rid,
            "base_result_version": None,
            "accession_id": accession["accession_id"],
            "sample_order_id": accession["sample_order_id"],
            "lot_id": accession["lot_id"],
            "completed_at": completed,
            "analytes": analytes,
            "status": "DRAFT",
            "exported_result_version": None,
        }
        candidate["result_drafts"][draft_id] = payload
        self._install(candidate)
        return draft_wire(self.config.result_drafts[draft_id])

    @tool
    def update_result_draft(
        self,
        draft_id: str,
        completed_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Refresh a FINAL draft after order or measurement changes, optionally restating completed_at.

        Args:
            draft_id: Local FINAL draft ID from list_result_drafts.
            completed_at: Optional replacement analysis-completion instant; omit to retain the current value.

        Returns:
            The refreshed ResultDraft with re-read analytes from the active measurements of the
            current order version and status DRAFT. Refuses exported, correction or void drafts,
            cancelled orders, lot mismatches and missing measurements.
        """
        return self._safe(self._update_result_draft, draft_id, completed_at)

    def _update_result_draft(self, draft_id, completed_at) -> dict:
        did = require_text(draft_id, "draft_id")
        candidate = self.config.model_dump()
        draft = candidate["result_drafts"].get(did)
        if draft is None:
            raise _Refusal(
                "DRAFT_NOT_FOUND",
                "draft %r does not exist; use list_result_drafts to discover draft IDs." % did,
                "draft_id",
            )
        if draft["status"] != "DRAFT":
            raise _Refusal(
                "DRAFT_EXPORTED",
                "draft %s is already EXPORTED as result %s v%s and can no longer change; prepare a "
                "correction or void instead."
                % (did, draft["result_id"], draft["exported_result_version"]),
                "draft_id",
            )
        if draft["kind"] != "FINAL":
            raise _Refusal(
                "NOT_FINAL_DRAFT",
                "draft %s is a %s draft; only FINAL drafts are refreshed here. Discard it and re-prepare."
                % (did, draft["kind"]),
                "draft_id",
            )
        if completed_at is None:
            completed = draft["completed_at"]
        else:
            completed = require_text(completed_at, "completed_at")
        completed_instant = parse_instant(completed, "completed_at")
        if completed_instant > self._now():
            raise _Refusal(
                "FUTURE_COMPLETION",
                "completed_at %s is after the current time %s." % (completed, self.config.current_time),
                "completed_at",
            )
        accession = candidate["accessions"].get(draft["accession_id"] or "")
        if accession is None:
            raise _Refusal(
                "ACCESSION_NOT_FOUND",
                "accession %r linked to draft %s no longer exists."
                % (draft["accession_id"], did),
                "accession_id",
            )
        if accession["status"] != "ACCEPTED":
            raise _Refusal(
                "ACCESSION_NOT_ACCEPTED",
                "accession %s is %s; drafts require an ACCEPTED accession."
                % (accession["accession_id"], accession["status"]),
                "accession_id",
            )
        current_order = self._draftable_order(candidate, accession)
        if current_order["lot_id"] != draft["lot_id"]:
            raise _Refusal(
                "LOT_MISMATCH",
                "draft %s cites lot_id %s but sample order %s v%s cites lot_id %s."
                % (
                    did,
                    draft["lot_id"],
                    accession["sample_order_id"],
                    current_order["order_version"],
                    current_order["lot_id"],
                ),
                "lot_id",
            )
        active = self._active_measurements(candidate, accession["accession_id"])
        missing = [code for code in current_order["analytes"] if code not in active]
        if missing:
            raise _Refusal(
                "MISSING_MEASUREMENTS",
                "ordered analytes %s have no ACTIVE measurement on accession %s; re-record them before "
                "refreshing the draft." % (", ".join(missing), accession["accession_id"]),
                "accession_id",
            )
        for code in current_order["analytes"]:
            measured_instant = parse_instant(active[code]["measured_at"], "measured_at")
            if completed_instant < measured_instant:
                raise _Refusal(
                    "COMPLETION_BEFORE_MEASUREMENT",
                    "completed_at %s is before the %s measurement at %s."
                    % (completed, code, active[code]["measured_at"]),
                    "completed_at",
                )
        draft["completed_at"] = completed
        draft["analytes"] = [
            {
                "code": code,
                "value": active[code]["value"],
                "unit": ANALYTE_UNIT[code],
                "method": ANALYTE_METHOD[code],
            }
            for code in current_order["analytes"]
        ]
        self._install(candidate)
        return draft_wire(self.config.result_drafts[did])

    @tool
    def discard_result_draft(self, draft_id: str) -> dict:
        """Delete an unsent draft so a wrong result_id, values or completed_at can be recreated.

        Args:
            draft_id: Local draft ID from list_result_drafts.

        Returns:
            An acknowledgment with draft_id and status DISCARDED; no wire record or result version
            results and the result_id is not reserved. Exported drafts are refused.
        """
        return self._safe(self._discard_result_draft, draft_id)

    def _discard_result_draft(self, draft_id) -> dict:
        did = require_text(draft_id, "draft_id")
        candidate = self.config.model_dump()
        draft = candidate["result_drafts"].get(did)
        if draft is None:
            raise _Refusal(
                "DRAFT_NOT_FOUND",
                "draft %r does not exist; use list_result_drafts to discover draft IDs." % did,
                "draft_id",
            )
        if draft["status"] != "DRAFT":
            raise _Refusal(
                "DRAFT_EXPORTED",
                "draft %s is already EXPORTED as result %s v%s; a sent result can only be corrected or "
                "voided." % (did, draft["result_id"], draft["exported_result_version"]),
                "draft_id",
            )
        del candidate["result_drafts"][did]
        self._install(candidate)
        return {"draft_id": did, "status": "DISCARDED"}

    # ---------------- correction and void preparation ----------------
    @tool
    def prepare_result_correction(self, result_id: str, analytes: List[dict]) -> dict:
        """Prepare an unsent CORRECTED version revising analyte values of a current result.

        Args:
            result_id: Current result ID to correct; use the highest result_version.
            analytes: Corrected objects with code (BRIX/TA/PH/YAN) and numeric value covering the
                applicable ordered set exactly once; units and methods are derived from the code.

        Returns:
            The ResultDraft with kind CORRECTION, base_result_version naming the current version,
            preserved sample_order_id, lot_id and completed_at, and DRAFT status; export it with
            export_lab_result.
        """
        return self._safe(self._prepare_result_correction, result_id, analytes)

    def _prepare_result_correction(self, result_id, analytes) -> dict:
        rid = require_text(result_id, "result_id")
        candidate = self.config.model_dump()
        current = self._current_result(candidate, rid)
        if current is None:
            raise _Refusal(
                "RESULT_NOT_FOUND",
                "result %r has no exported version; prepare a FINAL draft instead." % rid,
                "result_id",
            )
        if current["status"] == "VOID":
            raise _Refusal(
                "RESULT_TERMINAL",
                "result %s v%s is VOID, which is terminal; issue a new result_id if re-analysis is "
                "performed." % (rid, current["result_version"]),
                "result_id",
            )
        for draft in candidate["result_drafts"].values():
            if draft["result_id"] == rid and draft["status"] == "DRAFT":
                raise _Refusal(
                    "DRAFT_EXISTS",
                    "draft %s already stages the next version of result %s; export or discard it first."
                    % (draft["draft_id"], rid),
                    "result_id",
                )
        scope = self._applicable_scope(candidate, current)
        staged = self._parse_correction_analytes(analytes, scope)
        draft_id = self._allocate_id(
            candidate, "draft_seq", "DRF-2026-", candidate["result_drafts"].keys()
        )
        payload = {
            "draft_id": draft_id,
            "kind": "CORRECTION",
            "result_id": rid,
            "base_result_version": current["result_version"],
            "accession_id": self._accession_for_result(candidate, current),
            "sample_order_id": current["sample_order_id"],
            "lot_id": current["lot_id"],
            "completed_at": current["completed_at"],
            "analytes": staged,
            "status": "DRAFT",
            "exported_result_version": None,
        }
        candidate["result_drafts"][draft_id] = payload
        self._install(candidate)
        return draft_wire(self.config.result_drafts[draft_id])

    @tool
    def prepare_result_void(self, result_id: str) -> dict:
        """Prepare an unsent terminal VOID version repeating the current result's values.

        Args:
            result_id: Current result ID to void; use the highest result_version.

        Returns:
            The ResultDraft with kind VOID, base_result_version naming the current version, values,
            units, methods, completed_at, sample_order_id and lot_id copied exactly, and DRAFT
            status; export it with export_lab_result.
        """
        return self._safe(self._prepare_result_void, result_id)

    def _prepare_result_void(self, result_id) -> dict:
        rid = require_text(result_id, "result_id")
        candidate = self.config.model_dump()
        current = self._current_result(candidate, rid)
        if current is None:
            raise _Refusal(
                "RESULT_NOT_FOUND",
                "result %r has no exported version and cannot be voided." % rid,
                "result_id",
            )
        if current["status"] == "VOID":
            raise _Refusal(
                "RESULT_TERMINAL",
                "result %s v%s is already VOID, which is terminal." % (rid, current["result_version"]),
                "result_id",
            )
        for draft in candidate["result_drafts"].values():
            if draft["result_id"] == rid and draft["status"] == "DRAFT":
                raise _Refusal(
                    "DRAFT_EXISTS",
                    "draft %s already stages the next version of result %s; export or discard it first."
                    % (draft["draft_id"], rid),
                    "result_id",
                )
        draft_id = self._allocate_id(
            candidate, "draft_seq", "DRF-2026-", candidate["result_drafts"].keys()
        )
        payload = {
            "draft_id": draft_id,
            "kind": "VOID",
            "result_id": rid,
            "base_result_version": current["result_version"],
            "accession_id": self._accession_for_result(candidate, current),
            "sample_order_id": current["sample_order_id"],
            "lot_id": current["lot_id"],
            "completed_at": current["completed_at"],
            "analytes": [dict(a) for a in current["analytes"]],
            "status": "DRAFT",
            "exported_result_version": None,
        }
        candidate["result_drafts"][draft_id] = payload
        self._install(candidate)
        return draft_wire(self.config.result_drafts[draft_id])

    def _parse_correction_analytes(self, analytes, scope: List[str]) -> List[dict]:
        if not isinstance(analytes, list):
            raise _Refusal(
                "INVALID_ANALYTES",
                "analytes must be a JSON array of objects with code and value.",
                "analytes",
            )
        values: Dict[str, Numeric] = {}
        for item in analytes:
            if not isinstance(item, dict):
                raise _Refusal(
                    "INVALID_ANALYTES",
                    "each analyte entry must be an object with code and numeric value; got %r." % (item,),
                    "analytes",
                )
            code = validate_analyte_code(item.get("code"), "analytes")
            if "value" not in item:
                raise _Refusal(
                    "INVALID_VALUE",
                    "analyte %s needs a numeric value." % code,
                    "analytes",
                )
            checked = validate_analyte_value(code, item.get("value"), "analytes")
            if code in values:
                raise _Refusal(
                    "DUPLICATE_ANALYTE",
                    "analyte %s appears more than once; supply each code once." % code,
                    "analytes",
                )
            for key in ("unit", "method"):
                if key in item and item[key] is not None and item[key] != (
                    ANALYTE_UNIT[code] if key == "unit" else ANALYTE_METHOD[code]
                ):
                    raise _Refusal(
                        "DERIVED_FIELD_IMMUTABLE",
                        "%s is derived from the analyte code and cannot be overridden; %s must be %s."
                        % (key, code, ANALYTE_UNIT[code] if key == "unit" else ANALYTE_METHOD[code]),
                        "analytes",
                    )
            values[code] = checked
        missing = [code for code in scope if code not in values]
        extra = [code for code in values if code not in scope]
        if missing or extra:
            raise _Refusal(
                "ANALYTE_SCOPE_MISMATCH",
                "the revision must cover exactly %s; missing %s, unexpected %s."
                % (", ".join(scope), ", ".join(missing) or "none", ", ".join(extra) or "none"),
                "analytes",
            )
        return [
            {
                "code": code,
                "value": values[code],
                "unit": ANALYTE_UNIT[code],
                "method": ANALYTE_METHOD[code],
            }
            for code in scope
        ]

    # ---------------- handoff: export lab results ----------------
    @tool
    def export_lab_result(
        self,
        draft_id: str,
        reported_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Export a prepared draft as the next lab_result wire version to Keuka Crush House.

        Args:
            draft_id: Local DRAFT record to export, from list_result_drafts.
            reported_at: Optional export instant; defaults to the current time and must be at or after
                completed_at and at or before the current time.

        Returns:
            The exported wire lab_result: result_id, result_version, previous_version, status,
            sample_order_id, lot_id, completed_at, reported_at and analytes. A later change needs
            prepare_result_correction or prepare_result_void followed by this tool.
        """
        return self._safe(self._export_lab_result, draft_id, reported_at)

    def _export_lab_result(self, draft_id, reported_at) -> dict:
        did = require_text(draft_id, "draft_id")
        candidate = self.config.model_dump()
        draft = candidate["result_drafts"].get(did)
        if draft is None:
            raise _Refusal(
                "DRAFT_NOT_FOUND",
                "draft %r does not exist; use list_result_drafts to discover draft IDs." % did,
                "draft_id",
            )
        if draft["status"] != "DRAFT":
            raise _Refusal(
                "DRAFT_ALREADY_EXPORTED",
                "draft %s is already exported as result %s v%s; an exported draft cannot be re-exported. "
                "Prepare a correction or void for a later version."
                % (did, draft["result_id"], draft["exported_result_version"]),
                "draft_id",
            )
        if reported_at is None:
            reported = self.config.current_time
        else:
            reported = require_text(reported_at, "reported_at")
        reported_instant = parse_instant(reported, "reported_at")
        completed_instant = parse_instant(draft["completed_at"], "completed_at")
        now = self._now()
        if completed_instant > now:
            raise _Refusal(
                "FUTURE_COMPLETION",
                "completed_at %s is after the current time %s." % (draft["completed_at"], self.config.current_time),
                "completed_at",
            )
        if reported_instant < completed_instant:
            raise _Refusal(
                "REPORTED_BEFORE_COMPLETION",
                "reported_at %s is before completed_at %s." % (reported, draft["completed_at"]),
                "reported_at",
            )
        if reported_instant > now:
            raise _Refusal(
                "FUTURE_REPORT",
                "reported_at %s is after the current time %s; report when the version is issued."
                % (reported, self.config.current_time),
                "reported_at",
            )
        rid = draft["result_id"]
        versions = sorted(
            [r for r in candidate["lab_results"].values() if r["result_id"] == rid],
            key=lambda r: r["result_version"],
        )
        if draft["kind"] == "FINAL":
            if versions:
                raise _Refusal(
                    "RESULT_VERSION_EXISTS",
                    "result %s already has %s exported version(s); a FINAL can only be version 1. Prepare "
                    "a correction or void instead." % (rid, len(versions)),
                    "result_id",
                )
            accession = candidate["accessions"].get(draft["accession_id"] or "")
            if accession is None:
                raise _Refusal(
                    "ACCESSION_NOT_FOUND",
                    "accession %r linked to draft %s does not exist."
                    % (draft["accession_id"], did),
                    "accession_id",
                )
            if accession["status"] != "ACCEPTED":
                raise _Refusal(
                    "ACCESSION_NOT_ACCEPTED",
                    "accession %s is %s; a FINAL result requires an ACCEPTED accession."
                    % (accession["accession_id"], accession["status"]),
                    "accession_id",
                )
            current_order = self._current_order(candidate, draft["sample_order_id"])
            if current_order is None:
                raise _Refusal(
                    "ORDER_NOT_FOUND",
                    "sample order %s has no received version." % draft["sample_order_id"],
                    "sample_order_id",
                )
            if current_order["status"] == "CANCELLED":
                raise _Refusal(
                    "ORDER_CANCELLED",
                    "sample order %s v%s is CANCELLED; a new FINAL result cannot be exported."
                    % (draft["sample_order_id"], current_order["order_version"]),
                    "sample_order_id",
                )
            if current_order["lot_id"] != draft["lot_id"]:
                raise _Refusal(
                    "LOT_MISMATCH",
                    "draft %s cites lot_id %s but sample order %s v%s cites lot_id %s."
                    % (
                        did,
                        draft["lot_id"],
                        draft["sample_order_id"],
                        current_order["order_version"],
                        current_order["lot_id"],
                    ),
                    "lot_id",
                )
            draft_codes = [a["code"] for a in draft["analytes"]]
            if draft_codes != list(current_order["analytes"]):
                raise _Refusal(
                    "ANALYTE_SCOPE_MISMATCH",
                    "sample order %s v%s orders %s but draft %s stages %s; call update_result_draft or "
                    "discard and re-create it."
                    % (
                        draft["sample_order_id"],
                        current_order["order_version"],
                        ", ".join(current_order["analytes"]),
                        did,
                        ", ".join(draft_codes),
                    ),
                    "analytes",
                )
            active = self._active_measurements(candidate, accession["accession_id"])
            for analyte in draft["analytes"]:
                measurement = active.get(analyte["code"])
                if measurement is None:
                    raise _Refusal(
                        "DRAFT_STALE",
                        "draft %s stages %s but no ACTIVE measurement exists on accession %s; re-record "
                        "and call update_result_draft."
                        % (did, analyte["code"], accession["accession_id"]),
                        "draft_id",
                    )
                if (
                    measurement["value"] != analyte["value"]
                    or measurement["unit"] != analyte["unit"]
                    or measurement["method"] != analyte["method"]
                ):
                    raise _Refusal(
                        "DRAFT_STALE",
                        "draft %s stages %s = %r but the ACTIVE measurement is %r; call update_result_draft."
                        % (did, analyte["code"], analyte["value"], measurement["value"]),
                        "draft_id",
                    )
                measured_instant = parse_instant(measurement["measured_at"], "measured_at")
                if completed_instant < measured_instant:
                    raise _Refusal(
                        "COMPLETION_BEFORE_MEASUREMENT",
                        "completed_at %s is before the %s measurement at %s."
                        % (draft["completed_at"], analyte["code"], measurement["measured_at"]),
                        "completed_at",
                    )
            result_version = 1
            previous_version = None
            wire_status = "FINAL"
        else:
            current_result = self._current_result(candidate, rid)
            if current_result is None:
                raise _Refusal(
                    "RESULT_NOT_FOUND",
                    "result %r has no exported version to supersede." % rid,
                    "result_id",
                )
            if current_result["status"] == "VOID":
                raise _Refusal(
                    "RESULT_TERMINAL",
                    "result %s v%s is VOID, which is terminal; no later version is permitted."
                    % (rid, current_result["result_version"]),
                    "result_id",
                )
            if draft["base_result_version"] != current_result["result_version"]:
                raise _Refusal(
                    "STALE_BASE_VERSION",
                    "draft %s supersedes version %s but the current result %s is version %s; discard it "
                    "and re-prepare."
                    % (
                        did,
                        draft["base_result_version"],
                        rid,
                        current_result["result_version"],
                    ),
                    "draft_id",
                )
            if draft["kind"] == "VOID":
                if (
                    draft["completed_at"] != current_result["completed_at"]
                    or draft["analytes"] != current_result["analytes"]
                ):
                    raise _Refusal(
                        "VOID_MISMATCH",
                        "a VOID version must repeat result %s v%s values, units, methods and completed_at "
                        "exactly; discard the draft and re-prepare."
                        % (rid, current_result["result_version"]),
                        "draft_id",
                    )
                wire_status = "VOID"
            else:
                scope = self._applicable_scope(candidate, current_result)
                draft_codes = [a["code"] for a in draft["analytes"]]
                if draft_codes != scope:
                    raise _Refusal(
                        "ANALYTE_SCOPE_MISMATCH",
                        "the revision must cover exactly %s but draft %s stages %s; discard it and "
                        "re-prepare." % (", ".join(scope), did, ", ".join(draft_codes)),
                        "analytes",
                    )
                if draft["completed_at"] != current_result["completed_at"]:
                    raise _Refusal(
                        "COMPLETION_CHANGED",
                        "a CORRECTED version preserves completed_at %s; got %s. Void the result and issue a "
                        "new result_id to change the completion time."
                        % (current_result["completed_at"], draft["completed_at"]),
                        "completed_at",
                    )
                wire_status = "CORRECTED"
            result_version = current_result["result_version"] + 1
            previous_version = current_result["result_version"]

        payload = {
            "result_id": rid,
            "result_version": result_version,
            "previous_version": previous_version,
            "status": wire_status,
            "sample_order_id": draft["sample_order_id"],
            "lot_id": draft["lot_id"],
            "completed_at": draft["completed_at"],
            "reported_at": reported,
            "analytes": [dict(a) for a in draft["analytes"]],
        }
        key = result_key(rid, result_version)
        candidate["lab_results"][key] = payload
        draft["status"] = "EXPORTED"
        draft["exported_result_version"] = result_version
        self._install(candidate)
        return result_wire(self.config.lab_results[key])

    # ---------------- read: results, accessions, measurements, drafts ----------------
    @tool
    def list_lab_results(
        self,
        result_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported lab_result versions, including FINAL, CORRECTED and VOID.

        Args:
            result_id: Optional exact result ID filter.
            sample_order_id: Optional exact sample-order ID filter.
            lot_id: Optional exact lot ID filter.
            current_only: When true, return only the highest result_version per result_id.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items with the exact lab_result wire fields ordered by result_id then result_version,
            plus total, limit and offset for paging. Draft and accession detail is never exposed.
        """
        return self._safe(
            self._list_lab_results,
            result_id,
            sample_order_id,
            lot_id,
            current_only,
            limit,
            offset,
        )

    def _list_lab_results(
        self, result_id, sample_order_id, lot_id, current_only, limit, offset
    ) -> dict:
        rows = list(self.config.lab_results.values())
        if result_id is not None:
            rid = require_text(result_id, "result_id")
            rows = [r for r in rows if r.result_id == rid]
        if sample_order_id is not None:
            sid = require_text(sample_order_id, "sample_order_id")
            rows = [r for r in rows if r.sample_order_id == sid]
        if lot_id is not None:
            lot = require_text(lot_id, "lot_id")
            rows = [r for r in rows if r.lot_id == lot]
        current_flag = require_bool(current_only, "current_only")
        rows.sort(key=lambda r: (r.result_id, r.result_version))
        if current_flag:
            latest: Dict[str, LabResult] = {}
            for row in rows:
                latest[row.result_id] = row
            rows = [latest[rid] for rid in sorted(latest)]
        return paginate([result_wire(r) for r in rows], limit, offset)

    @tool
    def list_accessions(
        self,
        sample_order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        status: Optional[Literal["ACCEPTED", "REJECTED", "VOIDED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local sample accessions with receipt condition and acceptance status.

        Args:
            sample_order_id: Optional exact sample-order ID filter.
            order_version: Optional exact accessioned order version filter.
            status: Optional ACCEPTED, REJECTED or VOIDED status filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items with accession_id, copied lot_id, ticket_id, sample_type, collected_at,
            received_at, condition, condition_note and status, plus total, limit and offset.
            ACCEPTED accessions feed record_measurement.
        """
        return self._safe(
            self._list_accessions, sample_order_id, order_version, status, limit, offset
        )

    def _list_accessions(self, sample_order_id, order_version, status, limit, offset) -> dict:
        rows = list(self.config.accessions.values())
        if sample_order_id is not None:
            sid = require_text(sample_order_id, "sample_order_id")
            rows = [r for r in rows if r.sample_order_id == sid]
        if order_version is not None:
            version = require_int(order_version, "order_version")
            rows = [r for r in rows if r.order_version == version]
        if status is not None:
            if status not in ("ACCEPTED", "REJECTED", "VOIDED"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "status %r is not accepted; use ACCEPTED, REJECTED or VOIDED." % (status,),
                    "status",
                )
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: r.accession_id)
        return paginate([accession_wire(r) for r in rows], limit, offset)

    @tool
    def list_measurements(
        self,
        accession_id: str,
        analyte_code: Optional[Literal["BRIX", "TA", "PH", "YAN"]] = None,
        status: Optional[Literal["ACTIVE", "VOIDED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the bench measurements of one accession, active and voided alike.

        Args:
            accession_id: Accession whose measurements are requested, from list_accessions.
            analyte_code: Optional BRIX, TA, PH or YAN filter.
            status: Optional ACTIVE or VOIDED filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items with measurement_id, accession_id, analyte_code, value, derived unit and method,
            measured_at, determination_count and status, plus total, limit and offset.
        """
        return self._safe(
            self._list_measurements, accession_id, analyte_code, status, limit, offset
        )

    def _list_measurements(self, accession_id, analyte_code, status, limit, offset) -> dict:
        aid = require_text(accession_id, "accession_id")
        if aid not in self.config.accessions:
            raise _Refusal(
                "ACCESSION_NOT_FOUND",
                "accession %r does not exist; use list_accessions to discover accession IDs." % aid,
                "accession_id",
            )
        rows = [r for r in self.config.measurements.values() if r.accession_id == aid]
        if analyte_code is not None:
            code = validate_analyte_code(analyte_code)
            rows = [r for r in rows if r.analyte_code == code]
        if status is not None:
            if status not in ("ACTIVE", "VOIDED"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "status %r is not accepted; use ACTIVE or VOIDED." % (status,),
                    "status",
                )
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: r.measurement_id)
        return paginate([measurement_wire(r) for r in rows], limit, offset)

    @tool
    def list_result_drafts(
        self,
        result_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        status: Optional[Literal["DRAFT", "EXPORTED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local result drafts, both unsent and exported, with their staged wire content.

        Args:
            result_id: Optional exact result ID filter.
            accession_id: Optional exact accession ID filter.
            status: Optional DRAFT or EXPORTED status filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items with draft_id, kind, result_id, base_result_version, copied sample_order_id and
            lot_id, completed_at, staged analytes, status and exported_result_version, plus total,
            limit and offset.
        """
        return self._safe(
            self._list_result_drafts, result_id, accession_id, status, limit, offset
        )

    def _list_result_drafts(self, result_id, accession_id, status, limit, offset) -> dict:
        rows = list(self.config.result_drafts.values())
        if result_id is not None:
            rid = require_text(result_id, "result_id")
            rows = [r for r in rows if r.result_id == rid]
        if accession_id is not None:
            aid = require_text(accession_id, "accession_id")
            rows = [r for r in rows if r.accession_id == aid]
        if status is not None:
            if status not in ("DRAFT", "EXPORTED"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "status %r is not accepted; use DRAFT or EXPORTED." % (status,),
                    "status",
                )
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: r.draft_id)
        return paginate([draft_wire(r) for r in rows], limit, offset)


DATABASE_SCHEMA = [
    ResultAnalyte,
    ReceivedSampleOrder,
    SampleAccession,
    Measurement,
    ResultDraft,
    LabResult,
    MainModel,
]

TOOL_CLASS = FingerLakesWineLab
