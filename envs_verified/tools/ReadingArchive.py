"""ReadingArchive: the meter-data archive of Larkin Municipal Utilities' MeterLab.

Publishes numbered, immutable extraction versions of one commercial meter's stored
15-minute interval reads, scoped by meter serial, quantity code and an
America/Chicago date window. The archive records reading facts and quality
provenance only; it makes no accuracy, tolerance or maintenance statement.
"""

import hashlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is normally present
    from zoneinfo import ZoneInfo

    _CHICAGO_ZONE = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO_ZONE = None

_TIME_ZONE_NAME = "America/Chicago"
_MILLI = Decimal("0.001")
_INTERVAL_SECONDS = 900
_QUALITY_FLAGS = ("VALID", "ESTIMATED")
_MAX_LOCAL_DATES = 31


# ---------------------------------------------------------------------------
# time helpers (America/Chicago; July 2026 is CDT, UTC-05:00)
# ---------------------------------------------------------------------------


def _nth_sunday(year: int, month: int, nth: int) -> int:
    first = date(year, month, 1)
    first_sunday = 1 + (6 - first.weekday()) % 7
    return first_sunday + 7 * (nth - 1)


def _manual_chicago_offset(utc_dt: datetime) -> int:
    year = utc_dt.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2), 2, 0) + timedelta(hours=6)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1), 2, 0) + timedelta(hours=5)
    naive = utc_dt.replace(tzinfo=None)
    return -5 * 3600 if dst_start <= naive < dst_end else -6 * 3600


def _chicago_dt(utc_dt: datetime) -> datetime:
    """Render a UTC instant as an America/Chicago wall clock with explicit offset."""
    if _CHICAGO_ZONE is not None:
        return utc_dt.astimezone(_CHICAGO_ZONE)
    return utc_dt.astimezone(timezone(timedelta(seconds=_manual_chicago_offset(utc_dt))))


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_local(dt: datetime) -> str:
    return _chicago_dt(dt).isoformat()


def _parse_instant(text: str) -> datetime:
    value = text
    if value.endswith("Z") or value.endswith("z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_offset(delta: timedelta) -> str:
    total = int(delta.total_seconds())
    sign = "-" if total < 0 else "+"
    total = abs(total)
    return "%s%02d:%02d" % (sign, total // 3600, (total % 3600) // 60)


def _value_text(value: float) -> str:
    return format(Decimal(str(value)).quantize(_MILLI, rounding=ROUND_HALF_UP), "f")


def _sum_values(values: List[float]) -> float:
    total = Decimal("0")
    for value in values:
        total += Decimal(str(value))
    return float(total.quantize(_MILLI, rounding=ROUND_HALF_UP))


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))


