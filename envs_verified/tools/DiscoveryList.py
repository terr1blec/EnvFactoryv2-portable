"""DiscoveryList - disclosure register console for Harlow & Finch LLP.

Metadata-only register of record for the supplemental contract-exhibit disclosure of
one exact (matter_number, cycle_code) composite.  The console records selected and
excluded candidates with their reason codes, dated source references and the
DiscoveryVault verification pointer, then seals and re-reads the register.  It never
mirrors the restricted exhibit vault and offers no enumeration or export surface.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata fallback keeps the module importable
    from zoneinfo import ZoneInfo

    _NY = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY = timezone(timedelta(hours=-4))

# --------------------------------------------------------------------------------------
# Shared closed catalogues and local enums
# --------------------------------------------------------------------------------------

Audience = Literal["OUTSIDE-COUNSEL", "EXPERT-ONLY", "COURT"]
ConfidentialityCode = Literal["CONF-ATT", "CONF-AC", "PUBLIC"]
EntryStatus = Literal["ACTIVE", "VOID"]
ObservedStatus = Literal["ACTIVE", "VOID", "WITHDRAWN"]
ExclusionReason = Literal["SUPERSEDED", "AUDIENCE-MISMATCH", "NO-MATCH"]
CandidateKind = Literal[
    "FOLDER-FILE-VERSION", "FOLDER-POINTER", "MAIL-MESSAGE", "EXHIBIT-REFERENCE"
]
SourceKind = Literal[
    "MAIL-MESSAGE", "MAIL-THREAD", "FOLDER-FILE-VERSION", "FOLDER-POINTER",
    "VAULT-VERIFICATION",
]
VoidReason = Literal[
    "MISTAKEN-REFERENCE", "WRONG-VERSION", "WRONG-AUDIENCE",
    "VERIFICATION-RETRACTED", "SUPERSEDED-BY-CORRECTION",
]
VaultOutcome = Literal["CLEARED", "AUDIENCE-MISMATCH", "NOT-CLEARED", "RETRACTED"]
CycleState = Literal["OPEN", "SEALED"]
SupplementStatus = Literal["READY", "ON_HOLD"]

AUDIENCES = ("OUTSIDE-COUNSEL", "EXPERT-ONLY", "COURT")
CONFIDENTIALITY_CODES = ("CONF-ATT", "CONF-AC", "PUBLIC")
OBSERVED_STATUSES = ("ACTIVE", "VOID", "WITHDRAWN")
EXCLUSION_REASONS = ("SUPERSEDED", "AUDIENCE-MISMATCH", "NO-MATCH")
CANDIDATE_KINDS = (
    "FOLDER-FILE-VERSION", "FOLDER-POINTER", "MAIL-MESSAGE", "EXHIBIT-REFERENCE",
)
SOURCE_KINDS = (
    "MAIL-MESSAGE", "MAIL-THREAD", "FOLDER-FILE-VERSION", "FOLDER-POINTER",
    "VAULT-VERIFICATION",
)
VOID_REASONS = (
    "MISTAKEN-REFERENCE", "WRONG-VERSION", "WRONG-AUDIENCE",
    "VERIFICATION-RETRACTED", "SUPERSEDED-BY-CORRECTION",
)
VAULT_OUTCOMES = ("CLEARED", "AUDIENCE-MISMATCH", "NOT-CLEARED", "RETRACTED")

CLERK = "Register Clerk"
MAX_ENTRIES = 200
MAX_NOTE = 500
WILDCARD_CHARS = ("*", "%", "_", "?")
ENTRY_KEY_RE = re.compile(r"^(SEL|EXC)-\d{4}$")

# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the console's native refusal envelope."""
    envelope: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        envelope["field"] = field
    return {"success": False, "error": envelope}


def _parse_dt(value: object) -> Optional[datetime]:
    """Parse an ISO-8601 date-time that carries an explicit offset."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _parse_date(value: object) -> Optional[date]:
    """Parse a strict YYYY-MM-DD calendar date (round-trip exact)."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _ny_iso(moment: datetime) -> str:
    """Render an instant in the desk's America/New_York offset."""
    return moment.astimezone(_NY).isoformat(timespec="seconds")


def _exact_text_error(value: object, field: str) -> Optional[dict]:
    """Refuse blanks, patterns and wildcards for an exact lookup value."""
    if not isinstance(value, str):
        return _error("INVALID-KEY", "The value must be an exact string.", field)
    if not value.strip():
        return _error("BLANK-KEY", "A blank value cannot be used here.", field)
    if "|" in value:
        return _error("INVALID-KEY", "The value must be an exact string.", field)
    if any(char in value for char in WILDCARD_CHARS):
        return _error(
            "WILDCARD-NOT-PERMITTED",
            "Wildcard and pattern values are not accepted; supply the exact value.",
            field,
        )
    return None


def _opaque_error(value: object, field: str) -> Optional[dict]:
    """Refuse blank or pattern tokens that must be copied verbatim from upstream."""
    return _exact_text_error(value, field)


# --------------------------------------------------------------------------------------
# Entities
# --------------------------------------------------------------------------------------


class SourceReference(BaseModel):
    """Dated, typed provenance copied verbatim from counsel mail or folder evidence."""

    kind: SourceKind = Field(
        description="MAIL-MESSAGE, MAIL-THREAD, FOLDER-FILE-VERSION, FOLDER-POINTER "
        "or VAULT-VERIFICATION."
    )
    reference: str = Field(
        min_length=1, max_length=200,
        description="Exact upstream token copied verbatim; never re-derived here.",
    )
    dated: str = Field(
        min_length=10, max_length=10,
        description="Date-only source date, YYYY-MM-DD, inside the cycle window.",
    )


class VerificationReference(BaseModel):
    """The DiscoveryVault verification pointer, outcome token and instant."""

    verification_reference: str = Field(
        min_length=1, max_length=200,
        description="Exact opaque reference returned by DiscoveryVault.",
    )
    outcome: VaultOutcome = Field(
        description="CLEARED, AUDIENCE-MISMATCH, NOT-CLEARED or RETRACTED, stored verbatim."
    )
    verified_at: str = Field(
        min_length=10, max_length=64,
        description="ISO-8601 date-time with offset when the vault verified the exhibit.",
    )


class CorrespondenceWindow(BaseModel):
    """Inclusive date range for cited counsel correspondence."""

    from_date: str = Field(min_length=10, max_length=10, description="First admissible date.")
    to_date: str = Field(min_length=10, max_length=10, description="Last admissible date.")


