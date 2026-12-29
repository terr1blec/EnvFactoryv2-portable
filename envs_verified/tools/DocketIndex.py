"""DocketIndex — the Town of Windrow Town Clerk's public bulletin index of board hearing postings.

Bulletin clerk Nadia Osei owns one record type, the posting. The index is read-only: bounded
searches by board and posting window, exact-docket history, single-posting detail (the only read
that returns the opaque archive reference), and the closed board catalogue.
"""

import re
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

try:  # pragma: no cover - depends on the platform time zone database
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

from src.utils.decorator import tool

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
SCOPE_TIMEZONE = "America/New_York"

BOARD_CATALOGUE: List[Dict[str, str]] = [
    {"code": "ZBA", "name": "Zoning Board of Appeals"},
    {"code": "PB", "name": "Planning Board"},
    {"code": "CC", "name": "Conservation Commission"},
    {"code": "SB", "name": "Select Board"},
    {"code": "BOH", "name": "Board of Health"},
    {"code": "HDC", "name": "Historic District Commission"},
]
BOARD_CODES: List[str] = [entry["code"] for entry in BOARD_CATALOGUE]

NOTICE_TYPES: List[str] = ["PH-ORIGINAL", "PH-CONTINUANCE", "PH-WITHDRAWAL"]
POSTING_STATUSES: List[str] = ["CURRENT", "SUPERSEDED", "CLOSED"]

DOCKET_PATTERN = re.compile(r"^(?P<board>[A-Z]{2,4})-(?P<year>[0-9]{4})-(?P<seq>[0-9]{4})$")

MAX_WINDOW_DAYS = 366
MAX_PAGE_SIZE = 100


class Board(BaseModel):
    """Closed public reference data: one board whose notices the index publishes."""

    code: Literal["ZBA", "PB", "CC", "SB", "BOH", "HDC"] = Field(
        description="Short board code used by search_postings and as the docket-number prefix."
    )
    name: str = Field(description="Full public board name.")


class Posting(BaseModel):
    """One notice actually posted for a board docket."""

    posting_id: str = Field(
        description="Opaque stable identifier assigned when the notice was posted, never reused, form PST-######."
    )
    docket_number: str = Field(
        description="Docket exactly as numbered by the board, <BOARD>-<YYYY>-<NNNN>; prefix equals board."
    )
    board: Literal["ZBA", "PB", "CC", "SB", "BOH", "HDC"] = Field(
        description="Board code from the closed catalogue; immutable."
    )
    notice_type: Literal["PH-ORIGINAL", "PH-CONTINUANCE", "PH-WITHDRAWAL"] = Field(
        description="Posted notice type; immutable."
    )
    site_address: str = Field(
        description="Street line as printed on the notice: house number plus street name, no city, state or ZIP."
    )
    hearing_date: Optional[str] = Field(
        description="Local business date YYYY-MM-DD the notice announces; null for PH-WITHDRAWAL."
    )
    posting_date: str = Field(
        description="Local business date YYYY-MM-DD the notice was posted at Town Hall and on the town website."
    )
    status: Literal["CURRENT", "SUPERSEDED", "CLOSED"] = Field(
        description="Present posting state: CURRENT, SUPERSEDED or CLOSED. Says nothing about revision effectiveness."
    )
    archive_reference: str = Field(
        description="Opaque peer-owned reference minted by DocketArchive and recorded here verbatim; never parsed here."
    )


class _Refusal(Exception):
    """Internal carrier for a hint-free refusal envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _local_zone(timezone_name: str, current_time: str) -> tzinfo:
    """Resolve the stored scope time zone, falling back to the stored instant's own offset."""
    if ZoneInfo is not None:
        try:
            return ZoneInfo(timezone_name)
        except Exception:  # pragma: no cover - missing tz database
            pass
    try:
        parsed = datetime.fromisoformat(current_time)
    except ValueError:  # pragma: no cover - state default is always ISO
        return timezone.utc
    return parsed.tzinfo or timezone.utc


def _business_date(timezone_name: str, current_time: str) -> date:
    """Current Windrow business date derived from the stored instant."""
    try:
        now = datetime.fromisoformat(current_time)
    except ValueError:  # pragma: no cover - state default is always ISO
        now = datetime.fromisoformat(OPENING_INSTANT)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(_local_zone(timezone_name, current_time)).date()


