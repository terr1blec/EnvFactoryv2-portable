"""SupplyReceipts: suspension receipt desk of the SupplyChainTrace ecosystem.

Kestrel Aerostructures, Wichita, Kansas. The containment coordinator reads exact
case files and dispatch rosters, records or retires dated manufacturer
acknowledgments with their suspended scope, and reads back per-case status.
"""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CHICAGO_OFFSET = timezone(timedelta(hours=-5))  # CDT, UTC-5 per the shared brief


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class ContainmentCase(BaseModel):
    case_ref: str = Field(description="Exact containment case reference, CASE-YY-NNNN.")
    subject_item: str = Field(description="Item number the case concerns.")
    subject_lot: str = Field(description="Case subject lot code.")
    serial_range: str = Field(description="Case serial scope as a hyphen range expression.")
    opened_on: str = Field(description="Chicago business date the case was opened, YYYY-MM-DD.")


class SuspensionObligation(BaseModel):
    case_ref: str = Field(description="Owning containment case reference.")
    notice_ref: str = Field(description="Suspension notice reference, SUP-YYYY-NNNN.")
    site_code: str = Field(description="Exact manufacturer or process site code, S-NNNNN.")
    dispatched_on: str = Field(description="Chicago business date notice was dispatched, YYYY-MM-DD.")
    delivery_state: Literal["delivered", "bounced"] = Field(
        description="delivered or bounced; only delivered rows support an acknowledgment."
    )


class AcknowledgmentReceipt(BaseModel):
    receipt_id: str = Field(description="Stable desk-allocated identifier, RCP-YYYY-NNNN.")
    case_ref: str = Field(description="Case reference copied from the inbound payload.")
    site_code: str = Field(description="Exact site code copied from the inbound payload.")
    notice_ref: str = Field(description="Exact suspension notice copied from the inbound payload.")
    acknowledged_on: str = Field(description="Manufacturer-stated Chicago business date, YYYY-MM-DD.")
    lot_code: str = Field(description="Suspended lot code stated in the reply.")
    serials: str = Field(description="Suspended serial range stated in the reply.")
    status: Literal["pending", "acknowledged", "declined"] = Field(
        description="Shared receipt status enum; this desk stores acknowledged."
    )
    recorded_at: str = Field(description="Desk clock current_time at creation, ISO 8601 Z.")
    evidence_note: Optional[str] = Field(
        default=None, description="Optional operator note pinning the inbound-mail evidence."
    )
    voided_on: Optional[str] = Field(default=None, description="Chicago date the receipt was retired.")
    voided_reason: Optional[str] = Field(default=None, description="Reason recorded on retirement.")
    superseded_by: Optional[str] = Field(
        default=None, description="receipt_id of the replacement active receipt, when linked."
    )


class SiteMasterRecord(BaseModel):
    site_code: str = Field(description="Exact site identifier, S-NNNNN.")
    legal_name: str = Field(description="Registered legal name.")
    city: str = Field(description="Site city.")
    state: str = Field(description="Two-letter state code.")
    process_role: str = Field(description="Business process role at this site.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Desk clock; opening instant 2026-07-20T14:00:00Z (09:00 CDT).",
    )
    receipt_seq: int = Field(default=1, description="Next numeric suffix for desk receipt ids.")
    cases: Dict[str, ContainmentCase] = Field(
        default_factory=dict, description="Containment case files keyed by case_ref."
    )
    obligations: Dict[str, SuspensionObligation] = Field(
        default_factory=dict, description="Immutable dispatch roster keyed by notice_ref."
    )
    receipts: Dict[str, AcknowledgmentReceipt] = Field(
        default_factory=dict, description="Acknowledgment receipts keyed by receipt_id."
    )
    sites: Dict[str, SiteMasterRecord] = Field(
        default_factory=dict, description="Static site master records keyed by site_code."
    )


# ---------------------------------------------------------------------------
# Canonical opening world
# ---------------------------------------------------------------------------

