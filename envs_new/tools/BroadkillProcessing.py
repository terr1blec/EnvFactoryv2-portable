import math
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool


CondemnationCode = Literal[
    "SEPTICEMIA",
    "TOXEMIA",
    "AIRSACCULITIS",
    "TUMOR",
    "BRUISING",
    "CACHEXIA",
    "ASCITES",
    "CELLULITIS",
    "SYNOVITIS",
    "CONTAMINATION",
]
ConfirmationStatus = Literal["DELIVERED", "CORRECTED", "VOID"]
LotStatus = Literal[
    "OPEN",
    "PRESENTED",
    "PASSED",
    "RETAINED",
    "CONDEMNED",
    "RESULTED",
    "VOID",
]
PresentationStatus = Literal["PRESENTED", "WITHDRAWN"]
DispositionStatus = Literal["PASS", "RETAIN", "CONDEMN", "VOID"]
InspectionResult = Literal["PASS", "RETAIN", "CONDEMN"]
ProcessingStatus = Literal["FINAL", "CORRECTED", "VOID"]

_CONDENMATION_REASON_DATA: List[Tuple[CondemnationCode, str]] = [
    ("SEPTICEMIA", "Septicemia"),
    ("TOXEMIA", "Toxemia"),
    ("AIRSACCULITIS", "Air sacculitis"),
    ("TUMOR", "Tumor"),
    ("BRUISING", "Bruising"),
    ("CACHEXIA", "Cachexia"),
    ("ASCITES", "Ascites"),
    ("CELLULITIS", "Cellulitis"),
    ("SYNOVITIS", "Synovitis"),
    ("CONTAMINATION", "Contamination"),
]
_REASON_CODES: List[str] = [item[0] for item in _CONDENMATION_REASON_DATA]
_REASON_ORDER: Dict[str, int] = {
    code: index for index, (code, _label) in enumerate(_CONDENMATION_REASON_DATA)
}

_DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
_EASTERN = ZoneInfo("America/New_York")


class _BaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeliveryConfirmation(_BaseModel):
    confirmation_id: str
    confirmation_version: int = Field(ge=1)
    status: ConfirmationStatus
    supersedes_version: Optional[int]
    replaces_confirmation_id: Optional[str]
    void_reason: Optional[str]
    request_id: str
    request_version: int = Field(ge=1)
    flock_id: str
    grower_id: str
    plant_establishment: str
    catch_date: str = Field(pattern=_DATE_PATTERN)
    birds_loaded: int = Field(ge=0)
    birds_delivered: int = Field(ge=0)
    doa_count: int = Field(ge=0)
    live_weight_lb: float = Field(gt=0)
    scale_ticket_number: str
    trailer_id: str
    seal_number: str
    arrived_at: str
    issued_at: str


class KillLot(_BaseModel):
    lot_id: str
    basis_confirmation_id: str
    basis_confirmation_version: int = Field(ge=1)
    flock_id: str
    grower_id: str
    establishment_number: str
    birds_received: int = Field(ge=0)
    live_weight_lb: float = Field(gt=0)
    feed_withdrawal_clear_date: Optional[str] = Field(default=None, pattern=_DATE_PATTERN)
    status: LotStatus
    void_reason: Optional[str] = None
    current_request_id: Optional[str] = None
    current_request_version: Optional[int] = Field(default=None, ge=1)
    processing_result_stale: bool = False


class InspectionPresentation(_BaseModel):
    request_id: str
    request_version: int = Field(ge=1)
    status: PresentationStatus
    supersedes_version: Optional[int]
    lot_id: str
    flock_id: str
    grower_id: str
    establishment_number: str
    basis_confirmation_id: str
    basis_confirmation_version: int = Field(ge=1)
    presentation_date: str = Field(pattern=_DATE_PATTERN)
    kill_started_at: str
    birds_presented: int = Field(gt=0)
    live_weight_lb: float = Field(gt=0)
    feed_withdrawal_clear_date: Optional[str] = Field(default=None, pattern=_DATE_PATTERN)
    flock_health_note: str
    issued_at: str


class InspectionDisposition(_BaseModel):
    disposition_id: str
    disposition_version: int = Field(ge=1)
    status: DispositionStatus
    supersedes_version: Optional[int]
    replaces_disposition_id: Optional[str]
    void_reason: Optional[str]
    request_id: str
    request_version: int = Field(ge=1)
    lot_id: str
    establishment_number: str
    antemortem_result: InspectionResult
    postmortem_result: InspectionResult
    condemned_count: int = Field(ge=0)
    condemnation_reason_code: Optional[CondemnationCode]
    inspection_record_number: str
    inspector_id: str
    inspection_date: str = Field(pattern=_DATE_PATTERN)
    disposition_time: str
    issued_at: str


class ProcessingResult(_BaseModel):
    result_id: str
    result_version: int = Field(ge=1)
    status: ProcessingStatus
    supersedes_version: Optional[int]
    lot_id: str
    flock_id: str
    grower_id: str
    processing_date: str = Field(pattern=_DATE_PATTERN)
    kill_started_at: str
    birds_processed: int = Field(gt=0)
    live_weight_lb: float = Field(gt=0)
    carcass_weight_lb: float = Field(gt=0)
    condemnation_count: int = Field(ge=0)
    condemnation_reason_code: Optional[CondemnationCode]
    yield_pct: float = Field(ge=0, le=100)
    disposition_id: str
    disposition_version: int = Field(ge=1)
    issued_at: str


class EstablishmentReference(_BaseModel):
    establishment_number: str
    name: str
    complex_id: str
    time_zone: str


class FlockReference(_BaseModel):
    flock_id: str
    grower_id: str
    grower_name: str
    house_ids: List[str]
    breed_code: str
    complex_id: str


class MillReference(_BaseModel):
    mill_id: str
    name: str
    complex_id: str


class CondemnationReason(_BaseModel):
    code: CondemnationCode
    label: str


def _default_establishments() -> Dict[str, EstablishmentReference]:
    return {
        "P-0142": EstablishmentReference(
            establishment_number="P-0142",
            name="Broadkill Processing",
            complex_id="NTK-04",
            time_zone="America/New_York",
        )
    }


def _default_flocks() -> Dict[str, FlockReference]:
    return {
        "FLK-2026-0142": FlockReference(
            flock_id="FLK-2026-0142",
            grower_id="GROWER-0142",
            grower_name="Willow Bend Farm",
            house_ids=["HOUSE-1", "HOUSE-2", "HOUSE-3", "HOUSE-4"],
            breed_code="ROSS-708",
            complex_id="NTK-04",
        )
    }


def _default_mills() -> Dict[str, MillReference]:
    return {
        "MILL-DE-04": MillReference(
            mill_id="MILL-DE-04",
            name="Broad Creek Feed Mill",
            complex_id="NTK-04",
        )
    }


def _default_condemnation_reasons() -> Dict[str, CondemnationReason]:
    return {
        code: CondemnationReason(code=code, label=label)
        for code, label in _CONDENMATION_REASON_DATA
    }


class MainModel(_BaseModel):
    current_time: str = Field(default="2026-09-07T13:00:00+00:00", min_length=1)
    establishments: Dict[str, EstablishmentReference] = Field(
        default_factory=_default_establishments
    )
    flocks: Dict[str, FlockReference] = Field(default_factory=_default_flocks)
    mills: Dict[str, MillReference] = Field(default_factory=_default_mills)
    condemnation_reasons: Dict[str, CondemnationReason] = Field(
        default_factory=_default_condemnation_reasons
    )
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict
    )
    kill_lots: Dict[str, KillLot] = Field(default_factory=dict)
    inspection_presentations: Dict[str, InspectionPresentation] = Field(
        default_factory=dict
    )
    inspection_dispositions: Dict[str, InspectionDisposition] = Field(
        default_factory=dict
    )
    processing_results: Dict[str, ProcessingResult] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    DeliveryConfirmation,
    KillLot,
    InspectionPresentation,
    InspectionDisposition,
    ProcessingResult,
    EstablishmentReference,
    FlockReference,
    MillReference,
    CondemnationReason,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/establishments",
        "/flocks",
        "/mills",
        "/condemnation_reasons",
    ],
    "advance": [
        "/delivery_confirmations",
        "/inspection_dispositions",
    ],
    "protected": [
        "/current_time",
        "/delivery_confirmations/*/confirmation_id",
        "/establishments/*/establishment_number",
        "/flocks/*/flock_id",
        "/mills/*/mill_id",
        "/condemnation_reasons/*/code",
        "/kill_lots/*/lot_id",
        "/inspection_presentations/*/request_id",
        "/inspection_dispositions/*/disposition_id",
        "/processing_results/*/result_id",
    ],
    "collections": {
        "/kill_lots": {"key": "lot_id"},
        "/establishments": {"key": "establishment_number"},
        "/flocks": {"key": "flock_id"},
        "/mills": {"key": "mill_id"},
        "/condemnation_reasons": {"key": "code"},
    },
}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_nonempty_str(value) -> bool:
    return isinstance(value, str) and value != ""


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str):
        return None
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_instant(value) -> Optional[datetime]:
    if not isinstance(value, str) or value == "":
        return None
    text = value
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _eastern_date_of_instant(value: str) -> Optional[str]:
    parsed = _parse_instant(value)
    if parsed is None:
        return None
    return parsed.astimezone(_EASTERN).date().isoformat()


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))


def _greater(left: float, right: float) -> bool:
    return _decimal(left) > _decimal(right)


