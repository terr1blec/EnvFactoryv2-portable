"""DocketDelivery: the Town of Windrow mailing and receipts desk.

One signed-in operator (service coordinator Luis Ortega) records per-revision
service records for zoning hearing notices, masked-token dispatch and acceptance
evidence, bounded candidate scans with recorded exclusion reasons, and the
issue-and-read service certificate that goes into the board packet.
"""

from __future__ import annotations

import re
import hashlib
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

def _archive_pin(docket, revision, posted, subject, business_date):
    """Portable revision fingerprint. Each as-of date has its own stable pin."""
    data = "|".join((docket, revision, posted, subject, business_date)).encode("utf-8")
    check = int.from_bytes(hashlib.sha256(data).digest()[:8], "big")
    return f"PIN-{business_date[:4]}-{business_date[5:7]}{business_date[8:]}{check:020d}"


OPERATOR = "Luis Ortega"
LOCAL_UTC_OFFSET_HOURS = -4
CANDIDATE_LIMIT = 50
MAX_WINDOW_SPAN_DAYS = 31
MAX_NOTE_LENGTH = 500

TOKEN_PATTERN = re.compile(r"^(?:(?i:TOK)-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}|(?:MT|ACP)-[0-9]{4}-[0-9]{4})$")
TRACKING_PATTERN = re.compile(r"^[0-9]{20,22}$")
STREET_WORD_PATTERN = re.compile(
    r"\b\d{1,6}\s+[\w.'-]+(?:\s+[\w.'-]+){0,3}\s+"
    r"(?:street|st|lane|ln|road|rd|avenue|ave|drive|dr|way|court|ct|place|pl|"
    r"terrace|ter|circle|cir|boulevard|blvd)\b",
    re.IGNORECASE,
)

NoticeType = Literal["PH-ORIGINAL", "PH-CONTINUANCE", "PH-WITHDRAWAL"]
RecipientRole = Literal["APPLICANT", "OWNER", "ABUTTER"]
LinkedRole = Literal["OWNER", "ABUTTER"]
DesignationKind = Literal["OWNER-OF-RECORD", "TRUSTEE-OF-RECORD", "ACP"]
ExclusionReason = Literal[
    "SUPERSEDED-REVISION", "PRIOR-OWNER", "OTHER-DOCKET", "DESIGNATION-SUPERSEDED"
]
MailClass = Literal["FIRST-CLASS", "CERTIFIED"]
EvidenceKind = Literal["MAILROOM-ACCEPTANCE", "RETURN-RECEIPT", "TRACKING-DELIVERY"]
RecordStatus = Literal["OPEN", "CERTIFIED", "SUPERSEDED"]
RecipientState = Literal["SELECTED", "REVOKED", "REPLACED"]
ConfirmationStatus = Literal["ISSUED", "SUPERSEDED"]
CertOutcome = Literal["HEARING-SERVED", "NO-HEARING"]

EXCLUSION_REASONS = (
    "SUPERSEDED-REVISION",
    "PRIOR-OWNER",
    "OTHER-DOCKET",
    "DESIGNATION-SUPERSEDED",
)
DESIGNATION_KINDS = ("OWNER-OF-RECORD", "TRUSTEE-OF-RECORD", "ACP")
NOTICE_TYPES = ("PH-ORIGINAL", "PH-CONTINUANCE", "PH-WITHDRAWAL")


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _mask_token(token: str) -> str:
    return "TOK-\u2022\u2022\u2022\u2022" + token[-4:]


def _text_is_clean(text: str) -> bool:
    if "TOK-" in text.upper() or re.search(r"(?i)\b(?:MT|ACP)-[0-9]{4}-[0-9]{4}", text):
        return False
    return STREET_WORD_PATTERN.search(text) is None


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


class RelatedDocket(BaseModel):
    docket_number: str = Field(description="Other docket this notice revision links to.")
    parcel_key: str = Field(description="Parcel key that docket concerned, as recorded.")
    retired: bool = Field(default=False, description="True when the key was retired after a boundary change.")


class ScannedWindow(BaseModel):
    window_ref: str = Field(description="Desk handle for one stored candidate scan window.")
    window_from: str = Field(description="First business date of the window, inclusive.")
    window_to: str = Field(description="Last business date of the window, inclusive.")
    scanned_at: str = Field(description="Instant the scan was taken, from the desk clock.")
    candidate_count: int = Field(ge=0, description="Candidates the window held when it was scanned.")


class Recipient(BaseModel):
    recipient_ref: str = Field(description="Desk handle for the selected or withdrawn service target.")
    service_record_id: str = Field(description="Service record the recipient belongs to.")
    role: RecipientRole = Field(description="Capacity in which the recipient is served.")
    designation_kind: DesignationKind = Field(description="How the recipient's designation was established.")
    designation_source: str = Field(description="NOTICE-TEXT or the confirmation_id that named the recipient.")
    display_name: Optional[str] = Field(default=None, description="Name served; null for an exempt designation.")
    mailing_token_masked: str = Field(description="Masked mailing token; the full token is never stored.")
    as_of_date: str = Field(description="Business date the designation was determined as of.")
    parcel_key: Optional[str] = Field(default=None, description="Parcel key behind the designation, when one applies.")
    state: RecipientState = Field(default="SELECTED", description="SELECTED, REVOKED or REPLACED.")
    revoked_reason: Optional[str] = Field(default=None, description="Operator reason retained for a withdrawal.")
    superseded_by_recipient_ref: Optional[str] = Field(default=None, description="Replacement recipient for a REPLACED entry.")


class Dispatch(BaseModel):
    dispatch_ref: str = Field(description="Desk handle for one mailpiece.")
    service_record_id: Optional[str] = Field(default=None, description="Service record of the recipient, when the piece belongs to one.")
    recipient_ref: Optional[str] = Field(default=None, description="Recipient the piece was addressed to, when recorded.")
    docket_number: str = Field(description="Docket of the mailing, which can differ from the record it is dispositioned on.")
    role_as_mailed: RecipientRole = Field(description="Capacity printed on the mailpiece.")
    dispatched_on: str = Field(description="Business date the piece entered the mail.")
    mail_class: MailClass = Field(description="USPS class of the piece.")
    mailing_token_masked: str = Field(description="Masked token used, as in force on the dispatch date.")
    tracking_number: Optional[str] = Field(default=None, description="Article number for accountable mail.")
    routing_segment: str = Field(description="Internal mailroom routing segment of the destination.")


class ReceiptEvidence(BaseModel):
    evidence_ref: str = Field(description="Desk handle for one dated evidence item.")
    dispatch_ref: str = Field(description="Mailpiece the evidence belongs to.")
    evidence_kind: EvidenceKind = Field(description="Kind of dated proof.")
    evidence_date: str = Field(description="Business date on the proof.")
    is_late: bool = Field(default=False, description="True when the evidence date is after the certification due date.")


class ReceivedDesignationConfirmation(BaseModel):
    confirmation_id: str = Field(description="Register-issued confirmation identity, carried verbatim.")
    service_record_id: str = Field(description="Service record the confirmation was received against.")
    docket_number: str = Field(description="Docket the register bound the confirmation to.")
    parcel_key: str = Field(description="Assessor map-lot-suffix key the confirmation answers for.")
    linked_role: LinkedRole = Field(description="Role derived from the key's position in the pinned link set.")
    as_of_date: str = Field(description="Business date the register determined ownership as of.")
    designation_kind: DesignationKind = Field(description="Designation kind the register established.")
    owner_name: Optional[str] = Field(default=None, description="Name served; null for an ACP designation.")
    basis: str = Field(description="Register's basis text.")
    status: ConfirmationStatus = Field(description="ISSUED while current, SUPERSEDED once replaced.")
    mailing_token_masked: str = Field(description="Masked mailing token issued for the designation.")
    supersedes: Optional[str] = Field(default=None, description="Confirmation this one replaces.")
    superseded_by: Optional[str] = Field(default=None, description="Confirmation that replaced this one.")


class ExclusionDisposition(BaseModel):
    exclusion_ref: str = Field(description="Desk handle for the recorded disposition.")
    service_record_id: str = Field(description="Service record the exclusion was written on.")
    candidate_ref: str = Field(description="Candidate handle from a stored scan window of that record.")
    dispatch_ref: str = Field(description="Underlying mailpiece.")
    reason_codes: List[ExclusionReason] = Field(description="One or two codes, primary first.")
    note: Optional[str] = Field(default=None, description="Operator note, printed on the certificate.")
    recorded_by: str = Field(description="Operator who recorded the disposition.")
    recorded_at: str = Field(description="Desk clock instant the disposition was recorded.")
    superseded_by_exclusion_ref: Optional[str] = Field(default=None, description="Later disposition that replaced this one.")


class CertificateEvidence(BaseModel):
    evidence_kind: EvidenceKind
    evidence_date: str
    is_late: bool = False
    dispatch_ref: str


class CertificateRecipient(BaseModel):
    recipient_ref: str
    role: RecipientRole
    designation_kind: DesignationKind
    designation_source: str
    display_name: Optional[str] = None
    mailing_token_masked: str
    as_of_date: str
    evidence: List[CertificateEvidence] = Field(default_factory=list)


class CertificateExclusion(BaseModel):
    exclusion_ref: str
    candidate_ref: str
    docket_number: str
    reason_codes: List[ExclusionReason]
    note: Optional[str] = None
    recorded_by: str
    recorded_at: str


class CertificateRevoked(BaseModel):
    recipient_ref: str
    role: RecipientRole
    designation_kind: DesignationKind
    designation_source: str
    revoked_reason: Optional[str] = None


class SelectionSummary(BaseModel):
    selected_count: int = Field(ge=0)
    excluded_count: int = Field(ge=0)
    revoked_count: int = Field(ge=0)


class ServiceCertificate(BaseModel):
    certificate_ref: str = Field(description="Desk handle for the frozen certificate.")
    service_record_id: str
    pin_ref: str
    revision_ref: str
    docket_number: str
    notice_type: NoticeType
    hearing_date: Optional[str]
    outcome: CertOutcome
    certification_due: str
    issued_at: str
    issued_by: str
    late_evidence: bool = False
    selected_recipients: List[CertificateRecipient] = Field(default_factory=list)
    exclusions: List[CertificateExclusion] = Field(default_factory=list)
    revoked_recipients: List[CertificateRevoked] = Field(default_factory=list)
    scanned_windows: List[ScannedWindow] = Field(default_factory=list)
    selection_summary: SelectionSummary


