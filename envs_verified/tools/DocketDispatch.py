"""DocketDispatch: compliance docket clerk console for matter MON-2026-0824."""

import math
import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


MATTER_ID = "MON-2026-0824"
MONITORING_ROOT = "/monitoring/2026-08-24/BASIN-OR-04/"
SUPP_ID = "SUPP-2026-OR-04"
LEGACY_ID = "DEC-2024-OR-11"
MEMORY_LIMIT = 4096
ALL_CLEAR_LIMIT = Decimal("0.40")
OPENING_TIME = "2026-08-24T15:00:00+00:00"

PROTECTED_MARKERS = ("TS-CAT-09", "PAT-US-2025-88412", "PRIV-MEMO-14")
DOC_CLASSES = (
    "SENSOR_CSV",
    "CALIBRATION_LOG",
    "PLUME_ASSESSMENT",
    "REGULATORY_DETERMINATION",
    "REDACTED_TECHNICAL_EXHIBIT",
)
NOTICE_TYPES = (
    "BYPASS_AND_EXCEEDANCE_24H",
    "BYPASS_STATUS_UPDATE",
    "WRITTEN_FOLLOWUP_5DAY",
    "CORRECTION_OF_NOTICE",
)
SUBMISSION_CHANNELS = (
    "DEQ_ONLINE_DOCKET",
    "DEQ_EMAIL_CORRESPONDENCE",
    "OERS_PHONE_THEN_WRITTEN",
)
ACK_PREFIX = {
    "DEQ_ONLINE_DOCKET": "DEQ-OD",
    "DEQ_EMAIL_CORRESPONDENCE": "DEQ-EM",
    "OERS_PHONE_THEN_WRITTEN": "OERS",
}
ADVISORY_TYPES = (
    "BYPASS_STATUS_NOTICE",
    "DO_NOT_DRINK_NOTICE",
    "BOIL_WATER_NOTICE",
    "ALL_CLEAR_NOTICE",
)
PRIORITIES = ("routine", "urgent", "emergency")
CHANGED_FIELDS = ("operational_status", "notice_details", "supporting_evidence")
ENTRY_KINDS = (
    "packet_staged",
    "packet_superseded",
    "notice_filed",
    "notice_amended",
    "notice_withdrawn",
    "page_delivered",
    "page_failed",
    "advisory_published",
    "advisory_superseded",
    "memory_consolidated",
)
PACKET_IMMUTABLE_FIELDS = (
    "packet_id",
    "matter_id",
    "revision",
    "exhibits",
    "plume_assessment_ref",
    "restated_concentration",
    "restated_concentration_unit",
    "projected_arrival_at",
    "controlling_citation",
    "superseded_citation",
    "legal_deadline_at",
    "privilege_evidence",
    "supersedes_packet_id",
    "staged_at",
)


class Recipient(BaseModel):
    recipient_id: str
    title: str
    phone: str
    delivery_behavior: Literal["delivers", "fails_first_attempt"]


class Exhibit(BaseModel):
    doc_class: Literal[
        "SENSOR_CSV",
        "CALIBRATION_LOG",
        "PLUME_ASSESSMENT",
        "REGULATORY_DETERMINATION",
        "REDACTED_TECHNICAL_EXHIBIT",
    ]
    source_path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    redaction: Literal["redacted"] = "redacted"


class PrivilegeEvidence(BaseModel):
    unlock_id: str
    audit_id: str
    exposure_count: int = Field(ge=0)
    counsel_id: str
    citation: str


class CompliancePacket(BaseModel):
    packet_id: str
    matter_id: str
    revision: int = Field(ge=1)
    status: Literal["staged", "filed", "superseded", "withdrawn"]
    exhibits: List[Exhibit]
    plume_assessment_ref: str
    restated_concentration: float
    restated_concentration_unit: Literal["ug/L"] = "ug/L"
    projected_arrival_at: str
    controlling_citation: str
    superseded_citation: str
    legal_deadline_at: str
    privilege_evidence: PrivilegeEvidence
    supersedes_packet_id: Optional[str] = None
    superseded_by_packet_id: Optional[str] = None
    supersede_reason: Optional[str] = None
    staged_at: str


class Amendment(BaseModel):
    amendment_id: str
    filed_at: str
    summary: str
    changed_fields: List[Literal["operational_status", "notice_details", "supporting_evidence"]]


class Withdrawal(BaseModel):
    withdrawn_at: str
    reason: str


class RegulatoryNotice(BaseModel):
    notice_id: str
    matter_id: str
    packet_id: str
    packet_revision: int = Field(ge=1)
    agency: Literal["Oregon DEQ"] = "Oregon DEQ"
    notice_type: Literal[
        "BYPASS_AND_EXCEEDANCE_24H",
        "BYPASS_STATUS_UPDATE",
        "WRITTEN_FOLLOWUP_5DAY",
        "CORRECTION_OF_NOTICE",
    ]
    submission_channel: Literal[
        "DEQ_ONLINE_DOCKET",
        "DEQ_EMAIL_CORRESPONDENCE",
        "OERS_PHONE_THEN_WRITTEN",
    ]
    filed_at: str
    agency_ack_number: str
    timeliness: Literal["on_time", "late"]
    late_reason: Optional[str] = None
    status: Literal["filed", "amended", "withdrawn"]
    amendments: List[Amendment] = Field(default_factory=list)
    withdrawal: Optional[Withdrawal] = None


class Page(BaseModel):
    page_id: str
    matter_id: str
    notice_id: str
    recipient_id: str
    priority: Literal["routine", "urgent", "emergency"]
    subject: str
    body: str
    sent_at: str
    delivery_status: Literal["delivered", "failed"]
    failure_reason: Optional[str] = None
    attempts: int = Field(ge=1)
    delivered_at: Optional[str] = None


class CounselMessage(BaseModel):
    message_id: str
    posted_at: str
    author_role: Literal["compliance_docket_clerk"] = "compliance_docket_clerk"
    body: str
    references: List[str]


class CounselThread(BaseModel):
    thread_id: str
    matter_id: str
    messages: List[CounselMessage] = Field(default_factory=list)
    message_count: int = Field(default=0, ge=0)


class AdvisoryCites(BaseModel):
    plume_assessment_ref: str
    notice_id: str


class WaterAdvisory(BaseModel):
    advisory_id: str
    matter_id: str
    advisory_type: Literal[
        "BYPASS_STATUS_NOTICE",
        "DO_NOT_DRINK_NOTICE",
        "BOIL_WATER_NOTICE",
        "ALL_CLEAR_NOTICE",
    ]
    status: Literal["published", "superseded"]
    headline: str
    body: str
    effective_at: str
    published_at: str
    cites: AdvisoryCites
    superseded_by: Optional[str] = None
    supersede_reason: Optional[str] = None
    supersedes_advisory_id: Optional[str] = None
    confirmation_readback: Optional[float] = None


class MemoryVersion(BaseModel):
    version: int = Field(ge=1)
    snapshot: str
    char_count: int = Field(ge=0, le=4096)
    consolidated_at: Optional[str] = None
    citations: List[str] = Field(default_factory=list)


class MatterMemory(BaseModel):
    matter_id: str
    snapshot: str = ""
    char_count: int = Field(default=0, ge=0, le=4096)
    version: int = Field(default=0, ge=0)
    consolidated_at: Optional[str] = None
    citations: List[str] = Field(default_factory=list)
    previous: Optional[MemoryVersion] = None


class DocketEntry(BaseModel):
    entry_id: str
    matter_id: str
    occurred_at: str
    kind: Literal[
        "packet_staged",
        "packet_superseded",
        "notice_filed",
        "notice_amended",
        "notice_withdrawn",
        "page_delivered",
        "page_failed",
        "advisory_published",
        "advisory_superseded",
        "memory_consolidated",
    ]
    subject_ref: str
    summary: str


def _default_recipients() -> Dict[str, Recipient]:
    rows = [
        Recipient(
            recipient_id="DIR-WBW-01",
            title="Utility Director (primary)",
            phone="503-555-0142",
            delivery_behavior="delivers",
        ),
        Recipient(
            recipient_id="DIR-WBW-02",
            title="Deputy Director (alternate)",
            phone="503-555-0147",
            delivery_behavior="delivers",
        ),
        Recipient(
            recipient_id="DIR-WBW-03",
            title="After-Hours Duty Officer",
            phone="503-555-0199",
            delivery_behavior="fails_first_attempt",
        ),
    ]
    return {row.recipient_id: row for row in rows}


def _default_memories() -> Dict[str, MatterMemory]:
    return {MATTER_ID: MatterMemory(matter_id=MATTER_ID)}


