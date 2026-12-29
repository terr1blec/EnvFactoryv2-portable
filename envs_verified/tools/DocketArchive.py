"""PublicDocketHub - DocketArchive member environment.

Town of Windrow records archive for board hearing notices: the custodian resolves a
docket's revision chain to the revision in force on a stated date, reads its immutable
notice text and parcel link set, classifies preserved mirrors, and pins one revision as
the snapshot downstream service certification accepts.
"""

from __future__ import annotations

import re
import hashlib
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

def _archive_pin(docket, revision, posted, subject, business_date):
    """Portable revision fingerprint. Each as-of date has its own stable pin."""
    data = "|".join((docket, revision, posted, subject, business_date)).encode("utf-8")
    check = int.from_bytes(hashlib.sha256(data).digest()[:8], "big")
    return f"PIN-{business_date[:4]}-{business_date[5:7]}{business_date[8:]}{check:020d}"


DEFAULT_TIME_ZONE = "America/New_York"
CUSTODIAN_NAME = "Theo Brandt"

NoticeType = Literal["PH-ORIGINAL", "PH-CONTINUANCE", "PH-WITHDRAWAL"]
PostingStatus = Literal["CURRENT", "SUPERSEDED", "CLOSED"]
BoardCode = Literal["ZBA", "PB", "HC"]
DocketState = Literal["OPEN", "CLOSED"]
MirrorSource = Literal["WEB-SNAPSHOT", "RECORDS-CENTER-TRANSFER", "BOARD-PACKET-COPY"]
LinkRelation = Literal["SUBJECT", "ABUTTER", "RELATED-PRIOR-DOCKET"]
BoardActionCode = Literal["CONTINUED", "WITHDRAWN"]

DOCKET_NUMBER_RE = re.compile(r"^(?:ZBA|PB|HC)-\d{4}-\d{4}$")
REVISION_REF_RE = re.compile(r"^REV-(?:ZBA|PB|HC)-\d{4}-\d{4}-\d+$")
MIRROR_REF_RE = re.compile(r"^MIR-(?:WEB|RCT|BPC)-(?:ZBA|PB|HC)-\d{4}-\d{4}-\d+$")
PIN_REF_RE = re.compile(r"^PIN-\d{4}-\d{4,}$")


def _parse_instant(value: str) -> datetime:
    """Parse a stored UTC instant; naive values are treated as UTC."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_business_date(value: str) -> Optional[date]:
    """Parse a strict YYYY-MM-DD Windrow business date, or return None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _is_instant(value: str) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        _parse_instant(value)
    except ValueError:
        return False
    return True


class Docket(BaseModel):
    docket_number: str = Field(description="Shared business identity in BOARD-YYYY-NNNN form, e.g. ZBA-2026-0031.")
    board_code: BoardCode = Field(description="Posting body code: ZBA, PB or HC.")
    case_kind: str = Field(description="Ordinary case text such as VARIANCE, SIGN-VARIANCE or SPECIAL-PERMIT.")
    site_address: str = Field(description="Site address as filed, e.g. 1184 Orchard Lane.")
    opened_on: str = Field(description="Windrow business date the case was opened.")
    docket_state: DocketState = Field(description="OPEN or CLOSED; a CLOSED docket has no revision in force.")


class BoardAction(BaseModel):
    session_date: str = Field(description="Windrow business date of the board session.")
    action: BoardActionCode = Field(description="CONTINUED or WITHDRAWN.")
    resulting_hearing_date: Optional[str] = Field(default=None, description="Hearing date resulting from the action, if any.")


class NoticeRevision(BaseModel):
    revision_ref: str = Field(description="Opaque archive-local identifier REV-<docket>-<revision_no>.")
    docket_number: str = Field(description="The docket this revision belongs to.")
    revision_no: int = Field(ge=1, description="Monotonic 1-based revision number within the docket.")
    notice_type: NoticeType = Field(description="PH-ORIGINAL, PH-CONTINUANCE or PH-WITHDRAWAL.")
    posted_on: str = Field(description="Windrow business date the notice was posted.")
    posted_at: str = Field(description="UTC instant of posting.")
    effective_from: str = Field(description="UTC instant the posted text became the operative notice for the docket.")
    posting_status: PostingStatus = Field(description="CURRENT, SUPERSEDED or CLOSED.")
    supersedes_revision_ref: Optional[str] = Field(default=None, description="Revision retired by this one, or null.")
    superseded_by_revision_ref: Optional[str] = Field(default=None, description="Revision that retired this one, or null.")
    hearing_date: Optional[str] = Field(default=None, description="Local hearing date announced; null only for a withdrawal.")
    board_action: Optional[BoardAction] = Field(default=None, description="Board session that produced this revision, or null.")
    applicant_of_record: str = Field(description="Applicant name exactly as printed on the posted notice.")
    applicant_mailing_address_as_printed: str = Field(description="Applicant mailing address exactly as printed on the notice text.")
    site_address: str = Field(description="Site address as stated in the posted revision text.")


class ParcelRef(BaseModel):
    parcel_key: str = Field(description="Assessor map-lot-suffix parcel key, travelling verbatim to the ownership register.")
    site_address: str = Field(description="Street address associated with the parcel in the posted notice.")


class RelatedDocket(BaseModel):
    docket_number: str = Field(description="Older docket recorded in the link set.")
    relation: LinkRelation = Field(description="SUBJECT, ABUTTER or RELATED-PRIOR-DOCKET.")
    parcel_key_as_recorded: str = Field(description="Parcel key as it stood on the older docket; never remapped.")
    note: str = Field(description="Free-text note about the recorded link.")


class LinkSet(BaseModel):
    revision_ref: str = Field(description="The revision this frozen link set belongs to.")
    subject: ParcelRef = Field(description="Parcel the notice concerns.")
    abutters: List[ParcelRef] = Field(default_factory=list, description="Abutting parcels noticed for this case.")
    related_dockets: List[RelatedDocket] = Field(default_factory=list, description="Older dockets recorded with their key as recorded.")


