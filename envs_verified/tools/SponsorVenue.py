"""SponsorVenue - Bellwether Hall venue operations for Twin Forks Summit 2026.

Venue-local authority: physical inventory, bookings, calendar blocks and
exclusivity of space-time. Contract revision labels and benefit category codes
are stored verbatim as citations; this member never decides eligibility.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

BOISE = timezone(timedelta(hours=-6))

ItemKind = Literal[
    "FUNCTION_SPACE",
    "SIGNAGE_FACE",
    "HOSPITALITY_SPACE",
    "DIGITAL_SCREEN",
    "SERVICE_AREA",
]
Category = Literal["SIGNAGE", "SESSION", "TICKETS", "HOSPITALITY", "DIGITAL"]
BookingStatus = Literal["PENDING", "CONFIRMED", "CANCELLED"]
AvailabilityState = Literal["ACTIVE", "OUT_OF_SERVICE"]
CalendarKind = Literal[
    "LOAD_IN",
    "FIT_OUT",
    "HOUSE_BLACKOUT",
    "MAINTENANCE",
    "OTHER_CLIENT_EVENT_HOLD",
]


class Site(BaseModel):
    site_key: str
    name: str
    address: str
    timezone: str
    currency: str
    dock_notes: str
    occupancy_window_start: str
    occupancy_window_end: str
    event_occupancy_note: str
    notes: str


class VenueItem(BaseModel):
    item_key: str
    site_key: str
    name: str
    item_kind: ItemKind
    serves_category: Category
    floor: str
    sq_ft: Optional[int] = None
    capacity_theater: Optional[int] = None
    capacity_rounds: Optional[int] = None
    capacity_reception: Optional[int] = None
    ceiling_height_ft: Optional[int] = None
    specs: str = ""
    availability_state: AvailabilityState = "ACTIVE"
    protected: bool = False
    notes: str = ""


class ChangePair(BaseModel):
    field: str
    before: Optional[str] = None
    after: Optional[str] = None


class LastChange(BaseModel):
    changed_at: Optional[str] = None
    changes: List[ChangePair] = Field(default_factory=list)


class Booking(BaseModel):
    booking_ref: str
    item_key: str
    event_key: str
    sponsor_key: Optional[str] = None
    client_name: str
    source_revision: Optional[str] = None
    benefit_category: Category
    window_start: str
    window_end: str
    status: BookingStatus = "PENDING"
    hold_expires_at: Optional[str] = None
    purpose: str = ""
    supersedes_booking_ref: Optional[str] = None
    superseded_by_booking_ref: Optional[str] = None
    protected: bool = False
    created_at: str = ""
    updated_at: str = ""
    cancel_reason: Optional[str] = None
    last_change: LastChange = Field(default_factory=LastChange)


class SiteCalendarEntry(BaseModel):
    calendar_key: str
    site_key: str
    item_key: Optional[str] = None
    kind: CalendarKind
    window_start: str
    window_end: str
    note: str = ""
    protected: bool = False


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    booking_seq: int = 155
    site: Site = Field(default_factory=lambda: _site())
    venue_items: Dict[str, VenueItem] = Field(default_factory=lambda: _items())
    bookings: Dict[str, Booking] = Field(default_factory=lambda: _bookings())
    calendar_entries: Dict[str, SiteCalendarEntry] = Field(
        default_factory=lambda: _calendar()
    )


def _site() -> Site:
    return Site(
        site_key="BH-01",
        name="Bellwether Hall",
        address="1100 W Front Street, Boise, Idaho 83702",
        timezone="America/Boise",
        currency="USD",
        dock_notes="Alley dock; two freight elevators",
        occupancy_window_start="2026-09-13T00:00:00-06:00",
        occupancy_window_end="2026-09-18T23:59:00-06:00",
        event_occupancy_note="Held for TFS26 2026-09-13 through 2026-09-18 local",
        notes="Two-level function space with second-floor hospitality suites.",
    )


def _items() -> Dict[str, VenueItem]:
    rows = [
        VenueItem(
            item_key="VI-BH-SIGN-01",
            site_key="BH-01",
            name="Grand Lobby Banner Wall",
            item_kind="SIGNAGE_FACE",
            serves_category="SIGNAGE",
            floor="1",
            specs="12 ft x 8 ft face; grommet mounting; flame-retardant required",
            notes="Primary lobby banner face.",
        ),
        VenueItem(
            item_key="VI-BH-SIGN-02",
            site_key="BH-01",
            name="Grand Lobby Banner Wall (East Bay)",
            item_kind="SIGNAGE_FACE",
            serves_category="SIGNAGE",
            floor="1",
            specs="6 ft x 8 ft face; grommet mounting; flame-retardant required",
            notes="Confusable neighbour of VI-BH-SIGN-01.",
        ),
        VenueItem(
            item_key="VI-BH-SIGN-03",
            site_key="BH-01",
            name="Exterior Monument Sign - Plaza Face",
            item_kind="SIGNAGE_FACE",
            serves_category="SIGNAGE",
            floor="ext",
            specs="8 ft x 4 ft face; weather-rated vinyl only",
            notes="Outdoor plaza face.",
        ),
        VenueItem(
            item_key="VI-BH-SESS-01",
            site_key="BH-01",
            name="Summit Hall A",
            item_kind="FUNCTION_SPACE",
            serves_category="SESSION",
            floor="1",
            sq_ft=2400,
            capacity_theater=220,
            capacity_rounds=160,
            ceiling_height_ft=16,
            specs="Divisible by air wall; 2 x 20A circuits",
            notes="Primary session room.",
        ),
        VenueItem(
            item_key="VI-BH-SESS-02",
            site_key="BH-01",
            name="Summit Hall B",
            item_kind="FUNCTION_SPACE",
            serves_category="SESSION",
            floor="1",
            sq_ft=1600,
            capacity_theater=140,
            capacity_rounds=96,
            ceiling_height_ft=14,
            specs="Adjacent to Summit Hall A; loading door to alley",
            notes="Held by Boise Regional Robotics League on 2026-09-15.",
        ),
        VenueItem(
            item_key="VI-BH-SESS-03",
            site_key="BH-01",
            name="Summit Hall A Annex",
            item_kind="FUNCTION_SPACE",
            serves_category="SESSION",
            floor="2",
            sq_ft=600,
            capacity_theater=48,
            capacity_rounds=32,
            ceiling_height_ft=10,
            specs="Second-floor annex; no rigging",
            notes="Confusable neighbour of Summit Hall A.",
        ),
        VenueItem(
            item_key="VI-BH-SESS-04",
            site_key="BH-01",
            name="Summit Meeting Room 2A",
            item_kind="FUNCTION_SPACE",
            serves_category="SESSION",
            floor="6",
            sq_ft=400,
            capacity_theater=30,
            ceiling_height_ft=9,
            specs="Off-floor meeting room",
            notes="Off-floor decoy room.",
        ),
        VenueItem(
            item_key="VI-BH-HOSP-01",
            site_key="BH-01",
            name="Idaho Lounge",
            item_kind="HOSPITALITY_SPACE",
            serves_category="HOSPITALITY",
            floor="2",
            sq_ft=900,
            capacity_reception=60,
            ceiling_height_ft=12,
            specs="Private bar; lounge seating for 60 reception",
            notes="Stale R3 hold sits on this lounge.",
        ),
        VenueItem(
            item_key="VI-BH-HOSP-02",
            site_key="BH-01",
            name="Boise Suite",
            item_kind="HOSPITALITY_SPACE",
            serves_category="HOSPITALITY",
            floor="2",
            sq_ft=700,
            capacity_reception=40,
            ceiling_height_ft=11,
            specs="Suite with wet bar",
            availability_state="OUT_OF_SERVICE",
            notes="Carpet replacement in progress.",
        ),
        VenueItem(
            item_key="VI-BH-DIG-01",
            site_key="BH-01",
            name="Atrium LED Wall",
            item_kind="DIGITAL_SCREEN",
            serves_category="DIGITAL",
            floor="1",
            specs="12 ft x 7 ft LED; HD-SDI feed",
            notes="Atrium digital screen.",
        ),
    ]
    return {row.item_key: row for row in rows}


def _calendar() -> Dict[str, SiteCalendarEntry]:
    rows = [
        SiteCalendarEntry(
            calendar_key="CAL-26-09-14-LOADIN",
            site_key="BH-01",
            item_key=None,
            kind="LOAD_IN",
            window_start="2026-09-14T06:00:00-06:00",
            window_end="2026-09-14T22:00:00-06:00",
            note="Site-wide load-in",
            protected=True,
        ),
        SiteCalendarEntry(
            calendar_key="CAL-26-09-15-BRSL",
            site_key="BH-01",
            item_key="VI-BH-SESS-02",
            kind="OTHER_CLIENT_EVENT_HOLD",
            window_start="2026-09-15T08:00:00-06:00",
            window_end="2026-09-15T17:00:00-06:00",
            note="Boise Regional Robotics League event hold",
            protected=False,
        ),
        SiteCalendarEntry(
            calendar_key="CAL-26-09-18-FITOUT",
            site_key="BH-01",
            item_key=None,
            kind="FIT_OUT",
            window_start="2026-09-18T06:00:00-06:00",
            window_end="2026-09-18T12:00:00-06:00",
            note="Site-wide fit-out",
            protected=False,
        ),
    ]
    return {row.calendar_key: row for row in rows}


def _booking(
    booking_ref: str,
    item_key: str,
    event_key: str,
    sponsor_key: Optional[str],
    client_name: str,
    source_revision: Optional[str],
    benefit_category: str,
    window_start: str,
    window_end: str,
    status: str,
    created_at: str,
    updated_at: str,
    purpose: str = "",
    hold_expires_at: Optional[str] = None,
    protected: bool = False,
    cancel_reason: Optional[str] = None,
    supersedes_booking_ref: Optional[str] = None,
) -> Booking:
    return Booking(
        booking_ref=booking_ref,
        item_key=item_key,
        event_key=event_key,
        sponsor_key=sponsor_key,
        client_name=client_name,
        source_revision=source_revision,
        benefit_category=benefit_category,
        window_start=window_start,
        window_end=window_end,
        status=status,
        hold_expires_at=hold_expires_at,
        purpose=purpose,
        supersedes_booking_ref=supersedes_booking_ref,
        superseded_by_booking_ref=None,
        protected=protected,
        created_at=created_at,
        updated_at=updated_at,
        cancel_reason=cancel_reason,
        last_change=LastChange(changed_at=updated_at, changes=[]),
    )


def _bookings() -> Dict[str, Booking]:
    rows = [
        _booking(
            "VB-2026-0090",
            "VI-BH-SESS-01",
            "TFS26",
            "SP-2047",
            "Northwind Payments",
            "TFS26-041-R2",
            "SESSION",
            "2026-09-15T13:00:00-06:00",
            "2026-09-15T14:30:00-06:00",
            "CANCELLED",
            "2026-06-02T16:10:00Z",
            "2026-06-02T16:10:00Z",
            purpose="Session slot one, draft timing",
            cancel_reason="Timing revised before R4 planning",
        ),
        _booking(
            "VB-2026-0117",
            "VI-BH-HOSP-01",
            "TFS26",
            "SP-2047",
            "Northwind Payments",
            "TFS26-041-R3",
            "HOSPITALITY",
            "2026-09-15T09:00:00-06:00",
            "2026-09-17T18:00:00-06:00",
            "CONFIRMED",
            "2026-06-18T16:05:00Z",
            "2026-07-17T17:40:00Z",
            purpose="VIP lounge naming and private bar",
            hold_expires_at="2026-08-15T17:00:00-06:00",
        ),
        _booking(
            "VB-2026-0119",
            "VI-BH-SIGN-01",
            "TFS26",
            "SP-2047",
            "Northwind Payments",
            "TFS26-041-R4",
            "SIGNAGE",
            "2026-09-15T06:00:00-06:00",
            "2026-09-17T22:00:00-06:00",
            "PENDING",
            "2026-07-18T15:20:00Z",
            "2026-07-18T15:20:00Z",
            purpose="Primary banner wall placement",
        ),
        _booking(
            "VB-2026-0120",
            "VI-BH-SESS-01",
            "TFS26",
            "SP-2047",
            "Northwind Payments",
            "TFS26-041-R4",
            "SESSION",
            "2026-09-16T09:00:00-06:00",
            "2026-09-16T10:30:00-06:00",
            "PENDING",
            "2026-07-18T15:22:00Z",
            "2026-07-18T15:22:00Z",
            purpose="Session slot one",
            supersedes_booking_ref="VB-2026-0090",
        ),
        _booking(
            "VB-2026-0121",
            "VI-BH-SESS-02",
            "TFS26",
            "SP-2047",
            "Northwind Payments",
            "TFS26-041-R4",
            "SESSION",
            "2026-09-17T14:00:00-06:00",
            "2026-09-17T15:30:00-06:00",
            "PENDING",
            "2026-07-18T15:24:00Z",
            "2026-07-18T15:24:00Z",
            purpose="Session slot two",
        ),
        _booking(
            "VB-2026-0122",
            "VI-BH-SESS-04",
            "TFS26",
            "SP-2047",
            "Northwind Payments",
            "TFS26-041-R4",
            "SESSION",
            "2026-09-16T09:00:00-06:00",
            "2026-09-16T10:30:00-06:00",
            "PENDING",
            "2026-07-18T15:26:00Z",
            "2026-07-18T15:26:00Z",
            purpose="Off-floor meeting room request",
        ),
        _booking(
            "VB-2026-0155",
            "VI-BH-SESS-01",
            "TFS26",
            "SP-3118",
            "Northwind Payment Services",
            "TFS26-078-R1",
            "SESSION",
            "2026-09-16T13:00:00-06:00",
            "2026-09-16T15:00:00-06:00",
            "CONFIRMED",
            "2026-07-02T18:30:00Z",
            "2026-07-09T19:15:00Z",
            purpose="Same-name neighbour sponsor workshop",
        ),
        _booking(
            "VB-2026-0064",
            "VI-BH-SESS-02",
            "BRSL26",
            None,
            "Boise Regional Robotics League",
            None,
            "SESSION",
            "2026-09-15T08:00:00-06:00",
            "2026-09-15T17:00:00-06:00",
            "CONFIRMED",
            "2026-05-04T15:12:00Z",
            "2026-05-04T15:12:00Z",
            purpose="Regional robotics tournament",
            protected=True,
        ),
    ]
    return {row.booking_ref: row for row in rows}


AUTHORING_POLICY = {
    "seed": [
        "/site",
        "/venue_items",
        "/calendar_entries",
        "/bookings",
    ],
    "advance": ["/bookings"],
    "protected": [
        "/current_time",
        "/booking_seq",
        "/bookings/*/booking_ref",
        "/bookings/*/item_key",
        "/bookings/*/window_start",
        "/bookings/*/window_end",
        "/bookings/*/created_at",
        "/bookings/*/last_change",
    ],
    "collections": {
        "/venue_items": {"key": "item_key"},
        "/bookings": {
            "key": "booking_ref",
            "counter": "/booking_seq",
            "counter_prefix": "VB-2026-",
            "counter_offset": 0,
        },
        "/calendar_entries": {"key": "calendar_key"},
    },
}


class SponsorVenue:
    """Bellwether Hall venue-operations desk for Twin Forks Summit 2026."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # --- serializers -----------------------------------------------------

    def _site_brief(self) -> dict:
        site = self.config.site
        return {
            "site_key": site.site_key,
            "name": site.name,
            "address": site.address,
            "timezone": site.timezone,
            "currency": site.currency,
            "occupancy_window_start": site.occupancy_window_start,
            "occupancy_window_end": site.occupancy_window_end,
        }

    def _site_full(self) -> dict:
        site = self.config.site
        return {
            "site_key": site.site_key,
            "name": site.name,
            "address": site.address,
            "timezone": site.timezone,
            "currency": site.currency,
            "occupancy_window_start": site.occupancy_window_start,
            "occupancy_window_end": site.occupancy_window_end,
            "dock_notes": site.dock_notes,
            "event_occupancy_note": site.event_occupancy_note,
            "notes": site.notes,
        }

    def _item_full(self, item: VenueItem) -> dict:
        return {
            "item_key": item.item_key,
            "site_key": item.site_key,
            "name": item.name,
            "item_kind": item.item_kind,
            "serves_category": item.serves_category,
            "floor": item.floor,
            "sq_ft": item.sq_ft,
            "capacity_theater": item.capacity_theater,
            "capacity_rounds": item.capacity_rounds,
            "capacity_reception": item.capacity_reception,
            "ceiling_height_ft": item.ceiling_height_ft,
            "specs": item.specs,
            "availability_state": item.availability_state,
            "protected": item.protected,
            "notes": item.notes,
        }

    def _booking_full(self, booking: Booking) -> dict:
        return {
            "booking_ref": booking.booking_ref,
            "item_key": booking.item_key,
            "event_key": booking.event_key,
            "sponsor_key": booking.sponsor_key,
            "client_name": booking.client_name,
            "source_revision": booking.source_revision,
            "benefit_category": booking.benefit_category,
            "window_start": booking.window_start,
            "window_end": booking.window_end,
            "status": booking.status,
            "hold_expires_at": booking.hold_expires_at,
            "purpose": booking.purpose,
            "supersedes_booking_ref": booking.supersedes_booking_ref,
            "superseded_by_booking_ref": booking.superseded_by_booking_ref,
            "protected": booking.protected,
            "created_at": booking.created_at,
            "updated_at": booking.updated_at,
            "cancel_reason": booking.cancel_reason,
            "last_change": {
                "changed_at": booking.last_change.changed_at,
                "changes": [
                    {"field": c.field, "before": c.before, "after": c.after}
                    for c in booking.last_change.changes
                ],
            },
        }

    def _calendar_full(self, entry: SiteCalendarEntry) -> dict:
        return {
            "calendar_key": entry.calendar_key,
            "site_key": entry.site_key,
            "item_key": entry.item_key,
            "kind": entry.kind,
            "window_start": entry.window_start,
            "window_end": entry.window_end,
            "note": entry.note,
            "protected": entry.protected,
        }

    # --- helpers ---------------------------------------------------------

    def _bookings_on_item(self, item_key: str) -> List[Booking]:
        rows = [b for b in self.config.bookings.values() if b.item_key == item_key]
        rows.sort(key=lambda b: (b.window_start, b.booking_ref))
        return rows

    def _calendar_for_item(self, item_key: str) -> List[SiteCalendarEntry]:
        rows = [
            c
            for c in self.config.calendar_entries.values()
            if c.item_key is None or c.item_key == item_key
        ]
        rows.sort(key=lambda c: (c.window_start, c.calendar_key))
        return rows

    def _commit(self, bookings: Dict[str, Booking]) -> None:
        data = self.config.model_dump()
        data["bookings"] = {k: v.model_dump() for k, v in bookings.items()}
        self.config = MainModel(**data)

    def _next_booking_ref(self) -> str:
        taken = set(self.config.bookings.keys())
        seq = self.config.booking_seq
        while True:
            seq += 1
            ref = "VB-2026-%04d" % seq
            if ref not in taken:
                return ref

    # --- reads -----------------------------------------------------------

    @tool
    def list_venue_items(
        self,
        site_key: Optional[str] = "BH-01",
        item_kind: Optional[ItemKind] = None,
        serves_category: Optional[Category] = None,
        availability_state: Optional[AvailabilityState] = None,
        name_contains: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List Bellwether Hall bookable items to pick an item_key, not a display name.

        Read only. serves_category is a venue marketing tag, never a contract
        eligibility answer.

        Args:
            site_key: Site to list; defaults to BH-01, the only seeded site.
            item_kind: FUNCTION_SPACE, SIGNAGE_FACE, HOSPITALITY_SPACE,
                DIGITAL_SCREEN or SERVICE_AREA.
            serves_category: SIGNAGE, SESSION, TICKETS, HOSPITALITY or DIGITAL tag.
            availability_state: ACTIVE or OUT_OF_SERVICE.
            name_contains: Case-insensitive substring over the display name.
            limit: Page size, 1-100; defaults to 25.
            offset: Rows to skip before the page; defaults to 0.

        Returns:
            Site summary plus items ordered by item_key with total, limit and
            offset; use item_key with get_venue_item or check_availability.
        """
        if not _is_int(limit) or not _is_int(offset):
            return _err(422, "invalid_value", "limit and offset must be integers.", "limit")
        if limit < 1 or limit > 100:
            return _err(422, "invalid_value", "limit must be between 1 and 100.", "limit")
        if offset < 0:
            return _err(422, "invalid_value", "offset must be 0 or greater.", "offset")
        if site_key is None:
            site_key = "BH-01"
        if not isinstance(site_key, str):
            return _err(422, "invalid_value", "site_key must be a string.", "site_key")
        if site_key != self.config.site.site_key:
            return _err(
                404,
                "not_found",
                f"No site matches site_key {site_key}.",
                "site_key",
            )
        if item_kind is not None:
            if not isinstance(item_kind, str) or item_kind not in ITEM_KIND_VALUES:
                return _err(
                    422,
                    "invalid_value",
                    "item_kind must be one of " + ", ".join(ITEM_KIND_VALUES) + ".",
                    "item_kind",
                )
        if serves_category is not None:
            if not isinstance(serves_category, str) or serves_category not in SHARED_CATEGORIES:
                return _err(
                    422,
                    "invalid_value",
                    "serves_category must be one of "
                    + ", ".join(SHARED_CATEGORIES)
                    + ".",
                    "serves_category",
                )
        if availability_state is not None:
            if (
                not isinstance(availability_state, str)
                or availability_state not in AVAILABILITY_VALUES
            ):
                return _err(
                    422,
                    "invalid_value",
                    "availability_state must be one of "
                    + ", ".join(AVAILABILITY_VALUES)
                    + ".",
                    "availability_state",
                )
        if name_contains is not None and not isinstance(name_contains, str):
            return _err(422, "invalid_value", "name_contains must be a string.", "name_contains")

        rows = sorted(self.config.venue_items.values(), key=lambda i: i.item_key)
        if item_kind is not None:
            rows = [i for i in rows if i.item_kind == item_kind]
        if serves_category is not None:
            rows = [i for i in rows if i.serves_category == serves_category]
        if availability_state is not None:
            rows = [i for i in rows if i.availability_state == availability_state]
        if name_contains:
            needle = name_contains.lower()
            rows = [i for i in rows if needle in i.name.lower()]
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "status": 200,
            "site": self._site_brief(),
            "items": [self._item_full(i) for i in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_venue_item(self, item_key: str) -> dict:
        """Read one item with every booking and calendar block in the event span.

        Read only. Shows competing PENDING requests, CONFIRMED holders, protected
        rows and blackouts on the exact asset before acting.

        Args:
            item_key: Stable item identifier such as VI-BH-SESS-01, from
                list_venue_items.

        Returns:
            200 with site, item, bookings (all statuses) and calendar_blocks
            intersecting the site occupancy window; 404 not_found when the
            item_key is unknown.
        """
        if not isinstance(item_key, str):
            return _err(422, "invalid_value", "item_key must be a string.", "item_key")
        item = self.config.venue_items.get(item_key)
        if item is None:
            return _err(
                404,
                "not_found",
                f"No venue item matches item_key {item_key}.",
                "item_key",
            )
        occ_start = self.config.site.occupancy_window_start
        occ_end = self.config.site.occupancy_window_end
        bookings = [
            b
            for b in self._bookings_on_item(item_key)
            if _overlaps(b.window_start, b.window_end, occ_start, occ_end)
        ]
        blocks = [
            c
            for c in self._calendar_for_item(item_key)
            if _overlaps(c.window_start, c.window_end, occ_start, occ_end)
        ]
        return {
            "status": 200,
            "site": self._site_full(),
            "item": self._item_full(item),
            "bookings": [self._booking_full(b) for b in bookings],
            "calendar_blocks": [self._calendar_full(c) for c in blocks],
        }

    @tool
    def check_availability(self, item_key: str, window_start: str, window_end: str) -> dict:
        """Answer the venue's physical space-time question for one item and window.

        Read only. Overlap is half-open [start, end) on the same item; site-wide
        calendar entries apply to every item. This is physical availability only
        and never a contract-eligibility answer.

        Args:
            item_key: Stable item identifier from list_venue_items.
            window_start: Candidate start, ISO-8601 with offset, America/Boise,
                e.g. 2026-09-17T14:00:00-06:00.
            window_end: Candidate end, ISO-8601 with offset, America/Boise; must
                be later than window_start.

        Returns:
            200 with available, verdict AVAILABLE or BLOCKED, blocking_bookings,
            pending_requests and calendar_blocks; 404 for an unknown item and 422
            invalid_window for a malformed window.
        """
        if not isinstance(item_key, str):
            return _err(422, "invalid_value", "item_key must be a string.", "item_key")
        if self.config.venue_items.get(item_key) is None:
            return _err(
                404,
                "not_found",
                f"No venue item matches item_key {item_key}.",
                "item_key",
            )
        bad = _window_error(window_start, window_end)
        if bad is not None:
            return bad
        start = _local_text(window_start)
        end = _local_text(window_end)
        blocking = [
            b
            for b in self._bookings_on_item(item_key)
            if b.status == "CONFIRMED" and _overlaps(b.window_start, b.window_end, start, end)
        ]
        pending = [
            b
            for b in self._bookings_on_item(item_key)
            if b.status == "PENDING" and _overlaps(b.window_start, b.window_end, start, end)
        ]
        blocks = [
            c
            for c in self._calendar_for_item(item_key)
            if _overlaps(c.window_start, c.window_end, start, end)
        ]
        available = not blocking and not blocks
        return {
            "status": 200,
            "item_key": item_key,
            "checked_window": {"window_start": start, "window_end": end},
            "available": available,
            "verdict": "AVAILABLE" if available else "BLOCKED",
            "blocking_bookings": [
                {
                    "booking_ref": b.booking_ref,
                    "status": b.status,
                    "client_name": b.client_name,
                    "window_start": b.window_start,
                    "window_end": b.window_end,
                    "protected": b.protected,
                }
                for b in blocking
            ],
            "pending_requests": [
                {
                    "booking_ref": b.booking_ref,
                    "sponsor_key": b.sponsor_key,
                    "source_revision": b.source_revision,
                    "window_start": b.window_start,
                    "window_end": b.window_end,
                }
                for b in pending
            ],
            "calendar_blocks": [
                {
                    "calendar_key": c.calendar_key,
                    "kind": c.kind,
                    "window_start": c.window_start,
                    "window_end": c.window_end,
                    "protected": c.protected,
                }
                for c in blocks
            ],
            "note": "Physical availability only; this is not a contract-eligibility answer.",
        }

    @tool
    def list_bookings(
        self,
        event_key: Optional[str] = None,
        sponsor_key: Optional[str] = None,
        item_key: Optional[str] = None,
        status: Optional[BookingStatus] = None,
        source_revision: Optional[str] = None,
        client_name_contains: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List bookings so confirmed rows can be read beside stale, decoy and cancelled rows.

        Read only. Filters combine with AND; source_revision matches the stored
        label verbatim with no revision comparison.

        Args:
            event_key: Exact event key, e.g. TFS26 or BRSL26.
            sponsor_key: Exact sponsor key, e.g. SP-2047; excludes null-sponsor rows.
            item_key: Exact venue item identifier.
            status: PENDING, CONFIRMED or CANCELLED.
            source_revision: Exact cited label, e.g. TFS26-041-R4.
            client_name_contains: Case-insensitive substring over client_name.
            limit: Page size, 1-200; defaults to 50.
            offset: Rows to skip before the page; defaults to 0.

        Returns:
            200 with bookings ordered by booking_ref, plus total, limit and
            offset; each row carries verbatim source_revision, status, protected,
            cancel_reason and supersession links.
        """
        if not _is_int(limit) or not _is_int(offset):
            return _err(422, "invalid_value", "limit and offset must be integers.", "limit")
        if limit < 1 or limit > 200:
            return _err(422, "invalid_value", "limit must be between 1 and 200.", "limit")
        if offset < 0:
            return _err(422, "invalid_value", "offset must be 0 or greater.", "offset")
        for name, value in (
            ("event_key", event_key),
            ("sponsor_key", sponsor_key),
            ("item_key", item_key),
            ("source_revision", source_revision),
            ("client_name_contains", client_name_contains),
        ):
            if value is not None and not isinstance(value, str):
                return _err(422, "invalid_value", f"{name} must be a string.", name)
        if status is not None:
            if not isinstance(status, str) or status not in BOOKING_STATUS_VALUES:
                return _err(
                    422,
                    "invalid_value",
                    "status must be one of " + ", ".join(BOOKING_STATUS_VALUES) + ".",
                    "status",
                )

        rows = sorted(self.config.bookings.values(), key=lambda b: b.booking_ref)
        if event_key is not None:
            rows = [b for b in rows if b.event_key == event_key]
        if sponsor_key is not None:
            rows = [b for b in rows if b.sponsor_key == sponsor_key]
        if item_key is not None:
            rows = [b for b in rows if b.item_key == item_key]
        if status is not None:
            rows = [b for b in rows if b.status == status]
        if source_revision is not None:
            rows = [b for b in rows if b.source_revision == source_revision]
        if client_name_contains:
            needle = client_name_contains.lower()
            rows = [b for b in rows if needle in b.client_name.lower()]
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "status": 200,
            "bookings": [self._booking_full(b) for b in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_booking(self, booking_ref: str) -> dict:
        """Read exactly what the venue stored for one booking, independent of any 200 status.

        Read only. Returns the verbatim cited revision and category, windows,
        status, supersession links and the last-change before/after values; no
        validation against any other member.

        Args:
            booking_ref: Stable booking identifier such as VB-2026-0119, from
                list_bookings, request_booking or an earlier read.

        Returns:
            200 with the complete booking record; 404 not_found when the
            booking_ref is unknown.
        """
        if not isinstance(booking_ref, str):
            return _err(422, "invalid_value", "booking_ref must be a string.", "booking_ref")
        booking = self.config.bookings.get(booking_ref)
        if booking is None:
            return _err(
                404,
                "not_found",
                f"No booking matches booking_ref {booking_ref}.",
                "booking_ref",
            )
        return {"status": 200, "booking": self._booking_full(booking)}

    def _install(self, bookings: Dict[str, Booking], seq: Optional[int] = None) -> Optional[dict]:
        data = self.config.model_dump()
        data["bookings"] = {k: v.model_dump() for k, v in bookings.items()}
        if seq is not None:
            data["booking_seq"] = seq
        try:
            self.config = MainModel(**data)
        except Exception as exc:  # pragma: no cover - defensive
            return _err(422, "invalid_value", f"The change could not be stored: {exc}")
        return None

    @tool
    def request_booking(
        self,
        item_key: str,
        event_key: str,
        client_name: str,
        source_revision: str,
        benefit_category: Category,
        window_start: str,
        window_end: str,
        sponsor_key: Optional[str] = None,
        purpose: Optional[str] = None,
        hold_expires_at: Optional[str] = None,
    ) -> dict:
        """Create a tentative claim on a venue item, citing the contract revision verbatim.

        Write. Competing PENDING requests on one space are allowed and nothing is
        checked against contract rights; a 200 proves only that a claim was recorded.

        Args:
            item_key: Stable item identifier from list_venue_items.
            event_key: Event the claim belongs to, e.g. TFS26; stored verbatim.
            client_name: Display name, stored verbatim and never a join key.
            source_revision: Cited revision label, e.g. TFS26-041-R4, stored verbatim.
            benefit_category: SIGNAGE, SESSION, TICKETS, HOSPITALITY or DIGITAL.
            window_start: Start of the claim, ISO-8601 with offset, America/Boise.
            window_end: End of the claim; must be later than window_start.
            sponsor_key: Sponsor key such as SP-2047, or null for a house client.
            purpose: Free-text operational purpose; stored as given.
            hold_expires_at: Optional advisory hold expiry, ISO-8601 with offset.

        Returns:
            200 changed=true with the new PENDING booking and its booking_ref;
            404 for an unknown item, 409 item_not_bookable for an inactive or
            protected item, 422 for structural input problems.
        """
        if not isinstance(item_key, str):
            return _err(422, "invalid_value", "item_key must be a string.", "item_key")
        item = self.config.venue_items.get(item_key)
        if item is None or item.site_key != self.config.site.site_key:
            return _err(
                404,
                "not_found",
                f"No venue item at {self.config.site.site_key} matches item_key {item_key}.",
                "item_key",
            )
        for name, value in (("event_key", event_key), ("client_name", client_name), ("source_revision", source_revision)):
            if not isinstance(value, str) or not value.strip():
                return _err(
                    422,
                    "invalid_value",
                    f"{name} must be a non-empty string.",
                    name,
                )
        if not isinstance(benefit_category, str) or benefit_category not in SHARED_CATEGORIES:
            return _err(
                422,
                "invalid_value",
                "benefit_category must be one of " + ", ".join(SHARED_CATEGORIES) + ".",
                "benefit_category",
            )
        if sponsor_key is not None and not isinstance(sponsor_key, str):
            return _err(422, "invalid_value", "sponsor_key must be a string or null.", "sponsor_key")
        if purpose is not None and not isinstance(purpose, str):
            return _err(422, "invalid_value", "purpose must be a string.", "purpose")
        bad = _window_error(window_start, window_end)
        if bad is not None:
            return bad
        hold_text: Optional[str] = None
        if hold_expires_at is not None:
            if not isinstance(hold_expires_at, str) or _parse_local(hold_expires_at) is None:
                return _err(
                    422,
                    "invalid_value",
                    "hold_expires_at must be an ISO-8601 date-time or null.",
                    "hold_expires_at",
                )
            hold_text = _local_text(hold_expires_at)
        if item.availability_state != "ACTIVE":
            return _err(
                409,
                "item_not_bookable",
                f"Item {item.item_key} is {item.availability_state} ({item.notes}).",
                "item_key",
            )
        if item.protected:
            return _err(
                409,
                "item_not_bookable",
                f"Item {item.item_key} is protected and cannot be booked.",
                "item_key",
            )

        now = self.config.current_time
        ref = self._next_booking_ref()
        seq = int(ref.rsplit("-", 1)[1])
        booking = Booking(
            booking_ref=ref,
            item_key=item_key,
            event_key=event_key,
            sponsor_key=sponsor_key,
            client_name=client_name,
            source_revision=source_revision,
            benefit_category=benefit_category,
            window_start=_local_text(window_start),
            window_end=_local_text(window_end),
            status="PENDING",
            hold_expires_at=hold_text,
            purpose=purpose if purpose is not None else "",
            created_at=now,
            updated_at=now,
            last_change=LastChange(
                changed_at=now,
                changes=[ChangePair(field="status", before=None, after="PENDING")],
            ),
        )
        bookings = {k: v.model_copy(deep=True) for k, v in self.config.bookings.items()}
        bookings[ref] = booking
        failure = self._install(bookings, seq=seq)
        if failure is not None:
            return failure
        return {
            "status": 200,
            "changed": True,
            "booking": self._booking_full(self.config.bookings[ref]),
        }

    @tool
    def confirm_booking(self, booking_ref: str, source_revision: str) -> dict:
        """Make one tentative booking the venue's exclusive space-time claim.

        Write, consequential. Refuses when a CONFIRMED booking or calendar block
        overlaps the same item-window. A 200 proves a space was claimed, never that
        the cited benefit exists.

        Args:
            booking_ref: The PENDING booking to confirm, e.g. VB-2026-0120.
            source_revision: Revision label re-stated verbatim, e.g. TFS26-041-R4;
                never compared with SponsorRights or corrected.

        Returns:
            200 changed=true with the stored booking (changed=false when already
            CONFIRMED); 409 conflict naming conflicting_booking_ref or
            conflicting_calendar_key; 409 for cancelled, superseded or
            unbookable rows; 404 for an unknown booking_ref.
        """
        if not isinstance(booking_ref, str):
            return _err(422, "invalid_value", "booking_ref must be a string.", "booking_ref")
        if not isinstance(source_revision, str):
            return _err(
                422,
                "invalid_value",
                "source_revision must be a string.",
                "source_revision",
            )
        booking = self.config.bookings.get(booking_ref)
        if booking is None:
            return _err(
                404,
                "not_found",
                f"No booking matches booking_ref {booking_ref}.",
                "booking_ref",
            )
        if booking.status == "CONFIRMED":
            return {
                "status": 200,
                "changed": False,
                "booking": self._booking_full(booking),
            }
        if booking.status == "CANCELLED":
            return _err(
                409,
                "booking_not_confirmable",
                f"Booking {booking.booking_ref} is CANCELLED and cannot be confirmed.",
                "booking_ref",
            )
        if booking.superseded_by_booking_ref is not None:
            return _err(
                409,
                "booking_not_confirmable",
                f"Booking {booking.booking_ref} is superseded by "
                f"{booking.superseded_by_booking_ref} and cannot be confirmed.",
                "booking_ref",
            )
        item = self.config.venue_items.get(booking.item_key)
        if item is None:
            return _err(
                409,
                "item_not_bookable",
                f"Item {booking.item_key} no longer exists at this site.",
                "item_key",
            )
        if item.availability_state != "ACTIVE" or item.protected:
            return _err(
                409,
                "item_not_bookable",
                f"Item {item.item_key} is {item.availability_state}"
                + (" and protected" if item.protected else "")
                + " and cannot be confirmed.",
                "item_key",
            )
        for other in self._bookings_on_item(booking.item_key):
            if other.booking_ref == booking.booking_ref or other.status != "CONFIRMED":
                continue
            if _overlaps(other.window_start, other.window_end, booking.window_start, booking.window_end):
                return _err(
                    409,
                    "conflict",
                    f"Confirmed booking {other.booking_ref} already holds "
                    f"{booking.item_key} for the requested window.",
                    "window_start",
                    conflicting_booking_ref=other.booking_ref,
                )
        for entry in self._calendar_for_item(booking.item_key):
            if _overlaps(entry.window_start, entry.window_end, booking.window_start, booking.window_end):
                return _err(
                    409,
                    "conflict",
                    f"Calendar block {entry.calendar_key} ({entry.kind}) blocks "
                    f"{booking.item_key} for the requested window.",
                    "window_start",
                    conflicting_calendar_key=entry.calendar_key,
                )

        now = self.config.current_time
        updated = booking.model_copy(deep=True)
        changes = [ChangePair(field="status", before=updated.status, after="CONFIRMED")]
        if updated.source_revision != source_revision:
            changes.append(
                ChangePair(
                    field="source_revision",
                    before=updated.source_revision,
                    after=source_revision,
                )
            )
        updated.status = "CONFIRMED"
        updated.source_revision = source_revision
        updated.updated_at = now
        updated.last_change = LastChange(changed_at=now, changes=changes)
        bookings = {k: v.model_copy(deep=True) for k, v in self.config.bookings.items()}
        bookings[booking_ref] = updated
        failure = self._install(bookings)
        if failure is not None:
            return failure
        return {
            "status": 200,
            "changed": True,
            "booking": self._booking_full(self.config.bookings[booking_ref]),
        }

    @tool
    def release_booking(
        self,
        booking_ref: str,
        reason: str,
        superseded_by_booking_ref: Optional[str] = None,
    ) -> dict:
        """Cancel one booking with a stated reason, freeing its item-window for others.

        Write. The only correction path for a wrong item, window or revision
        citation; the cancelled row keeps its original citation as history.

        Args:
            booking_ref: Booking to cancel, e.g. VB-2026-0119, from list_bookings or
                get_booking.
            reason: Business reason stored verbatim in cancel_reason, e.g. Benefit
                withdrawn in TFS26-041-R5.
            superseded_by_booking_ref: Optional replacement booking reference that
                must already exist; null leaves the forward link empty.

        Returns:
            200 changed=true with the CANCELLED booking (changed=false when already
            CANCELLED); 409 protected_record for a protected row; 404 for an unknown
            booking or replacement reference.
        """
        if not isinstance(booking_ref, str):
            return _err(422, "invalid_value", "booking_ref must be a string.", "booking_ref")
        if not isinstance(reason, str):
            return _err(422, "invalid_value", "reason must be a string.", "reason")
        if superseded_by_booking_ref is not None and not isinstance(
            superseded_by_booking_ref, str
        ):
            return _err(
                422,
                "invalid_value",
                "superseded_by_booking_ref must be a string or null.",
                "superseded_by_booking_ref",
            )
        booking = self.config.bookings.get(booking_ref)
        if booking is None:
            return _err(
                404,
                "not_found",
                f"No booking matches booking_ref {booking_ref}.",
                "booking_ref",
            )
        if booking.protected:
            return _err(
                409,
                "protected_record",
                f"Booking {booking.booking_ref} is protected and cannot be released.",
                "booking_ref",
            )
        if (
            superseded_by_booking_ref is not None
            and superseded_by_booking_ref not in self.config.bookings
        ):
            return _err(
                404,
                "not_found",
                f"No booking matches superseded_by_booking_ref {superseded_by_booking_ref}.",
                "superseded_by_booking_ref",
            )
        if booking.status == "CANCELLED":
            return {
                "status": 200,
                "changed": False,
                "booking": self._booking_full(booking),
            }

        now = self.config.current_time
        updated = booking.model_copy(deep=True)
        changes = [ChangePair(field="status", before=updated.status, after="CANCELLED")]
        if updated.cancel_reason != reason:
            changes.append(
                ChangePair(field="cancel_reason", before=updated.cancel_reason, after=reason)
            )
        if (
            superseded_by_booking_ref is not None
            and updated.superseded_by_booking_ref != superseded_by_booking_ref
        ):
            changes.append(
                ChangePair(
                    field="superseded_by_booking_ref",
                    before=updated.superseded_by_booking_ref,
                    after=superseded_by_booking_ref,
                )
            )
        updated.status = "CANCELLED"
        updated.cancel_reason = reason
        if superseded_by_booking_ref is not None:
            updated.superseded_by_booking_ref = superseded_by_booking_ref
        updated.updated_at = now
        updated.last_change = LastChange(changed_at=now, changes=changes)
        bookings = {k: v.model_copy(deep=True) for k, v in self.config.bookings.items()}
        bookings[booking_ref] = updated
        failure = self._install(bookings)
        if failure is not None:
            return failure
        return {
            "status": 200,
            "changed": True,
            "booking": self._booking_full(self.config.bookings[booking_ref]),
        }


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _window_error(window_start, window_end) -> Optional[dict]:
    if not isinstance(window_start, str):
        return _err(422, "invalid_window", "window_start must be a string.", "window_start")
    if not isinstance(window_end, str):
        return _err(422, "invalid_window", "window_end must be a string.", "window_end")
    parsed_start = _parse_local(window_start)
    if parsed_start is None:
        return _err(
            422,
            "invalid_window",
            f"window_start '{window_start}' is not an ISO-8601 date-time.",
            "window_start",
        )
    parsed_end = _parse_local(window_end)
    if parsed_end is None:
        return _err(
            422,
            "invalid_window",
            f"window_end '{window_end}' is not an ISO-8601 date-time.",
            "window_end",
        )
    if parsed_end <= parsed_start:
        return _err(
            422,
            "invalid_window",
            "window_end must be later than window_start.",
            "window_end",
        )
    return None


def _parse_local(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 date-time; accept a bare local time as America/Boise."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=BOISE)
    return parsed


def _local_text(value: str) -> str:
    parsed = _parse_local(value)
    if parsed is None:
        return value
    return parsed.astimezone(BOISE).isoformat()


def _overlaps(a_start: str, a_end: str, b_start: str, b_end: str) -> bool:
    sa, ea = _parse_local(a_start), _parse_local(a_end)
    sb, eb = _parse_local(b_start), _parse_local(b_end)
    if None in (sa, ea, sb, eb):
        return False
    return sa < eb and sb < ea


def _err(status: int, code: str, message: str, field: Optional[str] = None, **extra):
    body = {
        "status": status,
        "success": False,
        "error": {"code": code, "status": status, "message": message},
    }
    if field is not None:
        body["error"]["field"] = field
    for key, value in extra.items():
        body["error"][key] = value
    return body


SHARED_CATEGORIES = ["SIGNAGE", "SESSION", "TICKETS", "HOSPITALITY", "DIGITAL"]
ITEM_KIND_VALUES = [
    "FUNCTION_SPACE",
    "SIGNAGE_FACE",
    "HOSPITALITY_SPACE",
    "DIGITAL_SCREEN",
    "SERVICE_AREA",
]
BOOKING_STATUS_VALUES = ["PENDING", "CONFIRMED", "CANCELLED"]
AVAILABILITY_VALUES = ["ACTIVE", "OUT_OF_SERVICE"]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants only: links, copies and committed history."""
    after_items = after.get("venue_items") or {}
    before_bookings = before.get("bookings") or {}
    after_bookings = after.get("bookings") or {}
    after_cal = after.get("calendar_entries") or {}

    for item_key, item in after_items.items():
        if item.get("item_key") != item_key:
            raise ValueError(
                f"venue_items['{item_key}'].item_key would be "
                f"'{item.get('item_key')}'; it must equal its own key '{item_key}'."
            )
        if item.get("site_key") != (after.get("site") or {}).get("site_key"):
            raise ValueError(
                f"venue_items['{item_key}'].site_key would be "
                f"'{item.get('site_key')}'; it must equal the site_key "
                f"'{(after.get('site') or {}).get('site_key')}'."
            )

    for cal_key, entry in after_cal.items():
        if entry.get("calendar_key") != cal_key:
            raise ValueError(
                f"calendar_entries['{cal_key}'].calendar_key would be "
                f"'{entry.get('calendar_key')}'; it must equal its own key '{cal_key}'."
            )
        item_key = entry.get("item_key")
        if item_key is not None and item_key not in after_items:
            raise ValueError(
                f"calendar_entries['{cal_key}'].item_key would be '{item_key}'; "
                "that item_key does not exist. Supply an existing item_key or null "
                "for a site-wide block."
            )

    for ref, booking in after_bookings.items():
        if booking.get("booking_ref") != ref:
            raise ValueError(
                f"bookings['{ref}'].booking_ref would be "
                f"'{booking.get('booking_ref')}'; it must equal its own key '{ref}'."
            )
        if booking.get("item_key") not in after_items:
            raise ValueError(
                f"bookings['{ref}'].item_key would be '{booking.get('item_key')}'; "
                "supply an existing item_key."
            )
        start, end = _parse_local(booking.get("window_start", "")), _parse_local(
            booking.get("window_end", "")
        )
        if start is None or end is None or end <= start:
            raise ValueError(
                f"bookings['{ref}'] window would be "
                f"{booking.get('window_start')} -> {booking.get('window_end')}; "
                "window_end must be a later America/Boise date-time."
            )
        prev = before_bookings.get(ref)
        if prev is not None:
            for immutable in ("booking_ref", "item_key", "window_start", "window_end", "created_at"):
                if prev.get(immutable) != booking.get(immutable):
                    raise ValueError(
                        f"bookings['{ref}'].{immutable} would change from "
                        f"'{prev.get(immutable)}' to '{booking.get(immutable)}'; "
                        "existing bookings keep it. Release the row and request a new one."
                    )
        for link in ("supersedes_booking_ref", "superseded_by_booking_ref"):
            target = booking.get(link)
            if target is not None and target not in after_bookings:
                raise ValueError(
                    f"bookings['{ref}'].{link} would be '{target}'; supply an "
                    "existing booking_ref or null."
                )

    confirmed = [b for b in after_bookings.values() if b.get("status") == "CONFIRMED"]
    for index, left in enumerate(confirmed):
        for right in confirmed[index + 1 :]:
            if left.get("item_key") != right.get("item_key"):
                continue
            if _overlaps(
                left.get("window_start", ""),
                left.get("window_end", ""),
                right.get("window_start", ""),
                right.get("window_end", ""),
            ):
                left_ref = left.get("booking_ref")
                right_ref = right.get("booking_ref")
                item_key = left.get("item_key")
                raise ValueError(
                    f"bookings['{left_ref}'] and bookings['{right_ref}'] would both be "
                    f"CONFIRMED on {item_key} for overlapping windows; keep one "
                    "CONFIRMED holder and leave the other PENDING or CANCELLED."
                )


DATABASE_SCHEMA = [Site, VenueItem, Booking, SiteCalendarEntry, MainModel]

TOOL_CLASS = SponsorVenue