OPENING_CASES: List[ContainmentCase] = [
    ContainmentCase(
        case_ref="CASE-26-0074",
        subject_item="2204-4412-03",
        subject_lot="MC-24-0618",
        serial_range="1042-1057",
        opened_on="2026-07-17",
    ),
    ContainmentCase(
        case_ref="CASE-26-0071",
        subject_item="2204-4412-03",
        subject_lot="CP-25-0314",
        serial_range="2001-2016",
        opened_on="2026-07-09",
    ),
]

OPENING_OBLIGATIONS: List[SuspensionObligation] = [
    SuspensionObligation(
        case_ref="CASE-26-0074",
        notice_ref="SUP-2026-0091",
        site_code="S-10392",
        dispatched_on="2026-07-17",
        delivery_state="delivered",
    ),
    SuspensionObligation(
        case_ref="CASE-26-0074",
        notice_ref="SUP-2026-0086",
        site_code="S-30418",
        dispatched_on="2026-07-16",
        delivery_state="bounced",
    ),
    SuspensionObligation(
        case_ref="CASE-26-0074",
        notice_ref="SUP-2026-0092",
        site_code="S-30418",
        dispatched_on="2026-07-17",
        delivery_state="delivered",
    ),
    SuspensionObligation(
        case_ref="CASE-26-0071",
        notice_ref="SUP-2026-0088",
        site_code="S-20771",
        dispatched_on="2026-07-09",
        delivery_state="delivered",
    ),
]

OPENING_RECEIPTS: List[AcknowledgmentReceipt] = [
    AcknowledgmentReceipt(
        receipt_id="RCP-2026-0001",
        case_ref="CASE-26-0074",
        site_code="S-10392",
        notice_ref="SUP-2026-0091",
        acknowledged_on="2026-07-18",
        lot_code="MC-24-0618",
        serials="1042-1057",
        status="acknowledged",
        recorded_at="2026-07-18T15:05:00Z",
        evidence_note=None,
    ),
]

OPENING_SITES: List[SiteMasterRecord] = [
    SiteMasterRecord(
        site_code="S-10392",
        legal_name="Meridian Castings LLC",
        city="Wichita",
        state="KS",
        process_role="casting and machining source for the pin",
    ),
    SiteMasterRecord(
        site_code="S-30418",
        legal_name="Apex Heat Treat",
        city="Tulsa",
        state="OK",
        process_role="approved heat-treat processor",
    ),
    SiteMasterRecord(
        site_code="S-20771",
        legal_name="Calder Precision",
        city="Newton",
        state="KS",
        process_role="second approved source for the same pin",
    ),
    SiteMasterRecord(
        site_code="S-11902",
        legal_name="Meridian Castings Ltd.",
        city="Springfield",
        state="MO",
        process_role="separate legal entity, namesake of the casting source",
    ),
    SiteMasterRecord(
        site_code="S-45011",
        legal_name="Northline Plating",
        city="Wichita",
        state="KS",
        process_role="plating house on the HSG-44 routing",
    ),
]

AUTHORING_POLICY = {
    "seed": [
        "/cases",
        "/obligations",
        "/receipts",
        "/sites",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/receipt_seq",
        "/receipts/*/receipt_id",
        "/receipts/*/case_ref",
        "/receipts/*/site_code",
        "/receipts/*/notice_ref",
        "/receipts/*/acknowledged_on",
        "/receipts/*/lot_code",
        "/receipts/*/serials",
        "/receipts/*/status",
        "/receipts/*/recorded_at",
    ],
    "collections": {
        "/cases": {"key": "case_ref"},
        "/obligations": {"key": "notice_ref"},
        "/receipts": {
            "key": "receipt_id",
            "counter": "/receipt_seq",
            "counter_prefix": "RCP-2026-",
        },
        "/sites": {"key": "site_code"},
    },
}


def _opening_config() -> dict:
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "receipt_seq": 2,
        "cases": {row.case_ref: row for row in OPENING_CASES},
        "obligations": {row.notice_ref: row for row in OPENING_OBLIGATIONS},
        "receipts": {row.receipt_id: row for row in OPENING_RECEIPTS},
        "sites": {row.site_code: row for row in OPENING_SITES},
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _refusal(error: str, message: str, field: str, status: int) -> dict:
    return {"error": error, "message": message, "field": field, "status": status}