class ServiceRecord(BaseModel):
    service_record_id: str = Field(description="Desk service record identity.")
    pin_ref: str = Field(description="Archive pin the record was opened from.")
    revision_ref: str = Field(description="Notice revision the pin resolved.")
    docket_number: str = Field(description="Board docket of the notice.")
    notice_type: NoticeType = Field(description="Kind of posting.")
    posted_on: str = Field(description="Business date the posting went up.")
    effective_from: str = Field(description="Business date the revision took effect.")
    hearing_date: Optional[str] = Field(description="Hearing business date; null for a withdrawal notice.")
    superseded_by_revision_ref: Optional[str] = Field(default=None, description="Revision that replaced this one, when known at pin time.")
    subject_parcel_key: str = Field(description="Parcel key of the notice site, from the frozen link set.")
    abutter_parcel_keys: List[str] = Field(default_factory=list, description="Abutting parcel keys from the frozen link set.")
    related_dockets: List[RelatedDocket] = Field(default_factory=list, description="Related dockets carried in the frozen link set.")
    site_address: str = Field(description="Site address printed on the notice.")
    routing_segment: str = Field(description="Internal mailroom routing segment for the notice site.")
    certification_due: str = Field(description="Business date certification is due.")
    status: RecordStatus = Field(default="OPEN", description="OPEN, CERTIFIED or SUPERSEDED.")
    certificate_ref: Optional[str] = Field(default=None, description="Issued certificate, when one exists.")
    scanned_windows: List[ScannedWindow] = Field(default_factory=list, description="Stored candidate scan windows, in the order recorded.")


class DocketDeliveryState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Desk clock, UTC instant.")
    service_records: Dict[str, ServiceRecord] = Field(default_factory=dict)
    recipients: Dict[str, Recipient] = Field(default_factory=dict)
    dispatches: Dict[str, Dispatch] = Field(default_factory=dict)
    receipt_evidence: Dict[str, ReceiptEvidence] = Field(default_factory=dict)
    designation_confirmations: Dict[str, ReceivedDesignationConfirmation] = Field(default_factory=dict)
    exclusions: Dict[str, ExclusionDisposition] = Field(default_factory=dict)
    certificates: Dict[str, ServiceCertificate] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    RelatedDocket,
    ScannedWindow,
    Recipient,
    Dispatch,
    ReceiptEvidence,
    ReceivedDesignationConfirmation,
    ExclusionDisposition,
    CertificateEvidence,
    CertificateRecipient,
    CertificateExclusion,
    CertificateRevoked,
    SelectionSummary,
    ServiceCertificate,
    ServiceRecord,
    DocketDeliveryState,
]