class PreservedMirror(BaseModel):
    mirror_ref: str = Field(description="Opaque identifier in a namespace distinct from revision refs.")
    mirror_source: MirrorSource = Field(description="WEB-SNAPSHOT, RECORDS-CENTER-TRANSFER or BOARD-PACKET-COPY.")
    mirrored_at: str = Field(description="UTC instant the snapshot was taken.")
    mirrored_revision_ref: str = Field(description="The revision that was copied into this mirror.")
    frozen_docket_number: str = Field(description="Docket number printed in the frozen text.")
    frozen_notice_type: NoticeType = Field(description="Notice type as frozen.")
    frozen_posted_on: str = Field(description="Posting business date the frozen text shows.")
    frozen_effective_from: str = Field(description="UTC effective instant the frozen text shows.")
    frozen_hearing_date: Optional[str] = Field(default=None, description="Hearing date the frozen text shows, possibly replaced since.")
    frozen_link_set: LinkSet = Field(description="Link set as frozen, readable only through this mirror.")


class AuthoritySnapshot(BaseModel):
    revision_no: int = Field(ge=1, description="Revision number at pin time.")
    notice_type: NoticeType = Field(description="Notice type at pin time.")
    posted_on: str = Field(description="Posting business date at pin time.")
    effective_from: str = Field(description="UTC effective instant at pin time.")
    hearing_date: Optional[str] = Field(default=None, description="Hearing date at pin time, null for a withdrawal.")
    posting_status: PostingStatus = Field(description="Posting status as evaluated at the as-of date.")


class RevisionPin(BaseModel):
    pin_ref: str = Field(description="Opaque pin identity PIN-<year>-<digits>.")
    revision_ref: str = Field(description="The pinned revision; never a mirror ref.")
    docket_number: str = Field(description="Docket verified to own the pinned revision at pin time.")
    as_of_date: str = Field(description="Windrow business date the in-force status was evaluated for.")
    pinned_at: str = Field(description="UTC instant the pin was created.")
    pinned_by: str = Field(description="Operating archive custodian.")
    authority_snapshot: AuthoritySnapshot = Field(description="Frozen authority facts as evaluated at the as-of date.")
    link_set: LinkSet = Field(description="Verbatim copy of the pinned revision's link set.")


def _links_0031(revision_ref: str) -> LinkSet:
    return LinkSet(
        revision_ref=revision_ref,
        subject=ParcelRef(parcel_key="07-114-08", site_address="1184 Orchard Lane"),
        abutters=[ParcelRef(parcel_key="07-114-12", site_address="1176 Orchard Lane")],
        related_dockets=[
            RelatedDocket(
                docket_number="ZBA-2024-0018",
                relation="RELATED-PRIOR-DOCKET",
                parcel_key_as_recorded="07-114-04",
                note="Parcel key retired after the 2024 boundary adjustment; not remapped.",
            )
        ],
    )


def _links_0040(revision_ref: str) -> LinkSet:
    return LinkSet(
        revision_ref=revision_ref,
        subject=ParcelRef(parcel_key="07-114-20", site_address="1190 Orchard Lane"),
        abutters=[ParcelRef(parcel_key="07-114-08", site_address="1184 Orchard Lane")],
        related_dockets=[],
    )


def _links_2024(revision_ref: str) -> LinkSet:
    return LinkSet(
        revision_ref=revision_ref,
        subject=ParcelRef(parcel_key="07-114-04", site_address="1184 Orchard Lane"),
        abutters=[ParcelRef(parcel_key="07-114-12", site_address="1176 Orchard Lane")],
        related_dockets=[],
    )


def _opening_dockets() -> Dict[str, Docket]:
    rows = [
        Docket(
            docket_number="ZBA-2026-0031",
            board_code="ZBA",
            case_kind="VARIANCE",
            site_address="1184 Orchard Lane",
            opened_on="2026-06-10",
            docket_state="OPEN",
        ),
        Docket(
            docket_number="ZBA-2026-0040",
            board_code="ZBA",
            case_kind="SIGN-VARIANCE",
            site_address="1190 Orchard Lane",
            opened_on="2026-06-30",
            docket_state="OPEN",
        ),
        Docket(
            docket_number="ZBA-2024-0018",
            board_code="ZBA",
            case_kind="SPECIAL-PERMIT",
            site_address="1184 Orchard Lane",
            opened_on="2024-04-22",
            docket_state="CLOSED",
        ),
    ]
    return {row.docket_number: row for row in rows}


def _opening_revisions() -> Dict[str, NoticeRevision]:
    rows = [
        NoticeRevision(
            revision_ref="REV-ZBA-2026-0031-1",
            docket_number="ZBA-2026-0031",
            revision_no=1,
            notice_type="PH-ORIGINAL",
            posted_on="2026-06-22",
            posted_at="2026-06-22T13:05:00Z",
            effective_from="2026-06-22T13:05:00Z",
            posting_status="SUPERSEDED",
            supersedes_revision_ref=None,
            superseded_by_revision_ref="REV-ZBA-2026-0031-2",
            hearing_date="2026-07-14",
            board_action=None,
            applicant_of_record="Maren T. Erdahl",
            applicant_mailing_address_as_printed="1184 Orchard Lane, Windrow, MA 01387",
            site_address="1184 Orchard Lane",
        ),
        NoticeRevision(
            revision_ref="REV-ZBA-2026-0031-2",
            docket_number="ZBA-2026-0031",
            revision_no=2,
            notice_type="PH-CONTINUANCE",
            posted_on="2026-07-16",
            posted_at="2026-07-16T14:20:00Z",
            effective_from="2026-07-16T14:20:00Z",
            posting_status="CURRENT",
            supersedes_revision_ref="REV-ZBA-2026-0031-1",
            superseded_by_revision_ref=None,
            hearing_date="2026-08-11",
            board_action=BoardAction(
                session_date="2026-07-14",
                action="CONTINUED",
                resulting_hearing_date="2026-08-11",
            ),
            applicant_of_record="Maren T. Erdahl",
            applicant_mailing_address_as_printed="1184 Orchard Lane, Windrow, MA 01387",
            site_address="1184 Orchard Lane",
        ),
        NoticeRevision(
            revision_ref="REV-ZBA-2026-0040-1",
            docket_number="ZBA-2026-0040",
            revision_no=1,
            notice_type="PH-ORIGINAL",
            posted_on="2026-07-16",
            posted_at="2026-07-16T14:35:00Z",
            effective_from="2026-07-16T14:35:00Z",
            posting_status="CURRENT",
            supersedes_revision_ref=None,
            superseded_by_revision_ref=None,
            hearing_date="2026-08-05",
            board_action=None,
            applicant_of_record="Marta Erdman",
            applicant_mailing_address_as_printed="1190 Orchard Lane, Windrow, MA 01387",
            site_address="1190 Orchard Lane",
        ),
        NoticeRevision(
            revision_ref="REV-ZBA-2024-0018-1",
            docket_number="ZBA-2024-0018",
            revision_no=1,
            notice_type="PH-ORIGINAL",
            posted_on="2024-05-13",
            posted_at="2024-05-13T13:10:00Z",
            effective_from="2024-05-13T13:10:00Z",
            posting_status="CLOSED",
            supersedes_revision_ref=None,
            superseded_by_revision_ref=None,
            hearing_date="2024-06-11",
            board_action=None,
            applicant_of_record="Maren T. Erdahl",
            applicant_mailing_address_as_printed="1184 Orchard Lane, Windrow, MA 01387",
            site_address="1184 Orchard Lane",
        ),
        NoticeRevision(
            revision_ref="REV-ZBA-2024-0018-2",
            docket_number="ZBA-2024-0018",
            revision_no=2,
            notice_type="PH-CONTINUANCE",
            posted_on="2024-07-08",
            posted_at="2024-07-08T14:05:00Z",
            effective_from="2024-07-08T14:05:00Z",
            posting_status="CLOSED",
            supersedes_revision_ref=None,
            superseded_by_revision_ref=None,
            hearing_date="2024-08-06",
            board_action=BoardAction(
                session_date="2024-06-11",
                action="CONTINUED",
                resulting_hearing_date="2024-08-06",
            ),
            applicant_of_record="Maren T. Erdahl",
            applicant_mailing_address_as_printed="1184 Orchard Lane, Windrow, MA 01387",
            site_address="1184 Orchard Lane",
        ),
    ]
    return {row.revision_ref: row for row in rows}


