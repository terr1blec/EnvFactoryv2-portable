"""PlatformDocs — Juniper Hosting's versioned migration-guide documentation library.

The documentation librarian serves the numbered, dated, supersedable versions of the
site-migration guide and maintains them (stage, amend, discard, publish, withdraw,
reinstate).  Requirement lines are frozen per version; the library never observes a
client's site.
"""

import hashlib
import ipaddress
import json
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

GUIDE_SLUG = "migrate"
CANONICAL_URL = "https://docs.juniperhost.net/migrate"
PUBLISHER = "Juniper Hosting"
GUIDE_TITLE = "Migration guide: moving a site onto Juniper Hosting"
GUIDE_CREATED_AT = "2026-01-12T17:00:00Z"
ACTOR = "documentation_librarian"
PUBLISH_TOLERANCE_SECONDS = 300
OPENING_TIME = "2026-07-20T16:00:00+00:00"
# Sentinel distinguishing "parameter omitted" from an explicitly supplied JSON null.
_UNSET = "__omit_effective_to__"
OPEN_SENTINELS = ("", "open", "none", "null")

VERSION_STATES = ["draft", "current", "superseded", "withdrawn"]
STANDING_CODES = [
    "current",
    "superseded",
    "withdrawn",
    "not_yet_effective",
    "expired",
    "draft",
    "no_current_version",
]
WITHDRAWAL_REASON_CODES = [
    "incorrect_nameservers",
    "incorrect_network",
    "incorrect_ttl",
    "unsafe_instructions",
    "superseded_in_error",
    "wrong_audience",
    "legal_or_policy",
    "other",
]
EVENT_TYPES = [
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "published",
    "superseded",
    "withdrawn",
    "reinstated",
]

VersionState = Literal["draft", "current", "superseded", "withdrawn"]
WithdrawalReasonCode = Literal[
    "incorrect_nameservers",
    "incorrect_network",
    "incorrect_ttl",
    "unsafe_instructions",
    "superseded_in_error",
    "wrong_audience",
    "legal_or_policy",
    "other",
]
EventType = Literal[
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "published",
    "superseded",
    "withdrawn",
    "reinstated",
]
DateTimeString = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# ---------------------------------------------------------------------------
# refusals and instant helpers
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal control-flow error carrying a public refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = _refuse(code, message, field)


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO 8601 instant string")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field} must be an ISO 8601 instant, got {value!r}")
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must carry a UTC offset, e.g. 2026-07-20T16:00:00Z")
    return parsed.astimezone(timezone.utc)


def _instant(value: str, field: str) -> datetime:
    try:
        return _parse_instant(value, field)
    except ValueError as exc:
        raise _Refusal("invalid_instant", str(exc), field)


def _fmt_instant(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond:06d}Z"
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _archived_url(version_number: int) -> str:
    return f"{CANONICAL_URL}/v{version_number}"


def _norm_fqdn(raw: str) -> str:
    text = raw.strip().lower()
    if text.endswith("."):
        text = text[:-1]
    return text


def _valid_fqdn(name: str) -> bool:
    if not name or len(name) > 253 or "." not in name:
        return False
    for label in name.split("."):
        if not label or len(label) > 63:
            return False
        if label.startswith("-") or label.endswith("-"):
            return False
        for char in label:
            if not (char.isascii() and (char.isalnum() or char == "-")):
                return False
    return True


