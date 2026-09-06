"""Todoist REST API v2 environment for a facilities walkthrough checklist.

Projects become walkthrough areas, sections are rooms, tasks are deferred-repair
checklist items, comments are walkthrough notes, and labels are repair
categories. The environment ships pre-seeded with the built-in Inbox, the
Facility Walkthrough project, four sections, six labels, seven January tasks,
and one boiler-inspection comment.
"""

import calendar
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

VALID_COLORS = {
    "berry_red", "red", "orange", "yellow", "olive_green", "lime_green", "green",
    "mint_green", "teal", "sky_blue", "light_blue", "blue", "grape", "violet",
    "purple", "lavender", "magenta", "salmon", "charcoal", "grey", "taupe",
}

MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class Due(BaseModel):
    """Due-date object attached to a task (null when unset)."""
    date: str = Field(..., description="Due date in YYYY-MM-DD")
    datetime: Optional[str] = Field(default=None, description="RFC3339 UTC datetime, or null for a date-only due")
    string: str = Field(default="", description="Original human-readable due string")
    timezone: Optional[str] = Field(default=None, description="IANA timezone, or null for a date-only due")
    is_recurring: bool = Field(default=False, description="Whether the due date recurs")


class Duration(BaseModel):
    """Time-estimate object attached to a task (null when unset)."""
    amount: int = Field(..., gt=0, description="Positive duration amount")
    unit: str = Field(..., description="Duration unit: minute or day")


class Attachment(BaseModel):
    """Attachment object on a comment."""
    resource_type: str = Field(..., description="Attachment resource type (e.g. file)")
    file_url: str = Field(..., description="URL to the attachment file")
    file_type: str = Field(..., description="MIME type of the attachment")
    file_name: str = Field(..., description="File name of the attachment")


class Project(BaseModel):
    """A top-level container (walkthrough area) that owns sections, tasks and comments."""
    id: str = Field(..., description="Server-assigned project ID")
    name: str = Field(..., description="Project display name")
    comment_count: int = Field(default=0, ge=0, description="Number of comments attached to the project")
    order: int = Field(default=0, ge=0, description="Sort position under the same parent; 0 for Inbox")
    color: str = Field(default="grey", description="Valid color identifier")
    is_shared: bool = Field(default=False, description="Sharing flag")
    is_favorite: bool = Field(default=False, description="Favorite flag")
    is_inbox_project: bool = Field(default=False, description="True only for the built-in Inbox")
    is_team_inbox: bool = Field(default=False, description="Team inbox flag")
    view_style: str = Field(default="list", description="Display style: list or board")
    url: str = Field(default="", description="Read-only web URL for the project")
    parent_id: Optional[str] = Field(default=None, description="Parent project ID, or null for top-level")


class Section(BaseModel):
    """A room-level sub-division of a project."""
    id: str = Field(..., description="Server-assigned section ID")
    project_id: str = Field(..., description="Owning project ID")
    order: int = Field(default=0, ge=0, description="Sort position among sections of the same project")
    name: str = Field(..., description="Room/section name")


class Task(BaseModel):
    """A deferred-repair checklist item."""
    id: str = Field(..., description="Server-assigned task ID")
    content: str = Field(..., description="Task title")
    description: str = Field(default="", description="Optional detailed notes")
    project_id: str = Field(..., description="Owning project ID")
    section_id: Optional[str] = Field(default=None, description="Owning section ID, or null when directly in the project")
    parent_id: Optional[str] = Field(default=None, description="Parent task ID for a subtask, or null")
    order: int = Field(default=0, ge=0, description="Sort hint under the same parent")
    labels: List[str] = Field(default_factory=list, description="Label names applied to the task")
    priority: int = Field(default=1, ge=1, le=4, description="Task priority 1 (normal) through 4 (urgent)")
    due: Optional[Due] = Field(default=None, description="Due object or null")
    duration: Optional[Duration] = Field(default=None, description="Duration object or null")
    creator_id: Optional[str] = Field(default=None, description="Read-only creator user ID")
    assignee_id: Optional[str] = Field(default=None, description="Assignee user ID or null")
    assigner_id: Optional[str] = Field(default=None, description="Assigner user ID or null")
    comment_count: int = Field(default=0, ge=0, description="Number of comments attached to the task")
    is_completed: bool = Field(default=False, description="Completion flag; completed tasks are excluded from get_tasks")
    created_at: str = Field(default="", description="Creation timestamp in RFC3339 UTC")
    url: str = Field(default="", description="Read-only web URL for the task")


class Comment(BaseModel):
    """A free-form walkthrough note attached to exactly one task or project."""
    id: str = Field(..., description="Server-assigned comment ID")
    task_id: Optional[str] = Field(default=None, description="Parent task ID, or null for a project comment")
    project_id: Optional[str] = Field(default=None, description="Parent project ID, or null for a task comment")
    content: str = Field(..., description="Note text")
    attachment: Optional[Attachment] = Field(default=None, description="Attachment object or null")
    posted_at: str = Field(default="", description="Posting timestamp in RFC3339 UTC")


class Label(BaseModel):
    """A repair-category tag referenced by tasks by name."""
    id: str = Field(..., description="Server-assigned label ID")
    name: str = Field(..., description="Label name")
    color: str = Field(default="charcoal", description="Valid color identifier")
    order: int = Field(default=0, ge=0, description="Sort position among labels")
    is_favorite: bool = Field(default=False, description="Favorite flag")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------
def _seed_projects() -> Dict[str, Project]:
    return {
        "220474322": Project(
            id="220474322", name="Inbox", comment_count=0, order=0, color="grey",
            is_shared=False, is_favorite=False, is_inbox_project=True, is_team_inbox=False,
            view_style="list", url="https://todoist.com/showProject?id=220474322", parent_id=None,
        ),
        "2203306142": Project(
            id="2203306142", name="Facility Walkthrough", comment_count=0, order=1, color="blue",
            is_shared=False, is_favorite=False, is_inbox_project=False, is_team_inbox=False,
            view_style="list", url="https://todoist.com/showProject?id=2203306142", parent_id=None,
        ),
    }


def _seed_sections() -> Dict[str, Section]:
    return {
        "7025": Section(id="7025", project_id="2203306142", order=1, name="Community Room"),
        "7026": Section(id="7026", project_id="2203306142", order=2, name="Dining Hall"),
        "7027": Section(id="7027", project_id="2203306142", order=3, name="Boiler Room"),
        "7028": Section(id="7028", project_id="2203306142", order=4, name="Exterior & Common Areas"),
    }


