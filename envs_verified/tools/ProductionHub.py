"""ProductionHub — showrunner/post-producer continuity, memory, dispatch and bulletin hub.

Pacific Frame Studios' showrunner and post-producer console for PROD-2026-NOCTURNE
(Nocturne Harbor).  One signed-in operator records continuity entities and relations,
consolidates a bounded 4,096-code-point production memory, pages department heads, runs
dailies threads and publishes or supersedes versioned Day 19 call-sheet bulletins without
erasing prior versions.  The hub records and echoes peer-issued opaque references; it
never derives rest hours, loudness compliance, cue durations, territory scope or render
status.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Shared facts and closed catalogues
# --------------------------------------------------------------------------------------

SHOW_ID = "PROD-2026-NOCTURNE"
INITIAL_TIME = "2026-08-10T16:00:00+00:00"
LOCAL_UTC_OFFSET_HOURS = -7  # America/Los_Angeles PDT in August 2026
LOCAL_TIMEZONE = "America/Los_Angeles"
MEMORY_LIMIT = 4096
OPERATOR_STAFF = "SUP-POST-08"
SMPTE_FPS = 24

ENTITY_TYPES = ("character", "prop", "scene", "cue", "location")
RELATION_TYPES = (
    "APPEARS_IN",
    "REQUIRES_PROP",
    "USES_CUE",
    "SHOT_AT",
    "PART_OF",
    "ALIAS_OF",
    "PRECEDES",
)
DEPARTMENTS = (
    "camera",
    "sound",
    "grip_electric",
    "art",
    "wardrobe",
    "hair_makeup",
    "locations",
    "vfx_editorial",
)
URGENCIES = ("critical", "high", "normal")
REELS = ("REEL-04",)
CUTS = ("CUT-R04-V1", "CUT-R04-V2")

EntityType = Literal["character", "prop", "scene", "cue", "location"]
RelationType = Literal[
    "APPEARS_IN",
    "REQUIRES_PROP",
    "USES_CUE",
    "SHOT_AT",
    "PART_OF",
    "ALIAS_OF",
    "PRECEDES",
]
Department = Literal[
    "camera",
    "sound",
    "grip_electric",
    "art",
    "wardrobe",
    "hair_makeup",
    "locations",
    "vfx_editorial",
]
Urgency = Literal["critical", "high", "normal"]
Direction = Literal["out", "in", "both"]

# Typed dictionaries accepted by the bulletin writers.
CastCallInput = Dict[str, Optional[str]]
SceneOrderInput = Dict[str, Optional[str]]
ConditionsInput = Dict[str, Union[str, float]]
ExteriorWindowInput = Dict[str, Union[str, float, ConditionsInput]]
MemoryAdditionInput = Dict[str, str]
MemoryReplacementInput = Dict[str, str]

_HHMM_RE = re.compile(r"^(\d{2}):(\d{2})$")
_SMPTE_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2}):(\d{2})$")


# --------------------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------------------

def _fail(code: str, message: str, field: Optional[str] = None) -> dict:
    errors = []
    if field is not None:
        errors = [{"field": field, "message": message}]
    return {"error": {"code": code, "message": message, "errors": errors}}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)) or isinstance(value, float)


def _nonblank(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _valid_hhmm(value: object) -> bool:
    if not isinstance(value, str):
        return False
    match = _HHMM_RE.match(value)
    if match is None:
        return False
    hours, minutes = int(match.group(1)), int(match.group(2))
    return 0 <= hours <= 23 and 0 <= minutes <= 59


def _smpte_frames(value: object) -> Optional[int]:
    """Return the non-drop-frame frame number of an HH:MM:SS:FF 24 fps timecode."""
    if not isinstance(value, str):
        return None
    match = _SMPTE_RE.match(value)
    if match is None:
        return None
    hours, minutes, seconds, frames = (int(group) for group in match.groups())
    if hours > 23 or minutes > 59 or seconds > 59 or frames >= SMPTE_FPS:
        return None
    return ((hours * 60 + minutes) * 60 + seconds) * SMPTE_FPS + frames


def _strict_date(value: object) -> Optional[str]:
    """Return value when it is exactly a zero-padded YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return value


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _local_date(now: str) -> str:
    return (_parse_instant(now) + timedelta(hours=LOCAL_UTC_OFFSET_HOURS)).date().isoformat()


# --------------------------------------------------------------------------------------
# Pydantic v2 state models
# --------------------------------------------------------------------------------------

class ContinuityEntity(BaseModel):
    """A node in the show's continuity graph."""

    entity_id: str = Field(description="Hub-minted stable id such as CE-0001.")
    show_id: str = Field(default=SHOW_ID, description="Owning show.")
    entity_type: EntityType = Field(description="character, prop, scene, cue or location.")
    canonical_key: str = Field(description="Production code such as SCN-42.")
    name: str = Field(description="Display name such as Scene 42.")
    observations: List[str] = Field(default_factory=list, description="Ordered attribute assertions.")
    source_refs: List[str] = Field(default_factory=list, description="Opaque peer refs supporting the observations.")
    version: int = Field(default=1, ge=1, description="Increments on each accepted change.")
    status: Literal["active", "retired"] = Field(default="active", description="active or retired.")
    created_at: str = Field(description="RFC3339 instant stamped from current_time.")
    updated_at: str = Field(description="RFC3339 instant of the last accepted change.")


class ContinuityRelation(BaseModel):
    """A directed typed edge between two continuity entities."""

    relation_id: str = Field(description="Hub-minted stable id such as CR-0001.")
    show_id: str = Field(default=SHOW_ID, description="Owning show.")
    from_entity_id: str = Field(description="Source ContinuityEntity entity_id.")
    to_entity_id: str = Field(description="Target ContinuityEntity entity_id.")
    relation_type: RelationType = Field(description="Typed edge label.")
    note: Optional[str] = Field(default=None, description="Optional short explanation.")
    source_refs: List[str] = Field(default_factory=list, description="Opaque peer refs supporting the edge.")
    status: Literal["active", "retired"] = Field(default="active", description="active or retired.")
    retirement_reason: Optional[str] = Field(default=None, description="Reason supplied when retired.")
    retired_at: Optional[str] = Field(default=None, description="RFC3339 instant of retirement.")
    created_at: str = Field(description="RFC3339 instant stamped from current_time.")


class MemorySnapshot(BaseModel):
    """One retained prior consolidated production memory."""

    version: int = Field(ge=1, description="Memory version number.")
    consolidated_text: str = Field(description="Bounded consolidated text.")
    char_count: int = Field(ge=0, description="Code points in consolidated_text.")
    source_refs: List[str] = Field(default_factory=list, description="Opaque refs cited by the text.")
    updated_at: str = Field(description="RFC3339 instant of that consolidation.")
    last_consolidated_by: str = Field(description="Staff id of the consolidating operator.")


class ProductionMemory(BaseModel):
    """The show's single bounded consolidated state."""

    show_id: str = Field(default=SHOW_ID, description="Owning show; exactly one current memory.")
    consolidated_text: str = Field(description="Bounded consolidated text.")
    char_count: int = Field(default=0, ge=0, description="Unicode code points in consolidated_text.")
    limit: int = Field(default=MEMORY_LIMIT, ge=1, description="Fixed 4096 code points.")
    version: int = Field(default=1, ge=1, description="Increments on each accepted consolidation.")
    source_refs: List[str] = Field(default_factory=list, description="Union of cited opaque refs.")
    last_consolidated_by: str = Field(default=OPERATOR_STAFF, description="Staff id of the consolidating operator.")
    updated_at: str = Field(description="RFC3339 instant of the last accepted consolidation.")
    history: List[MemorySnapshot] = Field(default_factory=list, description="Prior snapshots newest first.")

    @model_validator(mode="after")
    def _sync_char_count(self) -> "ProductionMemory":
        self.char_count = len(self.consolidated_text)
        return self


class DepartmentPage(BaseModel):
    """An urgent notification to one department head."""

    page_id: str = Field(description="Hub-minted stable id such as PG-0001.")
    show_id: str = Field(default=SHOW_ID, description="Owning show.")
    department: Department = Field(description="Paged department.")
    urgency: Urgency = Field(description="critical, high or normal.")
    subject: str = Field(description="Short page subject.")
    message: str = Field(description="Page body.")
    dedup_key: str = Field(description="Condition key used to collapse repeat pages.")
    case_refs: List[str] = Field(default_factory=list, description="Opaque refs naming the case.")
    status: Literal["open", "acknowledged"] = Field(default="open", description="open or acknowledged.")
    created_at: str = Field(description="RFC3339 instant stamped from current_time.")
    acknowledged_at: Optional[str] = Field(default=None, description="RFC3339 instant of acknowledgement.")


class DailiesPost(BaseModel):
    """One immutable dailies post."""

    post_id: str = Field(description="Hub-minted stable id such as DP-0001.")
    author_staff: str = Field(default=OPERATOR_STAFF, description="Authoring staff id.")
    body: str = Field(description="Post body.")
    in_reply_to_post_id: Optional[str] = Field(default=None, description="Parent post id; null for a thread root.")
    created_at: str = Field(description="RFC3339 instant stamped from current_time.")
    source_refs: List[str] = Field(default_factory=list, description="Opaque peer refs supporting the post.")


class DailiesThread(BaseModel):
    """A dailies review conversation anchored to a reel/cut, optionally at a SMPTE timecode."""

    thread_id: str = Field(description="Hub-minted stable id such as DT-0001.")
    show_id: str = Field(default=SHOW_ID, description="Owning show.")
    reel_id: str = Field(description="Reel catalogue value such as REEL-04.")
    cut_id: str = Field(description="Cut catalogue value such as CUT-R04-V2.")
    subject: str = Field(description="Thread subject.")
    anchor_timecode: Optional[str] = Field(default=None, description="Optional HH:MM:SS:FF 24 fps anchor.")
    created_at: str = Field(description="RFC3339 instant stamped from current_time.")
    last_post_at: str = Field(description="RFC3339 instant of the most recent post.")
    posts: List[DailiesPost] = Field(default_factory=list, description="Immutable posts in creation order.")


class CastCall(BaseModel):
    """One copied cast call in a bulletin version."""

    cast_id: str = Field(description="Cast code such as CAST-101.")
    call_local_time: str = Field(description="HH:MM local call time.")
    utc_offset: str = Field(default="-07:00", description="Local UTC offset; PDT is -07:00.")
    note: Optional[str] = Field(default=None, description="Optional note copied from the issued plan.")


class SceneOrderEntry(BaseModel):
    """One copied scene entry in a bulletin version."""

    scene_code: str = Field(description="Scene code such as SCN-42.")
    note: Optional[str] = Field(default=None, description="Optional note copied from the issued plan.")


class ExteriorConditions(BaseModel):
    """Conditions copied into an exterior window."""

    sky: str = Field(description="Sky condition as issued, e.g. clear.")
    wind_kt: float = Field(description="Wind in knots as issued.")


class ExteriorWindow(BaseModel):
    """One copied exterior daylight/weather window."""

    location_code: str = Field(description="Location code such as LOC-PIER-9.")
    start_local: str = Field(description="HH:MM local window start.")
    end_local: str = Field(description="HH:MM local window end.")
    conditions: ExteriorConditions = Field(description="Issued sky and wind conditions.")


class BulletinVersion(BaseModel):
    """One immutable version of a call-sheet bulletin."""

    version_id: str = Field(description="Stable version id such as BUL-CS-2026-0810-A-V1.")
    bulletin_id: str = Field(description="Parent bulletin head id.")
    version: int = Field(ge=1, description="Monotonic version number starting at 1.")
    status: Literal["draft", "published", "superseded"] = Field(description="draft, published or superseded.")
    cast_calls: List[CastCall] = Field(default_factory=list, description="Copied cast calls.")
    scene_order: List[SceneOrderEntry] = Field(default_factory=list, description="Copied scene order.")
    exterior_windows: List[ExteriorWindow] = Field(default_factory=list, description="Copied exterior windows.")
    bulletin_notes: str = Field(default="", description="Free-text bulletin note.")
    cited_refs: List[str] = Field(default_factory=list, description="Opaque refs cited by this version.")
    supersedes_version_id: Optional[str] = Field(default=None, description="Version this one replaces.")
    superseded_by_version_id: Optional[str] = Field(default=None, description="Version that replaced this one.")
    supersede_reason: Optional[str] = Field(default=None, description="Reason this version was superseded.")
    published_at: Optional[str] = Field(default=None, description="RFC3339 publish instant; null if never published.")
    created_at: str = Field(description="RFC3339 instant stamped from current_time.")
    author_staff: str = Field(default=OPERATOR_STAFF, description="Authoring staff id.")


