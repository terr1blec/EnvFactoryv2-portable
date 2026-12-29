"""AdvisorDigest - summary desk ledger at Fernwell Partners.

One authoritative free-text client summary per advisory household under a fixed
3,000 Unicode code-point cap, with code-point capacity readback on every read,
atomic replace and append writes, and immutable accepted revisions kept apart
from superseded history.
"""

from __future__ import annotations

import functools
import inspect
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database availability differs by host
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover - fall back to a UTC offset
    ZoneInfo = None  # type: ignore[assignment]

LIMIT_CHARS = 3000
LIMIT_ROWS_DEFAULT = 20
COUNTING_RULE = "unicode_code_points"
STEWARD_NAME = "Tobias Lindqvist"
NOTE_MAX_CHARS = 200
REFERENCES_MAX = 5
WRITE_KINDS = ("client_session", "client_call", "constraint_check", "compression_revision")


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class Practice(BaseModel):
    """Fixed practice context carried on every household summary."""

    name: str = "Fernwell Partners"
    city: str = "Portland"
    region: str = "Oregon"
    timezone: str = "America/Los_Angeles"
    currency: str = "USD"


class Provenance(BaseModel):
    """Who prompted an accepted revision; references stay opaque."""

    kind: Literal[
        "seeded_opening",
        "client_session",
        "client_call",
        "constraint_check",
        "compression_revision",
    ]
    note: str
    references: List[str] = Field(default_factory=list)


class SummaryRevision(BaseModel):
    """One immutable accepted revision of a household summary."""

    revision_id: str
    summary_id: str
    sequence: int = Field(ge=1, description="1-based revision order, 1 = oldest.")
    text: str = Field(description="Summary prose exactly as accepted, never trimmed.")
    used_chars: int = Field(ge=0, description="Code-point count of text.")
    accepted_at: str = Field(description="ISO 8601 timestamp with the America/Los_Angeles offset.")
    accepted_by: str = STEWARD_NAME
    write_mode: Literal["replace", "append"]
    provenance: Provenance
    status: Literal["current", "superseded"]
    superseded_at: Optional[str] = None
    superseded_by_revision_id: Optional[str] = None


class HouseholdSummary(BaseModel):
    """The authoritative ledger record for one advisory household."""

    summary_id: str
    household_id: str
    household_label: str
    client_name: str
    lead_advisor: str
    practice: Practice = Field(default_factory=Practice)
    current_revision_id: str
    history_count: int = Field(default=0, ge=0)


class CapacityPolicy(BaseModel):
    """Internal constant anchoring the hard cap and its counting rule."""

    limit_chars: int = LIMIT_CHARS
    counting_rule: str = COUNTING_RULE
    normalization: str = "none"
    whitespace_trimming: str = "none"


# ---------------------------------------------------------------------------
# Seed prose
# ---------------------------------------------------------------------------

REV1_FACTS = (
    "OKONKWO HOUSEHOLD SUMMARY - SUMMARY DESK LEDGER, FERNWELL PARTNERS\n"
    "Practice: Fernwell Partners, Portland, Oregon, America/Los_Angeles. Reporting currency USD. "
    "Valuation snapshot 2025-10-31 close.\n"
    "Household: Nadia Okonkwo. Lead advisor: Rowan Whitfield. Summary desk steward: Tobias Lindqvist.\n"
    "\n"
    "Accounts. Two accounts are covered by this summary. The taxable brokerage account totals 1,462,000 USD "
    "and the traditional IRA totals 918,000 USD at the 2025-10-31 close. Neither account carries a borrowing "
    "balance.\n"
    "\n"
    "Single-issuer concentration. A durable single_issuer_cap of 12% of an account's market value applies to "
    "both accounts, effective 2025-09-30. It replaced the earlier comfort range the household used while the "
    "accounts were being consolidated, and the client asked that the figure be written in one place for both "
    "accounts.\n"
    "\n"
    "Borrowing. leveraged_borrowing against the traditional IRA has been prohibited since 2025-08-05. No "
    "margin, leverage or loan against the retirement account is permitted, and the client asked that the "
    "prohibition be restated at every review.\n"
    "\n"
    "Tobacco. On 2025-11-12 the client confirmed a durable exclusion of tobacco producers and nicotine-related "
    "issuers from both accounts. The exclusion rests on the client's own wording and was not drafted by the "
    "desk.\n"
    "\n"
    "Liquidity. A liquidity_floor of 10% of each account's market value applies to both accounts. Cash and "
    "money market balances count toward the floor.\n"
    "\n"
    "Review history. The 2025-09-30 single-issuer decision, the 2025-11-12 tobacco exclusion and the "
    "2025-08-05 borrowing prohibition were confirmed in conversation and recorded by the steward in this "
    "ledger. The restriction register remains the authority on current values; this summary states the facts "
    "in the client's own terms.\n"
)