def _exact_date(value: object) -> Optional[date]:
    """Return the parsed date only when the text round-trips to the same YYYY-MM-DD string."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _default_boards() -> List[Board]:
    return [Board(code=entry["code"], name=entry["name"]) for entry in BOARD_CATALOGUE]


def _default_postings() -> Dict[str, Posting]:
    rows = [
        Posting(
            posting_id="PST-000412",
            docket_number="ZBA-2026-0031",
            board="ZBA",
            notice_type="PH-ORIGINAL",
            site_address="1184 Orchard Lane",
            hearing_date="2026-07-14",
            posting_date="2026-06-22",
            status="SUPERSEDED",
            archive_reference="arc_5d0f83c1a7e2",
        ),
        Posting(
            posting_id="PST-000591",
            docket_number="ZBA-2026-0031",
            board="ZBA",
            notice_type="PH-CONTINUANCE",
            site_address="1184 Orchard Lane",
            hearing_date="2026-08-11",
            posting_date="2026-07-16",
            status="CURRENT",
            archive_reference="arc_b71e4c9a02d6",
        ),
        Posting(
            posting_id="PST-000592",
            docket_number="ZBA-2026-0040",
            board="ZBA",
            notice_type="PH-ORIGINAL",
            site_address="1190 Orchard Lane",
            hearing_date="2026-08-05",
            posting_date="2026-07-16",
            status="CURRENT",
            archive_reference="arc_2c94e6f0b815",
        ),
        Posting(
            posting_id="PST-000097",
            docket_number="ZBA-2024-0018",
            board="ZBA",
            notice_type="PH-ORIGINAL",
            site_address="1184 Orchard Lane",
            hearing_date="2024-06-11",
            posting_date="2024-05-20",
            status="CLOSED",
            archive_reference="arc_9a3d17e5c460",
        ),
        Posting(
            posting_id="PST-000533",
            docket_number="PB-2026-0009",
            board="PB",
            notice_type="PH-ORIGINAL",
            site_address="42 Common Street",
            hearing_date="2026-07-29",
            posting_date="2026-07-08",
            status="CURRENT",
            archive_reference="arc_6f21b8d04a3c",
        ),
        Posting(
            posting_id="PST-000481",
            docket_number="CC-2026-0022",
            board="CC",
            notice_type="PH-ORIGINAL",
            site_address="8 Mill Brook Road",
            hearing_date="2026-07-21",
            posting_date="2026-06-30",
            status="CURRENT",
            archive_reference="arc_c47029fa6d31",
        ),
    ]
    return {row.posting_id: row for row in rows}


class DocketIndexState(BaseModel):
    """Complete DocketIndex state."""

    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Stored UTC instant the index reads as now; the runtime advances it.",
    )
    timezone: str = Field(
        default=SCOPE_TIMEZONE,
        description="Scope time zone name for local business dates.",
    )
    posting_seq: int = Field(
        default=592,
        ge=0,
        description="Last issued numeric suffix of a posting_id; runtime-owned allocator counter.",
    )
    boards: List[Board] = Field(
        default_factory=_default_boards,
        description="Closed board catalogue in fixed order.",
    )
    postings: Dict[str, Posting] = Field(
        default_factory=_default_postings,
        description="Postings keyed by posting_id.",
    )


DATABASE_SCHEMA = [Posting, Board, DocketIndexState]

AUTHORING_POLICY = {
    "seed": ["/postings"],
    "advance": [],
    "protected": ["/postings/*/posting_id"],
    "collections": {
        "/postings": {
            "key": "posting_id",
            "counter": "/posting_seq",
            "counter_prefix": "PST-",
            "counter_base": 10,
            "counter_offset": 0,
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the posting index."""

    is_advance = mode == "advance"
    previous = before.get("postings") if isinstance(before, dict) else None
    previous = previous if isinstance(previous, dict) else {}

    boards = after.get("boards")
    if not isinstance(boards, list):
        raise ValueError("boards must be the closed catalogue list; accepted codes: " + ", ".join(BOARD_CODES))
    codes = [entry.get("code") if isinstance(entry, dict) else None for entry in boards]
    if codes != BOARD_CODES:
        raise ValueError(
            "boards must list exactly "
            + ", ".join(BOARD_CODES)
            + " in that order; got "
            + repr(codes)
        )

    current_time = after.get("current_time")
    timezone_name = after.get("timezone")
    today = _business_date(
        timezone_name if isinstance(timezone_name, str) else SCOPE_TIMEZONE,
        current_time if isinstance(current_time, str) else OPENING_INSTANT,
    )

    postings = after.get("postings")
    if not isinstance(postings, dict):
        raise ValueError("postings must be a mapping keyed by posting_id, e.g. PST-000591.")

    by_docket: Dict[str, List[str]] = {}
    seen_references: Dict[str, str] = {}
    for key, row in postings.items():
        if not isinstance(row, dict):
            raise ValueError(f"postings[{key!r}] must be a posting object, not {type(row).__name__}.")
        posting_id = row.get("posting_id")
        if posting_id != key:
            raise ValueError(
                f"postings[{key!r}].posting_id is {posting_id!r}; the mapping key must equal "
                f"the row's posting_id (form PST-######)."
            )
        board = row.get("board")
        if board not in BOARD_CODES:
            raise ValueError(
                f"postings[{posting_id}].board is {board!r}; accepted board codes: "
                + ", ".join(BOARD_CODES)
                + "."
            )
        docket = row.get("docket_number")
        match = DOCKET_PATTERN.match(docket) if isinstance(docket, str) else None
        if match is None:
            raise ValueError(
                f"postings[{posting_id}].docket_number is {docket!r}; accepted form is "
                "<BOARD>-<YYYY>-<NNNN> with a board code prefix, e.g. ZBA-2026-0031."
            )
        if match.group("board") != board:
            raise ValueError(
                f"postings[{posting_id}].docket_number {docket} does not carry board prefix "
                f"{board!r}; accepted prefix is {board}-<YYYY>-<NNNN>."
            )
        notice_type = row.get("notice_type")
        if notice_type not in NOTICE_TYPES:
            raise ValueError(
                f"postings[{posting_id}].notice_type is {notice_type!r}; accepted notice types: "
                + ", ".join(NOTICE_TYPES)
                + "."
            )
        hearing = row.get("hearing_date")
        if notice_type == "PH-WITHDRAWAL":
            if hearing is not None:
                raise ValueError(
                    f"postings[{posting_id}].hearing_date must be null for PH-WITHDRAWAL; "
                    "a withdrawal asserts there is no hearing."
                )
        else:
            if _exact_date(hearing) is None:
                raise ValueError(
                    f"postings[{posting_id}].hearing_date is {hearing!r}; {notice_type} requires a "
                    "local business date in YYYY-MM-DD form."
                )
        posting_date = _exact_date(row.get("posting_date"))
        if posting_date is None:
            raise ValueError(
                f"postings[{posting_id}].posting_date is {row.get('posting_date')!r}; accepted form is "
                "a local business date YYYY-MM-DD."
            )
        if posting_date > today:
            raise ValueError(
                f"postings[{posting_id}].posting_date is {posting_date.isoformat()}, later than the "
                f"current business date {today.isoformat()}; a posting cannot be dated in the future."
            )
        status = row.get("status")
        if status not in POSTING_STATUSES:
            raise ValueError(
                f"postings[{posting_id}].status is {status!r}; accepted statuses: "
                + ", ".join(POSTING_STATUSES)
                + "."
            )
        reference = row.get("archive_reference")
        if not isinstance(reference, str) or not reference.strip():
            raise ValueError(
                f"postings[{posting_id}].archive_reference must be the non-empty opaque reference "
                "minted by DocketArchive."
            )
        if reference in seen_references:
            raise ValueError(
                f"postings[{posting_id}].archive_reference duplicates the reference of "
                f"{seen_references[reference]}; each posting carries its own archive reference."
            )
        seen_references[reference] = posting_id
        by_docket.setdefault(docket, []).append(f"{posting_id}:{status}")
        if is_advance and posting_id in previous and isinstance(previous[posting_id], dict):
            prior = previous[posting_id]
            for field_name in (
                "docket_number",
                "board",
                "notice_type",
                "site_address",
                "posting_date",
                "archive_reference",
            ):
                if prior.get(field_name) != row.get(field_name):
                    raise ValueError(
                        f"postings[{posting_id}].{field_name} is immutable after posting; "
                        f"stored value {prior.get(field_name)!r} cannot become {row.get(field_name)!r}."
                    )

    for docket, entries in by_docket.items():
        statuses = [entry.split(":", 1)[1] for entry in entries]
        currents = statuses.count("CURRENT")
        if currents > 1:
            raise ValueError(
                f"docket {docket} carries {currents} CURRENT postings ({', '.join(entries)}); "
                "at most one posting per docket may be CURRENT."
            )
        if currents == 0:
            offending = [e for e in entries if e.split(":", 1)[1] != "CLOSED"]
            if offending:
                raise ValueError(
                    f"docket {docket} has no CURRENT posting but {', '.join(offending)} are not CLOSED; "
                    "a docket needs exactly one CURRENT posting unless every posting is CLOSED."
                )
        else:
            offending = [e for e in entries if e.split(":", 1)[1] == "CLOSED"]
            if offending:
                raise ValueError(
                    f"docket {docket} has a CURRENT posting, so {', '.join(offending)} must be "
                    "SUPERSEDED rather than CLOSED."
                )


