"""AlumniGifts - Calderbrook University Advancement Services gift-record system (batch OB-2026-07)."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata may be unavailable in a bare sandbox
    from zoneinfo import ZoneInfo

    _NEW_YORK = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NEW_YORK = timezone(timedelta(hours=-4), "EDT")

DesignationCode = Literal["ANNUAL", "SCHOLARSHIP", "LIBRARY", "ATHLETICS"]
GiftStatus = Literal["POSTED", "PENDING", "CANCELLED"]
ContactFlag = Literal["ANONYMOUS", "DO_NOT_CONTACT"]

AMOUNT_PATTERN = r"^[0-9]+\.[0-9]{2}$"
_DESIGNATIONS = ("ANNUAL", "SCHOLARSHIP", "LIBRARY", "ATHLETICS")
_STATUSES = ("POSTED", "PENDING", "CANCELLED")

_AMOUNT_RE = re.compile(AMOUNT_PATTERN)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_GIFT_ID_RE = re.compile(r"^GF-\d{4}-\d{4}-(\d{4})$")
_AMENDMENT_ID_RE = re.compile(r"^AMD-(\d{4})$")

DateText = Annotated[str, Field(json_schema_extra={"format": "date"})]
DateTimeText = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# ---------------------------------------------------------------------------
# domain helpers
# ---------------------------------------------------------------------------
def _strict_date(value: object) -> Optional[date]:
    """Parse a calendar date only when it round-trips as exactly YYYY-MM-DD."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_instant(value: object) -> Optional[datetime]:
    """Parse an offset-bearing ISO-8601 date-time; naive or malformed text is refused."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _new_york_date(instant: datetime) -> date:
    return instant.astimezone(_NEW_YORK).date()


def _cents(amount: str) -> int:
    """Exact minor units from a two-decimal USD string (never binary floating point)."""
    return int(Decimal(amount) * 100)


def _money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def _amount_is_valid(amount: object) -> bool:
    if not isinstance(amount, str) or not _AMOUNT_RE.match(amount):
        return False
    return Decimal(amount) > 0


def _error(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------
class Batch(BaseModel):
    batch_id: str = Field(description="Stable batch identifier, OB-2026-07.")
    name: str = Field(description="Human label, FY27 Opening Gift Batch.")
    post_date_start: str = Field(description="First inclusive gift post date, 2026-07-01.")
    post_date_end: str = Field(description="Last inclusive gift post date, 2026-07-15.")
    timezone: str = Field(description="America/New_York, the zone every post date is read in.")
    currency: str = Field(description="USD, the currency of every amount in the batch.")
    acknowledgement_run_ref: str = Field(description="ACK-2026-07-OB, the run this batch feeds.")
    acknowledgement_due: str = Field(description="2026-07-24, the acknowledgement run due date.")
    row_count: int = Field(ge=0, description="Import lines in the batch, duplicate lines included.")


class Donor(BaseModel):
    donor_id: str = Field(description="Stable constituent id such as D-20851.")
    display_name: str = Field(description="Stored display name; not unique across constituents.")
    first_name: str
    middle_name: str
    last_name: str
    class_year: int = Field(ge=1800, le=2100, description="Four-digit Calderbrook class year.")
    email_address: str = Field(description="The single authoritative acknowledgement address.")
    contact_flags: List[ContactFlag] = Field(
        default_factory=list, description="Subset of ANONYMOUS, DO_NOT_CONTACT."
    )

    @field_validator("contact_flags")
    @classmethod
    def _dedupe_flags(cls, value: List[ContactFlag]) -> List[ContactFlag]:
        deduped: List[ContactFlag] = []
        for flag in value:
            if flag not in deduped:
                deduped.append(flag)
        return deduped


class Gift(BaseModel):
    gift_id: str = Field(description="Stable immutable gift id, GF-YYYY-MMDD-NNNN.")
    donor_id: str = Field(description="Owning donor id; immutable.")
    batch_id: str = Field(description="Batch the gift was imported into; immutable.")
    post_date: str = Field(description="Post date, calendar date in America/New_York.")
    amount: str = Field(pattern=AMOUNT_PATTERN, description="USD amount, exactly two decimals.")
    currency: str = Field(default="USD", description="USD.")
    designation_code: DesignationCode
    status: GiftStatus
    replaces_gift_id: Optional[str] = Field(
        default=None, description="Cancelled gift this record replaces, if any."
    )
    creation_reason: Optional[str] = Field(
        default=None, description="Operator reason retained when the record was created by create_gift."
    )


class BatchRow(BaseModel):
    row_id: str = Field(description="Row record key, e.g. OB-2026-07-R08.")
    row_number: int = Field(ge=1, description="1-based stable position in the batch.")
    batch_id: str
    gift_id: str = Field(description="Gift this import line cites; two rows may cite one gift.")
    duplicate_import: bool = Field(
        default=False, description="Derived: an earlier row of the batch already cites this gift id."
    )
    duplicate_of_row: Optional[int] = Field(
        default=None, description="Derived: earliest row_number citing this gift id, null on originals."
    )


class GiftAmendment(BaseModel):
    amendment_id: str = Field(description="Sequential identifier such as AMD-0001.")
    gift_id: str
    effective_date: str = Field(description="Offset-bearing ISO-8601 date-time supplied by the processor.")
    recorded_at: str = Field(description="UTC timestamp of the call, equal to current_time.")
    reason: str
    prior_status: GiftStatus
    new_status: GiftStatus
    prior_amount: str = Field(pattern=AMOUNT_PATTERN)
    new_amount: str = Field(pattern=AMOUNT_PATTERN)


# ---------------------------------------------------------------------------
# opening fixtures (Monday 2026-07-20, 10:00 EDT)
# ---------------------------------------------------------------------------
_DONOR_FIXTURES = [
    ("D-20851", "Rosalind", "T.", "Achebe", "Rosalind T. Achebe '98", 1998,
     "rosalind.achebe@calderbrook.example.edu", []),
    ("D-31172", "Jordan", "A.", "Pike", "Jordan Pike", 2014,
     "jordan.pike@calderbrook.example.edu", []),
    ("D-46318", "J.", "Alex", "Pike", "Jordan Pike", 2016,
     "jalex.pike@calderbrook.example.edu", []),
    ("D-17422", "Marcus", "E.", "Vance", "Marcus E. Vance '09", 2009,
     "marcus.vance@calderbrook.example.edu", []),
    ("D-48573", "Nadia", "S.", "Brooks", "Nadia S. Brooks '03", 2003,
     "nadia.brooks@calderbrook.example.edu", []),
    ("D-55230", "Priya", "N.", "Raghunathan", "Priya N. Raghunathan '05", 2005,
     "priya.raghunathan@calderbrook.example.edu", ["ANONYMOUS"]),
    ("D-61044", "Desmond", "R.", "Whitaker", "Desmond R. Whitaker '11", 2011,
     "desmond.whitaker@calderbrook.example.edu", ["DO_NOT_CONTACT"]),
    ("D-73820", "Lorraine", "F.", "Beckett", "Lorraine F. Beckett '89", 1989,
     "lorraine.beckett@calderbrook.example.edu", ["ANONYMOUS", "DO_NOT_CONTACT"]),
    ("D-90211", "Camille", "O.", "Marchetti", "Camille O. Marchetti '19", 2019,
     "camille.marchetti@calderbrook.example.edu", []),
    ("D-63390", "Angela", "M.", "Cho", "Angela M. Cho '20", 2020,
     "angela.cho@calderbrook.example.edu", []),
    ("D-82130", "Tobias", "J.", "Reyes", "Tobias J. Reyes '17", 2017,
     "tobias.reyes@calderbrook.example.edu", []),
]

_GIFT_FIXTURES = [
    ("GF-2026-0701-0101", "D-61044", "2026-07-01", "1000.00", "ANNUAL", "POSTED"),
    ("GF-2026-0702-0108", "D-31172", "2026-07-02", "250.00", "ANNUAL", "POSTED"),
    ("GF-2026-0704-0110", "D-48573", "2026-07-04", "440.00", "LIBRARY", "POSTED"),
    ("GF-2026-0706-0315", "D-46318", "2026-07-06", "300.00", "ANNUAL", "CANCELLED"),
    ("GF-2026-0707-0117", "D-73820", "2026-07-07", "300.00", "LIBRARY", "POSTED"),
    ("GF-2026-0708-0116", "D-82130", "2026-07-08", "125.00", "ATHLETICS", "CANCELLED"),
    ("GF-2026-0709-0114", "D-20851", "2026-07-09", "500.00", "SCHOLARSHIP", "POSTED"),
    ("GF-2026-0710-0066", "D-17422", "2026-07-10", "1000.00", "SCHOLARSHIP", "POSTED"),
    ("GF-2026-0712-0119", "D-63390", "2026-07-12", "150.00", "LIBRARY", "PENDING"),
    ("GF-2026-0713-0121", "D-31172", "2026-07-13", "860.00", "ATHLETICS", "POSTED"),
    ("GF-2026-0714-0125", "D-55230", "2026-07-14", "2500.00", "SCHOLARSHIP", "POSTED"),
    ("GF-2026-0715-0127", "D-90211", "2026-07-15", "60.00", "ANNUAL", "POSTED"),
]

# Import order: the worksheet sheet OB-2026-07 mirrors these positions row for row.
_ROW_GIFT_ORDER = [
    "GF-2026-0701-0101",
    "GF-2026-0702-0108",
    "GF-2026-0704-0110",
    "GF-2026-0706-0315",
    "GF-2026-0707-0117",
    "GF-2026-0708-0116",
    "GF-2026-0709-0114",
    "GF-2026-0710-0066",
    "GF-2026-0710-0066",  # duplicate import of the 2026-07-10 scholarship gift
    "GF-2026-0712-0119",
    "GF-2026-0713-0121",
    "GF-2026-0714-0125",
    "GF-2026-0715-0127",
]


def _default_batches() -> Dict[str, Batch]:
    batch = Batch(
        batch_id="OB-2026-07",
        name="FY27 Opening Gift Batch",
        post_date_start="2026-07-01",
        post_date_end="2026-07-15",
        timezone="America/New_York",
        currency="USD",
        acknowledgement_run_ref="ACK-2026-07-OB",
        acknowledgement_due="2026-07-24",
        row_count=len(_ROW_GIFT_ORDER),
    )
    return {batch.batch_id: batch}


def _default_donors() -> Dict[str, Donor]:
    donors = []
    for donor_id, first, middle, last, display, year, email, flags in _DONOR_FIXTURES:
        donors.append(
            Donor(
                donor_id=donor_id,
                display_name=display,
                first_name=first,
                middle_name=middle,
                last_name=last,
                class_year=year,
                email_address=email,
                contact_flags=list(flags),
            )
        )
    return {donor.donor_id: donor for donor in donors}


def _default_gifts() -> Dict[str, Gift]:
    gifts = []
    for gift_id, donor_id, post_date, amount, designation, status in _GIFT_FIXTURES:
        gifts.append(
            Gift(
                gift_id=gift_id,
                donor_id=donor_id,
                batch_id="OB-2026-07",
                post_date=post_date,
                amount=amount,
                designation_code=designation,
                status=status,
            )
        )
    return {gift.gift_id: gift for gift in gifts}


def _default_batch_rows() -> Dict[str, BatchRow]:
    rows: List[BatchRow] = []
    first_rows: Dict[str, int] = {}
    for index, gift_id in enumerate(_ROW_GIFT_ORDER, start=1):
        duplicate_of = first_rows.get(gift_id)
        rows.append(
            BatchRow(
                row_id=f"OB-2026-07-R{index:02d}",
                row_number=index,
                batch_id="OB-2026-07",
                gift_id=gift_id,
                duplicate_import=duplicate_of is not None,
                duplicate_of_row=duplicate_of,
            )
        )
        if duplicate_of is None:
            first_rows[gift_id] = index
    return {row.row_id: row for row in rows}


AUTHORING_POLICY = {
    "seed": ["/batches", "/donors", "/gifts", "/batch_rows", "/amendments"],
    "advance": [],
    "protected": [
        "/batches/*/batch_id",
        "/donors/*/donor_id",
        "/gifts/*/gift_id",
        "/batch_rows/*/row_id",
        "/amendments/*/amendment_id",
        "/amendments/*/gift_id",
    ],
    "collections": {
        "/batches": {"key": "batch_id"},
        "/gifts": {
            "key": "gift_id",
            "counter": "/gift_seq",
            "counter_pattern": r"^GF-\d{4}-\d{4}-(\d{4})$",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/batch_rows": {"key": "row_id"},
        "/donors": {"key": "donor_id"},
        "/amendments": {"key": "amendment_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Keep fixture authoring inside the batch's links, closed sets and committed history."""
    donors = after.get("donors") or {}
    batches = after.get("batches") or {}
    gifts = after.get("gifts") or {}
    rows = after.get("batch_rows") or {}
    amendments = after.get("amendments") or {}

    for gift_id, gift in gifts.items():
        if gift.get("gift_id") != gift_id:
            raise ValueError(f"gift {gift_id}: gift_id must equal the record key {gift_id}.")
        if gift.get("donor_id") not in donors:
            raise ValueError(
                f"gift {gift_id}: donor_id {gift.get('donor_id')!r} must be an existing donor such as D-20851."
            )
        batch = batches.get(gift.get("batch_id"))
        if batch is None:
            raise ValueError(
                f"gift {gift_id}: batch_id {gift.get('batch_id')!r} must be an existing batch such as OB-2026-07."
            )
        posted = _strict_date(gift.get("post_date"))
        start = _strict_date(batch.get("post_date_start"))
        end = _strict_date(batch.get("post_date_end"))
        if posted is None or start is None or end is None or not (start <= posted <= end):
            raise ValueError(
                f"gift {gift_id}: post_date must be a YYYY-MM-DD date between "
                f"{batch.get('post_date_start')} and {batch.get('post_date_end')} inclusive."
            )
        amount = gift.get("amount")
        if not _amount_is_valid(amount):
            raise ValueError(
                f'gift {gift_id}: amount must be a positive two-decimal USD string such as "500.00", got {amount!r}.'
            )

    for row_id, row in rows.items():
        if row.get("row_id") != row_id:
            raise ValueError(f"batch row {row_id}: row_id must equal the record key {row_id}.")
        if row.get("gift_id") not in gifts:
            raise ValueError(f"batch row {row_id}: gift_id {row.get('gift_id')!r} must be an existing gift.")
        if row.get("batch_id") not in batches:
            raise ValueError(f"batch row {row_id}: batch_id {row.get('batch_id')!r} must be an existing batch.")

    ordered = sorted(
        rows.values(),
        key=lambda r: (str(r.get("batch_id")), int(r.get("row_number") or 0), str(r.get("row_id"))),
    )
    seen_numbers = set()
    first_rows: Dict[tuple, int] = {}
    for row in ordered:
        number = int(row.get("row_number") or 0)
        number_key = (row.get("batch_id"), number)
        if number < 1 or number_key in seen_numbers:
            raise ValueError(
                f"batch row {row.get('row_id')}: row_number {number} must be positive and unique within "
                f"{row.get('batch_id')}; use the next free number."
            )
        seen_numbers.add(number_key)
        gift_key = (row.get("batch_id"), row.get("gift_id"))
        duplicate_of = first_rows.get(gift_key)
        expected_flag = duplicate_of is not None
        expected_of = duplicate_of if expected_flag else None
        stored_flag = bool(row.get("duplicate_import"))
        stored_of = row.get("duplicate_of_row") if expected_flag else None
        if stored_flag != expected_flag or stored_of != expected_of:
            raise ValueError(
                f"batch row {row.get('row_id')}: duplicate flags must read duplicate_import={expected_flag} and "
                f"duplicate_of_row={expected_of} for gift {row.get('gift_id')}."
            )
        if duplicate_of is None:
            first_rows[gift_key] = number

    for amendment_id, amendment in amendments.items():
        if amendment.get("amendment_id") != amendment_id:
            raise ValueError(f"amendment {amendment_id}: amendment_id must equal the record key {amendment_id}.")
        if amendment.get("gift_id") not in gifts:
            raise ValueError(
                f"amendment {amendment_id}: gift_id {amendment.get('gift_id')!r} must be an existing gift."
            )

    for batch_id, batch in batches.items():
        count = sum(1 for row in rows.values() if row.get("batch_id") == batch_id)
        if batch.get("row_count") != count:
            raise ValueError(
                f"batch {batch_id}: row_count must be {count}, matching its import lines, but reads "
                f"{batch.get('row_count')!r}."
            )

    if mode == "seed":
        for gift_id, old in (before.get("gifts") or {}).items():
            new = gifts.get(gift_id)
            if new is None:
                raise ValueError(f"gift {gift_id} is committed history and cannot be removed.")
            for field in ("donor_id", "batch_id", "post_date"):
                if new.get(field) != old.get(field):
                    raise ValueError(f"gift {gift_id}.{field} is immutable; keep {old.get(field)!r}.")
        for row_id, old in (before.get("batch_rows") or {}).items():
            new = rows.get(row_id)
            if new is None:
                raise ValueError(f"batch row {row_id} is committed history and cannot be removed.")
            for field in ("row_number", "batch_id", "gift_id"):
                if new.get(field) != old.get(field):
                    raise ValueError(f"batch row {row_id}.{field} is immutable; keep {old.get(field)!r}.")
        for amendment_id, old in (before.get("amendments") or {}).items():
            if amendments.get(amendment_id) != old:
                raise ValueError(
                    f"amendment {amendment_id} is append-only; existing entries cannot be edited or removed."
                )


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------
class AlumniGiftsState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="ISO-8601 instant the environment reads as now; Monday 2026-07-20 10:00 EDT.",
    )
    gift_seq: int = Field(default=315, ge=0, description="Highest gift-id sequence number issued so far.")
    batches: Dict[str, Batch] = Field(default_factory=_default_batches)
    donors: Dict[str, Donor] = Field(default_factory=_default_donors)
    gifts: Dict[str, Gift] = Field(default_factory=_default_gifts)
    batch_rows: Dict[str, BatchRow] = Field(default_factory=_default_batch_rows)
    amendments: Dict[str, GiftAmendment] = Field(default_factory=dict)