REV2_FACTS = (
    "OKONKWO HOUSEHOLD SUMMARY - SUMMARY DESK LEDGER, FERNWELL PARTNERS\n"
    "Practice: Fernwell Partners, Portland, Oregon, America/Los_Angeles. Reporting currency USD. "
    "Valuation snapshot 2026-03-31 close.\n"
    "Household: Nadia Okonkwo. Lead advisor: Rowan Whitfield. Summary desk steward: Tobias Lindqvist.\n"
    "\n"
    "Accounts. Two accounts are covered by this summary. The taxable brokerage account totals 1,470,000 USD "
    "and the traditional IRA totals 928,000 USD at the 2026-03-31 close. Neither account carries a borrowing "
    "balance.\n"
    "\n"
    "Single-issuer concentration. Following the 2026-04-14 client decision, a durable single_issuer_cap of 8% "
    "of an account's market value applies to both accounts. The earlier 12% comfort figure no longer governs "
    "either account. A position above 8% needs either a recorded exception or a reduction.\n"
    "\n"
    "Liquidity. A liquidity_floor of 10% of each account's market value applies to both accounts. Cash and "
    "money market balances count toward the floor.\n"
    "\n"
    "Borrowing. leveraged_borrowing against the traditional IRA has been prohibited since 2025-08-05. No "
    "margin, leverage or loan against the retirement account is permitted.\n"
    "\n"
    "Tobacco. On 2025-11-12 the client confirmed a durable exclusion of tobacco producers and nicotine-related "
    "issuers from both accounts. The exclusion is durable and is restated in the client's own words whenever "
    "she raises it.\n"
    "\n"
    "Excluded issuers. Northvale Defense Systems is recorded as an excluded issuer for both accounts in the "
    "restriction register.\n"
    "\n"
    "Review history. The 2026-04-14 tightening of the single-issuer cap moved the 12% figure into history; the "
    "steward kept the earlier wording in the revision trail rather than overwriting it. The 2025-11-12 tobacco "
    "exclusion and the 2025-08-05 borrowing prohibition are unchanged.\n"
)

REV3_FACTS = (
    "OKONKWO HOUSEHOLD SUMMARY - SUMMARY DESK LEDGER, FERNWELL PARTNERS\n"
    "Practice: Fernwell Partners, Portland, Oregon, America/Los_Angeles. Reporting currency USD. "
    "Valuation snapshot 2026-07-17 close.\n"
    "Household: Nadia Okonkwo. Lead advisor: Rowan Whitfield. Summary desk steward: Tobias Lindqvist.\n"
    "\n"
    "Accounts. Two accounts are covered by this summary. The taxable brokerage account totals 1,480,000 USD "
    "and the traditional IRA totals 942,000 USD at the 2026-07-17 close. Neither account carries a borrowing "
    "balance.\n"
    "\n"
    "Stated holdings at the 2026-07-17 close. Taxable brokerage: Alder Ridge Utilities 118,400 USD (8.0% of "
    "the account), Cascade Grid Holdings 96,200 USD (6.5%), Northvale Defense Systems 44,400 USD (3.0%), "
    "Meridian Harbor Bank 59,200 USD (4.0%), cash and money market 148,000 USD (10.0%). Traditional IRA: "
    "Alder Ridge Utilities 103,620 USD (11.0%), Cascade Grid Holdings 56,520 USD (6.0%), Kestrel Total Market "
    "Fund 603,000 USD (64.0%), cash 178,860 USD (19.0%). Every percentage is a share of that account's market "
    "value.\n"
    "\n"
    "Single-issuer concentration. A durable single_issuer_cap of 8% of an account's market value has applied to "
    "both accounts since 2026-04-14. A position above that share needs either a recorded exception or a "
    "reduction.\n"
    "\n"
    "Utilities sector. A durable sector_cap_utilities limit of 25% of an account's market value has applied to "
    "both accounts since 2026-05-02.\n"
    "\n"
    "Liquidity. A liquidity_floor of 10% of each account's market value applies to both accounts. Cash and "
    "money market balances count toward the floor.\n"
    "\n"
    "Borrowing. leveraged_borrowing against the traditional IRA has been prohibited since 2025-08-05. No "
    "margin, leverage or loan against the retirement account is permitted.\n"
    "\n"
    "Tobacco. On 2025-11-12 the client confirmed a durable exclusion of tobacco producers and nicotine-related "
    "issuers from both accounts. She restated the exclusion in her own words on 2026-07-20: nothing is to "
    "touch nicotine.\n"
    "\n"
    "IRA concentration exception. On 2026-06-18 the client granted a single-issuer exception for the "
    "traditional IRA only, lifting the single-issuer cap for that account to 11% until it expires on "
    "2026-09-30. The exception does not reach the taxable account and it lapses on that date with no further "
    "action.\n"
    "\n"
    "Excluded issuers. Northvale Defense Systems is recorded as an excluded issuer for both accounts in the "
    "restriction register.\n"
)

