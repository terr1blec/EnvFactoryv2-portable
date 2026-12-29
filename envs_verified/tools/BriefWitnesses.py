"""BriefWitnesses: witness-coordinator member of the CaseBriefMemory ecosystem.

Penrose Arbitration Services — grievance ARB-2026-014 (Tessa Marlowe v. Tidewater
Transit Authority).  Owns the five keyed witness files W-01..W-05, the dated
statement entries and amendments per witness, effective-entry resolution with
CORRECTED / REVOKED / UNCHANGED labels, retained history kept out of active
retrieval, and a pinned effective-testimony snapshot with a deterministic digest.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CASE_KEY = "ARB-2026-014"
CASE_KEYS = [CASE_KEY]
WITNESS_KEYS = ["W-01", "W-02", "W-03", "W-04", "W-05"]
HEARING_KEYS = ["H-1", "H-2"]
TOPIC_CODES = ["SAFETY", "DISCIPLINE", "POLICY", "RECORDING"]
SOURCE_TYPES = ["WRITTEN_STATEMENT", "INTERVIEW", "HEARING_TESTIMONY"]
STATUS_LABELS = ["CORRECTED", "REVOKED", "UNCHANGED"]

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
NY_OFFSET = timedelta(hours=-4)  # EDT (UTC-4) at the shared opening instant
TEXT_LIMIT = 4000


# ---------------------------------------------------------------------------
# Helpers (pure)
# ---------------------------------------------------------------------------
def _err(status: int, code: str, message: str, field: str) -> dict:
    return {"error": {"status": status, "code": code, "message": message, "field": field}}


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an RFC 3339 instant with an explicit offset; naive values are refused."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _norm_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value: str) -> Optional[datetime]:
    """Parse a strict YYYY-MM-DD civil date (must serialize back exactly)."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None
    if parsed.strftime("%Y-%m-%d") != value:
        return None
    return parsed


def _ny_date_of(instant: str) -> str:
    parsed = _parse_instant(instant)
    if parsed is None:
        return ""
    return (parsed + NY_OFFSET).strftime("%Y-%m-%d")


def _ny_midnight_utc(civil_date: str) -> Optional[datetime]:
    parsed = _parse_date(civil_date)
    if parsed is None:
        return None
    return (parsed - NY_OFFSET).replace(tzinfo=timezone.utc)


def _non_blank(value: Optional[str]) -> bool:
    return isinstance(value, str) and value.strip() != ""


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------
class WitnessFile(BaseModel):
    witness_key: str = Field(description="Closed shared key W-01 through W-05.")
    case_key: str = Field(description="Always ARB-2026-014.")
    name: str = Field(description="Person's name.")
    role_title: str = Field(description="Job or role held at the time of the facts.")
    organization: str = Field(description="Employer or contracting organisation.")
    party_affiliation: str = Field(description="GRIEVANT, EMPLOYER or OTHER.")


class StatementEntry(BaseModel):
    entry_id: str = Field(description="Opaque local entry identifier, WSE-nnnn.")
    case_key: str = Field(description="Always ARB-2026-014.")
    witness_key: str = Field(description="Witness file the entry belongs to.")
    text: str = Field(description="Statement wording exactly as accepted; never mutated.")
    statement_date: str = Field(description="Civil date the statement was made (America/New_York).")
    effective_at: str = Field(description="RFC 3339 UTC instant the statement counts from.")
    source_type: str = Field(description="WRITTEN_STATEMENT, INTERVIEW or HEARING_TESTIMONY.")
    hearing_key: Optional[str] = Field(default=None, description="H-1 or H-2 for hearing testimony, else null.")
    topic_codes: List[str] = Field(default_factory=list, description="Shared topic codes for the subject spoken to.")
    supersedes_entry_id: Optional[str] = Field(default=None, description="Earlier entry this one replaces.")
    superseded_by_entry_id: Optional[str] = Field(default=None, description="Successor entry that replaced this one.")
    basis_reference: Optional[str] = Field(default=None, description="Coordinator's stated justification.")
    filing_reference: Optional[str] = Field(default=None, description="Opaque docket event reference; provenance only.")
    recorded_at: str = Field(description="RFC 3339 UTC instant the entry was accepted here.")
    withdrawn_at: Optional[str] = Field(default=None, description="RFC 3339 UTC instant of withdrawal, or null.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Why the statement no longer stands.")
    reinstated_at: Optional[str] = Field(default=None, description="RFC 3339 UTC instant the entry again counts, or null.")
    reinstatement_reason: Optional[str] = Field(default=None, description="Why the withdrawal was mistaken.")
    reinstatement_count: int = Field(default=0, description="Number of accepted reinstatements for this entry.")


class WitnessTopicCode(BaseModel):
    code: str = Field(description="SAFETY, DISCIPLINE, POLICY or RECORDING.")
    label: str = Field(description="Plain-English gloss of the topic code.")
    catalog_owner: str = Field(description="Always BriefTags.")


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Current UTC instant in state.")
    case_key: str = Field(default=CASE_KEY, description="Served case key.")
    witnesses: Dict[str, WitnessFile] = Field(default_factory=dict, description="Witness files keyed by witness_key.")
    entries: Dict[str, StatementEntry] = Field(default_factory=dict, description="Statement entries keyed by entry_id.")
    entry_order: List[str] = Field(default_factory=list, description="Acceptance order of entry ids.")
    entry_seq: int = Field(default=0, description="Entry identifier allocator high-water mark.")
    topic_codes: Dict[str, WitnessTopicCode] = Field(default_factory=dict, description="Referenced topic code catalog.")


DATABASE_SCHEMA = [WitnessFile, StatementEntry, WitnessTopicCode, MainModel]

