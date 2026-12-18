"""SponsorTickets - ticket operations allocation ledger for Twin Forks Summit 2026."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

EVENT_REF = "TFS26"
OPENING_TIME = "2026-07-20T14:00:00Z"
SPONSOR_LOCK_AT = "2026-08-21T06:00:00Z"
BENEFIT_CATEGORIES = ["SIGNAGE", "SESSION", "TICKETS", "HOSPITALITY", "DIGITAL"]
STATES = ["ACTIVE", "PENDING", "WITHDRAWN", "CANCELLED", "CONFIRMED"]
REQUEST_KINDS = ["ALLOCATION", "REQUEST"]


# --------------------------------------------------------------------------- time helpers
def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant into an aware UTC datetime."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now(state: "SponsorTicketsState") -> str:
    return _format_instant(_parse_instant(state.current_time))


def _sponsor_locked(state: "SponsorTicketsState") -> bool:
    return _parse_instant(state.current_time) >= _parse_instant(SPONSOR_LOCK_AT)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_blank(value) -> bool:
    return not isinstance(value, str) or not value.strip()


# --------------------------------------------------------------------------- models
class AllocationRow(BaseModel):
    """One sponsor x contract x revision x category ticket allocation row."""

    allocation_ref: str = Field(description="Immutable allocation reference, e.g. TKT-ALLOC-2047-04.")
    event_ref: Literal["TFS26"] = Field(default="TFS26", description="Event identifier; always TFS26.")
    sponsor_key: str = Field(description="Stable sponsor key from SponsorCRM, e.g. SP-2047.")
    sponsor_account_name: str = Field(description="Display label copied at creation; never an identity key.")
    contract_ref: Optional[str] = Field(default=None, description="Contract identifier such as TFS26-041, or null for bare requests.")
    source_revision: Optional[str] = Field(default=None, description="Revision label supplied verbatim on confirm or amend.")
    benefit_category: Literal["SIGNAGE", "SESSION", "TICKETS", "HOSPITALITY", "DIGITAL"] = Field(
        default="TICKETS", description="Shared benefit category code; every row here is TICKETS."
    )
    request_kind: Literal["ALLOCATION", "REQUEST"] = Field(description="ALLOCATION for reconciled rows, REQUEST for raw asks.")
    requested_quantity: Optional[int] = Field(default=None, ge=0, description="Whole tickets originally asked for, or null.")
    quota_total: Optional[int] = Field(default=None, ge=0, description="Whole-ticket quota recorded under source_revision, or null.")
    quantity_issued: int = Field(default=0, ge=0, description="Whole tickets issued from this row so far.")
    status: Literal["ACTIVE", "PENDING", "WITHDRAWN", "CANCELLED", "CONFIRMED"] = Field(
        description="Row state; only CONFIRMED current rows are issuable."
    )
    is_current: bool = Field(default=False, description="True for the effective row of its sponsor/contract chain.")
    supersedes: Optional[str] = Field(default=None, description="allocation_ref this row replaced, or null.")
    superseded_by: Optional[str] = Field(default=None, description="allocation_ref that replaced this row, or null.")
    protected: bool = Field(default=False, description="True for rows this ledger refuses to mutate.")
    state_reason: Optional[str] = Field(default=None, description="Why the row sits in its non-default state.")
    note: Optional[str] = Field(default=None, description="Free operator text stored verbatim.")
    created_at: str = Field(description="Server-assigned UTC ISO-8601 creation instant.")
    updated_at: str = Field(description="Server-assigned UTC ISO-8601 instant of the last accepted mutation.")
    last_change_ref: Optional[str] = Field(default=None, description="change_ref of the most recent history entry, or null.")


class TicketBatch(BaseModel):
    """An issuance record consuming whole tickets from one allocation row."""

    batch_ref: str = Field(description="Immutable batch reference, e.g. TKT-BATCH-2047-01.")
    allocation_ref: str = Field(description="Allocation row whose quota this batch consumed; never re-pointed.")
    quantity: int = Field(ge=1, description="Whole tickets in this batch, at least 1.")
    holder_note: Optional[str] = Field(default=None, description="Free-text holder description stored verbatim.")
    issued_at: str = Field(description="Server-assigned UTC ISO-8601 issue instant.")


class AllocationChange(BaseModel):
    """Append-only per-field audit entry for one accepted mutation."""

    change_ref: str = Field(description="Immutable history reference, e.g. TKT-CHG-000001.")
    allocation_ref: str = Field(description="Allocation row this entry belongs to.")
    at: str = Field(description="Server-assigned UTC ISO-8601 instant of the mutation.")
    operation: Literal["CREATE", "CONFIRM", "AMEND", "ISSUE", "CANCEL"] = Field(description="Mutation family.")
    field: Optional[str] = Field(default=None, description="Name of the changed field, or null for a whole-row CREATE entry.")
    prior_value: Optional[Union[str, int, bool]] = Field(default=None, description="Value before the change.")
    new_value: Optional[Union[str, int, bool]] = Field(default=None, description="Exact stored value after the change.")
    supplied_revision: Optional[str] = Field(default=None, description="Revision label the operator typed, or null.")
    note: Optional[str] = Field(default=None, description="Operator note or reason attached to the mutation, or null.")


class EventContext(BaseModel):
    """Fixed reference facts for Twin Forks Summit 2026."""

    event_ref: Literal["TFS26"] = "TFS26"
    event_name: str = "Twin Forks Summit 2026"
    venue_name: str = "Bellwether Hall"
    venue_city: str = "Boise, Idaho, USA"
    timezone: str = "America/Boise"
    currency: str = "USD"
    event_start_date: str = "2026-09-15"
    event_end_date: str = "2026-09-17"
    load_in_date: str = "2026-09-14"
    sponsor_lock_at: str = "2026-08-21T06:00:00Z"


# --------------------------------------------------------------------------- opening fixtures
def _opening_allocations() -> Dict[str, AllocationRow]:
    rows = [
        AllocationRow(
            allocation_ref="TKT-ALLOC-2047-01",
            sponsor_key="SP-2047",
            sponsor_account_name="Northwind Payments",
            contract_ref="TFS26-041",
            source_revision="TFS26-041-R1",
            request_kind="REQUEST",
            requested_quantity=40,
            status="WITHDRAWN",
            is_current=False,
            state_reason="Earlier Rev 1 ticket ask withdrawn by the sponsor before reconciliation.",
            created_at=OPENING_TIME,
            updated_at=OPENING_TIME,
        ),
        AllocationRow(
            allocation_ref="TKT-ALLOC-2047-02",
            sponsor_key="SP-2047",
            sponsor_account_name="Northwind Payments",
            contract_ref="TFS26-041",
            source_revision="TFS26-041-R2",
            request_kind="REQUEST",
            requested_quantity=60,
            status="PENDING",
            is_current=False,
            state_reason="Stale higher-quantity request under Rev 2; never reconciled to the current revision.",
            created_at=OPENING_TIME,
            updated_at=OPENING_TIME,
        ),
        AllocationRow(
            allocation_ref="TKT-ALLOC-2047-03",
            sponsor_key="SP-2047",
            sponsor_account_name="Northwind Payments",
            contract_ref="TFS26-041",
            request_kind="REQUEST",
            requested_quantity=15,
            status="CANCELLED",
            is_current=False,
            state_reason="Sponsor cancelled the 15-ticket hospitality add-on ask.",
            created_at=OPENING_TIME,
            updated_at=OPENING_TIME,
        ),
        AllocationRow(
            allocation_ref="TKT-ALLOC-2047-04",
            sponsor_key="SP-2047",
            sponsor_account_name="Northwind Payments",
            contract_ref="TFS26-041",
            request_kind="ALLOCATION",
            requested_quantity=30,
            quota_total=30,
            status="ACTIVE",
            is_current=True,
            state_reason="Reconciled allocation awaiting confirmation under the current contract revision.",
            created_at=OPENING_TIME,
            updated_at=OPENING_TIME,
        ),
        AllocationRow(
            allocation_ref="TKT-ALLOC-3091-01",
            sponsor_key="SP-3091",
            sponsor_account_name="Northwind Payment Services",
            contract_ref="TFS26-114",
            source_revision="TFS26-114-R1",
            request_kind="ALLOCATION",
            requested_quantity=30,
            quota_total=30,
            quantity_issued=12,
            status="CONFIRMED",
            is_current=True,
            protected=True,
            state_reason="Protected: confirmed allocation for another sponsor.",
            created_at=OPENING_TIME,
            updated_at=OPENING_TIME,
        ),
        AllocationRow(
            allocation_ref="TKT-ALLOC-3091-02",
            sponsor_key="SP-3091",
            sponsor_account_name="Northwind Payment Services",
            contract_ref="TFS26-114",
            request_kind="REQUEST",
            requested_quantity=10,
            status="PENDING",
            is_current=False,
            state_reason="Decoy sponsor's pending staff ask; no confirmed contract revision.",
            created_at=OPENING_TIME,
            updated_at=OPENING_TIME,
        ),
        AllocationRow(
            allocation_ref="TKT-ALLOC-4120-01",
            sponsor_key="SP-4120",
            sponsor_account_name="Northwind Payments Europe",
            request_kind="REQUEST",
            requested_quantity=25,
            status="CANCELLED",
            is_current=False,
            state_reason="Label-only name collision; this sponsor holds no TFS26 contract.",
            created_at=OPENING_TIME,
            updated_at=OPENING_TIME,
        ),
    ]
    return {row.allocation_ref: row for row in rows}


def _opening_batches() -> Dict[str, TicketBatch]:
    rows = [
        TicketBatch(
            batch_ref="TKT-BATCH-3091-01",
            allocation_ref="TKT-ALLOC-3091-01",
            quantity=12,
            holder_note="Northwind Payment Services staff block",
            issued_at=OPENING_TIME,
        ),
    ]
    return {row.batch_ref: row for row in rows}


class SponsorTicketsState(BaseModel):
    """Complete ticket-allocation ledger state for Twin Forks Summit 2026."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Server clock; the opening instant.")
    event: EventContext = Field(default_factory=EventContext)
    change_seq: int = Field(default=0, ge=0, description="Last issued history sequence number.")
    allocations: Dict[str, AllocationRow] = Field(default_factory=_opening_allocations)
    batches: Dict[str, TicketBatch] = Field(default_factory=_opening_batches)
    changes: Dict[str, AllocationChange] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": ["/allocations", "/batches"],
    "advance": [],
    "protected": [
        "/current_time",
        "/change_seq",
        "/changes",
        "/allocations/*/allocation_ref",
        "/allocations/*/created_at",
        "/allocations/*/event_ref",
        "/allocations/*/sponsor_key",
        "/batches/*/batch_ref",
        "/batches/*/allocation_ref",
        "/batches/*/issued_at",
    ],
    "collections": {
        "/allocations": {"key": "allocation_ref"},
        "/batches": {"key": "batch_ref"},
    },
}