class DocketIndex:
    """Town of Windrow Town Clerk's public bulletin index of board hearing postings."""

    def __init__(self, config: dict):
        self.config = DocketIndexState(**config)

    # ----------------------------------------------------------------- helpers

    def _business_date(self) -> date:
        return _business_date(self.config.timezone, self.config.current_time)

    def _checked_board(self, board: str) -> str:
        if not isinstance(board, str) or board not in BOARD_CODES:
            raise _Refusal(
                "invalid_parameter",
                "board must be one of the board codes returned by list_boards.",
                "board",
            )
        return board

    def _checked_date(self, value: str, field: str) -> date:
        if not isinstance(value, str):
            raise _Refusal(
                "invalid_parameter",
                f"{field} must be a local business date in YYYY-MM-DD form.",
                field,
            )
        parsed = _exact_date(value)
        if parsed is None:
            raise _Refusal(
                "invalid_parameter",
                f"{field} must be a local business date in YYYY-MM-DD form.",
                field,
            )
        return parsed

    def _checked_int(self, value: int, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("invalid_parameter", f"{field} must be an integer.", field)
        return value

    def _checked_notice_type(
        self, value: Optional[str]
    ) -> Optional[Literal["PH-ORIGINAL", "PH-CONTINUANCE", "PH-WITHDRAWAL"]]:
        if value is None:
            return None
        if not isinstance(value, str) or value not in NOTICE_TYPES:
            raise _Refusal(
                "invalid_parameter",
                "notice_type must be PH-ORIGINAL, PH-CONTINUANCE or PH-WITHDRAWAL.",
                "notice_type",
            )
        return value  # type: ignore[return-value]

    def _checked_status(
        self, value: Optional[str]
    ) -> Optional[Literal["CURRENT", "SUPERSEDED", "CLOSED"]]:
        if value is None:
            return None
        if not isinstance(value, str) or value not in POSTING_STATUSES:
            raise _Refusal(
                "invalid_parameter",
                "status must be CURRENT, SUPERSEDED or CLOSED.",
                "status",
            )
        return value  # type: ignore[return-value]

    def _row(self, posting: Posting) -> dict:
        return {
            "posting_id": posting.posting_id,
            "docket_number": posting.docket_number,
            "board": posting.board,
            "notice_type": posting.notice_type,
            "site_address": posting.site_address,
            "hearing_date": posting.hearing_date,
            "posting_date": posting.posting_date,
            "status": posting.status,
        }

    # ------------------------------------------------------------------- tools

    @tool
    def list_boards(self) -> dict:
        """List the closed board catalogue used by search_postings.

        Returns:
            Dict with boards, a fixed-order list of code and name pairs (ZBA, PB, CC, SB, BOH, HDC) and nothing else.
        """
        return {"boards": [{"code": board.code, "name": board.name} for board in self.config.boards]}

    @tool
    def search_postings(
        self,
        board: str,
        posted_from: str,
        posted_to: str,
        notice_type: Optional[Literal["PH-ORIGINAL", "PH-CONTINUANCE", "PH-WITHDRAWAL"]] = None,
        status: Optional[Literal["CURRENT", "SUPERSEDED", "CLOSED"]] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Search the public posting index within one board and posting-date window.

        Args:
            board: Board code from list_boards; required, so no search spans every board.
            posted_from: Inclusive lower posting-date bound, local business date YYYY-MM-DD.
            posted_to: Inclusive upper posting-date bound, YYYY-MM-DD, not after today and at most 366 days after posted_from.
            notice_type: Optional exact filter PH-ORIGINAL, PH-CONTINUANCE or PH-WITHDRAWAL; omitted means all types.
            status: Optional present-state filter CURRENT, SUPERSEDED or CLOSED; omitted means all statuses.
            page: 1-based results page; defaults to 1.
            page_size: Rows per page, 1 to 100; defaults to 25.

        Returns:
            Dict echoing board, window and applied filters with total and a page of rows (posting_id, docket_number, board, notice_type, site_address, hearing_date, posting_date, status); call get_posting for the archive reference.
        """
        try:
            board_code = self._checked_board(board)
            start = self._checked_date(posted_from, "posted_from")
            end = self._checked_date(posted_to, "posted_to")
            if start > end:
                raise _Refusal(
                    "invalid_parameter",
                    "posted_from must not be later than posted_to.",
                    "posted_to",
                )
            if (end - start).days > MAX_WINDOW_DAYS:
                raise _Refusal(
                    "window_too_large",
                    "The posting window must not span more than 366 days.",
                    "posted_to",
                )
            if end > self._business_date():
                raise _Refusal(
                    "invalid_parameter",
                    "posted_to must not be later than the current business date.",
                    "posted_to",
                )
            type_filter = self._checked_notice_type(notice_type)
            status_filter = self._checked_status(status)
            page_no = self._checked_int(page, "page")
            if page_no < 1:
                raise _Refusal(
                    "invalid_parameter", "page must be an integer of at least 1.", "page"
                )
            size = self._checked_int(page_size, "page_size")
            if size < 1 or size > MAX_PAGE_SIZE:
                raise _Refusal(
                    "invalid_parameter",
                    "page_size must be an integer between 1 and 100.",
                    "page_size",
                )
        except _Refusal as refusal:
            return refusal.payload

        matched = [
            posting
            for posting in self.config.postings.values()
            if posting.board == board_code
            and start <= date.fromisoformat(posting.posting_date) <= end
            and (type_filter is None or posting.notice_type == type_filter)
            and (status_filter is None or posting.status == status_filter)
        ]
        matched.sort(key=lambda posting: posting.docket_number)
        matched.sort(key=lambda posting: posting.posting_date, reverse=True)
        offset = (page_no - 1) * size
        return {
            "board": board_code,
            "posted_from": posted_from,
            "posted_to": posted_to,
            "notice_type": type_filter,
            "status": status_filter,
            "page": page_no,
            "page_size": size,
            "total": len(matched),
            "results": [self._row(posting) for posting in matched[offset : offset + size]],
        }

    @tool
    def get_docket_postings(self, docket_number: str) -> dict:
        """List every posting ever published for one exact docket number, newest first.

        Args:
            docket_number: Exact full docket number in <BOARD>-<YYYY>-<NNNN> form whose prefix is a board code from list_boards, e.g. ZBA-2026-0031; blank, partial and wildcard values are refused.

        Returns:
            Dict with the requested docket_number, count and postings rows (posting_id, docket_number, board, notice_type, site_address, hearing_date, posting_date, status) newest first; call get_posting on the CURRENT row for its archive reference.
        """
        match = DOCKET_PATTERN.match(docket_number) if isinstance(docket_number, str) else None
        if match is None or match.group("board") not in BOARD_CODES:
            return _Refusal(
                "invalid_parameter",
                "docket_number must be the full form <BOARD>-<YYYY>-<NNNN> with a board code "
                "prefix from list_boards, e.g. ZBA-2026-0031.",
                "docket_number",
            ).payload

        matched = [
            posting
            for posting in self.config.postings.values()
            if posting.docket_number == docket_number
        ]
        matched.sort(key=lambda posting: posting.posting_id, reverse=True)
        matched.sort(key=lambda posting: posting.posting_date, reverse=True)
        return {
            "docket_number": docket_number,
            "count": len(matched),
            "postings": [self._row(posting) for posting in matched],
        }

    @tool
    def get_posting(self, posting_id: str) -> dict:
        """Open one posting by posting_id and read the opaque archive reference to carry to DocketArchive.

        Args:
            posting_id: Exact opaque identifier (PST-######) taken from a search_postings or get_docket_postings row; archive references are not accepted here.

        Returns:
            Dict with the full posting record (posting_id, docket_number, board, notice_type, site_address, hearing_date, posting_date, status, archive_reference). Superseded and closed postings return normally; an unknown or malformed id returns error code not_found.
        """
        if not isinstance(posting_id, str) or posting_id not in self.config.postings:
            return {
                "error": {
                    "code": "not_found",
                    "message": "Posting not found.",
                    "field": "posting_id",
                }
            }
        posting = self.config.postings[posting_id]
        record = self._row(posting)
        record["archive_reference"] = posting.archive_reference
        return record


TOOL_CLASS = DocketIndex
