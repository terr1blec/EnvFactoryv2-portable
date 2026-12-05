"""FullTextShelf — the repository curator's file-version and locator desk.

Marston Library, Calder University, Ashbury, Wisconsin, USA.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

CHICAGO = timezone(timedelta(hours=-5))  # America/Chicago, CDT on 2026-07-20

ObjectKind = Literal["PUBLISHED_ARTICLE_PDF", "ENCYCLOPEDIA_VOLUME", "LATEX_SOURCE_BUNDLE"]
DepositStatus = Literal["ACTIVE", "UNLOCATABLE"]
VersionStatus = Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]
LocatorStatus = Literal["RESOLVING", "UNRESOLVED", "VOID"]
LocatorType = Literal["PDF_PAGE", "SECTION_ANCHOR", "LATEX_LINE_RANGE"]
IdentifierScheme = Literal["DOI", "ISBN", "STUDY_REGISTRATION"]
SupplyingDesk = Literal["SCHOLAR_INDEX", "TITLE_INDEX", "STUDY_REGISTRY", "READER_CITATION"]
IdentifierStatus = Literal["ACTIVE", "SUPERSEDED"]
VerificationStatus = Literal["UNVERIFIED", "VERIFIED", "FAILED"]
WithdrawalReason = Literal[
    "DEPOSITOR_REQUEST",
    "REPLACED_BY_NEW_VERSION",
    "RIGHTS_RESTRICTION",
    "CORRECTION_NOTICE_CITED",
    "FILE_CORRUPT_OR_INCOMPLETE",
    "DEPOSIT_ERROR",
]
VoidReason = Literal[
    "WRONG_TARGET",
    "WRONG_VERSION",
    "WRONG_DEPOSIT",
    "IDENTIFIER_MISKEYED",
    "CURATOR_VOIDED",
]
EventType = Literal[
    "DEPOSIT_REGISTERED",
    "IDENTIFIER_RECORDED",
    "VERSION_RECORDED",
    "VERSION_METADATA_CORRECTED",
    "VERSION_WITHDRAWN",
    "WITHDRAWAL_VOIDED",
    "LOCATOR_ISSUED",
    "LOCATOR_VOIDED",
    "LOCATOR_RELOCATED",
    "CHECKSUM_VERIFIED",
]

CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")
PDF_MEDIA = ("application/pdf",)
BUNDLE_MEDIA = ("application/zip", "application/gzip", "application/x-tar")

WITHDRAWAL_REASONS = [
    "DEPOSITOR_REQUEST",
    "REPLACED_BY_NEW_VERSION",
    "RIGHTS_RESTRICTION",
    "CORRECTION_NOTICE_CITED",
    "FILE_CORRUPT_OR_INCOMPLETE",
    "DEPOSIT_ERROR",
]
VOID_REASONS = [
    "WRONG_TARGET",
    "WRONG_VERSION",
    "WRONG_DEPOSIT",
    "IDENTIFIER_MISKEYED",
    "CURATOR_VOIDED",
]
EVENT_TYPES = [
    "DEPOSIT_REGISTERED",
    "IDENTIFIER_RECORDED",
    "VERSION_RECORDED",
    "VERSION_METADATA_CORRECTED",
    "VERSION_WITHDRAWN",
    "WITHDRAWAL_VOIDED",
    "LOCATOR_ISSUED",
    "LOCATOR_VOIDED",
    "LOCATOR_RELOCATED",
    "CHECKSUM_VERIFIED",
]


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #

class Instant(BaseModel):
    """A recorded instant rendered in America/Chicago local time and UTC."""

    local: str = Field(description="America/Chicago ISO-8601 instant with offset.")
    utc: str = Field(description="UTC ISO-8601 instant ending in Z.")


class Checksum(BaseModel):
    """A SHA-256 digest in canonical lowercase hex."""

    algorithm: Literal["SHA-256"] = Field(default="SHA-256", description="Digest algorithm.")
    value: str = Field(description="64-character lowercase hex digest.")


class SectionEntry(BaseModel):
    """One ordered section anchor of an encyclopedia volume version."""

    anchor_id: str = Field(description="Anchor id a SECTION_ANCHOR target must match.")
    heading: str = Field(description="Printed heading text.")
    ordinal: int = Field(description="Printed order of the section.")
    parent_anchor: Optional[str] = Field(default=None, description="Parent anchor id, or null.")


class BundleFile(BaseModel):
    """One file inside a LaTeX source bundle version."""

    path: str = Field(description="Path inside the bundle, e.g. main.tex.")
    media_type: str = Field(description="IANA media type of the bundled file.")
    line_count: int = Field(description="Number of lines in the file, at least 1.")
    byte_size: int = Field(description="Size of the bundled file in bytes.")


class WithdrawalRecord(BaseModel):
    """The withdrawal record attached to a file version."""

    reason_code: WithdrawalReason = Field(description="Closed withdrawal reason code.")
    effective_at: Instant = Field(description="Instant the withdrawal takes effect.")
    notice_ref: Optional[str] = Field(default=None, description="Corrections notice reference.")
    note: Optional[str] = Field(default=None, description="Curator note.")
    recorded_at: Instant = Field(description="Instant the withdrawal was recorded.")
    voided_at: Optional[Instant] = Field(default=None, description="Instant the withdrawal was voided.")
    void_reason: Optional[str] = Field(default=None, description="Why the withdrawal was voided.")


class LinkedIdentifier(BaseModel):
    """A DOI, ISBN or study registration value pointing at a deposit."""

    identifier_id: str = Field(description="Opaque identifier record reference.")
    deposit_ref: str = Field(description="The deposit this identifier points at.")
    scheme: IdentifierScheme = Field(description="DOI, ISBN or STUDY_REGISTRATION.")
    value: str = Field(description="Opaque identifier value, stored trimmed.")
    supplying_desk: SupplyingDesk = Field(description="Desk that supplied the value.")
    status: IdentifierStatus = Field(default="ACTIVE", description="ACTIVE or SUPERSEDED.")
    recorded_at: Instant = Field(description="Instant the value was recorded.")
    superseded_at: Optional[Instant] = Field(default=None, description="Instant of supersession.")
    superseded_by: Optional[str] = Field(default=None, description="Replacement identifier_id.")


class FileVersion(BaseModel):
    """One numbered, immutable file version of a deposit."""

    deposit_ref: str = Field(description="The deposit this version belongs to.")
    version_number: int = Field(description="Monotonic version number from 1.")
    file_name: str = Field(description="Name of the deposited file.")
    media_type: str = Field(description="IANA media type of the deposited bytes.")
    byte_size: int = Field(description="Size of the deposited bytes.")
    checksum: Checksum = Field(description="SHA-256 of the deposited bytes as recorded.")
    stored_digest: Optional[Checksum] = Field(
        default=None,
        description=(
            "Digest of the bytes actually held, captured once when the bytes are recorded and "
            "never rewritten by a metadata correction; verification compares it with checksum."
        ),
    )
    status: VersionStatus = Field(default="ACTIVE", description="ACTIVE, SUPERSEDED or WITHDRAWN.")
    deposited_at: Instant = Field(description="Instant the version was recorded.")
    depositor: str = Field(description="Who deposited the bytes.")
    supersedes: Optional[int] = Field(default=None, description="Previous version number, or null.")
    superseded_by: Optional[int] = Field(default=None, description="Replacing version number, or null.")
    page_count: Optional[int] = Field(default=None, description="Physical page count, if a PDF kind.")
    section_count: int = Field(default=0, description="Number of section anchors.")
    bundle_file_count: int = Field(default=0, description="Number of bundle files.")
    sections: List[SectionEntry] = Field(default_factory=list, description="Section anchors in order.")
    bundle_files: List[BundleFile] = Field(default_factory=list, description="Bundle files in order.")
    verification_status: VerificationStatus = Field(
        default="UNVERIFIED", description="UNVERIFIED, VERIFIED or FAILED."
    )
    last_verified_at: Optional[Instant] = Field(default=None, description="Last verification instant.")
    observed_checksum: Optional[Checksum] = Field(
        default=None, description="Digest observed by the last verification."
    )
    withdrawal: Optional[WithdrawalRecord] = Field(default=None, description="Withdrawal record, if any.")
    metadata_corrections: List[str] = Field(
        default_factory=list, description="Human-readable correction notes."
    )


class Locator(BaseModel):
    """An issued, citable locator bound to one file version and its checksum."""

    locator_ref: str = Field(description="Opaque locator reference minted by FullTextShelf.")
    deposit_ref: str = Field(description="Deposit the locator points into.")
    version_number: int = Field(description="The one file version this locator binds to.")
    checksum: Checksum = Field(description="The version's checksum copied at issue time.")
    locator_type: LocatorType = Field(description="PDF_PAGE, SECTION_ANCHOR or LATEX_LINE_RANGE.")
    page: Optional[int] = Field(default=None, description="PDF_PAGE target page.")
    named_destination: Optional[str] = Field(default=None, description="PDF named destination.")
    anchor_id: Optional[str] = Field(default=None, description="SECTION_ANCHOR target anchor id.")
    file_path: Optional[str] = Field(default=None, description="LATEX_LINE_RANGE target file path.")
    start_line: Optional[int] = Field(default=None, description="LATEX_LINE_RANGE first line.")
    end_line: Optional[int] = Field(default=None, description="LATEX_LINE_RANGE last line.")
    target_label: str = Field(description="Curator-facing target descriptor.")
    status: LocatorStatus = Field(default="RESOLVING", description="RESOLVING, UNRESOLVED or VOID.")
    status_reason: Optional[str] = Field(default=None, description="Code that stopped resolution.")
    status_detail: Optional[str] = Field(default=None, description="Human-readable reason detail.")
    needs_revalidation: bool = Field(default=False, description="Target must be re-checked.")
    issued_at: Instant = Field(description="Instant the locator was issued.")
    request_ref: Optional[str] = Field(default=None, description="Reader request reference, if supplied.")
    replaces_locator_ref: Optional[str] = Field(default=None, description="Locator this one replaces.")
    replaced_by_locator_ref: Optional[str] = Field(default=None, description="Locator replacing this one.")


class VersionEvent(BaseModel):
    """One append-only curator trail row."""

    event_id: str = Field(description="Opaque append-only event reference.")
    event_type: EventType = Field(description="Closed event type.")
    deposit_ref: str = Field(description="Deposit the event concerns.")
    version_number: Optional[int] = Field(default=None, description="Version concerned, or null.")
    locator_ref: Optional[str] = Field(default=None, description="Locator concerned, or null.")
    at: Instant = Field(description="Instant the event was recorded.")
    actor: str = Field(description="The curator who performed the action.")
    reason_code: Optional[str] = Field(default=None, description="Reason code supplied, or null.")
    cited_notice_ref: Optional[str] = Field(default=None, description="Cited notice reference, or null.")
    note: Optional[str] = Field(default=None, description="Curator note, or null.")
    details: Dict[str, str] = Field(default_factory=dict, description="Event-specific values.")


class Deposit(BaseModel):
    """The repository object a locator points into."""

    deposit_ref: str = Field(description="Opaque repository reference.")
    title: str = Field(description="Title as deposited.")
    object_kind: ObjectKind = Field(description="Closed object kind.")
    head_version: Optional[int] = Field(default=None, description="Highest recorded version number.")
    version_count: int = Field(default=0, description="Number of recorded versions.")
    accession: str = Field(default="", description="Internal holding accession, never published.")
    created_at: Instant = Field(description="Instant of registration.")
    updated_at: Instant = Field(description="Instant of the last change.")


class MainModel(BaseModel):
    """Complete FullTextShelf state."""

    current_time: str = Field(
        default="2026-07-20T15:00:00+00:00",
        description="The runtime's current instant, ISO-8601 with offset.",
    )
    curator_actor: str = Field(default="repository curator", description="Signed-in curator name.")
    deposit_seq: int = Field(default=0, description="Deposit reference counter.")
    identifier_seq: int = Field(default=0, description="Identifier reference counter.")
    locator_seq: int = Field(default=0, description="Locator reference counter.")
    event_seq: int = Field(default=0, description="Event reference counter.")
    deposits: Dict[str, Deposit] = Field(default_factory=dict, description="Deposits by deposit_ref.")
    identifiers: Dict[str, LinkedIdentifier] = Field(
        default_factory=dict, description="Identifier records by identifier_id."
    )
    versions: Dict[str, FileVersion] = Field(
        default_factory=dict, description="File versions keyed dep_ref:version_number."
    )
    locators: Dict[str, Locator] = Field(default_factory=dict, description="Locators by locator_ref.")
    events: Dict[str, VersionEvent] = Field(default_factory=dict, description="Events by event_id.")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _parse_instant(text: str) -> datetime:
    """Parse an ISO-8601 instant; raise ValueError when it is not one."""
    raw = text.strip()
    if not raw:
        raise ValueError("empty instant")
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a UTC offset")
    return parsed


def _render(instant: datetime) -> Instant:
    """Render a parsed instant in America/Chicago and UTC."""
    utc = instant.astimezone(timezone.utc)
    local = instant.astimezone(CHICAGO)
    return Instant(
        local=local.isoformat(timespec="seconds"),
        utc=utc.isoformat(timespec="seconds").replace("+00:00", "Z"),
    )


def _now(state: MainModel) -> datetime:
    return _parse_instant(state.current_time)


def _version_key(deposit_ref: str, version_number: int) -> str:
    return f"{deposit_ref}:{version_number}"


def _effective_status(version: FileVersion, now: datetime) -> VersionStatus:
    """The version status in force at `now` (future withdrawals not yet applied)."""
    if version.status == "WITHDRAWN":
        return "WITHDRAWN"
    withdrawal = version.withdrawal
    if withdrawal is not None and withdrawal.voided_at is None:
        if _parse_instant(withdrawal.effective_at.utc) <= now:
            return "WITHDRAWN"
    return version.status


def _scheduled_withdrawal(version: FileVersion, now: datetime) -> Optional[Instant]:
    withdrawal = version.withdrawal
    if withdrawal is None or withdrawal.voided_at is not None:
        return None
    if _parse_instant(withdrawal.effective_at.utc) > now:
        return withdrawal.effective_at
    return None


def _deposit_status(deposit: Deposit, versions: Dict[str, FileVersion], now: datetime) -> DepositStatus:
    for version in versions.values():
        if version.deposit_ref == deposit.deposit_ref:
            if _effective_status(version, now) != "WITHDRAWN":
                return "ACTIVE"
    return "UNLOCATABLE"


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _instant_json(instant: Optional[Instant]) -> Optional[dict]:
    if instant is None:
        return None
    return {"local": instant.local, "utc": instant.utc}


def _checksum_json(checksum: Optional[Checksum]) -> Optional[dict]:
    if checksum is None:
        return None
    return {"algorithm": checksum.algorithm, "value": checksum.value}


class FullTextShelf:
    """The repository curator's file-version and locator desk."""

    def __init__(self, config: dict):
        base = _fixture_config()
        if config:
            for key, value in config.items():
                base[key] = value
        self.config = MainModel(**base)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #

    def _now_instant(self) -> Instant:
        return _render(_now(self.config))

    def _next_deposit_ref(self) -> str:
        taken = set(self.config.deposits)
        while True:
            self.config.deposit_seq += 1
            ref = f"dep_{self.config.deposit_seq:06d}"
            if ref not in taken:
                return ref

    def _next_identifier_ref(self) -> str:
        taken = set(self.config.identifiers)
        while True:
            self.config.identifier_seq += 1
            ref = f"idn_{self.config.identifier_seq:05d}"
            if ref not in taken:
                return ref

    def _next_locator_ref(self) -> str:
        taken = set(self.config.locators)
        while True:
            self.config.locator_seq += 1
            ref = f"loc_{self.config.locator_seq:06d}"
            if ref not in taken:
                return ref

    def _next_event_ref(self) -> str:
        taken = set(self.config.events)
        while True:
            self.config.event_seq += 1
            ref = f"evt_{self.config.event_seq:06d}"
            if ref not in taken:
                return ref

    def _record_event(
        self,
        event_type: EventType,
        deposit_ref: str,
        version_number: Optional[int] = None,
        locator_ref: Optional[str] = None,
        reason_code: Optional[str] = None,
        cited_notice_ref: Optional[str] = None,
        note: Optional[str] = None,
        details: Optional[Dict[str, str]] = None,
    ) -> VersionEvent:
        event = VersionEvent(
            event_id=self._next_event_ref(),
            event_type=event_type,
            deposit_ref=deposit_ref,
            version_number=version_number,
            locator_ref=locator_ref,
            at=self._now_instant(),
            actor=self.config.curator_actor,
            reason_code=reason_code,
            cited_notice_ref=cited_notice_ref,
            note=note,
            details=details or {},
        )
        self.config.events[event.event_id] = event
        return event

    def _get_deposit(self, deposit_ref: str) -> Optional[Deposit]:
        return self.config.deposits.get(deposit_ref)

    def _get_version(self, deposit_ref: str, version_number: int) -> Optional[FileVersion]:
        return self.config.versions.get(_version_key(deposit_ref, version_number))

    def _deposit_versions(self, deposit_ref: str) -> List[FileVersion]:
        rows = [v for v in self.config.versions.values() if v.deposit_ref == deposit_ref]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _active_identifiers(self, deposit_ref: str) -> List[LinkedIdentifier]:
        rows = [
            i
            for i in self.config.identifiers.values()
            if i.deposit_ref == deposit_ref and i.status == "ACTIVE"
        ]
        rows.sort(key=lambda i: i.identifier_id)
        return rows

    def _all_identifiers(self, deposit_ref: str) -> List[LinkedIdentifier]:
        rows = [i for i in self.config.identifiers.values() if i.deposit_ref == deposit_ref]
        rows.sort(key=lambda i: i.identifier_id)
        return rows

    def _locators_for_version(self, deposit_ref: str, version_number: int) -> List[Locator]:
        rows = [
            l
            for l in self.config.locators.values()
            if l.deposit_ref == deposit_ref and l.version_number == version_number
        ]
        rows.sort(key=lambda l: (l.issued_at.utc, l.locator_ref))
        return rows

    def _locators_for_deposit(self, deposit_ref: str) -> List[Locator]:
        rows = [l for l in self.config.locators.values() if l.deposit_ref == deposit_ref]
        rows.sort(key=lambda l: (l.issued_at.utc, l.locator_ref))
        return rows

    def _identifier_json(self, ident: LinkedIdentifier) -> dict:
        return {
            "identifier_id": ident.identifier_id,
            "deposit_ref": ident.deposit_ref,
            "scheme": ident.scheme,
            "value": ident.value,
            "supplying_desk": ident.supplying_desk,
            "status": ident.status,
            "recorded_at": _instant_json(ident.recorded_at),
            "superseded_at": _instant_json(ident.superseded_at),
            "superseded_by": ident.superseded_by,
        }

    def _version_json(self, version: FileVersion, now: datetime, include_scheduled: bool = True) -> dict:
        body = {
            "deposit_ref": version.deposit_ref,
            "version_number": version.version_number,
            "file_name": version.file_name,
            "media_type": version.media_type,
            "byte_size": version.byte_size,
            "checksum": _checksum_json(version.checksum),
            "status": _effective_status(version, now),
            "deposited_at": _instant_json(version.deposited_at),
            "depositor": version.depositor,
            "supersedes": version.supersedes,
            "superseded_by": version.superseded_by,
            "page_count": version.page_count,
            "section_count": version.section_count,
            "bundle_file_count": version.bundle_file_count,
            "verification_status": version.verification_status,
            "last_verified_at": _instant_json(version.last_verified_at),
            "withdrawal": self._withdrawal_json(version.withdrawal),
        }
        if include_scheduled:
            body["scheduled_withdrawal"] = _instant_json(_scheduled_withdrawal(version, now))
        return body

    def _withdrawal_json(self, withdrawal: Optional[WithdrawalRecord]) -> Optional[dict]:
        if withdrawal is None:
            return None
        return {
            "reason_code": withdrawal.reason_code,
            "effective_at": _instant_json(withdrawal.effective_at),
            "notice_ref": withdrawal.notice_ref,
            "note": withdrawal.note,
            "recorded_at": _instant_json(withdrawal.recorded_at),
            "voided_at": _instant_json(withdrawal.voided_at),
            "void_reason": withdrawal.void_reason,
        }

    def _target_json(self, locator: Locator) -> dict:
        if locator.locator_type == "PDF_PAGE":
            return {"page": locator.page, "named_destination": locator.named_destination}
        if locator.locator_type == "SECTION_ANCHOR":
            return {"anchor_id": locator.anchor_id}
        return {
            "file_path": locator.file_path,
            "start_line": locator.start_line,
            "end_line": locator.end_line,
        }

    def _fragment(self, locator_type: str, page, anchor_id, file_path, start_line, end_line,
                  named_destination) -> str:
        if locator_type == "PDF_PAGE":
            if named_destination:
                return f"page={page}&nameddest={named_destination}"
            return f"page={page}"
        if locator_type == "SECTION_ANCHOR":
            return f"#{anchor_id}"
        return f"{file_path}#line={start_line},{end_line}"

    def _locator_effective(self, locator: Locator, now: datetime) -> dict:
        """Compute the locator's status at `now` without persisting anything."""
        status = locator.status
        reason = locator.status_reason
        detail = locator.status_detail
        needs_reval = locator.needs_revalidation

        if status == "VOID":
            return {
                "status": "VOID",
                "status_reason": reason,
                "status_detail": detail,
                "needs_revalidation": needs_reval,
            }

        if reason == "REPLACED_BY_RELOCATION":
            return {
                "status": "UNRESOLVED",
                "status_reason": "REPLACED_BY_RELOCATION",
                "status_detail": detail,
                "needs_revalidation": needs_reval,
            }

        version = self._get_version(locator.deposit_ref, locator.version_number)
        if version is None:
            return {
                "status": "UNRESOLVED",
                "status_reason": "VERSION_MISSING",
                "status_detail": "The bound version no longer exists.",
                "needs_revalidation": True,
            }

        if _effective_status(version, now) == "WITHDRAWN":
            withdrawal = version.withdrawal
            bits = [
                f"Version {version.version_number} withdrawn effective "
                f"{withdrawal.effective_at.local if withdrawal else 'unknown'}"
            ]
            if withdrawal is not None:
                bits.append(f"reason {withdrawal.reason_code}")
                if withdrawal.notice_ref:
                    bits.append(f"notice {withdrawal.notice_ref}")
            return {
                "status": "UNRESOLVED",
                "status_reason": "VERSION_WITHDRAWN",
                "status_detail": ", ".join(bits) + ".",
                "needs_revalidation": False,
            }

        if version.checksum.value != locator.checksum.value:
            return {
                "status": "UNRESOLVED",
                "status_reason": "CHECKSUM_CORRECTED",
                "status_detail": (
                    f"Version {version.version_number} checksum was corrected to "
                    f"{version.checksum.value}; this locator cites the earlier value."
                ),
                "needs_revalidation": True,
            }

        structural = self._target_outside(version, locator)
        if structural is not None:
            return {
                "status": "UNRESOLVED",
                "status_reason": "STRUCTURE_CORRECTED",
                "status_detail": structural,
                "needs_revalidation": True,
            }

        return {
            "status": "RESOLVING",
            "status_reason": None,
            "status_detail": None,
            "needs_revalidation": needs_reval,
        }

    def _target_outside(self, version: FileVersion, locator: Locator) -> Optional[str]:
        """Return a detail string when the locator target no longer fits the version."""
        if locator.locator_type == "PDF_PAGE":
            if version.page_count is None:
                return f"Version {version.version_number} no longer records a page count."
            if locator.page is None or locator.page > version.page_count:
                return (
                    f"Page {locator.page} now exceeds version {version.version_number}'s "
                    f"page count of {version.page_count}."
                )
            return None
        if locator.locator_type == "SECTION_ANCHOR":
            anchors = {s.anchor_id for s in version.sections}
            if locator.anchor_id not in anchors:
                return (
                    f"Anchor {locator.anchor_id} is no longer present in version "
                    f"{version.version_number}."
                )
            return None
        for entry in version.bundle_files:
            if entry.path == locator.file_path:
                if locator.end_line is None or locator.end_line > entry.line_count:
                    return (
                        f"Line {locator.end_line} now exceeds {entry.path}'s line count of "
                        f"{entry.line_count} in version {version.version_number}."
                    )
                return None
        return f"File {locator.file_path} is no longer present in version {version.version_number}."

    def _locator_json(self, locator: Locator, now: datetime) -> dict:
        effective = self._locator_effective(locator, now)
        return {
            "locator_ref": locator.locator_ref,
            "deposit_ref": locator.deposit_ref,
            "version_number": locator.version_number,
            "checksum": _checksum_json(locator.checksum),
            "locator_type": locator.locator_type,
            "target": self._target_json(locator),
            "target_label": locator.target_label,
            "status": effective["status"],
            "status_reason": effective["status_reason"],
            "status_detail": effective["status_detail"],
            "needs_revalidation": effective["needs_revalidation"],
            "issued_at": _instant_json(locator.issued_at),
            "request_ref": locator.request_ref,
            "replaces_locator_ref": locator.replaces_locator_ref,
            "replaced_by_locator_ref": locator.replaced_by_locator_ref,
        }

    def _locator_row(self, locator: Locator, now: datetime) -> dict:
        full = self._locator_json(locator, now)
        return full

    def _version_summary(self, version: FileVersion, now: datetime) -> dict:
        return self._version_json(version, now, include_scheduled=False)

    def _search_row(self, deposit: Deposit, now: datetime) -> dict:
        head = None
        if deposit.head_version is not None:
            head = self._get_version(deposit.deposit_ref, deposit.head_version)
        head_checksum = _checksum_json(head.checksum) if head else None
        head_status = _effective_status(head, now) if head else None
        return {
            "deposit_ref": deposit.deposit_ref,
            "title": deposit.title,
            "object_kind": deposit.object_kind,
            "status": _deposit_status(deposit, self.config.versions, now),
            "head_version": deposit.head_version,
            "version_count": deposit.version_count,
            "identifiers": [
                {
                    "scheme": i.scheme,
                    "value": i.value,
                    "supplying_desk": i.supplying_desk,
                }
                for i in self._active_identifiers(deposit.deposit_ref)
            ],
            "head_checksum": head_checksum,
            "head_version_status": head_status,
            "updated_at": _instant_json(deposit.updated_at),
        }

    def _validate_target(
        self,
        deposit: Deposit,
        version: FileVersion,
        locator_type: str,
        page: Optional[int],
        anchor_id: Optional[str],
        file_path: Optional[str],
        start_line: Optional[int],
        end_line: Optional[int],
        named_destination: Optional[str],
    ):
        """Return (target_label, fragment) or an error dict."""
        kind = deposit.object_kind
        if locator_type == "PDF_PAGE":
            if kind == "LATEX_SOURCE_BUNDLE":
                return _error(
                    "LOCATOR_TYPE_MISMATCH",
                    f"PDF_PAGE targets do not suit object kind {kind}.",
                    "locator_type",
                )
            if page is None:
                return _error("TARGET_MISSING", "page is required for a PDF_PAGE locator.", "page")
            if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                return _error("TARGET_INVALID", "page must be an integer of at least 1.", "page")
            if version.page_count is None:
                return _error(
                    "STRUCTURE_MISSING",
                    f"Version {version.version_number} records no page count.",
                    "page",
                )
            if page > version.page_count:
                return _error(
                    "TARGET_OUT_OF_RANGE",
                    f"Page {page} exceeds this version's page count of {version.page_count}.",
                    "page",
                )
            label = f"physical page {page} of {version.page_count}"
            if named_destination:
                label += f" (named destination {named_destination})"
            return label, self._fragment(
                locator_type, page, anchor_id, file_path, start_line, end_line, named_destination
            )
        if locator_type == "SECTION_ANCHOR":
            if kind != "ENCYCLOPEDIA_VOLUME":
                return _error(
                    "LOCATOR_TYPE_MISMATCH",
                    f"SECTION_ANCHOR targets do not suit object kind {kind}.",
                    "locator_type",
                )
            if not anchor_id or not str(anchor_id).strip():
                return _error(
                    "TARGET_MISSING",
                    "anchor_id is required for a SECTION_ANCHOR locator.",
                    "anchor_id",
                )
            wanted = str(anchor_id).strip()
            for section in version.sections:
                if section.anchor_id == wanted:
                    return f"{section.heading} ({section.anchor_id})", self._fragment(
                        locator_type, page, wanted, file_path, start_line, end_line, named_destination
                    )
            return _error(
                "TARGET_NOT_IN_VERSION",
                f"Anchor {wanted} does not exist in version {version.version_number} "
                f"of {deposit.deposit_ref}.",
                "anchor_id",
            )
        if kind != "LATEX_SOURCE_BUNDLE":
            return _error(
                "LOCATOR_TYPE_MISMATCH",
                f"LATEX_LINE_RANGE targets do not suit object kind {kind}.",
                "locator_type",
            )
        if not file_path or not str(file_path).strip():
            return _error(
                "TARGET_MISSING",
                "file_path is required for a LATEX_LINE_RANGE locator.",
                "file_path",
            )
        path = str(file_path).strip()
        entry = None
        for candidate in version.bundle_files:
            if candidate.path == path:
                entry = candidate
                break
        if entry is None:
            return _error(
                "TARGET_NOT_IN_VERSION",
                f"File {path} is not in version {version.version_number} of {deposit.deposit_ref}.",
                "file_path",
            )
        if start_line is None or end_line is None:
            return _error(
                "TARGET_MISSING",
                "start_line and end_line are required for a LATEX_LINE_RANGE locator.",
                "start_line",
            )
        for name, value in (("start_line", start_line), ("end_line", end_line)):
            if not isinstance(value, int) or isinstance(value, bool):
                return _error("TARGET_INVALID", f"{name} must be an integer.", name)
        if start_line < 1:
            return _error("TARGET_INVALID", "start_line must be at least 1.", "start_line")
        if end_line < start_line:
            return _error(
                "TARGET_INVALID",
                f"end_line {end_line} is before start_line {start_line}.",
                "end_line",
            )
        if end_line > entry.line_count:
            return _error(
                "TARGET_OUT_OF_RANGE",
                f"end_line {end_line} exceeds {path}'s line count of {entry.line_count}.",
                "end_line",
            )
        label = f"{path} lines {start_line}-{end_line} of {entry.line_count}"
        return label, self._fragment(
            locator_type, page, anchor_id, path, start_line, end_line, named_destination
        )

    def _version_issue_blocker(self, deposit: Deposit, version: FileVersion, now: datetime):
        if _effective_status(version, now) == "WITHDRAWN":
            withdrawal = version.withdrawal
            detail = ""
            if withdrawal is not None:
                detail = (
                    f" effective {withdrawal.effective_at.local}, reason {withdrawal.reason_code}"
                )
            return _error(
                "VERSION_WITHDRAWN",
                f"Version {version.version_number} of {deposit.deposit_ref} was withdrawn{detail}; "
                "locate against a current version instead.",
                "version_number",
            )
        if version.verification_status == "FAILED":
            return _error(
                "VERSION_VERIFICATION_FAILED",
                f"Version {version.version_number} failed checksum verification; correct its "
                "checksum and re-verify, or record a replacement version.",
                "version_number",
            )
        return None

    # ------------------------------------------------------------------ #
    # discovery and registration
    # ------------------------------------------------------------------ #

    @tool
    def register_deposit(
        self,
        title: str,
        object_kind: Literal[
            "PUBLISHED_ARTICLE_PDF", "ENCYCLOPEDIA_VOLUME", "LATEX_SOURCE_BUNDLE"
        ],
        identifiers: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Registers a held file object that locators will point into.

        Creates a deposit with no file versions; the deposit reads UNLOCATABLE until
        record_file_version records its first version. Identifiers are recorded exactly as
        supplied, trimmed, with the supplying desk as provenance; FullTextShelf never validates
        or normalises an identifier value.

        Args:
            title: Title of the held object as deposited, used for keyword search.
            object_kind: PUBLISHED_ARTICLE_PDF, ENCYCLOPEDIA_VOLUME or LATEX_SOURCE_BUNDLE.
            identifiers: Optional list of objects {scheme, value, supplying_desk}; scheme is
                DOI, ISBN or STUDY_REGISTRATION and supplying_desk is SCHOLAR_INDEX,
                TITLE_INDEX, STUDY_REGISTRY or READER_CITATION. At most one value per scheme.

        Returns:
            The deposit header with deposit_ref, derived status, head_version, version_count,
            its identifier records and an empty versions list. deposit_ref is the key every
            later version, identifier and locator call uses.
        """
        if not isinstance(title, str) or not title.strip():
            return _error("TITLE_REQUIRED", "title must be a non-empty string.", "title")
        if object_kind not in (
            "PUBLISHED_ARTICLE_PDF",
            "ENCYCLOPEDIA_VOLUME",
            "LATEX_SOURCE_BUNDLE",
        ):
            return _error(
                "UNKNOWN_OBJECT_KIND",
                "object_kind must be PUBLISHED_ARTICLE_PDF, ENCYCLOPEDIA_VOLUME or "
                "LATEX_SOURCE_BUNDLE.",
                "object_kind",
            )
        prepared: List[tuple] = []
        if identifiers is not None:
            if not isinstance(identifiers, list):
                return _error(
                    "INVALID_IDENTIFIERS",
                    "identifiers must be a list of {scheme, value, supplying_desk} objects.",
                    "identifiers",
                )
            seen_schemes: List[str] = []
            for index, item in enumerate(identifiers):
                if not isinstance(item, dict):
                    return _error(
                        "INVALID_IDENTIFIERS",
                        f"identifiers[{index}] must be an object with scheme, value and "
                        "supplying_desk.",
                        "identifiers",
                    )
                scheme = item.get("scheme")
                value = item.get("value")
                desk = item.get("supplying_desk")
                if scheme not in ("DOI", "ISBN", "STUDY_REGISTRATION"):
                    return _error(
                        "UNKNOWN_SCHEME",
                        f"identifiers[{index}].scheme must be DOI, ISBN or STUDY_REGISTRATION.",
                        "identifiers",
                    )
                if desk not in (
                    "SCHOLAR_INDEX",
                    "TITLE_INDEX",
                    "STUDY_REGISTRY",
                    "READER_CITATION",
                ):
                    return _error(
                        "UNKNOWN_SUPPLYING_DESK",
                        f"identifiers[{index}].supplying_desk must be SCHOLAR_INDEX, "
                        "TITLE_INDEX, STUDY_REGISTRY or READER_CITATION.",
                        "identifiers",
                    )
                if not isinstance(value, str):
                    return _error(
                        "INVALID_IDENTIFIER_VALUE",
                        f"identifiers[{index}].value must be a string.",
                        "identifiers",
                    )
                if scheme in seen_schemes:
                    return _error(
                        "DUPLICATE_SCHEME",
                        "identifiers may carry at most one value per scheme.",
                        "identifiers",
                    )
                seen_schemes.append(scheme)
                prepared.append((scheme, value.strip(), desk))

        now = self._now_instant()
        deposit_ref = self._next_deposit_ref()
        deposit = Deposit(
            deposit_ref=deposit_ref,
            title=title.strip(),
            object_kind=object_kind,
            head_version=None,
            version_count=0,
            accession=f"ACC-{deposit_ref.upper()}",
            created_at=now,
            updated_at=now,
        )
        self.config.deposits[deposit_ref] = deposit
        created: List[LinkedIdentifier] = []
        for scheme, value, desk in prepared:
            ident = LinkedIdentifier(
                identifier_id=self._next_identifier_ref(),
                deposit_ref=deposit_ref,
                scheme=scheme,
                value=value,
                supplying_desk=desk,
                status="ACTIVE",
                recorded_at=now,
            )
            self.config.identifiers[ident.identifier_id] = ident
            created.append(ident)
        self._record_event(
            "DEPOSIT_REGISTERED",
            deposit_ref,
            note=f"Deposit registered as {object_kind}.",
        )
        return {
            "deposit_ref": deposit.deposit_ref,
            "title": deposit.title,
            "object_kind": deposit.object_kind,
            "status": _deposit_status(deposit, self.config.versions, _now(self.config)),
            "head_version": None,
            "version_count": 0,
            "identifiers": [self._identifier_json(i) for i in created],
            "versions": [],
            "created_at": _instant_json(deposit.created_at),
            "updated_at": _instant_json(deposit.updated_at),
        }

    @tool
    def record_linked_identifier(
        self,
        deposit_ref: str,
        scheme: Literal["DOI", "ISBN", "STUDY_REGISTRATION"],
        value: str,
        supplying_desk: Literal[
            "SCHOLAR_INDEX", "TITLE_INDEX", "STUDY_REGISTRY", "READER_CITATION"
        ],
    ) -> dict:
        """Records a DOI, ISBN or study registration value against an existing deposit.

        A new value for a scheme supersedes the deposit's prior record for that scheme instead
        of rewriting it: the earlier value stays readable through get_deposit but stops
        matching find_deposit_by_identifier. Existing locators are untouched.

        Args:
            deposit_ref: Deposit from register_deposit, search_deposits or
                find_deposit_by_identifier.
            scheme: DOI, ISBN or STUDY_REGISTRATION; the three are never substituted.
            value: Identifier value exactly as the supplying desk gave it; stored trimmed.
            supplying_desk: Provenance only: SCHOLAR_INDEX, TITLE_INDEX, STUDY_REGISTRY or
                READER_CITATION.

        Returns:
            {identifier, superseded_identifier}: the new ACTIVE record with its identifier_id
            and the prior record now SUPERSEDED with superseded_at and superseded_by, or null
            when the deposit had no value for that scheme.
        """
        deposit = self._get_deposit(deposit_ref)
        if deposit is None:
            return _error(
                "DEPOSIT_NOT_FOUND",
                f"No deposit with reference {deposit_ref!r}.",
                "deposit_ref",
            )
        if scheme not in ("DOI", "ISBN", "STUDY_REGISTRATION"):
            return _error(
                "UNKNOWN_SCHEME", "scheme must be DOI, ISBN or STUDY_REGISTRATION.", "scheme"
            )
        if supplying_desk not in (
            "SCHOLAR_INDEX",
            "TITLE_INDEX",
            "STUDY_REGISTRY",
            "READER_CITATION",
        ):
            return _error(
                "UNKNOWN_SUPPLYING_DESK",
                "supplying_desk must be SCHOLAR_INDEX, TITLE_INDEX, STUDY_REGISTRY or "
                "READER_CITATION.",
                "supplying_desk",
            )
        if not isinstance(value, str) or not value.strip():
            return _error(
                "IDENTIFIER_VALUE_REQUIRED", "value must be a non-empty string.", "value"
            )
        cleaned = value.strip()
        current = None
        for ident in self._active_identifiers(deposit_ref):
            if ident.scheme == scheme:
                current = ident
                break
        if current is not None and current.value == cleaned:
            return _error(
                "IDENTIFIER_UNCHANGED",
                f"This {scheme} value is already the deposit's current identifier.",
                "value",
            )
        now = self._now_instant()
        ident = LinkedIdentifier(
            identifier_id=self._next_identifier_ref(),
            deposit_ref=deposit_ref,
            scheme=scheme,
            value=cleaned,
            supplying_desk=supplying_desk,
            status="ACTIVE",
            recorded_at=now,
        )
        self.config.identifiers[ident.identifier_id] = ident
        superseded_json = None
        if current is not None:
            current.status = "SUPERSEDED"
            current.superseded_at = now
            current.superseded_by = ident.identifier_id
            superseded_json = self._identifier_json(current)
        deposit.updated_at = now
        self._record_event(
            "IDENTIFIER_RECORDED",
            deposit_ref,
            note=f"{scheme} value recorded from {supplying_desk}.",
        )
        return {
            "identifier": self._identifier_json(ident),
            "superseded_identifier": superseded_json,
        }

    @tool
    def record_file_version(
        self,
        deposit_ref: str,
        file_name: str,
        media_type: str,
        byte_size: int,
        checksum_value: str,
        depositor: str,
        page_count: Optional[int] = None,
        sections: Optional[List[Dict[str, Union[str, int, None]]]] = None,
        bundle_files: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Records the next numbered, immutable file version of a deposit.

        The new version takes number version_count + 1, becomes ACTIVE, and makes the previous
        ACTIVE version SUPERSEDED while its locators keep resolving. Structural facts are
        mandatory by object kind because every later target is validated against them. Bytes
        are never overwritten: a corrected file is always a higher version number.

        Args:
            deposit_ref: Deposit the version belongs to.
            file_name: Name of the deposited file, e.g. article.pdf.
            media_type: application/pdf for the PDF kinds; application/zip, application/gzip or
                application/x-tar for LATEX_SOURCE_BUNDLE.
            byte_size: Size of the deposited bytes, greater than zero.
            checksum_value: SHA-256 digest as 64 lowercase hex characters.
            depositor: Who deposited the bytes (staff name or desk).
            page_count: Required for PUBLISHED_ARTICLE_PDF and ENCYCLOPEDIA_VOLUME; the upper
                bound of any PDF_PAGE target on this version.
            sections: Required for ENCYCLOPEDIA_VOLUME: ordered objects {anchor_id, heading,
                ordinal, parent_anchor}. anchor_ids and ordinals are unique; parent_anchor
                names another anchor in the same list or is null.
            bundle_files: Required for LATEX_SOURCE_BUNDLE: ordered objects {path, media_type,
                line_count, byte_size}; paths are unique and line_count bounds end_line.

        Returns:
            {version, deposit, superseded_version}: the complete new version record with its
            checksum and status, the deposit's resulting status, head_version and
            version_count, and the version number it superseded or null.
        """
        deposit = self._get_deposit(deposit_ref)
        if deposit is None:
            return _error(
                "DEPOSIT_NOT_FOUND",
                f"No deposit with reference {deposit_ref!r}.",
                "deposit_ref",
            )
        if not isinstance(file_name, str) or not file_name.strip():
            return _error(
                "FILE_NAME_REQUIRED", "file_name must be a non-empty string.", "file_name"
            )
        kind = deposit.object_kind
        allowed_media = BUNDLE_MEDIA if kind == "LATEX_SOURCE_BUNDLE" else PDF_MEDIA
        if not isinstance(media_type, str) or media_type.strip() not in allowed_media:
            return _error(
                "MEDIA_TYPE_MISMATCH",
                f"media_type must be one of {', '.join(allowed_media)} for object kind {kind}.",
                "media_type",
            )
        if not isinstance(byte_size, int) or isinstance(byte_size, bool) or byte_size <= 0:
            return _error(
                "INVALID_BYTE_SIZE", "byte_size must be an integer greater than zero.", "byte_size"
            )
        if not isinstance(checksum_value, str) or not CHECKSUM_RE.match(checksum_value.strip()):
            return _error(
                "CHECKSUM_MALFORMED",
                "checksum_value must be 64 lowercase hexadecimal characters (SHA-256).",
                "checksum_value",
            )
        if not isinstance(depositor, str) or not depositor.strip():
            return _error(
                "DEPOSITOR_REQUIRED", "depositor must be a non-empty string.", "depositor"
            )

        parsed_sections: List[SectionEntry] = []
        parsed_files: List[BundleFile] = []
        if kind in ("PUBLISHED_ARTICLE_PDF", "ENCYCLOPEDIA_VOLUME"):
            if page_count is None:
                return _error(
                    "STRUCTURE_MISSING",
                    f"page_count is required for object kind {kind}.",
                    "page_count",
                )
            if not isinstance(page_count, int) or isinstance(page_count, bool) or page_count < 1:
                return _error(
                    "INVALID_PAGE_COUNT", "page_count must be an integer of at least 1.",
                    "page_count",
                )
        if kind == "ENCYCLOPEDIA_VOLUME":
            if not isinstance(sections, list) or not sections:
                return _error(
                    "STRUCTURE_MISSING",
                    "sections is required for object kind ENCYCLOPEDIA_VOLUME.",
                    "sections",
                )
            anchors: List[str] = []
            ordinals: List[int] = []
            for index, item in enumerate(sections):
                if not isinstance(item, dict):
                    return _error(
                        "SECTION_MALFORMED",
                        f"sections[{index}] must be an object with anchor_id, heading, ordinal "
                        "and parent_anchor.",
                        "sections",
                    )
                anchor = item.get("anchor_id")
                heading = item.get("heading")
                ordinal = item.get("ordinal")
                parent = item.get("parent_anchor")
                if not isinstance(anchor, str) or not anchor.strip():
                    return _error(
                        "SECTION_MALFORMED",
                        f"sections[{index}].anchor_id must be a non-empty string.",
                        "sections",
                    )
                if not isinstance(heading, str) or not heading.strip():
                    return _error(
                        "SECTION_MALFORMED",
                        f"sections[{index}].heading must be a non-empty string.",
                        "sections",
                    )
                if not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < 1:
                    return _error(
                        "SECTION_MALFORMED",
                        f"sections[{index}].ordinal must be an integer of at least 1.",
                        "sections",
                    )
                if parent is not None and not isinstance(parent, str):
                    return _error(
                        "SECTION_MALFORMED",
                        f"sections[{index}].parent_anchor must be a string or null.",
                        "sections",
                    )
                cleaned_anchor = anchor.strip()
                if cleaned_anchor in anchors:
                    return _error(
                        "DUPLICATE_ANCHOR",
                        f"anchor_id {cleaned_anchor} appears twice; anchor_ids must be unique.",
                        "sections",
                    )
                if ordinal in ordinals:
                    return _error(
                        "DUPLICATE_ORDINAL",
                        f"ordinal {ordinal} appears twice; ordinals must be unique.",
                        "sections",
                    )
                anchors.append(cleaned_anchor)
                ordinals.append(ordinal)
                parsed_sections.append(
                    SectionEntry(
                        anchor_id=cleaned_anchor,
                        heading=heading.strip(),
                        ordinal=ordinal,
                        parent_anchor=parent.strip() if isinstance(parent, str) else None,
                    )
                )
            for entry in parsed_sections:
                if entry.parent_anchor is not None and entry.parent_anchor not in anchors:
                    return _error(
                        "PARENT_ANCHOR_UNKNOWN",
                        f"Section {entry.anchor_id}: parent_anchor {entry.parent_anchor} names no "
                        f"anchor in this list; accepted values are {sorted(anchors)}.",
                        "sections",
                    )
        if kind == "LATEX_SOURCE_BUNDLE":
            if not isinstance(bundle_files, list) or not bundle_files:
                return _error(
                    "STRUCTURE_MISSING",
                    "bundle_files is required for object kind LATEX_SOURCE_BUNDLE.",
                    "bundle_files",
                )
            paths: List[str] = []
            for index, item in enumerate(bundle_files):
                if not isinstance(item, dict):
                    return _error(
                        "BUNDLE_FILE_MALFORMED",
                        f"bundle_files[{index}] must be an object with path, media_type, "
                        "line_count and byte_size.",
                        "bundle_files",
                    )
                path = item.get("path")
                file_media = item.get("media_type")
                line_count = item.get("line_count")
                file_size = item.get("byte_size")
                if not isinstance(path, str) or not path.strip():
                    return _error(
                        "BUNDLE_FILE_MALFORMED",
                        f"bundle_files[{index}].path must be a non-empty string.",
                        "bundle_files",
                    )
                if not isinstance(file_media, str) or not file_media.strip():
                    return _error(
                        "BUNDLE_FILE_MALFORMED",
                        f"bundle_files[{index}].media_type must be a non-empty string.",
                        "bundle_files",
                    )
                if (
                    not isinstance(line_count, int)
                    or isinstance(line_count, bool)
                    or line_count < 1
                ):
                    return _error(
                        "BUNDLE_FILE_MALFORMED",
                        f"bundle_files[{index}].line_count must be an integer of at least 1.",
                        "bundle_files",
                    )
                if (
                    not isinstance(file_size, int)
                    or isinstance(file_size, bool)
                    or file_size < 1
                ):
                    return _error(
                        "BUNDLE_FILE_MALFORMED",
                        f"bundle_files[{index}].byte_size must be an integer of at least 1.",
                        "bundle_files",
                    )
                cleaned_path = path.strip()
                if cleaned_path in paths:
                    return _error(
                        "DUPLICATE_BUNDLE_PATH",
                        f"path {cleaned_path} appears twice; bundle paths must be unique.",
                        "bundle_files",
                    )
                paths.append(cleaned_path)
                parsed_files.append(
                    BundleFile(
                        path=cleaned_path,
                        media_type=file_media.strip(),
                        line_count=line_count,
                        byte_size=file_size,
                    )
                )

        now_instant = self._now_instant()
        now = _now(self.config)
        existing = self._deposit_versions(deposit_ref)
        next_number = deposit.version_count + 1
        taken = {v.version_number for v in existing}
        while next_number in taken:
            next_number += 1
        prior_head = None
        for version in existing:
            if _effective_status(version, now) == "ACTIVE":
                prior_head = version
        checksum = Checksum(value=checksum_value.strip())
        # The held-bytes digest is captured once, here, from the bytes being deposited. A later
        # metadata correction never touches it, so verification stays an independent check.
        held_digest = Checksum(value=checksum_value.strip())
        version = FileVersion(
            deposit_ref=deposit_ref,
            version_number=next_number,
            file_name=file_name.strip(),
            media_type=media_type.strip(),
            byte_size=byte_size,
            checksum=checksum,
            stored_digest=held_digest,
            status="ACTIVE",
            deposited_at=now_instant,
            depositor=depositor.strip(),
            supersedes=prior_head.version_number if prior_head else None,
            superseded_by=None,
            page_count=page_count,
            section_count=len(parsed_sections),
            bundle_file_count=len(parsed_files),
            sections=parsed_sections,
            bundle_files=parsed_files,
            verification_status="UNVERIFIED",
        )
        self.config.versions[_version_key(deposit_ref, next_number)] = version
        superseded_json = None
        if prior_head is not None:
            prior_head.status = "SUPERSEDED"
            prior_head.superseded_by = next_number
            superseded_json = {
                "version_number": prior_head.version_number,
                "status": "SUPERSEDED",
                "superseded_by": next_number,
            }
        deposit.head_version = next_number
        deposit.version_count = max(deposit.version_count, next_number)
        deposit.updated_at = now_instant
        self._record_event(
            "VERSION_RECORDED",
            deposit_ref,
            version_number=next_number,
            note=f"Version {next_number} recorded as {file_name.strip()}.",
        )
        return {
            "version": self._version_json(version, now),
            "deposit": {
                "deposit_ref": deposit.deposit_ref,
                "status": _deposit_status(deposit, self.config.versions, now),
                "head_version": deposit.head_version,
                "version_count": deposit.version_count,
            },
            "superseded_version": superseded_json,
        }
    # ------------------------------------------------------------------ #
    # discovery reads
    # ------------------------------------------------------------------ #

    @tool
    def search_deposits(
        self,
        query: Optional[str] = None,
        depositor: Optional[str] = None,
        object_kind: Optional[
            Literal["PUBLISHED_ARTICLE_PDF", "ENCYCLOPEDIA_VOLUME", "LATEX_SOURCE_BUNDLE"]
        ] = None,
        status: Optional[Literal["ACTIVE", "UNLOCATABLE"]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Searches held deposits by title words, depositor, object kind or derived status.

        Filters combine with AND. Deposits whose versions are all withdrawn (UNLOCATABLE) are
        included unless a status filter is given, because their withdrawn versions stay
        readable. Identifier lookup belongs to find_deposit_by_identifier; there is no fuzzy or
        cross-scheme fallback here.

        Args:
            query: Case-insensitive words matched against the deposit title, e.g.
                "residence time cascade".
            depositor: Case-insensitive exact match against the depositor recorded on any
                version of the deposit.
            object_kind: PUBLISHED_ARTICLE_PDF, ENCYCLOPEDIA_VOLUME or LATEX_SOURCE_BUNDLE.
            status: ACTIVE or UNLOCATABLE; omit to include both.
            limit: Page size, 1-100.
            offset: Number of matching deposits to skip.

        Returns:
            {items, total, limit, offset}: rows ordered by title, each with deposit_ref, kind,
            status, head_version, version_count, ACTIVE identifiers, head checksum and head
            version status. total is the full match count before pagination.
        """
        if object_kind is not None and object_kind not in (
            "PUBLISHED_ARTICLE_PDF",
            "ENCYCLOPEDIA_VOLUME",
            "LATEX_SOURCE_BUNDLE",
        ):
            return _error(
                "UNKNOWN_OBJECT_KIND",
                "object_kind must be PUBLISHED_ARTICLE_PDF, ENCYCLOPEDIA_VOLUME or "
                "LATEX_SOURCE_BUNDLE.",
                "object_kind",
            )
        if status is not None and status not in ("ACTIVE", "UNLOCATABLE"):
            return _error(
                "UNKNOWN_STATUS", "status must be ACTIVE or UNLOCATABLE.", "status"
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return _error("INVALID_LIMIT", "limit must be an integer from 1 to 100.", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error(
                "INVALID_OFFSET", "offset must be an integer of at least 0.", "offset"
            )
        now = _now(self.config)
        tokens: List[str] = []
        if isinstance(query, str) and query.strip():
            tokens = [t for t in query.lower().split() if t]
        wanted_depositor = None
        if isinstance(depositor, str) and depositor.strip():
            wanted_depositor = depositor.strip().lower()
        rows: List[dict] = []
        for deposit in self.config.deposits.values():
            if object_kind is not None and deposit.object_kind != object_kind:
                continue
            derived = _deposit_status(deposit, self.config.versions, now)
            if status is not None and derived != status:
                continue
            title_lower = deposit.title.lower()
            if tokens and not all(token in title_lower for token in tokens):
                continue
            if wanted_depositor is not None:
                match = False
                for version in self._deposit_versions(deposit.deposit_ref):
                    if version.depositor.strip().lower() == wanted_depositor:
                        match = True
                        break
                if not match:
                    continue
            rows.append(self._search_row(deposit, now))
        rows.sort(key=lambda row: (row["title"], row["deposit_ref"]))
        total = len(rows)
        return {
            "items": rows[offset: offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def find_deposit_by_identifier(
        self,
        scheme: Literal["DOI", "ISBN", "STUDY_REGISTRATION"],
        value: str,
    ) -> dict:
        """Finds the deposit carrying an exact DOI, ISBN or study registration value.

        Only ACTIVE identifier records match, so a superseded value returns no items. The
        scheme must be stated and is never inferred from the value's shape; there is no
        cross-scheme fallback and no closest match. FullTextShelf matches the value it is given
        and never validates the identifier itself.

        Args:
            scheme: DOI, ISBN or STUDY_REGISTRATION.
            value: Identifier value exactly as the supplying desk gave it; matched after
                trimming, with no other normalisation.

        Returns:
            {items, total, limit, offset}: rows with deposit_ref, kind, status, head_version,
            head checksum, the matched identifier record and the desk that supplied it. An
            unknown value returns items [] with total 0.
        """
        if scheme not in ("DOI", "ISBN", "STUDY_REGISTRATION"):
            return _error(
                "UNKNOWN_SCHEME", "scheme must be DOI, ISBN or STUDY_REGISTRATION.", "scheme"
            )
        if not isinstance(value, str):
            return _error("INVALID_VALUE", "value must be a string.", "value")
        wanted = value.strip()
        now = _now(self.config)
        rows: List[dict] = []
        for ident in self.config.identifiers.values():
            if ident.status != "ACTIVE" or ident.scheme != scheme or ident.value != wanted:
                continue
            deposit = self._get_deposit(ident.deposit_ref)
            if deposit is None:
                continue
            row = self._search_row(deposit, now)
            row["matched_identifier"] = {
                "identifier_id": ident.identifier_id,
                "scheme": ident.scheme,
                "value": ident.value,
                "supplying_desk": ident.supplying_desk,
            }
            rows.append(row)
        rows.sort(key=lambda row: (row["title"], row["deposit_ref"]))
        return {"items": rows, "total": len(rows), "limit": 20, "offset": 0}

    @tool
    def get_deposit(self, deposit_ref: str) -> dict:
        """Reads a deposit's header, every identifier record and its full version list.

        The derived status is ACTIVE while at least one recorded version is locatable at the
        current time and UNLOCATABLE once every version is withdrawn. SUPERSEDED identifier
        records and WITHDRAWN or SUPERSEDED versions remain visible because locators may need
        to be re-located away from them. The internal accession is never returned.

        Args:
            deposit_ref: Deposit from register_deposit, search_deposits or
                find_deposit_by_identifier.

        Returns:
            The deposit header with status, head_version and version_count, identifiers[] with
            supersession links, and versions[] ordered by version number with statuses,
            checksums and structural counts.
        """
        deposit = self._get_deposit(deposit_ref)
        if deposit is None:
            return _error(
                "DEPOSIT_NOT_FOUND",
                f"No deposit with reference {deposit_ref!r}.",
                "deposit_ref",
            )
        now = _now(self.config)
        return {
            "deposit_ref": deposit.deposit_ref,
            "title": deposit.title,
            "object_kind": deposit.object_kind,
            "status": _deposit_status(deposit, self.config.versions, now),
            "head_version": deposit.head_version,
            "version_count": deposit.version_count,
            "created_at": _instant_json(deposit.created_at),
            "updated_at": _instant_json(deposit.updated_at),
            "identifiers": [
                self._identifier_json(i) for i in self._all_identifiers(deposit_ref)
            ],
            "versions": [
                self._version_summary(v, now) for v in self._deposit_versions(deposit_ref)
            ],
        }

    @tool
    def get_file_version(self, deposit_ref: str, version_number: int) -> dict:
        """Reads one file version in full, including its withdrawal state.

        A version whose withdrawal has not yet reached its effective instant still reports its
        prior status and names the pending instant in scheduled_withdrawal; a voided withdrawal
        stays visible with voided_at and void_reason while the restored status reads ACTIVE or
        SUPERSEDED. A deposit whose versions are all withdrawn still exposes those versions
        here for re-location.

        Args:
            deposit_ref: Deposit the version belongs to.
            version_number: Version number from get_deposit, at least 1.

        Returns:
            {version}: media type, size, recorded checksum, effective status, supersession
            links, verification state, withdrawal record, scheduled_withdrawal and structural
            counts for that one version.
        """
        deposit = self._get_deposit(deposit_ref)
        if deposit is None:
            return _error(
                "DEPOSIT_NOT_FOUND",
                f"No deposit with reference {deposit_ref!r}.",
                "deposit_ref",
            )
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            return _error(
                "VERSION_NOT_FOUND", "version_number must be an integer.", "version_number"
            )
        version = self._get_version(deposit_ref, version_number)
        if version is None:
            return _error(
                "VERSION_NOT_FOUND",
                f"Deposit {deposit_ref} has no version {version_number}.",
                "version_number",
            )
        now = _now(self.config)
        return {"version": self._version_json(version, now)}

    @tool
    def get_version_structure(self, deposit_ref: str, version_number: int) -> dict:
        """Returns the structural facts a locator target is validated against.

        For an encyclopedia volume these are the ordered section anchors and headings; for a
        LaTeX bundle, the file list with line counts; for an article PDF, the page count. The
        facts are those of the named version only, so an anchor present in one version may be
        absent in another.

        Args:
            deposit_ref: Deposit whose version structure is needed.
            version_number: The exact version whose structure applies.

        Returns:
            {deposit_ref, version_number, object_kind, page_count, section_count, file_count,
            sections, files}: sections[] carry anchor_id, heading, ordinal and parent_anchor;
            files[] carry path, media_type, line_count and byte_size.
        """
        deposit = self._get_deposit(deposit_ref)
        if deposit is None:
            return _error(
                "DEPOSIT_NOT_FOUND",
                f"No deposit with reference {deposit_ref!r}.",
                "deposit_ref",
            )
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            return _error(
                "VERSION_NOT_FOUND", "version_number must be an integer.", "version_number"
            )
        version = self._get_version(deposit_ref, version_number)
        if version is None:
            return _error(
                "VERSION_NOT_FOUND",
                f"Deposit {deposit_ref} has no version {version_number}.",
                "version_number",
            )
        return {
            "deposit_ref": deposit.deposit_ref,
            "version_number": version.version_number,
            "object_kind": deposit.object_kind,
            "page_count": version.page_count,
            "section_count": version.section_count,
            "file_count": version.bundle_file_count,
            "sections": [
                {
                    "anchor_id": s.anchor_id,
                    "heading": s.heading,
                    "ordinal": s.ordinal,
                    "parent_anchor": s.parent_anchor,
                }
                for s in version.sections
            ],
            "files": [
                {
                    "path": f.path,
                    "media_type": f.media_type,
                    "line_count": f.line_count,
                    "byte_size": f.byte_size,
                }
                for f in version.bundle_files
            ],
        }
    # ------------------------------------------------------------------ #
    # locator lifecycle
    # ------------------------------------------------------------------ #

    def _locator_precondition(self, deposit_ref: str, version_number: int):
        deposit = self._get_deposit(deposit_ref)
        if deposit is None:
            return None, None, _error(
                "DEPOSIT_NOT_FOUND",
                f"No deposit with reference {deposit_ref!r}.",
                "deposit_ref",
            )
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            return None, None, _error(
                "VERSION_NOT_FOUND", "version_number must be an integer.", "version_number"
            )
        version = self._get_version(deposit_ref, version_number)
        if version is None:
            return None, None, _error(
                "VERSION_NOT_FOUND",
                f"Deposit {deposit_ref} has no version {version_number}.",
                "version_number",
            )
        return deposit, version, None

    @tool
    def preview_locator(
        self,
        deposit_ref: str,
        version_number: int,
        locator_type: Literal["PDF_PAGE", "SECTION_ANCHOR", "LATEX_LINE_RANGE"],
        page: Optional[int] = None,
        named_destination: Optional[str] = None,
        anchor_id: Optional[str] = None,
        file_path: Optional[str] = None,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
    ) -> dict:
        """Validates a candidate locator target against one version without issuing anything.

        Nothing is stored, so a preview leaves no citable artifact. Validation uses only the
        named version's recorded structure: the page index is the physical page of the file
        (not the printed folio), a section anchor must exist in that version's section list, and
        a line range must sit inside that file's recorded line count. A version whose withdrawal
        has taken effect, or which failed checksum verification, cannot be previewed.

        Args:
            deposit_ref: Deposit the candidate locator would point into.
            version_number: The exact file version the claim rests on.
            locator_type: PDF_PAGE, SECTION_ANCHOR or LATEX_LINE_RANGE; it must suit the
                deposit's object kind.
            page: PDF_PAGE only: physical 1-based page index, at least 1.
            named_destination: PDF_PAGE only: optional PDF named destination.
            anchor_id: SECTION_ANCHOR only: the anchor that must exist in this version, e.g.
                sec-4.2.
            file_path: LATEX_LINE_RANGE only: path of a file in this version's bundle, e.g.
                main.tex.
            start_line: LATEX_LINE_RANGE only: 1-based inclusive first line.
            end_line: LATEX_LINE_RANGE only: 1-based inclusive last line, not before
                start_line and not beyond the file's line_count.

        Returns:
            {valid, deposit_ref, version_number, locator_type, target, target_label, fragment,
            checksum}: the resolved descriptor, the version's current checksum and the fragment
            the locator would express, e.g. page=214 or main.tex#line=112,148.
        """
        if locator_type not in ("PDF_PAGE", "SECTION_ANCHOR", "LATEX_LINE_RANGE"):
            return _error(
                "UNKNOWN_LOCATOR_TYPE",
                "locator_type must be PDF_PAGE, SECTION_ANCHOR or LATEX_LINE_RANGE.",
                "locator_type",
            )
        deposit, version, failure = self._locator_precondition(deposit_ref, version_number)
        if failure is not None:
            return failure
        now = _now(self.config)
        blocked = self._version_issue_blocker(deposit, version, now)
        if blocked is not None:
            return blocked
        resolved = self._validate_target(
            deposit,
            version,
            locator_type,
            page,
            anchor_id,
            file_path,
            start_line,
            end_line,
            named_destination,
        )
        if isinstance(resolved, dict):
            return resolved
        label, fragment = resolved
        if locator_type == "PDF_PAGE":
            target = {"page": page, "named_destination": named_destination}
        elif locator_type == "SECTION_ANCHOR":
            target = {"anchor_id": str(anchor_id).strip()}
        else:
            target = {
                "file_path": str(file_path).strip(),
                "start_line": start_line,
                "end_line": end_line,
            }
        return {
            "valid": True,
            "deposit_ref": deposit.deposit_ref,
            "version_number": version.version_number,
            "locator_type": locator_type,
            "target": target,
            "target_label": label,
            "fragment": fragment,
            "checksum": _checksum_json(version.checksum),
        }

    @tool
    def issue_locator(
        self,
        deposit_ref: str,
        version_number: int,
        locator_type: Literal["PDF_PAGE", "SECTION_ANCHOR", "LATEX_LINE_RANGE"],
        page: Optional[int] = None,
        named_destination: Optional[str] = None,
        anchor_id: Optional[str] = None,
        file_path: Optional[str] = None,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
        request_ref: Optional[str] = None,
    ) -> dict:
        """Issues the citable locator reference bound to one version and its SHA-256.

        The target passes exactly the validation preview_locator applies; the version must be
        locatable at the current time (a withdrawal that has not yet taken effect does not
        block) and must not have failed checksum verification. The issued locator copies the
        version's checksum at issue time and is immutable afterwards, so a wrong target is
        voided and re-issued rather than edited.

        Args:
            deposit_ref: Deposit the locator points into.
            version_number: The exact file version to bind; its checksum is copied at issue.
            locator_type: PDF_PAGE, SECTION_ANCHOR or LATEX_LINE_RANGE.
            page: PDF_PAGE only: physical 1-based page index within the version's page count.
            named_destination: PDF_PAGE only: optional PDF named destination.
            anchor_id: SECTION_ANCHOR only: an anchor present in this version's section list.
            file_path: LATEX_LINE_RANGE only: a path present in this version's bundle.
            start_line: LATEX_LINE_RANGE only: 1-based inclusive first line.
            end_line: LATEX_LINE_RANGE only: 1-based inclusive last line within line_count.
            request_ref: The reader's evidence-request reference supplied by the reference
                librarian, kept for traceability only.

        Returns:
            The full locator record with locator_ref, checksum, target, target_label, status
            RESOLVING, issued_at and request_ref. locator_ref is the value RequestDesk cites.
        """
        if locator_type not in ("PDF_PAGE", "SECTION_ANCHOR", "LATEX_LINE_RANGE"):
            return _error(
                "UNKNOWN_LOCATOR_TYPE",
                "locator_type must be PDF_PAGE, SECTION_ANCHOR or LATEX_LINE_RANGE.",
                "locator_type",
            )
        if request_ref is not None and not isinstance(request_ref, str):
            return _error(
                "INVALID_REQUEST_REF", "request_ref must be a string or null.", "request_ref"
            )
        deposit, version, failure = self._locator_precondition(deposit_ref, version_number)
        if failure is not None:
            return failure
        now = _now(self.config)
        blocked = self._version_issue_blocker(deposit, version, now)
        if blocked is not None:
            return blocked
        if _deposit_status(deposit, self.config.versions, now) == "UNLOCATABLE":
            return _error(
                "DEPOSIT_UNLOCATABLE",
                f"Deposit {deposit_ref} has no locatable version at the current time.",
                "deposit_ref",
            )
        resolved = self._validate_target(
            deposit,
            version,
            locator_type,
            page,
            anchor_id,
            file_path,
            start_line,
            end_line,
            named_destination,
        )
        if isinstance(resolved, dict):
            return resolved
        label, _fragment = resolved
        cleaned_request = None
        if isinstance(request_ref, str) and request_ref.strip():
            cleaned_request = request_ref.strip()
        locator = Locator(
            locator_ref=self._next_locator_ref(),
            deposit_ref=deposit_ref,
            version_number=version.version_number,
            checksum=version.checksum.model_copy(),
            locator_type=locator_type,
            page=page if locator_type == "PDF_PAGE" else None,
            named_destination=named_destination if locator_type == "PDF_PAGE" else None,
            anchor_id=str(anchor_id).strip() if locator_type == "SECTION_ANCHOR" else None,
            file_path=str(file_path).strip() if locator_type == "LATEX_LINE_RANGE" else None,
            start_line=start_line if locator_type == "LATEX_LINE_RANGE" else None,
            end_line=end_line if locator_type == "LATEX_LINE_RANGE" else None,
            target_label=label,
            status="RESOLVING",
            status_reason=None,
            status_detail=None,
            needs_revalidation=False,
            issued_at=self._now_instant(),
            request_ref=cleaned_request,
        )
        self.config.locators[locator.locator_ref] = locator
        self._record_event(
            "LOCATOR_ISSUED",
            deposit_ref,
            version_number=version.version_number,
            locator_ref=locator.locator_ref,
            note=label,
        )
        return self._locator_json(locator, now)

    @tool
    def get_locator(self, locator_ref: str) -> dict:
        """Reads back an issued locator and its effective status at the current time.

        The status is recomputed on every call and never persisted by this read: a RESOLVING
        locator whose bound version's withdrawal has taken effect reads UNRESOLVED with reason
        VERSION_WITHDRAWN and the effective instant in status_detail, and reads RESOLVING again
        if that withdrawal is voided and no replacement was issued. A re-keyed checksum reads
        CHECKSUM_CORRECTED and a structural correction that no longer covers the target reads
        STRUCTURE_CORRECTED, both with needs_revalidation true.

        Args:
            locator_ref: Locator reference from issue_locator, relocate_locator or
                list_locators.

        Returns:
            The locator record: deposit_ref, version_number, checksum at issue, target,
            target_label, effective status with status_reason and status_detail,
            needs_revalidation, issued_at, request_ref and both replacement links.
        """
        locator = self.config.locators.get(locator_ref)
        if locator is None:
            return _error(
                "LOCATOR_NOT_FOUND",
                f"No locator with reference {locator_ref!r}.",
                "locator_ref",
            )
        return self._locator_json(locator, _now(self.config))

    @tool
    def list_locators(
        self,
        deposit_ref: Optional[str] = None,
        version_number: Optional[int] = None,
        status: Optional[Literal["RESOLVING", "UNRESOLVED", "VOID"]] = None,
        request_ref: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Lists issued locators so the curator can see what a withdrawal would break.

        Filters combine with AND. The status filter matches the effective status computed at the
        current time, so a locator whose version's future-dated withdrawal has already taken
        effect is listed under UNRESOLVED. Every read recomputes status and writes nothing.

        Args:
            deposit_ref: Restrict to locators bound into this deposit.
            version_number: Restrict to locators bound to this version; requires deposit_ref.
            status: RESOLVING, UNRESOLVED or VOID as currently effective.
            request_ref: Restrict to locators issued for this reader request reference.
            limit: Page size, 1-100.
            offset: Number of matching locators to skip.

        Returns:
            {items, total, limit, offset}: rows ordered by issued_at then locator_ref, each with
            the bound version, checksum, type, target, target_label, status, status_reason,
            needs_revalidation and replacement links.
        """
        if deposit_ref is not None:
            if self._get_deposit(deposit_ref) is None:
                return _error(
                    "DEPOSIT_NOT_FOUND",
                    f"No deposit with reference {deposit_ref!r}.",
                    "deposit_ref",
                )
        if version_number is not None:
            if deposit_ref is None:
                return _error(
                    "DEPOSIT_REF_REQUIRED",
                    "version_number requires deposit_ref.",
                    "version_number",
                )
            if not isinstance(version_number, int) or isinstance(version_number, bool):
                return _error(
                    "VERSION_NOT_FOUND", "version_number must be an integer.",
                    "version_number",
                )
        if status is not None and status not in ("RESOLVING", "UNRESOLVED", "VOID"):
            return _error(
                "UNKNOWN_STATUS", "status must be RESOLVING, UNRESOLVED or VOID.", "status"
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return _error("INVALID_LIMIT", "limit must be an integer from 1 to 100.", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("INVALID_OFFSET", "offset must be an integer of at least 0.", "offset")
        now = _now(self.config)
        rows: List[dict] = []
        for locator in self.config.locators.values():
            if deposit_ref is not None and locator.deposit_ref != deposit_ref:
                continue
            if version_number is not None and locator.version_number != version_number:
                continue
            if request_ref is not None and locator.request_ref != request_ref:
                continue
            row = self._locator_json(locator, now)
            if status is not None and row["status"] != status:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row["issued_at"]["utc"], row["locator_ref"]))
        return {
            "items": rows[offset: offset + limit],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def void_locator(
        self,
        locator_ref: str,
        reason_code: Literal[
            "WRONG_TARGET", "WRONG_VERSION", "WRONG_DEPOSIT", "IDENTIFIER_MISKEYED",
            "CURATOR_VOIDED"
        ],
        note: str,
    ) -> dict:
        """Voids a locator issued against a wrong target, version, deposit or identifier.

        The locator stops resolving and stays readable forever with its reason. A replacement is
        a separate relocate_locator call on this reference, which mints a new reference and sets
        replaced_by_locator_ref here; the voided record is never edited back into service.

        Args:
            locator_ref: Locator to void, from issue_locator or list_locators.
            reason_code: WRONG_TARGET, WRONG_VERSION, WRONG_DEPOSIT, IDENTIFIER_MISKEYED or
                CURATOR_VOIDED.
            note: Curator explanation recorded on the event and in status_detail.

        Returns:
            {locator_ref, status, status_reason, status_detail, replaced_by_locator_ref,
            voided_at}: the voided locator's state; replaced_by_locator_ref stays null until a
            relocation mints the replacement.
        """
        locator = self.config.locators.get(locator_ref)
        if locator is None:
            return _error(
                "LOCATOR_NOT_FOUND",
                f"No locator with reference {locator_ref!r}.",
                "locator_ref",
            )
        if locator.status == "VOID":
            return _error(
                "LOCATOR_ALREADY_VOID",
                f"Locator {locator_ref} is already VOID.",
                "locator_ref",
            )
        if reason_code not in (
            "WRONG_TARGET",
            "WRONG_VERSION",
            "WRONG_DEPOSIT",
            "IDENTIFIER_MISKEYED",
            "CURATOR_VOIDED",
        ):
            return _error(
                "UNKNOWN_REASON_CODE",
                "reason_code must be WRONG_TARGET, WRONG_VERSION, WRONG_DEPOSIT, "
                "IDENTIFIER_MISKEYED or CURATOR_VOIDED.",
                "reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _error("NOTE_REQUIRED", "note must be a non-empty string.", "note")
        locator.status = "VOID"
        locator.status_reason = reason_code
        locator.status_detail = note.strip()
        self._record_event(
            "LOCATOR_VOIDED",
            locator.deposit_ref,
            version_number=locator.version_number,
            locator_ref=locator.locator_ref,
            reason_code=reason_code,
            note=note.strip(),
        )
        return {
            "locator_ref": locator.locator_ref,
            "status": "VOID",
            "status_reason": locator.status_reason,
            "status_detail": locator.status_detail,
            "replaced_by_locator_ref": locator.replaced_by_locator_ref,
            "voided_at": _instant_json(self._now_instant()),
        }

    @tool
    def relocate_locator(
        self,
        locator_ref: str,
        version_number: int,
        locator_type: Optional[
            Literal["PDF_PAGE", "SECTION_ANCHOR", "LATEX_LINE_RANGE"]
        ] = None,
        page: Optional[int] = None,
        named_destination: Optional[str] = None,
        anchor_id: Optional[str] = None,
        file_path: Optional[str] = None,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
        request_ref: Optional[str] = None,
    ) -> dict:
        """Re-establishes a non-resolving locator against a locatable file version.

        Recovery rather than in-place editing: a still-resolving locator must be voided first.
        The new reference carries the target version's checksum and replaces_locator_ref set to
        the old reference, while the old locator stays readable with replaced_by_locator_ref and
        keeps its reason. An invalid target mints nothing and leaves the old locator unchanged.

        Args:
            locator_ref: The non-resolving locator being replaced, from get_locator or
                list_locators.
            version_number: The file version to re-locate against, normally the head version.
            locator_type: PDF_PAGE, SECTION_ANCHOR or LATEX_LINE_RANGE; omit to reuse the
                original locator's type.
            page: PDF_PAGE only: physical 1-based page index within the new version.
            named_destination: PDF_PAGE only: optional PDF named destination.
            anchor_id: SECTION_ANCHOR only: an anchor that exists in the new version.
            file_path: LATEX_LINE_RANGE only: a path present in the new version's bundle.
            start_line: LATEX_LINE_RANGE only: 1-based inclusive first line.
            end_line: LATEX_LINE_RANGE only: 1-based inclusive last line within line_count.
            request_ref: Reader request reference for the replacement; omit to carry over the
                original locator's value.

        Returns:
            {locator, previous_locator}: the new RESOLVING locator with its checksum, target and
            replaces_locator_ref, and the old locator's resulting status, reason and
            replaced_by_locator_ref.
        """
        locator = self.config.locators.get(locator_ref)
        if locator is None:
            return _error(
                "LOCATOR_NOT_FOUND",
                f"No locator with reference {locator_ref!r}.",
                "locator_ref",
            )
        if locator.replaced_by_locator_ref:
            return _error(
                "LOCATOR_ALREADY_REPLACED",
                f"Locator {locator_ref} was already replaced by "
                f"{locator.replaced_by_locator_ref}.",
                "locator_ref",
            )
        now = _now(self.config)
        effective = self._locator_effective(locator, now)
        if effective["status"] == "RESOLVING":
            return _error(
                "LOCATOR_STILL_RESOLVING",
                f"Locator {locator_ref} still resolves; void it before relocating it.",
                "locator_ref",
            )
        chosen_type = locator_type or locator.locator_type
        if chosen_type not in ("PDF_PAGE", "SECTION_ANCHOR", "LATEX_LINE_RANGE"):
            return _error(
                "UNKNOWN_LOCATOR_TYPE",
                "locator_type must be PDF_PAGE, SECTION_ANCHOR or LATEX_LINE_RANGE.",
                "locator_type",
            )
        deposit, version, failure = self._locator_precondition(
            locator.deposit_ref, version_number
        )
        if failure is not None:
            return failure
        blocked = self._version_issue_blocker(deposit, version, now)
        if blocked is not None:
            return blocked
        if _deposit_status(deposit, self.config.versions, now) == "UNLOCATABLE":
            return _error(
                "DEPOSIT_UNLOCATABLE",
                f"Deposit {locator.deposit_ref} has no locatable version at the current time.",
                "deposit_ref",
            )
        resolved = self._validate_target(
            deposit,
            version,
            chosen_type,
            page,
            anchor_id,
            file_path,
            start_line,
            end_line,
            named_destination,
        )
        if isinstance(resolved, dict):
            return resolved
        label, _fragment = resolved
        if request_ref is not None and not isinstance(request_ref, str):
            return _error(
                "INVALID_REQUEST_REF", "request_ref must be a string or null.", "request_ref"
            )
        carried_request = locator.request_ref
        if isinstance(request_ref, str) and request_ref.strip():
            carried_request = request_ref.strip()
        replacement = Locator(
            locator_ref=self._next_locator_ref(),
            deposit_ref=locator.deposit_ref,
            version_number=version.version_number,
            checksum=version.checksum.model_copy(),
            locator_type=chosen_type,
            page=page if chosen_type == "PDF_PAGE" else None,
            named_destination=named_destination if chosen_type == "PDF_PAGE" else None,
            anchor_id=str(anchor_id).strip() if chosen_type == "SECTION_ANCHOR" else None,
            file_path=str(file_path).strip() if chosen_type == "LATEX_LINE_RANGE" else None,
            start_line=start_line if chosen_type == "LATEX_LINE_RANGE" else None,
            end_line=end_line if chosen_type == "LATEX_LINE_RANGE" else None,
            target_label=label,
            status="RESOLVING",
            status_reason=None,
            status_detail=None,
            needs_revalidation=False,
            issued_at=self._now_instant(),
            request_ref=carried_request,
            replaces_locator_ref=locator.locator_ref,
        )
        self.config.locators[replacement.locator_ref] = replacement
        locator.replaced_by_locator_ref = replacement.locator_ref
        if locator.status != "VOID":
            locator.status = "UNRESOLVED"
            locator.status_reason = "REPLACED_BY_RELOCATION"
            locator.status_detail = (
                f"Replaced by {replacement.locator_ref} against version "
                f"{version.version_number}."
            )
        self._record_event(
            "LOCATOR_RELOCATED",
            locator.deposit_ref,
            version_number=version.version_number,
            locator_ref=replacement.locator_ref,
            note=f"Replaces {locator.locator_ref}.",
        )
        return {
            "locator": self._locator_json(replacement, now),
            "previous_locator": {
                "locator_ref": locator.locator_ref,
                "status": self._locator_effective(locator, now)["status"],
                "status_reason": locator.status_reason,
                "replaced_by_locator_ref": locator.replaced_by_locator_ref,
            },
        }
    # ------------------------------------------------------------------ #
    # version integrity, withdrawal and the audit trail
    # ------------------------------------------------------------------ #

    @tool
    def withdraw_file_version(
        self,
        deposit_ref: str,
        version_number: int,
        reason_code: Literal[
            "DEPOSITOR_REQUEST",
            "REPLACED_BY_NEW_VERSION",
            "RIGHTS_RESTRICTION",
            "CORRECTION_NOTICE_CITED",
            "FILE_CORRUPT_OR_INCOMPLETE",
            "DEPOSIT_ERROR",
        ],
        notice_ref: Optional[str] = None,
        effective_at: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Withdraws one file version so every locator bound to it stops resolving.

        effective_at defaults to the current instant; a later instant schedules the withdrawal, so
        the version keeps its current status and its locators keep resolving until that instant,
        after which reads report WITHDRAWN and UNRESOLVED with no further call. An instant before
        the current time is a back-dated withdrawal and requires a note. FullTextShelf records
        only the fact of withdrawal and the cited notice; it never judges the correction's
        standing.

        Args:
            deposit_ref: Deposit holding the version to withdraw.
            version_number: The version to withdraw; a corrected file is a new version instead.
            reason_code: DEPOSITOR_REQUEST, REPLACED_BY_NEW_VERSION, RIGHTS_RESTRICTION,
                CORRECTION_NOTICE_CITED, FILE_CORRUPT_OR_INCOMPLETE or DEPOSIT_ERROR.
            notice_ref: The corrections librarian's notice reference; required for
                CORRECTION_NOTICE_CITED and refused for any other reason.
            effective_at: ISO-8601 instant with a UTC offset at which the withdrawal takes
                effect; omit for now.
            note: Curator note stored on the withdrawal record and shown in status_detail;
                required for a back-dated withdrawal.

        Returns:
            {version, scheduled, affected_locator_refs, deposit_locatable}: the version with its
            current status and withdrawal record, whether the withdrawal is pending, every
            locator reference bound to the version, and whether the deposit stays locatable.
        """
        deposit, version, failure = self._locator_precondition(deposit_ref, version_number)
        if failure is not None:
            return failure
        if reason_code not in WITHDRAWAL_REASONS:
            return _error(
                "UNKNOWN_REASON_CODE",
                "reason_code must be one of " + ", ".join(WITHDRAWAL_REASONS) + ".",
                "reason_code",
            )
        if version.withdrawal is not None and version.withdrawal.voided_at is None:
            return _error(
                "VERSION_ALREADY_WITHDRAWN",
                f"Version {version_number} of {deposit_ref} already carries a withdrawal record.",
                "version_number",
            )
        if reason_code == "CORRECTION_NOTICE_CITED":
            if not isinstance(notice_ref, str) or not notice_ref.strip():
                return _error(
                    "NOTICE_REF_REQUIRED",
                    "notice_ref is required when reason_code is CORRECTION_NOTICE_CITED.",
                    "notice_ref",
                )
        elif notice_ref is not None:
            return _error(
                "NOTICE_REF_NOT_ALLOWED",
                "notice_ref is accepted only with reason_code CORRECTION_NOTICE_CITED.",
                "notice_ref",
            )
        if note is not None and not isinstance(note, str):
            return _error("INVALID_NOTE", "note must be a string or null.", "note")
        now = _now(self.config)
        if effective_at is None:
            effective = self._now_instant()
        else:
            if not isinstance(effective_at, str):
                return _error(
                    "INVALID_EFFECTIVE_AT",
                    "effective_at must be an ISO-8601 instant string with a UTC offset.",
                    "effective_at",
                )
            try:
                parsed = _parse_instant(effective_at)
            except ValueError:
                return _error(
                    "INVALID_EFFECTIVE_AT",
                    "effective_at must be an ISO-8601 instant string with a UTC offset, e.g. "
                    "2026-07-21T09:00:00-05:00.",
                    "effective_at",
                )
            effective = _render(parsed)
        back_dated = _parse_instant(effective.utc) < now
        if back_dated and not (isinstance(note, str) and note.strip()):
            return _error(
                "NOTE_REQUIRED",
                "A back-dated withdrawal requires a note explaining why.",
                "note",
            )
        scheduled = _parse_instant(effective.utc) > now
        cleaned_note = note.strip() if isinstance(note, str) and note.strip() else None
        version.withdrawal = WithdrawalRecord(
            reason_code=reason_code,
            effective_at=effective,
            notice_ref=notice_ref.strip() if isinstance(notice_ref, str) else None,
            note=cleaned_note,
            recorded_at=self._now_instant(),
        )
        deposit.updated_at = self._now_instant()
        affected = [
            l.locator_ref
            for l in self._locators_for_version(deposit_ref, version_number)
            if l.status != "VOID"
        ]
        self._record_event(
            "VERSION_WITHDRAWN",
            deposit_ref,
            version_number=version_number,
            reason_code=reason_code,
            cited_notice_ref=notice_ref.strip() if isinstance(notice_ref, str) else None,
            note=cleaned_note,
            details={"effective_at": effective.utc, "scheduled": "true" if scheduled else "false"},
        )
        return {
            "version": self._version_json(version, now),
            "scheduled": scheduled,
            "affected_locator_refs": affected,
            "deposit_locatable": _deposit_status(deposit, self.config.versions, now) == "ACTIVE",
        }

    @tool
    def void_withdrawal(self, deposit_ref: str, version_number: int, reason: str) -> dict:
        """Retires a mistaken withdrawal so the version and its locators become citable again.

        The withdrawal record gains voided_at and void_reason while the original withdrawal event
        stays in the trail. A scheduled future withdrawal may be voided before it takes effect.
        Locators that were already replaced by relocation stay UNRESOLVED with
        REPLACED_BY_RELOCATION; the rest return to RESOLVING.

        Args:
            deposit_ref: Deposit holding the version whose withdrawal is mistaken.
            version_number: The withdrawn or pending-withdrawal version to restore.
            reason: Why the withdrawal was mistaken; recorded on the WITHDRAWAL_VOIDED event.

        Returns:
            {deposit_ref, version_number, status, withdrawal, restored_locator_refs,
            deposit_status}: the version's restored status, the voided withdrawal record, the
            locator references that resumed resolving, and the deposit's resulting status.
        """
        deposit, version, failure = self._locator_precondition(deposit_ref, version_number)
        if failure is not None:
            return failure
        if not isinstance(reason, str) or not reason.strip():
            return _error("REASON_REQUIRED", "reason must be a non-empty string.", "reason")
        withdrawal = version.withdrawal
        if withdrawal is None:
            return _error(
                "NO_WITHDRAWAL",
                f"Version {version_number} of {deposit_ref} carries no withdrawal record.",
                "version_number",
            )
        if withdrawal.voided_at is not None:
            return _error(
                "WITHDRAWAL_ALREADY_VOIDED",
                f"The withdrawal of version {version_number} is already voided.",
                "version_number",
            )
        withdrawal.voided_at = self._now_instant()
        withdrawal.void_reason = reason.strip()
        if version.status == "WITHDRAWN":
            higher = [
                v.version_number
                for v in self._deposit_versions(deposit_ref)
                if v.version_number > version.version_number
            ]
            version.status = "SUPERSEDED" if higher else "ACTIVE"
        deposit.updated_at = self._now_instant()
        now = _now(self.config)
        restored: List[str] = []
        for locator in self._locators_for_version(deposit_ref, version_number):
            effective = self._locator_effective(locator, now)
            if effective["status"] == "RESOLVING":
                restored.append(locator.locator_ref)
        self._record_event(
            "WITHDRAWAL_VOIDED",
            deposit_ref,
            version_number=version_number,
            note=reason.strip(),
            details={"restored_status": version.status},
        )
        return {
            "deposit_ref": deposit_ref,
            "version_number": version_number,
            "status": _effective_status(version, now),
            "withdrawal": self._withdrawal_json(withdrawal),
            "restored_locator_refs": restored,
            "deposit_status": _deposit_status(deposit, self.config.versions, now),
        }

    @tool
    def verify_version_checksum(self, deposit_ref: str, version_number: int) -> dict:
        """Recomputes the held file's SHA-256 and compares it with the recorded value.

        The held-bytes digest is captured when the bytes were deposited and is never rewritten by
        a metadata correction, so this compares two independent facts. A match sets
        verification_status VERIFIED; a mismatch sets FAILED and flags the version for withdrawal
        or replacement without ever rewriting the recorded checksum or voiding an existing
        locator. From then on preview_locator, issue_locator and relocate_locator refuse that
        version until its checksum is corrected to the observed digest and re-verified, or the
        version is withdrawn and a replacement recorded. A withdrawn version cannot be verified.

        Args:
            deposit_ref: Deposit holding the version to verify.
            version_number: Version whose held bytes are re-digested.

        Returns:
            {deposit_ref, version_number, match, observed_checksum, recorded_checksum,
            verification_status, verified_at} plus a note on a mismatch telling the curator to
            withdraw or replace the version before issuing new locators.
        """
        deposit, version, failure = self._locator_precondition(deposit_ref, version_number)
        if failure is not None:
            return failure
        now = _now(self.config)
        if _effective_status(version, now) == "WITHDRAWN":
            return _error(
                "VERSION_WITHDRAWN",
                f"Version {version_number} is withdrawn and cannot be verified.",
                "version_number",
            )
        # observed is the digest of the bytes actually held, captured when they were deposited
        # and never rewritten by a metadata correction; recorded is the key the curator entered.
        observed = (
            version.stored_digest.model_copy()
            if version.stored_digest is not None
            else version.checksum.model_copy()
        )
        match = observed.value == version.checksum.value
        version.observed_checksum = observed.model_copy()
        version.verification_status = "VERIFIED" if match else "FAILED"
        version.last_verified_at = self._now_instant()
        self._record_event(
            "CHECKSUM_VERIFIED",
            deposit_ref,
            version_number=version_number,
            note=None if match else "Observed digest differs from the recorded checksum.",
            details={
                "observed_checksum": observed.value,
                "recorded_checksum": version.checksum.value,
                "match": "true" if match else "false",
            },
        )
        body = {
            "deposit_ref": deposit_ref,
            "version_number": version_number,
            "match": match,
            "observed_checksum": _checksum_json(observed),
            "recorded_checksum": _checksum_json(version.checksum),
            "verification_status": version.verification_status,
            "verified_at": _instant_json(version.last_verified_at),
        }
        if not match:
            body["note"] = (
                "Recorded checksum unchanged; withdraw this version or record a corrected "
                "replacement before issuing new locators."
            )
        return body

    @tool
    def correct_version_metadata(
        self,
        deposit_ref: str,
        version_number: int,
        reason: str,
        checksum_value: Optional[str] = None,
        page_count: Optional[int] = None,
        bundle_files: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Repairs a mis-keyed checksum, page count or bundle line count on a version.

        Bytes, media type and the digest of the held bytes can never change here: the corrected
        checksum is only a recorded key, so the version reads UNVERIFIED until
        verify_version_checksum confirms it against the held-bytes digest (a key that still
        differs reads FAILED and blocks new locators). A corrected checksum makes every locator on
        the version read UNRESOLVED with CHECKSUM_CORRECTED and needs_revalidation, because the
        checksum it cites is no longer the version's; a structural correction that shrinks a bound
        past an issued target invalidates that locator as STRUCTURE_CORRECTED, while one that
        leaves the target inside the corrected bounds merely names it for re-checking.

        Args:
            deposit_ref: Deposit holding the version to correct.
            version_number: Version whose recorded metadata is wrong.
            reason: Why the correction is needed, e.g. "checksum mistyped at deposit".
            checksum_value: Corrected SHA-256 digest as 64 lowercase hex characters.
            page_count: Corrected physical page count, at least 1.
            bundle_files: For LATEX_SOURCE_BUNDLE: replacement entries {path, media_type,
                line_count, byte_size}; every path must match the existing bundle.

        Returns:
            {deposit_ref, version_number, changes, invalidated_locator_refs,
            revalidation_required_locator_refs, verification_status, corrected_at}: the
            before/after pairs and the locator references the curator must re-locate or re-check.
        """
        deposit, version, failure = self._locator_precondition(deposit_ref, version_number)
        if failure is not None:
            return failure
        if not isinstance(reason, str) or not reason.strip():
            return _error("REASON_REQUIRED", "reason must be a non-empty string.", "reason")
        if checksum_value is None and page_count is None and bundle_files is None:
            return _error(
                "NOTHING_TO_CORRECT",
                "Supply checksum_value, page_count or bundle_files.",
                "checksum_value",
            )
        changes: List[dict] = []
        cleaned_checksum: Optional[str] = None
        if checksum_value is not None:
            if not isinstance(checksum_value, str) or not CHECKSUM_RE.match(
                checksum_value.strip()
            ):
                return _error(
                    "CHECKSUM_MALFORMED",
                    "checksum_value must be 64 lowercase hexadecimal characters (SHA-256).",
                    "checksum_value",
                )
            cleaned = checksum_value.strip()
            cleaned_checksum = cleaned
            if cleaned != version.checksum.value:
                changes.append(
                    {
                        "field": "checksum",
                        "before": version.checksum.value,
                        "after": cleaned,
                    }
                )
        if page_count is not None:
            if not isinstance(page_count, int) or isinstance(page_count, bool) or page_count < 1:
                return _error(
                    "INVALID_PAGE_COUNT", "page_count must be an integer of at least 1.",
                    "page_count",
                )
            if version.page_count != page_count:
                changes.append(
                    {
                        "field": "page_count",
                        "before": "null" if version.page_count is None else str(version.page_count),
                        "after": str(page_count),
                    }
                )
        new_files: Optional[List[BundleFile]] = None
        if bundle_files is not None:
            if not isinstance(bundle_files, list) or not bundle_files:
                return _error(
                    "INVALID_BUNDLE_FILES",
                    "bundle_files must be a non-empty list of {path, media_type, line_count, "
                    "byte_size} objects.",
                    "bundle_files",
                )
            existing = {f.path: f for f in version.bundle_files}
            rebuilt: List[BundleFile] = []
            for index, item in enumerate(bundle_files):
                if not isinstance(item, dict):
                    return _error(
                        "INVALID_BUNDLE_FILES",
                        f"bundle_files[{index}] must be an object.",
                        "bundle_files",
                    )
                path = item.get("path")
                line_count = item.get("line_count")
                if not isinstance(path, str) or path.strip() not in existing:
                    return _error(
                        "TARGET_NOT_IN_VERSION",
                        f"bundle_files[{index}].path names no file in version {version_number}; "
                        f"accepted values are {sorted(existing)}.",
                        "bundle_files",
                    )
                if (
                    not isinstance(line_count, int)
                    or isinstance(line_count, bool)
                    or line_count < 1
                ):
                    return _error(
                        "INVALID_BUNDLE_FILES",
                        f"bundle_files[{index}].line_count must be an integer of at least 1.",
                        "bundle_files",
                    )
                base = existing[path.strip()]
                media = item.get("media_type")
                size = item.get("byte_size")
                rebuilt.append(
                    BundleFile(
                        path=base.path,
                        media_type=media.strip()
                        if isinstance(media, str) and media.strip()
                        else base.media_type,
                        line_count=line_count,
                        byte_size=size
                        if isinstance(size, int) and not isinstance(size, bool) and size > 0
                        else base.byte_size,
                    )
                )
                if line_count != base.line_count:
                    changes.append(
                        {
                            "field": f"bundle_files[{base.path}].line_count",
                            "before": str(base.line_count),
                            "after": str(line_count),
                        }
                    )
            if len(rebuilt) != len(existing):
                return _error(
                    "INVALID_BUNDLE_FILES",
                    "bundle_files must describe every existing bundle file; paths cannot be "
                    "added or removed by a metadata correction.",
                    "bundle_files",
                )
            new_files = rebuilt
        if not changes:
            return _error(
                "NOTHING_TO_CORRECT",
                "The supplied values already match the recorded metadata.",
                "checksum_value",
            )
        checksum_changed = any(c["field"] == "checksum" for c in changes)
        if checksum_changed:
            # Only the recorded key changes: the held bytes and their digest are untouched, so
            # the version stays UNVERIFIED until verify_version_checksum compares the corrected
            # key against that digest.
            version.checksum = Checksum(value=cleaned_checksum)
            version.verification_status = "UNVERIFIED"
        if page_count is not None:
            version.page_count = page_count
        if new_files is not None:
            version.bundle_files = new_files
            version.bundle_file_count = len(new_files)
        for change in changes:
            version.metadata_corrections.append(
                f"{change['field']}: {change['before']} -> {change['after']} ({reason.strip()})"
            )
        deposit.updated_at = self._now_instant()
        now = _now(self.config)
        invalidated: List[str] = []
        revalidation: List[str] = []
        for locator in self._locators_for_version(deposit_ref, version_number):
            effective = self._locator_effective(locator, now)
            if effective["status_reason"] == "CHECKSUM_CORRECTED":
                invalidated.append(locator.locator_ref)
            elif effective["status_reason"] == "STRUCTURE_CORRECTED":
                invalidated.append(locator.locator_ref)
            elif locator.status != "VOID" and effective["status"] == "RESOLVING":
                revalidation.append(locator.locator_ref)
        self._record_event(
            "VERSION_METADATA_CORRECTED",
            deposit_ref,
            version_number=version_number,
            note=reason.strip(),
            details={f"change_{i + 1}": f"{c['field']}: {c['before']} -> {c['after']}"
                     for i, c in enumerate(changes)},
        )
        return {
            "deposit_ref": deposit_ref,
            "version_number": version_number,
            "changes": changes,
            "invalidated_locator_refs": invalidated,
            "revalidation_required_locator_refs": revalidation,
            "verification_status": version.verification_status,
            "corrected_at": _instant_json(self._now_instant()),
        }

    @tool
    def list_version_events(
        self,
        deposit_ref: Optional[str] = None,
        version_number: Optional[int] = None,
        locator_ref: Optional[str] = None,
        event_type: Optional[
            Literal[
                "DEPOSIT_REGISTERED",
                "IDENTIFIER_RECORDED",
                "VERSION_RECORDED",
                "VERSION_METADATA_CORRECTED",
                "VERSION_WITHDRAWN",
                "WITHDRAWAL_VOIDED",
                "LOCATOR_ISSUED",
                "LOCATOR_VOIDED",
                "LOCATOR_RELOCATED",
                "CHECKSUM_VERIFIED",
            ]
        ] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Reads the append-only curator trail for a deposit, version or locator.

        Events are never edited or deleted, so a voided withdrawal shows both its
        VERSION_WITHDRAWN and its WITHDRAWAL_VOIDED rows. Filters combine with AND and at least
        one filter is required, because the trail is only meaningful in the context of one
        deposit, version or locator.

        Args:
            deposit_ref: Restrict to events for this deposit.
            version_number: Restrict to events for this version; requires deposit_ref.
            locator_ref: Restrict to events for this locator.
            event_type: DEPOSIT_REGISTERED, IDENTIFIER_RECORDED, VERSION_RECORDED,
                VERSION_METADATA_CORRECTED, VERSION_WITHDRAWN, WITHDRAWAL_VOIDED,
                LOCATOR_ISSUED, LOCATOR_VOIDED, LOCATOR_RELOCATED or CHECKSUM_VERIFIED.
            limit: Page size, 1-100.
            offset: Number of matching events to skip.

        Returns:
            {items, total, limit, offset}: rows ordered by instant then event_id, each with
            event_type, deposit_ref, version_number, locator_ref, at, actor, reason_code,
            cited_notice_ref, note and details.
        """
        if deposit_ref is None and version_number is None and locator_ref is None and event_type is None:
            return _error(
                "FILTER_REQUIRED",
                "Supply at least one of deposit_ref, version_number, locator_ref or event_type.",
                "deposit_ref",
            )
        if deposit_ref is not None and self._get_deposit(deposit_ref) is None:
            return _error(
                "DEPOSIT_NOT_FOUND",
                f"No deposit with reference {deposit_ref!r}.",
                "deposit_ref",
            )
        if locator_ref is not None and locator_ref not in self.config.locators:
            return _error(
                "LOCATOR_NOT_FOUND",
                f"No locator with reference {locator_ref!r}.",
                "locator_ref",
            )
        if version_number is not None:
            if deposit_ref is None:
                return _error(
                    "DEPOSIT_REF_REQUIRED",
                    "version_number requires deposit_ref.",
                    "version_number",
                )
            if not isinstance(version_number, int) or isinstance(version_number, bool):
                return _error(
                    "VERSION_NOT_FOUND", "version_number must be an integer.", "version_number"
                )
        if event_type is not None and event_type not in EVENT_TYPES:
            return _error(
                "UNKNOWN_EVENT_TYPE",
                "event_type must be one of " + ", ".join(EVENT_TYPES) + ".",
                "event_type",
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return _error("INVALID_LIMIT", "limit must be an integer from 1 to 100.", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _error("INVALID_OFFSET", "offset must be an integer of at least 0.", "offset")
        rows: List[dict] = []
        for event in self.config.events.values():
            if deposit_ref is not None and event.deposit_ref != deposit_ref:
                continue
            if version_number is not None and event.version_number != version_number:
                continue
            if locator_ref is not None and event.locator_ref != locator_ref:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            rows.append(
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "deposit_ref": event.deposit_ref,
                    "version_number": event.version_number,
                    "locator_ref": event.locator_ref,
                    "at": _instant_json(event.at),
                    "actor": event.actor,
                    "reason_code": event.reason_code,
                    "cited_notice_ref": event.cited_notice_ref,
                    "note": event.note,
                    "details": dict(event.details),
                }
            )
        rows.sort(key=lambda row: (row["at"]["utc"], row["event_id"]))
        return {
            "items": rows[offset: offset + limit],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #

def _fixture_config() -> dict:
    """Opening holdings current through 2026-07-17, before any case work."""
    opening = Instant(local="2026-07-17T09:00:00-05:00", utc="2026-07-17T14:00:00Z")
    earlier = Instant(local="2026-06-11T10:20:00-05:00", utc="2026-06-11T15:20:00Z")
    older = Instant(local="2026-03-02T10:00:00-06:00", utc="2026-03-02T16:00:00Z")

    deposits: Dict[str, Deposit] = {}
    identifiers: Dict[str, LinkedIdentifier] = {}
    versions: Dict[str, FileVersion] = {}
    events: Dict[str, VersionEvent] = {}

    deposits["dep_000001"] = Deposit(
        deposit_ref="dep_000001",
        title="Hydrologic residence time in small Cascade streams",
        object_kind="PUBLISHED_ARTICLE_PDF",
        head_version=2,
        version_count=2,
        accession="ACC-2019-0442",
        created_at=older,
        updated_at=earlier,
    )
    versions[_version_key("dep_000001", 1)] = FileVersion(
        deposit_ref="dep_000001",
        version_number=1,
        file_name="article.pdf",
        media_type="application/pdf",
        byte_size=4211002,
        checksum=Checksum(
            value="9f2c1b7e4a6d0c83f5b2e9a17c4d6083b5e2f9a1c7d4068b3e5f2a9c1d7b4068"
        ),
        stored_digest=Checksum(
            value="9f2c1b7e4a6d0c83f5b2e9a17c4d6083b5e2f9a1c7d4068b3e5f2a9c1d7b4068"
        ),
        status="SUPERSEDED",
        deposited_at=older,
        depositor="repository curator",
        supersedes=None,
        superseded_by=2,
        page_count=264,
        verification_status="VERIFIED",
        last_verified_at=older,
    )
    versions[_version_key("dep_000001", 2)] = FileVersion(
        deposit_ref="dep_000001",
        version_number=2,
        file_name="article.pdf",
        media_type="application/pdf",
        byte_size=4213377,
        checksum=Checksum(
            value="1a44c0e5b7d94f0a8c2e6d1b3f5a7902c48e6b1d0f3a5c7e9b2d4f6081a3c5e7"
        ),
        stored_digest=Checksum(
            value="1a44c0e5b7d94f0a8c2e6d1b3f5a7902c48e6b1d0f3a5c7e9b2d4f6081a3c5e7"
        ),
        status="ACTIVE",
        deposited_at=earlier,
        depositor="repository curator",
        supersedes=1,
        superseded_by=None,
        page_count=268,
        verification_status="VERIFIED",
        last_verified_at=earlier,
    )
    identifiers["idn_00001"] = LinkedIdentifier(
        identifier_id="idn_00001",
        deposit_ref="dep_000001",
        scheme="DOI",
        value="10.5555/cascade.2021.0142",
        supplying_desk="SCHOLAR_INDEX",
        status="ACTIVE",
        recorded_at=older,
    )

    deposits["dep_000002"] = Deposit(
        deposit_ref="dep_000002",
        title="Encyclopedia of Cascade Ecology, vol. 2",
        object_kind="ENCYCLOPEDIA_VOLUME",
        head_version=1,
        version_count=1,
        accession="ACC-2018-0117",
        created_at=older,
        updated_at=older,
    )
    versions[_version_key("dep_000002", 1)] = FileVersion(
        deposit_ref="dep_000002",
        version_number=1,
        file_name="vol2.pdf",
        media_type="application/pdf",
        byte_size=8821130,
        checksum=Checksum(
            value="3c7d9e1b5a2f8460c9d3e7b1a5f29046c8d1e5b9a3f74062c5d8e1b4a7f09623"
        ),
        stored_digest=Checksum(
            value="3c7d9e1b5a2f8460c9d3e7b1a5f29046c8d1e5b9a3f74062c5d8e1b4a7f09623"
        ),
        status="ACTIVE",
        deposited_at=older,
        depositor="repository curator",
        supersedes=None,
        superseded_by=None,
        page_count=940,
        section_count=5,
        sections=[
            SectionEntry(anchor_id="sec-4", heading="Residence time and channel morphology", ordinal=4),
            SectionEntry(anchor_id="sec-4.1", heading="Step-pool geometry", ordinal=5, parent_anchor="sec-4"),
            SectionEntry(
                anchor_id="sec-4.2",
                heading="Transient storage in step-pool reaches",
                ordinal=6,
                parent_anchor="sec-4",
            ),
            SectionEntry(anchor_id="sec-4.3", heading="Hyporheic exchange", ordinal=7, parent_anchor="sec-4"),
            SectionEntry(anchor_id="sec-5", heading="Field methods", ordinal=8),
        ],
        verification_status="VERIFIED",
        last_verified_at=older,
    )
    identifiers["idn_00002"] = LinkedIdentifier(
        identifier_id="idn_00002",
        deposit_ref="dep_000002",
        scheme="ISBN",
        value="978-1-5555-4402-1",
        supplying_desk="TITLE_INDEX",
        status="ACTIVE",
        recorded_at=older,
    )

    deposits["dep_000003"] = Deposit(
        deposit_ref="dep_000003",
        title="residence-time-analysis (LaTeX source bundle)",
        object_kind="LATEX_SOURCE_BUNDLE",
        head_version=1,
        version_count=1,
        accession="ACC-2021-0903",
        created_at=opening,
        updated_at=opening,
    )
    versions[_version_key("dep_000003", 1)] = FileVersion(
        deposit_ref="dep_000003",
        version_number=1,
        file_name="residence-time-analysis.zip",
        media_type="application/zip",
        byte_size=184320,
        checksum=Checksum(
            value="b73d1c9e4a2f60c85d1b3e7f90a24c6d8e1f3b5a7c9d0e2f4a6b8c1d3e5f7091"
        ),
        stored_digest=Checksum(
            value="b73d1c9e4a2f60c85d1b3e7f90a24c6d8e1f3b5a7c9d0e2f4a6b8c1d3e5f7091"
        ),
        status="ACTIVE",
        deposited_at=opening,
        depositor="repository curator",
        supersedes=None,
        superseded_by=None,
        page_count=None,
        section_count=0,
        bundle_file_count=3,
        bundle_files=[
            BundleFile(path="main.tex", media_type="text/x-tex", line_count=412, byte_size=24112),
            BundleFile(path="refs.bib", media_type="text/x-bibtex", line_count=88, byte_size=4180),
            BundleFile(
                path="sections/methods.tex",
                media_type="text/x-tex",
                line_count=196,
                byte_size=9134,
            ),
        ],
        verification_status="VERIFIED",
        last_verified_at=opening,
    )

    deposits["dep_000004"] = Deposit(
        deposit_ref="dep_000004",
        title="Turbulence at confluences: a field atlas (1998 printing)",
        object_kind="PUBLISHED_ARTICLE_PDF",
        head_version=1,
        version_count=1,
        accession="ACC-1998-0051",
        created_at=older,
        updated_at=older,
    )
    versions[_version_key("dep_000004", 1)] = FileVersion(
        deposit_ref="dep_000004",
        version_number=1,
        file_name="atlas1998.pdf",
        media_type="application/pdf",
        byte_size=2210055,
        checksum=Checksum(
            value="0b19fe2c8d47a5631e9f0c2b8d47a5631e9f0c2b8d47a5631e9f0c2b8d47a563"
        ),
        stored_digest=Checksum(
            value="0b19fe2c8d47a5631e9f0c2b8d47a5631e9f0c2b8d47a5631e9f0c2b8d47a563"
        ),
        status="ACTIVE",
        deposited_at=older,
        depositor="repository curator",
        supersedes=None,
        superseded_by=None,
        page_count=201,
        verification_status="VERIFIED",
        last_verified_at=older,
        withdrawal=WithdrawalRecord(
            reason_code="RIGHTS_RESTRICTION",
            effective_at=Instant(
                local="2026-07-15T09:00:00-05:00", utc="2026-07-15T14:00:00Z"
            ),
            notice_ref=None,
            note="Publisher withdrew distribution rights on 2026-07-15.",
            recorded_at=Instant(
                local="2026-07-15T09:05:00-05:00", utc="2026-07-15T14:05:00Z"
            ),
        ),
    )
    identifiers["idn_00003"] = LinkedIdentifier(
        identifier_id="idn_00003",
        deposit_ref="dep_000004",
        scheme="STUDY_REGISTRATION",
        value="ISRCTN-2019-CASCADE-0042",
        supplying_desk="STUDY_REGISTRY",
        status="ACTIVE",
        recorded_at=older,
    )

    deposits["dep_000005"] = Deposit(
        deposit_ref="dep_000005",
        title="Shoreline Labor and the Great Lakes Timber Trade, 1880-1915",
        object_kind="PUBLISHED_ARTICLE_PDF",
        head_version=1,
        version_count=1,
        accession="ACC-2026-0211",
        created_at=earlier,
        updated_at=earlier,
    )
    versions[_version_key("dep_000005", 1)] = FileVersion(
        deposit_ref="dep_000005",
        version_number=1,
        file_name="shoreline-labor-2026.pdf",
        media_type="application/pdf",
        byte_size=1842600,
        checksum=Checksum(
            value="7d4e9a2c1b6f8035e2a4c7d91f0b3e5a8c2d4f6091b3e5a7c9d1f305b7e9a1c3"
        ),
        stored_digest=Checksum(
            value="7d4e9a2c1b6f8035e2a4c7d91f0b3e5a8c2d4f6091b3e5a7c9d1f305b7e9a1c3"
        ),
        status="ACTIVE",
        deposited_at=earlier,
        depositor="repository curator",
        supersedes=None,
        superseded_by=None,
        page_count=238,
        verification_status="VERIFIED",
        last_verified_at=earlier,
    )
    identifiers["idn_00004"] = LinkedIdentifier(
        identifier_id="idn_00004",
        deposit_ref="dep_000005",
        scheme="DOI",
        value="10.1234/example.2026.0211",
        supplying_desk="SCHOLAR_INDEX",
        status="ACTIVE",
        recorded_at=earlier,
    )

    events["evt_000001"] = VersionEvent(
        event_id="evt_000001",
        event_type="VERSION_RECORDED",
        deposit_ref="dep_000001",
        version_number=2,
        at=earlier,
        actor="repository curator",
        note="Corrected replacement file recorded.",
    )
    events["evt_000002"] = VersionEvent(
        event_id="evt_000002",
        event_type="VERSION_WITHDRAWN",
        deposit_ref="dep_000004",
        version_number=1,
        at=Instant(local="2026-07-15T09:05:00-05:00", utc="2026-07-15T14:05:00Z"),
        actor="repository curator",
        reason_code="RIGHTS_RESTRICTION",
        note="Publisher withdrew distribution rights on 2026-07-15.",
    )

    return {
        "current_time": "2026-07-20T15:00:00+00:00",
        "curator_actor": "repository curator",
        "deposit_seq": 5,
        "identifier_seq": 4,
        "locator_seq": 0,
        "event_seq": 2,
        "deposits": deposits,
        "identifiers": identifiers,
        "versions": versions,
        "locators": {},
        "events": events,
    }


AUTHORING_POLICY = {
    "seed": [
        "/deposits",
        "/identifiers",
        "/versions",
        "/events",
        "/curator_actor",
    ],
    "advance": [
        "/deposits",
        "/versions",
    ],
    "protected": [
        "/current_time",
        "/deposit_seq",
        "/identifier_seq",
        "/locator_seq",
        "/event_seq",
        "/deposits/*/deposit_ref",
        "/versions/*/deposit_ref",
        "/versions/*/version_number",
        "/locators/*/locator_ref",
        "/events/*/event_id",
    ],
    "collections": {
        "/deposits": {"key": "deposit_ref", "counter": "/deposit_seq"},
        "/identifiers": {"key": "identifier_id", "counter": "/identifier_seq"},
        "/locators": {"key": "locator_ref", "counter": "/locator_seq"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants Seed and Advance must not break."""
    deposits = after.get("deposits") or {}
    identifiers = after.get("identifiers") or {}
    versions = after.get("versions") or {}
    locators = after.get("locators") or {}
    events = after.get("events") or {}

    for ref, deposit in deposits.items():
        if deposit.get("deposit_ref") != ref:
            raise ValueError(
                f"deposit {ref}: field deposit_ref must equal its key, got "
                f"{deposit.get('deposit_ref')!r}."
            )

    for ident_id, ident in identifiers.items():
        if ident.get("identifier_id") != ident_id:
            raise ValueError(
                f"identifier {ident_id}: field identifier_id must equal its key, got "
                f"{ident.get('identifier_id')!r}."
            )
        if ident.get("deposit_ref") not in deposits:
            raise ValueError(
                f"identifier {ident_id}: field deposit_ref {ident.get('deposit_ref')!r} names no "
                f"deposit; accepted values are {sorted(deposits)}."
            )
        scheme = ident.get("scheme")
        if scheme not in ("DOI", "ISBN", "STUDY_REGISTRATION"):
            raise ValueError(
                f"identifier {ident_id}: field scheme {scheme!r} must be DOI, ISBN or "
                "STUDY_REGISTRATION."
            )

    for key, version in versions.items():
        deposit_ref = version.get("deposit_ref")
        if deposit_ref not in deposits:
            raise ValueError(
                f"version {key}: field deposit_ref {deposit_ref!r} names no deposit; accepted "
                f"values are {sorted(deposits)}."
            )
        number = version.get("version_number")
        if key != f"{deposit_ref}:{number}":
            raise ValueError(
                f"version {key}: key must be '<deposit_ref>:<version_number>', got "
                f"{deposit_ref!r}:{number!r}."
            )
        checksum = (version.get("checksum") or {}).get("value") or ""
        if not CHECKSUM_RE.match(checksum):
            raise ValueError(
                f"version {key}: field checksum.value must be 64 lowercase hex characters."
            )
        held = (version.get("stored_digest") or {}).get("value") or ""
        if not CHECKSUM_RE.match(held):
            raise ValueError(
                f"version {key}: field stored_digest.value must be 64 lowercase hex characters "
                "(the digest of the bytes actually held); supply it for any new version row."
            )
        prior = (before.get("versions") or {}).get(key)
        if prior is not None:
            prior_held = (prior.get("stored_digest") or {}).get("value")
            if prior_held is not None and prior_held != held:
                raise ValueError(
                    f"version {key}: field stored_digest is the digest of the held bytes and "
                    f"cannot change, got {held!r}; accepted value is {prior_held!r}. Correct "
                    "checksum.value instead and re-verify."
                )
            prior_checksum = (prior.get("checksum") or {}).get("value")
            prior_bytes = prior.get("byte_size")
            if prior_checksum is not None and prior_checksum != checksum:
                if prior.get("verification_status") != "UNVERIFIED":
                    raise ValueError(
                        f"version {key}: field checksum.value may only change through "
                        "correct_version_metadata, which leaves verification_status UNVERIFIED."
                    )
            if prior_bytes is not None and prior_bytes != version.get("byte_size"):
                raise ValueError(
                    f"version {key}: field byte_size is immutable, got "
                    f"{version.get('byte_size')!r}; accepted value is {prior_bytes!r}."
                )

    for ref, locator in locators.items():
        if locator.get("locator_ref") != ref:
            raise ValueError(
                f"locator {ref}: field locator_ref must equal its key, got "
                f"{locator.get('locator_ref')!r}."
            )
        key = f"{locator.get('deposit_ref')}:{locator.get('version_number')}"
        if key not in versions:
            raise ValueError(
                f"locator {ref}: bound version {key} does not exist; accepted values are "
                f"{sorted(versions)}."
            )

    for event_id, event in events.items():
        if event.get("event_id") != event_id:
            raise ValueError(
                f"event {event_id}: field event_id must equal its key, got "
                f"{event.get('event_id')!r}."
            )
        if event.get("deposit_ref") not in deposits:
            raise ValueError(
                f"event {event_id}: field deposit_ref {event.get('deposit_ref')!r} names no "
                f"deposit; accepted values are {sorted(deposits)}."
            )

    if mode == "advance":
        for ref, locator in locators.items():
            if ref not in (before.get("locators") or {}):
                raise ValueError(
                    f"locator {ref}: Advance may not mint citable locators; issue_locator is the "
                    "only writer."
                )


DATABASE_SCHEMA = [
    Instant,
    Checksum,
    SectionEntry,
    BundleFile,
    WithdrawalRecord,
    LinkedIdentifier,
    FileVersion,
    Locator,
    VersionEvent,
    Deposit,
    MainModel,
]

TOOL_CLASS = FullTextShelf