def _utc_now(state: MainModel) -> datetime:
    parsed = datetime.fromisoformat(state.current_time)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _chicago_today(state: MainModel) -> date:
    return _utc_now(state).astimezone(CHICAGO_OFFSET).date()


def _instant_z(state: MainModel) -> str:
    return _utc_now(state).strftime("%Y-%m-%dT%H:%M:%SZ")


def _strict_date(value: str, field: str) -> Optional[str]:
    """Validate a strict YYYY-MM-DD calendar date; return an error message or None."""
    if not isinstance(value, str):
        return f"{field} must be a calendar date string in YYYY-MM-DD form."
    text = value.strip()
    if not text:
        return f"{field} must be a calendar date string in YYYY-MM-DD form."
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return f"{field} must be a calendar date string in YYYY-MM-DD form."
    if parsed.isoformat() != value:
        return f"{field} must be a calendar date string in YYYY-MM-DD form."
    return None


def _obligations_for(state: MainModel, case_ref: str) -> List[SuspensionObligation]:
    rows = [o for o in state.obligations.values() if o.case_ref == case_ref]
    rows.sort(key=lambda o: (o.dispatched_on, o.notice_ref))
    return rows


def _active_receipts(state: MainModel, case_ref: str) -> List[AcknowledgmentReceipt]:
    rows = [
        r
        for r in state.receipts.values()
        if r.case_ref == case_ref and r.voided_on is None
    ]
    rows.sort(key=lambda r: (r.acknowledged_on, r.receipt_id))
    return rows


def _is_covered(state: MainModel, obligation: SuspensionObligation) -> bool:
    for receipt in _active_receipts(state, obligation.case_ref):
        if (
            receipt.site_code == obligation.site_code
            and receipt.notice_ref == obligation.notice_ref
            and receipt.status == "acknowledged"
        ):
            return True
    return False


def _placement(state: MainModel, case_ref: str) -> dict:
    """Recompute case status, active receipt count and awaiting sites (G1)."""
    obligations = _obligations_for(state, case_ref)
    delivered = [o for o in obligations if o.delivery_state == "delivered"]
    awaiting: List[str] = []
    for obligation in delivered:
        if not _is_covered(state, obligation):
            if obligation.site_code not in awaiting:
                awaiting.append(obligation.site_code)
    if delivered and all(_is_covered(state, o) for o in delivered):
        case_status = "fully_acknowledged"
    else:
        case_status = "open"
    return {
        "case_status": case_status,
        "active_receipt_count": len(_active_receipts(state, case_ref)),
        "awaiting_sites": sorted(awaiting),
    }


def _next_receipt_id(state: MainModel) -> str:
    year = _chicago_today(state).strftime("%Y")
    seq = max(int(state.receipt_seq), 1)
    taken = set()
    for rid in state.receipts.keys():
        taken.add(rid)
    while True:
        candidate = f"RCP-{year}-{seq:04d}"
        if candidate not in taken:
            return candidate
        seq += 1


def _receipt_row(receipt: AcknowledgmentReceipt) -> dict:
    return {
        "receipt_id": receipt.receipt_id,
        "case_ref": receipt.case_ref,
        "site_code": receipt.site_code,
        "notice_ref": receipt.notice_ref,
        "acknowledged_on": receipt.acknowledged_on,
        "lot_code": receipt.lot_code,
        "serials": receipt.serials,
        "status": receipt.status,
        "recorded_at": receipt.recorded_at,
        "evidence_note": receipt.evidence_note,
        "voided_on": receipt.voided_on,
        "voided_reason": receipt.voided_reason,
        "superseded_by": receipt.superseded_by,
    }