AUTHORING_POLICY = {
    "seed": ["/service_records", "/recipients", "/dispatches", "/receipt_evidence"],
    "advance": [],
    "protected": [
        "/current_time",
        "/designation_confirmations",
        "/exclusions",
        "/certificates",
    ],
    "collections": {
        "/service_records": {"key": "service_record_id"},
        "/recipients": {"key": "recipient_ref"},
        "/dispatches": {"key": "dispatch_ref"},
        "/receipt_evidence": {"key": "evidence_ref"},
        "/designation_confirmations": {"key": "confirmation_id"},
        "/exclusions": {"key": "exclusion_ref"},
        "/certificates": {"key": "certificate_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break the desk's domain invariants."""
    records = after.get("service_records") or {}
    recipients = after.get("recipients") or {}
    dispatches = after.get("dispatches") or {}
    evidence = after.get("receipt_evidence") or {}
    confirmations = after.get("designation_confirmations") or {}
    exclusions = after.get("exclusions") or {}
    certificates = after.get("certificates") or {}

    for ref, rec in records.items():
        if rec.get("service_record_id") != ref:
            raise ValueError(
                f"service record {ref}: service_record_id must equal its key, found {rec.get('service_record_id')!r}"
            )
        if not isinstance(rec.get("subject_parcel_key"), str) or not rec.get("subject_parcel_key", "").strip():
            raise ValueError(f"service record {ref}: subject_parcel_key must be a non-empty parcel key")
        if rec.get("notice_type") not in NOTICE_TYPES:
            raise ValueError(f"service record {ref}: notice_type must be one of {NOTICE_TYPES}, found {rec.get('notice_type')!r}")
        previous_to = None
        for index, window in enumerate(rec.get("scanned_windows") or [], start=1):
            from_text = window.get("window_from")
            to_text = window.get("window_to")
            try:
                window_from = date.fromisoformat(str(from_text))
                window_to = date.fromisoformat(str(to_text))
            except ValueError:
                raise ValueError(
                    f"service record {ref}: scanned window {index} must carry window_from and window_to "
                    "as YYYY-MM-DD business dates"
                )
            if window_from.isoformat() != from_text or window_to.isoformat() != to_text:
                raise ValueError(
                    f"service record {ref}: scanned window {index} must write window_from and window_to "
                    "exactly as YYYY-MM-DD"
                )
            if window_from > window_to:
                raise ValueError(
                    f"service record {ref}: scanned window {index} ends {to_text} before it starts {from_text}"
                )
            if previous_to is not None and window_from <= previous_to:
                raise ValueError(
                    f"service record {ref}: scanned window {index} must start after the previous window_to "
                    f"{previous_to.isoformat()}; coverage windows accumulate in order without overlap"
                )
            previous_to = window_to

    for ref, rcp in recipients.items():
        rid = rcp.get("service_record_id")
        if rid not in records:
            raise ValueError(
                f"recipient {ref}: service_record_id {rid!r} does not name a stored service record; "
                "add the record first or use an existing id"
            )
        if rcp.get("recipient_ref") != ref:
            raise ValueError(f"recipient {ref}: recipient_ref must equal its key, found {rcp.get('recipient_ref')!r}")
        if rcp.get("state") == "REVOKED" or rcp.get("state") == "REPLACED":
            continue
        if rcp.get("role") not in ("APPLICANT", "OWNER", "ABUTTER"):
            raise ValueError(f"recipient {ref}: role must be APPLICANT, OWNER or ABUTTER, found {rcp.get('role')!r}")

    for ref, d in dispatches.items():
        if d.get("dispatch_ref") != ref:
            raise ValueError(f"dispatch {ref}: dispatch_ref must equal its key, found {d.get('dispatch_ref')!r}")
        rid = d.get("service_record_id")
        if rid is not None and rid not in records:
            raise ValueError(f"dispatch {ref}: service_record_id {rid!r} does not name a stored service record")
        rref = d.get("recipient_ref")
        if rref is not None and rref not in recipients:
            raise ValueError(
                f"dispatch {ref}: recipient_ref {rref!r} does not name a stored recipient; "
                "add the recipient first or leave recipient_ref null for a historical piece"
            )

    for ref, e in evidence.items():
        if e.get("evidence_ref") != ref:
            raise ValueError(f"evidence {ref}: evidence_ref must equal its key")
        if e.get("dispatch_ref") not in dispatches:
            raise ValueError(
                f"evidence {ref}: dispatch_ref {e.get('dispatch_ref')!r} does not name a stored dispatch"
            )

    for cid, c in confirmations.items():
        rec = records.get(c.get("service_record_id"))
        if rec is None:
            raise ValueError(
                f"designation confirmation {cid}: service_record_id {c.get('service_record_id')!r} "
                "does not name a stored service record"
            )
        if c.get("confirmation_id") != cid:
            raise ValueError(f"designation confirmation {cid}: confirmation_id must equal its key")
        key = c.get("parcel_key")
        if key == rec.get("subject_parcel_key"):
            expected = "OWNER"
        elif key in (rec.get("abutter_parcel_keys") or []):
            expected = "ABUTTER"
        else:
            raise ValueError(
                f"designation confirmation {cid}: parcel_key {key!r} is not in the pinned link set of "
                f"{rec.get('service_record_id')}; accepted keys are the subject key (OWNER) or an "
                f"abutter key (ABUTTER)"
            )
        if c.get("linked_role") != expected:
            raise ValueError(
                f"designation confirmation {cid}: linked_role must be {expected} for that parcel key, "
                f"found {c.get('linked_role')!r}"
            )
        if c.get("designation_kind") == "ACP" and c.get("owner_name") is not None:
            raise ValueError(f"designation confirmation {cid}: an ACP designation carries no owner_name")
        successor = c.get("superseded_by")
        if successor is not None:
            if successor == cid:
                raise ValueError(f"designation confirmation {cid}: superseded_by cannot name itself")
            target = confirmations.get(successor)
            if target is None or target.get("service_record_id") != c.get("service_record_id"):
                raise ValueError(
                    f"designation confirmation {cid}: superseded_by {successor!r} does not name a "
                    "confirmation received on the same service record"
                )
            if target.get("supersedes") != cid:
                raise ValueError(
                    f"designation confirmation {cid}: superseded_by {successor!r} must record "
                    f"supersedes = {cid!r} so the replacement chain stays acyclic"
                )
            if c.get("status") != "SUPERSEDED":
                raise ValueError(
                    f"designation confirmation {cid}: status must be SUPERSEDED when superseded_by is set"
                )
        predecessor = c.get("supersedes")
        if predecessor is not None:
            pred = confirmations.get(predecessor)
            if pred is None or pred.get("service_record_id") != c.get("service_record_id"):
                raise ValueError(
                    f"designation confirmation {cid}: supersedes {predecessor!r} does not name a "
                    "confirmation received on the same service record"
                )

    before_records = before.get("service_records") or {}
    for rid, rec in before_records.items():
        if rec.get("status") == "CERTIFIED" and records.get(rid) != rec:
            raise ValueError(f"service record {rid}: a certified record is frozen and cannot be edited")

    before_certs = before.get("certificates") or {}
    for cref, cert in before_certs.items():
        if cref not in certificates:
            raise ValueError(f"certificate {cref}: a committed certificate cannot be removed")
        if certificates[cref] != cert:
            raise ValueError(f"certificate {cref}: a committed certificate is immutable")

    for ref, rec in records.items():
        cref = rec.get("certificate_ref")
        if rec.get("status") == "CERTIFIED":
            if not cref or cref not in certificates:
                raise ValueError(f"service record {ref}: status CERTIFIED requires a stored certificate_ref")
        elif cref is not None:
            raise ValueError(
                f"service record {ref}: certificate_ref {cref!r} is set while status is {rec.get('status')!r}"
            )

    for ref, x in exclusions.items():
        if x.get("exclusion_ref") != ref:
            raise ValueError(f"exclusion {ref}: exclusion_ref must equal its key")
        if x.get("dispatch_ref") not in dispatches:
            raise ValueError(f"exclusion {ref}: dispatch_ref {x.get('dispatch_ref')!r} does not name a stored dispatch")
        if x.get("service_record_id") not in records:
            raise ValueError(f"exclusion {ref}: service_record_id {x.get('service_record_id')!r} does not name a stored service record")


def _opening_state() -> dict:
    """The dated opening state of the desk at 2026-07-20T14:00:00Z (Monday 10:00 EDT)."""
    records = {
        "SR-ZBA-2026-0031-R2": {
            "service_record_id": "SR-ZBA-2026-0031-R2",
            "pin_ref": "PIN-ZBA-2026-0031-R2",
            "revision_ref": "REV-ZBA-2026-0031-2",
            "docket_number": "ZBA-2026-0031",
            "notice_type": "PH-CONTINUANCE",
            "posted_on": "2026-07-16",
            "effective_from": "2026-07-16",
            "hearing_date": "2026-08-11",
            "superseded_by_revision_ref": None,
            "subject_parcel_key": "07-114-08",
            "abutter_parcel_keys": ["07-114-12"],
            "related_dockets": [
                {"docket_number": "ZBA-2024-0018", "parcel_key": "07-114-04", "retired": True}
            ],
            "site_address": "1184 Orchard Lane",
            "routing_segment": "ORCHARD LN",
            "certification_due": "2026-07-23",
            "status": "OPEN",
            "certificate_ref": None,
            "scanned_windows": [],
        },
        "SR-ZBA-2026-0031-R1": {
            "service_record_id": "SR-ZBA-2026-0031-R1",
            "pin_ref": "PIN-ZBA-2026-0031-R1",
            "revision_ref": "REV-ZBA-2026-0031-1",
            "docket_number": "ZBA-2026-0031",
            "notice_type": "PH-ORIGINAL",
            "posted_on": "2026-06-22",
            "effective_from": "2026-06-22",
            "hearing_date": "2026-07-14",
            "superseded_by_revision_ref": "REV-ZBA-2026-0031-2",
            "subject_parcel_key": "07-114-08",
            "abutter_parcel_keys": ["07-114-12"],
            "related_dockets": [],
            "site_address": "1184 Orchard Lane",
            "routing_segment": "ORCHARD LN",
            "certification_due": "2026-07-10",
            "status": "SUPERSEDED",
            "certificate_ref": None,
            "scanned_windows": [],
        },
        "SR-ZBA-2026-0040-R1": {
            "service_record_id": "SR-ZBA-2026-0040-R1",
            "pin_ref": "PIN-ZBA-2026-0040-R1",
            "revision_ref": "REV-ZBA-2026-0040-1",
            "docket_number": "ZBA-2026-0040",
            "notice_type": "PH-ORIGINAL",
            "posted_on": "2026-07-16",
            "effective_from": "2026-07-16",
            "hearing_date": "2026-08-05",
            "superseded_by_revision_ref": None,
            "subject_parcel_key": "07-114-20",
            "abutter_parcel_keys": ["07-114-08"],
            "related_dockets": [],
            "site_address": "1190 Orchard Lane",
            "routing_segment": "ORCHARD LN",
            "certification_due": "2026-07-22",
            "status": "OPEN",
            "certificate_ref": None,
            "scanned_windows": [],
        },
    }
    recipients = {
        "RCP-SR-ZBA-2026-0031-R2-01": {
            "recipient_ref": "RCP-SR-ZBA-2026-0031-R2-01",
            "service_record_id": "SR-ZBA-2026-0031-R2",
            "role": "APPLICANT",
            "designation_kind": "OWNER-OF-RECORD",
            "designation_source": "NOTICE-TEXT",
            "display_name": "Maren T. Erdahl",
            "mailing_token_masked": "TOK-\u2022\u2022\u2022\u20229F3C",
            "as_of_date": "2026-07-16",
            "parcel_key": None,
            "state": "SELECTED",
            "revoked_reason": None,
            "superseded_by_recipient_ref": None,
        },
        "RCP-SR-ZBA-2026-0031-R1-01": {
            "recipient_ref": "RCP-SR-ZBA-2026-0031-R1-01",
            "service_record_id": "SR-ZBA-2026-0031-R1",
            "role": "APPLICANT",
            "designation_kind": "OWNER-OF-RECORD",
            "designation_source": "NOTICE-TEXT",
            "display_name": "Maren T. Erdahl",
            "mailing_token_masked": "TOK-\u2022\u2022\u2022\u20229F3C",
            "as_of_date": "2026-06-22",
            "parcel_key": None,
            "state": "SELECTED",
            "revoked_reason": None,
            "superseded_by_recipient_ref": None,
        },
        "RCP-SR-ZBA-2026-0031-R1-02": {
            "recipient_ref": "RCP-SR-ZBA-2026-0031-R1-02",
            "service_record_id": "SR-ZBA-2026-0031-R1",
            "role": "ABUTTER",
            "designation_kind": "OWNER-OF-RECORD",
            "designation_source": "NOTICE-TEXT",
            "display_name": None,
            "mailing_token_masked": "TOK-\u2022\u2022\u2022\u20224A17",
            "as_of_date": "2026-06-22",
            "parcel_key": None,
            "state": "SELECTED",
            "revoked_reason": None,
            "superseded_by_recipient_ref": None,
        },
        "RCP-SR-ZBA-2026-0040-R1-01": {
            "recipient_ref": "RCP-SR-ZBA-2026-0040-R1-01",
            "service_record_id": "SR-ZBA-2026-0040-R1",
            "role": "APPLICANT",
            "designation_kind": "OWNER-OF-RECORD",
            "designation_source": "NOTICE-TEXT",
            "display_name": "Marta Erdman",
            "mailing_token_masked": "TOK-\u2022\u2022\u2022\u20227B55",
            "as_of_date": "2026-07-16",
            "parcel_key": None,
            "state": "SELECTED",
            "revoked_reason": None,
            "superseded_by_recipient_ref": None,
        },
    }
    dispatches = {
        "DSP-SR-ZBA-2026-0031-R2-01": {
            "dispatch_ref": "DSP-SR-ZBA-2026-0031-R2-01",
            "service_record_id": "SR-ZBA-2026-0031-R2",
            "recipient_ref": "RCP-SR-ZBA-2026-0031-R2-01",
            "docket_number": "ZBA-2026-0031",
            "role_as_mailed": "APPLICANT",
            "dispatched_on": "2026-07-16",
            "mail_class": "CERTIFIED",
            "mailing_token_masked": "TOK-\u2022\u2022\u2022\u20229F3C",
            "tracking_number": "9407123456789012345678",
            "routing_segment": "ORCHARD LN",
        },
        "DSP-SR-ZBA-2026-0031-R1-01": {
            "dispatch_ref": "DSP-SR-ZBA-2026-0031-R1-01",
            "service_record_id": "SR-ZBA-2026-0031-R1",
            "recipient_ref": "RCP-SR-ZBA-2026-0031-R1-01",
            "docket_number": "ZBA-2026-0031",
            "role_as_mailed": "OWNER",
            "dispatched_on": "2026-06-22",
            "mail_class": "CERTIFIED",
            "mailing_token_masked": "TOK-\u2022\u2022\u2022\u20229F3C",
            "tracking_number": "9407123456789012345611",
            "routing_segment": "ORCHARD LN",
        },
        "DSP-SR-ZBA-2026-0031-R1-02": {
            "dispatch_ref": "DSP-SR-ZBA-2026-0031-R1-02",
            "service_record_id": "SR-ZBA-2026-0031-R1",
            "recipient_ref": "RCP-SR-ZBA-2026-0031-R1-02",
            "docket_number": "ZBA-2026-0031",
            "role_as_mailed": "ABUTTER",
            "dispatched_on": "2026-06-22",
            "mail_class": "FIRST-CLASS",
            "mailing_token_masked": "TOK-\u2022\u2022\u2022\u20224A17",
            "tracking_number": None,
            "routing_segment": "ORCHARD LN",
        },
        "DSP-SR-ZBA-2026-0040-R1-01": {
            "dispatch_ref": "DSP-SR-ZBA-2026-0040-R1-01",
            "service_record_id": "SR-ZBA-2026-0040-R1",
            "recipient_ref": "RCP-SR-ZBA-2026-0040-R1-01",
            "docket_number": "ZBA-2026-0040",
            "role_as_mailed": "APPLICANT",
            "dispatched_on": "2026-07-16",
            "mail_class": "FIRST-CLASS",
            "mailing_token_masked": "TOK-\u2022\u2022\u2022\u20227B55",
            "tracking_number": None,
            "routing_segment": "ORCHARD LN",
        },
    }
    evidence = {
        "EVD-DSP-SR-ZBA-2026-0031-R2-01-01": {
            "evidence_ref": "EVD-DSP-SR-ZBA-2026-0031-R2-01-01",
            "dispatch_ref": "DSP-SR-ZBA-2026-0031-R2-01",
            "evidence_kind": "MAILROOM-ACCEPTANCE",
            "evidence_date": "2026-07-16",
            "is_late": False,
        },
        "EVD-DSP-SR-ZBA-2026-0031-R2-01-02": {
            "evidence_ref": "EVD-DSP-SR-ZBA-2026-0031-R2-01-02",
            "dispatch_ref": "DSP-SR-ZBA-2026-0031-R2-01",
            "evidence_kind": "RETURN-RECEIPT",
            "evidence_date": "2026-07-17",
            "is_late": False,
        },
        "EVD-DSP-SR-ZBA-2026-0031-R1-01-01": {
            "evidence_ref": "EVD-DSP-SR-ZBA-2026-0031-R1-01-01",
            "dispatch_ref": "DSP-SR-ZBA-2026-0031-R1-01",
            "evidence_kind": "MAILROOM-ACCEPTANCE",
            "evidence_date": "2026-06-22",
            "is_late": False,
        },
        "EVD-DSP-SR-ZBA-2026-0031-R1-01-02": {
            "evidence_ref": "EVD-DSP-SR-ZBA-2026-0031-R1-01-02",
            "dispatch_ref": "DSP-SR-ZBA-2026-0031-R1-01",
            "evidence_kind": "RETURN-RECEIPT",
            "evidence_date": "2026-06-24",
            "is_late": False,
        },
        "EVD-DSP-SR-ZBA-2026-0031-R1-02-01": {
            "evidence_ref": "EVD-DSP-SR-ZBA-2026-0031-R1-02-01",
            "dispatch_ref": "DSP-SR-ZBA-2026-0031-R1-02",
            "evidence_kind": "MAILROOM-ACCEPTANCE",
            "evidence_date": "2026-06-22",
            "is_late": False,
        },
        "EVD-DSP-SR-ZBA-2026-0040-R1-01-01": {
            "evidence_ref": "EVD-DSP-SR-ZBA-2026-0040-R1-01-01",
            "dispatch_ref": "DSP-SR-ZBA-2026-0040-R1-01",
            "evidence_kind": "MAILROOM-ACCEPTANCE",
            "evidence_date": "2026-07-16",
            "is_late": False,
        },
        "EVD-DSP-SR-ZBA-2026-0040-R1-01-02": {
            "evidence_ref": "EVD-DSP-SR-ZBA-2026-0040-R1-01-02",
            "dispatch_ref": "DSP-SR-ZBA-2026-0040-R1-01",
            "evidence_kind": "RETURN-RECEIPT",
            "evidence_date": "2026-07-17",
            "is_late": False,
        },
    }
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "service_records": records,
        "recipients": recipients,
        "dispatches": dispatches,
        "receipt_evidence": evidence,
        "designation_confirmations": {},
        "exclusions": {},
        "certificates": {},
    }


class DocketDelivery:
    """The Town of Windrow mailing and receipts desk (DocketDelivery)."""

    def __init__(self, config: dict) -> None:
        base = _opening_state()
        if config:
            for key, value in config.items():
                base[key] = value
        self.config = DocketDeliveryState(**base)

    # ------------------------------------------------------------------
    # clock and date helpers
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))

    def _local_today(self) -> date:
        return (self._now().astimezone(timezone.utc) + timedelta(hours=LOCAL_UTC_OFFSET_HOURS)).date()

    def _parse_business_date(self, value, field: str):
        message = f"{field} must be a business date written as YYYY-MM-DD."
        if not isinstance(value, str) or not value.strip():
            return None, _error("INVALID_DATE", message, field)
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            return None, _error("INVALID_DATE", message, field)
        if parsed.isoformat() != value:
            return None, _error("INVALID_DATE", message, field)
        return parsed, None

    # ------------------------------------------------------------------
    # lookup helpers
    # ------------------------------------------------------------------
    def _record_by_pin(self, pin_ref) -> Optional[ServiceRecord]:
        if not isinstance(pin_ref, str) or not pin_ref.strip():
            return None
        for rec in self.config.service_records.values():
            if rec.status == "SUPERSEDED":
                if rec.pin_ref == pin_ref:
                    return rec
                continue
            match = re.fullmatch(r"PIN-([0-9]{4})-([0-9]{2})([0-9]{2})[0-9]{20}", pin_ref)
            if not match:
                return None
            day = "-".join(match.groups())
            parsed, err = self._parse_business_date(day, "as_of_date")
            if err or parsed > self._local_today() or day < rec.effective_from:
                continue
            expected = _archive_pin(rec.docket_number, rec.revision_ref, rec.posted_on,
                                    rec.subject_parcel_key, day)
            if pin_ref == expected:
                return rec
        return None

    def _open_record(self, pin_ref):
        rec = self._record_by_pin(pin_ref)
        if rec is None:
            return None, _error(
                "PIN_NOT_RECOGNIZED",
                "The desk has no service record for that reference.",
                "pin_ref",
            )
        if rec.status == "SUPERSEDED":
            return None, _error(
                "RECORD_READ_ONLY",
                "That service record is superseded and read-only; re-resolve the effective revision upstream.",
                "pin_ref",
            )
        if rec.status == "CERTIFIED":
            return None, _error(
                "RECORD_CERTIFIED",
                "That service record is certified and frozen; it accepts no further changes.",
                "pin_ref",
            )
        return rec, None

    def _recipients_of(self, rec: ServiceRecord, state: Optional[str] = None) -> List[Recipient]:
        rows = [r for r in self.config.recipients.values() if r.service_record_id == rec.service_record_id]
        if state is not None:
            rows = [r for r in rows if r.state == state]
        return sorted(rows, key=lambda r: r.recipient_ref)

    def _dispatches_of(self, rec: ServiceRecord) -> List[Dispatch]:
        rows = [d for d in self.config.dispatches.values() if d.service_record_id == rec.service_record_id]
        return sorted(rows, key=lambda d: d.dispatch_ref)

    def _evidence_rows(self, dispatch_ref: str) -> List[ReceiptEvidence]:
        rows = [e for e in self.config.receipt_evidence.values() if e.dispatch_ref == dispatch_ref]
        return sorted(rows, key=lambda e: (e.evidence_date, e.evidence_ref))

    def _confirmation_status(self, source: str) -> Optional[str]:
        if source == "NOTICE-TEXT":
            return None
        conf = self.config.designation_confirmations.get(source)
        return conf.status if conf is not None else "MISSING"

    def _effective_exclusion(self, service_record_id: str, dispatch_ref: str) -> Optional[ExclusionDisposition]:
        for x in self.config.exclusions.values():
            if (
                x.service_record_id == service_record_id
                and x.dispatch_ref == dispatch_ref
                and x.superseded_by_exclusion_ref is None
            ):
                return x
        return None

    def _candidate_ref(self, dispatch: Dispatch) -> str:
        return "CND-" + dispatch.dispatch_ref

    def _candidate_rows(self, rec: ServiceRecord, window: ScannedWindow) -> List[Dispatch]:
        rows = []
        for d in self.config.dispatches.values():
            if not (window.window_from <= d.dispatched_on <= window.window_to):
                continue
            if d.docket_number != rec.docket_number and d.routing_segment != rec.routing_segment:
                continue
            rows.append(d)
        rows.sort(key=lambda d: (d.dispatched_on, d.dispatch_ref))
        return rows

    def _disposition(self, rec: ServiceRecord, dispatch: Dispatch) -> str:
        if dispatch.recipient_ref:
            for r in self.config.recipients.values():
                if (
                    r.recipient_ref == dispatch.recipient_ref
                    and r.service_record_id == rec.service_record_id
                    and r.state == "SELECTED"
                ):
                    return "SELECTED"
        if self._effective_exclusion(rec.service_record_id, dispatch.dispatch_ref) is not None:
            return "EXCLUDED"
        return "UNDISPOSITIONED"

    def _next_ref(self, existing, prefix: str) -> str:
        pattern = re.compile(re.escape(prefix) + r"(\d+)$")
        highest = 0
        for ref in existing:
            match = pattern.match(ref)
            if match:
                highest = max(highest, int(match.group(1)))
        return f"{prefix}{highest + 1:02d}"

    # ------------------------------------------------------------------
    # views
    # ------------------------------------------------------------------
    def _evidence_view(self, e: ReceiptEvidence) -> dict:
        return {
            "evidence_ref": e.evidence_ref,
            "dispatch_ref": e.dispatch_ref,
            "evidence_kind": e.evidence_kind,
            "evidence_date": e.evidence_date,
            "is_late": e.is_late,
        }

    def _dispatch_view(self, d: Dispatch) -> dict:
        return {
            "dispatch_ref": d.dispatch_ref,
            "service_record_id": d.service_record_id,
            "recipient_ref": d.recipient_ref,
            "docket_number": d.docket_number,
            "role_as_mailed": d.role_as_mailed,
            "dispatched_on": d.dispatched_on,
            "mail_class": d.mail_class,
            "mailing_token_masked": d.mailing_token_masked,
            "tracking_number": d.tracking_number,
            "evidence": [self._evidence_view(e) for e in self._evidence_rows(d.dispatch_ref)],
        }

    def _recipient_view(self, r: Recipient) -> dict:
        return {
            "recipient_ref": r.recipient_ref,
            "service_record_id": r.service_record_id,
            "role": r.role,
            "designation_kind": r.designation_kind,
            "designation_source": r.designation_source,
            "display_name": r.display_name,
            "mailing_token_masked": r.mailing_token_masked,
            "as_of_date": r.as_of_date,
            "parcel_key": r.parcel_key,
            "state": r.state,
            "revoked_reason": r.revoked_reason,
            "superseded_by_recipient_ref": r.superseded_by_recipient_ref,
            "source_confirmation_status": self._confirmation_status(r.designation_source),
        }

    def _confirmation_view(self, c: ReceivedDesignationConfirmation) -> dict:
        return {
            "confirmation_id": c.confirmation_id,
            "service_record_id": c.service_record_id,
            "docket_number": c.docket_number,
            "parcel_key": c.parcel_key,
            "linked_role": c.linked_role,
            "as_of_date": c.as_of_date,
            "designation_kind": c.designation_kind,
            "owner_name": c.owner_name,
            "basis": c.basis,
            "status": c.status,
            "mailing_token_masked": c.mailing_token_masked,
            "supersedes": c.supersedes,
            "superseded_by": c.superseded_by,
        }

    def _exclusion_view(self, x: ExclusionDisposition) -> dict:
        d = self.config.dispatches.get(x.dispatch_ref)
        return {
            "exclusion_ref": x.exclusion_ref,
            "service_record_id": x.service_record_id,
            "candidate_ref": x.candidate_ref,
            "dispatch_ref": x.dispatch_ref,
            "docket_number": d.docket_number if d is not None else None,
            "reason_codes": list(x.reason_codes),
            "note": x.note,
            "recorded_by": x.recorded_by,
            "recorded_at": x.recorded_at,
            "superseded_by_exclusion_ref": x.superseded_by_exclusion_ref,
        }

    def _record_view(self, rec: ServiceRecord) -> dict:
        confirmations = [
            c
            for c in self.config.designation_confirmations.values()
            if c.service_record_id == rec.service_record_id
        ]
        exclusions = [
            x for x in self.config.exclusions.values() if x.service_record_id == rec.service_record_id
        ]
        certificate = None
        if rec.certificate_ref and rec.certificate_ref in self.config.certificates:
            certificate = self.config.certificates[rec.certificate_ref].model_dump()
        return {
            "service_record": {
                "service_record_id": rec.service_record_id,
                "pin_ref": rec.pin_ref,
                "revision_ref": rec.revision_ref,
                "docket_number": rec.docket_number,
                "notice_type": rec.notice_type,
                "posted_on": rec.posted_on,
                "effective_from": rec.effective_from,
                "hearing_date": rec.hearing_date,
                "superseded_by_revision_ref": rec.superseded_by_revision_ref,
                "subject_parcel_key": rec.subject_parcel_key,
                "abutter_parcel_keys": list(rec.abutter_parcel_keys),
                "related_dockets": [rd.model_dump() for rd in rec.related_dockets],
                "site_address": rec.site_address,
                "certification_due": rec.certification_due,
                "status": rec.status,
                "certificate_ref": rec.certificate_ref,
            },
            "read_only": rec.status != "OPEN",
            "scanned_windows": [w.model_dump() for w in rec.scanned_windows],
            "recipients": [self._recipient_view(r) for r in self._recipients_of(rec)],
            "dispatches": [self._dispatch_view(d) for d in self._dispatches_of(rec)],
            "designation_confirmations": [
                self._confirmation_view(c) for c in sorted(confirmations, key=lambda c: c.confirmation_id)
            ],
            "exclusions": [self._exclusion_view(x) for x in sorted(exclusions, key=lambda x: x.exclusion_ref)],
            "certificate": certificate,
        }

    # ------------------------------------------------------------------
    # commit
    # ------------------------------------------------------------------
    def _begin(self) -> dict:
        return self.config.model_dump()

    def _commit(self, data: dict) -> Optional[dict]:
        try:
            self.config = DocketDeliveryState(**data)
        except Exception:
            return _error(
                "STATE_VALIDATION_FAILED",
                "The requested change could not be applied; nothing was written.",
                None,
            )
        return None

    def _candidate_view(self, rec: ServiceRecord, d: Dispatch) -> dict:
        ev = self._evidence_rows(d.dispatch_ref)
        return {
            "candidate_ref": self._candidate_ref(d),
            "docket_number": d.docket_number,
            "role_as_mailed": d.role_as_mailed,
            "dispatched_on": d.dispatched_on,
            "mail_class": d.mail_class,
            "mailing_token_masked": d.mailing_token_masked,
            "latest_evidence_date": ev[-1].evidence_date if ev else None,
            "disposition": self._disposition(rec, d),
        }

    def _undispositioned(self, rec: ServiceRecord) -> List[Dispatch]:
        rows: List[Dispatch] = []
        seen: List[str] = []
        for w in rec.scanned_windows:
            for d in self._candidate_rows(rec, w):
                if d.dispatch_ref in seen:
                    continue
                seen.append(d.dispatch_ref)
                if self._disposition(rec, d) == "UNDISPOSITIONED":
                    rows.append(d)
        return rows

    # ------------------------------------------------------------------
    # public tools
    # ------------------------------------------------------------------
    @tool
    def open_service_record(self, pin_ref: str) -> dict:
        """Open the desk's service record for one archive pin.

        Identifies the same case downstream: the record carries the frozen parcel
        link set, notice type, hearing date, certification due date, masked
        recipients, dispatches with dated evidence, received designation
        confirmations, recorded exclusions, stored candidate scan windows and any
        certificate reference. A superseded or certified record is returned with
        read_only true, and every mutating call on it will be refused.

        Args:
            pin_ref: Pin handle carried verbatim from the archive's effective-revision
                resolution; the desk checks the dated pin against the frozen revision.

        Returns:
            service_record (identities, dates, link set, status, certificate_ref),
            read_only, scanned_windows, recipients, dispatches, designation_confirmations,
            exclusions and certificate. A reference the desk does not know is refused.
        """
        rec = self._record_by_pin(pin_ref)
        if rec is None:
            return _error(
                "PIN_NOT_RECOGNIZED",
                "The desk has no service record for that reference.",
                "pin_ref",
            )
        return self._record_view(rec.model_copy(update={"pin_ref": pin_ref}))

    @tool
    def list_candidate_receipts(self, pin_ref: str, window_from: str, window_to: str) -> dict:
        """Scan a bounded postal window and store that coverage on the service record.

        Candidates are the desk's mailpieces dispatched inside the window whose docket
        equals this record's docket or whose routing lies in the notice site's street
        segment; another docket's piece is shown but stays that docket's record.
        Coverage compounds: the window must start strictly after the last stored
        window's end date, so windows accumulate without overlap and certification is
        measured against them.

        Args:
            pin_ref: Pin of an open record whose candidate coverage is being extended.
            window_from: First business date of the window, inclusive, YYYY-MM-DD.
            window_to: Last business date of the window, inclusive, YYYY-MM-DD; at most
                31 days after window_from and not after today's business date.

        Returns:
            scanned_window (window_ref, window_from, window_to, scanned_at,
            candidate_count), every scanned_windows entry stored so far, and up to 50
            candidates sorted by dispatch date with candidate_ref, disposition and
            masked token, plus returned_count and truncated.
        """
        rec, err = self._open_record(pin_ref)
        if err is not None:
            return err
        from_date, err = self._parse_business_date(window_from, "window_from")
        if err is not None:
            return err
        to_date, err = self._parse_business_date(window_to, "window_to")
        if err is not None:
            return err
        if from_date > to_date:
            return _error("WINDOW_NOT_ORDERED", "The window must end on or after its first day.", "window_to")
        if (to_date - from_date).days > MAX_WINDOW_SPAN_DAYS:
            return _error(
                "WINDOW_TOO_WIDE",
                f"A scan window may span at most {MAX_WINDOW_SPAN_DAYS} days; scan this "
                "window and then call again with a window that starts the next day to "
                "extend coverage.",
                "window_to",
            )
        if to_date > self._local_today():
            return _error(
                "WINDOW_IN_FUTURE",
                "The window may not end after today's business date.",
                "window_to",
            )
        if rec.scanned_windows:
            last_to = date.fromisoformat(rec.scanned_windows[-1].window_to)
            if from_date <= last_to:
                return _error(
                    "WINDOW_NOT_ORDERED",
                    "The window must start after the last scanned window.",
                    "window_from",
                )
        window_ref = self._next_ref(
            [w.window_ref for w in rec.scanned_windows], f"SW-{rec.service_record_id}-"
        )
        probe = ScannedWindow(
            window_ref=window_ref,
            window_from=from_date.isoformat(),
            window_to=to_date.isoformat(),
            scanned_at=self.config.current_time,
            candidate_count=0,
        )
        rows = self._candidate_rows(rec, probe)
        window = probe.model_copy(update={"candidate_count": len(rows)})
        data = self._begin()
        data["service_records"][rec.service_record_id]["scanned_windows"].append(window.model_dump())
        err = self._commit(data)
        if err is not None:
            return err
        refreshed = self.config.service_records[rec.service_record_id]
        stored = [w for w in refreshed.scanned_windows if w.window_ref == window_ref]
        scanned = self._candidate_rows(refreshed, stored[0]) if stored else []
        views = [self._candidate_view(refreshed, d) for d in scanned]
        return {
            "scanned_window": window.model_dump(),
            "scanned_windows": [w.model_dump() for w in refreshed.scanned_windows],
            "candidates": views[:CANDIDATE_LIMIT],
            "returned_count": len(views[:CANDIDATE_LIMIT]),
            "truncated": len(views) > CANDIDATE_LIMIT,
            "candidate_limit": CANDIDATE_LIMIT,
        }

    @tool
    def receive_designation_confirmation(
        self,
        pin_ref: str,
        confirmation_id: str,
        docket_number: str,
        parcel_key: str,
        as_of_date: str,
        designation_kind: DesignationKind,
        owner_name: Optional[str],
        basis: str,
        status: ConfirmationStatus,
        mailing_token: str,
        supersedes: Optional[str] = None,
    ) -> dict:
        """Receive a case-scoped designation confirmation from the assessor's register.

        The confirmation is validated against this record's docket and frozen parcel
        link set: the subject key derives role OWNER and an abutter key derives
        ABUTTER, while a key known only from a related docket, or an unknown key, is
        refused without any pointer. The stored copy is the only route to an OWNER or
        ABUTTER recipient. When supersedes names a confirmation still current on this
        record, that confirmation becomes SUPERSEDED and the returned copy records the
        chain. Re-receipt is strictly monotone: a stored SUPERSEDED confirmation can be
        refreshed but never returns to ISSUED, and its replacement chain is preserved,
        so a replacement always arrives as a new confirmation_id naming its predecessor.

        Args:
            pin_ref: Pin of the open record the confirmation is bound to.
            confirmation_id: Register-issued confirmation identity, carried verbatim.
            docket_number: Docket the register bound the confirmation to; must match.
            parcel_key: Key taken verbatim from the link set this record returned.
            as_of_date: Business date the register determined ownership as of, YYYY-MM-DD;
                not after today's business date.
            designation_kind: OWNER-OF-RECORD, TRUSTEE-OF-RECORD or ACP.
            owner_name: Name served; must be null for an ACP designation.
            basis: Register's basis text, such as recorded and effective deed dates.
            status: ISSUED while the register holds it current, SUPERSEDED once replaced.
            mailing_token: Token the register issued, MT- or ACP- plus two four-digit groups, or legacy TOK-XXXX-XXXX;
                stored and returned masked to its last four characters.
            supersedes: confirmation_id this confirmation replaces; omit when none.

        Returns:
            designation_confirmation (identity, record, docket, parcel_key, linked_role,
            as_of_date, kind, owner_name, basis, status, masked token, supersedes chain)
            and superseded_confirmation, null unless this call retired an earlier copy.
        """
        rec, err = self._open_record(pin_ref)
        if err is not None:
            return err
        if not isinstance(confirmation_id, str) or not confirmation_id.strip():
            return _error(
                "INVALID_CONFIRMATION",
                "confirmation_id must be the register's confirmation identity, carried verbatim.",
                "confirmation_id",
            )
        if not isinstance(docket_number, str) or not docket_number.strip():
            return _error(
                "INVALID_DOCKET",
                "docket_number must be the docket the register bound the confirmation to.",
                "docket_number",
            )
        if docket_number != rec.docket_number:
            return _error(
                "DOCKET_MISMATCH",
                "The confirmation is bound to a different docket than this service record.",
                "docket_number",
            )
        if not isinstance(parcel_key, str) or not parcel_key.strip():
            return _error(
                "PARCEL_NOT_LINKED",
                "The confirmation does not correspond to a parcel linked to this notice revision.",
                "parcel_key",
            )
        if parcel_key == rec.subject_parcel_key:
            linked_role = "OWNER"
        elif parcel_key in rec.abutter_parcel_keys:
            linked_role = "ABUTTER"
        else:
            return _error(
                "PARCEL_NOT_LINKED",
                "The confirmation does not correspond to a parcel linked to this notice revision.",
                "parcel_key",
            )
        as_of, err = self._parse_business_date(as_of_date, "as_of_date")
        if err is not None:
            return err
        if as_of > self._local_today():
            return _error(
                "INVALID_DATE",
                "as_of_date may not be after today's business date.",
                "as_of_date",
            )
        if designation_kind not in DESIGNATION_KINDS:
            return _error(
                "INVALID_DESIGNATION_KIND",
                "designation_kind must be OWNER-OF-RECORD, TRUSTEE-OF-RECORD or ACP.",
                "designation_kind",
            )
        if designation_kind == "ACP":
            if owner_name is not None:
                return _error(
                    "OWNER_NAME_NOT_ALLOWED",
                    "An exempt designation carries no name; owner_name must be null.",
                    "owner_name",
                )
            name = None
        else:
            if not isinstance(owner_name, str) or not owner_name.strip():
                return _error(
                    "OWNER_NAME_REQUIRED",
                    "owner_name must name the designation being served.",
                    "owner_name",
                )
            name = owner_name
        if not isinstance(basis, str) or not basis.strip():
            return _error(
                "INVALID_BASIS",
                "basis must carry the register's basis text.",
                "basis",
            )
        if status not in ("ISSUED", "SUPERSEDED"):
            return _error(
                "INVALID_STATUS",
                "status must be ISSUED or SUPERSEDED exactly as the register reports it.",
                "status",
            )
        if not isinstance(mailing_token, str) or not TOKEN_PATTERN.fullmatch(mailing_token) or (
            mailing_token.startswith("ACP-") and designation_kind != "ACP"
        ) or (mailing_token.startswith("MT-") and designation_kind == "ACP"):
            return _error(
                "INVALID_MAILING_TOKEN",
                "mailing_token must be the token the register issued, in matching MT, ACP or legacy TOK format.",
                "mailing_token",
            )
        existing = self.config.designation_confirmations.get(confirmation_id)
        if existing is not None and existing.service_record_id != rec.service_record_id:
            return _error(
                "CONFIRMATION_ALREADY_BOUND",
                "That confirmation is already bound to another service record.",
                "confirmation_id",
            )
        if existing is not None and existing.status == "SUPERSEDED" and status != "SUPERSEDED":
            return _error(
                "CONFIRMATION_RETIRED",
                "That confirmation has already been replaced on this record and cannot be made current "
                "again; a replacement must arrive as a new confirmation_id that names the confirmation "
                "it supersedes.",
                "confirmation_id",
            )
        retired = None
        if supersedes is not None:
            prior = (
                self.config.designation_confirmations.get(supersedes)
                if isinstance(supersedes, str)
                else None
            )
            if (
                prior is None
                or prior.service_record_id != rec.service_record_id
                or prior.confirmation_id == confirmation_id
            ):
                return _error(
                    "SUPERSEDES_NOT_FOUND",
                    "supersedes must name a confirmation already received on this record.",
                    "supersedes",
                )
            if prior.status != "ISSUED" or prior.superseded_by is not None:
                return _error(
                    "SUPERSEDES_NOT_CURRENT",
                    "supersedes must name a confirmation on this record that has not already been "
                    "replaced; name the live confirmation instead.",
                    "supersedes",
                )
            retired = prior.confirmation_id
        kept_supersedes = existing.supersedes if existing is not None else None
        kept_superseded_by = existing.superseded_by if existing is not None else None
        data = self._begin()
        if retired is not None:
            data["designation_confirmations"][retired]["status"] = "SUPERSEDED"
            data["designation_confirmations"][retired]["superseded_by"] = confirmation_id
        data["designation_confirmations"][confirmation_id] = {
            "confirmation_id": confirmation_id,
            "service_record_id": rec.service_record_id,
            "docket_number": docket_number,
            "parcel_key": parcel_key,
            "linked_role": linked_role,
            "as_of_date": as_of.isoformat(),
            "designation_kind": designation_kind,
            "owner_name": name,
            "basis": basis,
            "status": status,
            "mailing_token_masked": _mask_token(mailing_token),
            "supersedes": retired if retired is not None else kept_supersedes,
            "superseded_by": kept_superseded_by,
        }
        err = self._commit(data)
        if err is not None:
            return err
        return {
            "designation_confirmation": self._confirmation_view(
                self.config.designation_confirmations[confirmation_id]
            ),
            "superseded_confirmation": (
                self._confirmation_view(self.config.designation_confirmations[retired])
                if retired is not None
                else None
            ),
        }

    @tool
    def add_recipient_from_confirmation(self, pin_ref: str, confirmation_id: str) -> dict:
        """Attach an OWNER or ABUTTER recipient from a live stored designation confirmation.

        The role is derived from the confirmation's parcel key, never asserted by the
        caller. A confirmation replaced upstream is refused; when a selected recipient
        rests on a retired confirmation, that recipient becomes REPLACED and the new
        recipient from the live confirmation takes its place. There is no way to attach
        a recipient by typed name, street address or token.

        Args:
            pin_ref: Pin of the open record the recipient joins.
            confirmation_id: confirmation_id previously accepted by
                receive_designation_confirmation on this same record.

        Returns:
            recipient (recipient_ref, role, designation kind and source, display_name,
            masked token, as_of_date, state), replaced_recipient when a retired
            designation was superseded, and selected_count for the record.
        """
        rec, err = self._open_record(pin_ref)
        if err is not None:
            return err
        conf = (
            self.config.designation_confirmations.get(confirmation_id)
            if isinstance(confirmation_id, str)
            else None
        )
        if conf is None or conf.service_record_id != rec.service_record_id:
            return _error(
                "CONFIRMATION_NOT_RECOGNIZED",
                "The designation confirmation is not a current source for a recipient.",
                "confirmation_id",
            )
        if conf.status != "ISSUED":
            return _error(
                "CONFIRMATION_SUPERSEDED",
                "The designation confirmation is not a current source for a recipient.",
                "confirmation_id",
            )
        if rec.notice_type == "PH-WITHDRAWAL" and conf.linked_role == "ABUTTER":
            return _error(
                "ROLE_NOT_ALLOWED",
                "A withdrawn notice is served only to the applicant and the owner of record.",
                "confirmation_id",
            )
        replaced = None
        for r in self._recipients_of(rec, "SELECTED"):
            if r.parcel_key != conf.parcel_key:
                continue
            if r.designation_source == conf.confirmation_id:
                return _error(
                    "RECIPIENT_ALREADY_SELECTED",
                    "A recipient for that designation is already selected on this record.",
                    "confirmation_id",
                )
            if self._confirmation_status(r.designation_source) == "ISSUED":
                return _error(
                    "RECIPIENT_ALREADY_SELECTED",
                    "A recipient for that designation is already selected on this record.",
                    "confirmation_id",
                )
            replaced = r
            break
        new_ref = self._next_ref(list(self.config.recipients.keys()), f"RCP-{rec.service_record_id}-")
        data = self._begin()
        if replaced is not None:
            data["recipients"][replaced.recipient_ref]["state"] = "REPLACED"
            data["recipients"][replaced.recipient_ref]["superseded_by_recipient_ref"] = new_ref
        data["recipients"][new_ref] = {
            "recipient_ref": new_ref,
            "service_record_id": rec.service_record_id,
            "role": conf.linked_role,
            "designation_kind": conf.designation_kind,
            "designation_source": conf.confirmation_id,
            "display_name": conf.owner_name,
            "mailing_token_masked": conf.mailing_token_masked,
            "as_of_date": conf.as_of_date,
            "parcel_key": conf.parcel_key,
            "state": "SELECTED",
            "revoked_reason": None,
            "superseded_by_recipient_ref": None,
        }
        err = self._commit(data)
        if err is not None:
            return err
        refreshed = self.config.service_records[rec.service_record_id]
        return {
            "recipient": self._recipient_view(self.config.recipients[new_ref]),
            "replaced_recipient": (
                self._recipient_view(self.config.recipients[replaced.recipient_ref])
                if replaced is not None
                else None
            ),
            "selected_count": len(self._recipients_of(refreshed, "SELECTED")),
        }

    @tool
    def revoke_recipient(self, pin_ref: str, recipient_ref: str, reason: str) -> dict:
        """Withdraw a selected recipient that has not been mailed, keeping the history.

        Refused once any dispatch has been recorded for the recipient, because a mailed
        recipient can only be superseded by a replacement, and refused on a certified or
        superseded record. The recipient stays visible as REVOKED with the operator's
        reason and is no longer part of the served set.

        Args:
            pin_ref: Pin of the open record holding the recipient.
            recipient_ref: Recipient handle from add_recipient_from_confirmation or
                open_service_record.
            reason: Operator reason, at most 500 characters, retained and printed on
                readbacks; it must not contain a street address or a mailing token.

        Returns:
            recipient (recipient_ref, role, designation_source, state, revoked_reason),
            selected_count and revoked_count for the record.
        """
        rec, err = self._open_record(pin_ref)
        if err is not None:
            return err
        target = None
        if isinstance(recipient_ref, str):
            for r in self.config.recipients.values():
                if r.recipient_ref == recipient_ref and r.service_record_id == rec.service_record_id:
                    target = r
                    break
        if target is None or target.state != "SELECTED":
            return _error(
                "RECIPIENT_NOT_RECOGNIZED",
                "No selected recipient of this service record has that reference.",
                "recipient_ref",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _error("INVALID_REASON", "reason must state why the recipient is withdrawn.", "reason")
        if len(reason) > MAX_NOTE_LENGTH:
            return _error(
                "INVALID_REASON",
                f"reason must be at most {MAX_NOTE_LENGTH} characters.",
                "reason",
            )
        if not _text_is_clean(reason):
            return _error(
                "INVALID_REASON",
                "reason must not contain a street address or a mailing token.",
                "reason",
            )
        for d in self.config.dispatches.values():
            if d.recipient_ref == target.recipient_ref:
                return _error(
                    "RECIPIENT_ALREADY_MAILED",
                    "This recipient already has a recorded mailing and cannot be withdrawn.",
                    "recipient_ref",
                )
        data = self._begin()
        data["recipients"][target.recipient_ref]["state"] = "REVOKED"
        data["recipients"][target.recipient_ref]["revoked_reason"] = reason
        err = self._commit(data)
        if err is not None:
            return err
        refreshed = self.config.service_records[rec.service_record_id]
        return {
            "recipient": self._recipient_view(self.config.recipients[target.recipient_ref]),
            "selected_count": len(self._recipients_of(refreshed, "SELECTED")),
            "revoked_count": len(self._recipients_of(refreshed, "REVOKED")),
        }

    @tool
    def record_exclusion(
        self,
        pin_ref: str,
        candidate_ref: str,
        reason_codes: List[ExclusionReason],
        note: Optional[str] = None,
    ) -> dict:
        """Record why one scanned candidate is not part of the served set, local to this record.

        The candidate must come from a stored scan window of this record, and must not be
        the live mailing of a selected recipient. A second disposition for the same
        candidate supersedes the earlier entry without erasing it, and excluding a piece
        that served another docket leaves that docket's service record untouched.

        Args:
            pin_ref: Pin of the open record the disposition is written on.
            candidate_ref: candidate_ref returned by list_candidate_receipts for this record.
            reason_codes: One or two distinct codes, primary first, from
                SUPERSEDED-REVISION, PRIOR-OWNER, OTHER-DOCKET, DESIGNATION-SUPERSEDED.
            note: Optional explanation of at most 500 characters, printed on the
                certificate; omit it when nothing needs saying.

        Returns:
            exclusion (exclusion_ref, candidate_ref, reason_codes, note, recorded_by,
            recorded_at), superseded_exclusion_ref, candidate_disposition EXCLUDED, and
            undispositioned_count still outstanding on this record.
        """
        rec, err = self._open_record(pin_ref)
        if err is not None:
            return err
        dispatch = None
        if isinstance(candidate_ref, str) and candidate_ref.startswith("CND-"):
            dispatch = self.config.dispatches.get(candidate_ref[4:])
        in_scan = False
        if dispatch is not None:
            for w in rec.scanned_windows:
                if any(d.dispatch_ref == dispatch.dispatch_ref for d in self._candidate_rows(rec, w)):
                    in_scan = True
                    break
        if dispatch is None or not in_scan:
            return _error(
                "CANDIDATE_NOT_RECOGNIZED",
                "That handle did not come from a scan of this service record.",
                "candidate_ref",
            )
        if not isinstance(reason_codes, list) or not reason_codes or len(reason_codes) > 2:
            return _error(
                "INVALID_REASON_CODES",
                "reason_codes must list one or two codes, primary first.",
                "reason_codes",
            )
        codes: List[str] = []
        for code in reason_codes:
            if not isinstance(code, str) or code not in EXCLUSION_REASONS:
                return _error(
                    "INVALID_REASON_CODES",
                    "reason_codes must come from the shared exclusion code set.",
                    "reason_codes",
                )
            if code in codes:
                return _error(
                    "INVALID_REASON_CODES",
                    "reason_codes must be distinct.",
                    "reason_codes",
                )
            codes.append(code)
        if note is not None:
            if not isinstance(note, str):
                return _error("INVALID_NOTE", "note must be text.", "note")
            if len(note) > MAX_NOTE_LENGTH:
                return _error("INVALID_NOTE", f"note must be at most {MAX_NOTE_LENGTH} characters.", "note")
            if not _text_is_clean(note):
                return _error(
                    "INVALID_NOTE",
                    "note must not contain a street address or a mailing token.",
                    "note",
                )
        if dispatch.recipient_ref:
            for r in self.config.recipients.values():
                if (
                    r.recipient_ref == dispatch.recipient_ref
                    and r.service_record_id == rec.service_record_id
                    and r.state == "SELECTED"
                ):
                    return _error(
                        "CANDIDATE_IS_SELECTED",
                        "That candidate is the recorded mailing of a selected recipient.",
                        "candidate_ref",
                    )
        prior = self._effective_exclusion(rec.service_record_id, dispatch.dispatch_ref)
        new_ref = self._next_ref(list(self.config.exclusions.keys()), f"EXC-{rec.service_record_id}-")
        data = self._begin()
        if prior is not None:
            data["exclusions"][prior.exclusion_ref]["superseded_by_exclusion_ref"] = new_ref
        data["exclusions"][new_ref] = {
            "exclusion_ref": new_ref,
            "service_record_id": rec.service_record_id,
            "candidate_ref": candidate_ref,
            "dispatch_ref": dispatch.dispatch_ref,
            "reason_codes": codes,
            "note": note,
            "recorded_by": OPERATOR,
            "recorded_at": self.config.current_time,
            "superseded_by_exclusion_ref": None,
        }
        err = self._commit(data)
        if err is not None:
            return err
        refreshed = self.config.service_records[rec.service_record_id]
        return {
            "exclusion": self._exclusion_view(self.config.exclusions[new_ref]),
            "superseded_exclusion_ref": prior.exclusion_ref if prior is not None else None,
            "candidate_disposition": "EXCLUDED",
            "undispositioned_count": len(self._undispositioned(refreshed)),
        }

    @tool
    def record_dispatch(
        self,
        pin_ref: str,
        recipient_ref: str,
        dispatched_on: str,
        mail_class: MailClass,
        accepted_on: str,
        tracking_number: Optional[str] = None,
    ) -> dict:
        """Record a mailing to a selected recipient together with its mailroom acceptance.

        One call writes the mailpiece and its dated MAILROOM-ACCEPTANCE evidence, which is
        what makes the recipient served. Dates are Windrow business dates: the dispatch
        may not precede the revision's posting date and no date may be after today's, so
        future and post-dated acceptances are refused. A recipient that already carries a
        mailing with evidence cannot be mailed again here.

        Args:
            pin_ref: Pin of the open record the mailing is recorded on.
            recipient_ref: Handle of a SELECTED recipient of that record.
            dispatched_on: Business date the piece entered the mail, YYYY-MM-DD.
            mail_class: FIRST-CLASS or CERTIFIED.
            accepted_on: Business date the mailroom accepted the piece, YYYY-MM-DD; not
                before dispatched_on and not after today's business date.
            tracking_number: USPS article number of 20 to 22 digits, required for
                CERTIFIED and omitted for FIRST-CLASS.

        Returns:
            dispatch (dispatch_ref, recipient_ref, docket, dates, class, masked token,
            tracking_number), the evidence item with its is_late flag, and
            recipients_without_evidence still outstanding on this record.
        """
        rec, err = self._open_record(pin_ref)
        if err is not None:
            return err
        target = None
        if isinstance(recipient_ref, str):
            for r in self.config.recipients.values():
                if r.recipient_ref == recipient_ref and r.service_record_id == rec.service_record_id:
                    target = r
                    break
        if target is None or target.state != "SELECTED":
            return _error(
                "RECIPIENT_NOT_RECOGNIZED",
                "No selected recipient of this service record has that reference.",
                "recipient_ref",
            )
        if not isinstance(target.designation_source, str) or not target.designation_source.strip():
            return _error(
                "RECIPIENT_WITHOUT_SOURCE",
                "That recipient has no designation source to mail against.",
                "recipient_ref",
            )
        if rec.notice_type == "PH-WITHDRAWAL" and target.role == "ABUTTER":
            return _error(
                "ROLE_NOT_ALLOWED",
                "A withdrawn notice is served only to the applicant and the owner of record.",
                "recipient_ref",
            )
        for d in self.config.dispatches.values():
            if d.recipient_ref == target.recipient_ref and self._evidence_rows(d.dispatch_ref):
                return _error(
                    "RECIPIENT_ALREADY_MAILED",
                    "A mailing with evidence is already recorded for this recipient.",
                    "recipient_ref",
                )
        if mail_class not in ("FIRST-CLASS", "CERTIFIED"):
            return _error("INVALID_MAIL_CLASS", "mail_class must be FIRST-CLASS or CERTIFIED.", "mail_class")
        dispatch_date, err = self._parse_business_date(dispatched_on, "dispatched_on")
        if err is not None:
            return err
        accept_date, err = self._parse_business_date(accepted_on, "accepted_on")
        if err is not None:
            return err
        posted = date.fromisoformat(rec.posted_on)
        if dispatch_date < posted:
            return _error(
                "DISPATCH_BEFORE_POSTING",
                "dispatched_on may not be before the revision's posting date.",
                "dispatched_on",
            )
        today = self._local_today()
        if dispatch_date > today:
            return _error(
                "DISPATCH_IN_FUTURE",
                "dispatched_on may not be after today's business date.",
                "dispatched_on",
            )
        if accept_date < dispatch_date:
            return _error(
                "ACCEPTANCE_BEFORE_DISPATCH",
                "accepted_on may not be before dispatched_on.",
                "accepted_on",
            )
        if accept_date > today:
            return _error(
                "ACCEPTANCE_IN_FUTURE",
                "accepted_on may not be after today's business date.",
                "accepted_on",
            )
        if mail_class == "CERTIFIED":
            if not isinstance(tracking_number, str) or not TRACKING_PATTERN.match(tracking_number):
                return _error(
                    "TRACKING_NUMBER_REQUIRED",
                    "A CERTIFIED piece requires a tracking_number of 20 to 22 digits.",
                    "tracking_number",
                )
            tracking = tracking_number
        else:
            if tracking_number is not None:
                return _error(
                    "TRACKING_NOT_ALLOWED",
                    "A FIRST-CLASS piece carries no article number; omit tracking_number.",
                    "tracking_number",
                )
            tracking = None
        dispatch_ref = self._next_ref(list(self.config.dispatches.keys()), f"DSP-{rec.service_record_id}-")
        evidence_ref = self._next_ref(
            [e.evidence_ref for e in self._evidence_rows(dispatch_ref)], f"EVD-{dispatch_ref}-"
        )
        late = accept_date.isoformat() > rec.certification_due
        data = self._begin()
        data["dispatches"][dispatch_ref] = {
            "dispatch_ref": dispatch_ref,
            "service_record_id": rec.service_record_id,
            "recipient_ref": target.recipient_ref,
            "docket_number": rec.docket_number,
            "role_as_mailed": target.role,
            "dispatched_on": dispatch_date.isoformat(),
            "mail_class": mail_class,
            "mailing_token_masked": target.mailing_token_masked,
            "tracking_number": tracking,
            "routing_segment": rec.routing_segment,
        }
        data["receipt_evidence"][evidence_ref] = {
            "evidence_ref": evidence_ref,
            "dispatch_ref": dispatch_ref,
            "evidence_kind": "MAILROOM-ACCEPTANCE",
            "evidence_date": accept_date.isoformat(),
            "is_late": late,
        }
        err = self._commit(data)
        if err is not None:
            return err
        refreshed = self.config.service_records[rec.service_record_id]
        outstanding = [
            r
            for r in self._recipients_of(refreshed, "SELECTED")
            if not self._evidence_rows_for_recipient(r.recipient_ref)
        ]
        return {
            "dispatch": self._dispatch_view(self.config.dispatches[dispatch_ref]),
            "evidence": self._evidence_view(self.config.receipt_evidence[evidence_ref]),
            "recipients_without_evidence": len(outstanding),
        }

    def _dispatches_for_recipient(self, recipient_ref: str) -> List[Dispatch]:
        rows = [d for d in self.config.dispatches.values() if d.recipient_ref == recipient_ref]
        return sorted(rows, key=lambda d: d.dispatch_ref)

    def _evidence_rows_for_recipient(self, recipient_ref: str) -> List[ReceiptEvidence]:
        rows: List[ReceiptEvidence] = []
        for d in self._dispatches_for_recipient(recipient_ref):
            rows.extend(self._evidence_rows(d.dispatch_ref))
        return rows

    @tool
    def issue_service_certificate(self, pin_ref: str) -> dict:
        """Freeze the service certificate for one open record after the completeness checks.

        Issue is refused unless at least one candidate scan window is stored, every
        candidate in every stored window is selected or excluded, every selected
        recipient carries dated evidence, and no selected recipient rests on a
        designation confirmation the register has since superseded. Late evidence does
        not block issue; it is kept, flagged per item, and reported on the certificate.

        Args:
            pin_ref: Pin of the open record to certify.

        Returns:
            certificate_ref, status CERTIFIED, outcome (HEARING-SERVED, or NO-HEARING
            for a withdrawal notice), late_evidence flag, selection_summary counts and
            the scanned_windows the certificate freezes.
        """
        rec, err = self._open_record(pin_ref)
        if err is not None:
            return err
        selected = self._recipients_of(rec, "SELECTED")
        if not selected:
            return _error(
                "NO_SELECTED_RECIPIENTS",
                "At least one selected recipient is required before certifying.",
                "pin_ref",
            )
        if not rec.scanned_windows:
            return _error(
                "NO_SCAN_COVERAGE",
                "Record a bounded candidate scan before certifying.",
                "pin_ref",
            )
        undispositioned = self._undispositioned(rec)
        if undispositioned:
            handles = ", ".join(self._candidate_ref(d) for d in undispositioned[:6])
            return _error(
                "UNDISPOSITIONED_CANDIDATES",
                f"Every candidate from the stored scan windows needs a selection or an "
                f"exclusion: {handles}.",
                "candidates",
            )
        missing = [r for r in selected if not self._evidence_rows_for_recipient(r.recipient_ref)]
        if missing:
            handles = ", ".join(r.recipient_ref for r in missing[:6])
            return _error(
                "MISSING_EVIDENCE",
                f"These selected recipients have no dated evidence: {handles}.",
                "recipients",
            )
        blocked = [
            r for r in selected if self._confirmation_status(r.designation_source) not in (None, "ISSUED")
        ]
        if blocked:
            handles = ", ".join(r.recipient_ref for r in blocked[:6])
            return _error(
                "SUPERSEDED_DESIGNATION",
                f"These selected recipients rest on a designation that is no longer "
                f"current: {handles}.",
                "recipients",
            )
        if rec.notice_type == "PH-WITHDRAWAL":
            hearing_roles = [r for r in selected if r.role == "ABUTTER"]
            if hearing_roles:
                handles = ", ".join(r.recipient_ref for r in hearing_roles[:6])
                return _error(
                    "ROLE_NOT_ALLOWED",
                    f"A withdrawn notice is served only to the applicant and the owner of "
                    f"record; remove: {handles}.",
                    "recipients",
                )
        late = False
        cert_recipients = []
        for r in selected:
            items = []
            for e in self._evidence_rows_for_recipient(r.recipient_ref):
                if e.is_late:
                    late = True
                items.append(
                    {
                        "evidence_kind": e.evidence_kind,
                        "evidence_date": e.evidence_date,
                        "is_late": e.is_late,
                        "dispatch_ref": e.dispatch_ref,
                    }
                )
            cert_recipients.append(
                {
                    "recipient_ref": r.recipient_ref,
                    "role": r.role,
                    "designation_kind": r.designation_kind,
                    "designation_source": r.designation_source,
                    "display_name": r.display_name,
                    "mailing_token_masked": r.mailing_token_masked,
                    "as_of_date": r.as_of_date,
                    "evidence": items,
                }
            )
        cert_exclusions = []
        for x in sorted(
            (
                x
                for x in self.config.exclusions.values()
                if x.service_record_id == rec.service_record_id
                and x.superseded_by_exclusion_ref is None
            ),
            key=lambda x: x.exclusion_ref,
        ):
            view = self._exclusion_view(x)
            cert_exclusions.append(
                {
                    "exclusion_ref": x.exclusion_ref,
                    "candidate_ref": x.candidate_ref,
                    "docket_number": view["docket_number"] or rec.docket_number,
                    "reason_codes": list(x.reason_codes),
                    "note": x.note,
                    "recorded_by": x.recorded_by,
                    "recorded_at": x.recorded_at,
                }
            )
        revoked = self._recipients_of(rec, "REVOKED")
        cert_revoked = [
            {
                "recipient_ref": r.recipient_ref,
                "role": r.role,
                "designation_kind": r.designation_kind,
                "designation_source": r.designation_source,
                "revoked_reason": r.revoked_reason,
            }
            for r in revoked
        ]
        revision_number = rec.revision_ref.rsplit("-", 1)[-1]
        certificate_ref = self._next_ref(
            list(self.config.certificates.keys()),
            f"CERT-{rec.docket_number}-R{revision_number}-",
        )
        certificate = {
            "certificate_ref": certificate_ref,
            "service_record_id": rec.service_record_id,
            "pin_ref": pin_ref,
            "revision_ref": rec.revision_ref,
            "docket_number": rec.docket_number,
            "notice_type": rec.notice_type,
            "hearing_date": rec.hearing_date,
            "outcome": "NO-HEARING" if rec.notice_type == "PH-WITHDRAWAL" else "HEARING-SERVED",
            "certification_due": rec.certification_due,
            "issued_at": self.config.current_time,
            "issued_by": OPERATOR,
            "late_evidence": late,
            "selected_recipients": cert_recipients,
            "exclusions": cert_exclusions,
            "revoked_recipients": cert_revoked,
            "scanned_windows": [w.model_dump() for w in rec.scanned_windows],
            "selection_summary": {
                "selected_count": len(cert_recipients),
                "excluded_count": len(cert_exclusions),
                "revoked_count": len(cert_revoked),
            },
        }
        data = self._begin()
        data["certificates"][certificate_ref] = certificate
        data["service_records"][rec.service_record_id]["status"] = "CERTIFIED"
        data["service_records"][rec.service_record_id]["certificate_ref"] = certificate_ref
        err = self._commit(data)
        if err is not None:
            return err
        stored = self.config.certificates[certificate_ref]
        return {
            "certificate_ref": stored.certificate_ref,
            "status": self.config.service_records[rec.service_record_id].status,
            "outcome": stored.outcome,
            "late_evidence": stored.late_evidence,
            "selection_summary": stored.selection_summary.model_dump(),
            "scanned_windows": [w.model_dump() for w in stored.scanned_windows],
        }

    @tool
    def read_service_certificate(self, pin_ref: str) -> dict:
        """Read back the frozen service certificate for the board packet.

        Pure read: nothing is issued, refreshed or expired by it. The certificate names
        the pinned revision and docket, notice type, hearing date, certification due
        date, outcome, issuing clerk, every selected recipient with role, designation
        kind and source, masked token and each dated evidence item, every effective
        exclusion with its reason codes and recording clerk, any revoked recipient, and
        the scan windows certification was measured against.

        Args:
            pin_ref: Pin of a certified record; the certificate reference is read from
                the record itself.

        Returns:
            certificate (frozen readback above) and verification.other_records, one row
            per other service record with status, recipient, dispatch and exclusion
            counts so untouched records can be checked. Refused while no certificate
            has been issued for the record.
        """
        rec = self._record_by_pin(pin_ref)
        if rec is None:
            return _error(
                "PIN_NOT_RECOGNIZED",
                "The desk has no service record for that reference.",
                "pin_ref",
            )
        if not rec.certificate_ref or rec.certificate_ref not in self.config.certificates:
            return _error(
                "CERTIFICATE_NOT_ISSUED",
                "No service certificate has been issued for this record.",
                "pin_ref",
            )
        certificate = self.config.certificates[rec.certificate_ref]
        others = []
        for other in sorted(self.config.service_records.values(), key=lambda r: r.service_record_id):
            if other.service_record_id == rec.service_record_id:
                continue
            others.append(
                {
                    "service_record_id": other.service_record_id,
                    "docket_number": other.docket_number,
                    "status": other.status,
                    "recipient_count": len(
                        [
                            r
                            for r in self.config.recipients.values()
                            if r.service_record_id == other.service_record_id
                        ]
                    ),
                    "dispatch_count": len(
                        [
                            d
                            for d in self.config.dispatches.values()
                            if d.service_record_id == other.service_record_id
                        ]
                    ),
                    "exclusions_recorded": len(
                        [
                            x
                            for x in self.config.exclusions.values()
                            if x.service_record_id == other.service_record_id
                        ]
                    ),
                }
            )
        return {
            "certificate": certificate.model_dump(),
            "verification": {"other_records": others},
        }


TOOL_CLASS = DocketDelivery