def _seed_labels() -> Dict[str, Label]:
    return {
        "2156154810": Label(id="2156154810", name="Electrical", color="orange", order=1, is_favorite=False),
        "2156154811": Label(id="2156154811", name="HVAC", color="sky_blue", order=2, is_favorite=False),
        "2156154812": Label(id="2156154812", name="Plumbing", color="blue", order=3, is_favorite=False),
        "2156154813": Label(id="2156154813", name="Inspection", color="mint_green", order=4, is_favorite=False),
        "2156154814": Label(id="2156154814", name="Safety", color="red", order=5, is_favorite=False),
        "2156154815": Label(id="2156154815", name="Deferred", color="taupe", order=6, is_favorite=False),
    }


def _seed_tasks() -> Dict[str, Task]:
    def date_only(d: str, s: str) -> Due:
        return Due(date=d, datetime=None, string=s, timezone=None, is_recurring=False)

    return {
        "2996104331": Task(
            id="2996104331", content="Replace flickering ceiling lights in community room", description="",
            project_id="2203306142", section_id="7025", parent_id=None, order=1,
            labels=["Electrical"], priority=2, due=date_only("2025-01-20", "January 20"), duration=None,
            creator_id="2671355", assignee_id=None, assigner_id=None, comment_count=0,
            is_completed=False, created_at="2025-01-02T09:00:00.000000Z",
            url="https://todoist.com/showTask?id=2996104331",
        ),
        "2996104332": Task(
            id="2996104332", content="Repair dining-hall thermostat", description="",
            project_id="2203306142", section_id="7026", parent_id=None, order=1,
            labels=["HVAC"], priority=3, due=date_only("2025-01-10", "January 10"), duration=None,
            creator_id="2671355", assignee_id=None, assigner_id=None, comment_count=0,
            is_completed=False, created_at="2025-01-02T09:05:00.000000Z",
            url="https://todoist.com/showTask?id=2996104332",
        ),
        "2996104340": Task(
            id="2996104340", content="Annual boiler inspection",
            description="Book certified inspection; walkthrough flagged low pressure reading.",
            project_id="2203306142", section_id="7027", parent_id=None, order=1,
            labels=["Inspection", "Safety"], priority=1, due=date_only("2025-01-15", "January 15"), duration=None,
            creator_id="2671355", assignee_id=None, assigner_id=None, comment_count=1,
            is_completed=False, created_at="2025-01-03T16:40:00.000000Z",
            url="https://todoist.com/showTask?id=2996104340",
        ),
        "2996104333": Task(
            id="2996104333", content="Fix leaky faucet in community-room kitchen", description="",
            project_id="2203306142", section_id="7025", parent_id=None, order=2,
            labels=["Plumbing"], priority=2, due=date_only("2025-01-25", "January 25"), duration=None,
            creator_id="2671355", assignee_id=None, assigner_id=None, comment_count=0,
            is_completed=False, created_at="2025-01-02T09:10:00.000000Z",
            url="https://todoist.com/showTask?id=2996104333",
        ),
        "2996104334": Task(
            id="2996104334", content="Replace dining-hall exit-sign battery", description="",
            project_id="2203306142", section_id="7026", parent_id=None, order=2,
            labels=["Safety"], priority=2, due=date_only("2025-01-05", "January 5"), duration=None,
            creator_id="2671355", assignee_id=None, assigner_id=None, comment_count=0,
            is_completed=False, created_at="2025-01-02T09:15:00.000000Z",
            url="https://todoist.com/showTask?id=2996104334",
        ),
        "2996104335": Task(
            id="2996104335", content="Check boiler pressure gauge and log reading", description="",
            project_id="2203306142", section_id="7027", parent_id=None, order=2,
            labels=["Inspection"], priority=1, due=date_only("2025-01-08", "January 8"), duration=None,
            creator_id="2671355", assignee_id=None, assigner_id=None, comment_count=0,
            is_completed=False, created_at="2025-01-02T09:20:00.000000Z",
            url="https://todoist.com/showTask?id=2996104335",
        ),
        "2996104336": Task(
            id="2996104336", content="Repair exterior door hinge at east entrance", description="",
            project_id="2203306142", section_id="7028", parent_id=None, order=1,
            labels=["Deferred"], priority=3, due=date_only("2025-01-30", "January 30"), duration=None,
            creator_id="2671355", assignee_id=None, assigner_id=None, comment_count=0,
            is_completed=False, created_at="2025-01-02T09:25:00.000000Z",
            url="https://todoist.com/showTask?id=2996104336",
        ),
    }


def _seed_comments() -> Dict[str, Comment]:
    return {
        "2992679863": Comment(
            id="2992679863", task_id="2996104340", project_id=None,
            content="Walkthrough 01/03: pressure reading low; book certified inspection before Jan 15.",
            attachment=None, posted_at="2025-01-03T17:00:00.000000Z",
        ),
    }


class MainModel(BaseModel):
    """Top-level scenario model holding the complete Todoist state."""
    current_time: str = Field(default="2025-01-06T08:00:00.000000Z", description="Current time as an RFC3339 UTC string")
    projects: Dict[str, Project] = Field(default_factory=_seed_projects, description="Projects keyed by project ID")
    sections: Dict[str, Section] = Field(default_factory=_seed_sections, description="Sections keyed by section ID")
    tasks: Dict[str, Task] = Field(default_factory=_seed_tasks, description="Tasks keyed by task ID")
    comments: Dict[str, Comment] = Field(default_factory=_seed_comments, description="Comments keyed by comment ID")
    labels: Dict[str, Label] = Field(default_factory=_seed_labels, description="Labels keyed by label ID")
    next_project_id: int = Field(default=2203306145, ge=0, description="Deterministic project ID counter")
    next_section_id: int = Field(default=7029, ge=0, description="Deterministic section ID counter")
    next_task_id: int = Field(default=2996104341, ge=0, description="Deterministic task ID counter")
    next_comment_id: int = Field(default=2992679864, ge=0, description="Deterministic comment ID counter")
    next_label_id: int = Field(default=2156154816, ge=0, description="Deterministic label ID counter")