AUTHORING_POLICY = {
    "seed": ["/current_time", "/case_key", "/witnesses", "/entries", "/entry_order", "/entry_seq", "/topic_codes"],
    "advance": ["/current_time"],
    "protected": [
        "/entries/*/entry_id",
        "/entries/*/witness_key",
        "/entries/*/text",
        "/witnesses/*/witness_key",
        "/witnesses/*/case_key",
        "/witnesses/*/name",
    ],
    "collections": {
        "/entries": {
            "key": "entry_id",
            "counter": "/entry_seq",
            "counter_prefix": "WSE-",
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# Fixtures: the shared dated opening state
# ---------------------------------------------------------------------------
WITNESS_FILES: List[WitnessFile] = [
    WitnessFile(
        witness_key="W-01",
        case_key=CASE_KEY,
        name="Tessa Marlowe",
        role_title="Track-equipment operator, Hollis Yard",
        organization="Tidewater Transit Authority",
        party_affiliation="GRIEVANT",
    ),
    WitnessFile(
        witness_key="W-02",
        case_key=CASE_KEY,
        name="Darnell Pike",
        role_title="Yard dispatcher",
        organization="Tidewater Transit Authority",
        party_affiliation="EMPLOYER",
    ),
    WitnessFile(
        witness_key="W-03",
        case_key=CASE_KEY,
        name="Renata Silvestri",
        role_title="Yard supervisor",
        organization="Tidewater Transit Authority",
        party_affiliation="EMPLOYER",
    ),
    WitnessFile(
        witness_key="W-04",
        case_key=CASE_KEY,
        name="Bev Osei",
        role_title="Contract cleaner",
        organization="Ridgeway Facilities",
        party_affiliation="OTHER",
    ),
    WitnessFile(
        witness_key="W-05",
        case_key=CASE_KEY,
        name="Priya Raman",
        role_title="Signal maintainer",
        organization="Tidewater Transit Authority",
        party_affiliation="OTHER",
    ),
]

WITNESS_BY_KEY: Dict[str, WitnessFile] = {w.witness_key: w for w in WITNESS_FILES}

TOPIC_CATALOG: Dict[str, WitnessTopicCode] = {
    "SAFETY": WitnessTopicCode(
        code="SAFETY", label="Safety of the 28 May yard movement", catalog_owner="BriefTags"
    ),
    "DISCIPLINE": WitnessTopicCode(
        code="DISCIPLINE", label="The discipline imposed on 3 June", catalog_owner="BriefTags"
    ),
    "POLICY": WitnessTopicCode(
        code="POLICY", label="Depot policy in force in June 2026", catalog_owner="BriefTags"
    ),
    "RECORDING": WitnessTopicCode(
        code="RECORDING", label="Yard recording equipment and logs", catalog_owner="BriefTags"
    ),
}


def _seed_entries() -> Dict[str, StatementEntry]:
    rows: List[StatementEntry] = [
        StatementEntry(
            entry_id="WSE-0001",
            case_key=CASE_KEY,
            witness_key="W-01",
            text=(
                "At the 14:05 handover on 28 May the dispatcher gave me the movement instruction; "
                "I moved unit 214 at 14:12, the supervisor reached me at 14:20, and I stopped work at 14:35."
            ),
            statement_date="2026-07-08",
            effective_at="2026-07-08T17:00:00Z",
            source_type="HEARING_TESTIMONY",
            hearing_key="H-1",
            topic_codes=["SAFETY", "DISCIPLINE"],
            recorded_at="2026-07-08T19:10:00Z",
        ),
        StatementEntry(
            entry_id="WSE-0002",
            case_key=CASE_KEY,
            witness_key="W-02",
            text=(
                "The 14:05 handover is logged on channel two and the 14:12 movement of unit 214 "
                "was called on the same channel before the supervisor came up at 14:20."
            ),
            statement_date="2026-07-08",
            effective_at="2026-07-08T17:30:00Z",
            source_type="HEARING_TESTIMONY",
            hearing_key="H-1",
            topic_codes=["SAFETY", "RECORDING"],
            recorded_at="2026-07-08T19:25:00Z",
        ),
        StatementEntry(
            entry_id="WSE-0003",
            case_key=CASE_KEY,
            witness_key="W-03",
            text=(
                "The yard-throat signal was showing steady amber when unit 214 began the movement "
                "at 14:12; I contacted the operator at 14:20 and told her to stop at 14:35."
            ),
            statement_date="2026-06-10",
            effective_at="2026-06-10T18:00:00Z",
            source_type="WRITTEN_STATEMENT",
            topic_codes=["SAFETY", "POLICY"],
            filing_reference="DKT-20260610-02",
            recorded_at="2026-06-10T18:45:00Z",
        ),
        StatementEntry(
            entry_id="WSE-0004",
            case_key=CASE_KEY,
            witness_key="W-03",
            text=(
                "I re-read the 28 May yard log before filing: the yard-throat signal was showing a "
                "steady amber aspect, not a flashing one, as unit 214 began the movement at 14:12."
            ),
            statement_date="2026-07-17",
            effective_at="2026-07-17T18:30:00Z",
            source_type="WRITTEN_STATEMENT",
            topic_codes=["SAFETY", "POLICY"],
            supersedes_entry_id="WSE-0003",
            basis_reference=(
                "Amended statement correcting my 10 Jun wording after reviewing the 28 May yard log "
                "and the signal aspect shown at the yard throat."
            ),
            filing_reference="DKT-20260717-02",
            recorded_at="2026-07-17T19:05:00Z",
        ),
        StatementEntry(
            entry_id="WSE-0005",
            case_key=CASE_KEY,
            witness_key="W-04",
            text=(
                "I was cleaning the platform by the yard throat at about 14:12 and I heard unit 214's "
                "backup alarm sounding the whole time it reversed."
            ),
            statement_date="2026-06-24",
            effective_at="2026-06-24T20:00:00Z",
            source_type="WRITTEN_STATEMENT",
            topic_codes=["SAFETY", "RECORDING"],
            filing_reference="DKT-20260717-03",
            recorded_at="2026-06-24T20:40:00Z",
            withdrawn_at="2026-07-17T21:15:00Z",
            withdrawal_reason=(
                "Witness withdrew the statement on 17 Jul and no longer confirms hearing a backup alarm."
            ),
        ),
        StatementEntry(
            entry_id="WSE-0006",
            case_key=CASE_KEY,
            witness_key="W-05",
            text=(
                "The yard-throat lamp head was serviced on 30 May and nothing was reported on it "
                "during the week of 28 May."
            ),
            statement_date="2026-07-15",
            effective_at="2026-07-15T16:00:00Z",
            source_type="INTERVIEW",
            topic_codes=["SAFETY", "RECORDING"],
            filing_reference="DKT-20260715-01",
            recorded_at="2026-07-15T17:20:00Z",
        ),
    ]
    entries = {row.entry_id: row for row in rows}
    entries["WSE-0003"].superseded_by_entry_id = "WSE-0004"
    return entries


def _seed_model() -> MainModel:
    entries = _seed_entries()
    return MainModel(
        current_time=OPENING_INSTANT,
        case_key=CASE_KEY,
        witnesses=dict(WITNESS_BY_KEY),
        entries=entries,
        entry_order=[
            "WSE-0001",
            "WSE-0002",
            "WSE-0003",
            "WSE-0004",
            "WSE-0005",
            "WSE-0006",
        ],
        entry_seq=6,
        topic_codes=dict(TOPIC_CATALOG),
    )


# ---------------------------------------------------------------------------
# Authoring validation
# ---------------------------------------------------------------------------
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    entries = after.get("entries", {}) or {}
    order = after.get("entry_order", []) or []
    seq = after.get("entry_seq", 0) or 0
    before_entries = before.get("entries", {}) or {}

    for entry_id, row in entries.items():
        if row.get("entry_id") != entry_id:
            raise ValueError(
                f"entries[{entry_id}].entry_id is {row.get('entry_id')!r}; a row must be stored under "
                f"the value of its own entry_id field ({entry_id!r})."
            )
        if row.get("case_key") != CASE_KEY:
            raise ValueError(
                f"entries[{entry_id}].case_key is {row.get('case_key')!r}; only {CASE_KEY} is served."
            )
        if row.get("witness_key") not in WITNESS_KEYS:
            raise ValueError(
                f"entries[{entry_id}].witness_key is {row.get('witness_key')!r}; accepted values are "
                f"{', '.join(WITNESS_KEYS)}."
            )
        if row.get("source_type") not in SOURCE_TYPES:
            raise ValueError(
                f"entries[{entry_id}].source_type is {row.get('source_type')!r}; accepted values are "
                f"{', '.join(SOURCE_TYPES)}."
            )
        hearing = row.get("hearing_key")
        if row.get("source_type") == "HEARING_TESTIMONY":
            if hearing not in HEARING_KEYS:
                raise ValueError(
                    f"entries[{entry_id}].hearing_key is {hearing!r}; HEARING_TESTIMONY requires one of "
                    f"{', '.join(HEARING_KEYS)}."
                )
        elif hearing is not None:
            raise ValueError(
                f"entries[{entry_id}].hearing_key is {hearing!r}; only HEARING_TESTIMONY may carry a hearing key."
            )
        for code in row.get("topic_codes", []) or []:
            if code not in TOPIC_CODES:
                raise ValueError(
                    f"entries[{entry_id}].topic_codes contains {code!r}; accepted values are "
                    f"{', '.join(TOPIC_CODES)}."
                )
        if not isinstance(row.get("text"), str) or not row["text"].strip():
            raise ValueError(f"entries[{entry_id}].text is empty; a statement entry requires wording.")
        if len(row["text"]) > TEXT_LIMIT:
            raise ValueError(
                f"entries[{entry_id}].text has {len(row['text'])} characters; the local bound is {TEXT_LIMIT}."
            )
        for field_name in ("effective_at", "recorded_at", "withdrawn_at", "reinstated_at"):
            value = row.get(field_name)
            if value is not None and _parse_instant(value) is None:
                raise ValueError(
                    f"entries[{entry_id}].{field_name} is {value!r}; it must be an RFC 3339 UTC instant "
                    f"such as 2026-07-17T18:30:00Z."
                )
        withdrawn = row.get("withdrawn_at")
        reinstated = row.get("reinstated_at")
        if reinstated is not None:
            if withdrawn is None:
                raise ValueError(
                    f"entries[{entry_id}].reinstated_at is {reinstated!r}; a reinstatement requires the "
                    f"withdrawn_at it reverses."
                )
            if _parse_instant(reinstated) is None or _parse_instant(withdrawn) is None:
                pass
            elif _parse_instant(reinstated) == _parse_instant(withdrawn):
                raise ValueError(
                    f"entries[{entry_id}] records reinstated_at and withdrawn_at as the same instant "
                    f"{reinstated}; the reinstatement and the retirement it reverses must fall at "
                    f"distinct instants. Accepted values keep reinstated_at strictly after the "
                    f"withdrawn_at it reverses, or keep a later withdrawn_at strictly after "
                    f"reinstated_at when the restored entry is retired again."
                )
        if _parse_date(row.get("statement_date", "")) is None:
            raise ValueError(
                f"entries[{entry_id}].statement_date is {row.get('statement_date')!r}; it must be a civil "
                f"date YYYY-MM-DD such as 2026-07-17."
            )
        prev = row.get("supersedes_entry_id")
        if prev is not None:
            if prev not in entries:
                raise ValueError(
                    f"entries[{entry_id}].supersedes_entry_id is {prev!r}; no such entry exists."
                )
            if entries[prev].get("witness_key") != row.get("witness_key"):
                raise ValueError(
                    f"entries[{entry_id}].supersedes_entry_id is {prev!r}, which belongs to "
                    f"{entries[prev].get('witness_key')!r}, not {row.get('witness_key')!r}."
                )
        succ = row.get("superseded_by_entry_id")
        if succ is not None:
            if succ not in entries:
                raise ValueError(
                    f"entries[{entry_id}].superseded_by_entry_id is {succ!r}; no such entry exists."
                )
            if entries[succ].get("supersedes_entry_id") != entry_id:
                raise ValueError(
                    f"entries[{entry_id}].superseded_by_entry_id is {succ!r}, but that entry does not "
                    f"name {entry_id!r} as the entry it supersedes."
                )

    for entry_id in order:
        if entry_id not in entries:
            raise ValueError(
                f"entry_order lists {entry_id!r}; only ids present in /entries may be listed."
            )
    for entry_id in entries:
        if entry_id not in order:
            raise ValueError(
                f"entries[{entry_id}] is missing from /entry_order; every accepted entry must be listed."
            )

    if not isinstance(seq, int) or seq < 0:
        raise ValueError(f"entry_seq is {seq!r}; it must be a non-negative integer.")

    for entry_id, row in before_entries.items():
        current = entries.get(entry_id)
        if current is None:
            continue
        if current.get("text") != row.get("text"):
            raise ValueError(
                f"entries[{entry_id}].text cannot be rewritten; record a further entry instead "
                f"(existing wording starts {row.get('text', '')[:40]!r})."
            )
        if current.get("witness_key") != row.get("witness_key"):
            raise ValueError(
                f"entries[{entry_id}].witness_key cannot be changed; an entry stays bound to "
                f"{row.get('witness_key')!r}."
            )
    return None


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class BriefWitnesses:
    def __init__(self, config: dict):
        self.config = _seed_model()
        if config:
            merged = self.config.model_dump()
            merged.update(config)
            self.config = MainModel(**merged)

    # -- internal helpers -------------------------------------------------
    def _now(self) -> str:
        return _norm_instant(_parse_instant(self.config.current_time) or _parse_instant(OPENING_INSTANT))

    @property
    def witness_files(self) -> Dict[str, WitnessFile]:
        return self.config.witnesses

    def _seq_scan(self) -> int:
        high = 0
        for entry_id in self.config.entries:
            if entry_id.startswith("WSE-"):
                try:
                    high = max(high, int(entry_id[4:]))
                except ValueError:
                    continue
        return max(high, self.config.entry_seq)

    def _alloc_entry_id(self) -> str:
        nxt = self._seq_scan() + 1
        while f"WSE-{nxt:04d}" in self.config.entries:
            nxt += 1
        return f"WSE-{nxt:04d}"

    def _witness_entries(self, witness_key: str) -> List[StatementEntry]:
        rows = [e for e in self.config.entries.values() if e.witness_key == witness_key]
        return sorted(rows, key=lambda e: (self._in_force_from(e), e.recorded_at, e.entry_id))

    def _withdrawal_active(self, entry: StatementEntry) -> bool:
        """True when the latest act on this entry is a withdrawal, not a reinstatement."""
        if entry.withdrawn_at is None:
            return False
        if entry.reinstated_at is None:
            return True
        return _parse_instant(entry.withdrawn_at) > _parse_instant(entry.reinstated_at)

    def _in_force_from(self, entry: StatementEntry) -> str:
        if entry.reinstated_at is not None and not self._withdrawal_active(entry):
            if _parse_instant(entry.reinstated_at) > _parse_instant(entry.effective_at):
                return entry.reinstated_at
        return entry.effective_at

    def _successor_in_force(self, successor: StatementEntry, at_dt: datetime) -> bool:
        """True only when this successor actually displaced the entry it supersedes.

        A successor that never entered force - still SCHEDULED at the requested instant, or
        withdrawn at or before the instant it would have entered force - cannot supersede its
        predecessor, so the predecessor stays the effective testimony and remains amendable.
        A successor that was in force and later withdrawn keeps superseding, which preserves
        the documented no-revival outcome after a withdrawal.
        """
        start = _parse_instant(self._in_force_from(successor))
        if start is None or start > at_dt:
            return False
        if self._withdrawal_active(successor):
            withdrawn_dt = _parse_instant(successor.withdrawn_at)
            if withdrawn_dt is None or withdrawn_dt <= start:
                return False
        return True

    def _effectiveness(self, entry: StatementEntry, at: str) -> str:
        at_dt = _parse_instant(at)
        start = _parse_instant(self._in_force_from(entry))
        # An accepted withdrawal always retires the entry at and after its stamp, including a
        # staged entry that was cancelled before it ever entered force.
        if self._withdrawal_active(entry) and at_dt >= _parse_instant(entry.withdrawn_at):
            return "WITHDRAWN"
        if start is None or at_dt < start:
            return "SCHEDULED"
        succ = entry.superseded_by_entry_id
        if succ is not None:
            successor = self.config.entries.get(succ)
            if successor is not None and self._successor_in_force(successor, at_dt):
                return "SUPERSEDED"
        return "EFFECTIVE"

    def _status_label(self, entry: StatementEntry, at: str) -> Optional[str]:
        """Derived label: REVOKED when withdrawn, else CORRECTED if it superseded wording."""
        if self._effectiveness(entry, at) == "WITHDRAWN":
            return "REVOKED"
        if entry.supersedes_entry_id is not None:
            return "CORRECTED"
        return "UNCHANGED"

    def _effective_entry(self, witness_key: str, at: str) -> Optional[StatementEntry]:
        at_dt = _parse_instant(at)
        best: Optional[StatementEntry] = None
        best_dt: Optional[datetime] = None
        for entry in self._witness_entries(witness_key):
            if self._effectiveness(entry, at) != "EFFECTIVE":
                continue
            start = _parse_instant(self._in_force_from(entry))
            if start <= at_dt and (best_dt is None or start >= best_dt):
                best = entry
                best_dt = start
        return best

    def _latest_entry(self, witness_key: str) -> Optional[StatementEntry]:
        """Head of the live chain: in force now, or staged for later; null when none."""
        now = self._now()
        heads = [
            e
            for e in self._witness_entries(witness_key)
            if self._effectiveness(e, now) in ("EFFECTIVE", "SCHEDULED")
        ]
        if not heads:
            return None
        return max(heads, key=lambda e: (_parse_instant(self._in_force_from(e)), e.entry_id))

    def _last_effective_at(self, witness_key: str) -> Optional[str]:
        rows = self._witness_entries(witness_key)
        if not rows:
            return None
        return max(self._in_force_from(e) for e in rows)

    def _entry_view(self, entry: StatementEntry, at: str) -> dict:
        return {
            "entry_id": entry.entry_id,
            "case_key": entry.case_key,
            "witness_key": entry.witness_key,
            "text": entry.text,
            "statement_date": entry.statement_date,
            "effective_at": entry.effective_at,
            "in_force_from": self._in_force_from(entry),
            "source_type": entry.source_type,
            "hearing_key": entry.hearing_key,
            "topic_codes": list(entry.topic_codes),
            "status_label": self._status_label(entry, at),
            "effectiveness": self._effectiveness(entry, at),
            "supersedes_entry_id": entry.supersedes_entry_id,
            "superseded_by_entry_id": entry.superseded_by_entry_id,
            "basis_reference": entry.basis_reference,
            "filing_reference": entry.filing_reference,
            "recorded_at": entry.recorded_at,
            "withdrawn_at": entry.withdrawn_at,
            "withdrawal_reason": entry.withdrawal_reason,
            "reinstated_at": entry.reinstated_at,
            "reinstatement_reason": entry.reinstatement_reason,
        }

    def _witness_view(self, witness_key: str, at: Optional[str] = None) -> dict:
        at = at or self._now()
        profile = self.witness_files[witness_key]
        effective = self._effective_entry(witness_key, at)
        latest = self._latest_entry(witness_key)
        rows = self._witness_entries(witness_key)
        return {
            "witness_key": profile.witness_key,
            "case_key": profile.case_key,
            "name": profile.name,
            "role_title": profile.role_title,
            "organization": profile.organization,
            "party_affiliation": profile.party_affiliation,
            "effective_entry_id": effective.entry_id if effective else None,
            "effective_status_label": self._status_label(effective, at) if effective else None,
            "effective_at": self._in_force_from(effective) if effective else None,
            "latest_entry_id": latest.entry_id if latest else None,
            "entry_count": len(rows),
            "last_effective_at": self._last_effective_at(witness_key),
        }

    # -- public read tools ------------------------------------------------
    @tool
    def list_witness_files(self, case_key: str) -> dict:
        """List the five witness files for a served case at the current instant.

        Resolves which entry is in force for every witness now, so a reader can see
        who has usable testimony and which ids the other tools accept. Wording is
        never returned here; entry_count above one, or a null effective_entry_id,
        means open_witness_file is needed.

        Args:
            case_key: Case identifier; only ARB-2026-014 is served.

        Returns:
            case_key, count and witnesses rows carrying witness_key, name, role_title,
            organization, party_affiliation, effective_entry_id, effective_status_label,
            effective_at, latest_entry_id, entry_count and last_effective_at, sorted by key.
        """
        if not isinstance(case_key, str):
            return _err(422, "INVALID_CASE_KEY", "case_key must be a string.", "case_key")
        if case_key != CASE_KEY:
            return _err(
                404,
                "CASE_NOT_FOUND",
                f"case_key {case_key!r} is not served by this environment; only {CASE_KEY} is available.",
                "case_key",
            )
        now = self._now()
        rows = [self._witness_view(key, now) for key in sorted(self.witness_files)]
        return {"case_key": CASE_KEY, "count": len(rows), "witnesses": rows}

    @tool
    def open_witness_file(
        self,
        witness_key: str,
        as_of: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """Open one witness file: profile, the single effective entry at an instant, and history.

        Effectiveness is resolved exactly at as_of (in_force_from <= as_of, no tolerance),
        so a withdrawn or superseded statement is never returned as usable testimony. With
        include_history true every entry not in force at as_of is listed with its retained
        wording, status, period and retirement reason.

        Args:
            witness_key: One of W-01 through W-05 as listed by list_witness_files.
            as_of: RFC 3339 UTC instant to resolve at; defaults to the current clock instant
                (2026-07-20T14:00:00Z at opening). An instant before all entries yields a
                null effective_entry, not an error.
            include_history: When true, add the historical entries; default false.

        Returns:
            as_of, the witness row (profile plus effective_entry_id, effective_status_label,
            effective_at, latest_entry_id, entry_count, last_effective_at), effective_entry
            (or explicit null), and history when requested.
        """
        if not isinstance(witness_key, str) or witness_key not in self.witness_files:
            return _err(
                404,
                "WITNESS_NOT_FOUND",
                f"witness_key {witness_key!r} is not one of W-01 through W-05.",
                "witness_key",
            )
        if as_of is not None:
            if not isinstance(as_of, str) or _parse_instant(as_of) is None:
                return _err(
                    422,
                    "INVALID_AS_OF",
                    f"as_of {as_of!r} is not an RFC 3339 instant; accepted form is 2026-07-20T14:00:00Z.",
                    "as_of",
                )
            at = _norm_instant(_parse_instant(as_of))
        else:
            at = self._now()
        if not isinstance(include_history, bool):
            return _err(
                422,
                "INVALID_INCLUDE_HISTORY",
                "include_history must be the JSON boolean true or false.",
                "include_history",
            )

        effective = self._effective_entry(witness_key, at)
        history: List[dict] = []
        if include_history:
            for entry in self._witness_entries(witness_key):
                if effective is not None and entry.entry_id == effective.entry_id:
                    continue
                history.append(self._entry_view(entry, at))
        return {
            "as_of": at,
            "witness": self._witness_view(witness_key, at),
            "effective_entry": self._entry_view(effective, at) if effective else None,
            "history": history,
        }

    @tool
    def snapshot_effective_testimony(
        self,
        witness_keys: Optional[List[str]] = None,
        as_of: Optional[str] = None,
    ) -> dict:
        """Pin the effective testimony per witness as of one instant, with a deterministic digest.

        Returns exactly one row per requested witness: the entry in force, or explicit nulls
        when the witness has no usable testimony. Revoked and superseded wording is never
        returned, so a withdrawn claim cannot leak downstream. The digest changes only for a
        witness whose effective entry moved, which proves the other files were unaffected.

        Args:
            witness_keys: Subset of W-01 through W-05 to include; defaults to all five and
                rows come back sorted by witness_key.
            as_of: RFC 3339 UTC instant of the snapshot; defaults to the current clock instant
                (2026-07-20T14:00:00Z at opening). A scheduled entry is omitted before its instant.

        Returns:
            case_key, snapshot_at, witnesses rows (witness_key, entry_id, text, effective_at,
            in_force_from, status_label, statement_date, source_type, hearing_key, topic_codes)
            and digest over the newline-joined sorted lines.
        """
        if as_of is not None:
            if not isinstance(as_of, str) or _parse_instant(as_of) is None:
                return _err(
                    422,
                    "INVALID_AS_OF",
                    f"as_of {as_of!r} is not an RFC 3339 instant; accepted form is 2026-07-20T14:00:00Z.",
                    "as_of",
                )
            at = _norm_instant(_parse_instant(as_of))
        else:
            at = self._now()

        if witness_keys is None:
            requested = list(WITNESS_KEYS)
        else:
            if not isinstance(witness_keys, list):
                return _err(
                    422,
                    "INVALID_WITNESS_KEYS",
                    "witness_keys must be an array of witness keys such as [\"W-01\", \"W-03\"].",
                    "witness_keys",
                )
            requested = []
            for key in witness_keys:
                if not isinstance(key, str):
                    return _err(
                        422,
                        "INVALID_WITNESS_KEYS",
                        f"witness_keys contains {key!r}; every element must be a witness key string.",
                        "witness_keys",
                    )
                if key not in self.witness_files:
                    return _err(
                        404,
                        "WITNESS_NOT_FOUND",
                        f"witness_keys contains {key!r}, which is not one of W-01 through W-05.",
                        "witness_keys",
                    )
                if key not in requested:
                    requested.append(key)

        rows: List[dict] = []
        for key in sorted(requested):
            effective = self._effective_entry(key, at)
            if effective is None:
                rows.append(
                    {
                        "witness_key": key,
                        "entry_id": None,
                        "text": None,
                        "effective_at": None,
                        "in_force_from": None,
                        "status_label": None,
                        "statement_date": None,
                        "source_type": None,
                        "hearing_key": None,
                        "topic_codes": [],
                    }
                )
            else:
                rows.append(
                    {
                        "witness_key": key,
                        "entry_id": effective.entry_id,
                        "text": effective.text,
                        "effective_at": effective.effective_at,
                        "in_force_from": self._in_force_from(effective),
                        "status_label": self._status_label(effective, at),
                        "statement_date": effective.statement_date,
                        "source_type": effective.source_type,
                        "hearing_key": effective.hearing_key,
                        "topic_codes": list(effective.topic_codes),
                    }
                )
        return {
            "case_key": CASE_KEY,
            "snapshot_at": at,
            "witnesses": rows,
            "digest": self._digest(rows),
        }

    def _digest(self, rows: List[dict]) -> str:
        lines = []
        for row in sorted(rows, key=lambda r: r["witness_key"]):
            if row["entry_id"] is None:
                lines.append(f"{row['witness_key']}|NONE")
            else:
                lines.append(
                    f"{row['witness_key']}|{row['entry_id']}|{row['in_force_from']}|{row['status_label']}"
                )
        payload = "\n".join(lines)
        return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()

    # -- shared write validation ------------------------------------------
    def _check_text(self, text: object) -> Optional[dict]:
        if not isinstance(text, str):
            return _err(422, "INVALID_TEXT", "text must be a JSON string of statement wording.", "text")
        if not text.strip():
            return _err(
                422,
                "EMPTY_TEXT",
                "text is empty or whitespace only; a statement entry requires asserted wording.",
                "text",
            )
        if len(text) > TEXT_LIMIT:
            return _err(
                422,
                "TEXT_TOO_LONG",
                f"text has {len(text)} characters; the local bound for one entry is {TEXT_LIMIT}.",
                "text",
            )
        return None

    def _check_source(self, source_type: object, hearing_key: object) -> Optional[dict]:
        if not isinstance(source_type, str) or source_type not in SOURCE_TYPES:
            return _err(
                422,
                "INVALID_SOURCE_TYPE",
                f"source_type {source_type!r} is not accepted; valid values are "
                f"{', '.join(SOURCE_TYPES)}.",
                "source_type",
            )
        if source_type == "HEARING_TESTIMONY":
            if not isinstance(hearing_key, str) or hearing_key not in HEARING_KEYS:
                return _err(
                    422,
                    "INVALID_HEARING_KEY",
                    f"HEARING_TESTIMONY requires hearing_key to be one of {', '.join(HEARING_KEYS)}; "
                    f"received {hearing_key!r}.",
                    "hearing_key",
                )
        elif hearing_key is not None:
            return _err(
                422,
                "INVALID_HEARING_KEY",
                f"hearing_key {hearing_key!r} may only accompany source_type HEARING_TESTIMONY.",
                "hearing_key",
            )
        return None

    def _check_topics(self, topic_codes: object):
        if topic_codes is None:
            return None, []
        if not isinstance(topic_codes, list):
            return (
                _err(
                    422,
                    "INVALID_TOPIC_CODE",
                    f"topic_codes must be an array of codes from {', '.join(TOPIC_CODES)}.",
                    "topic_codes",
                ),
                [],
            )
        seen: List[str] = []
        for code in topic_codes:
            if not isinstance(code, str) or code not in TOPIC_CODES:
                return (
                    _err(
                        422,
                        "INVALID_TOPIC_CODE",
                        f"topic_codes contains {code!r}; accepted codes are {', '.join(TOPIC_CODES)}.",
                        "topic_codes",
                    ),
                    [],
                )
            if code not in seen:
                seen.append(code)
        return None, seen

    def _check_filing(self, filing_reference: object) -> Optional[dict]:
        if filing_reference is None:
            return None
        if not isinstance(filing_reference, str):
            return _err(
                422,
                "INVALID_FILING_REFERENCE",
                "filing_reference must be a docket event reference string such as \"DKT-20260717-02\".",
                "filing_reference",
            )
        return None

    def _check_statement_date(self, statement_date: object, effective_at: object, field: str = "statement_date"):
        if _parse_date(statement_date) is None if isinstance(statement_date, str) else True:
            return _err(
                422,
                "INVALID_STATEMENT_DATE",
                f"{field} {statement_date!r} is not a civil date; accepted form is YYYY-MM-DD such as 2026-07-17.",
                field,
            )
        midnight = _ny_midnight_utc(statement_date)
        if midnight is not None and _parse_instant(effective_at) < midnight:
            return _err(
                422,
                "EFFECTIVE_BEFORE_STATEMENT_DATE",
                f"effective_at {effective_at!r} falls before midnight New York time on statement_date "
                f"{statement_date}; a statement cannot count before the day it was made.",
                "effective_at",
            )
        return None

    def _check_effective_at(self, effective_at: object) -> Optional[dict]:
        if not isinstance(effective_at, str) or _parse_instant(effective_at) is None:
            return _err(
                422,
                "INVALID_EFFECTIVE_AT",
                f"effective_at {effective_at!r} is not an RFC 3339 instant; accepted form is "
                f"2026-07-17T18:30:00Z.",
                "effective_at",
            )
        return None

    def _commit(self, entries: Dict[str, StatementEntry], order: List[str], seq: int) -> Optional[dict]:
        """Validate the complete candidate state, then install it; nothing is written on refusal."""
        candidate = self.config.model_dump()
        candidate["entries"] = {key: row.model_dump() for key, row in entries.items()}
        candidate["entry_order"] = list(order)
        candidate["entry_seq"] = seq
        try:
            new_config = MainModel(**candidate)
        except Exception as exc:  # pydantic validation of the candidate state
            return _err(422, "INVALID_STATE", f"the resulting records would be invalid: {exc}", "state")
        try:
            validate_authoring(self.config.model_dump(), new_config.model_dump(), "seed")
        except ValueError as exc:
            return _err(422, "INVALID_STATE", str(exc), "state")
        self.config = new_config
        return None

    def _next_id_and_seq(self) -> tuple:
        new_id = self._alloc_entry_id()
        return new_id, max(self.config.entry_seq, int(new_id[4:]))

    # -- public write tools -----------------------------------------------
    @tool
    def record_statement(
        self,
        witness_key: str,
        text: str,
        statement_date: str,
        effective_at: str,
        source_type: str,
        hearing_key: Optional[str] = None,
        topic_codes: Optional[List[str]] = None,
        filing_reference: Optional[str] = None,
    ) -> dict:
        """Record a witness's first usable statement, or a fresh one after a withdrawal.

        Allowed only while the witness has no live entry; a witness with current testimony must
        be changed with amend_statement. The entry is stored once, never edited, and is staged as
        SCHEDULED when effective_at is still in the future. Refusals change nothing.

        Args:
            witness_key: One of W-01 through W-05, from list_witness_files; must have no live entry.
            text: Wording as asserted by the witness, 1 to 4,000 characters.
            statement_date: Civil date the statement was made, YYYY-MM-DD in America/New_York.
            effective_at: RFC 3339 UTC instant it counts from, strictly after the witness's
                last_effective_at; e.g. 2026-07-20T15:30:00Z.
            source_type: WRITTEN_STATEMENT, INTERVIEW or HEARING_TESTIMONY.
            hearing_key: H-1 or H-2, required with HEARING_TESTIMONY and refused otherwise.
            topic_codes: Shared codes SAFETY, DISCIPLINE, POLICY, RECORDING; defaults to empty.
            filing_reference: Docket event reference copied from BriefHearings; provenance only.

        Returns:
            entry (new entry_id, wording, effective_at, status_label UNCHANGED, effectiveness) and the
            updated witness row; call snapshot_effective_testimony to hand the wording downstream.
        """
        if not isinstance(witness_key, str) or witness_key not in self.witness_files:
            return _err(
                404,
                "WITNESS_NOT_FOUND",
                f"witness_key {witness_key!r} is not one of W-01 through W-05.",
                "witness_key",
            )
        for problem in (
            self._check_text(text),
            self._check_effective_at(effective_at),
            self._check_source(source_type, hearing_key),
            self._check_filing(filing_reference),
        ):
            if problem is not None:
                return problem
        problem = self._check_statement_date(statement_date, effective_at)
        if problem is not None:
            return problem
        topics_error, topics = self._check_topics(topic_codes)
        if topics_error is not None:
            return topics_error

        latest = self._latest_entry(witness_key)
        if latest is not None:
            return _err(
                409,
                "ENTRY_ALREADY_EFFECTIVE",
                f"{witness_key} already has live entry {latest.entry_id}; use amend_statement to change wording.",
                "witness_key",
            )
        last_at = self._last_effective_at(witness_key)
        if last_at is not None and _parse_instant(effective_at) <= _parse_instant(last_at):
            return _err(
                409,
                "NON_MONOTONIC_EFFECTIVE_AT",
                f"effective_at {effective_at} does not fall strictly after {witness_key}'s latest "
                f"effective instant {last_at}; each entry must enter force later than the ones before it.",
                "effective_at",
            )

        now = self._now()
        new_id, new_seq = self._next_id_and_seq()
        entry = StatementEntry(
            entry_id=new_id,
            case_key=CASE_KEY,
            witness_key=witness_key,
            text=text,
            statement_date=statement_date,
            effective_at=_norm_instant(_parse_instant(effective_at)),
            source_type=source_type,
            hearing_key=hearing_key if source_type == "HEARING_TESTIMONY" else None,
            topic_codes=topics,
            recorded_at=now,
            filing_reference=filing_reference,
        )
        entries = dict(self.config.entries)
        entries[new_id] = entry
        order = list(self.config.entry_order) + [new_id]
        refusal = self._commit(entries, order, new_seq)
        if refusal is not None:
            return refusal
        return {
            "entry": self._entry_view(self.config.entries[new_id], now),
            "witness": self._witness_view(witness_key, now),
        }

    @tool
    def amend_statement(
        self,
        witness_key: str,
        expected_latest_entry_id: str,
        text: str,
        effective_at: str,
        basis_reference: str,
        statement_date: Optional[str] = None,
        source_type: Optional[str] = None,
        hearing_key: Optional[str] = None,
        topic_codes: Optional[List[str]] = None,
        filing_reference: Optional[str] = None,
    ) -> dict:
        """Supersede a witness's current entry with corrected wording, keeping the old text as history.

        The new entry carries status CORRECTED and its effective_at is the date a brief must
        display. The replaced entry keeps its full wording but leaves active retrieval. A stale
        expectation is refused so a colleague's newer entry is never overwritten.

        Args:
            witness_key: Witness file being amended, W-01 through W-05.
            expected_latest_entry_id: latest_entry_id read from list_witness_files or
                open_witness_file; a mismatch is refused 412 and the current row is returned.
            text: New wording replacing the earlier statement, 1 to 4,000 characters; never merged.
            effective_at: RFC 3339 UTC instant the correction counts from, strictly after the
                superseded entry's in_force_from.
            basis_reference: Non-empty statement of why the picture changed, e.g. the 30 May 2026
                signal-maintenance log.
            statement_date: Civil date the amended statement was made; defaults to the New York date.
            source_type: WRITTEN_STATEMENT, INTERVIEW or HEARING_TESTIMONY; defaults to WRITTEN_STATEMENT.
            hearing_key: H-1 or H-2, required with HEARING_TESTIMONY and refused otherwise.
            topic_codes: Replacement array of shared topic codes; defaults to empty.
            filing_reference: Docket event reference from BriefHearings; provenance only.

        Returns:
            entry (new entry_id marked CORRECTED), superseded_entry_id and the updated witness row;
            re-read with open_witness_file include_history to see the replaced wording.
        """
        if not isinstance(witness_key, str) or witness_key not in self.witness_files:
            return _err(
                404,
                "WITNESS_NOT_FOUND",
                f"witness_key {witness_key!r} is not one of W-01 through W-05.",
                "witness_key",
            )
        now = self._now()
        head = self._latest_entry(witness_key)
        if head is None:
            return _err(
                409,
                "NO_LIVE_ENTRY",
                f"{witness_key} has no live entry to amend; use record_statement to enter a statement.",
                "witness_key",
            )
        if not isinstance(expected_latest_entry_id, str):
            return _err(
                422,
                "INVALID_EXPECTED_LATEST",
                "expected_latest_entry_id must be the entry id string read from open_witness_file.",
                "expected_latest_entry_id",
            )
        if expected_latest_entry_id != head.entry_id:
            return {
                "error": {
                    "status": 412,
                    "code": "STALE_ENTRY",
                    "message": (
                        f"expected_latest_entry_id {expected_latest_entry_id} is no longer the head entry "
                        f"on {witness_key}; current head is {head.entry_id}."
                    ),
                    "field": "expected_latest_entry_id",
                },
                "witness": self._witness_view(witness_key, now),
            }
        if not _non_blank(basis_reference):
            return _err(
                422,
                "BASIS_REFERENCE_REQUIRED",
                "basis_reference must say what changed the picture; an amendment is never accepted without one.",
                "basis_reference",
            )
        resolved_source = "WRITTEN_STATEMENT" if source_type is None else source_type
        for problem in (
            self._check_text(text),
            self._check_effective_at(effective_at),
            self._check_source(resolved_source, hearing_key),
            self._check_filing(filing_reference),
        ):
            if problem is not None:
                return problem
        resolved_date = statement_date
        if resolved_date is None:
            resolved_date = _ny_date_of(_norm_instant(_parse_instant(effective_at)))
        problem = self._check_statement_date(resolved_date, effective_at)
        if problem is not None:
            return problem
        topics_error, topics = self._check_topics(topic_codes)
        if topics_error is not None:
            return topics_error
        if _parse_instant(effective_at) <= _parse_instant(self._in_force_from(head)):
            return _err(
                409,
                "NON_MONOTONIC_EFFECTIVE_AT",
                f"effective_at {effective_at} must fall strictly after {head.entry_id}'s in-force instant "
                f"{self._in_force_from(head)}; equal instants have no natural order.",
                "effective_at",
            )

        new_id, new_seq = self._next_id_and_seq()
        entry = StatementEntry(
            entry_id=new_id,
            case_key=CASE_KEY,
            witness_key=witness_key,
            text=text,
            statement_date=resolved_date,
            effective_at=_norm_instant(_parse_instant(effective_at)),
            source_type=resolved_source,
            hearing_key=hearing_key if resolved_source == "HEARING_TESTIMONY" else None,
            topic_codes=topics,
            supersedes_entry_id=head.entry_id,
            basis_reference=basis_reference,
            recorded_at=now,
            filing_reference=filing_reference,
        )
        predecessor = head.model_copy(update={"superseded_by_entry_id": new_id})
        entries = dict(self.config.entries)
        entries[predecessor.entry_id] = predecessor
        entries[new_id] = entry
        order = list(self.config.entry_order) + [new_id]
        refusal = self._commit(entries, order, new_seq)
        if refusal is not None:
            return refusal
        return {
            "entry": self._entry_view(self.config.entries[new_id], now),
            "superseded_entry_id": predecessor.entry_id,
            "witness": self._witness_view(witness_key, now),
        }

    @tool
    def withdraw_statement(
        self,
        witness_key: str,
        entry_id: str,
        withdrawal_reason: str,
        withdrawn_at: Optional[str] = None,
        filing_reference: Optional[str] = None,
    ) -> dict:
        """Retire a witness's current entry as a dated, reasoned tombstone (status REVOKED).

        The wording is retained for history but leaves active retrieval, and the entry it
        superseded is not revived, so the witness has no usable testimony until reinstate_statement
        or record_statement is called. Retired history cannot be withdrawn again.

        Args:
            witness_key: Witness file the entry belongs to, W-01 through W-05.
            entry_id: Entry to retire; must equal the witness's latest_entry_id read from
                list_witness_files or open_witness_file.
            withdrawal_reason: Non-empty explanation, e.g. the witness no longer confirms the alarm.
            withdrawn_at: RFC 3339 UTC instant of the withdrawal; defaults to the current clock
                instant and may not be later than now. For an entry already in force it must fall
                at or after that in-force instant - strictly after the reinstatement instant once
                the entry was restored, so the retirement always takes effect - and a staged entry
                not yet in force is cancelled by the same call.
            filing_reference: Docket event reference copied from BriefHearings; provenance only.

        Returns:
            entry with status_label REVOKED, withdrawn_at and the retained text, plus the updated
            witness row whose effective_entry_id and latest_entry_id are now null.
        """
        if not isinstance(witness_key, str) or witness_key not in self.witness_files:
            return _err(
                404,
                "WITNESS_NOT_FOUND",
                f"witness_key {witness_key!r} is not one of W-01 through W-05.",
                "witness_key",
            )
        now = self._now()
        if not isinstance(entry_id, str):
            return _err(422, "INVALID_ENTRY_ID", "entry_id must be a statement entry id string.", "entry_id")
        target = self.config.entries.get(entry_id)
        if target is None or target.witness_key != witness_key:
            return _err(
                404,
                "ENTRY_NOT_FOUND",
                f"entry_id {entry_id!r} is not an entry on witness file {witness_key}.",
                "entry_id",
            )
        latest = self._latest_entry(witness_key)
        if latest is None or latest.entry_id != entry_id:
            return {
                "error": {
                    "status": 409,
                    "code": "ENTRY_NOT_LATEST",
                    "message": (
                        f"{entry_id} on {witness_key} is already superseded or withdrawn and cannot be "
                        f"withdrawn again; latest entry is {latest.entry_id if latest else 'none'}."
                    ),
                    "field": "entry_id",
                },
                "witness": self._witness_view(witness_key, now),
            }
        if not _non_blank(withdrawal_reason):
            return _err(
                422,
                "WITHDRAWAL_REASON_REQUIRED",
                "withdrawal_reason must explain why the statement no longer stands.",
                "withdrawal_reason",
            )
        problem = self._check_filing(filing_reference)
        if problem is not None:
            return problem
        stamp = now
        if withdrawn_at is not None:
            problem = self._check_effective_at(withdrawn_at)
            if problem is not None:
                return _err(
                    422,
                    "INVALID_WITHDRAWN_AT",
                    f"withdrawn_at {withdrawn_at!r} is not an RFC 3339 instant; accepted form is "
                    f"2026-07-17T21:15:00Z.",
                    "withdrawn_at",
                )
            stamp = _norm_instant(_parse_instant(withdrawn_at))
        stamp_dt = _parse_instant(stamp)
        now_dt = _parse_instant(now)
        in_force = self._in_force_from(target)
        in_force_dt = _parse_instant(in_force)
        restored = target.reinstated_at is not None and not self._withdrawal_active(target)
        if stamp_dt > now_dt:
            return _err(
                422,
                "INVALID_WITHDRAWN_AT",
                f"withdrawn_at {stamp} is later than the current instant {now}; a withdrawal cannot "
                f"be future-dated.",
                "withdrawn_at",
            )
        if restored:
            # The entry is in force from its reinstatement instant, so a stamp at or before that
            # instant would be stored without ever retiring the wording; refuse it instead. A stamp
            # after it is stored as the later act, so the retirement wins over the reinstatement.
            if stamp_dt <= in_force_dt:
                return _err(
                    422,
                    "INVALID_WITHDRAWN_AT",
                    f"{entry_id} was reinstated in force from {in_force}; withdrawn_at {stamp} must "
                    f"fall strictly after that reinstatement instant, otherwise the withdrawal would "
                    f"not retire the entry.",
                    "withdrawn_at",
                )
        elif in_force_dt <= now_dt and stamp_dt < in_force_dt:
            return _err(
                422,
                "INVALID_WITHDRAWN_AT",
                f"withdrawn_at {stamp} must fall at or after the entry's in-force instant {in_force} "
                f"and at or before the current instant {now}.",
                "withdrawn_at",
            )

        updates = {
            "withdrawn_at": stamp,
            "withdrawal_reason": withdrawal_reason,
        }
        if filing_reference is not None:
            updates["filing_reference"] = filing_reference
        retired = target.model_copy(update=updates)
        entries = dict(self.config.entries)
        entries[entry_id] = retired
        refusal = self._commit(entries, list(self.config.entry_order), self.config.entry_seq)
        if refusal is not None:
            return refusal
        return {
            "entry": self._entry_view(self.config.entries[entry_id], now),
            "witness": self._witness_view(witness_key, now),
        }

    @tool
    def reinstate_statement(
        self,
        witness_key: str,
        entry_id: str,
        effective_at: str,
        reason: str,
        expected_entry_count: int,
    ) -> dict:
        """Restore a withdrawn entry to force when the withdrawal was mistaken, with a dated reason.

        Refused once newer testimony exists for that witness, so a reinstatement never rewrites
        current truth. A future effective_at stages the entry: it stays out of active retrieval
        until that instant, when its in-force date becomes the reinstatement instant.

        Args:
            witness_key: Witness file the withdrawn entry belongs to, W-01 through W-05.
            entry_id: Withdrawn entry to restore, read from open_witness_file with include_history
                true.
            effective_at: RFC 3339 UTC instant the entry again counts from, stored as reinstated_at;
                must fall strictly after both the original effective_at and the withdrawal instant.
            reason: Non-empty explanation of why the withdrawal was mistaken.
            expected_entry_count: entry_count reported by a prior read of this witness; a different
                count is refused 412 so history is re-read first.

        Returns:
            the restored entry with its prior label, reinstated_at and in_force_from, plus the
            recomputed witness row; entry_count is unchanged because no new entry is created.
        """
        if not isinstance(witness_key, str) or witness_key not in self.witness_files:
            return _err(
                404,
                "WITNESS_NOT_FOUND",
                f"witness_key {witness_key!r} is not one of W-01 through W-05.",
                "witness_key",
            )
        now = self._now()
        if isinstance(expected_entry_count, bool) or not isinstance(expected_entry_count, int):
            return _err(
                422,
                "INVALID_EXPECTED_ENTRY_COUNT",
                "expected_entry_count must be the integer entry_count reported by a prior read.",
                "expected_entry_count",
            )
        current_count = len(self._witness_entries(witness_key))
        if expected_entry_count != current_count:
            return {
                "error": {
                    "status": 412,
                    "code": "ENTRY_COUNT_CHANGED",
                    "message": (
                        f"{witness_key} now has entry_count {current_count}, not {expected_entry_count}; "
                        f"re-read the file before reinstating."
                    ),
                    "field": "expected_entry_count",
                },
                "witness": self._witness_view(witness_key, now),
            }
        if not isinstance(entry_id, str):
            return _err(422, "INVALID_ENTRY_ID", "entry_id must be a statement entry id string.", "entry_id")
        target = self.config.entries.get(entry_id)
        if target is None or target.witness_key != witness_key:
            return _err(
                404,
                "ENTRY_NOT_FOUND",
                f"entry_id {entry_id!r} is not an entry on witness file {witness_key}.",
                "entry_id",
            )
        if not self._withdrawal_active(target):
            return _err(
                409,
                "ENTRY_NOT_WITHDRAWN",
                f"{entry_id} on {witness_key} is not currently withdrawn, so there is nothing to reinstate.",
                "entry_id",
            )
        for other in self._witness_entries(witness_key):
            if other.entry_id == entry_id:
                continue
            if self._effectiveness(other, now) not in ("EFFECTIVE", "SCHEDULED"):
                continue
            if _parse_instant(self._in_force_from(other)) >= _parse_instant(self._in_force_from(target)):
                return _err(
                    409,
                    "NEWER_ENTRY_EXISTS",
                    f"{witness_key} has since recorded {other.entry_id} in force from "
                    f"{self._in_force_from(other)}; reinstating {entry_id} would overwrite newer testimony.",
                    "entry_id",
                )
        if not _non_blank(reason):
            return _err(
                422,
                "REINSTATEMENT_REASON_REQUIRED",
                "reason must explain why the withdrawal was mistaken and the statement stands.",
                "reason",
            )
        problem = self._check_effective_at(effective_at)
        if problem is not None:
            return problem
        stamp = _norm_instant(_parse_instant(effective_at))
        withdrawn_instant = _parse_instant(target.withdrawn_at)
        if _parse_instant(stamp) <= _parse_instant(target.effective_at) or _parse_instant(stamp) <= withdrawn_instant:
            return _err(
                422,
                "INVALID_EFFECTIVE_AT",
                f"effective_at {stamp} must fall strictly after the entry's effective_at "
                f"{target.effective_at} and its withdrawal instant {target.withdrawn_at}.",
                "effective_at",
            )

        restored = target.model_copy(
            update={
                "reinstated_at": stamp,
                "reinstatement_reason": reason,
                "reinstatement_count": target.reinstatement_count + 1,
            }
        )
        entries = dict(self.config.entries)
        entries[entry_id] = restored
        refusal = self._commit(entries, list(self.config.entry_order), self.config.entry_seq)
        if refusal is not None:
            return refusal
        return {
            "entry": self._entry_view(self.config.entries[entry_id], now),
            "witness": self._witness_view(witness_key, now),
        }


TOOL_CLASS = BriefWitnesses
