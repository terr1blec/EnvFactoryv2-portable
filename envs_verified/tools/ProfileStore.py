"""ProfileStore - Linden Design Studio's client-scoped memory desk (offline simulator).

Every persistent fact lives in ``ProfileStore.config`` (a ``ProfileStoreState``).
All endpoint/field shapes are simulator-local and unverified against any vendor API.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on host tzdata availability
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_KEY_RE = re.compile(r"^[a-z0-9._-]{1,64}$")
_VIS_RE = re.compile(r"^VIS-(\d{3})-(\d{2})$")
_OP_RE = re.compile(r"^OP-(\d{3})-(\d{2})$")
_ER_RE = re.compile(r"^ER-(\d{3})-(\d{2})$")
_TAG_RE = re.compile(r"^[a-z0-9]{1,40}$")

NOTE_TEXT_MAX = 4000
NOTE_SOURCE_MAX = 80
CORE_VALUE_MAX = 600
VOID_REASON_MAX = 200
SHORT_DATE = Annotated[str, Field(json_schema_extra={"format": "date"})]

VERIFICATION_CONSTANT = "reference-only, not cryptographic"


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the simulator-local refusal envelope (content-free, ids and codes only)."""
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _parse_exact_date(value) -> Optional[date]:
    """Parse a YYYY-MM-DD calendar date that must serialize back to the exact input."""
    if not isinstance(value, str) or _DATE_RE.match(value) is None:
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_instant(value) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _last_sunday(year: int, month: int) -> date:
    day = date(year, month, 31)
    while day.weekday() != 6:
        day = date.fromordinal(day.toordinal() - 1)
    return day


def _business_date(timestamp: str, zone_name: str) -> Optional[date]:
    """Europe/London calendar date for an instant, using the tz database (UK DST as fallback)."""
    instant = _parse_instant(timestamp)
    if instant is None:
        return None
    if ZoneInfo is not None:
        try:
            return instant.astimezone(ZoneInfo(zone_name)).date()
        except Exception:
            pass
    utc = instant.astimezone(timezone.utc)
    start = datetime(_last_sunday(utc.year, 3).year, 3, _last_sunday(utc.year, 3).day, 1, tzinfo=timezone.utc)
    end = datetime(utc.year, 10, _last_sunday(utc.year, 10).day, 1, tzinfo=timezone.utc)
    offset = timedelta(hours=1) if start <= utc < end else timedelta(0)
    return (utc + offset).date()


def _digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def _matches(haystack: Optional[str], payload: str) -> bool:
    """Literal substring match, plus the digits-only normalized form (no fuzzy matching)."""
    if not haystack:
        return False
    if payload in haystack:
        return True
    digits = _digits(payload)
    if digits and digits in _digits(haystack):
        return True
    return False


def _redact(text: str, payload: str, marker: str) -> str:
    """Remove every literal or digit-normalized occurrence of payload, leaving the marker."""
    if not _matches(text, payload):
        return text
    out = text.replace(payload, marker)
    digits = _digits(payload)
    if digits:
        pattern = "[^0-9]*".join(re.escape(ch) for ch in digits)
        out = re.sub(pattern, marker, out)
    if _matches(out, payload):
        return marker
    return out