class SelectedEntry(BaseModel):
    """One candidate cleared for disclosure in a single audience."""

    entry_key: str = Field(pattern=r"^(SEL)-\d{4}$", description="Local key SEL-nnnn.")
    exhibit_reference: str = Field(
        min_length=1, max_length=200,
        description="Opaque exhibit token discovered upstream and verified in the vault.",
    )
    document_version: str = Field(
        min_length=1, max_length=120,
        description="The vault's version identifier for the selected version.",
    )
    document_type: str = Field(
        min_length=1, max_length=120,
        description="Independent business attribute, e.g. Master Services Agreement.",
    )
    execution_date: str = Field(
        min_length=10, max_length=10,
        description="Date-only execution date of the selected document, YYYY-MM-DD.",
    )
    audience: Audience = Field(description="The one audience cleared by this entry.")
    confidentiality_code: ConfidentialityCode = Field(
        description="The one confidentiality code reported by the vault verification."
    )
    vault_verification: Optional[VerificationReference] = Field(
        default=None, description="Vault verification pointer stored verbatim."
    )
    sources: List[SourceReference] = Field(
        default_factory=list, description="At least two dated, typed source references."
    )
    status: EntryStatus = Field(default="ACTIVE", description="ACTIVE or VOID.")
    recorded_at: str = Field(min_length=10, max_length=64, description="Acceptance instant.")
    recorded_by: str = Field(default=CLERK, min_length=1, max_length=120)
    voided_at: Optional[str] = Field(default=None, max_length=64)
    voided_by: Optional[str] = Field(default=None, max_length=120)
    void_reason_code: Optional[VoidReason] = Field(default=None)
    void_note: Optional[str] = Field(default=None, max_length=MAX_NOTE)


class ExcludedEntry(BaseModel):
    """One rejected candidate together with its surviving exclusion reason."""

    entry_key: str = Field(pattern=r"^(EXC)-\d{4}$", description="Local key EXC-nnnn.")
    candidate_kind: CandidateKind = Field(description="Kind of the rejected candidate.")
    candidate_reference: str = Field(
        min_length=1, max_length=200, description="Exact upstream reference the clerk read."
    )
    reason_code: ExclusionReason = Field(
        description="SUPERSEDED, AUDIENCE-MISMATCH or NO-MATCH."
    )
    observed_status: Optional[ObservedStatus] = Field(
        default=None, description="Source status reported upstream, or null."
    )
    vault_verification: Optional[VerificationReference] = Field(
        default=None, description="Verification pointer; required for AUDIENCE-MISMATCH."
    )
    sources: List[SourceReference] = Field(
        default_factory=list, description="At least one dated, typed source reference."
    )
    note: Optional[str] = Field(default=None, max_length=MAX_NOTE)
    status: EntryStatus = Field(default="ACTIVE", description="ACTIVE or VOID.")
    recorded_at: str = Field(min_length=10, max_length=64, description="Acceptance instant.")
    recorded_by: str = Field(default=CLERK, min_length=1, max_length=120)
    voided_at: Optional[str] = Field(default=None, max_length=64)
    voided_by: Optional[str] = Field(default=None, max_length=120)
    void_reason_code: Optional[VoidReason] = Field(default=None)
    void_note: Optional[str] = Field(default=None, max_length=MAX_NOTE)


class DisclosureCycle(BaseModel):
    """The register's unit of work for one supplemental disclosure cycle."""

    matter_number: str = Field(min_length=1, max_length=40)
    matter_caption: str = Field(min_length=1, max_length=240)
    court_name: str = Field(min_length=1, max_length=160)
    jurisdiction: str = Field(min_length=1, max_length=160)
    time_zone: str = Field(min_length=1, max_length=80)
    cycle_code: str = Field(min_length=1, max_length=40)
    correspondence_window: CorrespondenceWindow
    production_due_date: str = Field(min_length=10, max_length=10)
    state: CycleState = Field(default="OPEN", description="OPEN or terminal SEALED.")
    revision: int = Field(default=1, ge=1, description="Monotonic concurrency revision.")
    opened_at: str = Field(min_length=10, max_length=64)
    opened_by: str = Field(default=CLERK, min_length=1, max_length=120)
    sealed_at: Optional[str] = Field(default=None, max_length=64)
    sealed_by: Optional[str] = Field(default=None, max_length=120)
    seal_note: Optional[str] = Field(default=None, max_length=MAX_NOTE)
    supplement_status: Optional[SupplementStatus] = Field(default=None)
    selected_entries: List[SelectedEntry] = Field(default_factory=list)
    excluded_entries: List[ExcludedEntry] = Field(default_factory=list)
    sel_seq: int = Field(default=0, ge=0, description="Last issued SEL sequence number.")
    exc_seq: int = Field(default=0, ge=0, description="Last issued EXC sequence number.")


# --------------------------------------------------------------------------------------
# Opening state (shared dated instant 2026-07-20T14:00:00+00:00 = 10:00 EDT)
# --------------------------------------------------------------------------------------