def _opening_link_sets() -> Dict[str, LinkSet]:
    rows = [
        _links_0031("REV-ZBA-2026-0031-1"),
        _links_0031("REV-ZBA-2026-0031-2"),
        _links_0040("REV-ZBA-2026-0040-1"),
        _links_2024("REV-ZBA-2024-0018-1"),
        _links_2024("REV-ZBA-2024-0018-2"),
    ]
    return {row.revision_ref: row for row in rows}


def _opening_mirrors() -> Dict[str, PreservedMirror]:
    rows = [
        PreservedMirror(
            mirror_ref="MIR-WEB-ZBA-2026-0031-1",
            mirror_source="WEB-SNAPSHOT",
            mirrored_at="2026-07-16T18:30:00Z",
            mirrored_revision_ref="REV-ZBA-2026-0031-1",
            frozen_docket_number="ZBA-2026-0031",
            frozen_notice_type="PH-ORIGINAL",
            frozen_posted_on="2026-06-22",
            frozen_effective_from="2026-06-22T13:05:00Z",
            frozen_hearing_date="2026-07-14",
            frozen_link_set=_links_0031("REV-ZBA-2026-0031-1"),
        ),
        PreservedMirror(
            mirror_ref="MIR-RCT-ZBA-2024-0018-2",
            mirror_source="RECORDS-CENTER-TRANSFER",
            mirrored_at="2025-01-15T15:00:00Z",
            mirrored_revision_ref="REV-ZBA-2024-0018-2",
            frozen_docket_number="ZBA-2024-0018",
            frozen_notice_type="PH-CONTINUANCE",
            frozen_posted_on="2024-07-08",
            frozen_effective_from="2024-07-08T14:05:00Z",
            frozen_hearing_date="2024-08-06",
            frozen_link_set=_links_2024("REV-ZBA-2024-0018-2"),
        ),
    ]
    return {row.mirror_ref: row for row in rows}


class DocketArchiveState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant in UTC; Monday 2026-07-20 10:00 EDT at opening.",
    )
    time_zone: str = Field(default=DEFAULT_TIME_ZONE, description="Windrow business time zone.")
    pin_seq: int = Field(default=0, ge=0, description="Last allocated revision-pin sequence number.")
    dockets: Dict[str, Docket] = Field(default_factory=_opening_dockets, description="Docket headers keyed by docket number.")
    revisions: Dict[str, NoticeRevision] = Field(default_factory=_opening_revisions, description="Immutable notice revisions keyed by revision ref.")
    link_sets: Dict[str, LinkSet] = Field(default_factory=_opening_link_sets, description="Frozen link sets keyed by revision ref.")
    mirrors: Dict[str, PreservedMirror] = Field(default_factory=_opening_mirrors, description="Preserved mirrors keyed by mirror ref.")
    pins: Dict[str, RevisionPin] = Field(default_factory=dict, description="Issued revision pins keyed by pin ref.")


