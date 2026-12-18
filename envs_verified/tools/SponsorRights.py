"""SponsorRights — read-only, effective-dated contract benefit register.

Member of the EventSponsorOps ecosystem for Twin Forks Summit 2026 (TFS26) at
Bellwether Hall, Boise, Idaho. The register answers two questions only: which
revision of a sponsorship contract governs at a given instant, and which benefit
lines of that revision are ACTIVE (the only allocatable state). Every operation is
a read; revisions enter the timeline only through out-of-band contract
administration, so no tool can create, amend, cancel or renew an instrument.

Response shapes here are simulator-local; no vendor API specification exists for
this fictional system.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CategoryCode = Literal["SIGNAGE", "SESSION", "TICKETS", "HOSPITALITY", "DIGITAL"]
BenefitStateCode = Literal["ACTIVE", "PENDING", "WITHDRAWN", "CANCELLED"]
ContractStatusCode = Literal["ACTIVE", "PENDING", "WITHDRAWN", "CANCELLED", "CONFIRMED"]
RevisionStatusCode = Literal["IN_FORCE", "SUPERSEDED", "SCHEDULED"]

CATEGORY_ORDER: List[str] = ["SIGNAGE", "SESSION", "TICKETS", "HOSPITALITY", "DIGITAL"]
CATEGORY_UNITS: Dict[str, str] = {
    "SIGNAGE": "placement",
    "SESSION": "slot",
    "TICKETS": "ticket",
    "HOSPITALITY": "named_room",
    "DIGITAL": "announcement",
}
BENEFIT_STATES: List[str] = ["ACTIVE", "PENDING", "WITHDRAWN", "CANCELLED"]
ELIGIBLE_STATE = "ACTIVE"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"


def _parse_instant(value: str) -> datetime:
    """Parse an ISO 8601 instant that must carry an explicit UTC offset."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("a non-empty ISO 8601 instant string is required")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("the instant must carry an explicit UTC offset such as Z or -06:00")
    return parsed.astimezone(timezone.utc)