_OPENING_CYCLES: Dict[str, dict] = {
    "2026-CV-04187|SUPP-2026-07": {
        "matter_number": "2026-CV-04187",
        "matter_caption": "Tessellate Systems, Inc. v. North Quarry Logistics LLC",
        "court_name": "Suffolk Superior Court",
        "jurisdiction": "Boston, Massachusetts, USA",
        "time_zone": "America/New_York",
        "cycle_code": "SUPP-2026-07",
        "correspondence_window": {"from_date": "2026-07-06", "to_date": "2026-07-17"},
        "production_due_date": "2026-07-22",
        "state": "OPEN",
        "revision": 1,
        "opened_at": "2026-07-06T09:00:00-04:00",
        "opened_by": CLERK,
        "sealed_at": None,
        "sealed_by": None,
        "seal_note": None,
        "supplement_status": None,
        "selected_entries": [],
        "excluded_entries": [],
        "sel_seq": 0,
        "exc_seq": 0,
    },
    "2026-CV-04187|SUPP-2026-03": {
        "matter_number": "2026-CV-04187",
        "matter_caption": "Tessellate Systems, Inc. v. North Quarry Logistics LLC",
        "court_name": "Suffolk Superior Court",
        "jurisdiction": "Boston, Massachusetts, USA",
        "time_zone": "America/New_York",
        "cycle_code": "SUPP-2026-03",
        "correspondence_window": {"from_date": "2026-04-06", "to_date": "2026-05-15"},
        "production_due_date": "2026-05-20",
        "state": "SEALED",
        "revision": 5,
        "opened_at": "2026-04-06T09:00:00-04:00",
        "opened_by": CLERK,
        "sealed_at": "2026-05-18T15:30:00-04:00",
        "sealed_by": CLERK,
        "seal_note": "Prior production sealed after completeness review.",
        "supplement_status": "READY",
        "selected_entries": [
            {
                "entry_key": "SEL-0001",
                "exhibit_reference": "EXH-2022-0031",
                "document_version": "v1",
                "document_type": "Statement of Work",
                "execution_date": "2022-06-01",
                "audience": "COURT",
                "confidentiality_code": "PUBLIC",
                "vault_verification": {
                    "verification_reference": "VRF-2026-0098",
                    "outcome": "CLEARED",
                    "verified_at": "2026-04-28T10:00:00-04:00",
                },
                "sources": [
                    {"kind": "MAIL-MESSAGE", "reference": "MSG-2026-0402", "dated": "2026-04-27"},
                    {"kind": "FOLDER-FILE-VERSION", "reference": "FFV-2026-0052", "dated": "2026-04-27"},
                ],
                "status": "VOID",
                "recorded_at": "2026-04-28T10:05:00-04:00",
                "recorded_by": CLERK,
                "voided_at": "2026-05-02T09:15:00-04:00",
                "voided_by": CLERK,
                "void_reason_code": "WRONG-VERSION",
                "void_note": "Version corrected before seal; superseded by the later entry.",
            },
            {
                "entry_key": "SEL-0002",
                "exhibit_reference": "EXH-2023-0114",
                "document_version": "v2",
                "document_type": "Supply Agreement",
                "execution_date": "2023-08-14",
                "audience": "COURT",
                "confidentiality_code": "PUBLIC",
                "vault_verification": {
                    "verification_reference": "VRF-2026-0113",
                    "outcome": "CLEARED",
                    "verified_at": "2026-05-14T11:20:00-04:00",
                },
                "sources": [
                    {"kind": "MAIL-MESSAGE", "reference": "MSG-2026-0421", "dated": "2026-05-14"},
                    {"kind": "FOLDER-FILE-VERSION", "reference": "FFV-2026-0088", "dated": "2026-05-14"},
                ],
                "status": "ACTIVE",
                "recorded_at": "2026-05-14T11:35:00-04:00",
                "recorded_by": CLERK,
                "voided_at": None,
                "voided_by": None,
                "void_reason_code": None,
                "void_note": None,
            },
        ],
        "excluded_entries": [
            {
                "entry_key": "EXC-0001",
                "candidate_kind": "FOLDER-POINTER",
                "candidate_reference": "PTR-2025-0042",
                "reason_code": "NO-MATCH",
                "observed_status": None,
                "vault_verification": None,
                "sources": [
                    {"kind": "MAIL-MESSAGE", "reference": "MSG-2025-1212", "dated": "2026-05-06"},
                ],
                "note": "Retired 2025 reference; no current folder matched.",
                "status": "ACTIVE",
                "recorded_at": "2026-05-06T14:00:00-04:00",
                "recorded_by": CLERK,
                "voided_at": None,
                "voided_by": None,
                "void_reason_code": None,
                "void_note": None,
            },
        ],
        "sel_seq": 2,
        "exc_seq": 1,
    },
    "2026-CV-04178|SUPP-2026-07": {
        "matter_number": "2026-CV-04178",
        "matter_caption": "Tessellate Systems, Inc. v. Quarry Ridge Haulage LLC",
        "court_name": "Suffolk Superior Court",
        "jurisdiction": "Boston, Massachusetts, USA",
        "time_zone": "America/New_York",
        "cycle_code": "SUPP-2026-07",
        "correspondence_window": {"from_date": "2026-07-06", "to_date": "2026-07-17"},
        "production_due_date": "2026-07-22",
        "state": "SEALED",
        "revision": 3,
        "opened_at": "2026-07-06T09:10:00-04:00",
        "opened_by": CLERK,
        "sealed_at": "2026-07-18T16:20:00-04:00",
        "sealed_by": CLERK,
        "seal_note": "Sealed after completeness review for the companion matter.",
        "supplement_status": "READY",
        "selected_entries": [
            {
                "entry_key": "SEL-0001",
                "exhibit_reference": "EXH-2025-0207",
                "document_version": "v1",
                "document_type": "Master Services Agreement",
                "execution_date": "2025-05-19",
                "audience": "OUTSIDE-COUNSEL",
                "confidentiality_code": "CONF-ATT",
                "vault_verification": {
                    "verification_reference": "VRF-2026-0455",
                    "outcome": "CLEARED",
                    "verified_at": "2026-07-17T15:40:00-04:00",
                },
                "sources": [
                    {"kind": "MAIL-MESSAGE", "reference": "MSG-2026-0712", "dated": "2026-07-16"},
                    {"kind": "FOLDER-FILE-VERSION", "reference": "FFV-2026-0311", "dated": "2026-07-16"},
                ],
                "status": "ACTIVE",
                "recorded_at": "2026-07-17T16:05:00-04:00",
                "recorded_by": CLERK,
                "voided_at": None,
                "voided_by": None,
                "void_reason_code": None,
                "void_note": None,
            },
        ],
        "excluded_entries": [],
        "sel_seq": 1,
        "exc_seq": 0,
    },
}


def _opening_cycles() -> Dict[str, DisclosureCycle]:
    """Return the complete, validated opening register world."""
    return {
        key: DisclosureCycle.model_validate(payload)
        for key, payload in _OPENING_CYCLES.items()
    }


