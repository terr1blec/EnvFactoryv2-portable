"""SupplyAlerts - supplier nonconformance alert desk at Kestrel Aerostructures.

Isolated memory: the desk holds its own alert records, reference tables and append-only
reference/status history. It never reads a peer system and never enumerates its queue.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - depends on host tzdata availability
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


GENERIC_MESSAGE = (
    "The request was rejected: supply known site codes, ISO dates within the allowed "
    "window, and exact values with no blanks, partial keys or wildcard characters."
)

_LOCAL_FALLBACK_OFFSET_MINUTES = -300  # America/Chicago CDT, used only if tzdata is absent

_ALERT_ID_RE = re.compile(r"^NCR-\d{2}-\d{4}$")
_CASE_REF_RE = re.compile(r"^CASE-\d{2}-\d{4}$")
_CHANGE_REF_RE = re.compile(r"^ECN-\d{4}$")
_WILDCARDS = ("*", "?", "%")


def _clean(value: object) -> bool:
    """True only for a string that is neither blank nor a wildcard pattern."""
    if not isinstance(value, str):
        return False
    if value.strip() == "":
        return False
    return not any(char in value for char in _WILDCARDS)


def _parse_iso_date(value: object) -> Optional[date]:
    """Parse a calendar date only when it round-trips exactly as YYYY-MM-DD."""
    if not _clean(value):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _error(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _generic(field: str) -> dict:
    return _error("invalid_query", GENERIC_MESSAGE, field)


def _not_found(field: str = "alert_id") -> dict:
    return _error("alert_not_found", "No alert matches the supplied alert identifier.", field)


class ReceivingSite(BaseModel):
    """Fixed receiving-dock reference that scopes every queue query."""

    site_code: str = Field(description="Receiving site code accepted by query_alert_queue (WIC-01).")
    name: str = Field(description="Human-readable dock name.")
    location: str = Field(description="Site location text.")


class SupplierSite(BaseModel):
    """Display-name directory of supplier and process sites seen at intake.

    It is not an approved-source register: no approval, suspension or where-used status.
    """

    site_code: str = Field(description="Supplier site code accepted as a filter (S-10392 and peers).")
    name: str = Field(description="Registered trading name used as the intake display snapshot.")
    location: str = Field(description="City and state text.")


class DimensionReference(BaseModel):
    """Specification limits in millimetres for a dimension carried on an alert."""

    dimension_code: str = Field(description="Dimension code carried on an alert (DIM-07).")
    description: str = Field(description="Engineering description of the dimension.")
    nominal_mm: float = Field(description="Nominal size in millimetres (12.500).")
    lower_limit_mm: float = Field(description="Lower specification limit in millimetres (12.490).")
    upper_limit_mm: float = Field(description="Upper specification limit in millimetres (12.510).")
    unit: Literal["mm"] = Field(default="mm", description="Always mm for the alert desk.")


class AlertReferenceEntry(BaseModel):
    """Append-only case or change reference recorded against one alert."""

    entry_key: str = Field(description="Storage key of the form <alert_id>:<sequence>.")
    alert_id: str = Field(description="Parent alert identifier.")
    sequence: int = Field(ge=1, description="1-based position of the entry within its alert.")
    ref_type: Literal["case", "change"] = Field(description="Which reference slot the entry fills.")
    ref: str = Field(description="Recorded reference string, CASE-YY-NNNN or ECN-NNNN.")
    recorded_on: str = Field(description="Local America/Chicago date the reference was recorded.")
    note: Optional[str] = Field(default=None, description="Reason recorded when replacing a reference.")
    supersedes_ref: Optional[str] = Field(default=None, description="Reference this entry replaces.")


class AlertStatusEvent(BaseModel):
    """Append-only containment evidence for one alert."""

    event_key: str = Field(description="Storage key of the form <alert_id>:<sequence>.")
    alert_id: str = Field(description="Parent alert identifier.")
    sequence: int = Field(ge=1, description="1-based position of the event within its alert.")
    status: Literal["open", "contained", "closed"] = Field(description="Status entered at this event.")
    changed_on: str = Field(description="Local America/Chicago date the status took effect.")
    note: str = Field(description="Cause of the transition.")


class SupplierAlert(BaseModel):
    """One supplier nonconformance alert with its intake facts and containment state."""

    alert_id: str = Field(pattern=r"^NCR-\d{2}-\d{4}$", description="Exact alert identifier.")
    receiving_site: Literal["WIC-01"] = Field(description="Receiving site that took the alert.")
    received_on: str = Field(description="Local America/Chicago intake date, YYYY-MM-DD.")
    severity: Literal["minor", "major", "critical"] = Field(description="Intake severity judgement.")
    status: Literal["open", "contained", "closed"] = Field(description="Containment status.")
    item_number: str = Field(description="Exact part number as received; no revision embedded.")
    lot_code: str = Field(description="Exact supplier lot code.")
    supplier_site: Literal["S-10392", "S-30418", "S-20771", "S-11902", "S-45011"] = Field(
        description="Supplier site code recorded at intake; display only, no approval status."
    )
    supplier_name: Optional[str] = Field(default=None, description="Intake-time supplier name snapshot.")
    defective_dimension: Optional[Literal["DIM-07"]] = Field(
        default=None, description="Dimension code for a dimensional alert."
    )
    measured_value_mm: float = Field(description="Measured value in millimetres with three decimals.")
    serial_from: int = Field(ge=0, description="First affected serial, inclusive.")
    serial_to: int = Field(ge=0, description="Last affected serial, inclusive.")
    quantity: int = Field(ge=1, description="Affected piece count, serial_to - serial_from + 1.")
    suspect_configuration: Optional[str] = Field(
        default=None, description="Opaque intake free text; never parsed or used as a join key."
    )
    suspect_configuration_status: Literal["current", "superseded"] = Field(
        default="current", description="Whether the intake free text still describes the case."
    )
    suspect_configuration_retired_on: Optional[str] = Field(
        default=None, description="Local date the free text was retired; null while current."
    )
    suspect_configuration_note: Optional[str] = Field(
        default=None, description="Reason recorded when the free text was retired."
    )
    defect_description: str = Field(description="Free-text description of the nonconformity.")
    case_ref: Optional[str] = Field(default=None, description="Current containment case reference.")
    change_ref: Optional[str] = Field(default=None, description="Current engineering change reference.")
    contained_on: Optional[str] = Field(default=None, description="Local date containment was recorded.")
    closed_on: Optional[str] = Field(default=None, description="Local date the alert was closed.")

    @field_validator("received_on")
    @classmethod
    def _valid_received_on(cls, value: str) -> str:
        if _parse_iso_date(value) is None:
            raise ValueError("received_on must be a YYYY-MM-DD local date")
        return value

    @field_validator("contained_on", "closed_on", "suspect_configuration_retired_on")
    @classmethod
    def _valid_optional_date(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and _parse_iso_date(value) is None:
            raise ValueError("dates must be YYYY-MM-DD local dates")
        return value

    @model_validator(mode="after")
    def _check_totals(self) -> "SupplierAlert":
        if self.serial_to < self.serial_from:
            raise ValueError(
                f"alerts[{self.alert_id}].serial_to is {self.serial_to} but must be >= serial_from {self.serial_from}"
            )
        expected = self.serial_to - self.serial_from + 1
        if self.quantity != expected:
            raise ValueError(
                f"alerts[{self.alert_id}].quantity is {self.quantity} but the inclusive serial range "
                f"{self.serial_from}-{self.serial_to} holds {expected} pieces"
            )
        if self.suspect_configuration_status == "superseded":
            if self.suspect_configuration is None:
                raise ValueError(
                    f"alerts[{self.alert_id}].suspect_configuration_status is superseded but no text is recorded"
                )
            if self.suspect_configuration_retired_on is None or not self.suspect_configuration_note:
                raise ValueError(
                    f"alerts[{self.alert_id}] retired text needs suspect_configuration_retired_on and "
                    "suspect_configuration_note"
                )
        return self


def _default_receiving_sites() -> Dict[str, ReceivingSite]:
    return {
        "WIC-01": ReceivingSite(
            site_code="WIC-01",
            name="Kestrel Wichita receiving dock",
            location="Wichita, KS",
        )
    }


def _default_supplier_sites() -> Dict[str, SupplierSite]:
    return {
        "S-10392": SupplierSite(site_code="S-10392", name="Meridian Castings LLC", location="Wichita, KS"),
        "S-30418": SupplierSite(site_code="S-30418", name="Apex Heat Treat", location="Tulsa, OK"),
        "S-20771": SupplierSite(site_code="S-20771", name="Calder Precision", location="Newton, KS"),
        "S-11902": SupplierSite(site_code="S-11902", name="Meridian Castings Ltd.", location="Springfield, MO"),
        "S-45011": SupplierSite(site_code="S-45011", name="Northline Plating", location="Wichita, KS"),
    }


def _default_dimensions() -> Dict[str, DimensionReference]:
    return {
        "DIM-07": DimensionReference(
            dimension_code="DIM-07",
            description="Pin shank diameter",
            nominal_mm=12.5,
            lower_limit_mm=12.49,
            upper_limit_mm=12.51,
            unit="mm",
        )
    }


def _default_alerts() -> Dict[str, SupplierAlert]:
    return {
        "NCR-26-0118": SupplierAlert(
            alert_id="NCR-26-0118",
            receiving_site="WIC-01",
            received_on="2026-07-16",
            severity="critical",
            status="open",
            item_number="2204-4412-03",
            lot_code="MC-24-0618",
            supplier_site="S-10392",
            supplier_name="Meridian Castings LLC",
            defective_dimension="DIM-07",
            measured_value_mm=12.482,
            serial_from=1042,
            serial_to=1057,
            quantity=16,
            suspect_configuration="2204-4412-01 Rev B",
            suspect_configuration_status="current",
            defect_description="Pin shank diameter below lower limit on all sampled parts.",
            case_ref="CASE-26-0074",
            change_ref="ECN-2418",
        ),
        "NCR-25-0442": SupplierAlert(
            alert_id="NCR-25-0442",
            receiving_site="WIC-01",
            received_on="2025-09-08",
            severity="minor",
            status="closed",
            item_number="2204-4412-01",
            lot_code="MC-24-0577",
            supplier_site="S-10392",
            supplier_name="Meridian Castings LLC",
            defective_dimension="DIM-07",
            measured_value_mm=12.496,
            serial_from=1201,
            serial_to=1216,
            quantity=16,
            suspect_configuration="2204-4412-01 Rev B",
            suspect_configuration_status="current",
            defect_description="Shank diameter low on sampled parts; re-measure after process adjustment was conforming.",
            case_ref="CASE-25-0041",
            contained_on="2025-09-12",
            closed_on="2025-09-19",
        ),
    }


def _default_alert_references() -> Dict[str, AlertReferenceEntry]:
    return {
        "NCR-26-0118:1": AlertReferenceEntry(
            entry_key="NCR-26-0118:1",
            alert_id="NCR-26-0118",
            sequence=1,
            ref_type="case",
            ref="CASE-26-0074",
            recorded_on="2026-07-16",
        ),
        "NCR-26-0118:2": AlertReferenceEntry(
            entry_key="NCR-26-0118:2",
            alert_id="NCR-26-0118",
            sequence=2,
            ref_type="change",
            ref="ECN-2418",
            recorded_on="2026-07-17",
        ),
        "NCR-25-0442:1": AlertReferenceEntry(
            entry_key="NCR-25-0442:1",
            alert_id="NCR-25-0442",
            sequence=1,
            ref_type="case",
            ref="CASE-25-0041",
            recorded_on="2025-09-12",
        ),
    }


def _default_alert_status_events() -> Dict[str, AlertStatusEvent]:
    return {
        "NCR-26-0118:1": AlertStatusEvent(
            event_key="NCR-26-0118:1",
            alert_id="NCR-26-0118",
            sequence=1,
            status="open",
            changed_on="2026-07-16",
            note="intake from receiving inspection",
        ),
        "NCR-25-0442:1": AlertStatusEvent(
            event_key="NCR-25-0442:1",
            alert_id="NCR-25-0442",
            sequence=1,
            status="open",
            changed_on="2025-09-08",
            note="intake from receiving inspection",
        ),
        "NCR-25-0442:2": AlertStatusEvent(
            event_key="NCR-25-0442:2",
            alert_id="NCR-25-0442",
            sequence=2,
            status="contained",
            changed_on="2025-09-12",
            note="Serials 1201-1216 quarantined at WIC-01 under CASE-25-0041.",
        ),
        "NCR-25-0442:3": AlertStatusEvent(
            event_key="NCR-25-0442:3",
            alert_id="NCR-25-0442",
            sequence=3,
            status="closed",
            changed_on="2025-09-19",
            note="Re-measure conforming; lot released and the alert closed.",
        ),
    }


class MainModel(BaseModel):
    """Complete state of the SupplierAlerts desk."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Opening clock: Mon 2026-07-20 09:00 CDT (America/Chicago).",
    )
    timezone_name: str = Field(default="America/Chicago", description="Local time zone of the desk.")
    receiving_sites: Dict[str, ReceivingSite] = Field(default_factory=_default_receiving_sites)
    supplier_sites: Dict[str, SupplierSite] = Field(default_factory=_default_supplier_sites)
    dimensions: Dict[str, DimensionReference] = Field(default_factory=_default_dimensions)
    alerts: Dict[str, SupplierAlert] = Field(default_factory=_default_alerts)
    alert_references: Dict[str, AlertReferenceEntry] = Field(default_factory=_default_alert_references)
    alert_status_events: Dict[str, AlertStatusEvent] = Field(default_factory=_default_alert_status_events)

    @model_validator(mode="after")
    def _check_cross_references(self) -> "MainModel":
        for key, entry in self.alert_references.items():
            if entry.entry_key != key:
                raise ValueError(
                    f"alert_references[{key}].entry_key is {entry.entry_key!r} but must equal its storage key {key!r}"
                )
            if entry.alert_id not in self.alerts:
                raise ValueError(
                    f"alert_references[{key}].alert_id is {entry.alert_id!r}; accepted alert ids are "
                    f"{sorted(self.alerts)}"
                )
        for key, event in self.alert_status_events.items():
            if event.event_key != key:
                raise ValueError(
                    f"alert_status_events[{key}].event_key is {event.event_key!r} but must equal its storage key {key!r}"
                )
            if event.alert_id not in self.alerts:
                raise ValueError(
                    f"alert_status_events[{key}].alert_id is {event.alert_id!r}; accepted alert ids are "
                    f"{sorted(self.alerts)}"
                )
        for alert_id, alert in self.alerts.items():
            if alert.alert_id != alert_id:
                raise ValueError(
                    f"alerts[{alert_id}].alert_id is {alert.alert_id!r} but must equal its storage key {alert_id!r}"
                )
            if alert.receiving_site not in self.receiving_sites:
                raise ValueError(
                    f"alerts[{alert_id}].receiving_site is {alert.receiving_site!r}; accepted codes are "
                    f"{sorted(self.receiving_sites)}"
                )
            if alert.supplier_site not in self.supplier_sites:
                raise ValueError(
                    f"alerts[{alert_id}].supplier_site is {alert.supplier_site!r}; accepted codes are "
                    f"{sorted(self.supplier_sites)}"
                )
            if alert.defective_dimension is not None and alert.defective_dimension not in self.dimensions:
                raise ValueError(
                    f"alerts[{alert_id}].defective_dimension is {alert.defective_dimension!r}; accepted codes are "
                    f"{sorted(self.dimensions)}"
                )
            for ref_type, field_name in (("case", "case_ref"), ("change", "change_ref")):
                entries = sorted(
                    (
                        entry
                        for entry in self.alert_references.values()
                        if entry.alert_id == alert_id and entry.ref_type == ref_type
                    ),
                    key=lambda entry: entry.sequence,
                )
                current = entries[-1].ref if entries else None
                stored = getattr(alert, field_name)
                if stored != current:
                    raise ValueError(
                        f"alerts[{alert_id}].{field_name} is {stored!r} but the latest recorded {ref_type} "
                        f"reference entry is {current!r}"
                    )
            events = sorted(
                (event for event in self.alert_status_events.values() if event.alert_id == alert_id),
                key=lambda event: event.sequence,
            )
            if not events:
                raise ValueError(f"alerts[{alert_id}] has no status events; the intake event is required")
            if events[-1].status != alert.status:
                raise ValueError(
                    f"alerts[{alert_id}].status is {alert.status!r} but the latest status event records "
                    f"{events[-1].status!r}"
                )
            contained = [event for event in events if event.status == "contained"]
            closed = [event for event in events if event.status == "closed"]
            if alert.contained_on != (contained[-1].changed_on if contained else None):
                raise ValueError(
                    f"alerts[{alert_id}].contained_on is {alert.contained_on!r} but the contained event is recorded "
                    f"on {contained[-1].changed_on if contained else None!r}"
                )
            if alert.closed_on != (closed[-1].changed_on if closed else None):
                raise ValueError(
                    f"alerts[{alert_id}].closed_on is {alert.closed_on!r} but the closed event is recorded on "
                    f"{closed[-1].changed_on if closed else None!r}"
                )
            for previous, following in zip(events, events[1:]):
                if following.changed_on < previous.changed_on:
                    raise ValueError(
                        f"alerts[{alert_id}] status event {following.event_key} is dated {following.changed_on}, "
                        f"before the previous event on {previous.changed_on}"
                    )
        return self