DATABASE_SCHEMA = [Batch, Donor, Gift, BatchRow, GiftAmendment, AlumniGiftsState]


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class AlumniGifts:
    """Calderbrook University Advancement Services gift-record system for batch OB-2026-07."""

    def __init__(self, config: dict):
        self.config = AlumniGiftsState(**config)

    # -- private helpers ---------------------------------------------------
    def _batch_rows(self, batch_id: str) -> List[BatchRow]:
        return sorted(
            (row for row in self.config.batch_rows.values() if row.batch_id == batch_id),
            key=lambda row: row.row_number,
        )

    def _row_views(self, batch_id: str) -> List[dict]:
        """Gift facts for every import line of the batch, with duplicate flags derived from row order."""
        first_rows: Dict[str, int] = {}
        views: List[dict] = []
        for row in self._batch_rows(batch_id):
            duplicate_of = first_rows.get(row.gift_id)
            if row.gift_id not in first_rows:
                first_rows[row.gift_id] = row.row_number
            gift = self.config.gifts.get(row.gift_id)
            if gift is None:
                continue
            views.append(
                {
                    "row_number": row.row_number,
                    "batch_id": row.batch_id,
                    "gift_id": row.gift_id,
                    "donor_id": gift.donor_id,
                    "post_date": gift.post_date,
                    "amount": gift.amount,
                    "currency": gift.currency,
                    "designation_code": gift.designation_code,
                    "status": gift.status,
                    "duplicate_import": duplicate_of is not None,
                    "duplicate_of_row": duplicate_of,
                }
            )
        return views

    @staticmethod
    def _donor_view(donor: Donor) -> dict:
        return {
            "donor_id": donor.donor_id,
            "display_name": donor.display_name,
            "first_name": donor.first_name,
            "middle_name": donor.middle_name,
            "last_name": donor.last_name,
            "class_year": donor.class_year,
            "email_address": donor.email_address,
            "contact_flags": list(donor.contact_flags),
            "contactable": len(donor.contact_flags) == 0,
        }

    @staticmethod
    def _amendment_view(amendment: GiftAmendment) -> dict:
        return {
            "amendment_id": amendment.amendment_id,
            "effective_date": amendment.effective_date,
            "recorded_at": amendment.recorded_at,
            "reason": amendment.reason,
            "prior_status": amendment.prior_status,
            "new_status": amendment.new_status,
            "prior_amount": amendment.prior_amount,
            "new_amount": amendment.new_amount,
        }

    def _amendments_for(self, gift_id: str) -> List[GiftAmendment]:
        return [item for item in self.config.amendments.values() if item.gift_id == gift_id]

    def _summary_metrics(self, batch_id: str) -> dict:
        rows = self._batch_rows(batch_id)
        first_rows: Dict[str, int] = {}
        duplicate_rows = 0
        distinct: List[str] = []
        for row in rows:
            if row.gift_id in first_rows:
                duplicate_rows += 1
            else:
                first_rows[row.gift_id] = row.row_number
                distinct.append(row.gift_id)
        posted_count = 0
        posted_cents = 0
        pending_count = 0
        cancelled_count = 0
        suppressed_cents = 0
        suppressed_donors: List[str] = []
        for gift_id in distinct:
            gift = self.config.gifts.get(gift_id)
            if gift is None:
                continue
            if gift.status == "POSTED":
                posted_count += 1
                cents = _cents(gift.amount)
                posted_cents += cents
                donor = self.config.donors.get(gift.donor_id)
                if donor is not None and donor.contact_flags:
                    suppressed_cents += cents
                    if donor.donor_id not in suppressed_donors:
                        suppressed_donors.append(donor.donor_id)
            elif gift.status == "PENDING":
                pending_count += 1
            else:
                cancelled_count += 1
        batch = self.config.batches[batch_id]
        return {
            "batch_id": batch_id,
            "post_date_start": batch.post_date_start,
            "post_date_end": batch.post_date_end,
            "currency": batch.currency,
            "row_count": len(rows),
            "duplicate_row_count": duplicate_rows,
            "distinct_gift_count": len(distinct),
            "posted_gift_count": posted_count,
            "posted_total": _money(posted_cents),
            "pending_gift_count": pending_count,
            "cancelled_gift_count": cancelled_count,
            "suppressed_donor_count": len(suppressed_donors),
            "suppressed_posted_total": _money(suppressed_cents),
        }

    def _allocate_gift_id(self, batch_id: str, post_date: str) -> str:
        """Next GF-YYYY-MMDD-NNNN id: the compact post date plus one above the highest issued number."""
        parsed = _strict_date(post_date)
        if parsed is None:
            raise ValueError(f"post_date {post_date!r} must be a YYYY-MM-DD calendar date.")
        stamp = f"{parsed.year:04d}-{parsed.month:02d}{parsed.day:02d}"
        highest = self.config.gift_seq
        for existing in self.config.gifts:
            match = _GIFT_ID_RE.match(existing)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while True:
            gift_id = f"GF-{stamp}-{candidate:04d}"
            if gift_id not in self.config.gifts:
                self.config.gift_seq = candidate
                return gift_id
            candidate += 1

    def _next_row(self, batch_id: str) -> BatchRow:
        """Reserve the next free import line of the batch."""
        numbers = [row.row_number for row in self._batch_rows(batch_id)]
        number = (max(numbers) + 1) if numbers else 1
        while f"{batch_id}-R{number:02d}" in self.config.batch_rows:
            number += 1
        return BatchRow(
            row_id=f"{batch_id}-R{number:02d}",
            row_number=number,
            batch_id=batch_id,
            gift_id="",
            duplicate_import=False,
            duplicate_of_row=None,
        )

    def _allocate_amendment_id(self) -> str:
        highest = 0
        for existing in self.config.amendments:
            match = _AMENDMENT_ID_RE.match(existing)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while True:
            amendment_id = f"AMD-{candidate:04d}"
            if amendment_id not in self.config.amendments:
                return amendment_id
            candidate += 1

    def _registered_rows(self, batch_id: str) -> Dict[str, int]:
        first_rows: Dict[str, int] = {}
        for row in self._batch_rows(batch_id):
            if row.gift_id not in first_rows:
                first_rows[row.gift_id] = row.row_number
        return first_rows

    # -- public tools ------------------------------------------------------
    @tool
    def read_batch(self, batch_id: str) -> dict:
        """Read one batch's scope: inclusive gift post-date window, time zone, currency, run reference.

        Args:
            batch_id: Batch identifier; the FY27 opening batch is OB-2026-07.

        Returns:
            The batch record with row_count, or an error object with code batch_not_found when no such
            batch exists (an unknown batch never reads back as an empty one).
        """
        if not isinstance(batch_id, str) or not batch_id.strip():
            return _error("batch_not_found", "batch_id must be a batch identifier such as OB-2026-07.", "batch_id")
        batch = self.config.batches.get(batch_id)
        if batch is None:
            return _error("batch_not_found", f"No batch with id {batch_id}.", "batch_id")
        return {
            "batch_id": batch.batch_id,
            "name": batch.name,
            "post_date_start": batch.post_date_start,
            "post_date_end": batch.post_date_end,
            "timezone": batch.timezone,
            "currency": batch.currency,
            "acknowledgement_run_ref": batch.acknowledgement_run_ref,
            "acknowledgement_due": batch.acknowledgement_due,
            "row_count": len(self._batch_rows(batch.batch_id)),
        }

    @tool
    def list_batch_rows(
        self,
        batch_id: str,
        donor_id: Optional[str] = None,
        status: Optional[GiftStatus] = None,
        designation_code: Optional[DesignationCode] = None,
        date_from: Optional[DateText] = None,
        date_to: Optional[DateText] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the batch's import lines in row order with gift facts and duplicate-import flags.

        Args:
            batch_id: Batch to read, OB-2026-07.
            donor_id: Optional donor filter, e.g. D-31172, to see that donor's distinct gift IDs.
            status: Optional exact status filter: POSTED, PENDING or CANCELLED.
            designation_code: Optional exact filter: ANNUAL, SCHOLARSHIP, LIBRARY or ATHLETICS.
            date_from: Optional inclusive lower bound on post_date, YYYY-MM-DD in America/New_York.
            date_to: Optional inclusive upper bound on post_date, YYYY-MM-DD in America/New_York.
            limit: Maximum rows returned, 1-200; defaults to 50.
            offset: Number of matching rows to skip; defaults to 0.

        Returns:
            rows with row_number, gift_id, donor_id, post_date, amount, designation_code, status,
            duplicate_import and duplicate_of_row, plus total before paging, limit and offset; an empty rows
            list with total 0 when nothing matches.
        """
        if not isinstance(batch_id, str) or batch_id not in self.config.batches:
            return _error("batch_not_found", f"No batch with id {batch_id}.", "batch_id")
        if donor_id is not None and not isinstance(donor_id, str):
            return _error("invalid_donor_id", "donor_id must be a donor identifier such as D-31172.", "donor_id")
        if status is not None and (not isinstance(status, str) or status not in _STATUSES):
            return _error(
                "invalid_status",
                "status must be one of POSTED, PENDING, CANCELLED.",
                "status",
            )
        if designation_code is not None and (
            not isinstance(designation_code, str) or designation_code not in _DESIGNATIONS
        ):
            return _error(
                "invalid_designation_code",
                "designation_code must be ANNUAL, SCHOLARSHIP, LIBRARY or ATHLETICS.",
                "designation_code",
            )
        parsed_from = None
        if date_from is not None:
            parsed_from = _strict_date(date_from)
            if parsed_from is None:
                return _error(
                    "invalid_date_range", "date_from must be a calendar date written YYYY-MM-DD.", "date_from"
                )
        parsed_to = None
        if date_to is not None:
            parsed_to = _strict_date(date_to)
            if parsed_to is None:
                return _error(
                    "invalid_date_range", "date_to must be a calendar date written YYYY-MM-DD.", "date_to"
                )
        if parsed_from is not None and parsed_to is not None and parsed_from > parsed_to:
            return _error(
                "invalid_date_range", "date_from must not be later than date_to.", "date_from"
            )
        if limit is None:
            limit = 50
        if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= 200):
            return _error("invalid_paging", "limit must be an integer between 1 and 200.", "limit")
        if offset is None:
            offset = 0
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("invalid_paging", "offset must be an integer of 0 or greater.", "offset")

        matched = []
        for view in self._row_views(batch_id):
            if donor_id is not None and view["donor_id"] != donor_id:
                continue
            if status is not None and view["status"] != status:
                continue
            if designation_code is not None and view["designation_code"] != designation_code:
                continue
            posted = _strict_date(view["post_date"])
            if parsed_from is not None and (posted is None or posted < parsed_from):
                continue
            if parsed_to is not None and (posted is None or posted > parsed_to):
                continue
            matched.append(view)

        return {
            "rows": matched[offset : offset + limit],
            "total": len(matched),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def read_gift(self, gift_id: str) -> dict:
        """Read one gift with every batch row citing it and its amendment trail.

        Args:
            gift_id: Stable gift identifier from a list_batch_rows row, e.g. GF-2026-0710-0066.

        Returns:
            The gift's stored facts (gift_id, donor_id, batch_id, post_date, amount, currency,
            designation_code, status, replaces_gift_id, creation_reason), its batch_rows with derived
            duplicate flags, and its amendments oldest first; gift_not_found for an unknown id.
        """
        if not isinstance(gift_id, str) or not gift_id.strip():
            return _error("gift_not_found", "gift_id must be a gift identifier such as GF-2026-0709-0114.", "gift_id")
        gift = self.config.gifts.get(gift_id)
        if gift is None:
            return _error("gift_not_found", f"No gift with id {gift_id}.", "gift_id")
        rows = [
            view for view in self._row_views(gift.batch_id) if view["gift_id"] == gift.gift_id
        ]
        return {
            "gift_id": gift.gift_id,
            "donor_id": gift.donor_id,
            "batch_id": gift.batch_id,
            "post_date": gift.post_date,
            "amount": gift.amount,
            "currency": gift.currency,
            "designation_code": gift.designation_code,
            "status": gift.status,
            "replaces_gift_id": gift.replaces_gift_id,
            "creation_reason": gift.creation_reason,
            "batch_rows": [
                {
                    "row_number": row["row_number"],
                    "duplicate_import": row["duplicate_import"],
                    "duplicate_of_row": row["duplicate_of_row"],
                }
                for row in rows
            ],
            "amendments": [self._amendment_view(item) for item in self._amendments_for(gift.gift_id)],
        }

    @tool
    def search_donors(self, name_fragment: str, limit: int = 25) -> dict:
        """Find constituent records by name fragment to disambiguate donors who share a display name.

        Args:
            name_fragment: Any part of a donor name, e.g. "Pike"; matched case-insensitively against the
                first, middle and last names and the display name. Blank input is refused.
            limit: Maximum candidates returned, 1-100; defaults to 25.

        Returns:
            donors (donor_id, display_name, name parts, class_year, email_address, contact_flags),
            ordered by donor_id, and total matches before the limit; an empty list with total 0 when
            nothing matches. Names are never identifiers; key gifts on donor_id.
        """
        if not isinstance(name_fragment, str) or not name_fragment.strip():
            return _error(
                "invalid_name_fragment",
                "name_fragment must contain at least one non-whitespace character.",
                "name_fragment",
            )
        if limit is None:
            limit = 25
        if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= 100):
            return _error("invalid_paging", "limit must be an integer between 1 and 100.", "limit")
        needle = name_fragment.strip().casefold()
        matched = []
        for donor_id in sorted(self.config.donors):
            donor = self.config.donors[donor_id]
            haystack = [donor.first_name, donor.middle_name, donor.last_name, donor.display_name]
            if any(needle in (part or "").casefold() for part in haystack):
                matched.append(self._donor_view(donor))
        return {"donors": matched[:limit], "total": len(matched)}

    @tool
    def read_donor(self, donor_id: str) -> dict:
        """Read one constituent's authoritative name, class year, email address and contact flags.

        Args:
            donor_id: Donor identifier from a batch row or search_donors, e.g. D-20851.

        Returns:
            donor_id, display_name (not unique), name parts, class_year, the single authoritative
            email_address, contact_flags and the derived contactable flag; donor_not_found for an
            unknown id. This record is never written by any tool here.
        """
        if not isinstance(donor_id, str) or not donor_id.strip():
            return _error("donor_not_found", "donor_id must be a donor identifier such as D-20851.", "donor_id")
        donor = self.config.donors.get(donor_id)
        if donor is None:
            return _error("donor_not_found", f"No donor with id {donor_id}.", "donor_id")
        return self._donor_view(donor)

    @tool
    def get_batch_summary(self, batch_id: str) -> dict:
        """Recompute dedupe-aware batch aggregates so eligible totals can be verified independently.

        Args:
            batch_id: Batch to summarize, OB-2026-07, from read_batch.

        Returns:
            row_count, duplicate_row_count, distinct_gift_count, posted_gift_count and posted_total counted
            once per distinct POSTED gift, pending_gift_count, cancelled_gift_count, suppressed_donor_count
            and suppressed_posted_total; batch_not_found for an unknown id.
        """
        if not isinstance(batch_id, str) or batch_id not in self.config.batches:
            return _error("batch_not_found", f"No batch with id {batch_id}.", "batch_id")
        return self._summary_metrics(batch_id)

    @tool
    def amend_gift(
        self,
        gift_id: str,
        effective_date: DateTimeText,
        reason: str,
        status: Optional[GiftStatus] = None,
        amount: Optional[str] = None,
    ) -> dict:
        """Cancel or correct a posted gift, keeping its gift id, batch row and a readable trail.

        Args:
            gift_id: Gift to amend, from a list_batch_rows row or read_gift; immutable across the change.
            effective_date: Offset-bearing ISO-8601 date-time, e.g. 2026-07-21T11:00:00-04:00; its
                America/New_York date must be on or after the gift's post_date and its instant must not be
                later than the current time.
            reason: Non-empty operator explanation, retained in the trail.
            status: New status, POSTED, PENDING or CANCELLED; supply it and/or amount.
            amount: Corrected USD amount as a positive two-decimal string such as "750.00".

        Returns:
            The gift id, batch id, donor id, batch_row_numbers, previous and new status and amount,
            effective_date, reason, amendment_id and recorded_at. Refusals: gift_not_found, amendment_empty,
            invalid_status, invalid_amount, invalid_effective_date, missing_reason, gift_cancelled.
        """
        if not isinstance(gift_id, str) or not gift_id.strip():
            return _error("gift_not_found", "gift_id must be a gift identifier such as GF-2026-0709-0114.", "gift_id")
        gift = self.config.gifts.get(gift_id)
        if gift is None:
            return _error("gift_not_found", f"No gift with id {gift_id}.", "gift_id")
        if status is None and amount is None:
            return _error(
                "amendment_empty",
                "Supply status and/or amount; at least one change is required.",
                "status",
            )
        if status is not None and (not isinstance(status, str) or status not in _STATUSES):
            return _error("invalid_status", "status must be one of POSTED, PENDING, CANCELLED.", "status")
        if amount is not None and not _amount_is_valid(amount):
            return _error(
                "invalid_amount",
                'amount must be a positive two-decimal USD string such as "750.00".',
                "amount",
            )
        if gift.status == "CANCELLED":
            return _error(
                "gift_cancelled",
                f"{gift.gift_id} is CANCELLED and cannot be amended; record a replacement gift with create_gift.",
                "status",
            )
        parsed_effective = _parse_instant(effective_date)
        if parsed_effective is None:
            return _error(
                "invalid_effective_date",
                "effective_date must be an ISO-8601 date-time with a UTC offset, e.g. 2026-07-21T11:00:00-04:00.",
                "effective_date",
            )
        posted = _strict_date(gift.post_date)
        if posted is None or _new_york_date(parsed_effective) < posted:
            return _error(
                "invalid_effective_date",
                f"effective_date's America/New_York date must be on or after the gift post date {gift.post_date}.",
                "effective_date",
            )
        now = _parse_instant(self.config.current_time)
        if now is not None and parsed_effective > now:
            return _error(
                "invalid_effective_date",
                f"effective_date must not be later than the current time {self.config.current_time}.",
                "effective_date",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _error("missing_reason", "reason must explain the amendment in non-blank text.", "reason")

        prior_status = gift.status
        prior_amount = gift.amount
        new_status = status if status is not None else prior_status
        new_amount = amount if amount is not None else prior_amount
        amendment = GiftAmendment(
            amendment_id=self._allocate_amendment_id(),
            gift_id=gift.gift_id,
            effective_date=effective_date,
            recorded_at=self.config.current_time,
            reason=reason,
            prior_status=prior_status,
            new_status=new_status,
            prior_amount=prior_amount,
            new_amount=new_amount,
        )
        updated = Gift(
            **gift.model_dump(exclude={"status", "amount"}), status=new_status, amount=new_amount
        )
        row_numbers = [row.row_number for row in self._batch_rows(gift.batch_id) if row.gift_id == gift.gift_id]

        self.config.gifts[gift.gift_id] = updated
        self.config.amendments[amendment.amendment_id] = amendment
        return {
            "gift_id": updated.gift_id,
            "batch_id": updated.batch_id,
            "donor_id": updated.donor_id,
            "batch_row_numbers": row_numbers,
            "previous_status": prior_status,
            "previous_amount": prior_amount,
            "status": updated.status,
            "amount": updated.amount,
            "effective_date": effective_date,
            "reason": reason,
            "amendment_id": amendment.amendment_id,
            "recorded_at": amendment.recorded_at,
        }

    @tool
    def create_gift(
        self,
        batch_id: str,
        donor_id: str,
        amount: str,
        designation_code: DesignationCode,
        post_date: DateText,
        status: Literal["POSTED", "PENDING"],
        reason: str,
        replaces_gift_id: Optional[str] = None,
    ) -> dict:
        """Record a new gift in the batch, optionally replacing one cancelled gift with a fresh gift id.

        Args:
            batch_id: Batch the gift joins, OB-2026-07, from read_batch.
            donor_id: Existing donor that owns the new gift, from a batch row, search_donors or read_donor.
            amount: USD amount as a positive two-decimal string such as "300.00".
            designation_code: ANNUAL, SCHOLARSHIP, LIBRARY or ATHLETICS.
            post_date: Gift post date, YYYY-MM-DD inside the batch window 2026-07-01 to 2026-07-15.
            status: POSTED or PENDING; a gift is only ever CANCELLED by amending it later.
            reason: Why the gift is being recorded, e.g. "Replacement for GF-2026-0706-0315".
            replaces_gift_id: Optional cancelled gift this record supersedes; must exist, belong to the
                same donor, still be CANCELLED and not already have a replacement.

        Returns:
            The created gift with its gift_id, donor, post date, amount, designation, status and
            replaces_gift_id, its row_number with duplicate_import false, and an empty amendments list;
            read_gift, list_batch_rows and get_batch_summary read it back.
        """
        if not isinstance(batch_id, str) or batch_id not in self.config.batches:
            return _error("batch_not_found", f"No batch with id {batch_id}.", "batch_id")
        batch = self.config.batches[batch_id]
        if not isinstance(donor_id, str) or donor_id not in self.config.donors:
            return _error("donor_not_found", f"No donor with id {donor_id}.", "donor_id")
        parsed_post = _strict_date(post_date)
        window_start = _strict_date(batch.post_date_start)
        window_end = _strict_date(batch.post_date_end)
        if parsed_post is None or window_start is None or window_end is None or not (
            window_start <= parsed_post <= window_end
        ):
            return _error(
                "invalid_post_date",
                f"post_date must be a YYYY-MM-DD calendar date between {batch.post_date_start} and "
                f"{batch.post_date_end} inclusive, America/New_York.",
                "post_date",
            )
        if not _amount_is_valid(amount):
            return _error(
                "invalid_amount",
                'amount must be a positive two-decimal USD string such as "300.00".',
                "amount",
            )
        if not isinstance(designation_code, str) or designation_code not in _DESIGNATIONS:
            return _error(
                "invalid_designation_code",
                "designation_code must be ANNUAL, SCHOLARSHIP, LIBRARY or ATHLETICS.",
                "designation_code",
            )
        if not isinstance(status, str) or status not in ("POSTED", "PENDING"):
            return _error(
                "invalid_status",
                "status must be POSTED or PENDING; record a cancellation with amend_gift.",
                "status",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _error("missing_reason", "reason must explain the new record in non-blank text.", "reason")
        if replaces_gift_id is not None:
            if not isinstance(replaces_gift_id, str) or replaces_gift_id not in self.config.gifts:
                return _error(
                    "replacement_not_found", f"No gift with id {replaces_gift_id}.", "replaces_gift_id"
                )
            replaced = self.config.gifts[replaces_gift_id]
            if replaced.donor_id != donor_id:
                return _error(
                    "replacement_donor_mismatch",
                    f"{replaced.gift_id} belongs to {replaced.donor_id}, not {donor_id}.",
                    "replaces_gift_id",
                )
            if replaced.status != "CANCELLED":
                return _error(
                    "replacement_not_cancelled",
                    f"{replaced.gift_id} is {replaced.status}; only a CANCELLED gift can be replaced.",
                    "replaces_gift_id",
                )
            for other in self.config.gifts.values():
                if other.replaces_gift_id == replaced.gift_id:
                    return _error(
                        "already_replaced",
                        f"{replaced.gift_id} is already replaced by {other.gift_id}.",
                        "replaces_gift_id",
                    )

        gift_id = self._allocate_gift_id(batch_id, post_date)
        gift = Gift(
            gift_id=gift_id,
            donor_id=donor_id,
            batch_id=batch_id,
            post_date=post_date,
            amount=amount,
            currency=batch.currency,
            designation_code=designation_code,
            status=status,
            replaces_gift_id=replaces_gift_id,
            creation_reason=reason,
        )
        row = self._next_row(batch_id).model_copy(
            update={"gift_id": gift.gift_id, "duplicate_import": False, "duplicate_of_row": None}
        )

        self.config.gifts[gift.gift_id] = gift
        self.config.batch_rows[row.row_id] = row
        self.config.batches[batch_id].row_count = len(self._batch_rows(batch_id))
        return {
            "gift_id": gift.gift_id,
            "donor_id": gift.donor_id,
            "batch_id": gift.batch_id,
            "post_date": gift.post_date,
            "amount": gift.amount,
            "currency": gift.currency,
            "designation_code": gift.designation_code,
            "status": gift.status,
            "replaces_gift_id": gift.replaces_gift_id,
            "row_number": row.row_number,
            "duplicate_import": False,
            "duplicate_of_row": None,
            "amendments": [],
        }


TOOL_CLASS = AlumniGifts
