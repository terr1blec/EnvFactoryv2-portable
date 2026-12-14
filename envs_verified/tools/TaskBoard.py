"""TaskBoard: Ridgeline Project Office delivery-coordinator board system of record."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ACTIVITY_TYPES: List[str] = [
    "createCard",
    "updateCard",
    "updateCustomFieldItem",
    "addMemberToCard",
    "removeMemberFromCard",
]

BOARD_ID = "5f9e8d7c6b5a49382716a5b4"
BOARD_NAME = "MP-2026 Delivery"
ENGAGEMENT_CODE = "MP-2026"
INTAKE_LIST_ID = "6a0b1c2d3e4f5a6b7c8d9e10"
SPRINT11_LIST_ID = "6a0b1c2d3e4f5a6b7c8d9e11"
SPRINT12_LIST_ID = "6a0b1c2d3e4f5a6b7c8d9e12"
REVIEW_LIST_ID = "6a0b1c2d3e4f5a6b7c8d9e13"
DONE_LIST_ID = "6a0b1c2d3e4f5a6b7c8d9e14"
WORKSTREAM_FIELD_ID = "6b1c2d3e4f5a6b7c8d9e0f12"
IMPACT_FIELD_ID = "6b1c2d3e4f5a6b7c8d9e0f1a"
DECISION_FIELD_ID = "6b1c2d3e4f5a6b7c8d9e0f19"
DOCUMENT_FIELD_ID = "6b1c2d3e4f5a6b7c8d9e0f1e"
METER_OPTION_ID = "6c1d2e3f4a5b6c7d8e9f0a13"
HIGH_OPTION_ID = "6c1d2e3f4a5b6c7d8e9f0a1b"
CARD_ID = "6a0b1c2d3e4f5a6b7c8d9e0f"
CARD_NAME = "Meter data migration — batch reconciliation"
COORDINATOR_ID = "5d0e1f2a3b4c5d6e7f8a9b1c"
OPENING_TIME = "2026-07-20T15:00:00+00:00"


class Board(BaseModel):
    """A client engagement board of record."""

    id: str = Field(description="24-character hex board id.")
    engagement_code: str = Field(description="Shared engagement handle, e.g. MP-2026.")
    name: str = Field(description="Board name.")
    desc: str = Field(default="", description="Free-text description of the engagement.")
    created_at: str = Field(description="ISO-8601 UTC instant the board was created.")
    date_last_activity: str = Field(description="ISO-8601 UTC instant of the latest board mutation.")


class BoardList(BaseModel):
    """A column on a board; list membership is the task's state."""

    id: str = Field(description="24-character hex list id.")
    id_board: str = Field(description="Board this list belongs to.")
    name: str = Field(description="List name, one of the board's fixed five names.")
    pos: int = Field(description="Ordering value within the board.")
    card_count: int = Field(default=0, ge=0, description="Count of open cards currently in the list.")


class CustomFieldOption(BaseModel):
    """One selectable option of a list-type custom field."""

    id: str = Field(description="24-character hex option id accepted by a list-field write.")
    value: str = Field(description="Option label, e.g. METER or High.")
    pos: int = Field(description="Display order of the option.")


class CustomFieldDefinition(BaseModel):
    """A board-level custom-field definition owning its closed option set."""

    id: str = Field(description="24-character hex field id.")
    id_model: str = Field(description="Board id this definition belongs to.")
    model_type: Literal["board"] = Field(default="board", description="Always board.")
    name: str = Field(description="Field name, e.g. Workstream or Decision reference.")
    type: Literal["checkbox", "date", "list", "number", "text"] = Field(
        description="Field type; only list and text are defined on this board."
    )
    pos: int = Field(description="Display order on the board.")
    options: List[CustomFieldOption] = Field(default_factory=list, description="Options of a list field; empty for text.")


class Card(BaseModel):
    """The unit of work the coordinator moves, re-dates, assigns and cites."""

    id: str = Field(description="24-character hex card id.")
    id_short: int = Field(description="Per-board integer counter; not the operator handle.")
    task_key: str = Field(description="Carried task handle, e.g. MP-148.")
    id_board: str = Field(description="Board the card belongs to.")
    id_list: str = Field(description="The single list on the same board that holds the card.")
    name: str = Field(description="Card title, fixed at creation.")
    desc: str = Field(default="", description="Free-text task description.")
    due: Optional[str] = Field(default=None, description="America/Denver calendar date YYYY-MM-DD, or null.")
    due_complete: bool = Field(default=False, description="Completion flag.")
    id_members: List[str] = Field(default_factory=list, description="Assigned board member ids.")
    pos: int = Field(default=0, description="Position within the list.")
    closed: bool = Field(default=False, description="Archive flag; an archived card stays readable.")
    date_last_activity: str = Field(description="ISO-8601 UTC instant of the latest card mutation.")
    created_at: str = Field(description="ISO-8601 UTC instant the card was created.")


class FieldValue(BaseModel):
    """Typed value of a card custom-field item or an activity before/after value."""

    idValue: Optional[str] = Field(default=None, description="Option id for a list-type field.")
    text: Optional[str] = Field(default=None, description="Stored string for a text-type field.")


class CustomFieldValue(BaseModel):
    """One card's value for one board custom-field definition."""

    id: str = Field(description="24-character hex item id.")
    id_custom_field: str = Field(description="Definition this value belongs to.")
    id_model: str = Field(description="Card id holding the value.")
    model_type: Literal["card"] = Field(default="card", description="Always card.")
    value: FieldValue = Field(description="Typed value; idValue for list fields, text for text fields.")


class ActivityCardRef(BaseModel):
    """Card identity carried inside an activity entry."""

    id: str
    task_key: Optional[str] = None
    id_short: Optional[int] = None
    name: Optional[str] = None


class ActivityBoardRef(BaseModel):
    """Board identity carried inside an activity entry."""

    id: str
    name: str


class ActivityListRef(BaseModel):
    """List identity carried inside an activity entry."""

    id: str
    name: str


class ActivityFieldRef(BaseModel):
    """Custom-field identity carried inside an activity entry."""

    id: str
    name: str


class ActivityMemberRef(BaseModel):
    """Member identity carried inside an activity entry."""

    id: str
    full_name: str
    initials: str


class ActivityItem(BaseModel):
    """The custom-field item written by an activity entry."""

    value: Optional[FieldValue] = None


class ActivityChange(BaseModel):
    """Before/after evidence of a card change."""

    id_list: Optional[str] = None
    due: Optional[str] = None
    closed: Optional[bool] = None
    value: Optional[FieldValue] = None


class ActivityData(BaseModel):
    """Per-type before/after evidence of one card action."""

    card: Optional[ActivityCardRef] = None
    board: Optional[ActivityBoardRef] = None
    list: Optional[ActivityListRef] = None
    listBefore: Optional[ActivityListRef] = None
    listAfter: Optional[ActivityListRef] = None
    customField: Optional[ActivityFieldRef] = None
    customFieldItem: Optional[ActivityItem] = None
    member: Optional[ActivityMemberRef] = None
    old: Optional[ActivityChange] = None
    new: Optional[ActivityChange] = None


class CardActivity(BaseModel):
    """A dated, append-only record of one card change."""

    id: str = Field(description="24-character hex action id.")
    id_card: str = Field(description="Card the action belongs to.")
    id_board: str = Field(description="Board the action belongs to.")
    type: Literal[
        "createCard",
        "updateCard",
        "updateCustomFieldItem",
        "addMemberToCard",
        "removeMemberFromCard",
    ] = Field(description="Activity type.")
    date: str = Field(description="ISO-8601 UTC instant of the action.")
    id_member_creator: str = Field(description="Board member id of the signed-in delivery coordinator.")
    data: ActivityData = Field(default_factory=ActivityData, description="Per-type before/after evidence.")


class BoardMember(BaseModel):
    """A member of the board roster a card can be assigned to."""

    id: str = Field(description="24-character hex member id.")
    full_name: str = Field(description="Display name.")
    username: str = Field(description="Short handle.")
    initials: str = Field(description="Two-letter initials shown on cards.")
    member_type: str = Field(description="Office role in this roster; descriptive only.")