DATABASE_SCHEMA = [
    ReceivingSite,
    SupplierSite,
    DimensionReference,
    AlertReferenceEntry,
    AlertStatusEvent,
    SupplierAlert,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/receiving_sites",
        "/supplier_sites",
        "/dimensions",
        "/alerts",
        "/alert_references",
        "/alert_status_events",
    ],
    "advance": [],
    "protected": [
        "/alerts/*/alert_id",
        "/receiving_sites/*/site_code",
        "/supplier_sites/*/site_code",
        "/dimensions/*/dimension_code",
        "/alert_references/*/entry_key",
        "/alert_references/*/alert_id",
        "/alert_references/*/sequence",
        "/alert_status_events/*/event_key",
        "/alert_status_events/*/alert_id",
        "/alert_status_events/*/sequence",
    ],
    "collections": {
        "/alerts": {"key": "alert_id"},
        "/receiving_sites": {"key": "site_code"},
        "/supplier_sites": {"key": "site_code"},
        "/dimensions": {"key": "dimension_code"},
        "/alert_references": {"key": "entry_key"},
        "/alert_status_events": {"key": "event_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate links, derived copies and committed history of an authored state."""
    try:
        MainModel(**after)
    except Exception as exc:  # noqa: BLE001 - re-raised as the authoring contract demands
        raise ValueError(f"Authored SupplierAlerts state rejected ({mode}): {exc}") from exc


class SupplyAlerts:
    """Supplier nonconformance alert desk of Kestrel's Wichita receiving quality office."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _today(self) -> date:
        try:
            zone = ZoneInfo(self.config.timezone_name) if ZoneInfo is not None else None
        except Exception:  # pragma: no cover - tzdata missing on host
            zone = None
        if zone is None:  # pragma: no cover
            zone = timezone(timedelta(minutes=_LOCAL_FALLBACK_OFFSET_MINUTES))
        stamp = self.config.current_time.strip()
        if stamp.endswith("Z"):
            stamp = stamp[:-1] + "+00:00"
        moment = datetime.fromisoformat(stamp)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(zone).date()

    def _install(self, candidate: dict) -> MainModel:
        model = MainModel(**candidate)
        self.config = model
        return model

    def _entries(self, alert_id: str) -> List[AlertReferenceEntry]:
        rows = [entry for entry in self.config.alert_references.values() if entry.alert_id == alert_id]
        rows.sort(key=lambda entry: entry.sequence)
        return rows

    def _entries_of_type(self, alert_id: str, ref_type: str) -> List[AlertReferenceEntry]:
        return [entry for entry in self._entries(alert_id) if entry.ref_type == ref_type]

    def _events(self, alert_id: str) -> List[AlertStatusEvent]:
        rows = [event for event in self.config.alert_status_events.values() if event.alert_id == alert_id]
        rows.sort(key=lambda event: event.sequence)
        return rows

    def _summary(self, alert: SupplierAlert) -> dict:
        return {
            "alert_id": alert.alert_id,
            "received_on": alert.received_on,
            "severity": alert.severity,
            "status": alert.status,
            "item_number": alert.item_number,
            "lot_code": alert.lot_code,
            "supplier_site": alert.supplier_site,
            "case_ref": alert.case_ref,
            "closed_on": alert.closed_on,
        }

    def _records(self, alert: SupplierAlert) -> dict:
        """Complete alert record in the read_alert shape."""
        measured = None
        if alert.defective_dimension is not None:
            dimension = self.config.dimensions.get(alert.defective_dimension)
            if dimension is not None:
                measured = {
                    "value": alert.measured_value_mm,
                    "unit": dimension.unit,
                    "nominal": dimension.nominal_mm,
                    "lower_limit": dimension.lower_limit_mm,
                    "upper_limit": dimension.upper_limit_mm,
                }
        references = [
            {
                "alert_id": entry.alert_id,
                "sequence": entry.sequence,
                "ref_type": entry.ref_type,
                "ref": entry.ref,
                "recorded_on": entry.recorded_on,
                "note": entry.note,
                "supersedes_ref": entry.supersedes_ref,
            }
            for entry in self._entries(alert.alert_id)
        ]
        history = [
            {
                "alert_id": event.alert_id,
                "sequence": event.sequence,
                "status": event.status,
                "changed_on": event.changed_on,
                "note": event.note,
            }
            for event in self._events(alert.alert_id)
        ]
        return {
            "alert_id": alert.alert_id,
            "receiving_site": alert.receiving_site,
            "received_on": alert.received_on,
            "severity": alert.severity,
            "status": alert.status,
            "item_number": alert.item_number,
            "lot_code": alert.lot_code,
            "supplier_site": alert.supplier_site,
            "supplier_name": alert.supplier_name,
            "defective_dimension": alert.defective_dimension,
            "measured_value": measured,
            "serial_from": alert.serial_from,
            "serial_to": alert.serial_to,
            "quantity": alert.quantity,
            "suspect_configuration": alert.suspect_configuration,
            "suspect_configuration_status": alert.suspect_configuration_status,
            "suspect_configuration_retired_on": alert.suspect_configuration_retired_on,
            "suspect_configuration_note": alert.suspect_configuration_note,
            "defect_description": alert.defect_description,
            "case_ref": alert.case_ref,
            "change_ref": alert.change_ref,
            "contained_on": alert.contained_on,
            "closed_on": alert.closed_on,
            "references": references,
            "status_history": history,
            "change_desk_handoff": {
                "alert_id": alert.alert_id,
                "item_number": alert.item_number,
                "lot_code": alert.lot_code,
                "defective_dimension": alert.defective_dimension,
                "supplier_site": alert.supplier_site,
                "case_ref": alert.case_ref,
                "change_ref": alert.change_ref,
            },
        }

    # ------------------------------------------------------------------- tools

    @tool
    def query_alert_queue(
        self,
        receiving_site: str,
        received_from: str,
        received_to: str,
        supplier_site: Optional[str] = None,
    ) -> dict:
        """Return the bounded alert queue of one receiving dock inside a short date window.

        This is the only way to discover alert identifiers: there is no unfiltered, bulk,
        paged or wildcard form. Rows are ordered by intake date descending, then alert id.

        Args:
            receiving_site: Receiving dock code from the receiving-site reference (WIC-01).
            received_from: First local America/Chicago intake date of the window, YYYY-MM-DD.
            received_to: Last local intake date, YYYY-MM-DD; at most 13 days after received_from.
            supplier_site: Optional exact supplier site code to narrow the queue (for example
                S-10392); omit to return every alert at the dock in the window.

        Returns:
            {"count": int, "alerts": [...]} with each row carrying alert_id, received_on,
            severity, status, item_number, lot_code, supplier_site and case_ref. An empty
            list is a successful answer; malformed, unknown, blank or wildcard arguments
            are refused with one generic validation message.
        """
        if not _clean(receiving_site) or receiving_site not in self.config.receiving_sites:
            return _generic("receiving_site")
        start = _parse_iso_date(received_from)
        if start is None:
            return _generic("received_from")
        end = _parse_iso_date(received_to)
        if end is None:
            return _generic("received_to")
        if end < start or (end - start).days > 13:
            return _generic("received_to")
        if supplier_site is not None:
            if not _clean(supplier_site) or supplier_site not in self.config.supplier_sites:
                return _generic("supplier_site")
        matches = []
        for alert in self.config.alerts.values():
            if alert.receiving_site != receiving_site:
                continue
            if supplier_site is not None and alert.supplier_site != supplier_site:
                continue
            received = _parse_iso_date(alert.received_on)
            if received is None or received < start or received > end:
                continue
            matches.append(alert)
        matches.sort(key=lambda alert: alert.alert_id)
        matches.sort(key=lambda alert: _parse_iso_date(alert.received_on), reverse=True)
        rows = [
            {
                "alert_id": alert.alert_id,
                "received_on": alert.received_on,
                "severity": alert.severity,
                "status": alert.status,
                "item_number": alert.item_number,
                "lot_code": alert.lot_code,
                "supplier_site": alert.supplier_site,
                "case_ref": alert.case_ref,
            }
            for alert in matches
        ]
        return {"count": len(rows), "alerts": rows}

    @tool
    def read_alert(self, alert_id: str) -> dict:
        """Open one alert in full: intake facts, measured value, references and containment trail.

        The returned change_desk_handoff object carries the identifier set the change desk
        consumes. Recorded references are strings only, never verified here; the alert holds
        no revision or approved-source field, and its suspect_configuration text is opaque
        intake wording that is never parsed or corrected.

        Args:
            alert_id: Exact alert identifier in NCR-YY-NNNN form, taken from a queue row or
                an item/lot history row.

        Returns:
            The complete alert record with measured_value against its millimetre limits,
            inclusive serial range and quantity, case_ref, change_ref, every reference entry,
            every status event and change_desk_handoff. Unknown ids return a not-found refusal.
        """
        if not _clean(alert_id) or not _ALERT_ID_RE.match(alert_id):
            return _generic("alert_id")
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return _not_found()
        return self._records(alert)

    @tool
    def read_alerts_for_item_lot(self, item_number: str, lot_code: str) -> dict:
        """List every alert ever taken for one exact item and lot pair, including closed ones.

        Use this stale-lead and exclusion check to show that an old lot was already closed
        out or that a near-match lot never produced an alert. Both arguments are required and
        matched exactly; there is no single-field, partial, wildcard or blank form.

        Args:
            item_number: Exact part number as carried on the alert (for example 2204-4412-01).
            lot_code: Exact supplier lot code as carried on the alert (for example MC-24-0577).

        Returns:
            {"count": int, "alerts": [...]} of at most 10 rows ordered by intake date
            descending, each with alert_id, received_on, severity, status, item_number,
            lot_code, supplier_site, case_ref and closed_on. An empty list is a successful
            answer proving no alert exists for the pair.
        """
        if not _clean(item_number):
            return _generic("item_number")
        if not _clean(lot_code):
            return _generic("lot_code")
        matches = [
            alert
            for alert in self.config.alerts.values()
            if alert.item_number == item_number and alert.lot_code == lot_code
        ]
        matches.sort(key=lambda alert: alert.alert_id)
        matches.sort(key=lambda alert: _parse_iso_date(alert.received_on), reverse=True)
        rows = [self._summary(alert) for alert in matches[:10]]
        return {"count": len(rows), "alerts": rows}

    @tool
    def set_containment_status(
        self,
        alert_id: str,
        status: Literal["contained", "closed"],
        occurred_on: str,
        note: str,
    ) -> dict:
        """Record containment or closure of one alert with its evidence date and note.

        Containment needs a current case reference and moves open to contained; closure needs
        a prior containment and moves contained to closed, which is terminal here. Re-submitting
        the status the alert already has is an idempotent success that writes nothing.

        Args:
            alert_id: Exact alert identifier in NCR-YY-NNNN form from a queue or item/lot row.
            status: Target containment status, contained or closed; open is intake only.
            occurred_on: Local America/Chicago date the event took effect, YYYY-MM-DD; not
                before the alert's received_on, not after the current local date.
            note: Non-blank evidence note stored on the status event.

        Returns:
            The complete alert record in the read_alert shape, with the new status, contained_on
            or closed_on, the appended status event and change_desk_handoff.
        """
        if not _clean(alert_id) or not _ALERT_ID_RE.match(alert_id):
            return _generic("alert_id")
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return _not_found()
        if not isinstance(status, str):
            return _generic("status")
        if status not in ("contained", "closed"):
            return _error(
                "invalid_transition",
                f"The alert is in status {alert.status} and cannot move to {status}.",
                "status",
            )
        occurred = _parse_iso_date(occurred_on)
        if occurred is None:
            return _generic("occurred_on")
        if not isinstance(note, str) or note.strip() == "":
            return _error(
                "missing_note",
                "A non-blank evidence note is required for a containment or closure event.",
                "note",
            )
        today = self._today()
        if occurred > today:
            return _error(
                "invalid_date",
                f"The event date {occurred_on} is later than the current local date {today.isoformat()}.",
                "occurred_on",
            )
        received = _parse_iso_date(alert.received_on)
        if received is not None and occurred < received:
            return _error(
                "invalid_date",
                f"The event date {occurred_on} precedes the alert's intake date {alert.received_on}.",
                "occurred_on",
            )
        events = self._events(alert_id)
        if events:
            last_changed = _parse_iso_date(events[-1].changed_on)
            if last_changed is not None and occurred < last_changed:
                return _error(
                    "invalid_date",
                    f"The event date {occurred_on} precedes the last recorded status event on "
                    f"{events[-1].changed_on}.",
                    "occurred_on",
                )
        if status == alert.status:
            return self._records(alert)
        if alert.status == "closed":
            return _error(
                "invalid_transition",
                f"The alert is in status closed and cannot move to {status}.",
                "status",
            )
        if alert.status == "open" and status == "closed":
            return _error(
                "invalid_transition",
                "The alert is in status open and cannot move to closed.",
                "status",
            )
        if status == "contained" and alert.case_ref is None:
            return _error(
                "invalid_reference",
                "The alert has no current case reference; record one before containing it.",
                "case_ref",
            )
        if status == "closed":
            contained = _parse_iso_date(alert.contained_on) if alert.contained_on else None
            if contained is None or occurred < contained:
                return _error(
                    "invalid_date",
                    f"The closure date {occurred_on} must not precede the recorded containment date "
                    f"{alert.contained_on}.",
                    "occurred_on",
                )
        candidate = self.config.model_dump()
        candidate["alerts"][alert_id]["status"] = status
        if status == "contained":
            candidate["alerts"][alert_id]["contained_on"] = occurred_on
        else:
            candidate["alerts"][alert_id]["closed_on"] = occurred_on
        sequence = max((event.sequence for event in events), default=0) + 1
        event_key = f"{alert_id}:{sequence}"
        candidate["alert_status_events"][event_key] = {
            "event_key": event_key,
            "alert_id": alert_id,
            "sequence": sequence,
            "status": status,
            "changed_on": occurred_on,
            "note": note,
        }
        model = self._install(candidate)
        return self._records(model.alerts[alert_id])

    @tool
    def record_alert_reference(
        self,
        alert_id: str,
        ref_type: Literal["case", "change"],
        ref: str,
        recorded_on: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record or replace the case or change reference carried against one alert.

        Replacing a different reference appends a dated supersession entry and moves the
        alert's current reference, keeping every prior entry; re-recording the identical value
        is an idempotent success that appends nothing. This desk records strings only, so a
        recorded reference is a lead and never a verified fact.

        Args:
            alert_id: Exact alert identifier in NCR-YY-NNNN form.
            ref_type: Which reference slot is written, case or change.
            ref: CASE-YY-NNNN for a case slot, ECN-NNNN for a change slot; exact string.
            recorded_on: Local America/Chicago date the reference is recorded, YYYY-MM-DD; not
                before received_on, not after the current local date, not before the entry replaced.
            note: Reason for the recording; required when the value differs from the current one.

        Returns:
            The complete alert record in the read_alert shape, with the current case_ref or
            change_ref, every reference entry in sequence and change_desk_handoff.
        """
        if not _clean(alert_id) or not _ALERT_ID_RE.match(alert_id):
            return _generic("alert_id")
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return _not_found()
        if not isinstance(ref_type, str) or ref_type not in ("case", "change"):
            return _generic("ref_type")
        if not _clean(ref):
            return _generic("ref")
        pattern = _CASE_REF_RE if ref_type == "case" else _CHANGE_REF_RE
        if not pattern.match(ref):
            return _error(
                "invalid_reference",
                "A case reference must be CASE-YY-NNNN and a change reference must be ECN-NNNN.",
                "ref",
            )
        recorded = _parse_iso_date(recorded_on)
        if recorded is None:
            return _generic("recorded_on")
        today = self._today()
        if recorded > today:
            return _error(
                "invalid_date",
                f"The recording date {recorded_on} is later than the current local date {today.isoformat()}.",
                "recorded_on",
            )
        received = _parse_iso_date(alert.received_on)
        if received is not None and recorded < received:
            return _error(
                "invalid_date",
                f"The recording date {recorded_on} precedes the alert's intake date {alert.received_on}.",
                "recorded_on",
            )
        entries = self._entries_of_type(alert_id, ref_type)
        current = entries[-1].ref if entries else None
        if entries:
            previous_date = _parse_iso_date(entries[-1].recorded_on)
            if previous_date is not None and recorded < previous_date:
                return _error(
                    "invalid_date",
                    f"The recording date {recorded_on} precedes the current {ref_type} entry recorded on "
                    f"{entries[-1].recorded_on}.",
                    "recorded_on",
                )
        if ref == current:
            return self._records(alert)
        if not isinstance(note, str) or note.strip() == "":
            return _error(
                "invalid_reference",
                "A note is required when a reference replaces the current one.",
                "note",
            )
        candidate = self.config.model_dump()
        all_entries = [entry for entry in candidate["alert_references"].values() if entry["alert_id"] == alert_id]
        sequence = max((entry["sequence"] for entry in all_entries), default=0) + 1
        entry_key = f"{alert_id}:{sequence}"
        candidate["alert_references"][entry_key] = {
            "entry_key": entry_key,
            "alert_id": alert_id,
            "sequence": sequence,
            "ref_type": ref_type,
            "ref": ref,
            "recorded_on": recorded_on,
            "note": note,
            "supersedes_ref": current,
        }
        candidate["alerts"][alert_id]["case_ref" if ref_type == "case" else "change_ref"] = ref
        model = self._install(candidate)
        return self._records(model.alerts[alert_id])

    @tool
    def retire_suspect_configuration(self, alert_id: str, retired_on: str, note: str) -> dict:
        """Retire the alert's stale free-text suspect configuration with a dated note.

        This is an annotation, not an edit: the original wording stays readable, marked
        superseded with the retirement date and the reason. It changes no case or change
        reference and asserts nothing about any revision.

        Args:
            alert_id: Exact alert identifier in NCR-YY-NNNN form.
            retired_on: Local America/Chicago date the text stopped describing the case,
                YYYY-MM-DD; not before received_on and not after the current local date.
            note: Non-blank reason for retiring the text, stored verbatim.

        Returns:
            The complete alert record in the read_alert shape, with suspect_configuration
            unchanged and suspect_configuration_status superseded plus its date and note.
        """
        if not _clean(alert_id) or not _ALERT_ID_RE.match(alert_id):
            return _generic("alert_id")
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return _not_found()
        if alert.suspect_configuration is None:
            return _error(
                "no_suspect_configuration",
                "The alert carries no suspect configuration text to retire.",
                "alert_id",
            )
        if alert.suspect_configuration_status == "superseded":
            return _error(
                "already_retired",
                f"The suspect configuration text was already retired on "
                f"{alert.suspect_configuration_retired_on}.",
                "alert_id",
            )
        retired = _parse_iso_date(retired_on)
        if retired is None:
            return _generic("retired_on")
        today = self._today()
        if retired > today:
            return _error(
                "invalid_date",
                f"The retirement date {retired_on} is later than the current local date {today.isoformat()}.",
                "retired_on",
            )
        received = _parse_iso_date(alert.received_on)
        if received is not None and retired < received:
            return _error(
                "invalid_date",
                f"The retirement date {retired_on} precedes the alert's intake date {alert.received_on}.",
                "retired_on",
            )
        if not isinstance(note, str) or note.strip() == "":
            return _error(
                "missing_note",
                "A non-blank reason is required when retiring the suspect configuration text.",
                "note",
            )
        candidate = self.config.model_dump()
        candidate["alerts"][alert_id]["suspect_configuration_status"] = "superseded"
        candidate["alerts"][alert_id]["suspect_configuration_retired_on"] = retired_on
        candidate["alerts"][alert_id]["suspect_configuration_note"] = note
        model = self._install(candidate)
        return self._records(model.alerts[alert_id])


TOOL_CLASS = SupplyAlerts