# --------------------------------------------------------------------------- serializing helpers
def _refusal(status: int, code: str, description: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, Union[int, str]] = {
        "status_code": status,
        "error": code,
        "error_description": description,
    }
    if field is not None:
        payload["field"] = field
    return payload


def _alloc_dict(row: AllocationRow) -> dict:
    payload = row.model_dump()
    payload["quantity_remaining"] = None if row.quota_total is None else row.quota_total - row.quantity_issued
    return payload


def _batch_dict(batch: TicketBatch) -> dict:
    return batch.model_dump()


def _batch_summary(batch: TicketBatch) -> dict:
    return {"batch_ref": batch.batch_ref, "quantity": batch.quantity, "issued_at": batch.issued_at}


def _change_dict(change: AllocationChange) -> dict:
    return change.model_dump()


def _batches_for(state: SponsorTicketsState, allocation_ref: str) -> List[TicketBatch]:
    rows = [batch for batch in state.batches.values() if batch.allocation_ref == allocation_ref]
    return sorted(rows, key=lambda batch: (_parse_instant(batch.issued_at), batch.batch_ref))


def _reference_digits(sponsor_key: str) -> str:
    digits = ""
    for char in reversed(sponsor_key):
        if char.isdigit():
            digits = char + digits
        else:
            break
    return digits or "0000"