_PREFERENCE_SENTENCES: List[str] = [
    "The household reads written material before any call and prefers plain-language explanations over market commentary.",
    "She asks that every recommendation cite the stated rule or register entry it rests on.",
    "She wants concentration, borrowing and sector exposure discussed before performance.",
    "She prefers that account boundaries stay explicit, so an IRA-only permission is never described as household-wide.",
    "She reviews goals each quarter with her advisor and keeps a one-page note of open commitments between reviews.",
    "She has asked that any temporary permission carry a calendar end date in writing.",
    "She expects a lapsed permission to be described plainly in the current summary rather than dropped silently.",
    "She prefers scheduled quarterly contact to ad hoc calls and keeps a record of every meeting.",
    "She expects the summary to be readable on its own by any advisor on the desk without a briefing.",
    "She does not want marketing material sent to the household.",
    "She does not want tax or estate commentary mixed into the investment record.",
    "She reads the summary at the start of each review cycle and expects superseded wording to stay behind the current text.",
    "She has asked to be told in advance when a stated limit is tested exactly at its cap.",
    "She keeps her own copy of every accepted revision and reconciles it with the desk at the review session.",
    "She prefers that the taxable brokerage and the traditional IRA are described in separate sentences.",
    "She wants any change to a durable limit named as durable and dated, not described as temporary.",
    "She has asked that borrowing statements refer to the retirement account by name.",
    "She prefers that the summary record the date of the valuation snapshot it relies on.",
    "She has asked for a short written note after each session listing open commitments and their due dates.",
    "She expects the steward to say when no change was made as well as when one was changed.",
    "She prefers that account names be spelled out in full rather than abbreviated in any written note.",
    "She asks that the note always name the valuation date its figures come from.",
    "She wants every open commitment written with a plain due date beside it.",
    "She has asked to be told in writing whenever a temporary permission comes to an end.",
    "She prefers that compliance results be quoted together with the rule they were tested against.",
    "She keeps a printed copy of the accepted revision in her own file at home.",
    "She prefers a short note after each quarter rather than a long annual report.",
    "She asks that the desk avoid jargon and explain any figure it repeats to her.",
]

def _compose(facts: str, target: int) -> str:
    """Build a revision body of exactly ``target`` code points of genuine prose.

    The standing-preference paragraph is filled with distinct, readable sentences
    from ``_PREFERENCE_SENTENCES``; the last sentence is trimmed at a word boundary
    when needed so the body lands exactly on the pinned code-point count. No word is
    ever repeated as filler and nothing is normalised or trimmed afterwards.
    """
    text = facts.rstrip()
    lead = "\n\nClient preferences and standing notes. "
    used: List[int] = []
    with_lead = False
    for index, sentence in enumerate(_PREFERENCE_SENTENCES):
        separator = lead if not with_lead else " "
        if len(text) + len(separator) + len(sentence) <= target:
            text = text + separator + sentence
            used.append(index)
            with_lead = True
    gap = target - len(text)
    if gap < 0:
        raise ValueError(
            f"seed prose is {-gap} code points longer than the pinned length {target}"
        )
    if gap == 0:
        return text
    if not used:  # pragma: no cover - defensive
        raise ValueError("seed prose fits no preference sentence at all")
    for index, sentence in enumerate(_PREFERENCE_SENTENCES):
        if index in used:
            continue
        if 1 + len(sentence) == gap:
            return text + " " + sentence
    best = ""
    for index, sentence in enumerate(_PREFERENCE_SENTENCES):
        if index in used:
            continue
        words = sentence.rstrip(".").split()
        for count in range(len(words), 0, -1):
            candidate = " " + " ".join(words[:count]) + "."
            if len(candidate) <= gap:
                if len(candidate) > len(best):
                    best = candidate
                break
    if best:
        text = text + best
    gap = target - len(text)
    if gap > 0:
        text = text + " " * gap
    if len(text) != target:  # pragma: no cover - defensive
        raise ValueError(f"seed prose measured {len(text)} code points, expected {target}")
    return text


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _seed_revisions() -> Dict[str, SummaryRevision]:
    rev1_text = _compose(REV1_FACTS, 2648)
    rev2_text = _compose(REV2_FACTS, 2731)
    rev3_text = _compose(REV3_FACTS, 2866)
    return {
        "REV-OKONKWO-0001": SummaryRevision(
            revision_id="REV-OKONKWO-0001",
            summary_id="SUM-OKONKWO-Q3",
            sequence=1,
            text=rev1_text,
            used_chars=len(rev1_text),
            accepted_at="2025-11-18T10:15:00-08:00",
            accepted_by=STEWARD_NAME,
            write_mode="replace",
            provenance=Provenance(
                kind="seeded_opening",
                note="Opening ledger revision for the Okonkwo household.",
                references=[],
            ),
            status="superseded",
            superseded_at="2026-04-16T14:40:00-07:00",
            superseded_by_revision_id="REV-OKONKWO-0002",
        ),
        "REV-OKONKWO-0002": SummaryRevision(
            revision_id="REV-OKONKWO-0002",
            summary_id="SUM-OKONKWO-Q3",
            sequence=2,
            text=rev2_text,
            used_chars=len(rev2_text),
            accepted_at="2026-04-16T14:40:00-07:00",
            accepted_by=STEWARD_NAME,
            write_mode="replace",
            provenance=Provenance(
                kind="seeded_opening",
                note="April revision: 8% single-issuer cap recorded after the 2026-04-14 decision.",
                references=["single_issuer_cap@2026-04-14"],
            ),
            status="superseded",
            superseded_at="2026-06-24T09:20:00-07:00",
            superseded_by_revision_id="REV-OKONKWO-0003",
        ),
        "REV-OKONKWO-0003": SummaryRevision(
            revision_id="REV-OKONKWO-0003",
            summary_id="SUM-OKONKWO-Q3",
            sequence=3,
            text=rev3_text,
            used_chars=len(rev3_text),
            accepted_at="2026-06-24T09:20:00-07:00",
            accepted_by=STEWARD_NAME,
            write_mode="replace",
            provenance=Provenance(
                kind="client_session",
                note=(
                    "Q2 review update: 8% single-issuer cap, 25% utilities cap and the June IRA "
                    "exception recorded."
                ),
                references=["single_issuer_cap@2026-04-14", "sector_cap_utilities@2026-05-02"],
            ),
            status="current",
            superseded_at=None,
            superseded_by_revision_id=None,
        ),
    }