class DocketArchive:
    """Town of Windrow records archive for board hearing notices."""

    def __init__(self, config: dict) -> None:
        self.config = DocketArchiveState(**config)

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _error(code: str, message: str, field: str) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _zone(self) -> ZoneInfo:
        return ZoneInfo(self.config.time_zone)

    def _business_date(self) -> date:
        return _parse_instant(self.config.current_time).astimezone(self._zone()).date()

    def _local_date(self, instant_value: str) -> date:
        return _parse_instant(instant_value).astimezone(self._zone()).date()

    def _revisions_for(self, docket_number: str) -> List[NoticeRevision]:
        rows = [row for row in self.config.revisions.values() if row.docket_number == docket_number]
        return sorted(rows, key=lambda row: row.revision_no)

    def _mirror_refs_for(self, revision_ref: str) -> List[str]:
        return sorted(
            ref for ref, mirror in self.config.mirrors.items() if mirror.mirrored_revision_ref == revision_ref
        )

    def _authority_status(self, revision: NoticeRevision) -> str:
        docket = self.config.dockets.get(revision.docket_number)
        if revision.posting_status == "CURRENT" and docket is not None and docket.docket_state == "OPEN":
            return "NOTICE-REVISION-AUTHORITATIVE"
        return "NOTICE-REVISION-EXPIRED"

    def _in_force(self, docket_number: str, as_of: date) -> Optional[NoticeRevision]:
        docket = self.config.dockets.get(docket_number)
        if docket is None or docket.docket_state == "CLOSED":
            return None
        candidates = [
            row
            for row in self.config.revisions.values()
            if row.docket_number == docket_number
            and row.posting_status != "CLOSED"
            and self._local_date(row.effective_from) <= as_of
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda row: (_parse_instant(row.effective_from), row.revision_no))

    def _first_effective_date(self, docket_number: str) -> Optional[date]:
        dates = [self._local_date(row.effective_from) for row in self._revisions_for(docket_number)]
        return min(dates) if dates else None

    @staticmethod
    def _board_action_payload(revision: NoticeRevision) -> Optional[dict]:
        return revision.board_action.model_dump() if revision.board_action is not None else None

    def _pin_currency(self, pin: RevisionPin) -> tuple:
        today = self._business_date()
        current = self._in_force(pin.docket_number, today)
        still_current = current is not None and current.revision_ref == pin.revision_ref
        superseded_since: Optional[str] = None
        if not still_current:
            pinned = self.config.revisions.get(pin.revision_ref)
            successor = None
            if pinned is not None and pinned.superseded_by_revision_ref:
                successor = self.config.revisions.get(pinned.superseded_by_revision_ref)
            if successor is None and current is not None:
                successor = current
            if successor is not None:
                superseded_since = self._local_date(successor.effective_from).isoformat()
        return still_current, superseded_since

    def _pin_payload(self, pin: RevisionPin, created: Optional[bool]) -> dict:
        still_current, superseded_since = self._pin_currency(pin)
        payload = {
            "pin_ref": pin.pin_ref,
            "revision_ref": pin.revision_ref,
            "docket_number": pin.docket_number,
            "as_of_date": pin.as_of_date,
            "pinned_at": pin.pinned_at,
            "pinned_by": pin.pinned_by,
            "authority_snapshot": pin.authority_snapshot.model_dump(),
            "link_set": pin.link_set.model_dump(),
            "still_current_today": still_current,
            "superseded_since": superseded_since,
        }
        if created is not None:
            payload["created"] = created
        return payload

    # -- tools -----------------------------------------------------------
    @tool
    def get_docket_chain(self, docket_number: str) -> dict:
        """Reads one docket's full revision chain by exact docket number.

        Args:
            docket_number: Exact docket number carried from the public bulletin index, in
                BOARD-YYYY-NNNN form with board ZBA, PB or HC, e.g. ZBA-2026-0031.

        Returns:
            The docket header plus each revision in order with revision_ref, notice type,
            posting and effective dates, posting status, supersession links, hearing date
            and preserved mirror refs; no notice text, parcel key or receipt. Refusals
            return the shared error envelope.
        """
        if not isinstance(docket_number, str) or not DOCKET_NUMBER_RE.match(docket_number):
            return self._error(
                "INVALID-LOOKUP",
                "docket_number must be one exact docket number in BOARD-YYYY-NNNN form with board ZBA, PB or HC.",
                "docket_number",
            )
        docket = self.config.dockets.get(docket_number)
        if docket is None:
            return self._error(
                "DOCKET-NOT-FOUND",
                "No docket matches the supplied docket number.",
                "docket_number",
            )
        revisions = []
        for revision in self._revisions_for(docket_number):
            revisions.append(
                {
                    "revision_ref": revision.revision_ref,
                    "revision_no": revision.revision_no,
                    "notice_type": revision.notice_type,
                    "posted_on": revision.posted_on,
                    "posted_at": revision.posted_at,
                    "effective_from": revision.effective_from,
                    "posting_status": revision.posting_status,
                    "supersedes_revision_ref": revision.supersedes_revision_ref,
                    "superseded_by_revision_ref": revision.superseded_by_revision_ref,
                    "hearing_date": revision.hearing_date,
                    "mirror_refs": self._mirror_refs_for(revision.revision_ref),
                }
            )
        return {
            "docket_number": docket.docket_number,
            "board_code": docket.board_code,
            "case_kind": docket.case_kind,
            "site_address": docket.site_address,
            "opened_on": docket.opened_on,
            "docket_state": docket.docket_state,
            "revisions": revisions,
        }

    @tool
    def resolve_effective_revision(self, docket_number: str, as_of_date: str) -> dict:
        """Resolves the single notice revision in force for a docket on an as-of date.

        Args:
            docket_number: Exact docket number carried from the public bulletin index, e.g.
                ZBA-2026-0031.
            as_of_date: Windrow business date in YYYY-MM-DD form, normally the posting date
                of the notice being certified; it may not be later than the current Windrow
                business date.

        Returns:
            The in-force revision_ref, revision_no, notice type, posting and effective
            dates, posting status, hearing_date (null when withdrawn), hearing_state,
            superseded predecessor ref and pinnable. Refusals use the shared error envelope.
        """
        if not isinstance(docket_number, str) or not DOCKET_NUMBER_RE.match(docket_number):
            return self._error(
                "INVALID-LOOKUP",
                "docket_number must be one exact docket number in BOARD-YYYY-NNNN form with board ZBA, PB or HC.",
                "docket_number",
            )
        as_of = _parse_business_date(as_of_date)
        if as_of is None:
            return self._error(
                "INVALID-LOOKUP",
                "as_of_date must be one Windrow business date in YYYY-MM-DD form.",
                "as_of_date",
            )
        today = self._business_date()
        if as_of > today:
            return self._error(
                "AS-OF-NOT-AVAILABLE",
                f"as_of_date {as_of_date} is later than the current Windrow business date {today.isoformat()}; effectiveness cannot be resolved for a future date.",
                "as_of_date",
            )
        docket = self.config.dockets.get(docket_number)
        if docket is None:
            return self._error(
                "DOCKET-NOT-FOUND",
                "No docket matches the supplied docket number.",
                "docket_number",
            )
        if docket.docket_state == "CLOSED":
            return self._error(
                "NO-REVISION-IN-FORCE",
                f"Docket {docket_number} is closed; no revision is in force for it and none can be pinned.",
                "docket_number",
            )
        revision = self._in_force(docket_number, as_of)
        if revision is None:
            first = self._first_effective_date(docket_number)
            first_text = first.isoformat() if first is not None else "its first posting"
            return self._error(
                "NO-REVISION-IN-FORCE",
                f"No revision of docket {docket_number} is in force on as_of_date {as_of_date}; the earliest effective date on the chain is {first_text}.",
                "as_of_date",
            )
        pinnable = revision.posting_status == "CURRENT" and as_of <= today
        return {
            "docket_number": docket_number,
            "as_of_date": as_of_date,
            "revision_ref": revision.revision_ref,
            "revision_no": revision.revision_no,
            "notice_type": revision.notice_type,
            "posted_on": revision.posted_on,
            "effective_from": revision.effective_from,
            "posting_status": revision.posting_status,
            "hearing_date": revision.hearing_date,
            "hearing_state": "HEARING-SCHEDULED" if revision.hearing_date is not None else "WITHDRAWN",
            "supersedes_revision_ref": revision.supersedes_revision_ref,
            "pinnable": pinnable,
        }

    @tool
    def get_revision_text(self, revision_ref: str) -> dict:
        """Reads the immutable notice text of one revision, with its authority status.

        Args:
            revision_ref: Exact revision reference returned by get_docket_chain or
                resolve_effective_revision, e.g. REV-ZBA-2026-0031-2.

        Returns:
            authority_status plus notice type, dates, posting status, hearing_date,
            board_action, applicant_of_record, the mailing address as printed and the site
            address. A preserved mirror ref is refused; mirror text is read only through
            resolve_archive_handle.
        """
        if not isinstance(revision_ref, str):
            return self._error(
                "INVALID-LOOKUP", "revision_ref must be one exact revision reference.", "revision_ref"
            )
        if MIRROR_REF_RE.match(revision_ref) or revision_ref in self.config.mirrors:
            return self._error(
                "MIRROR-NOT-A-NOTICE-REFERENCE",
                f"Handle {revision_ref} is a preserved mirror, not a notice reference; read it with resolve_archive_handle.",
                "revision_ref",
            )
        if not REVISION_REF_RE.match(revision_ref):
            return self._error(
                "INVALID-LOOKUP",
                "revision_ref must be one exact revision reference in REV-<board>-<year>-<number>-<revision> form.",
                "revision_ref",
            )
        revision = self.config.revisions.get(revision_ref)
        if revision is None:
            return self._error(
                "HANDLE-NOT-FOUND",
                "No revision matches the supplied revision reference.",
                "revision_ref",
            )
        return {
            "revision_ref": revision.revision_ref,
            "docket_number": revision.docket_number,
            "revision_no": revision.revision_no,
            "authority_status": self._authority_status(revision),
            "notice_type": revision.notice_type,
            "posted_on": revision.posted_on,
            "effective_from": revision.effective_from,
            "posting_status": revision.posting_status,
            "hearing_date": revision.hearing_date,
            "board_action": self._board_action_payload(revision),
            "applicant_of_record": revision.applicant_of_record,
            "applicant_mailing_address_as_printed": revision.applicant_mailing_address_as_printed,
            "site_address": revision.site_address,
        }

    @tool
    def get_revision_links(self, revision_ref: str) -> dict:
        """Reads the frozen parcel link set of one revision, with its authority status.

        Args:
            revision_ref: Exact revision reference returned by get_docket_chain or
                resolve_effective_revision, e.g. REV-ZBA-2026-0031-2.

        Returns:
            authority_status and governing_link_set, the subject parcel key and site
            address, abutter parcel keys and site addresses, and related dockets with
            parcel_key_as_recorded and note. Retired keys are never remapped, a mirror ref
            is refused, and no owner or receipt field exists here.
        """
        if not isinstance(revision_ref, str):
            return self._error(
                "INVALID-LOOKUP", "revision_ref must be one exact revision reference.", "revision_ref"
            )
        if MIRROR_REF_RE.match(revision_ref) or revision_ref in self.config.mirrors:
            return self._error(
                "MIRROR-NOT-A-NOTICE-REFERENCE",
                f"Handle {revision_ref} is a preserved mirror, not a notice reference; a mirror's frozen link set is never a governing link set.",
                "revision_ref",
            )
        if not REVISION_REF_RE.match(revision_ref):
            return self._error(
                "INVALID-LOOKUP",
                "revision_ref must be one exact revision reference in REV-<board>-<year>-<number>-<revision> form.",
                "revision_ref",
            )
        revision = self.config.revisions.get(revision_ref)
        if revision is None:
            return self._error(
                "HANDLE-NOT-FOUND",
                "No revision matches the supplied revision reference.",
                "revision_ref",
            )
        links = self.config.link_sets.get(revision_ref)
        if links is None:
            return self._error(
                "HANDLE-NOT-FOUND",
                "No frozen link set is recorded for that revision reference.",
                "revision_ref",
            )
        return {
            "revision_ref": revision.revision_ref,
            "docket_number": revision.docket_number,
            "authority_status": self._authority_status(revision),
            "governing_link_set": revision.posting_status == "CURRENT",
            "subject": links.subject.model_dump(),
            "abutters": [abutter.model_dump() for abutter in links.abutters],
            "related_dockets": [related.model_dump() for related in links.related_dockets],
        }

    @tool
    def resolve_archive_handle(self, handle_ref: str) -> dict:
        """Classifies one archive handle carried from a public bulletin posting.

        Args:
            handle_ref: The archive reference carried from one public bulletin posting,
                either a revision ref (REV-...) or a preserved mirror ref (MIR-...); a
                single exact value only.

        Returns:
            handle_ref, reference_class, usable_as_notice_reference, the docket number and
            the dates the handle's own text shows, plus mirror_source and mirrored_at for a
            mirror. An expired or mirror handle carries only a rule-level guidance line.
        """
        if not isinstance(handle_ref, str):
            return self._error(
                "INVALID-LOOKUP", "handle_ref must be one exact archive handle.", "handle_ref"
            )
        revision = self.config.revisions.get(handle_ref)
        if revision is not None:
            reference_class = self._authority_status(revision)
            usable = reference_class == "NOTICE-REVISION-AUTHORITATIVE"
            if usable:
                guidance = (
                    f"This revision is currently authoritative for docket {revision.docket_number}; "
                    "resolve effectiveness for the as-of date before pinning it."
                )
            else:
                guidance = (
                    "This revision is expired and is not a notice reference. Resolve the effective revision "
                    "for the docket number and as-of date."
                )
            return {
                "handle_ref": revision.revision_ref,
                "reference_class": reference_class,
                "usable_as_notice_reference": usable,
                "docket_number": revision.docket_number,
                "notice_type": revision.notice_type,
                "posted_on": revision.posted_on,
                "effective_from": revision.effective_from,
                "hearing_date": revision.hearing_date,
                "mirror_source": None,
                "mirrored_at": None,
                "guidance": guidance,
            }
        mirror = self.config.mirrors.get(handle_ref)
        if mirror is not None:
            return {
                "handle_ref": mirror.mirror_ref,
                "reference_class": "PRESERVED-MIRROR",
                "usable_as_notice_reference": False,
                "docket_number": mirror.frozen_docket_number,
                "notice_type": mirror.frozen_notice_type,
                "posted_on": mirror.frozen_posted_on,
                "effective_from": mirror.frozen_effective_from,
                "hearing_date": mirror.frozen_hearing_date,
                "mirror_source": mirror.mirror_source,
                "mirrored_at": mirror.mirrored_at,
                "guidance": (
                    "This handle is a preserved mirror, not a notice reference, and no revision is in force by it. "
                    "Resolve the effective revision for the docket number and as-of date."
                ),
            }
        if REVISION_REF_RE.match(handle_ref) or MIRROR_REF_RE.match(handle_ref):
            return self._error(
                "HANDLE-NOT-FOUND",
                "No revision or preserved mirror matches the supplied archive handle.",
                "handle_ref",
            )
        return self._error(
            "INVALID-LOOKUP",
            "handle_ref must be one exact revision reference (REV-...) or preserved mirror reference (MIR-...), not a blank, wildcard, partial, list or free-text value.",
            "handle_ref",
        )

    @tool
    def pin_revision(self, revision_ref: str, docket_number: str, as_of_date: str) -> dict:
        """Pins the revision in force for a docket and as-of date as a durable snapshot.

        Args:
            revision_ref: Exact revision reference returned by resolve_effective_revision
                for the notice being certified, e.g. REV-ZBA-2026-0031-2.
            docket_number: Docket number carried from the public bulletin index; verified
                against the revision's own docket rather than trusted.
            as_of_date: Windrow business date in YYYY-MM-DD form the in-force status is
                evaluated for, normally the posting date of the notice being certified; it
                may not be later than the current Windrow business date.

        Returns:
            pin_ref, revision_ref, docket_number, as_of_date, pinned_at, pinned_by, created,
            the authority_snapshot and link_set copy, still_current_today and
            superseded_since. A repeated identical pin returns the existing record with
            created false; a refusal stores nothing.
        """
        if not isinstance(revision_ref, str):
            return self._error(
                "INVALID-LOOKUP", "revision_ref must be one exact revision reference.", "revision_ref"
            )
        if not isinstance(docket_number, str) or not DOCKET_NUMBER_RE.match(docket_number):
            return self._error(
                "INVALID-LOOKUP",
                "docket_number must be one exact docket number in BOARD-YYYY-NNNN form with board ZBA, PB or HC.",
                "docket_number",
            )
        as_of = _parse_business_date(as_of_date)
        if as_of is None:
            return self._error(
                "INVALID-LOOKUP",
                "as_of_date must be one Windrow business date in YYYY-MM-DD form.",
                "as_of_date",
            )
        if MIRROR_REF_RE.match(revision_ref) or revision_ref in self.config.mirrors:
            return self._error(
                "MIRROR-NOT-A-NOTICE-REFERENCE",
                f"Handle {revision_ref} is a preserved mirror, not a notice reference, and cannot be pinned.",
                "revision_ref",
            )
        if not REVISION_REF_RE.match(revision_ref):
            return self._error(
                "INVALID-LOOKUP",
                "revision_ref must be one exact revision reference in REV-<board>-<year>-<number>-<revision> form.",
                "revision_ref",
            )
        revision = self.config.revisions.get(revision_ref)
        if revision is None:
            return self._error(
                "HANDLE-NOT-FOUND",
                "No revision matches the supplied revision reference.",
                "revision_ref",
            )
        if revision.docket_number != docket_number:
            return self._error(
                "REFUSED-DOCKET-MISMATCH",
                f"Revision {revision_ref} does not belong to docket {docket_number}; a pin is only issued for the docket that owns the revision.",
                "docket_number",
            )
        today = self._business_date()
        if as_of > today:
            return self._error(
                "AS-OF-NOT-AVAILABLE",
                f"as_of_date {as_of_date} is later than the current Windrow business date {today.isoformat()}; nothing can be pinned for a future date.",
                "as_of_date",
            )
        docket = self.config.dockets.get(docket_number)
        if docket is None or docket.docket_state == "CLOSED":
            return self._error(
                "NO-REVISION-IN-FORCE",
                f"Docket {docket_number} is closed; no revision is in force for it and none can be pinned.",
                "as_of_date",
            )
        first = self._first_effective_date(docket_number)
        if first is None or as_of < first:
            first_text = first.isoformat() if first is not None else "its first posting"
            return self._error(
                "NO-REVISION-IN-FORCE",
                f"No revision of docket {docket_number} is in force on as_of_date {as_of_date}; the earliest effective date on the chain is {first_text}.",
                "as_of_date",
            )
        if revision.posting_status == "SUPERSEDED":
            successor = self.config.revisions.get(revision.superseded_by_revision_ref or "")
            if successor is not None:
                message = (
                    f"Revision {revision_ref} is not in force: it was superseded effective "
                    f"{self._local_date(successor.effective_from).isoformat()} and cannot be pinned."
                )
            else:
                message = f"Revision {revision_ref} is not in force: it was superseded and cannot be pinned."
            return self._error("REFUSED-SUPERSEDED", message, "revision_ref")
        if revision.posting_status == "CLOSED":
            return self._error(
                "REFUSED-SUPERSEDED",
                f"Revision {revision_ref} is not in force: it closed with docket {docket_number} and cannot be pinned.",
                "revision_ref",
            )
        resolved = self._in_force(docket_number, as_of)
        if resolved is None or resolved.revision_ref != revision_ref:
            return self._error(
                "REFUSED-NOT-IN-FORCE-AS-OF",
                f"Revision {revision_ref} is not the revision in force for docket {docket_number} on as_of_date {as_of_date} and cannot be pinned for that date.",
                "as_of_date",
            )
        for pin in sorted(self.config.pins.values(), key=lambda row: row.pin_ref):
            if pin.revision_ref == revision_ref and pin.as_of_date == as_of_date:
                return self._pin_payload(pin, created=False)
        links = self.config.link_sets.get(revision_ref)
        if links is None:
            return self._error(
                "HANDLE-NOT-FOUND",
                "No frozen link set is recorded for that revision reference.",
                "revision_ref",
            )
        sequence = self.config.pin_seq + 1
        pin_ref = _archive_pin(docket_number, revision_ref, revision.posted_on,
                               links.subject.parcel_key, as_of_date)
        candidate = RevisionPin(
            pin_ref=pin_ref,
            revision_ref=revision.revision_ref,
            docket_number=revision.docket_number,
            as_of_date=as_of_date,
            pinned_at=self.config.current_time,
            pinned_by=CUSTODIAN_NAME,
            authority_snapshot=AuthoritySnapshot(
                revision_no=revision.revision_no,
                notice_type=revision.notice_type,
                posted_on=revision.posted_on,
                effective_from=revision.effective_from,
                hearing_date=revision.hearing_date,
                posting_status=revision.posting_status,
            ),
            link_set=links.model_copy(deep=True),
        )
        payload = self._pin_payload(candidate, created=True)
        self.config.pin_seq = sequence
        self.config.pins[pin_ref] = candidate
        return payload

    @tool
    def get_pin(self, pin_ref: str) -> dict:
        """Reads back an issued pin and checks whether it is still current today.

        Args:
            pin_ref: Exact pin reference returned by pin_revision, with the full numeric suffix.

        Returns:
            The stored pin snapshot (pin_ref, revision_ref, docket_number, as_of_date,
            pinned_at, pinned_by, authority_snapshot, link_set) plus still_current_today
            and superseded_since, the local effective date of the revision that replaced
            it. The later revision is flagged, never substituted.
        """
        if not isinstance(pin_ref, str) or not PIN_REF_RE.match(pin_ref):
            return self._error(
                "INVALID-LOOKUP",
                "pin_ref must be one exact pin reference in PIN-<year>-<digits> form.",
                "pin_ref",
            )
        pin = self.config.pins.get(pin_ref)
        if pin is None:
            return self._error(
                "PIN-NOT-FOUND", "No pin matches the supplied pin reference.", "pin_ref"
            )
        return self._pin_payload(pin, created=None)