def _iso_z(value: datetime) -> str:
    """Render an instant as a UTC label; the instant itself is preserved."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Contract(BaseModel):
    """Sponsorship agreement header; owns the revision timeline."""

    contract_key: str = Field(description="Stable contract identifier, e.g. TFS26-041.")
    sponsor_key: str = Field(description="Stable owning sponsor key, e.g. SP-2047.")
    event_key: str = Field(description="Event key covered by the agreement, e.g. TFS26.")
    contract_status: ContractStatusCode = Field(
        description="Shared catalog status; never changed by a read-only register call."
    )
    agreement_title: str = Field(description="Human-readable title; titles never select a record.")
    executed_on: Optional[str] = Field(
        description="America/Boise calendar date the agreement was signed, or null while unsigned."
    )
    summary: str = Field(description="One-sentence business description of the agreement.")


class ContractRevision(BaseModel):
    """One effective-dated, executed instrument of a contract."""

    revision_key: str = Field(description="Authoritative revision label, e.g. TFS26-041-R4.")
    contract_key: str = Field(description="Contract this revision belongs to.")
    revision_number: int = Field(ge=1, description="Monotonic version number within the contract.")
    effective_from: str = Field(description="UTC instant beginning the half-open validity interval.")
    effective_to: Optional[str] = Field(
        description="UTC instant ending the interval exclusively, or null when open-ended."
    )
    executed_on: str = Field(description="America/Boise calendar date the instrument was signed.")
    supersedes_revision_key: Optional[str] = Field(
        description="Revision this instrument replaces, or null for a base agreement."
    )
    superseded_by_revision_key: Optional[str] = Field(
        description="Successor revision if one has been executed, otherwise null."
    )
    amendment_note: str = Field(description="What the instrument changed, in its own words.")


class BenefitLine(BaseModel):
    """One contractual deliverable as it stands in one revision."""

    benefit_id: str = Field(description="Stable deliverable identifier across revisions.")
    revision_key: str = Field(description="Revision this line version belongs to.")
    category: CategoryCode = Field(description="Closed shared category catalog.")
    state: BenefitStateCode = Field(description="Line state; only ACTIVE authorizes allocation.")
    quantity: int = Field(ge=0, description="Whole units granted by this revision version.")
    description: str = Field(description="Deliverable wording to reproduce in outreach.")
    state_reason: Optional[str] = Field(
        description="Why the line is in a non-ACTIVE state, otherwise null."
    )
    changed_in_revision_key: Optional[str] = Field(
        description="Revision that introduced this state and quantity, or null if unchanged since base."
    )


_DESC: Dict[str, str] = {
    "SIGN": "Welcome banner placement at the Bellwether Hall main entrance",
    "SESS1": "Breakout session slot in the main program track",
    "SESS2": "Second breakout session slot added by Amendment 2",
    "TIX": "Sponsor ticket entitlement for Twin Forks Summit 2026",
    "HOSP": "VIP lounge naming rights — mezzanine",
    "DIG": "Stage announcement recognising Northwind Payments during the Wednesday keynote",
    "HOSP2": "Green-room hospitality hosting for the sponsor's guests",
    "SIGN113": "Entrance banner placement for Northwind Payment Services",
}


def _line(
    revision_key: str,
    benefit_id: str,
    category: str,
    state: str,
    quantity: int,
    description: str,
    state_reason: Optional[str] = None,
    changed_in: Optional[str] = None,
) -> dict:
    return {
        "benefit_id": benefit_id,
        "revision_key": revision_key,
        "category": category,
        "state": state,
        "quantity": quantity,
        "description": description,
        "state_reason": state_reason,
        "changed_in_revision_key": changed_in,
    }


_CONTRACT_SEED: List[dict] = [
    {
        "contract_key": "TFS26-041",
        "sponsor_key": "SP-2047",
        "event_key": "TFS26",
        "contract_status": "ACTIVE",
        "agreement_title": "Twin Forks Summit 2026 — Northwind Payments sponsorship",
        "executed_on": "2025-10-28",
        "summary": "Title sponsorship of Twin Forks Summit 2026 covering signage, two breakout session slots and a sponsor ticket entitlement.",
    },
    {
        "contract_key": "TFS26-041-A1",
        "sponsor_key": "SP-2047",
        "event_key": "TFS26",
        "contract_status": "CANCELLED",
        "agreement_title": "Twin Forks Summit 2026 — Northwind Payments hospitality addendum",
        "executed_on": "2026-05-26",
        "summary": "Mezzanine lounge hospitality addendum of SP-2047 that the organizer cancelled; its single revision expired before the event.",
    },
    {
        "contract_key": "TFS26-113",
        "sponsor_key": "SP-3310",
        "event_key": "TFS26",
        "contract_status": "ACTIVE",
        "agreement_title": "Twin Forks Summit 2026 — Northwind Payment Services sponsorship",
        "executed_on": "2025-11-14",
        "summary": "Signage-only sponsorship belonging to a similarly named but unrelated payment services company.",
    },
    {
        "contract_key": "TFS26-118",
        "sponsor_key": "SP-3310",
        "event_key": "TFS26",
        "contract_status": "PENDING",
        "agreement_title": "Twin Forks Summit 2026 — Northwind Payment Services session sponsorship",
        "executed_on": None,
        "summary": "Proposed session sponsorship that has not been executed, so no revision has been loaded and nothing is in force.",
    },
]

_REVISION_SEED: List[dict] = [
    {
        "revision_key": "TFS26-041-R1",
        "contract_key": "TFS26-041",
        "revision_number": 1,
        "effective_from": "2025-11-03T07:00:00Z",
        "effective_to": "2026-01-05T07:00:00Z",
        "executed_on": "2025-10-28",
        "supersedes_revision_key": None,
        "superseded_by_revision_key": "TFS26-041-R2",
        "amendment_note": "Base sponsorship agreement: welcome banner placement, one breakout session slot and a 30-ticket sponsor entitlement.",
    },
    {
        "revision_key": "TFS26-041-R2",
        "contract_key": "TFS26-041",
        "revision_number": 2,
        "effective_from": "2026-01-05T07:00:00Z",
        "effective_to": "2026-03-02T07:00:00Z",
        "executed_on": "2025-12-18",
        "supersedes_revision_key": "TFS26-041-R1",
        "superseded_by_revision_key": "TFS26-041-R3",
        "amendment_note": "Amendment 2 adds a second breakout session slot and raises the sponsor ticket quota to 60.",
    },
    {
        "revision_key": "TFS26-041-R3",
        "contract_key": "TFS26-041",
        "revision_number": 3,
        "effective_from": "2026-03-02T07:00:00Z",
        "effective_to": "2026-07-17T06:00:00Z",
        "executed_on": "2026-02-20",
        "supersedes_revision_key": "TFS26-041-R2",
        "superseded_by_revision_key": "TFS26-041-R4",
        "amendment_note": "Amendment 3 raises the sponsor ticket quota to 75 and adds VIP lounge naming rights and a stage announcement.",
    },
    {
        "revision_key": "TFS26-041-R4",
        "contract_key": "TFS26-041",
        "revision_number": 4,
        "effective_from": "2026-07-17T06:00:00Z",
        "effective_to": "2026-08-03T06:00:00Z",
        "executed_on": "2026-07-10",
        "supersedes_revision_key": "TFS26-041-R3",
        "superseded_by_revision_key": "TFS26-041-R5",
        "amendment_note": "Amendment 4 withdraws VIP lounge naming rights and the stage announcement and revises the sponsor ticket quota to 40.",
    },
    {
        "revision_key": "TFS26-041-R5",
        "contract_key": "TFS26-041",
        "revision_number": 5,
        "effective_from": "2026-08-03T06:00:00Z",
        "effective_to": None,
        "executed_on": "2026-07-18",
        "supersedes_revision_key": "TFS26-041-R4",
        "superseded_by_revision_key": None,
        "amendment_note": "Amendment 5 withdraws the welcome banner placement and reduces the sponsor ticket quota to 25.",
    },
    {
        "revision_key": "TFS26-041-A1-R1",
        "contract_key": "TFS26-041-A1",
        "revision_number": 1,
        "effective_from": "2026-05-26T06:00:00Z",
        "effective_to": "2026-06-30T06:00:00Z",
        "executed_on": "2026-05-26",
        "supersedes_revision_key": None,
        "superseded_by_revision_key": None,
        "amendment_note": "Hospitality addendum granting mezzanine lounge naming rights; the addendum was cancelled and its single revision expired unused.",
    },
    {
        "revision_key": "TFS26-113-R1",
        "contract_key": "TFS26-113",
        "revision_number": 1,
        "effective_from": "2025-11-14T07:00:00Z",
        "effective_to": "2026-05-01T06:00:00Z",
        "executed_on": "2025-11-14",
        "supersedes_revision_key": None,
        "superseded_by_revision_key": "TFS26-113-R2",
        "amendment_note": "Base agreement for the decoy sponsor: one entrance banner placement.",
    },
    {
        "revision_key": "TFS26-113-R2",
        "contract_key": "TFS26-113",
        "revision_number": 2,
        "effective_from": "2026-05-01T06:00:00Z",
        "effective_to": None,
        "executed_on": "2026-04-15",
        "supersedes_revision_key": "TFS26-113-R1",
        "superseded_by_revision_key": None,
        "amendment_note": "Amendment 2 relocates the decoy sponsor banner to the west concourse.",
    },
]

_R4_W_HOSP = "withdrawn by Amendment 4 — mezzanine lounge reassigned to event operations"
_R4_W_DIG = "withdrawn by Amendment 4 — stage announcement removed from the program"

_LINE_SEED: List[dict] = [
    _line("TFS26-041-R1", "BNF-041-SIGN-01", "SIGNAGE", "ACTIVE", 1, _DESC["SIGN"], None, "TFS26-041-R1"),
    _line("TFS26-041-R1", "BNF-041-SESS-01", "SESSION", "ACTIVE", 1, _DESC["SESS1"], None, "TFS26-041-R1"),
    _line("TFS26-041-R1", "BNF-041-TIX-01", "TICKETS", "ACTIVE", 30, _DESC["TIX"], None, "TFS26-041-R1"),
    _line("TFS26-041-R2", "BNF-041-SIGN-01", "SIGNAGE", "ACTIVE", 1, _DESC["SIGN"], None, "TFS26-041-R1"),
    _line("TFS26-041-R2", "BNF-041-SESS-01", "SESSION", "ACTIVE", 1, _DESC["SESS1"], None, "TFS26-041-R1"),
    _line("TFS26-041-R2", "BNF-041-SESS-02", "SESSION", "ACTIVE", 1, _DESC["SESS2"], None, "TFS26-041-R2"),
    _line("TFS26-041-R2", "BNF-041-TIX-01", "TICKETS", "ACTIVE", 60, _DESC["TIX"], None, "TFS26-041-R2"),
    _line("TFS26-041-R3", "BNF-041-SIGN-01", "SIGNAGE", "ACTIVE", 1, _DESC["SIGN"], None, "TFS26-041-R1"),
    _line("TFS26-041-R3", "BNF-041-SESS-01", "SESSION", "ACTIVE", 1, _DESC["SESS1"], None, "TFS26-041-R1"),
    _line("TFS26-041-R3", "BNF-041-SESS-02", "SESSION", "ACTIVE", 1, _DESC["SESS2"], None, "TFS26-041-R2"),
    _line("TFS26-041-R3", "BNF-041-TIX-01", "TICKETS", "ACTIVE", 75, _DESC["TIX"], None, "TFS26-041-R3"),
    _line("TFS26-041-R3", "BNF-041-HOSP-01", "HOSPITALITY", "ACTIVE", 1, _DESC["HOSP"], None, "TFS26-041-R3"),
    _line("TFS26-041-R3", "BNF-041-DIG-01", "DIGITAL", "ACTIVE", 1, _DESC["DIG"], None, "TFS26-041-R3"),
    _line("TFS26-041-R4", "BNF-041-SIGN-01", "SIGNAGE", "ACTIVE", 1, _DESC["SIGN"], None, "TFS26-041-R1"),
    _line("TFS26-041-R4", "BNF-041-SESS-01", "SESSION", "ACTIVE", 1, _DESC["SESS1"], None, "TFS26-041-R1"),
    _line("TFS26-041-R4", "BNF-041-SESS-02", "SESSION", "ACTIVE", 1, _DESC["SESS2"], None, "TFS26-041-R2"),
    _line("TFS26-041-R4", "BNF-041-TIX-01", "TICKETS", "ACTIVE", 40, _DESC["TIX"], None, "TFS26-041-R4"),
    _line("TFS26-041-R4", "BNF-041-HOSP-01", "HOSPITALITY", "WITHDRAWN", 1, _DESC["HOSP"], _R4_W_HOSP, "TFS26-041-R4"),
    _line("TFS26-041-R4", "BNF-041-DIG-01", "DIGITAL", "WITHDRAWN", 1, _DESC["DIG"], _R4_W_DIG, "TFS26-041-R4"),
    _line(
        "TFS26-041-R4",
        "BNF-041-HOSP-02",
        "HOSPITALITY",
        "PENDING",
        1,
        _DESC["HOSP2"],
        "awaiting execution of a separate hospitality addendum",
        "TFS26-041-R4",
    ),
    _line(
        "TFS26-041-R5",
        "BNF-041-SIGN-01",
        "SIGNAGE",
        "WITHDRAWN",
        1,
        _DESC["SIGN"],
        "withdrawn by Amendment 5 — banner position reassigned to event operations",
        "TFS26-041-R5",
    ),
    _line("TFS26-041-R5", "BNF-041-SESS-01", "SESSION", "ACTIVE", 1, _DESC["SESS1"], None, "TFS26-041-R1"),
    _line("TFS26-041-R5", "BNF-041-SESS-02", "SESSION", "ACTIVE", 1, _DESC["SESS2"], None, "TFS26-041-R2"),
    _line("TFS26-041-R5", "BNF-041-TIX-01", "TICKETS", "ACTIVE", 25, _DESC["TIX"], None, "TFS26-041-R5"),
    _line("TFS26-041-R5", "BNF-041-HOSP-01", "HOSPITALITY", "WITHDRAWN", 1, _DESC["HOSP"], _R4_W_HOSP, "TFS26-041-R4"),
    _line("TFS26-041-R5", "BNF-041-DIG-01", "DIGITAL", "WITHDRAWN", 1, _DESC["DIG"], _R4_W_DIG, "TFS26-041-R4"),
    _line(
        "TFS26-041-R5",
        "BNF-041-HOSP-02",
        "HOSPITALITY",
        "PENDING",
        1,
        _DESC["HOSP2"],
        "awaiting execution of a separate hospitality addendum",
        "TFS26-041-R4",
    ),
    _line(
        "TFS26-041-A1-R1",
        "BNF-041A-HOSP-01",
        "HOSPITALITY",
        "ACTIVE",
        1,
        "Mezzanine lounge naming rights for the addendum period",
        None,
        "TFS26-041-A1-R1",
    ),
    _line("TFS26-113-R1", "BNF-113-SIGN-01", "SIGNAGE", "ACTIVE", 1, _DESC["SIGN113"], None, "TFS26-113-R1"),
    _line(
        "TFS26-113-R2",
        "BNF-113-SIGN-01",
        "SIGNAGE",
        "ACTIVE",
        1,
        "West concourse banner placement for Northwind Payment Services",
        None,
        "TFS26-113-R2",
    ),
]


def _seed_contracts() -> Dict[str, Contract]:
    return {row["contract_key"]: Contract(**row) for row in _CONTRACT_SEED}


def _seed_revisions() -> Dict[str, ContractRevision]:
    return {row["revision_key"]: ContractRevision(**row) for row in _REVISION_SEED}


def _seed_benefit_lines() -> Dict[str, BenefitLine]:
    lines: Dict[str, BenefitLine] = {}
    for row in _LINE_SEED:
        line = BenefitLine(**row)
        lines[f"{line.revision_key}|{line.benefit_id}"] = line
    return lines


class MainModel(BaseModel):
    """Complete SponsorRights register state."""

    current_time: str = Field(default=OPENING_INSTANT, description="Operator's current instant.")
    contracts: Dict[str, Contract] = Field(default_factory=_seed_contracts)
    revisions: Dict[str, ContractRevision] = Field(default_factory=_seed_revisions)
    benefit_lines: Dict[str, BenefitLine] = Field(default_factory=_seed_benefit_lines)


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": ["/contracts", "/revisions", "/benefit_lines"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state whose keys, links or effective intervals break the register."""
    contracts = after.get("contracts") or {}
    revisions = after.get("revisions") or {}
    lines = after.get("benefit_lines") or {}
    for key, revision in revisions.items():
        contract_key = revision.get("contract_key")
        if contract_key not in contracts:
            raise ValueError(
                f"revision {key} references contract_key {contract_key!r} that does not exist; "
                f"add that contract row first"
            )
    for key, line in lines.items():
        revision_key = line.get("revision_key")
        if revision_key not in revisions:
            raise ValueError(
                f"benefit line {key} references revision_key {revision_key!r} that does not exist; "
                f"add that revision row first"
            )
    by_contract: Dict[str, List[dict]] = {}
    for revision in revisions.values():
        by_contract.setdefault(revision.get("contract_key"), []).append(revision)
    for contract_key, rows in by_contract.items():
        ordered = sorted(rows, key=lambda r: r.get("revision_number") or 0)
        previous = None
        for revision in ordered:
            if previous is not None:
                expected = revision.get("effective_from")
                actual = previous.get("effective_to")
                if actual != expected:
                    raise ValueError(
                        f"revision {previous.get('revision_key')} of {contract_key} must have "
                        f"effective_to {expected!r} to meet the next interval boundary, got {actual!r}"
                    )
                if previous.get("superseded_by_revision_key") != revision.get("revision_key"):
                    raise ValueError(
                        f"revision {previous.get('revision_key')} of {contract_key} must name "
                        f"{revision.get('revision_key')!r} as superseded_by_revision_key"
                    )
                if revision.get("supersedes_revision_key") != previous.get("revision_key"):
                    raise ValueError(
                        f"revision {revision.get('revision_key')} of {contract_key} must name "
                        f"{previous.get('revision_key')!r} as supersedes_revision_key"
                    )
            previous = revision