def _seed_summaries() -> Dict[str, HouseholdSummary]:
    return {
        "HH-OKONKWO": HouseholdSummary(
            summary_id="SUM-OKONKWO-Q3",
            household_id="HH-OKONKWO",
            household_label="Okonkwo household",
            client_name="Nadia Okonkwo",
            lead_advisor="Rowan Whitfield",
            practice=Practice(),
            current_revision_id="REV-OKONKWO-0003",
            history_count=2,
        )
    }


class MainModel(BaseModel):
    """Complete AdvisorDigest state."""

    current_time: str = "2026-07-20T15:00:00+00:00"
    capacity_policy: CapacityPolicy = Field(default_factory=CapacityPolicy)
    summaries: Dict[str, HouseholdSummary] = Field(default_factory=_seed_summaries)
    revisions: Dict[str, SummaryRevision] = Field(default_factory=_seed_revisions)


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/summaries", "/revisions"],
    "advance": [],
    "protected": [
        "/revisions/*/revision_id",
        "/revisions/*/summary_id",
        "/revisions/*/sequence",
        "/revisions/*/text",
        "/revisions/*/used_chars",
        "/revisions/*/accepted_at",
        "/revisions/*/accepted_by",
        "/revisions/*/write_mode",
        "/revisions/*/status",
        "/revisions/*/superseded_at",
        "/revisions/*/superseded_by_revision_id",
    ],
    "collections": {},
}