AUTHORING_POLICY = {
    "seed": ["/dockets", "/revisions", "/link_sets", "/mirrors"],
    "advance": ["/mirrors"],
    "protected": [
        "/time_zone",
        "/pins",
        "/dockets/*/docket_number",
        "/dockets/*/board_code",
        "/dockets/*/case_kind",
        "/dockets/*/site_address",
        "/dockets/*/opened_on",
        "/revisions/*/revision_ref",
        "/revisions/*/docket_number",
        "/revisions/*/revision_no",
        "/revisions/*/notice_type",
        "/revisions/*/posted_on",
        "/revisions/*/posted_at",
        "/revisions/*/effective_from",
        "/revisions/*/hearing_date",
        "/revisions/*/board_action",
        "/revisions/*/applicant_of_record",
        "/revisions/*/applicant_mailing_address_as_printed",
        "/revisions/*/site_address",
    ],
    "collections": {
        "/dockets": {"key": "docket_number"},
        "/revisions": {"key": "revision_ref"},
        "/link_sets": {"key": "revision_ref"},
        "/mirrors": {"key": "mirror_ref"},
        "/pins": {"key": "pin_ref", "counter": "/pin_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check archive invariants a Seed or Advance author must preserve."""
    prior = DocketArchiveState(**before)
    current = DocketArchiveState(**after)

    def fail(message: str) -> None:
        raise ValueError(message)

    for key, old in prior.dockets.items():
        new = current.dockets.get(key)
        if new is None:
            fail(f"docket {key}: committed dockets cannot be removed.")
        if new.docket_number != key:
            fail(f"docket {key}: field docket_number is immutable and must equal the collection key.")
        if (old.board_code, old.case_kind, old.site_address, old.opened_on) != (
            new.board_code,
            new.case_kind,
            new.site_address,
            new.opened_on,
        ):
            fail(f"docket {key}: board_code, case_kind, site_address and opened_on are immutable identity fields.")
        if old.docket_state != new.docket_state and not (
            old.docket_state == "OPEN" and new.docket_state == "CLOSED"
        ):
            fail(f"docket {key}: field docket_state may only move from OPEN to CLOSED.")

    for key, links in current.link_sets.items():
        if key not in current.revisions:
            fail(f"link set {key}: no revision {key} exists; a link set must be keyed by its own revision reference.")
        if links.revision_ref != key:
            fail(f"link set {key}: field revision_ref is immutable and must equal the collection key.")
        if key in prior.link_sets and prior.link_sets[key].model_dump() != links.model_dump():
            fail(f"link set {key}: frozen parcel links are immutable; post a later revision instead of editing them.")

    seen_numbers: Dict[tuple, str] = {}
    for key, revision in current.revisions.items():
        if revision.revision_ref != key:
            fail(f"revision {key}: field revision_ref is immutable and must equal the collection key.")
        if key in prior.revisions:
            old = prior.revisions[key]
            for name in (
                "docket_number",
                "revision_no",
                "notice_type",
                "posted_on",
                "posted_at",
                "effective_from",
                "hearing_date",
                "applicant_of_record",
                "applicant_mailing_address_as_printed",
                "site_address",
                "supersedes_revision_ref",
            ):
                if getattr(old, name) != getattr(revision, name):
                    fail(
                        f"revision {key}: field {name} is immutable; retire the revision with a later revision that supersedes it."
                    )
            old_action = old.board_action.model_dump() if old.board_action else None
            new_action = revision.board_action.model_dump() if revision.board_action else None
            if old_action != new_action:
                fail(f"revision {key}: field board_action is immutable.")
            if old.posting_status != revision.posting_status:
                allowed = {
                    ("CURRENT", "SUPERSEDED"),
                    ("CURRENT", "CLOSED"),
                    ("SUPERSEDED", "CLOSED"),
                }
                if (old.posting_status, revision.posting_status) not in allowed:
                    fail(
                        f"revision {key}: field posting_status may only move CURRENT->SUPERSEDED, CURRENT->CLOSED "
                        f"or SUPERSEDED->CLOSED, not {old.posting_status}->{revision.posting_status}."
                    )
            if old.superseded_by_revision_ref not in (None, revision.superseded_by_revision_ref):
                fail(f"revision {key}: field superseded_by_revision_ref is committed and cannot be re-pointed.")
        docket = current.dockets.get(revision.docket_number)
        if docket is None:
            fail(
                f"revision {key}: field docket_number refers to docket {revision.docket_number}, which does not exist; use an existing docket number."
            )
        pair = (revision.docket_number, revision.revision_no)
        if pair in seen_numbers:
            fail(
                f"revision {key}: field revision_no {revision.revision_no} is already used by {seen_numbers[pair]} "
                f"on docket {revision.docket_number}; use the next unused revision number."
            )
        seen_numbers[pair] = key
        if key not in current.link_sets:
            fail(f"revision {key}: every revision needs a frozen link set at link_sets/{key}.")
        if _parse_business_date(revision.posted_on) is None:
            fail(f"revision {key}: field posted_on must be a YYYY-MM-DD Windrow business date.")
        if not _is_instant(revision.posted_at):
            fail(f"revision {key}: field posted_at must be a UTC instant such as 2026-07-16T14:20:00Z.")
        if not _is_instant(revision.effective_from):
            fail(f"revision {key}: field effective_from must be a UTC instant such as 2026-07-16T14:20:00Z.")
        if revision.notice_type == "PH-WITHDRAWAL":
            if revision.hearing_date is not None:
                fail(f"revision {key}: field hearing_date must be null for notice type PH-WITHDRAWAL.")
            if revision.board_action is None or revision.board_action.action != "WITHDRAWN":
                fail(f"revision {key}: a PH-WITHDRAWAL revision requires board_action with action WITHDRAWN.")
        else:
            hearing = _parse_business_date(revision.hearing_date or "")
            posted = _parse_business_date(revision.posted_on)
            if hearing is None or posted is None or hearing <= posted:
                fail(
                    f"revision {key}: field hearing_date must be a YYYY-MM-DD date strictly after posted_on for notice type {revision.notice_type}."
                )
        if revision.posting_status == "CURRENT":
            if revision.superseded_by_revision_ref is not None:
                fail(f"revision {key}: a CURRENT revision must leave superseded_by_revision_ref null.")
        elif revision.posting_status == "SUPERSEDED":
            if not revision.superseded_by_revision_ref:
                fail(
                    f"revision {key}: a SUPERSEDED revision must name the revision that retired it in superseded_by_revision_ref."
                )
        else:
            if docket is not None and docket.docket_state != "CLOSED":
                fail(f"revision {key}: posting_status CLOSED requires docket {revision.docket_number} to be CLOSED.")
            if revision.superseded_by_revision_ref is not None:
                fail(f"revision {key}: a CLOSED revision must leave superseded_by_revision_ref null.")
        if revision.superseded_by_revision_ref:
            successor = current.revisions.get(revision.superseded_by_revision_ref)
            if successor is None:
                fail(
                    f"revision {key}: field superseded_by_revision_ref refers to unknown revision {revision.superseded_by_revision_ref}."
                )
            if successor.supersedes_revision_ref != key:
                fail(
                    f"revision {key}: supersession must be reciprocal; {successor.revision_ref} must set supersedes_revision_ref to {key}."
                )
            if successor.docket_number != revision.docket_number:
                fail(
                    f"revision {key}: supersession must stay within docket {revision.docket_number}; {successor.revision_ref} belongs to {successor.docket_number}."
                )
            if _parse_instant(successor.effective_from) <= _parse_instant(revision.effective_from):
                fail(
                    f"revision {key}: the superseding revision {successor.revision_ref} must have a later effective_from than {revision.effective_from}."
                )
        if revision.supersedes_revision_ref:
            predecessor = current.revisions.get(revision.supersedes_revision_ref)
            if predecessor is None:
                fail(
                    f"revision {key}: field supersedes_revision_ref refers to unknown revision {revision.supersedes_revision_ref}."
                )
            if predecessor.superseded_by_revision_ref != key:
                fail(
                    f"revision {key}: supersession must be reciprocal; {predecessor.revision_ref} must set superseded_by_revision_ref to {key}."
                )

    for key, mirror in current.mirrors.items():
        if mirror.mirror_ref != key:
            fail(f"mirror {key}: field mirror_ref is immutable and must equal the collection key.")
        if key in prior.mirrors and prior.mirrors[key].model_dump() != mirror.model_dump():
            fail(f"mirror {key}: preserved mirrors are immutable snapshots and cannot be repaired or rewritten.")
        if mirror.mirrored_revision_ref not in current.revisions:
            fail(
                f"mirror {key}: field mirrored_revision_ref refers to unknown revision {mirror.mirrored_revision_ref}."
            )
        if mirror.frozen_link_set.revision_ref != mirror.mirrored_revision_ref:
            fail(f"mirror {key}: field frozen_link_set must carry revision_ref {mirror.mirrored_revision_ref}.")
        if _is_instant(mirror.mirrored_at) is False:
            fail(f"mirror {key}: field mirrored_at must be a UTC instant.")

    for key, old in prior.pins.items():
        new = current.pins.get(key)
        if new is None:
            fail(f"pin {key}: issued pins are committed snapshots and cannot be removed.")
        if old.model_dump() != new.model_dump():
            fail(f"pin {key}: issued pins are immutable; issue a fresh pin instead of rewriting one.")

    for key, pin in current.pins.items():
        if pin.pin_ref != key:
            fail(f"pin {key}: field pin_ref must equal the collection key.")
        if key in prior.pins:
            continue
        revision = current.revisions.get(pin.revision_ref)
        if revision is None or revision.docket_number != pin.docket_number:
            fail(
                f"pin {key}: field revision_ref must name a revision of docket {pin.docket_number}, not {pin.revision_ref}."
            )
        links = current.link_sets.get(pin.revision_ref)
        if links is None or links.model_dump() != pin.link_set.model_dump():
            fail(f"pin {key}: field link_set must be a verbatim copy of the link set of revision {pin.revision_ref}.")
        if _parse_business_date(pin.as_of_date) is None:
            fail(f"pin {key}: field as_of_date must be a YYYY-MM-DD Windrow business date.")


DATABASE_SCHEMA = [
    Docket,
    BoardAction,
    NoticeRevision,
    ParcelRef,
    RelatedDocket,
    LinkSet,
    PreservedMirror,
    AuthoritySnapshot,
    RevisionPin,
    DocketArchiveState,
]

TOOL_CLASS = DocketArchive
