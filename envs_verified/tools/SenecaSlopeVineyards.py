"""Seneca Slope Vineyards — grower-side harvest ticket console for the 2026 Finger Lakes crush.

Owns grower SSV-01, six planted estate blocks and the versioned DELIVERED / VOID harvest
tickets exported to Keuka Crush House. One member only: no lots, lab results,
registrations, purchase orders, carrier custody, pricing or settlement records.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on host tz database availability
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

GROWER_ID = "SSV-01"
TICKET_ID_PREFIX = "HT-2026-"
DRAFT_ID_PREFIX = "DFT-"
HARVEST_START = date(2026, 9, 3)
HARVEST_END = date(2026, 10, 16)
MAX_WEIGHT = Decimal("30.000")
MIN_BRIX = Decimal("15.0")
MAX_BRIX = Decimal("30.0")
REPEATED_FIELDS = (
    "grower_id",
    "block_id",
    "variety",
    "pick_date",
    "delivered_at",
    "net_weight_tons",
    "brix",
)


# ---------------------------------------------------------------------------
# refusal envelope and low-level argument checks
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Raised inside a tool when a request must be refused without writing state."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    return _Refusal(code, message, field).envelope()


def _as_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_date",
            f"{field} must be a calendar date string in YYYY-MM-DD form; got {value!r}.",
            field,
        )
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise _Refusal(
            "invalid_date", f"{field} must be written as YYYY-MM-DD; got {value!r}.", field
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "invalid_date",
            f"{field} must be a valid calendar date in YYYY-MM-DD form; got {value!r}.",
            field,
        )


def _as_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_datetime",
            f"{field} must be a timezone-aware ISO 8601 instant string; got {value!r}.",
            field,
        )
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_datetime",
            f"{field} must be a timezone-aware ISO 8601 instant such as "
            f"2026-09-08T11:20:00-04:00; got {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "invalid_datetime", f"{field} must include a UTC offset; got {value!r}.", field
        )
    return parsed


def _as_decimal(value, field: str, max_places: int) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "invalid_number", f"{field} must be a JSON number; got {value!r}.", field
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal(
            "invalid_number", f"{field} must be a finite number; got {value!r}.", field
        )
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise _Refusal(
            "invalid_number", f"{field} must be a finite decimal number; got {value!r}.", field
        )
    if not dec.is_finite():
        raise _Refusal(
            "invalid_number", f"{field} must be a finite number; got {value!r}.", field
        )
    exponent = dec.as_tuple().exponent
    if not isinstance(exponent, int):
        raise _Refusal(
            "invalid_number", f"{field} must be a finite decimal number; got {value!r}.", field
        )
    if exponent < -max_places:
        raise _Refusal(
            "invalid_precision",
            f"{field} allows at most {max_places} decimal places; got {value!r}.",
            field,
        )
    return dec


def _as_count(value, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "invalid_pagination",
            f"{field} must be an integer of at least {minimum}; got {value!r}.",
            field,
        )
    if value < minimum:
        raise _Refusal(
            "invalid_pagination",
            f"{field} must be an integer of at least {minimum}; got {value!r}.",
            field,
        )
    return value


def _zone(name: str):
    try:
        if ZoneInfo is not None:
            return ZoneInfo(name)
    except Exception:  # pragma: no cover - missing tz database
        pass
    # America/New_York is EDT (UTC-04:00) across the whole 2026 harvest window.
    return timezone(timedelta(hours=-4))


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------


class Grower(BaseModel):
    grower_id: str = Field(
        default=GROWER_ID,
        description="Fixed shared grower identifier; copied onto every harvest ticket.",
    )
    name: str = Field(
        default="Seneca Slope Vineyards", description="Shared estate name, used verbatim."
    )
    county: str = Field(default="Yates County", description="New York county of the estate.")
    region: str = Field(
        default="East shore of Keuka Lake, Finger Lakes, New York",
        description="Wine-region description of the estate.",
    )


class Block(BaseModel):
    block_id: str = Field(
        default="SSV-BLK-01",
        description="One of SSV-BLK-01 through SSV-BLK-06; the only legal ticket block_id.",
    )
    grower_id: str = Field(
        default=GROWER_ID, description="Owning grower; always SSV-01 for estate blocks."
    )
    variety: str = Field(
        default="Riesling",
        description="Planted grape variety, derived onto every ticket that names this block.",
    )
    acreage: float = Field(
        default=0.0, ge=0.0, description="Planted area of the block in acres."
    )


class HarvestTicketDraft(BaseModel):
    draft_id: str = Field(
        default="DFT-0000", description="Local draft identifier; never a wire field."
    )
    draft_kind: Literal["NEW", "CORRECTION", "VOID"] = Field(
        default="NEW",
        description="NEW starts a ticket; CORRECTION and VOID version an existing ticket.",
    )
    base_ticket_id: Optional[str] = Field(
        default=None,
        description="Existing ticket_id being versioned; null on NEW drafts.",
    )
    base_ticket_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Current ticket_version copied at draft creation; null on NEW drafts.",
    )
    grower_id: str = Field(default=GROWER_ID, description="Always SSV-01.")
    block_id: str = Field(
        default="SSV-BLK-01", description="Selected estate block; determines variety."
    )
    variety: str = Field(
        default="Riesling", description="Derived from block_id; never caller-set."
    )
    pick_date: str = Field(
        default="2026-09-03",
        description="America/New_York calendar date inside the 2026 harvest window.",
    )
    delivered_at: str = Field(
        default="2026-09-03T00:00:00-04:00",
        description="Timezone-aware ISO 8601 dock-acceptance instant.",
    )
    net_weight_tons: float = Field(
        default=0.0,
        ge=0.0,
        le=30.0,
        description="US short tons, greater than 0 and at most 30.000, three decimals.",
    )
    brix: float = Field(
        default=0.0,
        ge=0.0,
        le=30.0,
        description="Delivered-grape degrees Brix, 15.0 through 30.0, one decimal.",
    )


class HarvestTicket(BaseModel):
    ticket_id: str = Field(
        default="HT-2026-0040", description="Business identifier in HT-YYYY-NNNN form."
    )
    ticket_version: int = Field(
        default=1, ge=1, description="Version number; the highest version is current."
    )
    previous_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately preceding version of the same ticket_id; null only on version 1.",
    )
    status: Literal["DELIVERED", "VOID"] = Field(
        default="DELIVERED", description="DELIVERED, or VOID which is terminal for the ticket."
    )
    grower_id: str = Field(default=GROWER_ID, description="Always SSV-01.")
    block_id: str = Field(
        default="SSV-BLK-03", description="One of the six estate blocks at the time of the version."
    )
    variety: str = Field(
        default="Riesling", description="Variety derived from the block at the time of the version."
    )
    pick_date: str = Field(
        default="2026-09-08",
        description="America/New_York calendar date within 2026-09-03 through 2026-10-16.",
    )
    delivered_at: str = Field(
        default="2026-09-08T11:20:00-04:00",
        description="Dock-acceptance instant at which grape custody passes to Keuka Crush House.",
    )
    net_weight_tons: float = Field(
        default=4.62, ge=0.0, le=30.0, description="US short tons to three decimals."
    )
    brix: float = Field(
        default=21.4, ge=0.0, le=30.0, description="Delivered-grape Brix to one decimal."
    )


def _version_key(ticket_id: str, version: int) -> str:
    return "{}#v{}".format(ticket_id, version)


def _default_growers() -> Dict[str, Grower]:
    grower = Grower()
    return {grower.grower_id: grower}


def _default_blocks() -> Dict[str, Block]:
    rows = [
        ("SSV-BLK-01", "Chardonnay", 3.1),
        ("SSV-BLK-02", "Cabernet Franc", 2.8),
        ("SSV-BLK-03", "Riesling", 2.4),
        ("SSV-BLK-04", "Gewürztraminer", 1.9),
        ("SSV-BLK-05", "Pinot Noir", 2.2),
        ("SSV-BLK-06", "Riesling", 3.6),
    ]
    return {
        block_id: Block(
            block_id=block_id, grower_id=GROWER_ID, variety=variety, acreage=acreage
        )
        for block_id, variety, acreage in rows
    }


def _default_ticket_versions() -> Dict[str, HarvestTicket]:
    opening = HarvestTicket(
        ticket_id="HT-2026-0040",
        ticket_version=1,
        previous_version=None,
        status="DELIVERED",
        grower_id=GROWER_ID,
        block_id="SSV-BLK-03",
        variety="Riesling",
        pick_date="2026-09-08",
        delivered_at="2026-09-08T11:20:00-04:00",
        net_weight_tons=4.62,
        brix=21.4,
    )
    return {_version_key(opening.ticket_id, opening.ticket_version): opening}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-09T13:00:00+00:00",
        description="Console clock as an ISO 8601 instant; the runtime advances it.",
    )
    time_zone: str = Field(
        default="America/New_York",
        description="IANA zone used to interpret pick_date and dock-acceptance instants.",
    )
    growers: Dict[str, Grower] = Field(
        default_factory=_default_growers,
        description="Estate grower reference rows keyed by grower_id.",
    )
    blocks: Dict[str, Block] = Field(
        default_factory=_default_blocks,
        description="Planted estate blocks keyed by block_id.",
    )
    drafts: Dict[str, HarvestTicketDraft] = Field(
        default_factory=dict,
        description="Unsent local harvest-ticket drafts keyed by draft_id.",
    )
    ticket_versions: Dict[str, HarvestTicket] = Field(
        default_factory=_default_ticket_versions,
        description="Immutable exported harvest-ticket versions keyed by ticket_id and version.",
    )
    draft_seq: int = Field(
        default=0, ge=0, description="Last allocated local draft number (runtime-owned)."
    )
    ticket_seq: int = Field(
        default=40,
        ge=0,
        description="Last allocated HT-2026-NNNN number (runtime-owned).",
    )


# ---------------------------------------------------------------------------
# shared helpers
# ---------------------------------------------------------------------------


def _current_version(state: MainModel, ticket_id) -> Optional[HarvestTicket]:
    best = None
    for record in state.ticket_versions.values():
        if record.ticket_id != ticket_id:
            continue
        if best is None or record.ticket_version > best.ticket_version:
            best = record
    return best


def _numeric_suffix(value, prefix: str) -> Optional[int]:
    if not isinstance(value, str) or not value.startswith(prefix):
        return None
    rest = value[len(prefix):]
    if not rest.isdigit():
        return None
    return int(rest)


def _allocate_draft_id(state: MainModel) -> str:
    highest = state.draft_seq
    for key in state.drafts:
        suffix = _numeric_suffix(key, DRAFT_ID_PREFIX)
        if suffix is not None and suffix > highest:
            highest = suffix
    number = highest + 1
    while "{}{:04d}".format(DRAFT_ID_PREFIX, number) in state.drafts:
        number += 1
    state.draft_seq = number
    return "{}{:04d}".format(DRAFT_ID_PREFIX, number)


def _allocate_ticket_id(state: MainModel) -> str:
    highest = state.ticket_seq
    taken = []
    for record in state.ticket_versions.values():
        if record.ticket_id not in taken:
            taken.append(record.ticket_id)
        suffix = _numeric_suffix(record.ticket_id, TICKET_ID_PREFIX)
        if suffix is not None and suffix > highest:
            highest = suffix
    number = highest + 1
    while "{}{:04d}".format(TICKET_ID_PREFIX, number) in taken:
        number += 1
    state.ticket_seq = number
    return "{}{:04d}".format(TICKET_ID_PREFIX, number)


def _validate_load(state: MainModel, block_id, pick_date_text, delivered_at_text,
                   net_weight_raw, brix_raw):
    """Validate one complete load; returns (block, net_weight_tons, brix)."""
    if not isinstance(block_id, str) or not block_id:
        raise _Refusal(
            "unknown_block",
            f"block_id must be one of SSV-BLK-01 through SSV-BLK-06; got {block_id!r}.",
            "block_id",
        )
    block = state.blocks.get(block_id)
    if block is None or block.grower_id != GROWER_ID:
        raise _Refusal(
            "unknown_block",
            f"block_id {block_id!r} is not an estate block of grower {GROWER_ID}; "
            f"accepted values are SSV-BLK-01 through SSV-BLK-06.",
            "block_id",
        )
    picked = _as_date(pick_date_text, "pick_date")
    if picked < HARVEST_START or picked > HARVEST_END:
        raise _Refusal(
            "pick_date_out_of_window",
            f"pick_date must fall between 2026-09-03 and 2026-10-16 inclusive; "
            f"got {pick_date_text!r}.",
            "pick_date",
        )
    delivered = _as_instant(delivered_at_text, "delivered_at")
    day_start = datetime(picked.year, picked.month, picked.day, tzinfo=_zone(state.time_zone))
    if delivered < day_start:
        raise _Refusal(
            "delivered_before_pick",
            f"delivered_at must not precede 00:00 America/New_York on pick_date "
            f"{pick_date_text}; got {delivered_at_text!r}.",
            "delivered_at",
        )
    now = _as_instant(state.current_time, "current_time")
    if delivered > now:
        raise _Refusal(
            "delivered_in_future",
            f"delivered_at must not be later than the console current_time "
            f"{state.current_time}; got {delivered_at_text!r}.",
            "delivered_at",
        )
    weight = _as_decimal(net_weight_raw, "net_weight_tons", 3)
    if weight <= 0 or weight > MAX_WEIGHT:
        raise _Refusal(
            "weight_out_of_range",
            f"net_weight_tons must be greater than 0 and at most 30.000 US short tons; "
            f"got {net_weight_raw!r}.",
            "net_weight_tons",
        )
    sweetness = _as_decimal(brix_raw, "brix", 1)
    if sweetness < MIN_BRIX or sweetness > MAX_BRIX:
        raise _Refusal(
            "brix_out_of_range",
            f"brix must be between 15.0 and 30.0 degrees Brix; got {brix_raw!r}.",
            "brix",
        )
    return block, float(weight), float(sweetness)


def _ticket_payload(record: HarvestTicket) -> dict:
    return {
        "ticket_id": record.ticket_id,
        "ticket_version": record.ticket_version,
        "previous_version": record.previous_version,
        "status": record.status,
        "grower_id": record.grower_id,
        "block_id": record.block_id,
        "variety": record.variety,
        "pick_date": record.pick_date,
        "delivered_at": record.delivered_at,
        "net_weight_tons": record.net_weight_tons,
        "brix": record.brix,
    }


def _draft_payload(draft: HarvestTicketDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "draft_kind": draft.draft_kind,
        "base_ticket_id": draft.base_ticket_id,
        "base_ticket_version": draft.base_ticket_version,
        "grower_id": draft.grower_id,
        "block_id": draft.block_id,
        "variety": draft.variety,
        "pick_date": draft.pick_date,
        "delivered_at": draft.delivered_at,
        "net_weight_tons": draft.net_weight_tons,
        "brix": draft.brix,
    }


def _block_payload(block: Block) -> dict:
    return {
        "block_id": block.block_id,
        "grower_id": block.grower_id,
        "variety": block.variety,
        "acreage": block.acreage,
    }


# ---------------------------------------------------------------------------
# authoring policy and domain invariants for Seed / Advance
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/growers", "/blocks", "/ticket_versions"],
    "advance": [],
    "protected": [
        "/growers/*/grower_id",
        "/blocks/*/block_id",
        "/blocks/*/grower_id",
        "/blocks/*/variety",
        "/ticket_versions/*/ticket_id",
        "/ticket_versions/*/ticket_version",
        "/ticket_versions/*/previous_version",
    ],
    "collections": {
        "/blocks": {"key": "block_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks ticket identity, block links or copied values."""
    if not isinstance(after, dict):
        raise ValueError("authoring state must be a JSON object")
    growers = after.get("growers") or {}
    blocks = after.get("blocks") or {}
    for key, grower in growers.items():
        if grower.get("grower_id") != key:
            raise ValueError(
                f"growers[{key!r}].grower_id is {grower.get('grower_id')!r}; the key must "
                f"equal the grower_id, accepted value {key!r}"
            )
    for key, block in blocks.items():
        if block.get("block_id") != key:
            raise ValueError(
                f"blocks[{key!r}].block_id is {block.get('block_id')!r}; the key must equal "
                f"the block_id, accepted value {key!r}"
            )
        if block.get("grower_id") not in growers:
            raise ValueError(
                f"blocks[{key!r}].grower_id {block.get('grower_id')!r} does not name a known "
                f"grower; accepted values {sorted(growers)}"
            )

    by_ticket: Dict[str, List[dict]] = {}
    for key, version in (after.get("ticket_versions") or {}).items():
        ticket_id = version.get("ticket_id")
        number = version.get("ticket_version")
        if key != _version_key(ticket_id, number):
            raise ValueError(
                f"ticket_versions[{key!r}] must be keyed by '<ticket_id>#v<ticket_version>'; "
                f"accepted key {_version_key(ticket_id, number)!r}"
            )
        by_ticket.setdefault(ticket_id, []).append(version)

    for ticket_id, rows in by_ticket.items():
        rows.sort(key=lambda row: row["ticket_version"])
        for index, row in enumerate(rows):
            expected = index + 1
            if row["ticket_version"] != expected:
                raise ValueError(
                    f"ticket_versions for {ticket_id!r} skip version {expected}; versions must "
                    f"run 1, 2, 3 ... with no gaps, found {row['ticket_version']}"
                )
            expected_previous = None if expected == 1 else expected - 1
            if row.get("previous_version") != expected_previous:
                raise ValueError(
                    f"ticket_versions[{ticket_id!r}] v{expected}.previous_version is "
                    f"{row.get('previous_version')!r}; accepted value {expected_previous!r}"
                )
            if row.get("grower_id") not in growers:
                raise ValueError(
                    f"ticket_versions[{ticket_id!r}] v{expected}.grower_id "
                    f"{row.get('grower_id')!r} does not name a known grower; accepted values "
                    f"{sorted(growers)}"
                )
            block = blocks.get(row.get("block_id"))
            if block is None:
                raise ValueError(
                    f"ticket_versions[{ticket_id!r}] v{expected}.block_id "
                    f"{row.get('block_id')!r} does not name a known block; accepted values "
                    f"{sorted(blocks)}"
                )
            if row.get("variety") != block.get("variety"):
                raise ValueError(
                    f"ticket_versions[{ticket_id!r}] v{expected}.variety {row.get('variety')!r} "
                    f"must be derived from block {block.get('block_id')!r}; accepted value "
                    f"{block.get('variety')!r}"
                )
            terminal = row.get("status") == "VOID"
            if terminal and index != len(rows) - 1:
                raise ValueError(
                    f"ticket_versions[{ticket_id!r}] v{expected} is VOID but later versions "
                    f"exist; a VOID version is terminal and only version {expected} may be cited"
                )
            if terminal and index > 0:
                retired = rows[index - 1]
                for name in REPEATED_FIELDS:
                    if row.get(name) != retired.get(name):
                        raise ValueError(
                            f"ticket_versions[{ticket_id!r}] v{expected} is VOID and must repeat "
                            f"the retired v{retired['ticket_version']} {name}; accepted value "
                            f"{retired.get(name)!r}, found {row.get(name)!r}"
                        )

    for key, draft in (after.get("drafts") or {}).items():
        if draft.get("draft_id") != key:
            raise ValueError(
                f"drafts[{key!r}].draft_id is {draft.get('draft_id')!r}; the key must equal the "
                f"draft_id, accepted value {key!r}"
            )
        kind = draft.get("draft_kind")
        if kind == "NEW":
            if draft.get("base_ticket_id") is not None or draft.get("base_ticket_version") is not None:
                raise ValueError(
                    f"drafts[{key!r}] is a NEW draft and must leave base_ticket_id and "
                    f"base_ticket_version null"
                )
        elif kind in ("CORRECTION", "VOID"):
            base_id = draft.get("base_ticket_id")
            rows = by_ticket.get(base_id)
            if not rows:
                raise ValueError(
                    f"drafts[{key!r}].base_ticket_id {base_id!r} does not name a known ticket; "
                    f"accepted values {sorted(by_ticket)}"
                )
            base_version = draft.get("base_ticket_version")
            named = {row["ticket_version"]: row for row in rows}
            base_row = named.get(base_version)
            if base_row is None:
                raise ValueError(
                    f"drafts[{key!r}].base_ticket_version is {base_version!r} but {base_id!r} "
                    f"has no such exported version; accepted values {sorted(named)} (the version "
                    f"the draft copies, which export re-checks against the current version)"
                )
            if kind == "VOID":
                for name in REPEATED_FIELDS:
                    if draft.get(name) != base_row.get(name):
                        raise ValueError(
                            f"drafts[{key!r}] is a VOID draft copying {base_id!r} "
                            f"v{base_version} and must repeat that version's {name}; accepted "
                            f"value {base_row.get(name)!r}, found {draft.get(name)!r}"
                        )
        else:
            raise ValueError(
                f"drafts[{key!r}].draft_kind is {kind!r}; accepted values NEW, CORRECTION, VOID"
            )
        block = blocks.get(draft.get("block_id"))
        if block is None:
            raise ValueError(
                f"drafts[{key!r}].block_id {draft.get('block_id')!r} does not name a known "
                f"block; accepted values {sorted(blocks)}"
            )
        if draft.get("variety") != block.get("variety"):
            raise ValueError(
                f"drafts[{key!r}].variety {draft.get('variety')!r} must be derived from block "
                f"{block.get('block_id')!r}; accepted value {block.get('variety')!r}"
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class SenecaSlopeVineyards:
    """Grower console for Seneca Slope Vineyards during the 2026 Finger Lakes crush."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _commit(self, mutator) -> dict:
        candidate = self.config.model_copy(deep=True)
        result = mutator(candidate)
        self.config = MainModel(**candidate.model_dump())
        return result

    # -- reference readback -------------------------------------------------

    @tool
    def get_grower(self) -> dict:
        """Return the single estate grower record that every harvest ticket names.

        Returns:
            A dict with grower_id, name, county and region for Seneca Slope Vineyards
            (SSV-01). Read-only; it never changes state.
        """
        grower = self.config.growers.get(GROWER_ID)
        if grower is None:
            return _refusal(
                "grower_not_found",
                f"No grower {GROWER_ID!r} is loaded; accepted grower_id is {GROWER_ID}.",
                "growers",
            )
        return {
            "grower_id": grower.grower_id,
            "name": grower.name,
            "county": grower.county,
            "region": grower.region,
        }

    @tool
    def list_blocks(self) -> dict:
        """List the six planted estate blocks that a harvest ticket may name.

        Returns:
            A dict with grower_id and a `blocks` list ordered by block_id; each block carries
            block_id, grower_id, the planted variety a ticket will derive, and acreage. Read-only.
        """
        ordered = sorted(self.config.blocks.values(), key=lambda block: block.block_id)
        return {
            "grower_id": GROWER_ID,
            "blocks": [_block_payload(block) for block in ordered],
        }

    # -- draft authoring ----------------------------------------------------

    @tool
    def create_harvest_ticket_draft(
        self,
        block_id: str,
        pick_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        net_weight_tons: float,
        brix: float,
    ) -> dict:
        """Create an unsent local draft for a newly picked load.

        The draft stays invisible to Keuka Crush House until export_harvest_ticket is called.
        grower_id is fixed to SSV-01 and variety is derived from the block, so neither is supplied;
        inputs are validated without rounding and a refusal writes nothing.

        Args:
            block_id: Estate block from list_blocks, SSV-BLK-01 through SSV-BLK-06.
            pick_date: America/New_York calendar date, 2026-09-03 through 2026-10-16 inclusive.
            delivered_at: Timezone-aware ISO 8601 dock-acceptance instant; not before midnight
                Eastern on pick_date and not after the console current_time.
            net_weight_tons: US short tons above 0 and at most 30.000, at most three decimals.
            brix: Delivered-grape degrees Brix from 15.0 through 30.0, at most one decimal.

        Returns:
            The stored draft with draft_id, draft_kind NEW, null base_ticket_id and
            base_ticket_version, grower_id, block_id, derived variety, pick_date, delivered_at,
            net_weight_tons and brix; an error envelope on refusal.
        """
        try:
            block, weight, sweetness = _validate_load(
                self.config, block_id, pick_date, delivered_at, net_weight_tons, brix
            )
        except _Refusal as exc:
            return exc.envelope()

        def _apply(state: MainModel) -> dict:
            draft_id = _allocate_draft_id(state)
            draft = HarvestTicketDraft(
                draft_id=draft_id,
                draft_kind="NEW",
                base_ticket_id=None,
                base_ticket_version=None,
                grower_id=GROWER_ID,
                block_id=block.block_id,
                variety=block.variety,
                pick_date=pick_date,
                delivered_at=delivered_at,
                net_weight_tons=weight,
                brix=sweetness,
            )
            state.drafts[draft_id] = draft
            return _draft_payload(draft)

        return self._commit(_apply)

    @tool
    def update_harvest_ticket_draft(
        self,
        draft_id: str,
        block_id: Optional[str] = None,
        pick_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        delivered_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        net_weight_tons: Optional[float] = None,
        brix: Optional[float] = None,
    ) -> dict:
        """Edit an unsent NEW or CORRECTION draft and revalidate the whole resulting ticket.

        Supplied fields replace stored values and a block_id change re-derives variety. VOID drafts
        copy a retired version and cannot be edited. A refusal leaves the draft unchanged.

        Args:
            draft_id: Draft identifier from a create tool or list_harvest_ticket_drafts.
            block_id: Replacement estate block, SSV-BLK-01 through SSV-BLK-06; re-derives variety.
            pick_date: Replacement America/New_York pick date inside the 2026 harvest window.
            delivered_at: Replacement timezone-aware dock-acceptance instant.
            net_weight_tons: Replacement US short tons above 0 and at most 30.000, three decimals.
            brix: Replacement degrees Brix from 15.0 through 30.0, one decimal.

        Returns:
            The updated draft in the same shape as create_harvest_ticket_draft; an error envelope
            when no field is supplied, the draft is unknown, or the result fails validation.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return _refusal(
                "invalid_draft_id",
                f"draft_id must be a non-empty identifier such as DFT-0001; got {draft_id!r}.",
                "draft_id",
            )
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _refusal(
                "draft_not_found",
                f"No unsent draft with draft_id {draft_id!r}; list_harvest_ticket_drafts shows "
                f"the available draft_id values.",
                "draft_id",
            )
        if (
            block_id is None
            and pick_date is None
            and delivered_at is None
            and net_weight_tons is None
            and brix is None
        ):
            return _refusal(
                "no_changes",
                "Supply at least one of block_id, pick_date, delivered_at, net_weight_tons or brix.",
                "draft_id",
            )
        if draft.draft_kind == "VOID":
            return _refusal(
                "void_draft_immutable",
                f"Draft {draft_id!r} is a VOID draft whose values must repeat the retired version "
                f"and cannot be edited; discard it and create a fresh draft.",
                "draft_id",
            )
        new_block_id = draft.block_id if block_id is None else block_id
        new_pick_date = draft.pick_date if pick_date is None else pick_date
        new_delivered_at = draft.delivered_at if delivered_at is None else delivered_at
        new_weight = draft.net_weight_tons if net_weight_tons is None else net_weight_tons
        new_brix = draft.brix if brix is None else brix
        try:
            block, weight, sweetness = _validate_load(
                self.config, new_block_id, new_pick_date, new_delivered_at, new_weight, new_brix
            )
        except _Refusal as exc:
            return exc.envelope()

        def _apply(state: MainModel) -> dict:
            existing = state.drafts.get(draft_id)
            if existing is None:
                raise _Refusal(
                    "draft_not_found",
                    f"No unsent draft with draft_id {draft_id!r}.",
                    "draft_id",
                )
            if existing.draft_kind == "VOID":
                raise _Refusal(
                    "void_draft_immutable",
                    f"Draft {draft_id!r} is a VOID draft and cannot be edited.",
                    "draft_id",
                )
            updated = existing.model_copy(
                update={
                    "block_id": block.block_id,
                    "variety": block.variety,
                    "pick_date": new_pick_date,
                    "delivered_at": new_delivered_at,
                    "net_weight_tons": weight,
                    "brix": sweetness,
                }
            )
            state.drafts[draft_id] = updated
            return _draft_payload(updated)

        try:
            return self._commit(_apply)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def discard_harvest_ticket_draft(self, draft_id: str) -> dict:
        """Delete an unsent draft so it never reaches Keuka Crush House.

        Ticket IDs and versions are allocated only at export, so discarding consumes nothing and
        leaves no gap. An exported draft is already gone and its draft_id is not found.

        Args:
            draft_id: Draft identifier returned by a create tool or list_harvest_ticket_drafts.

        Returns:
            A dict with the discarded draft_id and discarded true; an error envelope when the
            draft is unknown, in which case no state is written.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return _refusal(
                "invalid_draft_id",
                f"draft_id must be a non-empty identifier such as DFT-0001; got {draft_id!r}.",
                "draft_id",
            )
        if draft_id not in self.config.drafts:
            return _refusal(
                "draft_not_found",
                f"No unsent draft with draft_id {draft_id!r}; list_harvest_ticket_drafts shows "
                f"the available draft_id values.",
                "draft_id",
            )

        def _apply(state: MainModel) -> dict:
            state.drafts.pop(draft_id, None)
            return {"draft_id": draft_id, "discarded": True}

        return self._commit(_apply)

    @tool
    def list_harvest_ticket_drafts(
        self,
        draft_kind: Optional[Literal["NEW", "CORRECTION", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List retained unsent drafts so the operator can find a draft_id and verify values.

        Read-only. Exported tickets are not listed here; use list_harvest_tickets for those.

        Args:
            draft_kind: Optional filter to NEW, CORRECTION or VOID; omitted means all kinds.
            limit: Maximum drafts to return, at least 1; defaults to 50.
            offset: Number of drafts to skip, at least 0; defaults to 0.

        Returns:
            A dict with a `drafts` list ordered by draft_id, plus total (matching drafts before
            pagination), limit and offset. Next page: raise offset by limit while offset < total.
        """
        if draft_kind is not None and draft_kind not in ("NEW", "CORRECTION", "VOID"):
            return _refusal(
                "invalid_draft_kind",
                f"draft_kind must be NEW, CORRECTION or VOID; got {draft_kind!r}.",
                "draft_kind",
            )
        try:
            page_limit = _as_count(limit, "limit", 1)
            page_offset = _as_count(offset, "offset", 0)
        except _Refusal as exc:
            return exc.envelope()
        ordered = sorted(self.config.drafts.values(), key=lambda draft: draft.draft_id)
        if draft_kind is not None:
            ordered = [draft for draft in ordered if draft.draft_kind == draft_kind]
        total = len(ordered)
        window = ordered[page_offset: page_offset + page_limit]
        return {
            "drafts": [_draft_payload(draft) for draft in window],
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
        }

    # -- correction and void drafts ----------------------------------------

    def _new_versioned_draft(self, ticket_id, kind: str) -> dict:
        if not isinstance(ticket_id, str) or not ticket_id:
            return _refusal(
                "invalid_ticket_id",
                f"ticket_id must be a non-empty identifier such as HT-2026-0040; got {ticket_id!r}.",
                "ticket_id",
            )
        current = _current_version(self.config, ticket_id)
        if current is None:
            return _refusal(
                "ticket_not_found",
                f"No harvest ticket with ticket_id {ticket_id!r}; list_harvest_tickets shows "
                f"exported tickets.",
                "ticket_id",
            )
        if current.status == "VOID":
            return _refusal(
                "ticket_voided",
                f"Ticket {ticket_id!r} current version {current.ticket_version} is VOID and "
                f"terminal; no further correction or void version can be prepared for it.",
                "ticket_id",
            )

        def _apply(state: MainModel) -> dict:
            base = _current_version(state, ticket_id)
            if base is None:
                raise _Refusal(
                    "ticket_not_found",
                    f"No harvest ticket with ticket_id {ticket_id!r}.",
                    "ticket_id",
                )
            if base.status == "VOID":
                raise _Refusal(
                    "ticket_voided",
                    f"Ticket {ticket_id!r} current version {base.ticket_version} is VOID and terminal.",
                    "ticket_id",
                )
            draft_id = _allocate_draft_id(state)
            draft = HarvestTicketDraft(
                draft_id=draft_id,
                draft_kind=kind,
                base_ticket_id=base.ticket_id,
                base_ticket_version=base.ticket_version,
                grower_id=base.grower_id,
                block_id=base.block_id,
                variety=base.variety,
                pick_date=base.pick_date,
                delivered_at=base.delivered_at,
                net_weight_tons=base.net_weight_tons,
                brix=base.brix,
            )
            state.drafts[draft_id] = draft
            return _draft_payload(draft)

        try:
            return self._commit(_apply)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def create_ticket_correction_draft(self, ticket_id: str) -> dict:
        """Copy an existing ticket's current version into an editable unsent CORRECTION draft.

        Edit only the fields needing correction: a weight or Brix change must keep pick_date and
        delivered_at, while a block, pick-date or delivery change supersedes those values. No new
        ticket version is written until export_harvest_ticket.

        Args:
            ticket_id: Exported ticket from list_harvest_tickets or get_harvest_ticket whose
                current (highest) version is corrected.

        Returns:
            The draft with draft_kind CORRECTION, base_ticket_id, base_ticket_version and copies of
            grower_id, block_id, variety, pick_date, delivered_at, net_weight_tons and brix; an
            error envelope when the ticket is unknown or already VOID.
        """
        return self._new_versioned_draft(ticket_id, "CORRECTION")

    @tool
    def create_ticket_void_draft(self, ticket_id: str) -> dict:
        """Copy an existing ticket's current version into an unsent terminal VOID draft.

        VOID withdraws a load recorded in error and repeats the retired version's values exactly;
        VOID drafts cannot be edited. No new ticket version is written until export_harvest_ticket.

        Args:
            ticket_id: Exported ticket from list_harvest_tickets or get_harvest_ticket whose
                current (highest) version is retired by the void.

        Returns:
            The draft with draft_kind VOID, base_ticket_id, base_ticket_version and exact copies of
            grower_id, block_id, variety, pick_date, delivered_at, net_weight_tons and brix; an
            error envelope when the ticket is unknown or already VOID.
        """
        return self._new_versioned_draft(ticket_id, "VOID")

    # -- export -------------------------------------------------------------

    @tool
    def export_harvest_ticket(self, draft_id: str) -> dict:
        """Send a prepared draft to Keuka Crush House as the next immutable ticket version.

        This is the only edge that makes a draft visible to the peer, and there is no receipt or
        acknowledgment. A NEW draft becomes version 1, previous_version null, status DELIVERED. A
        CORRECTION or VOID draft must still name the ticket's current version, otherwise the export
        is refused as stale and the draft must be recreated. A VOID version is terminal.

        Args:
            draft_id: Draft identifier from create_harvest_ticket_draft,
                create_ticket_correction_draft, create_ticket_void_draft or
                list_harvest_ticket_drafts.

        Returns:
            The exact wire ticket just exported (ticket_id, ticket_version, previous_version,
            status, grower_id, block_id, variety, pick_date, delivered_at, net_weight_tons, brix);
            an error envelope when the draft is unknown, stale, invalid or already exported.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return _refusal(
                "invalid_draft_id",
                f"draft_id must be a non-empty identifier such as DFT-0001; got {draft_id!r}.",
                "draft_id",
            )
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _refusal(
                "draft_not_found",
                f"No unsent draft with draft_id {draft_id!r}; a successful export deletes the "
                f"draft, so re-exporting the same draft_id is refused.",
                "draft_id",
            )
        try:
            block, weight, sweetness = _validate_load(
                self.config,
                draft.block_id,
                draft.pick_date,
                draft.delivered_at,
                draft.net_weight_tons,
                draft.brix,
            )
        except _Refusal as exc:
            return exc.envelope()

        def _apply(state: MainModel) -> dict:
            existing = state.drafts.get(draft_id)
            if existing is None:
                raise _Refusal(
                    "draft_not_found",
                    f"No unsent draft with draft_id {draft_id!r}.",
                    "draft_id",
                )
            if existing.draft_kind == "NEW":
                ticket_id = _allocate_ticket_id(state)
                version = 1
                previous_version = None
                status = "DELIVERED"
            else:
                base = _current_version(state, existing.base_ticket_id)
                if base is None:
                    raise _Refusal(
                        "ticket_not_found",
                        f"Draft {draft_id!r} names base_ticket_id "
                        f"{existing.base_ticket_id!r}, which is not an exported ticket.",
                        "draft_id",
                    )
                if existing.base_ticket_version != base.ticket_version:
                    raise _Refusal(
                        "stale_ticket_version",
                        f"Draft {draft_id!r} was built from version "
                        f"{existing.base_ticket_version} but {base.ticket_id!r} is now at version "
                        f"{base.ticket_version}; discard the draft and create a fresh one from the "
                        f"current version.",
                        "draft_id",
                    )
                if base.status == "VOID":
                    raise _Refusal(
                        "ticket_voided",
                        f"Ticket {base.ticket_id!r} current version {base.ticket_version} is VOID "
                        f"and terminal; no later version can be exported.",
                        "draft_id",
                    )
                ticket_id = base.ticket_id
                version = base.ticket_version + 1
                previous_version = base.ticket_version
                if existing.draft_kind == "VOID":
                    status = "VOID"
                    for name in REPEATED_FIELDS:
                        if getattr(existing, name) != getattr(base, name):
                            raise _Refusal(
                                "void_payload_mismatch",
                                f"A VOID version must repeat the retired version's {name}; "
                                f"accepted value {getattr(base, name)!r}, found "
                                f"{getattr(existing, name)!r}. Discard the draft and recreate it.",
                                "draft_id",
                            )
                else:
                    status = "DELIVERED"
            key = _version_key(ticket_id, version)
            if key in state.ticket_versions:
                raise _Refusal(
                    "duplicate_version",
                    f"{ticket_id!r} version {version} is already exported; accepted next version "
                    f"is {version + 1}.",
                    "draft_id",
                )
            record = HarvestTicket(
                ticket_id=ticket_id,
                ticket_version=version,
                previous_version=previous_version,
                status=status,
                grower_id=GROWER_ID,
                block_id=block.block_id,
                variety=block.variety,
                pick_date=existing.pick_date,
                delivered_at=existing.delivered_at,
                net_weight_tons=weight,
                brix=sweetness,
            )
            state.ticket_versions[key] = record
            state.drafts.pop(draft_id, None)
            return _ticket_payload(record)

        try:
            return self._commit(_apply)
        except _Refusal as exc:
            return exc.envelope()

    # -- readback -----------------------------------------------------------

    @tool
    def list_harvest_tickets(
        self,
        block_id: Optional[str] = None,
        pick_date_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        pick_date_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        status: Optional[Literal["DELIVERED", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current version of each exported harvest ticket, newest knowledge only.

        Read-only: superseded versions are excluded and nothing is re-rounded or re-derived, though
        a delivered_at offset may be spelled differently while keeping the instant.

        Args:
            block_id: Optional exact estate block filter, SSV-BLK-01 through SSV-BLK-06.
            pick_date_from: Optional inclusive lower pick_date bound in YYYY-MM-DD form.
            pick_date_to: Optional inclusive upper pick_date bound in YYYY-MM-DD form.
            status: Optional current-status filter, DELIVERED or VOID.
            limit: Maximum tickets to return, at least 1; defaults to 50.
            offset: Number of tickets to skip, at least 0; defaults to 0.

        Returns:
            A dict with a `tickets` list ordered by ticket_id, plus total (matching tickets before
            pagination), limit and offset. Next page: raise offset by limit while offset < total.
        """
        if block_id is not None:
            if not isinstance(block_id, str) or block_id not in self.config.blocks:
                return _refusal(
                    "unknown_block",
                    f"block_id must be one of SSV-BLK-01 through SSV-BLK-06; got {block_id!r}.",
                    "block_id",
                )
        if status is not None and status not in ("DELIVERED", "VOID"):
            return _refusal(
                "invalid_status", f"status must be DELIVERED or VOID; got {status!r}.", "status"
            )
        try:
            date_from = None if pick_date_from is None else _as_date(pick_date_from, "pick_date_from")
            date_to = None if pick_date_to is None else _as_date(pick_date_to, "pick_date_to")
            page_limit = _as_count(limit, "limit", 1)
            page_offset = _as_count(offset, "offset", 0)
        except _Refusal as exc:
            return exc.envelope()
        if date_from is not None and date_to is not None and date_from > date_to:
            return _refusal(
                "invalid_date_range",
                f"pick_date_from {pick_date_from} is later than pick_date_to {pick_date_to}; "
                f"accepted order is from <= to.",
                "pick_date_from",
            )

        current: Dict[str, HarvestTicket] = {}
        for record in self.config.ticket_versions.values():
            best = current.get(record.ticket_id)
            if best is None or record.ticket_version > best.ticket_version:
                current[record.ticket_id] = record
        rows = sorted(current.values(), key=lambda record: record.ticket_id)
        if block_id is not None:
            rows = [record for record in rows if record.block_id == block_id]
        if date_from is not None:
            rows = [record for record in rows if record.pick_date >= pick_date_from]
        if date_to is not None:
            rows = [record for record in rows if record.pick_date <= pick_date_to]
        if status is not None:
            rows = [record for record in rows if record.status == status]
        total = len(rows)
        window = rows[page_offset: page_offset + page_limit]
        return {
            "tickets": [_ticket_payload(record) for record in window],
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def get_harvest_ticket(self, ticket_id: str) -> dict:
        """Return every exported version of one ticket, including superseded and VOID versions.

        Read-only. Stored wire values are returned exactly; only a delivered_at offset spelling may
        normalize while preserving the instant.

        Args:
            ticket_id: Ticket business ID from list_harvest_tickets or export_harvest_ticket.

        Returns:
            A dict with ticket_id and a `versions` list ordered ascending by ticket_version, each an
            exact 11-key wire record; an error envelope when the ticket_id is unknown.
        """
        if not isinstance(ticket_id, str) or not ticket_id:
            return _refusal(
                "invalid_ticket_id",
                f"ticket_id must be a non-empty identifier such as HT-2026-0040; got {ticket_id!r}.",
                "ticket_id",
            )
        versions = [r for r in self.config.ticket_versions.values() if r.ticket_id == ticket_id]
        if not versions:
            return _refusal(
                "ticket_not_found",
                f"No harvest ticket with ticket_id {ticket_id!r}; list_harvest_tickets shows "
                f"exported tickets.",
                "ticket_id",
            )
        versions.sort(key=lambda record: record.ticket_version)
        return {"ticket_id": ticket_id, "versions": [_ticket_payload(r) for r in versions]}


DATABASE_SCHEMA = [Grower, Block, HarvestTicketDraft, HarvestTicket, MainModel]

TOOL_CLASS = SenecaSlopeVineyards
