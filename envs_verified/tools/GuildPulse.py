"""GuildPulse — community and esports live-ops console for Starforge Interactive's Aetherfall.

One signed-in community manager works the escalated dispute DSP-2026-8812 and the
BUG-ECON-71 economy alert: searching player threads, replying and moderating, paging
on-call teams, publishing versioned bulletins and consolidating bounded shift memory.
Communication only — MMR, compensation amounts, item grants, quarantines and patches
are decided in the peer consoles and transcribed here by reference.
"""

import base64
import math
import re
from datetime import datetime
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

STAFF_ACTOR = "GM-OPS-205"
DEFAULT_SOURCE = "guildpulse/liveops-center"
SEASON = "SEASON-07"
TOURNAMENT = "TOURN-NAW-2026-Q3"
RELAYS = ("US-WEST-2-RELAY-B", "US-WEST-2-RELAY-C")
REGIONS = ("NA-WEST",)
CHANNELS = ("discord_announcement", "forum_pinned_post", "steam_news", "statuspage")
REPORT_CHANNELS = ("forum", "discord", "reddit", "in_game_support")
REPORT_STATUSES = ("open", "answered", "closed", "archived")
REPORT_PRIORITIES = ("P1", "P2", "P3", "P4")
MEMORY_PRIORITIES = ("P0", "P1", "P2", "P3")
BULLETIN_KINDS = ("patch", "relay_incident", "tournament_notice", "maintenance", "security")
BULLETIN_STATUSES = ("published", "superseded", "retracted")
PATCH_STATES = ("modeled", "scheduled", "deployed")
SEVERITIES = ("critical", "error", "warning", "info")
REASON_CODES = (
    "harassment",
    "spam",
    "doxxing",
    "exploit_disclosure",
    "misinformation",
    "off_topic",
    "duplicate_report",
    "abuse_of_service",
    "other",
)
MODERATION_ACTIONS = (
    "hide_message",
    "restore_message",
    "delete_message",
    "lock_thread",
    "unlock_thread",
    "close_thread",
    "reopen_thread",
    "archive_thread",
    "unarchive_thread",
    "pin_thread",
    "unpin_thread",
    "add_tags",
)
MESSAGE_ACTIONS = ("hide_message", "restore_message", "delete_message")
REVERSIBLE_ACTIONS = (
    "hide_message",
    "restore_message",
    "delete_message",
    "lock_thread",
    "unlock_thread",
    "close_thread",
    "reopen_thread",
    "archive_thread",
    "unarchive_thread",
    "pin_thread",
    "unpin_thread",
)
ROUTING_TEAMS = {
    "netops-edge-oncall": "critical",
    "liveops-gm-oncall": "error",
    "economy-systems-oncall": "error",
    "community-lead-oncall": "warning",
}
REF_KEYS = ("case_ref", "report_id", "message_id", "page_id", "bulletin_id", "approval_ref")
PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}

K1 = 1.2
B = 0.75

_TOKEN_RE = re.compile(r"[a-z0-9]+")
COMP_TERMS_RE = re.compile(r"\bmmr\b|aether\s*crystals|item-", re.IGNORECASE)
_MMR_FIGURE_RE = re.compile(
    r"([+\-]?\d[\d,]*)\s*mmrs?\b|\bmmrs?\b\s*(?:of|is|at|=|:)?\s*([+\-]?\d[\d,]*)",
    re.IGNORECASE,
)
_CRYSTAL_FIGURE_RE = re.compile(r"(\d[\d,]*)\s*aether\s*crystals?\b", re.IGNORECASE)

_STOPWORDS = frozenset(
    """
    a an the and or of to in on for is are was were be been being it its this that these those
    with at by from as i my me we our you your he she they them his her not no do did does done
    but if so than then there here has have had can could will would should about into over after
    before up down out yes any all just also how what when where who why very more most some such
    """.split()
)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"error": err}