def _obligation_row(obligation: SuspensionObligation) -> dict:
    return {
        "notice_ref": obligation.notice_ref,
        "site_code": obligation.site_code,
        "dispatched_on": obligation.dispatched_on,
        "delivery_state": obligation.delivery_state,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class SupplyReceipts:
    def __init__(self, config: dict):
        merged = _opening_config()
        for key, value in dict(config or {}).items():
            merged[key] = copy.deepcopy(value)
        self.config = MainModel(**merged)

    # -- reads ------------------------------------------------------------

    @tool
    def get_containment_case(self, case_ref: str) -> dict:
        """Read one exact containment case with its derived acknowledgment status.

        Args:
            case_ref: Exact case reference in CASE-YY-NNNN form, taken from the upstream
                alert or an earlier case readback. Blank, wildcard and unknown values are
                all refused the same way; cases are never enumerated.

        Returns:
            The case subject item, lot and serial scope with derived case_status, the
            immutable dispatch roster (notice_ref, site_code, dispatched_on,
            delivery_state), active_receipt_count and the awaiting_sites still owed.
        """
        state = self.config
        if not isinstance(case_ref, str) or case_ref not in state.cases:
            return _refusal(
                "case_not_found",
                "No containment case matches the supplied exact reference.",
                "case_ref",
                404,
            )
        case = state.cases[case_ref]
        placement = _placement(state, case_ref)
        return {
            "case_ref": case.case_ref,
            "subject_item": case.subject_item,
            "subject_lot": case.subject_lot,
            "serial_range": case.serial_range,
            "opened_on": case.opened_on,
            "case_status": placement["case_status"],
            "obligations": [_obligation_row(o) for o in _obligations_for(state, case_ref)],
            "active_receipt_count": placement["active_receipt_count"],
            "awaiting_sites": placement["awaiting_sites"],
        }

    @tool
    def get_case_receipts(self, case_ref: str, include_voided: Optional[bool] = False) -> dict:
        """Read the acknowledgment receipts on file for one exact containment case.

        Args:
            case_ref: Exact case reference in CASE-YY-NNNN form; the read never crosses
                to another case and blank or unknown values are refused generically.
            include_voided: True also returns retired rows with voided_on,
                voided_reason and superseded_by. Defaults to False (active rows only).

        Returns:
            A receipts list ordered by acknowledged_on then receipt_id, each row carrying
            receipt_id, the six wire fields verbatim, status, recorded_at and
            evidence_note, plus a truncated flag when the 50-row cap applied.
        """
        state = self.config
        if include_voided is None:
            include_voided = False
        if not isinstance(include_voided, bool):
            return _refusal(
                "invalid_argument",
                "include_voided must be true or false.",
                "include_voided",
                422,
            )
        if not isinstance(case_ref, str) or case_ref not in state.cases:
            return _refusal(
                "case_not_found",
                "No containment case matches the supplied exact reference.",
                "case_ref",
                404,
            )
        rows = [r for r in state.receipts.values() if r.case_ref == case_ref]
        if not include_voided:
            rows = [r for r in rows if r.voided_on is None]
        rows.sort(key=lambda r: (r.acknowledged_on, r.receipt_id))
        truncated = len(rows) > 50
        rows = rows[:50]
        output_rows = []
        for r in rows:
            row = _receipt_row(r)
            if not include_voided:
                row.pop("voided_on", None)
                row.pop("voided_reason", None)
                row.pop("superseded_by", None)
            output_rows.append(row)
        return {
            "case_ref": case_ref,
            "receipts": output_rows,
            "truncated": truncated,
        }

    @tool
    def get_site_case_status(self, case_ref: str, site_code: str) -> dict:
        """Read one exact case-and-site composite to check obligations and receipts.

        Args:
            case_ref: Exact case reference in CASE-YY-NNNN form; no wildcard or blank.
            site_code: Exact site code in S-NNNNN form, taken from the affected-site set
                or an exclusion review; no wildcard or blank.

        Returns:
            The static site identity (legal_name, city, state, process_role), that site's
            obligations and receipts on that case, and a status_word of
            no_obligation_on_case, awaiting_acknowledgment or acknowledged.
        """
        state = self.config
        if not isinstance(case_ref, str) or case_ref not in state.cases:
            return _refusal(
                "case_not_found",
                "No containment case matches the supplied exact reference.",
                "case_ref",
                404,
            )
        if not isinstance(site_code, str) or site_code not in state.sites:
            return _refusal(
                "site_not_found",
                "No site master record matches the supplied exact code.",
                "site_code",
                404,
            )
        site = state.sites[site_code]
        obligations = [
            o
            for o in _obligations_for(state, case_ref)
            if o.site_code == site_code
        ]
        receipts = [
            r
            for r in state.receipts.values()
            if r.case_ref == case_ref and r.site_code == site_code
        ]
        receipts.sort(key=lambda r: (r.acknowledged_on, r.receipt_id))
        delivered = [o for o in obligations if o.delivery_state == "delivered"]
        if not obligations:
            status_word = "no_obligation_on_case"
        elif delivered and all(_is_covered(state, o) for o in delivered):
            status_word = "acknowledged"
        else:
            status_word = "awaiting_acknowledgment"
        return {
            "case_ref": case_ref,
            "site_code": site_code,
            "site": {
                "legal_name": site.legal_name,
                "city": site.city,
                "state": site.state,
                "process_role": site.process_role,
            },
            "obligations": [
                {
                    "notice_ref": o.notice_ref,
                    "dispatched_on": o.dispatched_on,
                    "delivery_state": o.delivery_state,
                }
                for o in obligations
            ],
            "receipts": [
                {
                    "receipt_id": r.receipt_id,
                    "notice_ref": r.notice_ref,
                    "acknowledged_on": r.acknowledged_on,
                    "lot_code": r.lot_code,
                    "serials": r.serials,
                    "status": r.status,
                    "recorded_at": r.recorded_at,
                    "evidence_note": r.evidence_note,
                    "voided_on": r.voided_on,
                    "voided_reason": r.voided_reason,
                    "superseded_by": r.superseded_by,
                }
                for r in receipts
            ],
            "status_word": status_word,
        }

    # -- writes -----------------------------------------------------------

    @tool
    def record_acknowledgment(
        self,
        case_ref: str,
        site_code: str,
        notice_ref: str,
        acknowledged_on: str,
        lot_code: str,
        serials: str,
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Record one dated manufacturer acknowledgment carried from the mailbox evidence.

        The notice must already appear as a delivered row of the case's immutable dispatch
        roster; the stated date must fall between dispatch and today (Chicago) and the lot
        and serial scope must match the case. A bounced notice, an unrelated or namesake
        site, or a second active acknowledgment for the same notice is refused.

        Args:
            case_ref: Exact case reference in CASE-YY-NNNN form.
            site_code: Exact site code quoted in the reply and present on the case roster.
            notice_ref: Exact delivered suspension notice referenced in the reply.
            acknowledged_on: Manufacturer-stated Chicago business date, YYYY-MM-DD; not the
                mail arrival instant.
            lot_code: Suspended lot stated in the reply; must equal the case subject lot
                after trimming.
            serials: Suspended serial range stated in the reply; must equal the case serial
                range after trimming.
            evidence_note: Optional short note pinning the inbound mail evidence.

        Returns:
            The created receipt row (receipt_id, the six wire fields, status, recorded_at,
            evidence_note, void metadata) plus the recomputed case_status,
            active_receipt_count, awaiting_sites and linked_voided_receipt_id.
        """
        state = self.config
        for name, value in (
            ("case_ref", case_ref),
            ("site_code", site_code),
            ("notice_ref", notice_ref),
            ("acknowledged_on", acknowledged_on),
            ("lot_code", lot_code),
            ("serials", serials),
        ):
            if not isinstance(value, str):
                return _refusal(
                    "invalid_argument",
                    "%s must be a string." % name,
                    name,
                    422,
                )
        if evidence_note is not None and not isinstance(evidence_note, str):
            return _refusal(
                "invalid_argument",
                "evidence_note must be a string or null.",
                "evidence_note",
                422,
            )

        case = state.cases.get(case_ref)
        if case is None:
            return _refusal(
                "case_not_found",
                "No containment case matches the supplied exact reference.",
                "case_ref",
                404,
            )
        obligation = None
        for row in _obligations_for(state, case_ref):
            if row.site_code == site_code and row.notice_ref == notice_ref:
                obligation = row
                break
        if obligation is None:
            return _refusal(
                "no_suspension_obligation",
                "No suspension obligation matches the supplied case, site and notice.",
                "notice_ref",
                422,
            )
        if obligation.delivery_state != "delivered":
            return _refusal(
                "notice_not_delivered",
                "This notice was not delivered and cannot support an acknowledgment.",
                "notice_ref",
                422,
            )

        date_problem = _strict_date(acknowledged_on, "acknowledged_on")
        if date_problem is not None:
            return _refusal(
                "acknowledged_on_out_of_range",
                date_problem + " Accepted range starts "
                + obligation.dispatched_on
                + " and ends "
                + _chicago_today(state).isoformat()
                + ".",
                "acknowledged_on",
                422,
            )
        today = _chicago_today(state)
        stated = date.fromisoformat(acknowledged_on)
        if stated < date.fromisoformat(obligation.dispatched_on) or stated > today:
            return _refusal(
                "acknowledged_on_out_of_range",
                "acknowledged_on must be a Chicago business date on or after "
                + obligation.dispatched_on
                + " and no later than "
                + today.isoformat()
                + ".",
                "acknowledged_on",
                422,
            )

        if lot_code.strip() != case.subject_lot.strip():
            return _refusal(
                "scope_mismatch",
                "lot_code must equal the case subject lot " + case.subject_lot + ".",
                "lot_code",
                422,
            )
        if serials.strip() != case.serial_range.strip():
            return _refusal(
                "scope_mismatch",
                "serials must equal the case serial range " + case.serial_range + ".",
                "serials",
                422,
            )

        for existing in _active_receipts(state, case_ref):
            if (
                existing.site_code == site_code
                and existing.notice_ref == notice_ref
                and existing.status == "acknowledged"
            ):
                return {
                    "error": "duplicate_acknowledgment",
                    "message": "An active acknowledgment is already on file for this "
                    "case, site and notice.",
                    "field": "notice_ref",
                    "status": 409,
                    "receipt_id": existing.receipt_id,
                    "acknowledged_on": existing.acknowledged_on,
                }

        draft = copy.deepcopy(state.model_dump())
        new_id = _next_receipt_id(state)
        draft["receipt_seq"] = int(new_id.rsplit("-", 1)[1]) + 1
        draft["receipts"][new_id] = {
            "receipt_id": new_id,
            "case_ref": case_ref,
            "site_code": site_code,
            "notice_ref": notice_ref,
            "acknowledged_on": acknowledged_on,
            "lot_code": lot_code,
            "serials": serials,
            "status": "acknowledged",
            "recorded_at": _instant_z(state),
            "evidence_note": evidence_note,
            "voided_on": None,
            "voided_reason": None,
            "superseded_by": None,
        }
        unlinked = [
            r
            for r in draft["receipts"].values()
            if r["case_ref"] == case_ref
            and r["site_code"] == site_code
            and r["notice_ref"] == notice_ref
            and r["voided_on"] is not None
            and r["superseded_by"] is None
        ]
        unlinked.sort(key=lambda r: (r["acknowledged_on"], r["receipt_id"]))
        linked_id = None
        if unlinked:
            linked_id = unlinked[-1]["receipt_id"]
            draft["receipts"][linked_id]["superseded_by"] = new_id

        new_state = MainModel(**draft)
        placement = _placement(new_state, case_ref)
        self.config = new_state
        return {
            "receipt": _receipt_row(new_state.receipts[new_id]),
            "case_status": placement["case_status"],
            "active_receipt_count": placement["active_receipt_count"],
            "awaiting_sites": placement["awaiting_sites"],
            "linked_voided_receipt_id": linked_id,
        }

    @tool
    def void_acknowledgment(self, receipt_id: str, voided_on: str, reason: str) -> dict:
        """Retire one active acknowledgment receipt by exact identifier, retaining history.

        The row is kept with its void date and reason, and the case status is recomputed, so
        a case reopens when the retired receipt was the only cover. Nothing cascades to
        another site's receipt. Record the corrected values afterwards with
        record_acknowledgment, which links the retired row through superseded_by.

        Args:
            receipt_id: Exact active receipt identifier in RCP-YYYY-NNNN form, taken from
                get_case_receipts, get_site_case_status or a prior record result.
            voided_on: Chicago business date the retirement takes effect, YYYY-MM-DD; on or
                after the receipt's acknowledged_on and no later than today.
            reason: Non-empty explanation retained on the voided row.

        Returns:
            The retired receipt row with voided_on and voided_reason set, plus recomputed
            case_status, active_receipt_count and the awaiting_sites still owed.
        """
        state = self.config
        for name, value in (
            ("receipt_id", receipt_id),
            ("voided_on", voided_on),
            ("reason", reason),
        ):
            if not isinstance(value, str):
                return _refusal(
                    "invalid_argument",
                    "%s must be a string." % name,
                    name,
                    422,
                )
        receipt = state.receipts.get(receipt_id)
        if receipt is None or receipt.voided_on is not None:
            return _refusal(
                "receipt_not_found",
                "No active acknowledgment receipt matches the supplied exact identifier.",
                "receipt_id",
                404,
            )
        if not reason.strip():
            return _refusal(
                "reason_required",
                "A non-empty reason is required to retire an acknowledgment.",
                "reason",
                422,
            )
        date_problem = _strict_date(voided_on, "voided_on")
        if date_problem is not None:
            return _refusal(
                "voided_on_out_of_range",
                date_problem + " Accepted range starts "
                + receipt.acknowledged_on
                + " and ends "
                + _chicago_today(state).isoformat()
                + ".",
                "voided_on",
                422,
            )
        today = _chicago_today(state)
        stated = date.fromisoformat(voided_on)
        if (
            stated < date.fromisoformat(receipt.acknowledged_on)
            or stated > today
        ):
            return _refusal(
                "voided_on_out_of_range",
                "voided_on must be a Chicago business date on or after "
                + receipt.acknowledged_on
                + " and no later than "
                + today.isoformat()
                + ".",
                "voided_on",
                422,
            )

        draft = copy.deepcopy(state.model_dump())
        draft["receipts"][receipt_id]["voided_on"] = voided_on
        draft["receipts"][receipt_id]["voided_reason"] = reason
        new_state = MainModel(**draft)
        placement = _placement(new_state, receipt.case_ref)
        self.config = new_state
        return {
            "receipt": _receipt_row(new_state.receipts[receipt_id]),
            "case_status": placement["case_status"],
            "active_receipt_count": placement["active_receipt_count"],
            "awaiting_sites": placement["awaiting_sites"],
        }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state; raise ValueError on violation."""
    if mode == "advance":
        return
    cases = after.get("cases") or {}
    sites = after.get("sites") or {}
    obligations = after.get("obligations") or {}
    receipts = after.get("receipts") or {}

    for case_ref, prior in (before.get("cases") or {}).items():
        current = cases.get(case_ref)
        if current is None:
            raise ValueError(
                "Case %s is immutable and cannot be removed; keep its identity fields "
                "subject_item, subject_lot, serial_range and opened_on." % case_ref
            )
        for field in ("subject_item", "subject_lot", "serial_range", "opened_on"):
            if current.get(field) != prior.get(field):
                raise ValueError(
                    "Case %s field %s is immutable; keep the supplied value %r."
                    % (case_ref, field, prior.get(field))
                )

    for notice_ref, row in obligations.items():
        if row.get("case_ref") not in cases:
            raise ValueError(
                "Obligation %s field case_ref: %r is not a known case; use an existing "
                "case_ref from /cases." % (notice_ref, row.get("case_ref"))
            )
        if row.get("site_code") not in sites:
            raise ValueError(
                "Obligation %s field site_code: %r is not a known site; use an existing "
                "site_code from /sites." % (notice_ref, row.get("site_code"))
            )
        if row.get("delivery_state") not in ("delivered", "bounced"):
            raise ValueError(
                "Obligation %s field delivery_state: accepted values are 'delivered' and "
                "'bounced'." % notice_ref
            )

    for notice_ref, prior in (before.get("obligations") or {}).items():
        current = obligations.get(notice_ref)
        if current != prior:
            raise ValueError(
                "Obligation %s is immutable (case_ref, site_code, dispatched_on, "
                "delivery_state); keep the supplied row unchanged." % notice_ref
            )

    for receipt_id, row in receipts.items():
        if row.get("receipt_id") != receipt_id:
            raise ValueError(
                "Receipt %s field receipt_id must equal its dictionary key %r."
                % (receipt_id, receipt_id)
            )
        case = cases.get(row.get("case_ref"))
        if case is None:
            raise ValueError(
                "Receipt %s field case_ref: %r is not a known case; use an existing "
                "case_ref from /cases." % (receipt_id, row.get("case_ref"))
            )
        if row.get("site_code") not in sites:
            raise ValueError(
                "Receipt %s field site_code: %r is not a known site; use an existing "
                "site_code from /sites." % (receipt_id, row.get("site_code"))
            )
        matched = [
            o
            for o in obligations.values()
            if o.get("case_ref") == row.get("case_ref")
            and o.get("site_code") == row.get("site_code")
            and o.get("notice_ref") == row.get("notice_ref")
        ]
        if not matched:
            raise ValueError(
                "Receipt %s field notice_ref: no obligation exists for case %r, site %r "
                "and this notice; author the roster row first."
                % (receipt_id, row.get("case_ref"), row.get("site_code"))
            )
        if any(o.get("delivery_state") != "delivered" for o in matched):
            raise ValueError(
                "Receipt %s field notice_ref: only a delivered obligation can support an "
                "acknowledgment; %r was not delivered."
                % (receipt_id, row.get("notice_ref"))
            )
        if (row.get("lot_code") or "").strip() != (case.get("subject_lot") or "").strip():
            raise ValueError(
                "Receipt %s field lot_code: must equal the case subject lot %r."
                % (receipt_id, case.get("subject_lot"))
            )
        if (row.get("serials") or "").strip() != (
            case.get("serial_range") or ""
        ).strip():
            raise ValueError(
                "Receipt %s field serials: must equal the case serial range %r."
                % (receipt_id, case.get("serial_range"))
            )
        if row.get("status") != "acknowledged":
            raise ValueError(
                "Receipt %s field status: this desk stores only 'acknowledged'." % receipt_id
            )
        if row.get("voided_on") is not None and not (row.get("voided_reason") or "").strip():
            raise ValueError(
                "Receipt %s field voided_reason: a retired receipt needs a non-empty "
                "reason." % receipt_id
            )

    for receipt_id, prior in (before.get("receipts") or {}).items():
        current = receipts.get(receipt_id)
        if current is None:
            raise ValueError(
                "Receipt %s is retained, never deleted; retire it with voided_on and "
                "voided_reason instead." % receipt_id
            )
        for field in (
            "case_ref",
            "site_code",
            "notice_ref",
            "acknowledged_on",
            "lot_code",
            "serials",
            "status",
            "recorded_at",
        ):
            if current.get(field) != prior.get(field):
                raise ValueError(
                    "Receipt %s field %s is immutable; retire the row and record a "
                    "replacement instead of editing %r."
                    % (receipt_id, field, prior.get(field))
                )
        if prior.get("voided_on") is not None and current.get("voided_on") != prior.get(
            "voided_on"
        ):
            raise ValueError(
                "Receipt %s field voided_on is already set to %r and cannot be "
                "rewritten." % (receipt_id, prior.get("voided_on"))
            )
        if prior.get("superseded_by") is not None and current.get(
            "superseded_by"
        ) != prior.get("superseded_by"):
            raise ValueError(
                "Receipt %s field superseded_by is already set to %r and cannot be "
                "rewritten." % (receipt_id, prior.get("superseded_by"))
            )


TOOL_CLASS = SupplyReceipts

DATABASE_SCHEMA = [
    ContainmentCase,
    SuspensionObligation,
    AcknowledgmentReceipt,
    SiteMasterRecord,
    MainModel,
]
