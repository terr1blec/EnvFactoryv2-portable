"""CutoverDesk: Blue Heron Web Studio's migration case-and-change log."""

import ipaddress
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PACIFIC_TZ = "America/Los_Angeles"

EVIDENCE_KINDS = [
    "domain-delegation",
    "hosting-documentation",
    "rendered-page",
    "public-record",
    "form-return",
]

EvidenceKind = Literal[
    "domain-delegation",
    "hosting-documentation",
    "rendered-page",
    "public-record",
    "form-return",
]
CaseStatus = Literal[
    "planned",
    "documentation_pinned",
    "change_recorded",
    "awaiting_acceptance",
    "revision_requested",
    "reopened_for_second_window",
    "migrated_accepted",
    "voided",
]
DocStanding = Literal["current", "withdrawn", "superseded"]
WindowReason = Literal["window_opened", "window_corrected", "second_window_after_mismatch"]
RestatementReason = Literal[
    "nameserver_pair_corrected",
    "change_instant_corrected",
    "plan_repinned_to_newer_version",
]
AcceptanceStanding = Literal["accepted", "revision_requested", "returned_incomplete"]
SignerRole = Literal["owner", "named_delegate"]
GoAheadChannel = Literal["email", "signed_form", "letter"]
SubjectType = Literal["case", "window", "pin", "change", "mirror"]
EventType = Literal[
    "case_opened",
    "case_header_amended",
    "window_amended",
    "pin_recorded",
    "pin_superseded",
    "change_recorded",
    "change_restated",
    "change_voided",
    "mirror_recorded",
    "mirror_voided",
    "case_closed",
    "case_voided",
]

_INSTANT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})$"
)
_LOCAL_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


# --------------------------------------------------------------------------
# time helpers
# --------------------------------------------------------------------------
def _zoneinfo_pacific():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(PACIFIC_TZ)
    except Exception:
        return None


_PACIFIC = _zoneinfo_pacific()


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(days=7 * (n - 1))


def _last_sunday(year: int, month: int) -> date:
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - 6) % 7)