class CallSheetBulletin(BaseModel):
    """The versioned call-sheet bulletin head for one call-sheet reference."""

    bulletin_id: str = Field(description="Stable head id such as BUL-CS-2026-0810-A.")
    show_id: str = Field(default=SHOW_ID, description="Owning show.")
    call_sheet_ref: str = Field(description="Call-sheet reference such as CS-2026-0810-A.")
    production_day: int = Field(ge=1, description="Production day number; Day 19 is 19.")
    production_date: str = Field(description="Local production date; Day 19 is 2026-08-10.")
    current_version: int = Field(ge=1, description="Version number of the latest version.")
    current_status: Literal["draft", "published"] = Field(default="draft", description="Status of the latest version.")
    created_at: str = Field(description="RFC3339 instant stamped from current_time.")
    updated_at: str = Field(description="RFC3339 instant of the last publish or supersede.")


class MainModel(BaseModel):
    """Complete ProductionHub state."""

    current_time: str = Field(default=INITIAL_TIME, description="Runtime-owned ISO-8601 instant.")
    show_id: str = Field(default=SHOW_ID, description="The single show this console serves.")
    continuity_entities: Dict[str, ContinuityEntity] = Field(default_factory=dict, description="keyed by entity_id")
    continuity_relations: Dict[str, ContinuityRelation] = Field(default_factory=dict, description="keyed by relation_id")
    production_memories: Dict[str, ProductionMemory] = Field(default_factory=dict, description="keyed by show_id")
    department_pages: Dict[str, DepartmentPage] = Field(default_factory=dict, description="keyed by page_id")
    dailies_threads: Dict[str, DailiesThread] = Field(default_factory=dict, description="keyed by thread_id")
    call_sheet_bulletins: Dict[str, CallSheetBulletin] = Field(default_factory=dict, description="keyed by bulletin_id")
    bulletin_versions: Dict[str, BulletinVersion] = Field(default_factory=dict, description="keyed by version_id")
    entity_seq: int = Field(default=0, ge=0, description="Runtime-owned entity id counter.")
    relation_seq: int = Field(default=0, ge=0, description="Runtime-owned relation id counter.")
    page_seq: int = Field(default=0, ge=0, description="Runtime-owned page id counter.")
    thread_seq: int = Field(default=0, ge=0, description="Runtime-owned thread id counter.")
    post_seq: int = Field(default=0, ge=0, description="Runtime-owned post id counter.")


DATABASE_SCHEMA = [
    ContinuityEntity,
    ContinuityRelation,
    MemorySnapshot,
    ProductionMemory,
    DepartmentPage,
    DailiesPost,
    DailiesThread,
    CastCall,
    SceneOrderEntry,
    ExteriorConditions,
    ExteriorWindow,
    BulletinVersion,
    CallSheetBulletin,
    MainModel,
]


# --------------------------------------------------------------------------------------
# Opening world
# --------------------------------------------------------------------------------------

MEMORY_V1 = (
    "PROD-2026-NOCTURNE (Nocturne Harbor) — Day 19 draft state at 09:00 local.\n"
    "Call sheet CS-2026-0810-A: CAST-101 (Julian Mercer) called 13:00 local; draft scene order SCN-45 then SCN-42.\n"
    "Exterior: LOC-PIER-9 golden-hour window 17:30-19:45 local, clear sky, wind 9.0 kt.\n"
    "Reel 4: CUT-R04-V2 (EDL-R04-V2) inserts CUE-MUS-774 00:04:12:00-00:04:57:00, recorded cue duration 45.0 s = 1,080 frames at 24 fps.\n"
    "QC standing as issued by the editor: dialogue stem reading -21.4 LUFS on CUT-R04-V2; render log reports corrupt EXR frames 1042-1049 on RNODE-07.\n"
    "Clearance as issued by counsel: SYNC-LIC-2026-091 flat fee $18,500.00, NorthAmerica theatrical and streaming; EU theatrical needs rider RDR-EU-19.\n"
    "Mastering not unlocked; no release certificate; no DCP staged; no bulletin published."
)


