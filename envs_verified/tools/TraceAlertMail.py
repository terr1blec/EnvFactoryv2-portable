"""TraceAlertMail: Northfield Foods' overnight cold-chain exception mailbox, Dock 4, Eagan, MN."""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

SITE_TZ = ZoneInfo("America/Chicago")
COORDINATOR = "QA intake coordinator, Northfield Foods Dock 4"
DECISION_DUE_AT = "2026-07-20T16:00:00-05:00"
MAX_WINDOW_SPAN = timedelta(hours=12)
MAX_ROWS = 25
NOTE_MAX_LENGTH = 280
WILDCARD_CHARS = ("*", "?", "%", "_")


# --------------------------------------------------------------------------- helpers


def _parse_aware(value: object) -> Optional[datetime]:
    """Parse an ISO 8601 timestamp that must carry a UTC offset."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _validate_window(window_start: object, window_end: object):
    start = _parse_aware(window_start)
    if start is None:
        return None, None, _error(
            "invalid_parameter",
            "window_start must be an ISO 8601 timestamp that includes a UTC offset.",
            "window_start",
        )
    end = _parse_aware(window_end)
    if end is None:
        return None, None, _error(
            "invalid_parameter",
            "window_end must be an ISO 8601 timestamp that includes a UTC offset.",
            "window_end",
        )
    span = end - start
    if span <= timedelta(0) or span > MAX_WINDOW_SPAN:
        return None, None, _error(
            "invalid_parameter",
            "window_end must be later than window_start and no more than 12 hours after it.",
            "window_end",
        )
    return start, end, None


def _window_label(start_iso: str, end_iso: str) -> str:
    start = datetime.fromisoformat(start_iso)
    end = datetime.fromisoformat(end_iso)
    return f"{start.strftime('%Y-%m-%d %H:%M')}-{end.strftime('%H:%M')}"


def _message_id(alert_id: str, received_at: str) -> str:
    stamp = datetime.fromisoformat(received_at).astimezone(timezone.utc).strftime("%Y%m%dT%H%MZ")
    return f"<{stamp}.{alert_id.replace('-', '')}@monitor.example>"


def _entry_payload(entry: "TriageEntry") -> dict:
    return {
        "entry_id": entry.entry_id,
        "decision": entry.decision,
        "decided_at": entry.decided_at,
        "decided_by": entry.decided_by,
        "note": entry.note,
        "effective": entry.effective,
    }


def _effective_payload(entry: Optional["TriageEntry"]) -> Optional[dict]:
    if entry is None:
        return None
    return {
        "entry_id": entry.entry_id,
        "decision": entry.decision,
        "decided_at": entry.decided_at,
    }


# --------------------------------------------------------------------------- schema


class AlertMessage(BaseModel):
    """One inbound overnight cold-chain exception notice from the temperature-monitoring service."""

    alert_id: str = Field(description="Mailbox-assigned handle in A-#### form, unique in the mailbox.")
    message_id: str = Field(description="Provider-assigned RFC 5322-style message identifier.")
    sender: str = Field(description="Monitoring-service envelope address that produced the notice.")
    subject: str = Field(description="Templated provider subject line.")
    body: str = Field(description="Templated monitoring text restating the readings and probe window.")
    received_at: str = Field(description="ISO 8601 timestamp with the America/Chicago offset.")
    shipment_reference: str = Field(description="Exact business key the warehouse receipt index accepts.")
    trailer_id: str = Field(description="Trailer identifier; recurs across trips over time.")
    breach_category: Literal["excursion", "critical"] = Field(description="Closed cold-chain breach catalogue.")
    limit_c: float = Field(allow_inf_nan=False, description="Provider-configured threshold in degrees Celsius.")
    peak_c: float = Field(allow_inf_nan=False, description="Provider-reported peak in degrees Celsius.")
    duration_above_limit_min: int = Field(ge=0, description="Provider-reported whole minutes above the limit.")
    probe_window_start: str = Field(description="Start of the logged excursion, ISO 8601 with offset.")
    probe_window_end: str = Field(description="End of the logged excursion, ISO 8601 with offset.")
    logger_id: str = Field(description="Recording logger / probe channel that produced the readings.")
    status: Literal["open", "retracted"] = Field(default="open", description="Provider message lifecycle.")
    retraction_reason: Optional[str] = Field(default=None, description="Provider reason text when retracted.")
    retracted_at: Optional[str] = Field(default=None, description="Offset timestamp of the provider retraction.")

    @model_validator(mode="after")
    def _check_message(self) -> "AlertMessage":
        start = _parse_aware(self.probe_window_start)
        end = _parse_aware(self.probe_window_end)
        received = _parse_aware(self.received_at)
        if start is None:
            raise ValueError("probe_window_start must be an ISO 8601 timestamp with a UTC offset")
        if end is None:
            raise ValueError("probe_window_end must be an ISO 8601 timestamp with a UTC offset")
        if end <= start:
            raise ValueError("probe_window_end must be later than probe_window_start")
        if received is None:
            raise ValueError("received_at must be an ISO 8601 timestamp with a UTC offset")
        if self.status == "retracted":
            if not self.retraction_reason:
                raise ValueError("a retracted alert requires a retraction_reason")
            if _parse_aware(self.retracted_at) is None:
                raise ValueError("a retracted alert requires an offset retracted_at")
        return self


class TriageEntry(BaseModel):
    """One append-only coordinator triage decision recorded against an alert."""

    entry_id: str = Field(description="Sequential handle in TRG-#### form.")
    alert_id: str = Field(description="The AlertMessage this decision belongs to.")
    decision: Literal["hold", "escalate"] = Field(description="Closed triage decision catalogue.")
    decided_at: str = Field(description="Offset timestamp taken from the member clock.")
    decided_by: str = Field(default=COORDINATOR, description="The signed-in QA intake coordinator.")
    note: str = Field(default="", max_length=NOTE_MAX_LENGTH, description="Coordinator free text.")
    effective: bool = Field(default=True, description="True for the alert's newest decision.")


def _make_alert(
    alert_id: str,
    shipment_reference: str,
    trailer_id: str,
    breach_category: str,
    limit_c: float,
    peak_c: float,
    minutes: int,
    probe_start: str,
    probe_end: str,
    received_at: str,
    logger_id: str,
    status: str = "open",
    retraction_reason: Optional[str] = None,
    retracted_at: Optional[str] = None,
) -> AlertMessage:
    label = _window_label(probe_start, probe_end)
    body = (
        f"Automated cold-chain {breach_category} notice. Shipment reference {shipment_reference}, "
        f"trailer {trailer_id}. Trailer temperature exceeded the configured limit of {limit_c:.1f} C "
        f"for {minutes} minutes; peak {peak_c:.1f} C. Probe window {label} CDT."
    )
    subject = f"{breach_category.capitalize()} notice - {shipment_reference} - {trailer_id}"
    if status == "retracted":
        body = body + " This notice has been retracted by the monitoring service; readings are retained for audit."
    return AlertMessage(
        alert_id=alert_id,
        message_id=_message_id(alert_id, received_at),
        sender="alerts@monitor.example",
        subject=subject,
        body=body,
        received_at=received_at,
        shipment_reference=shipment_reference,
        trailer_id=trailer_id,
        breach_category=breach_category,
        limit_c=limit_c,
        peak_c=peak_c,
        duration_above_limit_min=minutes,
        probe_window_start=probe_start,
        probe_window_end=probe_end,
        logger_id=logger_id,
        status=status,
        retraction_reason=retraction_reason,
        retracted_at=retracted_at,
    )


def _opening_alerts() -> Dict[str, AlertMessage]:
    rows = [
        _make_alert(
            "A-7736", "SHP-2026-0714-7788", "TR-3055", "excursion", 2.0, 3.1, 16,
            "2026-07-19T00:03:00-05:00", "2026-07-19T00:19:00-05:00",
            "2026-07-19T00:23:00-05:00", "LOG-2205-CH1",
            status="retracted",
            retraction_reason="Probe calibration drift confirmed by the monitoring service; readings retained for audit.",
            retracted_at="2026-07-19T07:40:00-05:00",
        ),
        _make_alert(
            "A-7739", "SHP-2026-0715-3307", "TR-2192", "excursion", -18.0, -14.6, 29,
            "2026-07-19T00:12:00-05:00", "2026-07-19T00:41:00-05:00",
            "2026-07-19T00:45:00-05:00", "LOG-4471-CH1",
        ),
        _make_alert(
            "A-7742", "SHP-2026-0716-4821", "TR-3381", "excursion", 6.0, 6.8, 42,
            "2026-07-19T01:47:00-05:00", "2026-07-19T02:29:00-05:00",
            "2026-07-19T02:33:00-05:00", "LOG-88117-CH2",
        ),
        _make_alert(
            "A-7741", "SHP-2026-0718-1194", "TR-4407", "critical", 4.0, 11.3, 107,
            "2026-07-19T03:05:00-05:00", "2026-07-19T04:52:00-05:00",
            "2026-07-19T04:56:00-05:00", "LOG-6612-CH2",
        ),
        _make_alert(
            "A-7750", "SHP-2026-0719-0930", "TR-1188", "excursion", 2.0, 3.4, 13,
            "2026-07-19T05:31:00-05:00", "2026-07-19T05:44:00-05:00",
            "2026-07-19T05:48:00-05:00", "LOG-3390-CH1",
        ),
        _make_alert(
            "A-7756", "SHP-2026-0716-4812", "TR-3318", "excursion", 6.0, 6.3, 29,
            "2026-07-19T06:02:00-05:00", "2026-07-19T06:31:00-05:00",
            "2026-07-19T06:35:00-05:00", "LOG-5501-CH1",
        ),
        _make_alert(
            "A-7701", "SHP-2026-0712-2044", "TR-3381", "excursion", 6.0, 6.5, 28,
            "2026-07-12T02:10:00-05:00", "2026-07-12T02:38:00-05:00",
            "2026-07-12T03:02:00-05:00", "LOG-88117-CH2",
        ),
    ]
    return {row.alert_id: row for row in rows}


def _opening_triage_entries() -> Dict[str, TriageEntry]:
    entry = TriageEntry(
        entry_id="TRG-0001",
        alert_id="A-7701",
        decision="escalate",
        decided_at="2026-07-12T08:15:00-05:00",
        decided_by=COORDINATOR,
        note="Earlier trip on the same trailer; escalated to the shift lead before the delivery window.",
        effective=True,
    )
    return {entry.entry_id: entry}


class TraceAlertMailState(BaseModel):
    """Complete state of the overnight cold-chain exception mailbox."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Runtime-owned current instant.")
    triage_seq: int = Field(default=1, ge=0, description="Last issued triage entry sequence number.")
    alerts: Dict[str, AlertMessage] = Field(default_factory=_opening_alerts)
    triage_entries: Dict[str, TriageEntry] = Field(default_factory=_opening_triage_entries)