def _pacific_offset_hours(local_dt: datetime) -> int:
    if _PACIFIC is not None:
        offset = local_dt.replace(tzinfo=_PACIFIC).utcoffset()
        if offset is not None:
            return int(offset.total_seconds() // 3600)
    start = datetime.combine(_nth_sunday(local_dt.year, 3, 2), datetime.min.time()) + timedelta(
        hours=2
    )
    end = datetime.combine(_last_sunday(local_dt.year, 11), datetime.min.time()) + timedelta(hours=2)
    return -7 if start <= local_dt < end else -8


def _local_to_utc(local_dt: datetime) -> datetime:
    offset = timedelta(hours=_pacific_offset_hours(local_dt))
    return (local_dt - offset).replace(tzinfo=timezone.utc)


def _to_pacific(dt_utc: datetime) -> datetime:
    if _PACIFIC is not None:
        return dt_utc.astimezone(_PACIFIC)
    naive = dt_utc.astimezone(timezone.utc).replace(tzinfo=None)
    for hours in (-7, -8):
        candidate = naive + timedelta(hours=hours)
        if _pacific_offset_hours(candidate) == hours:
            return candidate.replace(tzinfo=timezone(timedelta(hours=hours)))
    return (naive - timedelta(hours=8)).replace(tzinfo=timezone(timedelta(hours=-8)))


def _fmt(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    if dt.microsecond:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_instant(value) -> datetime:
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    if not _INSTANT_RE.match(value):
        raise ValueError("instant must be ISO-8601 with Z or an offset")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("instant must carry a zone")
    return dt.astimezone(timezone.utc)


def _parse_local(value) -> datetime:
    if not isinstance(value, str) or not _LOCAL_RE.match(value):
        raise ValueError("local wall clock must be YYYY-MM-DDTHH:MM:SS")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S")


def _parse_date(value) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ValueError("date must be YYYY-MM-DD")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("date must be YYYY-MM-DD")
    return parsed


def _end_of_local_day_utc(local_dt: datetime) -> datetime:
    next_midnight = datetime.combine(local_dt.date() + timedelta(days=1), datetime.min.time())
    return _local_to_utc(next_midnight) - timedelta(seconds=1)


def _is_fqdn(value) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    if len(value) > 253 or value.endswith("."):
        return False
    labels = value.split(".")
    if len(labels) < 2:
        return False
    return all(_LABEL_RE.match(label) for label in labels)


def _is_cidr(value) -> bool:
    if not isinstance(value, str) or "/" not in value:
        return False
    try:
        network = ipaddress.ip_network(value, strict=True)
    except ValueError:
        return False
    return network.version == 4


def _identity_key(value) -> str:
    """Normalize a person/system name so spelling variants compare equal."""
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


# --------------------------------------------------------------------------
# envelope + small validators
# --------------------------------------------------------------------------
def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"error": err}


def _text(value, field: str, code: str = "INVALID_ARGUMENT", label: Optional[str] = None):
    if not isinstance(value, str) or not value.strip():
        return None, _error(code, "%s must be a non-blank string." % (label or field), field)
    return value, None


def _instant(value, field: str, code: str = "INVALID_INSTANT"):
    try:
        return _parse_instant(value), None
    except (ValueError, TypeError):
        return None, _error(
            code,
            "%s must be a UTC ISO-8601 instant with Z or an offset." % field,
            field,
        )


def _nameserver_pair(value, field: str = "saved_nameservers"):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        return None, _error("INVALID_NAMESERVERS", "%s must be a list of two lowercase FQDNs." % field, field)
    if len(value) != 2:
        return None, _error("INVALID_NAMESERVERS", "%s must hold exactly two nameservers." % field, field)
    for item in value:
        if not _is_fqdn(item):
            return None, _error(
                "INVALID_NAMESERVERS",
                "%s must hold lowercase FQDNs without scheme, path or trailing dot; got %r." % (field, item),
                field,
            )
    if value[0] == value[1]:
        return None, _error("INVALID_NAMESERVERS", "%s must hold two distinct nameservers." % field, field)
    return list(value), None


def _page_args(page, page_size):
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        return None, None, _error("INVALID_ARGUMENT", "page must be an integer of at least 1.", "page")
    if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
        return None, None, _error("INVALID_ARGUMENT", "page_size must be an integer between 1 and 100.", "page_size")
    return page, page_size, None


# --------------------------------------------------------------------------
# models
# --------------------------------------------------------------------------
class ClientGoAhead(BaseModel):
    authorised_by: str = Field(description="Person who gave the written go-ahead.")
    received_at: str = Field(description="UTC ISO-8601 instant the go-ahead was received.")
    channel: GoAheadChannel = Field(description="Channel the go-ahead arrived on.")


class CloseBasis(BaseModel):
    acceptance_reference: str = Field(description="AcceptanceDesk record cited at closure.")
    change_id: str = Field(description="Standing performed change cited at closure.")
    documentation_pin_id: str = Field(description="Documentation pin the cited change rested on.")


class CitedEvidence(BaseModel):
    reference: str = Field(description="Peer reference for this evidence kind, as stated by AcceptanceDesk.")
    instant: str = Field(description="UTC ISO-8601 instant of the cited evidence.")


class MigrationCase(BaseModel):
    case_reference: str = Field(description="Stable case key, format MIG-YYYY-NNNN.")
    hostname: str = Field(description="Lowercase FQDN of the client site; the case business key.")
    client_name: str = Field(description="Client business name.")
    client_owner_name: str = Field(description="Client owner who may sign the acceptance.")
    source_host: str = Field(description="Host the site is leaving.")
    target_host: str = Field(description="Managed host the site moves to.")
    required_evidence_kinds: List[EvidenceKind] = Field(
        description="Fixed evidence kinds the acceptance must cite."
    )
    client_go_ahead: ClientGoAhead = Field(description="Written authorisation recorded at open.")
    client_acceptance_due_at: str = Field(
        description="Last instant of the local Pacific day of the active window end."
    )
    status: CaseStatus = Field(description="Case lifecycle status.")
    opened_by: str = Field(description="Coordinator who opened the case.")
    opened_at: str = Field(description="UTC instant the case was opened.")
    closed_at: Optional[str] = Field(default=None, description="UTC instant close_case closed the case.")
    close_basis: Optional[CloseBasis] = Field(
        default=None, description="Acceptance, change and pin relied on at closure."
    )
    voided_at: Optional[str] = Field(default=None, description="UTC instant void_case voided the case.")
    void_reason: Optional[str] = Field(default=None, description="Reason recorded when the case was voided.")


class CutoverWindow(BaseModel):
    window_id: str = Field(description="Window version identifier, format WIN-YYYY-NNNN.")
    case_reference: str = Field(description="The case the window belongs to.")
    window_start_local: str = Field(description="Local Pacific wall-clock start without offset.")
    window_end_local: str = Field(description="Local Pacific wall-clock end without offset.")
    window_timezone: str = Field(description="Time zone the window is stated in; America/Los_Angeles.")
    window_start_at: str = Field(description="UTC instant of the window start.")
    window_end_at: str = Field(description="UTC instant of the window end.")
    state: Literal["active", "superseded"] = Field(description="Active or superseded window version.")
    reason_code: WindowReason = Field(description="Why this window version was recorded.")
    client_agreement_reference: str = Field(description="The client's reference agreeing this window.")
    recorded_by: str = Field(description="Coordinator who recorded the window.")
    recorded_at: str = Field(description="UTC instant the window was recorded.")


class DocumentationPin(BaseModel):
    pin_id: str = Field(description="Pin identifier, format PIN-YYYY-NNNN.")
    case_reference: str = Field(description="The case the pin belongs to.")
    doc_source_url: str = Field(description="Source URL of the guide as reported by PlatformDocs.")
    doc_version_label: str = Field(description="Numbered version label as reported, e.g. 4.")
    doc_published_at: str = Field(description="Publication date of that version, YYYY-MM-DD.")
    doc_standing_at_pin: DocStanding = Field(description="Standing of the version as reported at pin time.")
    target_nameservers: List[str] = Field(description="Two lowercase FQDNs, compared as a set.")
    serving_network_cidr: str = Field(description="CIDR the version names as the serving network.")
    delegation_ttl_seconds: int = Field(description="Positive integer TTL seconds; drives verification_not_before.")
    save_ahead_requirement: str = Field(description="The version's save-ahead wording.")
    state: Literal["active", "superseded"] = Field(description="Only the active pin backs a standing change.")
    superseded_by_pin_id: Optional[str] = Field(default=None, description="Replacement pin id when superseded.")
    pinned_by: str = Field(description="Coordinator who recorded the pin.")
    pinned_at: str = Field(description="UTC instant the pin was recorded.")


class PerformedChange(BaseModel):
    change_id: str = Field(description="Change record identifier, format CHG-YYYY-NNNN.")
    case_reference: str = Field(description="The case the change belongs to.")
    hostname: str = Field(description="Hostname copied from the case at recording time.")
    window_id: str = Field(description="Window active when the change was recorded or last restated.")
    documentation_pin_id: str = Field(description="The pin the plan rested on.")
    doc_version_label: str = Field(description="Version label copied from that pin.")
    operator: str = Field(description="The signed-in migration coordinator.")
    changed_at: str = Field(description="UTC instant the delegation was saved.")
    saved_nameservers: List[str] = Field(description="Nameserver pair actually saved, lowercase FQDNs.")
    matches_documented_pair: bool = Field(description="Whether the saved pair equals the pinned pair as a set.")
    delegation_ttl_seconds: int = Field(description="TTL copied from the pin used for this record.")
    verification_not_before: str = Field(description="changed_at plus the TTL: earliest trusted read instant.")
    state: Literal["recorded", "restated", "voided"] = Field(description="Only recorded is standing and citable.")
    restatement_reason_code: Optional[RestatementReason] = Field(
        default=None, description="Why the record was retired by restatement."
    )
    supersedes_change_id: Optional[str] = Field(default=None, description="The change this record replaces.")
    restated_at: Optional[str] = Field(default=None, description="UTC instant the record was retired by restatement.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant the record was voided.")
    void_reason: Optional[str] = Field(default=None, description="Reason given when the record was voided.")
    recorded_at: str = Field(description="UTC instant the record was created.")


class AcceptanceMirror(BaseModel):
    mirror_id: str = Field(description="Mirror identifier, format MIR-YYYY-NNNN.")
    case_reference: str = Field(description="The case the standing belongs to.")
    acceptance_reference: str = Field(description="AcceptanceDesk's numbered acceptance record reference.")
    standing: AcceptanceStanding = Field(description="AcceptanceDesk standing, stored opaquely.")
    signer_name: str = Field(description="Who signed the client decision.")
    signer_role: SignerRole = Field(description="owner or named_delegate.")
    signed_at: str = Field(description="UTC signing instant.")
    acceptance_late: bool = Field(description="Whether signed_at is later than client_acceptance_due_at.")
    cited_change_id: str = Field(description="The performed change the acceptance cites.")
    cited_documentation_pin_id: str = Field(description="The documentation pin the acceptance cites.")
    cited_evidence: Dict[str, CitedEvidence] = Field(description="Evidence kind to reference and instant.")
    disputed_evidence_kinds: List[EvidenceKind] = Field(
        default_factory=list, description="Evidence kinds disputed or reported missing."
    )
    recorded_by: str = Field(description="The studio record keeper who mirrored the standing.")
    recorded_at: str = Field(description="UTC instant the mirror was recorded.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant the mirror was voided.")
    void_reason: Optional[str] = Field(default=None, description="Reason given when the mirror was voided.")


class CaseEvent(BaseModel):
    event_id: str = Field(description="Sequential identifier, format EVT-YYYY-NNNNNN.")
    case_reference: str = Field(description="The case the event belongs to.")
    event_type: EventType = Field(description="What was recorded, retired or closed.")
    subject_type: SubjectType = Field(description="case, window, pin, change or mirror.")
    subject_id: str = Field(description="Identifier of the affected record.")
    actor: str = Field(description="The signed-in operator.")
    at: str = Field(description="UTC instant of the event.")
    reason: Optional[str] = Field(default=None, description="Reason code or void reason supplied with the write.")
    previous_status: Optional[CaseStatus] = Field(default=None, description="Case status before the write.")
    current_status: CaseStatus = Field(description="Case status after the write.")


# --------------------------------------------------------------------------
# opening fixtures
# --------------------------------------------------------------------------
def _opening_cases() -> Dict[str, MigrationCase]:
    return {
        "MIG-2026-0001": MigrationCase(
            case_reference="MIG-2026-0001",
            hostname="copperkettlecoffee.com",
            client_name="Copper Kettle Coffee",
            client_owner_name="Marisol Reyes",
            source_host="Old Shared Host",
            target_host="Juniper Hosting",
            required_evidence_kinds=list(EVIDENCE_KINDS),
            client_go_ahead=ClientGoAhead(
                authorised_by="Marisol Reyes",
                received_at="2026-07-17T18:22:00Z",
                channel="email",
            ),
            client_acceptance_due_at="2026-07-21T06:59:59Z",
            status="planned",
            opened_by="migration.coordinator",
            opened_at="2026-07-17T18:30:00Z",
        )
    }


def _opening_windows() -> Dict[str, CutoverWindow]:
    return {
        "WIN-2026-0001": CutoverWindow(
            window_id="WIN-2026-0001",
            case_reference="MIG-2026-0001",
            window_start_local="2026-07-20T13:00:00",
            window_end_local="2026-07-20T15:00:00",
            window_timezone=PACIFIC_TZ,
            window_start_at="2026-07-20T20:00:00Z",
            window_end_at="2026-07-20T22:00:00Z",
            state="active",
            reason_code="window_opened",
            client_agreement_reference="go_ahead:email",
            recorded_by="migration.coordinator",
            recorded_at="2026-07-17T18:30:00Z",
        )
    }


def _opening_events() -> Dict[str, CaseEvent]:
    return {
        "EVT-2026-000001": CaseEvent(
            event_id="EVT-2026-000001",
            case_reference="MIG-2026-0001",
            event_type="case_opened",
            subject_type="case",
            subject_id="MIG-2026-0001",
            actor="migration.coordinator",
            at="2026-07-17T18:30:00Z",
            reason=None,
            previous_status=None,
            current_status="planned",
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T16:00:00+00:00",
        description="Runtime clock: the UTC instant the desk reads as now.",
    )
    operator: str = Field(
        default="migration.coordinator",
        description="Signed-in migration coordinator, recorded server-side on every write.",
    )
    cases: Dict[str, MigrationCase] = Field(
        default_factory=_opening_cases, description="Migration cases keyed by case reference."
    )
    windows: Dict[str, CutoverWindow] = Field(
        default_factory=_opening_windows, description="Cutover window versions keyed by window id."
    )
    pins: Dict[str, DocumentationPin] = Field(
        default_factory=dict, description="Documentation pins keyed by pin id."
    )
    changes: Dict[str, PerformedChange] = Field(
        default_factory=dict, description="Performed change records keyed by change id."
    )
    mirrors: Dict[str, AcceptanceMirror] = Field(
        default_factory=dict, description="Mirrored acceptance standings keyed by mirror id."
    )
    events: Dict[str, CaseEvent] = Field(
        default_factory=_opening_events, description="Append-only audit trail keyed by event id."
    )
    case_seq: int = Field(default=1, description="Last issued case number.")
    window_seq: int = Field(default=1, description="Last issued window number.")
    pin_seq: int = Field(default=0, description="Last issued pin number.")
    change_seq: int = Field(default=0, description="Last issued change number.")
    mirror_seq: int = Field(default=0, description="Last issued mirror number.")
    event_seq: int = Field(default=1, description="Last issued event number.")


AUTHORING_POLICY = {
    "seed": [
        "/cases",
        "/windows",
        "/pins",
        "/changes",
        "/mirrors",
        "/events",
        "/case_seq",
        "/window_seq",
        "/pin_seq",
        "/change_seq",
        "/mirror_seq",
        "/event_seq",
        "/operator",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/cases/*/case_reference",
        "/cases/*/opened_at",
        "/cases/*/opened_by",
        "/windows/*/window_id",
        "/windows/*/recorded_at",
        "/pins/*/pin_id",
        "/pins/*/pinned_at",
        "/changes/*/change_id",
        "/changes/*/recorded_at",
        "/changes/*/operator",
        "/mirrors/*/mirror_id",
        "/mirrors/*/recorded_at",
        "/events/*/event_id",
        "/events/*/at",
        "/events/*/actor",
    ],
    "collections": {
        "/cases": {"key": "case_reference", "counter": "/case_seq"},
        "/windows": {"key": "window_id", "counter": "/window_seq"},
        "/pins": {"key": "pin_id", "counter": "/pin_seq"},
        "/changes": {"key": "change_id", "counter": "/change_seq"},
        "/mirrors": {"key": "mirror_id", "counter": "/mirror_seq"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the WorldAuthor cannot see: links, single-current rows, kept history."""
    cases = after.get("cases", {})
    windows = after.get("windows", {})
    pins = after.get("pins", {})
    changes = after.get("changes", {})
    mirrors = after.get("mirrors", {})

    for collection, rows in (("window", windows), ("pin", pins), ("change", changes), ("mirror", mirrors)):
        for row_id, row in rows.items():
            if row.get("case_reference") not in cases:
                raise ValueError(
                    "%s %s: case_reference %r does not exist; use an existing case reference"
                    % (collection, row_id, row.get("case_reference"))
                )

    for change_id, change in changes.items():
        pin = pins.get(change.get("documentation_pin_id"))
        if pin is None:
            raise ValueError(
                "change %s: documentation_pin_id %r does not exist; pin the version first"
                % (change_id, change.get("documentation_pin_id"))
            )
        if pin.get("case_reference") != change.get("case_reference"):
            raise ValueError(
                "change %s: documentation_pin_id %r belongs to case %r, not %r"
                % (change_id, pin.get("pin_id"), pin.get("case_reference"), change.get("case_reference"))
            )
        window = windows.get(change.get("window_id"))
        if window is None:
            raise ValueError(
                "change %s: window_id %r does not exist; use an existing window id"
                % (change_id, change.get("window_id"))
            )

    for mirror_id, mirror in mirrors.items():
        if mirror.get("cited_change_id") not in changes:
            raise ValueError(
                "mirror %s: cited_change_id %r does not exist; cite the case's standing change"
                % (mirror_id, mirror.get("cited_change_id"))
            )
        if mirror.get("cited_documentation_pin_id") not in pins:
            raise ValueError(
                "mirror %s: cited_documentation_pin_id %r does not exist; cite the case's active pin"
                % (mirror_id, mirror.get("cited_documentation_pin_id"))
            )

    for case_ref in cases:
        active_windows = [
            wid for wid, w in windows.items() if w.get("case_reference") == case_ref and w.get("state") == "active"
        ]
        if len(active_windows) > 1:
            raise ValueError(
                "case %s: windows %s are all active; exactly one window per case may be active"
                % (case_ref, sorted(active_windows))
            )
        active_pins = [
            pid for pid, p in pins.items() if p.get("case_reference") == case_ref and p.get("state") == "active"
        ]
        if len(active_pins) > 1:
            raise ValueError(
                "case %s: pins %s are all active; exactly one pin per case may be active"
                % (case_ref, sorted(active_pins))
            )
        standing = [
            cid for cid, c in changes.items() if c.get("case_reference") == case_ref and c.get("state") == "recorded"
        ]
        if len(standing) > 1:
            raise ValueError(
                "case %s: changes %s are all standing; exactly one change per case may be standing"
                % (case_ref, sorted(standing))
            )
        live_mirrors = [
            mid for mid, m in mirrors.items() if m.get("case_reference") == case_ref and m.get("voided_at") is None
        ]
        if len(live_mirrors) > 1:
            raise ValueError(
                "case %s: mirrors %s are all non-void; void the earlier mirror before recording another"
                % (case_ref, sorted(live_mirrors))
            )

    if mode in ("seed", "replace", "advance"):
        for event_id, event in before.get("events", {}).items():
            if event_id not in after.get("events", {}):
                raise ValueError("event %s: committed audit events cannot be removed" % event_id)
        for collection, retired_states in (
            ("windows", ("superseded",)),
            ("pins", ("superseded",)),
            ("changes", ("restated", "voided")),
            ("mirrors", ("voided",)),
        ):
            for row_id, row in before.get(collection, {}).items():
                if row.get("state") in retired_states or (collection == "mirrors" and row.get("voided_at")):
                    now = after.get(collection, {}).get(row_id)
                    if now is None:
                        raise ValueError(
                            "%s %s: retired records stay readable; restore the row" % (collection[:-1], row_id)
                        )
                    if row.get("state") is not None and now.get("state") != row.get("state"):
                        raise ValueError(
                            "%s %s: state %r is committed history and cannot become %r"
                            % (collection[:-1], row_id, row.get("state"), now.get("state"))
                        )
                    if collection == "mirrors" and now.get("voided_at") != row.get("voided_at"):
                        raise ValueError(
                            "mirror %s: voided_at is committed history and cannot change" % row_id
                        )
        for case_ref, case in before.get("cases", {}).items():
            if case.get("status") in ("migrated_accepted", "voided"):
                now = after.get("cases", {}).get(case_ref)
                if now is None:
                    raise ValueError("case %s: a closed or voided case cannot be removed" % case_ref)
                if now.get("status") != case.get("status"):
                    raise ValueError(
                        "case %s: status %r is terminal and cannot become %r"
                        % (case_ref, case.get("status"), now.get("status"))
                    )


DATABASE_SCHEMA = [
    ClientGoAhead,
    CloseBasis,
    CitedEvidence,
    MigrationCase,
    CutoverWindow,
    DocumentationPin,
    PerformedChange,
    AcceptanceMirror,
    CaseEvent,
    MainModel,
]


# --------------------------------------------------------------------------
# public serializers
# --------------------------------------------------------------------------
def _case_public(case: dict) -> dict:
    return {
        "case_reference": case["case_reference"],
        "hostname": case["hostname"],
        "client_name": case["client_name"],
        "client_owner_name": case["client_owner_name"],
        "source_host": case["source_host"],
        "target_host": case["target_host"],
        "required_evidence_kinds": list(case["required_evidence_kinds"]),
        "client_go_ahead": dict(case["client_go_ahead"]),
        "client_acceptance_due_at": case["client_acceptance_due_at"],
        "status": case["status"],
        "opened_by": case["opened_by"],
        "opened_at": case["opened_at"],
        "closed_at": case["closed_at"],
        "close_basis": dict(case["close_basis"]) if case["close_basis"] else None,
        "voided_at": case["voided_at"],
        "void_reason": case["void_reason"],
    }


def _window_public(window: dict) -> dict:
    return {
        "window_id": window["window_id"],
        "window_start_local": window["window_start_local"],
        "window_end_local": window["window_end_local"],
        "window_timezone": window["window_timezone"],
        "window_start_at": window["window_start_at"],
        "window_end_at": window["window_end_at"],
        "state": window["state"],
        "reason_code": window["reason_code"],
        "client_agreement_reference": window["client_agreement_reference"],
        "recorded_at": window["recorded_at"],
    }


def _pin_public(pin: dict) -> dict:
    return {
        "pin_id": pin["pin_id"],
        "doc_source_url": pin["doc_source_url"],
        "doc_version_label": pin["doc_version_label"],
        "doc_published_at": pin["doc_published_at"],
        "doc_standing_at_pin": pin["doc_standing_at_pin"],
        "target_nameservers": list(pin["target_nameservers"]),
        "serving_network_cidr": pin["serving_network_cidr"],
        "delegation_ttl_seconds": pin["delegation_ttl_seconds"],
        "save_ahead_requirement": pin["save_ahead_requirement"],
        "state": pin["state"],
        "superseded_by_pin_id": pin["superseded_by_pin_id"],
        "pinned_by": pin["pinned_by"],
        "pinned_at": pin["pinned_at"],
    }


def _change_public(change: dict) -> dict:
    return {
        "change_id": change["change_id"],
        "hostname": change["hostname"],
        "window_id": change["window_id"],
        "documentation_pin_id": change["documentation_pin_id"],
        "doc_version_label": change["doc_version_label"],
        "operator": change["operator"],
        "changed_at": change["changed_at"],
        "saved_nameservers": list(change["saved_nameservers"]),
        "matches_documented_pair": change["matches_documented_pair"],
        "delegation_ttl_seconds": change["delegation_ttl_seconds"],
        "verification_not_before": change["verification_not_before"],
        "state": change["state"],
        "supersedes_change_id": change["supersedes_change_id"],
        "recorded_at": change["recorded_at"],
    }


def _mirror_public(mirror: dict) -> dict:
    return {
        "mirror_id": mirror["mirror_id"],
        "acceptance_reference": mirror["acceptance_reference"],
        "standing": mirror["standing"],
        "signer_name": mirror["signer_name"],
        "signer_role": mirror["signer_role"],
        "signed_at": mirror["signed_at"],
        "acceptance_late": mirror["acceptance_late"],
        "cited_change_id": mirror["cited_change_id"],
        "cited_documentation_pin_id": mirror["cited_documentation_pin_id"],
        "cited_evidence": {
            kind: {"reference": value["reference"], "instant": value["instant"]}
            for kind, value in mirror["cited_evidence"].items()
        },
        "disputed_evidence_kinds": list(mirror["disputed_evidence_kinds"]),
        "recorded_at": mirror["recorded_at"],
    }


def _event_public(event: dict) -> dict:
    return {
        "event_id": event["event_id"],
        "event_type": event["event_type"],
        "subject_type": event["subject_type"],
        "subject_id": event["subject_id"],
        "actor": event["actor"],
        "at": event["at"],
        "reason": event["reason"],
        "previous_status": event["previous_status"],
        "current_status": event["current_status"],
    }


class CutoverDesk:
    """The migration coordinator's case-and-change log."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---- state plumbing ---------------------------------------------------
    def _state(self) -> dict:
        return self.config.model_dump()

    def _install(self, state: dict) -> None:
        self.config = MainModel(**state)

    def _now(self, state: Optional[dict] = None) -> datetime:
        text = self.config.current_time if state is None else state["current_time"]
        return _parse_instant(text)

    def _alloc(self, state: dict, seq_name: str, prefix: str, width: int) -> str:
        taken = set()
        for name in ("cases", "windows", "pins", "changes", "mirrors", "events"):
            taken.update(state[name].keys())
        year = self._now(state).strftime("%Y")
        number = int(state[seq_name])
        while True:
            number += 1
            candidate = "%s-%s-%0*d" % (prefix, year, width, number)
            if candidate not in taken:
                break
        state[seq_name] = number
        return candidate

    @staticmethod
    def _active_window(state: dict, case_ref: str) -> Optional[dict]:
        for window_id in sorted(state["windows"]):
            window = state["windows"][window_id]
            if window["case_reference"] == case_ref and window["state"] == "active":
                return window
        return None

    @staticmethod
    def _active_pin(state: dict, case_ref: str) -> Optional[dict]:
        for pin_id in sorted(state["pins"]):
            pin = state["pins"][pin_id]
            if pin["case_reference"] == case_ref and pin["state"] == "active":
                return pin
        return None

    @staticmethod
    def _standing_change(state: dict, case_ref: str) -> Optional[dict]:
        for change_id in sorted(state["changes"]):
            change = state["changes"][change_id]
            if change["case_reference"] == case_ref and change["state"] == "recorded":
                return change
        return None

    @staticmethod
    def _latest_mirror(state: dict, case_ref: str) -> Optional[dict]:
        latest = None
        for mirror_id in sorted(state["mirrors"]):
            mirror = state["mirrors"][mirror_id]
            if mirror["case_reference"] == case_ref and mirror["voided_at"] is None:
                latest = mirror
        return latest

    def _mirror_payload(self, mirror_id: str) -> dict:
        """The single public projection of a stored mirror, shared by every read path."""
        return _mirror_public(self.config.mirrors[mirror_id].model_dump())

    def _recompute_status(self, state: dict, case_ref: str) -> str:
        case = state["cases"][case_ref]
        if case["status"] in ("voided", "migrated_accepted"):
            return case["status"]
        window = self._active_window(state, case_ref)
        pin = self._active_pin(state, case_ref)
        change = self._standing_change(state, case_ref)
        mirror = self._latest_mirror(state, case_ref)
        now = self._now(state)
        if change is not None and mirror is not None:
            status = "awaiting_acceptance" if mirror["standing"] == "accepted" else "revision_requested"
        elif change is not None:
            if window is None or change["window_id"] != window["window_id"]:
                status = "reopened_for_second_window"
            else:
                status = "change_recorded"
        elif (
            window is not None
            and _parse_instant(window["window_end_at"]) < now
            and any(row["case_reference"] == case_ref for row in state["changes"].values())
        ):
            status = "reopened_for_second_window"
        elif pin is not None:
            status = "documentation_pinned"
        else:
            status = "planned"
        case["status"] = status
        return status

    def _append_event(
        self,
        state: dict,
        case_ref: str,
        event_type: str,
        subject_type: str,
        subject_id: str,
        reason: Optional[str],
        previous_status: Optional[str],
        current_status: str,
    ) -> str:
        event_id = self._alloc(state, "event_seq", "EVT", 6)
        state["events"][event_id] = CaseEvent(
            event_id=event_id,
            case_reference=case_ref,
            event_type=event_type,
            subject_type=subject_type,
            subject_id=subject_id,
            actor=state["operator"],
            at=_fmt(self._now(state)),
            reason=reason,
            previous_status=previous_status,
            current_status=current_status,
        ).model_dump()
        return event_id

    @staticmethod
    def _case_or_error(state: dict, case_ref: str):
        case = state["cases"].get(case_ref) if isinstance(case_ref, str) else None
        if case is None:
            return None, _error("NOT_FOUND", "No case exists for this reference.", "case_reference")
        return case, None

    @staticmethod
    def _open_case_or_error(state: dict, case_ref: str):
        case, err = CutoverDesk._case_or_error(state, case_ref)
        if err:
            return None, err
        if case["status"] == "voided":
            return None, _error("CASE_VOIDED", "This case is voided and cannot be changed.", "case_reference")
        if case["status"] == "migrated_accepted":
            return None, _error(
                "CASE_CLOSED", "This case is closed as migrated and accepted.", "case_reference"
            )
        return case, None

    def _commit(self, state: dict):
        try:
            model = MainModel(**state)
        except Exception as exc:  # pragma: no cover - defensive
            return None, _error("INVALID_STATE", "The resulting record would be inconsistent: %s" % exc)
        return model, None

    def _window_for_case(self, state: dict, case_ref: str, window_id: str) -> Optional[dict]:
        window = state["windows"].get(window_id)
        if window is None or window["case_reference"] != case_ref:
            return None
        return window

    def _pin_args(
        self,
        state: dict,
        doc_source_url,
        doc_version_label,
        doc_published_at,
        doc_standing_at_pin,
        target_nameservers,
        serving_network_cidr,
        delegation_ttl_seconds,
        save_ahead_requirement,
    ):
        url, err = _text(doc_source_url, "doc_source_url", "INVALID_PIN")
        if err:
            return None, err
        label, err = _text(doc_version_label, "doc_version_label", "INVALID_PIN")
        if err:
            return None, err
        try:
            published = _parse_date(doc_published_at)
        except (ValueError, TypeError):
            return None, _error(
                "INVALID_PIN", "doc_published_at must be a publication date YYYY-MM-DD.", "doc_published_at"
            )
        if doc_standing_at_pin not in ("current", "withdrawn", "superseded"):
            return None, _error(
                "INVALID_PIN",
                "doc_standing_at_pin must be current, withdrawn or superseded.",
                "doc_standing_at_pin",
            )
        if doc_standing_at_pin != "current":
            return None, _error(
                "PIN_VERSION_NOT_CURRENT",
                "Only a version whose standing is current may be pinned; %r is %r."
                % (label, doc_standing_at_pin),
                "doc_standing_at_pin",
            )
        pair, err = _nameserver_pair(target_nameservers, "target_nameservers")
        if err:
            return None, err
        if not _is_cidr(serving_network_cidr):
            return None, _error(
                "INVALID_PIN",
                "serving_network_cidr must be an IPv4 CIDR such as 198.51.100.0/24.",
                "serving_network_cidr",
            )
        if not isinstance(delegation_ttl_seconds, int) or isinstance(delegation_ttl_seconds, bool) \
                or delegation_ttl_seconds <= 0:
            return None, _error(
                "INVALID_PIN",
                "delegation_ttl_seconds must be a positive integer number of seconds.",
                "delegation_ttl_seconds",
            )
        wording, err = _text(save_ahead_requirement, "save_ahead_requirement", "INVALID_PIN")
        if err:
            return None, err
        today = _to_pacific(self._now(state)).date()
        if published > today:
            return None, _error(
                "PIN_DATE_IN_FUTURE",
                "doc_published_at %s is later than today's local Pacific date %s."
                % (published.isoformat(), today.isoformat()),
                "doc_published_at",
            )
        return {
            "doc_source_url": url,
            "doc_version_label": label,
            "doc_published_at": published.isoformat(),
            "doc_standing_at_pin": doc_standing_at_pin,
            "target_nameservers": pair,
            "serving_network_cidr": serving_network_cidr,
            "delegation_ttl_seconds": delegation_ttl_seconds,
            "save_ahead_requirement": wording,
        }, None

    def _build_change(
        self,
        state: dict,
        case: dict,
        pin: dict,
        window: dict,
        changed_at: datetime,
        pair: List[str],
        supersedes: Optional[str],
    ) -> dict:
        change_id = self._alloc(state, "change_seq", "CHG", 4)
        verification = changed_at + timedelta(seconds=int(pin["delegation_ttl_seconds"]))
        state["changes"][change_id] = PerformedChange(
            change_id=change_id,
            case_reference=case["case_reference"],
            hostname=case["hostname"],
            window_id=window["window_id"],
            documentation_pin_id=pin["pin_id"],
            doc_version_label=pin["doc_version_label"],
            operator=state["operator"],
            changed_at=_fmt(changed_at),
            saved_nameservers=list(pair),
            matches_documented_pair=set(pair) == set(pin["target_nameservers"]),
            delegation_ttl_seconds=int(pin["delegation_ttl_seconds"]),
            verification_not_before=_fmt(verification),
            state="recorded",
            supersedes_change_id=supersedes,
            recorded_at=_fmt(self._now(state)),
        ).model_dump()
        return state["changes"][change_id]

    def _change_instant(
        self,
        window: Optional[dict],
        changed_at,
        now: datetime,
    ):
        instant, err = _instant(changed_at, "changed_at")
        if err:
            return None, err
        if instant > now:
            return None, _error(
                "INVALID_INSTANT",
                "changed_at cannot be later than the current instant %s." % _fmt(now),
                "changed_at",
            )
        if window is None:
            return None, _error(
                "NO_ACTIVE_WINDOW", "The case has no active cutover window.", "case_reference"
            )
        if instant < _parse_instant(window["window_start_at"]):
            return None, _error(
                "WINDOW_NOT_OPEN",
                "The change instant is before the active cutover window starts at %s."
                % window["window_start_at"],
                "changed_at",
            )
        if instant > _parse_instant(window["window_end_at"]):
            return None, _error(
                "WINDOW_ELAPSED",
                "The change instant is after the active cutover window ends at %s."
                % window["window_end_at"],
                "changed_at",
            )
        return instant, None

    # === TOOLS ===

    @tool
    def open_case(
        self,
        hostname: str,
        client_name: str,
        client_owner_name: str,
        source_host: str,
        target_host: str,
        window_start_local: str,
        window_end_local: str,
        window_timezone: str,
        client_go_ahead: Dict[str, str],
        required_evidence_kinds: Optional[List[str]] = None,
    ) -> dict:
        """Open a migration case for one client site, issuing the case reference and its active cutover window.

        The window is stated in local Pacific wall-clock time and resolved to UTC; the go-ahead
        must already have been received. Nothing about the client's site or registry standing changes.

        Args:
            hostname: Lowercase FQDN of the client site, e.g. copperkettlecoffee.com; unique among non-void cases.
            client_name: Client business name, e.g. Copper Kettle Coffee.
            client_owner_name: Owner who gave the go-ahead and may sign the acceptance.
            source_host: Host the site is leaving.
            target_host: Managed host the site moves to, e.g. Juniper Hosting.
            window_start_local: Local Pacific start, YYYY-MM-DDTHH:MM:SS, e.g. 2026-07-20T13:00:00.
            window_end_local: Local Pacific end, YYYY-MM-DDTHH:MM:SS; must be after the start.
            window_timezone: Time zone the window is stated in; America/Los_Angeles only.
            client_go_ahead: {authorised_by, received_at (UTC ISO-8601, not after now), channel (email|signed_form|letter)}.
            required_evidence_kinds: Fixed five evidence codes; omit to use them.

        Returns:
            {case, active_window} with the issued case_reference and the resolved UTC window instants.
        """
        state = self._state()
        if not _is_fqdn(hostname):
            return _error(
                "INVALID_HOSTNAME",
                "hostname must be a lowercase FQDN of at least two labels, without scheme, path or trailing dot.",
                "hostname",
            )
        clean = {}
        for field, value in (
            ("client_name", client_name),
            ("client_owner_name", client_owner_name),
            ("source_host", source_host),
            ("target_host", target_host),
        ):
            text, err = _text(value, field)
            if err:
                return err
            clean[field] = text
        if window_timezone != PACIFIC_TZ:
            return _error(
                "INVALID_TIMEZONE",
                "window_timezone must be %s." % PACIFIC_TZ,
                "window_timezone",
            )
        try:
            start_local = _parse_local(window_start_local)
        except (ValueError, TypeError):
            return _error(
                "INVALID_WINDOW",
                "window_start_local must be local wall-clock time YYYY-MM-DDTHH:MM:SS.",
                "window_start_local",
            )
        try:
            end_local = _parse_local(window_end_local)
        except (ValueError, TypeError):
            return _error(
                "INVALID_WINDOW",
                "window_end_local must be local wall-clock time YYYY-MM-DDTHH:MM:SS.",
                "window_end_local",
            )
        if end_local <= start_local:
            return _error(
                "INVALID_WINDOW",
                "window_end_local must be after window_start_local.",
                "window_end_local",
            )
        if not isinstance(client_go_ahead, dict):
            return _error(
                "INVALID_GO_AHEAD",
                "client_go_ahead must be an object with authorised_by, received_at and channel.",
                "client_go_ahead",
            )
        authorised_by, err = _text(
            client_go_ahead.get("authorised_by"), "client_go_ahead.authorised_by", "INVALID_GO_AHEAD"
        )
        if err:
            return err
        channel = client_go_ahead.get("channel")
        if channel not in ("email", "signed_form", "letter"):
            return _error(
                "INVALID_GO_AHEAD",
                "client_go_ahead.channel must be email, signed_form or letter.",
                "client_go_ahead.channel",
            )
        received, err = _instant(client_go_ahead.get("received_at"), "client_go_ahead.received_at")
        if err:
            return err
        now = self._now(state)
        if received > now:
            return _error(
                "INVALID_INSTANT",
                "client_go_ahead.received_at cannot be later than the current instant.",
                "client_go_ahead.received_at",
            )
        kinds = EVIDENCE_KINDS if required_evidence_kinds is None else required_evidence_kinds
        if not isinstance(kinds, list) or any(not isinstance(k, str) for k in kinds):
            return _error(
                "EVIDENCE_KINDS_FIXED",
                "required_evidence_kinds must be the fixed five evidence codes.",
                "required_evidence_kinds",
            )
        if sorted(kinds) != sorted(EVIDENCE_KINDS) or len(kinds) != len(EVIDENCE_KINDS):
            return _error(
                "EVIDENCE_KINDS_FIXED",
                "The required evidence kinds are fixed: %s." % ", ".join(EVIDENCE_KINDS),
                "required_evidence_kinds",
            )
        for existing in state["cases"].values():
            if existing["hostname"] == hostname and existing["status"] != "voided":
                return _error(
                    "DUPLICATE_HOSTNAME",
                    "A non-void case already exists for this hostname: %s." % existing["case_reference"],
                    "hostname",
                )
        case_ref = self._alloc(state, "case_seq", "MIG", 4)
        window_id = self._alloc(state, "window_seq", "WIN", 4)
        stamp = _fmt(now)
        state["cases"][case_ref] = MigrationCase(
            case_reference=case_ref,
            hostname=hostname,
            client_name=clean["client_name"],
            client_owner_name=clean["client_owner_name"],
            source_host=clean["source_host"],
            target_host=clean["target_host"],
            required_evidence_kinds=list(EVIDENCE_KINDS),
            client_go_ahead=ClientGoAhead(
                authorised_by=authorised_by,
                received_at=_fmt(received),
                channel=channel,
            ),
            client_acceptance_due_at=_fmt(_end_of_local_day_utc(end_local)),
            status="planned",
            opened_by=state["operator"],
            opened_at=stamp,
        ).model_dump()
        state["windows"][window_id] = CutoverWindow(
            window_id=window_id,
            case_reference=case_ref,
            window_start_local=window_start_local,
            window_end_local=window_end_local,
            window_timezone=PACIFIC_TZ,
            window_start_at=_fmt(_local_to_utc(start_local)),
            window_end_at=_fmt(_local_to_utc(end_local)),
            state="active",
            reason_code="window_opened",
            client_agreement_reference="go_ahead:%s" % channel,
            recorded_by=state["operator"],
            recorded_at=stamp,
        ).model_dump()
        self._append_event(
            state, case_ref, "case_opened", "case", case_ref, None, None, "planned"
        )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {
            "case": _case_public(self.config.cases[case_ref].model_dump()),
            "active_window": _window_public(self.config.windows[window_id].model_dump()),
        }

    @tool
    def get_case(self, case_reference: str) -> dict:
        """Read one case in full: header, active window with window history, active pin, standing change and latest mirror.

        Retired pins, restated or voided changes and voided mirrors are not shown here; read them
        through list_case_events.

        Args:
            case_reference: Case key such as MIG-2026-0001, from list_cases or an opening readback.

        Returns:
            {case, active_window, window_history, active_pin, standing_change, latest_mirror}; absent
            records are null. The standing change carries verification_not_before.
        """
        state = self._state()
        case, err = self._case_or_error(state, case_reference)
        if err:
            return err
        window = self._active_window(state, case_reference)
        history = [
            _window_public(state["windows"][wid])
            for wid in sorted(state["windows"])
            if state["windows"][wid]["case_reference"] == case_reference
            and state["windows"][wid]["state"] == "superseded"
        ]
        pin = self._active_pin(state, case_reference)
        change = self._standing_change(state, case_reference)
        mirror = self._latest_mirror(state, case_reference)
        return {
            "case": _case_public(case),
            "active_window": _window_public(window) if window else None,
            "window_history": history,
            "active_pin": _pin_public(pin) if pin else None,
            "standing_change": _change_public(change) if change else None,
            "latest_mirror": self._mirror_payload(mirror["mirror_id"]) if mirror else None,
        }

    @tool
    def list_cases(
        self,
        hostname: Optional[str] = None,
        client_name: Optional[str] = None,
        status: Optional[str] = None,
        window_date: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Locate cases by hostname, client, status or local cutover date, newest first.

        Args:
            hostname: Exact lowercase FQDN to match, e.g. copperkettlecoffee.com.
            client_name: Case-insensitive substring of the client business name.
            status: One of planned, documentation_pinned, change_recorded, awaiting_acceptance,
                revision_requested, reopened_for_second_window, migrated_accepted, voided.
            window_date: Local Pacific calendar date (YYYY-MM-DD) of the active window start.
            page: 1-based page number, defaults to 1.
            page_size: Rows per page, 1-100, defaults to 20.

        Returns:
            {page, page_size, total_count, cases}; each row carries the active window instants, the
            active pin id, the standing change id and the latest mirror standing.
        """
        state = self._state()
        page, page_size, err = _page_args(page, page_size)
        if err:
            return err
        allowed_status = {
            "planned",
            "documentation_pinned",
            "change_recorded",
            "awaiting_acceptance",
            "revision_requested",
            "reopened_for_second_window",
            "migrated_accepted",
            "voided",
        }
        if status is not None and status not in allowed_status:
            return _error(
                "INVALID_ARGUMENT",
                "status must be one of the documented case statuses.",
                "status",
            )
        target_date = None
        if window_date is not None:
            try:
                target_date = _parse_date(window_date)
            except (ValueError, TypeError):
                return _error(
                    "INVALID_ARGUMENT",
                    "window_date must be a local Pacific calendar date YYYY-MM-DD.",
                    "window_date",
                )
        rows = []
        for case_ref in sorted(state["cases"], reverse=True):
            case = state["cases"][case_ref]
            if hostname is not None and case["hostname"] != hostname:
                continue
            if client_name is not None and (
                not isinstance(client_name, str) or client_name.lower() not in case["client_name"].lower()
            ):
                continue
            if status is not None and case["status"] != status:
                continue
            window = self._active_window(state, case_ref)
            if target_date is not None:
                if window is None:
                    continue
                local_start = _to_pacific(_parse_instant(window["window_start_at"]))
                if local_start.date() != target_date:
                    continue
            pin = self._active_pin(state, case_ref)
            change = self._standing_change(state, case_ref)
            mirror = self._latest_mirror(state, case_ref)
            rows.append(
                {
                    "case_reference": case["case_reference"],
                    "hostname": case["hostname"],
                    "client_name": case["client_name"],
                    "status": case["status"],
                    "window_start_at": window["window_start_at"] if window else None,
                    "window_end_at": window["window_end_at"] if window else None,
                    "active_pin_id": pin["pin_id"] if pin else None,
                    "standing_change_id": change["change_id"] if change else None,
                    "mirror_standing": mirror["standing"] if mirror else None,
                }
            )
        total = len(rows)
        offset = (page - 1) * page_size
        return {
            "page": page,
            "page_size": page_size,
            "total_count": total,
            "cases": rows[offset : offset + page_size],
        }

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed vocabularies and unit rules the coordinator and downstream members read against.

        Returns:
            {evidence_kinds, case_statuses, documentation_standings, restatement_reason_codes,
            window_reason_codes, close_refusal_codes, acceptance_standings, unit_rules}.
        """
        return {
            "evidence_kinds": list(EVIDENCE_KINDS),
            "case_statuses": {
                "planned": "no active documentation pin",
                "documentation_pinned": "active pin, no standing change",
                "change_recorded": "standing change under the active window, no mirror",
                "awaiting_acceptance": "accepted mirror present, closure pending",
                "revision_requested": "mirror standing revision_requested or returned_incomplete",
                "reopened_for_second_window": "standing change belongs to a superseded window",
                "migrated_accepted": "closed as migrated and accepted",
                "voided": "terminal void",
            },
            "documentation_standings": ["current", "withdrawn", "superseded"],
            "restatement_reason_codes": [
                "nameserver_pair_corrected",
                "change_instant_corrected",
                "plan_repinned_to_newer_version",
            ],
            "window_reason_codes": [
                "window_opened",
                "window_corrected",
                "second_window_after_mismatch",
            ],
            "close_refusal_codes": [
                "NO_PERFORMED_CHANGE",
                "ACCEPTANCE_NOT_ACCEPTED",
                "EVIDENCE_KIND_MISSING",
                "ACCEPTANCE_STALE",
            ],
            "acceptance_standings": ["accepted", "revision_requested", "returned_incomplete"],
            "unit_rules": {
                "instants": "UTC ISO-8601",
                "window_timezone": PACIFIC_TZ,
                "nameservers": "lowercase FQDN set of exactly two",
                "network": "CIDR",
                "ttl": "integer seconds",
            },
        }

    @tool
    def record_documentation_pin(
        self,
        case_reference: str,
        doc_source_url: str,
        doc_version_label: str,
        doc_published_at: str,
        doc_standing_at_pin: str,
        target_nameservers: List[str],
        serving_network_cidr: str,
        delegation_ttl_seconds: int,
        save_ahead_requirement: str,
    ) -> dict:
        """Record the migration-guide version the plan rests on, with the requirement lines that version names.

        Only a version whose standing is current may be pinned, and only one pin per case is active;
        use repin_documentation_version to replace it. The network is recorded as received and never
        verified here.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            doc_source_url: Source URL of the guide as reported by PlatformDocs.
            doc_version_label: Numbered version label as reported, e.g. "4".
            doc_published_at: Publication date, YYYY-MM-DD, not later than today locally.
            doc_standing_at_pin: current, withdrawn or superseded; only current is accepted.
            target_nameservers: Exactly two lowercase FQDNs, compared as an unordered set.
            serving_network_cidr: IPv4 CIDR the version names, e.g. 198.51.100.0/24.
            delegation_ttl_seconds: Positive integer TTL seconds; drives verification_not_before.
            save_ahead_requirement: The version's save-ahead wording, stored verbatim.

        Returns:
            {case_reference, case_status, pin} with the issued pin_id and the recorded requirement lines.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        if self._active_pin(state, case_reference) is not None:
            return _error(
                "PIN_ALREADY_ACTIVE",
                "The case already holds an active pin; use repin_documentation_version to replace it.",
                "case_reference",
            )
        fields, err = self._pin_args(
            state,
            doc_source_url,
            doc_version_label,
            doc_published_at,
            doc_standing_at_pin,
            target_nameservers,
            serving_network_cidr,
            delegation_ttl_seconds,
            save_ahead_requirement,
        )
        if err:
            return err
        previous_status = case["status"]
        pin_id = self._alloc(state, "pin_seq", "PIN", 4)
        state["pins"][pin_id] = DocumentationPin(
            pin_id=pin_id,
            case_reference=case_reference,
            state="active",
            pinned_by=state["operator"],
            pinned_at=_fmt(self._now(state)),
            **fields
        ).model_dump()
        status = self._recompute_status(state, case_reference)
        self._append_event(
            state, case_reference, "pin_recorded", "pin", pin_id, None, previous_status, status
        )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {
            "case_reference": case_reference,
            "case_status": status,
            "pin": _pin_public(self.config.pins[pin_id].model_dump()),
        }

    @tool
    def repin_documentation_version(
        self,
        case_reference: str,
        doc_source_url: str,
        doc_version_label: str,
        doc_published_at: str,
        doc_standing_at_pin: str,
        target_nameservers: List[str],
        serving_network_cidr: str,
        delegation_ttl_seconds: int,
        save_ahead_requirement: str,
        reason: str,
    ) -> dict:
        """Replace the active documentation pin with a newer current version, keeping the earlier pin readable.

        Any standing performed change that named the retired pin is itself retired as restated with
        reason plan_repinned_to_newer_version, so a fresh change record under the new pin is required.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            doc_source_url: Source URL of the replacement version.
            doc_version_label: Version label of the replacement version, e.g. "5".
            doc_published_at: Publication date of the replacement, YYYY-MM-DD.
            doc_standing_at_pin: Standing of the replacement; only current is accepted.
            target_nameservers: Exactly two lowercase FQDNs the replacement names.
            serving_network_cidr: IPv4 CIDR the replacement names.
            delegation_ttl_seconds: Positive integer TTL seconds the replacement names.
            save_ahead_requirement: The replacement version's save-ahead wording.
            reason: doc_version_withdrawn or doc_version_superseded.

        Returns:
            {case_reference, case_status, active_pin, superseded_pin, retired_change, standing_change};
            retired_change is null when no standing change cited the old pin.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        old_pin = self._active_pin(state, case_reference)
        if old_pin is None:
            return _error(
                "NO_ACTIVE_PIN", "The case has no active documentation pin to replace.", "case_reference"
            )
        if reason not in ("doc_version_withdrawn", "doc_version_superseded"):
            return _error(
                "INVALID_REASON",
                "reason must be doc_version_withdrawn or doc_version_superseded.",
                "reason",
            )
        fields, err = self._pin_args(
            state,
            doc_source_url,
            doc_version_label,
            doc_published_at,
            doc_standing_at_pin,
            target_nameservers,
            serving_network_cidr,
            delegation_ttl_seconds,
            save_ahead_requirement,
        )
        if err:
            return err
        previous_status = case["status"]
        pin_id = self._alloc(state, "pin_seq", "PIN", 4)
        stamp = _fmt(self._now(state))
        old_pin["state"] = "superseded"
        old_pin["superseded_by_pin_id"] = pin_id
        state["pins"][pin_id] = DocumentationPin(
            pin_id=pin_id,
            case_reference=case_reference,
            state="active",
            pinned_by=state["operator"],
            pinned_at=stamp,
            **fields
        ).model_dump()
        retired = None
        change = self._standing_change(state, case_reference)
        if change is not None and change["documentation_pin_id"] == old_pin["pin_id"]:
            change["state"] = "restated"
            change["restatement_reason_code"] = "plan_repinned_to_newer_version"
            change["restated_at"] = stamp
            retired = change
        status = self._recompute_status(state, case_reference)
        self._append_event(
            state, case_reference, "pin_superseded", "pin", old_pin["pin_id"], reason, previous_status, status
        )
        self._append_event(
            state, case_reference, "pin_recorded", "pin", pin_id, None, previous_status, status
        )
        if retired is not None:
            self._append_event(
                state,
                case_reference,
                "change_restated",
                "change",
                retired["change_id"],
                "plan_repinned_to_newer_version",
                previous_status,
                status,
            )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        standing = self._standing_change(self._state(), case_reference)
        return {
            "case_reference": case_reference,
            "case_status": status,
            "active_pin": _pin_public(self.config.pins[pin_id].model_dump()),
            "superseded_pin": {
                "pin_id": old_pin["pin_id"],
                "doc_version_label": old_pin["doc_version_label"],
                "state": old_pin["state"],
                "superseded_by_pin_id": old_pin["superseded_by_pin_id"],
            },
            "retired_change": (
                {
                    "change_id": retired["change_id"],
                    "state": retired["state"],
                    "restatement_reason_code": retired["restatement_reason_code"],
                    "restated_at": retired["restated_at"],
                }
                if retired
                else None
            ),
            "standing_change": _change_public(standing) if standing else None,
        }

    @tool
    def record_performed_change(
        self, case_reference: str, changed_at: str, saved_nameservers: List[str]
    ) -> dict:
        """Record the nameserver delegation actually saved at the registrar against the pinned guide version.

        The instant must fall inside the active cutover window and not after the current instant. The
        record is the coordinator's own log, not evidence that the public delegation changed; only
        DomainDesk's post-change read is that evidence.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            changed_at: UTC instant the delegation was saved, ISO-8601, e.g. 2026-07-20T20:12:00Z.
            saved_nameservers: The two nameservers actually saved; normalized to lowercase and
                compared as an unordered set with the pinned pair.

        Returns:
            {case_reference, case_status, change} with the change_id, the saved pair, whether it
            matches the documented pair, and verification_not_before.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        if self._standing_change(state, case_reference) is not None:
            return _error(
                "CHANGE_ALREADY_RECORDED",
                "The case already holds a standing performed change; restate or void it first.",
                "case_reference",
            )
        pin = self._active_pin(state, case_reference)
        if pin is None:
            return _error(
                "NO_ACTIVE_PIN", "The case has no active documentation pin.", "case_reference"
            )
        window = self._active_window(state, case_reference)
        now = self._now(state)
        instant, err = self._change_instant(window, changed_at, now)
        if err:
            return err
        published_at = datetime.combine(
            _parse_date(pin["doc_published_at"]), datetime.min.time()
        ).replace(tzinfo=timezone.utc)
        if published_at >= instant:
            return _error(
                "DOC_VERSION_NOT_CURRENT",
                "The pinned version published %s does not predate the change instant %s."
                % (pin["doc_published_at"], _fmt(instant)),
                "changed_at",
            )
        pair, err = _nameserver_pair(saved_nameservers)
        if err:
            return err
        previous_status = case["status"]
        change = self._build_change(state, case, pin, window, instant, pair, None)
        status = self._recompute_status(state, case_reference)
        self._append_event(
            state,
            case_reference,
            "change_recorded",
            "change",
            change["change_id"],
            None,
            previous_status,
            status,
        )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {
            "case_reference": case_reference,
            "case_status": status,
            "change": _change_public(self.config.changes[change["change_id"]].model_dump()),
        }

    @tool
    def restate_performed_change(
        self,
        case_reference: str,
        changed_at: str,
        saved_nameservers: List[str],
        reason_code: str,
    ) -> dict:
        """Correct the case's standing change record, retiring the earlier one as restated but keeping it readable.

        A non-void acceptance mirror that cited the retired record is itself voided, returning the case
        to the coordinator. The corrected instant must lie inside the case's active window.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            changed_at: Corrected UTC instant the delegation was saved, inside the active window.
            saved_nameservers: Corrected pair actually saved, two lowercase FQDNs compared as a set.
            reason_code: nameserver_pair_corrected or change_instant_corrected.

        Returns:
            {case_reference, case_status, standing_change, retired_change, voided_mirror}; the standing
            change carries the recomputed verification_not_before.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        if reason_code not in ("nameserver_pair_corrected", "change_instant_corrected"):
            return _error(
                "INVALID_REASON",
                "reason_code must be nameserver_pair_corrected or change_instant_corrected.",
                "reason_code",
            )
        previous = self._standing_change(state, case_reference)
        if previous is None:
            return _error(
                "NO_STANDING_CHANGE",
                "The case has no standing performed change to restate.",
                "case_reference",
            )
        pin = self._active_pin(state, case_reference)
        if pin is None:
            return _error(
                "NO_ACTIVE_PIN", "The case has no active documentation pin.", "case_reference"
            )
        window = self._active_window(state, case_reference)
        now = self._now(state)
        instant, err = self._change_instant(window, changed_at, now)
        if err:
            return err
        pair, err = _nameserver_pair(saved_nameservers)
        if err:
            return err
        previous_status = case["status"]
        stamp = _fmt(now)
        previous["state"] = "restated"
        previous["restatement_reason_code"] = reason_code
        previous["restated_at"] = stamp
        voided_mirror = self._latest_mirror(state, case_reference)
        if voided_mirror is not None and voided_mirror["cited_change_id"] == previous["change_id"]:
            voided_mirror["voided_at"] = stamp
            voided_mirror["void_reason"] = "change_restated"
        else:
            voided_mirror = None
        change = self._build_change(state, case, pin, window, instant, pair, previous["change_id"])
        status = self._recompute_status(state, case_reference)
        self._append_event(
            state, case_reference, "change_restated", "change", change["change_id"], reason_code,
            previous_status, status,
        )
        if voided_mirror is not None:
            self._append_event(
                state, case_reference, "mirror_voided", "mirror", voided_mirror["mirror_id"],
                "change_restated", previous_status, status,
            )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {
            "case_reference": case_reference,
            "case_status": status,
            "standing_change": _change_public(self.config.changes[change["change_id"]].model_dump()),
            "retired_change": {
                "change_id": previous["change_id"],
                "state": previous["state"],
                "restatement_reason_code": previous["restatement_reason_code"],
                "restated_at": previous["restated_at"],
            },
            "voided_mirror": (
                {
                    "mirror_id": voided_mirror["mirror_id"],
                    "standing": voided_mirror["standing"],
                    "voided_at": voided_mirror["voided_at"],
                    "void_reason": voided_mirror["void_reason"],
                }
                if voided_mirror
                else None
            ),
        }

    @tool
    def void_performed_change(self, case_reference: str, void_reason: str) -> dict:
        """Retire a standing change recorded against the wrong case or one never actually saved.

        The record stays readable but is no longer citable, and any non-void acceptance mirror that
        cited it is voided too. A case whose only change is void can never close as migrated.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            void_reason: Why the record is retired, stored verbatim and read back.

        Returns:
            {case_reference, case_status, voided_change, voided_mirror, standing_change}.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        reason, err = _text(void_reason, "void_reason", "VOID_REASON_REQUIRED")
        if err:
            return err
        change = self._standing_change(state, case_reference)
        if change is None:
            return _error(
                "NO_STANDING_CHANGE",
                "The case has no standing performed change to void.",
                "case_reference",
            )
        previous_status = case["status"]
        stamp = _fmt(self._now(state))
        change["state"] = "voided"
        change["voided_at"] = stamp
        change["void_reason"] = reason
        mirror = self._latest_mirror(state, case_reference)
        voided_mirror = None
        if mirror is not None:
            mirror["voided_at"] = stamp
            mirror["void_reason"] = "cited_change_voided"
            voided_mirror = mirror
        status = self._recompute_status(state, case_reference)
        self._append_event(
            state, case_reference, "change_voided", "change", change["change_id"], reason,
            previous_status, status,
        )
        if voided_mirror is not None:
            self._append_event(
                state, case_reference, "mirror_voided", "mirror", voided_mirror["mirror_id"],
                "cited_change_voided", previous_status, status,
            )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {
            "case_reference": case_reference,
            "case_status": status,
            "voided_change": {
                "change_id": change["change_id"],
                "state": change["state"],
                "voided_at": change["voided_at"],
                "void_reason": change["void_reason"],
            },
            "voided_mirror": (
                {
                    "mirror_id": voided_mirror["mirror_id"],
                    "acceptance_reference": voided_mirror["acceptance_reference"],
                    "voided_at": voided_mirror["voided_at"],
                    "void_reason": voided_mirror["void_reason"],
                }
                if voided_mirror
                else None
            ),
            "standing_change": None,
        }

    @tool
    def amend_cutover_window(
        self,
        case_reference: str,
        window_start_local: str,
        window_end_local: str,
        window_timezone: str,
        reason_code: str,
        client_agreement_reference: str,
    ) -> dict:
        """Record a corrected or second cutover window, superseding the previous one while keeping it readable.

        This is the recovery path when the post-change public read still shows the old nameservers and a
        fresh save is needed. A change recorded under the superseded window stays readable but no longer
        validates closure until a fresh change is recorded inside the new window.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            window_start_local: Local Pacific start, YYYY-MM-DDTHH:MM:SS.
            window_end_local: Local Pacific end, YYYY-MM-DDTHH:MM:SS; must be after the start.
            window_timezone: America/Los_Angeles only.
            reason_code: window_corrected or second_window_after_mismatch.
            client_agreement_reference: The client's reference agreeing the new window; mandatory for
                second_window_after_mismatch.

        Returns:
            {case_reference, case_status, active_window, superseded_window, standing_change}; the
            standing change reports valid_for_closure false when its window was superseded.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        if reason_code not in ("window_corrected", "second_window_after_mismatch"):
            return _error(
                "INVALID_REASON",
                "reason_code must be window_corrected or second_window_after_mismatch.",
                "reason_code",
            )
        if window_timezone != PACIFIC_TZ:
            return _error(
                "INVALID_TIMEZONE", "window_timezone must be %s." % PACIFIC_TZ, "window_timezone"
            )
        try:
            start_local = _parse_local(window_start_local)
        except (ValueError, TypeError):
            return _error(
                "INVALID_WINDOW",
                "window_start_local must be local wall-clock time YYYY-MM-DDTHH:MM:SS.",
                "window_start_local",
            )
        try:
            end_local = _parse_local(window_end_local)
        except (ValueError, TypeError):
            return _error(
                "INVALID_WINDOW",
                "window_end_local must be local wall-clock time YYYY-MM-DDTHH:MM:SS.",
                "window_end_local",
            )
        if end_local <= start_local:
            return _error(
                "INVALID_WINDOW",
                "window_end_local must be after window_start_local.",
                "window_end_local",
            )
        agreement, err = _text(client_agreement_reference, "client_agreement_reference", "INVALID_WINDOW")
        if err:
            return err
        start_at = _local_to_utc(start_local)
        end_at = _local_to_utc(end_local)
        now = self._now(state)
        old_window = self._active_window(state, case_reference)
        change = self._standing_change(state, case_reference)
        if reason_code == "window_corrected":
            if change is not None:
                changed = _parse_instant(change["changed_at"])
                if start_at <= changed <= end_at:
                    return _error(
                        "WINDOW_OVERLAPS_CHANGE",
                        "The corrected window may not overlap the standing change instant %s."
                        % change["changed_at"],
                        "window_start_local",
                    )
        else:
            if old_window is not None and start_at <= _parse_instant(old_window["window_end_at"]):
                return _error(
                    "WINDOW_NOT_AFTER_PREVIOUS",
                    "A second window must start after the previous window ends at %s."
                    % old_window["window_end_at"],
                    "window_start_local",
                )
            if start_at <= now:
                return _error(
                    "WINDOW_NOT_IN_FUTURE",
                    "A second window must start after the current instant %s." % _fmt(now),
                    "window_start_local",
                )
        previous_status = case["status"]
        window_id = self._alloc(state, "window_seq", "WIN", 4)
        stamp = _fmt(now)
        if old_window is not None:
            old_window["state"] = "superseded"
        state["windows"][window_id] = CutoverWindow(
            window_id=window_id,
            case_reference=case_reference,
            window_start_local=window_start_local,
            window_end_local=window_end_local,
            window_timezone=PACIFIC_TZ,
            window_start_at=_fmt(start_at),
            window_end_at=_fmt(end_at),
            state="active",
            reason_code=reason_code,
            client_agreement_reference=agreement,
            recorded_by=state["operator"],
            recorded_at=stamp,
        ).model_dump()
        case["client_acceptance_due_at"] = _fmt(_end_of_local_day_utc(end_local))
        status = self._recompute_status(state, case_reference)
        self._append_event(
            state, case_reference, "window_amended", "window", window_id, reason_code,
            previous_status, status,
        )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        active = self.config.windows[window_id].model_dump()
        standing = self._standing_change(self._state(), case_reference)
        return {
            "case_reference": case_reference,
            "case_status": status,
            "active_window": _window_public(active),
            "superseded_window": (
                {
                    "window_id": old_window["window_id"],
                    "state": old_window["state"],
                    "window_start_at": old_window["window_start_at"],
                    "window_end_at": old_window["window_end_at"],
                }
                if old_window
                else None
            ),
            "standing_change": (
                {
                    "change_id": standing["change_id"],
                    "window_id": standing["window_id"],
                    "state": standing["state"],
                    "valid_for_closure": standing["window_id"] == window_id,
                }
                if standing
                else None
            ),
        }

    @tool
    def amend_case_header(
        self,
        case_reference: str,
        reason: str,
        hostname: Optional[str] = None,
        client_name: Optional[str] = None,
        client_owner_name: Optional[str] = None,
        source_host: Optional[str] = None,
        target_host: Optional[str] = None,
    ) -> dict:
        """Correct caller-supplied case facts recorded wrongly at open, keeping the case reference intact.

        Header fields are locked once a standing performed change or a non-void acceptance mirror exists;
        void those first. The case reference is never reissued.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            reason: Why the header is being corrected, stored verbatim.
            hostname: Corrected lowercase FQDN; unchanged when omitted.
            client_name: Corrected client business name; unchanged when omitted.
            client_owner_name: Corrected owner name; unchanged when omitted.
            source_host: Corrected host the site is leaving; unchanged when omitted.
            target_host: Corrected managed host; unchanged when omitted.

        Returns:
            {case} with the corrected header, its unchanged reference and its recomputed status.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        note, err = _text(reason, "reason", "REASON_REQUIRED")
        if err:
            return err
        if self._standing_change(state, case_reference) is not None:
            return _error(
                "HEADER_LOCKED",
                "The case header cannot change while a standing change exists; void it first.",
                "case_reference",
            )
        if self._latest_mirror(state, case_reference) is not None:
            return _error(
                "HEADER_LOCKED",
                "The case header cannot change while an acceptance mirror exists; void it first.",
                "case_reference",
            )
        supplied = {
            "hostname": hostname,
            "client_name": client_name,
            "client_owner_name": client_owner_name,
            "source_host": source_host,
            "target_host": target_host,
        }
        changes = {key: value for key, value in supplied.items() if value is not None}
        if not changes:
            return _error(
                "NO_FIELDS_SUPPLIED",
                "Supply at least one of hostname, client_name, client_owner_name, source_host, target_host.",
                "case_reference",
            )
        if "hostname" in changes:
            if not _is_fqdn(changes["hostname"]):
                return _error(
                    "INVALID_HOSTNAME",
                    "hostname must be a lowercase FQDN of at least two labels, without scheme, path or trailing dot.",
                    "hostname",
                )
            for other in state["cases"].values():
                if (
                    other["case_reference"] != case_reference
                    and other["hostname"] == changes["hostname"]
                    and other["status"] != "voided"
                ):
                    return _error(
                        "DUPLICATE_HOSTNAME",
                        "A non-void case already exists for this hostname: %s." % other["case_reference"],
                        "hostname",
                    )
        for key, value in changes.items():
            if key != "hostname":
                text, err = _text(value, key)
                if err:
                    return err
                changes[key] = text
        previous_status = case["status"]
        case.update(changes)
        status = self._recompute_status(state, case_reference)
        self._append_event(
            state, case_reference, "case_header_amended", "case", case_reference, note,
            previous_status, status,
        )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {"case": _case_public(self.config.cases[case_reference].model_dump())}

    @tool
    def record_acceptance_standing(
        self,
        case_reference: str,
        acceptance_reference: str,
        standing: str,
        signer_name: str,
        signer_role: str,
        signed_at: str,
        cited_change_id: str,
        cited_documentation_pin_id: str,
        cited_evidence: Dict[str, Dict[str, str]],
        disputed_evidence_kinds: Optional[List[str]] = None,
    ) -> dict:
        """Mirror AcceptanceDesk's numbered acceptance record onto the case so it can be closed or returned.

        Only the client side may sign, and the signing instant may not precede the standing change's
        verification_not_before. An accepted standing must cite all five required evidence kinds; a
        revision or incomplete return must name at least one disputed kind. The signed-in
        coordinator and the case opener are studio staff, so they are refused as signers in either role.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            acceptance_reference: AcceptanceDesk's numbered record reference, e.g. ACC-2026-0042.
            standing: accepted, revision_requested or returned_incomplete, stored as received.
            signer_name: Who signed the client decision; must equal the case owner for role owner.
            signer_role: owner or named_delegate; only the client side may sign, and a studio-side
                signer_name is refused with SIGNER_NOT_CLIENT.
            signed_at: UTC signing instant, not before the change's verification_not_before.
            cited_change_id: The performed change the acceptance cites; must be the standing change.
            cited_documentation_pin_id: The documentation pin cited; must be the active pin.
            cited_evidence: {evidence-kind: {reference, instant (UTC ISO-8601)}} as stated downstream.
            disputed_evidence_kinds: Evidence codes disputed or missing; required non-empty for
                revision_requested and returned_incomplete, empty for accepted.

        Returns:
            {case_reference, case_status, mirror} with the mirror_id, signer, signing instant,
            acceptance_late and the cited evidence references with their instants.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        change = self._standing_change(state, case_reference)
        if change is None:
            return _error(
                "NO_PERFORMED_CHANGE",
                "The case has no standing performed change for an acceptance to cite.",
                "case_reference",
            )
        pin = self._active_pin(state, case_reference)
        if self._latest_mirror(state, case_reference) is not None:
            return _error(
                "MIRROR_ALREADY_RECORDED",
                "A non-void acceptance mirror already exists; void it before recording another.",
                "case_reference",
            )
        reference, err = _text(acceptance_reference, "acceptance_reference", "INVALID_MIRROR")
        if err:
            return err
        if standing not in ("accepted", "revision_requested", "returned_incomplete"):
            return _error(
                "INVALID_STANDING",
                "standing must be accepted, revision_requested or returned_incomplete.",
                "standing",
            )
        if signer_role not in ("owner", "named_delegate"):
            return _error(
                "INVALID_SIGNER_ROLE", "signer_role must be owner or named_delegate.", "signer_role"
            )
        name, err = _text(signer_name, "signer_name", "INVALID_MIRROR")
        if err:
            return err
        studio_identities = {
            _identity_key(state["operator"]),
            _identity_key(case["opened_by"]),
        }
        studio_identities.discard("")
        if _identity_key(name) in studio_identities:
            return _error(
                "SIGNER_NOT_CLIENT",
                "%r is studio staff and cannot sign the client decision; only the client owner or a "
                "client-side named delegate may sign." % name,
                "signer_name",
            )
        if signer_role == "owner" and name != case["client_owner_name"]:
            return _error(
                "SIGNER_NOT_CLIENT",
                "An owner-role signature must be the case owner %r, not %r."
                % (case["client_owner_name"], name),
                "signer_name",
            )
        signed, err = _instant(signed_at, "signed_at")
        if err:
            return err
        now = self._now(state)
        if signed > now:
            return _error(
                "INVALID_INSTANT",
                "signed_at cannot be later than the current instant %s." % _fmt(now),
                "signed_at",
            )
        if signed < _parse_instant(change["changed_at"]):
            return _error(
                "SIGNED_BEFORE_CHANGE",
                "The signing instant precedes the change record's changed_at %s."
                % change["changed_at"],
                "signed_at",
            )
        if signed < _parse_instant(change["verification_not_before"]):
            return _error(
                "SIGNED_BEFORE_VERIFICATION",
                "The signing instant precedes the change record's verification_not_before %s."
                % change["verification_not_before"],
                "signed_at",
            )
        if cited_change_id != change["change_id"]:
            return _error(
                "ACCEPTANCE_STALE",
                "cited_change_id must be the case's standing change %r." % change["change_id"],
                "cited_change_id",
            )
        if pin is None or cited_documentation_pin_id != pin["pin_id"]:
            return _error(
                "ACCEPTANCE_STALE",
                "cited_documentation_pin_id must be the case's active pin %r."
                % (pin["pin_id"] if pin else None),
                "cited_documentation_pin_id",
            )
        if not isinstance(cited_evidence, dict):
            return _error(
                "INVALID_MIRROR",
                "cited_evidence must map evidence kinds to {reference, instant}.",
                "cited_evidence",
            )
        clean_evidence: Dict[str, CitedEvidence] = {}
        for kind, payload in cited_evidence.items():
            if kind not in EVIDENCE_KINDS:
                return _error(
                    "INVALID_MIRROR",
                    "cited_evidence key %r is not one of the required evidence kinds." % kind,
                    "cited_evidence",
                )
            if not isinstance(payload, dict):
                return _error(
                    "INVALID_MIRROR",
                    "cited_evidence[%s] must be {reference, instant}." % kind,
                    "cited_evidence",
                )
            ref, err = _text(payload.get("reference"), "cited_evidence.%s.reference" % kind, "INVALID_MIRROR")
            if err:
                return err
            when, err = _instant(payload.get("instant"), "cited_evidence.%s.instant" % kind)
            if err:
                return err
            clean_evidence[kind] = CitedEvidence(reference=ref, instant=_fmt(when))
        disputed = [] if disputed_evidence_kinds is None else disputed_evidence_kinds
        if not isinstance(disputed, list) or any(not isinstance(k, str) for k in disputed):
            return _error(
                "INVALID_MIRROR",
                "disputed_evidence_kinds must be a list of evidence codes.",
                "disputed_evidence_kinds",
            )
        for kind in disputed:
            if kind not in EVIDENCE_KINDS:
                return _error(
                    "INVALID_MIRROR",
                    "disputed_evidence_kinds contains %r, which is not an evidence kind." % kind,
                    "disputed_evidence_kinds",
                )
        if standing == "accepted":
            missing = [kind for kind in EVIDENCE_KINDS if kind not in clean_evidence]
            if missing:
                return _error(
                    "EVIDENCE_KIND_MISSING",
                    "An accepted standing must cite every required evidence kind; missing: %s."
                    % ", ".join(missing),
                    "cited_evidence",
                )
            if disputed:
                return _error(
                    "INVALID_MIRROR",
                    "An accepted standing cannot dispute evidence kinds.",
                    "disputed_evidence_kinds",
                )
        elif not disputed:
            return _error(
                "INVALID_MIRROR",
                "A %s standing must name at least one disputed or missing evidence kind." % standing,
                "disputed_evidence_kinds",
            )
        previous_status = case["status"]
        mirror_id = self._alloc(state, "mirror_seq", "MIR", 4)
        state["mirrors"][mirror_id] = AcceptanceMirror(
            mirror_id=mirror_id,
            case_reference=case_reference,
            acceptance_reference=reference,
            standing=standing,
            signer_name=name,
            signer_role=signer_role,
            signed_at=_fmt(signed),
            acceptance_late=signed > _parse_instant(case["client_acceptance_due_at"]),
            cited_change_id=change["change_id"],
            cited_documentation_pin_id=pin["pin_id"],
            cited_evidence=clean_evidence,
            disputed_evidence_kinds=disputed,
            recorded_by=state["operator"],
            recorded_at=_fmt(now),
        ).model_dump()
        status = self._recompute_status(state, case_reference)
        self._append_event(
            state, case_reference, "mirror_recorded", "mirror", mirror_id, None, previous_status, status
        )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {
            "case_reference": case_reference,
            "case_status": status,
            "mirror": self._mirror_payload(mirror_id),
        }

    @tool
    def void_acceptance_standing(self, case_reference: str, void_reason: str) -> dict:
        """Retire a mirrored standing recorded against the wrong case or acceptance reference.

        The mirror stays readable but is never citable, and the case returns to the coordinator's step.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            void_reason: Why the mirror is retired, stored verbatim and read back.

        Returns:
            {case_reference, case_status, voided_mirror, latest_mirror} where latest_mirror is null.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        reason, err = _text(void_reason, "void_reason", "VOID_REASON_REQUIRED")
        if err:
            return err
        mirror = self._latest_mirror(state, case_reference)
        if mirror is None:
            return _error(
                "NO_ACTIVE_MIRROR",
                "The case has no non-void acceptance mirror to void.",
                "case_reference",
            )
        previous_status = case["status"]
        stamp = _fmt(self._now(state))
        mirror["voided_at"] = stamp
        mirror["void_reason"] = reason
        status = self._recompute_status(state, case_reference)
        self._append_event(
            state, case_reference, "mirror_voided", "mirror", mirror["mirror_id"], reason,
            previous_status, status,
        )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {
            "case_reference": case_reference,
            "case_status": status,
            "voided_mirror": {
                "mirror_id": mirror["mirror_id"],
                "acceptance_reference": mirror["acceptance_reference"],
                "standing": mirror["standing"],
                "voided_at": mirror["voided_at"],
                "void_reason": mirror["void_reason"],
            },
            "latest_mirror": None,
        }

    @tool
    def close_case(self, case_reference: str) -> dict:
        """Close the migration as migrated and accepted on the strength of the mirrored client acceptance.

        The case is never closed on the coordinator's own change record: the standing change must belong
        to the active window, the latest non-void mirror must stand accepted, cite that change and the
        active pin, and carry all five required evidence kinds.

        Args:
            case_reference: Case key such as MIG-2026-0001.

        Returns:
            {case, standing_change, accepted_mirror} with close_basis naming the acceptance reference,
            change id and pin relied on.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        change = self._standing_change(state, case_reference)
        if change is None:
            return _error(
                "NO_PERFORMED_CHANGE",
                "The case has no standing performed change to close on.",
                "case_reference",
            )
        window = self._active_window(state, case_reference)
        if window is None or change["window_id"] != window["window_id"]:
            return _error(
                "CHANGE_NOT_VALID_FOR_WINDOW",
                "The standing change belongs to a superseded window; record a fresh change inside the active window.",
                "case_reference",
            )
        mirror = self._latest_mirror(state, case_reference)
        if mirror is None or mirror["standing"] != "accepted":
            return _error(
                "ACCEPTANCE_NOT_ACCEPTED",
                "The case holds no non-void acceptance mirror standing accepted.",
                "case_reference",
            )
        pin = self._active_pin(state, case_reference)
        if (
            mirror["cited_change_id"] != change["change_id"]
            or pin is None
            or mirror["cited_documentation_pin_id"] != pin["pin_id"]
            or _parse_instant(mirror["signed_at"]) < _parse_instant(change["verification_not_before"])
        ):
            return _error(
                "ACCEPTANCE_STALE",
                "The acceptance cites a change or pin that is no longer the case's current one.",
                "case_reference",
            )
        missing = [kind for kind in case["required_evidence_kinds"] if kind not in mirror["cited_evidence"]]
        if missing:
            return _error(
                "EVIDENCE_KIND_MISSING",
                "The acceptance does not cite every required evidence kind; missing: %s."
                % ", ".join(missing),
                "cited_evidence",
            )
        previous_status = case["status"]
        stamp = _fmt(self._now(state))
        case["status"] = "migrated_accepted"
        case["closed_at"] = stamp
        case["close_basis"] = CloseBasis(
            acceptance_reference=mirror["acceptance_reference"],
            change_id=change["change_id"],
            documentation_pin_id=pin["pin_id"],
        ).model_dump()
        self._append_event(
            state, case_reference, "case_closed", "case", case_reference, None,
            previous_status, "migrated_accepted",
        )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {
            "case": _case_public(self.config.cases[case_reference].model_dump()),
            "standing_change": _change_public(self.config.changes[change["change_id"]].model_dump()),
            "accepted_mirror": self._mirror_payload(mirror["mirror_id"]),
        }

    @tool
    def void_case(self, case_reference: str, void_reason: str) -> dict:
        """Abandon a case that will not be migrated, releasing its hostname for a fresh case.

        Refused while a standing performed change or a non-void acceptance mirror exists; void those
        first. A voided case is terminal and can never become migrated_accepted.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            void_reason: Why the case is abandoned, stored verbatim and read back.

        Returns:
            {case} with status voided, the voided_at instant and the recorded reason.
        """
        state = self._state()
        case, err = self._open_case_or_error(state, case_reference)
        if err:
            return err
        reason, err = _text(void_reason, "void_reason", "VOID_REASON_REQUIRED")
        if err:
            return err
        if self._standing_change(state, case_reference) is not None:
            return _error(
                "CHANGE_EXISTS",
                "A case with a standing performed change cannot be voided; void the change first.",
                "case_reference",
            )
        if self._latest_mirror(state, case_reference) is not None:
            return _error(
                "MIRROR_EXISTS",
                "A case with a non-void acceptance mirror cannot be voided; void the mirror first.",
                "case_reference",
            )
        previous_status = case["status"]
        stamp = _fmt(self._now(state))
        case["status"] = "voided"
        case["voided_at"] = stamp
        case["void_reason"] = reason
        self._append_event(
            state, case_reference, "case_voided", "case", case_reference, reason,
            previous_status, "voided",
        )
        model, err = self._commit(state)
        if err:
            return err
        self._install(model.model_dump())
        return {"case": _case_public(self.config.cases[case_reference].model_dump())}

    @tool
    def list_case_events(
        self,
        case_reference: str,
        subject_type: Optional[str] = None,
        event_type: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read the append-only audit of everything recorded, retired and closed on a case, newest first.

        This is the only read that shows retired pins, restated or voided changes and voided mirrors.

        Args:
            case_reference: Case key such as MIG-2026-0001.
            subject_type: case, window, pin, change or mirror; all subjects when omitted.
            event_type: An event type such as change_restated; all types when omitted.
            page: 1-based page number, defaults to 1.
            page_size: Rows per page, 1-100, defaults to 20.

        Returns:
            {page, page_size, total_count, events}; each row carries subject id, actor, instant,
            reason and the case status before and after the write.
        """
        state = self._state()
        case, err = self._case_or_error(state, case_reference)
        if err:
            return err
        page, page_size, err = _page_args(page, page_size)
        if err:
            return err
        if subject_type is not None and subject_type not in ("case", "window", "pin", "change", "mirror"):
            return _error(
                "INVALID_ARGUMENT",
                "subject_type must be case, window, pin, change or mirror.",
                "subject_type",
            )
        allowed_events = {
            "case_opened",
            "case_header_amended",
            "window_amended",
            "pin_recorded",
            "pin_superseded",
            "change_recorded",
            "change_restated",
            "change_voided",
            "mirror_recorded",
            "mirror_voided",
            "case_closed",
            "case_voided",
        }
        if event_type is not None and event_type not in allowed_events:
            return _error(
                "INVALID_ARGUMENT", "event_type is not a documented event type.", "event_type"
            )
        rows = []
        for event_id in sorted(state["events"], reverse=True):
            event = state["events"][event_id]
            if event["case_reference"] != case_reference:
                continue
            if subject_type is not None and event["subject_type"] != subject_type:
                continue
            if event_type is not None and event["event_type"] != event_type:
                continue
            rows.append(_event_public(event))
        total = len(rows)
        offset = (page - 1) * page_size
        return {
            "page": page,
            "page_size": page_size,
            "total_count": total,
            "events": rows[offset : offset + page_size],
        }


TOOL_CLASS = CutoverDesk