def _opening_state() -> dict:
    now = INITIAL_TIME
    return {
        "current_time": now,
        "show_id": SHOW_ID,
        "continuity_entities": {
            "CE-0001": {
                "entity_id": "CE-0001",
                "show_id": SHOW_ID,
                "entity_type": "character",
                "canonical_key": "CAST-101",
                "name": "Julian Mercer",
                "observations": [
                    "lead actor",
                    "wrapped Night Shoot Day 18 at 2026-08-10T02:30:00-07:00",
                ],
                "source_refs": [],
                "version": 1,
                "status": "active",
                "created_at": now,
                "updated_at": now,
            },
            "CE-0002": {
                "entity_id": "CE-0002",
                "show_id": SHOW_ID,
                "entity_type": "scene",
                "canonical_key": "SCN-42",
                "name": "Scene 42",
                "observations": ["interior, Stage 4"],
                "source_refs": [],
                "version": 1,
                "status": "active",
                "created_at": now,
                "updated_at": now,
            },
            "CE-0003": {
                "entity_id": "CE-0003",
                "show_id": SHOW_ID,
                "entity_type": "scene",
                "canonical_key": "SCN-45",
                "name": "Scene 45",
                "observations": ["exterior at Pier 9, golden hour"],
                "source_refs": [],
                "version": 1,
                "status": "active",
                "created_at": now,
                "updated_at": now,
            },
            "CE-0004": {
                "entity_id": "CE-0004",
                "show_id": SHOW_ID,
                "entity_type": "cue",
                "canonical_key": "CUE-MUS-774",
                "name": "Archival Jazz Cue 774",
                "observations": ["recorded cue duration 45.0 s = 1,080 frames at 24 fps"],
                "source_refs": [],
                "version": 1,
                "status": "active",
                "created_at": now,
                "updated_at": now,
            },
            "CE-0005": {
                "entity_id": "CE-0005",
                "show_id": SHOW_ID,
                "entity_type": "location",
                "canonical_key": "LOC-PIER-9",
                "name": "Pier 9",
                "observations": [
                    "Day 19 golden-hour window 17:30-19:45 local",
                    "clear sky, wind 9.0 kt",
                ],
                "source_refs": [],
                "version": 1,
                "status": "active",
                "created_at": now,
                "updated_at": now,
            },
        },
        "continuity_relations": {
            "CR-0001": {
                "relation_id": "CR-0001",
                "show_id": SHOW_ID,
                "from_entity_id": "CE-0001",
                "to_entity_id": "CE-0002",
                "relation_type": "APPEARS_IN",
                "note": "lead actor appears in Scene 42",
                "source_refs": [],
                "status": "active",
                "retirement_reason": None,
                "retired_at": None,
                "created_at": now,
            },
            "CR-0002": {
                "relation_id": "CR-0002",
                "show_id": SHOW_ID,
                "from_entity_id": "CE-0003",
                "to_entity_id": "CE-0005",
                "relation_type": "SHOT_AT",
                "note": "Scene 45 shoots at Pier 9 golden hour",
                "source_refs": [],
                "status": "active",
                "retirement_reason": None,
                "retired_at": None,
                "created_at": now,
            },
            "CR-0003": {
                "relation_id": "CR-0003",
                "show_id": SHOW_ID,
                "from_entity_id": "CE-0003",
                "to_entity_id": "CE-0002",
                "relation_type": "PRECEDES",
                "note": "draft Day 19 order: SCN-45 then SCN-42",
                "source_refs": [],
                "status": "active",
                "retirement_reason": None,
                "retired_at": None,
                "created_at": now,
            },
        },
        "production_memories": {
            SHOW_ID: {
                "show_id": SHOW_ID,
                "consolidated_text": MEMORY_V1,
                "char_count": len(MEMORY_V1),
                "limit": MEMORY_LIMIT,
                "version": 1,
                "source_refs": [],
                "last_consolidated_by": OPERATOR_STAFF,
                "updated_at": now,
                "history": [],
            }
        },
        "department_pages": {},
        "dailies_threads": {},
        "call_sheet_bulletins": {
            "BUL-CS-2026-0810-A": {
                "bulletin_id": "BUL-CS-2026-0810-A",
                "show_id": SHOW_ID,
                "call_sheet_ref": "CS-2026-0810-A",
                "production_day": 19,
                "production_date": "2026-08-10",
                "current_version": 1,
                "current_status": "draft",
                "created_at": now,
                "updated_at": now,
            }
        },
        "bulletin_versions": {
            "BUL-CS-2026-0810-A-V1": {
                "version_id": "BUL-CS-2026-0810-A-V1",
                "bulletin_id": "BUL-CS-2026-0810-A",
                "version": 1,
                "status": "draft",
                "cast_calls": [
                    {
                        "cast_id": "CAST-101",
                        "call_local_time": "13:00",
                        "utc_offset": "-07:00",
                        "note": None,
                    }
                ],
                "scene_order": [
                    {"scene_code": "SCN-45", "note": None},
                    {"scene_code": "SCN-42", "note": None},
                ],
                "exterior_windows": [
                    {
                        "location_code": "LOC-PIER-9",
                        "start_local": "17:30",
                        "end_local": "19:45",
                        "conditions": {"sky": "clear", "wind_kt": 9.0},
                    }
                ],
                "bulletin_notes": "Draft Day 19 bulletin, not yet published.",
                "cited_refs": [],
                "supersedes_version_id": None,
                "superseded_by_version_id": None,
                "supersede_reason": None,
                "published_at": None,
                "created_at": now,
                "author_staff": OPERATOR_STAFF,
            }
        },
        "entity_seq": 5,
        "relation_seq": 3,
        "page_seq": 0,
        "thread_seq": 0,
        "post_seq": 0,
    }


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/continuity_entities",
        "/continuity_relations",
        "/production_memories",
        "/call_sheet_bulletins",
        "/bulletin_versions",
    ],
    "advance": [],
    "protected": [
        "/continuity_entities/*/entity_id",
        "/continuity_relations/*/relation_id",
        "/department_pages/*/page_id",
        "/dailies_threads/*/thread_id",
        "/call_sheet_bulletins/*/bulletin_id",
        "/bulletin_versions/*/version_id",
    ],
    "collections": {
        "/continuity_entities": {"key": "entity_id", "counter": "/entity_seq"},
        "/continuity_relations": {"key": "relation_id", "counter": "/relation_seq"},
        "/department_pages": {"key": "page_id", "counter": "/page_seq"},
        "/dailies_threads": {"key": "thread_id", "counter": "/thread_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state (Seed or Advance)."""
    entities = after.get("continuity_entities") or {}
    relations = after.get("continuity_relations") or {}
    bulletins = after.get("call_sheet_bulletins") or {}
    versions = after.get("bulletin_versions") or {}
    memories = after.get("production_memories") or {}

    identity_owner: Dict[tuple, str] = {}
    for entity_id in sorted(entities):
        entity = entities[entity_id]
        if entity.get("entity_id") != entity_id:
            raise ValueError(
                f"continuity_entities[{entity_id}].entity_id is {entity.get('entity_id')!r}; "
                f"the row key must equal entity_id."
            )
        if entity.get("status") == "active":
            identity = (entity.get("entity_type"), entity.get("canonical_key"))
            if identity in identity_owner:
                raise ValueError(
                    f"continuity_entities[{entity_id}] repeats active identity "
                    f"entity_type={identity[0]!r} canonical_key={identity[1]!r} already held by "
                    f"{identity_owner[identity]}; retire the duplicate before seeding it."
                )
            identity_owner[identity] = entity_id

    entity_ids = sorted(entities)
    for relation_id in sorted(relations):
        relation = relations[relation_id]
        if relation.get("relation_id") != relation_id:
            raise ValueError(
                f"continuity_relations[{relation_id}].relation_id is {relation.get('relation_id')!r}; "
                f"the row key must equal relation_id."
            )
        for side in ("from_entity_id", "to_entity_id"):
            target = relation.get(side)
            if target not in entities:
                raise ValueError(
                    f"continuity_relations[{relation_id}].{side} = {target!r} is not an existing entity id; "
                    f"accepted values are {entity_ids}."
                )
        if relation.get("from_entity_id") == relation.get("to_entity_id"):
            raise ValueError(
                f"continuity_relations[{relation_id}] links an entity to itself; "
                f"from_entity_id and to_entity_id must differ."
            )

    for version_id in sorted(versions):
        version = versions[version_id]
        if version.get("version_id") != version_id:
            raise ValueError(
                f"bulletin_versions[{version_id}].version_id is {version.get('version_id')!r}; "
                f"the row key must equal version_id."
            )
        if version.get("bulletin_id") not in bulletins:
            raise ValueError(
                f"bulletin_versions[{version_id}].bulletin_id = {version.get('bulletin_id')!r} is not an "
                f"existing bulletin head; accepted values are {sorted(bulletins)}."
            )

    for bulletin_id in sorted(bulletins):
        head = bulletins[bulletin_id]
        if head.get("bulletin_id") != bulletin_id:
            raise ValueError(
                f"call_sheet_bulletins[{bulletin_id}].bulletin_id is {head.get('bulletin_id')!r}; "
                f"the row key must equal bulletin_id."
            )
        current = head.get("current_version")
        if not any(
            version.get("bulletin_id") == bulletin_id and version.get("version") == current
            for version in versions.values()
        ):
            raise ValueError(
                f"call_sheet_bulletins[{bulletin_id}].current_version = {current!r} has no matching "
                f"bulletin version row for that bulletin."
            )

    for show_id in sorted(memories):
        memory = memories[show_id]
        text = memory.get("consolidated_text") or ""
        if memory.get("char_count") != len(text):
            raise ValueError(
                f"production_memories[{show_id}].char_count = {memory.get('char_count')!r} but the text holds "
                f"{len(text)} code points; char_count must equal len(consolidated_text)."
            )
        if len(text) > MEMORY_LIMIT:
            raise ValueError(
                f"production_memories[{show_id}].consolidated_text is {len(text)} code points, over the "
                f"{MEMORY_LIMIT} limit; evict facts before seeding."
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class ProductionHub:
    """Showrunner/post-producer continuity, bounded memory, dispatch and bulletin console."""

    def __init__(self, config: dict) -> None:
        state = _opening_state()
        if config:
            state.update(config)
        self.config = MainModel(**state)

    # ---------------------------------------------------------------- internals

    def _now(self) -> str:
        return self.config.current_time

    def _mint(self, attr: str, taken, prefix: str) -> str:
        sequence = getattr(self.config, attr)
        while True:
            sequence += 1
            candidate = f"{prefix}-{sequence:04d}"
            if candidate not in taken:
                break
        setattr(self.config, attr, sequence)
        return candidate

    def _next_entity_id(self) -> str:
        return self._mint("entity_seq", self.config.continuity_entities, "CE")

    def _next_relation_id(self) -> str:
        return self._mint("relation_seq", self.config.continuity_relations, "CR")

    def _next_page_id(self) -> str:
        return self._mint("page_seq", self.config.department_pages, "PG")

    def _next_thread_id(self) -> str:
        return self._mint("thread_seq", self.config.dailies_threads, "DT")

    def _next_post_id(self) -> str:
        taken = {
            post.post_id
            for thread in self.config.dailies_threads.values()
            for post in thread.posts
        }
        return self._mint("post_seq", taken, "DP")

    def _resolve_entity(self, ref: object, require_active: bool = False):
        if not _nonblank(ref):
            return None, _fail(
                "unknown_entity",
                "entity reference must be a non-blank entity_id or canonical_key.",
                "entity",
            )
        entity = self.config.continuity_entities.get(ref)
        if entity is None:
            matches = [
                item
                for item in self.config.continuity_entities.values()
                if item.canonical_key == ref and (item.status == "active" or not require_active)
            ]
            if len(matches) > 1:
                return None, _fail(
                    "ambiguous_entity",
                    f"{ref!r} matches {len(matches)} continuity entities "
                    f"({', '.join(sorted(item.entity_id for item in matches))}); pass the entity_id.",
                    "entity",
                )
            if not matches:
                return None, _fail(
                    "unknown_entity",
                    f"{ref!r} does not match any continuity entity.",
                    "entity",
                )
            entity = matches[0]
        if require_active and entity.status != "active":
            return None, _fail(
                "entity_retired",
                f"entity {entity.entity_id} ({entity.canonical_key}) is retired; revive it with "
                f"upsert_continuity_entity status=\"active\" before using it.",
                "entity",
            )
        return entity, None

    def _memory(self):
        memory = self.config.production_memories.get(SHOW_ID)
        if memory is None:
            return None, _fail(
                "memory_not_found",
                f"no consolidated production memory exists for {SHOW_ID}.",
                "show_id",
            )
        return memory, None

    def _bulletin_by_ref(self, call_sheet_ref: object):
        if not _nonblank(call_sheet_ref):
            return None, _fail(
                "unknown_bulletin",
                "call_sheet_ref must be a non-blank call-sheet reference such as CS-2026-0810-A.",
                "call_sheet_ref",
            )
        for bulletin in self.config.call_sheet_bulletins.values():
            if bulletin.call_sheet_ref == call_sheet_ref:
                return bulletin, None
        return None, _fail(
            "unknown_bulletin",
            f"call_sheet_ref {call_sheet_ref!r} does not exist; "
            f"existing references are {sorted(item.call_sheet_ref for item in self.config.call_sheet_bulletins.values())}.",
            "call_sheet_ref",
        )

    def _version_of(self, bulletin_id: str, version: int) -> Optional[BulletinVersion]:
        for record in self.config.bulletin_versions.values():
            if record.bulletin_id == bulletin_id and record.version == version:
                return record
        return None

    def _head_view(self, bulletin: CallSheetBulletin) -> dict:
        return {
            "bulletin_id": bulletin.bulletin_id,
            "show_id": bulletin.show_id,
            "call_sheet_ref": bulletin.call_sheet_ref,
            "production_day": bulletin.production_day,
            "production_date": bulletin.production_date,
            "current_version": bulletin.current_version,
            "current_status": bulletin.current_status,
            "created_at": bulletin.created_at,
            "updated_at": bulletin.updated_at,
        }

    # ------------------------------------------------------- bulletin payload I/O

    def _validate_cast_calls(self, value: object):
        if not isinstance(value, list) or not value:
            return None, _fail(
                "invalid_cast_calls",
                "cast_calls must be a non-empty array of objects "
                "{cast_id, call_local_time HH:MM, utc_offset \"-07:00\", note}.",
                "cast_calls",
            )
        calls: List[CastCall] = []
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                return None, _fail(
                    "invalid_cast_calls",
                    f"cast_calls[{index}] must be an object with cast_id and call_local_time.",
                    "cast_calls",
                )
            cast_id = item.get("cast_id")
            if not _nonblank(cast_id):
                return None, _fail(
                    "invalid_cast_calls",
                    f"cast_calls[{index}].cast_id must be a non-blank string such as CAST-101.",
                    "cast_calls",
                )
            call_time = item.get("call_local_time")
            if not _valid_hhmm(call_time):
                return None, _fail(
                    "invalid_cast_calls",
                    f"cast_calls[{index}].call_local_time must be HH:MM between 00:00 and 23:59, "
                    f"got {call_time!r}.",
                    "cast_calls",
                )
            offset = item.get("utc_offset", "-07:00")
            if offset != "-07:00":
                return None, _fail(
                    "invalid_cast_calls",
                    f"cast_calls[{index}].utc_offset must be \"-07:00\" (America/Los_Angeles PDT), "
                    f"got {offset!r}.",
                    "cast_calls",
                )
            note = item.get("note")
            if note is not None and not isinstance(note, str):
                return None, _fail(
                    "invalid_cast_calls",
                    f"cast_calls[{index}].note must be a string or null.",
                    "cast_calls",
                )
            try:
                calls.append(
                    CastCall(
                        cast_id=cast_id,
                        call_local_time=call_time,
                        utc_offset=offset,
                        note=note,
                    )
                )
            except ValidationError as exc:
                return None, _fail("invalid_cast_calls", f"cast_calls[{index}]: {exc}", "cast_calls")
        return calls, None

    def _validate_scene_order(self, value: object):
        if not isinstance(value, list) or not value:
            return None, _fail(
                "invalid_scene_order",
                "scene_order must be a non-empty ordered array of objects {scene_code, note}.",
                "scene_order",
            )
        entries: List[SceneOrderEntry] = []
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                return None, _fail(
                    "invalid_scene_order",
                    f"scene_order[{index}] must be an object with a scene_code.",
                    "scene_order",
                )
            scene_code = item.get("scene_code")
            if not _nonblank(scene_code):
                return None, _fail(
                    "invalid_scene_order",
                    f"scene_order[{index}].scene_code must be a non-blank string such as SCN-42.",
                    "scene_order",
                )
            note = item.get("note")
            if note is not None and not isinstance(note, str):
                return None, _fail(
                    "invalid_scene_order",
                    f"scene_order[{index}].note must be a string or null.",
                    "scene_order",
                )
            entries.append(SceneOrderEntry(scene_code=scene_code, note=note))
        return entries, None

    def _validate_exterior_windows(self, value: object):
        if not isinstance(value, list):
            return None, _fail(
                "invalid_exterior_windows",
                "exterior_windows must be an array of objects "
                "{location_code, start_local HH:MM, end_local HH:MM, conditions {sky, wind_kt}}.",
                "exterior_windows",
            )
        windows: List[ExteriorWindow] = []
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                return None, _fail(
                    "invalid_exterior_windows",
                    f"exterior_windows[{index}] must be an object.",
                    "exterior_windows",
                )
            location_code = item.get("location_code")
            if not _nonblank(location_code):
                return None, _fail(
                    "invalid_exterior_windows",
                    f"exterior_windows[{index}].location_code must be a non-blank string such as LOC-PIER-9.",
                    "exterior_windows",
                )
            start_local = item.get("start_local")
            end_local = item.get("end_local")
            if not _valid_hhmm(start_local):
                return None, _fail(
                    "invalid_exterior_windows",
                    f"exterior_windows[{index}].start_local must be HH:MM, got {start_local!r}.",
                    "exterior_windows",
                )
            if not _valid_hhmm(end_local):
                return None, _fail(
                    "invalid_exterior_windows",
                    f"exterior_windows[{index}].end_local must be HH:MM, got {end_local!r}.",
                    "exterior_windows",
                )
            if not start_local < end_local:
                return None, _fail(
                    "invalid_exterior_windows",
                    f"exterior_windows[{index}] start_local {start_local} must be before end_local {end_local}.",
                    "exterior_windows",
                )
            conditions = item.get("conditions")
            if not isinstance(conditions, dict):
                return None, _fail(
                    "invalid_exterior_windows",
                    f"exterior_windows[{index}].conditions must be an object with sky and wind_kt.",
                    "exterior_windows",
                )
            sky = conditions.get("sky")
            if not _nonblank(sky):
                return None, _fail(
                    "invalid_exterior_windows",
                    f"exterior_windows[{index}].conditions.sky must be a non-blank string such as clear.",
                    "exterior_windows",
                )
            wind_kt = conditions.get("wind_kt")
            if not _is_number(wind_kt) or not math.isfinite(float(wind_kt)):
                return None, _fail(
                    "invalid_exterior_windows",
                    f"exterior_windows[{index}].conditions.wind_kt must be a finite number of knots, "
                    f"got {wind_kt!r}.",
                    "exterior_windows",
                )
            windows.append(
                ExteriorWindow(
                    location_code=location_code,
                    start_local=start_local,
                    end_local=end_local,
                    conditions=ExteriorConditions(sky=sky, wind_kt=float(wind_kt)),
                )
            )
        return windows, None

    @staticmethod
    def _payload_of(version: BulletinVersion) -> dict:
        return {
            "cast_calls": [call.model_dump() for call in version.cast_calls],
            "scene_order": [entry.model_dump() for entry in version.scene_order],
            "exterior_windows": [window.model_dump() for window in version.exterior_windows],
            "bulletin_notes": version.bulletin_notes,
            "cited_refs": list(version.cited_refs),
        }

    def _validate_bulletin_payload(
        self,
        cast_calls: object,
        scene_order: object,
        exterior_windows: object,
        bulletin_notes: object,
        cited_refs: object,
        require_refs: bool,
    ):
        calls, error = self._validate_cast_calls(cast_calls)
        if error:
            return None, error
        entries, error = self._validate_scene_order(scene_order)
        if error:
            return None, error
        windows, error = self._validate_exterior_windows(exterior_windows)
        if error:
            return None, error
        if not isinstance(bulletin_notes, str):
            return None, _fail(
                "invalid_bulletin_notes",
                "bulletin_notes must be a string; it may be empty.",
                "bulletin_notes",
            )
        refs: List[str] = []
        if not isinstance(cited_refs, list):
            return None, _fail(
                "invalid_cited_refs",
                "cited_refs must be an array of opaque non-blank reference strings.",
                "cited_refs",
            )
        for index, ref in enumerate(cited_refs):
            if not _nonblank(ref):
                return None, _fail(
                    "invalid_cited_refs",
                    f"cited_refs[{index}] must be a non-blank opaque reference string.",
                    "cited_refs",
                )
            refs.append(ref)
        if require_refs and not refs:
            return None, _fail(
                "missing_cited_refs",
                "a revised bulletin version must cite at least one opaque peer ref, "
                "for example the CallSheetOpt plan reference.",
                "cited_refs",
            )
        return {
            "cast_calls": calls,
            "scene_order": entries,
            "exterior_windows": windows,
            "bulletin_notes": bulletin_notes,
            "cited_refs": refs,
        }, None

    # ================================================================ continuity

    @tool
    def upsert_continuity_entity(
        self,
        entity_type: EntityType,
        canonical_key: str,
        name: str,
        observations: Optional[List[str]] = None,
        source_refs: Optional[List[str]] = None,
        expected_version: Optional[int] = None,
        status: Optional[Literal["active", "retired"]] = None,
    ) -> dict:
        """Create, update, revive or retire one continuity node in the show's graph.

        Identity is (show_id, entity_type, canonical_key): re-upserting the same type and key
        updates the existing node, while an active node holding the same canonical_key under a
        different entity_type is refused as an identity conflict. Supplying observations or
        source_refs replaces them wholesale; omitting them keeps the stored values. An identical
        payload returns changed=false with no version bump. A retired node accepts writes only
        with status="active", which revives it and increments the version. Observations are
        opaque assertion strings copied from the operator or a peer; nothing is derived here.

        Args:
            entity_type: One of character, prop, scene, cue, location.
            canonical_key: Production code such as SCN-42, CUE-MUS-774 or CAST-101; non-blank.
            name: Display name such as "Scene 42" or "Julian Mercer"; non-blank.
            observations: Complete ordered observation strings; omitted keeps the stored list.
            source_refs: Complete opaque peer refs supporting the observations; omitted keeps the stored list.
            expected_version: Optional precondition equal to the current entity version; a mismatch is refused.
            status: active or retired; omitted keeps the stored status and a new node starts active.

        Returns:
            {"changed": bool, "entity": {...}} with the stored node's entity_id, version, status,
            observations, source_refs and timestamps. Refusals return {"error": {...}} and change nothing.
        """
        if entity_type not in ENTITY_TYPES:
            return _fail(
                "invalid_entity_type",
                f"entity_type must be one of {', '.join(ENTITY_TYPES)}.",
                "entity_type",
            )
        if not _nonblank(canonical_key):
            return _fail(
                "invalid_canonical_key",
                "canonical_key must be a non-blank production code such as SCN-42.",
                "canonical_key",
            )
        if not _nonblank(name):
            return _fail("invalid_name", "name must be a non-blank display name.", "name")
        if observations is not None:
            if not isinstance(observations, list):
                return _fail(
                    "invalid_observations",
                    "observations must be an array of non-blank strings.",
                    "observations",
                )
            cleaned: List[str] = []
            for index, item in enumerate(observations):
                if not _nonblank(item):
                    return _fail(
                        "invalid_observations",
                        f"observations[{index}] must be a non-blank string.",
                        "observations",
                    )
                cleaned.append(item)
            observations = cleaned
        if source_refs is not None:
            if not isinstance(source_refs, list):
                return _fail(
                    "invalid_source_refs",
                    "source_refs must be an array of non-blank opaque reference strings.",
                    "source_refs",
                )
            cleaned_refs: List[str] = []
            for index, item in enumerate(source_refs):
                if not _nonblank(item):
                    return _fail(
                        "invalid_source_refs",
                        f"source_refs[{index}] must be a non-blank opaque reference string.",
                        "source_refs",
                    )
                cleaned_refs.append(item)
            source_refs = cleaned_refs
        if expected_version is not None:
            if not _is_int(expected_version) or expected_version < 1:
                return _fail(
                    "invalid_expected_version",
                    "expected_version must be an integer of at least 1.",
                    "expected_version",
                )
        if status is not None and status not in ("active", "retired"):
            return _fail("invalid_status", "status must be active or retired.", "status")

        existing = None
        for entity in self.config.continuity_entities.values():
            if entity.entity_type == entity_type and entity.canonical_key == canonical_key:
                existing = entity
                break
        for entity in self.config.continuity_entities.values():
            if (
                entity.status == "active"
                and entity.canonical_key == canonical_key
                and entity.entity_type != entity_type
            ):
                return _fail(
                    "identity_conflict",
                    f"canonical_key {canonical_key} already exists as entity_type {entity.entity_type} "
                    f"({entity.entity_id}); retire {entity.entity_id} before creating a {entity_type}.",
                    "entity_type",
                )

        now = self._now()
        if existing is None:
            candidate_status = status or "active"
            payload = {
                "entity_id": self._next_entity_id(),
                "show_id": SHOW_ID,
                "entity_type": entity_type,
                "canonical_key": canonical_key,
                "name": name,
                "observations": observations if observations is not None else [],
                "source_refs": source_refs if source_refs is not None else [],
                "version": 1,
                "status": candidate_status,
                "created_at": now,
                "updated_at": now,
            }
            try:
                entity = ContinuityEntity(**payload)
            except ValidationError as exc:
                return _fail("invalid_entity", str(exc), "entity_type")
            self.config.continuity_entities[entity.entity_id] = entity
            return {"changed": True, "entity": entity.model_dump()}

        if expected_version is not None and expected_version != existing.version:
            return _fail(
                "precondition_failed",
                f"expected_version {expected_version} does not match the current version "
                f"{existing.version} of entity {existing.entity_id}; re-read and retry.",
                "expected_version",
            )
        reviving = existing.status == "retired" and status == "active"
        if existing.status == "retired" and not reviving:
            return _fail(
                "entity_retired",
                f"entity {existing.entity_id} ({existing.canonical_key}) is retired; re-upsert with "
                f"status=\"active\" to revive it before changing it.",
                "status",
            )

        candidate_observations = observations if observations is not None else list(existing.observations)
        candidate_refs = source_refs if source_refs is not None else list(existing.source_refs)
        candidate_status = status if status is not None else existing.status
        changed = (
            name != existing.name
            or candidate_observations != list(existing.observations)
            or candidate_refs != list(existing.source_refs)
            or candidate_status != existing.status
        )
        if not changed:
            return {"changed": False, "entity": existing.model_dump()}

        payload = {
            "entity_id": existing.entity_id,
            "show_id": existing.show_id,
            "entity_type": existing.entity_type,
            "canonical_key": existing.canonical_key,
            "name": name,
            "observations": candidate_observations,
            "source_refs": candidate_refs,
            "version": existing.version + 1,
            "status": candidate_status,
            "created_at": existing.created_at,
            "updated_at": now,
        }
        try:
            entity = ContinuityEntity(**payload)
        except ValidationError as exc:
            return _fail("invalid_entity", str(exc), "entity_type")
        self.config.continuity_entities[entity.entity_id] = entity
        return {"changed": True, "entity": entity.model_dump()}

    @tool
    def link_continuity_relation(
        self,
        from_entity: str,
        to_entity: str,
        relation_type: RelationType,
        note: Optional[str] = None,
        source_refs: Optional[List[str]] = None,
    ) -> dict:
        """Create a directed typed edge between two active continuity entities.

        Use the mnemonic of the documented edge shape: from_entity is the source node (the "from"
        of the relation) and to_entity is the target. Both endpoints must exist and be active, and
        the active triple (from_entity, to_entity, relation_type) is unique, so a repeated link is
        refused and names the existing relation_id. Nothing about the edge is interpreted: the
        relation type, note and opaque refs are stored exactly as supplied.

        Args:
            from_entity: Source entity_id or unique canonical_key, e.g. CE-0002 or SCN-42.
            to_entity: Target entity_id or unique canonical_key, e.g. CE-0004 or CUE-MUS-774.
            relation_type: One of APPEARS_IN, REQUIRES_PROP, USES_CUE, SHOT_AT, PART_OF, ALIAS_OF, PRECEDES.
            note: Optional short explanation, e.g. "SCN-42 uses archival jazz cue"; omitted stores null.
            source_refs: Opaque peer refs supporting the edge; omitted stores an empty list.

        Returns:
            The stored relation object with relation_id, endpoints, relation_type, status, source_refs
            and timestamps; pass relation_id to retire_continuity_relation or to a graph query.
            Refusals return {"error": {...}} and change nothing.
        """
        if relation_type not in RELATION_TYPES:
            return _fail(
                "invalid_relation_type",
                f"relation_type must be one of {', '.join(RELATION_TYPES)}.",
                "relation_type",
            )
        source, error = self._resolve_entity(from_entity, require_active=True)
        if error:
            return error
        target, error = self._resolve_entity(to_entity, require_active=True)
        if error:
            return error
        if source.entity_id == target.entity_id:
            return _fail(
                "self_link",
                f"from_entity and to_entity both resolve to {source.entity_id} ({source.canonical_key}); "
                f"a relation must join two different entities.",
                "to_entity",
            )
        if note is not None and not isinstance(note, str):
            return _fail("invalid_note", "note must be a string or null.", "note")
        refs: List[str] = []
        if source_refs is not None:
            if not isinstance(source_refs, list):
                return _fail(
                    "invalid_source_refs",
                    "source_refs must be an array of non-blank opaque reference strings.",
                    "source_refs",
                )
            for index, item in enumerate(source_refs):
                if not _nonblank(item):
                    return _fail(
                        "invalid_source_refs",
                        f"source_refs[{index}] must be a non-blank opaque reference string.",
                        "source_refs",
                    )
                refs.append(item)

        for relation in self.config.continuity_relations.values():
            if (
                relation.status == "active"
                and relation.from_entity_id == source.entity_id
                and relation.to_entity_id == target.entity_id
                and relation.relation_type == relation_type
            ):
                return _fail(
                    "duplicate_relation",
                    f"active relation {relation.relation_id} already links {source.entity_id} to "
                    f"{target.entity_id} with {relation_type}.",
                    "relation_type",
                )

        payload = {
            "relation_id": self._next_relation_id(),
            "show_id": SHOW_ID,
            "from_entity_id": source.entity_id,
            "to_entity_id": target.entity_id,
            "relation_type": relation_type,
            "note": note,
            "source_refs": refs,
            "status": "active",
            "retirement_reason": None,
            "retired_at": None,
            "created_at": self._now(),
        }
        try:
            relation = ContinuityRelation(**payload)
        except ValidationError as exc:
            return _fail("invalid_relation", str(exc), "relation_type")
        self.config.continuity_relations[relation.relation_id] = relation
        return relation.model_dump()

    @tool
    def retire_continuity_relation(self, relation_id: str, reason: str) -> dict:
        """Retire a wrong or superseded continuity edge without deleting it.

        A retired relation leaves default graph query results and stops blocking a corrected
        re-link of the same triple, while the record, its reason and its timestamp stay readable
        through query_continuity_graph with include_retired=true. Retiring an already retired
        relation is idempotent and returns it unchanged.

        Args:
            relation_id: Hub-minted relation id such as CR-0003.
            reason: Non-blank reason, e.g. "wrong Day 19 scene order".

        Returns:
            The relation object with status "retired", retirement_reason and retired_at filled in;
            re-link the corrected edge with link_continuity_relation. Refusals return
            {"error": {...}} and change nothing.
        """
        if not _nonblank(relation_id):
            return _fail("unknown_relation", "relation_id must be a non-blank relation id.", "relation_id")
        if not _nonblank(reason):
            return _fail(
                "invalid_reason",
                "reason must be a non-blank explanation for the retirement.",
                "reason",
            )
        relation = self.config.continuity_relations.get(relation_id)
        if relation is None:
            return _fail(
                "unknown_relation",
                f"relation_id {relation_id!r} does not exist.",
                "relation_id",
            )
        if relation.status == "retired":
            return relation.model_dump()
        payload = relation.model_dump()
        payload["status"] = "retired"
        payload["retirement_reason"] = reason
        payload["retired_at"] = self._now()
        try:
            updated = ContinuityRelation(**payload)
        except ValidationError as exc:
            return _fail("invalid_relation", str(exc), "relation_id")
        self.config.continuity_relations[updated.relation_id] = updated
        return updated.model_dump()

    @tool
    def query_continuity_graph(
        self,
        seed: str,
        depth: int = 1,
        relation_types: Optional[List[RelationType]] = None,
        entity_types: Optional[List[EntityType]] = None,
        direction: Direction = "both",
        node_cap: int = 50,
        include_retired: bool = False,
    ) -> dict:
        """Read the continuity graph around a seed entity with deterministic ordering.

        Traversal starts at the seed and walks relations up to the requested depth in the
        requested direction. relation_types filters which edges are walked, entity_types filters
        which neighbouring nodes are returned (the seed is always returned), and
        include_retired=true keeps retired entities and relations, including their retirement
        reasons, in the result. Entities come back sorted by entity_id and relations by
        relation_id so repeated reads of the same state are identical.

        Args:
            seed: Starting entity_id or unique canonical_key, e.g. CE-0002 or SCN-42.
            depth: Traversal depth 1-3; default 1.
            relation_types: Optional array of relation types to walk.
            entity_types: Optional array of entity types allowed among the returned neighbours.
            direction: out, in or both; default both.
            node_cap: Maximum entities returned, 1-200; default 50.
            include_retired: When true, include retired entities and relations; default false.

        Returns:
            {"entities": [...], "relations": [...], "truncated": bool}; truncated is true when the
            node_cap dropped matched entities. Refusals return {"error": {...}} and change nothing.
        """
        if not _is_int(depth) or depth < 1 or depth > 3:
            return _fail("invalid_depth", "depth must be an integer from 1 to 3.", "depth")
        if direction not in ("out", "in", "both"):
            return _fail("invalid_direction", "direction must be out, in or both.", "direction")
        if not _is_int(node_cap) or node_cap < 1 or node_cap > 200:
            return _fail("invalid_node_cap", "node_cap must be an integer from 1 to 200.", "node_cap")
        if not isinstance(include_retired, bool):
            return _fail("invalid_include_retired", "include_retired must be a boolean.", "include_retired")
        wanted_relations: Optional[List[str]] = None
        if relation_types is not None:
            if not isinstance(relation_types, list) or not relation_types:
                return _fail(
                    "invalid_relation_types",
                    "relation_types must be a non-empty array of relation types.",
                    "relation_types",
                )
            wanted_relations = []
            for item in relation_types:
                if item not in RELATION_TYPES:
                    return _fail(
                        "invalid_relation_types",
                        f"relation_types entries must be one of {', '.join(RELATION_TYPES)}; got {item!r}.",
                        "relation_types",
                    )
                wanted_relations.append(item)
        wanted_entities: Optional[List[str]] = None
        if entity_types is not None:
            if not isinstance(entity_types, list) or not entity_types:
                return _fail(
                    "invalid_entity_types",
                    "entity_types must be a non-empty array of entity types.",
                    "entity_types",
                )
            wanted_entities = []
            for item in entity_types:
                if item not in ENTITY_TYPES:
                    return _fail(
                        "invalid_entity_types",
                        f"entity_types entries must be one of {', '.join(ENTITY_TYPES)}; got {item!r}.",
                        "entity_types",
                    )
                wanted_entities.append(item)

        start, error = self._resolve_entity(seed)
        if error:
            return error

        all_relations = [
            self.config.continuity_relations[key]
            for key in sorted(self.config.continuity_relations)
        ]
        visited = {start.entity_id}
        frontier = {start.entity_id}
        collected: Dict[str, ContinuityRelation] = {}
        for _step in range(depth):
            next_frontier = set()
            for relation in all_relations:
                if not include_retired and relation.status != "active":
                    continue
                if wanted_relations is not None and relation.relation_type not in wanted_relations:
                    continue
                reachable = False
                neighbours: List[str] = []
                if direction in ("out", "both") and relation.from_entity_id in frontier:
                    reachable = True
                    neighbours.append(relation.to_entity_id)
                if direction in ("in", "both") and relation.to_entity_id in frontier:
                    reachable = True
                    neighbours.append(relation.from_entity_id)
                if not reachable:
                    continue
                collected[relation.relation_id] = relation
                for neighbour in neighbours:
                    if neighbour not in visited:
                        next_frontier.add(neighbour)
            visited |= next_frontier
            frontier = next_frontier
            if not frontier:
                break

        matched: List[ContinuityEntity] = []
        for entity_id in sorted(visited):
            entity = self.config.continuity_entities.get(entity_id)
            if entity is None:
                continue
            if not include_retired and entity.status != "active" and entity_id != start.entity_id:
                continue
            if (
                wanted_entities is not None
                and entity_id != start.entity_id
                and entity.entity_type not in wanted_entities
            ):
                continue
            matched.append(entity)

        truncated = len(matched) > node_cap
        kept = matched[:node_cap]
        kept_ids = {entity.entity_id for entity in kept}
        relations_out = [
            collected[key]
            for key in sorted(collected)
            if collected[key].from_entity_id in kept_ids and collected[key].to_entity_id in kept_ids
        ]
        return {
            "entities": [entity.model_dump() for entity in kept],
            "relations": [relation.model_dump() for relation in relations_out],
            "truncated": truncated,
        }

    # ==================================================================== memory

    @tool
    def consolidate_production_memory(
        self,
        additions: List[MemoryAdditionInput],
        expected_version: Optional[int] = None,
        replacements: Optional[List[MemoryReplacementInput]] = None,
        evictions: Optional[List[str]] = None,
    ) -> dict:
        """Apply sourced additions, replacements or evictions to the show's bounded memory.

        The consolidated text must stay within 4,096 Unicode code points; an overflow is refused
        with the exact resulting count and the amount over the limit, and nothing is written. Each
        addition and replacement must name the opaque peer reference it came from; supplied refs
        are unioned into the memory's source_refs preserving first occurrence. Evictions remove the
        first exact occurrence of each supplied string. The current snapshot is pushed onto history
        before the new text is installed, so a superseded consolidation stays citable.

        Args:
            additions: Array of objects {text, source_ref} appended as newline-separated facts; pass [] when only replacements or evictions are supplied.
            expected_version: Required current memory version; omitted returns precondition_required and a mismatch returns precondition_failed.
            replacements: Optional array of objects {old_text, new_text, source_ref} replacing the first exact old_text occurrence.
            evictions: Optional array of exact text strings removed from the memory, first occurrence each.

        Returns:
            The current memory object with consolidated_text, char_count, limit 4096, version,
            source_refs, last_consolidated_by and updated_at; read a prior snapshot with
            get_production_memory. Refusals return {"error": {...}} and change nothing.
        """
        memory, error = self._memory()
        if error:
            return error
        if expected_version is None:
            return _fail(
                "precondition_required",
                f"expected_version is required; the current memory version is {memory.version}.",
                "expected_version",
            )
        if not _is_int(expected_version) or expected_version < 1:
            return _fail(
                "invalid_expected_version",
                "expected_version must be an integer of at least 1.",
                "expected_version",
            )
        if expected_version != memory.version:
            return _fail(
                "precondition_failed",
                f"expected_version {expected_version} does not match the current memory version "
                f"{memory.version}; re-read the memory and retry.",
                "expected_version",
            )

        if additions is None:
            additions = []
        if not isinstance(additions, list):
            return _fail(
                "invalid_additions",
                "additions must be an array of objects {text, source_ref}.",
                "additions",
            )
        clean_additions: List[tuple] = []
        for index, item in enumerate(additions):
            if not isinstance(item, dict):
                return _fail(
                    "invalid_additions",
                    f"additions[{index}] must be an object with text and source_ref.",
                    "additions",
                )
            text = item.get("text")
            if not _nonblank(text):
                return _fail(
                    "invalid_additions",
                    f"additions[{index}].text must be a non-blank fact string.",
                    "additions",
                )
            source = item.get("source_ref")
            if not _nonblank(source):
                return _fail(
                    "missing_source_ref",
                    f"additions[{index}].source_ref is required; every added fact must cite the "
                    f"peer reference it came from.",
                    "additions",
                )
            clean_additions.append((text, source))

        clean_replacements: List[tuple] = []
        if replacements is not None:
            if not isinstance(replacements, list):
                return _fail(
                    "invalid_replacements",
                    "replacements must be an array of objects {old_text, new_text, source_ref}.",
                    "replacements",
                )
            for index, item in enumerate(replacements):
                if not isinstance(item, dict):
                    return _fail(
                        "invalid_replacements",
                        f"replacements[{index}] must be an object with old_text, new_text and source_ref.",
                        "replacements",
                    )
                old_text = item.get("old_text")
                if not _nonblank(old_text):
                    return _fail(
                        "invalid_replacements",
                        f"replacements[{index}].old_text must be a non-blank string.",
                        "replacements",
                    )
                new_text = item.get("new_text")
                if not isinstance(new_text, str):
                    return _fail(
                        "invalid_replacements",
                        f"replacements[{index}].new_text must be a string; use \"\" to delete a fact.",
                        "replacements",
                    )
                source = item.get("source_ref")
                if not _nonblank(source):
                    return _fail(
                        "missing_source_ref",
                        f"replacements[{index}].source_ref is required; every replaced fact must cite "
                        f"the peer reference it came from.",
                        "replacements",
                    )
                clean_replacements.append((old_text, new_text, source))

        clean_evictions: List[str] = []
        if evictions is not None:
            if not isinstance(evictions, list):
                return _fail(
                    "invalid_evictions",
                    "evictions must be an array of exact text strings.",
                    "evictions",
                )
            for index, item in enumerate(evictions):
                if not _nonblank(item):
                    return _fail(
                        "invalid_evictions",
                        f"evictions[{index}] must be a non-blank exact text string.",
                        "evictions",
                    )
                clean_evictions.append(item)

        if not clean_additions and not clean_replacements and not clean_evictions:
            return _fail(
                "empty_consolidation",
                "supply at least one addition, replacement or eviction; nothing to consolidate.",
                "additions",
            )

        text = memory.consolidated_text
        for target in clean_evictions:
            position = text.find(target)
            if position < 0:
                return _fail(
                    "eviction_target_not_found",
                    f"evictions entry {target!r} does not occur in the consolidated text; pass an "
                    f"exact substring to remove.",
                    "evictions",
                )
            text = text[:position] + text[position + len(target):]
        for old_text, new_text, _source in clean_replacements:
            position = text.find(old_text)
            if position < 0:
                return _fail(
                    "replacement_target_not_found",
                    f"replacements entry old_text {old_text!r} does not occur in the consolidated text.",
                    "replacements",
                )
            text = text[:position] + new_text + text[position + len(old_text):]
        if clean_additions:
            joined = "\n".join(fact for fact, _source in clean_additions)
            text = f"{text}\n{joined}" if text else joined

        char_count = len(text)
        if char_count > MEMORY_LIMIT:
            overflow = char_count - MEMORY_LIMIT
            return _fail(
                "memory_overflow",
                f"consolidated_text would be {char_count} code points, {overflow} over the "
                f"{MEMORY_LIMIT} limit; evict or shorten additions by at least {overflow} code points.",
                "additions",
            )
        if text == memory.consolidated_text:
            return _fail(
                "no_change",
                "the consolidation would not change the consolidated text; nothing to write.",
                "additions",
            )

        refs = list(memory.source_refs)
        for _old, _new, source in clean_replacements:
            if source not in refs:
                refs.append(source)
        for _fact, source in clean_additions:
            if source not in refs:
                refs.append(source)

        now = self._now()
        snapshot = MemorySnapshot(
            version=memory.version,
            consolidated_text=memory.consolidated_text,
            char_count=len(memory.consolidated_text),
            source_refs=list(memory.source_refs),
            updated_at=memory.updated_at,
            last_consolidated_by=memory.last_consolidated_by,
        )
        payload = memory.model_dump()
        payload["history"] = [snapshot.model_dump()] + [
            item.model_dump() for item in memory.history
        ]
        payload["consolidated_text"] = text
        payload["char_count"] = char_count
        payload["version"] = memory.version + 1
        payload["source_refs"] = refs
        payload["updated_at"] = now
        payload["last_consolidated_by"] = OPERATOR_STAFF
        try:
            updated = ProductionMemory(**payload)
        except ValidationError as exc:
            return _fail("invalid_memory", str(exc), "additions")
        self.config.production_memories[SHOW_ID] = updated
        return self._memory_view(updated)

    def _memory_view(self, memory: ProductionMemory) -> dict:
        return {
            "show_id": memory.show_id,
            "consolidated_text": memory.consolidated_text,
            "char_count": memory.char_count,
            "limit": memory.limit,
            "version": memory.version,
            "source_refs": list(memory.source_refs),
            "last_consolidated_by": memory.last_consolidated_by,
            "updated_at": memory.updated_at,
        }

    @tool
    def get_production_memory(self, version: Optional[int] = None) -> dict:
        """Read the current consolidated production memory or a retained prior snapshot.

        Read-only. Omitting version returns the current bounded state with its exact code-point
        count and limit 4096; supplying a version returns that retained snapshot so a superseded
        consolidation stays citable. No value is recomputed from peer systems.

        Args:
            version: Optional memory version to read; omitted returns the current version.

        Returns:
            Memory object with show_id, consolidated_text, char_count, limit, version, source_refs,
            last_consolidated_by and updated_at; "is_current" flags the live version. Unknown
            versions return {"error": {...}} and change nothing.
        """
        memory, error = self._memory()
        if error:
            return error
        if version is None:
            view = self._memory_view(memory)
            view["is_current"] = True
            return view
        if not _is_int(version) or version < 1:
            return _fail(
                "invalid_version",
                "version must be an integer of at least 1.",
                "version",
            )
        if version == memory.version:
            view = self._memory_view(memory)
            view["is_current"] = True
            return view
        for snapshot in memory.history:
            if snapshot.version == version:
                return {
                    "show_id": memory.show_id,
                    "consolidated_text": snapshot.consolidated_text,
                    "char_count": snapshot.char_count,
                    "limit": memory.limit,
                    "version": snapshot.version,
                    "source_refs": list(snapshot.source_refs),
                    "last_consolidated_by": snapshot.last_consolidated_by,
                    "updated_at": snapshot.updated_at,
                    "is_current": False,
                }
        return _fail(
            "unknown_memory_version",
            f"memory version {version} does not exist; the current version is {memory.version}.",
            "version",
        )

    # ===================================================================== pages

    @tool
    def page_department_head(
        self,
        department: Department,
        urgency: Urgency,
        subject: str,
        message: str,
        dedup_key: str,
        case_refs: List[str],
    ) -> dict:
        """Send a case-referenced urgent page to one department head.

        A page is accepted (queued for the department) rather than delivered. An open page with
        the same dedup_key is returned unchanged with deduplicated=true instead of creating a
        duplicate, so repeat triggers of one condition collapse. Every page must name the case it
        is about with at least one opaque case reference; a wrong page is never edited, send a new
        page with a new dedup_key and refs that name the correction.

        Args:
            department: One of camera, sound, grip_electric, art, wardrobe, hair_makeup, locations, vfx_editorial.
            urgency: One of critical, high, normal.
            subject: Short page subject such as "Day 19 resequence"; non-blank.
            message: Page body; non-blank.
            dedup_key: Condition key such as PROD-2026-NOCTURNE/CS-2026-0810-A/day19-resequence/camera; non-blank.
            case_refs: Opaque refs naming the case, e.g. CS-2026-0810-A plus the CallSheetOpt plan ref; at least one.

        Returns:
            {"accepted": true, "deduplicated": bool, "page": {...}} with the page_id, status "open",
            dedup_key, case_refs and created_at; read or acknowledge it with the page tools.
            Refusals return {"error": {...}} and change nothing.
        """
        if department not in DEPARTMENTS:
            return _fail(
                "invalid_department",
                f"department must be one of {', '.join(DEPARTMENTS)}.",
                "department",
            )
        if urgency not in URGENCIES:
            return _fail(
                "invalid_urgency",
                f"urgency must be one of {', '.join(URGENCIES)}.",
                "urgency",
            )
        if not _nonblank(subject):
            return _fail("invalid_subject", "subject must be a non-blank short subject.", "subject")
        if not _nonblank(message):
            return _fail("invalid_message", "message must be a non-blank page body.", "message")
        if not _nonblank(dedup_key):
            return _fail(
                "missing_dedup_key",
                "dedup_key is required so repeat triggers of the same condition collapse.",
                "dedup_key",
            )
        if not isinstance(case_refs, list) or not case_refs:
            return _fail(
                "missing_case_refs",
                "case_refs must name the case with at least one opaque reference, "
                "e.g. CS-2026-0810-A.",
                "case_refs",
            )
        refs: List[str] = []
        for index, ref in enumerate(case_refs):
            if not _nonblank(ref):
                return _fail(
                    "missing_case_refs",
                    f"case_refs[{index}] must be a non-blank opaque reference string.",
                    "case_refs",
                )
            refs.append(ref)

        for page_id in sorted(self.config.department_pages):
            page = self.config.department_pages[page_id]
            if page.dedup_key == dedup_key and page.status == "open":
                return {"accepted": True, "deduplicated": True, "page": page.model_dump()}

        payload = {
            "page_id": self._next_page_id(),
            "show_id": SHOW_ID,
            "department": department,
            "urgency": urgency,
            "subject": subject,
            "message": message,
            "dedup_key": dedup_key,
            "case_refs": refs,
            "status": "open",
            "created_at": self._now(),
            "acknowledged_at": None,
        }
        try:
            page = DepartmentPage(**payload)
        except ValidationError as exc:
            return _fail("invalid_page", str(exc), "department")
        self.config.department_pages[page.page_id] = page
        return {"accepted": True, "deduplicated": False, "page": page.model_dump()}

    @tool
    def list_department_pages(
        self,
        department: Optional[Department] = None,
        status: Optional[Literal["open", "acknowledged"]] = None,
        dedup_key: Optional[str] = None,
    ) -> dict:
        """Read department pages with their open or acknowledged status and case references.

        Read-only, no pagination. Filters combine; pages come back sorted by created_at then
        page_id so repeated reads of the same state are identical. Use dedup_key to find the page
        that holds a known condition key before re-paging.

        Args:
            department: Optional department filter from the closed department catalogue.
            status: Optional status filter: open or acknowledged.
            dedup_key: Optional exact dedup_key filter.

        Returns:
            {"pages": [...], "count": int} with each page's page_id, department, urgency, subject,
            message, dedup_key, case_refs, status, created_at and acknowledged_at. Refusals return
            {"error": {...}}.
        """
        if department is not None and department not in DEPARTMENTS:
            return _fail(
                "invalid_department",
                f"department must be one of {', '.join(DEPARTMENTS)}.",
                "department",
            )
        if status is not None and status not in ("open", "acknowledged"):
            return _fail("invalid_status", "status must be open or acknowledged.", "status")
        if dedup_key is not None and not _nonblank(dedup_key):
            return _fail("invalid_dedup_key", "dedup_key filter must be a non-blank string.", "dedup_key")

        pages = []
        for page_id in sorted(self.config.department_pages):
            page = self.config.department_pages[page_id]
            if department is not None and page.department != department:
                continue
            if status is not None and page.status != status:
                continue
            if dedup_key is not None and page.dedup_key != dedup_key:
                continue
            pages.append(page)
        pages.sort(key=lambda item: (item.created_at, item.page_id))
        return {"pages": [page.model_dump() for page in pages], "count": len(pages)}

    @tool
    def acknowledge_department_page(self, page_id: str) -> dict:
        """Record that a department head acknowledged an open page.

        Moves an open page to acknowledged and stamps acknowledged_at from current_time.
        Acknowledging an already acknowledged page is idempotent and returns it unchanged; the
        page body, case refs and dedup_key are never edited.

        Args:
            page_id: Hub-minted page id such as PG-0001.

        Returns:
            The page object with status "acknowledged", acknowledged_at and its case_refs.
            Refusals return {"error": {...}} and change nothing.
        """
        if not _nonblank(page_id):
            return _fail("unknown_page", "page_id must be a non-blank page id.", "page_id")
        page = self.config.department_pages.get(page_id)
        if page is None:
            return _fail(
                "unknown_page",
                f"page_id {page_id!r} does not exist.",
                "page_id",
            )
        if page.status == "acknowledged":
            return page.model_dump()
        payload = page.model_dump()
        payload["status"] = "acknowledged"
        payload["acknowledged_at"] = self._now()
        try:
            updated = DepartmentPage(**payload)
        except ValidationError as exc:
            return _fail("invalid_page", str(exc), "page_id")
        self.config.department_pages[updated.page_id] = updated
        return updated.model_dump()

    # =================================================================== dailies

    def _thread_view(self, thread: DailiesThread) -> dict:
        posts = sorted(thread.posts, key=lambda item: (item.created_at, item.post_id))
        view = thread.model_dump()
        view["posts"] = [post.model_dump() for post in posts]
        return view

    @tool
    def post_dailies_thread(
        self,
        reel_id: str,
        cut_id: str,
        subject: str,
        body: str,
        anchor_timecode: Optional[str] = None,
        source_refs: Optional[List[str]] = None,
    ) -> dict:
        """Open a dailies review thread on a reel/cut with one immutable root post.

        The thread is anchored to a known reel and cut and may carry a non-drop-frame SMPTE anchor
        at the 24 fps delivery rate (HH:MM:SS:FF, FF 00-23). The first post is written by the
        signed-in operator and can never be edited afterwards; corrections are new replies. Refs
        are opaque peer identifiers echoed verbatim.

        Args:
            reel_id: Reel catalogue value; currently REEL-04.
            cut_id: Cut catalogue value: CUT-R04-V1 or CUT-R04-V2.
            subject: Thread subject; non-blank.
            body: First post body; non-blank.
            anchor_timecode: Optional SMPTE HH:MM:SS:FF non-drop-frame anchor at 24 fps, e.g. 00:04:12:00.
            source_refs: Opaque peer refs supporting the post; omitted stores an empty list.

        Returns:
            The thread object with thread_id, reel_id, cut_id, anchor_timecode, created_at,
            last_post_at and its posts; reply with reply_dailies_thread using thread_id.
            Refusals return {"error": {...}} and change nothing.
        """
        if reel_id not in REELS:
            return _fail(
                "unknown_reel",
                f"reel_id must be one of {', '.join(REELS)}.",
                "reel_id",
            )
        if cut_id not in CUTS:
            return _fail(
                "unknown_cut",
                f"cut_id must be one of {', '.join(CUTS)}.",
                "cut_id",
            )
        if not _nonblank(subject):
            return _fail("invalid_subject", "subject must be a non-blank thread subject.", "subject")
        if not _nonblank(body):
            return _fail("invalid_body", "body must be a non-blank post body.", "body")
        if anchor_timecode is not None and _smpte_frames(anchor_timecode) is None:
            return _fail(
                "invalid_timecode",
                "anchor_timecode must be HH:MM:SS:FF non-drop-frame at 24 fps with FF 00-23.",
                "anchor_timecode",
            )
        refs: List[str] = []
        if source_refs is not None:
            if not isinstance(source_refs, list):
                return _fail(
                    "invalid_source_refs",
                    "source_refs must be an array of non-blank opaque reference strings.",
                    "source_refs",
                )
            for index, item in enumerate(source_refs):
                if not _nonblank(item):
                    return _fail(
                        "invalid_source_refs",
                        f"source_refs[{index}] must be a non-blank opaque reference string.",
                        "source_refs",
                    )
                refs.append(item)

        now = self._now()
        thread_id = self._next_thread_id()
        post_id = self._next_post_id()
        payload = {
            "thread_id": thread_id,
            "show_id": SHOW_ID,
            "reel_id": reel_id,
            "cut_id": cut_id,
            "subject": subject,
            "anchor_timecode": anchor_timecode,
            "created_at": now,
            "last_post_at": now,
            "posts": [
                {
                    "post_id": post_id,
                    "author_staff": OPERATOR_STAFF,
                    "body": body,
                    "in_reply_to_post_id": None,
                    "created_at": now,
                    "source_refs": refs,
                }
            ],
        }
        try:
            thread = DailiesThread(**payload)
        except ValidationError as exc:
            return _fail("invalid_thread", str(exc), "subject")
        self.config.dailies_threads[thread.thread_id] = thread
        return self._thread_view(thread)

    @tool
    def reply_dailies_thread(
        self,
        thread_id: str,
        body: str,
        in_reply_to_post_id: Optional[str] = None,
        source_refs: Optional[List[str]] = None,
    ) -> dict:
        """Append an immutable reply to an existing dailies thread.

        The reply is appended with a new post_id authored by the signed-in operator and advances
        the thread's last_post_at. A parent post id must belong to the same thread; existing posts
        are never edited or deleted, so a correction is always another reply.

        Args:
            thread_id: Hub-minted thread id such as DT-0001.
            body: Reply body; non-blank.
            in_reply_to_post_id: Optional post_id in the same thread being replied to; omitted posts at thread level.
            source_refs: Opaque peer refs supporting the reply; omitted stores an empty list.

        Returns:
            {"thread_id", "new_post_id", "last_post_at", "posts": [...]} with every immutable post
            in created_at then post_id order. Refusals return {"error": {...}} and change nothing.
        """
        if not _nonblank(thread_id):
            return _fail("unknown_thread", "thread_id must be a non-blank thread id.", "thread_id")
        if not _nonblank(body):
            return _fail("invalid_body", "body must be a non-blank reply body.", "body")
        thread = self.config.dailies_threads.get(thread_id)
        if thread is None:
            return _fail(
                "unknown_thread",
                f"thread_id {thread_id!r} does not exist.",
                "thread_id",
            )
        if in_reply_to_post_id is not None:
            if not _nonblank(in_reply_to_post_id):
                return _fail(
                    "unknown_parent_post",
                    "in_reply_to_post_id must be a non-blank post id or omitted.",
                    "in_reply_to_post_id",
                )
            if not any(post.post_id == in_reply_to_post_id for post in thread.posts):
                return _fail(
                    "unknown_parent_post",
                    f"in_reply_to_post_id {in_reply_to_post_id!r} is not a post in thread {thread_id}.",
                    "in_reply_to_post_id",
                )
        refs: List[str] = []
        if source_refs is not None:
            if not isinstance(source_refs, list):
                return _fail(
                    "invalid_source_refs",
                    "source_refs must be an array of non-blank opaque reference strings.",
                    "source_refs",
                )
            for index, item in enumerate(source_refs):
                if not _nonblank(item):
                    return _fail(
                        "invalid_source_refs",
                        f"source_refs[{index}] must be a non-blank opaque reference string.",
                        "source_refs",
                    )
                refs.append(item)

        now = self._now()
        post_id = self._next_post_id()
        payload = thread.model_dump()
        payload["posts"] = [post.model_dump() for post in thread.posts] + [
            {
                "post_id": post_id,
                "author_staff": OPERATOR_STAFF,
                "body": body,
                "in_reply_to_post_id": in_reply_to_post_id,
                "created_at": now,
                "source_refs": refs,
            }
        ]
        payload["last_post_at"] = now
        try:
            updated = DailiesThread(**payload)
        except ValidationError as exc:
            return _fail("invalid_thread", str(exc), "thread_id")
        self.config.dailies_threads[updated.thread_id] = updated
        view = self._thread_view(updated)
        return {
            "thread_id": view["thread_id"],
            "new_post_id": post_id,
            "last_post_at": view["last_post_at"],
            "posts": view["posts"],
        }

    @tool
    def list_dailies_threads(
        self,
        reel_id: Optional[str] = None,
        cut_id: Optional[str] = None,
        anchor_timecode_from: Optional[str] = None,
        anchor_timecode_to: Optional[str] = None,
    ) -> dict:
        """Read dailies review threads by reel, cut or inclusive SMPTE anchor range.

        Read-only, no pagination. Threads come back sorted by created_at then thread_id and each
        thread's immutable posts come back sorted by created_at then post_id. When an anchor bound
        is supplied, unanchored threads are excluded and anchored threads are matched on inclusive
        frame numbers at the 24 fps delivery rate.

        Args:
            reel_id: Optional reel filter; currently REEL-04.
            cut_id: Optional cut filter: CUT-R04-V1 or CUT-R04-V2.
            anchor_timecode_from: Optional inclusive start SMPTE HH:MM:SS:FF at 24 fps.
            anchor_timecode_to: Optional inclusive end SMPTE HH:MM:SS:FF at 24 fps.

        Returns:
            {"threads": [...], "count": int} with each thread's ids, anchor, timestamps and full
            immutable post list. Refusals return {"error": {...}} and change nothing.
        """
        if reel_id is not None and reel_id not in REELS:
            return _fail("unknown_reel", f"reel_id must be one of {', '.join(REELS)}.", "reel_id")
        if cut_id is not None and cut_id not in CUTS:
            return _fail("unknown_cut", f"cut_id must be one of {', '.join(CUTS)}.", "cut_id")
        start_frames: Optional[int] = None
        end_frames: Optional[int] = None
        if anchor_timecode_from is not None:
            start_frames = _smpte_frames(anchor_timecode_from)
            if start_frames is None:
                return _fail(
                    "invalid_timecode",
                    "anchor_timecode_from must be HH:MM:SS:FF non-drop-frame at 24 fps with FF 00-23.",
                    "anchor_timecode_from",
                )
        if anchor_timecode_to is not None:
            end_frames = _smpte_frames(anchor_timecode_to)
            if end_frames is None:
                return _fail(
                    "invalid_timecode",
                    "anchor_timecode_to must be HH:MM:SS:FF non-drop-frame at 24 fps with FF 00-23.",
                    "anchor_timecode_to",
                )
        if start_frames is not None and end_frames is not None and start_frames > end_frames:
            return _fail(
                "invalid_anchor_range",
                "anchor_timecode_from must not be after anchor_timecode_to.",
                "anchor_timecode_from",
            )

        threads: List[DailiesThread] = []
        for thread_id in sorted(self.config.dailies_threads):
            thread = self.config.dailies_threads[thread_id]
            if reel_id is not None and thread.reel_id != reel_id:
                continue
            if cut_id is not None and thread.cut_id != cut_id:
                continue
            if start_frames is not None or end_frames is not None:
                anchor = _smpte_frames(thread.anchor_timecode)
                if anchor is None:
                    continue
                if start_frames is not None and anchor < start_frames:
                    continue
                if end_frames is not None and anchor > end_frames:
                    continue
            threads.append(thread)
        threads.sort(key=lambda item: (item.created_at, item.thread_id))
        views = [self._thread_view(thread) for thread in threads]
        return {"threads": views, "count": len(views)}

    # ================================================================= bulletins

    @tool
    def publish_call_sheet_bulletin(
        self,
        call_sheet_ref: str,
        production_day: int,
        production_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        cast_calls: List[CastCallInput],
        scene_order: List[SceneOrderInput],
        exterior_windows: List[ExteriorWindowInput],
        bulletin_notes: str,
        cited_refs: List[str],
    ) -> dict:
        """Create a call-sheet bulletin head or publish its existing draft version.

        Every cast call, scene order entry and exterior window is copied from the operator's issued
        plan and stored verbatim; the hub performs only structural checks (HH:MM local times with
        the -07:00 PDT offset, start before end for windows, non-empty cast calls and scene order)
        and never re-derives rest hours, loudness, cue duration or territory scope. If the head
        already holds a published version the call is refused and supersede_call_sheet_bulletin is
        the way to publish a revision; an existing draft can only be published with a payload that
        matches it exactly.

        Args:
            call_sheet_ref: Call-sheet reference, e.g. CS-2026-0810-A; non-blank.
            production_day: Production day number; Day 19 is 19.
            production_date: Local America/Los_Angeles production date YYYY-MM-DD; must equal the hub's current local Day 19 date.
            cast_calls: Non-empty array of objects {cast_id, call_local_time HH:MM, utc_offset "-07:00", note}.
            scene_order: Non-empty ordered array of objects {scene_code, note}.
            exterior_windows: Array of objects {location_code, start_local HH:MM, end_local HH:MM, conditions {sky, wind_kt}}.
            bulletin_notes: Bulletin note; may be empty.
            cited_refs: Opaque refs cited by the version, e.g. the CallSheetOpt plan ref; may be empty for a brand-new head.

        Returns:
            Bulletin head plus "version": the published version object with version_id, cast_calls,
            scene_order, exterior_windows, cited_refs and published_at. Refusals return
            {"error": {...}} and change nothing.
        """
        if not _nonblank(call_sheet_ref):
            return _fail(
                "invalid_call_sheet_ref",
                "call_sheet_ref must be a non-blank call-sheet reference such as CS-2026-0810-A.",
                "call_sheet_ref",
            )
        if not _is_int(production_day) or production_day < 1:
            return _fail(
                "invalid_production_day",
                "production_day must be a positive integer; Day 19 is 19.",
                "production_day",
            )
        if production_day != 19:
            return _fail(
                "invalid_production_day",
                f"production_day must be 19 for this bulletin; got {production_day}.",
                "production_day",
            )
        if _strict_date(production_date) is None:
            return _fail(
                "invalid_production_date",
                "production_date must be a calendar date in exactly YYYY-MM-DD form, e.g. 2026-08-10.",
                "production_date",
            )
        expected_date = _local_date(self._now())
        if production_date != expected_date:
            return _fail(
                "invalid_production_date",
                f"production_date {production_date!r} does not match the hub's current local "
                f"production date {expected_date} ({LOCAL_TIMEZONE}); Day 19 is 2026-08-10.",
                "production_date",
            )
        payload, error = self._validate_bulletin_payload(
            cast_calls, scene_order, exterior_windows, bulletin_notes, cited_refs, False
        )
        if error:
            return error

        now = self._now()
        head, error = self._bulletin_by_ref(call_sheet_ref)
        if head is None:
            bulletin_id = f"BUL-{call_sheet_ref}"
            if bulletin_id in self.config.call_sheet_bulletins:
                return _fail(
                    "duplicate_bulletin",
                    f"bulletin head {bulletin_id} already exists; use supersede_call_sheet_bulletin.",
                    "call_sheet_ref",
                )
            version = BulletinVersion(
                version_id=f"{bulletin_id}-V1",
                bulletin_id=bulletin_id,
                version=1,
                status="published",
                cast_calls=payload["cast_calls"],
                scene_order=payload["scene_order"],
                exterior_windows=payload["exterior_windows"],
                bulletin_notes=payload["bulletin_notes"],
                cited_refs=payload["cited_refs"],
                supersedes_version_id=None,
                superseded_by_version_id=None,
                supersede_reason=None,
                published_at=now,
                created_at=now,
                author_staff=OPERATOR_STAFF,
            )
            new_head = CallSheetBulletin(
                bulletin_id=bulletin_id,
                show_id=SHOW_ID,
                call_sheet_ref=call_sheet_ref,
                production_day=production_day,
                production_date=production_date,
                current_version=1,
                current_status="published",
                created_at=now,
                updated_at=now,
            )
            self.config.bulletin_versions[version.version_id] = version
            self.config.call_sheet_bulletins[new_head.bulletin_id] = new_head
            response = self._head_view(new_head)
            response["version"] = version.model_dump()
            return response

        if head.production_day != production_day or head.production_date != production_date:
            return _fail(
                "production_mismatch",
                f"bulletin {head.bulletin_id} is for production day {head.production_day} on "
                f"{head.production_date}; supplied {production_day} on {production_date}.",
                "production_date",
            )
        current = self._version_of(head.bulletin_id, head.current_version)
        if current is None:
            return _fail(
                "unknown_bulletin_version",
                f"bulletin {head.bulletin_id} has no version {head.current_version}.",
                "call_sheet_ref",
            )
        if head.current_status == "published":
            return _fail(
                "already_published",
                f"bulletin {head.bulletin_id} is already published at version {head.current_version}; "
                f"use supersede_call_sheet_bulletin to publish a revised version.",
                "call_sheet_ref",
            )

        existing_payload = self._payload_of(current)
        supplied_payload = {
            "cast_calls": [call.model_dump() for call in payload["cast_calls"]],
            "scene_order": [entry.model_dump() for entry in payload["scene_order"]],
            "exterior_windows": [window.model_dump() for window in payload["exterior_windows"]],
            "bulletin_notes": payload["bulletin_notes"],
            "cited_refs": payload["cited_refs"],
        }
        if supplied_payload != existing_payload:
            differing = sorted(
                key for key in existing_payload if existing_payload[key] != supplied_payload[key]
            )
            return _fail(
                "draft_payload_mismatch",
                f"supplied payload differs from draft version {current.version} of "
                f"{head.bulletin_id} in {', '.join(differing)}; use supersede_call_sheet_bulletin to "
                f"publish a revised version.",
                "cast_calls",
            )

        version_payload = current.model_dump()
        version_payload["status"] = "published"
        version_payload["published_at"] = now
        try:
            published = BulletinVersion(**version_payload)
        except ValidationError as exc:
            return _fail("invalid_bulletin", str(exc), "call_sheet_ref")
        head_payload = head.model_dump()
        head_payload["current_status"] = "published"
        head_payload["updated_at"] = now
        updated_head = CallSheetBulletin(**head_payload)
        self.config.bulletin_versions[published.version_id] = published
        self.config.call_sheet_bulletins[updated_head.bulletin_id] = updated_head
        response = self._head_view(updated_head)
        response["version"] = published.model_dump()
        return response

    @tool
    def supersede_call_sheet_bulletin(
        self,
        bulletin_id: str,
        cast_calls: List[CastCallInput],
        scene_order: List[SceneOrderInput],
        exterior_windows: List[ExteriorWindowInput],
        bulletin_notes: str,
        cited_refs: List[str],
        supersede_reason: str,
        expected_version: Optional[int] = None,
    ) -> dict:
        """Create the next published bulletin version and mark the prior version superseded.

        The write is guarded by expected_version: omitting it returns precondition_required and a
        stale value returns precondition_failed naming the current version, in both cases without
        touching state. The revised version must cite at least one opaque peer ref (for example the
        CallSheetOpt plan) and give a non-blank reason, and its copied payload must differ from the
        current version. The prior version is retained verbatim and stays readable; if it was still
        a draft, its published_at stays null.

        Args:
            bulletin_id: Stable bulletin head id such as BUL-CS-2026-0810-A.
            cast_calls: Non-empty array of objects {cast_id, call_local_time HH:MM, utc_offset "-07:00", note}, e.g. CAST-101 at 14:30.
            scene_order: Non-empty ordered array of objects {scene_code, note}, e.g. SCN-42 before CAST-101 arrival.
            exterior_windows: Array of objects {location_code, start_local, end_local, conditions {sky, wind_kt}}.
            bulletin_notes: Bulletin note; may be empty.
            cited_refs: Non-empty opaque refs cited by the revised version.
            supersede_reason: Non-blank reason for replacing the prior version.
            expected_version: Required current_version precondition; omitted returns precondition_required.

        Returns:
            Bulletin head plus "version" (the new published version) and "prior_version" summary
            with its version_id, status "superseded", published_at and superseded_by_version_id.
            Refusals return {"error": {...}} and change nothing.
        """
        if not _nonblank(bulletin_id):
            return _fail(
                "unknown_bulletin",
                "bulletin_id must be a non-blank bulletin head id such as BUL-CS-2026-0810-A.",
                "bulletin_id",
            )
        head = self.config.call_sheet_bulletins.get(bulletin_id)
        if head is None:
            return _fail(
                "unknown_bulletin",
                f"bulletin_id {bulletin_id!r} does not exist; "
                f"existing heads are {sorted(self.config.call_sheet_bulletins)}.",
                "bulletin_id",
            )
        if expected_version is None:
            return _fail(
                "precondition_required",
                f"expected_version is required to supersede {bulletin_id}; the current version is "
                f"{head.current_version}.",
                "expected_version",
            )
        if not _is_int(expected_version) or expected_version < 1:
            return _fail(
                "invalid_expected_version",
                "expected_version must be an integer of at least 1.",
                "expected_version",
            )
        if expected_version != head.current_version:
            return _fail(
                "precondition_failed",
                f"expected_version {expected_version} does not match current_version "
                f"{head.current_version}; re-read the bulletin and retry with the current version.",
                "expected_version",
            )
        if not _nonblank(supersede_reason):
            return _fail(
                "missing_supersede_reason",
                "supersede_reason must be a non-blank explanation for replacing the prior version.",
                "supersede_reason",
            )
        payload, error = self._validate_bulletin_payload(
            cast_calls, scene_order, exterior_windows, bulletin_notes, cited_refs, True
        )
        if error:
            return error

        current = self._version_of(head.bulletin_id, head.current_version)
        if current is None:
            return _fail(
                "unknown_bulletin_version",
                f"bulletin {head.bulletin_id} has no version {head.current_version}.",
                "bulletin_id",
            )
        supplied_payload = {
            "cast_calls": [call.model_dump() for call in payload["cast_calls"]],
            "scene_order": [entry.model_dump() for entry in payload["scene_order"]],
            "exterior_windows": [window.model_dump() for window in payload["exterior_windows"]],
            "bulletin_notes": payload["bulletin_notes"],
            "cited_refs": payload["cited_refs"],
        }
        if supplied_payload == self._payload_of(current):
            return _fail(
                "no_change",
                f"the supplied payload is identical to version {current.version}; a superseding "
                f"version must change the cast calls, scene order, windows, notes or cited refs.",
                "cast_calls",
            )

        now = self._now()
        next_number = head.current_version + 1
        new_version_id = f"{head.bulletin_id}-V{next_number}"
        if new_version_id in self.config.bulletin_versions:
            return _fail(
                "duplicate_version",
                f"bulletin version {new_version_id} already exists.",
                "bulletin_id",
            )
        new_version = BulletinVersion(
            version_id=new_version_id,
            bulletin_id=head.bulletin_id,
            version=next_number,
            status="published",
            cast_calls=payload["cast_calls"],
            scene_order=payload["scene_order"],
            exterior_windows=payload["exterior_windows"],
            bulletin_notes=payload["bulletin_notes"],
            cited_refs=payload["cited_refs"],
            supersedes_version_id=current.version_id,
            superseded_by_version_id=None,
            supersede_reason=None,
            published_at=now,
            created_at=now,
            author_staff=OPERATOR_STAFF,
        )
        prior_payload = current.model_dump()
        prior_payload["status"] = "superseded"
        prior_payload["superseded_by_version_id"] = new_version_id
        prior_payload["supersede_reason"] = supersede_reason
        try:
            prior_version = BulletinVersion(**prior_payload)
        except ValidationError as exc:
            return _fail("invalid_bulletin", str(exc), "bulletin_id")
        head_payload = head.model_dump()
        head_payload["current_version"] = next_number
        head_payload["current_status"] = "published"
        head_payload["updated_at"] = now
        updated_head = CallSheetBulletin(**head_payload)

        self.config.bulletin_versions[prior_version.version_id] = prior_version
        self.config.bulletin_versions[new_version.version_id] = new_version
        self.config.call_sheet_bulletins[updated_head.bulletin_id] = updated_head

        response = self._head_view(updated_head)
        response["version"] = new_version.model_dump()
        response["prior_version"] = {
            "version_id": prior_version.version_id,
            "version": prior_version.version,
            "status": prior_version.status,
            "published_at": prior_version.published_at,
            "superseded_by_version_id": prior_version.superseded_by_version_id,
        }
        return response

    @tool
    def get_call_sheet_bulletin(
        self,
        call_sheet_ref: str,
        version: Optional[int] = None,
        include_history: bool = False,
    ) -> dict:
        """Read a call-sheet bulletin head, one requested version, or the full version history.

        Read-only. Omitting version returns the version the head currently points at; include_history
        adds every retained version in descending order with its status, published_at,
        superseded_by_version_id and cited refs, so a superseded or never-published draft version
        stays readable and citable. Prior versions are never rewritten or removed.

        Args:
            call_sheet_ref: Call-sheet reference, e.g. CS-2026-0810-A.
            version: Optional version number to read; omitted returns the current version.
            include_history: When true, also list all versions newest first; default false.

        Returns:
            Bulletin head fields plus "version" (the requested version object) and, when requested,
            "versions" summaries. Refusals return {"error": {...}} and change nothing.
        """
        head, error = self._bulletin_by_ref(call_sheet_ref)
        if error:
            return error
        if not isinstance(include_history, bool):
            return _fail("invalid_include_history", "include_history must be a boolean.", "include_history")
        if version is None:
            wanted = head.current_version
        else:
            if not _is_int(version) or version < 1:
                return _fail("invalid_version", "version must be an integer of at least 1.", "version")
            wanted = version
        record = self._version_of(head.bulletin_id, wanted)
        if record is None:
            available = sorted(
                item.version
                for item in self.config.bulletin_versions.values()
                if item.bulletin_id == head.bulletin_id
            )
            return _fail(
                "unknown_bulletin_version",
                f"bulletin {head.bulletin_id} has no version {wanted}; available versions are {available}.",
                "version",
            )
        response = self._head_view(head)
        response["version"] = record.model_dump()
        if include_history:
            history = sorted(
                (
                    item
                    for item in self.config.bulletin_versions.values()
                    if item.bulletin_id == head.bulletin_id
                ),
                key=lambda item: item.version,
                reverse=True,
            )
            response["versions"] = [
                {
                    "version_id": item.version_id,
                    "version": item.version,
                    "status": item.status,
                    "published_at": item.published_at,
                    "superseded_by_version_id": item.superseded_by_version_id,
                    "supersede_reason": item.supersede_reason,
                    "cited_refs": list(item.cited_refs),
                }
                for item in history
            ]
        return response


TOOL_CLASS = ProductionHub