def _yield_pct(carcass_weight_lb: float, live_weight_lb: float) -> float:
    value = (
        _decimal(carcass_weight_lb)
        / _decimal(live_weight_lb)
        * Decimal("100")
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(value)


def _version_key(record_id: str, version: int) -> str:
    return f"{record_id}#v{version}"


def _error(code: str, message: str, field: Optional[str] = None):
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _find_dc(
    cfg: MainModel, confirmation_id: str, confirmation_version: int
) -> Optional[DeliveryConfirmation]:
    for record in cfg.delivery_confirmations.values():
        if (
            record.confirmation_id == confirmation_id
            and record.confirmation_version == confirmation_version
        ):
            return record
    return None


def _dc_records(cfg: MainModel, confirmation_id: str) -> List[DeliveryConfirmation]:
    records = [
        record
        for record in cfg.delivery_confirmations.values()
        if record.confirmation_id == confirmation_id
    ]
    records.sort(key=lambda record: record.confirmation_version)
    return records


def _current_dc(
    cfg: MainModel, confirmation_id: str
) -> Optional[DeliveryConfirmation]:
    records = _dc_records(cfg, confirmation_id)
    if not records:
        return None
    top = records[-1]
    if top.status == "VOID":
        return None
    return top


def _find_presentation(
    cfg: MainModel, request_id: str, request_version: int
) -> Optional[InspectionPresentation]:
    for record in cfg.inspection_presentations.values():
        if (
            record.request_id == request_id
            and record.request_version == request_version
        ):
            return record
    return None


def _presentation_records(
    cfg: MainModel, request_id: str
) -> List[InspectionPresentation]:
    records = [
        record
        for record in cfg.inspection_presentations.values()
        if record.request_id == request_id
    ]
    records.sort(key=lambda record: record.request_version)
    return records


def _current_presentation(
    cfg: MainModel, request_id: str
) -> Optional[InspectionPresentation]:
    records = _presentation_records(cfg, request_id)
    if not records:
        return None
    top = records[-1]
    if top.status == "WITHDRAWN":
        return None
    return top


def _find_disposition(
    cfg: MainModel, disposition_id: str, disposition_version: int
) -> Optional[InspectionDisposition]:
    for record in cfg.inspection_dispositions.values():
        if (
            record.disposition_id == disposition_id
            and record.disposition_version == disposition_version
        ):
            return record
    return None


def _disposition_records_for_id(
    cfg: MainModel, disposition_id: str
) -> List[InspectionDisposition]:
    records = [
        record
        for record in cfg.inspection_dispositions.values()
        if record.disposition_id == disposition_id
    ]
    records.sort(key=lambda record: record.disposition_version)
    return records


def _live_dispositions_for_request(
    cfg: MainModel, request_id: str, request_version: int
) -> List[InspectionDisposition]:
    """Return the non-retired top version of every disposition_id naming a presentation."""
    by_id: Dict[str, List[InspectionDisposition]] = {}
    for record in cfg.inspection_dispositions.values():
        if (
            record.request_id == request_id
            and record.request_version == request_version
        ):
            by_id.setdefault(record.disposition_id, []).append(record)
    live: List[InspectionDisposition] = []
    for disposition_id in sorted(by_id.keys()):
        records = by_id[disposition_id]
        records.sort(key=lambda record: record.disposition_version)
        top = records[-1]
        if top.status != "VOID":
            live.append(top)
    return live


def _current_disposition_for_request(
    cfg: MainModel, request_id: str, request_version: int
) -> Optional[InspectionDisposition]:
    candidates = _live_dispositions_for_request(cfg, request_id, request_version)
    if len(candidates) == 1:
        return candidates[0]
    return None


def _find_result(
    cfg: MainModel, result_id: str, result_version: int
) -> Optional[ProcessingResult]:
    for record in cfg.processing_results.values():
        if record.result_id == result_id and record.result_version == result_version:
            return record
    return None


def _result_records(cfg: MainModel, result_id: str) -> List[ProcessingResult]:
    records = [
        record
        for record in cfg.processing_results.values()
        if record.result_id == result_id
    ]
    records.sort(key=lambda record: record.result_version)
    return records


def _current_result_for_id(
    cfg: MainModel, result_id: str
) -> Optional[ProcessingResult]:
    records = _result_records(cfg, result_id)
    if not records:
        return None
    top = records[-1]
    if top.status == "VOID":
        return None
    return top


def _current_results_for_lot(cfg: MainModel, lot_id: str) -> List[ProcessingResult]:
    result_ids: List[str] = []
    for record in cfg.processing_results.values():
        if record.lot_id == lot_id and record.result_id not in result_ids:
            result_ids.append(record.result_id)
    current: List[ProcessingResult] = []
    for result_id in sorted(result_ids):
        record = _current_result_for_id(cfg, result_id)
        if record is not None and record.lot_id == lot_id:
            current.append(record)
    return current


def _all_taken_ids(cfg: MainModel) -> List[str]:
    ids: List[str] = []
    ids.extend(cfg.establishments.keys())
    ids.extend(cfg.flocks.keys())
    ids.extend(cfg.mills.keys())
    ids.extend(cfg.condemnation_reasons.keys())
    ids.extend(cfg.delivery_confirmations.keys())
    ids.extend(cfg.kill_lots.keys())
    ids.extend(cfg.inspection_presentations.keys())
    ids.extend(cfg.inspection_dispositions.keys())
    ids.extend(cfg.processing_results.keys())
    for record in cfg.delivery_confirmations.values():
        ids.append(record.confirmation_id)
        ids.append(record.request_id)
    for record in cfg.kill_lots.values():
        ids.append(record.lot_id)
    for record in cfg.inspection_presentations.values():
        ids.append(record.request_id)
        ids.append(record.lot_id)
    for record in cfg.inspection_dispositions.values():
        ids.append(record.disposition_id)
        ids.append(record.request_id)
        ids.append(record.lot_id)
    for record in cfg.processing_results.values():
        ids.append(record.result_id)
        ids.append(record.lot_id)
        ids.append(record.disposition_id)
    return ids


def _next_numbered_id(cfg: MainModel, prefix: str) -> str:
    used = _all_taken_ids(cfg)
    numbers: List[int] = []
    for value in used:
        if value.startswith(prefix):
            suffix = value[len(prefix) :]
            if suffix.isdigit():
                numbers.append(int(suffix))
    number = max(numbers, default=0) + 1
    candidate = f"{prefix}{number:02d}"
    while candidate in used:
        number += 1
        candidate = f"{prefix}{number:02d}"
    return candidate


def _dc_wire(record: DeliveryConfirmation):
    return {
        "confirmation_id": record.confirmation_id,
        "confirmation_version": record.confirmation_version,
        "status": record.status,
        "supersedes_version": record.supersedes_version,
        "replaces_confirmation_id": record.replaces_confirmation_id,
        "void_reason": record.void_reason,
        "request_id": record.request_id,
        "request_version": record.request_version,
        "flock_id": record.flock_id,
        "grower_id": record.grower_id,
        "plant_establishment": record.plant_establishment,
        "catch_date": record.catch_date,
        "birds_loaded": record.birds_loaded,
        "birds_delivered": record.birds_delivered,
        "doa_count": record.doa_count,
        "live_weight_lb": record.live_weight_lb,
        "scale_ticket_number": record.scale_ticket_number,
        "trailer_id": record.trailer_id,
        "seal_number": record.seal_number,
        "arrived_at": record.arrived_at,
        "issued_at": record.issued_at,
    }


def _lot_wire(record: KillLot):
    return {
        "lot_id": record.lot_id,
        "basis_confirmation_id": record.basis_confirmation_id,
        "basis_confirmation_version": record.basis_confirmation_version,
        "flock_id": record.flock_id,
        "grower_id": record.grower_id,
        "establishment_number": record.establishment_number,
        "birds_received": record.birds_received,
        "live_weight_lb": record.live_weight_lb,
        "feed_withdrawal_clear_date": record.feed_withdrawal_clear_date,
        "status": record.status,
        "void_reason": record.void_reason,
        "current_request_id": record.current_request_id,
        "current_request_version": record.current_request_version,
        "processing_result_stale": record.processing_result_stale,
    }


def _presentation_wire(record: InspectionPresentation):
    return {
        "request_id": record.request_id,
        "request_version": record.request_version,
        "status": record.status,
        "supersedes_version": record.supersedes_version,
        "lot_id": record.lot_id,
        "flock_id": record.flock_id,
        "grower_id": record.grower_id,
        "establishment_number": record.establishment_number,
        "basis_confirmation_id": record.basis_confirmation_id,
        "basis_confirmation_version": record.basis_confirmation_version,
        "presentation_date": record.presentation_date,
        "kill_started_at": record.kill_started_at,
        "birds_presented": record.birds_presented,
        "live_weight_lb": record.live_weight_lb,
        "feed_withdrawal_clear_date": record.feed_withdrawal_clear_date,
        "flock_health_note": record.flock_health_note,
        "issued_at": record.issued_at,
    }


def _disposition_wire(record: InspectionDisposition):
    return {
        "disposition_id": record.disposition_id,
        "disposition_version": record.disposition_version,
        "status": record.status,
        "supersedes_version": record.supersedes_version,
        "replaces_disposition_id": record.replaces_disposition_id,
        "void_reason": record.void_reason,
        "request_id": record.request_id,
        "request_version": record.request_version,
        "lot_id": record.lot_id,
        "establishment_number": record.establishment_number,
        "antemortem_result": record.antemortem_result,
        "postmortem_result": record.postmortem_result,
        "condemned_count": record.condemned_count,
        "condemnation_reason_code": record.condemnation_reason_code,
        "inspection_record_number": record.inspection_record_number,
        "inspector_id": record.inspector_id,
        "inspection_date": record.inspection_date,
        "disposition_time": record.disposition_time,
        "issued_at": record.issued_at,
    }


def _result_wire(record: ProcessingResult):
    return {
        "result_id": record.result_id,
        "result_version": record.result_version,
        "status": record.status,
        "supersedes_version": record.supersedes_version,
        "lot_id": record.lot_id,
        "flock_id": record.flock_id,
        "grower_id": record.grower_id,
        "processing_date": record.processing_date,
        "kill_started_at": record.kill_started_at,
        "birds_processed": record.birds_processed,
        "live_weight_lb": record.live_weight_lb,
        "carcass_weight_lb": record.carcass_weight_lb,
        "condemnation_count": record.condemnation_count,
        "condemnation_reason_code": record.condemnation_reason_code,
        "yield_pct": record.yield_pct,
        "disposition_id": record.disposition_id,
        "disposition_version": record.disposition_version,
        "issued_at": record.issued_at,
    }


def _now_dt(cfg: MainModel) -> Optional[datetime]:
    return _parse_instant(cfg.current_time)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    if mode not in ("seed", "advance"):
        raise ValueError("Authoring mode must be 'seed' or 'advance'.")

    try:
        after_cfg = MainModel(**after)
    except Exception as exc:
        raise ValueError(f"State after authoring does not load: {exc}") from exc

    if mode == "advance":
        try:
            before_cfg = MainModel(**before)
        except Exception as exc:
            raise ValueError(f"State before authoring does not load: {exc}") from exc
        before_dump = before_cfg.model_dump()
        after_dump = after_cfg.model_dump()
        for field_name in (
            "establishments",
            "flocks",
            "mills",
            "condemnation_reasons",
            "kill_lots",
            "inspection_presentations",
            "processing_results",
        ):
            if before_dump[field_name] != after_dump[field_name]:
                raise ValueError(
                    "Advance may not change "
                    f"{field_name}; only received delivery confirmations and "
                    "inspection dispositions may be authored."
                )

    cfg = after_cfg

    for lot_id, lot in sorted(cfg.kill_lots.items()):
        if lot.lot_id != lot_id:
            raise ValueError(
                f"Kill lot key {lot_id} does not match field lot_id {lot.lot_id}."
            )
        if lot.establishment_number not in cfg.establishments:
            raise ValueError(
                f"Kill lot {lot_id} field establishment_number {lot.establishment_number} "
                f"must be one of {sorted(cfg.establishments.keys())}."
            )
        confirmation = _find_dc(
            cfg, lot.basis_confirmation_id, lot.basis_confirmation_version
        )
        if confirmation is None:
            raise ValueError(
                f"Kill lot {lot_id} field basis_confirmation_id/version "
                f"{lot.basis_confirmation_id} v{lot.basis_confirmation_version} "
                "does not name a received delivery confirmation."
            )
        if lot.flock_id != confirmation.flock_id:
            raise ValueError(
                f"Kill lot {lot_id} field flock_id {lot.flock_id} must equal basis "
                f"confirmation flock_id {confirmation.flock_id}."
            )
        if lot.grower_id != confirmation.grower_id:
            raise ValueError(
                f"Kill lot {lot_id} field grower_id {lot.grower_id} must equal basis "
                f"confirmation grower_id {confirmation.grower_id}."
            )
        if lot.birds_received != confirmation.birds_delivered:
            raise ValueError(
                f"Kill lot {lot_id} field birds_received {lot.birds_received} must "
                f"equal basis confirmation birds_delivered "
                f"{confirmation.birds_delivered}."
            )
        if _decimal(lot.live_weight_lb) != _decimal(confirmation.live_weight_lb):
            raise ValueError(
                f"Kill lot {lot_id} field live_weight_lb {lot.live_weight_lb} must "
                f"equal basis confirmation live_weight_lb "
                f"{confirmation.live_weight_lb}."
            )
        if (lot.current_request_id is None) != (
            lot.current_request_version is None
        ):
            raise ValueError(
                f"Kill lot {lot_id} fields current_request_id and "
                "current_request_version must both be null or both be set."
            )
        if lot.current_request_id is not None:
            presentation = _find_presentation(
                cfg, lot.current_request_id, lot.current_request_version
            )
            if presentation is None or presentation.lot_id != lot.lot_id:
                raise ValueError(
                    f"Kill lot {lot_id} field current_request_id/version "
                    f"{lot.current_request_id} v{lot.current_request_version} must "
                    "name a presentation for this lot."
                )
            current = _current_presentation(cfg, lot.current_request_id)
            if (
                current is None
                or current.request_version != lot.current_request_version
            ):
                raise ValueError(
                    f"Kill lot {lot_id} field current_request_version "
                    f"{lot.current_request_version} is not the current PRESENTED "
                    f"version of {lot.current_request_id}."
                )

    for key, presentation in sorted(cfg.inspection_presentations.items()):
        if key != _version_key(presentation.request_id, presentation.request_version):
            raise ValueError(
                f"Presentation key {key} does not match request_id/version "
                f"{presentation.request_id} v{presentation.request_version}."
            )
        lot = cfg.kill_lots.get(presentation.lot_id)
        if lot is None:
            raise ValueError(
                f"Presentation {presentation.request_id} v{presentation.request_version} "
                f"field lot_id {presentation.lot_id} does not name a kill lot."
            )
        if presentation.flock_id != lot.flock_id:
            raise ValueError(
                f"Presentation {presentation.request_id} v"
                f"{presentation.request_version} field flock_id "
                f"{presentation.flock_id} must equal lot flock_id {lot.flock_id}."
            )
        if presentation.grower_id != lot.grower_id:
            raise ValueError(
                f"Presentation {presentation.request_id} v"
                f"{presentation.request_version} field grower_id "
                f"{presentation.grower_id} must equal lot grower_id {lot.grower_id}."
            )
        if presentation.establishment_number != lot.establishment_number:
            raise ValueError(
                f"Presentation {presentation.request_id} v"
                f"{presentation.request_version} field establishment_number "
                f"{presentation.establishment_number} must equal lot "
                f"establishment_number {lot.establishment_number}."
            )
        confirmation = _find_dc(
            cfg,
            presentation.basis_confirmation_id,
            presentation.basis_confirmation_version,
        )
        if confirmation is None:
            raise ValueError(
                f"Presentation {presentation.request_id} v"
                f"{presentation.request_version} field basis_confirmation_id/version "
                f"{presentation.basis_confirmation_id} v"
                f"{presentation.basis_confirmation_version} does not name a received "
                "delivery confirmation."
            )
        if confirmation.flock_id != presentation.flock_id:
            raise ValueError(
                f"Presentation {presentation.request_id} v"
                f"{presentation.request_version} field flock_id "
                f"{presentation.flock_id} must equal basis confirmation flock_id "
                f"{confirmation.flock_id}."
            )
        if confirmation.grower_id != presentation.grower_id:
            raise ValueError(
                f"Presentation {presentation.request_id} v"
                f"{presentation.request_version} field grower_id "
                f"{presentation.grower_id} must equal basis confirmation grower_id "
                f"{confirmation.grower_id}."
            )
        if presentation.supersedes_version is not None:
            if presentation.supersedes_version >= presentation.request_version:
                raise ValueError(
                    f"Presentation {presentation.request_id} v"
                    f"{presentation.request_version} field supersedes_version "
                    f"{presentation.supersedes_version} must be lower than "
                    f"request_version {presentation.request_version}."
                )
            if (
                _find_presentation(
                    cfg, presentation.request_id, presentation.supersedes_version
                )
                is None
            ):
                raise ValueError(
                    f"Presentation {presentation.request_id} v"
                    f"{presentation.request_version} field supersedes_version "
                    f"{presentation.supersedes_version} does not name an existing "
                    "presentation version."
                )

    for key, disposition in sorted(cfg.inspection_dispositions.items()):
        if key != _version_key(
            disposition.disposition_id, disposition.disposition_version
        ):
            raise ValueError(
                f"Disposition key {key} does not match disposition_id/version "
                f"{disposition.disposition_id} v{disposition.disposition_version}."
            )
        presentation = _find_presentation(
            cfg, disposition.request_id, disposition.request_version
        )
        if presentation is None:
            raise ValueError(
                f"Disposition {disposition.disposition_id} v"
                f"{disposition.disposition_version} field request_id/version "
                f"{disposition.request_id} v{disposition.request_version} does not "
                "name a presentation."
            )
        if disposition.lot_id != presentation.lot_id:
            raise ValueError(
                f"Disposition {disposition.disposition_id} v"
                f"{disposition.disposition_version} field lot_id "
                f"{disposition.lot_id} must equal presentation lot_id "
                f"{presentation.lot_id}."
            )
        if disposition.establishment_number != presentation.establishment_number:
            raise ValueError(
                f"Disposition {disposition.disposition_id} v"
                f"{disposition.disposition_version} field establishment_number "
                f"{disposition.establishment_number} must equal presentation "
                f"establishment_number {presentation.establishment_number}."
            )
        if (disposition.condemned_count == 0) != (
            disposition.condemnation_reason_code is None
        ):
            raise ValueError(
                f"Disposition {disposition.disposition_id} v"
                f"{disposition.disposition_version} fields condemned_count and "
                "condemnation_reason_code must be null together when the count is "
                "zero and must both be set when the count is positive."
            )
        if disposition.status == "VOID" and not disposition.void_reason:
            raise ValueError(
                f"Disposition {disposition.disposition_id} v"
                f"{disposition.disposition_version} status VOID requires void_reason."
            )
        if disposition.status != "VOID" and disposition.void_reason is not None:
            raise ValueError(
                f"Disposition {disposition.disposition_id} v"
                f"{disposition.disposition_version} status "
                f"{disposition.status} requires void_reason null."
            )
        if disposition.replaces_disposition_id is not None:
            cited = [
                record
                for record in cfg.inspection_dispositions.values()
                if record.disposition_id == disposition.replaces_disposition_id
                and record.status == "VOID"
                and record.request_id == disposition.request_id
                and record.request_version == disposition.request_version
            ]
            if not cited:
                raise ValueError(
                    f"Disposition {disposition.disposition_id} field "
                    f"replaces_disposition_id {disposition.replaces_disposition_id} "
                    "must name a VOID disposition for the same request_id and "
                    "request_version."
                )

    for key, result in sorted(cfg.processing_results.items()):
        if key != _version_key(result.result_id, result.result_version):
            raise ValueError(
                f"Processing result key {key} does not match result_id/version "
                f"{result.result_id} v{result.result_version}."
            )
        lot = cfg.kill_lots.get(result.lot_id)
        if lot is None:
            raise ValueError(
                f"Processing result {result.result_id} v{result.result_version} "
                f"field lot_id {result.lot_id} does not name a kill lot."
            )
        if result.flock_id != lot.flock_id:
            raise ValueError(
                f"Processing result {result.result_id} v{result.result_version} "
                f"field flock_id {result.flock_id} must equal lot flock_id "
                f"{lot.flock_id}."
            )
        if result.grower_id != lot.grower_id:
            raise ValueError(
                f"Processing result {result.result_id} v{result.result_version} "
                f"field grower_id {result.grower_id} must equal lot grower_id "
                f"{lot.grower_id}."
            )
        disposition = _find_disposition(
            cfg, result.disposition_id, result.disposition_version
        )
        if disposition is None:
            raise ValueError(
                f"Processing result {result.result_id} v{result.result_version} "
                f"field disposition_id/version {result.disposition_id} v"
                f"{result.disposition_version} does not name a received disposition."
            )
        if disposition.lot_id != result.lot_id:
            raise ValueError(
                f"Processing result {result.result_id} v{result.result_version} "
                f"field lot_id {result.lot_id} must equal pinned disposition lot_id "
                f"{disposition.lot_id}."
            )
        if result.status in ("FINAL", "CORRECTED") and disposition.status != "PASS":
            raise ValueError(
                f"Processing result {result.result_id} v{result.result_version} "
                f"status {result.status} requires pinned disposition status PASS, "
                f"not {disposition.status}."
            )
        if result.condemnation_count != disposition.condemned_count:
            raise ValueError(
                f"Processing result {result.result_id} v{result.result_version} "
                f"field condemnation_count {result.condemnation_count} must equal "
                f"pinned disposition condemned_count {disposition.condemned_count}."
            )
        if (
            result.condemnation_reason_code
            != disposition.condemnation_reason_code
        ):
            raise ValueError(
                f"Processing result {result.result_id} v{result.result_version} "
                "field condemnation_reason_code must equal the pinned disposition "
                f"value {disposition.condemnation_reason_code}."
            )
        expected_yield = _yield_pct(
            result.carcass_weight_lb, result.live_weight_lb
        )
        if result.yield_pct != expected_yield:
            raise ValueError(
                f"Processing result {result.result_id} v{result.result_version} "
                f"field yield_pct {result.yield_pct} must equal "
                f"{expected_yield}."
            )
        if result.supersedes_version is not None:
            if result.supersedes_version >= result.result_version:
                raise ValueError(
                    f"Processing result {result.result_id} v{result.result_version} "
                    f"field supersedes_version {result.supersedes_version} must be "
                    f"lower than result_version {result.result_version}."
                )
            if (
                _find_result(cfg, result.result_id, result.supersedes_version)
                is None
            ):
                raise ValueError(
                    f"Processing result {result.result_id} v{result.result_version} "
                    f"field supersedes_version {result.supersedes_version} does not "
                    "name an existing result version."
                )


class BroadkillProcessing:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    @tool
    def import_delivery_confirmation(
        self,
        confirmation_id: str,
        confirmation_version: int,
        status: Literal["DELIVERED", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
        replaces_confirmation_id: Optional[str],
        void_reason: Optional[str],
        request_id: str,
        request_version: int,
        flock_id: str,
        grower_id: str,
        plant_establishment: str,
        catch_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        birds_loaded: int,
        birds_delivered: int,
        doa_count: int,
        live_weight_lb: float,
        scale_ticket_number: str,
        trailer_id: str,
        seal_number: str,
        arrived_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Import a hauler delivery confirmation into the plant console.

        The confirmation becomes custody, live-weight and DOA evidence. The
        exact wire ID and version are preserved; importing an existing ID and
        version is refused without changing state.

        Args:
            confirmation_id: Hauler delivery-confirmation identifier.
            confirmation_version: Positive version within confirmation_id.
            status: DELIVERED, CORRECTED or VOID.
            supersedes_version: Prior corrected version, or null for version 1.
            replaces_confirmation_id: Retired VOID confirmation ID replaced by
                this new ID, or null.
            void_reason: Required non-empty reason for VOID; null otherwise.
            request_id: Live-haul request ID cited by the hauler.
            request_version: Live-haul request version cited by the hauler.
            flock_id: Flock identifier from the hauler.
            grower_id: Grower identifier from the hauler.
            plant_establishment: Plant establishment cited by the hauler.
            catch_date: America/New_York catch date in YYYY-MM-DD form.
            birds_loaded: Live birds loaded at the farm, in head.
            birds_delivered: Live birds delivered at the plant, in head.
            doa_count: Dead-on-arrival count; must equal birds_loaded minus
                birds_delivered.
            live_weight_lb: Plant certified-scale live weight in decimal lb.
            scale_ticket_number: Plant scale-ticket identifier.
            trailer_id: Trailer identifier.
            seal_number: Seal identifier.
            arrived_at: Timezone-aware ISO 8601 arrival instant.
            issued_at: Timezone-aware ISO 8601 issue instant, not after
                current_time and not before arrived_at.

        Returns:
            The stored delivery-confirmation wire object with every received
            field.
        """
        if not _is_nonempty_str(confirmation_id):
            return _error("validation_error", "confirmation_id must be non-empty.", "confirmation_id")
        if not _is_int(confirmation_version) or confirmation_version < 1:
            return _error("validation_error", "confirmation_version must be a positive integer.", "confirmation_version")
        if status not in ("DELIVERED", "CORRECTED", "VOID"):
            return _error("validation_error", "status must be DELIVERED, CORRECTED or VOID.", "status")
        if not _is_int(request_version) or request_version < 1:
            return _error("validation_error", "request_version must be a positive integer.", "request_version")
        if not _is_nonempty_str(request_id):
            return _error("validation_error", "request_id must be non-empty.", "request_id")
        if not _is_nonempty_str(flock_id):
            return _error("validation_error", "flock_id must be non-empty.", "flock_id")
        if not _is_nonempty_str(grower_id):
            return _error("validation_error", "grower_id must be non-empty.", "grower_id")
        if not _is_nonempty_str(plant_establishment):
            return _error("validation_error", "plant_establishment must be non-empty.", "plant_establishment")
        if _parse_date(catch_date) is None:
            return _error("validation_error", "catch_date must be a valid YYYY-MM-DD date.", "catch_date")
        for field_name, value in (
            ("birds_loaded", birds_loaded),
            ("birds_delivered", birds_delivered),
            ("doa_count", doa_count),
        ):
            if not _is_int(value) or value < 0:
                return _error("validation_error", f"{field_name} must be a non-negative integer.", field_name)
        if doa_count != birds_loaded - birds_delivered:
            return _error(
                "validation_error",
                "doa_count must equal birds_loaded minus birds_delivered.",
                "doa_count",
            )
        if not _is_number(live_weight_lb) or float(live_weight_lb) <= 0:
            return _error("validation_error", "live_weight_lb must be a finite positive number.", "live_weight_lb")
        for field_name, value in (
            ("scale_ticket_number", scale_ticket_number),
            ("trailer_id", trailer_id),
            ("seal_number", seal_number),
        ):
            if not _is_nonempty_str(value):
                return _error("validation_error", f"{field_name} must be non-empty.", field_name)
        arrived_dt = _parse_instant(arrived_at)
        if arrived_dt is None:
            return _error("validation_error", "arrived_at must be a timezone-aware ISO 8601 instant.", "arrived_at")
        issued_dt = _parse_instant(issued_at)
        if issued_dt is None:
            return _error("validation_error", "issued_at must be a timezone-aware ISO 8601 instant.", "issued_at")
        now = _now_dt(self.config)
        if now is None:
            return _error("validation_error", "current_time is not a valid ISO 8601 instant.", "current_time")
        if issued_dt > now:
            return _error("validation_error", "issued_at may not be after current_time.", "issued_at")
        if issued_dt < arrived_dt:
            return _error("validation_error", "issued_at may not be before arrived_at.", "issued_at")

        if status == "VOID":
            if not _is_nonempty_str(void_reason):
                return _error("validation_error", "void_reason is required for a VOID confirmation.", "void_reason")
        elif void_reason is not None:
            return _error("validation_error", "void_reason must be null for a non-VOID confirmation.", "void_reason")

        if confirmation_version == 1:
            if supersedes_version is not None:
                return _error("validation_error", "supersedes_version must be null for version 1.", "supersedes_version")
        else:
            if not _is_int(supersedes_version) or supersedes_version < 1:
                return _error("validation_error", "supersedes_version must be a positive integer for a later version.", "supersedes_version")
            if supersedes_version >= confirmation_version:
                return _error("validation_error", "supersedes_version must be lower than confirmation_version.", "supersedes_version")

        candidate = self.config.model_copy(deep=True)
        key = _version_key(confirmation_id, confirmation_version)
        if key in candidate.delivery_confirmations:
            return _error(
                "duplicate_import",
                "The same delivery confirmation ID and version has already been imported.",
                "confirmation_version",
            )

        existing = _dc_records(candidate, confirmation_id)
        if any(record.status == "VOID" for record in existing):
            return _error(
                "confirmation_void_terminal",
                f"Delivery confirmation {confirmation_id} has a VOID version and is retired; a replacement requires a new confirmation_id citing replaces_confirmation_id.",
                "confirmation_id",
            )
        used_predecessors = [
            record.supersedes_version
            for record in existing
            if record.supersedes_version is not None
        ]
        if supersedes_version is not None and supersedes_version in used_predecessors:
            return _error(
                "validation_error",
                f"supersedes_version {supersedes_version} is already named as the predecessor of another version of {confirmation_id}.",
                "supersedes_version",
            )

        if replaces_confirmation_id is not None:
            if not _is_nonempty_str(replaces_confirmation_id):
                return _error("validation_error", "replaces_confirmation_id must be non-empty when supplied.", "replaces_confirmation_id")
            if replaces_confirmation_id == confirmation_id:
                return _error("validation_error", "replaces_confirmation_id must name a different retired confirmation ID.", "replaces_confirmation_id")
            cited = [
                record
                for record in candidate.delivery_confirmations.values()
                if record.confirmation_id == replaces_confirmation_id
                and record.status == "VOID"
            ]
            if not cited:
                return _error(
                    "validation_error",
                    f"replaces_confirmation_id {replaces_confirmation_id} must name an existing VOID delivery confirmation.",
                    "replaces_confirmation_id",
                )

        try:
            record = DeliveryConfirmation(
                confirmation_id=confirmation_id,
                confirmation_version=confirmation_version,
                status=status,
                supersedes_version=supersedes_version,
                replaces_confirmation_id=replaces_confirmation_id,
                void_reason=void_reason,
                request_id=request_id,
                request_version=request_version,
                flock_id=flock_id,
                grower_id=grower_id,
                plant_establishment=plant_establishment,
                catch_date=catch_date,
                birds_loaded=birds_loaded,
                birds_delivered=birds_delivered,
                doa_count=doa_count,
                live_weight_lb=float(live_weight_lb),
                scale_ticket_number=scale_ticket_number,
                trailer_id=trailer_id,
                seal_number=seal_number,
                arrived_at=arrived_at,
                issued_at=issued_at,
            )
        except Exception as exc:
            return _error("validation_error", f"Delivery confirmation is invalid: {exc}", "confirmation_id")

        candidate.delivery_confirmations[key] = record
        self.config = candidate
        return _dc_wire(record)

    @tool
    def list_delivery_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        status: Optional[Literal["DELIVERED", "CORRECTED", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """List received delivery-confirmation versions newest first.

        All versions, including VOID and historical records, are returned.

        Args:
            confirmation_id: Optional confirmation ID filter.
            flock_id: Optional flock ID filter.
            status: Optional DELIVERED, CORRECTED or VOID filter.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip; default 0.

        Returns:
            An object with items (each exactly the delivery-confirmation wire
            object) and total before pagination.
        """
        if confirmation_id is not None and not _is_nonempty_str(confirmation_id):
            return _error("validation_error", "confirmation_id filter must be non-empty.", "confirmation_id")
        if flock_id is not None and not _is_nonempty_str(flock_id):
            return _error("validation_error", "flock_id filter must be non-empty.", "flock_id")
        if status is not None and status not in ("DELIVERED", "CORRECTED", "VOID"):
            return _error("validation_error", "status must be DELIVERED, CORRECTED or VOID.", "status")
        if not _is_int(limit) or limit < 1:
            return _error("validation_error", "limit must be a positive integer.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("validation_error", "offset must be a non-negative integer.", "offset")

        records = list(self.config.delivery_confirmations.values())
        if confirmation_id is not None:
            records = [record for record in records if record.confirmation_id == confirmation_id]
        if flock_id is not None:
            records = [record for record in records if record.flock_id == flock_id]
        if status is not None:
            records = [record for record in records if record.status == status]

        def sort_key(record: DeliveryConfirmation):
            issued = _parse_instant(record.issued_at)
            if issued is None:
                issued = datetime.min.replace(tzinfo=timezone.utc)
            return (issued, record.confirmation_id, record.confirmation_version)

        records.sort(key=sort_key, reverse=True)
        total = len(records)
        page = records[offset : offset + limit]
        return {"items": [_dc_wire(record) for record in page], "total": total}

    @tool
    def open_kill_lot(
        self,
        confirmation_id: str,
        confirmation_version: int,
        feed_withdrawal_clear_date: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date"})]
        ],
    ):
        """Open a plant kill lot from a current P-0142 delivery confirmation.

        The confirmation must be the current non-VOID version for its ID, must
        name P-0142, and must have delivered birds and a positive live weight.
        No other non-VOID lot may already use that confirmation ID.

        Args:
            confirmation_id: Current delivery-confirmation ID.
            confirmation_version: Current version of that confirmation.
            feed_withdrawal_clear_date: America/New_York withdrawal-clear date
                captured from flock medicated-feed documentation, or null when
                no medicated feed applies.

        Returns:
            The new kill-lot object with status OPEN, no current presentation,
            and processing_result_stale false.
        """
        if not _is_nonempty_str(confirmation_id):
            return _error("validation_error", "confirmation_id must be non-empty.", "confirmation_id")
        if not _is_int(confirmation_version) or confirmation_version < 1:
            return _error("validation_error", "confirmation_version must be a positive integer.", "confirmation_version")
        if feed_withdrawal_clear_date is not None and _parse_date(feed_withdrawal_clear_date) is None:
            return _error("validation_error", "feed_withdrawal_clear_date must be a valid YYYY-MM-DD date or null.", "feed_withdrawal_clear_date")

        candidate = self.config.model_copy(deep=True)
        confirmation = _find_dc(candidate, confirmation_id, confirmation_version)
        current = _current_dc(candidate, confirmation_id)
        if (
            confirmation is None
            or current is None
            or current.confirmation_id != confirmation_id
            or current.confirmation_version != confirmation_version
        ):
            return _error(
                "confirmation_not_current",
                "The delivery confirmation version is not the current non-VOID version for its ID.",
                "confirmation_version",
            )
        if confirmation.plant_establishment != "P-0142":
            return _error(
                "confirmation_not_current",
                f"The delivery confirmation plant_establishment {confirmation.plant_establishment} must be P-0142 for a kill lot in this console.",
                "confirmation_id",
            )
        if confirmation.birds_delivered <= 0 or confirmation.live_weight_lb <= 0:
            return _error(
                "confirmation_not_current",
                "The delivery confirmation must have positive birds_delivered and live_weight_lb to open a kill lot.",
                "confirmation_id",
            )
        for lot in candidate.kill_lots.values():
            if lot.status != "VOID" and lot.basis_confirmation_id == confirmation_id:
                return _error(
                    "confirmation_not_current",
                    f"Delivery confirmation {confirmation_id} is already used by non-VOID kill lot {lot.lot_id}.",
                    "confirmation_id",
                )

        lot_id = _next_numbered_id(candidate, f"LOT-{confirmation.catch_date}-")
        try:
            lot = KillLot(
                lot_id=lot_id,
                basis_confirmation_id=confirmation.confirmation_id,
                basis_confirmation_version=confirmation.confirmation_version,
                flock_id=confirmation.flock_id,
                grower_id=confirmation.grower_id,
                establishment_number="P-0142",
                birds_received=confirmation.birds_delivered,
                live_weight_lb=confirmation.live_weight_lb,
                feed_withdrawal_clear_date=feed_withdrawal_clear_date,
                status="OPEN",
                void_reason=None,
                current_request_id=None,
                current_request_version=None,
                processing_result_stale=False,
            )
        except Exception as exc:
            return _error("validation_error", f"Kill lot is invalid: {exc}", "lot_id")

        candidate.kill_lots[lot_id] = lot
        self.config = candidate
        return _lot_wire(lot)

    @tool
    def correct_kill_lot(
        self,
        lot_id: str,
        confirmation_id: str,
        confirmation_version: int,
        feed_withdrawal_clear_date: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date"})]
        ],
    ):
        """Correct a still-OPEN kill lot's basis confirmation and withdrawal date.

        The lot must be OPEN and have no live processing result. The new
        confirmation must be current, P-0142, and not already used by another
        non-VOID lot.

        Args:
            lot_id: Kill-lot identifier.
            confirmation_id: New current delivery-confirmation ID.
            confirmation_version: Current version of the new confirmation.
            feed_withdrawal_clear_date: Corrected America/New_York
                withdrawal-clear date, or null.

        Returns:
            The updated kill-lot object.
        """
        if not _is_nonempty_str(lot_id):
            return _error("validation_error", "lot_id must be non-empty.", "lot_id")
        if not _is_nonempty_str(confirmation_id):
            return _error("validation_error", "confirmation_id must be non-empty.", "confirmation_id")
        if not _is_int(confirmation_version) or confirmation_version < 1:
            return _error("validation_error", "confirmation_version must be a positive integer.", "confirmation_version")
        if feed_withdrawal_clear_date is not None and _parse_date(feed_withdrawal_clear_date) is None:
            return _error("validation_error", "feed_withdrawal_clear_date must be a valid YYYY-MM-DD date or null.", "feed_withdrawal_clear_date")

        candidate = self.config.model_copy(deep=True)
        lot = candidate.kill_lots.get(lot_id)
        if lot is None:
            return _error("not_found", f"Kill lot {lot_id} does not exist.", "lot_id")
        if lot.status != "OPEN":
            return _error(
                "lot_not_open",
                f"Kill lot {lot_id} has status {lot.status}; only an OPEN lot can be corrected.",
                "lot_id",
            )
        if _current_results_for_lot(candidate, lot_id):
            return _error(
                "live_result_exists",
                f"Kill lot {lot_id} has a non-VOID processing result; VOID it before correcting the lot.",
                "lot_id",
            )

        confirmation = _find_dc(candidate, confirmation_id, confirmation_version)
        current = _current_dc(candidate, confirmation_id)
        if (
            confirmation is None
            or current is None
            or current.confirmation_id != confirmation_id
            or current.confirmation_version != confirmation_version
        ):
            return _error(
                "confirmation_not_current",
                "The new delivery confirmation is not the current non-VOID version for its ID.",
                "confirmation_version",
            )
        if confirmation.plant_establishment != "P-0142":
            return _error(
                "confirmation_not_current",
                f"The new delivery confirmation plant_establishment {confirmation.plant_establishment} must be P-0142.",
                "confirmation_id",
            )
        if confirmation.birds_delivered <= 0 or confirmation.live_weight_lb <= 0:
            return _error(
                "confirmation_not_current",
                "The new delivery confirmation must have positive birds_delivered and live_weight_lb.",
                "confirmation_id",
            )
        for other in candidate.kill_lots.values():
            if (
                other.lot_id != lot_id
                and other.status != "VOID"
                and other.basis_confirmation_id == confirmation_id
            ):
                return _error(
                    "confirmation_not_current",
                    f"Delivery confirmation {confirmation_id} is already used by non-VOID kill lot {other.lot_id}.",
                    "confirmation_id",
                )

        lot.basis_confirmation_id = confirmation.confirmation_id
        lot.basis_confirmation_version = confirmation.confirmation_version
        lot.flock_id = confirmation.flock_id
        lot.grower_id = confirmation.grower_id
        lot.birds_received = confirmation.birds_delivered
        lot.live_weight_lb = confirmation.live_weight_lb
        lot.feed_withdrawal_clear_date = feed_withdrawal_clear_date
        self.config = candidate
        return _lot_wire(lot)

    @tool
    def void_kill_lot(self, lot_id: str, void_reason: str):
        """Terminate a local kill lot that cannot be corrected.

        All received and exported evidence remains readable. A non-VOID
        processing result must be VOIDed before the lot can be VOIDed.

        Args:
            lot_id: Kill-lot identifier.
            void_reason: Non-empty local reason the lot is retired.

        Returns:
            The updated kill-lot object with terminal status VOID.
        """
        if not _is_nonempty_str(lot_id):
            return _error("validation_error", "lot_id must be non-empty.", "lot_id")
        if not _is_nonempty_str(void_reason):
            return _error("validation_error", "void_reason must be non-empty.", "void_reason")

        candidate = self.config.model_copy(deep=True)
        lot = candidate.kill_lots.get(lot_id)
        if lot is None:
            return _error("not_found", f"Kill lot {lot_id} does not exist.", "lot_id")
        if lot.status == "VOID":
            return _error("validation_error", f"Kill lot {lot_id} is already VOID.", "lot_id")
        if _current_results_for_lot(candidate, lot_id):
            return _error(
                "live_result_exists",
                f"Kill lot {lot_id} has a non-VOID processing result; VOID it before voiding the lot.",
                "lot_id",
            )

        lot.status = "VOID"
        lot.void_reason = void_reason
        self.config = candidate
        return _lot_wire(lot)

    @tool
    def list_kill_lots(
        self,
        lot_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        status: Optional[
            Literal[
                "OPEN",
                "PRESENTED",
                "PASSED",
                "RETAINED",
                "CONDEMNED",
                "RESULTED",
                "VOID",
            ]
        ] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """List kill lots with every presentation, disposition and result version.

        Args:
            lot_id: Optional kill-lot ID filter.
            flock_id: Optional flock ID filter.
            status: Optional lot status filter.
            limit: Maximum lots to return; default 50.
            offset: Lots to skip; default 0.

        Returns:
            An object with items containing lot, presentations, dispositions
            and processing_results arrays, plus total before pagination.
        """
        if lot_id is not None and not _is_nonempty_str(lot_id):
            return _error("validation_error", "lot_id filter must be non-empty.", "lot_id")
        if flock_id is not None and not _is_nonempty_str(flock_id):
            return _error("validation_error", "flock_id filter must be non-empty.", "flock_id")
        allowed_statuses = (
            "OPEN",
            "PRESENTED",
            "PASSED",
            "RETAINED",
            "CONDEMNED",
            "RESULTED",
            "VOID",
        )
        if status is not None and status not in allowed_statuses:
            return _error(
                "validation_error",
                "status must be OPEN, PRESENTED, PASSED, RETAINED, CONDEMNED, RESULTED or VOID.",
                "status",
            )
        if not _is_int(limit) or limit < 1:
            return _error("validation_error", "limit must be a positive integer.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("validation_error", "offset must be a non-negative integer.", "offset")

        lots = list(self.config.kill_lots.values())
        if lot_id is not None:
            lots = [lot for lot in lots if lot.lot_id == lot_id]
        if flock_id is not None:
            lots = [lot for lot in lots if lot.flock_id == flock_id]
        if status is not None:
            lots = [lot for lot in lots if lot.status == status]
        lots.sort(key=lambda lot: lot.lot_id, reverse=True)
        total = len(lots)
        page = lots[offset : offset + limit]

        items = []
        for lot in page:
            presentations = [
                record
                for record in self.config.inspection_presentations.values()
                if record.lot_id == lot.lot_id
            ]
            presentations.sort(
                key=lambda record: (record.request_id, record.request_version)
            )
            dispositions = [
                record
                for record in self.config.inspection_dispositions.values()
                if record.lot_id == lot.lot_id
            ]
            dispositions.sort(
                key=lambda record: (
                    record.request_id,
                    record.request_version,
                    record.disposition_id,
                    record.disposition_version,
                )
            )
            results = [
                record
                for record in self.config.processing_results.values()
                if record.lot_id == lot.lot_id
            ]
            results.sort(key=lambda record: (record.result_id, record.result_version))
            items.append(
                {
                    "lot": _lot_wire(lot),
                    "presentations": [
                        _presentation_wire(record) for record in presentations
                    ],
                    "dispositions": [
                        _disposition_wire(record) for record in dispositions
                    ],
                    "processing_results": [
                        _result_wire(record) for record in results
                    ],
                }
            )
        return {"items": items, "total": total}

    @tool
    def export_inspection_request(
        self,
        lot_id: str,
        status: Literal["PRESENTED", "WITHDRAWN"],
        request_id: Optional[str],
        presentation_date: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date"})]
        ] = None,
        kill_started_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        birds_presented: Optional[int] = None,
        live_weight_lb: Optional[float] = None,
        feed_withdrawal_clear_date: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date"})]
        ] = None,
        flock_health_note: Optional[str] = None,
        basis_confirmation_id: Optional[str] = None,
        basis_confirmation_version: Optional[int] = None,
    ):
        """Present a kill lot, correct a presentation, or withdraw it.

        PRESENTED with a null request_id creates version 1 for an OPEN lot.
        PRESENTED with a request_id creates a corrected version. WITHDRAWN
        creates a terminal version and is allowed only before any disposition.

        Args:
            lot_id: Kill-lot identifier.
            status: PRESENTED to create or correct, WITHDRAWN to withdraw.
            request_id: Null to create a new presentation; existing request ID
                to correct or withdraw.
            presentation_date: America/New_York date; required for PRESENTED.
            kill_started_at: ISO 8601 kill-start instant; required for
                PRESENTED and not before the basis confirmation arrival.
            birds_presented: Birds offered for inspection; required for
                PRESENTED and not above the basis birds_delivered.
            live_weight_lb: Live weight presented; required for PRESENTED and
                not above the basis live weight.
            feed_withdrawal_clear_date: America/New_York withdrawal-clear date
                or null; may update the lot on correction.
            flock_health_note: Plant health note; required for PRESENTED.
            basis_confirmation_id: Optional current confirmation ID used when
                correcting a presentation; requires the version pair.
            basis_confirmation_version: Optional current confirmation version
                used when correcting a presentation.

        Returns:
            The inspection_request wire object for the new version.
        """
        if not _is_nonempty_str(lot_id):
            return _error("validation_error", "lot_id must be non-empty.", "lot_id")
        if status not in ("PRESENTED", "WITHDRAWN"):
            return _error("validation_error", "status must be PRESENTED or WITHDRAWN.", "status")
        if request_id is not None and not _is_nonempty_str(request_id):
            return _error("validation_error", "request_id must be non-empty when supplied.", "request_id")

        candidate = self.config.model_copy(deep=True)
        lot = candidate.kill_lots.get(lot_id)
        if lot is None:
            return _error("not_found", f"Kill lot {lot_id} does not exist.", "lot_id")
        if lot.status == "VOID":
            return _error("presentation_blocked", f"Kill lot {lot_id} is VOID and cannot be presented.", "lot_id")
        if _current_results_for_lot(candidate, lot_id):
            return _error(
                "presentation_blocked",
                f"Kill lot {lot_id} has a non-VOID processing result; VOID it before changing a presentation.",
                "lot_id",
            )

        if status == "WITHDRAWN":
            if request_id is None:
                return _error(
                    "validation_error",
                    "request_id is required to withdraw a presentation.",
                    "request_id",
                )
            supplied_content = [
                presentation_date,
                kill_started_at,
                birds_presented,
                live_weight_lb,
                feed_withdrawal_clear_date,
                flock_health_note,
                basis_confirmation_id,
                basis_confirmation_version,
            ]
            if any(value is not None for value in supplied_content):
                return _error(
                    "validation_error",
                    "Presentation content fields must be null when status is WITHDRAWN.",
                    "status",
                )
            prior = _current_presentation(candidate, request_id)
            if prior is None or prior.lot_id != lot_id:
                return _error(
                    "presentation_blocked",
                    f"{request_id} is not a current PRESENTED version for kill lot {lot_id}.",
                    "request_id",
                )
            if lot.current_request_id != request_id or lot.current_request_version != prior.request_version:
                return _error(
                    "presentation_blocked",
                    f"{request_id} is not the current presentation of kill lot {lot_id}.",
                    "request_id",
                )
            if any(
                record.request_id == request_id
                for record in candidate.inspection_dispositions.values()
            ):
                return _error(
                    "presentation_blocked",
                    f"{request_id} already has an inspection disposition and cannot be withdrawn.",
                    "request_id",
                )
            new_version = prior.request_version + 1
            key = _version_key(request_id, new_version)
            if key in candidate.inspection_presentations:
                return _error("validation_error", "The new presentation version already exists.", "request_version")
            try:
                record = InspectionPresentation(
                    request_id=request_id,
                    request_version=new_version,
                    status="WITHDRAWN",
                    supersedes_version=prior.request_version,
                    lot_id=prior.lot_id,
                    flock_id=prior.flock_id,
                    grower_id=prior.grower_id,
                    establishment_number=prior.establishment_number,
                    basis_confirmation_id=prior.basis_confirmation_id,
                    basis_confirmation_version=prior.basis_confirmation_version,
                    presentation_date=prior.presentation_date,
                    kill_started_at=prior.kill_started_at,
                    birds_presented=prior.birds_presented,
                    live_weight_lb=prior.live_weight_lb,
                    feed_withdrawal_clear_date=prior.feed_withdrawal_clear_date,
                    flock_health_note=prior.flock_health_note,
                    issued_at=candidate.current_time,
                )
            except Exception as exc:
                return _error("validation_error", f"Withdrawal presentation is invalid: {exc}", "request_id")
            candidate.inspection_presentations[key] = record
            lot.status = "OPEN"
            lot.current_request_id = None
            lot.current_request_version = None
            lot.processing_result_stale = False
            self.config = candidate
            return _presentation_wire(record)

        if presentation_date is None:
            return _error("validation_error", "presentation_date is required for a PRESENTED export.", "presentation_date")
        if _parse_date(presentation_date) is None:
            return _error("validation_error", "presentation_date must be a valid YYYY-MM-DD date.", "presentation_date")
        if kill_started_at is None or _parse_instant(kill_started_at) is None:
            return _error("validation_error", "kill_started_at must be a timezone-aware ISO 8601 instant.", "kill_started_at")
        if not _is_int(birds_presented) or birds_presented <= 0:
            return _error("validation_error", "birds_presented must be a positive integer.", "birds_presented")
        if not _is_number(live_weight_lb) or float(live_weight_lb) <= 0:
            return _error("validation_error", "live_weight_lb must be a finite positive number.", "live_weight_lb")
        if not _is_nonempty_str(flock_health_note):
            return _error("validation_error", "flock_health_note must be non-empty.", "flock_health_note")
        if feed_withdrawal_clear_date is not None and _parse_date(feed_withdrawal_clear_date) is None:
            return _error("validation_error", "feed_withdrawal_clear_date must be a valid YYYY-MM-DD date or null.", "feed_withdrawal_clear_date")
        if (basis_confirmation_id is None) != (basis_confirmation_version is None):
            return _error(
                "validation_error",
                "basis_confirmation_id and basis_confirmation_version must be supplied together.",
                "basis_confirmation_version",
            )
        if basis_confirmation_version is not None and (
            not _is_int(basis_confirmation_version) or basis_confirmation_version < 1
        ):
            return _error("validation_error", "basis_confirmation_version must be a positive integer.", "basis_confirmation_version")

        if request_id is None:
            if lot.status != "OPEN":
                return _error(
                    "presentation_blocked",
                    f"Kill lot {lot_id} has status {lot.status}; only an OPEN lot can receive a new presentation.",
                    "lot_id",
                )
            if lot.current_request_id is not None:
                return _error(
                    "presentation_blocked",
                    f"Kill lot {lot_id} already has current presentation {lot.current_request_id}.",
                    "lot_id",
                )
            if basis_confirmation_id is not None or basis_confirmation_version is not None:
                return _error(
                    "validation_error",
                    "A corrected basis confirmation is only accepted when correcting an existing presentation.",
                    "basis_confirmation_id",
                )
            confirmation = _current_dc(candidate, lot.basis_confirmation_id)
            if (
                confirmation is None
                or confirmation.confirmation_version != lot.basis_confirmation_version
                or confirmation.plant_establishment != "P-0142"
            ):
                return _error(
                    "presentation_blocked",
                    f"Kill lot {lot_id} basis confirmation {lot.basis_confirmation_id} v{lot.basis_confirmation_version} is not the current P-0142 confirmation.",
                    "lot_id",
                )
            withdrawal = lot.feed_withdrawal_clear_date
            if feed_withdrawal_clear_date is not None:
                withdrawal = feed_withdrawal_clear_date
                lot.feed_withdrawal_clear_date = withdrawal
            if _eastern_date_of_instant(kill_started_at) != presentation_date:
                return _error(
                    "validation_error",
                    "presentation_date must equal the America/New_York calendar date of kill_started_at.",
                    "presentation_date",
                )
            if _parse_instant(kill_started_at) < _parse_instant(confirmation.arrived_at):
                return _error(
                    "validation_error",
                    "kill_started_at may not be before the basis confirmation arrived_at.",
                    "kill_started_at",
                )
            if birds_presented > confirmation.birds_delivered:
                return _error(
                    "validation_error",
                    f"birds_presented {birds_presented} may not exceed the basis confirmation birds_delivered {confirmation.birds_delivered}.",
                    "birds_presented",
                )
            if _greater(float(live_weight_lb), confirmation.live_weight_lb):
                return _error(
                    "validation_error",
                    f"live_weight_lb {live_weight_lb} may not exceed the basis confirmation live_weight_lb {confirmation.live_weight_lb}.",
                    "live_weight_lb",
                )
            new_request_id = _next_numbered_id(candidate, f"IR-{presentation_date}-")
            try:
                record = InspectionPresentation(
                    request_id=new_request_id,
                    request_version=1,
                    status="PRESENTED",
                    supersedes_version=None,
                    lot_id=lot.lot_id,
                    flock_id=lot.flock_id,
                    grower_id=lot.grower_id,
                    establishment_number=lot.establishment_number,
                    basis_confirmation_id=confirmation.confirmation_id,
                    basis_confirmation_version=confirmation.confirmation_version,
                    presentation_date=presentation_date,
                    kill_started_at=kill_started_at,
                    birds_presented=birds_presented,
                    live_weight_lb=float(live_weight_lb),
                    feed_withdrawal_clear_date=withdrawal,
                    flock_health_note=flock_health_note,
                    issued_at=candidate.current_time,
                )
            except Exception as exc:
                return _error("validation_error", f"Presentation is invalid: {exc}", "request_id")
            key = _version_key(new_request_id, 1)
            candidate.inspection_presentations[key] = record
            lot.status = "PRESENTED"
            lot.current_request_id = new_request_id
            lot.current_request_version = 1
            lot.processing_result_stale = False
            self.config = candidate
            return _presentation_wire(record)

        prior = _current_presentation(candidate, request_id)
        if prior is None or prior.lot_id != lot_id:
            return _error(
                "presentation_blocked",
                f"{request_id} is not a current PRESENTED version for kill lot {lot_id}.",
                "request_id",
            )
        if lot.current_request_id != request_id or lot.current_request_version != prior.request_version:
            return _error(
                "presentation_blocked",
                f"{request_id} is not the current presentation of kill lot {lot_id}.",
                "request_id",
            )
        if lot.status in ("VOID", "RESULTED"):
            return _error(
                "presentation_blocked",
                f"Kill lot {lot_id} has status {lot.status} and cannot be corrected.",
                "lot_id",
            )

        if basis_confirmation_id is not None:
            if not _is_nonempty_str(basis_confirmation_id):
                return _error("validation_error", "basis_confirmation_id must be non-empty.", "basis_confirmation_id")
            confirmation = _find_dc(
                candidate, basis_confirmation_id, basis_confirmation_version
            )
            current = _current_dc(candidate, basis_confirmation_id)
            if (
                confirmation is None
                or current is None
                or current.confirmation_id != basis_confirmation_id
                or current.confirmation_version != basis_confirmation_version
            ):
                return _error(
                    "presentation_blocked",
                    "The supplied basis confirmation is not the current non-VOID version for its ID.",
                    "basis_confirmation_version",
                )
            if confirmation.plant_establishment != "P-0142":
                return _error(
                    "presentation_blocked",
                    f"The supplied basis confirmation plant_establishment {confirmation.plant_establishment} must be P-0142.",
                    "basis_confirmation_id",
                )
            if (
                confirmation.flock_id != lot.flock_id
                or confirmation.grower_id != lot.grower_id
            ):
                return _error(
                    "presentation_blocked",
                    "The supplied basis confirmation flock_id and grower_id must match the kill lot.",
                    "basis_confirmation_id",
                )
            for other in candidate.kill_lots.values():
                if (
                    other.lot_id != lot_id
                    and other.status != "VOID"
                    and other.basis_confirmation_id == basis_confirmation_id
                ):
                    return _error(
                        "presentation_blocked",
                        f"Delivery confirmation {basis_confirmation_id} is already used by non-VOID kill lot {other.lot_id}.",
                        "basis_confirmation_id",
                    )
            lot.basis_confirmation_id = confirmation.confirmation_id
            lot.basis_confirmation_version = confirmation.confirmation_version
            lot.birds_received = confirmation.birds_delivered
            lot.live_weight_lb = confirmation.live_weight_lb
        else:
            confirmation = _current_dc(candidate, lot.basis_confirmation_id)
            if (
                confirmation is None
                or confirmation.confirmation_version != lot.basis_confirmation_version
                or confirmation.plant_establishment != "P-0142"
            ):
                return _error(
                    "presentation_blocked",
                    f"Kill lot {lot_id} basis confirmation is no longer current; supply a current same-flock basis_confirmation_id and basis_confirmation_version.",
                    "basis_confirmation_id",
                )

        withdrawal = prior.feed_withdrawal_clear_date
        if feed_withdrawal_clear_date is not None:
            withdrawal = feed_withdrawal_clear_date
            lot.feed_withdrawal_clear_date = withdrawal
        if _eastern_date_of_instant(kill_started_at) != presentation_date:
            return _error(
                "validation_error",
                "presentation_date must equal the America/New_York calendar date of kill_started_at.",
                "presentation_date",
            )
        if _parse_instant(kill_started_at) < _parse_instant(confirmation.arrived_at):
            return _error(
                "validation_error",
                "kill_started_at may not be before the basis confirmation arrived_at.",
                "kill_started_at",
            )
        if birds_presented > confirmation.birds_delivered:
            return _error(
                "validation_error",
                f"birds_presented {birds_presented} may not exceed the basis confirmation birds_delivered {confirmation.birds_delivered}.",
                "birds_presented",
            )
        if _greater(float(live_weight_lb), confirmation.live_weight_lb):
            return _error(
                "validation_error",
                f"live_weight_lb {live_weight_lb} may not exceed the basis confirmation live_weight_lb {confirmation.live_weight_lb}.",
                "live_weight_lb",
            )

        new_version = prior.request_version + 1
        key = _version_key(request_id, new_version)
        if key in candidate.inspection_presentations:
            return _error("validation_error", "The new presentation version already exists.", "request_version")
        try:
            record = InspectionPresentation(
                request_id=request_id,
                request_version=new_version,
                status="PRESENTED",
                supersedes_version=prior.request_version,
                lot_id=lot.lot_id,
                flock_id=lot.flock_id,
                grower_id=lot.grower_id,
                establishment_number=lot.establishment_number,
                basis_confirmation_id=confirmation.confirmation_id,
                basis_confirmation_version=confirmation.confirmation_version,
                presentation_date=presentation_date,
                kill_started_at=kill_started_at,
                birds_presented=birds_presented,
                live_weight_lb=float(live_weight_lb),
                feed_withdrawal_clear_date=withdrawal,
                flock_health_note=flock_health_note,
                issued_at=candidate.current_time,
            )
        except Exception as exc:
            return _error("validation_error", f"Corrected presentation is invalid: {exc}", "request_id")

        candidate.inspection_presentations[key] = record
        lot.status = "PRESENTED"
        lot.current_request_id = request_id
        lot.current_request_version = new_version
        lot.processing_result_stale = False
        self.config = candidate
        return _presentation_wire(record)

    @tool
    def import_inspection_disposition(
        self,
        disposition_id: str,
        disposition_version: int,
        status: Literal["PASS", "RETAIN", "CONDEMN", "VOID"],
        supersedes_version: Optional[int],
        replaces_disposition_id: Optional[str],
        void_reason: Optional[str],
        request_id: str,
        request_version: int,
        lot_id: str,
        establishment_number: str,
        antemortem_result: Literal["PASS", "RETAIN", "CONDEMN"],
        postmortem_result: Literal["PASS", "RETAIN", "CONDEMN"],
        condemned_count: int,
        condemnation_reason_code: Optional[CondemnationCode],
        inspection_record_number: str,
        inspector_id: str,
        inspection_date: Annotated[
            str, Field(json_schema_extra={"format": "date"})
        ],
        disposition_time: Annotated[
            str, Field(json_schema_extra={"format": "date-time"})
        ],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Import an FSIS inspection disposition into the plant console.

        The disposition must name an existing presentation version. Its lot and
        establishment must match that presentation. Every version is stored
        verbatim; a duplicate ID and version is refused without a write.

        Args:
            disposition_id: FSIS disposition identifier.
            disposition_version: Positive version within disposition_id.
            status: PASS, RETAIN, CONDEMN or VOID.
            supersedes_version: Prior corrected version, or null for version 1.
            replaces_disposition_id: Retired VOID disposition ID replaced by
                this new ID, or null.
            void_reason: Required non-empty reason for VOID; null otherwise.
            request_id: Presentation ID this disposition names.
            request_version: Exact presentation version named.
            lot_id: Kill-lot identifier; must match the presentation.
            establishment_number: P-0142; must match the presentation.
            antemortem_result: PASS, RETAIN or CONDEMN.
            postmortem_result: PASS, RETAIN or CONDEMN.
            condemned_count: Individual birds condemned, non-negative.
            condemnation_reason_code: Closed local code when condemned_count
                is positive, or null when zero.
            inspection_record_number: FSIS inspection record identifier.
            inspector_id: Inspector identifier.
            inspection_date: America/New_York inspection date.
            disposition_time: ISO 8601 instant the disposition was reached.
            issued_at: ISO 8601 issue instant, not after current_time.

        Returns:
            The stored inspection_disposition wire object.
        """
        if not _is_nonempty_str(disposition_id):
            return _error("validation_error", "disposition_id must be non-empty.", "disposition_id")
        if not _is_int(disposition_version) or disposition_version < 1:
            return _error("validation_error", "disposition_version must be a positive integer.", "disposition_version")
        if status not in ("PASS", "RETAIN", "CONDEMN", "VOID"):
            return _error("validation_error", "status must be PASS, RETAIN, CONDEMN or VOID.", "status")
        if not _is_nonempty_str(request_id):
            return _error("validation_error", "request_id must be non-empty.", "request_id")
        if not _is_int(request_version) or request_version < 1:
            return _error("validation_error", "request_version must be a positive integer.", "request_version")
        if not _is_nonempty_str(lot_id):
            return _error("validation_error", "lot_id must be non-empty.", "lot_id")
        if not _is_nonempty_str(establishment_number):
            return _error("validation_error", "establishment_number must be non-empty.", "establishment_number")
        if antemortem_result not in ("PASS", "RETAIN", "CONDEMN"):
            return _error("validation_error", "antemortem_result must be PASS, RETAIN or CONDEMN.", "antemortem_result")
        if postmortem_result not in ("PASS", "RETAIN", "CONDEMN"):
            return _error("validation_error", "postmortem_result must be PASS, RETAIN or CONDEMN.", "postmortem_result")
        if not _is_int(condemned_count) or condemned_count < 0:
            return _error("validation_error", "condemned_count must be a non-negative integer.", "condemned_count")
        if condemned_count == 0:
            if condemnation_reason_code is not None:
                return _error("validation_error", "condemnation_reason_code must be null when condemned_count is zero.", "condemnation_reason_code")
        else:
            if condemnation_reason_code is None:
                return _error("validation_error", "condemnation_reason_code is required when condemned_count is positive.", "condemnation_reason_code")
            if condemnation_reason_code not in _REASON_CODES:
                return _error(
                    "validation_error",
                    f"condemnation_reason_code must be one of {_REASON_CODES}.",
                    "condemnation_reason_code",
                )
        if not _is_nonempty_str(inspection_record_number):
            return _error("validation_error", "inspection_record_number must be non-empty.", "inspection_record_number")
        if not _is_nonempty_str(inspector_id):
            return _error("validation_error", "inspector_id must be non-empty.", "inspector_id")
        if _parse_date(inspection_date) is None:
            return _error("validation_error", "inspection_date must be a valid YYYY-MM-DD date.", "inspection_date")
        disposition_dt = _parse_instant(disposition_time)
        if disposition_dt is None:
            return _error("validation_error", "disposition_time must be a timezone-aware ISO 8601 instant.", "disposition_time")
        issued_dt = _parse_instant(issued_at)
        if issued_dt is None:
            return _error("validation_error", "issued_at must be a timezone-aware ISO 8601 instant.", "issued_at")
        now = _now_dt(self.config)
        if now is None:
            return _error("validation_error", "current_time is not a valid ISO 8601 instant.", "current_time")
        if issued_dt > now:
            return _error("validation_error", "issued_at may not be after current_time.", "issued_at")
        if issued_dt < disposition_dt:
            return _error("validation_error", "issued_at may not be before disposition_time.", "issued_at")
        if _eastern_date_of_instant(disposition_time) != inspection_date:
            return _error(
                "validation_error",
                "inspection_date must equal the America/New_York calendar date of disposition_time.",
                "inspection_date",
            )

        if status == "VOID":
            if not _is_nonempty_str(void_reason):
                return _error("validation_error", "void_reason is required for a VOID disposition.", "void_reason")
        elif void_reason is not None:
            return _error("validation_error", "void_reason must be null for a non-VOID disposition.", "void_reason")

        if disposition_version == 1:
            if supersedes_version is not None:
                return _error("validation_error", "supersedes_version must be null for version 1.", "supersedes_version")
        else:
            if not _is_int(supersedes_version) or supersedes_version < 1:
                return _error("validation_error", "supersedes_version must be a positive integer for a later version.", "supersedes_version")
            if supersedes_version >= disposition_version:
                return _error("validation_error", "supersedes_version must be lower than disposition_version.", "supersedes_version")

        candidate = self.config.model_copy(deep=True)
        key = _version_key(disposition_id, disposition_version)
        if key in candidate.inspection_dispositions:
            return _error(
                "duplicate_import",
                "The same inspection disposition ID and version has already been imported.",
                "disposition_version",
            )

        presentation = _find_presentation(candidate, request_id, request_version)
        if presentation is None:
            return _error(
                "disposition_basis_mismatch",
                f"Presentation {request_id} v{request_version} does not exist.",
                "request_version",
            )
        if presentation.lot_id != lot_id:
            return _error(
                "disposition_basis_mismatch",
                f"Disposition lot_id {lot_id} must equal presentation lot_id {presentation.lot_id}.",
                "lot_id",
            )
        if presentation.establishment_number != establishment_number:
            return _error(
                "disposition_basis_mismatch",
                f"Disposition establishment_number {establishment_number} must equal presentation establishment_number {presentation.establishment_number}.",
                "establishment_number",
            )
        lot = candidate.kill_lots.get(lot_id)
        if lot is None:
            return _error(
                "disposition_basis_mismatch",
                f"Disposition lot_id {lot_id} does not name a kill lot.",
                "lot_id",
            )
        if disposition_dt < _parse_instant(presentation.kill_started_at):
            return _error(
                "validation_error",
                "disposition_time may not be before the presentation kill_started_at.",
                "disposition_time",
            )

        existing_id_records = _disposition_records_for_id(candidate, disposition_id)
        if any(record.status == "VOID" for record in existing_id_records):
            return _error(
                "disposition_void_terminal",
                f"Inspection disposition {disposition_id} has a VOID version and is retired; a replacement requires a new disposition_id citing replaces_disposition_id.",
                "disposition_id",
            )
        used_predecessors = [
            record.supersedes_version
            for record in existing_id_records
            if record.supersedes_version is not None
        ]
        if supersedes_version is not None and supersedes_version in used_predecessors:
            return _error(
                "validation_error",
                f"supersedes_version {supersedes_version} is already named as the predecessor of another version of {disposition_id}.",
                "supersedes_version",
            )

        if replaces_disposition_id is not None:
            if not _is_nonempty_str(replaces_disposition_id):
                return _error("validation_error", "replaces_disposition_id must be non-empty when supplied.", "replaces_disposition_id")
            if replaces_disposition_id == disposition_id:
                return _error("validation_error", "replaces_disposition_id must name a different retired disposition ID.", "replaces_disposition_id")
            if existing_id_records:
                return _error(
                    "validation_error",
                    f"replaces_disposition_id is only accepted for a new disposition_id, but {disposition_id} already has versions.",
                    "replaces_disposition_id",
                )
            cited = [
                record
                for record in candidate.inspection_dispositions.values()
                if record.disposition_id == replaces_disposition_id
                and record.status == "VOID"
                and record.request_id == request_id
                and record.request_version == request_version
            ]
            if not cited:
                return _error(
                    "validation_error",
                    f"replaces_disposition_id {replaces_disposition_id} must name a VOID disposition for presentation {request_id} v{request_version}.",
                    "replaces_disposition_id",
                )

        if not existing_id_records:
            live_others = [
                record
                for record in _live_dispositions_for_request(
                    candidate, request_id, request_version
                )
                if record.disposition_id != disposition_id
            ]
            if live_others:
                blocked = live_others[0]
                return _error(
                    "disposition_basis_mismatch",
                    f"Current disposition {blocked.disposition_id} "
                    f"v{blocked.disposition_version} (status {blocked.status}) already "
                    f"names presentation {request_id} v{request_version}; correct that "
                    "disposition_id, or VOID it and import a new disposition_id citing "
                    "it with replaces_disposition_id.",
                    "disposition_id",
                )
            if replaces_disposition_id is None:
                retired = [
                    record
                    for record in candidate.inspection_dispositions.values()
                    if record.request_id == request_id
                    and record.request_version == request_version
                    and record.status == "VOID"
                ]
                if retired:
                    return _error(
                        "disposition_basis_mismatch",
                        f"Presentation {request_id} v{request_version} has VOID "
                        f"disposition {retired[0].disposition_id}; a new disposition_id "
                        "must cite it with replaces_disposition_id.",
                        "replaces_disposition_id",
                    )

        if existing_id_records and supersedes_version is not None:
            prior = _find_disposition(candidate, disposition_id, supersedes_version)
            if prior is not None:
                if prior.inspection_date != inspection_date:
                    return _error(
                        "validation_error",
                        f"A corrected disposition must preserve inspection_date {prior.inspection_date}.",
                        "inspection_date",
                    )
                if _parse_instant(prior.disposition_time) != disposition_dt:
                    return _error(
                        "validation_error",
                        "A corrected disposition must preserve disposition_time.",
                        "disposition_time",
                    )

        before_current = _current_disposition_for_request(
            self.config, request_id, request_version
        )
        try:
            record = InspectionDisposition(
                disposition_id=disposition_id,
                disposition_version=disposition_version,
                status=status,
                supersedes_version=supersedes_version,
                replaces_disposition_id=replaces_disposition_id,
                void_reason=void_reason,
                request_id=request_id,
                request_version=request_version,
                lot_id=lot_id,
                establishment_number=establishment_number,
                antemortem_result=antemortem_result,
                postmortem_result=postmortem_result,
                condemned_count=condemned_count,
                condemnation_reason_code=condemnation_reason_code,
                inspection_record_number=inspection_record_number,
                inspector_id=inspector_id,
                inspection_date=inspection_date,
                disposition_time=disposition_time,
                issued_at=issued_at,
            )
        except Exception as exc:
            return _error("validation_error", f"Inspection disposition is invalid: {exc}", "disposition_id")

        candidate.inspection_dispositions[key] = record
        after_current = _current_disposition_for_request(
            candidate, request_id, request_version
        )

        def current_changed() -> bool:
            if before_current is None and after_current is None:
                return False
            if before_current is None or after_current is None:
                return True
            return (
                before_current.disposition_id != after_current.disposition_id
                or before_current.disposition_version != after_current.disposition_version
                or before_current.status != after_current.status
            )

        if (
            current_changed()
            and lot.status != "VOID"
            and lot.current_request_id == request_id
            and lot.current_request_version == request_version
        ):
            if after_current is None:
                lot.status = "PRESENTED"
            elif after_current.status == "PASS":
                lot.status = "PASSED"
            elif after_current.status == "RETAIN":
                lot.status = "RETAINED"
            elif after_current.status == "CONDEMN":
                lot.status = "CONDEMNED"
            else:
                lot.status = "PRESENTED"

            live_results = _current_results_for_lot(candidate, lot_id)
            if live_results:
                pinned = live_results[0]
                if (
                    after_current is None
                    or pinned.disposition_id != after_current.disposition_id
                    or pinned.disposition_version != after_current.disposition_version
                ):
                    lot.processing_result_stale = True
                else:
                    lot.processing_result_stale = False
            else:
                lot.processing_result_stale = False

        self.config = candidate
        return _disposition_wire(record)

    @tool
    def list_inspection_dispositions(
        self,
        disposition_id: Optional[str] = None,
        request_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        status: Optional[Literal["PASS", "RETAIN", "CONDEMN", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """List received inspection-disposition versions newest first.

        All versions, including VOID and historical records, are returned.

        Args:
            disposition_id: Optional disposition ID filter.
            request_id: Optional presentation ID filter.
            lot_id: Optional kill-lot ID filter.
            flock_id: Optional flock ID filter, resolved through the lot.
            status: Optional PASS, RETAIN, CONDEMN or VOID filter.
            limit: Maximum rows to return; default 50.
            offset: Rows to skip; default 0.

        Returns:
            An object with items (each exactly the inspection_disposition wire
            object) and total before pagination.
        """
        for field_name, value in (
            ("disposition_id", disposition_id),
            ("request_id", request_id),
            ("lot_id", lot_id),
            ("flock_id", flock_id),
        ):
            if value is not None and not _is_nonempty_str(value):
                return _error("validation_error", f"{field_name} filter must be non-empty.", field_name)
        if status is not None and status not in ("PASS", "RETAIN", "CONDEMN", "VOID"):
            return _error("validation_error", "status must be PASS, RETAIN, CONDEMN or VOID.", "status")
        if not _is_int(limit) or limit < 1:
            return _error("validation_error", "limit must be a positive integer.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("validation_error", "offset must be a non-negative integer.", "offset")

        records = list(self.config.inspection_dispositions.values())
        if disposition_id is not None:
            records = [record for record in records if record.disposition_id == disposition_id]
        if request_id is not None:
            records = [record for record in records if record.request_id == request_id]
        if lot_id is not None:
            records = [record for record in records if record.lot_id == lot_id]
        if flock_id is not None:
            filtered = []
            for record in records:
                lot = self.config.kill_lots.get(record.lot_id)
                if lot is not None and lot.flock_id == flock_id:
                    filtered.append(record)
            records = filtered
        if status is not None:
            records = [record for record in records if record.status == status]

        def sort_key(record: InspectionDisposition):
            issued = _parse_instant(record.issued_at)
            if issued is None:
                issued = datetime.min.replace(tzinfo=timezone.utc)
            return (issued, record.disposition_id, record.disposition_version)

        records.sort(key=sort_key, reverse=True)
        total = len(records)
        page = records[offset : offset + limit]
        return {"items": [_disposition_wire(record) for record in page], "total": total}

    @tool
    def export_processing_result(
        self,
        lot_id: str,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        result_id: Optional[str],
        birds_processed: Optional[int] = None,
        live_weight_lb: Optional[float] = None,
        carcass_weight_lb: Optional[float] = None,
    ):
        """Issue, correct or VOID the plant's processing result for a kill lot.

        FINAL and CORRECTED require the lot current presentation version to be
        authorized by its current PASS disposition. The result pins that exact
        disposition ID and version and copies its condemnation count and reason.

        Args:
            lot_id: Kill-lot identifier.
            status: FINAL to issue, CORRECTED to revise counts or weights, VOID
                to retire a wrong result.
            result_id: Null for a new FINAL result; an existing result ID for
                CORRECTED or VOID.
            birds_processed: Birds eviscerated; required for FINAL and
                CORRECTED and not above the presentation birds_presented.
            live_weight_lb: Live weight processed; required for FINAL and
                CORRECTED and not above the presentation live weight.
            carcass_weight_lb: Carcass weight; required for FINAL and CORRECTED
                and not above live_weight_lb.

        Returns:
            The processing_result wire object for the new version.
        """
        if not _is_nonempty_str(lot_id):
            return _error("validation_error", "lot_id must be non-empty.", "lot_id")
        if status not in ("FINAL", "CORRECTED", "VOID"):
            return _error("validation_error", "status must be FINAL, CORRECTED or VOID.", "status")
        if result_id is not None and not _is_nonempty_str(result_id):
            return _error("validation_error", "result_id must be non-empty when supplied.", "result_id")

        candidate = self.config.model_copy(deep=True)
        lot = candidate.kill_lots.get(lot_id)
        if lot is None:
            return _error("not_found", f"Kill lot {lot_id} does not exist.", "lot_id")
        if lot.status == "VOID":
            return _error("no_current_pass", f"Kill lot {lot_id} is VOID and cannot produce a processing result.", "lot_id")
        now = _now_dt(candidate)
        if now is None:
            return _error("validation_error", "current_time is not a valid ISO 8601 instant.", "current_time")

        current_results = _current_results_for_lot(candidate, lot_id)

        if status == "FINAL":
            if result_id is not None:
                return _error("validation_error", "result_id must be null when issuing a new FINAL result.", "result_id")
            if current_results:
                return _error(
                    "live_result_exists",
                    f"Kill lot {lot_id} already has current processing result {current_results[0].result_id}.",
                    "lot_id",
                )
            if lot.current_request_id is None or lot.current_request_version is None:
                return _error("no_current_pass", f"Kill lot {lot_id} has no current inspection presentation.", "lot_id")
            presentation = _current_presentation(candidate, lot.current_request_id)
            if (
                presentation is None
                or presentation.request_version != lot.current_request_version
                or presentation.lot_id != lot.lot_id
            ):
                return _error(
                    "no_current_pass",
                    f"Kill lot {lot_id} current presentation {lot.current_request_id} v{lot.current_request_version} is not current or does not belong to the lot.",
                    "lot_id",
                )
            confirmation = _current_dc(candidate, lot.basis_confirmation_id)
            if (
                confirmation is None
                or confirmation.confirmation_version != lot.basis_confirmation_version
                or confirmation.plant_establishment != "P-0142"
                or presentation.basis_confirmation_id != lot.basis_confirmation_id
                or presentation.basis_confirmation_version != lot.basis_confirmation_version
            ):
                return _error(
                    "confirmation_not_current",
                    f"Kill lot {lot_id} current presentation must cite the current non-VOID P-0142 basis confirmation; correct the lot or presentation first.",
                    "lot_id",
                )
            disposition = _current_disposition_for_request(
                candidate, presentation.request_id, presentation.request_version
            )
            if disposition is None:
                return _error(
                    "no_current_pass",
                    f"Presentation {presentation.request_id} v{presentation.request_version} has no current disposition.",
                    "lot_id",
                )
            if disposition.status != "PASS":
                return _error(
                    "no_current_pass",
                    f"The current disposition {disposition.disposition_id} v{disposition.disposition_version} has status {disposition.status}; only PASS authorizes a processing result.",
                    "lot_id",
                )
            if disposition.lot_id != lot.lot_id or disposition.establishment_number != lot.establishment_number:
                return _error(
                    "no_current_pass",
                    "The current disposition lot or establishment does not match the kill lot.",
                    "lot_id",
                )
            if not _is_int(birds_processed) or birds_processed <= 0:
                return _error("validation_error", "birds_processed must be a positive integer.", "birds_processed")
            if not _is_number(live_weight_lb) or float(live_weight_lb) <= 0:
                return _error("validation_error", "live_weight_lb must be a finite positive number.", "live_weight_lb")
            if not _is_number(carcass_weight_lb) or float(carcass_weight_lb) <= 0:
                return _error("validation_error", "carcass_weight_lb must be a finite positive number.", "carcass_weight_lb")
            if birds_processed > presentation.birds_presented:
                return _error(
                    "validation_error",
                    f"birds_processed {birds_processed} may not exceed the presentation birds_presented {presentation.birds_presented}.",
                    "birds_processed",
                )
            if _greater(float(live_weight_lb), presentation.live_weight_lb):
                return _error(
                    "validation_error",
                    f"live_weight_lb {live_weight_lb} may not exceed the presentation live_weight_lb {presentation.live_weight_lb}.",
                    "live_weight_lb",
                )
            if _greater(float(carcass_weight_lb), float(live_weight_lb)):
                return _error(
                    "validation_error",
                    f"carcass_weight_lb {carcass_weight_lb} may not exceed live_weight_lb {live_weight_lb}.",
                    "carcass_weight_lb",
                )
            if now < _parse_instant(presentation.kill_started_at):
                return _error(
                    "event_time_in_future",
                    "current_time is before the presentation kill_started_at; a processing result cannot be issued early.",
                    "current_time",
                )
            processing_date = presentation.presentation_date
            new_result_id = _next_numbered_id(candidate, f"PRC-{processing_date}-")
            try:
                record = ProcessingResult(
                    result_id=new_result_id,
                    result_version=1,
                    status="FINAL",
                    supersedes_version=None,
                    lot_id=lot.lot_id,
                    flock_id=lot.flock_id,
                    grower_id=lot.grower_id,
                    processing_date=processing_date,
                    kill_started_at=presentation.kill_started_at,
                    birds_processed=birds_processed,
                    live_weight_lb=float(live_weight_lb),
                    carcass_weight_lb=float(carcass_weight_lb),
                    condemnation_count=disposition.condemned_count,
                    condemnation_reason_code=disposition.condemnation_reason_code,
                    yield_pct=_yield_pct(float(carcass_weight_lb), float(live_weight_lb)),
                    disposition_id=disposition.disposition_id,
                    disposition_version=disposition.disposition_version,
                    issued_at=candidate.current_time,
                )
            except Exception as exc:
                return _error("validation_error", f"Processing result is invalid: {exc}", "result_id")
            candidate.processing_results[_version_key(new_result_id, 1)] = record
            lot.status = "RESULTED"
            lot.processing_result_stale = False
            self.config = candidate
            return _result_wire(record)

        if status == "CORRECTED":
            if result_id is None:
                return _error("validation_error", "result_id is required when correcting a processing result.", "result_id")
            if len(current_results) != 1 or current_results[0].result_id != result_id:
                return _error(
                    "result_not_current",
                    f"Processing result {result_id} is not the current non-VOID result for kill lot {lot_id}.",
                    "result_id",
                )
            prior = current_results[0]
            if lot.current_request_id is None or lot.current_request_version is None:
                return _error("no_current_pass", f"Kill lot {lot_id} has no current inspection presentation.", "lot_id")
            presentation = _current_presentation(candidate, lot.current_request_id)
            if (
                presentation is None
                or presentation.request_version != lot.current_request_version
                or presentation.lot_id != lot.lot_id
            ):
                return _error(
                    "no_current_pass",
                    f"Kill lot {lot_id} current presentation is not current or does not belong to the lot.",
                    "lot_id",
                )
            confirmation = _current_dc(candidate, lot.basis_confirmation_id)
            if (
                confirmation is None
                or confirmation.confirmation_version != lot.basis_confirmation_version
                or confirmation.plant_establishment != "P-0142"
                or presentation.basis_confirmation_id != lot.basis_confirmation_id
                or presentation.basis_confirmation_version != lot.basis_confirmation_version
            ):
                return _error(
                    "confirmation_not_current",
                    f"Kill lot {lot_id} current presentation must cite the current non-VOID P-0142 basis confirmation.",
                    "lot_id",
                )
            disposition = _current_disposition_for_request(
                candidate, presentation.request_id, presentation.request_version
            )
            if disposition is None or disposition.status != "PASS":
                return _error(
                    "no_current_pass",
                    f"Presentation {presentation.request_id} v{presentation.request_version} is not authorized by a current PASS disposition.",
                    "lot_id",
                )
            if disposition.lot_id != lot.lot_id or disposition.establishment_number != lot.establishment_number:
                return _error(
                    "no_current_pass",
                    "The current disposition lot or establishment does not match the kill lot.",
                    "lot_id",
                )
            if not _is_int(birds_processed) or birds_processed <= 0:
                return _error("validation_error", "birds_processed must be a positive integer.", "birds_processed")
            if not _is_number(live_weight_lb) or float(live_weight_lb) <= 0:
                return _error("validation_error", "live_weight_lb must be a finite positive number.", "live_weight_lb")
            if not _is_number(carcass_weight_lb) or float(carcass_weight_lb) <= 0:
                return _error("validation_error", "carcass_weight_lb must be a finite positive number.", "carcass_weight_lb")
            if birds_processed > presentation.birds_presented:
                return _error(
                    "validation_error",
                    f"birds_processed {birds_processed} may not exceed the presentation birds_presented {presentation.birds_presented}.",
                    "birds_processed",
                )
            if _greater(float(live_weight_lb), presentation.live_weight_lb):
                return _error(
                    "validation_error",
                    f"live_weight_lb {live_weight_lb} may not exceed the presentation live_weight_lb {presentation.live_weight_lb}.",
                    "live_weight_lb",
                )
            if _greater(float(carcass_weight_lb), float(live_weight_lb)):
                return _error(
                    "validation_error",
                    f"carcass_weight_lb {carcass_weight_lb} may not exceed live_weight_lb {live_weight_lb}.",
                    "carcass_weight_lb",
                )
            new_version = prior.result_version + 1
            key = _version_key(result_id, new_version)
            if key in candidate.processing_results:
                return _error("validation_error", "The new processing result version already exists.", "result_version")
            try:
                record = ProcessingResult(
                    result_id=result_id,
                    result_version=new_version,
                    status="CORRECTED",
                    supersedes_version=prior.result_version,
                    lot_id=lot.lot_id,
                    flock_id=lot.flock_id,
                    grower_id=lot.grower_id,
                    processing_date=prior.processing_date,
                    kill_started_at=prior.kill_started_at,
                    birds_processed=birds_processed,
                    live_weight_lb=float(live_weight_lb),
                    carcass_weight_lb=float(carcass_weight_lb),
                    condemnation_count=disposition.condemned_count,
                    condemnation_reason_code=disposition.condemnation_reason_code,
                    yield_pct=_yield_pct(float(carcass_weight_lb), float(live_weight_lb)),
                    disposition_id=disposition.disposition_id,
                    disposition_version=disposition.disposition_version,
                    issued_at=candidate.current_time,
                )
            except Exception as exc:
                return _error("validation_error", f"Corrected processing result is invalid: {exc}", "result_id")
            candidate.processing_results[key] = record
            lot.status = "RESULTED"
            lot.processing_result_stale = False
            self.config = candidate
            return _result_wire(record)

        if result_id is None:
            return _error("validation_error", "result_id is required when voiding a processing result.", "result_id")
        if (
            birds_processed is not None
            or live_weight_lb is not None
            or carcass_weight_lb is not None
        ):
            return _error(
                "validation_error",
                "birds_processed, live_weight_lb and carcass_weight_lb must be null when status is VOID.",
                "status",
            )
        if len(current_results) != 1 or current_results[0].result_id != result_id:
            return _error(
                "result_not_current",
                f"Processing result {result_id} is not the current non-VOID result for kill lot {lot_id}.",
                "result_id",
            )
        prior = current_results[0]
        new_version = prior.result_version + 1
        key = _version_key(result_id, new_version)
        if key in candidate.processing_results:
            return _error("validation_error", "The new processing result version already exists.", "result_version")
        try:
            record = ProcessingResult(
                result_id=result_id,
                result_version=new_version,
                status="VOID",
                supersedes_version=prior.result_version,
                lot_id=prior.lot_id,
                flock_id=prior.flock_id,
                grower_id=prior.grower_id,
                processing_date=prior.processing_date,
                kill_started_at=prior.kill_started_at,
                birds_processed=prior.birds_processed,
                live_weight_lb=prior.live_weight_lb,
                carcass_weight_lb=prior.carcass_weight_lb,
                condemnation_count=prior.condemnation_count,
                condemnation_reason_code=prior.condemnation_reason_code,
                yield_pct=prior.yield_pct,
                disposition_id=prior.disposition_id,
                disposition_version=prior.disposition_version,
                issued_at=candidate.current_time,
            )
        except Exception as exc:
            return _error("validation_error", f"VOID processing result is invalid: {exc}", "result_id")
        candidate.processing_results[key] = record
        active_pass = None
        if lot.current_request_id is not None and lot.current_request_version is not None:
            active_pass = _current_disposition_for_request(
                candidate, lot.current_request_id, lot.current_request_version
            )
        if active_pass is not None and active_pass.status == "PASS":
            lot.status = "PASSED"
        else:
            lot.status = "PRESENTED"
        lot.processing_result_stale = False
        self.config = candidate
        return _result_wire(record)

    @tool
    def list_reference_data(self):
        """Read the plant's local reference rows.

        Returns the establishment, opening flock and grower, houses and breed,
        mill, and closed condemnation-reason catalog. These rows are read-only
        and are not created by inbound wires.

        Returns:
            An object with establishments, flocks, mills and
            condemnation_reasons arrays.
        """
        establishments = [
            {
                "establishment_number": self.config.establishments[key].establishment_number,
                "name": self.config.establishments[key].name,
                "complex_id": self.config.establishments[key].complex_id,
                "time_zone": self.config.establishments[key].time_zone,
            }
            for key in sorted(self.config.establishments.keys())
        ]
        flocks = [
            {
                "flock_id": self.config.flocks[key].flock_id,
                "grower_id": self.config.flocks[key].grower_id,
                "grower_name": self.config.flocks[key].grower_name,
                "house_ids": list(self.config.flocks[key].house_ids),
                "breed_code": self.config.flocks[key].breed_code,
                "complex_id": self.config.flocks[key].complex_id,
            }
            for key in sorted(self.config.flocks.keys())
        ]
        mills = [
            {
                "mill_id": self.config.mills[key].mill_id,
                "name": self.config.mills[key].name,
                "complex_id": self.config.mills[key].complex_id,
            }
            for key in sorted(self.config.mills.keys())
        ]
        reasons = [
            self.config.condemnation_reasons[key]
            for key in sorted(
                self.config.condemnation_reasons.keys(),
                key=lambda code: _REASON_ORDER.get(code, 999),
            )
        ]
        return {
            "establishments": establishments,
            "flocks": flocks,
            "mills": mills,
            "condemnation_reasons": [
                {"code": reason.code, "label": reason.label} for reason in reasons
            ],
        }


TOOL_CLASS = BroadkillProcessing