_OPENING_BOARDS: Dict[str, dict] = {
    BOARD_ID: {
        "id": BOARD_ID,
        "engagement_code": ENGAGEMENT_CODE,
        "name": BOARD_NAME,
        "desc": "Tamarack Utilities — Meter Portal Rollout",
        "created_at": "2026-07-01T15:00:00.000Z",
        "date_last_activity": "2026-07-17T21:05:00.000Z",
    }
}

_OPENING_LISTS: Dict[str, dict] = {
    INTAKE_LIST_ID: {
        "id": INTAKE_LIST_ID,
        "id_board": BOARD_ID,
        "name": "Intake",
        "pos": 16384,
        "card_count": 0,
    },
    SPRINT11_LIST_ID: {
        "id": SPRINT11_LIST_ID,
        "id_board": BOARD_ID,
        "name": "Sprint 11",
        "pos": 32768,
        "card_count": 1,
    },
    SPRINT12_LIST_ID: {
        "id": SPRINT12_LIST_ID,
        "id_board": BOARD_ID,
        "name": "Sprint 12",
        "pos": 49152,
        "card_count": 0,
    },
    REVIEW_LIST_ID: {
        "id": REVIEW_LIST_ID,
        "id_board": BOARD_ID,
        "name": "Client review",
        "pos": 65536,
        "card_count": 0,
    },
    DONE_LIST_ID: {
        "id": DONE_LIST_ID,
        "id_board": BOARD_ID,
        "name": "Done",
        "pos": 81920,
        "card_count": 0,
    },
}

_OPENING_CUSTOM_FIELDS: Dict[str, dict] = {
    WORKSTREAM_FIELD_ID: {
        "id": WORKSTREAM_FIELD_ID,
        "id_model": BOARD_ID,
        "model_type": "board",
        "name": "Workstream",
        "type": "list",
        "pos": 1,
        "options": [
            {"id": METER_OPTION_ID, "value": "METER", "pos": 1},
            {"id": "6c1d2e3f4a5b6c7d8e9f0a14", "value": "BILL", "pos": 2},
            {"id": "6c1d2e3f4a5b6c7d8e9f0a15", "value": "PORTAL", "pos": 3},
        ],
    },
    IMPACT_FIELD_ID: {
        "id": IMPACT_FIELD_ID,
        "id_model": BOARD_ID,
        "model_type": "board",
        "name": "Client impact",
        "type": "list",
        "pos": 2,
        "options": [
            {"id": HIGH_OPTION_ID, "value": "High", "pos": 1},
            {"id": "6c1d2e3f4a5b6c7d8e9f0a1c", "value": "Medium", "pos": 2},
            {"id": "6c1d2e3f4a5b6c7d8e9f0a1d", "value": "Low", "pos": 3},
        ],
    },
    DECISION_FIELD_ID: {
        "id": DECISION_FIELD_ID,
        "id_model": BOARD_ID,
        "model_type": "board",
        "name": "Decision reference",
        "type": "text",
        "pos": 3,
        "options": [],
    },
    DOCUMENT_FIELD_ID: {
        "id": DOCUMENT_FIELD_ID,
        "id_model": BOARD_ID,
        "model_type": "board",
        "name": "Document reference",
        "type": "text",
        "pos": 4,
        "options": [],
    },
}

_OPENING_CARDS: Dict[str, dict] = {
    CARD_ID: {
        "id": CARD_ID,
        "id_short": 148,
        "task_key": "MP-148",
        "id_board": BOARD_ID,
        "id_list": SPRINT11_LIST_ID,
        "name": CARD_NAME,
        "desc": "",
        "due": "2026-07-24",
        "due_complete": False,
        "id_members": [],
        "pos": 32768,
        "closed": False,
        "date_last_activity": "2026-07-17T21:05:00.000Z",
        "created_at": "2026-07-06T16:20:00.000Z",
    }
}

_OPENING_CUSTOM_FIELD_VALUES: Dict[str, dict] = {
    "6d1e2f3a4b5c6d7e8f9a0b16": {
        "id": "6d1e2f3a4b5c6d7e8f9a0b16",
        "id_custom_field": WORKSTREAM_FIELD_ID,
        "id_model": CARD_ID,
        "model_type": "card",
        "value": {"idValue": METER_OPTION_ID, "text": None},
    },
    "6d1e2f3a4b5c6d7e8f9a0b17": {
        "id": "6d1e2f3a4b5c6d7e8f9a0b17",
        "id_custom_field": IMPACT_FIELD_ID,
        "id_model": CARD_ID,
        "model_type": "card",
        "value": {"idValue": HIGH_OPTION_ID, "text": None},
    },
}

_OPENING_MEMBERS: Dict[str, dict] = {
    COORDINATOR_ID: {
        "id": COORDINATOR_ID,
        "full_name": "Nia Okafor",
        "username": "nokafor",
        "initials": "NO",
        "member_type": "delivery coordinator",
    },
    "5d0e1f2a3b4c5d6e7f8a9b1d": {
        "id": "5d0e1f2a3b4c5d6e7f8a9b1d",
        "full_name": "Priya Raman",
        "username": "praman",
        "initials": "PR",
        "member_type": "team lead",
    },
    "5d0e1f2a3b4c5d6e7f8a9b1e": {
        "id": "5d0e1f2a3b4c5d6e7f8a9b1e",
        "full_name": "Owen Brady",
        "username": "obrady",
        "initials": "OB",
        "member_type": "documentation editor",
    },
    "5d0e1f2a3b4c5d6e7f8a9b1f": {
        "id": "5d0e1f2a3b4c5d6e7f8a9b1f",
        "full_name": "Cora Whitfield",
        "username": "cwhitfield",
        "initials": "CW",
        "member_type": "correspondence coordinator",
    },
    "5d0e1f2a3b4c5d6e7f8a9b20": {
        "id": "5d0e1f2a3b4c5d6e7f8a9b20",
        "full_name": "Desmond Hale",
        "username": "dhale",
        "initials": "DH",
        "member_type": "records clerk",
    },
}

_OPENING_ACTIVITIES: Dict[str, dict] = {
    "6e1f2a3b4c5d6e7f8a9b10": {
        "id": "6e1f2a3b4c5d6e7f8a9b10",
        "id_card": CARD_ID,
        "id_board": BOARD_ID,
        "type": "createCard",
        "date": "2026-07-06T16:20:00.000Z",
        "id_member_creator": COORDINATOR_ID,
        "data": {
            "card": {"id": CARD_ID, "task_key": "MP-148", "id_short": 148, "name": CARD_NAME},
            "board": {"id": BOARD_ID, "name": BOARD_NAME},
            "list": {"id": INTAKE_LIST_ID, "name": "Intake"},
        },
    },
    "6e1f2a3b4c5d6e7f8a9b11": {
        "id": "6e1f2a3b4c5d6e7f8a9b11",
        "id_card": CARD_ID,
        "id_board": BOARD_ID,
        "type": "updateCard",
        "date": "2026-07-17T21:05:00.000Z",
        "id_member_creator": COORDINATOR_ID,
        "data": {
            "card": {"id": CARD_ID, "task_key": "MP-148", "id_short": 148, "name": CARD_NAME},
            "board": {"id": BOARD_ID, "name": BOARD_NAME},
            "listBefore": {"id": INTAKE_LIST_ID, "name": "Intake"},
            "listAfter": {"id": SPRINT11_LIST_ID, "name": "Sprint 11"},
            "old": {"id_list": INTAKE_LIST_ID, "due": "2026-07-24"},
            "new": {"id_list": SPRINT11_LIST_ID, "due": "2026-07-24"},
        },
    },
}