DATABASE_SCHEMA = [AlertMessage, TriageEntry, TraceAlertMailState]


AUTHORING_POLICY = {
    "seed": ["/alerts", "/triage_entries"],
    "advance": ["/alerts"],
    "protected": ["/current_time"],
    "collections": {
        "/alerts": {"key": "alert_id"},
        "/triage_entries": {"key": "entry_id", "counter": "/triage_seq"},
    },
}

_IMMUTABLE_ALERT_FIELDS = (
    "alert_id",
    "message_id",
    "sender",
    "subject",
    "body",
    "received_at",
    "shipment_reference",
    "trailer_id",
    "breach_category",
    "limit_c",
    "peak_c",
    "duration_above_limit_min",
    "probe_window_start",
    "probe_window_end",
    "logger_id",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check mailbox links and provider-authored immutability for Seed / Advance authoring."""
    alerts = after.get("alerts") or {}
    entries = after.get("triage_entries") or {}
    if not isinstance(alerts, dict) or not isinstance(entries, dict):
        raise ValueError("alerts and triage_entries must be dictionaries keyed by their record id.")

    for key, row in alerts.items():
        if row.get("alert_id") != key:
            raise ValueError(
                f"AlertMessage {key}: alert_id must equal the dictionary key; got {row.get('alert_id')!r}."
            )
        if row.get("breach_category") not in ("excursion", "critical"):
            raise ValueError(
                f"AlertMessage {key}.breach_category: accepted values are excursion and critical; got {row.get('breach_category')!r}."
            )
        if row.get("status") not in ("open", "retracted"):
            raise ValueError(
                f"AlertMessage {key}.status: accepted values are open and retracted; got {row.get('status')!r}."
            )

    effective: Dict[str, str] = {}
    for key, row in entries.items():
        if row.get("entry_id") != key:
            raise ValueError(
                f"TriageEntry {key}: entry_id must equal the dictionary key; got {row.get('entry_id')!r}."
            )
        alert_id = row.get("alert_id")
        if alert_id not in alerts:
            raise ValueError(
                f"TriageEntry {key}.alert_id: {alert_id!r} matches no alert in the mailbox; record the decision against an existing alert_id."
            )
        if row.get("decision") not in ("hold", "escalate"):
            raise ValueError(
                f"TriageEntry {key}.decision: accepted values are hold and escalate; got {row.get('decision')!r}."
            )
        if row.get("effective"):
            if alert_id in effective:
                raise ValueError(
                    f"TriageEntry {key}: alert {alert_id} already has effective decision {effective[alert_id]}; only the newest entry may be effective."
                )
            effective[alert_id] = key

    for alert_id, key in effective.items():
        stamps = {
            entry_key: _parse_aware(entry_row.get("decided_at"))
            for entry_key, entry_row in entries.items()
            if entry_row.get("alert_id") == alert_id
        }
        for entry_key in sorted(stamps):
            if stamps[entry_key] is None:
                raise ValueError(
                    f"TriageEntry {entry_key}.decided_at: must be an ISO 8601 timestamp with a UTC offset."
                )
        newest = max(sorted(stamps), key=lambda entry_key: (stamps[entry_key], entry_key))
        if newest != key:
            raise ValueError(
                f"TriageEntry {key}: only the newest decision for alert {alert_id} may be effective; {newest} is newer."
            )

    if mode == "seed":
        old_alerts = before.get("alerts") or {}
        if isinstance(old_alerts, dict):
            for key, old_row in old_alerts.items():
                new_row = alerts.get(key)
                if not isinstance(new_row, dict):
                    raise ValueError(f"AlertMessage {key}: provider-authored alerts cannot be removed from the mailbox.")
                for field_name in _IMMUTABLE_ALERT_FIELDS:
                    if old_row.get(field_name) != new_row.get(field_name):
                        raise ValueError(
                            f"AlertMessage {key}.{field_name}: provider-authored content is immutable; "
                            f"{old_row.get(field_name)!r} cannot be replaced by {new_row.get(field_name)!r}."
                        )
        old_entries = before.get("triage_entries") or {}
        if isinstance(old_entries, dict):
            for key, old_row in old_entries.items():
                new_row = entries.get(key)
                if not isinstance(new_row, dict):
                    raise ValueError(f"TriageEntry {key}: recorded triage decisions cannot be deleted; append instead.")
                for field_name, value in old_row.items():
                    if field_name == "effective":
                        continue
                    if new_row.get(field_name) != value:
                        raise ValueError(
                            f"TriageEntry {key}.{field_name}: recorded history is immutable; "
                            f"{value!r} cannot be replaced by {new_row.get(field_name)!r}."
                        )


# --------------------------------------------------------------------------- environment


class TraceAlertMail:
    """Northfield Foods' overnight cold-chain exception mailbox for the Dock 4 warehouse."""

    def __init__(self, config: dict):
        self.config = TraceAlertMailState(**config)

    # ---- private helpers -------------------------------------------------

    def _entries_for(self, alert_id: str) -> List[TriageEntry]:
        rows = [entry for entry in self.config.triage_entries.values() if entry.alert_id == alert_id]

        def sort_key(entry: TriageEntry):
            stamp = _parse_aware(entry.decided_at)
            return (
                stamp is not None,
                stamp if stamp is not None else datetime.min.replace(tzinfo=timezone.utc),
                entry.entry_id,
            )

        rows.sort(key=sort_key, reverse=True)
        return rows

    def _effective_entry(self, alert_id: str) -> Optional[TriageEntry]:
        for entry in self._entries_for(alert_id):
            if entry.effective:
                return entry
        return None

    def _alert_row(self, alert: AlertMessage) -> dict:
        effective = self._effective_entry(alert.alert_id)
        return {
            "alert_id": alert.alert_id,
            "received_at": alert.received_at,
            "shipment_reference": alert.shipment_reference,
            "trailer_id": alert.trailer_id,
            "breach_category": alert.breach_category,
            "probe_window_start": alert.probe_window_start,
            "probe_window_end": alert.probe_window_end,
            "limit_c": alert.limit_c,
            "peak_c": alert.peak_c,
            "duration_above_limit_min": alert.duration_above_limit_min,
            "status": alert.status,
            "triage_decision": effective.decision if effective is not None else None,
            "triage_decided_at": effective.decided_at if effective is not None else None,
        }

    def _alert_payload(self, alert: AlertMessage) -> dict:
        return {
            "alert_id": alert.alert_id,
            "message_id": alert.message_id,
            "sender": alert.sender,
            "subject": alert.subject,
            "body": alert.body,
            "received_at": alert.received_at,
            "shipment_reference": alert.shipment_reference,
            "trailer_id": alert.trailer_id,
            "breach_category": alert.breach_category,
            "limit_c": alert.limit_c,
            "peak_c": alert.peak_c,
            "duration_above_limit_min": alert.duration_above_limit_min,
            "probe_window_start": alert.probe_window_start,
            "probe_window_end": alert.probe_window_end,
            "logger_id": alert.logger_id,
            "status": alert.status,
            "retraction_reason": alert.retraction_reason,
            "retracted_at": alert.retracted_at,
        }

    def _select_rows(
        self,
        window_start: object,
        window_end: object,
        shipment_reference: Optional[str] = None,
        trailer_id: Optional[str] = None,
    ):
        start, end, refusal = _validate_window(window_start, window_end)
        if refusal is not None:
            return None, refusal
        matched: List[AlertMessage] = []
        for alert in self.config.alerts.values():
            probe = _parse_aware(alert.probe_window_start)
            if probe is None:
                continue
            if not (start <= probe < end):
                continue
            if shipment_reference is not None and alert.shipment_reference != shipment_reference:
                continue
            if trailer_id is not None and alert.trailer_id != trailer_id:
                continue
            matched.append(alert)
        matched.sort(key=lambda row: (_parse_aware(row.probe_window_start), row.alert_id))
        return matched[:MAX_ROWS], None

    def _now_local(self) -> str:
        current = _parse_aware(self.config.current_time)
        if current is None:
            current = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return current.astimezone(SITE_TZ).isoformat()

    def _allocate_entry_id(self) -> tuple:
        taken = set(self.config.triage_entries.keys())
        taken |= {entry.entry_id for entry in self.config.triage_entries.values()}
        seq = int(self.config.triage_seq)
        while True:
            seq += 1
            candidate = f"TRG-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    # ---- public tools ----------------------------------------------------

    @tool
    def list_alerts_in_window(
        self,
        window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """List the exception alerts whose probe window starts inside one bounded coverage span.

        Read-only mailbox triage view for a single shift-sized span; the shipment reference on a
        row is the exact key the receiving clerk's receipt index accepts. Alerts are selected on
        probe_window_start in the half-open span and capped at 25 rows ordered by probe start.

        Args:
            window_start: Inclusive lower bound as an ISO 8601 timestamp with a UTC offset, e.g.
                2026-07-19T00:00:00-05:00; matched against each alert's probe-window start.
            window_end: Exclusive upper bound as an ISO 8601 timestamp with a UTC offset; must be
                later than window_start and at most 12 hours after it.

        Returns:
            An envelope with the echoed window bounds, count and alerts rows (alert_id, received_at,
            shipment_reference, trailer_id, breach_category, probe window, readings, status and the
            effective triage decision and time or null). Bad bounds return an invalid_parameter refusal.
        """
        rows, refusal = self._select_rows(window_start, window_end)
        if refusal is not None:
            return refusal
        return {
            "window_start": window_start,
            "window_end": window_end,
            "count": len(rows),
            "alerts": [self._alert_row(row) for row in rows],
        }

    @tool
    def read_alert(self, alert_id: str) -> dict:
        """Open one alert by exact handle and read its immutable provider readings with its triage log.

        Args:
            alert_id: Exact mailbox handle in A-#### form as returned by list_alerts_in_window or
                find_alert; no wildcards, prefixes, case folding or partial values.

        Returns:
            The full alert with origin, reference, trailer, category, readings, probe window, logger
            and retraction evidence, plus triage_entries newest first (entry_id, decision, decided_at,
            decided_by, note, effective) and effective_triage or null. Unknown handles return an
            alert_not_found refusal with no suggestions.
        """
        if not isinstance(alert_id, str) or not alert_id:
            return _error("alert_not_found", "No alert matches that alert_id.", "alert_id")
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return _error("alert_not_found", "No alert matches that alert_id.", "alert_id")
        entries = self._entries_for(alert_id)
        return {
            "alert": self._alert_payload(alert),
            "triage_entries": [_entry_payload(entry) for entry in entries],
            "effective_triage": _effective_payload(self._effective_entry(alert_id)),
        }

    @tool
    def record_triage(
        self,
        alert_id: str,
        decision: Literal["hold", "escalate"],
        note: Optional[str] = None,
    ) -> dict:
        """Record the coordinator's hold or escalate decision on one alert as an append-only entry.

        The decision is stamped with the member clock and kept even when it lands after the recall
        decision due time (reported as within_due false). Repeating the current decision appends
        nothing; a different decision appends and supersedes while the earlier entry stays readable.
        A retracted alert accepts hold but refuses escalate. No warehouse hold or other member's
        record is touched.

        Args:
            alert_id: Exact mailbox handle in A-#### form obtained from list_alerts_in_window or
                find_alert.
            decision: hold (case stays open, warehouse hold stands) or escalate (hand the case
                onward before the recall decision).
            note: Optional coordinator note of at most 280 characters; stored as an empty string
                when omitted and returned on every later read.

        Returns:
            alert_id, entry (the new or reused decision), effective_triage, decision_due_at and
            within_due. Unknown handles, blank notes that are too long and escalate on a retracted
            alert are refused with state unchanged.
        """
        if not isinstance(alert_id, str) or not alert_id:
            return _error("alert_not_found", "No alert matches that alert_id.", "alert_id")
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return _error("alert_not_found", "No alert matches that alert_id.", "alert_id")
        if not isinstance(decision, str) or decision not in ("hold", "escalate"):
            return _error("invalid_parameter", "decision must be one of: hold, escalate.", "decision")
        if note is not None:
            if not isinstance(note, str):
                return _error(
                    "invalid_parameter",
                    "note must be a text value of at most 280 characters.",
                    "note",
                )
            if len(note) > NOTE_MAX_LENGTH:
                return _error(
                    "invalid_parameter",
                    "note must be a text value of at most 280 characters.",
                    "note",
                )
        note_text = note if isinstance(note, str) else ""
        if alert.status == "retracted" and decision == "escalate":
            return _error(
                "alert_retracted",
                "This alert was retracted by the monitoring service; a retracted alert can be held but not escalated.",
                "alert_id",
            )
        current = self._effective_entry(alert_id)
        if current is not None and current.decision == decision:
            decided = _parse_aware(current.decided_at)
            due = _parse_aware(DECISION_DUE_AT)
            return {
                "alert_id": alert_id,
                "entry": _entry_payload(current),
                "effective_triage": _effective_payload(current),
                "decision_due_at": DECISION_DUE_AT,
                "within_due": bool(decided is not None and due is not None and decided <= due),
            }

        decided_at = self._now_local()
        new_id, new_seq = self._allocate_entry_id()
        candidate = self.config.model_copy(deep=True)
        for entry in candidate.triage_entries.values():
            if entry.alert_id == alert_id and entry.effective:
                entry.effective = False
        candidate.triage_entries[new_id] = TriageEntry(
            entry_id=new_id,
            alert_id=alert_id,
            decision=decision,
            decided_at=decided_at,
            decided_by=COORDINATOR,
            note=note_text,
            effective=True,
        )
        candidate.triage_seq = new_seq
        validated = TraceAlertMailState.model_validate(candidate.model_dump())
        self.config = validated
        created = validated.triage_entries[new_id]
        decided = _parse_aware(created.decided_at)
        due = _parse_aware(DECISION_DUE_AT)
        return {
            "alert_id": alert_id,
            "entry": _entry_payload(created),
            "effective_triage": _effective_payload(created),
            "decision_due_at": DECISION_DUE_AT,
            "within_due": bool(decided is not None and due is not None and decided <= due),
        }

    @tool
    def find_alert(
        self,
        window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        shipment_reference: Optional[str] = None,
        trailer_id: Optional[str] = None,
    ) -> dict:
        """Re-find alerts by one exact shipment reference or one exact trailer over a bounded span.

        Recovery path for a stale or mistyped lead: supplying only an exact shipment reference
        locates the case, while an exact trailer returns that trailer's trips inside the span so the
        operator can disambiguate on probe window and reference. Matching is exact and case
        sensitive. A zero match returns the same empty envelope as any other miss, with no hint
        about which identifier was wrong and no near-miss suggestions.

        Args:
            window_start: Inclusive lower bound as an ISO 8601 timestamp with a UTC offset, e.g.
                2026-07-18T00:00:00-05:00.
            window_end: Exclusive upper bound as an ISO 8601 timestamp with a UTC offset; later than
                window_start and at most 12 hours after it.
            shipment_reference: Exact complete reference in SHP-YYYY-MMDD-NNNN form; supply this or
                trailer_id, never both.
            trailer_id: Exact complete trailer in TR-#### form; may return several trips. Supply this
                or shipment_reference, never both.

        Returns:
            The echoed identifier, window bounds, count and alerts rows (same fields as the mailbox
            list) ordered by probe start and capped at 25. Wildcard, blank, partial or both/neither
            identifiers return an invalid_parameter refusal naming no record.
        """
        keys_given = [key for key in (shipment_reference, trailer_id) if key is not None]
        if len(keys_given) != 1:
            field_name = "shipment_reference" if shipment_reference is not None else "trailer_id"
            return _error(
                "invalid_parameter",
                "Supply exactly one complete identifier: shipment_reference or trailer_id.",
                field_name,
            )
        for field_name, value in (("shipment_reference", shipment_reference), ("trailer_id", trailer_id)):
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                return _error(
                    "invalid_parameter",
                    f"{field_name} must be one complete value, not blank.",
                    field_name,
                )
            if any(char in value for char in WILDCARD_CHARS):
                return _error(
                    "invalid_parameter",
                    f"{field_name} must be one exact complete value; wildcard and partial patterns are not accepted.",
                    field_name,
                )
        rows, refusal = self._select_rows(window_start, window_end, shipment_reference, trailer_id)
        if refusal is not None:
            return refusal
        return {
            "shipment_reference": shipment_reference,
            "trailer_id": trailer_id,
            "window_start": window_start,
            "window_end": window_end,
            "count": len(rows),
            "alerts": [self._alert_row(row) for row in rows],
        }


TOOL_CLASS = TraceAlertMail