class ArchiveError(Exception):
    """A controlled refusal carrying the archive's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None,
                 details: Optional[Dict[str, object]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.details = details

    def to_dict(self) -> dict:
        body: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        if self.details:
            for key in self.details:
                body[key] = self.details[key]
        return {"error": body}


def _parse_local_bound(raw: object, field: str) -> datetime:
    """Parse an America/Chicago wall clock carrying the offset in effect at that instant."""
    if not isinstance(raw, str):
        raise ArchiveError(
            "INVALID_TIMESTAMP",
            "%s must be an ISO-8601 America/Chicago wall clock string with an explicit offset, "
            "e.g. 2026-07-06T00:00:00-05:00." % field,
            field,
        )
    text = raw.strip()
    if text.endswith("Z") or text.endswith("z"):
        raise ArchiveError(
            "OFFSET_MISMATCH",
            "%s must carry the America/Chicago UTC offset in effect at that instant (-05:00 in "
            "July), not a UTC 'Z' designator." % field,
            field,
        )
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ArchiveError(
            "INVALID_TIMESTAMP",
            "%s is not a valid ISO-8601 date-time with offset: %r." % (field, raw),
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ArchiveError(
            "OFFSET_MISMATCH",
            "%s carries no explicit UTC offset; supply the America/Chicago offset in effect, "
            "e.g. -05:00." % field,
            field,
        )
    utc = parsed.astimezone(timezone.utc)
    local = _chicago_dt(utc)
    if parsed.utcoffset() != local.utcoffset():
        raise ArchiveError(
            "OFFSET_MISMATCH",
            "Offset %s is not the America/Chicago offset in effect at %s; use %s."
            % (
                _format_offset(parsed.utcoffset()),
                parsed.replace(tzinfo=None).isoformat(),
                _format_offset(local.utcoffset()),
            ),
            field,
        )
    if parsed.replace(tzinfo=None) != local.replace(tzinfo=None):
        raise ArchiveError(
            "INVALID_TIMESTAMP",
            "%s names a local time that does not exist in America/Chicago (daylight-saving "
            "transition)." % field,
            field,
        )
    return utc


def _expected_starts(start_utc: datetime, end_utc: datetime) -> List[datetime]:
    """900 s grid points (start-labeled intervals) inside the inclusive window."""
    first_ts = int(start_utc.timestamp())
    aligned = first_ts + (-first_ts) % _INTERVAL_SECONDS
    limit = int(end_utc.timestamp())
    instants: List[datetime] = []
    current = aligned
    while current <= limit:
        instants.append(datetime.fromtimestamp(current, timezone.utc))
        current += _INTERVAL_SECONDS
    return instants


def _parse_local_date(raw: object) -> str:
    if not isinstance(raw, str):
        raise ArchiveError(
            "INVALID_DATE", "local_date must be a YYYY-MM-DD America/Chicago calendar date.",
            "local_date")
    text = raw.strip()
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise ArchiveError(
            "INVALID_DATE",
            "local_date must be a YYYY-MM-DD America/Chicago calendar date, got %r." % (raw,),
            "local_date")
    if parsed.isoformat() != text:
        raise ArchiveError(
            "INVALID_DATE",
            "local_date must serialize back exactly as YYYY-MM-DD, got %r." % (raw,),
            "local_date")
    return parsed.isoformat()


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------


AUTHORING_POLICY = {
    "seed": ["/meters", "/interval_readings"],
    "advance": [],
    "protected": [
        "/current_time",
        "/meters/*/meter_serial",
        "/extraction_versions",
        "/version_rows",
        "/lineage_version_counters",
    ],
    "collections": {},
}


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------


class MeterRegister(BaseModel):
    channel_id: int = Field(description="Archive channel id of the register.")
    quantity_code: Literal["KWH", "KW"] = Field(description="Programmed quantity code.")
    unit: Literal["kWh", "kW"] = Field(description="Engineering unit of the register values.")
    value_decimals: int = Field(default=3, ge=0)
    unit_multiplier: int = Field(gt=0, description="Pulse-to-engineering-unit multiplier.")
    interval_length_seconds: int = Field(default=900, gt=0)
    coverage_start_local: str = Field(description="First interval start held, local with offset.")
    coverage_end_local: str = Field(description="Exclusive end of held coverage, local with offset.")


class MeterArchiveRecord(BaseModel):
    meter_serial: str
    account_id: str
    customer_name: str
    service_address: str
    phase: Literal["THREE_PHASE"]
    commodity: Literal["ELECTRICITY"]
    registers: List[MeterRegister]


class IntervalReading(BaseModel):
    reading_id: str
    meter_serial: str
    channel_id: int
    quantity_code: Literal["KWH", "KW"]
    interval_length_seconds: int = 900
    interval_start_utc: str
    interval_end_utc: str
    interval_start_local: str
    interval_end_local: str
    value: float = Field(ge=0)
    quality: Literal["VALID", "ESTIMATED"]


class FrozenReading(BaseModel):
    sequence: int = Field(ge=1)
    local_date: str
    interval_start_utc: str
    interval_end_utc: str
    interval_start_local: str
    interval_end_local: str
    value: float = Field(ge=0)
    quality: Literal["VALID", "ESTIMATED"]


class DailyTotal(BaseModel):
    local_date: str
    quantity_code: Literal["KWH", "KW"]
    total_kwh: Optional[float] = None
    peak_kw: Optional[float] = None
    peak_interval_start_local: Optional[str] = None
    peak_interval_end_local: Optional[str] = None
    valid_count: int = Field(ge=0)
    estimated_count: int = Field(ge=0)


class WindowTotal(BaseModel):
    total_kwh: Optional[float] = None
    peak_kw: Optional[float] = None
    peak_interval_start_local: Optional[str] = None
    peak_interval_end_local: Optional[str] = None


class ExtractionVersion(BaseModel):
    extraction_reference: str
    version_number: int = Field(ge=1)
    meter_serial: str
    account_id: str
    quantity_code: Literal["KWH", "KW"]
    channel_id: int
    unit: Literal["kWh", "kW"]
    interval_length_seconds: int
    window_start_local: str
    window_start_utc: str
    window_end_local: str
    window_end_utc: str
    reason_code: Literal["BILLING_DISPUTE"]
    external_reference: Optional[str] = None
    published_at_utc: str
    published_at_local: str
    published_by: str = "METER_DATA_ARCHIVIST"
    interval_count: int = Field(ge=0)
    valid_count: int = Field(ge=0)
    estimated_count: int = Field(ge=0)
    window_total: WindowTotal
    daily_totals: List[DailyTotal]
    content_digest: str


# ---------------------------------------------------------------------------
# opening fixtures: one commercial meter, 1 June - 20 July 2026, 15-minute reads
# ---------------------------------------------------------------------------

_FIXTURE_SERIAL = "M-44871"
_FIXTURE_COVERAGE_START = "2026-06-01T00:00:00-05:00"
_FIXTURE_COVERAGE_END = "2026-07-20T00:00:00-05:00"
_FIXTURE_FIRST_LOCAL_DATE = date(2026, 6, 1)
_FIXTURE_DAYS = 49
_ESTIMATED_SLOTS = {
    (date(2026, 7, 11), 8),
    (date(2026, 7, 11), 9),
    (date(2026, 7, 11), 10),
    (date(2026, 7, 11), 11),
    (date(2026, 7, 17), 53),
}


def _kwh_milli(day_index: int, interval_index: int) -> int:
    """Deterministic bakery load shape; thousandths of a kWh."""
    slot = day_index * 96 + interval_index
    noise = (slot * 2654435761 + 12345) % 2097152
    milli = 6800 + (noise % 1600)
    hour = interval_index // 4
    if 5 <= hour < 19:
        milli += 1200
    elif hour >= 22 or hour < 5:
        milli -= 1400
    return milli


def _build_fixture_meters() -> Dict[str, MeterArchiveRecord]:
    register_kwh = MeterRegister(
        channel_id=1,
        quantity_code="KWH",
        unit="kWh",
        value_decimals=3,
        unit_multiplier=40,
        interval_length_seconds=900,
        coverage_start_local=_FIXTURE_COVERAGE_START,
        coverage_end_local=_FIXTURE_COVERAGE_END,
    )
    register_kw = MeterRegister(
        channel_id=2,
        quantity_code="KW",
        unit="kW",
        value_decimals=3,
        unit_multiplier=40,
        interval_length_seconds=900,
        coverage_start_local=_FIXTURE_COVERAGE_START,
        coverage_end_local=_FIXTURE_COVERAGE_END,
    )
    record = MeterArchiveRecord(
        meter_serial=_FIXTURE_SERIAL,
        account_id="SVC-20418",
        customer_name="Prairie Mills Bakery",
        service_address="418 Mill Race Road, Larkin, IA 50111",
        phase="THREE_PHASE",
        commodity="ELECTRICITY",
        registers=[register_kwh, register_kw],
    )
    return {record.meter_serial: record}


def _build_fixture_readings() -> Dict[str, IntervalReading]:
    readings: Dict[str, IntervalReading] = {}
    start_utc = datetime(2026, 6, 1, 5, 0, 0, tzinfo=timezone.utc)
    total = _FIXTURE_DAYS * 96
    channels = ((1, "KWH", 1), (2, "KW", 4))
    for channel_id, quantity_code, factor in channels:
        for slot in range(total):
            day_index, interval_index = divmod(slot, 96)
            start = start_utc + timedelta(minutes=15 * slot)
            end = start + timedelta(minutes=15)
            local_start = _chicago_dt(start)
            local_end = _chicago_dt(end)
            local_day = _FIXTURE_FIRST_LOCAL_DATE + timedelta(days=day_index)
            if (local_day, interval_index) in _ESTIMATED_SLOTS:
                milli = (6800 + (interval_index % 4) * 100) * factor
                quality = "ESTIMATED"
            else:
                milli = _kwh_milli(day_index, interval_index) * factor
                quality = "VALID"
            start_iso = _iso_utc(start)
            reading = IntervalReading(
                reading_id="%s|%d|%s" % (_FIXTURE_SERIAL, channel_id, start_iso),
                meter_serial=_FIXTURE_SERIAL,
                channel_id=channel_id,
                quantity_code=quantity_code,
                interval_length_seconds=900,
                interval_start_utc=start_iso,
                interval_end_utc=_iso_utc(end),
                interval_start_local=local_start.isoformat(),
                interval_end_local=local_end.isoformat(),
                value=float(Decimal(milli) / Decimal(1000)),
                quality=quality,
            )
            readings[reading.reading_id] = reading
    return readings


class ReadingArchiveState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00")
    time_zone: str = Field(default=_TIME_ZONE_NAME)
    meters: Dict[str, MeterArchiveRecord] = Field(default_factory=_build_fixture_meters)
    interval_readings: Dict[str, IntervalReading] = Field(default_factory=_build_fixture_readings)
    extraction_versions: Dict[str, ExtractionVersion] = Field(default_factory=dict)
    version_rows: Dict[str, List[FrozenReading]] = Field(default_factory=dict)
    lineage_version_counters: Dict[str, int] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# authoring validation
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot see: reading/register links and frozen history."""
    meters = after.get("meters") or {}
    registers: Dict[tuple, dict] = {}
    for serial, meter in meters.items():
        for register in meter.get("registers") or []:
            registers[(serial, register.get("quantity_code"))] = register

    for key, row in (after.get("interval_readings") or {}).items():
        serial = row.get("meter_serial")
        quantity = row.get("quantity_code")
        register = registers.get((serial, quantity))
        if register is None:
            raise ValueError(
                "interval_readings[%s]: meter_serial/quantity_code %r/%r names no programmed "
                "register; accepted values are the registers of meter %r."
                % (key, serial, quantity, serial)
            )
        if int(register.get("channel_id", -1)) != int(row.get("channel_id", -2)):
            raise ValueError(
                "interval_readings[%s].channel_id is %r but the %s register of meter %r is "
                "channel %r." % (key, row.get("channel_id"), quantity, serial,
                                 register.get("channel_id"))
            )
        if not isinstance(row.get("quality"), str) or row.get("quality") not in _QUALITY_FLAGS:
            raise ValueError(
                "interval_readings[%s].quality is %r; accepted values are VALID and ESTIMATED."
                % (key, row.get("quality"))
            )
        value = row.get("value")
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
            raise ValueError(
                "interval_readings[%s].value is %r; accepted values are non-negative numbers."
                % (key, value)
            )
        if Decimal(str(value)) != Decimal(str(value)).quantize(_MILLI):
            raise ValueError(
                "interval_readings[%s].value is %r; accepted values carry at most 3 decimals."
                % (key, value)
            )
        try:
            start = _parse_instant(row.get("interval_start_utc"))
            end = _parse_instant(row.get("interval_end_utc"))
            local_start = _parse_instant(row.get("interval_start_local"))
        except (TypeError, ValueError):
            raise ValueError(
                "interval_readings[%s] interval_start_utc / interval_end_utc / "
                "interval_start_local must be ISO-8601 instants with an offset." % key
            )
        if end - start != timedelta(seconds=register.get("interval_length_seconds", 900)):
            raise ValueError(
                "interval_readings[%s] spans %s but register %s uses %s-second intervals."
                % (key, end - start, quantity, register.get("interval_length_seconds", 900))
            )
        if local_start != start:
            raise ValueError(
                "interval_readings[%s].interval_start_local does not denote the same instant as "
                "interval_start_utc." % key
            )

    before_versions = before.get("extraction_versions") or {}
    after_versions = after.get("extraction_versions") or {}
    for reference, version in before_versions.items():
        if reference not in after_versions:
            raise ValueError(
                "extraction_versions[%s] may not be withdrawn or deleted; published versions are "
                "immutable." % reference
            )
        if after_versions[reference] != version:
            raise ValueError(
                "extraction_versions[%s] may not be edited; publish a new version instead."
                % reference
            )
    version_rows = after.get("version_rows") or {}
    for reference, version in after_versions.items():
        rows = version_rows.get(reference) or []
        if len(rows) != version.get("interval_count"):
            raise ValueError(
                "extraction_versions[%s].interval_count is %r but version_rows holds %d rows."
                % (reference, version.get("interval_count"), len(rows))
            )
        if version.get("valid_count", 0) + version.get("estimated_count", 0) != version.get(
                "interval_count"):
            raise ValueError(
                "extraction_versions[%s] valid_count + estimated_count must equal "
                "interval_count (%r)." % (reference, version.get("interval_count"))
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class ReadingArchive:
    """The MeterLab meter-data archive: immutable, numbered extraction versions."""

    def __init__(self, config: dict):
        self.config = ReadingArchiveState(**config)

    # -- shared helpers ----------------------------------------------------

    def _meter(self, meter_serial: object) -> MeterArchiveRecord:
        if not isinstance(meter_serial, str) or not meter_serial.strip():
            raise ArchiveError(
                "METER_NOT_FOUND",
                "meter_serial must be a non-empty string such as M-44871.",
                "meter_serial",
            )
        record = self.config.meters.get(meter_serial)
        if record is None:
            raise ArchiveError(
                "METER_NOT_FOUND",
                "No meter archive record exists for serial %r." % (meter_serial,),
                "meter_serial",
            )
        return record

    def _register(self, record: MeterArchiveRecord, quantity_code: object) -> MeterRegister:
        if not isinstance(quantity_code, str):
            raise ArchiveError(
                "QUANTITY_NOT_PROGRAMMED",
                "quantity_code must be one of the programmed register codes: %s."
                % ", ".join(r.quantity_code for r in record.registers),
                "quantity_code",
            )
        for register in record.registers:
            if register.quantity_code == quantity_code:
                return register
        raise ArchiveError(
            "QUANTITY_NOT_PROGRAMMED",
            "Meter %s has no %s register; programmed registers: %s."
            % (record.meter_serial, quantity_code,
               ", ".join(r.quantity_code for r in record.registers)),
            "quantity_code",
        )

    def _check_interval_length(self, register: MeterRegister, interval_length_seconds: object) -> None:
        if isinstance(interval_length_seconds, bool) or not isinstance(interval_length_seconds, int):
            raise ArchiveError(
                "INVALID_INTERVAL_LENGTH",
                "interval_length_seconds must be the integer %d for the %s register."
                % (register.interval_length_seconds, register.quantity_code),
                "interval_length_seconds",
            )
        if interval_length_seconds != register.interval_length_seconds:
            raise ArchiveError(
                "INVALID_INTERVAL_LENGTH",
                "interval_length_seconds must equal the %s register interval length of %d seconds."
                % (register.quantity_code, register.interval_length_seconds),
                "interval_length_seconds",
            )

    def _scope(self, meter_serial: object, quantity_code: object,
               window_start_local: object, window_end_local: object,
               interval_length_seconds: object) -> dict:
        record = self._meter(meter_serial)
        register = self._register(record, quantity_code)
        self._check_interval_length(register, interval_length_seconds)
        start_utc = _parse_local_bound(window_start_local, "window_start_local")
        end_utc = _parse_local_bound(window_end_local, "window_end_local")
        if end_utc < start_utc:
            raise ArchiveError(
                "WINDOW_INVERTED",
                "window_end_local %r resolves to %s, before window_start_local %r (%s)."
                % (window_end_local, _iso_utc(end_utc), window_start_local, _iso_utc(start_utc)),
                "window_end_local",
            )
        start_local = _chicago_dt(start_utc)
        end_local = _chicago_dt(end_utc)
        local_date_count = (end_local.date() - start_local.date()).days + 1
        if local_date_count > _MAX_LOCAL_DATES:
            raise ArchiveError(
                "WINDOW_TOO_LONG",
                "The window spans %d America/Chicago local dates (%s through %s); the maximum is %d."
                % (local_date_count, start_local.date(), end_local.date(), _MAX_LOCAL_DATES),
                "window_end_local",
            )
        return {
            "meter": record,
            "register": register,
            "start_utc": start_utc,
            "end_utc": end_utc,
            "start_utc_iso": _iso_utc(start_utc),
            "end_utc_iso": _iso_utc(end_utc),
            "start_local_iso": _iso_local(start_utc),
            "end_local_iso": _iso_local(end_utc),
            "local_date_count": local_date_count,
        }

    def _scan_window(self, scope: dict) -> dict:
        prefix = "%s|%d|" % (scope["meter"].meter_serial, scope["register"].channel_id)
        start_iso = scope["start_utc_iso"]
        end_iso = scope["end_utc_iso"]
        present: Dict[str, IntervalReading] = {}
        for key, row in self.config.interval_readings.items():
            if not key.startswith(prefix):
                continue
            if start_iso <= row.interval_start_utc <= end_iso:
                present[row.interval_start_utc] = row
        rows = sorted(present.values(), key=lambda r: r.interval_start_utc)
        valid_count = sum(1 for r in rows if r.quality == "VALID")
        estimated_count = len(rows) - valid_count
        runs: List[tuple] = []
        missing_count = 0
        run_start = None
        run_end = None
        for instant in _expected_starts(scope["start_utc"], scope["end_utc"]):
            iso = _iso_utc(instant)
            if iso in present:
                if run_start is not None:
                    runs.append((run_start, run_end))
                    run_start = None
                    run_end = None
                continue
            missing_count += 1
            if run_start is None:
                run_start = instant
            run_end = instant
        if run_start is not None:
            runs.append((run_start, run_end))
        gaps = [
            {
                "gap_start_local": _iso_local(first),
                "gap_end_local": _iso_local(last + timedelta(seconds=_INTERVAL_SECONDS)),
                "missing_interval_count": int((last - first).total_seconds() // _INTERVAL_SECONDS) + 1,
            }
            for first, last in runs
        ]
        return {
            "rows": rows,
            "interval_count": len(rows),
            "valid_count": valid_count,
            "estimated_count": estimated_count,
            "missing_count": missing_count,
            "gaps": gaps,
            "first_interval_start_local": rows[0].interval_start_local if rows else None,
            "last_interval_start_local": rows[-1].interval_start_local if rows else None,
        }

    def _freeze_rows(self, rows: List[IntervalReading]) -> List[FrozenReading]:
        frozen: List[FrozenReading] = []
        per_date: Dict[str, int] = {}
        for row in rows:
            local_date = _chicago_dt(_parse_instant(row.interval_start_utc)).date().isoformat()
            per_date[local_date] = per_date.get(local_date, 0) + 1
            frozen.append(
                FrozenReading(
                    sequence=per_date[local_date],
                    local_date=local_date,
                    interval_start_utc=row.interval_start_utc,
                    interval_end_utc=row.interval_end_utc,
                    interval_start_local=row.interval_start_local,
                    interval_end_local=row.interval_end_local,
                    value=row.value,
                    quality=row.quality,
                )
            )
        return frozen

    @staticmethod
    def _content_digest(meter_serial: str, channel_id: int, rows: List[FrozenReading]) -> str:
        digest = hashlib.sha256()
        digest.update(("%s|%d\n" % (meter_serial, channel_id)).encode("utf-8"))
        for row in rows:
            digest.update(
                ("%s|%s|%s\n" % (row.interval_start_utc, _value_text(row.value), row.quality))
                .encode("utf-8")
            )
        return "sha256:" + digest.hexdigest()

    @staticmethod
    def _peak(rows: List[FrozenReading]) -> Optional[FrozenReading]:
        best: Optional[FrozenReading] = None
        best_value: Optional[Decimal] = None
        for row in rows:
            value = _decimal(row.value)
            if best_value is None or value > best_value:
                best = row
                best_value = value
        return best

    def _daily_totals(self, rows: List[FrozenReading], quantity_code: str) -> List[DailyTotal]:
        by_date: Dict[str, List[FrozenReading]] = {}
        for row in rows:
            by_date.setdefault(row.local_date, []).append(row)
        totals: List[DailyTotal] = []
        for local_date in sorted(by_date):
            day_rows = by_date[local_date]
            valid_count = sum(1 for r in day_rows if r.quality == "VALID")
            estimated_count = len(day_rows) - valid_count
            if quantity_code == "KWH":
                totals.append(
                    DailyTotal(
                        local_date=local_date,
                        quantity_code="KWH",
                        total_kwh=_sum_values([r.value for r in day_rows]),
                        valid_count=valid_count,
                        estimated_count=estimated_count,
                    )
                )
            else:
                peak = self._peak(day_rows)
                totals.append(
                    DailyTotal(
                        local_date=local_date,
                        quantity_code="KW",
                        peak_kw=peak.value if peak else None,
                        peak_interval_start_local=peak.interval_start_local if peak else None,
                        peak_interval_end_local=peak.interval_end_local if peak else None,
                        valid_count=valid_count,
                        estimated_count=estimated_count,
                    )
                )
        return totals

    def _window_total(self, rows: List[FrozenReading], quantity_code: str) -> WindowTotal:
        if quantity_code == "KWH":
            return WindowTotal(total_kwh=_sum_values([r.value for r in rows]))
        peak = self._peak(rows)
        return WindowTotal(
            peak_kw=peak.value if peak else None,
            peak_interval_start_local=peak.interval_start_local if peak else None,
            peak_interval_end_local=peak.interval_end_local if peak else None,
        )

    def _lineage(self, meter_serial: str, quantity_code: str) -> str:
        return "%s:%s" % (meter_serial, quantity_code)

    def _next_version_number(self, lineage: str, meter_serial: str, quantity_code: str) -> int:
        highest = self.config.lineage_version_counters.get(lineage, 0)
        for version in self.config.extraction_versions.values():
            if version.meter_serial == meter_serial and version.quantity_code == quantity_code:
                highest = max(highest, version.version_number)
        number = highest + 1
        while self._reference(meter_serial, quantity_code, number) in self.config.extraction_versions:
            number += 1
        return number

    @staticmethod
    def _reference(meter_serial: str, quantity_code: str, number: int) -> str:
        return "EX-%s-%s-%02d" % (meter_serial, quantity_code, number)

    def _find_identical(self, scope: dict, digest: str) -> Optional[str]:
        meter = scope["meter"]
        register = scope["register"]
        for version in sorted(self.config.extraction_versions.values(),
                              key=lambda v: v.version_number):
            if version.meter_serial != meter.meter_serial:
                continue
            if version.quantity_code != register.quantity_code:
                continue
            if version.window_start_utc != scope["start_utc_iso"]:
                continue
            if version.window_end_utc != scope["end_utc_iso"]:
                continue
            if version.content_digest == digest:
                return version.extraction_reference
        return None

    def _now(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time)
        except (TypeError, ValueError):
            raise ArchiveError(
                "INVALID_CLOCK",
                "The archive clock current_time is not a readable ISO-8601 instant.",
                "current_time",
            )

    @staticmethod
    def _serialize_version(version: ExtractionVersion) -> dict:
        return {
            "extraction_reference": version.extraction_reference,
            "version_number": version.version_number,
            "meter_serial": version.meter_serial,
            "account_id": version.account_id,
            "quantity_code": version.quantity_code,
            "channel_id": version.channel_id,
            "unit": version.unit,
            "interval_length_seconds": version.interval_length_seconds,
            "window_start_local": version.window_start_local,
            "window_start_utc": version.window_start_utc,
            "window_end_local": version.window_end_local,
            "window_end_utc": version.window_end_utc,
            "reason_code": version.reason_code,
            "external_reference": version.external_reference,
            "published_at_utc": version.published_at_utc,
            "published_at_local": version.published_at_local,
            "published_by": version.published_by,
            "interval_count": version.interval_count,
            "valid_count": version.valid_count,
            "estimated_count": version.estimated_count,
            "window_total": version.window_total.model_dump(exclude_none=True),
            "daily_totals": [row.model_dump(exclude_none=True) for row in version.daily_totals],
            "content_digest": version.content_digest,
        }

    # -- tools -------------------------------------------------------------

    @tool
    def lookup_meter(self, meter_serial: str, account_id: Optional[str] = None) -> dict:
        """Resolve a meter serial to the archive's meter record and its programmed registers.

        Read-only; nothing is written. The returned account, register unit, multiplier,
        interval length and coverage bounds are the values preview_extraction and
        publish_extraction validate a scope against. When account_id is supplied it must match
        the archive's own account record, which always wins.

        Args:
            meter_serial: Archive meter serial, e.g. M-44871.
            account_id: Optional caller claim for the utility account, e.g. SVC-20418; a
                mismatch with the archive record is refused with ACCOUNT_MISMATCH.

        Returns:
            The meter record: archive-owned account_id, customer_name, service_address, phase,
            commodity and one object per programmed register with channel_id, quantity_code,
            unit, value_decimals, unit_multiplier, interval_length_seconds and coverage bounds.
        """
        try:
            record = self._meter(meter_serial)
            if account_id is not None:
                if not isinstance(account_id, str):
                    raise ArchiveError(
                        "ACCOUNT_MISMATCH",
                        "account_id must be a string claim such as SVC-20418.",
                        "account_id",
                    )
                if account_id != record.account_id:
                    raise ArchiveError(
                        "ACCOUNT_MISMATCH",
                        "Supplied account %r does not match the archive record %r for meter %s; "
                        "the archive record wins."
                        % (account_id, record.account_id, record.meter_serial),
                        "account_id",
                    )
            return {
                "meter_serial": record.meter_serial,
                "account_id": record.account_id,
                "customer_name": record.customer_name,
                "service_address": record.service_address,
                "phase": record.phase,
                "commodity": record.commodity,
                "registers": [
                    {
                        "channel_id": register.channel_id,
                        "quantity_code": register.quantity_code,
                        "unit": register.unit,
                        "value_decimals": register.value_decimals,
                        "unit_multiplier": register.unit_multiplier,
                        "interval_length_seconds": register.interval_length_seconds,
                        "coverage_start_local": register.coverage_start_local,
                        "coverage_end_local": register.coverage_end_local,
                    }
                    for register in record.registers
                ],
            }
        except ArchiveError as exc:
            return exc.to_dict()

    @tool
    def preview_extraction(
        self,
        meter_serial: str,
        quantity_code: Literal["KWH", "KW"],
        window_start_local: Annotated[str, Field(
            description="Inclusive window start, America/Chicago wall clock with explicit "
                        "offset, e.g. 2026-07-06T00:00:00-05:00.",
            json_schema_extra={"format": "date-time"})],
        window_end_local: Annotated[str, Field(
            description="Inclusive window end, America/Chicago wall clock with explicit "
                        "offset, e.g. 2026-07-19T23:59:00-05:00.",
            json_schema_extra={"format": "date-time"})],
        interval_length_seconds: int = 900,
    ) -> dict:
        """Count the intervals a scope covers and report coverage gaps before publishing.

        Read-only; writes nothing and never returns interval values. The scope is validated
        exactly as publish_extraction validates it: the meter must be archived, the quantity
        must be a programmed register, the interval length must equal the register's, both
        window bounds must carry the America/Chicago offset in effect at that instant, the end
        must not precede the start, and the window may span at most 31 local dates.

        Args:
            meter_serial: Archive meter serial, e.g. M-44871.
            quantity_code: Programmed register quantity, KWH (energy) or KW (demand).
            window_start_local: Inclusive window start as an America/Chicago wall clock with
                explicit offset, e.g. 2026-07-06T00:00:00-05:00.
            window_end_local: Inclusive window end as an America/Chicago wall clock with
                explicit offset, e.g. 2026-07-19T23:59:00-05:00.
            interval_length_seconds: Interval length in seconds; 900 is the only accepted
                value.

        Returns:
            Counts (interval, VALID, ESTIMATED and local dates), first/last interval instants,
            complete, gap runs and existing_identical_version; publishable is true only when
            complete and no identical version exists.
        """
        try:
            scope = self._scope(
                meter_serial, quantity_code, window_start_local, window_end_local,
                interval_length_seconds,
            )
            scan = self._scan_window(scope)
            frozen = self._freeze_rows(scan["rows"])
            digest = self._content_digest(
                scope["meter"].meter_serial, scope["register"].channel_id, frozen)
            identical = self._find_identical(scope, digest)
            complete = scan["missing_count"] == 0
            return {
                "meter_serial": scope["meter"].meter_serial,
                "account_id": scope["meter"].account_id,
                "quantity_code": scope["register"].quantity_code,
                "channel_id": scope["register"].channel_id,
                "unit": scope["register"].unit,
                "interval_length_seconds": scope["register"].interval_length_seconds,
                "window_start_local": scope["start_local_iso"],
                "window_start_utc": scope["start_utc_iso"],
                "window_end_local": scope["end_local_iso"],
                "window_end_utc": scope["end_utc_iso"],
                "local_date_count": scope["local_date_count"],
                "interval_count": scan["interval_count"],
                "valid_count": scan["valid_count"],
                "estimated_count": scan["estimated_count"],
                "first_interval_start_local": scan["first_interval_start_local"],
                "last_interval_start_local": scan["last_interval_start_local"],
                "complete": complete,
                "gaps": scan["gaps"],
                "existing_identical_version": identical,
                "publishable": bool(complete and identical is None),
            }
        except ArchiveError as exc:
            return exc.to_dict()

    @tool
    def publish_extraction(
        self,
        meter_serial: str,
        quantity_code: Literal["KWH", "KW"],
        window_start_local: Annotated[str, Field(
            description="Inclusive window start, America/Chicago wall clock with explicit "
                        "offset, e.g. 2026-07-06T00:00:00-05:00.",
            json_schema_extra={"format": "date-time"})],
        window_end_local: Annotated[str, Field(
            description="Inclusive window end, America/Chicago wall clock with explicit "
                        "offset, e.g. 2026-07-19T23:59:00-05:00.",
            json_schema_extra={"format": "date-time"})],
        reason_code: Literal["BILLING_DISPUTE"],
        interval_length_seconds: int = 900,
        external_reference: Optional[str] = None,
    ) -> dict:
        """Publish one immutable, numbered extraction version of the scoped interval reads.

        The whole scope is re-validated from scratch and the complete frozen version is built
        before anything is installed, so every refusal is atomic: no version, no rows and no
        numbering gap. A window missing any interval is refused with SCOPE_INCOMPLETE and the
        gap runs; republishing the same resolved window with identical rows is refused with
        DUPLICATE_EXTRACTION. Version 1 is never altered by a later publication, and nothing
        published may be edited or withdrawn. The published version is the reference the
        calibration technician later reads with get_extraction_version and
        list_interval_readings.

        Args:
            meter_serial: Archive meter serial, e.g. M-44871.
            quantity_code: Programmed register quantity, KWH (energy) or KW (demand).
            window_start_local: Inclusive window start as an America/Chicago wall clock with
                explicit offset, e.g. 2026-07-06T00:00:00-05:00.
            window_end_local: Inclusive window end as an America/Chicago wall clock with
                explicit offset, e.g. 2026-07-19T23:59:00-05:00.
            reason_code: Recorded case reason; the only accepted value is BILLING_DISPUTE.
            interval_length_seconds: Interval length in seconds; 900 is the only accepted
                value.
            external_reference: Free-text downstream case reference such as BD-2026-0719,
                stored verbatim as an unverified caller claim; omit or pass null to store null.

        Returns:
            The complete published version: extraction_reference, version_number, scope, unit,
            publication stamps, interval/VALID/ESTIMATED counts, window_total, daily_totals and
            content_digest. Read its rows one local date at a time.
        """
        try:
            if not isinstance(reason_code, str) or reason_code != "BILLING_DISPUTE":
                raise ArchiveError(
                    "INVALID_REASON_CODE",
                    "reason_code must be BILLING_DISPUTE.",
                    "reason_code",
                )
            if external_reference is not None and not isinstance(external_reference, str):
                raise ArchiveError(
                    "INVALID_EXTERNAL_REFERENCE",
                    "external_reference must be a string claim such as BD-2026-0719, or null.",
                    "external_reference",
                )
            scope = self._scope(
                meter_serial, quantity_code, window_start_local, window_end_local,
                interval_length_seconds,
            )
            meter = scope["meter"]
            register = scope["register"]
            scan = self._scan_window(scope)
            if scan["missing_count"]:
                first_gap = scan["gaps"][0]
                raise ArchiveError(
                    "SCOPE_INCOMPLETE",
                    "Window is missing %d interval(s); the first gap starts %s and ends %s "
                    "(%d interval(s)). Stored %s coverage for meter %s runs %s through %s."
                    % (
                        scan["missing_count"],
                        first_gap["gap_start_local"],
                        first_gap["gap_end_local"],
                        first_gap["missing_interval_count"],
                        register.quantity_code,
                        meter.meter_serial,
                        register.coverage_start_local,
                        register.coverage_end_local,
                    ),
                    "window_end_local",
                    {"gaps": scan["gaps"], "missing_interval_count": scan["missing_count"]},
                )
            frozen = self._freeze_rows(scan["rows"])
            digest = self._content_digest(meter.meter_serial, register.channel_id, frozen)
            identical = self._find_identical(scope, digest)
            if identical is not None:
                raise ArchiveError(
                    "DUPLICATE_EXTRACTION",
                    "Version %s already freezes this exact window with identical rows; no new "
                    "version is created. Re-scope the window or wait for corrected reads."
                    % identical,
                    "window_start_local",
                    {"existing_identical_version": identical},
                )
            lineage = self._lineage(meter.meter_serial, register.quantity_code)
            version_number = self._next_version_number(
                lineage, meter.meter_serial, register.quantity_code)
            reference = self._reference(
                meter.meter_serial, register.quantity_code, version_number)
            now = self._now()
            version = ExtractionVersion(
                extraction_reference=reference,
                version_number=version_number,
                meter_serial=meter.meter_serial,
                account_id=meter.account_id,
                quantity_code=register.quantity_code,
                channel_id=register.channel_id,
                unit=register.unit,
                interval_length_seconds=register.interval_length_seconds,
                window_start_local=scope["start_local_iso"],
                window_start_utc=scope["start_utc_iso"],
                window_end_local=scope["end_local_iso"],
                window_end_utc=scope["end_utc_iso"],
                reason_code=reason_code,
                external_reference=external_reference,
                published_at_utc=_iso_utc(now),
                published_at_local=_iso_local(now),
                published_by="METER_DATA_ARCHIVIST",
                interval_count=len(frozen),
                valid_count=scan["valid_count"],
                estimated_count=scan["estimated_count"],
                window_total=self._window_total(frozen, register.quantity_code),
                daily_totals=self._daily_totals(frozen, register.quantity_code),
                content_digest=digest,
            )
            response = self._serialize_version(version)
            self.config.extraction_versions[reference] = version
            self.config.version_rows[reference] = frozen
            self.config.lineage_version_counters[lineage] = version_number
            return response
        except ArchiveError as exc:
            return exc.to_dict()

    @tool
    def get_extraction_version(self, extraction_reference: str) -> dict:
        """Resolve an extraction reference to the frozen version metadata and totals.

        Read-only; the version is never edited, recomputed or re-pointed. Use the returned
        meter_serial, account_id, quantity_code and window to key the same case downstream;
        interval rows are read one America/Chicago local date at a time with
        list_interval_readings.

        Args:
            extraction_reference: Reference returned by publish_extraction or
                list_extraction_versions, e.g. EX-M-44871-KWH-01.

        Returns:
            The version exactly as published: scope in local and UTC bounds, quantity, channel,
            unit, interval length, reason_code, external_reference, publication stamps,
            interval/VALID/ESTIMATED counts, window_total, daily_totals and content_digest.
        """
        try:
            if not isinstance(extraction_reference, str) or not extraction_reference.strip():
                raise ArchiveError(
                    "VERSION_NOT_FOUND",
                    "extraction_reference must be a published reference such as "
                    "EX-M-44871-KWH-01.",
                    "extraction_reference",
                )
            version = self.config.extraction_versions.get(extraction_reference)
            if version is None:
                raise ArchiveError(
                    "VERSION_NOT_FOUND",
                    "No extraction version is published under reference %r."
                    % (extraction_reference,),
                    "extraction_reference",
                )
            return self._serialize_version(version)
        except ArchiveError as exc:
            return exc.to_dict()

    @tool
    def list_interval_readings(
        self,
        extraction_reference: str,
        local_date: Annotated[str, Field(
            description="America/Chicago local date to read, YYYY-MM-DD, e.g. 2026-07-06.",
            json_schema_extra={"format": "date"})],
        offset: int = 0,
        limit: int = 96,
    ) -> dict:
        """Read the frozen interval rows of one published version for one local date, paged.

        Read-only; rows come from the version's frozen copy, so they can never differ from its
        counts or totals. Exactly one America/Chicago local date is required per call and a
        date not covered by the version is refused with DATE_NOT_IN_VERSION; there is no
        unscoped way to read rows or to touch the raw reading store.

        Args:
            extraction_reference: Published version reference, e.g. EX-M-44871-KWH-01.
            local_date: America/Chicago local date, YYYY-MM-DD, e.g. 2026-07-06; exactly one
                date per call.
            offset: Zero-based row offset into that date's rows; defaults to 0.
            limit: Maximum rows to return, 1-96; defaults to 96.

        Returns:
            The rows in interval-start order with sequence, UTC and local start/end instants,
            value, quality and unit, plus total_count, offset, limit, has_more and next_offset
            for the next page of the same date.
        """
        try:
            if not isinstance(extraction_reference, str) or not extraction_reference.strip():
                raise ArchiveError(
                    "VERSION_NOT_FOUND",
                    "extraction_reference must be a published reference such as "
                    "EX-M-44871-KWH-01.",
                    "extraction_reference",
                )
            version = self.config.extraction_versions.get(extraction_reference)
            if version is None:
                raise ArchiveError(
                    "VERSION_NOT_FOUND",
                    "No extraction version is published under reference %r."
                    % (extraction_reference,),
                    "extraction_reference",
                )
            day = _parse_local_date(local_date)
            if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
                raise ArchiveError(
                    "INVALID_PAGINATION",
                    "offset must be a non-negative integer row offset.",
                    "offset",
                )
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 96:
                raise ArchiveError(
                    "INVALID_PAGINATION",
                    "limit must be an integer between 1 and 96 rows.",
                    "limit",
                )
            rows = self.config.version_rows.get(extraction_reference) or []
            day_rows = [row for row in rows if row.local_date == day]
            if not day_rows:
                covered = sorted({row.local_date for row in rows})
                span = "%s through %s" % (covered[0], covered[-1]) if covered else "nothing"
                raise ArchiveError(
                    "DATE_NOT_IN_VERSION",
                    "%s is not a local date covered by version %s; that version covers %s."
                    % (day, extraction_reference, span),
                    "local_date",
                )
            page = day_rows[offset:offset + limit]
            next_offset = offset + len(page)
            has_more = next_offset < len(day_rows)
            return {
                "extraction_reference": version.extraction_reference,
                "version_number": version.version_number,
                "quantity_code": version.quantity_code,
                "unit": version.unit,
                "interval_length_seconds": version.interval_length_seconds,
                "local_date": day,
                "total_count": len(day_rows),
                "offset": offset,
                "limit": limit,
                "has_more": has_more,
                "next_offset": next_offset if has_more else None,
                "intervals": [
                    {
                        "sequence": row.sequence,
                        "interval_start_utc": row.interval_start_utc,
                        "interval_end_utc": row.interval_end_utc,
                        "interval_start_local": row.interval_start_local,
                        "interval_end_local": row.interval_end_local,
                        "value": row.value,
                        "quality": row.quality,
                        "unit": version.unit,
                    }
                    for row in page
                ],
            }
        except ArchiveError as exc:
            return exc.to_dict()

    @tool
    def list_extraction_versions(
        self,
        meter_serial: str,
        quantity_code: Literal["KWH", "KW"],
        window_start_local: Annotated[Optional[str], Field(
            default=None,
            description="Optional overlap-filter start, America/Chicago wall clock with "
                        "explicit offset; supply together with window_end_local.",
            json_schema_extra={"format": "date-time"})] = None,
        window_end_local: Annotated[Optional[str], Field(
            default=None,
            description="Optional overlap-filter end, America/Chicago wall clock with explicit "
                        "offset; supply together with window_start_local.",
            json_schema_extra={"format": "date-time"})] = None,
    ) -> dict:
        """List the published extraction versions of one meter and quantity, oldest first.

        Read-only. There is no all-meters listing: the lineage is always one meter serial plus
        one programmed quantity code. Use the returned references to re-read a version with
        get_extraction_version and list_interval_readings, to compare a re-scoped version with
        the original, or to confirm nothing else was published for that channel.

        Args:
            meter_serial: Archive meter serial, e.g. M-44871.
            quantity_code: Programmed register quantity, KWH or KW.
            window_start_local: Optional overlap-filter start as an America/Chicago wall clock
                with explicit offset; supply together with window_end_local.
            window_end_local: Optional overlap-filter end as an America/Chicago wall clock with
                explicit offset; supply together with window_start_local.

        Returns:
            meter_serial, quantity_code and total_count with a versions list ordered by
            version_number, each carrying extraction_reference, window bounds, published_at_utc,
            interval/VALID/ESTIMATED counts and window_total.
        """
        try:
            record = self._meter(meter_serial)
            register = self._register(record, quantity_code)
            filter_start = None
            filter_end = None
            if (window_start_local is None) != (window_end_local is None):
                missing = "window_end_local" if window_end_local is None else "window_start_local"
                raise ArchiveError(
                    "INVALID_WINDOW_FILTER",
                    "%s is required when the other window filter bound is supplied." % missing,
                    missing,
                )
            if window_start_local is not None and window_end_local is not None:
                filter_start = _parse_local_bound(window_start_local, "window_start_local")
                filter_end = _parse_local_bound(window_end_local, "window_end_local")
                if filter_end < filter_start:
                    raise ArchiveError(
                        "WINDOW_INVERTED",
                        "window_end_local %r resolves to %s, before window_start_local %r (%s)."
                        % (window_end_local, _iso_utc(filter_end), window_start_local,
                           _iso_utc(filter_start)),
                        "window_end_local",
                    )
            selected = [
                version for version in self.config.extraction_versions.values()
                if version.meter_serial == record.meter_serial
                and version.quantity_code == register.quantity_code
            ]
            if filter_start is not None and filter_end is not None:
                first_iso = _iso_utc(filter_start)
                last_iso = _iso_utc(filter_end)
                selected = [
                    version for version in selected
                    if version.window_start_utc <= last_iso
                    and version.window_end_utc >= first_iso
                ]
            selected.sort(key=lambda v: v.version_number)
            return {
                "meter_serial": record.meter_serial,
                "quantity_code": register.quantity_code,
                "total_count": len(selected),
                "versions": [
                    {
                        "extraction_reference": version.extraction_reference,
                        "version_number": version.version_number,
                        "window_start_local": version.window_start_local,
                        "window_end_local": version.window_end_local,
                        "published_at_utc": version.published_at_utc,
                        "interval_count": version.interval_count,
                        "valid_count": version.valid_count,
                        "estimated_count": version.estimated_count,
                        "window_total": version.window_total.model_dump(exclude_none=True),
                    }
                    for version in selected
                ],
            }
        except ArchiveError as exc:
            return exc.to_dict()


DATABASE_SCHEMA = [
    MeterRegister,
    MeterArchiveRecord,
    IntervalReading,
    FrozenReading,
    DailyTotal,
    WindowTotal,
    ExtractionVersion,
    ReadingArchiveState,
]

TOOL_CLASS = ReadingArchive
