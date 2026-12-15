"""ProjectGrid: Ridgeline Project Office engagement plan grid for the delivery coordinator.

One grid per engagement; plan rows keyed by engagement code plus task key carrying plan
values, transcribed evidence citations and a change-note channel thread. Rows are written
only as new numbered versions under a required base version, so a stale base is refused
with the current version returned, no column changed and a refusal event left in the row
trail. ProjectGrid never moves a card, files a document, changes a decision standing or
posts a message.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Dict, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPERATOR_NAME = "Nia Okafor"
ROW_KEY_SEPARATOR = "::"
UNSET_TEXT = "__OMITTED__"
UNSET_INT = -987654321
UNSET_MAP: Dict[str, str] = {"__omitted__": "true"}

PLAN_STATUSES = ("ACTIVE", "SUSPENDED")
WORKSTREAMS = ("METER", "BILL", "PORTAL")
CLIENT_IMPACTS = ("High", "Medium", "Low")
EVENT_TYPES = ("ROW_CREATED", "VERSION_APPLIED", "UPDATE_REFUSED")


def _row_key(engagement_code: str, task_key: str) -> str:
    return f"{engagement_code}{ROW_KEY_SEPARATOR}{task_key}"


def _version_key(engagement_code: str, task_key: str, version_number: int) -> str:
    return f"{engagement_code}{ROW_KEY_SEPARATOR}{task_key}{ROW_KEY_SEPARATOR}{version_number}"


def _event_slug(task_key: str) -> str:
    slug = re.sub(r"[^a-z0-9]", "", str(task_key).lower())
    return slug or "row"


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value) -> bool:
    return isinstance(value, str)


def _omitted(value, sentinel) -> bool:
    """True when an optional argument was omitted rather than explicitly cleared."""
    if value is sentinel:
        return True
    if isinstance(sentinel, str):
        return isinstance(value, str) and value == sentinel
    if isinstance(sentinel, int) and not isinstance(sentinel, bool):
        return _is_int(value) and value == sentinel
    if isinstance(sentinel, dict):
        return isinstance(value, dict) and list(value.keys()) == ["__omitted__"]
    return False


def _calendar_date_error(value, field: str) -> Optional[str]:
    if not isinstance(value, str):
        return f"{field} must be a YYYY-MM-DD calendar date string"
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return f"{field} must be a real YYYY-MM-DD America/Denver calendar date; received {value!r}"
    if parsed.isoformat() != value:
        return f"{field} must be written exactly as YYYY-MM-DD; received {value!r}"
    return None


class BoardReadback(BaseModel):
    """The TaskBoard card state the coordinator transcribed; a stored claim, not a proof."""

    task_key: str = Field(description="Board task key read on the card, e.g. MP-148.")
    list_name: str = Field(description="Board list name read on the card, e.g. Sprint 12.")
    planned_due_date: str = Field(description="Due date read on the card as YYYY-MM-DD.")
    decision_reference: str = Field(description="Decision reference the card carries, e.g. D-7.")
    document_reference: str = Field(description="Document reference the card carries.")


class Citations(BaseModel):
    """Transcribed evidence claims; every member stays null until first recorded."""

    decision_reference: Optional[str] = Field(default=None, description="Opaque ChannelDesk decision reference, e.g. D-7.")
    decision_date: Optional[str] = Field(default=None, description="America/Denver calendar date the decision was posted.")
    document_reference: Optional[str] = Field(default=None, description="Opaque FileRoom document reference, stored verbatim.")
    document_version: Optional[int] = Field(default=None, description="Integer FileRoom document version of the filed letter.")
    board_readback: Optional[BoardReadback] = Field(default=None, description="TaskBoard card state the coordinator transcribed.")


class ChangeNoteThread(BaseModel):
    """Stored destination for the change note; ProjectGrid never posts to it."""

    channel_id: str = Field(description="Channel identifier, e.g. chan_tamarack_meter_portal.")
    thread_parent_message_ts: str = Field(description="Parent message timestamp the note must sit under.")


class PlanGrid(BaseModel):
    """Container that scopes plan rows to one client engagement."""

    grid_id: str = Field(description="Opaque grid identifier.")
    engagement_code: str = Field(description="Shared engagement handle, e.g. MP-2026.")
    name: str = Field(description="Grid display name, e.g. MP-2026 Delivery.")
    row_count: int = Field(default=0, ge=0, description="Number of plan rows currently on the grid.")
    created_at: str = Field(description="ISO 8601 instant the grid was set up.")


class PlanRow(BaseModel):
    """Current plan-of-record state of one engagement-scoped planned task."""

    engagement_code: str = Field(description="Engagement handle that, with task_key, identifies the row.")
    task_key: str = Field(description="Board task key carried in from TaskBoard or client mail.")
    grid_id: str = Field(description="Grid the row belongs to.")
    row_version: int = Field(ge=1, description="Current ProjectGrid row version number.")
    workstream: Literal["METER", "BILL", "PORTAL"] = Field(description="Shared workstream code.")
    list_name: str = Field(description="Board list name carried verbatim.")
    planned_due_date: str = Field(description="America/Denver calendar date as YYYY-MM-DD.")
    client_impact: Literal["High", "Medium", "Low"] = Field(description="Shared client impact code.")
    plan_status: Literal["ACTIVE", "SUSPENDED"] = Field(description="Local plan status; never a ChannelDesk decision state.")
    change_note: str = Field(description="Short operator text describing the change recorded in this version.")
    citations: Citations = Field(default_factory=Citations, description="Transcribed evidence claims.")
    change_note_thread: Optional[ChangeNoteThread] = Field(default=None, description="Where the change note belongs.")
    created_at: str = Field(description="ISO 8601 instant the row was first created.")
    updated_at: str = Field(description="ISO 8601 instant of the current version.")


class PlanRowVersion(BaseModel):
    """Immutable numbered snapshot of one plan row."""

    engagement_code: str = Field(description="Engagement handle of the snapshot's row.")
    task_key: str = Field(description="Task key of the snapshot's row.")
    version_number: int = Field(ge=1, description="Monotonic per-row version number.")
    change_type: Literal["ROW_CREATED", "VALUE_CHANGE", "NOTE_ONLY"] = Field(description="Derived change classification.")
    workstream: Literal["METER", "BILL", "PORTAL"] = Field(description="Workstream frozen in this snapshot.")
    list_name: str = Field(description="Board list name frozen in this snapshot.")
    planned_due_date: str = Field(description="Calendar date frozen in this snapshot.")
    client_impact: Literal["High", "Medium", "Low"] = Field(description="Client impact frozen in this snapshot.")
    plan_status: Literal["ACTIVE", "SUSPENDED"] = Field(description="Plan status frozen in this snapshot.")
    change_note: str = Field(description="Change note recorded with this snapshot.")
    citations: Citations = Field(default_factory=Citations, description="Citations frozen at this version.")
    change_note_thread: Optional[ChangeNoteThread] = Field(default=None, description="Destination frozen at this version.")
    author: str = Field(description="Signed-in delivery coordinator who recorded the snapshot.")
    recorded_at: str = Field(description="ISO 8601 instant this version was written.")


class RowHistoryEvent(BaseModel):
    """Append-only per-row trail event: an applied version or a refused attempt."""

    event_id: str = Field(description="Opaque event identifier.")
    engagement_code: str = Field(description="Engagement handle of the row.")
    task_key: str = Field(description="Task key of the row.")
    event_type: Literal["ROW_CREATED", "VERSION_APPLIED", "UPDATE_REFUSED"] = Field(description="Kind of trail event.")
    occurred_at: str = Field(description="ISO 8601 instant of the attempt.")
    actor: str = Field(description="Signed-in delivery coordinator at the time of the event.")
    attempted_base_version: Optional[int] = Field(default=None, description="Base version the caller supplied.")
    current_version_at_event: int = Field(description="Row version the grid actually held at that instant.")
    refusal_reason: Optional[Literal["STALE_BASE_VERSION"]] = Field(default=None, description="Why the attempt was refused.")
    resulting_version_number: Optional[int] = Field(default=None, description="Version the event wrote, null when refused.")


def _opening_grids() -> Dict[str, PlanGrid]:
    return {
        "grid_mp_2026": PlanGrid(
            grid_id="grid_mp_2026",
            engagement_code="MP-2026",
            name="MP-2026 Delivery",
            row_count=2,
            created_at="2026-07-06T15:00:00Z",
        ),
        "grid_cr_2026": PlanGrid(
            grid_id="grid_cr_2026",
            engagement_code="CR-2026",
            name="CR-2026 Delivery",
            row_count=1,
            created_at="2026-07-09T15:00:00Z",
        ),
    }


def _opening_rows() -> Dict[str, PlanRow]:
    return {
        _row_key("MP-2026", "MP-148"): PlanRow(
            engagement_code="MP-2026",
            task_key="MP-148",
            grid_id="grid_mp_2026",
            row_version=3,
            workstream="METER",
            list_name="Sprint 11",
            planned_due_date="2026-07-24",
            client_impact="High",
            plan_status="ACTIVE",
            change_note="Note-only correction to the migration window wording",
            citations=Citations(),
            change_note_thread=None,
            created_at="2026-07-08T16:10:00Z",
            updated_at="2026-07-17T22:22:00Z",
        ),
        _row_key("MP-2026", "MP-151"): PlanRow(
            engagement_code="MP-2026",
            task_key="MP-151",
            grid_id="grid_mp_2026",
            row_version=1,
            workstream="BILL",
            list_name="Sprint 11",
            planned_due_date="2026-07-29",
            client_impact="Medium",
            plan_status="ACTIVE",
            change_note="Row created from the MP-2026 delivery plan",
            citations=Citations(),
            change_note_thread=None,
            created_at="2026-07-09T17:05:00Z",
            updated_at="2026-07-09T17:05:00Z",
        ),
        _row_key("CR-2026", "CR-210"): PlanRow(
            engagement_code="CR-2026",
            task_key="CR-210",
            grid_id="grid_cr_2026",
            row_version=1,
            workstream="PORTAL",
            list_name="Sprint 11",
            planned_due_date="2026-07-27",
            client_impact="Low",
            plan_status="ACTIVE",
            change_note="Row created from the CR-2026 delivery plan",
            citations=Citations(),
            change_note_thread=None,
            created_at="2026-07-10T16:20:00Z",
            updated_at="2026-07-10T16:20:00Z",
        ),
    }


def _opening_versions() -> Dict[str, PlanRowVersion]:
    def snap(ec: str, tk: str, number: int, change_type: str, list_name: str, due: str,
             workstream: str, impact: str, note: str, recorded_at: str) -> PlanRowVersion:
        return PlanRowVersion(
            engagement_code=ec,
            task_key=tk,
            version_number=number,
            change_type=change_type,
            workstream=workstream,
            list_name=list_name,
            planned_due_date=due,
            client_impact=impact,
            plan_status="ACTIVE",
            change_note=note,
            citations=Citations(),
            change_note_thread=None,
            author=OPERATOR_NAME,
            recorded_at=recorded_at,
        )

    return {
        _version_key("MP-2026", "MP-148", 1): snap(
            "MP-2026", "MP-148", 1, "ROW_CREATED", "Intake", "2026-07-24", "METER", "High",
            "Row created from the MP-2026 delivery plan", "2026-07-08T16:10:00Z",
        ),
        _version_key("MP-2026", "MP-148", 2): snap(
            "MP-2026", "MP-148", 2, "VALUE_CHANGE", "Sprint 11", "2026-07-24", "METER", "High",
            "Committed to Sprint 11 at sprint planning", "2026-07-16T17:30:00Z",
        ),
        _version_key("MP-2026", "MP-148", 3): snap(
            "MP-2026", "MP-148", 3, "NOTE_ONLY", "Sprint 11", "2026-07-24", "METER", "High",
            "Note-only correction to the migration window wording", "2026-07-17T22:22:00Z",
        ),
        _version_key("MP-2026", "MP-151", 1): snap(
            "MP-2026", "MP-151", 1, "ROW_CREATED", "Sprint 11", "2026-07-29", "BILL", "Medium",
            "Row created from the MP-2026 delivery plan", "2026-07-09T17:05:00Z",
        ),
        _version_key("CR-2026", "CR-210", 1): snap(
            "CR-2026", "CR-210", 1, "ROW_CREATED", "Sprint 11", "2026-07-27", "PORTAL", "Low",
            "Row created from the CR-2026 delivery plan", "2026-07-10T16:20:00Z",
        ),
    }


def _opening_events() -> Dict[str, RowHistoryEvent]:
    def event(event_id: str, ec: str, tk: str, event_type: str, occurred_at: str,
              attempted: Optional[int], current: int, resulting: Optional[int]) -> RowHistoryEvent:
        return RowHistoryEvent(
            event_id=event_id,
            engagement_code=ec,
            task_key=tk,
            event_type=event_type,
            occurred_at=occurred_at,
            actor=OPERATOR_NAME,
            attempted_base_version=attempted,
            current_version_at_event=current,
            refusal_reason=None,
            resulting_version_number=resulting,
        )

    return {
        "evt_mp148_0001": event("evt_mp148_0001", "MP-2026", "MP-148", "ROW_CREATED", "2026-07-08T16:10:00Z", None, 1, 1),
        "evt_mp148_0002": event("evt_mp148_0002", "MP-2026", "MP-148", "VERSION_APPLIED", "2026-07-16T17:30:00Z", 1, 1, 2),
        "evt_mp148_0003": event("evt_mp148_0003", "MP-2026", "MP-148", "VERSION_APPLIED", "2026-07-17T22:22:00Z", 2, 2, 3),
        "evt_mp151_0001": event("evt_mp151_0001", "MP-2026", "MP-151", "ROW_CREATED", "2026-07-09T17:05:00Z", None, 1, 1),
        "evt_cr210_0001": event("evt_cr210_0001", "CR-2026", "CR-210", "ROW_CREATED", "2026-07-10T16:20:00Z", None, 1, 1),
    }


class MainModel(BaseModel):
    """Complete ProjectGrid state; an empty dict yields the opening world."""

    current_time: str = Field(
        default="2026-07-20T15:00:00+00:00",
        description="Current office instant (ISO 8601); tools stamp records with it and read 'now' from it.",
    )
    grids: Dict[str, PlanGrid] = Field(default_factory=_opening_grids, description="Plan grids keyed by grid_id.")
    rows: Dict[str, PlanRow] = Field(
        default_factory=_opening_rows,
        description="Plan rows keyed by engagement_code + '::' + task_key.",
    )
    row_versions: Dict[str, PlanRowVersion] = Field(
        default_factory=_opening_versions,
        description="Immutable row snapshots keyed by engagement_code + '::' + task_key + '::' + version_number.",
    )
    row_history_events: Dict[str, RowHistoryEvent] = Field(
        default_factory=_opening_events,
        description="Append-only row trail keyed by event_id.",
    )


AUTHORING_POLICY = {
    "seed": ["/grids", "/rows", "/row_versions", "/row_history_events"],
    "advance": [],
    "protected": [
        "/grids/*/grid_id",
        "/grids/*/engagement_code",
        "/rows/*/engagement_code",
        "/rows/*/task_key",
        "/rows/*/grid_id",
        "/row_versions/*/engagement_code",
        "/row_versions/*/task_key",
        "/row_versions/*/version_number",
        "/row_history_events/*/event_id",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check ProjectGrid domain invariants for a Seed/Advance authoring payload."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring payloads must be dictionaries")
    before_versions = before.get("row_versions") or {}
    before_events = before.get("row_history_events") or {}
    grids = after.get("grids") or {}
    rows = after.get("rows") or {}
    versions = after.get("row_versions") or {}
    events = after.get("row_history_events") or {}

    for key, snapshot in before_versions.items():
        if versions.get(key) != snapshot:
            raise ValueError(
                f"row_versions[{key}] is an immutable snapshot and cannot be edited or removed; "
                "record a correction as a later version instead"
            )
    for key, event in before_events.items():
        if events.get(key) != event:
            raise ValueError(
                f"row_history_events[{key}] is append-only and cannot be edited or removed"
            )

    for grid_id, grid in grids.items():
        if grid.get("grid_id") != grid_id:
            raise ValueError(f"grids[{grid_id}] must be stored under its own grid_id {grid.get('grid_id')!r}")
        expected = sum(1 for row in rows.values() if row.get("grid_id") == grid_id)
        if grid.get("row_count") != expected:
            raise ValueError(
                f"grids[{grid_id}].row_count must be {expected}, the number of rows whose grid_id is {grid_id!r}, "
                f"not {grid.get('row_count')!r}"
            )

    for key, row in rows.items():
        ec = row.get("engagement_code")
        tk = row.get("task_key")
        if not isinstance(ec, str) or not isinstance(tk, str):
            raise ValueError(f"rows[{key}] needs string engagement_code and task_key")
        if key != _row_key(ec, tk):
            raise ValueError(f"rows[{key}] must be stored under engagement_code + '::' + task_key ({_row_key(ec, tk)!r})")
        grid = grids.get(row.get("grid_id"))
        if grid is None:
            raise ValueError(f"rows[{key}].grid_id {row.get('grid_id')!r} does not name a grid in grids")
        if grid.get("engagement_code") != ec:
            raise ValueError(
                f"rows[{key}].engagement_code {ec!r} must match grid {row.get('grid_id')!r} "
                f"engagement_code {grid.get('engagement_code')!r}"
            )
        date_error = _calendar_date_error(row.get("planned_due_date"), f"rows[{key}].planned_due_date")
        if date_error:
            raise ValueError(date_error)
        current = row.get("row_version")
        if not _is_int(current) or current < 1:
            raise ValueError(f"rows[{key}].row_version must be a positive integer, not {current!r}")
        snapshot = versions.get(_version_key(ec, tk, current))
        if snapshot is None:
            raise ValueError(
                f"rows[{key}].row_version is {current} but row_versions holds no snapshot for version {current}"
            )
        for field_name in (
            "workstream", "list_name", "planned_due_date", "client_impact",
            "plan_status", "change_note", "citations", "change_note_thread",
        ):
            if snapshot.get(field_name) != row.get(field_name):
                raise ValueError(
                    f"rows[{key}].{field_name} must equal version {current}'s {field_name}; "
                    f"row has {row.get(field_name)!r} and snapshot has {snapshot.get(field_name)!r}"
                )
        if snapshot.get("recorded_at") != row.get("updated_at"):
            raise ValueError(
                f"rows[{key}].updated_at must equal version {current} recorded_at "
                f"{snapshot.get('recorded_at')!r}, not {row.get('updated_at')!r}"
            )
        for number in range(1, current + 1):
            if _version_key(ec, tk, number) not in versions:
                raise ValueError(f"row {ec}/{tk} is missing immutable version {number}; versions must run 1..{current}")
        created = [
            ev for ev in events.values()
            if ev.get("engagement_code") == ec and ev.get("task_key") == tk and ev.get("event_type") == "ROW_CREATED"
        ]
        if not created:
            raise ValueError(f"row {ec}/{tk} needs a ROW_CREATED history event")
        if created[0].get("resulting_version_number") != 1:
            raise ValueError(f"row {ec}/{tk} ROW_CREATED history event must record resulting_version_number 1")
        applied = [
            ev.get("resulting_version_number") for ev in events.values()
            if ev.get("engagement_code") == ec and ev.get("task_key") == tk and ev.get("event_type") == "VERSION_APPLIED"
        ]
        for number in range(2, current + 1):
            if number not in applied:
                raise ValueError(f"row {ec}/{tk} version {number} needs a matching VERSION_APPLIED history event")

    for key, snapshot in versions.items():
        ec = snapshot.get("engagement_code")
        tk = snapshot.get("task_key")
        number = snapshot.get("version_number")
        if not isinstance(ec, str) or not isinstance(tk, str) or not _is_int(number):
            raise ValueError(f"row_versions[{key}] needs string engagement_code and task_key and integer version_number")
        if key != _version_key(ec, tk, number):
            raise ValueError(
                f"row_versions[{key}] must be stored under engagement_code + '::' + task_key + '::' + version_number "
                f"({_version_key(ec, tk, number)!r})"
            )
        date_error = _calendar_date_error(snapshot.get("planned_due_date"), f"row_versions[{key}].planned_due_date")
        if date_error:
            raise ValueError(date_error)
        if number > 1 and _version_key(ec, tk, number - 1) not in versions:
            raise ValueError(
                f"row_versions[{key}] needs its predecessor version {number - 1} before version {number} can exist"
            )


DATABASE_SCHEMA = [
    BoardReadback,
    Citations,
    ChangeNoteThread,
    PlanGrid,
    PlanRow,
    PlanRowVersion,
    RowHistoryEvent,
    MainModel,
]


class ProjectGrid:
    """ProjectGrid environment: the delivery coordinator's engagement plan grid."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _error(self, code: str, message: str, field: str) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _grid_row_count(self, grid_id: str) -> int:
        return sum(1 for row in self.config.rows.values() if row.grid_id == grid_id)

    def _grid_dict(self, grid: PlanGrid) -> dict:
        return {
            "grid_id": grid.grid_id,
            "engagement_code": grid.engagement_code,
            "name": grid.name,
            "row_count": self._grid_row_count(grid.grid_id),
            "created_at": grid.created_at,
        }

    def _row_dict(self, row: PlanRow) -> dict:
        return {
            "engagement_code": row.engagement_code,
            "task_key": row.task_key,
            "grid_id": row.grid_id,
            "row_version": row.row_version,
            "workstream": row.workstream,
            "list_name": row.list_name,
            "planned_due_date": row.planned_due_date,
            "client_impact": row.client_impact,
            "plan_status": row.plan_status,
            "change_note": row.change_note,
            "citations": row.citations.model_dump(),
            "change_note_thread": row.change_note_thread.model_dump() if row.change_note_thread else None,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    def _row_summary(self, row: PlanRow) -> dict:
        return {
            "task_key": row.task_key,
            "row_version": row.row_version,
            "workstream": row.workstream,
            "list_name": row.list_name,
            "planned_due_date": row.planned_due_date,
            "client_impact": row.client_impact,
            "plan_status": row.plan_status,
            "updated_at": row.updated_at,
        }

    def _version_snapshot_dict(self, snap: PlanRowVersion) -> dict:
        return {
            "engagement_code": snap.engagement_code,
            "task_key": snap.task_key,
            "version_number": snap.version_number,
            "change_type": snap.change_type,
            "workstream": snap.workstream,
            "list_name": snap.list_name,
            "planned_due_date": snap.planned_due_date,
            "client_impact": snap.client_impact,
            "plan_status": snap.plan_status,
            "change_note": snap.change_note,
            "citations": snap.citations.model_dump(),
            "change_note_thread": snap.change_note_thread.model_dump() if snap.change_note_thread else None,
            "author": snap.author,
            "recorded_at": snap.recorded_at,
        }

    def _version_summary(self, snap: PlanRowVersion) -> dict:
        return {
            "version_number": snap.version_number,
            "change_type": snap.change_type,
            "recorded_at": snap.recorded_at,
        }

    def _event_dict(self, ev: RowHistoryEvent) -> dict:
        return {
            "event_id": ev.event_id,
            "event_type": ev.event_type,
            "occurred_at": ev.occurred_at,
            "actor": ev.actor,
            "attempted_base_version": ev.attempted_base_version,
            "current_version_at_event": ev.current_version_at_event,
            "refusal_reason": ev.refusal_reason,
            "resulting_version_number": ev.resulting_version_number,
        }

    def _grid_for_engagement(self, engagement_code: str) -> Optional[PlanGrid]:
        for grid in self.config.grids.values():
            if grid.engagement_code == engagement_code:
                return grid
        return None

    def _row_for(self, engagement_code: str, task_key: str) -> Optional[PlanRow]:
        return self.config.rows.get(_row_key(engagement_code, task_key))

    def _versions_for(self, engagement_code: str, task_key: str) -> list:
        found = [
            snap for snap in self.config.row_versions.values()
            if snap.engagement_code == engagement_code and snap.task_key == task_key
        ]
        found.sort(key=lambda snap: snap.version_number)
        return found

    def _events_for(self, engagement_code: str, task_key: str) -> list:
        found = [
            ev for ev in self.config.row_history_events.values()
            if ev.engagement_code == engagement_code and ev.task_key == task_key
        ]
        found.sort(key=lambda ev: (ev.occurred_at, ev.event_id))
        return found

    def _next_event_id(self, engagement_code: str, task_key: str) -> str:
        prefix = f"evt_{_event_slug(task_key)}_"
        taken = [ev.event_id for ev in self.config.row_history_events.values()]
        highest = 0
        for event_id in taken:
            if event_id.startswith(prefix):
                suffix = event_id[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        number = highest + 1
        while f"{prefix}{number:04d}" in taken:
            number += 1
        return f"{prefix}{number:04d}"

    def _page(self, items: list, limit: int, offset: int) -> tuple:
        window = items[offset:offset + limit]
        next_offset = offset + len(window)
        next_cursor = str(next_offset) if next_offset < len(items) else None
        return window, next_cursor

    # (tool definitions appended below)

    def _parse_cursor(self, cursor) -> tuple:
        if cursor is None:
            return 0, None
        if not isinstance(cursor, str) or not cursor.isdigit():
            return None, self._error(
                "INVALID_VALUE",
                f"cursor must be an opaque next_cursor value returned by a previous call, not {cursor!r}",
                "cursor",
            )
        return int(cursor), None

    def _parse_limit(self, limit, high: int) -> tuple:
        if not _is_int(limit) or limit < 1 or limit > high:
            return None, self._error(
                "INVALID_VALUE",
                f"limit must be an integer from 1 to {high}, not {limit!r}",
                "limit",
            )
        return limit, None

    # ------------------------------------------------------------------- tools
    @tool
    def list_grids(self, query: str, limit: int = 20, cursor: Optional[str] = None) -> dict:
        """Find the engagement plan grid before reading or updating its rows.

        Args:
            query: Engagement code (e.g. "MP-2026") or grid name fragment (e.g. "MP-2026 Delivery"),
                matched case-insensitively against both fields. Must not be blank; no unscoped dump exists.
            limit: Maximum grids to return, 1 to 100. Defaults to 20.
            cursor: Opaque next_cursor from a previous list_grids response; omit for the first page.

        Returns:
            Dict with a grids array (grid_id, engagement_code, name, row_count, created_at) and next_cursor,
            null on the last page. Feeds list_rows and get_row.
        """
        if not _is_text(query) or query.strip() == "":
            return self._error("INVALID_VALUE", "query must be a non-blank engagement code or grid name fragment", "query")
        limit_value, limit_error = self._parse_limit(limit, 100)
        if limit_error:
            return limit_error
        offset, cursor_error = self._parse_cursor(cursor)
        if cursor_error:
            return cursor_error

        needle = query.strip().lower()
        matched = [
            grid for grid in self.config.grids.values()
            if needle in grid.engagement_code.lower() or needle in grid.name.lower()
        ]
        matched.sort(key=lambda grid: grid.grid_id)
        window, next_cursor = self._page(matched, limit_value, offset)
        return {"grids": [self._grid_dict(grid) for grid in window], "next_cursor": next_cursor}

    @tool
    def list_rows(self, engagement_code: str, list_name: Optional[str] = None,
                  workstream: Optional[str] = None, plan_status: Optional[str] = None,
                  limit: int = 50, cursor: Optional[str] = None) -> dict:
        """List the plan rows of one engagement at their current row version.

        Args:
            engagement_code: Engagement handle that scopes the read (e.g. "MP-2026"); a code with no grid
                is refused. Taken from client mail, the board readback or list_grids.
            list_name: Optional board list name carried verbatim, e.g. "Sprint 11"; omit for every list.
            workstream: Optional filter, one of METER, BILL, PORTAL.
            plan_status: Optional filter, one of ACTIVE, SUSPENDED.
            limit: Maximum rows to return, 1 to 100. Defaults to 50.
            cursor: Opaque next_cursor from a previous list_rows response; omit for the first page.

        Returns:
            Dict with engagement_code, grid_id, a rows array ordered by task_key (each carrying task_key,
            row_version, plan values and updated_at) and next_cursor, null on the last page.
        """
        if not _is_text(engagement_code) or engagement_code == "":
            return self._error("INVALID_VALUE", "engagement_code must be a non-empty engagement handle such as MP-2026", "engagement_code")
        grid = self._grid_for_engagement(engagement_code)
        if grid is None:
            return self._error("GRID_NOT_FOUND", f"No plan grid for engagement_code {engagement_code}; use list_grids to find the engagement grid", "engagement_code")
        if list_name is not None and not _is_text(list_name):
            return self._error("INVALID_VALUE", f"list_name must be a board list name string, not {list_name!r}", "list_name")
        if workstream is not None and workstream not in WORKSTREAMS:
            return self._error("INVALID_VALUE", "workstream must be one of METER, BILL, PORTAL", "workstream")
        if plan_status is not None and plan_status not in PLAN_STATUSES:
            return self._error("INVALID_VALUE", "plan_status must be ACTIVE or SUSPENDED", "plan_status")
        limit_value, limit_error = self._parse_limit(limit, 100)
        if limit_error:
            return limit_error
        offset, cursor_error = self._parse_cursor(cursor)
        if cursor_error:
            return cursor_error

        rows = [row for row in self.config.rows.values() if row.engagement_code == engagement_code]
        rows.sort(key=lambda row: row.task_key)
        if list_name is not None:
            rows = [row for row in rows if row.list_name == list_name]
        if workstream is not None:
            rows = [row for row in rows if row.workstream == workstream]
        if plan_status is not None:
            rows = [row for row in rows if row.plan_status == plan_status]
        window, next_cursor = self._page(rows, limit_value, offset)
        return {
            "engagement_code": engagement_code,
            "grid_id": grid.grid_id,
            "rows": [self._row_summary(row) for row in window],
            "next_cursor": next_cursor,
        }

    @tool
    def get_row(self, engagement_code: str, task_key: str) -> dict:
        """Read one plan row in full: current version, plan values, citations, destination and trail.

        Args:
            engagement_code: Engagement handle that scopes the row (e.g. "MP-2026").
            task_key: Task key of the row inside that engagement (e.g. "MP-148"); a bare task key, or a key
                held by another engagement, is refused.

        Returns:
            Dict with row (row_version, plan values, citations, change_note_thread, timestamps), versions
            newest first (version_number, change_type, recorded_at) and recent_refusals (latest five), each
            naming the attempted base version and the version the grid held.
        """
        if not _is_text(engagement_code) or engagement_code == "":
            return self._error("INVALID_VALUE", "engagement_code must be a non-empty engagement handle such as MP-2026", "engagement_code")
        if not _is_text(task_key) or task_key == "":
            return self._error("INVALID_VALUE", "task_key must be a non-empty board task key such as MP-148", "task_key")
        row = self._row_for(engagement_code, task_key)
        if row is None:
            return self._error(
                "ROW_NOT_FOUND",
                f"No plan row for engagement_code {engagement_code} and task_key {task_key}; a row is identified by engagement code plus task key",
                "task_key",
            )
        versions = self._versions_for(engagement_code, task_key)
        versions.reverse()
        refusals = [ev for ev in self._events_for(engagement_code, task_key) if ev.event_type == "UPDATE_REFUSED"]
        refusals.reverse()
        return {
            "row": self._row_dict(row),
            "versions": [self._version_summary(snap) for snap in versions],
            "recent_refusals": [
                {
                    "event_id": ev.event_id,
                    "occurred_at": ev.occurred_at,
                    "attempted_base_version": ev.attempted_base_version,
                    "current_version_at_event": ev.current_version_at_event,
                    "refusal_reason": ev.refusal_reason,
                }
                for ev in refusals[:5]
            ],
        }

    @tool
    def get_row_version(self, engagement_code: str, task_key: str, version_number: int) -> dict:
        """Read the frozen snapshot of one row version, so earlier evidence stays readable.

        Args:
            engagement_code: Engagement handle that scopes the row (e.g. "MP-2026").
            task_key: Task key of the row inside that engagement (e.g. "MP-148").
            version_number: ProjectGrid row version to read, at least 1 — 2 for the version the client
                printed, 4 for an applied change. Row versions are not TaskBoard or wiki numbers.

        Returns:
            Dict with engagement_code, task_key, version_number, change_type, the frozen plan values,
            change_note, citations, change_note_thread, author and recorded_at of that version.
        """
        if not _is_text(engagement_code) or engagement_code == "":
            return self._error("INVALID_VALUE", "engagement_code must be a non-empty engagement handle such as MP-2026", "engagement_code")
        if not _is_text(task_key) or task_key == "":
            return self._error("INVALID_VALUE", "task_key must be a non-empty board task key such as MP-148", "task_key")
        if not _is_int(version_number):
            return self._error("INVALID_VALUE", f"version_number must be an integer row version, not {version_number!r}", "version_number")
        row = self._row_for(engagement_code, task_key)
        if row is None:
            return self._error(
                "ROW_NOT_FOUND",
                f"No plan row for engagement_code {engagement_code} and task_key {task_key}; a row is identified by engagement code plus task key",
                "task_key",
            )
        snapshot = self.config.row_versions.get(_version_key(engagement_code, task_key, version_number))
        if snapshot is None:
            return self._error(
                "VERSION_NOT_FOUND",
                f"Row {task_key} has no version {version_number}; current version is {row.row_version} and readable versions are 1 to {row.row_version}",
                "version_number",
            )
        return self._version_snapshot_dict(snapshot)

    @tool
    def list_row_history(self, engagement_code: str, task_key: str, event_type: Optional[str] = None,
                         limit: int = 50, cursor: Optional[str] = None) -> dict:
        """Read a row's append-only trail of applied versions and refused update attempts.

        Args:
            engagement_code: Engagement handle that scopes the row (e.g. "MP-2026").
            task_key: Task key of the row inside that engagement (e.g. "MP-148").
            event_type: Optional filter, one of ROW_CREATED, VERSION_APPLIED, UPDATE_REFUSED; omit for the
                whole trail.
            limit: Maximum events to return, 1 to 200. Defaults to 50.
            cursor: Opaque next_cursor from a previous list_row_history response; omit for the first page.

        Returns:
            Dict with an events array in ascending occurred_at order, each carrying event_id, event_type,
            actor, attempted_base_version, current_version_at_event, refusal_reason and
            resulting_version_number, plus next_cursor (null on the last page).
        """
        if not _is_text(engagement_code) or engagement_code == "":
            return self._error("INVALID_VALUE", "engagement_code must be a non-empty engagement handle such as MP-2026", "engagement_code")
        if not _is_text(task_key) or task_key == "":
            return self._error("INVALID_VALUE", "task_key must be a non-empty board task key such as MP-148", "task_key")
        if event_type is not None and event_type not in EVENT_TYPES:
            return self._error(
                "INVALID_VALUE",
                "event_type must be one of ROW_CREATED, VERSION_APPLIED, UPDATE_REFUSED",
                "event_type",
            )
        limit_value, limit_error = self._parse_limit(limit, 200)
        if limit_error:
            return limit_error
        offset, cursor_error = self._parse_cursor(cursor)
        if cursor_error:
            return cursor_error
        if self._row_for(engagement_code, task_key) is None:
            return self._error(
                "ROW_NOT_FOUND",
                f"No plan row for engagement_code {engagement_code} and task_key {task_key}; a row is identified by engagement code plus task key",
                "task_key",
            )
        events = self._events_for(engagement_code, task_key)
        if event_type is not None:
            events = [ev for ev in events if ev.event_type == event_type]
        window, next_cursor = self._page(events, limit_value, offset)
        return {"events": [self._event_dict(ev) for ev in window], "next_cursor": next_cursor}

    @tool
    def apply_row_update(
        self,
        engagement_code: str,
        task_key: str,
        base_version: int,
        workstream: str,
        list_name: str,
        planned_due_date: str,
        client_impact: str,
        plan_status: str,
        change_note: str,
        decision_reference: Optional[str] = UNSET_TEXT,
        decision_date: Optional[str] = UNSET_TEXT,
        document_reference: Optional[str] = UNSET_TEXT,
        document_version: Optional[int] = UNSET_INT,
        board_readback: Optional[Dict[str, str]] = UNSET_MAP,
        change_note_thread: Optional[Dict[str, str]] = UNSET_MAP,
    ) -> dict:
        """Write one new numbered row version under a required base version.

        Applies the full plan values plus the evidence the coordinator transcribed from the client note, the
        TaskBoard readback, the FileRoom document version and the ChannelDesk decision. A base_version that is
        not the row's current version (the client's quoted v2, a replay, a higher number) changes no column,
        consumes no version number, records one UPDATE_REFUSED event and returns outcome STALE_BASE_VERSION
        with the unchanged current row. Nothing is written to any peer system.

        Args:
            engagement_code: Engagement handle that scopes the row (e.g. "MP-2026").
            task_key: Task key of the row inside that engagement (e.g. "MP-148").
            base_version: The row's current row_version you last read (3 to go from v3 to v4); there is no
                force or latest-time option.
            workstream: METER, BILL or PORTAL; the full plan values are supplied on every write.
            list_name: Board list name carried verbatim, e.g. "Sprint 12"; ProjectGrid never remaps it.
            planned_due_date: America/Denver calendar date as YYYY-MM-DD, e.g. "2026-07-31".
            client_impact: High, Medium or Low.
            plan_status: ACTIVE or SUSPENDED; never a ChannelDesk decision state.
            change_note: Short non-empty operator text describing this change.
            decision_reference: Opaque ChannelDesk decision reference, e.g. "D-7"; omit to carry the base
                version's value forward, pass null to clear it.
            decision_date: America/Denver calendar date the decision was posted, e.g. "2026-07-16"; omit to
                carry forward, null to clear.
            document_reference: Opaque FileRoom document reference for the filed letter, stored verbatim; omit
                to carry forward, null to clear.
            document_version: Integer FileRoom document version of that letter (1 for the filed TAM-SC-014);
                omit to carry forward, null to clear.
            board_readback: TaskBoard card state you read, with keys task_key, list_name, planned_due_date,
                decision_reference, document_reference; stored as a claim, never proof of the move. Omit to
                carry forward, null to clear.
            change_note_thread: Destination the note belongs under, with keys channel_id and
                thread_parent_message_ts (the decision message's own timestamp). Stored only; ProjectGrid
                never posts. Omit to carry forward, null to clear.

        Returns:
            Dict with outcome APPLIED, previous_version, the new row (row_version, values, citations,
            change_note_thread) and version (version_number, change_type, author, recorded_at); or outcome
            STALE_BASE_VERSION with applied false, attempted_base_version, current_version, the unchanged row
            and the recorded history_event.
        """
        if not _is_text(engagement_code) or engagement_code == "":
            return self._error("INVALID_VALUE", "engagement_code must be a non-empty engagement handle such as MP-2026", "engagement_code")
        if not _is_text(task_key) or task_key == "":
            return self._error("INVALID_VALUE", "task_key must be a non-empty board task key such as MP-148", "task_key")
        if not _is_int(base_version):
            return self._error(
                "INVALID_VALUE",
                f"base_version must be the integer row version you last read from get_row, not {base_version!r}",
                "base_version",
            )
        if workstream not in WORKSTREAMS:
            return self._error("INVALID_VALUE", "workstream must be one of METER, BILL, PORTAL", "workstream")
        if not _is_text(list_name) or list_name == "":
            return self._error("INVALID_VALUE", f"list_name must be the board list name string carried verbatim, not {list_name!r}", "list_name")
        date_error = _calendar_date_error(planned_due_date, "planned_due_date")
        if date_error:
            return self._error("INVALID_VALUE", date_error, "planned_due_date")
        if client_impact not in CLIENT_IMPACTS:
            return self._error("INVALID_VALUE", "client_impact must be High, Medium or Low", "client_impact")
        if plan_status not in PLAN_STATUSES:
            return self._error("INVALID_VALUE", "plan_status must be ACTIVE or SUSPENDED", "plan_status")
        if not _is_text(change_note) or change_note == "":
            return self._error("INVALID_VALUE", f"change_note must be non-empty operator text, not {change_note!r}", "change_note")

        row = self._row_for(engagement_code, task_key)
        if row is None:
            return self._error(
                "ROW_NOT_FOUND",
                f"No plan row for engagement_code {engagement_code} and task_key {task_key}; a row is identified by engagement code plus task key",
                "task_key",
            )

        claims = row.citations
        new_decision_reference = claims.decision_reference
        if not _omitted(decision_reference, UNSET_TEXT):
            if decision_reference is not None and not _is_text(decision_reference):
                return self._error("INVALID_VALUE", f"decision_reference must be an opaque reference string or null, not {decision_reference!r}", "decision_reference")
            new_decision_reference = decision_reference
        new_decision_date = claims.decision_date
        if not _omitted(decision_date, UNSET_TEXT):
            if decision_date is not None:
                decision_date_error = _calendar_date_error(decision_date, "decision_date")
                if decision_date_error:
                    return self._error("INVALID_VALUE", decision_date_error, "decision_date")
            new_decision_date = decision_date
        new_document_reference = claims.document_reference
        if not _omitted(document_reference, UNSET_TEXT):
            if document_reference is not None and not _is_text(document_reference):
                return self._error("INVALID_VALUE", f"document_reference must be an opaque FileRoom reference string or null, not {document_reference!r}", "document_reference")
            new_document_reference = document_reference
        new_document_version = claims.document_version
        if not _omitted(document_version, UNSET_INT):
            if document_version is not None and (not _is_int(document_version) or document_version < 1):
                return self._error("INVALID_VALUE", f"document_version must be a FileRoom document version integer of at least 1, not {document_version!r}", "document_version")
            new_document_version = document_version

        new_board_readback = claims.board_readback
        if not _omitted(board_readback, UNSET_MAP):
            if board_readback is None:
                new_board_readback = None
            else:
                if not isinstance(board_readback, dict):
                    return self._error("INVALID_VALUE", "board_readback must be an object with keys task_key, list_name, planned_due_date, decision_reference, document_reference", "board_readback")
                readback_keys = ("task_key", "list_name", "planned_due_date", "decision_reference", "document_reference")
                missing = [key for key in readback_keys if key not in board_readback]
                extra = [key for key in board_readback.keys() if key not in readback_keys]
                if missing or extra:
                    return self._error(
                        "INVALID_VALUE",
                        f"board_readback must carry exactly the keys {', '.join(readback_keys)}; missing {missing} and unknown {extra}",
                        "board_readback",
                    )
                for key in readback_keys:
                    if not _is_text(board_readback[key]):
                        return self._error("INVALID_VALUE", f"board_readback.{key} must be a string, not {board_readback[key]!r}", "board_readback")
                readback_date_error = _calendar_date_error(board_readback["planned_due_date"], "board_readback.planned_due_date")
                if readback_date_error:
                    return self._error("INVALID_VALUE", readback_date_error, "board_readback")
                new_board_readback = BoardReadback(**{key: board_readback[key] for key in readback_keys})

        new_thread = row.change_note_thread
        if not _omitted(change_note_thread, UNSET_MAP):
            if change_note_thread is None:
                new_thread = None
            else:
                if not isinstance(change_note_thread, dict):
                    return self._error("INVALID_VALUE", "change_note_thread must be an object with keys channel_id and thread_parent_message_ts", "change_note_thread")
                thread_keys = ("channel_id", "thread_parent_message_ts")
                thread_missing = [key for key in thread_keys if key not in change_note_thread]
                thread_extra = [key for key in change_note_thread.keys() if key not in thread_keys]
                if thread_missing or thread_extra:
                    return self._error(
                        "INVALID_VALUE",
                        f"change_note_thread must carry exactly the keys channel_id, thread_parent_message_ts; missing {thread_missing} and unknown {thread_extra}",
                        "change_note_thread",
                    )
                for key in thread_keys:
                    if not _is_text(change_note_thread[key]):
                        return self._error("INVALID_VALUE", f"change_note_thread.{key} must be a string, not {change_note_thread[key]!r}", "change_note_thread")
                new_thread = ChangeNoteThread(**{key: change_note_thread[key] for key in thread_keys})

        now = self.config.current_time
        if base_version != row.row_version:
            refusal_event = RowHistoryEvent(
                event_id=self._next_event_id(engagement_code, task_key),
                engagement_code=engagement_code,
                task_key=task_key,
                event_type="UPDATE_REFUSED",
                occurred_at=now,
                actor=OPERATOR_NAME,
                attempted_base_version=base_version,
                current_version_at_event=row.row_version,
                refusal_reason="STALE_BASE_VERSION",
                resulting_version_number=None,
            )
            candidate = self.config.model_dump()
            candidate["row_history_events"][refusal_event.event_id] = refusal_event.model_dump()
            new_state = MainModel(**candidate)
            self.config = new_state
            unchanged_row = new_state.rows[_row_key(engagement_code, task_key)]
            return {
                "outcome": "STALE_BASE_VERSION",
                "applied": False,
                "attempted_base_version": base_version,
                "current_version": unchanged_row.row_version,
                "row": self._row_dict(unchanged_row),
                "history_event": self._event_dict(new_state.row_history_events[refusal_event.event_id]),
            }

        new_citations = Citations(
            decision_reference=new_decision_reference,
            decision_date=new_decision_date,
            document_reference=new_document_reference,
            document_version=new_document_version,
            board_readback=new_board_readback,
        )
        new_version_number = row.row_version + 1
        base_snapshot = self.config.row_versions.get(_version_key(engagement_code, task_key, row.row_version))
        values_unchanged = base_snapshot is not None and (
            base_snapshot.workstream == workstream
            and base_snapshot.list_name == list_name
            and base_snapshot.planned_due_date == planned_due_date
            and base_snapshot.client_impact == client_impact
            and base_snapshot.plan_status == plan_status
            and base_snapshot.citations.model_dump() == new_citations.model_dump()
            and (base_snapshot.change_note_thread.model_dump() if base_snapshot.change_note_thread else None)
            == (new_thread.model_dump() if new_thread else None)
            and base_snapshot.change_note != change_note
        )
        change_type = "NOTE_ONLY" if values_unchanged else "VALUE_CHANGE"

        updated_row = row.model_copy(update={
            "row_version": new_version_number,
            "workstream": workstream,
            "list_name": list_name,
            "planned_due_date": planned_due_date,
            "client_impact": client_impact,
            "plan_status": plan_status,
            "change_note": change_note,
            "citations": new_citations,
            "change_note_thread": new_thread,
            "updated_at": now,
        })
        snapshot = PlanRowVersion(
            engagement_code=engagement_code,
            task_key=task_key,
            version_number=new_version_number,
            change_type=change_type,
            workstream=workstream,
            list_name=list_name,
            planned_due_date=planned_due_date,
            client_impact=client_impact,
            plan_status=plan_status,
            change_note=change_note,
            citations=new_citations,
            change_note_thread=new_thread,
            author=OPERATOR_NAME,
            recorded_at=now,
        )
        applied_event = RowHistoryEvent(
            event_id=self._next_event_id(engagement_code, task_key),
            engagement_code=engagement_code,
            task_key=task_key,
            event_type="VERSION_APPLIED",
            occurred_at=now,
            actor=OPERATOR_NAME,
            attempted_base_version=base_version,
            current_version_at_event=row.row_version,
            refusal_reason=None,
            resulting_version_number=new_version_number,
        )

        candidate = self.config.model_dump()
        candidate["rows"][_row_key(engagement_code, task_key)] = updated_row.model_dump()
        candidate["row_versions"][_version_key(engagement_code, task_key, new_version_number)] = snapshot.model_dump()
        candidate["row_history_events"][applied_event.event_id] = applied_event.model_dump()
        new_state = MainModel(**candidate)
        self.config = new_state

        installed_row = new_state.rows[_row_key(engagement_code, task_key)]
        installed_snapshot = new_state.row_versions[_version_key(engagement_code, task_key, new_version_number)]
        return {
            "outcome": "APPLIED",
            "previous_version": base_version,
            "row": self._row_dict(installed_row),
            "version": {
                "version_number": installed_snapshot.version_number,
                "change_type": installed_snapshot.change_type,
                "author": installed_snapshot.author,
                "recorded_at": installed_snapshot.recorded_at,
            },
        }


TOOL_CLASS = ProjectGrid