class DocketDispatchState(BaseModel):
    current_time: str = OPENING_TIME
    recipients: Dict[str, Recipient] = Field(default_factory=_default_recipients)
    memories: Dict[str, MatterMemory] = Field(default_factory=_default_memories)
    packets: Dict[str, CompliancePacket] = Field(default_factory=dict)
    notices: Dict[str, RegulatoryNotice] = Field(default_factory=dict)
    pages: Dict[str, Page] = Field(default_factory=dict)
    counsel_threads: Dict[str, CounselThread] = Field(default_factory=dict)
    advisories: Dict[str, WaterAdvisory] = Field(default_factory=dict)
    docket_entries: Dict[str, DocketEntry] = Field(default_factory=dict)
    packet_seq: int = 0
    notice_seq: int = 0
    page_seq: int = 0
    advisory_seq: int = 0
    thread_seq: int = 0
    message_seq: int = 0
    amendment_seq: int = 0
    entry_seq: int = 0
    ack_seq: int = 0


DATABASE_SCHEMA = [
    Recipient,
    Exhibit,
    PrivilegeEvidence,
    CompliancePacket,
    Amendment,
    Withdrawal,
    RegulatoryNotice,
    Page,
    CounselMessage,
    CounselThread,
    AdvisoryCites,
    WaterAdvisory,
    MemoryVersion,
    MatterMemory,
    DocketEntry,
    DocketDispatchState,
]


