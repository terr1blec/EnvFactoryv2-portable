"""TransferPersonnel member environment for the PeopleTransferHub ecosystem.

A restricted, read-only People staff grid. A People data steward confirms one
staff identity and its effective-dated assignment window either by an exact
staff key discovered in a shared transfer slip or by a genuinely selective
department + post + effective-date composite. There is no enumeration, no
export, no pagination over the grid and no mirror of another member's data.
"""

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata ships with normal Python runtimes
    from zoneinfo import ZoneInfo

    _LONDON = ZoneInfo("Europe/London")
except Exception:  # pragma: no cover
    _LONDON = None


Department = Literal["Physiotherapy", "Rehabilitation"]
Post = Literal["Senior Physiotherapist"]
Site = Literal["North Quay", "Elmfield"]
AssignmentStatus = Literal["ACTIVE", "TERMINATED"]

REFERENCE_FIELDS = ("department", "post", "site")
STAFF_KEY_PATTERN = re.compile(r"SN-[0-9]{7}")
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

PayloadValue = Union[
    str,
    bool,
    int,
    None,
    List[Union[str, Dict[str, str]]],
    Dict[str, str],
    Dict[str, Optional[str]],
]
ResponsePayload = Dict[str, PayloadValue]


# --------------------------------------------------------------------------- #
# Date and clock helpers (time is always read from state)
# --------------------------------------------------------------------------- #
def _normalise_iso_date(value: str) -> Optional[str]:
    """Return the value only when it is exactly a local ISO date YYYY-MM-DD."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None
    return value if parsed.isoformat() == value else None


def _parse_instant(value: str) -> datetime:
    """Parse the state clock as a timezone-aware instant."""
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("current_time must be an ISO-8601 instant such as 2026-07-20T14:00:00+00:00")
    try:
        instant = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("current_time must be an ISO-8601 instant such as 2026-07-20T14:00:00+00:00") from exc
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant


def _last_sunday(year: int, month: int) -> date:
    if month == 12:
        cursor = date(year, 12, 31)
    else:
        cursor = date(year, month + 1, 1) - timedelta(days=1)
    while cursor.weekday() != 6:
        cursor -= timedelta(days=1)
    return cursor


def _london_date(instant_iso: str) -> str:
    """Europe/London local date for the state clock (BST-aware)."""
    instant = _parse_instant(instant_iso)
    if _LONDON is not None:
        return instant.astimezone(_LONDON).date().isoformat()
    summer_start = datetime.combine(_last_sunday(instant.year, 3), time(1), tzinfo=timezone.utc)
    summer_end = datetime.combine(_last_sunday(instant.year, 10), time(1), tzinfo=timezone.utc)
    offset = 1 if summer_start <= instant < summer_end else 0
    return (instant + timedelta(hours=offset)).date().isoformat()


def _refusal(code: str, message: str, field_name: str) -> ResponsePayload:
    return {"error": {"code": code, "message": message, "field": field_name}, "success": False}


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
class StaffAssignment(BaseModel):
    """One effective-dated row of the restricted People staff grid."""

    staff_key: str = Field(
        ...,
        pattern=r"^SN-[0-9]{7}$",
        description="Exact staff identifier: SN- followed by seven digits; immutable.",
    )
    legal_name: str = Field(..., min_length=1, description="Full displayed name; never a lookup key.")
    post: Post = Field(..., description="Exact job title of the assignment.")
    department: Department = Field(..., description="Exact owning department.")
    site: Site = Field(..., description="Current business site; returned for disambiguation only.")
    assignment_start_date: str = Field(..., description="First in-force local ISO date (inclusive).")
    assignment_end_date: Optional[str] = Field(
        default=None,
        description="Last in-force local ISO date, or null when the assignment is open-ended.",
    )
    status: AssignmentStatus = Field(
        default="ACTIVE",
        description="ACTIVE is the only status that can be in force on a probe date.",
    )

    @field_validator("assignment_start_date", "assignment_end_date")
    @classmethod
    def _dates_are_iso(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        if _normalise_iso_date(value) is None:
            raise ValueError("must be a local ISO date in YYYY-MM-DD form")
        return value

    @field_validator("assignment_end_date")
    @classmethod
    def _window_is_ordered(cls, value: Optional[str], info) -> Optional[str]:
        start = info.data.get("assignment_start_date")
        if value is not None and start is not None and value < start:
            raise ValueError("assignment_end_date must not be earlier than assignment_start_date")
        return value


class TransferPersonnelConfig(BaseModel):
    """Complete state of the TransferPersonnel member."""

    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Business clock of the console; the runtime advances it and tools only read it.",
    )
    staff_assignments: Dict[str, StaffAssignment] = Field(
        default_factory=dict,
        description="Restricted staff grid, keyed by exact staff_key.",
    )

    @field_validator("current_time")
    @classmethod
    def _clock_is_instant(cls, value: str) -> str:
        _parse_instant(value)
        return value


DATABASE_SCHEMA = [StaffAssignment, TransferPersonnelConfig]


# --------------------------------------------------------------------------- #
# Authoring policy and fixtures
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": ["/staff_assignments"],
    "advance": [],
    "protected": ["/staff_assignments/*/staff_key"],
    "collections": {"/staff_assignments": {"key": "staff_key"}},
}

OPENING_ASSIGNMENTS: List[Dict[str, Optional[str]]] = [
    {
        "staff_key": "SN-2849176",
        "legal_name": "Priya Raman",
        "post": "Senior Physiotherapist",
        "department": "Physiotherapy",
        "site": "North Quay",
        "assignment_start_date": "2024-02-01",
        "assignment_end_date": None,
        "status": "ACTIVE",
    },
    {
        "staff_key": "SN-1904652",
        "legal_name": "Priya Raman",
        "post": "Senior Physiotherapist",
        "department": "Rehabilitation",
        "site": "Elmfield",
        "assignment_start_date": "2025-11-10",
        "assignment_end_date": None,
        "status": "ACTIVE",
    },
]


def opening_state() -> dict:
    """The frozen opening world of TransferPersonnel."""
    return {
        "current_time": OPENING_INSTANT,
        "staff_assignments": {row["staff_key"]: dict(row) for row in OPENING_ASSIGNMENTS},
    }


def _merge(base: dict, overlay: dict) -> dict:
    merged = dict(base)
    for key, value in overlay.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = _merge(current, value)
        else:
            merged[key] = value
    return merged


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants of the restricted staff grid that Seed could break.

    The host owns path permissions, protected fields and the clock; this hook
    only checks that a keyed row still carries its own staff key, that the
    assignment window is ordered, and that an existing row keeps its identity,
    department, post, site and start date (only the end date and status may be
    recorded).
    """
    rows = after.get("staff_assignments") or {}
    if not isinstance(rows, dict):
        raise ValueError("staff_assignments must be an object keyed by exact staff_key.")
    for key, row in rows.items():
        if not isinstance(row, dict):
            raise ValueError(
                f"staff_assignments[{key!r}] must be a staff assignment object with staff_key, "
                f"legal_name, post, department, site, assignment_start_date, "
                f"assignment_end_date and status."
            )
        stored = row.get("staff_key")
        if stored != key:
            raise ValueError(
                f"staff_assignments[{key!r}].staff_key is {stored!r}; the collection key must "
                f"equal the record's staff_key, e.g. staff_assignments[{key!r}].staff_key = {key!r}."
            )
        start = row.get("assignment_start_date")
        end = row.get("assignment_end_date")
        if isinstance(start, str) and isinstance(end, str) and end < start:
            raise ValueError(
                f"staff_assignments[{key!r}].assignment_end_date {end!r} is earlier than "
                f"assignment_start_date {start!r}; accepted: a date on or after {start!r}, or "
                f"null for an open-ended assignment."
            )
    previous = before.get("staff_assignments") or {}
    immutable = ("staff_key", "legal_name", "post", "department", "site", "assignment_start_date")
    for key, old in previous.items():
        if not isinstance(old, dict):
            continue
        new = rows.get(key)
        if new is None:
            raise ValueError(
                f"staff_assignments[{key!r}] cannot be removed: the grid is read-only and the "
                f"record must stay available for exact-key and composite confirmation."
            )
        for name in immutable:
            if new.get(name) != old.get(name):
                raise ValueError(
                    f"staff_assignments[{key!r}].{name} cannot change from {old.get(name)!r} to "
                    f"{new.get(name)!r}; identity, department, post, site and assignment start "
                    f"date are immutable on an existing row (only assignment_end_date and status "
                    f"may be recorded)."
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class TransferPersonnel:
    """Restricted, read-only People staff grid console for transfer handovers."""

    def __init__(self, config: dict):
        self.config = TransferPersonnelConfig(**_merge(opening_state(), config or {}))

    # -- helpers ---------------------------------------------------------- #
    def _today_london(self) -> str:
        return _london_date(self.config.current_time)

    def _reference_values(self, field_name: str) -> List[str]:
        values = {getattr(row, field_name) for row in self.config.staff_assignments.values()}
        return sorted(values)

    @staticmethod
    def _in_force(row: StaffAssignment, probe: str) -> bool:
        """Shared in-force window used by every lookup."""
        if row.status != "ACTIVE":
            return False
        if probe < row.assignment_start_date:
            return False
        if row.assignment_end_date is not None and probe > row.assignment_end_date:
            return False
        return True

    @staticmethod
    def _assignment_payload(row: StaffAssignment) -> Dict[str, Optional[str]]:
        return {
            "staff_key": row.staff_key,
            "legal_name": row.legal_name,
            "post": row.post,
            "department": row.department,
            "site": row.site,
            "assignment_start_date": row.assignment_start_date,
            "assignment_end_date": row.assignment_end_date,
            "status": row.status,
        }

    @staticmethod
    def _candidate_payload(row: StaffAssignment) -> Dict[str, str]:
        return {
            "staff_key": row.staff_key,
            "department": row.department,
            "site": row.site,
            "assignment_start_date": row.assignment_start_date,
        }

    @staticmethod
    def _is_blank(value: object) -> bool:
        return value is None or (isinstance(value, str) and value.strip() == "")

    @staticmethod
    def _text_or_none(value: object) -> Optional[str]:
        return value if isinstance(value, str) else None

    # -- tools ------------------------------------------------------------ #
    @tool
    def get_staff_assignment(
        self, staff_key: str, as_of_date: Optional[str] = None
    ) -> ResponsePayload:
        """Confirm one staff assignment by the exact staff key printed on the current transfer slip.

        Args:
            staff_key: Exact staff identifier from the case's current signed transfer slip, in
                the form ``SN-`` followed by seven digits. A name, blank, wildcard, ``ALL``
                sentinel or comma-separated list is refused; an unknown but well-formed key
                returns NO_MATCH without suggesting a similar key.
            as_of_date: Local ISO date ``YYYY-MM-DD`` on which to evaluate the assignment
                window; omit it to use today's date in the Europe/London business timezone.
                A probe before the assignment start returns NOT_IN_FORCE with the stored dates
                still visible, so the coordinator can see why.

        Returns:
            A dict with ``result`` (MATCH, NOT_IN_FORCE or NO_MATCH), the echoed ``lookup``
            (staff_key, as_of_date), ``in_force``, ``match_count`` and the ``assignment`` record
            (staff_key, legal_name, post, department, site, assignment_start_date,
            assignment_end_date, status) or null. Read-only: nothing is stored or changed.
        """
        if not isinstance(staff_key, str) or STAFF_KEY_PATTERN.fullmatch(staff_key) is None:
            return _refusal(
                "INVALID_STAFF_KEY",
                "staff_key must be exactly one staff identifier in the form SN- followed by "
                "seven digits.",
                "staff_key",
            )

        if as_of_date is None:
            probe = self._today_london()
        else:
            normalised = _normalise_iso_date(as_of_date)
            if normalised is None:
                return _refusal(
                    "INVALID_DATE",
                    "as_of_date must be a local ISO date in YYYY-MM-DD form.",
                    "as_of_date",
                )
            probe = normalised

        lookup: Dict[str, str] = {"staff_key": staff_key, "as_of_date": probe}
        row = self.config.staff_assignments.get(staff_key)
        if row is None:
            return {
                "result": "NO_MATCH",
                "lookup": lookup,
                "in_force": False,
                "match_count": 0,
                "assignment": None,
            }

        in_force = self._in_force(row, probe)
        return {
            "result": "MATCH" if in_force else "NOT_IN_FORCE",
            "lookup": lookup,
            "in_force": in_force,
            "match_count": 1,
            "assignment": self._assignment_payload(row),
        }

    @tool
    def find_staff_by_composite(
        self, department: str, post: str, effective_date: str
    ) -> ResponsePayload:
        """Resolve at most one staff key from an exact department, post and effective date.

        Args:
            department: Exact department reference value, readable with
                get_reference_values(field="department"). A blank value is refused as an
                incomplete scope and an unrecognised value is refused without listing staff.
            post: Exact post reference value, readable with
                get_reference_values(field="post"); blank or unrecognised values are refused.
            effective_date: Local ISO date ``YYYY-MM-DD`` taken from the current signed transfer
                slip; it is echoed with the result so the same date can be carried into the
                approval scope. It is a validity probe only and proves no transfer.

        Returns:
            A dict with ``result`` (MATCH, NO_MATCH or NOT_SELECTIVE), the echoed ``query``
            (department, post, effective_date) and ``match_count``. MATCH adds the whole
            ``assignment``; NO_MATCH and NOT_SELECTIVE add ``assignment`` null plus at most
            three minimal ``candidates``. Read-only: nothing is stored or changed.
        """
        for name, value in (("department", department), ("post", post)):
            if self._is_blank(value):
                return _refusal(
                    "INCOMPLETE_SCOPE",
                    f"{name} is required for a selective composite lookup.",
                    name,
                )

        if self._is_blank(effective_date):
            return _refusal(
                "INCOMPLETE_SCOPE",
                "effective_date is required for a selective composite lookup.",
                "effective_date",
            )
        probe = _normalise_iso_date(effective_date)
        if probe is None:
            return _refusal(
                "INVALID_DATE",
                "effective_date must be a local ISO date in YYYY-MM-DD form.",
                "effective_date",
            )

        department_text = self._text_or_none(department)
        if department_text is None or department_text not in self._reference_values("department"):
            return _refusal(
                "UNKNOWN_VALUE",
                "department is not a recognised reference value.",
                "department",
            )
        post_text = self._text_or_none(post)
        if post_text is None or post_text not in self._reference_values("post"):
            return _refusal(
                "UNKNOWN_VALUE",
                "post is not a recognised reference value.",
                "post",
            )

        query: Dict[str, str] = {
            "department": department_text,
            "post": post_text,
            "effective_date": probe,
        }
        matches = [
            self.config.staff_assignments[key]
            for key in sorted(self.config.staff_assignments)
            if self.config.staff_assignments[key].department == department_text
            and self.config.staff_assignments[key].post == post_text
            and self._in_force(self.config.staff_assignments[key], probe)
        ]

        if not matches:
            return {
                "result": "NO_MATCH",
                "query": query,
                "match_count": 0,
                "assignment": None,
                "candidates": [],
            }
        if len(matches) == 1:
            return {
                "result": "MATCH",
                "query": query,
                "match_count": 1,
                "assignment": self._assignment_payload(matches[0]),
            }
        return {
            "result": "NOT_SELECTIVE",
            "query": query,
            "match_count": len(matches),
            "assignment": None,
            "candidates": [self._candidate_payload(row) for row in matches[:3]],
        }

    @tool
    def get_reference_values(self, field: Literal["department", "post", "site"]) -> ResponsePayload:
        """Read the exact reference strings used by this restricted grid.

        Args:
            field: Reference field to read: "department", "post" or "site". These are the
                exact strings the composite lookup accepts and the result views return; any
                other value is refused.

        Returns:
            A dict with the echoed ``field`` and its sorted distinct ``values`` in use. It is a
            reference code list, not a people list: it contains no staff key, name, record
            count or headcount, and nothing is stored.
        """
        field_name = self._text_or_none(field)
        if field_name is None or field_name not in REFERENCE_FIELDS:
            return _refusal(
                "INVALID_FIELD",
                "field must be one of department, post or site.",
                "field",
            )
        return {"field": field_name, "values": self._reference_values(field_name)}


TOOL_CLASS = TransferPersonnel