def _content_digest(
    version_number: int,
    change_summary: Optional[str],
    effective_from: Optional[str],
    effective_to: Optional[str],
    requirements: "Requirements",
) -> str:
    payload = {
        "guide_slug": GUIDE_SLUG,
        "version_number": version_number,
        "change_summary": change_summary,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "requirements": {
            "target_nameservers": list(requirements.target_nameservers or []),
            "serving_network": requirements.serving_network,
            "serving_network_holder": requirements.serving_network_holder,
            "delegation_ttl_seconds": requirements.delegation_ttl_seconds,
            "save_ahead_minimum_seconds": requirements.save_ahead_minimum_seconds,
            "requirement_notes": list(requirements.requirement_notes or []),
        },
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class Requirements(BaseModel):
    """Frozen requirement lines belonging to one guide version."""

    target_nameservers: Optional[List[str]] = Field(
        default=None,
        description="Exactly two FQDNs the delegation must be saved to; compared as a lowercase unordered set.",
    )
    serving_network: Optional[str] = Field(
        default=None, description="IPv4 CIDR block the host serves from, stored in network-address form."
    )
    serving_network_holder: Optional[str] = Field(
        default=None, description="Organization the serving network must be registered to in public registry records."
    )
    delegation_ttl_seconds: Optional[int] = Field(
        default=None, description="Delegation TTL the host requires, in seconds."
    )
    save_ahead_minimum_seconds: Optional[int] = Field(
        default=None,
        description="Minimum interval in seconds between saving the delegation and the verification read.",
    )
    requirement_notes: Optional[List[str]] = Field(
        default=None, description="Ordered human-readable requirement lines; stated but not machine-compared."
    )


class Guide(BaseModel):
    """Stable identity of the single migration guide and its pointers."""

    guide_slug: str = Field(default=GUIDE_SLUG, description="Stable identifier of the guide; always `migrate`.")
    title: str = Field(default=GUIDE_TITLE, description="Human title of the guide.")
    canonical_url: str = Field(default=CANONICAL_URL, description="Published address of the current version.")
    publisher: str = Field(default=PUBLISHER, description="Organization that states the requirements.")
    current_version_number: Optional[int] = Field(
        default=4, description="Version the library currently stands behind; null when none stands."
    )
    open_draft_version_number: Optional[int] = Field(
        default=None, description="The one draft number being edited; null when no draft is open."
    )
    created_at: str = Field(default=GUIDE_CREATED_AT, description="UTC instant the guide was first published.")


class GuideVersion(BaseModel):
    """One numbered, dated, immutable-once-published snapshot of the guide."""

    guide_slug: str = Field(default=GUIDE_SLUG, description="Guide the version belongs to.")
    version_number: int = Field(default=1, description="Positive, contiguous version number.")
    state: VersionState = Field(default="draft", description="draft, current, superseded or withdrawn.")
    source_url: Optional[str] = Field(default=None, description="Canonical URL while current, archived URL once retired.")
    published_at: Optional[str] = Field(default=None, description="Server-stamped publication instant; null while draft.")
    effective_from: Optional[str] = Field(default=None, description="Inclusive UTC instant from which the version applies.")
    effective_to: Optional[str] = Field(default=None, description="Exclusive UTC instant after which it stops; null is open-ended.")
    change_summary: Optional[str] = Field(default=None, description="What changed versus the superseded version.")
    supersedes_version_number: Optional[int] = Field(default=None, description="Published version this one replaced.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Later version that replaced this one.")
    withdrawn_at: Optional[str] = Field(default=None, description="Server-stamped withdrawal instant.")
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = Field(default=None, description="Coded withdrawal reason.")
    withdrawal_note: Optional[str] = Field(default=None, description="Librarian explanation stored with the withdrawal.")
    content_digest: Optional[str] = Field(default=None, description="SHA-256 over the frozen header and requirement lines.")
    requirements: Requirements = Field(default_factory=Requirements, description="Frozen requirement lines.")
    withdrawn_while_current: bool = Field(
        default=False, description="Internal flag: the withdrawal removed the guide's current pointer."
    )


class VersionEvent(BaseModel):
    """Append-only audit row for one librarian action on a version."""

    event_reference: str = Field(default="evt_0001", description="Opaque, increasing event identifier.")
    guide_slug: str = Field(default=GUIDE_SLUG, description="Guide the event concerns.")
    version_number: int = Field(default=1, description="Version the event concerns.")
    event_type: EventType = Field(default="draft_created", description="Closed set of librarian event types.")
    occurred_at: str = Field(default=OPENING_TIME, description="Server-clock UTC instant of the action.")
    actor: str = Field(default=ACTOR, description="The single operator this library serves.")
    note: Optional[str] = Field(default=None, description="Text carried from the action.")
    reason_code: Optional[WithdrawalReasonCode] = Field(default=None, description="Withdrawal reason code, when relevant.")


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------
def _legacy_requirements() -> Requirements:
    return Requirements(
        target_nameservers=["ns1.juniperhost.net", "ns2.juniperhost.net"],
        serving_network="203.0.113.0/24",
        serving_network_holder="Juniper Hosting",
        delegation_ttl_seconds=3600,
        save_ahead_minimum_seconds=3600,
        requirement_notes=["Save the delegation well ahead of verification."],
    )


def _current_requirements() -> Requirements:
    return Requirements(
        target_nameservers=["ns1.juniperhost.net", "ns2.juniperhost.net"],
        serving_network="198.51.100.0/24",
        serving_network_holder="Juniper Hosting",
        delegation_ttl_seconds=3600,
        save_ahead_minimum_seconds=7200,
        requirement_notes=["Save the delegation at least the stated interval before verifying it."],
    )


def _stamp_digest(version: GuideVersion) -> GuideVersion:
    version.content_digest = _content_digest(
        version.version_number,
        version.change_summary,
        version.effective_from,
        version.effective_to,
        version.requirements,
    )
    return version


def _seed_guide() -> Guide:
    return Guide()


def _seed_versions() -> Dict[str, GuideVersion]:
    rows = [
        _stamp_digest(
            GuideVersion(
                version_number=1,
                state="superseded",
                source_url=_archived_url(1),
                published_at="2026-01-12T17:00:00Z",
                effective_from="2026-01-12T17:00:00Z",
                effective_to=None,
                change_summary="Initial migration guide for moving a site onto Juniper Hosting.",
                supersedes_version_number=None,
                superseded_by_version_number=2,
                requirements=_legacy_requirements(),
            )
        ),
        _stamp_digest(
            GuideVersion(
                version_number=2,
                state="superseded",
                source_url=_archived_url(2),
                published_at="2026-02-10T18:00:00Z",
                effective_from="2026-02-10T18:00:00Z",
                effective_to=None,
                change_summary="Clarified the registrar save steps and the delegation TTL.",
                supersedes_version_number=1,
                superseded_by_version_number=3,
                requirements=_legacy_requirements(),
            )
        ),
        _stamp_digest(
            GuideVersion(
                version_number=3,
                state="withdrawn",
                source_url=_archived_url(3),
                published_at="2026-04-15T18:00:00Z",
                effective_from="2026-04-15T18:00:00Z",
                effective_to=None,
                change_summary="Added the save-ahead requirement line.",
                supersedes_version_number=2,
                superseded_by_version_number=4,
                withdrawn_at="2026-06-24T21:10:00Z",
                withdrawal_reason_code="incorrect_network",
                withdrawal_note="Named the wrong serving network for the Juniper edge.",
                requirements=_legacy_requirements(),
            )
        ),
        _stamp_digest(
            GuideVersion(
                version_number=4,
                state="current",
                source_url=CANONICAL_URL,
                published_at="2026-06-30T00:00:00Z",
                effective_from="2026-06-30T00:00:00Z",
                effective_to=None,
                change_summary="Names the Juniper nameserver pair and the 198.51.100.0/24 serving network.",
                supersedes_version_number=3,
                superseded_by_version_number=None,
                requirements=_current_requirements(),
            )
        ),
    ]
    return {str(row.version_number): row for row in rows}


def _seed_events() -> Dict[str, VersionEvent]:
    rows = [
        ("evt_0001", 1, "published", "2026-01-12T17:00:00Z", "Initial migration guide for moving a site onto Juniper Hosting.", None),
        ("evt_0002", 2, "published", "2026-02-10T18:00:00Z", "Clarified the registrar save steps and the delegation TTL.", None),
        ("evt_0003", 1, "superseded", "2026-02-10T18:00:00Z", None, None),
        ("evt_0004", 3, "published", "2026-04-15T18:00:00Z", "Added the save-ahead requirement line.", None),
        ("evt_0005", 2, "superseded", "2026-04-15T18:00:00Z", None, None),
        ("evt_0006", 3, "withdrawn", "2026-06-24T21:10:00Z", "Named the wrong serving network for the Juniper edge.", "incorrect_network"),
        ("evt_0007", 4, "published", "2026-06-30T00:00:00Z", "Names the Juniper nameserver pair and the 198.51.100.0/24 serving network.", None),
        ("evt_0008", 3, "superseded", "2026-06-30T00:00:00Z", None, None),
    ]
    events: Dict[str, VersionEvent] = {}
    for reference, number, event_type, occurred_at, note, reason in rows:
        events[reference] = VersionEvent(
            event_reference=reference,
            version_number=number,
            event_type=event_type,
            occurred_at=occurred_at,
            note=note,
            reason_code=reason,
        )
    return events


class MainModel(BaseModel):
    """Complete PlatformDocs state: the guide, its numbered versions and the audit trail."""

    current_time: str = Field(default=OPENING_TIME, description="Server clock, ISO 8601 UTC.")
    event_seq: int = Field(default=8, ge=0, description="Sequence for version event references.")
    guide: Guide = Field(default_factory=_seed_guide, description="The single migration guide.")
    versions: Dict[str, GuideVersion] = Field(default_factory=_seed_versions, description="Versions keyed by number.")
    events: Dict[str, VersionEvent] = Field(default_factory=_seed_events, description="Append-only version events.")


AUTHORING_POLICY = {
    "seed": ["/guide", "/versions"],
    "advance": [],
    "protected": ["/events"],
    "collections": {"/versions": {"key": "version_number"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the documentation state."""
    before_versions = before.get("versions") or {}
    after_versions = after.get("versions") or {}
    guide = after.get("guide") or {}

    for key, row in after_versions.items():
        if str(row.get("version_number")) != str(key):
            raise ValueError(
                f"version row {key!r} stores version_number {row.get('version_number')!r}; "
                "the row key must equal the version number"
            )

    currents = [key for key, row in after_versions.items() if row.get("state") == "current"]
    if len(currents) > 1:
        raise ValueError(f"at most one version may be current; found {sorted(currents)}")
    drafts = [key for key, row in after_versions.items() if row.get("state") == "draft"]
    if len(drafts) > 1:
        raise ValueError(f"at most one draft may be open; found {sorted(drafts)}")

    current_number = guide.get("current_version_number")
    if current_number is not None:
        row = after_versions.get(str(current_number))
        if row is None or row.get("state") != "current":
            raise ValueError(
                f"guide.current_version_number {current_number} must name a version whose state is 'current'"
            )
    draft_number = guide.get("open_draft_version_number")
    if draft_number is not None:
        row = after_versions.get(str(draft_number))
        if row is None or row.get("state") != "draft":
            raise ValueError(
                f"guide.open_draft_version_number {draft_number} must name a version whose state is 'draft'"
            )
    if drafts and draft_number is None:
        raise ValueError(
            f"version {drafts[0]} is a draft but guide.open_draft_version_number is null; set it to {drafts[0]}"
        )

    frozen = (
        "source_url",
        "published_at",
        "effective_from",
        "effective_to",
        "change_summary",
        "supersedes_version_number",
        "content_digest",
        "requirements",
    )
    for key, old in before_versions.items():
        if old.get("published_at") is None:
            continue
        new = after_versions.get(key)
        if new is None:
            raise ValueError(
                f"published version {key} cannot be deleted; withdraw it with a coded reason instead"
            )
        for name in frozen:
            if new.get(name) != old.get(name):
                raise ValueError(
                    f"version {key} field {name!r} is frozen after publication; publish a new numbered version instead"
                )

    for key, row in after_versions.items():
        req = row.get("requirements") or {}
        ttl = req.get("delegation_ttl_seconds")
        save = req.get("save_ahead_minimum_seconds")
        if isinstance(ttl, int) and isinstance(save, int) and save < ttl:
            raise ValueError(
                f"version {key} has save_ahead_minimum_seconds {save} below delegation_ttl_seconds {ttl}"
            )

    if (before.get("events") or {}) != (after.get("events") or {}):
        raise ValueError("version events are written only by librarian tools and cannot be authored")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class PlatformDocs:
    """Juniper Hosting's documentation library, worked by its documentation librarian."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        return _instant(self.config.current_time, "current_time")

    def _now_iso(self) -> str:
        return _fmt_instant(self._now())

    def _find(self, version_number: int) -> Optional[GuideVersion]:
        return self.config.versions.get(str(version_number))

    def _require_int(self, value, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("invalid_parameter", f"{field} must be an integer", field)
        return value

    def _require_str(self, value, field: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_parameter", f"{field} must be a string", field)
        return value

    def _require_positive_int(self, value, field: str) -> int:
        number = self._require_int(value, field)
        if number <= 0:
            raise _Refusal("invalid_parameter", f"{field} must be a positive integer number of seconds", field)
        return number

    def _require_version(self, version_number) -> GuideVersion:
        number = self._require_int(version_number, "version_number")
        version = self._find(number)
        if version is None:
            raise _Refusal(
                "unknown_version", f"no version {number} exists for guide {GUIDE_SLUG}", "version_number"
            )
        return version

    def _normalize_nameservers(self, values) -> List[str]:
        if not isinstance(values, list):
            raise _Refusal(
                "invalid_nameservers", "target_nameservers must be an array of exactly two FQDNs", "target_nameservers"
            )
        if len(values) != 2:
            raise _Refusal(
                "invalid_nameservers", "target_nameservers must contain exactly two FQDNs", "target_nameservers"
            )
        normalized: List[str] = []
        for item in values:
            if not isinstance(item, str):
                raise _Refusal(
                    "invalid_nameservers", "each target_nameservers entry must be a string FQDN", "target_nameservers"
                )
            name = _norm_fqdn(item)
            if not _valid_fqdn(name):
                raise _Refusal("invalid_nameservers", f"{item!r} is not a valid FQDN", "target_nameservers")
            if name in normalized:
                raise _Refusal(
                    "invalid_nameservers",
                    "target_nameservers must be two distinct FQDNs after normalization",
                    "target_nameservers",
                )
            normalized.append(name)
        return normalized

    def _normalize_network(self, value) -> str:
        if not isinstance(value, str) or "/" not in value:
            raise _Refusal(
                "invalid_network",
                "serving_network must be an IPv4 CIDR block with a prefix length, e.g. 198.51.100.0/24",
                "serving_network",
            )
        try:
            network = ipaddress.IPv4Network(value.strip(), strict=False)
        except ValueError:
            raise _Refusal(
                "invalid_network",
                f"{value!r} is not an IPv4 CIDR block with a prefix length",
                "serving_network",
            )
        return str(network)

    def _require_org(self, value) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal(
                "invalid_network_holder",
                "serving_network_holder must be a non-empty organization name",
                "serving_network_holder",
            )
        return value

    def _normalize_notes(self, values) -> List[str]:
        if not isinstance(values, list):
            raise _Refusal(
                "invalid_requirement_notes", "requirement_notes must be an array of text lines", "requirement_notes"
            )
        notes: List[str] = []
        for item in values:
            if not isinstance(item, str) or not item.strip():
                raise _Refusal(
                    "invalid_requirement_notes",
                    "each requirement_notes entry must be a non-empty string",
                    "requirement_notes",
                )
            notes.append(item)
        return notes

    def _next_free_number(self) -> int:
        candidate = 1
        if self.config.versions:
            candidate = max(int(number) for number in self.config.versions) + 1
        while str(candidate) in self.config.versions:
            candidate += 1
        return candidate

    def _highest_published_excluding(self, version_number: int) -> Optional[int]:
        numbers = [
            int(number)
            for number, row in self.config.versions.items()
            if row.published_at is not None and int(number) != version_number
        ]
        return max(numbers) if numbers else None

    def _later_published(self, version_number: int) -> Optional[int]:
        numbers = [
            int(number)
            for number, row in self.config.versions.items()
            if row.published_at is not None and int(number) > version_number
        ]
        return min(numbers) if numbers else None

    def _reinstatement_available(self, version: GuideVersion) -> bool:
        if not version.withdrawn_while_current:
            return False
        return self._later_published(version.version_number) is None

    def _window_contains(self, version: GuideVersion, as_of: datetime) -> bool:
        if version.effective_from is None:
            return False
        if as_of < _instant(version.effective_from, "effective_from"):
            return False
        if version.effective_to is not None and as_of >= _instant(version.effective_to, "effective_to"):
            return False
        return True

    def _standing(self, version: GuideVersion, as_of: datetime) -> str:
        if version.state == "draft":
            return "draft"
        if version.state == "withdrawn":
            return "withdrawn"
        if version.state == "superseded":
            return "superseded"
        if version.effective_from is not None and as_of < _instant(version.effective_from, "effective_from"):
            return "not_yet_effective"
        if version.effective_to is not None and as_of >= _instant(version.effective_to, "effective_to"):
            return "expired"
        return "current"

    def _record_event(
        self,
        version_number: int,
        event_type: EventType,
        note: Optional[str] = None,
        reason_code: Optional[str] = None,
        occurred_at: Optional[str] = None,
    ) -> VersionEvent:
        sequence = self.config.event_seq
        reference = f"evt_{sequence + 1:04d}"
        while reference in self.config.events:
            sequence += 1
            reference = f"evt_{sequence + 1:04d}"
        self.config.event_seq = sequence + 1
        event = VersionEvent(
            event_reference=reference,
            version_number=version_number,
            event_type=event_type,
            occurred_at=occurred_at or self._now_iso(),
            note=note,
            reason_code=reason_code,
        )
        self.config.events[reference] = event
        return event

    def _serialize_version(self, version: GuideVersion) -> dict:
        requirements = version.requirements
        return {
            "guide_slug": version.guide_slug,
            "version_number": version.version_number,
            "state": version.state,
            "source_url": version.source_url,
            "published_at": version.published_at,
            "effective_from": version.effective_from,
            "effective_to": version.effective_to,
            "change_summary": version.change_summary,
            "supersedes_version_number": version.supersedes_version_number,
            "superseded_by_version_number": version.superseded_by_version_number,
            "withdrawn_at": version.withdrawn_at,
            "withdrawal_reason_code": version.withdrawal_reason_code,
            "withdrawal_note": version.withdrawal_note,
            "content_digest": version.content_digest,
            "requirements": {
                "target_nameservers": list(requirements.target_nameservers)
                if requirements.target_nameservers is not None
                else None,
                "serving_network": requirements.serving_network,
                "serving_network_holder": requirements.serving_network_holder,
                "delegation_ttl_seconds": requirements.delegation_ttl_seconds,
                "save_ahead_minimum_seconds": requirements.save_ahead_minimum_seconds,
                "requirement_notes": list(requirements.requirement_notes)
                if requirements.requirement_notes is not None
                else None,
            },
        }

    def _serialize_event(self, event: VersionEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "guide_slug": event.guide_slug,
            "version_number": event.version_number,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "actor": event.actor,
            "note": event.note,
            "reason_code": event.reason_code,
        }

    # -- read tools ---------------------------------------------------------
    @tool
    def get_guide(self) -> dict:
        """Read the migration guide's identity and pointers.

        Returns:
            The guide record with guide_slug, title, canonical_url, publisher, created_at,
            current_version_number (null when no version stands) and
            open_draft_version_number (null when no draft is open).
        """
        guide = self.config.guide
        return {
            "guide_slug": guide.guide_slug,
            "title": guide.title,
            "canonical_url": guide.canonical_url,
            "publisher": guide.publisher,
            "current_version_number": guide.current_version_number,
            "open_draft_version_number": guide.open_draft_version_number,
            "created_at": guide.created_at,
        }

    @tool
    def list_versions(
        self,
        state: Optional[Literal["draft", "current", "superseded", "withdrawn"]] = None,
        usable_as_of: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the numbered version chain, highest version number first.

        Args:
            state: Optional state filter; one of draft, current, superseded, withdrawn.
            usable_as_of: Optional UTC instant (ISO 8601 with Z); keeps only versions whose
                effective window contains that instant (effective_from <= as_of < effective_to).
            limit: Page size, 1-100; defaults to 20.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            count, limit, offset, next_offset (offset of the next page or null) and results,
            each row carrying the version header and its frozen requirements.
        """
        try:
            if state is not None:
                if state not in VERSION_STATES:
                    raise _Refusal(
                        "unknown_state_code",
                        "state must be one of draft, current, superseded, withdrawn",
                        "state",
                    )
            limit_value = self._require_int(limit, "limit")
            offset_value = self._require_int(offset, "offset")
            if limit_value < 1 or limit_value > 100:
                raise _Refusal("invalid_parameter", "limit must be between 1 and 100", "limit")
            if offset_value < 0:
                raise _Refusal("invalid_parameter", "offset must be zero or greater", "offset")
            as_of = _instant(usable_as_of, "usable_as_of") if usable_as_of is not None else None

            rows = sorted(self.config.versions.values(), key=lambda row: row.version_number, reverse=True)
            if state is not None:
                rows = [row for row in rows if row.state == state]
            if as_of is not None:
                rows = [row for row in rows if self._window_contains(row, as_of)]

            total = len(rows)
            page = rows[offset_value : offset_value + limit_value]
            next_offset = offset_value + limit_value
            return {
                "count": total,
                "limit": limit_value,
                "offset": offset_value,
                "next_offset": next_offset if next_offset < total else None,
                "results": [self._serialize_version(row) for row in page],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_version(self, version_number: int) -> dict:
        """Read one exact numbered version with its frozen header and requirement lines.

        Args:
            version_number: Numbered version to read, from list_versions or get_guide's
                current_version_number.

        Returns:
            The version record with state, source_url, published_at, effective window,
            supersession links, withdrawal code/instant/note, content_digest and requirements;
            a draft shows published_at, source_url and content_digest as null.
        """
        try:
            version = self._require_version(version_number)
            return self._serialize_version(version)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def check_version_standing(self, version_number: int, as_of: Optional[str] = None) -> dict:
        """Check whether a pinned version still stands at an instant, and what replaced it.

        Args:
            version_number: The pinned version to evaluate, as pinned in a migration case's
                change record.
            as_of: Optional UTC instant (ISO 8601 with Z) at which standing is evaluated;
                omit to use the current clock.

        Returns:
            stands (true only for current inside its effective window), standing_code, state,
            source_url, published_at, effective window, replacement_version_number, withdrawal
            fields, guide_current_version_number, content_digest and the requirement lines.
        """
        try:
            version = self._require_version(version_number)
            moment = _instant(as_of, "as_of") if as_of is not None else self._now()
            code = self._standing(version, moment)
            if code == "current" and self.config.guide.current_version_number != version.version_number:
                code = "no_current_version"
            replacement = version.superseded_by_version_number
            if replacement is None and version.state in ("superseded", "withdrawn"):
                replacement = self._later_published(version.version_number)
            return {
                "guide_slug": version.guide_slug,
                "version_number": version.version_number,
                "as_of": _fmt_instant(moment),
                "stands": code == "current",
                "standing_code": code,
                "state": version.state,
                "source_url": version.source_url,
                "published_at": version.published_at,
                "effective_from": version.effective_from,
                "effective_to": version.effective_to,
                "replacement_version_number": replacement,
                "withdrawn_at": version.withdrawn_at,
                "withdrawal_reason_code": version.withdrawal_reason_code,
                "guide_current_version_number": self.config.guide.current_version_number,
                "content_digest": version.content_digest,
                "requirements": self._serialize_version(version)["requirements"],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_reference_data(self) -> dict:
        """Read the library's closed catalogs and comparison conventions.

        Returns:
            guide_slug, canonical_url, version_states, standing_codes,
            withdrawal_reason_codes, requirement_line_codes (each with type, unit and
            comparison convention) and the time/immutability conventions.
        """
        return {
            "guide_slug": GUIDE_SLUG,
            "canonical_url": CANONICAL_URL,
            "version_states": list(VERSION_STATES),
            "standing_codes": list(STANDING_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "requirement_line_codes": [
                {
                    "code": "target_nameservers",
                    "type": "array of 2 FQDNs",
                    "unit": "hostnames",
                    "comparison": "lowercase, trailing dot stripped, unordered set",
                },
                {
                    "code": "serving_network",
                    "type": "string",
                    "unit": "IPv4 CIDR",
                    "comparison": "network-address form, prefix required",
                },
                {
                    "code": "serving_network_holder",
                    "type": "string",
                    "unit": "organization name",
                    "comparison": "exact",
                },
                {
                    "code": "delegation_ttl_seconds",
                    "type": "integer",
                    "unit": "seconds",
                    "comparison": "exact",
                },
                {
                    "code": "save_ahead_minimum_seconds",
                    "type": "integer",
                    "unit": "seconds",
                    "comparison": "minimum elapsed interval, must be >= delegation_ttl_seconds",
                },
                {
                    "code": "requirement_notes",
                    "type": "array of strings",
                    "unit": "text lines",
                    "comparison": "not compared",
                },
            ],
            "conventions": [
                "All instants are UTC ISO 8601 with Z; a cutover window stated in local Pacific time by a peer desk is not stored here.",
                "published_at is server-stamped at publication and is never an operator input.",
                "Requirement lines are frozen per version; a published version's content never changes.",
            ],
        }


    # -- librarian write tools ----------------------------------------------
    @tool
    def create_draft_version(
        self,
        change_summary: str,
        copy_from_version_number: Optional[int] = None,
    ) -> dict:
        """Stage the next numbered version of the guide as the single open draft.

        Args:
            change_summary: Short statement of what this version changes versus the version
                it will supersede; may be corrected later with update_draft_version.
            copy_from_version_number: Optional existing version whose requirement lines
                prefill the draft; omit to start with empty requirement lines.

        Returns:
            The new draft record (state draft, with published_at, source_url and
            content_digest null) and its requirements; read get_guide for
            open_draft_version_number.
        """
        try:
            summary = self._require_str(change_summary, "change_summary")
            if self.config.guide.open_draft_version_number is not None:
                open_number = self.config.guide.open_draft_version_number
                raise _Refusal(
                    "draft_already_open",
                    f"version {open_number} is already an open draft; amend or discard it first",
                    "copy_from_version_number",
                )
            requirements = Requirements()
            if copy_from_version_number is not None:
                source = self._require_version(copy_from_version_number)
                copied = source.requirements
                requirements = Requirements(
                    target_nameservers=list(copied.target_nameservers)
                    if copied.target_nameservers is not None
                    else None,
                    serving_network=copied.serving_network,
                    serving_network_holder=copied.serving_network_holder,
                    delegation_ttl_seconds=copied.delegation_ttl_seconds,
                    save_ahead_minimum_seconds=copied.save_ahead_minimum_seconds,
                    requirement_notes=list(copied.requirement_notes)
                    if copied.requirement_notes is not None
                    else None,
                )
            number = self._next_free_number()
            draft = GuideVersion(
                version_number=number,
                state="draft",
                change_summary=summary,
                requirements=requirements,
            )
            self.config.versions[str(number)] = draft
            self.config.guide.open_draft_version_number = number
            self._record_event(number, "draft_created", note=summary)
            return self._serialize_version(draft)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def update_draft_version(
        self,
        version_number: int,
        change_summary: Optional[str] = None,
        effective_from: Optional[DateTimeString] = None,
        effective_to: Optional[DateTimeString] = _UNSET,
        target_nameservers: Optional[List[str]] = None,
        serving_network: Optional[str] = None,
        serving_network_holder: Optional[str] = None,
        delegation_ttl_seconds: Optional[int] = None,
        save_ahead_minimum_seconds: Optional[int] = None,
        requirement_notes: Optional[List[str]] = None,
    ) -> dict:
        """Amend the open draft's effective window, summary and requirement lines.

        Omitted parameters keep their stored values; validation runs against the complete
        resulting record, and a failed validation changes nothing.

        Args:
            version_number: The open draft's number, from create_draft_version or
                get_guide's open_draft_version_number.
            change_summary: Replacement change summary; omit to keep the stored text.
            effective_from: Inclusive UTC instant (ISO 8601 with Z) from which the version
                applies; may be backdated, at most 300 seconds ahead of the library clock.
            effective_to: Exclusive UTC instant after which it stops applying; omit to keep
                the stored value, and pass null (or an empty string, "open", "none" or "null")
                to clear a bounded window back to open-ended. Must be later than effective_from.
            target_nameservers: Exactly two FQDNs, stored lowercased with any trailing dot
                stripped and compared as an unordered set.
            serving_network: IPv4 CIDR block with a prefix length, e.g. 198.51.100.0/24;
                stored in network-address form.
            serving_network_holder: Organization the serving network must be registered to.
            delegation_ttl_seconds: Delegation TTL the host requires, a positive integer.
            save_ahead_minimum_seconds: Minimum interval between the registrar save and the
                verification read; at least delegation_ttl_seconds.
            requirement_notes: Ordered human-readable requirement lines, not machine-compared.

        Returns:
            The amended draft record with its resulting effective window and requirement lines.
        """
        try:
            version = self._require_version(version_number)
            if version.state != "draft":
                raise _Refusal(
                    "version_immutable",
                    f"version {version.version_number} is {version.state} and cannot be edited; "
                    "publish a new numbered version instead",
                    "version_number",
                )
            current_requirements = version.requirements
            new_nameservers = (
                self._normalize_nameservers(target_nameservers)
                if target_nameservers is not None
                else (
                    list(current_requirements.target_nameservers)
                    if current_requirements.target_nameservers
                    else None
                )
            )
            new_network = (
                self._normalize_network(serving_network)
                if serving_network is not None
                else current_requirements.serving_network
            )
            new_holder = (
                self._require_org(serving_network_holder)
                if serving_network_holder is not None
                else current_requirements.serving_network_holder
            )
            new_ttl = (
                self._require_positive_int(delegation_ttl_seconds, "delegation_ttl_seconds")
                if delegation_ttl_seconds is not None
                else current_requirements.delegation_ttl_seconds
            )
            new_save_ahead = (
                self._require_positive_int(save_ahead_minimum_seconds, "save_ahead_minimum_seconds")
                if save_ahead_minimum_seconds is not None
                else current_requirements.save_ahead_minimum_seconds
            )
            new_notes = (
                self._normalize_notes(requirement_notes)
                if requirement_notes is not None
                else (
                    list(current_requirements.requirement_notes)
                    if current_requirements.requirement_notes
                    else None
                )
            )
            new_summary = (
                self._require_str(change_summary, "change_summary")
                if change_summary is not None
                else version.change_summary
            )
            new_from = (
                _fmt_instant(_instant(effective_from, "effective_from"))
                if effective_from is not None
                else version.effective_from
            )
            if new_from is not None:
                limit_instant = self._now() + timedelta(seconds=PUBLISH_TOLERANCE_SECONDS)
                if _instant(new_from, "effective_from") > limit_instant:
                    raise _Refusal(
                        "effective_from_in_future",
                        "effective_from may be backdated but not more than 300 seconds past the current clock",
                        "effective_from",
                    )
            if isinstance(effective_to, str) and effective_to == _UNSET:
                new_to = version.effective_to
            elif effective_to is None:
                new_to = None
            elif isinstance(effective_to, str) and effective_to.strip().lower() in OPEN_SENTINELS:
                new_to = None
            elif not isinstance(effective_to, str):
                raise _Refusal(
                    "invalid_instant",
                    "effective_to must be an ISO 8601 instant string or null",
                    "effective_to",
                )
            else:
                new_to = _fmt_instant(_instant(effective_to, "effective_to"))
            if new_to is not None:
                if new_from is None:
                    raise _Refusal(
                        "effective_window_incomplete",
                        "effective_to requires an effective_from on the same version",
                        "effective_to",
                    )
                if _instant(new_to, "effective_to") <= _instant(new_from, "effective_from"):
                    raise _Refusal(
                        "invalid_effective_window",
                        "effective_to must be later than effective_from",
                        "effective_to",
                    )
            if new_ttl is not None and new_save_ahead is not None and new_save_ahead < new_ttl:
                raise _Refusal(
                    "save_ahead_too_short",
                    f"save_ahead_minimum_seconds must be at least delegation_ttl_seconds ({new_ttl})",
                    "save_ahead_minimum_seconds",
                )
            version.requirements = Requirements(
                target_nameservers=new_nameservers,
                serving_network=new_network,
                serving_network_holder=new_holder,
                delegation_ttl_seconds=new_ttl,
                save_ahead_minimum_seconds=new_save_ahead,
                requirement_notes=new_notes,
            )
            version.change_summary = new_summary
            version.effective_from = new_from
            version.effective_to = new_to
            self._record_event(version.version_number, "draft_updated", note=new_summary)
            return self._serialize_version(version)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def discard_draft_version(self, version_number: int) -> dict:
        """Throw away the open draft so the number is reused and the chain stays contiguous.

        Args:
            version_number: The open draft's number to delete; it must equal get_guide's
                open_draft_version_number.

        Returns:
            guide_slug, discarded_version_number, released_version_number,
            open_draft_version_number (null) and current_version_number; the discarded
            draft's audit events stay readable through list_version_events.
        """
        try:
            version = self._require_version(version_number)
            if version.state != "draft":
                raise _Refusal(
                    "not_a_draft",
                    f"version {version.version_number} is {version.state} and cannot be discarded; "
                    "withdraw it instead",
                    "version_number",
                )
            number = version.version_number
            del self.config.versions[str(number)]
            if self.config.guide.open_draft_version_number == number:
                self.config.guide.open_draft_version_number = None
            self._record_event(number, "draft_discarded")
            return {
                "guide_slug": GUIDE_SLUG,
                "discarded_version_number": number,
                "released_version_number": number,
                "open_draft_version_number": self.config.guide.open_draft_version_number,
                "current_version_number": self.config.guide.current_version_number,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def publish_version(self, version_number: int) -> dict:
        """Publish the open draft: server-stamp its publication instant and supersede the current version.

        Args:
            version_number: The open draft's number to publish; it must equal get_guide's
                open_draft_version_number.

        Returns:
            The published record (state current, canonical source_url, server-stamped
            published_at, content_digest and requirements) plus superseded_version_number
            and current_version_number.
        """
        try:
            version = self._require_version(version_number)
            if version.state != "draft":
                raise _Refusal(
                    "version_immutable",
                    f"version {version.version_number} is already {version.state} and cannot be published again; "
                    "stage a new numbered draft instead",
                    "version_number",
                )
            if self.config.guide.open_draft_version_number != version.version_number:
                raise _Refusal(
                    "not_a_draft",
                    f"version {version.version_number} is not the open draft",
                    "version_number",
                )
            if version.effective_from is None:
                raise _Refusal(
                    "effective_from_missing",
                    "cannot publish without an effective_from; set it with update_draft_version",
                    "effective_from",
                )
            requirements = version.requirements
            if requirements.target_nameservers is None:
                raise _Refusal(
                    "requirements_incomplete",
                    "cannot publish without target_nameservers",
                    "requirements.target_nameservers",
                )
            if requirements.serving_network is None:
                raise _Refusal(
                    "requirements_incomplete",
                    "cannot publish without serving_network",
                    "requirements.serving_network",
                )
            if requirements.serving_network_holder is None:
                raise _Refusal(
                    "requirements_incomplete",
                    "cannot publish without serving_network_holder",
                    "requirements.serving_network_holder",
                )
            if requirements.delegation_ttl_seconds is None:
                raise _Refusal(
                    "requirements_incomplete",
                    "cannot publish without delegation_ttl_seconds",
                    "requirements.delegation_ttl_seconds",
                )
            if requirements.save_ahead_minimum_seconds is None:
                raise _Refusal(
                    "requirements_incomplete",
                    "cannot publish without save_ahead_minimum_seconds",
                    "requirements.save_ahead_minimum_seconds",
                )
            nameservers = self._normalize_nameservers(requirements.target_nameservers)
            network = self._normalize_network(requirements.serving_network)
            holder = self._require_org(requirements.serving_network_holder)
            ttl = self._require_positive_int(requirements.delegation_ttl_seconds, "delegation_ttl_seconds")
            save_ahead = self._require_positive_int(
                requirements.save_ahead_minimum_seconds, "save_ahead_minimum_seconds"
            )
            if save_ahead < ttl:
                raise _Refusal(
                    "save_ahead_too_short",
                    f"save_ahead_minimum_seconds must be at least delegation_ttl_seconds ({ttl})",
                    "requirements.save_ahead_minimum_seconds",
                )
            now = self._now()
            now_iso = _fmt_instant(now)
            if _instant(version.effective_from, "effective_from") > now + timedelta(
                seconds=PUBLISH_TOLERANCE_SECONDS
            ):
                raise _Refusal(
                    "effective_from_in_future",
                    "effective_from may be backdated but not more than 300 seconds past the current clock; "
                    "publish later instead of dating it forward",
                    "effective_from",
                )
            if version.effective_to is not None and _instant(
                version.effective_to, "effective_to"
            ) <= _instant(version.effective_from, "effective_from"):
                raise _Refusal(
                    "invalid_effective_window",
                    "effective_to must be later than effective_from",
                    "effective_to",
                )
            previous_number = self.config.guide.current_version_number
            supersedes = self._highest_published_excluding(version.version_number)
            frozen_requirements = Requirements(
                target_nameservers=nameservers,
                serving_network=network,
                serving_network_holder=holder,
                delegation_ttl_seconds=ttl,
                save_ahead_minimum_seconds=save_ahead,
                requirement_notes=list(requirements.requirement_notes)
                if requirements.requirement_notes is not None
                else None,
            )
            version.requirements = frozen_requirements
            version.state = "current"
            version.source_url = CANONICAL_URL
            version.published_at = now_iso
            version.supersedes_version_number = supersedes
            version.superseded_by_version_number = None
            _stamp_digest(version)
            self.config.guide.open_draft_version_number = None
            self.config.guide.current_version_number = version.version_number
            self._record_event(
                version.version_number, "published", note=version.change_summary, occurred_at=now_iso
            )
            superseded_number = None
            if previous_number is not None and previous_number != version.version_number:
                previous = self._find(previous_number)
                if previous is not None and previous.state == "current":
                    previous.state = "superseded"
                    previous.source_url = _archived_url(previous.version_number)
                    previous.superseded_by_version_number = version.version_number
                    self._record_event(previous.version_number, "superseded", occurred_at=now_iso)
                    superseded_number = previous.version_number
            payload = self._serialize_version(version)
            payload["superseded_version_number"] = superseded_number
            payload["current_version_number"] = self.config.guide.current_version_number
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def withdraw_version(
        self,
        version_number: int,
        reason_code: WithdrawalReasonCode,
        withdrawal_note: str,
    ) -> dict:
        """Retire a published version with a coded reason so every pin of it stops standing.

        Withdrawing the current version leaves the guide with no current version until a
        replacement is published; the library never falls back to an older version.

        Args:
            version_number: The published version to retire, from list_versions or a
                coordinator's pin.
            reason_code: One of incorrect_nameservers, incorrect_network, incorrect_ttl,
                unsafe_instructions, superseded_in_error, wrong_audience, legal_or_policy, other.
            withdrawal_note: Short explanation stored with the withdrawal and shown on every
                later read of the version.

        Returns:
            The withdrawn record with its withdrawal instant, reason and still-readable
            requirements, plus guide_current_version_number (null when the current version
            was withdrawn) and reinstatement_available.
        """
        try:
            version = self._require_version(version_number)
            note = self._require_str(withdrawal_note, "withdrawal_note")
            if reason_code not in WITHDRAWAL_REASON_CODES:
                raise _Refusal(
                    "unknown_reason_code",
                    "reason_code must be one of " + ", ".join(WITHDRAWAL_REASON_CODES),
                    "reason_code",
                )
            if version.state == "draft":
                raise _Refusal(
                    "not_published",
                    f"version {version.version_number} is a draft and cannot be withdrawn; discard it instead",
                    "version_number",
                )
            if version.state == "withdrawn":
                raise _Refusal(
                    "already_withdrawn",
                    f"version {version.version_number} was withdrawn at {version.withdrawn_at}",
                    "version_number",
                )
            now_iso = self._now_iso()
            was_current = self.config.guide.current_version_number == version.version_number
            version.state = "withdrawn"
            version.source_url = _archived_url(version.version_number)
            version.withdrawn_at = now_iso
            version.withdrawal_reason_code = reason_code
            version.withdrawal_note = note
            version.withdrawn_while_current = was_current
            if was_current:
                self.config.guide.current_version_number = None
            self._record_event(
                version.version_number,
                "withdrawn",
                note=note,
                reason_code=reason_code,
                occurred_at=now_iso,
            )
            payload = self._serialize_version(version)
            payload["guide_current_version_number"] = self.config.guide.current_version_number
            payload["reinstatement_available"] = self._reinstatement_available(version)
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def reinstate_version(self, version_number: int, note: str) -> dict:
        """Undo a withdrawal the librarian made in error, restoring the version as current.

        Args:
            version_number: The withdrawn version to restore; it must be the one whose
                withdrawal removed the guide's current pointer.
            note: Short explanation of why the withdrawal was in error, stored on the
                reinstated audit event.

        Returns:
            The restored record (state current, canonical source_url, withdrawal fields
            null) with its frozen requirements, plus current_version_number.
        """
        try:
            version = self._require_version(version_number)
            explanation = self._require_str(note, "note")
            if version.state != "withdrawn":
                raise _Refusal(
                    "not_withdrawn",
                    f"version {version.version_number} is {version.state}, not withdrawn; nothing to reinstate",
                    "version_number",
                )
            if not version.withdrawn_while_current:
                raise _Refusal(
                    "not_withdrawn_while_current",
                    f"version {version.version_number} was already {version.state} when it was withdrawn; "
                    "publish a replacement version instead",
                    "version_number",
                )
            later = self._later_published(version.version_number)
            if later is not None:
                raise _Refusal(
                    "replacement_published",
                    f"version {later} was published after this withdrawal; the withdrawn version cannot be restored",
                    "version_number",
                )
            if self.config.guide.current_version_number is not None:
                raise _Refusal(
                    "replacement_published",
                    f"version {self.config.guide.current_version_number} is current; the withdrawn version "
                    "cannot be restored",
                    "version_number",
                )
            if not self._window_contains(version, self._now()):
                raise _Refusal(
                    "outside_effective_window",
                    "the current clock is outside the version's effective window; publish a replacement version instead",
                    "version_number",
                )
            now_iso = self._now_iso()
            version.state = "current"
            version.source_url = CANONICAL_URL
            version.withdrawn_at = None
            version.withdrawal_reason_code = None
            version.withdrawal_note = None
            version.withdrawn_while_current = False
            version.superseded_by_version_number = None
            self.config.guide.current_version_number = version.version_number
            self._record_event(version.version_number, "reinstated", note=explanation, occurred_at=now_iso)
            payload = self._serialize_version(version)
            payload["current_version_number"] = self.config.guide.current_version_number
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_version_events(
        self,
        version_number: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the append-only version audit, oldest first.

        Args:
            version_number: Optional version number to restrict the audit to, including a
                discarded draft whose record is gone; omit to list every event.
            limit: Page size, 1-100; defaults to 50.
            offset: Number of events to skip; defaults to 0.

        Returns:
            count, limit, offset, next_offset (offset of the next page or null) and results,
            each row carrying event_reference, version_number, event_type, occurred_at, actor,
            note and reason_code.
        """
        try:
            limit_value = self._require_int(limit, "limit")
            offset_value = self._require_int(offset, "offset")
            if limit_value < 1 or limit_value > 100:
                raise _Refusal("invalid_parameter", "limit must be between 1 and 100", "limit")
            if offset_value < 0:
                raise _Refusal("invalid_parameter", "offset must be zero or greater", "offset")
            wanted = self._require_int(version_number, "version_number") if version_number is not None else None
            rows = sorted(self.config.events.values(), key=lambda row: row.event_reference)
            if wanted is not None:
                rows = [row for row in rows if row.version_number == wanted]
            total = len(rows)
            page = rows[offset_value : offset_value + limit_value]
            next_offset = offset_value + limit_value
            return {
                "count": total,
                "limit": limit_value,
                "offset": offset_value,
                "next_offset": next_offset if next_offset < total else None,
                "results": [self._serialize_event(row) for row in page],
            }
        except _Refusal as refusal:
            return refusal.payload

    # TOOLS_ANCHOR_2


DATABASE_SCHEMA = [Requirements, Guide, GuideVersion, VersionEvent, MainModel]

TOOL_CLASS = PlatformDocs