DATABASE_SCHEMA = [Due, Duration, Attachment, Project, Section, Task, Comment, Label, MainModel]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class TodoistFacilityChecklist:
    """Todoist REST API v2 environment for a facilities walkthrough checklist."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # -- helpers ------------------------------------------------------------
    def _error(self, message: str, code: int, tag: str, extra: Optional[dict] = None) -> dict:
        return {"error": message, "error_code": code, "error_tag": tag, "error_extra": extra or {}}

    def _new_project_id(self) -> str:
        pid = str(self.config.next_project_id)
        self.config.next_project_id += 1
        return pid

    def _new_section_id(self) -> str:
        sid = str(self.config.next_section_id)
        self.config.next_section_id += 1
        return sid

    def _new_task_id(self) -> str:
        tid = str(self.config.next_task_id)
        self.config.next_task_id += 1
        return tid

    def _new_comment_id(self) -> str:
        cid = str(self.config.next_comment_id)
        self.config.next_comment_id += 1
        return cid

    def _new_label_id(self) -> str:
        lid = str(self.config.next_label_id)
        self.config.next_label_id += 1
        return lid

    def _inbox_id(self) -> Optional[str]:
        for p in self.config.projects.values():
            if p.is_inbox_project:
                return p.id
        return None

    def _current_date_str(self) -> str:
        return self.config.current_time[:10]

    def _current_date_obj(self) -> date:
        return date.fromisoformat(self.config.current_time[:10])

    def _next_weekday(self, base: date, target: int) -> date:
        delta = (target - base.weekday()) % 7
        if delta == 0:
            delta = 7
        return base + timedelta(days=delta)

    def _parse_iso_date(self, s: str) -> Optional[date]:
        try:
            return date.fromisoformat(s)
        except ValueError:
            return None

    def _parse_rfc3339(self, s: str) -> Optional[datetime]:
        text = s.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None

    def _resolve_date_phrase(self, phrase: str, base: date) -> Optional[date]:
        phrase = phrase.strip().lower()
        if not phrase:
            return None
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", phrase)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                return None
        if phrase in ("today", "tod"):
            return base
        if phrase in ("tomorrow", "tmr", "tom"):
            return base + timedelta(days=1)
        if phrase in ("yesterday", "yest"):
            return base - timedelta(days=1)
        m = re.fullmatch(r"next\s+([a-z]+)", phrase)
        if m and m.group(1) in WEEKDAYS:
            return self._next_weekday(base, WEEKDAYS[m.group(1)])
        if phrase in WEEKDAYS:
            return self._next_weekday(base, WEEKDAYS[phrase])
        if phrase in ("next week", "in a week"):
            return base + timedelta(days=7)
        if phrase == "next month":
            year = base.year
            month = base.month + 1
            if month == 13:
                year += 1
                month = 1
            day = min(base.day, calendar.monthrange(year, month)[1])
            return date(year, month, day)
        m = re.fullmatch(r"([a-z]+)\s+(\d{1,2})(?:\s+(\d{4}))?", phrase)
        if m and m.group(1) in MONTHS:
            month = MONTHS[m.group(1)]
            day = int(m.group(2))
            year = int(m.group(3)) if m.group(3) else base.year
            try:
                return date(year, month, day)
            except ValueError:
                return None
        m = re.fullmatch(r"(\d{1,2})\s+([a-z]+)(?:\s+(\d{4}))?", phrase)
        if m and m.group(2) in MONTHS:
            month = MONTHS[m.group(2)]
            day = int(m.group(1))
            year = int(m.group(3)) if m.group(3) else base.year
            try:
                return date(year, month, day)
            except ValueError:
                return None
        return None

    def _parse_due_string(self, due_string: str):
        """Parse a natural-language due string into (date, time_or_None, is_recurring)."""
        text = due_string.strip()
        if not text:
            return None
        lower = text.lower()
        if lower.startswith("every "):
            rest = lower[len("every "):].strip()
            if rest in ("day", "days", "daily"):
                return (self._current_date_obj(), None, True)
            if rest in ("week", "weeks", "weekly"):
                return (self._current_date_obj(), None, True)
            if rest in ("month", "months", "monthly"):
                return (self._current_date_obj(), None, True)
            if rest in WEEKDAYS:
                return (self._next_weekday(self._current_date_obj(), WEEKDAYS[rest]), None, True)
            date_obj = self._resolve_date_phrase(rest, self._current_date_obj())
            if date_obj is None:
                return None
            return (date_obj, None, True)
        time_match = re.search(r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", lower)
        phrase = lower
        time_obj = None
        if time_match:
            hour = int(time_match.group(1))
            minute = int(time_match.group(2) or 0)
            ampm = time_match.group(3)
            if ampm == "pm" and hour < 12:
                hour += 12
            elif ampm == "am" and hour == 12:
                hour = 0
            if hour > 23 or minute > 59:
                return None
            phrase = (lower[:time_match.start()] + " " + lower[time_match.end():]).strip()
            time_obj = (hour, minute)
        date_obj = self._resolve_date_phrase(phrase, self._current_date_obj())
        if date_obj is None:
            return None
        return (date_obj, time_obj, False)

    def _resolve_due_input(self, due_string, due_date, due_datetime, due_lang):
        """Resolve due params into a Due model. Returns ('ok', Due) or ('error', msg)."""
        provided = [x for x in (due_string, due_date, due_datetime) if x is not None]
        if len(provided) > 1:
            return ("error", "Provide only one of due_string, due_date, due_datetime")
        if not provided:
            return ("none", None)
        if due_string is not None:
            parsed = self._parse_due_string(due_string)
            if parsed is None:
                return ("error", "Invalid due_string: " + due_string)
            date_obj, time_obj, recurring = parsed
            if time_obj is not None:
                dt = datetime(date_obj.year, date_obj.month, date_obj.day, time_obj[0], time_obj[1])
                due = Due(date=date_obj.isoformat(), datetime=dt.strftime("%Y-%m-%dT%H:%M:%S.000000Z"),
                          string=due_string, timezone="UTC", is_recurring=recurring)
            else:
                due = Due(date=date_obj.isoformat(), datetime=None, string=due_string,
                          timezone=None, is_recurring=recurring)
            return ("ok", due)
        if due_date is not None:
            d = self._parse_iso_date(due_date)
            if d is None:
                return ("error", "Invalid due_date: " + due_date)
            due = Due(date=d.isoformat(), datetime=None, string=due_date, timezone=None, is_recurring=False)
            return ("ok", due)
        dt = self._parse_rfc3339(due_datetime)
        if dt is None:
            return ("error", "Invalid due_datetime: " + due_datetime)
        due = Due(date=dt.date().isoformat(), datetime=dt.strftime("%Y-%m-%dT%H:%M:%S.000000Z"),
                  string=due_datetime, timezone="UTC", is_recurring=False)
        return ("ok", due)

    def _next_section_order(self, project_id: str) -> int:
        orders = [s.order for s in self.config.sections.values() if s.project_id == project_id]
        return (max(orders) + 1) if orders else 1

    def _next_label_order(self) -> int:
        orders = [lb.order for lb in self.config.labels.values()]
        return (max(orders) + 1) if orders else 1

    def _next_task_order(self, project_id: str, section_id: Optional[str], parent_id: Optional[str]) -> int:
        orders = []
        for t in self.config.tasks.values():
            if parent_id is not None:
                if t.parent_id == parent_id:
                    orders.append(t.order)
            else:
                if t.parent_id is None and t.project_id == project_id and t.section_id == section_id:
                    orders.append(t.order)
        return (max(orders) + 1) if orders else 1

    def _ensure_labels_exist(self, labels: list):
        names = {lb.name for lb in self.config.labels.values()}
        for lb in labels:
            if lb not in names:
                return False, lb
        return True, None

    def _dedup_labels(self, labels: list) -> list:
        seen = set()
        out = []
        for lb in labels:
            if lb not in seen:
                seen.add(lb)
                out.append(lb)
        return out

    def _collect_task_tree(self, task_id: str) -> list:
        result = [task_id]
        for t in list(self.config.tasks.values()):
            if t.parent_id == task_id:
                result.extend(self._collect_task_tree(t.id))
        return result

    def _delete_task_tree(self, task_id: str) -> None:
        for tid in self._collect_task_tree(task_id):
            if tid not in self.config.tasks:
                continue
            for cid in [cid for cid, c in self.config.comments.items() if c.task_id == tid]:
                del self.config.comments[cid]
            del self.config.tasks[tid]

    def _delete_section(self, section_id: str) -> None:
        for tid in [tid for tid, t in self.config.tasks.items()
                    if t.section_id == section_id and t.parent_id is None]:
            self._delete_task_tree(tid)
        del self.config.sections[section_id]

    def _collect_project_ids(self, project_id: str) -> list:
        result = [project_id]
        for p in list(self.config.projects.values()):
            if p.parent_id == project_id:
                result.extend(self._collect_project_ids(p.id))
        return result

    def _delete_project_tree(self, project_id: str) -> None:
        for pid in self._collect_project_ids(project_id):
            for cid in [cid for cid, c in self.config.comments.items() if c.project_id == pid]:
                del self.config.comments[cid]
            for sid in [sid for sid, s in self.config.sections.items() if s.project_id == pid]:
                self._delete_section(sid)
            for tid in [tid for tid, t in self.config.tasks.items()
                        if t.project_id == pid and t.parent_id is None]:
                self._delete_task_tree(tid)
            del self.config.projects[pid]

    def _move_task_to_end(self, task: Task) -> None:
        if task.parent_id is not None:
            siblings = [t for t in self.config.tasks.values() if t.parent_id == task.parent_id and t.id != task.id]
        else:
            siblings = [t for t in self.config.tasks.values()
                        if t.parent_id is None and t.project_id == task.project_id
                        and t.section_id == task.section_id and t.id != task.id]
        task.order = (max(t.order for t in siblings) + 1) if siblings else 1

    # -- filter language ----------------------------------------------------
    def _tokenize_filter(self, s: str) -> list:
        tokens = []
        i = 0
        n = len(s)
        while i < n:
            c = s[i]
            if c.isspace():
                i += 1
                continue
            if c in "()&|!":
                tokens.append(("op", c))
                i += 1
                continue
            if c == "#":
                j = i + 1
                while j < n and s[j] not in "()&|!":
                    j += 1
                name = s[i + 1:j].strip()
                if not name:
                    raise ValueError("Empty project name in filter")
                tokens.append(("project", name))
                i = j
                continue
            if c == "@":
                j = i + 1
                while j < n and s[j] not in "()&|!":
                    j += 1
                name = s[i + 1:j].strip()
                if not name:
                    raise ValueError("Empty label name in filter")
                tokens.append(("label", name))
                i = j
                continue
            j = i
            while j < n and not s[j].isspace() and s[j] not in "()&|!":
                j += 1
            tokens.append(("word", s[i:j]))
            i = j
        return tokens

    def _compile_filter(self, filter_str: str):
        tokens = self._tokenize_filter(filter_str)
        if not tokens:
            raise ValueError("Empty filter")
        pos = [0]

        def peek():
            return tokens[pos[0]] if pos[0] < len(tokens) else None

        def advance():
            tok = tokens[pos[0]]
            pos[0] += 1
            return tok

        def parse_or():
            left = parse_and()
            while True:
                tok = peek()
                if tok and tok[0] == "op" and tok[1] == "|":
                    advance()
                    right = parse_and()

                    def _or(t, l=left, r=right):
                        return l(t) or r(t)
                    left = _or
                else:
                    return left

        def parse_and():
            left = parse_unary()
            while True:
                tok = peek()
                if tok and tok[0] == "op" and tok[1] == "&":
                    advance()
                    right = parse_unary()

                    def _and(t, l=left, r=right):
                        return l(t) and r(t)
                    left = _and
                else:
                    return left

        def parse_unary():
            tok = peek()
            if tok and tok[0] == "op" and tok[1] == "!":
                advance()
                inner = parse_unary()

                def _not(t, f=inner):
                    return not f(t)
                return _not
            return parse_primary()

        def parse_due_pred():
            advance()  # consume 'due'
            direction = "on"
            tok = peek()
            if tok and tok[0] == "word":
                stripped = tok[1].lower().rstrip(":")
                if stripped in ("before", "after", "on"):
                    direction = stripped
                    advance()
                    tok = peek()
                    if tok and tok[0] == "word" and tok[1] == ":":
                        advance()
                        tok = peek()
            if tok and tok[0] == "word" and tok[1] == ":":
                advance()
                tok = peek()
            parts = []
            while tok and tok[0] == "word":
                parts.append(tok[1])
                advance()
                tok = peek()
            if not parts:
                raise ValueError("Missing date in 'due' filter")
            phrase = " ".join(parts)
            target = self._resolve_date_phrase(phrase, self._current_date_obj())
            if target is None:
                raise ValueError("Invalid date in 'due' filter: " + phrase)
            target_str = target.isoformat()
            if direction == "before":
                def _before(t, d=target_str):
                    due = self._task_due_date(t)
                    return due is not None and due <= d
                return _before
            if direction == "after":
                def _after(t, d=target_str):
                    due = self._task_due_date(t)
                    return due is not None and due >= d
                return _after

            def _on(t, d=target_str):
                return self._task_due_date(t) == d
            return _on

        def parse_primary():
            tok = peek()
            if tok is None:
                raise ValueError("Unexpected end of filter")
            if tok[0] == "op" and tok[1] == "(":
                advance()
                expr = parse_or()
                tok2 = peek()
                if not (tok2 and tok2[0] == "op" and tok2[1] == ")"):
                    raise ValueError("Missing closing parenthesis in filter")
                advance()
                return expr
            if tok[0] == "project":
                advance()
                name = tok[1]

                def _project(t, n=name):
                    return self._task_project_name(t) == n
                return _project
            if tok[0] == "label":
                advance()
                name = tok[1]

                def _label(t, n=name):
                    return n in t.labels
                return _label
            if tok[0] == "word":
                word = tok[1].lower()
                if word == "due":
                    return parse_due_pred()
                if word == "overdue":
                    advance()

                    def _overdue(t):
                        return self._task_overdue(t)
                    return _overdue
                if word == "today":
                    advance()
                    today = self._current_date_str()

                    def _today(t, d=today):
                        return self._task_due_on(t, d)
                    return _today
                if word == "no":
                    advance()
                    nxt = peek()
                    if nxt and nxt[0] == "word" and nxt[1].lower() == "date":
                        advance()

                        def _no_date(t):
                            return t.due is None
                        return _no_date
                    raise ValueError("Invalid filter: expected 'date' after 'no'")
                if word == "7":
                    advance()
                    nxt = peek()
                    if nxt and nxt[0] == "word" and nxt[1].lower() == "days":
                        advance()

                        def _7days(t):
                            return self._task_due_within_days(t, 7)
                        return _7days
                    raise ValueError("Invalid filter: expected 'days' after '7'")
                m = re.fullmatch(r"p([1-4])", word)
                if m:
                    advance()
                    prio = int(m.group(1))

                    def _prio(t, p=prio):
                        return t.priority == p
                    return _prio
                raise ValueError("Unknown filter term: " + tok[1])
            raise ValueError("Unexpected token in filter")

        pred = parse_or()
        if pos[0] != len(tokens):
            raise ValueError("Invalid filter: unexpected trailing tokens")
        return pred

    def _task_project_name(self, task: Task) -> str:
        p = self.config.projects.get(task.project_id)
        return p.name if p else ""

    def _task_due_date(self, task: Task) -> Optional[str]:
        return task.due.date if task.due is not None else None

    def _task_overdue(self, task: Task) -> bool:
        if task.due is None:
            return False
        if task.due.datetime:
            return task.due.datetime < self.config.current_time
        return task.due.date < self._current_date_str()

    def _task_due_on(self, task: Task, date_str: str) -> bool:
        return task.due is not None and task.due.date == date_str

    def _task_due_within_days(self, task: Task, days: int) -> bool:
        if task.due is None:
            return False
        start = self._current_date_str()
        end = (self._current_date_obj() + timedelta(days=days)).isoformat()
        return start <= task.due.date <= end

    # -- Projects -----------------------------------------------------------
    @tool
    def get_projects(self) -> list:
        """List all projects, including the built-in Inbox.

        Args:
            No arguments.

        Returns:
            A list of Project objects.
        """
        projects = sorted(self.config.projects.values(), key=lambda p: (p.order, p.id))
        return [p.model_dump() for p in projects]

    @tool
    def create_project(self, name: str, parent_id: Optional[str] = None, color: str = "grey",
                       is_favorite: bool = False, view_style: str = "list") -> dict:
        """Create a project (walkthrough area).

        Args:
            name: Required project name.
            parent_id: Optional parent project ID for a subproject.
            color: Valid color identifier; defaults to grey.
            is_favorite: Favorite flag; defaults to false.
            view_style: Display style, list or board; defaults to list.

        Returns:
            The created Project.
        """
        if not name or not name.strip():
            return self._error("Project name is required", 400, "INVALID_ARGUMENT_VALUE")
        if color not in VALID_COLORS:
            return self._error("Invalid color: " + str(color), 400, "INVALID_ARGUMENT_VALUE")
        if view_style not in ("list", "board"):
            return self._error("view_style must be 'list' or 'board'", 400, "INVALID_ARGUMENT_VALUE")
        if parent_id is not None:
            if parent_id not in self.config.projects:
                return self._error("Parent project not found", 404, "NOT_FOUND")
            siblings = [p for p in self.config.projects.values() if p.parent_id == parent_id]
        else:
            siblings = [p for p in self.config.projects.values() if p.parent_id is None]
        order = (max(p.order for p in siblings) + 1) if siblings else 1
        pid = self._new_project_id()
        project = Project(
            id=pid, name=name.strip(), comment_count=0, order=order, color=color,
            is_shared=False, is_favorite=is_favorite, is_inbox_project=False,
            is_team_inbox=False, view_style=view_style,
            url="https://todoist.com/showProject?id=" + pid, parent_id=parent_id,
        )
        self.config.projects[pid] = project
        return project.model_dump()

    @tool
    def update_project(self, project_id: str, name: Optional[str] = None, color: Optional[str] = None,
                       is_favorite: Optional[bool] = None, view_style: Optional[str] = None) -> dict:
        """Update an existing project.

        Args:
            project_id: Project ID from get_projects/create_project.
            name: New project name.
            color: New valid color identifier.
            is_favorite: New favorite flag.
            view_style: New display style, list or board.

        Returns:
            The updated Project.
        """
        if project_id not in self.config.projects:
            return self._error("Project not found", 404, "NOT_FOUND")
        project = self.config.projects[project_id]
        new_name = project.name
        new_color = project.color
        new_fav = project.is_favorite
        new_style = project.view_style
        if name is not None:
            if not name.strip():
                return self._error("Project name cannot be empty", 400, "INVALID_ARGUMENT_VALUE")
            new_name = name.strip()
        if color is not None:
            if color not in VALID_COLORS:
                return self._error("Invalid color: " + str(color), 400, "INVALID_ARGUMENT_VALUE")
            new_color = color
        if is_favorite is not None:
            new_fav = is_favorite
        if view_style is not None:
            if view_style not in ("list", "board"):
                return self._error("view_style must be 'list' or 'board'", 400, "INVALID_ARGUMENT_VALUE")
            new_style = view_style
        project.name = new_name
        project.color = new_color
        project.is_favorite = new_fav
        project.view_style = new_style
        return project.model_dump()

    @tool
    def delete_project(self, project_id: str):
        """Delete a project and everything under it.

        Args:
            project_id: Project ID from get_projects/create_project; must not be the Inbox.

        Returns:
            None on success.
        """
        if project_id not in self.config.projects:
            return self._error("Project not found", 404, "NOT_FOUND")
        if self.config.projects[project_id].is_inbox_project:
            return self._error("The Inbox project cannot be deleted", 400, "INVALID_ARGUMENT_VALUE")
        self._delete_project_tree(project_id)
        return None

    # -- Sections -----------------------------------------------------------
    @tool
    def get_sections(self, project_id: Optional[str] = None) -> list:
        """List sections, optionally filtered by project.

        Args:
            project_id: Optional filter by owning project ID.

        Returns:
            A list of Section objects.
        """
        sections = [s for s in self.config.sections.values()
                    if project_id is None or s.project_id == project_id]
        sections.sort(key=lambda s: (s.order, s.id))
        return [s.model_dump() for s in sections]

    @tool
    def create_section(self, project_id: str, name: str, order: Optional[int] = None) -> dict:
        """Create a section (room) inside a project.

        Args:
            project_id: Owning project ID from get_projects/create_project.
            name: Required room/section name.
            order: Optional explicit sort position; defaults to appended last.

        Returns:
            The created Section.
        """
        if project_id not in self.config.projects:
            return self._error("Project not found", 404, "NOT_FOUND")
        if not name or not name.strip():
            return self._error("Section name is required", 400, "INVALID_ARGUMENT_VALUE")
        if order is not None and order < 0:
            return self._error("order must be non-negative", 400, "INVALID_ARGUMENT_VALUE")
        sid = self._new_section_id()
        section = Section(
            id=sid, project_id=project_id,
            order=order if order is not None else self._next_section_order(project_id),
            name=name.strip(),
        )
        self.config.sections[sid] = section
        return section.model_dump()

    @tool
    def update_section(self, section_id: str, name: str) -> dict:
        """Rename an existing section.

        Args:
            section_id: Section ID from get_sections/create_section.
            name: Required new section name.

        Returns:
            The updated Section.
        """
        if section_id not in self.config.sections:
            return self._error("Section not found", 404, "NOT_FOUND")
        if not name or not name.strip():
            return self._error("Section name is required", 400, "INVALID_ARGUMENT_VALUE")
        section = self.config.sections[section_id]
        section.name = name.strip()
        return section.model_dump()

    @tool
    def delete_section(self, section_id: str):
        """Delete a section and all of its tasks.

        Args:
            section_id: Section ID from get_sections/create_section.

        Returns:
            None on success.
        """
        if section_id not in self.config.sections:
            return self._error("Section not found", 404, "NOT_FOUND")
        self._delete_section(section_id)
        return None

    # -- Tasks --------------------------------------------------------------
    @tool
    def get_tasks(self, project_id: Optional[str] = None, section_id: Optional[str] = None,
                  label: Optional[str] = None, filter: Optional[str] = None,
                  lang: Optional[str] = None, ids: Optional[str] = None) -> list:
        """Query active checklist tasks.

        Args:
            project_id: Return only tasks in this project.
            section_id: Return only tasks in this section.
            label: Return only tasks carrying this label name.
            filter: Todoist filter-language query (overdue, today, 7 days, p1,
                #Project, @Label, due before: Jan 31, (today | overdue) & #X).
            lang: IETF language tag for non-English filters (English-only here).
            ids: Comma-separated task IDs to return.

        Returns:
            A list of active Task objects; an error dict on an invalid filter.
        """
        tasks = [t for t in self.config.tasks.values() if not t.is_completed]
        if project_id is not None:
            tasks = [t for t in tasks if t.project_id == project_id]
        if section_id is not None:
            tasks = [t for t in tasks if t.section_id == section_id]
        if label is not None:
            tasks = [t for t in tasks if label in t.labels]
        if ids is not None:
            id_set = {x.strip() for x in ids.split(",") if x.strip()}
            tasks = [t for t in tasks if t.id in id_set]
        if filter is not None:
            try:
                pred = self._compile_filter(filter)
            except ValueError as exc:
                return self._error(str(exc), 400, "INVALID_FILTER")
            tasks = [t for t in tasks if pred(t)]
        tasks.sort(key=lambda t: (t.project_id, t.section_id or "", t.parent_id or "", t.order, t.id))
        return [t.model_dump() for t in tasks]

    @tool
    def create_task(self, content: str, description: str = "", project_id: Optional[str] = None,
                    section_id: Optional[str] = None, parent_id: Optional[str] = None,
                    order: Optional[int] = None, labels: Optional[list] = None,
                    priority: int = 1, due_string: Optional[str] = None,
                    due_date: Optional[str] = None, due_datetime: Optional[str] = None,
                    due_lang: Optional[str] = None, assignee_id: Optional[str] = None,
                    duration: Optional[int] = None, duration_unit: Optional[str] = None) -> dict:
        """Create a deferred-repair checklist item.

        Args:
            content: Required task title.
            description: Optional task notes; default empty.
            project_id: Owning project ID; defaults to Inbox.
            section_id: Owning section ID, or null for directly in the project.
            parent_id: Parent task ID to create a subtask.
            order: Optional explicit sort position; defaults to appended last.
            labels: Label names to apply; default empty.
            priority: 1 normal, 2 medium, 3 high, 4 urgent; default 1.
            due_string: Natural-language due date parsed server-side.
            due_date: Date-only due date in YYYY-MM-DD.
            due_datetime: Exact due datetime in RFC3339 UTC.
            due_lang: Two-letter language code for non-English due_string.
            assignee_id: User ID to assign the task.
            duration: Positive duration amount; requires duration_unit.
            duration_unit: minute or day; requires duration.

        Returns:
            The created Task.
        """
        if not content or not content.strip():
            return self._error("Task content is required", 400, "INVALID_ARGUMENT_VALUE")
        if priority not in (1, 2, 3, 4):
            return self._error("priority must be between 1 and 4", 400, "INVALID_ARGUMENT_VALUE")
        if order is not None and order < 0:
            return self._error("order must be non-negative", 400, "INVALID_ARGUMENT_VALUE")
        label_list = labels if labels is not None else []
        if not isinstance(label_list, list):
            return self._error("labels must be a list of label names", 400, "INVALID_ARGUMENT_VALUE")
        ok, bad = self._ensure_labels_exist(label_list)
        if not ok:
            return self._error("Unknown label: " + str(bad), 400, "INVALID_ARGUMENT_VALUE")

        eff_project = project_id
        eff_section = section_id
        if parent_id is not None:
            if parent_id not in self.config.tasks:
                return self._error("Parent task not found", 404, "NOT_FOUND")
            parent = self.config.tasks[parent_id]
            if parent.is_completed:
                return self._error("Cannot add a subtask to a completed task", 400, "INVALID_ARGUMENT_VALUE")
            if project_id is not None and project_id != parent.project_id:
                return self._error("project_id conflicts with the parent task", 400, "INVALID_ARGUMENT_VALUE")
            if section_id is not None and section_id != parent.section_id:
                return self._error("section_id conflicts with the parent task", 400, "INVALID_ARGUMENT_VALUE")
            eff_project = parent.project_id
            eff_section = parent.section_id
        if eff_project is None:
            inbox = self._inbox_id()
            if inbox is None:
                return self._error("Inbox project not found", 404, "NOT_FOUND")
            eff_project = inbox
        if eff_project not in self.config.projects:
            return self._error("Project not found", 404, "NOT_FOUND")
        if eff_section is not None:
            if eff_section not in self.config.sections:
                return self._error("Section not found", 404, "NOT_FOUND")
            if self.config.sections[eff_section].project_id != eff_project:
                return self._error("Section does not belong to the project", 400, "INVALID_ARGUMENT_VALUE")

        due = None
        if any(x is not None for x in (due_string, due_date, due_datetime)):
            status, result = self._resolve_due_input(due_string, due_date, due_datetime, due_lang)
            if status == "error":
                return self._error(result, 400, "INVALID_ARGUMENT_VALUE")
            due = result

        dur_obj = None
        if duration is not None or duration_unit is not None:
            if duration is None or duration_unit is None:
                return self._error("duration and duration_unit must be provided together", 400, "INVALID_ARGUMENT_VALUE")
            if not isinstance(duration, int) or duration <= 0:
                return self._error("duration must be a positive integer", 400, "INVALID_ARGUMENT_VALUE")
            if duration_unit not in ("minute", "day"):
                return self._error("duration_unit must be 'minute' or 'day'", 400, "INVALID_ARGUMENT_VALUE")
            dur_obj = Duration(amount=duration, unit=duration_unit)

        task_order = order if order is not None else self._next_task_order(eff_project, eff_section, parent_id)
        tid = self._new_task_id()
        task = Task(
            id=tid, content=content.strip(), description=description or "",
            project_id=eff_project, section_id=eff_section, parent_id=parent_id,
            order=task_order, labels=self._dedup_labels(label_list), priority=priority,
            due=due, duration=dur_obj, creator_id="2671355",
            assignee_id=assignee_id, assigner_id="2671355" if assignee_id is not None else None,
            comment_count=0, is_completed=False, created_at=self.config.current_time,
            url="https://todoist.com/showTask?id=" + tid,
        )
        self.config.tasks[tid] = task
        return task.model_dump()

    @tool
    def update_task(self, task_id: str, content: Optional[str] = None, description: Optional[str] = None,
                    labels: Optional[list] = None, priority: Optional[int] = None,
                    due_string: Optional[str] = None, due_date: Optional[str] = None,
                    due_datetime: Optional[str] = None, due_lang: Optional[str] = None,
                    assignee_id: Optional[str] = None, duration: Optional[int] = None,
                    duration_unit: Optional[str] = None) -> dict:
        """Update an existing task without moving it between containers.

        Args:
            task_id: Task ID from get_tasks/create_task.
            content: New task title.
            description: New task notes.
            labels: New full labels array.
            priority: New priority 1-4.
            due_string: New natural-language due date.
            due_date: New date-only due date in YYYY-MM-DD.
            due_datetime: New exact due datetime in RFC3339 UTC.
            due_lang: Two-letter language code for non-English due_string.
            assignee_id: New assignee user ID.
            duration: New positive duration amount.
            duration_unit: New duration unit: minute or day.

        Returns:
            The updated Task.
        """
        if task_id not in self.config.tasks:
            return self._error("Task not found", 404, "NOT_FOUND")
        task = self.config.tasks[task_id]
        if task.is_completed:
            return self._error("Cannot update a completed task", 400, "INVALID_ARGUMENT_VALUE")

        new_content = task.content
        new_description = task.description
        new_labels = task.labels
        new_priority = task.priority
        new_due = task.due
        new_duration = task.duration
        new_assignee = task.assignee_id
        new_assigner = task.assigner_id

        if content is not None:
            if not content.strip():
                return self._error("Task content cannot be empty", 400, "INVALID_ARGUMENT_VALUE")
            new_content = content.strip()
        if description is not None:
            new_description = description
        if labels is not None:
            if not isinstance(labels, list):
                return self._error("labels must be a list of label names", 400, "INVALID_ARGUMENT_VALUE")
            ok, bad = self._ensure_labels_exist(labels)
            if not ok:
                return self._error("Unknown label: " + str(bad), 400, "INVALID_ARGUMENT_VALUE")
            new_labels = self._dedup_labels(labels)
        if priority is not None:
            if priority not in (1, 2, 3, 4):
                return self._error("priority must be between 1 and 4", 400, "INVALID_ARGUMENT_VALUE")
            new_priority = priority
        if any(x is not None for x in (due_string, due_date, due_datetime)):
            status, result = self._resolve_due_input(due_string, due_date, due_datetime, due_lang)
            if status == "error":
                return self._error(result, 400, "INVALID_ARGUMENT_VALUE")
            new_due = result
        if duration is not None or duration_unit is not None:
            if duration is None or duration_unit is None:
                return self._error("duration and duration_unit must be provided together", 400, "INVALID_ARGUMENT_VALUE")
            if not isinstance(duration, int) or duration <= 0:
                return self._error("duration must be a positive integer", 400, "INVALID_ARGUMENT_VALUE")
            if duration_unit not in ("minute", "day"):
                return self._error("duration_unit must be 'minute' or 'day'", 400, "INVALID_ARGUMENT_VALUE")
            new_duration = Duration(amount=duration, unit=duration_unit)
        if assignee_id is not None:
            new_assignee = assignee_id
            new_assigner = "2671355"

        task.content = new_content
        task.description = new_description
        task.labels = new_labels
        task.priority = new_priority
        task.due = new_due
        task.duration = new_duration
        task.assignee_id = new_assignee
        task.assigner_id = new_assigner
        return task.model_dump()

    @tool
    def close_task(self, task_id: str):
        """Mark a deferred repair as completed.

        Args:
            task_id: Task ID from get_tasks/create_task.

        Returns:
            None on success.
        """
        if task_id not in self.config.tasks:
            return self._error("Task not found", 404, "NOT_FOUND")
        task = self.config.tasks[task_id]
        if task.is_completed:
            return self._error("Task is already completed", 400, "INVALID_ARGUMENT_VALUE")
        task.is_completed = True
        for tid in self._collect_task_tree(task_id)[1:]:
            self.config.tasks[tid].is_completed = True
        return None

    @tool
    def reopen_task(self, task_id: str):
        """Restore a completed repair to the active checklist.

        Args:
            task_id: Known task ID from an earlier create/get/close result.

        Returns:
            None on success.
        """
        if task_id not in self.config.tasks:
            return self._error("Task not found", 404, "NOT_FOUND")
        task = self.config.tasks[task_id]
        if not task.is_completed:
            return self._error("Task is not completed", 400, "INVALID_ARGUMENT_VALUE")
        to_reopen = []
        cur = task
        while cur is not None and cur.is_completed:
            to_reopen.append(cur)
            if cur.parent_id is not None:
                cur = self.config.tasks.get(cur.parent_id)
            else:
                cur = None
        for t in to_reopen:
            t.is_completed = False
            self._move_task_to_end(t)
        return None

    @tool
    def delete_task(self, task_id: str):
        """Permanently remove a task and its subtasks/comments.

        Args:
            task_id: Task ID from get_tasks/create_task.

        Returns:
            None on success.
        """
        if task_id not in self.config.tasks:
            return self._error("Task not found", 404, "NOT_FOUND")
        self._delete_task_tree(task_id)
        return None

    # -- Comments -----------------------------------------------------------
    @tool
    def get_comments(self, task_id: Optional[str] = None, project_id: Optional[str] = None) -> list:
        """List walkthrough notes for exactly one task or project.

        Args:
            task_id: Parent task ID; exactly one of task_id/project_id required.
            project_id: Parent project ID; exactly one of task_id/project_id required.

        Returns:
            A list of Comment objects.
        """
        if (task_id is None) == (project_id is None):
            return self._error("Exactly one of task_id or project_id is required", 400, "INVALID_ARGUMENT_VALUE")
        if task_id is not None:
            comments = [c for c in self.config.comments.values() if c.task_id == task_id]
        else:
            comments = [c for c in self.config.comments.values() if c.project_id == project_id]
        comments.sort(key=lambda c: (c.posted_at, c.id))
        return [c.model_dump() for c in comments]

    @tool
    def create_comment(self, content: str, task_id: Optional[str] = None, project_id: Optional[str] = None,
                       attachment: Optional[dict] = None) -> dict:
        """Attach a walkthrough note to a task or project.

        Args:
            content: Required note text.
            task_id: Parent task ID; exactly one of task_id/project_id required.
            project_id: Parent project ID; exactly one of task_id/project_id required.
            attachment: Optional attachment object with resource_type, file_url,
                file_type, file_name.

        Returns:
            The created Comment.
        """
        if (task_id is None) == (project_id is None):
            return self._error("Exactly one of task_id or project_id is required", 400, "INVALID_ARGUMENT_VALUE")
        if not content or not content.strip():
            return self._error("Comment content is required", 400, "INVALID_ARGUMENT_VALUE")
        att_obj = None
        if attachment is not None:
            if not isinstance(attachment, dict):
                return self._error("attachment must be an object", 400, "INVALID_ARGUMENT_VALUE")
            for key in ("resource_type", "file_url", "file_type", "file_name"):
                if key not in attachment:
                    return self._error("attachment is missing required field: " + key, 400, "INVALID_ARGUMENT_VALUE")
            att_obj = Attachment(**{k: attachment[k] for k in ("resource_type", "file_url", "file_type", "file_name")})
        if task_id is not None:
            if task_id not in self.config.tasks:
                return self._error("Task not found", 404, "NOT_FOUND")
        else:
            if project_id not in self.config.projects:
                return self._error("Project not found", 404, "NOT_FOUND")
        cid = self._new_comment_id()
        comment = Comment(
            id=cid, task_id=task_id, project_id=project_id,
            content=content.strip(), attachment=att_obj, posted_at=self.config.current_time,
        )
        self.config.comments[cid] = comment
        if task_id is not None:
            self.config.tasks[task_id].comment_count += 1
        else:
            self.config.projects[project_id].comment_count += 1
        return comment.model_dump()

    @tool
    def update_comment(self, comment_id: str, content: str) -> dict:
        """Edit a walkthrough note's text.

        Args:
            comment_id: Comment ID from get_comments/create_comment.
            content: Required new note text.

        Returns:
            The updated Comment.
        """
        if comment_id not in self.config.comments:
            return self._error("Comment not found", 404, "NOT_FOUND")
        if not content or not content.strip():
            return self._error("Comment content is required", 400, "INVALID_ARGUMENT_VALUE")
        comment = self.config.comments[comment_id]
        comment.content = content.strip()
        return comment.model_dump()

    @tool
    def delete_comment(self, comment_id: str):
        """Remove a walkthrough note.

        Args:
            comment_id: Comment ID from get_comments/create_comment.

        Returns:
            None on success.
        """
        if comment_id not in self.config.comments:
            return self._error("Comment not found", 404, "NOT_FOUND")
        comment = self.config.comments[comment_id]
        if comment.task_id is not None:
            task = self.config.tasks.get(comment.task_id)
            if task is not None and task.comment_count > 0:
                task.comment_count -= 1
        elif comment.project_id is not None:
            project = self.config.projects.get(comment.project_id)
            if project is not None and project.comment_count > 0:
                project.comment_count -= 1
        del self.config.comments[comment_id]
        return None

    # -- Labels -------------------------------------------------------------
    @tool
    def get_labels(self) -> list:
        """List repair categories.

        Args:
            No arguments.

        Returns:
            A list of Label objects.
        """
        labels = sorted(self.config.labels.values(), key=lambda lb: (lb.order, lb.id))
        return [lb.model_dump() for lb in labels]

    @tool
    def create_label(self, name: str, order: Optional[int] = None, color: str = "charcoal",
                     is_favorite: bool = False) -> dict:
        """Create a repair category.

        Args:
            name: Required label name.
            order: Optional explicit sort position; defaults to appended last.
            color: Valid color identifier; defaults to charcoal.
            is_favorite: Favorite flag; defaults to false.

        Returns:
            The created Label.
        """
        if not name or not name.strip():
            return self._error("Label name is required", 400, "INVALID_ARGUMENT_VALUE")
        if color not in VALID_COLORS:
            return self._error("Invalid color: " + str(color), 400, "INVALID_ARGUMENT_VALUE")
        if order is not None and order < 0:
            return self._error("order must be non-negative", 400, "INVALID_ARGUMENT_VALUE")
        if any(lb.name == name.strip() for lb in self.config.labels.values()):
            return self._error("A label with this name already exists", 400, "INVALID_ARGUMENT_VALUE")
        lid = self._new_label_id()
        label = Label(
            id=lid, name=name.strip(), color=color,
            order=order if order is not None else self._next_label_order(),
            is_favorite=is_favorite,
        )
        self.config.labels[lid] = label
        return label.model_dump()

    @tool
    def update_label(self, label_id: str, name: Optional[str] = None, order: Optional[int] = None,
                     color: Optional[str] = None, is_favorite: Optional[bool] = None) -> dict:
        """Update a repair category.

        Args:
            label_id: Label ID from get_labels/create_label.
            name: New label name.
            order: New explicit sort position.
            color: New valid color identifier.
            is_favorite: New favorite flag.

        Returns:
            The updated Label.
        """
        if label_id not in self.config.labels:
            return self._error("Label not found", 404, "NOT_FOUND")
        label = self.config.labels[label_id]
        new_name = label.name
        new_order = label.order
        new_color = label.color
        new_fav = label.is_favorite
        if name is not None:
            if not name.strip():
                return self._error("Label name cannot be empty", 400, "INVALID_ARGUMENT_VALUE")
            stripped = name.strip()
            if any(lb.name == stripped and lb.id != label_id for lb in self.config.labels.values()):
                return self._error("A label with this name already exists", 400, "INVALID_ARGUMENT_VALUE")
            new_name = stripped
        if order is not None:
            if order < 0:
                return self._error("order must be non-negative", 400, "INVALID_ARGUMENT_VALUE")
            new_order = order
        if color is not None:
            if color not in VALID_COLORS:
                return self._error("Invalid color: " + str(color), 400, "INVALID_ARGUMENT_VALUE")
            new_color = color
        if is_favorite is not None:
            new_fav = is_favorite
        old_name = label.name
        label.name = new_name
        label.order = new_order
        label.color = new_color
        label.is_favorite = new_fav
        if new_name != old_name:
            for task in self.config.tasks.values():
                task.labels = [new_name if x == old_name else x for x in task.labels]
        return label.model_dump()

    @tool
    def delete_label(self, label_id: str):
        """Permanently remove a repair category and strip it from every task.

        Args:
            label_id: Label ID from get_labels/create_label.

        Returns:
            None on success.
        """
        if label_id not in self.config.labels:
            return self._error("Label not found", 404, "NOT_FOUND")
        name = self.config.labels[label_id].name
        del self.config.labels[label_id]
        for task in self.config.tasks.values():
            task.labels = [x for x in task.labels if x != name]
        return None


TOOL_CLASS = TodoistFacilityChecklist