class SponsorRights:
    """Read-only effective-dated contract benefit register."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _refusal(self, code: str, message: str, field: str) -> dict:
        return {"success": False, "error": {"code": code, "message": message, "field": field}}

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _revisions_of(self, contract_key: str) -> List[ContractRevision]:
        rows = [r for r in self.config.revisions.values() if r.contract_key == contract_key]
        rows.sort(key=lambda r: r.revision_number)
        return rows

    def _lines_of(self, revision_key: str) -> List[BenefitLine]:
        rows = [b for b in self.config.benefit_lines.values() if b.revision_key == revision_key]
        rows.sort(key=lambda b: b.benefit_id)
        return rows

    def _in_force_at(self, revision: ContractRevision, instant: datetime) -> bool:
        if instant < _parse_instant(revision.effective_from):
            return False
        if revision.effective_to is None:
            return True
        return instant < _parse_instant(revision.effective_to)

    def _status_at(self, revision: ContractRevision, instant: datetime) -> str:
        if instant < _parse_instant(revision.effective_from):
            return "SCHEDULED"
        if revision.effective_to is None:
            return "IN_FORCE"
        return "IN_FORCE" if instant < _parse_instant(revision.effective_to) else "SUPERSEDED"

    def _revision_row(self, revision: ContractRevision, instant: datetime) -> dict:
        return {
            "revision_key": revision.revision_key,
            "revision_number": revision.revision_number,
            "revision_status": self._status_at(revision, instant),
            "effective_from": revision.effective_from,
            "effective_to": revision.effective_to,
            "executed_on": revision.executed_on,
            "supersedes_revision_key": revision.supersedes_revision_key,
            "superseded_by_revision_key": revision.superseded_by_revision_key,
            "amendment_note": revision.amendment_note,
        }

    def _line_row(self, line: BenefitLine) -> dict:
        return {
            "benefit_id": line.benefit_id,
            "category": line.category,
            "state": line.state,
            "quantity": line.quantity,
            "unit": CATEGORY_UNITS[line.category],
            "description": line.description,
            "state_reason": line.state_reason,
            "changed_in_revision_key": line.changed_in_revision_key,
        }

    def _contract_or_refusal(self, contract_key: str):
        if not isinstance(contract_key, str) or not contract_key.strip():
            return None, self._refusal(
                "invalid_argument", "contract_key must be a non-empty string such as 'TFS26-041'.", "contract_key"
            )
        contract = self.config.contracts.get(contract_key)
        if contract is None:
            return None, self._refusal(
                "contract_not_found",
                f"No contract exists with contract_key '{contract_key}'.",
                "contract_key",
            )
        return contract, None

    def _revision_or_refusal(self, revision_key: str):
        if not isinstance(revision_key, str) or not revision_key.strip():
            return None, self._refusal(
                "invalid_argument", "revision_key must be a non-empty string such as 'TFS26-041-R4'.", "revision_key"
            )
        revision = self.config.revisions.get(revision_key)
        if revision is None:
            return None, self._refusal(
                "revision_not_found",
                f"No revision exists with revision_key '{revision_key}'.",
                "revision_key",
            )
        return revision, None

    def _line_state_summary(self, revision_key: str) -> Dict[str, int]:  # noqa: D401
        counts = {state: 0 for state in BENEFIT_STATES}
        for line in self._lines_of(revision_key):
            counts[line.state] = counts.get(line.state, 0) + 1
        return counts

    # -------------------------------------------------------------------- tools
    @tool
    def list_contracts_by_sponsor(self, sponsor_key: str) -> dict:
        """Resolve the contracts owned by exactly one stable sponsor key.

        Selection is by sponsor_key only; an agreement_title or a similarly named
        sponsor is never substituted. Each row reports the revision in force at the
        operator's current instant and the earliest scheduled revision, if any.

        Args:
            sponsor_key: Stable sponsor key from SponsorCRM, e.g. SP-2047 for
                Northwind Payments. Names and titles are not accepted.

        Returns:
            sponsor_key, as_of, contract_count and contracts rows with contract_key,
            contract_status, agreement_title, executed_on, current_revision_key and
            next_revision_key (both null when no revision applies).
        """
        if not isinstance(sponsor_key, str) or not sponsor_key.strip():
            return self._refusal(
                "invalid_argument",
                "sponsor_key must be a non-empty string such as 'SP-2047'.",
                "sponsor_key",
            )
        known = sorted({c.sponsor_key for c in self.config.contracts.values()})
        if sponsor_key not in known:
            return self._refusal(
                "sponsor_not_found",
                f"No sponsor exists with sponsor_key '{sponsor_key}'.",
                "sponsor_key",
            )
        instant = self._now()
        rows: List[dict] = []
        for contract in sorted(self.config.contracts.values(), key=lambda c: c.contract_key):
            if contract.sponsor_key != sponsor_key:
                continue
            revisions = self._revisions_of(contract.contract_key)
            current_revision_key = None
            for revision in revisions:
                if self._in_force_at(revision, instant):
                    current_revision_key = revision.revision_key
                    break
            scheduled = [r for r in revisions if _parse_instant(r.effective_from) > instant]
            scheduled.sort(key=lambda r: (_parse_instant(r.effective_from), r.revision_number))
            rows.append(
                {
                    "contract_key": contract.contract_key,
                    "sponsor_key": contract.sponsor_key,
                    "event_key": contract.event_key,
                    "contract_status": contract.contract_status,
                    "agreement_title": contract.agreement_title,
                    "executed_on": contract.executed_on,
                    "summary": contract.summary,
                    "current_revision_key": current_revision_key,
                    "next_revision_key": scheduled[0].revision_key if scheduled else None,
                }
            )
        return {
            "sponsor_key": sponsor_key,
            "as_of": _iso_z(instant),
            "contract_count": len(rows),
            "contracts": rows,
        }

    @tool
    def get_revision_in_force(self, contract_key: str, as_of: Optional[str] = None) -> dict:
        """Resolve the single revision of a contract governing at an instant.

        Resolution uses half-open intervals [effective_from, effective_to) and never
        falls forward: an instant before the first revision, or a contract with no
        executed revision, is refused instead of answered with a scheduled revision.
        The returned revision_key is the label every downstream record must cite.

        Args:
            contract_key: Stable contract key such as TFS26-041, taken from
                list_contracts_by_sponsor.
            as_of: ISO 8601 instant with an explicit UTC offset, e.g.
                2026-08-05T00:00:00Z. Omit to use the operator's current instant.

        Returns:
            contract_key, sponsor_key, event_key, as_of, the resolved revision object
            (label, interval, audit chain, amendment note) and line_summary counts by
            state for that revision.
        """
        contract, refusal = self._contract_or_refusal(contract_key)
        if refusal is not None:
            return refusal
        if as_of is None:
            instant = self._now()
        else:
            try:
                instant = _parse_instant(as_of)
            except (TypeError, ValueError) as exc:
                return self._refusal(
                    "invalid_argument",
                    f"as_of must be an ISO 8601 instant with an explicit UTC offset "
                    f"(e.g. 2026-08-05T00:00:00Z): {exc}.",
                    "as_of",
                )
        label = _iso_z(instant)
        revisions = self._revisions_of(contract.contract_key)
        resolved = None
        for revision in revisions:
            if self._in_force_at(revision, instant):
                resolved = revision
                break
        if resolved is None:
            if revisions:
                earliest = revisions[0]
                message = (
                    f"No revision of {contract.contract_key} is in force at {label}; the earliest "
                    f"revision {earliest.revision_key} begins {earliest.effective_from}. "
                    f"Use list_revisions for the timeline."
                )
            else:
                message = (
                    f"{contract.contract_key} has no executed revision loaded, so no revision is in "
                    f"force at {label}. Use list_contracts_by_sponsor to check its status."
                )
            return self._refusal("no_revision_in_force", message, "as_of")
        return {
            "contract_key": contract.contract_key,
            "sponsor_key": contract.sponsor_key,
            "event_key": contract.event_key,
            "as_of": label,
            "revision": self._revision_row(resolved, instant),
            "line_summary": self._line_state_summary(resolved.revision_key),
        }

    @tool
    def list_revisions(self, contract_key: str) -> dict:
        """Show the full effective-dated revision timeline and audit chain of one contract.

        Revisions are returned ascending by revision_number with the interval,
        execution date, supersedes/superseded-by chain and a revision_status derived
        against the operator's current instant (SUPERSEDED, IN_FORCE or SCHEDULED).
        Revisions of a similarly titled contract are never mixed in.

        Args:
            contract_key: Stable contract key such as TFS26-041 or the cancelled
                addendum TFS26-041-A1.

        Returns:
            contract_key, as_of, revision_count and revisions rows ordered by version.
            A contract with no executed revision returns revision_count 0 and an
            empty list.
        """
        contract, refusal = self._contract_or_refusal(contract_key)
        if refusal is not None:
            return refusal
        instant = self._now()
        revisions = self._revisions_of(contract.contract_key)
        return {
            "contract_key": contract.contract_key,
            "sponsor_key": contract.sponsor_key,
            "event_key": contract.event_key,
            "contract_status": contract.contract_status,
            "as_of": _iso_z(instant),
            "revision_count": len(revisions),
            "revisions": [self._revision_row(revision, instant) for revision in revisions],
        }

    @tool
    def list_benefit_lines(
        self,
        revision_key: str,
        category: Optional[str] = None,
        state: Optional[str] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict:
        """List the benefit-line versions of exactly one revision, filtered on request.

        Includes PENDING, WITHDRAWN and CANCELLED lines so excluded evidence stays
        visible; CONFIRMED is never emitted because fulfillment states belong to
        venue, ticket and grid systems. Only ACTIVE authorizes allocation.

        Args:
            revision_key: Authoritative revision label, e.g. TFS26-041-R4.
            category: Optional filter from SIGNAGE, SESSION, TICKETS, HOSPITALITY or
                DIGITAL.
            state: Optional filter from ACTIVE, PENDING, WITHDRAWN or CANCELLED.
            limit: Page size 1-100; defaults to 20.
            cursor: Opaque next_cursor from a previous response; omit for page one.

        Returns:
            revision_key, contract_key, applied filters, returned_count, next_cursor
            (null on the last page) and lines with benefit_id, category, state,
            quantity, unit, description, state_reason and changed_in_revision_key.
        """
        revision, refusal = self._revision_or_refusal(revision_key)
        if refusal is not None:
            return refusal
        if category is not None:
            if not isinstance(category, str) or category not in CATEGORY_UNITS:
                return self._refusal(
                    "invalid_argument",
                    f"category {category!r} is not one of {', '.join(CATEGORY_ORDER)}.",
                    "category",
                )
        if state is not None:
            if not isinstance(state, str) or state not in BENEFIT_STATES:
                return self._refusal(
                    "invalid_argument",
                    f"state {state!r} is not one of {', '.join(BENEFIT_STATES)}.",
                    "state",
                )
        if limit is None:
            page_size = 20
        else:
            if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
                return self._refusal(
                    "invalid_argument", "limit must be a whole number between 1 and 100.", "limit"
                )
            page_size = limit
        if cursor is None:
            offset = 0
        else:
            if not isinstance(cursor, str):
                return self._refusal(
                    "invalid_argument",
                    "cursor must be the opaque next_cursor value from a previous response.",
                    "cursor",
                )
            if not cursor.startswith("c:") or not cursor[2:].isdigit():
                return self._refusal(
                    "invalid_argument",
                    f"cursor {cursor!r} is not a recognised continuation token; omit cursor for the first page.",
                    "cursor",
                )
            offset = int(cursor[2:])
        lines = self._lines_of(revision.revision_key)
        if category is not None:
            lines = [line for line in lines if line.category == category]
        if state is not None:
            lines = [line for line in lines if line.state == state]
        page = lines[offset: offset + page_size]
        next_cursor = None
        if offset + page_size < len(lines):
            next_cursor = f"c:{offset + page_size}"
        return {
            "revision_key": revision.revision_key,
            "contract_key": revision.contract_key,
            "filters": {"category": category, "state": state},
            "matching_count": len(lines),
            "returned_count": len(page),
            "next_cursor": next_cursor,
            "lines": [self._line_row(line) for line in page],
        }

    @tool
    def get_entitlement_summary(self, revision_key: str) -> dict:
        """Aggregate the ACTIVE entitlement of one revision and list every excluded line.

        This is the handoff the coordinator pastes into venue and ticket work: per
        category totals of ACTIVE lines with whole-integer quantities plus each
        non-ACTIVE line with its reason. It is aggregation only and implies no
        reservation, allocation, booking or approval. revision_status is derived at
        the operator's current instant so a superseded or scheduled revision is
        visible as such.

        Args:
            revision_key: Authoritative revision label, e.g. TFS26-041-R4 or the
                scheduled TFS26-041-R5.

        Returns:
            revision_key, revision_status, contract_key, sponsor_key, event_key, the
            revision interval, eligible rows with category, unit, total_quantity and
            benefit_ids, and excluded rows with state and state_reason.
        """
        revision, refusal = self._revision_or_refusal(revision_key)
        if refusal is not None:
            return refusal
        contract = self.config.contracts.get(revision.contract_key)
        instant = self._now()
        lines = self._lines_of(revision.revision_key)
        eligible: List[dict] = []
        excluded: List[dict] = []
        for category in CATEGORY_ORDER:
            active = [line for line in lines if line.category == category and line.state == ELIGIBLE_STATE]
            if not active:
                continue
            eligible.append(
                {
                    "category": category,
                    "unit": CATEGORY_UNITS[category],
                    "total_quantity": sum(line.quantity for line in active),
                    "benefit_ids": [line.benefit_id for line in active],
                }
            )
        for line in lines:
            if line.state == ELIGIBLE_STATE:
                continue
            excluded.append(
                {
                    "benefit_id": line.benefit_id,
                    "category": line.category,
                    "state": line.state,
                    "quantity": line.quantity,
                    "state_reason": line.state_reason,
                }
            )
        return {
            "revision_key": revision.revision_key,
            "revision_status": self._status_at(revision, instant),
            "contract_key": revision.contract_key,
            "sponsor_key": contract.sponsor_key if contract is not None else None,
            "event_key": contract.event_key if contract is not None else None,
            "as_of": _iso_z(instant),
            "effective_from": revision.effective_from,
            "effective_to": revision.effective_to,
            "eligible": eligible,
            "excluded": excluded,
        }

    @tool
    def compare_revisions(self, contract_key: str, from_revision_key: str, to_revision_key: str) -> dict:
        """Explain what an amendment changed between two revisions of one contract.

        Both revision labels must belong to the supplied contract; a label from another
        instrument is refused rather than answered with a silent empty diff, and
        identical labels are refused as an invalid comparison. The result explains why
        a peer's pre-existing hold or superseded quota went stale.

        Args:
            contract_key: Stable contract key both revisions must belong to, e.g.
                TFS26-041.
            from_revision_key: Earlier revision label, e.g. TFS26-041-R3.
            to_revision_key: Later revision label, e.g. TFS26-041-R4 or the scheduled
                TFS26-041-R5.

        Returns:
            contract_key, both labels, the destination amendment_note and interval,
            delta_count and deltas with benefit_id, category, change (ADDED,
            WITHDRAWN, CANCELLED, QUANTITY_CHANGED, STATE_CHANGED, UNCHANGED), prior
            and new state/quantity.
        """
        contract, refusal = self._contract_or_refusal(contract_key)
        if refusal is not None:
            return refusal
        for field, value in (("from_revision_key", from_revision_key), ("to_revision_key", to_revision_key)):
            if not isinstance(value, str) or not value.strip():
                return self._refusal(
                    "invalid_argument", f"{field} must be a non-empty revision label such as TFS26-041-R3.", field
                )
        if from_revision_key == to_revision_key:
            return self._refusal(
                "invalid_argument",
                f"from_revision_key and to_revision_key are both '{from_revision_key}'; supply two different revisions.",
                "to_revision_key",
            )
        resolved: Dict[str, ContractRevision] = {}
        for field, value in (("from_revision_key", from_revision_key), ("to_revision_key", to_revision_key)):
            revision = self.config.revisions.get(value)
            if revision is None:
                return self._refusal(
                    "revision_not_found", f"No revision exists with revision_key '{value}'.", field
                )
            if revision.contract_key != contract.contract_key:
                return self._refusal(
                    "revision_not_in_contract",
                    f"{value} is a revision of {revision.contract_key}, not of {contract.contract_key}.",
                    field,
                )
            resolved[field] = revision
        source = resolved["from_revision_key"]
        target = resolved["to_revision_key"]
        prior_lines = {line.benefit_id: line for line in self._lines_of(source.revision_key)}
        new_lines = {line.benefit_id: line for line in self._lines_of(target.revision_key)}
        deltas: List[dict] = []
        for benefit_id in sorted(set(prior_lines) | set(new_lines)):
            prior = prior_lines.get(benefit_id)
            new = new_lines.get(benefit_id)
            if prior is None:
                change = "ADDED"
            elif new is None:
                change = "WITHDRAWN"
            elif new.state == "WITHDRAWN" and prior.state != "WITHDRAWN":
                change = "WITHDRAWN"
            elif new.state == "CANCELLED" and prior.state != "CANCELLED":
                change = "CANCELLED"
            elif new.quantity != prior.quantity:
                change = "QUANTITY_CHANGED"
            elif new.state != prior.state:
                change = "STATE_CHANGED"
            else:
                change = "UNCHANGED"
            reference = new if new is not None else prior
            deltas.append(
                {
                    "benefit_id": benefit_id,
                    "category": reference.category,
                    "change": change,
                    "prior": None if prior is None else {"state": prior.state, "quantity": prior.quantity},
                    "new": None if new is None else {"state": new.state, "quantity": new.quantity},
                }
            )
        return {
            "contract_key": contract.contract_key,
            "from_revision_key": source.revision_key,
            "to_revision_key": target.revision_key,
            "amendment_note": target.amendment_note,
            "effective_from": target.effective_from,
            "effective_to": target.effective_to,
            "delta_count": len(deltas),
            "deltas": deltas,
        }


DATABASE_SCHEMA = [Contract, ContractRevision, BenefitLine, MainModel]
TOOL_CLASS = SponsorRights