def _allocate_allocation_ref(state: SponsorTicketsState, sponsor_key: str) -> str:
    prefix = f"TKT-ALLOC-{_reference_digits(sponsor_key)}-"
    sequences = [
        int(ref[len(prefix):])
        for ref in state.allocations
        if ref.startswith(prefix) and ref[len(prefix):].isdigit()
    ]
    candidate = max(sequences, default=0) + 1
    while f"{prefix}{candidate:02d}" in state.allocations:
        candidate += 1
    return f"{prefix}{candidate:02d}"


def _allocate_batch_ref(state: SponsorTicketsState, sponsor_key: str) -> str:
    prefix = f"TKT-BATCH-{_reference_digits(sponsor_key)}-"
    sequences = [
        int(ref[len(prefix):])
        for ref in state.batches
        if ref.startswith(prefix) and ref[len(prefix):].isdigit()
    ]
    candidate = max(sequences, default=0) + 1
    while f"{prefix}{candidate:02d}" in state.batches:
        candidate += 1
    return f"{prefix}{candidate:02d}"


def _append_change(
    state: SponsorTicketsState,
    allocation_ref: str,
    operation: str,
    field: Optional[str],
    prior_value,
    new_value,
    supplied_revision: Optional[str],
    note: Optional[str],
    at: str,
) -> str:
    candidate = state.change_seq + 1
    ref = f"TKT-CHG-{candidate:06d}"
    while ref in state.changes:
        candidate += 1
        ref = f"TKT-CHG-{candidate:06d}"
    state.change_seq = candidate
    state.changes[ref] = AllocationChange(
        change_ref=ref,
        allocation_ref=allocation_ref,
        at=at,
        operation=operation,
        field=field,
        prior_value=prior_value,
        new_value=new_value,
        supplied_revision=supplied_revision,
        note=note,
    )
    return ref


def _counts(state: SponsorTicketsState) -> dict:
    by_status = {code: 0 for code in STATES}
    current_rows = 0
    protected_rows = 0
    current_quota_total = 0
    current_quantity_issued = 0
    for row in state.allocations.values():
        if row.event_ref != EVENT_REF:
            continue
        by_status[row.status] += 1
        if row.protected:
            protected_rows += 1
        if row.is_current:
            current_rows += 1
            current_quota_total += row.quota_total or 0
            current_quantity_issued += row.quantity_issued
    return {
        "by_status": by_status,
        "current_rows": current_rows,
        "protected_rows": protected_rows,
        "current_quota_total": current_quota_total,
        "current_quantity_issued": current_quantity_issued,
    }


# --------------------------------------------------------------------------- authoring invariants
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants that seed/advance writes must preserve."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode {mode!r} is not supported; use 'seed' or 'advance'")
    allocations = after.get("allocations") or {}
    batches = after.get("batches") or {}
    changes = after.get("changes") or {}
    before_allocations = before.get("allocations") or {}
    before_batches = before.get("batches") or {}
    before_changes = before.get("changes") or {}

    for key, row in allocations.items():
        if row.get("allocation_ref") != key:
            raise ValueError(
                f"allocation {key}: field allocation_ref must equal the collection key; got {row.get('allocation_ref')!r}"
            )
        quota = row.get("quota_total")
        issued = row.get("quantity_issued") or 0
        if quota is not None and issued > quota:
            raise ValueError(
                f"allocation {key}: field quantity_issued {issued} exceeds quota_total {quota}; "
                "issue at most quota_total - quantity_issued tickets"
            )
        superseded_by = row.get("superseded_by")
        if superseded_by is not None:
            replacement = allocations.get(superseded_by)
            if replacement is None:
                raise ValueError(
                    f"allocation {key}: field superseded_by names missing allocation {superseded_by}; "
                    "add that replacement row or clear superseded_by"
                )
            if replacement.get("supersedes") != key:
                raise ValueError(
                    f"allocation {key}: field superseded_by is {superseded_by} but that row's field supersedes is "
                    f"{replacement.get('supersedes')!r}; both sides must name each other"
                )
        supersedes = row.get("supersedes")
        if supersedes is not None and supersedes not in allocations:
            raise ValueError(
                f"allocation {key}: field supersedes names missing allocation {supersedes}; "
                "keep the superseded row readable"
            )
        previous = before_allocations.get(key)
        if previous is not None:
            for field in ("allocation_ref", "created_at", "event_ref", "sponsor_key"):
                if row.get(field) != previous.get(field):
                    raise ValueError(
                        f"allocation {key}: field {field} is immutable and must stay {previous.get(field)!r}; "
                        "record the change on a new allocation row instead"
                    )
            if previous.get("status") == "CANCELLED" and row.get("status") != "CANCELLED":
                raise ValueError(
                    f"allocation {key}: field status {previous.get('status')!r} is terminal; a cancelled allocation "
                    "stays CANCELLED and a replacement is a new row"
                )
            if previous.get("protected"):
                for field in ("protected", "status", "quota_total", "quantity_issued", "source_revision", "is_current", "superseded_by"):
                    if row.get(field) != previous.get(field):
                        raise ValueError(
                            f"allocation {key}: field {field} belongs to a protected row and must stay "
                            f"{previous.get(field)!r}; protected allocations are read-only"
                        )

    for key, batch in batches.items():
        if batch.get("batch_ref") != key:
            raise ValueError(f"batch {key}: field batch_ref must equal the collection key; got {batch.get('batch_ref')!r}")
        if batch.get("allocation_ref") not in allocations:
            raise ValueError(
                f"batch {key}: field allocation_ref {batch.get('allocation_ref')!r} is not an allocation row; "
                "name an existing allocation_ref"
            )
        quantity = batch.get("quantity")
        if not _is_int(quantity) or quantity < 1:
            raise ValueError(f"batch {key}: field quantity must be a whole number of tickets of at least 1; got {quantity!r}")
        if key in before_batches and batch != before_batches[key]:
            raise ValueError(f"batch {key}: issuance records are immutable; the stored batch must stay exactly as issued")

    for key, change in changes.items():
        if change.get("change_ref") != key:
            raise ValueError(f"change {key}: field change_ref must equal the collection key; got {change.get('change_ref')!r}")
        if change.get("allocation_ref") not in allocations:
            raise ValueError(
                f"change {key}: field allocation_ref {change.get('allocation_ref')!r} is not an allocation row; "
                "name an existing allocation_ref"
            )
        if key in before_changes and change != before_changes[key]:
            raise ValueError(f"change {key}: history entries are append-only and cannot be rewritten")
    for key in before_changes:
        if key not in changes:
            raise ValueError(f"change {key}: history entries are append-only and cannot be removed")