_IMMUTABLE_REVISION_FIELDS = (
    "summary_id",
    "sequence",
    "text",
    "used_chars",
    "accepted_at",
    "accepted_by",
    "write_mode",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states that break ledger invariants."""
    before_revisions = before.get("revisions") or {}
    after_revisions = after.get("revisions") or {}
    after_summaries = after.get("summaries") or {}

    for revision_id, previous in before_revisions.items():
        if revision_id not in after_revisions:
            raise ValueError(
                f"Revision {revision_id} is retained history and cannot be deleted; accept a new "
                "revision instead."
            )
        current = after_revisions[revision_id]
        for field in _IMMUTABLE_REVISION_FIELDS:
            if previous.get(field) != current.get(field):
                raise ValueError(
                    f"Revision {revision_id} field {field} is immutable: recorded value "
                    f"{previous.get(field)!r} cannot become {current.get(field)!r}; accept a new "
                    "revision instead."
                )

    summary_ids = {s.get("summary_id") for s in after_summaries.values()}

    for revision_id, revision in after_revisions.items():
        text = revision.get("text")
        if not isinstance(text, str) or not text:
            raise ValueError(f"Revision {revision_id} needs non-empty text.")
        if not text.strip():
            raise ValueError(f"Revision {revision_id} text must not be blank.")
        if len(text) > LIMIT_CHARS:
            raise ValueError(
                f"Revision {revision_id} text measures {len(text)} code points; the hard limit is "
                f"{LIMIT_CHARS}."
            )
        if revision.get("used_chars") != len(text):
            raise ValueError(
                f"Revision {revision_id} used_chars {revision.get('used_chars')!r} must equal the "
                f"{len(text)} Unicode code points of its text."
            )
        status = revision.get("status")
        if status == "current":
            if revision.get("superseded_at") is not None or revision.get(
                "superseded_by_revision_id"
            ) is not None:
                raise ValueError(
                    f"Revision {revision_id} is current, so superseded_at and "
                    "superseded_by_revision_id must be null."
                )
        elif status == "superseded":
            if not revision.get("superseded_at") or not revision.get("superseded_by_revision_id"):
                raise ValueError(
                    f"Revision {revision_id} is superseded, so superseded_at and "
                    "superseded_by_revision_id must both be set."
                )
        else:
            raise ValueError(
                f"Revision {revision_id} status {status!r} must be current or superseded."
            )
        if revision.get("summary_id") not in summary_ids:
            raise ValueError(
                f"Revision {revision_id} points at summary {revision.get('summary_id')!r}, which does "
                "not exist."
            )

    for summary in after_summaries.values():
        summary_id = summary.get("summary_id")
        rows = [r for r in after_revisions.values() if r.get("summary_id") == summary_id]
        current_rows = [r for r in rows if r.get("status") == "current"]
        if len(current_rows) != 1:
            raise ValueError(
                f"Summary {summary_id} must have exactly one current revision, found "
                f"{len(current_rows)}."
            )
        if summary.get("current_revision_id") != current_rows[0].get("revision_id"):
            raise ValueError(
                f"Summary {summary_id} current_revision_id "
                f"{summary.get('current_revision_id')!r} must equal the current revision "
                f"{current_rows[0].get('revision_id')!r}."
            )
        expected_history = len(rows) - 1
        if summary.get("history_count") != expected_history:
            raise ValueError(
                f"Summary {summary_id} history_count {summary.get('history_count')!r} must equal the "
                f"{expected_history} superseded revisions retained for it."
            )
        sequences = [r.get("sequence") for r in rows]
        if len(set(sequences)) != len(sequences):
            raise ValueError(f"Summary {summary_id} has duplicate revision sequences {sequences}.")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
    payload: dict = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    payload.update(extra)
    return {"success": False, "error": payload}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str(value) -> bool:
    return isinstance(value, str) and not isinstance(value, bool)


def _refuse_unknown_parameters(func):
    """Refuse undeclared keyword arguments instead of raising a TypeError.

    The public signature stays exactly as declared: the wrapper forwards only known
    keywords and returns the documented refusal envelope for anything else, before the
    tool body touches state.
    """
    signature = inspect.signature(func)
    accepted = tuple(signature.parameters)

    @functools.wraps(func)
    def guarded(*args, **kwargs):
        unexpected = sorted(str(key) for key in kwargs if key not in accepted)
        if unexpected:
            return _error("unknown_parameter", "Unsupported parameter.", unexpected[0])
        return func(*args, **kwargs)

    guarded.__signature__ = signature
    return guarded


def _capacity(used: int) -> dict:
    return {
        "limit": LIMIT_CHARS,
        "used": used,
        "remaining": LIMIT_CHARS - used,
        "counting_rule": COUNTING_RULE,
    }


def _local_stamp(iso_value: str) -> str:
    """Render an ISO instant with the practice timezone offset."""
    try:
        instant = datetime.fromisoformat(iso_value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return iso_value
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    if ZoneInfo is not None:
        try:
            return instant.astimezone(ZoneInfo("America/Los_Angeles")).isoformat()
        except Exception:  # pragma: no cover - missing tz database
            pass
    return instant.astimezone(timezone.utc).isoformat()


def _revision_prefix(summary: HouseholdSummary) -> str:
    household = summary.household_id
    tail = household.split("-", 1)[1] if "-" in household else household
    return f"REV-{tail}-"


class AdvisorDigest:
    """Summary desk ledger for Fernwell Partners."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _current_revision(self, summary: HouseholdSummary) -> Optional[SummaryRevision]:
        return self.config.revisions.get(summary.current_revision_id)

    def _current_capacity(self, summary: HouseholdSummary) -> dict:
        revision = self._current_revision(summary)
        used = len(revision.text) if revision is not None else 0
        return _capacity(used)

    def _used_now(self, summary: HouseholdSummary) -> int:
        revision = self._current_revision(summary)
        return len(revision.text) if revision is not None else 0

    def _next_revision_id(self, summary: HouseholdSummary) -> str:
        prefix = _revision_prefix(summary)
        highest = 0
        for revision_id in self.config.revisions:
            if revision_id.startswith(prefix):
                suffix = revision_id[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate = highest + 1
        while f"{prefix}{candidate:04d}" in self.config.revisions:
            candidate += 1
        return f"{prefix}{candidate:04d}"

    def _next_sequence(self, summary: HouseholdSummary) -> int:
        sequences = [
            r.sequence
            for r in self.config.revisions.values()
            if r.summary_id == summary.summary_id
        ]
        return (max(sequences) if sequences else 0) + 1

    def _commit_write(
        self,
        summary: HouseholdSummary,
        new_text: str,
        write_mode: Literal["replace", "append"],
        provenance: Provenance,
    ) -> dict:
        previous = self.config.revisions[summary.current_revision_id]
        stamp = _local_stamp(self.config.current_time)
        new_id = self._next_revision_id(summary)
        sequence = self._next_sequence(summary)
        new_revision = SummaryRevision(
            revision_id=new_id,
            summary_id=summary.summary_id,
            sequence=sequence,
            text=new_text,
            used_chars=len(new_text),
            accepted_at=stamp,
            accepted_by=STEWARD_NAME,
            write_mode=write_mode,
            provenance=provenance,
            status="current",
            superseded_at=None,
            superseded_by_revision_id=None,
        )
        updated_previous = previous.model_copy(
            update={
                "status": "superseded",
                "superseded_at": stamp,
                "superseded_by_revision_id": new_id,
            }
        )
        updated_summary = summary.model_copy(
            update={
                "current_revision_id": new_id,
                "history_count": summary.history_count + 1,
            }
        )
        new_revision.model_dump()
        updated_previous.model_dump()
        updated_summary.model_dump()

        self.config.revisions[new_id] = new_revision
        self.config.revisions[previous.revision_id] = updated_previous
        self.config.summaries[summary.household_id] = updated_summary
        return self._write_response(updated_summary, new_revision, previous.revision_id)

    def _write_response(
        self,
        summary: HouseholdSummary,
        revision: SummaryRevision,
        previous_revision_id: str,
    ) -> dict:
        used = len(revision.text)
        return {
            "summary_id": summary.summary_id,
            "household_id": summary.household_id,
            "current_revision_id": revision.revision_id,
            "previous_revision_id": previous_revision_id,
            "sequence": revision.sequence,
            "write_mode": revision.write_mode,
            "text": revision.text,
            "used_chars": used,
            "capacity": _capacity(used),
            "accepted_at": revision.accepted_at,
            "accepted_by": revision.accepted_by,
            "provenance": revision.provenance.model_dump(),
            "history_count": summary.history_count,
        }

    def _validate_provenance(self, value):
        if not isinstance(value, dict):
            return None, _error(
                "invalid_provenance",
                "provenance must be an object with kind, note and optional references.",
                "provenance",
            )
        unknown = sorted(key for key in value if key not in ("kind", "note", "references"))
        if unknown:
            return None, _error(
                "invalid_provenance",
                f"provenance accepts only kind, note and references; found {', '.join(unknown)}.",
                "provenance",
            )
        kind = value.get("kind")
        if kind not in WRITE_KINDS:
            return None, _error(
                "invalid_provenance",
                "provenance.kind must be one of client_session, client_call, constraint_check, "
                "compression_revision.",
                "provenance",
            )
        note = value.get("note")
        if not _is_str(note):
            return None, _error(
                "invalid_provenance",
                "provenance.note is required and must be a string of at most "
                f"{NOTE_MAX_CHARS} Unicode code points.",
                "provenance",
            )
        if len(note) > NOTE_MAX_CHARS:
            return None, _error(
                "invalid_provenance",
                f"provenance.note measures {len(note)} Unicode code points; the maximum is "
                f"{NOTE_MAX_CHARS}.",
                "provenance",
            )
        references = value.get("references", [])
        if not isinstance(references, list) or isinstance(references, tuple):
            return None, _error(
                "invalid_provenance",
                "provenance.references must be an array of at most "
                f"{REFERENCES_MAX} strings.",
                "provenance",
            )
        if len(references) > REFERENCES_MAX:
            return None, _error(
                "invalid_provenance",
                f"provenance.references holds {len(references)} entries; the maximum is "
                f"{REFERENCES_MAX}.",
                "provenance",
            )
        for entry in references:
            if not _is_str(entry):
                return None, _error(
                    "invalid_provenance",
                    "every provenance.references entry must be a string.",
                    "provenance",
                )
        try:
            provenance = Provenance(
                kind=kind, note=note, references=list(references)
            )
        except Exception:
            return None, _error(
                "invalid_provenance",
                "provenance could not be stored as given.",
                "provenance",
            )
        return provenance, None

    # ---- public tools -----------------------------------------------------

    @tool
    @_refuse_unknown_parameters
    def list_summaries(
        self, client_query: Optional[str] = None
    ) -> dict:
        """List household summaries with current revision and capacity readback.

        Cold discovery for an operator with no prior conversation: returns the household
        and summary handles, the revision id a write must present as
        ``expected_revision_id``, and the capacity of the accepted current text. Summary
        text is never returned here.

        Args:
            client_query: Optional case-insensitive substring matched against the client
                name and the household label; omit to list every household summary.

        Returns:
            ``summaries`` rows (summary_id, household_id, household_label, client_name,
            lead_advisor, current_revision_id, capacity, history_count) plus
            ``total_count``; an unmatched query returns an empty array, not an error.
        """
        if client_query is not None and not _is_str(client_query):
            return _error(
                "invalid_argument",
                "client_query must be a string when supplied.",
                "client_query",
            )
        needle = client_query.lower() if client_query is not None else None
        rows: List[dict] = []
        for household_id in sorted(self.config.summaries):
            summary = self.config.summaries[household_id]
            if needle is not None:
                haystack = (summary.client_name + " " + summary.household_label).lower()
                if needle not in haystack:
                    continue
            rows.append(
                {
                    "summary_id": summary.summary_id,
                    "household_id": summary.household_id,
                    "household_label": summary.household_label,
                    "client_name": summary.client_name,
                    "lead_advisor": summary.lead_advisor,
                    "current_revision_id": summary.current_revision_id,
                    "capacity": self._current_capacity(summary),
                    "history_count": summary.history_count,
                }
            )
        return {"summaries": rows, "total_count": len(rows)}

    @tool
    @_refuse_unknown_parameters
    def get_summary(self, household_id: str) -> dict:
        """Read the accepted current summary revision verbatim with its capacity.

        Read-only. Returns only the current revision: no superseded text is included, and
        ``history_count`` merely states that earlier revisions exist (read them with
        list_revisions and get_revision).

        Args:
            household_id: Household handle from list_summaries, e.g. HH-OKONKWO.

        Returns:
            Household identity and practice, the current revision_id (the
            ``expected_revision_id`` writes must present), sequence, verbatim text,
            accepted_at, accepted_by, write_mode, provenance, ``capacity`` (limit 3000,
            used, remaining, counting_rule) and history_count.
        """
        if not _is_str(household_id):
            return _error(
                "invalid_argument", "household_id must be a string.", "household_id"
            )
        summary = self.config.summaries.get(household_id)
        if summary is None:
            return _error(
                "household_not_found",
                "No summary ledger exists for this household handle.",
                "household_id",
            )
        revision = self._current_revision(summary)
        used = len(revision.text) if revision is not None else 0
        return {
            "summary_id": summary.summary_id,
            "household_id": summary.household_id,
            "household_label": summary.household_label,
            "client_name": summary.client_name,
            "lead_advisor": summary.lead_advisor,
            "practice": summary.practice.model_dump(),
            "revision_id": revision.revision_id if revision is not None else None,
            "sequence": revision.sequence if revision is not None else None,
            "text": revision.text if revision is not None else "",
            "accepted_at": revision.accepted_at if revision is not None else None,
            "accepted_by": revision.accepted_by if revision is not None else None,
            "write_mode": revision.write_mode if revision is not None else None,
            "provenance": (
                revision.provenance.model_dump() if revision is not None else None
            ),
            "capacity": _capacity(used),
            "history_count": summary.history_count,
        }

    @tool
    @_refuse_unknown_parameters
    def list_revisions(
        self, household_id: str, limit: int = 20, offset: int = 0
    ) -> dict:
        """List revision history metadata newest-first, without text bodies.

        Read-only. Each row separates current truth from superseded wording; read a body
        with get_revision using a revision_id from this page.

        Args:
            household_id: Household handle from list_summaries, e.g. HH-OKONKWO.
            limit: Maximum rows to return, valid range 1-100, default 20; a value above
                100 clamps to 100 and a value below 1 is refused with
                invalid_pagination.
            offset: Zero-based row offset into the newest-first history; negative values
                are refused with invalid_pagination.

        Returns:
            ``revisions`` rows (revision_id, sequence, accepted_at, accepted_by,
            used_chars, write_mode, provenance.kind, status, superseded_at,
            superseded_by_revision_id) plus total_count, returned, offset and limit.
        """
        if not _is_str(household_id):
            return _error(
                "invalid_argument", "household_id must be a string.", "household_id"
            )
        summary = self.config.summaries.get(household_id)
        if summary is None:
            return _error(
                "household_not_found",
                "No summary ledger exists for this household handle.",
                "household_id",
            )
        if limit is not None and not _is_int(limit):
            return _error(
                "invalid_pagination", "limit must be an integer.", "limit"
            )
        if offset is not None and not _is_int(offset):
            return _error(
                "invalid_pagination", "offset must be an integer.", "offset"
            )
        page_limit = LIMIT_ROWS_DEFAULT if limit is None else limit
        page_offset = 0 if offset is None else offset
        if page_offset < 0:
            return _error(
                "invalid_pagination",
                "offset must be zero or greater.",
                "offset",
            )
        if page_limit < 1:
            return _error(
                "invalid_pagination",
                "limit must be 1 or greater.",
                "limit",
            )
        page_limit = min(100, page_limit)
        rows = sorted(
            (
                r
                for r in self.config.revisions.values()
                if r.summary_id == summary.summary_id
            ),
            key=lambda r: r.sequence,
            reverse=True,
        )
        page = rows[page_offset: page_offset + page_limit]
        return {
            "household_id": summary.household_id,
            "total_count": len(rows),
            "returned": len(page),
            "offset": page_offset,
            "limit": page_limit,
            "revisions": [
                {
                    "revision_id": revision.revision_id,
                    "sequence": revision.sequence,
                    "accepted_at": revision.accepted_at,
                    "accepted_by": revision.accepted_by,
                    "used_chars": revision.used_chars,
                    "write_mode": revision.write_mode,
                    "provenance": {"kind": revision.provenance.kind},
                    "status": revision.status,
                    "superseded_at": revision.superseded_at,
                    "superseded_by_revision_id": revision.superseded_by_revision_id,
                }
                for revision in page
            ],
        }

    @tool
    @_refuse_unknown_parameters
    def get_revision(self, revision_id: str) -> dict:
        """Read the verbatim stored text of any accepted revision.

        Read-only. A superseded revision is returned with ``historical`` true and without a
        capacity block, so earlier wording can be quoted without being mistaken for the
        current summary.

        Args:
            revision_id: Revision id from get_summary or list_revisions, e.g.
                REV-OKONKWO-0001.

        Returns:
            summary_id, household_id, sequence, verbatim text, used_chars, accepted_at,
            accepted_by, write_mode, provenance, status, superseded_at,
            superseded_by_revision_id, historical and the summary's current_revision_id.
        """
        if not _is_str(revision_id):
            return _error(
                "invalid_argument", "revision_id must be a string.", "revision_id"
            )
        revision = self.config.revisions.get(revision_id)
        if revision is None:
            return _error(
                "revision_not_found",
                "No revision with this id exists in the ledger.",
                "revision_id",
            )
        summary = next(
            (
                candidate
                for candidate in self.config.summaries.values()
                if candidate.summary_id == revision.summary_id
            ),
            None,
        )
        historical = revision.status == "superseded"
        payload = {
            "revision_id": revision.revision_id,
            "summary_id": revision.summary_id,
            "household_id": summary.household_id if summary is not None else None,
            "sequence": revision.sequence,
            "text": revision.text,
            "used_chars": len(revision.text),
            "accepted_at": revision.accepted_at,
            "accepted_by": revision.accepted_by,
            "write_mode": revision.write_mode,
            "provenance": revision.provenance.model_dump(),
            "status": revision.status,
            "superseded_at": revision.superseded_at,
            "superseded_by_revision_id": revision.superseded_by_revision_id,
            "historical": historical,
            "current_revision_id": (
                summary.current_revision_id if summary is not None else None
            ),
        }
        if not historical:
            payload["capacity"] = _capacity(len(revision.text))
        return payload

    # ---- public write tools -----------------------------------------------

    @tool
    @_refuse_unknown_parameters
    def replace_summary(
        self,
        household_id: str,
        text: str,
        expected_revision_id: str,
        provenance: dict,
    ) -> dict:
        """Record one atomic full replacement of a household summary.

        Writes. The supplied text is the whole new summary, stored verbatim and measured in
        Unicode code points with no normalization or trimming. Exactly 3,000 code points is
        accepted with zero remaining; a longer draft is refused in one operation with the
        compression target in ``over_by`` and the previous accepted revision untouched.

        Args:
            household_id: Household handle from list_summaries, e.g. HH-OKONKWO.
            text: Complete new summary text, non-blank and at most 3,000 code points.
            expected_revision_id: Lost-update guard; the revision_id last reported by
                get_summary. A stale value is refused with revision_conflict.
            provenance: Object with kind (client_session, client_call, constraint_check or
                compression_revision), note (at most 200 code points) and optional
                references (at most 5 opaque strings owned by other desks).

        Returns:
            The accepted revision: current_revision_id, previous_revision_id, sequence,
            verbatim text, used_chars, capacity (limit, used, remaining, counting_rule),
            accepted_at, provenance and history_count.
        """
        summary, failure = self._begin_write(household_id, expected_revision_id)
        if failure is not None:
            return failure
        if not _is_str(text):
            return _error(
                "invalid_argument", "text must be a string.", "text"
            )
        if not text.strip():
            return _error(
                "summary_text_empty",
                "The replacement text is blank; retire a fact by rewriting the summary, never "
                "by blanking it.",
                "text",
            )
        parsed_provenance, failure = self._validate_provenance(provenance)
        if failure is not None:
            return failure
        draft_chars = len(text)
        if draft_chars > LIMIT_CHARS:
            return self._capacity_refusal(summary, draft_chars, "text", replace=True)
        return self._commit_write(summary, text, "replace", parsed_provenance)

    @tool
    @_refuse_unknown_parameters
    def append_summary(
        self,
        household_id: str,
        text_to_append: str,
        expected_revision_id: str,
        provenance: dict,
    ) -> dict:
        """Add a fragment to the current summary as one atomic revision.

        Writes. The new text is the current text followed immediately by the fragment with
        no separator inserted, and only that total is measured; the previous text survives
        unchanged as a verbatim prefix. Opening capacity allows 134 more code points, so a
        short dated note fits while a full rewrite must use replace_summary.

        Args:
            household_id: Household handle from list_summaries, e.g. HH-OKONKWO.
            text_to_append: Non-blank fragment concatenated verbatim to the current text.
            expected_revision_id: Lost-update guard; the revision_id last reported by
                get_summary. A stale value is refused with revision_conflict.
            provenance: Object with kind (client_session, client_call, constraint_check or
                compression_revision), note (at most 200 code points) and optional
                references (at most 5 opaque strings owned by other desks).

        Returns:
            The accepted revision with write_mode append: current_revision_id,
            previous_revision_id, sequence, resulting text, used_chars, capacity,
            accepted_at, provenance and history_count.
        """
        summary, failure = self._begin_write(household_id, expected_revision_id)
        if failure is not None:
            return failure
        if not _is_str(text_to_append):
            return _error(
                "invalid_argument", "text_to_append must be a string.", "text_to_append"
            )
        if not text_to_append.strip():
            return _error(
                "summary_text_empty",
                "The fragment is blank; nothing was appended and the current summary is "
                "unchanged.",
                "text_to_append",
            )
        parsed_provenance, failure = self._validate_provenance(provenance)
        if failure is not None:
            return failure
        current = self._current_revision(summary)
        result_text = (current.text if current is not None else "") + text_to_append
        draft_chars = len(result_text)
        if draft_chars > LIMIT_CHARS:
            return self._capacity_refusal(
                summary, draft_chars, "text_to_append", replace=False
            )
        return self._commit_write(summary, result_text, "append", parsed_provenance)

    # ---- write helpers ----------------------------------------------------

    def _begin_write(self, household_id, expected_revision_id):
        if not _is_str(household_id):
            return None, _error(
                "invalid_argument", "household_id must be a string.", "household_id"
            )
        summary = self.config.summaries.get(household_id)
        if summary is None:
            return None, _error(
                "household_not_found",
                "No summary ledger exists for this household handle.",
                "household_id",
            )
        if not _is_str(expected_revision_id):
            return None, _error(
                "invalid_argument",
                "expected_revision_id must be the revision_id last reported by get_summary.",
                "expected_revision_id",
            )
        if expected_revision_id != summary.current_revision_id:
            return None, _error(
                "revision_conflict",
                "expected_revision_id is no longer the current revision; re-read get_summary, "
                "re-apply the edit and resubmit. Nothing was written.",
                "expected_revision_id",
                current_revision_id=summary.current_revision_id,
                expected_revision_id=expected_revision_id,
                capacity=self._current_capacity(summary),
            )
        return summary, None

    def _capacity_refusal(self, summary, draft_chars, field, replace):
        used = self._used_now(summary)
        over_by = draft_chars - LIMIT_CHARS
        if replace:
            message = (
                f"Draft measures {draft_chars} Unicode code points; the hard limit is "
                f"{LIMIT_CHARS}."
            )
        else:
            message = (
                f"Resulting text would measure {draft_chars} Unicode code points; the hard "
                f"limit is {LIMIT_CHARS}."
            )
        return _error(
            "summary_capacity_exceeded",
            message
            + f" Compress {over_by} code points of narrative; the current revision of {used} "
            "code points is unchanged.",
            field,
            limit=LIMIT_CHARS,
            used=used,
            remaining=LIMIT_CHARS - used,
            draft_chars=draft_chars,
            over_by=over_by,
            counting_rule=COUNTING_RULE,
            current_revision_id=summary.current_revision_id,
        )


DATABASE_SCHEMA = [
    Practice,
    Provenance,
    SummaryRevision,
    HouseholdSummary,
    CapacityPolicy,
    MainModel,
]

TOOL_CLASS = AdvisorDigest