class MainModel(BaseModel):
    """Complete DiscoveryList state: clock, register cycles and their entries."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Desk clock instant; tools read it and never advance it.",
    )
    cycles: Dict[str, DisclosureCycle] = Field(
        default_factory=_opening_cycles,
        description="Disclosure cycles keyed by '<matter_number>|<cycle_code>'.",
    )


# --------------------------------------------------------------------------------------
# Authoring policy and domain guard for Seed / Advance
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/cycles"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break register identity or sealed history."""
    prior = before.get("cycles") or {}
    current = after.get("cycles") or {}
    if not isinstance(current, dict):
        raise ValueError("Field cycles would no longer be an object keyed by matter|cycle.")
    for key, cycle in current.items():
        if not isinstance(cycle, dict):
            raise ValueError(f"Cycle {key!r} field cycles: each cycle must be an object.")
        expected = f"{cycle.get('matter_number')}|{cycle.get('cycle_code')}"
        if key != expected:
            raise ValueError(
                f"Cycle {key!r} field cycles: the key must equal "
                f"'<matter_number>|<cycle_code>' ({expected!r})."
            )
        seen: List[str] = []
        for kind in ("selected_entries", "excluded_entries"):
            rows = cycle.get(kind) or []
            if not isinstance(rows, list):
                raise ValueError(f"Cycle {key!r} field {kind}: must be a list of entries.")
            for row in rows:
                entry_key = (row or {}).get("entry_key")
                if entry_key in seen:
                    raise ValueError(
                        f"Cycle {key!r} field entry_key: duplicate entry key {entry_key!r}; "
                        "each entry key is unique inside its cycle."
                    )
                if not entry_key or not ENTRY_KEY_RE.match(str(entry_key)):
                    raise ValueError(
                        f"Cycle {key!r} field entry_key: {entry_key!r} must match "
                        "SEL-nnnn or EXC-nnnn."
                    )
                seen.append(str(entry_key))
                if row.get("status") == "VOID" and not row.get("void_reason_code"):
                    raise ValueError(
                        f"Cycle {key!r} entry {entry_key!r} field void_reason_code: a "
                        "VOID entry requires one of " + ", ".join(VOID_REASONS) + "."
                    )
    for key, old in prior.items():
        if not isinstance(old, dict):
            continue
        new = current.get(key)
        if new is None:
            raise ValueError(
                f"Cycle {key!r} field cycles: register cycles are retained; a cycle "
                "cannot be removed by Seed or Advance."
            )
        for field in (
            "matter_number", "cycle_code", "matter_caption", "court_name",
            "jurisdiction", "time_zone", "opened_at", "opened_by",
            "correspondence_window", "production_due_date",
        ):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"Cycle {key!r} field {field}: immutable; it would change from "
                    f"{old.get(field)!r} to {new.get(field)!r}."
                )
        if old.get("state") == "SEALED" and old != new:
            raise ValueError(
                f"Cycle {key!r} field state: a SEALED register is committed history and "
                "cannot be changed; record a successor cycle instead."
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class DiscoveryList:
    """Disclosure register console: record, void, seal and re-read one exact cycle."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ------------------------------------------------------------------

    def _now(self) -> datetime:
        moment = _parse_dt(self.config.current_time)
        if moment is None:
            raise ValueError("State field current_time must be an ISO-8601 instant.")
        return moment

    def _window(self, cycle: DisclosureCycle) -> tuple:
        start = _parse_date(cycle.correspondence_window.from_date)
        end = _parse_date(cycle.correspondence_window.to_date)
        if start is None or end is None:
            raise ValueError(
                f"Cycle {cycle.matter_number}|{cycle.cycle_code} field "
                "correspondence_window: both bounds must be YYYY-MM-DD dates."
            )
        return start, end

    def _lookup(self, matter_number: object, cycle_code: object) -> tuple:
        problem = _exact_text_error(matter_number, "matter_number")
        if problem is None:
            problem = _exact_text_error(cycle_code, "cycle_code")
        if problem is not None:
            return None, None, problem
        key = f"{matter_number}|{cycle_code}"
        cycle = self.config.cycles.get(key)
        if cycle is None:
            return None, None, _error(
                "CYCLE-NOT-FOUND",
                "No disclosure cycle matches the exact matter and cycle.",
                "cycle_code",
            )
        return cycle, key, None

    def _open_cycle(self, matter_number: object, cycle_code: object) -> tuple:
        cycle, key, problem = self._lookup(matter_number, cycle_code)
        if problem is not None:
            return None, None, problem
        if cycle.state == "SEALED":
            return None, None, _error(
                "CYCLE-SEALED",
                "A sealed disclosure cycle cannot be changed.",
                "cycle_code",
            )
        return cycle, key, None

    def _view(self, cycle: DisclosureCycle) -> dict:
        """Serialize exactly the public register contract for one cycle."""
        return {
            "matter_number": cycle.matter_number,
            "matter_caption": cycle.matter_caption,
            "court_name": cycle.court_name,
            "jurisdiction": cycle.jurisdiction,
            "time_zone": cycle.time_zone,
            "cycle_code": cycle.cycle_code,
            "correspondence_window": {
                "from": cycle.correspondence_window.from_date,
                "to": cycle.correspondence_window.to_date,
            },
            "production_due_date": cycle.production_due_date,
            "opened_at": cycle.opened_at,
            "opened_by": cycle.opened_by,
            "state": cycle.state,
            "revision": cycle.revision,
            "seal": {
                "sealed_at": cycle.sealed_at,
                "sealed_by": cycle.sealed_by,
                "seal_note": cycle.seal_note,
            },
            "supplement_status": cycle.supplement_status,
            "selected_entries": [
                entry.model_dump()
                for entry in sorted(cycle.selected_entries, key=lambda row: row.entry_key)
            ][:MAX_ENTRIES],
            "excluded_entries": [
                entry.model_dump()
                for entry in sorted(cycle.excluded_entries, key=lambda row: row.entry_key)
            ][:MAX_ENTRIES],
        }

    def _sources(
        self, raw: object, cycle: DisclosureCycle, now: datetime, minimum: int
    ) -> tuple:
        """Validate a caller-supplied source array into SourceReference objects."""
        if not isinstance(raw, list):
            return None, _error(
                "INVALID-SOURCES", "sources must be an array of source objects.", "sources"
            )
        if len(raw) < minimum:
            return None, _error(
                "SOURCE-MISSING",
                f"At least {minimum} source reference(s) must be supplied.",
                "sources",
            )
        start, end = self._window(cycle)
        now_date = now.date()
        parsed: List[SourceReference] = []
        for index, item in enumerate(raw):
            field = f"sources[{index}]"
            if not isinstance(item, dict):
                return None, _error(
                    "INVALID-SOURCES", "Each source must be an object.", field
                )
            kind = item.get("kind")
            if not isinstance(kind, str) or kind not in SOURCE_KINDS:
                return None, _error(
                    "SOURCE-KIND-UNKNOWN",
                    "Source kind must be one of " + ", ".join(SOURCE_KINDS) + ".",
                    field + ".kind",
                )
            reference = item.get("reference")
            problem = _opaque_error(reference, field + ".reference")
            if problem is not None:
                return None, problem
            dated = item.get("dated")
            source_date = _parse_date(dated)
            if source_date is None:
                return None, _error(
                    "SOURCE-DATE-INVALID",
                    "Source dated must be a calendar date in YYYY-MM-DD form.",
                    field + ".dated",
                )
            if source_date > now_date:
                return None, _error(
                    "SOURCE-IN-FUTURE",
                    "A cited source cannot be dated after the current instant.",
                    field + ".dated",
                )
            if source_date < start or source_date > end:
                return None, _error(
                    "SOURCE-OUTSIDE-WINDOW",
                    "A cited source must fall inside the cycle correspondence window.",
                    field + ".dated",
                )
            parsed.append(
                SourceReference(kind=kind, reference=reference, dated=dated)
            )
        return parsed, None

    def _verification(self, raw: object, cycle: DisclosureCycle, now: datetime) -> tuple:
        """Validate a caller-supplied vault verification object."""
        field = "vault_verification"
        if not isinstance(raw, dict):
            return None, _error(
                "INVALID-VERIFICATION",
                "vault_verification must be an object with verification_reference, "
                "outcome and verified_at.",
                field,
            )
        reference = raw.get("verification_reference")
        problem = _opaque_error(reference, field + ".verification_reference")
        if problem is not None:
            return None, problem
        outcome = raw.get("outcome")
        if not isinstance(outcome, str) or outcome not in VAULT_OUTCOMES:
            return None, _error(
                "INVALID-VERIFICATION",
                "Verification outcome must be one of " + ", ".join(VAULT_OUTCOMES) + ".",
                field + ".outcome",
            )
        verified_at = raw.get("verified_at")
        moment = _parse_dt(verified_at)
        if moment is None:
            return None, _error(
                "INVALID-VERIFICATION",
                "verified_at must be an ISO-8601 date-time with an offset.",
                field + ".verified_at",
            )
        opened = _parse_dt(cycle.opened_at)
        if opened is None:
            raise ValueError(
                f"Cycle {cycle.matter_number}|{cycle.cycle_code} field opened_at must be "
                "an ISO-8601 instant."
            )
        if moment < opened or moment > now:
            return None, _error(
                "VERIFICATION-OUT-OF-BOUNDS",
                "verified_at must be at or after the cycle opening and not after the "
                "current instant.",
                field + ".verified_at",
            )
        return (
            VerificationReference(
                verification_reference=reference, outcome=outcome, verified_at=verified_at
            ),
            None,
        )

    def _next_key(self, cycle: DisclosureCycle, prefix: str) -> str:
        taken = {
            row.entry_key
            for row in list(cycle.selected_entries) + list(cycle.excluded_entries)
        }
        sequence = (cycle.sel_seq if prefix == "SEL-" else cycle.exc_seq) + 1
        while f"{prefix}{sequence:04d}" in taken:
            sequence += 1
        return f"{prefix}{sequence:04d}"

    def _evaluate(self, cycle: DisclosureCycle) -> tuple:
        """Evaluate the completeness rules over ACTIVE entries only."""
        now = self._now()
        now_date = now.date()
        start, end = self._window(cycle)
        opened = _parse_dt(cycle.opened_at)
        findings: List[dict] = []

        def add(entry_key: Optional[str], code: str, field: Optional[str], message: str) -> None:
            findings.append(
                {"entry_key": entry_key, "code": code, "field": field, "message": message}
            )

        active_selected = [
            row for row in cycle.selected_entries if row.status == "ACTIVE"
        ]
        active_excluded = [
            row for row in cycle.excluded_entries if row.status == "ACTIVE"
        ]
        voided = [
            row
            for row in list(cycle.selected_entries) + list(cycle.excluded_entries)
            if row.status == "VOID"
        ]

        if not active_selected and not active_excluded:
            add(
                None,
                "NO-CANDIDATES",
                "entries",
                "The cycle has no active selected or excluded candidates.",
            )

        for row in list(active_selected) + list(active_excluded):
            for source in row.sources:
                source_date = _parse_date(source.dated)
                if source_date is None:
                    add(row.entry_key, "SOURCE-OUTSIDE-WINDOW", "sources",
                        "A cited source is not a YYYY-MM-DD calendar date.")
                elif source_date > now_date:
                    add(row.entry_key, "SOURCE-IN-FUTURE", "sources",
                        "A cited source is dated after the current instant.")
                elif source_date < start or source_date > end:
                    add(row.entry_key, "SOURCE-OUTSIDE-WINDOW", "sources",
                        "A cited source falls outside the correspondence window.")

        verification_owner: Dict[str, str] = {}
        selection_owner: Dict[tuple, str] = {}
        for row in active_selected:
            verification = row.vault_verification
            if verification is None:
                add(row.entry_key, "MISSING-VERIFICATION", "vault_verification",
                    "A selected entry requires a cited vault verification.")
            else:
                if verification.outcome != "CLEARED":
                    add(row.entry_key, "VERIFICATION-NOT-CLEARING",
                        "vault_verification.outcome",
                        "The cited verification does not clear the exhibit.")
                moment = _parse_dt(verification.verified_at)
                if moment is None or opened is None or moment < opened or moment > now:
                    add(row.entry_key, "VERIFICATION-OUT-OF-BOUNDS",
                        "vault_verification.verified_at",
                        "The verification instant is outside the cycle opening and "
                        "current instant bounds.")
                reference = verification.verification_reference
                if reference in verification_owner:
                    add(row.entry_key, "VERIFICATION-REUSE",
                        "vault_verification.verification_reference",
                        "The cited verification is already used by another active "
                        "selection in this cycle.")
                else:
                    verification_owner[reference] = row.entry_key
            if row.audience not in AUDIENCES:
                add(row.entry_key, "AUDIENCE-CODE-UNKNOWN", "audience",
                    "The audience is not one of the shared audience codes.")
            if row.confidentiality_code not in CONFIDENTIALITY_CODES:
                add(row.entry_key, "CONFIDENTIALITY-CODE-UNKNOWN", "confidentiality_code",
                    "The confidentiality code is not one of the shared codes.")
            key = (row.exhibit_reference, row.document_version, row.audience)
            if key in selection_owner:
                add(row.entry_key, "DUPLICATE-SELECTION", "exhibit_reference",
                    "Another active selection already records this exhibit, version "
                    "and audience.")
            else:
                selection_owner[key] = row.entry_key

        for row in active_excluded:
            if row.reason_code not in EXCLUSION_REASONS:
                add(row.entry_key, "EXCLUSION-REASON-MISSING", "reason_code",
                    "An exclusion requires one of " + ", ".join(EXCLUSION_REASONS) + ".")
            if not row.sources:
                add(row.entry_key, "EXCLUSION-SOURCE-MISSING", "sources",
                    "An exclusion requires at least one dated source reference.")
            if row.reason_code == "AUDIENCE-MISMATCH":
                if row.vault_verification is None:
                    add(row.entry_key, "REASON-REQUIRES-VERIFICATION",
                        "vault_verification",
                        "An audience-mismatch exclusion requires a cited verification.")
                elif row.vault_verification.outcome != "AUDIENCE-MISMATCH":
                    add(row.entry_key, "REASON-VERIFICATION-CONFLICT",
                        "vault_verification.outcome",
                        "The cited verification outcome does not support an "
                        "audience-mismatch exclusion.")
            if row.reason_code == "SUPERSEDED":
                dates = [_parse_date(source.dated) for source in row.sources]
                if len(dates) < 2 or any(item is None for item in dates):
                    add(row.entry_key, "SUPERSESSION-SOURCE-MISSING", "sources",
                        "A superseded exclusion requires the superseded and the later "
                        "superseding source.")
                elif dates != sorted(dates):
                    add(row.entry_key, "SUPERSESSION-ORDER-INVALID", "sources",
                        "Supersession sources must be cited in ascending date order.")
                elif max(dates) <= min(dates):
                    add(row.entry_key, "SUPERSESSION-SOURCE-MISSING", "sources",
                        "A superseded exclusion requires a source dated after the "
                        "superseded candidate.")

        findings.sort(
            key=lambda item: (
                item["entry_key"] is not None,
                item["entry_key"] or "",
                item["code"],
            )
        )
        counts = {
            "selected_active": len(active_selected),
            "excluded_active": len(active_excluded),
            "voided": len(voided),
        }
        return counts, findings

    @tool
    def open_disclosure_register(self, matter_number: str, cycle_code: str) -> dict:
        """Inspect one disclosure cycle's header, seal block, revision, supplement status and entries.

        Read-only exact-composite inspection used to re-read the sealed register or confirm a
        decoy cycle is untouched. Both arrays include VOID entries, ordered by entry key.

        Args:
            matter_number: Exact public docket number, e.g. 2026-CV-04187.
            cycle_code: Exact disclosure-cycle code, e.g. SUPP-2026-07; never used alone.

        Returns:
            Register with matter header, correspondence window, production due date, state,
            revision, seal block, supplement_status and the selected_entries and
            excluded_entries arrays, each entry carrying status, sources and verification.
        """
        cycle, _key, problem = self._lookup(matter_number, cycle_code)
        if problem is not None:
            return problem
        return self._view(cycle)

    @tool
    def record_selected_exhibit(
        self,
        matter_number: str,
        cycle_code: str,
        exhibit_reference: str,
        document_version: str,
        document_type: str,
        execution_date: str,
        audience: Literal["OUTSIDE-COUNSEL", "EXPERT-ONLY", "COURT"],
        confidentiality_code: Literal["CONF-ATT", "CONF-AC", "PUBLIC"],
        vault_verification: Dict[str, str],
        sources: List[Dict[str, str]],
    ) -> dict:
        """Record one vault-cleared exhibit as an ACTIVE selection for one audience.

        Accepted only while the exact cycle is OPEN and only with a CLEARED verification
        instant inside the cycle opening and the current instant. Sources must be dated
        inside the cycle correspondence window. Recording bumps the cycle revision.

        Args:
            matter_number: Exact public docket number, e.g. 2026-CV-04187.
            cycle_code: Exact disclosure-cycle code, e.g. SUPP-2026-07.
            exhibit_reference: Opaque exhibit token discovered upstream and verified.
            document_version: Vault version identifier for the selected version.
            document_type: Independent business attribute, e.g. Master Services Agreement.
            execution_date: Calendar date YYYY-MM-DD, e.g. 2024-11-12; not in the future.
            audience: The single audience cleared for this entry.
            confidentiality_code: The confidentiality code reported by the vault.
            vault_verification: Object {verification_reference, outcome, verified_at};
                outcome must be CLEARED and verified_at an ISO-8601 instant with offset.
            sources: Two or more objects {kind, reference, dated} citing counsel and folder
                evidence dated inside the correspondence window.

        Returns:
            The new entry with its SEL key, plus cycle_revision and state; refusals name only
            the failed condition and field.
        """
        cycle, key, problem = self._open_cycle(matter_number, cycle_code)
        if problem is not None:
            return problem
        now = self._now()
        for value, field in (
            (exhibit_reference, "exhibit_reference"),
            (document_version, "document_version"),
        ):
            problem = _opaque_error(value, field)
            if problem is not None:
                return problem
        if not isinstance(document_type, str) or not document_type.strip():
            return _error(
                "BLANK-KEY",
                "document_type must be a non-blank business attribute.",
                "document_type",
            )
        execution = _parse_date(execution_date)
        if execution is None:
            return _error(
                "EXECUTION-DATE-INVALID",
                "execution_date must be a calendar date in YYYY-MM-DD form.",
                "execution_date",
            )
        if execution > now.date():
            return _error(
                "EXECUTION-DATE-INVALID",
                "execution_date cannot be after the current instant.",
                "execution_date",
            )
        if not isinstance(audience, str) or audience not in AUDIENCES:
            return _error(
                "AUDIENCE-CODE-UNKNOWN",
                "The audience is not one of the shared audience codes.",
                "audience",
            )
        if not isinstance(confidentiality_code, str) or (
            confidentiality_code not in CONFIDENTIALITY_CODES
        ):
            return _error(
                "CONFIDENTIALITY-CODE-UNKNOWN",
                "The confidentiality code is not one of the shared codes.",
                "confidentiality_code",
            )
        verification, problem = self._verification(vault_verification, cycle, now)
        if problem is not None:
            return problem
        if verification.outcome != "CLEARED":
            return _error(
                "VERIFICATION-NOT-CLEARING",
                "The cited vault verification does not clear the exhibit for selection.",
                "vault_verification.outcome",
            )
        for existing in cycle.selected_entries:
            cited = existing.vault_verification
            if cited is None:
                continue
            if cited.verification_reference != verification.verification_reference:
                continue
            if existing.status == "ACTIVE" or (
                existing.void_reason_code == "VERIFICATION-RETRACTED"
            ):
                return _error(
                    "VERIFICATION-REUSE",
                    "The cited verification cannot support another selection in this "
                    "cycle.",
                    "vault_verification.verification_reference",
                )
        for existing in cycle.selected_entries:
            if existing.status != "ACTIVE":
                continue
            if (
                existing.exhibit_reference,
                existing.document_version,
                existing.audience,
            ) == (exhibit_reference, document_version, audience):
                return _error(
                    "DUPLICATE-SELECTION",
                    "An active selection already records this exhibit, version and "
                    "audience.",
                    "exhibit_reference",
                )
        parsed_sources, problem = self._sources(sources, cycle, now, minimum=2)
        if problem is not None:
            return problem
        if len(cycle.selected_entries) + len(cycle.excluded_entries) >= MAX_ENTRIES:
            return _error(
                "ENTRY-LIMIT-REACHED",
                f"A cycle holds at most {MAX_ENTRIES} entries.",
                "entries",
            )
        entry = SelectedEntry(
            entry_key=self._next_key(cycle, "SEL-"),
            exhibit_reference=exhibit_reference,
            document_version=document_version,
            document_type=document_type,
            execution_date=execution_date,
            audience=audience,
            confidentiality_code=confidentiality_code,
            vault_verification=verification,
            sources=parsed_sources,
            status="ACTIVE",
            recorded_at=_ny_iso(now),
            recorded_by=CLERK,
        )
        updated = cycle.model_copy(deep=True)
        updated.selected_entries.append(entry)
        updated.revision += 1
        updated.sel_seq = max(updated.sel_seq, int(entry.entry_key.split("-")[1]))
        DisclosureCycle.model_validate(updated.model_dump())
        response = {
            "entry": entry.model_dump(),
            "cycle_revision": updated.revision,
            "state": updated.state,
        }
        self.config.cycles[key] = updated
        return response

    @tool
    def record_excluded_candidate(
        self,
        matter_number: str,
        cycle_code: str,
        candidate_kind: Literal[
            "FOLDER-FILE-VERSION", "FOLDER-POINTER", "MAIL-MESSAGE", "EXHIBIT-REFERENCE"
        ],
        candidate_reference: str,
        reason_code: Literal["SUPERSEDED", "AUDIENCE-MISMATCH", "NO-MATCH"],
        sources: List[Dict[str, str]],
        observed_status: Optional[Literal["ACTIVE", "VOID", "WITHDRAWN"]] = None,
        vault_verification: Optional[Dict[str, str]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record one rejected candidate as an ACTIVE exclusion with its surviving reason.

        Accepted only while the exact cycle is OPEN. AUDIENCE-MISMATCH needs a cited
        verification whose outcome is AUDIENCE-MISMATCH; SUPERSEDED needs the superseded and
        the later superseding source in ascending date order; NO-MATCH must cite no
        verification. Recording bumps the cycle revision.

        Args:
            matter_number: Exact public docket number, e.g. 2026-CV-04187.
            cycle_code: Exact disclosure-cycle code, e.g. SUPP-2026-07.
            candidate_kind: Kind of the rejected candidate.
            candidate_reference: Exact upstream reference the clerk read, copied verbatim.
            reason_code: SUPERSEDED, AUDIENCE-MISMATCH or NO-MATCH.
            sources: One or more objects {kind, reference, dated} inside the window;
                SUPERSEDED needs two with a later superseding source.
            observed_status: Source status ACTIVE, VOID or WITHDRAWN when reported upstream.
            vault_verification: Optional {verification_reference, outcome, verified_at};
                required for AUDIENCE-MISMATCH and refused for NO-MATCH.
            note: Optional short clerk note, at most 500 characters.

        Returns:
            The new exclusion with its EXC key, plus cycle_revision and state; refusals name
            only the failed condition, field and values that would be accepted.
        """
        cycle, key, problem = self._open_cycle(matter_number, cycle_code)
        if problem is not None:
            return problem
        now = self._now()
        if not isinstance(candidate_kind, str) or candidate_kind not in CANDIDATE_KINDS:
            return _error(
                "CANDIDATE-KIND-UNKNOWN",
                "candidate_kind must be one of " + ", ".join(CANDIDATE_KINDS) + ".",
                "candidate_kind",
            )
        problem = _opaque_error(candidate_reference, "candidate_reference")
        if problem is not None:
            return problem
        if not isinstance(reason_code, str) or reason_code not in EXCLUSION_REASONS:
            return _error(
                "EXCLUSION-REASON-MISSING",
                "reason_code must be one of " + ", ".join(EXCLUSION_REASONS) + ".",
                "reason_code",
            )
        if observed_status is not None and (
            not isinstance(observed_status, str) or observed_status not in OBSERVED_STATUSES
        ):
            return _error(
                "OBSERVED-STATUS-UNKNOWN",
                "observed_status must be one of " + ", ".join(OBSERVED_STATUSES) + ".",
                "observed_status",
            )
        if note is not None and not isinstance(note, str):
            return _error("INVALID-NOTE", "note must be a string.", "note")
        if isinstance(note, str) and len(note) > MAX_NOTE:
            return _error(
                "NOTE-TOO-LONG",
                f"note must be at most {MAX_NOTE} characters.",
                "note",
            )
        verification = None
        if vault_verification is not None:
            if reason_code == "NO-MATCH":
                return _error(
                    "VERIFICATION-NOT-PERMITTED",
                    "A NO-MATCH exclusion cannot cite a vault verification.",
                    "vault_verification",
                )
            verification, problem = self._verification(vault_verification, cycle, now)
            if problem is not None:
                return problem
        if reason_code == "AUDIENCE-MISMATCH":
            if verification is None:
                return _error(
                    "REASON-REQUIRES-VERIFICATION",
                    "An audience-mismatch exclusion requires a cited vault verification.",
                    "vault_verification",
                )
            if verification.outcome != "AUDIENCE-MISMATCH":
                return _error(
                    "REASON-VERIFICATION-CONFLICT",
                    "The cited verification outcome does not support an audience-mismatch "
                    "exclusion.",
                    "vault_verification.outcome",
                )
        if observed_status in ("VOID", "WITHDRAWN"):
            audience_failed = (
                reason_code == "AUDIENCE-MISMATCH"
                and verification is not None
                and verification.outcome == "AUDIENCE-MISMATCH"
            )
            if reason_code != "SUPERSEDED" and not audience_failed:
                return _error(
                    "REASON-STATUS-CONFLICT",
                    "An observed VOID or WITHDRAWN candidate is excluded as SUPERSEDED, or "
                    "as AUDIENCE-MISMATCH when the audience check also failed.",
                    "observed_status",
                )
        parsed_sources, problem = self._sources(sources, cycle, now, minimum=1)
        if problem is not None:
            return problem
        if reason_code == "SUPERSEDED":
            dates = [_parse_date(source.dated) for source in parsed_sources]
            if len(dates) < 2:
                return _error(
                    "SUPERSESSION-SOURCE-MISSING",
                    "A SUPERSEDED exclusion requires the superseded and the later "
                    "superseding source.",
                    "sources",
                )
            if dates != sorted(dates):
                return _error(
                    "SUPERSESSION-ORDER-INVALID",
                    "Supersession sources must be cited in ascending date order.",
                    "sources",
                )
            if max(dates) <= min(dates):
                return _error(
                    "SUPERSESSION-SOURCE-MISSING",
                    "A SUPERSEDED exclusion requires a source dated after the superseded "
                    "candidate.",
                    "sources",
                )
        for existing in cycle.excluded_entries:
            if existing.status != "ACTIVE":
                continue
            if (existing.candidate_reference, existing.reason_code) == (
                candidate_reference,
                reason_code,
            ):
                return _error(
                    "DUPLICATE-EXCLUSION",
                    "An active exclusion already records this candidate with this reason.",
                    "candidate_reference",
                )
        if len(cycle.selected_entries) + len(cycle.excluded_entries) >= MAX_ENTRIES:
            return _error(
                "ENTRY-LIMIT-REACHED",
                f"A cycle holds at most {MAX_ENTRIES} entries.",
                "entries",
            )
        entry = ExcludedEntry(
            entry_key=self._next_key(cycle, "EXC-"),
            candidate_kind=candidate_kind,
            candidate_reference=candidate_reference,
            reason_code=reason_code,
            observed_status=observed_status,
            vault_verification=verification,
            sources=parsed_sources,
            note=note,
            status="ACTIVE",
            recorded_at=_ny_iso(now),
            recorded_by=CLERK,
        )
        updated = cycle.model_copy(deep=True)
        updated.excluded_entries.append(entry)
        updated.revision += 1
        updated.exc_seq = max(updated.exc_seq, int(entry.entry_key.split("-")[1]))
        DisclosureCycle.model_validate(updated.model_dump())
        response = {
            "entry": entry.model_dump(),
            "cycle_revision": updated.revision,
            "state": updated.state,
        }
        self.config.cycles[key] = updated
        return response

    @tool
    def void_register_entry(
        self,
        matter_number: str,
        cycle_code: str,
        entry_key: str,
        void_reason_code: Literal[
            "MISTAKEN-REFERENCE",
            "WRONG-VERSION",
            "WRONG-AUDIENCE",
            "VERIFICATION-RETRACTED",
            "SUPERSEDED-BY-CORRECTION",
        ],
        void_note: str,
    ) -> dict:
        """Retire a mistaken selected or excluded entry before the cycle is sealed.

        The entry keeps every original value and gains the void reason, note and instant; it
        stays readable in every later register read and drops out of completeness. Voiding an
        already-VOID entry returns it unchanged without a new revision. Sealed cycles refuse.

        Args:
            matter_number: Exact public docket number, e.g. 2026-CV-04187.
            cycle_code: Exact disclosure-cycle code, e.g. SUPP-2026-07.
            entry_key: Local register key from the register read, SEL-nnnn or EXC-nnnn.
            void_reason_code: Closed pre-seal void reason.
            void_note: Required short explanation, at most 500 characters.

        Returns:
            The complete entry with status VOID (or unchanged if already void), plus
            cycle_revision and state of the exact cycle.
        """
        cycle, key, problem = self._open_cycle(matter_number, cycle_code)
        if problem is not None:
            return problem
        problem = _opaque_error(entry_key, "entry_key")
        if problem is not None:
            return problem
        if not isinstance(void_reason_code, str) or void_reason_code not in VOID_REASONS:
            return _error(
                "VOID-REASON-UNKNOWN",
                "void_reason_code must be one of " + ", ".join(VOID_REASONS) + ".",
                "void_reason_code",
            )
        if not isinstance(void_note, str) or not void_note.strip():
            return _error(
                "VOID-NOTE-REQUIRED",
                "void_note must be a non-blank explanation of the correction.",
                "void_note",
            )
        if len(void_note) > MAX_NOTE:
            return _error(
                "NOTE-TOO-LONG",
                f"void_note must be at most {MAX_NOTE} characters.",
                "void_note",
            )
        now = self._now()
        updated = cycle.model_copy(deep=True)
        target = None
        for row in updated.selected_entries:
            if row.entry_key == entry_key:
                target = row
                break
        if target is None:
            for row in updated.excluded_entries:
                if row.entry_key == entry_key:
                    target = row
                    break
        if target is None:
            return _error(
                "ENTRY-NOT-FOUND",
                "No register entry with that key exists in this disclosure cycle.",
                "entry_key",
            )
        if target.status == "VOID":
            return {
                "entry": target.model_dump(),
                "cycle_revision": cycle.revision,
                "state": cycle.state,
            }
        target.status = "VOID"
        target.voided_at = _ny_iso(now)
        target.voided_by = CLERK
        target.void_reason_code = void_reason_code
        target.void_note = void_note
        updated.revision += 1
        DisclosureCycle.model_validate(updated.model_dump())
        response = {
            "entry": target.model_dump(),
            "cycle_revision": updated.revision,
            "state": updated.state,
        }
        self.config.cycles[key] = updated
        return response

    @tool
    def check_register_completeness(self, matter_number: str, cycle_code: str) -> dict:
        """Run the independent completeness audit for one exact disclosure cycle.

        Read-only and available before or after sealing; it changes no revision, entry or
        supplement status. Every rule is evaluated over ACTIVE entries only, so VOID entries
        stay readable but neither satisfy nor violate any rule.

        Args:
            matter_number: Exact public docket number, e.g. 2026-CV-04187.
            cycle_code: Exact disclosure-cycle code, e.g. SUPP-2026-07.

        Returns:
            Report with evaluated_at, cycle_reference, revision_evaluated, overall PASS or
            FAIL, counts of selected_active, excluded_active and voided, and findings
            {entry_key, code, field, message}; findings name conditions and local keys only.
        """
        cycle, _key, problem = self._lookup(matter_number, cycle_code)
        if problem is not None:
            return problem
        now = self._now()
        counts, findings = self._evaluate(cycle)
        return {
            "evaluated_at": _ny_iso(now),
            "cycle_reference": {
                "matter_number": cycle.matter_number,
                "cycle_code": cycle.cycle_code,
            },
            "revision_evaluated": cycle.revision,
            "overall": "PASS" if not findings else "FAIL",
            "counts": counts,
            "findings": findings,
        }

    @tool
    def seal_disclosure_cycle(
        self,
        matter_number: str,
        cycle_code: str,
        expected_revision: int,
        seal_note: Optional[str] = None,
    ) -> dict:
        """Seal the exact cycle after completeness review, making it read-only and inspectable.

        Seal is terminal and revision-guarded: a stale expected_revision is refused with the
        current revision, and a repeat seal at the sealed revision returns the same register
        with no second seal event. A cycle with no ACTIVE selection seals ON_HOLD and requires
        a seal_note; otherwise supplement_status is READY. After seal all record and void
        calls refuse.

        Args:
            matter_number: Exact public docket number, e.g. 2026-CV-04187.
            cycle_code: Exact disclosure-cycle code, e.g. SUPP-2026-07.
            expected_revision: The revision last read from open_disclosure_register.
            seal_note: Optional note, at most 500 characters; required when no selection is
                active and must state that the supplement is on hold.

        Returns:
            The complete sealed register in the open_disclosure_register shape, with state,
            revision, seal block, supplement_status and every entry; never a partial summary.
        """
        cycle, key, problem = self._lookup(matter_number, cycle_code)
        if problem is not None:
            return problem
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            return _error(
                "INVALID-REVISION",
                "expected_revision must be the integer revision read from the register.",
                "expected_revision",
            )
        if seal_note is not None and not isinstance(seal_note, str):
            return _error("INVALID-NOTE", "seal_note must be a string.", "seal_note")
        if isinstance(seal_note, str) and len(seal_note) > MAX_NOTE:
            return _error(
                "NOTE-TOO-LONG",
                f"seal_note must be at most {MAX_NOTE} characters.",
                "seal_note",
            )
        now = self._now()
        if cycle.state == "SEALED":
            if expected_revision == cycle.revision:
                return self._view(cycle)
            return _error(
                "REVISION-CONFLICT",
                f"The register revision has changed; the current revision is "
                f"{cycle.revision}. Re-read the register before sealing.",
                "expected_revision",
            )
        if expected_revision != cycle.revision:
            return _error(
                "REVISION-CONFLICT",
                f"The register revision has changed; the current revision is "
                f"{cycle.revision}. Re-read the register before sealing.",
                "expected_revision",
            )
        counts, findings = self._evaluate(cycle)
        if counts["selected_active"] + counts["excluded_active"] == 0:
            return _error(
                "NO-CANDIDATES",
                "The cycle has no active selected or excluded candidate; record a candidate "
                "before sealing.",
                "entries",
            )
        if findings:
            codes = sorted({item["code"] for item in findings})
            return _error(
                "COMPLETENESS-FAILED",
                "Completeness failed: " + ", ".join(codes) + ". Run "
                "check_register_completeness for the individual findings.",
                "entries",
            )
        if counts["selected_active"] == 0:
            if not seal_note or not seal_note.strip():
                return _error(
                    "SEAL-NOTE-REQUIRED",
                    "A seal with no active selection must state that the supplement is on "
                    "hold.",
                    "seal_note",
                )
            status = "ON_HOLD"
        else:
            status = "READY"
        updated = cycle.model_copy(deep=True)
        updated.state = "SEALED"
        updated.sealed_at = _ny_iso(now)
        updated.sealed_by = CLERK
        updated.seal_note = seal_note
        updated.supplement_status = status
        updated.revision += 1
        DisclosureCycle.model_validate(updated.model_dump())
        response = self._view(updated)
        self.config.cycles[key] = updated
        return response


DATABASE_SCHEMA = [
    SourceReference,
    VerificationReference,
    CorrespondenceWindow,
    SelectedEntry,
    ExcludedEntry,
    DisclosureCycle,
    MainModel,
]

TOOL_CLASS = DiscoveryList