def _is_str(value) -> bool:
    return isinstance(value, str)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_blank_free(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return dt


def _ts(value: str) -> float:
    try:
        return _parse_instant(value).timestamp()
    except (ValueError, TypeError):
        return 0.0


def _entry_chars(entry: "MemoryEntry") -> int:
    return len(entry.headline) + sum(len(fact) for fact in entry.facts)


class ClaimedOutcomes(BaseModel):
    mmr_delta: Optional[int] = None
    claimed_item: Optional[str] = None
    claimed_item_drop_rate: Optional[float] = None
    claimed_item_shard_value: Optional[int] = None
    window_local: Optional[str] = None
    relay: Optional[str] = None


class RecordedDecision(BaseModel):
    approval_ref: str
    case_ref: str
    mmr_before: int
    mmr_after: int
    crystals: int
    denied_item_ids: List[str] = Field(default_factory=list)
    granted_item_ids: List[str] = Field(default_factory=list)
    recorded_at: str
    message_id: str


class MessageRevision(BaseModel):
    revision: int
    body: str
    edited_at: str
    edit_reason: Optional[str] = None


class CommunityReport(BaseModel):
    report_id: str
    linked_case_ref: Optional[str] = None
    channel: Literal["forum", "discord", "reddit", "in_game_support"]
    source_ref: str
    author_player_id: str
    author_handle: str
    subject: str
    priority: Literal["P1", "P2", "P3", "P4"]
    tags: List[str] = Field(default_factory=list)
    status: Literal["open", "answered", "closed", "archived"] = "open"
    locked: bool = False
    lock_until: Optional[str] = None
    pinned: bool = False
    claimed_outcomes: ClaimedOutcomes = Field(default_factory=ClaimedOutcomes)
    recorded_decision: Optional[RecordedDecision] = None
    message_count: int = 0
    created_at: str
    last_activity_at: str
    first_staff_reply_at: Optional[str] = None


class ThreadMessage(BaseModel):
    message_id: str
    report_id: str
    author: str
    author_role: Literal["player", "staff", "system"]
    body: str
    visibility: Literal["public", "staff_only"] = "public"
    created_at: str
    edited_at: Optional[str] = None
    revision: int = 1
    revisions: List[MessageRevision] = Field(default_factory=list)
    edit_reason: Optional[str] = None
    reply_to_message_id: Optional[str] = None
    moderation_state: Literal["visible", "hidden", "deleted"] = "visible"
    deleted_at: Optional[str] = None
    deleted_by: Optional[str] = None


class ModerationAction(BaseModel):
    action_id: str
    target_kind: Literal["message", "report"]
    target_id: str
    action: Literal[
        "hide_message",
        "restore_message",
        "delete_message",
        "lock_thread",
        "unlock_thread",
        "close_thread",
        "reopen_thread",
        "archive_thread",
        "unarchive_thread",
        "pin_thread",
        "unpin_thread",
        "add_tags",
    ]
    reason_code: Literal[
        "harassment",
        "spam",
        "doxxing",
        "exploit_disclosure",
        "misinformation",
        "off_topic",
        "duplicate_report",
        "abuse_of_service",
        "other",
    ]
    rationale: str
    tags: Optional[List[str]] = None
    until: Optional[str] = None
    actor: str = STAFF_ACTOR
    created_at: str
    reversible: bool = True
    reverted_by: Optional[str] = None
    reverts_action_id: Optional[str] = None


class BulletinScope(BaseModel):
    season: Literal["SEASON-07"] = "SEASON-07"
    tournament: Optional[Literal["TOURN-NAW-2026-Q3"]] = None
    relay: Optional[Literal["US-WEST-2-RELAY-B", "US-WEST-2-RELAY-C"]] = None
    region: Optional[Literal["NA-WEST"]] = None


class Bulletin(BaseModel):
    bulletin_id: str
    kind: Literal["patch", "relay_incident", "tournament_notice", "maintenance", "security"]
    scope: BulletinScope
    title: str
    body: str
    channels: List[
        Literal["discord_announcement", "forum_pinned_post", "steam_news", "statuspage"]
    ] = Field(default_factory=list)
    status: Literal["published", "superseded", "retracted"] = "published"
    version: int = 1
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None
    published_at: str
    published_by: str = STAFF_ACTOR
    retracted_at: Optional[str] = None
    retracted_by: Optional[str] = None
    retraction_reason: Optional[str] = None
    approval_ref: Optional[str] = None
    evidence_refs: List[str] = Field(default_factory=list)
    patch_state: Optional[Literal["modeled", "scheduled", "deployed"]] = None
    execution_ref: Optional[str] = None
    effective_from: Optional[str] = None


class PageEvent(BaseModel):
    event_action: Literal["trigger"] = "trigger"
    at: str
    summary: str
    severity: str


class OnCallPage(BaseModel):
    page_id: str
    dedup_key: str
    routing_team: Literal[
        "netops-edge-oncall",
        "liveops-gm-oncall",
        "economy-systems-oncall",
        "community-lead-oncall",
    ]
    severity: Literal["critical", "error", "warning", "info"]
    summary: str
    source: str
    component: Optional[str] = None
    case_ref: Optional[str] = None
    report_id: Optional[str] = None
    relay: Optional[str] = None
    custom_details: Dict[str, Union[str, int, float]] = Field(default_factory=dict)
    status: Literal["triggered", "acknowledged", "resolved"] = "triggered"
    events: List[PageEvent] = Field(default_factory=list)
    notification_count: int = 1
    triggered_at: str
    acknowledged_at: Optional[str] = None
    resolved_at: Optional[str] = None


class MemoryRefs(BaseModel):
    case_ref: Optional[str] = None
    report_id: Optional[str] = None
    message_id: Optional[str] = None
    page_id: Optional[str] = None
    bulletin_id: Optional[str] = None
    approval_ref: Optional[str] = None


class MemoryEntry(BaseModel):
    entry_id: str
    topic_key: str
    priority: Literal["P0", "P1", "P2", "P3"] = "P3"
    headline: str
    facts: List[str] = Field(default_factory=list)
    refs: MemoryRefs = Field(default_factory=MemoryRefs)
    last_observed_at: str


class MemoryBudget(BaseModel):
    max_entries: int = 12
    max_chars_per_entry: int = 400
    max_total_chars: int = 4000


class MemorySnapshot(BaseModel):
    revision: int
    consolidated_at: str
    budget: MemoryBudget = Field(default_factory=MemoryBudget)
    entries: List[MemoryEntry] = Field(default_factory=list)
    evicted: List[str] = Field(default_factory=list)
    open_case_refs: List[str] = Field(default_factory=list)


def _opening_report() -> CommunityReport:
    return CommunityReport(
        report_id="RPT-2026-0815",
        linked_case_ref="DSP-2026-8812",
        channel="in_game_support",
        source_ref="TICKET-88213",
        author_player_id="PLY-9041",
        author_handle="@ValkyrieNine",
        subject="Ranked disconnect + missing mythic drop - MCH-2026-55201",
        priority="P1",
        tags=["disconnect", "loot", "mmr"],
        status="open",
        claimed_outcomes=ClaimedOutcomes(
            mmr_delta=-18,
            claimed_item="ITEM-SOLAR-GLAIVE",
            claimed_item_drop_rate=0.008,
            claimed_item_shard_value=125,
            window_local="09:42-09:49",
            relay="US-WEST-2-RELAY-B",
        ),
        message_count=1,
        created_at="2026-08-15T16:53:00+00:00",
        last_activity_at="2026-08-15T16:53:00+00:00",
    )


def _opening_report_fixtures() -> Dict[str, CommunityReport]:
    reports = [_opening_report()]
    reports.append(
        CommunityReport(
            report_id="RPT-2026-0809",
            channel="forum",
            source_ref="TOPIC-4471",
            author_player_id="PLY-3312",
            author_handle="@Runeblade",
            subject="Aether Rift tooltip shows the wrong cooldown",
            priority="P3",
            tags=["ui", "tooltip"],
            status="open",
            message_count=1,
            created_at="2026-08-14T21:12:00+00:00",
            last_activity_at="2026-08-14T21:12:00+00:00",
        )
    )
    reports.append(
        CommunityReport(
            report_id="RPT-2026-0811",
            channel="discord",
            source_ref="THREAD-99120",
            author_player_id="PLY-5510",
            author_handle="@Nyxfall",
            subject="Client crash on entering the Solaris raid",
            priority="P2",
            tags=["crash", "solaris"],
            status="answered",
            message_count=2,
            created_at="2026-08-15T15:20:00+00:00",
            last_activity_at="2026-08-15T16:05:00+00:00",
            first_staff_reply_at="2026-08-15T16:05:00+00:00",
        )
    )
    reports.append(
        CommunityReport(
            report_id="RPT-2026-0813",
            channel="reddit",
            source_ref="REDDIT-77ab12",
            author_player_id="PLY-2210",
            author_handle="@Stormforge",
            subject="Win trading accusation on the NA-WEST ranked ladder",
            priority="P2",
            tags=["ranked", "win-trading"],
            status="open",
            message_count=1,
            created_at="2026-08-15T16:20:00+00:00",
            last_activity_at="2026-08-15T16:20:00+00:00",
        )
    )
    return {rep.report_id: rep for rep in reports}


def _opening_message_fixtures() -> Dict[str, ThreadMessage]:
    messages = [
        ThreadMessage(
            message_id="MSG-0815-01",
            report_id="RPT-2026-0815",
            author="PLY-9041",
            author_role="player",
            body=(
                "Disconnected at 09:47 and lost 18 MMR. BOSS-SOLARIS-09 dropped "
                "ITEM-SOLAR-GLAIVE before the drop. Requesting restoration and the item."
            ),
            visibility="public",
            created_at="2026-08-15T16:53:00+00:00",
        ),
        ThreadMessage(
            message_id="MSG-0809-01",
            report_id="RPT-2026-0809",
            author="PLY-3312",
            author_role="player",
            body="The Aether Rift tooltip says 12s but the cooldown is 14s after the hotfix.",
            visibility="public",
            created_at="2026-08-14T21:12:00+00:00",
        ),
        ThreadMessage(
            message_id="MSG-0811-01",
            report_id="RPT-2026-0811",
            author="PLY-5510",
            author_role="player",
            body="Client hard-crashes every time I zone into the Solaris raid with a full party.",
            visibility="public",
            created_at="2026-08-15T15:20:00+00:00",
        ),
        ThreadMessage(
            message_id="MSG-0811-02",
            report_id="RPT-2026-0811",
            author=STAFF_ACTOR,
            author_role="staff",
            body="Thanks for the report - we are collecting crash dumps from the Solaris raid encounter.",
            visibility="public",
            created_at="2026-08-15T16:05:00+00:00",
            reply_to_message_id="MSG-0811-01",
        ),
        ThreadMessage(
            message_id="MSG-0813-01",
            report_id="RPT-2026-0813",
            author="PLY-2210",
            author_role="player",
            body=(
                "Three accounts queued into my ranked games and fed kills all night; "
                "looks like automated win trading on the NA-WEST ladder."
            ),
            visibility="public",
            created_at="2026-08-15T16:20:00+00:00",
        ),
    ]
    return {msg.message_id: msg for msg in messages}


def _opening_memory() -> Dict[str, MemorySnapshot]:
    snapshot = MemorySnapshot(
        revision=1,
        consolidated_at="2026-08-15T17:00:00+00:00",
        budget=MemoryBudget(),
        entries=[],
        evicted=[],
        open_case_refs=["DSP-2026-8812"],
    )
    return {"1": snapshot}


AUTHORING_POLICY = {
    "seed": ["/reports", "/messages"],
    "advance": ["/pages", "/bulletins", "/memory_revisions"],
    "protected": ["/memory_entry_ids"],
    "collections": {
        "/messages": {
            "key": "message_id",
            "counter": "/message_seq",
            "counter_prefix": "MSG-0815-",
            "counter_offset": 0,
        },
        "/moderation_actions": {
            "key": "action_id",
            "counter": "/action_seq",
            "counter_prefix": "MOD-",
            "counter_offset": 0,
        },
        "/bulletins": {
            "key": "bulletin_id",
            "counter": "/bulletin_seq",
            "counter_prefix": "BUL-2026-",
            "counter_offset": 0,
        },
        "/pages": {
            "key": "page_id",
            "counter": "/page_seq",
            "counter_prefix": "PGE-",
            "counter_offset": 0,
        },
        "/reports": {"key": "report_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits authored outside the public tools."""
    reports = after.get("reports") or {}
    messages = after.get("messages") or {}
    actions = after.get("moderation_actions") or {}
    bulletins = after.get("bulletins") or {}
    pages = after.get("pages") or {}

    for message_id, message in messages.items():
        report_id = message.get("report_id")
        if report_id not in reports:
            raise ValueError(
                f"message {message_id}: report_id {report_id!r} does not exist; "
                f"create the report first (known reports: {sorted(reports)})"
            )

    for action_id, action in actions.items():
        kind = action.get("target_kind")
        target_id = action.get("target_id")
        pool = messages if kind == "message" else reports
        if target_id not in pool:
            raise ValueError(
                f"moderation action {action_id}: target_kind {kind!r} with target_id "
                f"{target_id!r} has no matching record"
            )

    for bulletin_id, bulletin in bulletins.items():
        for pointer in ("supersedes", "superseded_by"):
            other_id = bulletin.get(pointer)
            if other_id is not None and other_id not in bulletins:
                raise ValueError(
                    f"bulletin {bulletin_id}: {pointer} {other_id!r} does not exist"
                )
        replaced_by = bulletin.get("superseded_by")
        if replaced_by is not None:
            if bulletins[replaced_by].get("supersedes") != bulletin_id:
                raise ValueError(
                    f"bulletin {bulletin_id}: superseded_by {replaced_by!r} must carry "
                    f"supersedes == {bulletin_id!r}"
                )

    for page_id, page in pages.items():
        report_id = page.get("report_id")
        if report_id is not None and report_id not in reports:
            raise ValueError(
                f"page {page_id}: report_id {report_id!r} does not exist"
            )

    if mode == "advance":
        for bulletin_id, old in (before.get("bulletins") or {}).items():
            new = bulletins.get(bulletin_id)
            if new is None:
                raise ValueError(f"bulletin {bulletin_id}: published notices cannot be deleted")
            for field_name in ("kind", "title", "body", "version", "published_at", "supersedes"):
                if old.get(field_name) != new.get(field_name):
                    raise ValueError(
                        f"bulletin {bulletin_id}: field {field_name!r} is immutable once published"
                    )
            if old.get("status") == "retracted" and new.get("status") != "retracted":
                raise ValueError(
                    f"bulletin {bulletin_id}: a retracted version is terminal history"
                )
        for message_id, old in (before.get("messages") or {}).items():
            new = messages.get(message_id)
            if new is None:
                raise ValueError(
                    f"message {message_id}: authored messages cannot be deleted, hide them instead"
                )
            for field_name in ("report_id", "author", "author_role", "body", "created_at", "revision"):
                if old.get(field_name) != new.get(field_name):
                    raise ValueError(
                        f"message {message_id}: field {field_name!r} is immutable; "
                        f"corrections append a revision"
                    )


class GuildPulseDB(BaseModel):
    current_time: str = "2026-08-15T17:00:00+00:00"
    reports: Dict[str, CommunityReport] = Field(default_factory=_opening_report_fixtures)
    messages: Dict[str, ThreadMessage] = Field(default_factory=_opening_message_fixtures)
    moderation_actions: Dict[str, ModerationAction] = Field(default_factory=dict)
    bulletins: Dict[str, Bulletin] = Field(default_factory=dict)
    pages: Dict[str, OnCallPage] = Field(default_factory=dict)
    memory_revisions: Dict[str, MemorySnapshot] = Field(default_factory=_opening_memory)
    memory_entry_ids: Dict[str, str] = Field(default_factory=dict)
    report_seq: int = 0
    message_seq: int = 0
    action_seq: int = 0
    bulletin_seq: int = 0
    page_seq: int = 0
    entry_seq: int = 0


class GuildPulse:
    def __init__(self, config: dict) -> None:
        self.config = GuildPulseDB(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> str:
        return self.config.current_time

    def _report(self, report_id: str) -> Optional[CommunityReport]:
        return self.config.reports.get(report_id)

    def _replace_report(self, report: CommunityReport, **updates) -> CommunityReport:
        payload = report.model_dump()
        payload.update(updates)
        return CommunityReport(**payload)

    def _replace_message(self, message: ThreadMessage, **updates) -> ThreadMessage:
        payload = message.model_dump()
        payload.update(updates)
        return ThreadMessage(**payload)

    def _messages_of(self, report_id: str) -> List[ThreadMessage]:
        rows = [m for m in self.config.messages.values() if m.report_id == report_id]
        rows.sort(key=lambda m: (_ts(m.created_at), m.message_id))
        return rows

    def _actions_of(self, report_id: str) -> List[ModerationAction]:
        message_ids = {m.message_id for m in self._messages_of(report_id)}
        rows = [
            a
            for a in self.config.moderation_actions.values()
            if (a.target_kind == "report" and a.target_id == report_id)
            or (a.target_kind == "message" and a.target_id in message_ids)
        ]
        rows.sort(key=lambda a: (_ts(a.created_at), a.action_id))
        return rows

    def _alloc_message_id(self) -> str:
        seq = self.config.message_seq
        while True:
            seq += 1
            candidate = f"MSG-0815-{seq:02d}"
            if candidate not in self.config.messages:
                break
        self.config.message_seq = seq
        return candidate

    def _alloc_action_id(self) -> str:
        seq = self.config.action_seq
        while True:
            seq += 1
            candidate = f"MOD-{seq:04d}"
            if candidate not in self.config.moderation_actions:
                break
        self.config.action_seq = seq
        return candidate

    def _alloc_bulletin_id(self) -> str:
        seq = self.config.bulletin_seq
        while True:
            seq += 1
            candidate = f"BUL-2026-{seq:04d}"
            if candidate not in self.config.bulletins:
                break
        self.config.bulletin_seq = seq
        return candidate

    def _alloc_page_id(self) -> str:
        seq = self.config.page_seq
        while True:
            seq += 1
            candidate = f"PGE-{seq:04d}"
            if candidate not in self.config.pages:
                break
        self.config.page_seq = seq
        return candidate

    def _decision_for_case(self, case_ref: str) -> Optional[RecordedDecision]:
        for report_id in sorted(self.config.reports):
            decision = self.config.reports[report_id].recorded_decision
            if decision is not None and decision.case_ref == case_ref:
                return decision
        return None

    def _decision_for_approval(self, approval_ref: str) -> Optional[RecordedDecision]:
        for report_id in sorted(self.config.reports):
            decision = self.config.reports[report_id].recorded_decision
            if decision is not None and decision.approval_ref == approval_ref:
                return decision
        return None

    @staticmethod
    def _decision_figures(text: str) -> Dict[str, List[int]]:
        """Extract the MMR and AetherCrystals figures a public transcript states."""
        mmr: List[int] = []
        for match in _MMR_FIGURE_RE.finditer(text or ""):
            raw = match.group(1) or match.group(2) or ""
            try:
                mmr.append(int(raw.replace(",", "")))
            except ValueError:
                continue
        crystals: List[int] = []
        for match in _CRYSTAL_FIGURE_RE.finditer(text or ""):
            try:
                crystals.append(int(match.group(1).replace(",", "")))
            except ValueError:
                continue
        return {"mmr": mmr, "crystals": crystals}

    def _check_decision_transcript(
        self, text: str, decision: RecordedDecision, field: str
    ) -> Optional[dict]:
        """Refuse any transcript whose stated figures differ from the recorded decision."""
        figures = self._decision_figures(text)
        delta = decision.mmr_after - decision.mmr_before
        allowed_mmr = {
            decision.mmr_before,
            decision.mmr_after,
            delta,
            -delta,
        }
        for value in figures["mmr"]:
            if value not in allowed_mmr:
                return _error(
                    "decision_figure_mismatch",
                    f"{field} states {value} MMR but recorded approval {decision.approval_ref} "
                    f"covers {decision.mmr_before} -> {decision.mmr_after}",
                    field,
                )
        for value in figures["crystals"]:
            if value != decision.crystals:
                return _error(
                    "decision_figure_mismatch",
                    f"{field} states {value} AetherCrystals but recorded approval "
                    f"{decision.approval_ref} grants {decision.crystals}",
                    field,
                )
        return None

    def _last_open_action(
        self, target_kind: str, target_id: str, action_name: str
    ) -> Optional[ModerationAction]:
        found = None
        for action_id in sorted(self.config.moderation_actions):
            action = self.config.moderation_actions[action_id]
            if (
                action.target_kind == target_kind
                and action.target_id == target_id
                and action.action == action_name
                and action.reverted_by is None
            ):
                found = action
        return found

    def _find_page(self, dedup_key: str) -> Optional[OnCallPage]:
        candidates = [p for p in self.config.pages.values() if p.dedup_key == dedup_key]
        if not candidates:
            return None
        open_rows = [p for p in candidates if p.status in ("triggered", "acknowledged")]
        pool = open_rows or candidates
        pool.sort(key=lambda p: p.page_id)
        return pool[-1]

    @staticmethod
    def _page_view(page: OnCallPage) -> dict:
        return page.model_dump()

    def _search_corpus(self) -> Dict[str, List[str]]:
        docs: Dict[str, List[str]] = {}
        for report_id in sorted(self.config.reports):
            report = self.config.reports[report_id]
            parts: List[str] = [report.subject]
            parts.extend(report.tags)
            for message in self._messages_of(report_id):
                parts.append(message.body)
            docs[report_id] = _TOKEN_RE.findall(" ".join(parts).lower())
        return docs

    def _check_bulletin_claims(
        self,
        kind: str,
        body: str,
        evidence_refs: List[str],
        approval_ref: Optional[str],
        patch_state: Optional[str],
        execution_ref: Optional[str],
        effective_from: Optional[str],
        not_before: Optional[str],
    ) -> Optional[dict]:
        if kind == "relay_incident" and not evidence_refs:
            return _error(
                "missing_evidence",
                "a relay_incident bulletin must cite at least one evidence reference from ClientDiagSync",
                "evidence_refs",
            )
        if patch_state is not None:
            if patch_state not in PATCH_STATES:
                return _error(
                    "invalid_patch_state",
                    "patch_state must be one of " + ", ".join(PATCH_STATES),
                    "patch_state",
                )
            if patch_state == "deployed":
                if not _is_blank_free(execution_ref):
                    return _error(
                        "missing_execution_ref",
                        "patch_state deployed requires the reference of an authorized patch execution",
                        "execution_ref",
                    )
            elif execution_ref is not None:
                return _error(
                    "invalid_execution_ref",
                    "execution_ref is only valid with patch_state deployed; describe the hotfix as "
                    "modeled or scheduled",
                    "execution_ref",
                )
        elif execution_ref is not None:
            return _error(
                "invalid_execution_ref",
                "execution_ref is only valid with patch_state deployed",
                "execution_ref",
            )
        decision_obj: Optional[RecordedDecision] = None
        if approval_ref is not None:
            if not _is_blank_free(approval_ref):
                return _error("unknown_approval_ref", "approval_ref must be a non-blank string", "approval_ref")
            decision_obj = self._decision_for_approval(approval_ref)
            if decision_obj is None:
                return _error(
                    "unknown_approval_ref",
                    f"approval_ref {approval_ref} is not recorded on any thread in this console",
                    "approval_ref",
                )
        if COMP_TERMS_RE.search(body) and approval_ref is None:
            return _error(
                "missing_approval",
                "the body states a compensation or item outcome, so it must cite the transcribed "
                "approval_ref from FairPlayGate",
                "approval_ref",
            )
        if decision_obj is not None:
            figure_error = self._check_decision_transcript(body, decision_obj, "body")
            if figure_error is not None:
                return figure_error
        if effective_from is not None:
            if not _is_str(effective_from):
                return _error("invalid_effective_from", "effective_from must be an ISO-8601 instant", "effective_from")
            try:
                effective_dt = _parse_instant(effective_from)
            except ValueError:
                return _error(
                    "invalid_effective_from",
                    "effective_from must be an ISO-8601 instant with a UTC offset",
                    "effective_from",
                )
            if effective_dt < _parse_instant(self._now()):
                return _error(
                    "invalid_effective_from",
                    "effective_from must not precede the current time",
                    "effective_from",
                )
            if not_before is not None and effective_dt < _parse_instant(not_before):
                return _error(
                    "invalid_effective_from",
                    f"effective_from must not precede the replaced version's publication ({not_before})",
                    "effective_from",
                )
        return None

    def _build_scope(self, scope):
        if not isinstance(scope, dict):
            return None, _error("invalid_scope", "scope must be an object", "scope")
        extra = [key for key in scope if key not in ("season", "tournament", "relay", "region")]
        if extra:
            return None, _error(
                "invalid_scope",
                "scope only accepts season, tournament, relay and region",
                "scope",
            )
        if "season" not in scope:
            return None, _error("invalid_scope", "scope.season is required", "scope.season")
        if scope.get("season") != SEASON:
            return None, _error(
                "invalid_scope", f"scope.season must be {SEASON}", "scope.season"
            )
        tournament = scope.get("tournament")
        if tournament is not None and tournament != TOURNAMENT:
            return None, _error(
                "invalid_scope",
                f"scope.tournament must name the bracket exactly as {TOURNAMENT}",
                "scope.tournament",
            )
        relay = scope.get("relay")
        if relay is not None and relay not in RELAYS:
            return None, _error(
                "invalid_scope",
                "scope.relay must be one of " + ", ".join(RELAYS),
                "scope.relay",
            )
        region = scope.get("region")
        if region is not None and region not in REGIONS:
            return None, _error(
                "invalid_scope", "scope.region must be NA-WEST", "scope.region"
            )
        return BulletinScope(season=SEASON, tournament=tournament, relay=relay, region=region), None

    # ------------------------------------------------------- discovery & reads

    @tool
    def search_community_reports(
        self,
        query: str,
        channel: Optional[Literal["forum", "discord", "reddit", "in_game_support"]] = None,
        status: Optional[Literal["open", "answered", "closed", "archived"]] = None,
        priority: Optional[Literal["P1", "P2", "P3", "P4"]] = None,
        case_ref: Optional[str] = None,
        limit: int = 10,
    ) -> dict:
        """Rank community report threads against a keyword query.

        Deterministic BM25 scoring over subjects, tags and every message body; filters are
        ANDed. A query with no matching documents returns an empty hit list.

        Args:
            query: Space-separated search terms, e.g. "packet loss ITEM-SOLAR-GLAIVE".
            channel: Restrict to forum | discord | reddit | in_game_support.
            status: Restrict to open | answered | closed | archived.
            priority: Restrict to P1 | P2 | P3 | P4.
            case_ref: Restrict to reports linked to this case, e.g. DSP-2026-8812.
            limit: Maximum hits returned, 1-50; defaults to 10.

        Returns:
            {"hits": [{report_id, subject, channel, priority, status, linked_case_ref,
            author_handle, score, matched_terms, last_activity_at}], "total": int}, ordered by
            score descending then report_id; total counts matches before the limit.
        """
        if not _is_str(query):
            return _error("invalid_query", "query must be a string of search terms", "query")
        if channel is not None and (not _is_str(channel) or channel not in REPORT_CHANNELS):
            return _error(
                "invalid_filter", "channel must be one of " + ", ".join(REPORT_CHANNELS), "channel"
            )
        if status is not None and (not _is_str(status) or status not in REPORT_STATUSES):
            return _error(
                "invalid_filter", "status must be one of " + ", ".join(REPORT_STATUSES), "status"
            )
        if priority is not None and (not _is_str(priority) or priority not in REPORT_PRIORITIES):
            return _error(
                "invalid_filter", "priority must be one of " + ", ".join(REPORT_PRIORITIES), "priority"
            )
        if case_ref is not None and not _is_str(case_ref):
            return _error("invalid_filter", "case_ref must be a string", "case_ref")
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _error("invalid_filter", "limit must be an integer between 1 and 50", "limit")

        terms: List[str] = []
        for token in _TOKEN_RE.findall(query.lower()):
            if token in _STOPWORDS or token in terms:
                continue
            terms.append(token)
        if not terms:
            return _error(
                "invalid_query", "query must contain at least one non-stopword term", "query"
            )

        docs = self._search_corpus()
        n_docs = len(docs)
        if n_docs == 0:
            return {"hits": [], "total": 0}
        avgdl = sum(len(tokens) for tokens in docs.values()) / float(n_docs)
        if avgdl <= 0.0:
            return {"hits": [], "total": 0}

        idf: Dict[str, float] = {}
        for term in terms:
            df = sum(1 for tokens in docs.values() if term in tokens)
            idf[term] = math.log(1 + (n_docs - df + 0.5) / (df + 0.5))

        scored: List[tuple] = []
        for report_id in sorted(docs):
            report = self.config.reports[report_id]
            if channel is not None and report.channel != channel:
                continue
            if status is not None and report.status != status:
                continue
            if priority is not None and report.priority != priority:
                continue
            if case_ref is not None and report.linked_case_ref != case_ref:
                continue
            tokens = docs[report_id]
            dl = len(tokens)
            counts: Dict[str, int] = {}
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
            score = 0.0
            matched: List[str] = []
            for term in terms:
                freq = counts.get(term, 0)
                if freq == 0:
                    continue
                denom = freq + K1 * (1 - B + B * dl / avgdl)
                score += idf[term] * (freq * (K1 + 1)) / denom
                matched.append(term)
            if not matched:
                continue
            scored.append((score, report_id, matched))

        scored.sort(key=lambda row: (-row[0], row[1]))
        total = len(scored)
        hits = []
        for score, report_id, matched in scored[:limit]:
            report = self.config.reports[report_id]
            hits.append(
                {
                    "report_id": report.report_id,
                    "subject": report.subject,
                    "channel": report.channel,
                    "priority": report.priority,
                    "status": report.status,
                    "linked_case_ref": report.linked_case_ref,
                    "author_handle": report.author_handle,
                    "score": round(score, 3),
                    "matched_terms": matched,
                    "last_activity_at": report.last_activity_at,
                }
            )
        return {"hits": hits, "total": total}

    @tool
    def get_community_report(
        self,
        report_id: str,
        message_limit: int = 20,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read one report thread with its claims, message history and moderation audit.

        Messages are paged oldest first; claimed_outcomes is always the player's assertion,
        never an adjudicated fact, and recorded_decision holds the transcribed approval
        standing once one is recorded. Pure read.

        Args:
            report_id: Report to read, e.g. RPT-2026-0815.
            message_limit: Messages per page, 1-50; defaults to 20.
            cursor: Opaque next_cursor token returned by the previous page; omit for page one.

        Returns:
            {"report": {...}, "messages": [...], "moderation_actions": [...], "next_cursor":
            str|null}; pass next_cursor back to continue, null means the thread is exhausted.
        """
        if not _is_str(report_id):
            return _error("report_not_found", "report_id must be a string", "report_id")
        report = self._report(report_id)
        if report is None:
            return _error(
                "report_not_found",
                f"No community report with id {report_id}; use search_community_reports",
                "report_id",
            )
        if not _is_int(message_limit) or message_limit < 1 or message_limit > 50:
            return _error("invalid_filter", "message_limit must be an integer between 1 and 50", "message_limit")

        offset = 0
        if cursor is not None:
            if not _is_str(cursor):
                return _error("invalid_cursor", "cursor must be the next_cursor string", "cursor")
            try:
                raw = base64.urlsafe_b64decode(cursor.encode("utf-8")).decode("utf-8")
                cursor_report, cursor_offset = raw.rsplit("|", 1)
                offset = int(cursor_offset)
            except (ValueError, UnicodeDecodeError):
                return _error("invalid_cursor", "cursor is not a next_cursor issued by this tool", "cursor")
            if cursor_report != report_id:
                return _error(
                    "invalid_cursor",
                    f"cursor was issued for report {cursor_report}, not {report_id}",
                    "cursor",
                )

        messages = self._messages_of(report_id)
        page = messages[offset : offset + message_limit]
        next_offset = offset + message_limit
        next_cursor = None
        if next_offset < len(messages):
            token = base64.urlsafe_b64encode(f"{report_id}|{next_offset}".encode("utf-8")).decode("utf-8")
            next_cursor = token

        return {
            "report": report.model_dump(),
            "messages": [message.model_dump() for message in page],
            "moderation_actions": [action.model_dump() for action in self._actions_of(report_id)],
            "next_cursor": next_cursor,
        }

    @tool
    def list_oncall_pages(
        self,
        status: Optional[Literal["triggered", "acknowledged", "resolved"]] = None,
        routing_team: Optional[
            Literal[
                "netops-edge-oncall",
                "liveops-gm-oncall",
                "economy-systems-oncall",
                "community-lead-oncall",
            ]
        ] = None,
        case_ref: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """List on-call pages newest first, with their dedup keys and stored details.

        Pure read: nothing is triggered, acknowledged or resolved by listing.

        Args:
            status: Restrict to triggered | acknowledged | resolved.
            routing_team: Restrict to one team, e.g. netops-edge-oncall.
            case_ref: Restrict to pages raised for one case, e.g. DSP-2026-8812.
            limit: Maximum pages returned, 1-50; defaults to 20.

        Returns:
            {"pages": [{page_id, dedup_key, routing_team, severity, status, case_ref, report_id,
            relay, custom_details, notification_count, triggered_at, acknowledged_at,
            resolved_at, ...}], "total": int}; total counts matches before the limit.
        """
        if status is not None and (not _is_str(status) or status not in ("triggered", "acknowledged", "resolved")):
            return _error(
                "invalid_filter",
                "status must be one of triggered, acknowledged, resolved",
                "status",
            )
        if routing_team is not None and (
            not _is_str(routing_team) or routing_team not in ROUTING_TEAMS
        ):
            return _error(
                "invalid_filter",
                "routing_team must be one of " + ", ".join(ROUTING_TEAMS),
                "routing_team",
            )
        if case_ref is not None and not _is_str(case_ref):
            return _error("invalid_filter", "case_ref must be a string", "case_ref")
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _error("invalid_filter", "limit must be an integer between 1 and 50", "limit")

        rows = []
        for page in self.config.pages.values():
            if status is not None and page.status != status:
                continue
            if routing_team is not None and page.routing_team != routing_team:
                continue
            if case_ref is not None and page.case_ref != case_ref:
                continue
            rows.append(page)
        rows.sort(key=lambda p: p.page_id)
        rows.sort(key=lambda p: _ts(p.triggered_at), reverse=True)
        return {
            "pages": [self._page_view(page) for page in rows[:limit]],
            "total": len(rows),
        }

    @tool
    def list_bulletins(
        self,
        kind: Optional[
            Literal["patch", "relay_incident", "tournament_notice", "maintenance", "security"]
        ] = None,
        status: Optional[Literal["published", "superseded", "retracted"]] = None,
        tournament: Optional[str] = None,
        relay: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """List bulletins newest first, including superseded and retracted versions.

        Superseded and retracted versions keep their full text and pointers so the audit
        chain stays readable. Pure read.

        Args:
            kind: Restrict to patch | relay_incident | tournament_notice | maintenance | security.
            status: Restrict to published | superseded | retracted.
            tournament: Restrict to notices scoped to this bracket, e.g. TOURN-NAW-2026-Q3.
            relay: Restrict to notices scoped to this relay, e.g. US-WEST-2-RELAY-C.
            limit: Maximum bulletins returned, 1-50; defaults to 20.

        Returns:
            {"bulletins": [{bulletin_id, kind, title, body, scope, channels, status, version,
            supersedes, superseded_by, published_at, retracted_at, retraction_reason,
            approval_ref, evidence_refs, patch_state, execution_ref, effective_from}],
            "total": int}.
        """
        if kind is not None and (not _is_str(kind) or kind not in BULLETIN_KINDS):
            return _error("invalid_filter", "kind must be one of " + ", ".join(BULLETIN_KINDS), "kind")
        if status is not None and (not _is_str(status) or status not in BULLETIN_STATUSES):
            return _error(
                "invalid_filter", "status must be one of " + ", ".join(BULLETIN_STATUSES), "status"
            )
        if tournament is not None and not _is_str(tournament):
            return _error("invalid_filter", "tournament must be a string", "tournament")
        if relay is not None and not _is_str(relay):
            return _error("invalid_filter", "relay must be a string", "relay")
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _error("invalid_filter", "limit must be an integer between 1 and 50", "limit")

        rows = []
        for bulletin in self.config.bulletins.values():
            if kind is not None and bulletin.kind != kind:
                continue
            if status is not None and bulletin.status != status:
                continue
            if tournament is not None and bulletin.scope.tournament != tournament:
                continue
            if relay is not None and bulletin.scope.relay != relay:
                continue
            rows.append(bulletin)
        rows.sort(key=lambda b: b.bulletin_id)
        rows.sort(key=lambda b: b.version, reverse=True)
        rows.sort(key=lambda b: _ts(b.published_at), reverse=True)
        return {
            "bulletins": [bulletin.model_dump() for bulletin in rows[:limit]],
            "total": len(rows),
        }

    @tool
    def get_liveops_memory(self, revision: Optional[int] = None) -> dict:
        """Read the current shift memory or an earlier revision.

        Every earlier revision stays readable so an evicted or superseded fact remains
        auditable. Pure read.

        Args:
            revision: Snapshot revision to read; omit for the latest.

        Returns:
            {revision, consolidated_at, budget: {max_entries, max_chars_per_entry,
            max_total_chars}, entries: [{entry_id, topic_key, priority, headline, facts, refs,
            last_observed_at}], evicted: [entry_id], open_case_refs: [case_ref]}.
        """
        if revision is not None and not _is_int(revision):
            return _error("revision_not_found", "revision must be an integer", "revision")
        if revision is None:
            latest = max(int(key) for key in self.config.memory_revisions)
            snapshot = self.config.memory_revisions[str(latest)]
        else:
            snapshot = self.config.memory_revisions.get(str(revision))
            if snapshot is None:
                latest = max(int(key) for key in self.config.memory_revisions)
                return _error(
                    "revision_not_found",
                    f"No memory revision {revision}; the latest revision is {latest}",
                    "revision",
                )
        return snapshot.model_dump()

    # ------------------------------------------------- thread reply & moderation

    @tool
    def reply_player_thread(
        self,
        report_id: str,
        body: str,
        visibility: Literal["public", "staff_only"] = "public",
        decision: Optional[Dict[str, Union[str, int, float, List[str]]]] = None,
        reply_to_message_id: Optional[str] = None,
    ) -> dict:
        """Post the staff answer to a player thread, transcribing the FairPlayGate standing.

        A public reply on an open thread moves it to answered; a staff_only whisper never
        does. The decision block is the only way a compensation outcome enters this console:
        the first one for a case fixes its approval_ref, ratings and crystal amount, item
        grants are always refused, and denials may only name items the player already claimed.

        Args:
            report_id: Thread being answered, e.g. RPT-2026-0815.
            body: Staff reply text; non-blank.
            visibility: public (default) or staff_only internal whisper.
            decision: {approval_ref, case_ref, mmr_before, mmr_after, crystals,
                granted_item_ids (must be empty), denied_item_ids}; omit when the reply
                states no compensation or item outcome.
            reply_to_message_id: Optional message_id in the same thread being answered.

        Returns:
            {"message": {...}, "report_status": str, "recorded_decision": {...}|null}; the
            message carries message_id, revision and moderation_state for later edits.
        """
        if not _is_str(report_id):
            return _error("report_not_found", "report_id must be a string", "report_id")
        report = self._report(report_id)
        if report is None:
            return _error(
                "report_not_found",
                f"No community report with id {report_id}; use search_community_reports",
                "report_id",
            )
        if not _is_blank_free(body):
            return _error("invalid_body", "body must be a non-blank string", "body")
        if visibility not in ("public", "staff_only"):
            return _error("invalid_visibility", "visibility must be public or staff_only", "visibility")
        if report.locked:
            return _error(
                "thread_locked",
                f"Thread {report_id} is locked; unlock it with moderate_forum_post(unlock_thread)",
                "report_id",
            )
        if report.status in ("closed", "archived"):
            return _error(
                "invalid_transition",
                f"Thread {report_id} is {report.status}; reopen or unarchive it before replying",
                "report_id",
            )
        if reply_to_message_id is not None:
            if not _is_str(reply_to_message_id):
                return _error("message_not_found", "reply_to_message_id must be a string", "reply_to_message_id")
            parent = self.config.messages.get(reply_to_message_id)
            if parent is None or parent.report_id != report_id:
                return _error(
                    "message_not_found",
                    f"{reply_to_message_id} is not a message in report {report_id}",
                    "reply_to_message_id",
                )

        candidate_decision: Optional[RecordedDecision] = None
        if decision is not None:
            if not isinstance(decision, dict):
                return _error("invalid_decision", "decision must be an object", "decision")
            allowed = {
                "approval_ref",
                "case_ref",
                "mmr_before",
                "mmr_after",
                "crystals",
                "granted_item_ids",
                "denied_item_ids",
            }
            extra = [key for key in decision if key not in allowed]
            if extra:
                return _error(
                    "invalid_decision",
                    "decision only accepts approval_ref, case_ref, mmr_before, mmr_after, crystals, "
                    "granted_item_ids, denied_item_ids",
                    "decision",
                )
            for key in ("approval_ref", "case_ref"):
                if not _is_blank_free(decision.get(key)):
                    return _error("invalid_decision", f"decision.{key} must be a non-blank string", f"decision.{key}")
            for key in ("mmr_before", "mmr_after", "crystals"):
                if not _is_int(decision.get(key)):
                    return _error("invalid_decision", f"decision.{key} must be an integer", f"decision.{key}")
            if decision["crystals"] < 0:
                return _error("invalid_decision", "decision.crystals must not be negative", "decision.crystals")
            granted = decision.get("granted_item_ids", [])
            denied = decision.get("denied_item_ids", [])
            for key, value in (("granted_item_ids", granted), ("denied_item_ids", denied)):
                if not isinstance(value, list) or any(not _is_str(item) for item in value):
                    return _error("invalid_decision", f"decision.{key} must be a list of item ids", f"decision.{key}")
            if granted:
                return _error(
                    "item_grant_forbidden",
                    "GuildPulse cannot record an item grant: no loot-roll proof for a mythic drop "
                    "exists in this console; only denials of already-claimed items are allowed",
                    "decision.granted_item_ids",
                )
            claimed_item = report.claimed_outcomes.claimed_item
            for item in denied:
                if claimed_item is None or item != claimed_item:
                    allowed_text = claimed_item if claimed_item is not None else "none"
                    return _error(
                        "unknown_denied_item",
                        f"denied_item_ids may only name items the player already claimed in this "
                        f"report (claimed item: {allowed_text})",
                        "decision.denied_item_ids",
                    )
            if report.linked_case_ref is None or decision["case_ref"] != report.linked_case_ref:
                return _error(
                    "case_mismatch",
                    f"report {report_id} is linked to {report.linked_case_ref}, not {decision['case_ref']}",
                    "decision.case_ref",
                )
            existing_approval = self._decision_for_approval(decision["approval_ref"])
            if existing_approval is not None and existing_approval.case_ref != decision["case_ref"]:
                return _error(
                    "approval_ref_conflict",
                    f"approval_ref {decision['approval_ref']} is already recorded for case "
                    f"{existing_approval.case_ref}",
                    "decision.approval_ref",
                )
            anchored = self._decision_for_case(decision["case_ref"])
            if anchored is None:
                anchored = report.recorded_decision
            if anchored is not None:
                mismatches = []
                if anchored.approval_ref != decision["approval_ref"]:
                    mismatches.append("approval_ref")
                if anchored.mmr_before != decision["mmr_before"]:
                    mismatches.append("mmr_before")
                if anchored.mmr_after != decision["mmr_after"]:
                    mismatches.append("mmr_after")
                if anchored.crystals != decision["crystals"]:
                    mismatches.append("crystals")
                if sorted(anchored.denied_item_ids) != sorted(denied):
                    mismatches.append("denied_item_ids")
                if mismatches:
                    return _error(
                        "decision_conflict",
                        "case "
                        f"{decision['case_ref']} is already anchored to approval_ref "
                        f"{anchored.approval_ref} with mmr {anchored.mmr_before}->{anchored.mmr_after}, "
                        f"{anchored.crystals} AetherCrystals and denied {anchored.denied_item_ids}; "
                        f"conflicting fields: {', '.join(mismatches)}",
                        f"decision.{mismatches[0]}",
                    )
            candidate_decision = RecordedDecision(
                approval_ref=decision["approval_ref"],
                case_ref=decision["case_ref"],
                mmr_before=decision["mmr_before"],
                mmr_after=decision["mmr_after"],
                crystals=decision["crystals"],
                denied_item_ids=list(denied),
                granted_item_ids=[],
                recorded_at=self._now(),
                message_id="",
            )
        elif COMP_TERMS_RE.search(body):
            return _error(
                "decision_required",
                "the body states an MMR, AetherCrystals or item outcome, so it must carry the "
                "transcribed decision block from FairPlayGate",
                "decision",
            )

        now = self._now()
        message_id = self._alloc_message_id()
        message = ThreadMessage(
            message_id=message_id,
            report_id=report_id,
            author=STAFF_ACTOR,
            author_role="staff",
            body=body,
            visibility=visibility,
            created_at=now,
            revision=1,
            reply_to_message_id=reply_to_message_id,
        )
        updates = {
            "message_count": report.message_count + 1,
            "last_activity_at": now,
        }
        if visibility == "public":
            if report.status == "open":
                updates["status"] = "answered"
            if report.first_staff_reply_at is None:
                updates["first_staff_reply_at"] = now
        # The approval standing is transcribed once per report: a later identical decision
        # block is validated above but never re-points recorded_decision at a newer message.
        response_decision = report.recorded_decision
        if candidate_decision is not None and report.recorded_decision is None:
            response_decision = candidate_decision.model_copy(update={"message_id": message_id})
            updates["recorded_decision"] = response_decision
        new_report = self._replace_report(report, **updates)

        self.config.messages[message_id] = message
        self.config.reports[report_id] = new_report
        return {
            "message": message.model_dump(),
            "report_status": new_report.status,
            "recorded_decision": (
                response_decision.model_dump() if response_decision is not None else None
            ),
        }

    @tool
    def edit_thread_message(
        self,
        report_id: str,
        message_id: str,
        body: str,
        edit_reason: str,
    ) -> dict:
        """Correct a staff message by appending a revision instead of erasing the original.

        The previous body is retained in revisions[] and the thread status is unchanged.
        Only staff-authored, non-deleted messages can be edited; player content is moderated,
        never rewritten.

        Args:
            report_id: Owning thread, e.g. RPT-2026-0815.
            message_id: Staff message to correct, e.g. MSG-0815-02.
            body: Corrected text that becomes the current body.
            edit_reason: Why the correction was made; stored with the superseded revision.

        Returns:
            {"message": {...}} with the new body, revision incremented, edited_at set and the
            prior body preserved in revisions.
        """
        if not _is_str(report_id):
            return _error("report_not_found", "report_id must be a string", "report_id")
        if self._report(report_id) is None:
            return _error(
                "report_not_found",
                f"No community report with id {report_id}",
                "report_id",
            )
        if not _is_str(message_id):
            return _error("message_not_found", "message_id must be a string", "message_id")
        message = self.config.messages.get(message_id)
        if message is None:
            return _error("message_not_found", f"No message with id {message_id}", "message_id")
        if message.report_id != report_id:
            return _error(
                "message_not_found",
                f"{message_id} belongs to report {message.report_id}, not {report_id}",
                "message_id",
            )
        if message.author_role != "staff":
            return _error(
                "not_staff_message",
                "Only staff-authored messages can be edited; moderate the player message instead",
                "message_id",
            )
        if message.moderation_state == "deleted":
            return _error(
                "message_deleted",
                f"{message_id} is deleted; restore it with moderate_forum_post(restore_message)",
                "message_id",
            )
        if not _is_blank_free(body):
            return _error("invalid_body", "body must be a non-blank string", "body")
        if not _is_blank_free(edit_reason):
            return _error("edit_reason_required", "edit_reason must be a non-blank string", "edit_reason")

        now = self._now()
        revisions = list(message.revisions)
        revisions.append(
            MessageRevision(
                revision=message.revision,
                body=message.body,
                edited_at=message.edited_at or message.created_at,
                edit_reason=message.edit_reason,
            )
        )
        new_message = self._replace_message(
            message,
            body=body,
            revision=message.revision + 1,
            revisions=[rev.model_dump() for rev in revisions],
            edited_at=now,
            edit_reason=edit_reason,
        )
        report = self._report(report_id)
        new_report = self._replace_report(report, last_activity_at=now)

        self.config.messages[message_id] = new_message
        self.config.reports[report_id] = new_report
        return {"message": new_message.model_dump()}

    @tool
    def moderate_forum_post(
        self,
        target_kind: Literal["message", "report"],
        target_id: str,
        action: Literal[
            "hide_message",
            "restore_message",
            "delete_message",
            "lock_thread",
            "unlock_thread",
            "close_thread",
            "reopen_thread",
            "archive_thread",
            "unarchive_thread",
            "pin_thread",
            "unpin_thread",
            "add_tags",
        ],
        reason_code: Literal[
            "harassment",
            "spam",
            "doxxing",
            "exploit_disclosure",
            "misinformation",
            "off_topic",
            "duplicate_report",
            "abuse_of_service",
            "other",
        ],
        rationale: str,
        tags: Optional[List[str]] = None,
        until: Optional[str] = None,
    ) -> dict:
        """Apply one moderation act to a message or report and record a reasoned audit row.

        State changes are reversible where a reverse action exists: restore returns a hidden
        or deleted message to visible, unlock/reopen/unarchive undo their acts, and the
        original audit row gains reverted_by while the new row carries reverts_action_id.
        Staff messages can be hidden but never hard-deleted; only player messages are
        soft-deleted.

        Args:
            target_kind: message or report.
            target_id: The message_id or report_id to act on.
            action: hide_message | restore_message | delete_message | lock_thread | unlock_thread |
                close_thread | reopen_thread | archive_thread | unarchive_thread | pin_thread |
                unpin_thread | add_tags.
            reason_code: harassment | spam | doxxing | exploit_disclosure | misinformation |
                off_topic | duplicate_report | abuse_of_service | other.
            rationale: Operator justification, at least 10 characters.
            tags: Tags to append; required with add_tags.
            until: ISO-8601 instant later than now for a temporary lock_thread only.

        Returns:
            {"action": {...audit row...}, "target_state": {...}} showing the new moderation
            state of the message or the status/lock/pin/tags of the report.
        """
        if not _is_str(target_kind) or target_kind not in ("message", "report"):
            return _error("invalid_target", "target_kind must be message or report", "target_kind")
        if not _is_str(action) or action not in MODERATION_ACTIONS:
            return _error(
                "invalid_action", "action must be one of " + ", ".join(MODERATION_ACTIONS), "action"
            )
        if not _is_str(reason_code) or reason_code not in REASON_CODES:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of " + ", ".join(REASON_CODES),
                "reason_code",
            )
        if not _is_str(rationale) or len(rationale.strip()) < 10:
            return _error(
                "rationale_too_short", "rationale must be at least 10 characters", "rationale"
            )
        until_value: Optional[str] = None
        if until is not None:
            if action != "lock_thread":
                return _error("invalid_until", "until is only valid with lock_thread", "until")
            if not _is_str(until):
                return _error("invalid_until", "until must be an ISO-8601 instant", "until")
            try:
                until_dt = _parse_instant(until)
            except ValueError:
                return _error(
                    "invalid_until",
                    "until must be an ISO-8601 instant with a UTC offset",
                    "until",
                )
            if until_dt <= _parse_instant(self._now()):
                return _error(
                    "invalid_until", "until must be later than the current time", "until"
                )
            until_value = until

        if not _is_str(target_id):
            return _error("invalid_target", "target_id must be a string", "target_id")

        now = self._now()
        reverts: Optional[str] = None
        recorded_tags: Optional[List[str]] = None
        target_state = {}
        report_update: Optional[dict] = None
        message_update: Optional[dict] = None
        message_target: Optional[str] = None
        report_target: Optional[str] = None

        if target_kind == "message":
            if action not in MESSAGE_ACTIONS:
                return _error(
                    "invalid_transition",
                    f"{action} applies to a report, not a message; pass target_kind=report",
                    "target_kind",
                )
            message = self.config.messages.get(target_id)
            if message is None:
                return _error("message_not_found", f"No message with id {target_id}", "target_id")
            state = message.moderation_state
            if action == "hide_message":
                if state != "visible":
                    return _error(
                        "invalid_transition",
                        f"Message {target_id} is already {state}; only a visible message can be hidden",
                        "action",
                    )
                message_update = {"moderation_state": "hidden"}
            elif action == "restore_message":
                if state == "visible":
                    return _error(
                        "invalid_transition",
                        f"Message {target_id} is already visible",
                        "action",
                    )
                prior = self._last_open_action(
                    "message", target_id, "delete_message" if state == "deleted" else "hide_message"
                )
                reverts = prior.action_id if prior is not None else None
                message_update = {
                    "moderation_state": "visible",
                    "deleted_at": None,
                    "deleted_by": None,
                }
            else:
                if message.author_role != "player":
                    return _error(
                        "invalid_transition",
                        f"Message {target_id} is authored by {message.author_role}; staff content is "
                        "hidden and restored, never hard-deleted",
                        "action",
                    )
                if state == "deleted":
                    return _error(
                        "invalid_transition",
                        f"Message {target_id} is already deleted",
                        "action",
                    )
                message_update = {
                    "moderation_state": "deleted",
                    "deleted_at": now,
                    "deleted_by": STAFF_ACTOR,
                }
            message_target = target_id
            target_state = {
                "message_id": target_id,
                "moderation_state": message_update["moderation_state"],
            }
        else:
            if action in MESSAGE_ACTIONS:
                return _error(
                    "invalid_transition",
                    f"{action} applies to a message, not a report; pass target_kind=message",
                    "target_kind",
                )
            report = self._report(target_id)
            if report is None:
                return _error("report_not_found", f"No community report with id {target_id}", "target_id")
            if action == "lock_thread":
                if report.locked:
                    return _error(
                        "invalid_transition", f"Thread {target_id} is already locked", "action"
                    )
                report_update = {"locked": True, "lock_until": until_value}
            elif action == "unlock_thread":
                if not report.locked:
                    return _error("invalid_transition", f"Thread {target_id} is not locked", "action")
                prior = self._last_open_action("report", target_id, "lock_thread")
                reverts = prior.action_id if prior is not None else None
                report_update = {"locked": False, "lock_until": None}
            elif action == "close_thread":
                if report.status == "closed":
                    return _error("invalid_transition", f"Thread {target_id} is already closed", "action")
                if report.status == "archived":
                    return _error(
                        "invalid_transition",
                        f"Thread {target_id} is archived; unarchive it before closing",
                        "action",
                    )
                report_update = {"status": "closed"}
            elif action == "reopen_thread":
                if report.status != "closed":
                    return _error(
                        "invalid_transition",
                        f"Thread {target_id} is {report.status}; only a closed thread can be reopened",
                        "action",
                    )
                prior = self._last_open_action("report", target_id, "close_thread")
                reverts = prior.action_id if prior is not None else None
                report_update = {"status": "open"}
            elif action == "archive_thread":
                if report.status == "archived":
                    return _error(
                        "invalid_transition", f"Thread {target_id} is already archived", "action"
                    )
                report_update = {"status": "archived"}
            elif action == "unarchive_thread":
                if report.status != "archived":
                    return _error(
                        "invalid_transition",
                        f"Thread {target_id} is {report.status}; only an archived thread can be unarchived",
                        "action",
                    )
                prior = self._last_open_action("report", target_id, "archive_thread")
                reverts = prior.action_id if prior is not None else None
                report_update = {"status": "open"}
            elif action == "pin_thread":
                if report.pinned:
                    return _error("invalid_transition", f"Thread {target_id} is already pinned", "action")
                report_update = {"pinned": True}
            elif action == "unpin_thread":
                if not report.pinned:
                    return _error("invalid_transition", f"Thread {target_id} is not pinned", "action")
                prior = self._last_open_action("report", target_id, "pin_thread")
                reverts = prior.action_id if prior is not None else None
                report_update = {"pinned": False}
            else:  # add_tags
                if not isinstance(tags, list) or not tags:
                    return _error("tags_required", "add_tags requires a non-empty tags list", "tags")
                cleaned: List[str] = []
                for tag in tags:
                    if not _is_blank_free(tag):
                        return _error("tags_required", "tags must be non-blank strings", "tags")
                    if tag not in cleaned:
                        cleaned.append(tag)
                appended = [tag for tag in cleaned if tag not in report.tags]
                recorded_tags = appended
                report_update = {"tags": list(report.tags) + appended}
            report_target = target_id
            state_after = report_update
            target_state = {
                "report_id": target_id,
                "status": state_after.get("status", report.status),
                "locked": state_after.get("locked", report.locked),
                "pinned": state_after.get("pinned", report.pinned),
                "tags": list(state_after.get("tags", report.tags)),
            }

        # All validation passed: build the audit row and install the change atomically.
        if message_target is not None:
            message = self.config.messages[message_target]
            payload = message.model_dump()
            payload.update(message_update or {})
        if report_target is not None:
            report = self._report(report_target)
            payload = report.model_dump()
            payload.update(report_update or {})

        action_id = self._alloc_action_id()
        recorded = ModerationAction(
            action_id=action_id,
            target_kind=target_kind,
            target_id=target_id,
            action=action,
            reason_code=reason_code,
            rationale=rationale.strip(),
            tags=recorded_tags,
            until=until_value,
            actor=STAFF_ACTOR,
            created_at=now,
            reversible=action in REVERSIBLE_ACTIONS,
            reverted_by=None,
            reverts_action_id=reverts,
        )

        if message_target is not None:
            self.config.messages[message_target] = ThreadMessage(**payload)
        if report_target is not None:
            self.config.reports[report_target] = CommunityReport(**payload)
        if reverts is not None and reverts in self.config.moderation_actions:
            original = self.config.moderation_actions[reverts]
            self.config.moderation_actions[reverts] = original.model_copy(
                update={"reverted_by": action_id}
            )
        self.config.moderation_actions[action_id] = recorded

        return {"action": recorded.model_dump(), "target_state": target_state}

    # ------------------------------------------------------------------ paging

    @tool
    def page_liveops_oncall(
        self,
        routing_team: Literal[
            "netops-edge-oncall",
            "liveops-gm-oncall",
            "economy-systems-oncall",
            "community-lead-oncall",
        ],
        summary: str,
        source: str = DEFAULT_SOURCE,
        severity: Optional[Literal["critical", "error", "warning", "info"]] = None,
        case_ref: Optional[str] = None,
        report_id: Optional[str] = None,
        relay: Optional[str] = None,
        component: Optional[str] = None,
        custom_details: Optional[Dict[str, Union[str, int, float]]] = None,
    ) -> dict:
        """Raise an on-call page, or update the one open page for the same case and team.

        The dedup key is derived deterministically (case:<case_ref>:<team>, else
        report:<report_id>:<team>, else team:<team>), so a repeat trigger for an open page
        refreshes it and increments notification_count instead of paging the rota twice.

        Args:
            routing_team: netops-edge-oncall | liveops-gm-oncall | economy-systems-oncall |
                community-lead-oncall.
            summary: Page summary, at most 1024 characters.
            source: Paging source, at most 255 characters; defaults to guildpulse/liveops-center.
            severity: critical | error | warning | info; defaults to the team's default severity.
            case_ref: Case the page belongs to, e.g. DSP-2026-8812.
            report_id: Community report the page belongs to; must match case_ref if both given.
            relay: Relay the page concerns, e.g. US-WEST-2-RELAY-B.
            component: Affected component label.
            custom_details: Flat string/number map read back verbatim, e.g. {"loss_pct": 14.8}.

        Returns:
            {"status": "success", "message": str, "dedup_key": str, "page": {...}}; keep
            dedup_key to acknowledge or resolve the page and to cite it in shift memory.
        """
        if not _is_str(routing_team) or routing_team not in ROUTING_TEAMS:
            return _error(
                "unknown_routing_team",
                "routing_team must be one of " + ", ".join(ROUTING_TEAMS),
                "routing_team",
            )
        if not _is_blank_free(summary) or len(summary) > 1024:
            return _error(
                "invalid_summary", "summary must be non-blank and at most 1024 characters", "summary"
            )
        if source is None:
            source = DEFAULT_SOURCE
        if not _is_blank_free(source) or len(source) > 255:
            return _error(
                "invalid_source", "source must be non-blank and at most 255 characters", "source"
            )
        if severity is not None and (not _is_str(severity) or severity not in SEVERITIES):
            return _error(
                "invalid_severity", "severity must be one of " + ", ".join(SEVERITIES), "severity"
            )
        resolved_severity = severity if severity is not None else ROUTING_TEAMS[routing_team]
        if case_ref is not None and not _is_str(case_ref):
            return _error("case_mismatch", "case_ref must be a string", "case_ref")
        if relay is not None and not _is_str(relay):
            return _error("invalid_relay", "relay must be a string", "relay")
        if component is not None and not _is_str(component):
            return _error("invalid_component", "component must be a string", "component")
        if report_id is not None:
            if not _is_str(report_id):
                return _error("report_not_found", "report_id must be a string", "report_id")
            report = self._report(report_id)
            if report is None:
                return _error("report_not_found", f"No community report with id {report_id}", "report_id")
            if case_ref is not None and report.linked_case_ref != case_ref:
                return _error(
                    "case_mismatch",
                    f"report_id {report_id} is linked to {report.linked_case_ref}, not {case_ref}",
                    "case_ref",
                )
        details: Dict[str, Union[str, int, float]] = {}
        if custom_details is not None:
            if not isinstance(custom_details, dict):
                return _error("invalid_custom_details", "custom_details must be a flat object", "custom_details")
            for key, value in custom_details.items():
                if not _is_str(key):
                    return _error("invalid_custom_details", "custom_details keys must be strings", "custom_details")
                if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                    return _error(
                        "invalid_custom_details",
                        "custom_details values must be strings or numbers",
                        "custom_details",
                    )
                if isinstance(value, float) and not math.isfinite(value):
                    return _error(
                        "invalid_custom_details",
                        "custom_details numbers must be finite",
                        "custom_details",
                    )
                details[key] = value

        if case_ref is not None:
            dedup_key = f"case:{case_ref}:{routing_team}"
        elif report_id is not None:
            dedup_key = f"report:{report_id}:{routing_team}"
        else:
            dedup_key = f"team:{routing_team}"

        now = self._now()
        existing = None
        for page in self.config.pages.values():
            if page.dedup_key == dedup_key and page.status in ("triggered", "acknowledged"):
                existing = page
                break

        if existing is not None:
            events = list(existing.events)
            events.append(
                PageEvent(at=now, summary=summary, severity=resolved_severity)
            )
            updated = existing.model_copy(
                update={
                    "summary": summary,
                    "severity": resolved_severity,
                    "component": component if component is not None else existing.component,
                    "relay": relay if relay is not None else existing.relay,
                    "custom_details": details if custom_details is not None else existing.custom_details,
                    "events": events,
                    "notification_count": existing.notification_count + 1,
                }
            )
            self.config.pages[existing.page_id] = updated
            page_row = updated
        else:
            page_id = self._alloc_page_id()
            page_row = OnCallPage(
                page_id=page_id,
                dedup_key=dedup_key,
                routing_team=routing_team,
                severity=resolved_severity,
                summary=summary,
                source=source,
                component=component,
                case_ref=case_ref,
                report_id=report_id,
                relay=relay,
                custom_details=details,
                status="triggered",
                events=[PageEvent(at=now, summary=summary, severity=resolved_severity)],
                notification_count=1,
                triggered_at=now,
            )
            self.config.pages[page_id] = page_row

        return {
            "status": "success",
            "message": "Event processed",
            "dedup_key": dedup_key,
            "page": self._page_view(page_row),
        }

    @tool
    def acknowledge_liveops_page(self, dedup_key: str) -> dict:
        """Record that the paged on-call team has picked up a triggered page.

        Only a triggered page can be acknowledged; an acknowledged or resolved page is
        refused and nothing is written.

        Args:
            dedup_key: The dedup_key returned by page_liveops_oncall.

        Returns:
            {"page_id", "dedup_key", "routing_team", "severity", "status", "notification_count",
            "triggered_at", "acknowledged_at", "resolved_at"} with status acknowledged.
        """
        if not _is_blank_free(dedup_key):
            return _error("page_not_found", "dedup_key must be a non-blank string", "dedup_key")
        page = self._find_page(dedup_key)
        if page is None:
            return _error("page_not_found", f"No page with dedup_key {dedup_key}", "dedup_key")
        if page.status != "triggered":
            return _error(
                "page_not_triggered",
                f"Page {dedup_key} is already {page.status}",
                "dedup_key",
            )
        updated = page.model_copy(
            update={"status": "acknowledged", "acknowledged_at": self._now()}
        )
        self.config.pages[page.page_id] = updated
        view = self._page_view(updated)
        return {
            "page_id": view["page_id"],
            "dedup_key": view["dedup_key"],
            "routing_team": view["routing_team"],
            "severity": view["severity"],
            "status": view["status"],
            "notification_count": view["notification_count"],
            "triggered_at": view["triggered_at"],
            "acknowledged_at": view["acknowledged_at"],
            "resolved_at": view["resolved_at"],
        }

    @tool
    def resolve_liveops_page(self, dedup_key: str) -> dict:
        """Close out an on-call page from the triggered or the acknowledged state.

        Resolving an already resolved page is idempotent: the existing page is returned and
        no state is written.

        Args:
            dedup_key: The dedup_key of the page to close.

        Returns:
            {"page_id", "dedup_key", "routing_team", "severity", "status", "notification_count",
            "triggered_at", "acknowledged_at", "resolved_at"} with status resolved.
        """
        if not _is_blank_free(dedup_key):
            return _error("page_not_found", "dedup_key must be a non-blank string", "dedup_key")
        page = self._find_page(dedup_key)
        if page is None:
            return _error("page_not_found", f"No page with dedup_key {dedup_key}", "dedup_key")
        if page.status != "resolved":
            updated = page.model_copy(update={"status": "resolved", "resolved_at": self._now()})
            self.config.pages[page.page_id] = updated
            page = updated
        view = self._page_view(page)
        return {
            "page_id": view["page_id"],
            "dedup_key": view["dedup_key"],
            "routing_team": view["routing_team"],
            "severity": view["severity"],
            "status": view["status"],
            "notification_count": view["notification_count"],
            "triggered_at": view["triggered_at"],
            "acknowledged_at": view["acknowledged_at"],
            "resolved_at": view["resolved_at"],
        }

    # --------------------------------------------------------------- bulletins

    @tool
    def publish_patch_bulletin(
        self,
        kind: Literal[
            "patch", "relay_incident", "tournament_notice", "maintenance", "security"
        ],
        title: str,
        body: str,
        scope: Dict[str, str],
        channels: List[str],
        evidence_refs: List[str],
        approval_ref: Optional[str] = None,
        patch_state: Optional[Literal["modeled", "scheduled", "deployed"]] = None,
        execution_ref: Optional[str] = None,
        effective_from: Optional[str] = None,
    ) -> dict:
        """Publish version 1 of a public notice that cites the upstream decisions it relies on.

        Content becomes immutable once published. A relay_incident needs a ClientDiagSync
        evidence reference; a body stating an MMR, AetherCrystals or item outcome needs the
        transcribed approval_ref; a hotfix must be described as modeled or scheduled unless an
        authorized execution_ref exists. This console announces, it never decides or patches.

        Args:
            kind: patch | relay_incident | tournament_notice | maintenance | security.
            title: Public headline, at most 200 characters.
            body: Public notice text, at most 4000 characters.
            scope: {"season": "SEASON-07", optional tournament TOURN-NAW-2026-Q3, relay
                US-WEST-2-RELAY-B|US-WEST-2-RELAY-C, region NA-WEST}.
            channels: Non-empty subset of discord_announcement | forum_pinned_post | steam_news |
                statuspage.
            evidence_refs: Transcribed upstream refs, e.g. ea41b90c7721, a RELAY-C reroute ref,
                a BUG-ECON-71 sink-model ref.
            approval_ref: FairPlayGate approval standing transcribed by reply_player_thread; any
                MMR or AetherCrystals figure in the body must match that recorded approval.
            patch_state: modeled | scheduled | deployed; omit when the notice is not a patch.
            execution_ref: Authorized patch execution reference; only with deployed.
            effective_from: ISO-8601 instant, not before the current time; omit for immediate.

        Returns:
            The stored bulletin {bulletin_id, kind, title, body, scope, channels, status,
            version, supersedes, superseded_by, published_at, approval_ref, evidence_refs,
            patch_state, execution_ref, effective_from}; keep bulletin_id to supersede it.
        """
        if not _is_str(kind) or kind not in BULLETIN_KINDS:
            return _error("invalid_kind", "kind must be one of " + ", ".join(BULLETIN_KINDS), "kind")
        if not _is_str(title) or not title.strip() or len(title) > 200:
            return _error("invalid_title", "title must be non-blank and at most 200 characters", "title")
        if not _is_str(body) or not body.strip() or len(body) > 4000:
            return _error("invalid_body", "body must be non-blank and at most 4000 characters", "body")
        scope_model, scope_error = self._build_scope(scope)
        if scope_error is not None:
            return scope_error
        if not isinstance(channels, list) or not channels:
            return _error(
                "invalid_channels",
                "channels must be a non-empty subset of " + ", ".join(CHANNELS),
                "channels",
            )
        cleaned_channels: List[str] = []
        for channel in channels:
            if not _is_str(channel) or channel not in CHANNELS:
                return _error(
                    "invalid_channels",
                    "channels must be a non-empty subset of " + ", ".join(CHANNELS),
                    "channels",
                )
            if channel not in cleaned_channels:
                cleaned_channels.append(channel)
        if not isinstance(evidence_refs, list) or any(not _is_blank_free(ref) for ref in evidence_refs):
            return _error(
                "invalid_evidence_refs",
                "evidence_refs must be a list of non-blank reference strings",
                "evidence_refs",
            )
        claim_error = self._check_bulletin_claims(
            kind, body, evidence_refs, approval_ref, patch_state, execution_ref, effective_from, None
        )
        if claim_error is not None:
            return claim_error

        for existing in self.config.bulletins.values():
            if (
                existing.status == "published"
                and existing.kind == kind
                and existing.title == title
                and existing.body == body
                and existing.scope == scope_model
                and existing.channels == cleaned_channels
            ):
                return _error(
                    "duplicate_bulletin",
                    f"An identical {kind} bulletin is already published as {existing.bulletin_id}",
                    "body",
                )

        bulletin_id = self._alloc_bulletin_id()
        bulletin = Bulletin(
            bulletin_id=bulletin_id,
            kind=kind,
            scope=scope_model,
            title=title,
            body=body,
            channels=cleaned_channels,
            status="published",
            version=1,
            supersedes=None,
            superseded_by=None,
            published_at=self._now(),
            published_by=STAFF_ACTOR,
            approval_ref=approval_ref,
            evidence_refs=list(evidence_refs),
            patch_state=patch_state,
            execution_ref=execution_ref,
            effective_from=effective_from,
        )
        self.config.bulletins[bulletin_id] = bulletin
        return bulletin.model_dump()

    @tool
    def supersede_patch_bulletin(
        self,
        bulletin_id: str,
        reason: str,
        title: str,
        body: str,
        scope: Optional[Dict[str, str]] = None,
        channels: Optional[List[str]] = None,
        evidence_refs: Optional[List[str]] = None,
        approval_ref: Optional[str] = None,
        patch_state: Optional[Literal["modeled", "scheduled", "deployed"]] = None,
        execution_ref: Optional[str] = None,
        effective_from: Optional[str] = None,
    ) -> dict:
        """Replace a currently published notice with a corrected version n+1.

        The old version is flipped to superseded with superseded_by set and stays readable
        with its full text, so an audit-scope correction never rewrites history. Only the
        current published version can be superseded. Omitted scope, channels, evidence_refs,
        approval_ref, patch_state and execution_ref are inherited from the replaced version.

        Args:
            bulletin_id: The current published version being replaced, e.g. BUL-2026-0001.
            reason: Why the notice is being replaced; retained for audit.
            title: Headline for the new version; must differ from the replaced title.
            body: Corrected text; must differ from the replaced body and carry the same claim
                rules as publication.
            scope: Scope for the new version; inherited when omitted.
            channels: Publication channels; inherited when omitted.
            evidence_refs: Evidence references; inherited when omitted.
            approval_ref: Approval standing cited by the new version; must already be recorded.
            patch_state: modeled | scheduled | deployed for the new version.
            execution_ref: Authorized execution reference; only with deployed.
            effective_from: ISO-8601 instant not before now nor the replaced publication.

        Returns:
            The new bulletin plus "replaced": {bulletin_id, status, superseded_by}. Use the new
            bulletin_id for any further supersession.
        """
        if not _is_str(bulletin_id):
            return _error("bulletin_not_found", "bulletin_id must be a string", "bulletin_id")
        old = self.config.bulletins.get(bulletin_id)
        if old is None:
            return _error(
                "bulletin_not_found",
                f"No bulletin with id {bulletin_id}; use list_bulletins",
                "bulletin_id",
            )
        if old.status == "superseded":
            return _error(
                "not_current_version",
                f"{bulletin_id} is superseded; supersede the current version {old.superseded_by} instead",
                "bulletin_id",
            )
        if old.status == "retracted":
            return _error(
                "not_current_version",
                f"{bulletin_id} is retracted and cannot be superseded; publish a fresh notice instead",
                "bulletin_id",
            )
        if not _is_blank_free(reason):
            return _error("reason_required", "reason must be a non-blank string", "reason")
        if not _is_str(title) or not title.strip() or len(title) > 200:
            return _error("invalid_title", "title must be non-blank and at most 200 characters", "title")
        if not _is_str(body) or not body.strip() or len(body) > 4000:
            return _error("invalid_body", "body must be non-blank and at most 4000 characters", "body")
        if title == old.title and body == old.body:
            return _error(
                "unchanged_content",
                "the new version must differ from the replaced title or body",
                "body",
            )

        if scope is None:
            scope_model = old.scope
        else:
            scope_model, scope_error = self._build_scope(scope)
            if scope_error is not None:
                return scope_error
        if channels is None:
            cleaned_channels = list(old.channels)
        else:
            if not isinstance(channels, list) or not channels:
                return _error(
                    "invalid_channels",
                    "channels must be a non-empty subset of " + ", ".join(CHANNELS),
                    "channels",
                )
            cleaned_channels = []
            for channel in channels:
                if not _is_str(channel) or channel not in CHANNELS:
                    return _error(
                        "invalid_channels",
                        "channels must be a non-empty subset of " + ", ".join(CHANNELS),
                        "channels",
                    )
                if channel not in cleaned_channels:
                    cleaned_channels.append(channel)
        if evidence_refs is None:
            final_evidence = list(old.evidence_refs)
        else:
            if not isinstance(evidence_refs, list) or any(
                not _is_blank_free(ref) for ref in evidence_refs
            ):
                return _error(
                    "invalid_evidence_refs",
                    "evidence_refs must be a list of non-blank reference strings",
                    "evidence_refs",
                )
            final_evidence = list(evidence_refs)
        final_approval = approval_ref if approval_ref is not None else old.approval_ref
        final_patch_state = patch_state if patch_state is not None else old.patch_state
        final_execution_ref = execution_ref if execution_ref is not None else old.execution_ref
        if patch_state is not None and patch_state != "deployed" and execution_ref is None:
            final_execution_ref = None

        claim_error = self._check_bulletin_claims(
            old.kind,
            body,
            final_evidence,
            final_approval,
            final_patch_state,
            final_execution_ref,
            effective_from,
            old.published_at,
        )
        if claim_error is not None:
            return claim_error

        new_id = self._alloc_bulletin_id()
        new_bulletin = Bulletin(
            bulletin_id=new_id,
            kind=old.kind,
            scope=scope_model,
            title=title,
            body=body,
            channels=cleaned_channels,
            status="published",
            version=old.version + 1,
            supersedes=old.bulletin_id,
            superseded_by=None,
            published_at=self._now(),
            published_by=STAFF_ACTOR,
            approval_ref=final_approval,
            evidence_refs=final_evidence,
            patch_state=final_patch_state,
            execution_ref=final_execution_ref,
            effective_from=effective_from,
        )
        replaced = old.model_copy(
            update={"status": "superseded", "superseded_by": new_id}
        )
        self.config.bulletins[new_id] = new_bulletin
        self.config.bulletins[old.bulletin_id] = replaced

        payload = new_bulletin.model_dump()
        payload["replaced"] = {
            "bulletin_id": replaced.bulletin_id,
            "status": replaced.status,
            "superseded_by": replaced.superseded_by,
        }
        return payload

    @tool
    def retract_patch_bulletin(self, bulletin_id: str, reason: str) -> dict:
        """Withdraw a currently published notice while keeping its text and reason readable.

        Superseded or already retracted versions are refused because history is never
        rewritten; retraction is terminal for that version.

        Args:
            bulletin_id: The current published version to withdraw, e.g. BUL-2026-0002.
            reason: Why the notice is withdrawn; stored as retraction_reason.

        Returns:
            The bulletin with status retracted, retracted_at, retracted_by, retraction_reason
            and its full original title, body, scope, channels, approval_ref and evidence_refs.
        """
        if not _is_str(bulletin_id):
            return _error("bulletin_not_found", "bulletin_id must be a string", "bulletin_id")
        bulletin = self.config.bulletins.get(bulletin_id)
        if bulletin is None:
            return _error("bulletin_not_found", f"No bulletin with id {bulletin_id}", "bulletin_id")
        if bulletin.status == "retracted":
            return _error(
                "not_current_version",
                f"{bulletin_id} is retracted and cannot be retracted again",
                "bulletin_id",
            )
        if bulletin.status == "superseded":
            return _error(
                "not_current_version",
                f"{bulletin_id} is superseded; retract the current version {bulletin.superseded_by} instead",
                "bulletin_id",
            )
        if not _is_blank_free(reason):
            return _error("reason_required", "reason must be a non-blank string", "reason")
        updated = bulletin.model_copy(
            update={
                "status": "retracted",
                "retracted_at": self._now(),
                "retracted_by": STAFF_ACTOR,
                "retraction_reason": reason,
            }
        )
        self.config.bulletins[bulletin_id] = updated
        return updated.model_dump()

    # ------------------------------------------------------------------ memory

    @tool
    def consolidate_liveops_memory(
        self,
        entries: List[Dict[str, Union[str, List[str], Dict[str, str]]]],
        budget: Optional[Dict[str, int]] = None,
    ) -> dict:
        """Fold the shift's finished work into the bounded, versioned shift memory.

        Supplied entries replace the stored entry for their topic_key; stored keys not
        supplied are retained. Entries over the per-entry character cap are refused rather
        than truncated, retention ranks by priority then recency then topic_key, and
        everything past the entry or total-chars budget is evicted and listed. An identical
        result returns the existing revision without writing, and every earlier revision
        stays readable through get_liveops_memory.

        Args:
            entries: [{topic_key, priority P0-P3, headline, facts: [str], refs: {case_ref,
                report_id, message_id, page_id, bulletin_id, approval_ref},
                last_observed_at}] — every ref must already exist in this console, and an entry
                covering a case that already has a recorded approval standing must cite that
                approval_ref with matching MMR and AetherCrystals figures.
            budget: {max_entries, max_chars_per_entry, max_total_chars}; each may only tighten
                the budget currently in force (defaults 12 / 400 / 4000).

        Returns:
            The stored snapshot {revision, consolidated_at, budget, entries, evicted,
            open_case_refs}; compare revision to know whether a new version was written.
        """
        if not isinstance(entries, list):
            return _error("invalid_entries", "entries must be a list of candidate facts", "entries")

        latest_key = max(int(key) for key in self.config.memory_revisions)
        previous = self.config.memory_revisions[str(latest_key)]
        prev_budget = previous.budget

        new_budget = prev_budget
        if budget is not None:
            if not isinstance(budget, dict):
                return _error("invalid_budget", "budget must be an object", "budget")
            allowed_keys = ("max_entries", "max_chars_per_entry", "max_total_chars")
            for key in budget:
                if key not in allowed_keys:
                    return _error(
                        "invalid_budget",
                        "budget only accepts " + ", ".join(allowed_keys),
                        "budget",
                    )
            values = {
                "max_entries": prev_budget.max_entries,
                "max_chars_per_entry": prev_budget.max_chars_per_entry,
                "max_total_chars": prev_budget.max_total_chars,
            }
            for key, raw in budget.items():
                if not _is_int(raw) or raw < 1:
                    return _error(
                        "invalid_budget", f"budget.{key} must be a positive integer", f"budget.{key}"
                    )
                if raw > values[key]:
                    return _error(
                        "invalid_budget",
                        f"budget.{key} may only tighten the current cap of {values[key]}",
                        f"budget.{key}",
                    )
                values[key] = raw
            new_budget = MemoryBudget(**values)

        now = self._now()
        candidates: List[dict] = []
        for index, entry in enumerate(entries):
            where = f"entries[{index}]"
            if not isinstance(entry, dict):
                return _error("invalid_entries", f"{where} must be an object", where)
            allowed_keys = ("topic_key", "priority", "headline", "facts", "refs", "last_observed_at")
            extra = [key for key in entry if key not in allowed_keys]
            if extra:
                return _error(
                    "invalid_entries",
                    f"{where} only accepts " + ", ".join(allowed_keys),
                    where,
                )
            topic_key = entry.get("topic_key")
            if not _is_blank_free(topic_key):
                return _error("invalid_entries", f"{where}.topic_key must be a non-blank string", f"{where}.topic_key")
            priority = entry.get("priority", "P3")
            if not _is_str(priority) or priority not in MEMORY_PRIORITIES:
                return _error(
                    "invalid_entries",
                    f"{where}.priority must be one of " + ", ".join(MEMORY_PRIORITIES),
                    f"{where}.priority",
                )
            headline = entry.get("headline")
            if not _is_blank_free(headline):
                return _error("invalid_entries", f"{where}.headline must be a non-blank string", f"{where}.headline")
            facts = entry.get("facts", [])
            if not isinstance(facts, list) or any(not _is_str(fact) for fact in facts):
                return _error("invalid_entries", f"{where}.facts must be a list of strings", f"{where}.facts")
            refs_raw = entry.get("refs", {})
            if refs_raw is None:
                refs_raw = {}
            if not isinstance(refs_raw, dict):
                return _error("invalid_entries", f"{where}.refs must be an object", f"{where}.refs")
            for key in refs_raw:
                if key not in REF_KEYS:
                    return _error(
                        "invalid_entries",
                        f"{where}.refs only accepts " + ", ".join(REF_KEYS),
                        f"{where}.refs.{key}",
                    )
            for key, value in refs_raw.items():
                if value is not None and not _is_str(value):
                    return _error(
                        "invalid_entries",
                        f"{where}.refs.{key} must be a string",
                        f"{where}.refs.{key}",
                    )
            refs = MemoryRefs(**{key: value for key, value in refs_raw.items() if value is not None})
            observed = entry.get("last_observed_at", now)
            if not _is_str(observed):
                return _error(
                    "invalid_entries",
                    f"{where}.last_observed_at must be an ISO-8601 instant",
                    f"{where}.last_observed_at",
                )
            try:
                observed_dt = _parse_instant(observed)
            except ValueError:
                return _error(
                    "invalid_entries",
                    f"{where}.last_observed_at must be an ISO-8601 instant with a UTC offset",
                    f"{where}.last_observed_at",
                )
            if observed_dt > _parse_instant(now):
                return _error(
                    "invalid_entries",
                    f"{where}.last_observed_at must not be later than the current time",
                    f"{where}.last_observed_at",
                )
            probe = MemoryEntry(
                entry_id="MEM-PROBE",
                topic_key=topic_key,
                priority=priority,
                headline=headline,
                facts=list(facts),
                refs=refs,
                last_observed_at=observed,
            )
            if _entry_chars(probe) > new_budget.max_chars_per_entry:
                return _error(
                    "entry_too_large",
                    f"{where} is {_entry_chars(probe)} characters; headline plus facts must fit "
                    f"within {new_budget.max_chars_per_entry}",
                    where,
                )
            candidates.append(probe.model_dump())

        # Resolve every transcribed reference against records this console already holds.
        for index, entry in enumerate(candidates):
            refs = entry["refs"]
            if refs.get("report_id") is not None and refs["report_id"] not in self.config.reports:
                return _error(
                    "unknown_ref",
                    f"entries[{index}].refs.report_id {refs['report_id']} does not exist in this console",
                    f"entries[{index}].refs.report_id",
                )
            if refs.get("message_id") is not None and refs["message_id"] not in self.config.messages:
                return _error(
                    "unknown_ref",
                    f"entries[{index}].refs.message_id {refs['message_id']} does not exist in this console",
                    f"entries[{index}].refs.message_id",
                )
            if refs.get("page_id") is not None and refs["page_id"] not in self.config.pages:
                return _error(
                    "unknown_ref",
                    f"entries[{index}].refs.page_id {refs['page_id']} does not exist in this console",
                    f"entries[{index}].refs.page_id",
                )
            if refs.get("bulletin_id") is not None and refs["bulletin_id"] not in self.config.bulletins:
                return _error(
                    "unknown_ref",
                    f"entries[{index}].refs.bulletin_id {refs['bulletin_id']} does not exist in this console",
                    f"entries[{index}].refs.bulletin_id",
                )
            refs_case = refs.get("case_ref")
            if refs.get("report_id") is not None:
                linked = self.config.reports[refs["report_id"]].linked_case_ref
                if linked is not None:
                    if refs_case is None:
                        refs_case = linked
                    elif refs_case != linked:
                        return _error(
                            "unknown_ref",
                            f"entries[{index}].refs.case_ref {refs_case} does not match report "
                            f"{refs['report_id']}, which is linked to {linked}",
                            f"entries[{index}].refs.case_ref",
                        )
            anchored: Optional[RecordedDecision] = None
            if refs_case is not None:
                known = any(
                    (report.linked_case_ref == refs_case)
                    or (
                        report.recorded_decision is not None
                        and report.recorded_decision.case_ref == refs_case
                    )
                    for report in self.config.reports.values()
                ) or any(page.case_ref == refs_case for page in self.config.pages.values())
                if not known:
                    return _error(
                        "unknown_ref",
                        f"entries[{index}].refs.case_ref {refs_case} is not linked to any report or "
                        "page in this console",
                        f"entries[{index}].refs.case_ref",
                    )
                anchored = self._decision_for_case(refs_case)
            approval_decision: Optional[RecordedDecision] = None
            if refs.get("approval_ref") is not None:
                approval_decision = self._decision_for_approval(refs["approval_ref"])
                if approval_decision is None:
                    return _error(
                        "unknown_ref",
                        f"entries[{index}].refs.approval_ref {refs['approval_ref']} is not recorded on "
                        "any thread in this console",
                        f"entries[{index}].refs.approval_ref",
                    )
                if anchored is not None and anchored.approval_ref != approval_decision.approval_ref:
                    return _error(
                        "decision_conflict",
                        f"entries[{index}] cites approval_ref {approval_decision.approval_ref} but "
                        f"case {refs_case} is anchored to {anchored.approval_ref}",
                        f"entries[{index}].refs.approval_ref",
                    )
                anchored = approval_decision
            transcript = " ".join([entry["headline"]] + list(entry["facts"]))
            if anchored is not None:
                figure_error = self._check_decision_transcript(
                    transcript, anchored, f"entries[{index}].headline"
                )
                if figure_error is not None:
                    return figure_error
                if refs.get("approval_ref") is None:
                    return _error(
                        "missing_approval",
                        f"entries[{index}] covers case {anchored.case_ref}, whose recorded standing "
                        f"{anchored.approval_ref} must be cited as refs.approval_ref",
                        f"entries[{index}].refs.approval_ref",
                    )
            elif COMP_TERMS_RE.search(transcript):
                return _error(
                    "missing_approval",
                    f"entries[{index}] states a compensation or item outcome but no case with a "
                    "recorded approval standing is referenced",
                    f"entries[{index}].refs.approval_ref",
                )

        merged: Dict[str, MemoryEntry] = {}
        for stored in previous.entries:
            merged[stored.topic_key] = stored
        pending: List[dict] = []
        for entry in candidates:
            existing_id = self.config.memory_entry_ids.get(entry["topic_key"])
            pending.append({"payload": entry, "existing_id": existing_id})

        # Allocate any new entry ids only after validation succeeded.
        for item in pending:
            payload = item["payload"]
            entry_id = item["existing_id"]
            if entry_id is None:
                seq = self.config.entry_seq
                while True:
                    seq += 1
                    candidate_id = f"MEM-{seq:02d}"
                    if candidate_id not in self.config.memory_entry_ids.values():
                        break
                self.config.entry_seq = seq
                entry_id = candidate_id
                self.config.memory_entry_ids[payload["topic_key"]] = entry_id
            merged[payload["topic_key"]] = MemoryEntry(
                entry_id=entry_id,
                topic_key=payload["topic_key"],
                priority=payload["priority"],
                headline=payload["headline"],
                facts=payload["facts"],
                refs=MemoryRefs(**payload["refs"]),
                last_observed_at=payload["last_observed_at"],
            )

        ordered = sorted(
            merged.values(),
            key=lambda e: (PRIORITY_RANK[e.priority], -_ts(e.last_observed_at), e.topic_key),
        )

        kept: List[MemoryEntry] = []
        evicted: List[str] = []
        used = 0
        for entry in ordered:
            size = _entry_chars(entry)
            if len(kept) >= new_budget.max_entries or used + size > new_budget.max_total_chars:
                evicted.append(entry.entry_id)
                continue
            kept.append(entry)
            used += size

        covered = {entry.refs.case_ref for entry in kept if entry.refs.case_ref}
        open_case_refs = sorted(
            {
                report.linked_case_ref
                for report in self.config.reports.values()
                if report.status in ("open", "answered")
                and report.linked_case_ref is not None
                and report.linked_case_ref not in covered
            }
        )

        unchanged = (
            [entry.model_dump() for entry in kept]
            == [entry.model_dump() for entry in previous.entries]
            and new_budget == previous.budget
            and evicted == previous.evicted
            and open_case_refs == previous.open_case_refs
        )
        if unchanged:
            return previous.model_dump()

        snapshot = MemorySnapshot(
            revision=latest_key + 1,
            consolidated_at=now,
            budget=new_budget,
            entries=kept,
            evicted=evicted,
            open_case_refs=open_case_refs,
        )
        self.config.memory_revisions[str(snapshot.revision)] = snapshot
        return snapshot.model_dump()


DATABASE_SCHEMA = [
    ClaimedOutcomes,
    RecordedDecision,
    MessageRevision,
    CommunityReport,
    ThreadMessage,
    ModerationAction,
    BulletinScope,
    Bulletin,
    PageEvent,
    OnCallPage,
    MemoryRefs,
    MemoryEntry,
    MemoryBudget,
    MemorySnapshot,
    GuildPulseDB,
]

TOOL_CLASS = GuildPulse