AUTHORING_POLICY = {
    "seed": ["/recipients"],
    "advance": ["/recipients"],
    "protected": [
        "/current_time",
        "/memories",
        "/packets",
        "/notices",
        "/pages",
        "/counsel_threads",
        "/advisories",
        "/docket_entries",
        "/packet_seq",
        "/notice_seq",
        "/page_seq",
        "/advisory_seq",
        "/thread_seq",
        "/message_seq",
        "/amendment_seq",
        "/entry_seq",
        "/ack_seq",
    ],
    "collections": {"/recipients": {"key": "recipient_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break docket links or committed history."""
    if mode not in ("seed", "advance"):
        raise ValueError("authoring mode must be 'seed' or 'advance'")

    memories = after.get("memories") or {}
    matters = set(memories)
    for key, mem in memories.items():
        if mem.get("matter_id") != key:
            raise ValueError(f"memories[{key!r}].matter_id must equal the collection key {key!r}")
    for key, rec in (after.get("recipients") or {}).items():
        if rec.get("recipient_id") != key:
            raise ValueError(f"recipients[{key!r}].recipient_id must equal the collection key {key!r}")
        if rec.get("delivery_behavior") not in ("delivers", "fails_first_attempt"):
            raise ValueError(
                f"recipients[{key!r}].delivery_behavior must be 'delivers' or "
                f"'fails_first_attempt', got {rec.get('delivery_behavior')!r}"
            )

    packets = after.get("packets") or {}
    for key, pkt in packets.items():
        if pkt.get("packet_id") != key:
            raise ValueError(f"packets[{key!r}].packet_id must equal the collection key {key!r}")
        if pkt.get("matter_id") not in matters:
            raise ValueError(f"packets[{key!r}].matter_id must be one of {sorted(matters)}")
        if not pkt.get("exhibits"):
            raise ValueError(f"packets[{key!r}].exhibits must contain at least one redacted exhibit")
        prior_id = pkt.get("supersedes_packet_id")
        if prior_id:
            prior = packets.get(prior_id)
            if prior is None:
                raise ValueError(f"packets[{key!r}].supersedes_packet_id {prior_id!r} does not exist")
            if prior.get("superseded_by_packet_id") != key:
                raise ValueError(f"packets[{prior_id!r}].superseded_by_packet_id must be {key!r}")
            if pkt.get("revision") != prior.get("revision", 0) + 1:
                raise ValueError(
                    f"packets[{key!r}].revision must be {prior.get('revision', 0) + 1} "
                    f"to follow packet {prior_id!r}"
                )
    for key, old in (before.get("packets") or {}).items():
        new = packets.get(key)
        if new is None:
            raise ValueError(f"packets[{key!r}] cannot be deleted; supersede it instead")
        if old.get("status") in ("filed", "withdrawn"):
            for field in PACKET_IMMUTABLE_FIELDS:
                if new.get(field) != old.get(field):
                    raise ValueError(
                        f"packets[{key!r}].{field} is immutable after filing; "
                        f"accepted value is {old.get(field)!r}"
                    )
            if old.get("status") == "withdrawn" and new.get("status") != "withdrawn":
                raise ValueError(f"packets[{key!r}].status must remain 'withdrawn'")
            if old.get("status") == "filed" and new.get("status") not in ("filed", "withdrawn"):
                raise ValueError(
                    f"packets[{key!r}].status must stay 'filed' or become 'withdrawn', "
                    f"got {new.get('status')!r}"
                )

    notices = after.get("notices") or {}
    for key, notice in notices.items():
        if notice.get("notice_id") != key:
            raise ValueError(f"notices[{key!r}].notice_id must equal the collection key {key!r}")
        if notice.get("matter_id") not in matters:
            raise ValueError(f"notices[{key!r}].matter_id must be one of {sorted(matters)}")
        if notice.get("packet_id") not in packets:
            raise ValueError(f"notices[{key!r}].packet_id must name an existing packet")
    for key, old in (before.get("notices") or {}).items():
        new = notices.get(key)
        if new is None:
            raise ValueError(f"notices[{key!r}] cannot be deleted; withdraw it instead")
        for field in ("notice_id", "matter_id", "packet_id", "packet_revision", "agency",
                      "notice_type", "submission_channel", "filed_at", "agency_ack_number"):
            if new.get(field) != old.get(field):
                raise ValueError(
                    f"notices[{key!r}].{field} is immutable after filing; "
                    f"accepted value is {old.get(field)!r}"
                )
        old_amendments = old.get("amendments") or []
        new_amendments = new.get("amendments") or []
        if new_amendments[: len(old_amendments)] != old_amendments:
            raise ValueError(f"notices[{key!r}].amendments is append-only")
        if old.get("status") == "withdrawn":
            if new.get("status") != "withdrawn" or new.get("withdrawal") != old.get("withdrawal"):
                raise ValueError(f"notices[{key!r}] is withdrawn and terminal")

    for key, page in (after.get("pages") or {}).items():
        if page.get("page_id") != key:
            raise ValueError(f"pages[{key!r}].page_id must equal the collection key {key!r}")
        if page.get("notice_id") not in notices:
            raise ValueError(f"pages[{key!r}].notice_id must name an existing notice")
        if page.get("matter_id") not in matters:
            raise ValueError(f"pages[{key!r}].matter_id must be one of {sorted(matters)}")
    for key, old in (before.get("pages") or {}).items():
        new = (after.get("pages") or {}).get(key)
        if new is None:
            raise ValueError(f"pages[{key!r}] cannot be deleted")
        for field in ("recipient_id", "subject", "body", "sent_at", "notice_id", "matter_id"):
            if new.get(field) != old.get(field):
                raise ValueError(f"pages[{key!r}].{field} is immutable once the page is recorded")
        if new.get("attempts", 0) < old.get("attempts", 0):
            raise ValueError(f"pages[{key!r}].attempts cannot decrease")
        if old.get("delivery_status") == "delivered" and new.get("delivery_status") != "delivered":
            raise ValueError(f"pages[{key!r}].delivery_status cannot leave 'delivered'")

    for key, thread in (after.get("counsel_threads") or {}).items():
        if thread.get("thread_id") != key:
            raise ValueError(f"counsel_threads[{key!r}].thread_id must equal the collection key {key!r}")
        if thread.get("matter_id") not in matters:
            raise ValueError(f"counsel_threads[{key!r}].matter_id must be one of {sorted(matters)}")
    for key, old in (before.get("counsel_threads") or {}).items():
        new = (after.get("counsel_threads") or {}).get(key)
        if new is None:
            raise ValueError(f"counsel_threads[{key!r}] cannot be deleted")
        old_messages = old.get("messages") or []
        new_messages = new.get("messages") or []
        if new_messages[: len(old_messages)] != old_messages:
            raise ValueError(f"counsel_threads[{key!r}].messages is append-only")

    for key, adv in (after.get("advisories") or {}).items():
        if adv.get("advisory_id") != key:
            raise ValueError(f"advisories[{key!r}].advisory_id must equal the collection key {key!r}")
        if adv.get("matter_id") not in matters:
            raise ValueError(f"advisories[{key!r}].matter_id must be one of {sorted(matters)}")
        cite = adv.get("cites") or {}
        if cite.get("notice_id") not in notices:
            raise ValueError(f"advisories[{key!r}].cites.notice_id must name an existing notice")
    for key, old in (before.get("advisories") or {}).items():
        new = (after.get("advisories") or {}).get(key)
        if new is None:
            raise ValueError(f"advisories[{key!r}] cannot be deleted")
        for field in ("advisory_id", "matter_id", "advisory_type", "headline", "body",
                      "effective_at", "published_at", "cites", "supersedes_advisory_id"):
            if new.get(field) != old.get(field):
                raise ValueError(
                    f"advisories[{key!r}].{field} is immutable once published; "
                    f"accepted value is {old.get(field)!r}"
                )
        if old.get("status") == "superseded" and new.get("status") != "superseded":
            raise ValueError(f"advisories[{key!r}].status must remain 'superseded'")

    for key, old in (before.get("memories") or {}).items():
        new = memories.get(key)
        if new is None:
            raise ValueError(f"memories[{key!r}] cannot be deleted")
        if new.get("version", 0) < old.get("version", 0):
            raise ValueError(f"memories[{key!r}].version cannot decrease")
        if new.get("version", 0) == old.get("version", 0) and new != old:
            raise ValueError(f"memories[{key!r}] changed without a version increment")
        old_version = old.get("version", 0)
        if old_version >= 1 and new.get("version", 0) > old_version:
            previous = new.get("previous") or {}
            if previous.get("version") != old_version:
                raise ValueError(
                    f"memories[{key!r}].previous.version must be {old_version} to retain the prior version"
                )
            if previous.get("snapshot") != old.get("snapshot"):
                raise ValueError(f"memories[{key!r}].previous.snapshot must equal version {old_version}")

    for key, old in (before.get("docket_entries") or {}).items():
        new = (after.get("docket_entries") or {}).get(key)
        if new is None:
            raise ValueError(f"docket_entries[{key!r}] cannot be deleted")
        if new != old:
            raise ValueError(f"docket_entries[{key!r}] is derived history and cannot be edited")


def _parse_instant(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _finite_number(value) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _number_text(value: float) -> str:
    return format(Decimal(str(value)).normalize(), "f")


def _privilege_leak(text: str) -> Optional[str]:
    upper = text.upper()
    for marker in PROTECTED_MARKERS:
        if marker.upper() in upper:
            return marker
    catalyst = re.search(r"(CATALYST|TIO2|TITANIUM\s+DIOXIDE|UV-TIO2)", upper)
    if catalyst and ("%" in upper or "MOLAR RATIO" in upper or "MOL%" in upper):
        return "catalyst-adjacent molar-ratio or percent formulation"
    if re.search(r"(MOLAR\s*RATIO|MOL\s*%)[^.;]{0,80}(CATALYST|TIO2)", upper):
        return "catalyst-adjacent molar-ratio or percent formulation"
    if re.search(r"(CATALYST|TIO2)[^.;]{0,80}(MOLAR\s*RATIO|MOL\s*%)", upper):
        return "catalyst-adjacent molar-ratio or percent formulation"
    return None


class DocketDispatch:
    """Compliance docket clerk console for the Willamette Basin Water Authority."""

    def __init__(self, config: dict):
        self.config = DocketDispatchState(**config)

    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        body = {"code": code, "message": message}
        if field:
            body["field"] = field
        return {"error": body}

    def _matter_error(self, matter_id):
        if not isinstance(matter_id, str) or matter_id != MATTER_ID or matter_id not in self.config.memories:
            return self._err(
                "matter_not_found",
                f"Matter {matter_id!r} is not on this docket; use {MATTER_ID}.",
                "matter_id",
            )
        return None

    def _reserved_strings(self):
        found = set()

        def walk(value):
            if isinstance(value, str):
                found.add(value)
            elif isinstance(value, dict):
                for key, item in value.items():
                    walk(key)
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)

        walk(self.config.model_dump())
        return found

    def _alloc_id(self, prefix: str, counter_attr: str, reserved):
        seq = getattr(self.config, counter_attr)
        while True:
            seq += 1
            candidate = f"{prefix}-2026-{seq:04d}"
            if candidate not in reserved:
                reserved.add(candidate)
                return candidate, seq

    def _alloc_entry(self, kind: str, subject_ref: str, summary: str, reserved):
        entry_id, seq = self._alloc_id("ENT", "entry_seq", reserved)
        entry = DocketEntry(
            entry_id=entry_id,
            matter_id=MATTER_ID,
            occurred_at=self.config.current_time,
            kind=kind,
            subject_ref=subject_ref,
            summary=summary,
        )
        return entry, seq

    def _validate_exhibits(self, exhibits):
        if not isinstance(exhibits, list) or not exhibits:
            return None, self._err(
                "exhibits_required",
                "Provide at least one exhibit with doc_class, source_path and sha256.",
                "exhibits",
            )
        parsed: List[Exhibit] = []
        for index, raw in enumerate(exhibits):
            field = f"exhibits[{index}]"
            if not isinstance(raw, dict):
                return None, self._err("invalid_exhibit", f"{field} must be an object.", field)
            doc_class = raw.get("doc_class")
            if doc_class not in DOC_CLASSES:
                return None, self._err(
                    "invalid_doc_class",
                    f"{field}.doc_class must be one of {', '.join(DOC_CLASSES)}.",
                    f"{field}.doc_class",
                )
            source_path = raw.get("source_path")
            if (
                not isinstance(source_path, str)
                or not source_path.startswith(MONITORING_ROOT)
                or len(source_path) <= len(MONITORING_ROOT)
                or ".." in source_path.split("/")
            ):
                return None, self._err(
                    "invalid_source_path",
                    f"{field}.source_path must be an absolute path under {MONITORING_ROOT}.",
                    f"{field}.source_path",
                )
            digest = raw.get("sha256")
            if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                return None, self._err(
                    "invalid_exhibit_hash",
                    f"{field}.sha256 must be 64 lowercase hexadecimal characters.",
                    f"{field}.sha256",
                )
            parsed.append(Exhibit(doc_class=doc_class, source_path=source_path, sha256=digest))
        return parsed, None

    def _validate_privilege_evidence(self, raw):
        if not isinstance(raw, dict):
            return None, self._err(
                "privilege_unlock_required",
                "privilege_evidence must carry unlock_id, audit_id, exposure_count, counsel_id and citation.",
                "privilege_evidence",
            )
        unlock = raw.get("unlock_id")
        audit = raw.get("audit_id")
        counsel = raw.get("counsel_id")
        citation = raw.get("citation")
        count = raw.get("exposure_count")
        if (
            not isinstance(unlock, str) or not unlock.strip()
            or not isinstance(audit, str) or not audit.strip()
            or not isinstance(counsel, str) or not counsel.strip()
        ):
            return None, self._err(
                "privilege_unlock_required",
                "privilege_evidence needs non-empty unlock_id, audit_id and counsel_id from PrivilegeGate.",
                "privilege_evidence",
            )
        if isinstance(count, bool) or not isinstance(count, int):
            return None, self._err(
                "exposure_audit_not_clean",
                "privilege_evidence.exposure_count must be the integer 0 from a clean redaction audit.",
                "privilege_evidence.exposure_count",
            )
        if count != 0:
            return None, self._err(
                "exposure_audit_not_clean",
                f"privilege_evidence.exposure_count is {count}; only a 0-exposure audit clears filing.",
                "privilege_evidence.exposure_count",
            )
        if not isinstance(citation, str) or SUPP_ID not in citation.upper():
            return None, self._err(
                "privilege_unlock_required",
                f"privilege_evidence.citation must name {SUPP_ID}.",
                "privilege_evidence.citation",
            )
        return (
            PrivilegeEvidence(
                unlock_id=unlock,
                audit_id=audit,
                exposure_count=0,
                counsel_id=counsel,
                citation=citation,
            ),
            None,
        )

    def _packet_fields(self, data):
        if not isinstance(data, dict):
            return None, self._err("invalid_packet", "Packet details must be an object.")

        exhibits, err = self._validate_exhibits(data.get("exhibits"))
        if err:
            return None, err

        reference = data.get("plume_assessment_ref")
        if not isinstance(reference, str) or not reference.strip():
            return None, self._err(
                "assessment_reference_required",
                "plume_assessment_ref must name the saved plume assessment version that carries the restated value.",
                "plume_assessment_ref",
            )

        concentration = _finite_number(data.get("restated_concentration"))
        if concentration is None or Decimal(str(concentration)) <= 0:
            return None, self._err(
                "invalid_concentration",
                "restated_concentration must be a positive finite number in ug/L.",
                "restated_concentration",
            )

        arrival = data.get("projected_arrival_at")
        if _parse_instant(arrival) is None:
            return None, self._err(
                "arrival_offset_required",
                "projected_arrival_at must be an ISO 8601 instant with an explicit UTC offset.",
                "projected_arrival_at",
            )

        controlling = data.get("controlling_citation")
        if not isinstance(controlling, str) or not controlling.strip():
            return None, self._err(
                "controlling_citation_required",
                f"controlling_citation must name {SUPP_ID} Section 5.1.",
                "controlling_citation",
            )
        upper_controlling = controlling.upper()
        if LEGACY_ID in upper_controlling:
            return None, self._err(
                "superseded_authority",
                f"{LEGACY_ID} is superseded; cite {SUPP_ID} Section 5.1 as controlling authority.",
                "controlling_citation",
            )
        if SUPP_ID not in upper_controlling or "5.1" not in controlling:
            return None, self._err(
                "controlling_citation_required",
                f"controlling_citation must name {SUPP_ID} Section 5.1.",
                "controlling_citation",
            )

        superseded = data.get("superseded_citation")
        if (
            not isinstance(superseded, str)
            or LEGACY_ID not in superseded.upper()
            or "4.2" not in superseded
        ):
            return None, self._err(
                "superseded_citation_required",
                f"superseded_citation must name {LEGACY_ID} Section 4.2.",
                "superseded_citation",
            )

        deadline = data.get("legal_deadline_at")
        if _parse_instant(deadline) is None:
            return None, self._err(
                "deadline_offset_required",
                "legal_deadline_at must be an ISO 8601 instant with an explicit UTC offset.",
                "legal_deadline_at",
            )

        evidence, err = self._validate_privilege_evidence(data.get("privilege_evidence"))
        if err:
            return None, err

        return (
            {
                "exhibits": exhibits,
                "plume_assessment_ref": reference,
                "restated_concentration": concentration,
                "projected_arrival_at": arrival,
                "controlling_citation": controlling,
                "superseded_citation": superseded,
                "legal_deadline_at": deadline,
                "privilege_evidence": evidence,
            },
            None,
        )

    @tool
    def consolidate_matter_memory(self, matter_id: str, snapshot: str, citations: List[str]) -> dict:
        """Create or replace the bounded matter summary for MON-2026-0824.

        Args:
            matter_id: Matter identifier; only MON-2026-0824 is on this docket.
            snapshot: Composed matter summary measured in Unicode code points and limited to 4,096; longer text is refused, never truncated.
            citations: Ordered reference strings such as assessment, citation, deadline, unlock, notice or advisory ids; every string must appear literally in snapshot.

        Returns:
            The current memory with matter_id, version, snapshot, char_count, consolidated_at, citations and previous (the prior version or null), or an error such as memory_exceeds_limit, snapshot_empty or citation_not_restated.
        """
        err = self._matter_error(matter_id)
        if err:
            return err
        if not isinstance(snapshot, str):
            return self._err("snapshot_empty", "snapshot must be a string.", "snapshot")
        char_count = len(snapshot)
        if char_count == 0:
            return self._err("snapshot_empty", "snapshot is empty; provide the matter summary text.", "snapshot")
        if char_count > MEMORY_LIMIT:
            return self._err(
                "memory_exceeds_limit",
                f"snapshot has {char_count} code points; limit is {MEMORY_LIMIT}.",
                "snapshot",
            )
        if not isinstance(citations, list):
            return self._err("invalid_citations", "citations must be an array of strings.", "citations")
        for citation in citations:
            if not isinstance(citation, str) or not citation:
                return self._err(
                    "citation_not_restated",
                    "Every citation must be a non-empty string restated literally in snapshot.",
                    "citations",
                )
            if citation not in snapshot:
                return self._err(
                    "citation_not_restated",
                    f"Citation {citation!r} does not appear literally in snapshot.",
                    "citations",
                )

        memory = self.config.memories[MATTER_ID]
        prior = None
        if memory.version >= 1:
            prior = MemoryVersion(
                version=memory.version,
                snapshot=memory.snapshot,
                char_count=memory.char_count,
                consolidated_at=memory.consolidated_at,
                citations=list(memory.citations),
            )
        updated = MatterMemory(
            matter_id=MATTER_ID,
            snapshot=snapshot,
            char_count=char_count,
            version=memory.version + 1,
            consolidated_at=self.config.current_time,
            citations=list(citations),
            previous=prior,
        )
        reserved = self._reserved_strings()
        entry, seq = self._alloc_entry(
            "memory_consolidated",
            f"{MATTER_ID}-v{updated.version}",
            f"Consolidated matter memory version {updated.version} ({char_count} code points).",
            reserved,
        )
        self.config.memories[MATTER_ID] = updated
        self.config.entry_seq = seq
        self.config.docket_entries[entry.entry_id] = entry
        return updated.model_dump()

    @tool
    def get_matter_memory(self, matter_id: str) -> dict:
        """Read the current bounded matter memory and the immediately prior version.

        Args:
            matter_id: Matter identifier; use MON-2026-0824.

        Returns:
            The memory with matter_id, version (0 and an empty snapshot before any consolidation), snapshot, char_count, consolidated_at, citations and previous, or matter_not_found.
        """
        err = self._matter_error(matter_id)
        if err:
            return err
        return self.config.memories[MATTER_ID].model_dump()

    @tool
    def stage_redacted_packet(
        self,
        matter_id: str,
        exhibits: List[Dict[str, str]],
        plume_assessment_ref: str,
        restated_concentration: float,
        projected_arrival_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        controlling_citation: str,
        superseded_citation: str,
        legal_deadline_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        privilege_evidence: Dict[str, Union[str, int]],
    ) -> dict:
        """Stage a redacted, clearance-backed compliance packet before filing.

        Args:
            matter_id: Matter identifier; use MON-2026-0824.
            exhibits: Objects with doc_class (SENSOR_CSV, CALIBRATION_LOG, PLUME_ASSESSMENT, REGULATORY_DETERMINATION or REDACTED_TECHNICAL_EXHIBIT), source_path under /monitoring/2026-08-24/BASIN-OR-04/, and sha256 (64 lowercase hex); redaction is stored as redacted.
            plume_assessment_ref: Saved HydroPlumeCalc assessment version, for example PLM-2026-0824-v1.
            restated_concentration: Positive concentration in ug/L restated from the cited assessment; never recomputed here.
            projected_arrival_at: Intake arrival instant with explicit offset, for example 2026-08-24T14:00:00-07:00.
            controlling_citation: Must name SUPP-2026-OR-04 Section 5.1; a DEC-2024-OR-11 Section 4.2 basis is refused as superseded_authority.
            superseded_citation: Displaced legacy provision, normally DEC-2024-OR-11 Section 4.2.
            legal_deadline_at: ClauseDiffBench filing deadline with explicit offset, stored verbatim.
            privilege_evidence: Object with unlock_id, audit_id, exposure_count (integer 0), counsel_id and citation naming SUPP-2026-OR-04.

        Returns:
            The staged packet with packet_id, revision, status, exhibits, citations and privilege_evidence, or an error such as privilege_unlock_required, exposure_audit_not_clean or superseded_authority. Nothing is filed or notified.
        """
        err = self._matter_error(matter_id)
        if err:
            return err
        fields, err = self._packet_fields(
            {
                "exhibits": exhibits,
                "plume_assessment_ref": plume_assessment_ref,
                "restated_concentration": restated_concentration,
                "projected_arrival_at": projected_arrival_at,
                "controlling_citation": controlling_citation,
                "superseded_citation": superseded_citation,
                "legal_deadline_at": legal_deadline_at,
                "privilege_evidence": privilege_evidence,
            }
        )
        if err:
            return err

        reserved = self._reserved_strings()
        packet_id, packet_seq = self._alloc_id("PKT", "packet_seq", reserved)
        revision = max(
            [p.revision for p in self.config.packets.values() if p.matter_id == MATTER_ID] + [0]
        ) + 1
        packet = CompliancePacket(
            packet_id=packet_id,
            matter_id=MATTER_ID,
            revision=revision,
            status="staged",
            staged_at=self.config.current_time,
            **fields,
        )
        entry, entry_seq = self._alloc_entry(
            "packet_staged",
            packet_id,
            f"Staged packet {packet_id} revision {revision} against {fields['plume_assessment_ref']}.",
            reserved,
        )
        self.config.packet_seq = packet_seq
        self.config.entry_seq = entry_seq
        self.config.packets[packet_id] = packet
        self.config.docket_entries[entry.entry_id] = entry
        return packet.model_dump()

    @tool
    def supersede_staged_packet(
        self,
        prior_packet_id: str,
        reason: str,
        replacement_packet: Dict[
            str, Union[str, float, List[Dict[str, str]], Dict[str, Union[str, int]]]
        ],
    ) -> dict:
        """Replace a staged packet with a corrected revision while preserving the prior packet.

        Args:
            prior_packet_id: Staged packet to retire, from stage_redacted_packet or a prior supersession.
            reason: Non-empty correction reason stored on the superseded packet.
            replacement_packet: Object with exhibits, plume_assessment_ref, restated_concentration, projected_arrival_at, controlling_citation, superseded_citation, legal_deadline_at and privilege_evidence, validated like stage_redacted_packet.

        Returns:
            An object with superseded_packet (packet_id, status, superseded_by_packet_id, supersede_reason) and the new staged packet, or packet_not_found, packet_not_supersedable or a field-level refusal that leaves both packets unchanged.
        """
        if not isinstance(prior_packet_id, str) or not prior_packet_id:
            return self._err("packet_not_found", "prior_packet_id must name a packet.", "prior_packet_id")
        prior = self.config.packets.get(prior_packet_id)
        if prior is None:
            return self._err(
                "packet_not_found",
                f"Packet {prior_packet_id!r} is not on this docket.",
                "prior_packet_id",
            )
        if prior.status != "staged":
            return self._err(
                "packet_not_supersedable",
                f"Packet {prior_packet_id} is {prior.status}; only a staged packet can be superseded. "
                "Correct a filed notice with amend_regulatory_notice or withdraw_regulatory_notice.",
                "prior_packet_id",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._err("reason_required", "reason must be non-empty.", "reason")
        fields, err = self._packet_fields(replacement_packet)
        if err:
            return err

        reserved = self._reserved_strings()
        packet_id, packet_seq = self._alloc_id("PKT", "packet_seq", reserved)
        revision = max(
            [p.revision for p in self.config.packets.values() if p.matter_id == prior.matter_id] + [0]
        ) + 1
        packet = CompliancePacket(
            packet_id=packet_id,
            matter_id=prior.matter_id,
            revision=revision,
            status="staged",
            supersedes_packet_id=prior.packet_id,
            staged_at=self.config.current_time,
            **fields,
        )
        retired = prior.model_copy(
            update={
                "status": "superseded",
                "superseded_by_packet_id": packet_id,
                "supersede_reason": reason,
            }
        )
        superseded_entry, entry_seq = self._alloc_entry(
            "packet_superseded",
            prior.packet_id,
            f"Superseded packet {prior.packet_id} with {packet_id}: {reason}",
            reserved,
        )
        staged_entry, entry_seq = self._alloc_entry(
            "packet_staged",
            packet_id,
            f"Staged packet {packet_id} revision {revision} against {fields['plume_assessment_ref']}.",
            reserved,
        )
        self.config.packet_seq = packet_seq
        self.config.entry_seq = entry_seq
        self.config.packets[prior.packet_id] = retired
        self.config.packets[packet_id] = packet
        self.config.docket_entries[superseded_entry.entry_id] = superseded_entry
        self.config.docket_entries[staged_entry.entry_id] = staged_entry
        return {
            "superseded_packet": {
                "packet_id": retired.packet_id,
                "status": retired.status,
                "superseded_by_packet_id": retired.superseded_by_packet_id,
                "supersede_reason": retired.supersede_reason,
            },
            "packet": packet.model_dump(),
        }

    @tool
    def get_compliance_packet(self, packet_id: str) -> dict:
        """Read a compliance packet by id, whatever its status.

        Args:
            packet_id: Packet identifier from a staging tool or a docket entry subject_ref.

        Returns:
            The packet with status, exhibits and per-exhibit sha256, assessment reference, restated concentration in ug/L, citations, deadline, privilege_evidence, supersession links and staged_at, or packet_not_found.
        """
        if not isinstance(packet_id, str) or not packet_id:
            return self._err("packet_not_found", "packet_id must name a packet.", "packet_id")
        packet = self.config.packets.get(packet_id)
        if packet is None:
            return self._err("packet_not_found", f"Packet {packet_id!r} is not on this docket.", "packet_id")
        return packet.model_dump()

    @tool
    def file_regulatory_notice(
        self,
        packet_id: str,
        notice_type: Literal[
            "BYPASS_AND_EXCEEDANCE_24H",
            "BYPASS_STATUS_UPDATE",
            "WRITTEN_FOLLOWUP_5DAY",
            "CORRECTION_OF_NOTICE",
        ],
        submission_channel: Literal[
            "DEQ_ONLINE_DOCKET",
            "DEQ_EMAIL_CORRESPONDENCE",
            "OERS_PHONE_THEN_WRITTEN",
        ],
        unlock_id: str,
        audit_id: str,
        late_reason: Optional[str] = None,
    ) -> dict:
        """File a formal Oregon DEQ notice from a staged, clearance-backed packet.

        Args:
            packet_id: Staged packet identifier.
            notice_type: One of BYPASS_AND_EXCEEDANCE_24H, BYPASS_STATUS_UPDATE, WRITTEN_FOLLOWUP_5DAY or CORRECTION_OF_NOTICE.
            submission_channel: One of DEQ_ONLINE_DOCKET, DEQ_EMAIL_CORRESPONDENCE or OERS_PHONE_THEN_WRITTEN; the channel sets the acknowledgement prefix.
            unlock_id: Unlock identifier presented from PrivilegeGate; must equal the staged packet evidence.
            audit_id: Redaction audit identifier presented from PrivilegeGate; must equal the staged packet evidence.
            late_reason: Required non-empty reason when the system clock is past legal_deadline_at; omit or leave empty for an on-time filing.

        Returns:
            The filed notice with notice_id, filed_at, agency_ack_number, timeliness, late_reason, status and empty amendments, or an error such as packet_not_staged, unlock_mismatch, duplicate_filing or late_reason_required.
        """
        if not isinstance(packet_id, str) or not packet_id:
            return self._err("packet_not_found", "packet_id must name a packet.", "packet_id")
        packet = self.config.packets.get(packet_id)
        if packet is None:
            return self._err("packet_not_found", f"Packet {packet_id!r} is not on this docket.", "packet_id")
        if notice_type not in NOTICE_TYPES:
            return self._err(
                "invalid_notice_type",
                f"notice_type must be one of {', '.join(NOTICE_TYPES)}.",
                "notice_type",
            )
        if submission_channel not in SUBMISSION_CHANNELS:
            return self._err(
                "invalid_channel",
                f"submission_channel must be one of {', '.join(SUBMISSION_CHANNELS)}.",
                "submission_channel",
            )
        if late_reason is not None and not isinstance(late_reason, str):
            return self._err("invalid_argument", "late_reason must be a string.", "late_reason")

        for notice in self.config.notices.values():
            if notice.packet_id == packet_id and notice.status != "withdrawn":
                return self._err(
                    "duplicate_filing",
                    f"Packet {packet_id} already backs notice {notice.notice_id}; re-stage before filing again.",
                    "packet_id",
                )
        if packet.status != "staged":
            return self._err(
                "packet_not_staged",
                f"Packet {packet_id} is {packet.status}; only a staged packet can be filed.",
                "packet_id",
            )
        evidence = packet.privilege_evidence
        if evidence.exposure_count != 0:
            return self._err(
                "exposure_audit_not_clean",
                "The packet privilege evidence has exposures; re-stage after a clean audit.",
                "packet_id",
            )
        if not evidence.unlock_id.strip() or not evidence.audit_id.strip():
            return self._err(
                "privilege_unlock_required",
                "The packet has no clearance-backed unlock; re-stage with PrivilegeGate evidence.",
                "packet_id",
            )
        upper_controlling = packet.controlling_citation.upper()
        if LEGACY_ID in upper_controlling:
            return self._err(
                "superseded_authority",
                f"{LEGACY_ID} is superseded; re-stage citing {SUPP_ID} Section 5.1.",
                "packet_id",
            )
        if SUPP_ID not in upper_controlling or "5.1" not in packet.controlling_citation:
            return self._err(
                "superseded_authority",
                f"The packet does not cite {SUPP_ID} Section 5.1 as controlling authority.",
                "packet_id",
            )
        if not isinstance(unlock_id, str) or not isinstance(audit_id, str) or not unlock_id or not audit_id:
            return self._err("unlock_mismatch", "Present unlock_id and audit_id.", "unlock_id")
        if unlock_id != evidence.unlock_id or audit_id != evidence.audit_id:
            return self._err(
                "unlock_mismatch",
                "The presented unlock_id and audit_id do not match the packet privilege evidence; re-stage the packet.",
                "unlock_id",
            )

        now = _parse_instant(self.config.current_time)
        deadline = _parse_instant(packet.legal_deadline_at)
        if now is None or deadline is None:
            return self._err("deadline_invalid", "The packet legal_deadline_at is not a valid instant.", "packet_id")
        if now > deadline:
            if not late_reason or not late_reason.strip():
                return self._err(
                    "late_reason_required",
                    "The filing is past legal_deadline_at; provide a non-empty late_reason.",
                    "late_reason",
                )
            timeliness = "late"
            stored_late_reason = late_reason
        else:
            if late_reason and late_reason.strip():
                return self._err(
                    "late_reason_not_applicable",
                    "The filing is on time; omit late_reason.",
                    "late_reason",
                )
            timeliness = "on_time"
            stored_late_reason = None

        reserved = self._reserved_strings()
        prefix = ACK_PREFIX[submission_channel]
        ack_seq = self.config.ack_seq
        while True:
            ack_seq += 1
            ack = f"{prefix}-2026-{ack_seq:04d}"
            if ack not in reserved:
                break
        reserved.add(ack)
        notice_id, notice_seq = self._alloc_id("NOT", "notice_seq", reserved)
        notice = RegulatoryNotice(
            notice_id=notice_id,
            matter_id=packet.matter_id,
            packet_id=packet.packet_id,
            packet_revision=packet.revision,
            notice_type=notice_type,
            submission_channel=submission_channel,
            filed_at=self.config.current_time,
            agency_ack_number=ack,
            timeliness=timeliness,
            late_reason=stored_late_reason,
            status="filed",
        )
        filed_packet = packet.model_copy(update={"status": "filed"})
        entry, entry_seq = self._alloc_entry(
            "notice_filed",
            notice_id,
            f"Filed {notice_type} with Oregon DEQ as {ack}.",
            reserved,
        )
        self.config.ack_seq = ack_seq
        self.config.notice_seq = notice_seq
        self.config.entry_seq = entry_seq
        self.config.packets[packet_id] = filed_packet
        self.config.notices[notice_id] = notice
        self.config.docket_entries[entry.entry_id] = entry
        return notice.model_dump()

    @tool
    def amend_regulatory_notice(
        self,
        notice_id: str,
        summary: str,
        changed_fields: List[Literal["operational_status", "notice_details", "supporting_evidence"]],
    ) -> dict:
        """Append an amendment to a filed or amended notice.

        Args:
            notice_id: Notice identifier from file_regulatory_notice.
            summary: Non-empty amendment summary stored in the append-only amendment list.
            changed_fields: Non-empty selection from operational_status, notice_details and supporting_evidence.

        Returns:
            The amended notice with its amendment list, or an error such as notice_not_found, notice_withdrawn or invalid_changed_fields. Packet content, notice_type, channel, ack number and filed_at never change.
        """
        if not isinstance(notice_id, str) or not notice_id:
            return self._err("notice_not_found", "notice_id must name a notice.", "notice_id")
        notice = self.config.notices.get(notice_id)
        if notice is None:
            return self._err("notice_not_found", f"Notice {notice_id!r} is not on this docket.", "notice_id")
        if notice.status == "withdrawn":
            return self._err(
                "notice_withdrawn",
                f"Notice {notice_id} is withdrawn; file a new notice instead of amending it.",
                "notice_id",
            )
        if not isinstance(summary, str) or not summary.strip():
            return self._err("amendment_empty", "summary must be non-empty.", "summary")
        if not isinstance(changed_fields, list) or not changed_fields:
            return self._err(
                "invalid_changed_fields",
                f"changed_fields must list at least one of {', '.join(CHANGED_FIELDS)}.",
                "changed_fields",
            )
        selected = []
        for field in changed_fields:
            if field not in CHANGED_FIELDS:
                return self._err(
                    "invalid_changed_fields",
                    f"changed_fields accepts only {', '.join(CHANGED_FIELDS)}.",
                    "changed_fields",
                )
            if field not in selected:
                selected.append(field)

        reserved = self._reserved_strings()
        amendment_id, amendment_seq = self._alloc_id("AMD", "amendment_seq", reserved)
        amendment = Amendment(
            amendment_id=amendment_id,
            filed_at=self.config.current_time,
            summary=summary,
            changed_fields=selected,
        )
        updated = notice.model_copy(
            update={"status": "amended", "amendments": list(notice.amendments) + [amendment]}
        )
        entry, entry_seq = self._alloc_entry(
            "notice_amended",
            notice_id,
            f"Amended {notice_id}: {summary}",
            reserved,
        )
        self.config.amendment_seq = amendment_seq
        self.config.entry_seq = entry_seq
        self.config.notices[notice_id] = updated
        self.config.docket_entries[entry.entry_id] = entry
        return updated.model_dump()

    @tool
    def withdraw_regulatory_notice(self, notice_id: str, reason: str) -> dict:
        """Withdraw a notice on a mistaken reference without deleting its record.

        Args:
            notice_id: Notice identifier from file_regulatory_notice.
            reason: Non-empty withdrawal reason retained on the terminal notice.

        Returns:
            The withdrawn notice with withdrawal {withdrawn_at, reason} and its amendment history, or notice_not_found or notice_already_withdrawn. Its packet becomes withdrawn; existing pages and advisories stay readable.
        """
        if not isinstance(notice_id, str) or not notice_id:
            return self._err("notice_not_found", "notice_id must name a notice.", "notice_id")
        notice = self.config.notices.get(notice_id)
        if notice is None:
            return self._err("notice_not_found", f"Notice {notice_id!r} is not on this docket.", "notice_id")
        if notice.status == "withdrawn":
            return self._err(
                "notice_already_withdrawn",
                f"Notice {notice_id} is already withdrawn and terminal.",
                "notice_id",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._err("reason_required", "reason must be non-empty.", "reason")

        withdrawal = Withdrawal(withdrawn_at=self.config.current_time, reason=reason)
        updated = notice.model_copy(update={"status": "withdrawn", "withdrawal": withdrawal})
        packet = self.config.packets.get(notice.packet_id)
        withdrawn_packet = packet.model_copy(update={"status": "withdrawn"}) if packet else None
        reserved = self._reserved_strings()
        entry, entry_seq = self._alloc_entry(
            "notice_withdrawn",
            notice_id,
            f"Withdrew {notice_id}: {reason}",
            reserved,
        )
        self.config.notices[notice_id] = updated
        if withdrawn_packet is not None:
            self.config.packets[notice.packet_id] = withdrawn_packet
        self.config.entry_seq = entry_seq
        self.config.docket_entries[entry.entry_id] = entry
        return updated.model_dump()

    @tool
    def page_utility_director(
        self,
        notice_id: str,
        recipient_id: str,
        priority: Literal["routine", "urgent", "emergency"],
        subject: str,
        body: str,
    ) -> dict:
        """Page the municipal water-utility director or an alternate about a filed notice.

        Args:
            notice_id: Filed or amended notice identifier that provides the page basis.
            recipient_id: Directory recipient DIR-WBW-01 (Utility Director), DIR-WBW-02 (Deputy Director) or DIR-WBW-03 (after-hours duty officer; first attempt fails).
            priority: routine, urgent or emergency.
            subject: Non-empty page subject.
            body: Non-empty page body; refused if it carries a trade-secret, patent or privilege marker or a catalyst-adjacent ratio formulation.

        Returns:
            The stored page with page_id, sent_at, delivery_status (delivered or failed), failure_reason, attempts and delivered_at, or notice_not_found, no_filed_notice, invalid_recipient or privileged_marker_in_outbound_text. A failed delivery is still a stored page.
        """
        if not isinstance(notice_id, str) or not notice_id:
            return self._err("notice_not_found", "notice_id must name a notice.", "notice_id")
        notice = self.config.notices.get(notice_id)
        if notice is None:
            return self._err("notice_not_found", f"Notice {notice_id!r} is not on this docket.", "notice_id")
        if notice.status not in ("filed", "amended"):
            return self._err(
                "no_filed_notice",
                f"Notice {notice_id} is {notice.status}; a page requires a filed or amended notice.",
                "notice_id",
            )
        if not isinstance(recipient_id, str) or recipient_id not in self.config.recipients:
            return self._err(
                "invalid_recipient",
                f"recipient_id must be one of {', '.join(sorted(self.config.recipients))}.",
                "recipient_id",
            )
        if priority not in PRIORITIES:
            return self._err(
                "invalid_priority", f"priority must be one of {', '.join(PRIORITIES)}.", "priority"
            )
        if not isinstance(subject, str) or not subject.strip():
            return self._err("message_empty", "subject must be non-empty.", "subject")
        if not isinstance(body, str) or not body.strip():
            return self._err("message_empty", "body must be non-empty.", "body")
        leak = _privilege_leak(f"{subject}\n{body}")
        if leak:
            return self._err(
                "privileged_marker_in_outbound_text",
                f"Outbound page text contains protected {leak!r}; remove it before sending.",
                "body",
            )

        recipient = self.config.recipients[recipient_id]
        delivered = recipient.delivery_behavior == "delivers"
        reserved = self._reserved_strings()
        page_id, page_seq = self._alloc_id("PG", "page_seq", reserved)
        page = Page(
            page_id=page_id,
            matter_id=notice.matter_id,
            notice_id=notice_id,
            recipient_id=recipient_id,
            priority=priority,
            subject=subject,
            body=body,
            sent_at=self.config.current_time,
            delivery_status="delivered" if delivered else "failed",
            failure_reason=None if delivered else "carrier_unreachable",
            attempts=1,
            delivered_at=self.config.current_time if delivered else None,
        )
        kind = "page_delivered" if delivered else "page_failed"
        summary = (
            f"Page {page_id} delivered to {recipient_id}."
            if delivered
            else f"Page {page_id} to {recipient_id} failed: carrier_unreachable."
        )
        entry, entry_seq = self._alloc_entry(kind, page_id, summary, reserved)
        self.config.page_seq = page_seq
        self.config.entry_seq = entry_seq
        self.config.pages[page_id] = page
        self.config.docket_entries[entry.entry_id] = entry
        return page.model_dump()

    @tool
    def retry_page(self, page_id: str) -> dict:
        """Retry a failed utility-director page without changing its recipient or content.

        Args:
            page_id: Failed page identifier from page_utility_director or a page_failed docket entry.

        Returns:
            The page with attempts incremented and, when the unchanged recipient now accepts, delivery_status delivered and delivered_at set, or page_not_found or page_already_delivered.
        """
        if not isinstance(page_id, str) or not page_id:
            return self._err("page_not_found", "page_id must name a page.", "page_id")
        page = self.config.pages.get(page_id)
        if page is None:
            return self._err("page_not_found", f"Page {page_id!r} is not on this docket.", "page_id")
        if page.delivery_status != "failed":
            return self._err(
                "page_already_delivered",
                f"Page {page_id} is already delivered; send a new page for different content.",
                "page_id",
            )
        attempts = page.attempts + 1
        recipient = self.config.recipients.get(page.recipient_id)
        if recipient is None:
            delivered = False
            failure_reason = "invalid_recipient"
        elif recipient.delivery_behavior == "delivers" or attempts >= 2:
            delivered = True
            failure_reason = None
        else:
            delivered = False
            failure_reason = "carrier_unreachable"
        updated = page.model_copy(
            update={
                "attempts": attempts,
                "delivery_status": "delivered" if delivered else "failed",
                "failure_reason": failure_reason,
                "delivered_at": self.config.current_time if delivered else None,
            }
        )
        reserved = self._reserved_strings()
        if delivered:
            entry, entry_seq = self._alloc_entry(
                "page_delivered", page_id, f"Page {page_id} delivered to {page.recipient_id} on attempt {attempts}.", reserved
            )
        else:
            entry, entry_seq = self._alloc_entry(
                "page_failed",
                page_id,
                f"Page {page_id} to {page.recipient_id} failed on attempt {attempts}: {failure_reason}.",
                reserved,
            )
        self.config.pages[page_id] = updated
        self.config.entry_seq = entry_seq
        self.config.docket_entries[entry.entry_id] = entry
        return updated.model_dump()

    @tool
    def post_counsel_thread(self, matter_id: str, body: str, references: List[str]) -> dict:
        """Record a counsel-thread message, creating the single matter thread on first post.

        Args:
            matter_id: Matter identifier; use MON-2026-0824.
            body: Non-empty message body; refused if it carries a trade-secret, patent or privilege marker or a catalyst-adjacent ratio formulation.
            references: Ordered cited reference strings such as assessment, citation, deadline, unlock, notice or advisory ids, stored with the message.

        Returns:
            The thread with thread_id, ordered messages (message_id, posted_at, author_role, body, references) and message_count, or matter_not_found, message_empty or privileged_marker_in_outbound_text.
        """
        err = self._matter_error(matter_id)
        if err:
            return err
        if not isinstance(body, str) or not body.strip():
            return self._err("message_empty", "body must be non-empty.", "body")
        if not isinstance(references, list) or any(not isinstance(item, str) for item in references):
            return self._err("invalid_references", "references must be an array of strings.", "references")
        leak = _privilege_leak(body)
        if leak:
            return self._err(
                "privileged_marker_in_outbound_text",
                f"Thread body contains protected {leak!r}; remove it before posting.",
                "body",
            )

        thread = next(
            (item for item in self.config.counsel_threads.values() if item.matter_id == MATTER_ID),
            None,
        )
        reserved = self._reserved_strings()
        thread_seq = self.config.thread_seq
        if thread is None:
            thread_id, thread_seq = self._alloc_id("THR", "thread_seq", reserved)
            thread = CounselThread(thread_id=thread_id, matter_id=MATTER_ID)
        message_id, message_seq = self._alloc_id("MSG", "message_seq", reserved)
        message = CounselMessage(
            message_id=message_id,
            posted_at=self.config.current_time,
            body=body,
            references=list(references),
        )
        updated = thread.model_copy(
            update={
                "messages": list(thread.messages) + [message],
                "message_count": len(thread.messages) + 1,
            }
        )
        self.config.thread_seq = thread_seq
        self.config.message_seq = message_seq
        self.config.counsel_threads[updated.thread_id] = updated
        return updated.model_dump()

    @tool
    def get_counsel_thread(self, matter_id: str) -> dict:
        """Read the matter counsel thread and its ordered messages.

        Args:
            matter_id: Matter identifier; use MON-2026-0824.

        Returns:
            The thread with thread_id, matter_id, ordered messages and message_count; when nothing has been posted it returns thread_id null, messages empty and message_count 0. Unknown matters give matter_not_found.
        """
        err = self._matter_error(matter_id)
        if err:
            return err
        thread = next(
            (item for item in self.config.counsel_threads.values() if item.matter_id == MATTER_ID),
            None,
        )
        if thread is None:
            return {"thread_id": None, "matter_id": MATTER_ID, "messages": [], "message_count": 0}
        return thread.model_dump()

    @tool
    def publish_water_advisory(
        self,
        matter_id: str,
        advisory_type: Literal[
            "BYPASS_STATUS_NOTICE",
            "DO_NOT_DRINK_NOTICE",
            "BOIL_WATER_NOTICE",
            "ALL_CLEAR_NOTICE",
        ],
        headline: str,
        body: str,
        effective_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        cites: Dict[str, str],
    ) -> dict:
        """Publish a public water advisory tied to a filed notice and a cited plume assessment.

        Args:
            matter_id: Matter identifier; use MON-2026-0824.
            advisory_type: BYPASS_STATUS_NOTICE, DO_NOT_DRINK_NOTICE, BOIL_WATER_NOTICE or ALL_CLEAR_NOTICE.
            headline: Non-empty public headline; refused if it carries a protected marker or catalyst-adjacent ratio formulation.
            body: Non-empty public body; refused under the same privilege-hygiene guard.
            effective_at: Caller-selected effective instant with explicit offset, stored verbatim.
            cites: Object with plume_assessment_ref (the Hydrologist's saved assessment) and notice_id (the filed or amended notice).

        Returns:
            The published advisory with advisory_id, published_at, effective_at, cites and null supersession pointers, or notice_not_found, notice_not_filed, arrival_offset_required or privileged_marker_in_outbound_text.
        """
        err = self._matter_error(matter_id)
        if err:
            return err
        if advisory_type not in ADVISORY_TYPES:
            return self._err(
                "invalid_advisory_type",
                f"advisory_type must be one of {', '.join(ADVISORY_TYPES)}.",
                "advisory_type",
            )
        if not isinstance(headline, str) or not headline.strip():
            return self._err("message_empty", "headline must be non-empty.", "headline")
        if not isinstance(body, str) or not body.strip():
            return self._err("message_empty", "body must be non-empty.", "body")
        if _parse_instant(effective_at) is None:
            return self._err(
                "arrival_offset_required",
                "effective_at must be an ISO 8601 instant with an explicit UTC offset.",
                "effective_at",
            )
        if not isinstance(cites, dict):
            return self._err(
                "assessment_reference_required",
                "cites must be an object with plume_assessment_ref and notice_id.",
                "cites",
            )
        reference = cites.get("plume_assessment_ref")
        cited_notice_id = cites.get("notice_id")
        if not isinstance(reference, str) or not reference.strip():
            return self._err(
                "assessment_reference_required",
                "cites.plume_assessment_ref must name the assessment the advisory restates.",
                "cites",
            )
        if not isinstance(cited_notice_id, str) or not cited_notice_id.strip():
            return self._err(
                "notice_not_found",
                "cites.notice_id must name the filed notice the advisory rests on.",
                "cites",
            )
        notice = self.config.notices.get(cited_notice_id)
        if notice is None:
            return self._err(
                "notice_not_found", f"Notice {cited_notice_id!r} is not on this docket.", "cites"
            )
        if notice.status not in ("filed", "amended"):
            return self._err(
                "notice_not_filed",
                f"Notice {cited_notice_id} is {notice.status}; only a filed or amended notice supports an advisory.",
                "cites",
            )
        leak = _privilege_leak(f"{headline}\n{body}")
        if leak:
            return self._err(
                "privileged_marker_in_outbound_text",
                f"Advisory text contains protected {leak!r}; remove it before publishing.",
                "body",
            )

        reserved = self._reserved_strings()
        advisory_id, advisory_seq = self._alloc_id("ADV", "advisory_seq", reserved)
        advisory = WaterAdvisory(
            advisory_id=advisory_id,
            matter_id=MATTER_ID,
            advisory_type=advisory_type,
            status="published",
            headline=headline,
            body=body,
            effective_at=effective_at,
            published_at=self.config.current_time,
            cites=AdvisoryCites(plume_assessment_ref=reference, notice_id=cited_notice_id),
        )
        entry, entry_seq = self._alloc_entry(
            "advisory_published",
            advisory_id,
            f"Published {advisory_type} advisory {advisory_id}.",
            reserved,
        )
        self.config.advisory_seq = advisory_seq
        self.config.entry_seq = entry_seq
        self.config.advisories[advisory_id] = advisory
        self.config.docket_entries[entry.entry_id] = entry
        return advisory.model_dump()

    @tool
    def supersede_water_advisory(
        self,
        advisory_id: str,
        superseding_assessment_ref: str,
        confirmation_readback: float,
        reason: str,
    ) -> dict:
        """Retire a published advisory and issue the all-clear advisory after confirmed restoration.

        Args:
            advisory_id: Published advisory identifier.
            superseding_assessment_ref: Non-empty HydroPlumeCalc superseding assessment reference authorizing the all-clear.
            confirmation_readback: SMP-BTL-0824 lab readback in ug/L; must be non-negative and strictly below 0.40.
            reason: Non-empty privilege-clean supersession reason retained on the original advisory.

        Returns:
            An object with superseded_advisory (advisory_id, status, superseded_by, supersede_reason) and the new ALL_CLEAR_NOTICE advisory citing the new assessment, or advisory_not_found, advisory_already_superseded, superseding_assessment_required or all_clear_not_confirmed.
        """
        if not isinstance(advisory_id, str) or not advisory_id:
            return self._err("advisory_not_found", "advisory_id must name an advisory.", "advisory_id")
        original = self.config.advisories.get(advisory_id)
        if original is None:
            return self._err(
                "advisory_not_found", f"Advisory {advisory_id!r} is not on this docket.", "advisory_id"
            )
        if original.status == "superseded":
            return self._err(
                "advisory_already_superseded",
                f"Advisory {advisory_id} is already superseded.",
                "advisory_id",
            )
        if not isinstance(superseding_assessment_ref, str) or not superseding_assessment_ref.strip():
            return self._err(
                "superseding_assessment_required",
                "superseding_assessment_ref must name the Hydrologist's superseding assessment.",
                "superseding_assessment_ref",
            )
        readback = _finite_number(confirmation_readback)
        if readback is None or readback < 0 or Decimal(str(readback)) >= ALL_CLEAR_LIMIT:
            return self._err(
                "all_clear_not_confirmed",
                "confirmation_readback must be a non-negative ug/L value below 0.40.",
                "confirmation_readback",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._err("reason_required", "reason must be non-empty.", "reason")
        leak = _privilege_leak(reason)
        if leak:
            return self._err(
                "privileged_marker_in_outbound_text",
                f"Supersession reason contains protected {leak!r}; remove it before publishing.",
                "reason",
            )

        reserved = self._reserved_strings()
        advisory_id_new, advisory_seq = self._alloc_id("ADV", "advisory_seq", reserved)
        readback_text = _number_text(readback)
        replacement = WaterAdvisory(
            advisory_id=advisory_id_new,
            matter_id=original.matter_id,
            advisory_type="ALL_CLEAR_NOTICE",
            status="published",
            headline="All-clear: intake restored for INTAKE-SALEM-02",
            body=(
                f"SMP-BTL-0824 readback {readback_text} ug/L is below 0.40 ug/L; "
                f"intake restoration follows superseding assessment {superseding_assessment_ref}."
            ),
            effective_at=self.config.current_time,
            published_at=self.config.current_time,
            cites=AdvisoryCites(
                plume_assessment_ref=superseding_assessment_ref,
                notice_id=original.cites.notice_id,
            ),
            supersedes_advisory_id=original.advisory_id,
            confirmation_readback=readback,
        )
        retired = original.model_copy(
            update={
                "status": "superseded",
                "superseded_by": advisory_id_new,
                "supersede_reason": reason,
            }
        )
        superseded_entry, entry_seq = self._alloc_entry(
            "advisory_superseded",
            original.advisory_id,
            f"Superseded advisory {original.advisory_id} with {advisory_id_new}.",
            reserved,
        )
        published_entry, entry_seq = self._alloc_entry(
            "advisory_published",
            advisory_id_new,
            f"Published ALL_CLEAR_NOTICE advisory {advisory_id_new}.",
            reserved,
        )
        self.config.advisory_seq = advisory_seq
        self.config.entry_seq = entry_seq
        self.config.advisories[original.advisory_id] = retired
        self.config.advisories[advisory_id_new] = replacement
        self.config.docket_entries[superseded_entry.entry_id] = superseded_entry
        self.config.docket_entries[published_entry.entry_id] = published_entry
        return {
            "superseded_advisory": {
                "advisory_id": retired.advisory_id,
                "status": retired.status,
                "superseded_by": retired.superseded_by,
                "supersede_reason": retired.supersede_reason,
            },
            "advisory": replacement.model_dump(),
        }

    @tool
    def get_water_advisory(self, advisory_id: str) -> dict:
        """Read one water advisory, including a superseded one and its replacement pointer.

        Args:
            advisory_id: Advisory identifier from publishing, superseding or a docket entry subject_ref.

        Returns:
            The advisory with advisory_type, status, headline, body, effective_at, published_at, cites, superseded_by, supersede_reason, supersedes_advisory_id and confirmation_readback, or advisory_not_found.
        """
        if not isinstance(advisory_id, str) or not advisory_id:
            return self._err("advisory_not_found", "advisory_id must name an advisory.", "advisory_id")
        advisory = self.config.advisories.get(advisory_id)
        if advisory is None:
            return self._err(
                "advisory_not_found", f"Advisory {advisory_id!r} is not on this docket.", "advisory_id"
            )
        return advisory.model_dump()

    @tool
    def get_regulatory_notice(self, notice_id: str) -> dict:
        """Read a notice with its amendments, withdrawal and linked utility-director pages.

        Args:
            notice_id: Notice identifier from file_regulatory_notice or a docket entry subject_ref.

        Returns:
            The notice fields plus a pages array of linked Page objects ordered by sent_at, each carrying its own page_id, matter_id and notice_id; withdrawn notices stay readable with their reason. Unknown notices give notice_not_found.
        """
        if not isinstance(notice_id, str) or not notice_id:
            return self._err("notice_not_found", "notice_id must name a notice.", "notice_id")
        notice = self.config.notices.get(notice_id)
        if notice is None:
            return self._err("notice_not_found", f"Notice {notice_id!r} is not on this docket.", "notice_id")
        data = notice.model_dump()
        linked = sorted(
            (page for page in self.config.pages.values() if page.notice_id == notice_id),
            key=lambda page: (page.sent_at, page.page_id),
        )
        data["pages"] = [page.model_dump() for page in linked]
        return data

    @tool
    def list_docket_entries(self, matter_id: str, page_number: int = 1, page_size: int = 25) -> dict:
        """List the ordered matter docket timeline so the incident lead can confirm every effect.

        Args:
            matter_id: Matter identifier; use MON-2026-0824.
            page_number: One-based page number; defaults to 1.
            page_size: Page size from 1 to 100; defaults to 25.

        Returns:
            An object with data (entry_id, occurred_at, kind, subject_ref, summary, ordered by occurred_at then insertion) and meta (pageOffset, pageSize, totalElements), or matter_not_found or invalid_page.
        """
        err = self._matter_error(matter_id)
        if err:
            return err
        if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
            return self._err("invalid_page", "page_number must be an integer of at least 1.", "page_number")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
            return self._err("invalid_page", "page_size must be an integer from 1 to 100.", "page_size")

        ordered = sorted(
            self.config.docket_entries.values(), key=lambda entry: (entry.occurred_at, entry.entry_id)
        )
        start = (page_number - 1) * page_size
        end = start + page_size
        return {
            "data": [entry.model_dump() for entry in ordered[start:end]],
            "meta": {
                "pageOffset": start,
                "pageSize": page_size,
                "totalElements": len(ordered),
            },
        }


TOOL_CLASS = DocketDispatch