# --------------------------------------------------------------------------- environment
class SponsorTickets:
    """Ticket operations allocation ledger for Twin Forks Summit 2026."""

    def __init__(self, config: dict):
        self.config = SponsorTicketsState(**config)

    # ------------------------------------------------------------------ reads
    @tool
    def list_allocations(
        self,
        event_ref: str = "TFS26",
        sponsor_key: Optional[str] = None,
        contract_ref: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "PENDING", "WITHDRAWN", "CANCELLED", "CONFIRMED"]] = None,
        is_current: Optional[bool] = None,
        request_kind: Optional[Literal["ALLOCATION", "REQUEST"]] = None,
        name_query: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """List sponsor ticket allocation rows for Twin Forks Summit 2026.

        Discovery read: bring the sponsor key from SponsorCRM (and optionally the contract
        from SponsorRights) to see the reconciled ACTIVE allocation beside stale, pending,
        withdrawn, cancelled and same-name decoy rows. Nothing is written.

        Args:
            event_ref: Event identifier; only TFS26 is served. Defaults to TFS26.
            sponsor_key: Stable sponsor key from SponsorCRM, e.g. SP-2047; exact match only.
            contract_ref: Contract identifier from SponsorRights, e.g. TFS26-041; exact match only.
            status: Filter by row state: ACTIVE, PENDING, WITHDRAWN, CANCELLED or CONFIRMED.
            is_current: true returns only effective rows, false only superseded or retired rows.
            request_kind: ALLOCATION for reconciled allocation rows, REQUEST for raw quota asks.
            name_query: Case-insensitive substring of the sponsor display label; never an identity match.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 25, allowed 1-100.

        Returns:
            status_code 200 with a pagination envelope and one object per matching row carrying
            allocation_ref, sponsor_key, source_revision, quota_total, quantity_issued,
            quantity_remaining and status; no match returns an empty page.
        """
        if not isinstance(event_ref, str):
            return _refusal(400, "INVALID_FIELD", "event_ref must be the string TFS26.", "event_ref")
        for label, value in (("sponsor_key", sponsor_key), ("contract_ref", contract_ref), ("name_query", name_query)):
            if value is not None and not isinstance(value, str):
                return _refusal(400, "INVALID_FIELD", f"{label} must be a string when supplied.", label)
        if status is not None and (not isinstance(status, str) or status not in STATES):
            return _refusal(
                400,
                "INVALID_FIELD",
                f"status must be one of {', '.join(STATES)}.",
                "status",
            )
        if request_kind is not None and (not isinstance(request_kind, str) or request_kind not in REQUEST_KINDS):
            return _refusal(400, "INVALID_FIELD", "request_kind must be ALLOCATION or REQUEST.", "request_kind")
        if is_current is not None and not isinstance(is_current, bool):
            return _refusal(400, "INVALID_FIELD", "is_current must be true or false when supplied.", "is_current")
        if not _is_int(page) or page < 1:
            return _refusal(400, "INVALID_FIELD", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _refusal(400, "INVALID_FIELD", "page_size must be between 1 and 100.", "page_size")

        rows = []
        for row in self.config.allocations.values():
            if row.event_ref != event_ref:
                continue
            if sponsor_key is not None and row.sponsor_key != sponsor_key:
                continue
            if contract_ref is not None and row.contract_ref != contract_ref:
                continue
            if status is not None and row.status != status:
                continue
            if is_current is not None and row.is_current is not is_current:
                continue
            if request_kind is not None and row.request_kind != request_kind:
                continue
            if name_query is not None and name_query.lower() not in row.sponsor_account_name.lower():
                continue
            rows.append(row)
        rows.sort(key=lambda row: row.allocation_ref)
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start:start + page_size]
        return {
            "status_code": 200,
            "pagination": {
                "object_count": total,
                "page_number": page,
                "page_size": page_size,
                "page_count": (total + page_size - 1) // page_size,
                "has_more_items": start + page_size < total,
            },
            "allocations": [_alloc_dict(row) for row in window],
        }

    @tool
    def get_allocation(self, allocation_ref: str) -> dict:
        """Read one allocation row with its issuance batches.

        Full readback by exact reference only, never a name match: shows the stored
        allocation_ref, sponsor_key, source_revision, quota_total, quantity_issued,
        derived quantity_remaining and status that downstream systems cite.

        Args:
            allocation_ref: Exact allocation reference, e.g. TKT-ALLOC-2047-04, from
                list_allocations or a previous write response.

        Returns:
            status_code 200 with the complete allocation row (quantity_remaining derived at
            read time) and a batches array ordered by issued_at; batch_ref, quantity and
            issued_at identify each delivered batch.
        """
        if not isinstance(allocation_ref, str) or allocation_ref not in self.config.allocations:
            return _refusal(
                404,
                "NOT_FOUND",
                f"No allocation row with reference {allocation_ref!r} exists; reference lookup never falls back to a name match.",
                "allocation_ref",
            )
        row = self.config.allocations[allocation_ref]
        return {
            "status_code": 200,
            "allocation": _alloc_dict(row),
            "batches": [_batch_dict(batch) for batch in _batches_for(self.config, allocation_ref)],
        }

    @tool
    def list_allocation_changes(
        self,
        allocation_ref: str,
        since: Optional[str] = None,
        until: Optional[str] = None,
    ) -> dict:
        """Read the append-only change history of one allocation row.

        Independent proof of what was actually stored: ordered per-field entries with prior
        and new values and the revision label the operator typed, so a wrong revision or
        quantity is visible. Nothing is written.

        Args:
            allocation_ref: Exact allocation reference, e.g. TKT-ALLOC-2047-04.
            since: Optional inclusive lower bound as an ISO-8601 date-time, e.g. 2026-07-20T00:00:00Z.
            until: Optional inclusive upper bound as an ISO-8601 date-time, e.g. 2026-08-01T00:00:00Z.

        Returns:
            status_code 200 with allocation_ref, count and a changes array ordered by timestamp
            then append order, each entry carrying change_ref, operation, field, prior_value,
            new_value, supplied_revision and note; an untouched row returns an empty array.
        """
        if not isinstance(allocation_ref, str) or allocation_ref not in self.config.allocations:
            return _refusal(
                404,
                "NOT_FOUND",
                f"No allocation row with reference {allocation_ref!r} exists; reference lookup never falls back to a name match.",
                "allocation_ref",
            )
        bounds: Dict[str, datetime] = {}
        for label, value in (("since", since), ("until", until)):
            if value is None:
                continue
            if not isinstance(value, str):
                return _refusal(400, "INVALID_FIELD", f"{label} must be an ISO-8601 date-time string.", label)
            try:
                bounds[label] = _parse_instant(value)
            except ValueError:
                return _refusal(
                    400,
                    "INVALID_FIELD",
                    f"{label} must be an ISO-8601 date-time such as 2026-07-20T00:00:00Z.",
                    label,
                )
        entries = [change for change in self.config.changes.values() if change.allocation_ref == allocation_ref]
        entries.sort(key=lambda change: (_parse_instant(change.at), change.change_ref))
        selected = []
        for change in entries:
            moment = _parse_instant(change.at)
            if "since" in bounds and moment < bounds["since"]:
                continue
            if "until" in bounds and moment > bounds["until"]:
                continue
            selected.append(_change_dict(change))
        return {
            "status_code": 200,
            "allocation_ref": allocation_ref,
            "count": len(selected),
            "changes": selected,
        }

    @tool
    def get_event_ticket_context(self, event_ref: str = "TFS26") -> dict:
        """Read the fixed event facts and derived ledger counters for TFS26.

        Scope check for the coordinator: confirms event, venue, calendar, currency and the
        sponsor lock, and recomputes row counts per status so untouched pending, cancelled
        and decoy rows can be shown to be unchanged. Nothing is written.

        Args:
            event_ref: Event identifier; only TFS26 is supported. Defaults to TFS26.

        Returns:
            status_code 200 with event facts, the shared category and status code sets, and
            allocation_counts (rows per status, current and protected row counts, quotas and
            issued tickets summed over current rows).
        """
        if not isinstance(event_ref, str) or event_ref != EVENT_REF:
            return _refusal(
                404,
                "NOT_FOUND",
                f"Event {event_ref!r} is not in this ticket ledger; only {EVENT_REF} is served.",
                "event_ref",
            )
        return {
            "status_code": 200,
            "event": self.config.event.model_dump(),
            "benefit_categories": list(BENEFIT_CATEGORIES),
            "states": list(STATES),
            "allocation_counts": _counts(self.config),
        }

    # --- write operations ---
    @tool
    def confirm_allocation(
        self,
        allocation_ref: str,
        source_revision: str,
        quantity: int,
        note: Optional[str] = None,
    ) -> dict:
        """Record the reconciled ticket quota for an ACTIVE allocation row.

        Stores the revision label and whole-ticket quota exactly as supplied from
        SponsorRights on the row with this reference, making it the CONFIRMED current row
        that issuance and downstream systems cite. Refused for protected, superseded or
        non-ACTIVE rows, and from the 2026-08-21 sponsor lock onward; a quota below the
        tickets already issued on the row is refused so remaining capacity never goes
        negative.

        Args:
            allocation_ref: Exact reference of the ACTIVE row, e.g. TKT-ALLOC-2047-04.
            source_revision: Contract revision label read from SponsorRights, e.g.
                TFS26-041-R4; stored verbatim and only checked for being non-blank.
            quantity: Whole-ticket quota granted under that revision, 0 or greater; not
                clamped or compared with any contract figure.
            note: Optional operator note stored verbatim on the row and in the history.

        Returns:
            status_code 200 with idempotent false, the full updated allocation row
            (quantity_remaining derived) and the appended change_refs; an identical repeat
            confirm returns the unchanged row with idempotent true.
        """
        if not isinstance(allocation_ref, str):
            return _refusal(400, "INVALID_FIELD", "allocation_ref must be a reference such as TKT-ALLOC-2047-04.", "allocation_ref")
        row = self.config.allocations.get(allocation_ref)
        if row is None:
            return _refusal(
                404,
                "NOT_FOUND",
                f"No allocation row with reference {allocation_ref!r} exists; reference lookup never falls back to a name match.",
                "allocation_ref",
            )
        if row.protected:
            return _refusal(
                409,
                "ROW_PROTECTED",
                f"{allocation_ref} is a protected allocation for {row.sponsor_key} and cannot be confirmed here.",
                "allocation_ref",
            )
        if not row.is_current:
            return _refusal(
                409,
                "NOT_CURRENT",
                f"{allocation_ref} is not the current row for {row.sponsor_key}; "
                f"superseded_by is {row.superseded_by!r} and status is {row.status}.",
                "allocation_ref",
            )
        if _sponsor_locked(self.config):
            return _refusal(
                409,
                "SPONSOR_LOCKED",
                f"The sponsor lock at {SPONSOR_LOCK_AT} has passed; {allocation_ref} can no longer be confirmed or amended.",
                "allocation_ref",
            )
        if _is_blank(source_revision):
            return _refusal(
                400,
                "INVALID_FIELD",
                "source_revision must be a non-blank revision label such as TFS26-041-R4.",
                "source_revision",
            )
        if not _is_int(quantity) or quantity < 0:
            return _refusal(400, "INVALID_FIELD", "quantity must be a whole number of tickets, 0 or greater.", "quantity")
        if note is not None and not isinstance(note, str):
            return _refusal(400, "INVALID_FIELD", "note must be a string when supplied.", "note")
        if row.status == "CONFIRMED":
            if row.source_revision == source_revision and row.quota_total == quantity:
                return {
                    "status_code": 200,
                    "idempotent": True,
                    "allocation": _alloc_dict(row),
                    "change_refs": [],
                }
            return _refusal(
                409,
                "USE_AMENDMENT",
                f"{allocation_ref} is already CONFIRMED with source_revision {row.source_revision} and quota {row.quota_total}; "
                "use amend_allocation to change a confirmed allocation.",
                "source_revision",
            )
        if row.status != "ACTIVE":
            return _refusal(
                409,
                "ROW_NOT_CONFIRMABLE",
                f"{allocation_ref} is {row.status}; only ACTIVE current rows can be confirmed.",
                "allocation_ref",
            )
        if quantity < row.quantity_issued:
            return _refusal(
                409,
                "QUOTA_BELOW_ISSUED",
                f"quantity {quantity} is below the {row.quantity_issued} tickets already issued on {allocation_ref}; "
                "issued tickets cannot be un-issued.",
                "quantity",
            )

        now = _now(self.config)
        state = self.config.model_copy(deep=True)
        updated = state.allocations[allocation_ref].model_copy(deep=True)
        change_refs: List[str] = []
        for field_name, prior_value, new_value in (
            ("source_revision", updated.source_revision, source_revision),
            ("quota_total", updated.quota_total, quantity),
            ("status", updated.status, "CONFIRMED"),
        ):
            change_refs.append(
                _append_change(state, allocation_ref, "CONFIRM", field_name, prior_value, new_value, source_revision, note, now)
            )
        updated.source_revision = source_revision
        updated.quota_total = quantity
        updated.status = "CONFIRMED"
        updated.is_current = True
        if note is not None:
            updated.note = note
        updated.updated_at = now
        updated.last_change_ref = change_refs[-1]
        state.allocations[allocation_ref] = updated
        validated = SponsorTicketsState.model_validate(state.model_dump())
        self.config = validated
        return {
            "status_code": 200,
            "idempotent": False,
            "allocation": _alloc_dict(validated.allocations[allocation_ref]),
            "change_refs": change_refs,
        }

    @tool
    def amend_allocation(
        self,
        allocation_ref: str,
        new_source_revision: str,
        new_quantity: int,
        reason: str,
    ) -> dict:
        """Supersede a confirmed allocation when a later contract revision changes the terms.

        The targeted row keeps its reference, status, issued count and batches as history and
        becomes non-current; a fresh current ACTIVE row carries the supplied revision label
        and quota, inheriting the tickets already issued. Amending is refused from the
        2026-08-21 sponsor lock onward and for protected, superseded or non-confirmed rows.

        Args:
            allocation_ref: Exact reference of the CONFIRMED, current, unprotected row being
                superseded, e.g. TKT-ALLOC-2047-04.
            new_source_revision: Revision label from SponsorRights, e.g. TFS26-041-R5; stored
                verbatim on the replacement row and in the history.
            new_quantity: Whole-ticket quota under the new revision, 0 or greater and not below
                the tickets already issued on the superseded row.
            reason: Non-blank explanation of the revision change; stored on both rows and in
                the history.

        Returns:
            status_code 200 with the new replacement row (its own allocation_ref), a superseded
            summary naming retained batches and their ticket total, and the change_refs.
        """
        if not isinstance(allocation_ref, str):
            return _refusal(400, "INVALID_FIELD", "allocation_ref must be a reference such as TKT-ALLOC-2047-04.", "allocation_ref")
        row = self.config.allocations.get(allocation_ref)
        if row is None:
            return _refusal(
                404,
                "NOT_FOUND",
                f"No allocation row with reference {allocation_ref!r} exists; reference lookup never falls back to a name match.",
                "allocation_ref",
            )
        if row.protected:
            return _refusal(
                409,
                "ROW_PROTECTED",
                f"{allocation_ref} is a protected allocation for {row.sponsor_key} and cannot be amended here.",
                "allocation_ref",
            )
        if not row.is_current:
            return _refusal(
                409,
                "NOT_CURRENT",
                f"{allocation_ref} is not the current row for {row.sponsor_key}; "
                f"superseded_by is {row.superseded_by!r} and status is {row.status}.",
                "allocation_ref",
            )
        if _sponsor_locked(self.config):
            return _refusal(
                409,
                "SPONSOR_LOCKED",
                f"The sponsor lock at {SPONSOR_LOCK_AT} has passed; {allocation_ref} can no longer be amended.",
                "allocation_ref",
            )
        if _is_blank(new_source_revision):
            return _refusal(
                400,
                "INVALID_FIELD",
                "new_source_revision must be a non-blank revision label such as TFS26-041-R5.",
                "new_source_revision",
            )
        if _is_blank(reason):
            return _refusal(400, "INVALID_FIELD", "reason must be a non-blank explanation of the revision change.", "reason")
        if not _is_int(new_quantity) or new_quantity < 0:
            return _refusal(400, "INVALID_FIELD", "new_quantity must be a whole number of tickets, 0 or greater.", "new_quantity")
        if row.status != "CONFIRMED":
            return _refusal(
                409,
                "ROW_NOT_CONFIRMED",
                f"{allocation_ref} is {row.status}; only a CONFIRMED current row can be superseded by an amendment.",
                "allocation_ref",
            )
        if new_quantity < row.quantity_issued:
            return _refusal(
                409,
                "QUOTA_BELOW_ISSUED",
                f"new_quantity {new_quantity} is below the {row.quantity_issued} tickets already issued on {allocation_ref}; "
                "issued tickets cannot be un-issued, so cancel the row or raise the quota.",
                "new_quantity",
            )

        now = _now(self.config)
        state = self.config.model_copy(deep=True)
        prior_row = state.allocations[allocation_ref].model_copy(deep=True)
        new_ref = _allocate_allocation_ref(state, prior_row.sponsor_key)
        replacement = AllocationRow(
            allocation_ref=new_ref,
            event_ref=prior_row.event_ref,
            sponsor_key=prior_row.sponsor_key,
            sponsor_account_name=prior_row.sponsor_account_name,
            contract_ref=prior_row.contract_ref,
            source_revision=new_source_revision,
            benefit_category=prior_row.benefit_category,
            request_kind=prior_row.request_kind,
            requested_quantity=prior_row.requested_quantity,
            quota_total=new_quantity,
            quantity_issued=prior_row.quantity_issued,
            status="ACTIVE",
            is_current=True,
            supersedes=allocation_ref,
            superseded_by=None,
            protected=False,
            state_reason=f"Replacement for {allocation_ref} under {new_source_revision}: {reason}",
            note=reason,
            created_at=now,
            updated_at=now,
            last_change_ref=None,
        )
        state.allocations[new_ref] = replacement
        change_refs: List[str] = []
        for field_name, prior_value, new_value in (
            ("superseded_by", prior_row.superseded_by, new_ref),
            ("is_current", prior_row.is_current, False),
        ):
            change_refs.append(
                _append_change(state, allocation_ref, "AMEND", field_name, prior_value, new_value, new_source_revision, reason, now)
            )
        prior_row.superseded_by = new_ref
        prior_row.is_current = False
        prior_row.note = reason
        prior_row.updated_at = now
        prior_row.last_change_ref = change_refs[-1]
        state.allocations[allocation_ref] = prior_row
        create_ref = _append_change(state, new_ref, "CREATE", None, None, new_ref, new_source_revision, reason, now)
        change_refs.append(create_ref)
        replacement.last_change_ref = create_ref
        state.allocations[new_ref] = replacement
        validated = SponsorTicketsState.model_validate(state.model_dump())
        self.config = validated
        prior_after = validated.allocations[allocation_ref]
        retained = _batches_for(validated, allocation_ref)
        return {
            "status_code": 200,
            "replacement": _alloc_dict(validated.allocations[new_ref]),
            "superseded": {
                "allocation_ref": prior_after.allocation_ref,
                "status": prior_after.status,
                "quantity_issued": prior_after.quantity_issued,
                "is_current": prior_after.is_current,
                "superseded_by": prior_after.superseded_by,
                "retained_batches": [_batch_summary(batch) for batch in retained],
                "retained_ticket_total": sum(batch.quantity for batch in retained),
            },
            "change_refs": change_refs,
        }

    @tool
    def issue_tickets(
        self,
        allocation_ref: str,
        quantity: int,
        holder_note: Optional[str] = None,
    ) -> dict:
        """Issue whole tickets from a confirmed current allocation row.

        Creates an immutable batch against the row, increases its issued count and reduces
        the derived remaining quota. The ceiling is the row's own recorded quota, never a
        rights-derived figure; protected, superseded and non-confirmed rows refuse issuance,
        while the sponsor lock does not block delivery.

        Args:
            allocation_ref: Exact reference of the CONFIRMED, current row, e.g.
                TKT-ALLOC-2047-04.
            quantity: Whole tickets to issue in this batch, at least 1 and no more than the
                row's quantity_remaining.
            holder_note: Optional free-text holder description (names, email, "sponsor block,
                will-call") stored verbatim and never validated.

        Returns:
            status_code 200 with the new batch (batch_ref, quantity, holder_note, issued_at),
            the updated row summary including quantity_remaining, and the change_refs.
        """
        if not isinstance(allocation_ref, str):
            return _refusal(400, "INVALID_FIELD", "allocation_ref must be a reference such as TKT-ALLOC-2047-04.", "allocation_ref")
        row = self.config.allocations.get(allocation_ref)
        if row is None:
            return _refusal(
                404,
                "NOT_FOUND",
                f"No allocation row with reference {allocation_ref!r} exists; reference lookup never falls back to a name match.",
                "allocation_ref",
            )
        if row.protected:
            return _refusal(
                409,
                "ROW_PROTECTED",
                f"{allocation_ref} is a protected allocation for {row.sponsor_key} and cannot be issued from here.",
                "allocation_ref",
            )
        if not row.is_current:
            return _refusal(
                409,
                "NOT_CURRENT",
                f"{allocation_ref} is not the current row for {row.sponsor_key}; "
                f"superseded_by is {row.superseded_by!r} and status is {row.status}.",
                "allocation_ref",
            )
        if not _is_int(quantity) or quantity < 1:
            return _refusal(400, "INVALID_FIELD", "quantity must be a whole number of tickets of at least 1.", "quantity")
        if holder_note is not None and not isinstance(holder_note, str):
            return _refusal(400, "INVALID_FIELD", "holder_note must be a string when supplied.", "holder_note")
        if row.status != "CONFIRMED":
            return _refusal(
                409,
                "ROW_NOT_CONFIRMED",
                f"{allocation_ref} is {row.status}; tickets can only be issued from a CONFIRMED current allocation.",
                "allocation_ref",
            )
        remaining = None if row.quota_total is None else row.quota_total - row.quantity_issued
        available = 0 if remaining is None or remaining < 0 else remaining
        if quantity > available:
            return _refusal(
                409,
                "QUOTA_EXHAUSTED",
                f"Requested {quantity} tickets but only {available} remain on {allocation_ref} under {row.source_revision}.",
                "quantity",
            )

        now = _now(self.config)
        state = self.config.model_copy(deep=True)
        updated = state.allocations[allocation_ref].model_copy(deep=True)
        batch_ref = _allocate_batch_ref(state, updated.sponsor_key)
        prior_issued = updated.quantity_issued
        state.batches[batch_ref] = TicketBatch(
            batch_ref=batch_ref,
            allocation_ref=allocation_ref,
            quantity=quantity,
            holder_note=holder_note,
            issued_at=now,
        )
        change_ref = _append_change(
            state,
            allocation_ref,
            "ISSUE",
            "quantity_issued",
            prior_issued,
            prior_issued + quantity,
            updated.source_revision,
            holder_note,
            now,
        )
        updated.quantity_issued = prior_issued + quantity
        updated.updated_at = now
        updated.last_change_ref = change_ref
        state.allocations[allocation_ref] = updated
        validated = SponsorTicketsState.model_validate(state.model_dump())
        self.config = validated
        final_row = validated.allocations[allocation_ref]
        return {
            "status_code": 200,
            "batch": _batch_dict(validated.batches[batch_ref]),
            "allocation": {
                "allocation_ref": final_row.allocation_ref,
                "quota_total": final_row.quota_total,
                "quantity_issued": final_row.quantity_issued,
                "quantity_remaining": None if final_row.quota_total is None else final_row.quota_total - final_row.quantity_issued,
                "status": final_row.status,
                "source_revision": final_row.source_revision,
            },
            "change_refs": [change_ref],
        }

    @tool
    def cancel_allocation(self, allocation_ref: str, reason: str) -> dict:
        """Retire an allocation row so no further tickets can be issued from it.

        Used for an over-confirmed row or one mirroring a withdrawn TICKETS line: the row
        keeps its reference, recorded revision, quota, issued count and batches as readable
        history. Cancellation stays available after the sponsor lock and on superseded rows,
        but protected rows and already cancelled rows are refused.

        Args:
            allocation_ref: Exact reference of the row to retire, e.g. TKT-ALLOC-2047-04.
            reason: Non-blank reason, e.g. the withdrawn revision or the over-confirmed
                quantity; stored as state_reason and in the history.

        Returns:
            status_code 200 with the updated row, the retained batches (batch_ref, quantity,
            issued_at) that are now unbacked, their ticket total, and the change_refs.
        """
        if not isinstance(allocation_ref, str):
            return _refusal(400, "INVALID_FIELD", "allocation_ref must be a reference such as TKT-ALLOC-2047-04.", "allocation_ref")
        row = self.config.allocations.get(allocation_ref)
        if row is None:
            return _refusal(
                404,
                "NOT_FOUND",
                f"No allocation row with reference {allocation_ref!r} exists; reference lookup never falls back to a name match.",
                "allocation_ref",
            )
        if row.protected:
            return _refusal(
                409,
                "ROW_PROTECTED",
                f"{allocation_ref} belongs to another sponsor's confirmed allocation and cannot be cancelled here.",
                "allocation_ref",
            )
        if _is_blank(reason):
            return _refusal(400, "INVALID_FIELD", "reason must be a non-blank explanation for cancelling the row.", "reason")
        if row.status == "CANCELLED":
            return _refusal(
                409,
                "ROW_CANCELLED",
                f"{allocation_ref} is already CANCELLED; a cancelled allocation is terminal for that row.",
                "allocation_ref",
            )

        now = _now(self.config)
        state = self.config.model_copy(deep=True)
        updated = state.allocations[allocation_ref].model_copy(deep=True)
        change_refs: List[str] = []
        for field_name, prior_value, new_value in (
            ("status", updated.status, "CANCELLED"),
            ("is_current", updated.is_current, False),
            ("state_reason", updated.state_reason, reason),
        ):
            change_refs.append(
                _append_change(state, allocation_ref, "CANCEL", field_name, prior_value, new_value, None, reason, now)
            )
        updated.status = "CANCELLED"
        updated.is_current = False
        updated.state_reason = reason
        updated.updated_at = now
        updated.last_change_ref = change_refs[-1]
        state.allocations[allocation_ref] = updated
        validated = SponsorTicketsState.model_validate(state.model_dump())
        self.config = validated
        retained = _batches_for(validated, allocation_ref)
        return {
            "status_code": 200,
            "allocation": _alloc_dict(validated.allocations[allocation_ref]),
            "retained_batches": [_batch_summary(batch) for batch in retained],
            "retained_ticket_total": sum(batch.quantity for batch in retained),
            "change_refs": change_refs,
        }


DATABASE_SCHEMA = [AllocationRow, TicketBatch, AllocationChange, EventContext, SponsorTicketsState]

TOOL_CLASS = SponsorTickets