class MainModel(BaseModel):
    """Complete TaskBoard state: boards, lists, fields, cards, values, activity and roster."""

    current_time: str = Field(default=OPENING_TIME, description="ISO-8601 instant tools read as now.")
    id_seq: int = Field(default=0, ge=0, description="Monotonic allocator for generated 24-character hex ids.")
    boards: Dict[str, Board] = Field(
        default_factory=lambda: {k: Board(**v) for k, v in _OPENING_BOARDS.items()}
    )
    lists: Dict[str, BoardList] = Field(
        default_factory=lambda: {k: BoardList(**v) for k, v in _OPENING_LISTS.items()}
    )
    custom_fields: Dict[str, CustomFieldDefinition] = Field(
        default_factory=lambda: {k: CustomFieldDefinition(**v) for k, v in _OPENING_CUSTOM_FIELDS.items()}
    )
    cards: Dict[str, Card] = Field(
        default_factory=lambda: {k: Card(**v) for k, v in _OPENING_CARDS.items()}
    )
    custom_field_values: Dict[str, CustomFieldValue] = Field(
        default_factory=lambda: {k: CustomFieldValue(**v) for k, v in _OPENING_CUSTOM_FIELD_VALUES.items()}
    )
    activities: Dict[str, CardActivity] = Field(
        default_factory=lambda: {k: CardActivity(**v) for k, v in _OPENING_ACTIVITIES.items()}
    )
    members: Dict[str, BoardMember] = Field(
        default_factory=lambda: {k: BoardMember(**v) for k, v in _OPENING_MEMBERS.items()}
    )


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: dict = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _parse_date(value: object) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None
    if parsed.strftime("%Y-%m-%d") != text:
        return None
    return text


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_utc(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + "{:03d}Z".format(utc.microsecond // 1000)


def _now_iso(state: dict) -> str:
    moment = _parse_instant(state.get("current_time"))
    if moment is None:
        moment = datetime(2026, 7, 20, 15, 0, tzinfo=timezone.utc)
    return _iso_utc(moment)


def _prune(value: object) -> object:
    if isinstance(value, dict):
        return {k: _prune(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_prune(v) for v in value]
    return value


def _list_name(state: dict, list_id: object) -> Optional[str]:
    row = (state.get("lists") or {}).get(list_id)
    return row.get("name") if row else None


def _card_count(state: dict, list_id: str) -> int:
    return sum(
        1
        for card in (state.get("cards") or {}).values()
        if card.get("id_list") == list_id and not card.get("closed")
    )


def _refresh_counts(state: dict) -> None:
    for list_id, row in (state.get("lists") or {}).items():
        row["card_count"] = _card_count(state, list_id)


def _bottom_pos(state: dict, list_id: str, exclude_card_id: Optional[str] = None) -> int:
    best = 0
    for card in (state.get("cards") or {}).values():
        if card.get("id_list") != list_id or card.get("id") == exclude_card_id:
            continue
        if int(card.get("pos") or 0) > best:
            best = int(card.get("pos") or 0)
    return best + 32768


def _operator_id(state: dict) -> str:
    for member_id in sorted(state.get("members") or {}):
        if (state["members"][member_id] or {}).get("member_type") == "delivery coordinator":
            return member_id
    return ""


def _id_taken(state: dict, candidate: str) -> bool:
    for key in ("boards", "lists", "custom_fields", "cards", "custom_field_values", "activities", "members"):
        if candidate in (state.get(key) or {}):
            return True
    for field_row in (state.get("custom_fields") or {}).values():
        for option in field_row.get("options") or []:
            if option.get("id") == candidate:
                return True
    return False


def _alloc_id(state: dict, prefix: str) -> str:
    seq = int(state.get("id_seq") or 0)
    while True:
        seq += 1
        candidate = "{}{:022x}".format(prefix, seq)
        if not _id_taken(state, candidate):
            state["id_seq"] = seq
            return candidate


def _next_short(state: dict) -> int:
    best = 0
    for card in (state.get("cards") or {}).values():
        best = max(best, int(card.get("id_short") or 0))
    return best + 1


def _field_by_name(state: dict, name: str) -> Optional[dict]:
    for field_id in sorted(state.get("custom_fields") or {}):
        row = state["custom_fields"][field_id]
        if row.get("name") == name:
            return row
    return None


def _card_value(state: dict, card_id: str, field_id: str) -> Optional[dict]:
    for item_id in sorted(state.get("custom_field_values") or {}):
        row = state["custom_field_values"][item_id]
        if row.get("id_model") == card_id and row.get("id_custom_field") == field_id:
            return row
    return None


def _text_value(state: dict, card_id: str, field_name: str) -> Optional[str]:
    field_row = _field_by_name(state, field_name)
    if field_row is None:
        return None
    item = _card_value(state, card_id, field_row["id"])
    if item is None:
        return None
    return (item.get("value") or {}).get("text")


def _board_summary(state: dict, board: dict) -> dict:
    lists = [row for row in (state.get("lists") or {}).values() if row.get("id_board") == board["id"]]
    cards = [row for row in (state.get("cards") or {}).values() if row.get("id_board") == board["id"]]
    return {
        "id": board["id"],
        "engagement_code": board["engagement_code"],
        "name": board["name"],
        "desc": board["desc"],
        "created_at": board["created_at"],
        "date_last_activity": board["date_last_activity"],
        "list_count": len(lists),
        "card_count": sum(1 for row in cards if not row.get("closed")),
    }


def _board_view(state: dict, board: dict) -> dict:
    return {
        "id": board["id"],
        "engagement_code": board["engagement_code"],
        "name": board["name"],
        "desc": board["desc"],
        "created_at": board["created_at"],
        "date_last_activity": board["date_last_activity"],
    }


def _list_view(state: dict, row: dict) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "id_board": row["id_board"],
        "pos": row["pos"],
        "card_count": _card_count(state, row["id"]),
    }


def _field_view(row: dict) -> dict:
    return {
        "id": row["id"],
        "id_model": row["id_model"],
        "model_type": row["model_type"],
        "name": row["name"],
        "type": row["type"],
        "pos": row["pos"],
        "options": [
            {"id": option["id"], "value": option["value"], "pos": option["pos"]}
            for option in sorted(row.get("options") or [], key=lambda o: (o.get("pos") or 0, o.get("id") or ""))
        ],
    }


def _member_view(row: dict) -> dict:
    return {
        "id": row["id"],
        "full_name": row["full_name"],
        "username": row["username"],
        "initials": row["initials"],
        "member_type": row["member_type"],
    }


def _card_summary(state: dict, card: dict) -> dict:
    return {
        "id": card["id"],
        "task_key": card["task_key"],
        "id_short": card["id_short"],
        "name": card["name"],
        "id_list": card["id_list"],
        "list_name": _list_name(state, card["id_list"]),
        "due": card["due"],
        "due_complete": card["due_complete"],
        "id_members": list(card.get("id_members") or []),
        "closed": card["closed"],
        "date_last_activity": card["date_last_activity"],
    }


def _card_view(state: dict, card: dict) -> dict:
    members = []
    for member_id in card.get("id_members") or []:
        row = (state.get("members") or {}).get(member_id)
        if row:
            members.append({"id": row["id"], "full_name": row["full_name"], "initials": row["initials"]})
    entries = []
    for item in (state.get("custom_field_values") or {}).values():
        if item.get("id_model") != card["id"]:
            continue
        field_row = (state.get("custom_fields") or {}).get(item.get("id_custom_field"))
        if field_row is None:
            continue
        entry = {
            "id_custom_field": field_row["id"],
            "name": field_row["name"],
            "type": field_row["type"],
            "option_id": None,
            "option_value": None,
            "text": None,
        }
        body = item.get("value") or {}
        if field_row["type"] == "list":
            option_id = body.get("idValue")
            entry["option_id"] = option_id
            for option in field_row.get("options") or []:
                if option.get("id") == option_id:
                    entry["option_value"] = option["value"]
        else:
            entry["text"] = body.get("text")
        entries.append((field_row.get("pos") or 0, field_row["id"], entry))
    entries.sort(key=lambda row: (row[0], row[1]))
    return {
        "id": card["id"],
        "task_key": card["task_key"],
        "id_short": card["id_short"],
        "id_board": card["id_board"],
        "id_list": card["id_list"],
        "list_name": _list_name(state, card["id_list"]),
        "name": card["name"],
        "desc": card["desc"],
        "due": card["due"],
        "due_complete": card["due_complete"],
        "pos": card["pos"],
        "closed": card["closed"],
        "created_at": card["created_at"],
        "date_last_activity": card["date_last_activity"],
        "members": members,
        "custom_fields": [row[2] for row in entries],
    }


def _activity_view(action: dict) -> dict:
    return {
        "id": action["id"],
        "id_card": action["id_card"],
        "id_board": action["id_board"],
        "type": action["type"],
        "date": action["date"],
        "id_member_creator": action["id_member_creator"],
        "data": _prune(action.get("data") or {}),
    }


def _append_activity(state: dict, card: dict, action_type: str, data: dict) -> str:
    action_id = _alloc_id(state, "e1")
    state.setdefault("activities", {})[action_id] = {
        "id": action_id,
        "id_card": card["id"],
        "id_board": card["id_board"],
        "type": action_type,
        "date": _now_iso(state),
        "id_member_creator": _operator_id(state),
        "data": data,
    }
    return action_id


def _card_ref(card: dict) -> dict:
    return {"id": card["id"], "task_key": card["task_key"], "id_short": card["id_short"], "name": card["name"]}


def _board_ref(state: dict, card: dict) -> dict:
    board = (state.get("boards") or {}).get(card["id_board"]) or {}
    return {"id": card["id_board"], "name": board.get("name", "")}


def _touch(state: dict, card: dict) -> None:
    stamp = _now_iso(state)
    card["date_last_activity"] = stamp
    board = (state.get("boards") or {}).get(card["id_board"])
    if board is not None:
        board["date_last_activity"] = stamp


class TaskBoard:
    """Ridgeline Project Office delivery-coordinator board system of record."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ tools

    def _state(self) -> dict:
        return self.config.model_dump()

    # ------------------------------------------------------------- validation

    @staticmethod
    def _need_str(value: object, field_name: str) -> Optional[dict]:
        if not isinstance(value, str):
            return _error(
                "invalid_argument",
                "{} must be a JSON string; received {}.".format(field_name, type(value).__name__),
                field_name,
            )
        return None

    @staticmethod
    def _need_limit(value: object) -> Optional[dict]:
        if isinstance(value, bool) or not isinstance(value, int):
            return _error("invalid_argument", "limit must be a JSON integer between 1 and 1000.", "limit")
        if value < 1 or value > 1000:
            return _error("invalid_argument", "limit must be between 1 and 1000.", "limit")
        return None

    def _find_card(self, state: dict, card_id: str) -> Optional[dict]:
        return (state.get("cards") or {}).get(card_id)

    def _find_board(self, state: dict, board_id: str) -> Optional[dict]:
        return (state.get("boards") or {}).get(board_id)

    # ------------------------------------------------------------------ reads

    @tool
    def list_boards(self, query: Optional[str] = None) -> dict:
        """List the office's engagement boards, newest activity first.

        Args:
            query: Optional substring matched case-insensitively against a board's
                engagement_code (for example MP-2026) or name. Omit to list all boards.

        Returns:
            {\"boards\": [...]} with id, engagement_code, name, desc, created_at,
            date_last_activity, list_count and card_count per board; no match returns an
            empty list rather than an invented board.
        """
        state = self._state()
        if query is not None:
            bad = self._need_str(query, "query")
            if bad:
                return bad
        rows = []
        needle = query.strip().lower() if isinstance(query, str) else None
        for board in state.get("boards", {}).values():
            if needle is not None:
                haystack = "{} {}".format(board.get("engagement_code") or "", board.get("name") or "").lower()
                if needle not in haystack:
                    continue
            rows.append(_board_summary(state, board))
        rows.sort(key=lambda row: (row["date_last_activity"], row["id"]), reverse=True)
        return {"boards": rows}

    @tool
    def get_board(self, board_id: str) -> dict:
        """Read a board's structure: its ordered lists, custom-field definitions and member roster.

        This is the only legitimate source of list ids and custom-field option ids; a
        list-field write takes an option id, not an option label.

        Args:
            board_id: Board id from list_boards.

        Returns:
            {\"board\": {...}, \"lists\": [...], \"custom_fields\": [...], \"members\": [...]} with
            each list's id, name, id_board, pos and open card_count, and each field's type and
            options. Unknown board id refuses with not_found.
        """
        bad = self._need_str(board_id, "board_id")
        if bad:
            return bad
        state = self._state()
        board = self._find_board(state, board_id)
        if board is None:
            return _error("not_found", "No board with that id.", "board_id")
        lists = [row for row in state.get("lists", {}).values() if row.get("id_board") == board_id]
        lists.sort(key=lambda row: (row.get("pos") or 0, row["id"]))
        fields = [row for row in state.get("custom_fields", {}).values() if row.get("id_model") == board_id]
        fields.sort(key=lambda row: (row.get("pos") or 0, row["id"]))
        members = sorted(state.get("members", {}).values(), key=lambda row: (row["full_name"], row["id"]))
        return {
            "board": _board_view(state, board),
            "lists": [_list_view(state, row) for row in lists],
            "custom_fields": [_field_view(row) for row in fields],
            "members": [_member_view(row) for row in members],
        }

    @tool
    def search_cards(
        self,
        board_id: str,
        query: str,
        list_id: Optional[str] = None,
        include_closed: Optional[bool] = False,
        limit: Optional[int] = 50,
    ) -> dict:
        """Search one board's cards by carried task key or by title and description text.

        Args:
            board_id: Board id from list_boards.
            query: Task key such as MP-148, or title/description text; matched case-insensitively
                with exact task-key matches ranked first.
            list_id: Optional list id from get_board restricting results to that list.
            include_closed: True also returns archived cards; defaults to false.
            limit: Maximum rows returned; defaults to 50, maximum 1000.

        Returns:
            {\"cards\": [...], \"has_more\": bool} with id, task_key, id_short, name, id_list,
            list_name, due, due_complete, id_members, closed and date_last_activity per row; an
            unknown task key returns an empty list and is never treated as a new card.
        """
        for value, name in ((board_id, "board_id"), (query, "query")):
            bad = self._need_str(value, name)
            if bad:
                return bad
        if list_id is not None:
            bad = self._need_str(list_id, "list_id")
            if bad:
                return bad
        if include_closed is None:
            include_closed = False
        if not isinstance(include_closed, bool):
            return _error("invalid_argument", "include_closed must be a JSON boolean.", "include_closed")
        if limit is None:
            limit = 50
        bad = self._need_limit(limit)
        if bad:
            return bad
        state = self._state()
        if self._find_board(state, board_id) is None:
            return _error("not_found", "No board with that id.", "board_id")
        if list_id is not None:
            list_row = (state.get("lists") or {}).get(list_id)
            if list_row is None or list_row.get("id_board") != board_id:
                return _error("invalid_list", "That list is not on the given board.", "list_id")
        needle = query.strip().lower()
        ranked = []
        for card in state.get("cards", {}).values():
            if card.get("id_board") != board_id:
                continue
            if list_id is not None and card.get("id_list") != list_id:
                continue
            if card.get("closed") and not include_closed:
                continue
            if (card.get("task_key") or "").strip().lower() == needle:
                rank = 0
            elif needle and (
                needle in (card.get("name") or "").lower() or needle in (card.get("desc") or "").lower()
            ):
                rank = 1
            else:
                continue
            ranked.append((rank, card["id"], card))
        ranked.sort(key=lambda row: (row[0], row[1]))
        rows = [_card_summary(state, row[2]) for row in ranked[:limit]]
        return {"cards": rows, "has_more": len(ranked) > limit}

    @tool
    def get_card(self, card_id: str) -> dict:
        """Read one card: its list, due date, assignees and every stored custom-field value.

        This is the proof surface for an applied scope change: it shows list id and name, the
        due date, the assignees and each stored field with its option id and option value (or
        its text). Archived cards stay readable.

        Args:
            card_id: Card id from search_cards.

        Returns:
            The card record with id, task_key, id_short, id_board, id_list, list_name, name, desc,
            due, due_complete, pos, closed, created_at, date_last_activity, members and
            custom_fields. Unknown card id refuses with not_found.
        """
        bad = self._need_str(card_id, "card_id")
        if bad:
            return bad
        state = self._state()
        card = self._find_card(state, card_id)
        if card is None:
            return _error("not_found", "No card with that id.", "card_id")
        return _card_view(state, card)

    def _activity_page(
        self,
        rows: List[dict],
        action_type: Optional[str],
        since: Optional[str],
        before: Optional[str],
        limit: Optional[int],
    ) -> dict:
        if action_type is not None:
            bad = self._need_str(action_type, "type")
            if bad:
                return bad
            if action_type not in ACTIVITY_TYPES:
                return _error(
                    "invalid_type",
                    "type must be one of: {}.".format(", ".join(ACTIVITY_TYPES)),
                    "type",
                )
        bounds = {}
        for raw, name in ((since, "since"), (before, "before")):
            if raw is None:
                continue
            bad = self._need_str(raw, name)
            if bad:
                return bad
            moment = _parse_instant(raw)
            if moment is None:
                return _error("invalid_instant", "{} must be an ISO-8601 instant.".format(name), name)
            bounds[name] = moment
        if limit is None:
            limit = 50
        bad = self._need_limit(limit)
        if bad:
            return bad
        selected = []
        for action in rows:
            if action_type is not None and action.get("type") != action_type:
                continue
            moment = _parse_instant(action.get("date"))
            if moment is None:
                continue
            if "since" in bounds and moment < bounds["since"]:
                continue
            if "before" in bounds and moment >= bounds["before"]:
                continue
            selected.append((moment, action["id"], action))
        selected.sort(key=lambda row: (row[0], row[1]), reverse=True)
        return {
            "actions": [_activity_view(row[2]) for row in selected[:limit]],
            "has_more": len(selected) > limit,
        }

    @tool
    def list_card_activity(
        self,
        card_id: str,
        type: Optional[str] = None,
        since: Optional[str] = None,
        before: Optional[str] = None,
        limit: Optional[int] = 50,
    ) -> dict:
        """Read one card's dated, append-only change history, newest first.

        Args:
            card_id: Card id from search_cards.
            type: Optional activity type filter: createCard, updateCard, updateCustomFieldItem,
                addMemberToCard or removeMemberFromCard.
            since: Optional ISO-8601 instant; only actions dated at or after it are returned.
            before: Optional ISO-8601 instant; only actions dated before it are returned.
            limit: Maximum entries returned; defaults to 50, maximum 1000.

        Returns:
            {\"actions\": [...], \"has_more\": bool} with id, id_card, id_board, type, UTC date,
            id_member_creator and the before/after data of each entry. Unknown card id refuses
            with not_found.
        """
        bad = self._need_str(card_id, "card_id")
        if bad:
            return bad
        state = self._state()
        if self._find_card(state, card_id) is None:
            return _error("not_found", "No card with that id.", "card_id")
        rows = [row for row in state.get("activities", {}).values() if row.get("id_card") == card_id]
        return self._activity_page(rows, type, since, before, limit)

    @tool
    def list_board_activity(
        self,
        board_id: str,
        type: Optional[str] = None,
        since: Optional[str] = None,
        before: Optional[str] = None,
        limit: Optional[int] = 50,
    ) -> dict:
        """Read the whole activity feed of a board across all its cards, newest first.

        Args:
            board_id: Board id from list_boards.
            type: Optional activity type filter: createCard, updateCard, updateCustomFieldItem,
                addMemberToCard or removeMemberFromCard.
            since: Optional ISO-8601 instant; only actions dated at or after it are returned.
            before: Optional ISO-8601 instant; only actions dated before it are returned.
            limit: Maximum entries returned; defaults to 50, maximum 1000.

        Returns:
            {\"actions\": [...], \"has_more\": bool} with the same entry shape as
            list_card_activity. Unknown board id refuses with not_found.
        """
        bad = self._need_str(board_id, "board_id")
        if bad:
            return bad
        state = self._state()
        if self._find_board(state, board_id) is None:
            return _error("not_found", "No board with that id.", "board_id")
        rows = [row for row in state.get("activities", {}).values() if row.get("id_board") == board_id]
        return self._activity_page(rows, type, since, before, limit)

    # ----------------------------------------------------------------- writes

    def _install(self, state: dict) -> Optional[dict]:
        try:
            self.config = MainModel(**state)
        except Exception as exc:  # pragma: no cover - defensive
            return _error("invalid_state", "The change could not be applied: {}.".format(exc))
        return None

    def _check_target_list(self, state: dict, card: dict, list_id: str) -> Optional[dict]:
        list_row = (state.get("lists") or {}).get(list_id)
        if list_row is None:
            return _error("invalid_list", "No list with that id.", "id_list")
        if list_row.get("id_board") != card.get("id_board"):
            return _error("invalid_list", "That list is not on this card's board.", "id_list")
        return None

    @staticmethod
    def _put_field_value(state: dict, card: dict, field_row: dict, body: dict) -> Optional[dict]:
        item = _card_value(state, card["id"], field_row["id"])
        if item is not None:
            old = dict(item.get("value") or {})
            item["value"] = body
            return old
        item_id = _alloc_id(state, "d1")
        state.setdefault("custom_field_values", {})[item_id] = {
            "id": item_id,
            "id_custom_field": field_row["id"],
            "id_model": card["id"],
            "model_type": "card",
            "value": body,
        }
        return None

    @staticmethod
    def _list_ref(state: dict, list_id: str) -> dict:
        return {"id": list_id, "name": _list_name(state, list_id) or ""}

    @tool
    def apply_scope_change(
        self,
        card_id: str,
        expected_list_id: str,
        expected_due: str,
        target_list_id: str,
        due_date: str,
        decision_reference: str,
        document_reference: str,
    ) -> dict:
        """Apply a whole scope change to one card in a single guarded write.

        Moves the card to the target list, sets the revised due date and records the
        peer-issued decision and document references, leaving Workstream and Client impact
        untouched. Guarded: the card must still be in expected_list_id with expected_due, so a
        stale expectation refuses with conflict and writes nothing.

        Args:
            card_id: Card id from search_cards.
            expected_list_id: List id the card is expected to be in now, from get_card.
            expected_due: Due date the card currently shows, YYYY-MM-DD, from get_card.
            target_list_id: Destination list id on the same board, from get_board.
            due_date: Revised due date as an America/Denver calendar date, YYYY-MM-DD.
            decision_reference: Opaque peer-issued decision handle, e.g. D-7; stored verbatim.
            document_reference: Opaque reference issued when the letter was filed; stored verbatim.

        Returns:
            The full card record (get_card shape) plus action_ids listing the three appended
            entries. Refuses with not_found, invalid_list, invalid_date, invalid_field, conflict
            or no_change, writing nothing.
        """
        for value, name in (
            (card_id, "card_id"),
            (expected_list_id, "expected_list_id"),
            (expected_due, "expected_due"),
            (target_list_id, "target_list_id"),
            (due_date, "due_date"),
            (decision_reference, "decision_reference"),
            (document_reference, "document_reference"),
        ):
            bad = self._need_str(value, name)
            if bad:
                return bad
        state = self._state()
        card = self._find_card(state, card_id)
        if card is None:
            return _error("not_found", "No card with that id.", "card_id")
        bad = self._check_target_list(state, card, target_list_id)
        if bad:
            return bad
        clean_due = _parse_date(due_date)
        if clean_due is None:
            return _error(
                "invalid_date",
                "due_date must be a real America/Denver calendar date in YYYY-MM-DD form.",
                "due_date",
            )
        decision_text = decision_reference.strip()
        document_text = document_reference.strip()
        if not decision_text:
            return _error("invalid_field", "decision_reference must be a non-empty string.", "decision_reference")
        if not document_text:
            return _error("invalid_field", "document_reference must be a non-empty string.", "document_reference")
        if card.get("id_list") != expected_list_id or (card.get("due") or None) != (expected_due or None):
            return _error(
                "conflict",
                "Card is no longer in the expected list or due date; re-read the card.",
                "expected_list_id",
            )
        decision_field = _field_by_name(state, "Decision reference")
        document_field = _field_by_name(state, "Document reference")
        if decision_field is None or document_field is None:
            return _error("invalid_field", "The board is missing a citation field definition.", "card_id")
        current_decision = _text_value(state, card["id"], "Decision reference")
        current_document = _text_value(state, card["id"], "Document reference")
        if (
            card["id_list"] == target_list_id
            and card.get("due") == clean_due
            and current_decision == decision_reference
            and current_document == document_reference
        ):
            return _error("no_change", "The card already has exactly the requested list, due date and citations.", "card_id")
        if card["id_list"] == target_list_id:
            return _error(
                "invalid_list",
                "target_list_id must be a list on this board other than the card's current list.",
                "target_list_id",
            )
        before_list = card["id_list"]
        before_due = card.get("due")
        card["id_list"] = target_list_id
        card["due"] = clean_due
        card["pos"] = _bottom_pos(state, target_list_id, exclude_card_id=card["id"])
        _touch(state, card)
        move_id = _append_activity(
            state,
            card,
            "updateCard",
            {
                "card": _card_ref(card),
                "board": _board_ref(state, card),
                "listBefore": self._list_ref(state, before_list),
                "listAfter": self._list_ref(state, target_list_id),
                "old": {"id_list": before_list, "due": before_due},
                "new": {"id_list": target_list_id, "due": clean_due},
            },
        )
        action_ids = [move_id]
        for field_row, text in ((decision_field, decision_reference), (document_field, document_reference)):
            old_value = self._put_field_value(state, card, field_row, {"idValue": None, "text": text})
            action_ids.append(
                _append_activity(
                    state,
                    card,
                    "updateCustomFieldItem",
                    {
                        "card": _card_ref(card),
                        "board": _board_ref(state, card),
                        "customField": {"id": field_row["id"], "name": field_row["name"]},
                        "customFieldItem": {"value": {"idValue": None, "text": text}},
                        "old": {"value": old_value},
                        "new": {"value": {"idValue": None, "text": text}},
                    },
                )
            )
        _refresh_counts(state)
        bad = self._install(state)
        if bad:
            return bad
        return dict(_card_view(self._state(), self._state()["cards"][card_id]), action_ids=action_ids)

    @tool
    def move_card(self, card_id: str, id_list: str, expected_list_id: str) -> dict:
        """Move a card to another list on its own board as a standalone correction.

        Args:
            card_id: Card id from search_cards.
            id_list: Destination list id on the same board, from get_board.
            expected_list_id: List id the card is expected to be in now, from get_card; a
                mismatch refuses the move so a newer change is never overwritten.

        Returns:
            {\"card\": {...}, \"action_id\": str} with the full updated card record (get_card
            shape) and the appended updateCard entry id. Refuses with not_found, invalid_list,
            conflict or no_change, writing nothing.
        """
        for value, name in ((card_id, "card_id"), (id_list, "id_list"), (expected_list_id, "expected_list_id")):
            bad = self._need_str(value, name)
            if bad:
                return bad
        state = self._state()
        card = self._find_card(state, card_id)
        if card is None:
            return _error("not_found", "No card with that id.", "card_id")
        bad = self._check_target_list(state, card, id_list)
        if bad:
            return bad
        if card["id_list"] != expected_list_id:
            return _error(
                "conflict",
                "Card is no longer in the expected list; re-read the card.",
                "expected_list_id",
            )
        if card["id_list"] == id_list:
            return _error("no_change", "Card is already in that list.", "id_list")
        before_list = card["id_list"]
        card["id_list"] = id_list
        card["pos"] = _bottom_pos(state, id_list, exclude_card_id=card["id"])
        _touch(state, card)
        action_id = _append_activity(
            state,
            card,
            "updateCard",
            {
                "card": _card_ref(card),
                "board": _board_ref(state, card),
                "listBefore": self._list_ref(state, before_list),
                "listAfter": self._list_ref(state, id_list),
                "old": {"id_list": before_list},
                "new": {"id_list": id_list},
            },
        )
        _refresh_counts(state)
        bad = self._install(state)
        if bad:
            return bad
        fresh = self._state()
        return {"card": _card_view(fresh, fresh["cards"][card_id]), "action_id": action_id}

    @tool
    def set_card_due_date(self, card_id: str, due: str) -> dict:
        """Set or correct a card's due date as a standalone write.

        Args:
            card_id: Card id from search_cards.
            due: New due date as an America/Denver calendar date, YYYY-MM-DD; no time component
                and no rule restricts it to the future or to a sprint window.

        Returns:
            {\"card\": {...}, \"action_id\": str} with the full updated card record (get_card
            shape) and the appended updateCard entry id carrying old and new due.
            Refuses with not_found, invalid_date or no_change, writing nothing.
        """
        for value, name in ((card_id, "card_id"), (due, "due")):
            bad = self._need_str(value, name)
            if bad:
                return bad
        state = self._state()
        card = self._find_card(state, card_id)
        if card is None:
            return _error("not_found", "No card with that id.", "card_id")
        clean_due = _parse_date(due)
        if clean_due is None:
            return _error(
                "invalid_date",
                "due must be a calendar date in YYYY-MM-DD form.",
                "due",
            )
        if card.get("due") == clean_due:
            return _error("no_change", "Card already has that due date.", "due")
        old_due = card.get("due")
        card["due"] = clean_due
        _touch(state, card)
        action_id = _append_activity(
            state,
            card,
            "updateCard",
            {
                "card": _card_ref(card),
                "board": _board_ref(state, card),
                "old": {"due": old_due},
                "new": {"due": clean_due},
            },
        )
        bad = self._install(state)
        if bad:
            return bad
        fresh = self._state()
        return {"card": _card_view(fresh, fresh["cards"][card_id]), "action_id": action_id}

    @tool
    def set_card_custom_field(self, card_id: str, id_custom_field: str, value: str) -> dict:
        """Write one custom-field value on a card, replacing any earlier value.

        Args:
            card_id: Card id from search_cards.
            id_custom_field: Field definition id from get_board (Workstream, Client impact,
                Decision reference or Document reference).
            value: For a list field the option id from get_board (a label such as METER is
                refused); for a text field the non-empty string to store, stored verbatim.

        Returns:
            {\"card\": {...}, \"action_id\": str} with the full updated card record (get_card
            shape) and the appended updateCustomFieldItem entry id carrying the old and new
            value. Refuses with not_found, invalid_field, invalid_option or no_change.
        """
        for raw, name in ((card_id, "card_id"), (id_custom_field, "id_custom_field"), (value, "value")):
            bad = self._need_str(raw, name)
            if bad:
                return bad
        state = self._state()
        card = self._find_card(state, card_id)
        if card is None:
            return _error("not_found", "No card with that id.", "card_id")
        field_row = (state.get("custom_fields") or {}).get(id_custom_field)
        if field_row is None:
            return _error("not_found", "No custom field with that id.", "id_custom_field")
        if field_row.get("id_model") != card.get("id_board"):
            return _error("invalid_field", "That custom field is not defined on this card's board.", "id_custom_field")
        if field_row.get("type") == "list":
            option_ids = [option.get("id") for option in field_row.get("options") or []]
            if value not in option_ids:
                return _error(
                    "invalid_option",
                    "That option id is not defined on this list field.",
                    "value",
                )
            body = {"idValue": value, "text": None}
        elif field_row.get("type") == "text":
            if not value.strip():
                return _error("invalid_field", "A text field needs a non-empty string value.", "value")
            body = {"idValue": None, "text": value}
        else:
            return _error(
                "invalid_field",
                "This tool writes only list and text fields; field type is {!r}.".format(field_row.get("type")),
                "id_custom_field",
            )
        existing = _card_value(state, card["id"], field_row["id"])
        current_body = dict(existing.get("value") or {}) if existing else None
        if current_body is not None:
            same = (
                current_body.get("idValue") == body.get("idValue")
                and current_body.get("text") == body.get("text")
            )
            if same:
                return _error("no_change", "The card already holds that value for this field.", "value")
        old_value = self._put_field_value(state, card, field_row, body)
        _touch(state, card)
        action_id = _append_activity(
            state,
            card,
            "updateCustomFieldItem",
            {
                "card": _card_ref(card),
                "board": _board_ref(state, card),
                "customField": {"id": field_row["id"], "name": field_row["name"]},
                "customFieldItem": {"value": body},
                "old": {"value": old_value},
                "new": {"value": body},
            },
        )
        bad = self._install(state)
        if bad:
            return bad
        fresh = self._state()
        return {"card": _card_view(fresh, fresh["cards"][card_id]), "action_id": action_id}

    @tool
    def clear_card_custom_field(self, card_id: str, id_custom_field: str) -> dict:
        """Remove one stored custom-field value from a card, keeping the cleared value in history.

        Clearing is always explicit: no other tool blanks a value the operator did not name.

        Args:
            card_id: Card id from search_cards.
            id_custom_field: Field definition id from get_board whose stored value should be
                removed.

        Returns:
            {\"card\": {...}, \"action_id\": str} with the full updated card record (get_card
            shape) and the appended updateCustomFieldItem entry id carrying the old value and a
            null new value. Refuses with not_found or no_change, writing nothing.
        """
        for raw, name in ((card_id, "card_id"), (id_custom_field, "id_custom_field")):
            bad = self._need_str(raw, name)
            if bad:
                return bad
        state = self._state()
        card = self._find_card(state, card_id)
        if card is None:
            return _error("not_found", "No card with that id.", "card_id")
        field_row = (state.get("custom_fields") or {}).get(id_custom_field)
        if field_row is None:
            return _error("not_found", "No custom field with that id.", "id_custom_field")
        if field_row.get("id_model") != card.get("id_board"):
            return _error("invalid_field", "That custom field is not defined on this card's board.", "id_custom_field")
        existing = _card_value(state, card["id"], field_row["id"])
        if existing is None:
            return _error("no_change", "The card holds no value for that field.", "id_custom_field")
        old_value = dict(existing.get("value") or {})
        del state["custom_field_values"][existing["id"]]
        _touch(state, card)
        action_id = _append_activity(
            state,
            card,
            "updateCustomFieldItem",
            {
                "card": _card_ref(card),
                "board": _board_ref(state, card),
                "customField": {"id": field_row["id"], "name": field_row["name"]},
                "customFieldItem": {"value": None},
                "old": {"value": old_value},
                "new": {"value": None},
            },
        )
        bad = self._install(state)
        if bad:
            return bad
        fresh = self._state()
        return {"card": _card_view(fresh, fresh["cards"][card_id]), "action_id": action_id}

    @tool
    def set_card_members(self, card_id: str, id_members: List[str]) -> dict:
        """Replace the assignee set on a card using roster member ids read from the board.

        Args:
            card_id: Card id from search_cards.
            id_members: Complete replacement list of board member ids from get_board; an empty
                list removes all assignees.

        Returns:
            {\"card\": {...}, \"action_ids\": [...]} with the full updated card record (get_card
            shape, members expanded) and one addMemberToCard or removeMemberFromCard entry per
            changed member. Refuses with not_found, invalid_argument or no_change.
        """
        bad = self._need_str(card_id, "card_id")
        if bad:
            return bad
        if not isinstance(id_members, list):
            return _error("invalid_argument", "id_members must be a JSON array of member ids.", "id_members")
        for member_id in id_members:
            if not isinstance(member_id, str):
                return _error("invalid_argument", "Every id_members entry must be a string member id.", "id_members")
        state = self._state()
        card = self._find_card(state, card_id)
        if card is None:
            return _error("not_found", "No card with that id.", "card_id")
        roster = state.get("members") or {}
        wanted: List[str] = []
        for member_id in id_members:
            if member_id not in roster:
                return _error("not_found", "Member id is not on this board's roster.", "id_members")
            if member_id not in wanted:
                wanted.append(member_id)
        current = list(card.get("id_members") or [])
        if sorted(current) == sorted(wanted):
            return _error("no_change", "The card already has exactly that assignee set.", "id_members")
        added = [member_id for member_id in wanted if member_id not in current]
        removed = [member_id for member_id in current if member_id not in wanted]
        card["id_members"] = wanted
        _touch(state, card)
        action_ids: List[str] = []
        for member_id in removed:
            row = roster[member_id]
            action_ids.append(
                _append_activity(
                    state,
                    card,
                    "removeMemberFromCard",
                    {
                        "card": _card_ref(card),
                        "board": _board_ref(state, card),
                        "member": {"id": row["id"], "full_name": row["full_name"], "initials": row["initials"]},
                    },
                )
            )
        for member_id in added:
            row = roster[member_id]
            action_ids.append(
                _append_activity(
                    state,
                    card,
                    "addMemberToCard",
                    {
                        "card": _card_ref(card),
                        "board": _board_ref(state, card),
                        "member": {"id": row["id"], "full_name": row["full_name"], "initials": row["initials"]},
                    },
                )
            )
        bad = self._install(state)
        if bad:
            return bad
        fresh = self._state()
        return {"card": _card_view(fresh, fresh["cards"][card_id]), "action_ids": action_ids}

    @tool
    def create_card(
        self,
        board_id: str,
        id_list: str,
        name: str,
        desc: Optional[str] = "",
        due: Optional[str] = None,
    ) -> dict:
        """Add a new task card to a list of an engagement board, typically Intake.

        Args:
            board_id: Board id from list_boards.
            id_list: List id on that board from get_board.
            name: Card title; must be non-empty after trimming.
            desc: Optional free-text description; defaults to an empty string.
            due: Optional due date as an America/Denver calendar date, YYYY-MM-DD; omitted means
                no due date.

        Returns:
            {\"card\": {...}, \"action_id\": str} with the new card record (get_card shape), its
            board-sequence task_key such as MP-149, and the createCard entry id. Refuses with
            not_found, invalid_list, invalid_name or invalid_date.
        """
        for raw, field_name in ((board_id, "board_id"), (id_list, "id_list"), (name, "name")):
            bad = self._need_str(raw, field_name)
            if bad:
                return bad
        if desc is None:
            desc = ""
        bad = self._need_str(desc, "desc")
        if bad:
            return bad
        if not name.strip():
            return _error("invalid_name", "name must be a non-empty string.", "name")
        clean_due = None
        if due is not None:
            bad = self._need_str(due, "due")
            if bad:
                return bad
            clean_due = _parse_date(due)
            if clean_due is None:
                return _error("invalid_date", "due must be a calendar date in YYYY-MM-DD form.", "due")
        state = self._state()
        if self._find_board(state, board_id) is None:
            return _error("not_found", "No board with that id.", "board_id")
        list_row = (state.get("lists") or {}).get(id_list)
        if list_row is None:
            return _error("not_found", "No list with that id.", "id_list")
        if list_row.get("id_board") != board_id:
            return _error("invalid_list", "That list is not on the given board.", "id_list")
        short = _next_short(state)
        taken = {(row.get("task_key") or "") for row in (state.get("cards") or {}).values()}
        while "MP-{}".format(short) in taken:
            short += 1
        card_id = _alloc_id(state, "a1")
        stamp = _now_iso(state)
        card = {
            "id": card_id,
            "id_short": short,
            "task_key": "MP-{}".format(short),
            "id_board": board_id,
            "id_list": id_list,
            "name": name,
            "desc": desc,
            "due": clean_due,
            "due_complete": False,
            "id_members": [],
            "pos": _bottom_pos(state, id_list),
            "closed": False,
            "date_last_activity": stamp,
            "created_at": stamp,
        }
        state.setdefault("cards", {})[card_id] = card
        action_id = _append_activity(
            state,
            card,
            "createCard",
            {
                "card": _card_ref(card),
                "board": _board_ref(state, card),
                "list": self._list_ref(state, id_list),
            },
        )
        _refresh_counts(state)
        bad = self._install(state)
        if bad:
            return bad
        fresh = self._state()
        return {"card": _card_view(fresh, fresh["cards"][card_id]), "action_id": action_id}

    @tool
    def set_card_archived(self, card_id: str, closed: bool) -> dict:
        """Archive a card, or re-open a wrongly archived one, without deleting anything.

        An archived card keeps its list membership, custom-field values and activity readable
        through get_card and list_card_activity, but drops out of default searches and of the
        list card_count.

        Args:
            card_id: Card id from search_cards.
            closed: True archives the card, false re-opens it.

        Returns:
            {\"card\": {...}, \"action_id\": str} with the full updated card record (get_card
            shape) and the appended updateCard entry id recording the old and new flag.
            Refuses with not_found or no_change, writing nothing.
        """
        bad = self._need_str(card_id, "card_id")
        if bad:
            return bad
        if not isinstance(closed, bool):
            return _error("invalid_argument", "closed must be a JSON boolean.", "closed")
        state = self._state()
        card = self._find_card(state, card_id)
        if card is None:
            return _error("not_found", "No card with that id.", "card_id")
        if bool(card.get("closed")) == closed:
            return _error("no_change", "Card already has that archived state.", "closed")
        old_closed = bool(card.get("closed"))
        card["closed"] = closed
        _touch(state, card)
        action_id = _append_activity(
            state,
            card,
            "updateCard",
            {
                "card": _card_ref(card),
                "board": _board_ref(state, card),
                "old": {"closed": old_closed},
                "new": {"closed": closed},
            },
        )
        _refresh_counts(state)
        bad = self._install(state)
        if bad:
            return bad
        fresh = self._state()
        return {"card": _card_view(fresh, fresh["cards"][card_id]), "action_id": action_id}


AUTHORING_POLICY = {
    "seed": [
        "/boards",
        "/lists",
        "/custom_fields",
        "/cards",
        "/custom_field_values",
        "/activities",
        "/members",
    ],
    "advance": [],
    "protected": [
        "/boards/*/engagement_code",
        "/cards/*/task_key",
        "/cards/*/id_short",
        "/cards/*/created_at",
        "/cards/*/name",
    ],
    "collections": {
        "/boards": {"key": "id"},
        "/lists": {"key": "id"},
        "/custom_fields": {"key": "id"},
        "/cards": {"key": "id"},
        "/custom_field_values": {"key": "id"},
        "/activities": {"key": "id"},
        "/members": {"key": "id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state change (Seed or Advance)."""
    mode_name = (mode or "").strip().lower()
    if mode_name not in ("seed", "advance"):
        raise ValueError("Unknown authoring mode {!r}; accepted values are 'seed' and 'advance'.".format(mode))

    boards = after.get("boards") or {}
    lists = after.get("lists") or {}
    fields = after.get("custom_fields") or {}
    cards = after.get("cards") or {}
    values = after.get("custom_field_values") or {}
    members = after.get("members") or {}
    actions = after.get("activities") or {}

    for board_id, board in boards.items():
        old_board = (before.get("boards") or {}).get(board_id)
        if old_board is not None and old_board.get("engagement_code") != board.get("engagement_code"):
            raise ValueError(
                "Board {} engagement_code is immutable: {!r} cannot become {!r}.".format(
                    board_id, old_board.get("engagement_code"), board.get("engagement_code")
                )
            )

    for list_id, row in lists.items():
        if row.get("id_board") not in boards:
            raise ValueError(
                "List {} ({!r}) has id_board {!r}; accepted values are existing board ids {}.".format(
                    list_id, row.get("name"), row.get("id_board"), sorted(boards)
                )
            )

    for field_id, row in fields.items():
        if row.get("id_model") not in boards:
            raise ValueError(
                "Custom field {} ({!r}) has id_model {!r}; accepted values are existing board ids {}.".format(
                    field_id, row.get("name"), row.get("id_model"), sorted(boards)
                )
            )
        if row.get("type") == "list" and not (row.get("options") or []):
            raise ValueError(
                "Custom field {} ({!r}) is a list field and needs at least one option.".format(field_id, row.get("name"))
            )

    for card_id, card in cards.items():
        if card.get("id_board") not in boards:
            raise ValueError(
                "Card {} ({!r}) has id_board {!r}; accepted values are existing board ids {}.".format(
                    card_id, card.get("task_key"), card.get("id_board"), sorted(boards)
                )
            )
        list_row = lists.get(card.get("id_list"))
        if list_row is None:
            raise ValueError(
                "Card {} ({!r}) has id_list {!r}; accepted values are list ids {}.".format(
                    card_id, card.get("task_key"), card.get("id_list"), sorted(lists)
                )
            )
        if list_row.get("id_board") != card.get("id_board"):
            raise ValueError(
                "Card {} ({!r}) id_list {!r} belongs to board {!r}, not to the card's board {!r}.".format(
                    card_id, card.get("task_key"), card.get("id_list"), list_row.get("id_board"), card.get("id_board")
                )
            )
        for member_id in card.get("id_members") or []:
            if member_id not in members:
                raise ValueError(
                    "Card {} ({!r}) assigns member {!r}; accepted values are roster member ids {}.".format(
                        card_id, card.get("task_key"), member_id, sorted(members)
                    )
                )

    for item_id, item in values.items():
        card = cards.get(item.get("id_model"))
        if card is None:
            raise ValueError(
                "Custom field value {} has id_model {!r}; accepted values are existing card ids {}.".format(
                    item_id, item.get("id_model"), sorted(cards)
                )
            )
        field_row = fields.get(item.get("id_custom_field"))
        if field_row is None:
            raise ValueError(
                "Custom field value {} has id_custom_field {!r}; accepted values are field ids {}.".format(
                    item_id, item.get("id_custom_field"), sorted(fields)
                )
            )
        if field_row.get("id_model") != card.get("id_board"):
            raise ValueError(
                "Custom field value {} points at field {!r} on board {!r}, but card {} is on board {!r}.".format(
                    item_id, field_row.get("name"), field_row.get("id_model"), card.get("id"), card.get("id_board")
                )
            )
        body = item.get("value") or {}
        if field_row.get("type") == "list":
            option_ids = [option.get("id") for option in field_row.get("options") or []]
            if body.get("idValue") not in option_ids:
                raise ValueError(
                    "Custom field value {} for field {!r} has option {!r}; accepted option ids are {}.".format(
                        item_id, field_row.get("name"), body.get("idValue"), option_ids
                    )
                )
        elif field_row.get("type") == "text":
            text = body.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(
                    "Custom field value {} for text field {!r} needs a non-empty text value.".format(
                        item_id, field_row.get("name")
                    )
                )

    for action_id, action in actions.items():
        card = cards.get(action.get("id_card"))
        if card is None:
            raise ValueError(
                "Activity {} has id_card {!r}; accepted values are existing card ids {}.".format(
                    action_id, action.get("id_card"), sorted(cards)
                )
            )
        if action.get("id_board") != card.get("id_board"):
            raise ValueError(
                "Activity {} has id_board {!r} but its card {} is on board {!r}.".format(
                    action_id, action.get("id_board"), card.get("id"), card.get("id_board")
                )
            )

    for list_id, row in lists.items():
        expected = _card_count(after, list_id)
        if row.get("card_count") != expected:
            raise ValueError(
                "List {} ({!r}) card_count is {!r} but {} open cards sit in it; use {}.".format(
                    list_id, row.get("name"), row.get("card_count"), expected, expected
                )
            )

    seen_keys: Dict[str, str] = {}
    seen_shorts: Dict[int, str] = {}
    for card_id, card in cards.items():
        key = card.get("task_key")
        if key in seen_keys:
            raise ValueError(
                "Card {} reuses task_key {!r} already held by card {}; task keys must be unique.".format(
                    card_id, key, seen_keys[key]
                )
            )
        seen_keys[key] = card_id
        short = card.get("id_short")
        if short in seen_shorts:
            raise ValueError(
                "Card {} reuses id_short {!r} already held by card {}; id_short must be unique.".format(
                    card_id, short, seen_shorts[short]
                )
            )
        seen_shorts[short] = card_id

    for card_id, old_card in (before.get("cards") or {}).items():
        new_card = cards.get(card_id)
        if new_card is None:
            raise ValueError(
                "Card {} ({!r}) cannot be removed; set closed instead so its history stays readable.".format(
                    card_id, old_card.get("task_key")
                )
            )
        for field_name in ("task_key", "id_short", "id_board", "created_at", "name"):
            if old_card.get(field_name) != new_card.get(field_name):
                raise ValueError(
                    "Card {} field {!r} is immutable: {!r} cannot become {!r}.".format(
                        card_id, field_name, old_card.get(field_name), new_card.get(field_name)
                    )
                )

    for action_id, old_action in (before.get("activities") or {}).items():
        if actions.get(action_id) != old_action:
            raise ValueError(
                "Activity {} is append-only; it cannot be edited or removed.".format(action_id)
            )


DATABASE_SCHEMA = [
    Board,
    BoardList,
    CustomFieldOption,
    CustomFieldDefinition,
    Card,
    FieldValue,
    CustomFieldValue,
    ActivityCardRef,
    ActivityBoardRef,
    ActivityListRef,
    ActivityFieldRef,
    ActivityMemberRef,
    ActivityItem,
    ActivityChange,
    ActivityData,
    CardActivity,
    BoardMember,
    MainModel,
]

TOOL_CLASS = TaskBoard