def _tokenize(value: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", value.lower())


# --------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------
class ClientScope(BaseModel):
    client_id: str = Field(pattern=r"^CL-\d{3}$", description="Immutable client partition key.")
    client_label: str = Field(description="Display name, deliberately non-unique.")
    organization_label: str = Field(description="Informational organization label.")
    core_capacity_chars: int = Field(default=2000, ge=1)
    summary_max_chars: int = Field(default=800, ge=1)
    created_at: str


class CoreMemoryEntry(BaseModel):
    client_id: str
    key: str = Field(pattern=r"^[a-z0-9._-]{1,64}$")
    value: Optional[str] = Field(default=None, description="Null once erased.")
    value_version: int = Field(ge=1)
    source_ref: str
    status: Literal["active", "erased"]
    tombstone_ref: Optional[str] = None
    updated_at: str


class ArchivalNote(BaseModel):
    archival_id: str = Field(pattern=r"^VIS-\d{3}-\d{2}$")
    client_id: str
    text: Optional[str] = Field(default=None, description="Null once privacy-erased.")
    occurred_on: str
    captured_at: str
    source: str
    tags: List[str] = Field(default_factory=list)
    status: Literal["available", "void", "erased"]
    void_reason: Optional[str] = None
    tombstone_ref: Optional[str] = None
    erased_at: Optional[str] = None


class ClientSummary(BaseModel):
    client_id: str
    text: str
    version: int = Field(ge=1)
    source_refs: List[str] = Field(default_factory=list)
    tombstone_refs: List[str] = Field(default_factory=list)
    status: Literal["current", "needs_review"]
    updated_at: str


class Citation(BaseModel):
    source_system: str
    ref: str
    label: str


class ClientBrief(BaseModel):
    brief_id: str = Field(pattern=r"^BR-\d{3}-\d{2}$")
    brief_version: int = Field(ge=1)
    client_id: str
    issued_at: str
    summary_version: int = Field(ge=1)
    summary_text: str
    evidence_refs: List[str] = Field(default_factory=list)
    tombstone_refs: List[str] = Field(default_factory=list)
    citations: List[Citation] = Field(default_factory=list)
    status: Literal["current", "superseded"]
    superseded_by: Optional[int] = None
    verification: str = VERIFICATION_CONSTANT


class AffectedCounts(BaseModel):
    core_entries: int = 0
    archive_notes: int = 0
    summary_versions: int = 0
    brief_versions: int = 0
    history_events: int = 0


class ErasureReceipt(BaseModel):
    receipt_id: str = Field(pattern=r"^ER-\d{3}-\d{2}$")
    client_id: str
    reason_code: Literal["client_privacy_request", "legal_obligation"]
    request_ref: str
    requested_at: str
    executed_at: str
    target_refs: List[str] = Field(default_factory=list)
    affected: AffectedCounts = Field(default_factory=AffectedCounts)
    statement: str = "payload erased"


class MemoryEvent(BaseModel):
    seq: int = Field(ge=1)
    at: str
    tool: str
    client_id: str
    refs: List[str] = Field(default_factory=list)
    outcome: Literal["applied", "no_op"]


def _opening_clients() -> Dict[str, ClientScope]:
    shared = {"core_capacity_chars": 2000, "summary_max_chars": 800, "created_at": "2026-09-01T08:00:00+00:00"}
    return {
        "CL-104": ClientScope(
            client_id="CL-104", client_label="Alex Morgan", organization_label="North Quay Books", **shared
        ),
        "CL-208": ClientScope(
            client_id="CL-208", client_label="Alex Morgan", organization_label="Orchard School", **shared
        ),
    }


def _opening_core_memory() -> Dict[str, CoreMemoryEntry]:
    return {
        "CL-104:logo.primary": CoreMemoryEntry(
            client_id="CL-104",
            key="logo.primary",
            value="blue",
            value_version=1,
            source_ref="OP-104-01",
            status="active",
            tombstone_ref=None,
            updated_at="2026-09-22T10:00:00+00:00",
        ),
        "CL-208:logo.primary": CoreMemoryEntry(
            client_id="CL-208",
            key="logo.primary",
            value="orange",
            value_version=1,
            source_ref="OP-208-01",
            status="active",
            tombstone_ref=None,
            updated_at="2026-09-23T10:00:00+00:00",
        ),
    }


def _opening_archival_notes() -> Dict[str, ArchivalNote]:
    return {
        "VIS-104-01": ArchivalNote(
            archival_id="VIS-104-01",
            client_id="CL-104",
            text="use the old blue logo",
            occurred_on="2026-09-22",
            captured_at="2026-09-22T10:05:00+00:00",
            source="client email",
            tags=["logo", "blue"],
            status="available",
        ),
        "VIS-104-02": ArchivalNote(
            archival_id="VIS-104-02",
            client_id="CL-104",
            text="use the green logo; the blue logo is obsolete",
            occurred_on="2026-10-02",
            captured_at="2026-10-02T09:30:00+00:00",
            source="client email",
            tags=["logo", "green"],
            status="available",
        ),
        "VIS-104-03": ArchivalNote(
            archival_id="VIS-104-03",
            client_id="CL-104",
            text="please forget the old direct phone 0117-555-0104",
            occurred_on="2026-10-05",
            captured_at="2026-10-05T11:20:00+00:00",
            source="client email",
            tags=["phone", "erasure", "request"],
            status="available",
        ),
    }


def _opening_summaries() -> Dict[str, ClientSummary]:
    return {
        "CL-104": ClientSummary(
            client_id="CL-104",
            text="Blue logo controls (VIS-104-01)",
            version=1,
            source_refs=["VIS-104-01"],
            tombstone_refs=[],
            status="current",
            updated_at="2026-09-22T10:30:00+00:00",
        )
    }


class ProfileStoreState(BaseModel):
    """Complete ProfileStore state; an empty dict yields the opening world."""

    current_time: str = "2026-10-06T09:00:00+00:00"
    time_zone: str = "Europe/London"
    clients: Dict[str, ClientScope] = Field(default_factory=_opening_clients)
    core_memory: Dict[str, CoreMemoryEntry] = Field(default_factory=_opening_core_memory)
    archival_notes: Dict[str, ArchivalNote] = Field(default_factory=_opening_archival_notes)
    summaries: Dict[str, ClientSummary] = Field(default_factory=_opening_summaries)
    briefs: Dict[str, ClientBrief] = Field(default_factory=dict)
    receipts: Dict[str, ErasureReceipt] = Field(default_factory=dict)
    memory_events: List[MemoryEvent] = Field(default_factory=list)


AUTHORING_POLICY = {
    "seed": ["/clients", "/core_memory", "/archival_notes", "/summaries"],
    "advance": [],
    "protected": ["/current_time", "/time_zone", "/briefs", "/receipts", "/memory_events"],
    "collections": {
        "/clients": {"key": "client_id"},
        "/archival_notes": {"key": "archival_id"},
    },
}


def _authoring_check_refs(
    state: ProfileStoreState,
    client_id: str,
    refs: List[str],
    field: str,
    allow_er: bool,
    allow_op: bool,
) -> None:
    suffix = client_id.split("-")[1] if "-" in client_id else ""
    for ref in refs:
        if not isinstance(ref, str):
            raise ValueError(f"{field} must contain strings, got {type(ref).__name__}")
        match = _VIS_RE.match(ref)
        if match is not None:
            if match.group(1) != suffix:
                raise ValueError(
                    f"{field}: '{ref}' belongs to client {match.group(1)}; only {client_id} refs are accepted"
                )
            note = state.archival_notes.get(ref)
            if note is None or note.client_id != client_id:
                raise ValueError(f"{field}: archive note '{ref}' does not exist for {client_id}")
            if note.status != "available":
                raise ValueError(f"{field}: archive note '{ref}' is {note.status}; cite an available note")
            continue
        match = _OP_RE.match(ref)
        if match is not None:
            if not allow_op:
                raise ValueError(f"{field}: operator refs are not accepted here; use VIS-###-## or ER-###-##")
            if match.group(1) != suffix:
                raise ValueError(f"{field}: '{ref}' belongs to client {match.group(1)}; only {client_id} refs are accepted")
            continue
        match = _ER_RE.match(ref)
        if match is not None:
            if not allow_er:
                raise ValueError(f"{field}: '{ref}' is an erasure receipt and cannot be cited here")
            if match.group(1) != suffix:
                raise ValueError(f"{field}: '{ref}' belongs to client {match.group(1)}; only {client_id} refs are accepted")
            receipt = state.receipts.get(ref)
            if receipt is None or receipt.client_id != client_id:
                raise ValueError(f"{field}: erasure receipt '{ref}' does not exist for {client_id}")
            continue
        raise ValueError(f"{field}: '{ref}' is not VIS-###-##, OP-###-## or ER-###-##")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: links, capacities and immutable client rows."""
    old = ProfileStoreState(**before)
    new = ProfileStoreState(**after)

    for client_id, scope in new.clients.items():
        if scope.client_id != client_id:
            raise ValueError(
                f"clients/{client_id}.client_id must equal its key '{client_id}', got '{scope.client_id}'"
            )
        previous = old.clients.get(client_id)
        if previous is not None and previous.model_dump() != scope.model_dump():
            raise ValueError(
                f"clients/{client_id}: client_id, client_label, organization_label, core_capacity_chars, "
                f"summary_max_chars and created_at are immutable"
            )
    for client_id in old.clients:
        if client_id not in new.clients:
            raise ValueError(f"clients/{client_id} cannot be removed by authoring")

    used: Dict[str, int] = {client_id: 0 for client_id in new.clients}
    for store_key, entry in new.core_memory.items():
        expected = f"{entry.client_id}:{entry.key}"
        if store_key != expected:
            raise ValueError(f"core_memory/{store_key} must be stored under '{expected}'")
        if entry.client_id not in new.clients:
            raise ValueError(f"core_memory/{store_key}.client_id '{entry.client_id}' is not a declared client")
        if entry.status == "active":
            if entry.value is None:
                raise ValueError(f"core_memory/{store_key}.value is required while status is active")
            used[entry.client_id] += len(entry.value)
        elif entry.tombstone_ref is None:
            raise ValueError(
                f"core_memory/{store_key}.tombstone_ref is required when status is erased (an ER-###-## receipt)"
            )
        previous_entry = old.core_memory.get(store_key)
        if previous_entry is None or previous_entry.source_ref != entry.source_ref:
            _authoring_check_refs(
                new, entry.client_id, [entry.source_ref], f"core_memory/{store_key}.source_ref", False, True
            )

    for client_id, total in used.items():
        capacity = new.clients[client_id].core_capacity_chars
        if total > capacity:
            raise ValueError(
                f"clients/{client_id}.core_capacity_chars: active core values total {total} characters "
                f"exceeds capacity {capacity}; shorten or erase entries first"
            )

    for archival_id, note in new.archival_notes.items():
        if note.archival_id != archival_id:
            raise ValueError(
                f"archival_notes/{archival_id}.archival_id must equal its key '{archival_id}', got '{note.archival_id}'"
            )
        if note.client_id not in new.clients:
            raise ValueError(
                f"archival_notes/{archival_id}.client_id '{note.client_id}' is not a declared client; "
                f"declare it under clients first"
            )
        suffix = note.client_id.split("-")[1]
        match = _VIS_RE.match(archival_id)
        if match is None or match.group(1) != suffix:
            raise ValueError(
                f"archival_notes/{archival_id}.archival_id must be VIS-{suffix}-<nn> for {note.client_id}"
            )
        if _parse_exact_date(note.occurred_on) is None:
            raise ValueError(
                f"archival_notes/{archival_id}.occurred_on must be a YYYY-MM-DD business date, got '{note.occurred_on}'"
            )
        for tag in note.tags:
            if _TAG_RE.match(tag) is None:
                raise ValueError(
                    f"archival_notes/{archival_id}.tags: '{tag}' is not a lowercase alphanumeric token"
                )
        if note.status == "available" and not note.text:
            raise ValueError(f"archival_notes/{archival_id}.text is required while status is available")
        if note.status == "erased":
            if note.text is not None:
                raise ValueError(f"archival_notes/{archival_id}.text must be null when status is erased")
            if note.tombstone_ref is None or note.tombstone_ref not in new.receipts:
                raise ValueError(
                    f"archival_notes/{archival_id}.tombstone_ref must name an existing ER-###-## receipt"
                )

    for client_id, summary in new.summaries.items():
        if summary.client_id != client_id:
            raise ValueError(
                f"summaries/{client_id}.client_id must equal its key '{client_id}', got '{summary.client_id}'"
            )
        if client_id not in new.clients:
            raise ValueError(f"summaries/{client_id}.client_id '{client_id}' is not a declared client")
        limit = new.clients[client_id].summary_max_chars
        if len(summary.text) > limit:
            raise ValueError(
                f"summaries/{client_id}.text is {len(summary.text)} characters; the limit is {limit}"
            )
        previous_summary = old.summaries.get(client_id)
        if (
            previous_summary is None
            or previous_summary.source_refs != summary.source_refs
            or previous_summary.tombstone_refs != summary.tombstone_refs
        ):
            _authoring_check_refs(
                new, client_id, summary.source_refs, f"summaries/{client_id}.source_refs", True, False
            )
            for ref in summary.tombstone_refs:
                receipt = new.receipts.get(ref)
                if receipt is None or receipt.client_id != client_id:
                    raise ValueError(
                        f"summaries/{client_id}.tombstone_refs references unknown receipt '{ref}'"
                    )

    current_briefs: Dict[str, int] = {}
    for brief_id, brief in new.briefs.items():
        if brief.brief_id != brief_id:
            raise ValueError(f"briefs/{brief_id}.brief_id must equal its key '{brief_id}', got '{brief.brief_id}'")
        if brief.client_id not in new.clients:
            raise ValueError(f"briefs/{brief_id}.client_id '{brief.client_id}' is not a declared client")
        if brief.status == "current":
            current_briefs[brief.client_id] = current_briefs.get(brief.client_id, 0) + 1
    for client_id, count in current_briefs.items():
        if count > 1:
            raise ValueError(f"clients/{client_id}.briefs: at most one brief may be current, found {count}")

    last_seq: Dict[str, int] = {}
    for event in new.memory_events:
        if event.client_id not in new.clients:
            raise ValueError(f"memory_events/{event.seq}.client_id '{event.client_id}' is not a declared client")
        previous = last_seq.get(event.client_id, 0)
        if event.seq <= previous:
            raise ValueError(
                f"memory_events/{event.seq}.seq for {event.client_id} must be greater than {previous}"
            )
        last_seq[event.client_id] = event.seq


DATABASE_SCHEMA = [
    ClientScope,
    CoreMemoryEntry,
    ArchivalNote,
    ClientSummary,
    Citation,
    ClientBrief,
    AffectedCounts,
    ErasureReceipt,
    MemoryEvent,
    ProfileStoreState,
]


# --------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------
class ProfileStore:
    """Linden Design Studio's client-scoped memory desk (offline deterministic simulator)."""

    def __init__(self, config: dict):
        self.config = ProfileStoreState(**config)

    # ---------------- internal helpers ----------------
    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> Optional[date]:
        return _business_date(self.config.current_time, self.config.time_zone)

    @staticmethod
    def _suffix(client_id: str) -> str:
        return client_id.split("-")[1]

    def _client(self, client_id) -> Optional[ClientScope]:
        if not isinstance(client_id, str):
            return None
        return self.config.clients.get(client_id)

    def _scope_dump(self, scope: ClientScope) -> dict:
        return {
            "client_id": scope.client_id,
            "client_label": scope.client_label,
            "organization_label": scope.organization_label,
            "core_capacity_chars": scope.core_capacity_chars,
            "summary_max_chars": scope.summary_max_chars,
            "created_at": scope.created_at,
        }

    def _core_used(self, client_id: str) -> int:
        return sum(
            len(entry.value)
            for entry in self.config.core_memory.values()
            if entry.client_id == client_id and entry.status == "active" and entry.value is not None
        )

    def _core_entries(self, client_id: str) -> List[CoreMemoryEntry]:
        return sorted(
            [entry for entry in self.config.core_memory.values() if entry.client_id == client_id],
            key=lambda entry: entry.key,
        )

    def _notes(self, client_id: str) -> List[ArchivalNote]:
        return sorted(
            [note for note in self.config.archival_notes.values() if note.client_id == client_id],
            key=lambda note: note.archival_id,
        )

    def _briefs(self, client_id: str) -> List[ClientBrief]:
        return sorted(
            [brief for brief in self.config.briefs.values() if brief.client_id == client_id],
            key=lambda brief: brief.brief_version,
        )

    def _receipts(self, client_id: str) -> List[ErasureReceipt]:
        return sorted(
            [receipt for receipt in self.config.receipts.values() if receipt.client_id == client_id],
            key=lambda receipt: (receipt.executed_at, receipt.receipt_id),
        )

    def _events(self, client_id: str) -> List[MemoryEvent]:
        return sorted(
            [event for event in self.config.memory_events if event.client_id == client_id],
            key=lambda event: event.seq,
        )

    def _append_event(self, client_id: str, tool_name: str, refs: List[str], outcome: str) -> MemoryEvent:
        seq = max((event.seq for event in self.config.memory_events if event.client_id == client_id), default=0) + 1
        event = MemoryEvent(
            seq=seq, at=self._now(), tool=tool_name, client_id=client_id, refs=list(refs), outcome=outcome
        )
        self.config.memory_events.append(event)
        return event

    @staticmethod
    def _normalize_key(key) -> Tuple[Optional[str], Optional[dict]]:
        if not isinstance(key, str):
            return None, _refusal("invalid_key", "key must be a string", "key")
        normalized = key.casefold()
        if _KEY_RE.match(normalized) is None:
            return None, _refusal(
                "invalid_key",
                "key must be 1-64 characters matching [a-z0-9._-] after case-folding",
                "key",
            )
        return normalized, None

    def _resolve_ref(self, client_id: str, ref, allow_er: bool = False, field: str = "source_ref"):
        """Return (kind, refusal); kind is archival|operator|receipt."""
        suffix = self._suffix(client_id)
        if not isinstance(ref, str):
            return None, _refusal("unknown_ref", f"{field} must be a string", field)
        match = _VIS_RE.match(ref)
        if match is not None:
            if match.group(1) != suffix:
                return None, _refusal(
                    "cross_client_ref", f"{field} {ref} belongs to another client; use {client_id} refs", field
                )
            note = self.config.archival_notes.get(ref)
            if note is None or note.client_id != client_id:
                return None, _refusal("unknown_ref", f"{field} {ref} does not exist for this client", field)
            if note.status != "available":
                return None, _refusal(
                    "ref_not_available", f"{field} {ref} is {note.status}; cite an available note", field
                )
            return "archival", None
        match = _OP_RE.match(ref)
        if match is not None:
            if match.group(1) != suffix:
                return None, _refusal(
                    "cross_client_ref", f"{field} {ref} belongs to another client; use {client_id} refs", field
                )
            return "operator", None
        match = _ER_RE.match(ref)
        if match is not None:
            if not allow_er:
                return None, _refusal(
                    "unknown_ref",
                    f"{field} must be an available VIS-###-## note or an OP-###-## operator ref",
                    field,
                )
            if match.group(1) != suffix:
                return None, _refusal(
                    "cross_client_ref", f"{field} {ref} belongs to another client; use {client_id} refs", field
                )
            receipt = self.config.receipts.get(ref)
            if receipt is None or receipt.client_id != client_id:
                return None, _refusal("unknown_ref", f"{field} receipt {ref} does not exist for this client", field)
            return "receipt", None
        return None, _refusal(
            "unknown_ref", f"{field} must be an available VIS-###-## note or an OP-###-## operator ref", field
        )

    def _next_sequence(self, existing: List[int]) -> int:
        return max(existing, default=0) + 1

    # ---------------- client scopes ----------------
    @tool
    def list_client_scopes(self) -> dict:
        """List every client partition ProfileStore can serve, with its memory and summary limits.

        Display names are deliberately non-unique, so pick the scope by client_id (or by the case
        scope), never by name; identity and organization resolution belongs to ContactGraph.

        Returns:
            dict with count and clients, each carrying client_id, client_label, organization_label,
            core_capacity_chars, summary_max_chars and created_at, ordered by client_id.
        """
        scopes = [self._scope_dump(scope) for scope in sorted(self.config.clients.values(), key=lambda s: s.client_id)]
        return {"count": len(scopes), "clients": scopes}

    # ---------------- core memory ----------------
    @tool
    def core_memory_list(self, client_id: str) -> dict:
        """Reload one client's core-memory entries and capacity usage after corrections or erasure.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is read.

        Returns:
            dict with client_id, capacity_chars, used_chars (active value characters) and entries sorted
            by key; an erased entry shows value null with status erased and its tombstone_ref.
        """
        scope = self._client(client_id)
        if scope is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        return {
            "client_id": client_id,
            "capacity_chars": scope.core_capacity_chars,
            "used_chars": self._core_used(client_id),
            "entries": [entry.model_dump() for entry in self._core_entries(client_id)],
        }

    @tool
    def core_memory_get(self, client_id: str, key: str) -> dict:
        """Read one core-memory key for the selected client, including its erased tombstone state.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is read.
            key: Core-memory key of 1-64 characters matching [a-z0-9._-]; matched after case-folding.

        Returns:
            dict with client_id and entry (key, value, value_version, source_ref, status, tombstone_ref,
            updated_at). An erased key returns value null plus its tombstone_ref.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        normalized, error = self._normalize_key(key)
        if error is not None:
            return error
        entry = self.config.core_memory.get(f"{client_id}:{normalized}")
        if entry is None:
            return _refusal("not_found", f"core key {normalized} is not present for this client", "key")
        return {"client_id": client_id, "entry": entry.model_dump()}

    @tool
    def core_memory_write(self, client_id: str, key: str, value: str, source_ref: str) -> dict:
        """Add or upsert one core-memory key with an evidence source; corrections should use core_memory_replace.

        The write is refused whole when the key is malformed or erased, the value exceeds 600 characters,
        the source is not an available same-client VIS-... note or matching OP-... ref, or the resulting
        active values would exceed the client's core_capacity_chars.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is written.
            key: Key of 1-64 characters matching [a-z0-9._-], case-folded before use.
            value: Memory value up to 600 characters.
            source_ref: Available same-client VIS-###-## archive id or OP-<client suffix>-<nn> operator ref.

        Returns:
            dict with client_id and the stored entry (key, value, value_version, source_ref, status,
            tombstone_ref, updated_at); a new key starts at value_version 1, an upsert adds one.
        """
        scope = self._client(client_id)
        if scope is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        normalized, error = self._normalize_key(key)
        if error is not None:
            return error
        if not isinstance(value, str):
            return _refusal("validation_error", "value must be a string", "value")
        if len(value) > CORE_VALUE_MAX:
            return _refusal("validation_error", f"value must be at most {CORE_VALUE_MAX} characters", "value")
        kind, error = self._resolve_ref(client_id, source_ref)
        if error is not None:
            return error
        store_key = f"{client_id}:{normalized}"
        existing = self.config.core_memory.get(store_key)
        if existing is not None and existing.status == "erased":
            return _refusal(
                "ref_not_available", f"core key {normalized} is erased and cannot be revived", "key"
            )
        retained = len(existing.value) if existing is not None and existing.value is not None else 0
        projected = self._core_used(client_id) - retained + len(value)
        if projected > scope.core_capacity_chars:
            return _refusal(
                "capacity_exceeded",
                f"active core values would total {projected} characters and exceed the "
                f"{scope.core_capacity_chars}-character capacity; erase or shorten entries first",
                "value",
            )
        entry = CoreMemoryEntry(
            client_id=client_id,
            key=normalized,
            value=value,
            value_version=(existing.value_version + 1) if existing is not None else 1,
            source_ref=source_ref,
            status="active",
            tombstone_ref=None,
            updated_at=self._now(),
        )
        self.config.core_memory[store_key] = entry
        self._append_event(client_id, "core_memory_write", [normalized, source_ref], "applied")
        return {"client_id": client_id, "entry": entry.model_dump()}

    @tool
    def core_memory_replace(
        self, client_id: str, key: str, expected_version: int, new_value: str, source_ref: str
    ) -> dict:
        """Correct an existing core-memory value under an expected-version guard, on the same key.

        A stale expected_version is refused with version_conflict so the caller re-reads instead of
        overwriting; an erased key cannot be corrected, and the resulting active total must still fit
        the client's core_capacity_chars.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is written.
            key: Existing active core-memory key; matched after case-folding.
            expected_version: value_version just read from core_memory_get or core_memory_list.
            new_value: Replacement value up to 600 characters.
            source_ref: Available same-client VIS-###-## archive id or OP-<client suffix>-<nn> operator ref.

        Returns:
            dict with client_id and the corrected entry; value_version is one higher than the version
            that was replaced and the key is unchanged.
        """
        scope = self._client(client_id)
        if scope is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        normalized, error = self._normalize_key(key)
        if error is not None:
            return error
        if isinstance(expected_version, bool) or not isinstance(expected_version, int):
            return _refusal("validation_error", "expected_version must be an integer", "expected_version")
        if not isinstance(new_value, str):
            return _refusal("validation_error", "new_value must be a string", "new_value")
        if len(new_value) > CORE_VALUE_MAX:
            return _refusal("validation_error", f"new_value must be at most {CORE_VALUE_MAX} characters", "new_value")
        store_key = f"{client_id}:{normalized}"
        existing = self.config.core_memory.get(store_key)
        if existing is None:
            return _refusal(
                "not_found", f"core key {normalized} is not present; use core_memory_write to add it", "key"
            )
        if existing.status != "active":
            return _refusal("ref_not_available", f"core key {normalized} is erased and cannot be corrected", "key")
        if existing.value_version != expected_version:
            return _refusal(
                "version_conflict",
                f"expected_version {expected_version} does not match current value_version "
                f"{existing.value_version}; re-read the entry",
                "expected_version",
            )
        kind, error = self._resolve_ref(client_id, source_ref)
        if error is not None:
            return error
        retained = len(existing.value) if existing.value is not None else 0
        projected = self._core_used(client_id) - retained + len(new_value)
        if projected > scope.core_capacity_chars:
            return _refusal(
                "capacity_exceeded",
                f"active core values would total {projected} characters and exceed the "
                f"{scope.core_capacity_chars}-character capacity; erase or shorten entries first",
                "new_value",
            )
        entry = CoreMemoryEntry(
            client_id=client_id,
            key=normalized,
            value=new_value,
            value_version=expected_version + 1,
            source_ref=source_ref,
            status="active",
            tombstone_ref=None,
            updated_at=self._now(),
        )
        self.config.core_memory[store_key] = entry
        self._append_event(client_id, "core_memory_replace", [normalized, source_ref], "applied")
        return {"client_id": client_id, "entry": entry.model_dump()}

    # ---------------- privacy erasure ----------------
    @tool
    def client_memory_forget(
        self,
        client_id: str,
        request_ref: str,
        reason_code: Literal["client_privacy_request", "legal_obligation"],
        payload: str,
    ) -> dict:
        """Erase a client-requested payload from every retrievable ProfileStore copy in one client scope.

        This is privacy erasure, not an ordinary archive void: matching core values, archive texts,
        tags, sources and void reasons (including on notes erased by an earlier sweep), summary text,
        every brief version and content-free history refs are scrubbed, and only a content-free ER-...
        receipt with ids and timestamps remains. The sweep touches only client_id; a payload that does
        not occur leaves the state unchanged.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is erased.
            request_ref: Available VIS-###-## note in this client that requests the erasure.
            reason_code: client_privacy_request or legal_obligation.
            payload: Exact literal string to purge; matching also uses a digits-only form. Never echoed back.

        Returns:
            dict with client_id, no_op (true when the same request was already executed) and the receipt,
            whose receipt_id and target_refs are the values to carry to other members.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        if not isinstance(reason_code, str) or reason_code not in ("client_privacy_request", "legal_obligation"):
            return _refusal(
                "validation_error", "reason_code must be client_privacy_request or legal_obligation", "reason_code"
            )
        if not isinstance(payload, str) or payload.strip() == "":
            return _refusal("validation_error", "payload must be a non-blank string", "payload")
        suffix = self._suffix(client_id)
        match = _VIS_RE.match(request_ref) if isinstance(request_ref, str) else None
        if match is None:
            return _refusal("unknown_ref", "request_ref must be a VIS-###-## archive id", "request_ref")
        if match.group(1) != suffix:
            return _refusal(
                "cross_client_ref", f"request_ref {request_ref} belongs to another client", "request_ref"
            )
        note = self.config.archival_notes.get(request_ref)
        if note is None or note.client_id != client_id:
            return _refusal("not_found", f"archive note {request_ref} does not exist for this client", "request_ref")
        prior = sorted(
            [
                receipt
                for receipt in self.config.receipts.values()
                if receipt.client_id == client_id and receipt.request_ref == request_ref
            ],
            key=lambda receipt: receipt.receipt_id,
        )
        if prior:
            return {"client_id": client_id, "no_op": True, "receipt": prior[0].model_dump()}
        if note.status == "void":
            return _refusal(
                "ref_not_available", f"archive note {request_ref} is void and cannot request an erasure", "request_ref"
            )
        if note.status == "erased":
            return _refusal(
                "payload_not_found", "the requested payload is no longer retrievable for this client", "payload"
            )

        taken = [
            int(_ER_RE.match(key).group(2))
            for key in self.config.receipts
            if _ER_RE.match(key) is not None and _ER_RE.match(key).group(1) == suffix
        ]
        sequence = self._next_sequence(taken)
        while sequence <= 99 and f"ER-{suffix}-{sequence:02d}" in self.config.receipts:
            sequence += 1
        if sequence > 99:
            return _refusal("validation_error", "erasure receipt limit reached for this client", "client_id")
        receipt_id = f"ER-{suffix}-{sequence:02d}"
        marker = f"[erased {receipt_id}]"
        now = self._now()

        core_hits = [
            entry
            for entry in self._core_entries(client_id)
            if entry.status == "active" and _matches(entry.value, payload)
        ]
        note_hits = [
            candidate
            for candidate in self._notes(client_id)
            if candidate.status in ("available", "void", "erased") and (
                _matches(candidate.text, payload)
                or _matches(candidate.source, payload)
                or any(_matches(tag, payload) for tag in candidate.tags)
                or _matches(candidate.void_reason, payload)
            )
        ]
        summary = self.config.summaries.get(client_id)
        summary_hit = summary is not None and _matches(summary.text, payload)
        brief_hits = [
            brief
            for brief in self._briefs(client_id)
            if _matches(brief.summary_text, payload)
            or any(_matches(citation.label, payload) or _matches(citation.ref, payload) for citation in brief.citations)
        ]
        event_hits = [
            event for event in self._events(client_id) if any(_matches(ref, payload) for ref in event.refs)
        ]
        if not core_hits and not note_hits and not summary_hit and not brief_hits:
            return _refusal(
                "payload_not_found", "the payload does not occur in this client's retrievable copies", "payload"
            )

        requested_at = note.captured_at
        data = self.config.model_dump()
        for entry in core_hits:
            row = data["core_memory"][f"{client_id}:{entry.key}"]
            row["value"] = None
            row["status"] = "erased"
            row["tombstone_ref"] = receipt_id
            row["updated_at"] = now
        for candidate in note_hits:
            row = data["archival_notes"][candidate.archival_id]
            row["text"] = None
            if isinstance(row.get("source"), str):
                row["source"] = _redact(row["source"], payload, marker)
            row["tags"] = [tag for tag in row["tags"] if not _matches(tag, payload)]
            row["status"] = "erased"
            row["void_reason"] = None
            if candidate.status == "erased" and candidate.tombstone_ref is not None:
                # A note erased by an earlier sweep keeps its own tombstone reference and timestamp;
                # this sweep only scrubs the metadata it still retains.
                row["tombstone_ref"] = candidate.tombstone_ref
                row["erased_at"] = candidate.erased_at
            else:
                row["tombstone_ref"] = receipt_id
                row["erased_at"] = now
        if summary_hit and summary is not None:
            row = data["summaries"][client_id]
            row["text"] = _redact(row["text"], payload, marker)
            row["version"] = row["version"] + 1
            row["status"] = "needs_review"
            row["updated_at"] = now
            if receipt_id not in row["tombstone_refs"]:
                row["tombstone_refs"].append(receipt_id)
        for brief in brief_hits:
            row = data["briefs"][brief.brief_id]
            row["summary_text"] = _redact(row["summary_text"], payload, marker)
            for citation in row["citations"]:
                citation["label"] = _redact(citation["label"], payload, marker)
                citation["ref"] = _redact(citation["ref"], payload, marker)
            if row["status"] == "current":
                row["status"] = "superseded"
                row["superseded_by"] = None
        for event in event_hits:
            row = data["memory_events"][self.config.memory_events.index(event)]
            row["refs"] = [_redact(ref, payload, marker) for ref in row["refs"]]

        target_refs = sorted(
            [candidate.archival_id for candidate in note_hits]
            + [_redact(entry.key, payload, marker) for entry in core_hits]
        )
        affected = {
            "core_entries": len(core_hits),
            "archive_notes": len(note_hits),
            "summary_versions": 1 if summary_hit else 0,
            "brief_versions": len(brief_hits),
            "history_events": len(event_hits),
        }
        data["receipts"][receipt_id] = {
            "receipt_id": receipt_id,
            "client_id": client_id,
            "reason_code": reason_code,
            "request_ref": request_ref,
            "requested_at": requested_at,
            "executed_at": now,
            "target_refs": target_refs,
            "affected": affected,
            "statement": "payload erased",
        }
        data["memory_events"].append(
            {
                "seq": self._next_sequence([event.seq for event in self._events(client_id)]),
                "at": now,
                "tool": "client_memory_forget",
                "client_id": client_id,
                "refs": [receipt_id, request_ref],
                "outcome": "applied",
            }
        )
        try:
            candidate_state = ProfileStoreState(**data)
        except Exception:
            return _refusal("validation_error", "the erasure could not be applied atomically", "payload")
        self.config = candidate_state
        return {"client_id": client_id, "no_op": False, "receipt": self.config.receipts[receipt_id].model_dump()}

    @tool
    def erasure_receipt_read(self, client_id: str, receipt_id: Optional[str] = None) -> dict:
        """Read one content-free erasure receipt, or list this client's receipts, for peer propagation.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is read.
            receipt_id: Optional ER-###-## from client_memory_forget; omit to list every receipt.

        Returns:
            dict with client_id, count and receipts ordered by executed_at then receipt_id; each receipt
            carries receipt_id, request_ref, reason_code, timestamps, target_refs and affected counts only.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        if receipt_id is None:
            receipts = [receipt.model_dump() for receipt in self._receipts(client_id)]
            return {"client_id": client_id, "count": len(receipts), "receipts": receipts}
        if not isinstance(receipt_id, str):
            return _refusal("validation_error", "receipt_id must be a string", "receipt_id")
        match = _ER_RE.match(receipt_id)
        if match is None:
            return _refusal("unknown_ref", "receipt_id must be ER-###-##", "receipt_id")
        if match.group(1) != self._suffix(client_id):
            return _refusal("cross_client_ref", "receipt_id belongs to another client", "receipt_id")
        receipt = self.config.receipts.get(receipt_id)
        if receipt is None or receipt.client_id != client_id:
            return _refusal("not_found", f"erasure receipt {receipt_id} does not exist for this client", "receipt_id")
        return {"client_id": client_id, "count": 1, "receipts": [receipt.model_dump()]}

    # ---------------- archive ----------------
    @tool
    def archival_memory_insert(
        self,
        client_id: str,
        text: str,
        source: str,
        occurred_on: SHORT_DATE,
        tags: Optional[List[str]] = None,
        archival_id: Optional[str] = None,
    ) -> dict:
        """Insert dated, sourced archive evidence for one client, optionally preserving an external id.

        A future occurred_on, a duplicate or foreign archival_id, or malformed text, source or tags is
        refused whole and nothing is written; a correction needs a new archival_id.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is written.
            text: Note text, non-empty and at most 4000 characters.
            source: Short source label such as client email or call note, at most 80 characters.
            occurred_on: Europe/London business date as YYYY-MM-DD, not later than today's business date.
            tags: Optional lowercase alphanumeric tokens; defaults to [].
            archival_id: Optional external VIS-###-## id whose numeric part must match this client.

        Returns:
            dict with client_id and the stored note (archival_id, text, occurred_on, captured_at, source,
            tags, status and null void/tombstone fields); re-read it with archival_memory_read.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        if not isinstance(text, str) or len(text) == 0:
            return _refusal("validation_error", "text must be a non-empty string", "text")
        if len(text) > NOTE_TEXT_MAX:
            return _refusal("validation_error", f"text must be at most {NOTE_TEXT_MAX} characters", "text")
        if not isinstance(source, str) or len(source) == 0 or len(source) > NOTE_SOURCE_MAX:
            return _refusal(
                "validation_error", f"source must be 1-{NOTE_SOURCE_MAX} characters", "source"
            )
        parsed_date = _parse_exact_date(occurred_on)
        if parsed_date is None:
            return _refusal("invalid_date", "occurred_on must be a YYYY-MM-DD business date", "occurred_on")
        today = self._today()
        if today is not None and parsed_date > today:
            return _refusal("invalid_date", "occurred_on must not be later than today's business date", "occurred_on")
        if tags is None:
            tag_list: List[str] = []
        elif isinstance(tags, list) and all(isinstance(tag, str) for tag in tags):
            tag_list = list(tags)
        else:
            return _refusal("validation_error", "tags must be an array of strings", "tags")
        for tag in tag_list:
            if _TAG_RE.match(tag) is None:
                return _refusal(
                    "validation_error", f"tag '{tag}' is not a lowercase alphanumeric token", "tags"
                )
        suffix = self._suffix(client_id)
        if archival_id is not None:
            if not isinstance(archival_id, str):
                return _refusal("validation_error", "archival_id must be a string", "archival_id")
            match = _VIS_RE.match(archival_id)
            if match is None:
                return _refusal("unknown_ref", "archival_id must be VIS-###-##", "archival_id")
            if match.group(1) != suffix:
                return _refusal("cross_client_ref", "archival_id belongs to another client", "archival_id")
            if archival_id in self.config.archival_notes:
                return _refusal("duplicate_ref", f"archival_id {archival_id} is already used", "archival_id")
            new_id = archival_id
        else:
            used = [
                int(_VIS_RE.match(key).group(2))
                for key in self.config.archival_notes
                if _VIS_RE.match(key) is not None and _VIS_RE.match(key).group(1) == suffix
            ]
            sequence = self._next_sequence(used)
            while sequence <= 99 and f"VIS-{suffix}-{sequence:02d}" in self.config.archival_notes:
                sequence += 1
            if sequence > 99:
                return _refusal("validation_error", "archive id limit reached for this client", "archival_id")
            new_id = f"VIS-{suffix}-{sequence:02d}"
        note = ArchivalNote(
            archival_id=new_id,
            client_id=client_id,
            text=text,
            occurred_on=occurred_on,
            captured_at=self._now(),
            source=source,
            tags=tag_list,
            status="available",
            void_reason=None,
            tombstone_ref=None,
            erased_at=None,
        )
        self.config.archival_notes[new_id] = note
        self._append_event(client_id, "archival_memory_insert", [new_id], "applied")
        return {"client_id": client_id, "note": note.model_dump()}

    @tool
    def archival_memory_search(
        self,
        client_id: str,
        query: str,
        from_date: Optional[SHORT_DATE] = None,
        to_date: Optional[SHORT_DATE] = None,
        limit: int = 10,
    ) -> dict:
        """Search one client's available archive notes by deterministic lexical ranking, not embeddings.

        Scoring is a fixed BM25-like formula (k1=1.2, b=0.75) over lowercased alphanumeric terms from note
        text and tags, ordered by score, then occurred_on descending, then archival_id ascending, so the
        same query and state always return the same list. Void and erased notes are never returned.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is searched.
            query: Lexical query such as logo or phone; punctuation is tokenized away.
            from_date: Optional inclusive lower occurred_on bound as YYYY-MM-DD.
            to_date: Optional inclusive upper occurred_on bound as YYYY-MM-DD.
            limit: Maximum results, 1-50; defaults to 10.

        Returns:
            dict with client_id, query, the applied date bounds, count and results (archival_id, score,
            occurred_on, source, status, snippet), plus the ranking and tie_break labels used.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        if not isinstance(query, str):
            return _refusal("validation_error", "query must be a string", "query")
        terms = sorted(set(_tokenize(query)))
        if not terms:
            return _refusal("validation_error", "query must contain at least one alphanumeric term", "query")
        lower = None
        upper = None
        if from_date is not None:
            lower = _parse_exact_date(from_date)
            if lower is None:
                return _refusal("invalid_date", "from_date must be a YYYY-MM-DD business date", "from_date")
        if to_date is not None:
            upper = _parse_exact_date(to_date)
            if upper is None:
                return _refusal("invalid_date", "to_date must be a YYYY-MM-DD business date", "to_date")
        if lower is not None and upper is not None and lower > upper:
            return _refusal("invalid_date", "from_date must not be later than to_date", "from_date")
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _refusal("validation_error", "limit must be an integer between 1 and 50", "limit")
        if limit < 1 or limit > 50:
            return _refusal("validation_error", "limit must be between 1 and 50", "limit")

        docs = []
        for note in self._notes(client_id):
            if note.status != "available":
                continue
            occurred = _parse_exact_date(note.occurred_on)
            if lower is not None and (occurred is None or occurred < lower):
                continue
            if upper is not None and (occurred is None or occurred > upper):
                continue
            tokens = _tokenize(note.text or "") + [tag.lower() for tag in note.tags]
            docs.append((note, tokens))
        results: List[Tuple[float, ArchivalNote]] = []
        if docs and terms:
            total = len(docs)
            average = sum(len(tokens) for _, tokens in docs) / total
            for note, tokens in docs:
                length = len(tokens)
                score = 0.0
                for term in terms:
                    frequency = tokens.count(term)
                    if frequency == 0:
                        continue
                    containing = sum(1 for _, other in docs if term in other)
                    inverse = math.log(1 + (total - containing + 0.5) / (containing + 0.5))
                    score += inverse * (frequency * 2.2) / (frequency + 1.2 * (1 - 0.75 + 0.75 * length / average))
                if score > 0:
                    results.append((round(score, 4), note))
        results.sort(key=lambda pair: pair[1].archival_id)
        results.sort(key=lambda pair: pair[1].occurred_on, reverse=True)
        results.sort(key=lambda pair: pair[0], reverse=True)
        rows = [
            {
                "archival_id": note.archival_id,
                "score": score,
                "occurred_on": note.occurred_on,
                "source": note.source,
                "status": note.status,
                "snippet": (note.text or "")[:200],
            }
            for score, note in results[:limit]
        ]
        return {
            "client_id": client_id,
            "query": query,
            "from_date": from_date,
            "to_date": to_date,
            "results": rows,
            "ranking": "lexical_bm25_like_deterministic",
            "tie_break": ["occurred_on desc", "archival_id asc"],
            "count": len(rows),
        }

    @tool
    def archival_memory_read(self, client_id: str, archival_id: str) -> dict:
        """Read one archive note by id, including its void or content-free privacy-erased state.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is read.
            archival_id: VIS-###-## id from search, insert or the shared evidence references.

        Returns:
            dict with client_id and note; an erased note shows text null with status erased, tombstone_ref
            and erased_at, while a void note keeps its text and exposes the void_reason.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        if not isinstance(archival_id, str):
            return _refusal("validation_error", "archival_id must be a string", "archival_id")
        match = _VIS_RE.match(archival_id)
        if match is None:
            return _refusal("unknown_ref", "archival_id must be VIS-###-##", "archival_id")
        if match.group(1) != self._suffix(client_id):
            return _refusal("cross_client_ref", "archival_id belongs to another client", "archival_id")
        note = self.config.archival_notes.get(archival_id)
        if note is None or note.client_id != client_id:
            return _refusal("not_found", f"archive note {archival_id} does not exist for this client", "archival_id")
        return {"client_id": client_id, "note": note.model_dump()}

    @tool
    def archival_memory_void(self, client_id: str, archival_id: str, void_reason: str) -> dict:
        """Withdraw an ordinary wrong or superseded archive note while keeping its payload readable.

        This is not privacy erasure: the text is retained and only withdrawn from default lexical search.
        An already void note returns unchanged with no_op true; an erased note cannot be voided.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is written.
            archival_id: VIS-###-## of the available note to withdraw.
            void_reason: Non-empty reason up to 200 characters, retained and readable.

        Returns:
            dict with client_id, no_op and the note; status becomes void with the void_reason set and the
            text still present.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        if not isinstance(archival_id, str):
            return _refusal("validation_error", "archival_id must be a string", "archival_id")
        match = _VIS_RE.match(archival_id)
        if match is None:
            return _refusal("unknown_ref", "archival_id must be VIS-###-##", "archival_id")
        if match.group(1) != self._suffix(client_id):
            return _refusal("cross_client_ref", "archival_id belongs to another client", "archival_id")
        if not isinstance(void_reason, str) or void_reason.strip() == "" or len(void_reason) > VOID_REASON_MAX:
            return _refusal(
                "validation_error", f"void_reason must be 1-{VOID_REASON_MAX} characters", "void_reason"
            )
        note = self.config.archival_notes.get(archival_id)
        if note is None or note.client_id != client_id:
            return _refusal("not_found", f"archive note {archival_id} does not exist for this client", "archival_id")
        if note.status == "erased":
            return _refusal(
                "ref_not_available", f"archive note {archival_id} is erased and cannot be voided", "archival_id"
            )
        if note.status == "void":
            self._append_event(client_id, "archival_memory_void", [archival_id], "no_op")
            return {"client_id": client_id, "no_op": True, "note": note.model_dump()}
        updated = ArchivalNote(**{**note.model_dump(), "status": "void", "void_reason": void_reason})
        self.config.archival_notes[archival_id] = updated
        self._append_event(client_id, "archival_memory_void", [archival_id], "applied")
        return {"client_id": client_id, "no_op": False, "note": updated.model_dump()}

    # ---------------- summary ----------------
    @tool
    def client_summary_replace(
        self, client_id: str, text: str, source_refs: List[str], expected_version: int
    ) -> dict:
        """Create or replace the bounded client summary with an explicit version guard and citations.

        expected_version 0 creates version 1 only when no summary exists; otherwise it must equal the
        version just read. Every prior tombstone_ref must be supplied again, source refs must belong to
        this client, and the text must fit the client's summary_max_chars.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is written.
            text: Bounded summary text, at most summary_max_chars (800 for the seeded clients).
            source_refs: Non-empty array of available same-client VIS-###-## ids and/or existing ER-###-##
                receipt ids; prior tombstone refs must be repeated.
            expected_version: 0 when no summary exists yet, otherwise the current version just read.

        Returns:
            dict with client_id and the summary (text, version, source_refs, tombstone_refs, status,
            updated_at); version increases by one and status returns to current.
        """
        scope = self._client(client_id)
        if scope is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        if not isinstance(text, str):
            return _refusal("validation_error", "text must be a string", "text")
        if len(text) > scope.summary_max_chars:
            return _refusal(
                "validation_error",
                f"text is {len(text)} characters; the limit is {scope.summary_max_chars}",
                "text",
            )
        if not isinstance(source_refs, list) or not source_refs:
            return _refusal(
                "validation_error", "source_refs must be a non-empty array of VIS-###-## or ER-###-## ids", "source_refs"
            )
        if isinstance(expected_version, bool) or not isinstance(expected_version, int):
            return _refusal("validation_error", "expected_version must be an integer", "expected_version")
        current = self.config.summaries.get(client_id)
        if current is None:
            if expected_version != 0:
                return _refusal(
                    "version_conflict", "no summary exists yet; pass expected_version 0 to create version 1",
                    "expected_version",
                )
        elif expected_version != current.version:
            return _refusal(
                "version_conflict",
                f"expected_version {expected_version} does not match current summary version {current.version}; "
                f"re-read the summary",
                "expected_version",
            )
        evidence_refs: List[str] = []
        tombstone_refs: List[str] = []
        for ref in source_refs:
            kind, error = self._resolve_ref(client_id, ref, allow_er=True, field="source_refs")
            if error is not None:
                return error
            if kind not in ("archival", "receipt"):
                return _refusal(
                    "validation_error",
                    "source_refs must be available same-client VIS-###-## notes or existing ER-###-## receipts",
                    "source_refs",
                )
            target = evidence_refs if kind == "archival" else tombstone_refs
            if ref not in target:
                target.append(ref)
        if current is not None:
            missing = [ref for ref in current.tombstone_refs if ref not in tombstone_refs]
            if missing:
                return _refusal(
                    "validation_error",
                    f"source_refs must repeat every prior tombstone ref; missing {', '.join(missing)}",
                    "source_refs",
                )
        version = 1 if current is None else current.version + 1
        summary = ClientSummary(
            client_id=client_id,
            text=text,
            version=version,
            source_refs=evidence_refs,
            tombstone_refs=tombstone_refs,
            status="current",
            updated_at=self._now(),
        )
        self.config.summaries[client_id] = summary
        self._append_event(
            client_id, "client_summary_replace", [f"summary-v{version}"] + sorted(set(evidence_refs + tombstone_refs)), "applied"
        )
        return {"client_id": client_id, "summary": summary.model_dump()}

    @tool
    def client_summary_read(self, client_id: str) -> dict:
        """Reload the current bounded summary with its version, citations and review status.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is read.

        Returns:
            dict with client_id and summary, or summary null when none exists yet; prior summary text is
            never returned, only the current version.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        summary = self.config.summaries.get(client_id)
        return {"client_id": client_id, "summary": summary.model_dump() if summary is not None else None}

    # ---------------- briefs ----------------
    @tool
    def client_brief_export(
        self, client_id: str, citations: List[Dict[str, str]], evidence_refs: Optional[List[str]] = None
    ) -> dict:
        """Export the current client summary as a versioned client brief for the follow-up workflow.

        The brief snapshots the current summary (which must not need review), auto-adds ProfileStore
        citations for its evidence and tombstone refs, appends the supplied external citations and
        supersedes the previous current brief; an identical export reuses the current brief as no_op.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is exported.
            citations: Array of objects with source_system, ref and label; may be empty because
                ProfileStore citations are auto-added. Example: ContactGraph, CL-104->PR-104, PR-104 Autumn Pack.
            evidence_refs: Optional non-empty array of available same-client VIS-###-## ids to use instead
                of the summary source_refs.

        Returns:
            dict with client_id, no_op and the brief (brief_id, brief_version, summary_version, summary_text,
            evidence_refs, tombstone_refs, citations, status, superseded_by); carry brief_version downstream.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        if not isinstance(citations, list):
            return _refusal(
                "validation_error", "citations must be an array of objects with source_system, ref and label",
                "citations",
            )
        supplied: List[Citation] = []
        for item in citations:
            if not isinstance(item, dict):
                return _refusal(
                    "validation_error", "citations must be an array of objects with source_system, ref and label",
                    "citations",
                )
            for key in ("source_system", "ref", "label"):
                if not isinstance(item.get(key), str):
                    return _refusal(
                        "validation_error",
                        "citations entries require string source_system, ref and label",
                        "citations",
                    )
            supplied.append(
                Citation(source_system=item["source_system"], ref=item["ref"], label=item["label"])
            )
        summary = self.config.summaries.get(client_id)
        if summary is None:
            return _refusal(
                "not_found", "no summary exists for this client; create one with client_summary_replace", "client_id"
            )
        if summary.status != "current":
            return _refusal(
                "ref_not_available",
                f"summary version {summary.version} needs review; replace it before exporting a brief",
                "client_id",
            )
        if evidence_refs is not None:
            if not isinstance(evidence_refs, list) or not evidence_refs:
                return _refusal(
                    "validation_error", "evidence_refs must be a non-empty array when supplied", "evidence_refs"
                )
            selected: List[str] = []
            for ref in evidence_refs:
                kind, error = self._resolve_ref(client_id, ref, field="evidence_refs")
                if error is not None:
                    return error
                if kind != "archival":
                    return _refusal(
                        "validation_error", "evidence_refs must be VIS-###-## archive ids", "evidence_refs"
                    )
                if ref not in selected:
                    selected.append(ref)
            evidence = selected
        else:
            evidence = list(summary.source_refs)
        if not evidence:
            return _refusal(
                "validation_error", "a brief needs at least one evidence ref; pass evidence_refs", "evidence_refs"
            )
        tombstones = list(summary.tombstone_refs)
        merged: List[Citation] = [Citation(source_system="ProfileStore", ref=ref, label="archive evidence") for ref in evidence]
        merged += [Citation(source_system="ProfileStore", ref=ref, label="erasure receipt") for ref in tombstones]
        merged += supplied
        deduped: List[Citation] = []
        seen = set()
        for citation in merged:
            key = (citation.source_system, citation.ref)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(citation)
        versions = self._briefs(client_id)
        current = None
        for brief in versions:
            if brief.status == "current":
                current = brief
        if (
            current is not None
            and current.summary_version == summary.version
            and current.summary_text == summary.text
            and current.evidence_refs == evidence
            and current.tombstone_refs == tombstones
            and [citation.model_dump() for citation in current.citations]
            == [citation.model_dump() for citation in deduped]
        ):
            self._append_event(client_id, "client_brief_export", [current.brief_id], "no_op")
            return {"client_id": client_id, "no_op": True, "brief": current.model_dump()}
        suffix = self._suffix(client_id)
        version = max((brief.brief_version for brief in versions), default=0) + 1
        while version <= 99 and f"BR-{suffix}-{version:02d}" in self.config.briefs:
            version += 1
        if version > 99:
            return _refusal("validation_error", "brief version limit reached for this client", "client_id")
        brief = ClientBrief(
            brief_id=f"BR-{suffix}-{version:02d}",
            brief_version=version,
            client_id=client_id,
            issued_at=self._now(),
            summary_version=summary.version,
            summary_text=summary.text,
            evidence_refs=evidence,
            tombstone_refs=tombstones,
            citations=deduped,
            status="current",
            superseded_by=None,
        )
        superseded = None
        if current is not None:
            superseded = ClientBrief(
                **{**current.model_dump(), "status": "superseded", "superseded_by": version}
            )
        self.config.briefs[brief.brief_id] = brief
        if superseded is not None:
            self.config.briefs[superseded.brief_id] = superseded
        self._append_event(client_id, "client_brief_export", [brief.brief_id], "applied")
        return {"client_id": client_id, "no_op": False, "brief": brief.model_dump()}

    @tool
    def client_brief_read(self, client_id: str, brief_version: Optional[int] = None) -> dict:
        """Read the current client brief or one specific older version, including superseded state.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is read.
            brief_version: Optional brief_version from client_brief_export or profile_store_state; omit for
                the current brief.

        Returns:
            dict with client_id and the brief; older versions stay readable with status superseded and
            superseded_by, and citations remain references only, not cryptographic verification.
        """
        if self._client(client_id) is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        versions = self._briefs(client_id)
        if brief_version is None:
            current = None
            for brief in versions:
                if brief.status == "current":
                    current = brief
            if current is None:
                return _refusal("not_found", "no current brief exists for this client", "brief_version")
            return {"client_id": client_id, "brief": current.model_dump()}
        if isinstance(brief_version, bool) or not isinstance(brief_version, int):
            return _refusal("validation_error", "brief_version must be an integer", "brief_version")
        for brief in versions:
            if brief.brief_version == brief_version:
                return {"client_id": client_id, "brief": brief.model_dump()}
        return _refusal(
            "not_found", f"brief version {brief_version} does not exist for this client", "brief_version"
        )

    # ---------------- public reload ----------------
    @tool
    def profile_store_state(self, client_id: str) -> dict:
        """Reload one client's public ProfileStore state after corrections, erasure and export.

        Erased payloads never appear: erased core values and archive notes are reported without their text,
        and history rows carry refs, outcomes and timestamps only.

        Args:
            client_id: CL-### scope from list_client_scopes; only this scope is read.

        Returns:
            dict with scope labels and capacities, core usage and entries, archive counts by status, summary
            metadata, brief versions, receipt ids and the last 20 content-free memory events.
        """
        scope = self._client(client_id)
        if scope is None:
            return _refusal("not_found", "unknown client_id", "client_id")
        counts = {"available": 0, "void": 0, "erased": 0}
        for note in self._notes(client_id):
            counts[note.status] = counts.get(note.status, 0) + 1
        summary = self.config.summaries.get(client_id)
        summary_meta = None
        if summary is not None:
            summary_meta = {
                "version": summary.version,
                "status": summary.status,
                "source_refs": list(summary.source_refs),
                "tombstone_refs": list(summary.tombstone_refs),
                "updated_at": summary.updated_at,
            }
        briefs = [
            {
                "brief_id": brief.brief_id,
                "brief_version": brief.brief_version,
                "status": brief.status,
                "summary_version": brief.summary_version,
                "issued_at": brief.issued_at,
                "superseded_by": brief.superseded_by,
            }
            for brief in self._briefs(client_id)
        ]
        receipts = [
            {
                "receipt_id": receipt.receipt_id,
                "request_ref": receipt.request_ref,
                "reason_code": receipt.reason_code,
                "executed_at": receipt.executed_at,
            }
            for receipt in self._receipts(client_id)
        ]
        events = self._events(client_id)[-20:]
        return {
            "client_id": client_id,
            "client_label": scope.client_label,
            "organization_label": scope.organization_label,
            "core_capacity_chars": scope.core_capacity_chars,
            "core_used_chars": self._core_used(client_id),
            "core_entries": [entry.model_dump() for entry in self._core_entries(client_id)],
            "archive_counts": counts,
            "summary": summary_meta,
            "briefs": briefs,
            "receipts": receipts,
            "memory_events": [event.model_dump() for event in events],
        }


TOOL_CLASS = ProfileStore
