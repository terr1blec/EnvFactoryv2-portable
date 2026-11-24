"""PegasusEmbryoLab — embryo-recovery laboratory console.

The laboratory director imports Heartland Equine Reproduction Veterinary Practice's
versioned flush requests, accessions flushes, records graded embryo outcomes, and
exports versioned embryo reports back to the veterinarian.
"""

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Wire shapes / vocabularies
# --------------------------------------------------------------------------------------

FLUSH_WIRE_KEYS = (
    "flush_request_id",
    "version",
    "predecessor_version",
    "breeding_order_id",
    "breeding_order_version",
    "farm_id",
    "mare_id",
    "stallion_id",
    "flush_date",
    "requested_service",
    "recipient_required",
    "recipient_mare_id",
    "status",
)

REPORT_WIRE_KEYS = (
    "embryo_report_id",
    "version",
    "predecessor_version",
    "flush_request_id",
    "flush_request_version",
    "mare_id",
    "collection_date",
    "embryos_recovered",
    "embryo_grade",
    "embryo_stage",
    "transfer_status",
    "recipient_mare_id",
    "pregnancy_check_date",
    "status",
)

SERVICES = ("EMBRYO_RECOVERY_AND_TRANSFER", "EMBRYO_RECOVERY_ONLY")
REQUEST_STATUSES = ("REQUESTED", "ACCEPTED", "CANCELLED", "WITHDRAWN")
GRADES = ("GRADE_1", "GRADE_2", "GRADE_3", "UNGRADABLE")
STAGES = ("BLASTOCYST", "MORULA")
TRANSFER_STATUSES = ("TRANSFERRED", "CRYOPRESERVED", "DISCARDED")

EMBRYO_ITEM_KEYS = (
    "embryo_grade",
    "embryo_stage",
    "transfer_status",
    "recipient_mare_id",
    "pregnancy_check_date",
    "cryostorage_location",
    "vitrification_kit_lot_id",
)

DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Sentinel so an omitted nullable argument can be distinguished from an explicit null.
_OMIT = "__OMIT__"


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------

def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str) or DATE_PATTERN.match(value) is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _flush_key(flush_request_id: str, version: int) -> str:
    return "%s#v%s" % (flush_request_id, version)


def _report_key(embryo_report_id: str, version: int) -> str:
    return "%s#v%s" % (embryo_report_id, version)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"success": False, "error": err}


def _subject_mismatch(cited: Optional["ReceivedFlushRequest"],
                      current: "ReceivedFlushRequest") -> Optional[str]:
    if cited is None:
        return None
    for name in ("mare_id", "flush_date", "requested_service",
                 "recipient_required", "recipient_mare_id"):
        if getattr(cited, name) != getattr(current, name):
            return name
    return None


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------

class ReceivedFlushRequest(BaseModel):
    flush_request_id: str = Field(description="Veterinarian's stable business ID for the flush request.")
    version: int = Field(ge=1, description="Positive version number; the first version is 1 and later versions increment by one.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null for the first version.")
    breeding_order_id: str = Field(description="Upstream breeding order business ID, retained verbatim.")
    breeding_order_version: int = Field(ge=1, description="Version of the cited breeding order.")
    farm_id: str = Field(description="Sending farm ID, for example FRM-001.")
    mare_id: str = Field(description="Donor mare ID, for example MARE-2026-0147.")
    stallion_id: str = Field(description="Stallion ID, for example STL-2026-0021.")
    flush_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="America/New_York calendar date of the flush, YYYY-MM-DD.")
    requested_service: Literal["EMBRYO_RECOVERY_AND_TRANSFER", "EMBRYO_RECOVERY_ONLY"] = Field(description="Requested laboratory service.")
    recipient_required: bool = Field(description="True when a recipient mare is required before transfer; false means none is assigned before recovery.")
    recipient_mare_id: Optional[str] = Field(default=None, description="Recipient mare ID, or null when none is assigned.")
    status: Literal["REQUESTED", "ACCEPTED", "CANCELLED", "WITHDRAWN"] = Field(description="Veterinarian-owned request status, retained verbatim.")
    received_at: str = Field(description="Local receipt timestamp, ISO 8601 UTC, stamped from current_time.")


class FlushAccession(BaseModel):
    accession_id: str = Field(description="Generated local accession ID, for example ACC-2026-0001.")
    flush_request_id: str = Field(description="Business ID of the authorizing flush request.")
    flush_request_version: int = Field(ge=1, description="Exact received request version cited by this accession.")
    mare_id: str = Field(description="Donor mare ID copied from the cited request version.")
    flush_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Flush date copied from the cited request version.")
    received_at: str = Field(description="ISO 8601 UTC timestamp when the accession was opened.")
    staff_id: str = Field(description="Receiving embryologist or staff reference ID.")
    holding_media_lot_id: str = Field(description="HOLDING_MEDIA reference lot used for the flush.")
    accession_status: Literal["OPEN", "RECOVERED", "NO_EMBRYO", "REPORTED", "VOID"] = Field(description="Local accession lifecycle status.")
    embryos_recovered: Optional[int] = Field(default=None, ge=0, description="Integer flush total; null until recovery is recorded.")
    recovery_recorded_at: Optional[str] = Field(default=None, description="ISO 8601 UTC timestamp of the latest recovery recording; null before recovery.")
    voided_at: Optional[str] = Field(default=None, description="ISO 8601 UTC timestamp when the accession was voided; null otherwise.")


class EmbryoRecord(BaseModel):
    embryo_id: str = Field(description="Generated local embryo ID, for example LEM-2026-0001.")
    accession_id: str = Field(description="Local accession that produced the recovery record.")
    embryo_number: int = Field(ge=1, description="One-based sequence number within the accession recovery set.")
    embryo_grade: Literal["GRADE_1", "GRADE_2", "GRADE_3", "UNGRADABLE"] = Field(description="Morphological grade of the recovered embryo.")
    embryo_stage: Literal["BLASTOCYST", "MORULA"] = Field(description="Developmental stage of the recovered embryo.")
    transfer_status: Literal["TRANSFERRED", "CRYOPRESERVED", "DISCARDED"] = Field(description="Transfer, cryopreservation or discard outcome.")
    recipient_mare_id: Optional[str] = Field(default=None, description="Recipient mare ID for a transfer, otherwise null.")
    pregnancy_check_date: Optional[str] = Field(default=None, description="Scheduled pregnancy-check calendar date for a transfer, otherwise null.")
    cryostorage_location: Optional[str] = Field(default=None, description="CRYOSTORAGE location for a cryopreserved embryo, otherwise null.")
    vitrification_kit_lot_id: Optional[str] = Field(default=None, description="VITRIFICATION_KIT media lot for a cryopreserved embryo, otherwise null.")
    recorded_at: str = Field(description="ISO 8601 UTC timestamp when this embryo record was created.")
    record_status: Literal["ACTIVE", "RETIRED"] = Field(description="ACTIVE while it feeds drafts; RETIRED once replaced or the accession is voided.")


class EmbryoReportDraft(BaseModel):
    draft_id: str = Field(description="Generated local draft ID, for example DRF-2026-0001.")
    accession_id: str = Field(description="Accession providing the recovery evidence.")
    embryo_id: str = Field(description="Selected local embryo record feeding the candidate wire values.")
    base_embryo_report_id: Optional[str] = Field(default=None, description="Existing report ID being corrected or voided; null for a first FINAL report.")
    base_version: Optional[int] = Field(default=None, ge=1, description="Current version of the base report; null for a first FINAL report.")
    intended_status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Status the exported report version will carry.")
    flush_request_id: str = Field(description="Flush-request business ID cited by the candidate report.")
    flush_request_version: int = Field(ge=1, description="Exact request version cited by the candidate report.")
    mare_id: str = Field(description="Candidate donor mare ID, preserved from the accession or base report.")
    collection_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Candidate collection calendar date, preserved from the accession or base report.")
    embryos_recovered: int = Field(ge=0, description="Flush total from the accession; not a per-embryo count.")
    embryo_grade: Literal["GRADE_1", "GRADE_2", "GRADE_3", "UNGRADABLE"] = Field(description="Candidate morphological grade.")
    embryo_stage: Literal["BLASTOCYST", "MORULA"] = Field(description="Candidate developmental stage.")
    transfer_status: Literal["TRANSFERRED", "CRYOPRESERVED", "DISCARDED"] = Field(description="Candidate outcome.")
    recipient_mare_id: Optional[str] = Field(default=None, description="Candidate recipient mare ID, or null.")
    pregnancy_check_date: Optional[str] = Field(default=None, description="Candidate pregnancy-check calendar date, or null.")
    draft_status: Literal["EDITABLE", "EXPORTED", "DISCARDED"] = Field(description="Local draft lifecycle status.")
    created_at: str = Field(description="ISO 8601 UTC creation timestamp.")
    updated_at: str = Field(description="ISO 8601 UTC last-edit timestamp.")
    exported_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null until exported.")


class EmbryoReport(BaseModel):
    embryo_report_id: str = Field(description="Stable report business ID, for example EMB-2026-0001.")
    version: int = Field(ge=1, description="Positive report version; the first version is 1.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null for version 1.")
    flush_request_id: str = Field(description="Cited flush-request business ID.")
    flush_request_version: int = Field(ge=1, description="Exact cited flush-request version.")
    mare_id: str = Field(description="Donor mare ID preserved from the accession or base report.")
    collection_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Collection calendar date preserved from the accession or base report.")
    embryos_recovered: int = Field(ge=0, description="Flush total, not a complete per-embryo inventory.")
    embryo_grade: Literal["GRADE_1", "GRADE_2", "GRADE_3", "UNGRADABLE"] = Field(description="Grade of the reported (selected) embryo.")
    embryo_stage: Literal["BLASTOCYST", "MORULA"] = Field(description="Stage of the reported (selected) embryo.")
    transfer_status: Literal["TRANSFERRED", "CRYOPRESERVED", "DISCARDED"] = Field(description="Outcome of the reported (selected) embryo.")
    recipient_mare_id: Optional[str] = Field(default=None, description="Recipient mare ID for a transfer, otherwise null.")
    pregnancy_check_date: Optional[str] = Field(default=None, description="Scheduled pregnancy-check calendar date for a transfer, otherwise null.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Report version status.")
    exported_at: str = Field(description="Local ISO 8601 UTC export timestamp; outside the wire payload.")
    accession_id: str = Field(description="Local accession link; outside the wire payload.")
    embryo_id: str = Field(description="Local selected-embryo link; outside the wire payload.")


class ReferenceEntry(BaseModel):
    reference_type: Literal["LAB_PROFILE", "SEASON", "PARTY", "MARE", "STALLION", "STAFF", "MEDIA_LOT", "CRYOSTORAGE"] = Field(description="Reference table this row belongs to.")
    reference_subtype: str = Field(description="Local subtype such as EMBRYO_LAB, BREEDING_SEASON, FARM, VET, LABORATORY_DIRECTOR, EMBRYOLOGIST, HOLDING_MEDIA, VITRIFICATION_KIT or CRYO_TANK.")
    reference_id: str = Field(description="Stable reference ID, for example LAB-003, BRD-2026-KY, HOLD-2603 or CRYO-A1.")
    display_name: str = Field(description="Human-readable reference name.")
    role_or_description: str = Field(description="Short description of the reference row.")
    time_zone: Optional[str] = Field(default=None, description="IANA time zone for laboratory and season rows; null otherwise.")
    effective_from: Optional[str] = Field(default=None, description="First valid calendar date (YYYY-MM-DD) for season rows; null otherwise.")
    effective_until: Optional[str] = Field(default=None, description="Last valid calendar date (YYYY-MM-DD) for season or media rows; null otherwise.")
    location_code: Optional[str] = Field(default=None, description="Cryostorage location code for CRYOSTORAGE rows; null otherwise.")


def _default_reference_entries() -> Dict[str, ReferenceEntry]:
    rows = [
        ("LAB_PROFILE", "EMBRYO_LAB", "LAB-003", "Pegasus Embryo Lab",
         "Embryo recovery and transfer laboratory, Lexington, Fayette County, Kentucky",
         "America/New_York", None, None, None),
        ("SEASON", "BREEDING_SEASON", "BRD-2026-KY", "2026 Bluegrass breeding season",
         "2026 breeding season, 2026-02-15 through 2026-06-30, America/New_York",
         "America/New_York", "2026-02-15", "2026-06-30", None),
        ("PARTY", "FARM", "FRM-001", "Bluegrass Broodmare Farm",
         "Broodmare farm sending flush requests", None, None, None, None),
        ("PARTY", "STALLION_STATION", "STN-004", "Meadowview Stallion Station",
         "Stallion station supplying semen", None, None, None, None),
        ("PARTY", "VET", "VET-012", "Heartland Equine Reproduction Veterinary Practice",
         "Referring reproduction practice producing flush requests", None, None, None, None),
        ("MARE", "DONOR_MARE", "MARE-2026-0147", "Rosewood Bell",
         "Donor mare reference copy", None, None, None, None),
        ("STALLION", "STALLION", "STL-2026-0021", "Cedar's Comet",
         "Stallion reference copy", None, None, None, None),
        ("STAFF", "LABORATORY_DIRECTOR", "LABDIR-01", "Laboratory Director",
         "Pegasus Embryo Lab laboratory director", None, None, None, None),
        ("STAFF", "EMBRYOLOGIST", "EMB-01", "Embryologist EMB-01",
         "Embryologist available for accessioning and recovery", None, None, None, None),
        ("STAFF", "EMBRYOLOGIST", "EMB-02", "Embryologist EMB-02",
         "Embryologist available for accessioning and recovery", None, None, None, None),
        ("MEDIA_LOT", "HOLDING_MEDIA", "HOLD-2603", "Holding media 0.4% BSA",
         "Holding media lot for flush processing", None, None, "2026-09-30", None),
        ("MEDIA_LOT", "VITRIFICATION_KIT", "VIT-2602", "Vitrification kit",
         "Vitrification kit lot for embryo cryopreservation", None, None, "2026-08-31", None),
        ("CRYOSTORAGE", "CRYO_TANK", "CRYO-A1", "Cryostorage A1",
         "Liquid nitrogen cryostorage tank A1", None, None, None, "CRYO-A1"),
        ("CRYOSTORAGE", "CRYO_TANK", "CRYO-A2", "Cryostorage A2",
         "Liquid nitrogen cryostorage tank A2", None, None, None, "CRYO-A2"),
    ]
    entries: Dict[str, ReferenceEntry] = {}
    for rtype, subtype, rid, name, desc, tz, start, end, loc in rows:
        entries[rid] = ReferenceEntry(
            reference_type=rtype,
            reference_subtype=subtype,
            reference_id=rid,
            display_name=name,
            role_or_description=desc,
            time_zone=tz,
            effective_from=start,
            effective_until=end,
            location_code=loc,
        )
    return entries


class PegasusEmbryoLabConfig(BaseModel):
    current_time: str = Field(default="2026-03-02T13:00:00+00:00", description="Current instant, ISO 8601 UTC; every tool reads now from here.")
    flush_requests: Dict[str, ReceivedFlushRequest] = Field(default_factory=dict, description="Immutable received flush-request versions keyed by '<flush_request_id>#v<version>'.")
    accessions: Dict[str, FlushAccession] = Field(default_factory=dict, description="Laboratory accessions keyed by accession_id.")
    embryo_records: Dict[str, EmbryoRecord] = Field(default_factory=dict, description="Laboratory embryo records keyed by embryo_id.")
    report_drafts: Dict[str, EmbryoReportDraft] = Field(default_factory=dict, description="Local embryo-report drafts keyed by draft_id.")
    embryo_reports: Dict[str, EmbryoReport] = Field(default_factory=dict, description="Exported embryo-report versions keyed by '<embryo_report_id>#v<version>'.")
    reference_entries: Dict[str, ReferenceEntry] = Field(default_factory=_default_reference_entries, description="Read-only reference rows keyed by reference_id.")
    accession_seq: int = Field(default=0, ge=0, description="Last issued local accession sequence number.")
    embryo_seq: int = Field(default=0, ge=0, description="Last issued local embryo sequence number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued local draft sequence number.")
    report_seq: int = Field(default=0, ge=0, description="Last issued embryo-report sequence number.")


DATABASE_SCHEMA = [
    ReceivedFlushRequest,
    FlushAccession,
    EmbryoRecord,
    EmbryoReportDraft,
    EmbryoReport,
    ReferenceEntry,
    PegasusEmbryoLabConfig,
]


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/accessions",
        "/embryo_records",
        "/report_drafts",
        "/embryo_reports",
        "/reference_entries",
    ],
    "advance": [
        "/flush_requests",
    ],
    "protected": [
        "/flush_requests/*/flush_request_id",
        "/flush_requests/*/version",
        "/flush_requests/*/predecessor_version",
        "/flush_requests/*/received_at",
        "/accessions/*/accession_id",
        "/embryo_records/*/embryo_id",
        "/report_drafts/*/draft_id",
        "/embryo_reports/*/embryo_report_id",
        "/embryo_reports/*/version",
        "/embryo_reports/*/predecessor_version",
        "/embryo_reports/*/exported_at",
        "/reference_entries/*/reference_id",
    ],
    "collections": {
        "/accessions": {
            "key": "accession_id",
            "counter": "/accession_seq",
            "counter_prefix": "ACC-2026-",
            "counter_offset": 1,
        },
        "/embryo_records": {
            "key": "embryo_id",
            "counter": "/embryo_seq",
            "counter_prefix": "LEM-2026-",
            "counter_offset": 1,
        },
        "/report_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
            "counter_offset": 1,
        },
        "/reference_entries": {
            "key": "reference_id",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state (links between records and copied rows)."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance', got %r" % (mode,))

    requests = after.get("flush_requests") or {}
    accessions = after.get("accessions") or {}
    records = after.get("embryo_records") or {}
    drafts = after.get("report_drafts") or {}
    reports = after.get("embryo_reports") or {}

    by_version = {}
    for key, row in requests.items():
        rid = row.get("flush_request_id")
        ver = row.get("version")
        expected_key = _flush_key(rid, ver)
        if key != expected_key:
            raise ValueError(
                "flush_requests[%s].flush_request_id: row key must be '%s' "
                "(flush_request_id#v<version>)" % (key, expected_key)
            )
        by_version[(rid, ver)] = row

    if mode == "advance":
        for key in (before.get("flush_requests") or {}):
            if key not in requests:
                raise ValueError(
                    "flush_requests[%s]: received flush-request versions are immutable "
                    "and cannot be removed." % (key,)
                )

    grouped = {}
    for rid, ver in by_version:
        grouped.setdefault(rid, []).append(ver)
    for rid, versions in grouped.items():
        versions = sorted(versions)
        for index, ver in enumerate(versions, start=1):
            if ver != index:
                raise ValueError(
                    "flush_requests[%s#v%s].version: versions for %s must run contiguously "
                    "from 1; found %s" % (rid, ver, rid, versions)
                )
            row = by_version[(rid, ver)]
            expected_pred = None if ver == 1 else ver - 1
            if row.get("predecessor_version") != expected_pred:
                raise ValueError(
                    "flush_requests[%s#v%s].predecessor_version: must be %r, got %r"
                    % (rid, ver, expected_pred, row.get("predecessor_version"))
                )

    for key, acc in accessions.items():
        if acc.get("accession_id") != key:
            raise ValueError(
                "accessions[%s].accession_id: key must equal accession_id %r"
                % (key, acc.get("accession_id"))
            )
        cited = by_version.get((acc.get("flush_request_id"), acc.get("flush_request_version")))
        if cited is None:
            raise ValueError(
                "accessions[%s].flush_request_version: no received flush request %s v%s"
                % (key, acc.get("flush_request_id"), acc.get("flush_request_version"))
            )
        if acc.get("mare_id") != cited.get("mare_id"):
            raise ValueError(
                "accessions[%s].mare_id: must copy %r from flush request %s v%s, got %r"
                % (key, cited.get("mare_id"), acc.get("flush_request_id"),
                   acc.get("flush_request_version"), acc.get("mare_id"))
            )
        if acc.get("flush_date") != cited.get("flush_date"):
            raise ValueError(
                "accessions[%s].flush_date: must copy %r from flush request %s v%s, got %r"
                % (key, cited.get("flush_date"), acc.get("flush_request_id"),
                   acc.get("flush_request_version"), acc.get("flush_date"))
            )

    active = {}
    for key, rec in records.items():
        if rec.get("embryo_id") != key:
            raise ValueError(
                "embryo_records[%s].embryo_id: key must equal embryo_id %r"
                % (key, rec.get("embryo_id"))
            )
        if rec.get("accession_id") not in accessions:
            raise ValueError(
                "embryo_records[%s].accession_id: unknown accession %r"
                % (key, rec.get("accession_id"))
            )
        if rec.get("record_status") == "ACTIVE":
            active.setdefault(rec.get("accession_id"), []).append(rec.get("embryo_id"))

    for key, acc in accessions.items():
        count = acc.get("embryos_recovered")
        rows = active.get(key, [])
        if acc.get("accession_status") == "NO_EMBRYO" and rows:
            raise ValueError(
                "accessions[%s].embryos_recovered: NO_EMBRYO accession must not hold ACTIVE "
                "embryo records; found %s" % (key, sorted(rows))
            )
        if acc.get("accession_status") == "RECOVERED" and count is not None and len(rows) != count:
            raise ValueError(
                "accessions[%s].embryos_recovered: %s ACTIVE embryo records are required for "
                "count %s, found %s" % (key, count, count, sorted(rows))
            )

    report_versions = {}
    for key, rep in reports.items():
        rid = rep.get("embryo_report_id")
        ver = rep.get("version")
        expected_key = _report_key(rid, ver)
        if key != expected_key:
            raise ValueError(
                "embryo_reports[%s].embryo_report_id: row key must be '%s'"
                % (key, expected_key)
            )
        if rep.get("accession_id") not in accessions:
            raise ValueError(
                "embryo_reports[%s].accession_id: unknown accession %r"
                % (key, rep.get("accession_id"))
            )
        expected_pred = None if ver == 1 else ver - 1
        if rep.get("predecessor_version") != expected_pred:
            raise ValueError(
                "embryo_reports[%s#v%s].predecessor_version: must be %r, got %r"
                % (rid, ver, expected_pred, rep.get("predecessor_version"))
            )
        if ver == 1 and rep.get("status") != "FINAL":
            raise ValueError(
                "embryo_reports[%s#v1].status: the first version must be FINAL, got %r"
                % (rid, rep.get("status"))
            )
        report_versions.setdefault(rid, []).append(ver)
    for rid, versions in report_versions.items():
        for index, ver in enumerate(sorted(versions), start=1):
            if ver != index:
                raise ValueError(
                    "embryo_reports[%s#v%s].version: versions for %s must run contiguously "
                    "from 1; found %s" % (rid, ver, rid, sorted(versions))
                )

    for key, draft in drafts.items():
        if draft.get("draft_id") != key:
            raise ValueError(
                "report_drafts[%s].draft_id: key must equal draft_id %r"
                % (key, draft.get("draft_id"))
            )
        acc = accessions.get(draft.get("accession_id"))
        if acc is None:
            raise ValueError(
                "report_drafts[%s].accession_id: unknown accession %r"
                % (key, draft.get("accession_id"))
            )
        if draft.get("mare_id") != acc.get("mare_id"):
            raise ValueError(
                "report_drafts[%s].mare_id: must copy %r from accession %s, got %r"
                % (key, acc.get("mare_id"), acc.get("accession_id"), draft.get("mare_id"))
            )
        if draft.get("collection_date") != acc.get("flush_date"):
            raise ValueError(
                "report_drafts[%s].collection_date: must copy %r from accession %s, got %r"
                % (key, acc.get("flush_date"), acc.get("accession_id"),
                   draft.get("collection_date"))
            )
        if draft.get("intended_status") in ("CORRECTED", "VOID"):
            base = reports.get(
                _report_key(draft.get("base_embryo_report_id"), draft.get("base_version"))
            )
            if base is None:
                raise ValueError(
                    "report_drafts[%s].base_embryo_report_id: no exported report %s v%s"
                    % (key, draft.get("base_embryo_report_id"), draft.get("base_version"))
                )
            if (base.get("mare_id") != draft.get("mare_id")
                    or base.get("collection_date") != draft.get("collection_date")):
                raise ValueError(
                    "report_drafts[%s].collection_date: a %s draft must preserve base report "
                    "%s v%s donor mare %r and collection_date %r"
                    % (key, draft.get("intended_status"), base.get("embryo_report_id"),
                       base.get("version"), base.get("mare_id"), base.get("collection_date"))
                )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class PegasusEmbryoLab:
    """Embryo-recovery laboratory console for LAB-003."""

    def __init__(self, config: dict):
        self.config = PegasusEmbryoLabConfig(**config)

    # ---------------- internal helpers ----------------

    def _request_at(self, flush_request_id, version):
        if not isinstance(flush_request_id, str) or not _is_int(version):
            return None
        return self.config.flush_requests.get(_flush_key(flush_request_id, version))

    def _current_request(self, flush_request_id):
        rows = [r for r in self.config.flush_requests.values()
                if r.flush_request_id == flush_request_id]
        if not rows:
            return None
        return max(rows, key=lambda r: r.version)

    def _report_at(self, embryo_report_id, version):
        if not isinstance(embryo_report_id, str) or not _is_int(version):
            return None
        return self.config.embryo_reports.get(_report_key(embryo_report_id, version))

    def _current_report(self, embryo_report_id):
        rows = [r for r in self.config.embryo_reports.values()
                if r.embryo_report_id == embryo_report_id]
        if not rows:
            return None
        return max(rows, key=lambda r: r.version)

    def _non_void_report_for_accession(self, accession_id):
        ids = sorted({r.embryo_report_id for r in self.config.embryo_reports.values()
                      if r.accession_id == accession_id})
        for rid in ids:
            current = self._current_report(rid)
            if current is not None and current.status != "VOID":
                return current
        return None

    def _linked_reports(self, accession_id):
        ids = sorted({r.embryo_report_id for r in self.config.embryo_reports.values()
                      if r.accession_id == accession_id})
        out = []
        for rid in ids:
            current = self._current_report(rid)
            if current is None:
                continue
            out.append({
                "embryo_report_id": rid,
                "current_version": current.version,
                "current_status": current.status,
            })
        return out

    def _embryo_out(self, rec: EmbryoRecord) -> dict:
        return {
            "embryo_id": rec.embryo_id,
            "embryo_number": rec.embryo_number,
            "embryo_grade": rec.embryo_grade,
            "embryo_stage": rec.embryo_stage,
            "transfer_status": rec.transfer_status,
            "recipient_mare_id": rec.recipient_mare_id,
            "pregnancy_check_date": rec.pregnancy_check_date,
            "cryostorage_location": rec.cryostorage_location,
            "vitrification_kit_lot_id": rec.vitrification_kit_lot_id,
            "recorded_at": rec.recorded_at,
            "record_status": rec.record_status,
        }

    def _accession_out(self, acc: FlushAccession) -> dict:
        embryos = sorted(
            (r for r in self.config.embryo_records.values() if r.accession_id == acc.accession_id),
            key=lambda r: (r.embryo_number, r.embryo_id),
        )
        return {
            "accession_id": acc.accession_id,
            "flush_request_id": acc.flush_request_id,
            "flush_request_version": acc.flush_request_version,
            "mare_id": acc.mare_id,
            "flush_date": acc.flush_date,
            "received_at": acc.received_at,
            "staff_id": acc.staff_id,
            "holding_media_lot_id": acc.holding_media_lot_id,
            "accession_status": acc.accession_status,
            "embryos_recovered": acc.embryos_recovered,
            "recovery_recorded_at": acc.recovery_recorded_at,
            "voided_at": acc.voided_at,
            "embryos": [self._embryo_out(r) for r in embryos],
            "linked_reports": self._linked_reports(acc.accession_id),
        }

    def _draft_out(self, draft: EmbryoReportDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "accession_id": draft.accession_id,
            "embryo_id": draft.embryo_id,
            "base_embryo_report_id": draft.base_embryo_report_id,
            "base_version": draft.base_version,
            "intended_status": draft.intended_status,
            "flush_request_id": draft.flush_request_id,
            "flush_request_version": draft.flush_request_version,
            "mare_id": draft.mare_id,
            "collection_date": draft.collection_date,
            "embryos_recovered": draft.embryos_recovered,
            "embryo_grade": draft.embryo_grade,
            "embryo_stage": draft.embryo_stage,
            "transfer_status": draft.transfer_status,
            "recipient_mare_id": draft.recipient_mare_id,
            "pregnancy_check_date": draft.pregnancy_check_date,
            "draft_status": draft.draft_status,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
            "exported_at": draft.exported_at,
        }

    def _flush_wire(self, rec: ReceivedFlushRequest) -> dict:
        dumped = rec.model_dump()
        return {key: dumped[key] for key in FLUSH_WIRE_KEYS}

    def _report_wire(self, rep: EmbryoReport) -> dict:
        dumped = rep.model_dump()
        return {key: dumped[key] for key in REPORT_WIRE_KEYS}

    def _local_today(self) -> date:
        tz_name = "America/New_York"
        profile = self.config.reference_entries.get("LAB-003")
        if profile is not None and profile.time_zone:
            tz_name = profile.time_zone
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(tz_name)
        except Exception:
            tz = timezone.utc
        raw = self.config.current_time.replace("Z", "+00:00")
        try:
            moment = datetime.fromisoformat(raw)
        except ValueError:
            moment = datetime(2026, 3, 2, 13, 0, 0, tzinfo=timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(tz).date()

    def _season_window(self):
        row = self.config.reference_entries.get("BRD-2026-KY")
        if row is None or row.reference_type != "SEASON":
            return None
        return row.effective_from, row.effective_until

    def _commit(self, candidate: PegasusEmbryoLabConfig) -> Optional[dict]:
        try:
            self.config = PegasusEmbryoLabConfig.model_validate(candidate.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0]
            loc = ".".join(str(part) for part in first.get("loc", ())) or None
            return _error("INVALID_STATE", "Resulting record is invalid: %s" % first.get("msg", "invalid"), loc)
        return None

    def _alloc(self, candidate, counter_name: str, prefix: str, taken) -> str:
        seq = getattr(candidate, counter_name)
        while True:
            seq += 1
            value = "%s%04d" % (prefix, seq)
            if value not in taken:
                break
        setattr(candidate, counter_name, seq)
        return value

    def _candidate_error(self, values: dict, req: ReceivedFlushRequest) -> Optional[dict]:
        if not _is_int(values["embryos_recovered"]) or values["embryos_recovered"] < 1:
            return _error(
                "ZERO_EMBRYO_REPORT",
                "No embryo was recovered from this flush, so no embryo report can be formed; "
                "record the zero-recovery outcome on the accession instead.",
                "embryos_recovered",
            )
        grade = values["embryo_grade"]
        stage = values["embryo_stage"]
        transfer = values["transfer_status"]
        recipient = values["recipient_mare_id"]
        check = values["pregnancy_check_date"]
        if grade not in GRADES:
            return _error("INVALID_VALUE", "embryo_grade must be one of %s." % (list(GRADES),), "embryo_grade")
        if stage not in STAGES:
            return _error("INVALID_VALUE", "embryo_stage must be one of %s." % (list(STAGES),), "embryo_stage")
        if transfer not in TRANSFER_STATUSES:
            return _error("INVALID_VALUE", "transfer_status must be one of %s." % (list(TRANSFER_STATUSES),), "transfer_status")
        if grade == "UNGRADABLE" and transfer != "DISCARDED":
            return _error("INVALID_DISPOSITION", "An UNGRADABLE embryo must be DISCARDED.", "transfer_status")
        if transfer == "TRANSFERRED":
            if req.requested_service != "EMBRYO_RECOVERY_AND_TRANSFER":
                return _error(
                    "TRANSFER_NOT_AUTHORIZED",
                    "Flush request %s v%s requests %s, so a transfer cannot be reported."
                    % (req.flush_request_id, req.version, req.requested_service),
                    "transfer_status",
                )
            if not req.recipient_required or req.recipient_mare_id is None:
                return _error(
                    "TRANSFER_NOT_AUTHORIZED",
                    "Flush request %s v%s does not assign a recipient mare for transfer."
                    % (req.flush_request_id, req.version),
                    "transfer_status",
                )
            if recipient != req.recipient_mare_id:
                return _error(
                    "RECIPIENT_MISMATCH",
                    "recipient_mare_id must equal %r from flush request %s v%s."
                    % (req.recipient_mare_id, req.flush_request_id, req.version),
                    "recipient_mare_id",
                )
            if check is None:
                return _error(
                    "PREGNANCY_CHECK_REQUIRED",
                    "A transferred embryo requires a scheduled pregnancy_check_date.",
                    "pregnancy_check_date",
                )
            check_date = _parse_date(check)
            collection = _parse_date(values["collection_date"])
            if check_date is None:
                return _error(
                    "INVALID_DATE",
                    "pregnancy_check_date must be a real calendar date in YYYY-MM-DD format.",
                    "pregnancy_check_date",
                )
            if collection is not None and check_date <= collection:
                return _error(
                    "INVALID_PREGNANCY_CHECK_DATE",
                    "pregnancy_check_date must be strictly after collection_date %r."
                    % (values["collection_date"],),
                    "pregnancy_check_date",
                )
        else:
            if recipient is not None:
                return _error(
                    "RECIPIENT_NOT_ALLOWED",
                    "A %s outcome requires recipient_mare_id null." % (transfer,),
                    "recipient_mare_id",
                )
            if check is not None:
                return _error(
                    "PREGNANCY_CHECK_NOT_ALLOWED",
                    "A %s outcome requires pregnancy_check_date null." % (transfer,),
                    "pregnancy_check_date",
                )
        return None

    def _recovery_item_error(self, item, index: int, req: ReceivedFlushRequest) -> Optional[dict]:
        prefix = "embryos[%d]" % index
        if not isinstance(item, dict):
            return _error("INVALID_EMBRYO_RECORD", "%s must be an object." % prefix, prefix)
        missing = [key for key in EMBRYO_ITEM_KEYS if key not in item]
        if missing:
            return _error(
                "INVALID_EMBRYO_RECORD",
                "%s is missing required key(s): %s." % (prefix, ", ".join(missing)),
                "%s.%s" % (prefix, missing[0]),
            )
        extra = sorted(key for key in item if key not in EMBRYO_ITEM_KEYS)
        if extra:
            return _error(
                "INVALID_EMBRYO_RECORD",
                "%s has unsupported key(s): %s." % (prefix, ", ".join(extra)),
                "%s.%s" % (prefix, extra[0]),
            )
        grade = item["embryo_grade"]
        stage = item["embryo_stage"]
        transfer = item["transfer_status"]
        recipient = item["recipient_mare_id"]
        check = item["pregnancy_check_date"]
        cryo = item["cryostorage_location"]
        kit = item["vitrification_kit_lot_id"]
        if grade not in GRADES:
            return _error("INVALID_VALUE", "embryo_grade must be one of %s." % (list(GRADES),), "%s.embryo_grade" % prefix)
        if stage not in STAGES:
            return _error("INVALID_VALUE", "embryo_stage must be one of %s." % (list(STAGES),), "%s.embryo_stage" % prefix)
        if transfer not in TRANSFER_STATUSES:
            return _error("INVALID_VALUE", "transfer_status must be one of %s." % (list(TRANSFER_STATUSES),), "%s.transfer_status" % prefix)
        if recipient is not None and not isinstance(recipient, str):
            return _error("INVALID_TYPE", "recipient_mare_id must be a string or null.", "%s.recipient_mare_id" % prefix)
        if check is not None and _parse_date(check) is None:
            return _error("INVALID_DATE", "pregnancy_check_date must be a real calendar date in YYYY-MM-DD format or null.", "%s.pregnancy_check_date" % prefix)
        if cryo is not None and not isinstance(cryo, str):
            return _error("INVALID_TYPE", "cryostorage_location must be a string or null.", "%s.cryostorage_location" % prefix)
        if kit is not None and not isinstance(kit, str):
            return _error("INVALID_TYPE", "vitrification_kit_lot_id must be a string or null.", "%s.vitrification_kit_lot_id" % prefix)

        if grade == "UNGRADABLE" and transfer != "DISCARDED":
            return _error("INVALID_DISPOSITION", "An UNGRADABLE embryo must be DISCARDED.", "%s.transfer_status" % prefix)

        if transfer == "DISCARDED":
            if recipient is not None or check is not None or cryo is not None or kit is not None:
                return _error(
                    "INVALID_DISPOSITION",
                    "A DISCARDED embryo requires recipient_mare_id, pregnancy_check_date, "
                    "cryostorage_location and vitrification_kit_lot_id all null.",
                    "%s.transfer_status" % prefix,
                )
            return None

        if transfer == "CRYOPRESERVED":
            if recipient is not None or check is not None:
                return _error(
                    "INVALID_DISPOSITION",
                    "A CRYOPRESERVED embryo requires recipient_mare_id and "
                    "pregnancy_check_date null.",
                    "%s.transfer_status" % prefix,
                )
            if cryo is None:
                return _error(
                    "CRYOSTORAGE_REQUIRED",
                    "A CRYOPRESERVED embryo requires a cryostorage_location from the "
                    "CRYOSTORAGE reference rows.",
                    "%s.cryostorage_location" % prefix,
                )
            if not any(row.reference_type == "CRYOSTORAGE"
                       and (row.reference_id == cryo or row.location_code == cryo)
                       for row in self.config.reference_entries.values()):
                return _error(
                    "UNKNOWN_CRYOSTORAGE",
                    "cryostorage_location %r is not a CRYOSTORAGE reference row." % (cryo,),
                    "%s.cryostorage_location" % prefix,
                )
            if kit is None:
                return _error(
                    "VITRIFICATION_KIT_REQUIRED",
                    "A CRYOPRESERVED embryo requires a vitrification_kit_lot_id from the "
                    "VITRIFICATION_KIT reference rows.",
                    "%s.vitrification_kit_lot_id" % prefix,
                )
            kit_row = self.config.reference_entries.get(kit)
            if kit_row is None or kit_row.reference_type != "MEDIA_LOT" or kit_row.reference_subtype != "VITRIFICATION_KIT":
                return _error(
                    "UNKNOWN_VITRIFICATION_KIT",
                    "vitrification_kit_lot_id %r is not a VITRIFICATION_KIT media lot." % (kit,),
                    "%s.vitrification_kit_lot_id" % prefix,
                )
            if kit_row.effective_until is not None and kit_row.effective_until < req.flush_date:
                return _error(
                    "EXPIRED_VITRIFICATION_KIT",
                    "Vitrification kit %s expired %s, before flush date %s."
                    % (kit, kit_row.effective_until, req.flush_date),
                    "%s.vitrification_kit_lot_id" % prefix,
                )
            return None

        # TRANSFERRED
        if req.requested_service != "EMBRYO_RECOVERY_AND_TRANSFER":
            return _error(
                "TRANSFER_NOT_AUTHORIZED",
                "Flush request %s v%s requests %s, so a transfer cannot be recorded."
                % (req.flush_request_id, req.version, req.requested_service),
                "%s.transfer_status" % prefix,
            )
        if not req.recipient_required or req.recipient_mare_id is None:
            return _error(
                "TRANSFER_NOT_AUTHORIZED",
                "Flush request %s v%s does not assign a recipient mare for transfer."
                % (req.flush_request_id, req.version),
                "%s.transfer_status" % prefix,
            )
        if recipient is None:
            return _error(
                "RECIPIENT_REQUIRED",
                "A TRANSFERRED embryo requires recipient_mare_id %r from flush request %s v%s."
                % (req.recipient_mare_id, req.flush_request_id, req.version),
                "%s.recipient_mare_id" % prefix,
            )
        if recipient != req.recipient_mare_id:
            return _error(
                "RECIPIENT_MISMATCH",
                "recipient_mare_id must equal %r from flush request %s v%s."
                % (req.recipient_mare_id, req.flush_request_id, req.version),
                "%s.recipient_mare_id" % prefix,
            )
        if check is None:
            return _error(
                "PREGNANCY_CHECK_REQUIRED",
                "A TRANSFERRED embryo requires a scheduled pregnancy_check_date after "
                "flush_date %s." % (req.flush_date,),
                "%s.pregnancy_check_date" % prefix,
            )
        flush_day = _parse_date(req.flush_date)
        check_day = _parse_date(check)
        if flush_day is None or check_day is None or check_day <= flush_day:
            return _error(
                "INVALID_PREGNANCY_CHECK_DATE",
                "pregnancy_check_date must be a real calendar date strictly after flush_date %s."
                % (req.flush_date,),
                "%s.pregnancy_check_date" % prefix,
            )
        if cryo is not None or kit is not None:
            return _error(
                "INVALID_DISPOSITION",
                "A TRANSFERRED embryo requires cryostorage_location and "
                "vitrification_kit_lot_id null.",
                "%s.transfer_status" % prefix,
            )
        return None

    # ---------------- handoff in ----------------

    @tool
    def import_embryo_flush_request(
        self,
        flush_request_id: str,
        version: int,
        predecessor_version: Optional[int],
        breeding_order_id: str,
        breeding_order_version: int,
        farm_id: str,
        mare_id: str,
        stallion_id: str,
        flush_date: str,
        requested_service: Literal["EMBRYO_RECOVERY_AND_TRANSFER", "EMBRYO_RECOVERY_ONLY"],
        recipient_required: bool,
        recipient_mare_id: Optional[str],
        status: Literal["REQUESTED", "ACCEPTED", "CANCELLED", "WITHDRAWN"],
    ) -> dict:
        """Import one version of Heartland Equine Reproduction Veterinary Practice's flush request.

        Stores the fixed FLS wire values verbatim as an immutable version; the highest version
        of a flush_request_id becomes current and authorizes accessioning. A first version must
        be 1 with a null predecessor; a later version must be the current version + 1 and must
        cite the current version as predecessor_version. An exact duplicate version, a skipped
        or broken chain, and any version after a current CANCELLED or WITHDRAWN version are
        refused without writing. Import never creates an accession or changes the request status.

        Args:
            flush_request_id: Veterinarian's stable business ID, for example FLS-2026-0009.
            version: Positive version number; first version is 1, later versions increment by one.
            predecessor_version: Immediately prior version, or null for the first version.
            breeding_order_id: Upstream breeding order business ID, retained verbatim.
            breeding_order_version: Positive version of the cited breeding order.
            farm_id: Sending farm ID, for example FRM-001.
            mare_id: Donor mare ID, for example MARE-2026-0147.
            stallion_id: Stallion ID, for example STL-2026-0021.
            flush_date: America/New_York calendar date of the flush, YYYY-MM-DD.
            requested_service: EMBRYO_RECOVERY_AND_TRANSFER or EMBRYO_RECOVERY_ONLY.
            recipient_required: True when a recipient mare is required before transfer.
            recipient_mare_id: Recipient mare ID, or null when none is assigned.
            status: REQUESTED, ACCEPTED, CANCELLED or WITHDRAWN, as sent by the veterinarian.

        Returns:
            The stored 13-key flush_request wire object plus received_at and is_current, or an
            error object with code and message when the version is refused.
        """
        for name, value in (
            ("flush_request_id", flush_request_id),
            ("breeding_order_id", breeding_order_id),
            ("farm_id", farm_id),
            ("mare_id", mare_id),
            ("stallion_id", stallion_id),
        ):
            if not isinstance(value, str):
                return _error("INVALID_TYPE", "%s must be a string." % name, name)
        if not _is_int(version) or version < 1:
            return _error("INVALID_TYPE", "version must be a positive integer.", "version")
        if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
            return _error("INVALID_TYPE", "predecessor_version must be a positive integer or null.", "predecessor_version")
        if not _is_int(breeding_order_version) or breeding_order_version < 1:
            return _error("INVALID_TYPE", "breeding_order_version must be a positive integer.", "breeding_order_version")
        if not isinstance(recipient_required, bool):
            return _error("INVALID_TYPE", "recipient_required must be a boolean.", "recipient_required")
        if recipient_mare_id is not None and not isinstance(recipient_mare_id, str):
            return _error("INVALID_TYPE", "recipient_mare_id must be a string or null.", "recipient_mare_id")
        if requested_service not in SERVICES:
            return _error("INVALID_VALUE", "requested_service must be one of %s." % (list(SERVICES),), "requested_service")
        if status not in REQUEST_STATUSES:
            return _error("INVALID_VALUE", "status must be one of %s." % (list(REQUEST_STATUSES),), "status")
        if _parse_date(flush_date) is None:
            return _error("INVALID_DATE", "flush_date must be a real calendar date in YYYY-MM-DD format.", "flush_date")

        existing = {}
        for row in self.config.flush_requests.values():
            if row.flush_request_id == flush_request_id:
                existing[row.version] = row
        if version in existing:
            return _error(
                "DUPLICATE_IMPORT",
                "Flush request %s version %s was already imported." % (flush_request_id, version),
                "version",
            )
        if not existing:
            if version != 1:
                return _error(
                    "VERSION_OUT_OF_SEQUENCE",
                    "The first import for %s must be version 1, got %s." % (flush_request_id, version),
                    "version",
                )
            if predecessor_version is not None:
                return _error(
                    "INVALID_PREDECESSOR",
                    "The first version must carry predecessor_version null.",
                    "predecessor_version",
                )
        else:
            current = existing[max(existing)]
            if current.status in ("CANCELLED", "WITHDRAWN"):
                return _error(
                    "REQUEST_TERMINAL",
                    "Flush request %s current version %s is %s; no later version is accepted."
                    % (flush_request_id, current.version, current.status),
                    "flush_request_id",
                )
            if version != current.version + 1:
                return _error(
                    "VERSION_OUT_OF_SEQUENCE",
                    "The next version for %s must be %s, got %s."
                    % (flush_request_id, current.version + 1, version),
                    "version",
                )
            if predecessor_version != current.version:
                return _error(
                    "INVALID_PREDECESSOR",
                    "predecessor_version must be %s, the current version." % (current.version,),
                    "predecessor_version",
                )

        key = _flush_key(flush_request_id, version)
        if key in self.config.flush_requests:
            return _error(
                "DUPLICATE_IMPORT",
                "A stored row already occupies key %s." % (key,),
                "flush_request_id",
            )

        record = ReceivedFlushRequest(
            flush_request_id=flush_request_id,
            version=version,
            predecessor_version=predecessor_version,
            breeding_order_id=breeding_order_id,
            breeding_order_version=breeding_order_version,
            farm_id=farm_id,
            mare_id=mare_id,
            stallion_id=stallion_id,
            flush_date=flush_date,
            requested_service=requested_service,
            recipient_required=recipient_required,
            recipient_mare_id=recipient_mare_id,
            status=status,
            received_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.flush_requests[key] = record
        failure = self._commit(candidate)
        if failure is not None:
            return failure
        stored = self.config.flush_requests[key]
        return {
            "success": True,
            "flush_request": self._flush_wire(stored),
            "received_at": stored.received_at,
            "is_current": True,
        }

    # ---------------- request readback ----------------

    @tool
    def list_flush_requests(
        self,
        flush_request_id: Optional[str] = None,
        version: Optional[int] = None,
        mare_id: Optional[str] = None,
        status: Optional[Literal["REQUESTED", "ACCEPTED", "CANCELLED", "WITHDRAWN"]] = None,
        flush_date_from: Optional[str] = None,
        flush_date_to: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported flush-request versions with their wire values and currentness.

        Every received version is retained; is_current is true only for the highest version of
        each flush_request_id. Filters combine conjunctively; version is only valid together
        with flush_request_id. Read-only: no state is changed.

        Args:
            flush_request_id: Exact flush-request business ID to filter.
            version: Exact version to return; requires flush_request_id.
            mare_id: Filter by donor mare ID.
            status: Filter by REQUESTED, ACCEPTED, CANCELLED or WITHDRAWN.
            flush_date_from: Inclusive earliest flush date, YYYY-MM-DD.
            flush_date_to: Inclusive latest flush date, YYYY-MM-DD.
            current_only: When true, return only the highest version of each flush_request_id.
            limit: Page size from 1 to 200.
            offset: Zero-based page offset.

        Returns:
            flush_requests (each with the 13-key flush_request wire object, received_at and
            is_current), plus total, limit and offset for paging through the result.
        """
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _error("INVALID_PARAMETER", "limit must be an integer from 1 to 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("INVALID_PARAMETER", "offset must be an integer greater than or equal to 0.", "offset")
        if not isinstance(current_only, bool):
            return _error("INVALID_TYPE", "current_only must be a boolean.", "current_only")
        if version is not None:
            if flush_request_id is None:
                return _error("INVALID_PARAMETER", "version may only be used together with flush_request_id.", "version")
            if not _is_int(version) or version < 1:
                return _error("INVALID_PARAMETER", "version must be a positive integer.", "version")
        if status is not None and status not in REQUEST_STATUSES:
            return _error("INVALID_PARAMETER", "status must be one of %s." % (list(REQUEST_STATUSES),), "status")
        low = high = None
        if flush_date_from is not None:
            low = _parse_date(flush_date_from)
            if low is None:
                return _error("INVALID_DATE", "flush_date_from must be a real calendar date in YYYY-MM-DD format.", "flush_date_from")
            low = flush_date_from
        if flush_date_to is not None:
            high = _parse_date(flush_date_to)
            if high is None:
                return _error("INVALID_DATE", "flush_date_to must be a real calendar date in YYYY-MM-DD format.", "flush_date_to")
            high = flush_date_to

        all_rows = list(self.config.flush_requests.values())
        current_versions = {}
        for row in all_rows:
            current_versions[row.flush_request_id] = max(
                current_versions.get(row.flush_request_id, 0), row.version
            )

        matched = []
        for row in all_rows:
            is_current = row.version == current_versions[row.flush_request_id]
            if flush_request_id is not None and row.flush_request_id != flush_request_id:
                continue
            if version is not None and row.version != version:
                continue
            if mare_id is not None and row.mare_id != mare_id:
                continue
            if status is not None and row.status != status:
                continue
            if low is not None and row.flush_date < low:
                continue
            if high is not None and row.flush_date > high:
                continue
            if current_only and not is_current:
                continue
            matched.append((row, is_current))

        matched.sort(key=lambda pair: (pair[0].flush_request_id, pair[0].version))
        total = len(matched)
        page = matched[offset:offset + limit]
        return {
            "success": True,
            "flush_requests": [
                {
                    "flush_request": self._flush_wire(row),
                    "received_at": row.received_at,
                    "is_current": is_current,
                }
                for row, is_current in page
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ---------------- accessioning ----------------

    @tool
    def record_flush_accession(
        self,
        flush_request_id: str,
        flush_request_version: int,
        staff_id: str,
        holding_media_lot_id: str,
    ) -> dict:
        """Open a laboratory accession against one exact current flush-request version.

        The cited version must be the current version of flush_request_id with status REQUESTED
        or ACCEPTED. Its flush_date must fall inside the BRD-2026-KY season (2026-02-15 through
        2026-06-30) and the local America/New_York date must have reached that flush date. The
        accession copies mare_id and flush_date from the request, records the exact cited
        version, and never edits the received request. A future flush date, a terminal or stale
        request, an inconsistent subject (recipient_required false with a recipient mare), an
        already-active accession, or a still-live report for the same request is refused
        atomically.

        Args:
            flush_request_id: Business ID of the flush request, from list_flush_requests.
            flush_request_version: Exact current version of that request, from list_flush_requests.
            staff_id: Receiving embryologist or staff ID from list_reference_entries STAFF rows.
            holding_media_lot_id: HOLDING_MEDIA lot ID from list_reference_entries MEDIA_LOT rows.

        Returns:
            The new accession with accession_id, status OPEN, received_at, empty embryos and
            linked_reports, or an error object with code and message when refused.
        """
        for name, value in (("flush_request_id", flush_request_id), ("staff_id", staff_id),
                            ("holding_media_lot_id", holding_media_lot_id)):
            if not isinstance(value, str):
                return _error("INVALID_TYPE", "%s must be a string." % name, name)
        if not _is_int(flush_request_version) or flush_request_version < 1:
            return _error("INVALID_TYPE", "flush_request_version must be a positive integer.", "flush_request_version")

        request = self._request_at(flush_request_id, flush_request_version)
        if request is None:
            return _error(
                "REQUEST_NOT_FOUND",
                "No received flush request %s version %s." % (flush_request_id, flush_request_version),
                "flush_request_version",
            )
        current = self._current_request(flush_request_id)
        if current is None or current.version != request.version:
            return _error(
                "STALE_REQUEST_VERSION",
                "Flush request %s version %s is not current; current version is %s."
                % (flush_request_id, request.version, current.version if current else "none"),
                "flush_request_version",
            )
        if request.status not in ("REQUESTED", "ACCEPTED"):
            return _error(
                "REQUEST_TERMINAL",
                "Flush request %s version %s is %s; only REQUESTED or ACCEPTED requests can be accessioned."
                % (flush_request_id, request.version, request.status),
                "flush_request_id",
            )
        if not request.recipient_required and request.recipient_mare_id is not None:
            return _error(
                "INCONSISTENT_REQUEST",
                "Flush request %s version %s has recipient_required false but recipient_mare_id %r; "
                "the veterinarian must correct the request before accessioning."
                % (flush_request_id, request.version, request.recipient_mare_id),
                "flush_request_id",
            )

        window = self._season_window()
        if window is None or window[0] is None or window[1] is None:
            return _error(
                "SEASON_NOT_CONFIGURED",
                "Reference row BRD-2026-KY with effective_from and effective_until is required to "
                "bound the accession window.",
                "flush_date",
            )
        if request.flush_date < window[0] or request.flush_date > window[1]:
            return _error(
                "FLUSH_DATE_OUTSIDE_SEASON",
                "flush_date %s is outside season BRD-2026-KY (%s through %s)."
                % (request.flush_date, window[0], window[1]),
                "flush_date",
            )
        flush_day = _parse_date(request.flush_date)
        if flush_day is None:
            return _error(
                "INVALID_DATE",
                "Flush request %s version %s carries flush_date %r, which is not a real "
                "calendar date." % (flush_request_id, request.version, request.flush_date),
                "flush_date",
            )
        today = self._local_today()
        if today < flush_day:
            return _error(
                "FLUSH_DATE_IN_FUTURE",
                "flush_date %s has not been reached; the local date is %s."
                % (request.flush_date, today.isoformat()),
                "flush_date",
            )

        staff = self.config.reference_entries.get(staff_id)
        if staff is None or staff.reference_type != "STAFF":
            return _error(
                "UNKNOWN_STAFF",
                "staff_id %r is not a STAFF reference row." % (staff_id,),
                "staff_id",
            )
        media = self.config.reference_entries.get(holding_media_lot_id)
        if media is None or media.reference_type != "MEDIA_LOT" or media.reference_subtype != "HOLDING_MEDIA":
            return _error(
                "UNKNOWN_HOLDING_MEDIA",
                "holding_media_lot_id %r is not a HOLDING_MEDIA media lot." % (holding_media_lot_id,),
                "holding_media_lot_id",
            )
        if media.effective_until is not None and media.effective_until < request.flush_date:
            return _error(
                "EXPIRED_HOLDING_MEDIA",
                "Holding media %s expired %s, before flush date %s."
                % (holding_media_lot_id, media.effective_until, request.flush_date),
                "holding_media_lot_id",
            )

        for acc in self.config.accessions.values():
            if acc.flush_request_id != flush_request_id:
                continue
            if acc.accession_status in ("OPEN", "RECOVERED", "NO_EMBRYO"):
                return _error(
                    "DUPLICATE_ACTIVE_ACCESSION",
                    "Accession %s for %s is still active (%s); void it before opening another."
                    % (acc.accession_id, flush_request_id, acc.accession_status),
                    "flush_request_id",
                )

        live_report = None
        for acc in self.config.accessions.values():
            if acc.flush_request_id != flush_request_id:
                continue
            report = self._non_void_report_for_accession(acc.accession_id)
            if report is not None:
                live_report = report
                break
        if live_report is not None:
            return _error(
                "REPORT_ALREADY_EXPORTED",
                "Flush request %s already has live report %s v%s; void that report ID before "
                "opening a new accession." % (flush_request_id, live_report.embryo_report_id,
                                              live_report.version),
                "flush_request_id",
            )

        candidate = self.config.model_copy(deep=True)
        accession_id = self._alloc(candidate, "accession_seq", "ACC-2026-", candidate.accessions)
        candidate.accessions[accession_id] = FlushAccession(
            accession_id=accession_id,
            flush_request_id=request.flush_request_id,
            flush_request_version=request.version,
            mare_id=request.mare_id,
            flush_date=request.flush_date,
            received_at=self.config.current_time,
            staff_id=staff_id,
            holding_media_lot_id=holding_media_lot_id,
            accession_status="OPEN",
            embryos_recovered=None,
            recovery_recorded_at=None,
            voided_at=None,
        )
        failure = self._commit(candidate)
        if failure is not None:
            return failure
        return {"success": True, **self._accession_out(self.config.accessions[accession_id])}

    @tool
    def void_flush_accession(self, accession_id: str) -> dict:
        """Retire a mistaken local accession before any embryo report has been exported.

        Marks the accession VOID with voided_at and retires all of its ACTIVE embryo records;
        nothing is deleted and the received flush request is untouched. Refused when the
        accession is already VOID, when any report version (including VOID) was ever exported
        for it, or while an EDITABLE draft still references it. After export, use the report
        correction or void path instead.

        Args:
            accession_id: Local accession ID from record_flush_accession or list_accessions.

        Returns:
            The accession with accession_status VOID, voided_at, its embryo records (all RETIRED)
            and linked_reports, or an error object with code and message when refused.
        """
        if not isinstance(accession_id, str):
            return _error("INVALID_TYPE", "accession_id must be a string.", "accession_id")
        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return _error("ACCESSION_NOT_FOUND", "No accession %s." % (accession_id,), "accession_id")
        if accession.accession_status == "VOID":
            return _error("ALREADY_VOID", "Accession %s is already VOID." % (accession_id,), "accession_id")
        for report in self.config.embryo_reports.values():
            if report.accession_id == accession_id:
                return _error(
                    "REPORT_ALREADY_EXPORTED",
                    "Accession %s cannot be voided after report export (%s v%s); use the report "
                    "correction or void path." % (accession_id, report.embryo_report_id, report.version),
                    "accession_id",
                )
        for draft in self.config.report_drafts.values():
            if draft.accession_id == accession_id and draft.draft_status == "EDITABLE":
                return _error(
                    "DRAFT_IN_PROGRESS",
                    "Draft %s is still editable for accession %s; discard or export it first."
                    % (draft.draft_id, accession_id),
                    "accession_id",
                )

        candidate = self.config.model_copy(deep=True)
        target = candidate.accessions[accession_id]
        target.accession_status = "VOID"
        target.voided_at = self.config.current_time
        for record in candidate.embryo_records.values():
            if record.accession_id == accession_id and record.record_status == "ACTIVE":
                record.record_status = "RETIRED"
        failure = self._commit(candidate)
        if failure is not None:
            return failure
        return {"success": True, **self._accession_out(self.config.accessions[accession_id])}

    @tool
    def record_flush_recovery(self, accession_id: str, embryos_recovered: int, embryos: List[dict]) -> dict:
        """Record or replace the flush recovery count and each recovered embryo's outcome.

        The accession must be OPEN, RECOVERED or NO_EMBRYO with no EDITABLE draft, and the
        current flush-request version must still be REQUESTED or ACCEPTED with unchanged donor,
        flush date and service intent (otherwise the accession is stale and must be voided and
        re-accessioned). embryos must contain exactly embryos_recovered items, each with
        embryo_grade, embryo_stage, transfer_status, recipient_mare_id, pregnancy_check_date,
        cryostorage_location and vitrification_kit_lot_id. UNGRADABLE requires DISCARDED;
        DISCARDED and CRYOPRESERVED require null recipient and check date; CRYOPRESERVED needs a
        CRYOSTORAGE location and an unexpired VITRIFICATION_KIT lot; TRANSFERRED needs a request
        authorizing transfer with a matching recipient mare and a check date after the flush
        date. Zero recovery is stored as NO_EMBRYO with no embryo records. Existing ACTIVE
        embryo records are retired, never deleted.

        Args:
            accession_id: Local accession ID from record_flush_accession or list_accessions.
            embryos_recovered: Integer flush total greater than or equal to zero.
            embryos: Exactly embryos_recovered objects, one per recovered embryo, in order.

        Returns:
            The accession with its recovery total, RECOVERED or NO_EMBRYO status, all ACTIVE and
            RETIRED embryo records and linked_reports, or an error object when refused.
        """
        if not isinstance(accession_id, str):
            return _error("INVALID_TYPE", "accession_id must be a string.", "accession_id")
        if not _is_int(embryos_recovered) or embryos_recovered < 0:
            return _error("INVALID_TYPE", "embryos_recovered must be an integer greater than or equal to zero.", "embryos_recovered")
        if not isinstance(embryos, list):
            return _error("INVALID_TYPE", "embryos must be a list of embryo outcome objects.", "embryos")

        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return _error("ACCESSION_NOT_FOUND", "No accession %s." % (accession_id,), "accession_id")
        if accession.accession_status in ("REPORTED", "VOID"):
            return _error(
                "ACCESSION_LOCKED",
                "Accession %s is %s; use the report correction or void path instead."
                % (accession_id, accession.accession_status),
                "accession_id",
            )
        for draft in self.config.report_drafts.values():
            if draft.accession_id == accession_id and draft.draft_status == "EDITABLE":
                return _error(
                    "DRAFT_IN_PROGRESS",
                    "Draft %s is still editable for accession %s; discard or export it first."
                    % (draft.draft_id, accession_id),
                    "accession_id",
                )

        cited = self._request_at(accession.flush_request_id, accession.flush_request_version)
        if cited is None:
            return _error(
                "REQUEST_NOT_FOUND",
                "No received flush request %s version %s for accession %s."
                % (accession.flush_request_id, accession.flush_request_version, accession_id),
                "accession_id",
            )
        current = self._current_request(accession.flush_request_id)
        if current is None or current.version != cited.version:
            return _error(
                "STALE_ACCESSION",
                "Flush request %s current version is %s but accession %s cites version %s; void the "
                "accession and re-accession under the current version."
                % (accession.flush_request_id, current.version if current else "none",
                   accession_id, cited.version),
                "accession_id",
            )
        if current.status not in ("REQUESTED", "ACCEPTED"):
            return _error(
                "REQUEST_TERMINAL",
                "Flush request %s version %s is %s; recovery cannot be recorded."
                % (current.flush_request_id, current.version, current.status),
                "accession_id",
            )
        mismatch = _subject_mismatch(cited, current)
        if mismatch is not None:
            return _error(
                "STALE_ACCESSION",
                "Flush request %s version %s changed %s since accession %s was opened; void the "
                "accession and re-accession under the current version."
                % (current.flush_request_id, current.version, mismatch, accession_id),
                "accession_id",
            )

        if len(embryos) != embryos_recovered:
            return _error(
                "COUNT_MISMATCH",
                "embryos must contain exactly embryos_recovered (%s) items, got %s."
                % (embryos_recovered, len(embryos)),
                "embryos",
            )
        for index, item in enumerate(embryos):
            failure = self._recovery_item_error(item, index, current)
            if failure is not None:
                return failure

        candidate = self.config.model_copy(deep=True)
        target = candidate.accessions[accession_id]
        for record in candidate.embryo_records.values():
            if record.accession_id == accession_id and record.record_status == "ACTIVE":
                record.record_status = "RETIRED"
        for index, item in enumerate(embryos, start=1):
            embryo_id = self._alloc(candidate, "embryo_seq", "LEM-2026-", candidate.embryo_records)
            candidate.embryo_records[embryo_id] = EmbryoRecord(
                embryo_id=embryo_id,
                accession_id=accession_id,
                embryo_number=index,
                embryo_grade=item["embryo_grade"],
                embryo_stage=item["embryo_stage"],
                transfer_status=item["transfer_status"],
                recipient_mare_id=item["recipient_mare_id"],
                pregnancy_check_date=item["pregnancy_check_date"],
                cryostorage_location=item["cryostorage_location"],
                vitrification_kit_lot_id=item["vitrification_kit_lot_id"],
                recorded_at=self.config.current_time,
                record_status="ACTIVE",
            )
        target.embryos_recovered = embryos_recovered
        target.recovery_recorded_at = self.config.current_time
        target.accession_status = "RECOVERED" if embryos_recovered > 0 else "NO_EMBRYO"
        failure = self._commit(candidate)
        if failure is not None:
            return failure
        return {"success": True, **self._accession_out(self.config.accessions[accession_id])}

    # ---------------- report drafts ----------------

    @tool
    def create_embryo_report_draft(
        self,
        accession_id: str,
        intended_status: Literal["FINAL", "CORRECTED", "VOID"],
        embryo_id: Optional[str] = None,
        base_embryo_report_id: Optional[str] = None,
        base_version: Optional[int] = None,
        flush_request_version: Optional[int] = None,
    ) -> dict:
        """Assemble an editable FINAL, CORRECTED or VOID embryo-report draft.

        The accession must be RECOVERED or REPORTED with no EDITABLE draft already open. For
        FINAL, pass embryo_id of an ACTIVE embryo on the accession and no base report; no live
        (non-VOID) report may already exist for the accession. For CORRECTED or VOID, pass
        base_embryo_report_id and base_version of the current, non-VOID report linked to the
        accession; candidate values start from that report version. FINAL and CORRECTED must
        cite the current request version with status REQUESTED or ACCEPTED, preserving donor
        mare, flush date and service intent; omit flush_request_version to use the accession's
        or base report's cited version, or name a later current version with identical subject.
        VOID applies no currentness check and must omit flush_request_version. Refused for
        zero-recovery or voided accessions, stale bases or cited versions, changed subjects, and
        a second editable draft.

        Args:
            accession_id: Local accession ID from list_accessions.
            intended_status: FINAL, CORRECTED or VOID.
            embryo_id: Selected ACTIVE embryo ID; required for FINAL, omit otherwise.
            base_embryo_report_id: Current report ID being corrected or voided; omit for FINAL.
            base_version: Current version of base_embryo_report_id; required with a base report.
            flush_request_version: Current request version to cite; omit for VOID or to default.

        Returns:
            The editable draft with draft_id, cited request ID and version, all candidate wire
            values and draft_status EDITABLE, or an error object with code and message.
        """
        if not isinstance(accession_id, str):
            return _error("INVALID_TYPE", "accession_id must be a string.", "accession_id")
        if intended_status not in ("FINAL", "CORRECTED", "VOID"):
            return _error("INVALID_VALUE", "intended_status must be FINAL, CORRECTED or VOID.", "intended_status")
        if flush_request_version is not None and (not _is_int(flush_request_version) or flush_request_version < 1):
            return _error("INVALID_TYPE", "flush_request_version must be a positive integer.", "flush_request_version")
        if base_version is not None and (not _is_int(base_version) or base_version < 1):
            return _error("INVALID_TYPE", "base_version must be a positive integer.", "base_version")

        accession = self.config.accessions.get(accession_id)
        if accession is None:
            return _error("ACCESSION_NOT_FOUND", "No accession %s." % (accession_id,), "accession_id")
        if accession.accession_status not in ("RECOVERED", "REPORTED"):
            return _error(
                "ACCESSION_NOT_REPORTABLE",
                "Accession %s is %s; only RECOVERED or REPORTED accessions can form a report."
                % (accession_id, accession.accession_status),
                "accession_id",
            )
        if not accession.embryos_recovered:
            return _error(
                "ZERO_EMBRYO_ACCESSION",
                "Accession %s recorded no recovered embryo; no embryo report can be formed."
                % (accession_id,),
                "accession_id",
            )
        for draft in self.config.report_drafts.values():
            if draft.accession_id == accession_id and draft.draft_status == "EDITABLE":
                return _error(
                    "DRAFT_IN_PROGRESS",
                    "Draft %s is already editable for accession %s."
                    % (draft.draft_id, accession_id),
                    "accession_id",
                )

        cited_request = self._request_at(accession.flush_request_id, accession.flush_request_version)
        if cited_request is None:
            return _error(
                "REQUEST_NOT_FOUND",
                "No received flush request %s version %s for accession %s."
                % (accession.flush_request_id, accession.flush_request_version, accession_id),
                "accession_id",
            )

        if intended_status == "FINAL":
            if base_embryo_report_id is not None or base_version is not None:
                return _error(
                    "INVALID_PARAMETER",
                    "A FINAL draft is a first report; omit base_embryo_report_id and base_version.",
                    "base_embryo_report_id",
                )
            if not isinstance(embryo_id, str):
                return _error("INVALID_TYPE", "embryo_id is required for a FINAL draft.", "embryo_id")
            embryo = self.config.embryo_records.get(embryo_id)
            if embryo is None or embryo.accession_id != accession_id:
                return _error(
                    "EMBRYO_NOT_FOUND",
                    "Embryo %r is not a record of accession %s." % (embryo_id, accession_id),
                    "embryo_id",
                )
            if embryo.record_status != "ACTIVE":
                return _error(
                    "EMBRYO_RETIRED",
                    "Embryo %s is RETIRED; select an ACTIVE embryo from accession %s."
                    % (embryo_id, accession_id),
                    "embryo_id",
                )
            live = self._non_void_report_for_accession(accession_id)
            if live is not None:
                return _error(
                    "REPORT_EXISTS",
                    "Accession %s already has live report %s v%s; create a CORRECTED or VOID draft "
                    "instead." % (accession_id, live.embryo_report_id, live.version),
                    "accession_id",
                )
            values = {
                "flush_request_id": accession.flush_request_id,
                "flush_request_version": flush_request_version or accession.flush_request_version,
                "mare_id": accession.mare_id,
                "collection_date": accession.flush_date,
                "embryos_recovered": accession.embryos_recovered,
                "embryo_grade": embryo.embryo_grade,
                "embryo_stage": embryo.embryo_stage,
                "transfer_status": embryo.transfer_status,
                "recipient_mare_id": embryo.recipient_mare_id,
                "pregnancy_check_date": embryo.pregnancy_check_date,
            }
            base_record = None
            selected_embryo_id = embryo_id
        else:
            if embryo_id is not None:
                return _error(
                    "INVALID_PARAMETER",
                    "Omit embryo_id for a CORRECTED or VOID draft; the base report supplies it.",
                    "embryo_id",
                )
            if not isinstance(base_embryo_report_id, str) or base_version is None:
                return _error(
                    "INVALID_PARAMETER",
                    "base_embryo_report_id and base_version are required for a CORRECTED or VOID draft.",
                    "base_embryo_report_id",
                )
            base_record = self._report_at(base_embryo_report_id, base_version)
            if base_record is None:
                return _error(
                    "BASE_REPORT_NOT_FOUND",
                    "No exported report %s version %s." % (base_embryo_report_id, base_version),
                    "base_embryo_report_id",
                )
            if base_record.accession_id != accession_id:
                return _error(
                    "BASE_REPORT_MISMATCH",
                    "Report %s v%s belongs to accession %s, not %s."
                    % (base_embryo_report_id, base_version, base_record.accession_id, accession_id),
                    "base_embryo_report_id",
                )
            current_base = self._current_report(base_embryo_report_id)
            if current_base is None or current_base.version != base_record.version:
                return _error(
                    "STALE_BASE_REPORT",
                    "Report %s version %s is not current; current version is %s."
                    % (base_embryo_report_id, base_version,
                       current_base.version if current_base else "none"),
                    "base_version",
                )
            if current_base.status == "VOID":
                return _error(
                    "BASE_REPORT_VOID",
                    "Report %s v%s is VOID and terminal; a new report ID is required."
                    % (base_embryo_report_id, base_version),
                    "base_embryo_report_id",
                )
            selected_embryo_id = base_record.embryo_id
            values = {
                "flush_request_id": base_record.flush_request_id,
                "flush_request_version": base_record.flush_request_version,
                "mare_id": base_record.mare_id,
                "collection_date": base_record.collection_date,
                "embryos_recovered": base_record.embryos_recovered,
                "embryo_grade": base_record.embryo_grade,
                "embryo_stage": base_record.embryo_stage,
                "transfer_status": base_record.transfer_status,
                "recipient_mare_id": base_record.recipient_mare_id,
                "pregnancy_check_date": base_record.pregnancy_check_date,
            }
            if intended_status == "VOID":
                if flush_request_version is not None:
                    return _error(
                        "INVALID_PARAMETER",
                        "flush_request_version must be omitted for a VOID draft.",
                        "flush_request_version",
                    )
            elif flush_request_version is not None:
                values["flush_request_version"] = flush_request_version

        if intended_status in ("FINAL", "CORRECTED"):
            request = self._request_at(values["flush_request_id"], values["flush_request_version"])
            if request is None:
                return _error(
                    "REQUEST_NOT_FOUND",
                    "No received flush request %s version %s."
                    % (values["flush_request_id"], values["flush_request_version"]),
                    "flush_request_version",
                )
            current = self._current_request(values["flush_request_id"])
            if current is None or current.version != request.version:
                return _error(
                    "STALE_REQUEST_VERSION",
                    "Flush request %s current version is %s but the draft would cite version %s."
                    % (values["flush_request_id"], current.version if current else "none", request.version),
                    "flush_request_version",
                )
            if request.status not in ("REQUESTED", "ACCEPTED"):
                return _error(
                    "REQUEST_TERMINAL",
                    "Flush request %s version %s is %s; a FINAL or CORRECTED report cannot cite it."
                    % (request.flush_request_id, request.version, request.status),
                    "flush_request_version",
                )
            mismatch = _subject_mismatch(cited_request, request)
            if mismatch is not None:
                return _error(
                    "SUBJECT_CHANGED",
                    "Flush request %s version %s changed %s; void the accession and re-accession "
                    "under the current version." % (request.flush_request_id, request.version, mismatch),
                    "flush_request_version",
                )
            if intended_status == "CORRECTED":
                if (base_record.mare_id != values["mare_id"]
                        or base_record.collection_date != values["collection_date"]):
                    return _error(
                        "SUBJECT_CHANGED",
                        "A CORRECTED report must preserve donor mare and collection date; void report "
                        "%s and issue a new report ID instead." % (base_record.embryo_report_id,),
                        "collection_date",
                    )
            failure = self._candidate_error(values, request)
            if failure is not None:
                return failure

        candidate = self.config.model_copy(deep=True)
        draft_id = self._alloc(candidate, "draft_seq", "DRF-2026-", candidate.report_drafts)
        candidate.report_drafts[draft_id] = EmbryoReportDraft(
            draft_id=draft_id,
            accession_id=accession_id,
            embryo_id=selected_embryo_id,
            base_embryo_report_id=base_record.embryo_report_id if base_record is not None else None,
            base_version=base_record.version if base_record is not None else None,
            intended_status=intended_status,
            flush_request_id=values["flush_request_id"],
            flush_request_version=values["flush_request_version"],
            mare_id=values["mare_id"],
            collection_date=values["collection_date"],
            embryos_recovered=values["embryos_recovered"],
            embryo_grade=values["embryo_grade"],
            embryo_stage=values["embryo_stage"],
            transfer_status=values["transfer_status"],
            recipient_mare_id=values["recipient_mare_id"],
            pregnancy_check_date=values["pregnancy_check_date"],
            draft_status="EDITABLE",
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
            exported_at=None,
        )
        failure = self._commit(candidate)
        if failure is not None:
            return failure
        return {"success": True, **self._draft_out(self.config.report_drafts[draft_id])}

    @tool
    def update_embryo_report_draft(
        self,
        draft_id: str,
        embryo_grade: Optional[Literal["GRADE_1", "GRADE_2", "GRADE_3", "UNGRADABLE"]] = None,
        embryo_stage: Optional[Literal["BLASTOCYST", "MORULA"]] = None,
        transfer_status: Optional[Literal["TRANSFERRED", "CRYOPRESERVED", "DISCARDED"]] = None,
        recipient_mare_id: Optional[str] = _OMIT,
        pregnancy_check_date: Optional[str] = _OMIT,
        flush_request_version: Optional[int] = None,
    ) -> dict:
        """Edit an unsent FINAL or CORRECTED draft, optionally re-pointing its cited request version.

        Only EDITABLE FINAL or CORRECTED drafts can be edited; VOID drafts carry no clinical
        values. Omitted arguments keep the current candidate value, while passing null for
        recipient_mare_id or pregnancy_check_date clears that value. Donor mare, collection date,
        cited flush_request_id and embryos_recovered are always preserved. The cited request
        version after the edit must be the current version with status REQUESTED or ACCEPTED and
        unchanged donor, flush date and service intent. The result is revalidated against the
        UNGRADABLE/DISCARDED, CRYOPRESERVED and TRANSFERRED rules before anything is stored.

        Args:
            draft_id: Local draft ID from create_embryo_report_draft or list_embryo_report_drafts.
            embryo_grade: New GRADE_1, GRADE_2, GRADE_3 or UNGRADABLE; omit to keep current.
            embryo_stage: New BLASTOCYST or MORULA; omit to keep current.
            transfer_status: New TRANSFERRED, CRYOPRESERVED or DISCARDED; omit to keep current.
            recipient_mare_id: New recipient mare ID; pass null to clear it.
            pregnancy_check_date: New YYYY-MM-DD check date after the collection date; pass null to clear.
            flush_request_version: Current request version to cite; must keep donor, flush date
                and service intent unchanged.

        Returns:
            The updated draft with its candidate wire values and refreshed updated_at, still
            EDITABLE, or an error object with code and message when refused.
        """
        if not isinstance(draft_id, str):
            return _error("INVALID_TYPE", "draft_id must be a string.", "draft_id")
        draft = self.config.report_drafts.get(draft_id)
        if draft is None:
            return _error("DRAFT_NOT_FOUND", "No draft %s." % (draft_id,), "draft_id")
        if draft.draft_status != "EDITABLE":
            return _error(
                "DRAFT_NOT_EDITABLE",
                "Draft %s is %s; only EDITABLE drafts can be edited." % (draft_id, draft.draft_status),
                "draft_id",
            )
        if draft.intended_status == "VOID":
            return _error(
                "VOID_DRAFT_NOT_EDITABLE",
                "A VOID draft reports no clinical values and cannot be edited.",
                "intended_status",
            )
        if embryo_grade is not None and embryo_grade not in GRADES:
            return _error("INVALID_VALUE", "embryo_grade must be one of %s." % (list(GRADES),), "embryo_grade")
        if embryo_stage is not None and embryo_stage not in STAGES:
            return _error("INVALID_VALUE", "embryo_stage must be one of %s." % (list(STAGES),), "embryo_stage")
        if transfer_status is not None and transfer_status not in TRANSFER_STATUSES:
            return _error("INVALID_VALUE", "transfer_status must be one of %s." % (list(TRANSFER_STATUSES),), "transfer_status")
        if recipient_mare_id is not _OMIT and recipient_mare_id is not None and not isinstance(recipient_mare_id, str):
            return _error("INVALID_TYPE", "recipient_mare_id must be a string or null.", "recipient_mare_id")
        if pregnancy_check_date is not _OMIT and pregnancy_check_date is not None:
            if _parse_date(pregnancy_check_date) is None:
                return _error("INVALID_DATE", "pregnancy_check_date must be a real calendar date in YYYY-MM-DD format or null.", "pregnancy_check_date")
        if flush_request_version is not None and (not _is_int(flush_request_version) or flush_request_version < 1):
            return _error("INVALID_TYPE", "flush_request_version must be a positive integer.", "flush_request_version")

        accession = self.config.accessions.get(draft.accession_id)
        if accession is None:
            return _error(
                "ACCESSION_NOT_FOUND",
                "Draft %s references unknown accession %s." % (draft_id, draft.accession_id),
                "accession_id",
            )

        base_record = None
        if draft.intended_status == "CORRECTED":
            base_record = self._report_at(draft.base_embryo_report_id, draft.base_version)
            current_base = self._current_report(draft.base_embryo_report_id) if draft.base_embryo_report_id else None
            if base_record is None or current_base is None or current_base.version != base_record.version:
                return _error(
                    "STALE_BASE_REPORT",
                    "The base report %s v%s is no longer current; recreate the draft."
                    % (draft.base_embryo_report_id, draft.base_version),
                    "base_embryo_report_id",
                )
            if current_base.status == "VOID":
                return _error(
                    "BASE_REPORT_VOID",
                    "The base report %s is VOID and terminal." % (draft.base_embryo_report_id,),
                    "base_embryo_report_id",
                )
        else:
            live = self._non_void_report_for_accession(accession.accession_id)
            if live is not None:
                return _error(
                    "REPORT_EXISTS",
                    "Accession %s already has live report %s v%s; discard this draft and create a "
                    "CORRECTED or VOID draft." % (accession.accession_id, live.embryo_report_id, live.version),
                    "accession_id",
                )

        values = {
            "flush_request_id": draft.flush_request_id,
            "flush_request_version": flush_request_version if flush_request_version is not None else draft.flush_request_version,
            "mare_id": draft.mare_id,
            "collection_date": draft.collection_date,
            "embryos_recovered": draft.embryos_recovered,
            "embryo_grade": embryo_grade if embryo_grade is not None else draft.embryo_grade,
            "embryo_stage": embryo_stage if embryo_stage is not None else draft.embryo_stage,
            "transfer_status": transfer_status if transfer_status is not None else draft.transfer_status,
            "recipient_mare_id": draft.recipient_mare_id if recipient_mare_id is _OMIT else recipient_mare_id,
            "pregnancy_check_date": draft.pregnancy_check_date if pregnancy_check_date is _OMIT else pregnancy_check_date,
        }

        request = self._request_at(values["flush_request_id"], values["flush_request_version"])
        if request is None:
            return _error(
                "REQUEST_NOT_FOUND",
                "No received flush request %s version %s."
                % (values["flush_request_id"], values["flush_request_version"]),
                "flush_request_version",
            )
        current = self._current_request(values["flush_request_id"])
        if current is None or current.version != request.version:
            return _error(
                "STALE_REQUEST_VERSION",
                "Flush request %s current version is %s but the draft would cite version %s."
                % (values["flush_request_id"], current.version if current else "none", request.version),
                "flush_request_version",
            )
        if request.status not in ("REQUESTED", "ACCEPTED"):
            return _error(
                "REQUEST_TERMINAL",
                "Flush request %s version %s is %s; the draft cannot cite it."
                % (request.flush_request_id, request.version, request.status),
                "flush_request_version",
            )
        cited = self._request_at(accession.flush_request_id, accession.flush_request_version)
        mismatch = _subject_mismatch(cited, request)
        if mismatch is not None:
            return _error(
                "SUBJECT_CHANGED",
                "Flush request %s version %s changed %s; void the accession and re-accession."
                % (request.flush_request_id, request.version, mismatch),
                "flush_request_version",
            )
        if base_record is not None:
            if (base_record.mare_id != values["mare_id"]
                    or base_record.collection_date != values["collection_date"]):
                return _error(
                    "SUBJECT_CHANGED",
                    "A CORRECTED report must preserve donor mare and collection date.",
                    "collection_date",
                )
        failure = self._candidate_error(values, request)
        if failure is not None:
            return failure

        candidate = self.config.model_copy(deep=True)
        target = candidate.report_drafts[draft_id]
        target.flush_request_version = values["flush_request_version"]
        target.embryo_grade = values["embryo_grade"]
        target.embryo_stage = values["embryo_stage"]
        target.transfer_status = values["transfer_status"]
        target.recipient_mare_id = values["recipient_mare_id"]
        target.pregnancy_check_date = values["pregnancy_check_date"]
        target.updated_at = self.config.current_time
        failure = self._commit(candidate)
        if failure is not None:
            return failure
        return {"success": True, **self._draft_out(self.config.report_drafts[draft_id])}

    @tool
    def discard_embryo_report_draft(self, draft_id: str) -> dict:
        """Discard an unsent embryo-report draft locally so it can never be exported.

        Sets draft_status DISCARDED with a refreshed updated_at and leaves the accession,
        embryo records and exported reports untouched. Non-editable drafts are refused.

        Args:
            draft_id: Local draft ID from create_embryo_report_draft or list_embryo_report_drafts.

        Returns:
            The discarded draft with draft_status DISCARDED and exported_at null, or an error
            object with code and message when refused.
        """
        if not isinstance(draft_id, str):
            return _error("INVALID_TYPE", "draft_id must be a string.", "draft_id")
        draft = self.config.report_drafts.get(draft_id)
        if draft is None:
            return _error("DRAFT_NOT_FOUND", "No draft %s." % (draft_id,), "draft_id")
        if draft.draft_status != "EDITABLE":
            return _error(
                "DRAFT_NOT_EDITABLE",
                "Draft %s is %s; only EDITABLE drafts can be discarded." % (draft_id, draft.draft_status),
                "draft_id",
            )
        candidate = self.config.model_copy(deep=True)
        target = candidate.report_drafts[draft_id]
        target.draft_status = "DISCARDED"
        target.updated_at = self.config.current_time
        failure = self._commit(candidate)
        if failure is not None:
            return failure
        return {"success": True, **self._draft_out(self.config.report_drafts[draft_id])}

    @tool
    def export_embryo_report(self, draft_id: str) -> dict:
        """Export an editable draft to Heartland Equine Reproduction Veterinary Practice.

        A FINAL draft emits a new EMB-2026-NNNN report as version 1 with predecessor_version null
        and status FINAL. A CORRECTED draft emits the next version of the same embryo_report_id
        with predecessor_version equal to the prior version and status CORRECTED, preserving donor
        mare and collection date. A VOID draft emits the next version of the same ID with status
        VOID, which is terminal, and needs no request-currentness check. FINAL and CORRECTED are
        refused when the cited request version is no longer current, the current request is
        CANCELLED or WITHDRAWN, the base report is no longer current or already VOID, a live
        report already exists for the accession, or the candidate breaks the transfer or
        cryopreservation rules. On success the draft becomes EXPORTED and the accession REPORTED.

        Args:
            draft_id: EDITABLE draft ID from create_embryo_report_draft or list_embryo_report_drafts.

        Returns:
            Exactly the 14-key EMB wire object (embryo_report_id, version, predecessor_version,
            flush_request_id, flush_request_version, mare_id, collection_date, embryos_recovered,
            embryo_grade, embryo_stage, transfer_status, recipient_mare_id,
            pregnancy_check_date, status), or an error object when refused.
        """
        if not isinstance(draft_id, str):
            return _error("INVALID_TYPE", "draft_id must be a string.", "draft_id")
        draft = self.config.report_drafts.get(draft_id)
        if draft is None:
            return _error("DRAFT_NOT_FOUND", "No draft %s." % (draft_id,), "draft_id")
        if draft.draft_status != "EDITABLE":
            return _error(
                "DRAFT_NOT_EXPORTABLE",
                "Draft %s is %s; only EDITABLE drafts can be exported."
                % (draft_id, draft.draft_status),
                "draft_id",
            )
        accession = self.config.accessions.get(draft.accession_id)
        if accession is None:
            return _error(
                "ACCESSION_NOT_FOUND",
                "Draft %s references unknown accession %s." % (draft_id, draft.accession_id),
                "accession_id",
            )
        if accession.accession_status == "VOID":
            return _error(
                "ACCESSION_VOID",
                "Accession %s is VOID; no report can be exported from it." % (accession.accession_id,),
                "accession_id",
            )

        base_record = None
        if draft.intended_status in ("CORRECTED", "VOID"):
            base_record = self._report_at(draft.base_embryo_report_id, draft.base_version)
            if base_record is None:
                return _error(
                    "BASE_REPORT_NOT_FOUND",
                    "No exported report %s version %s."
                    % (draft.base_embryo_report_id, draft.base_version),
                    "base_embryo_report_id",
                )
            current_base = self._current_report(base_record.embryo_report_id)
            if current_base is None or current_base.version != base_record.version:
                return _error(
                    "STALE_BASE_REPORT",
                    "Report %s v%s is no longer current; the draft must be rebuilt from version %s."
                    % (base_record.embryo_report_id, base_record.version,
                       current_base.version if current_base else "none"),
                    "base_version",
                )
            if current_base.status == "VOID":
                return _error(
                    "BASE_REPORT_VOID",
                    "Report %s is VOID and terminal; a new report ID is required."
                    % (base_record.embryo_report_id,),
                    "base_embryo_report_id",
                )

        if draft.intended_status in ("FINAL", "CORRECTED"):
            request = self._request_at(draft.flush_request_id, draft.flush_request_version)
            if request is None:
                return _error(
                    "REQUEST_NOT_FOUND",
                    "No received flush request %s version %s."
                    % (draft.flush_request_id, draft.flush_request_version),
                    "flush_request_version",
                )
            current = self._current_request(draft.flush_request_id)
            if current is None or current.version != request.version:
                return _error(
                    "STALE_REQUEST_VERSION",
                    "Draft cites a request version that is no longer current; current version is %s."
                    % (current.version if current else "none",),
                    "flush_request_version",
                )
            if request.status not in ("REQUESTED", "ACCEPTED"):
                return _error(
                    "REQUEST_TERMINAL",
                    "Flush request %s version %s is %s; a FINAL or CORRECTED report cannot cite it."
                    % (request.flush_request_id, request.version, request.status),
                    "flush_request_id",
                )
            cited = self._request_at(accession.flush_request_id, accession.flush_request_version)
            mismatch = _subject_mismatch(cited, request)
            if mismatch is not None:
                return _error(
                    "SUBJECT_CHANGED",
                    "Flush request %s version %s changed %s; void the accession and re-accession."
                    % (request.flush_request_id, request.version, mismatch),
                    "flush_request_version",
                )
            if draft.intended_status == "FINAL":
                live = self._non_void_report_for_accession(accession.accession_id)
                if live is not None:
                    return _error(
                        "REPORT_EXISTS",
                        "Accession %s already has live report %s v%s."
                        % (accession.accession_id, live.embryo_report_id, live.version),
                        "accession_id",
                    )
            elif base_record is not None:
                if (draft.mare_id != base_record.mare_id
                        or draft.collection_date != base_record.collection_date):
                    return _error(
                        "SUBJECT_CHANGED",
                        "A CORRECTED version must preserve donor mare %r and collection_date %r; "
                        "void report %s and issue a new report ID."
                        % (base_record.mare_id, base_record.collection_date,
                           base_record.embryo_report_id),
                        "collection_date",
                    )
            values = {
                "flush_request_id": draft.flush_request_id,
                "flush_request_version": draft.flush_request_version,
                "mare_id": draft.mare_id,
                "collection_date": draft.collection_date,
                "embryos_recovered": draft.embryos_recovered,
                "embryo_grade": draft.embryo_grade,
                "embryo_stage": draft.embryo_stage,
                "transfer_status": draft.transfer_status,
                "recipient_mare_id": draft.recipient_mare_id,
                "pregnancy_check_date": draft.pregnancy_check_date,
            }
            failure = self._candidate_error(values, request)
            if failure is not None:
                return failure
        else:
            values = {
                "flush_request_id": base_record.flush_request_id,
                "flush_request_version": base_record.flush_request_version,
                "mare_id": base_record.mare_id,
                "collection_date": base_record.collection_date,
                "embryos_recovered": base_record.embryos_recovered,
                "embryo_grade": base_record.embryo_grade,
                "embryo_stage": base_record.embryo_stage,
                "transfer_status": base_record.transfer_status,
                "recipient_mare_id": base_record.recipient_mare_id,
                "pregnancy_check_date": base_record.pregnancy_check_date,
            }

        candidate = self.config.model_copy(deep=True)
        if draft.intended_status == "FINAL":
            report_id = self._alloc(candidate, "report_seq", "EMB-2026-",
                                    {r.embryo_report_id for r in candidate.embryo_reports.values()})
            version = 1
            predecessor = None
            status = "FINAL"
        else:
            report_id = base_record.embryo_report_id
            version = base_record.version + 1
            predecessor = base_record.version
            status = draft.intended_status

        key = _report_key(report_id, version)
        if key in candidate.embryo_reports:
            return _error(
                "VERSION_CONFLICT",
                "Report %s version %s already exists." % (report_id, version),
                "embryo_report_id",
            )
        record = EmbryoReport(
            embryo_report_id=report_id,
            version=version,
            predecessor_version=predecessor,
            flush_request_id=values["flush_request_id"],
            flush_request_version=values["flush_request_version"],
            mare_id=values["mare_id"],
            collection_date=values["collection_date"],
            embryos_recovered=values["embryos_recovered"],
            embryo_grade=values["embryo_grade"],
            embryo_stage=values["embryo_stage"],
            transfer_status=values["transfer_status"],
            recipient_mare_id=values["recipient_mare_id"],
            pregnancy_check_date=values["pregnancy_check_date"],
            status=status,
            exported_at=self.config.current_time,
            accession_id=accession.accession_id,
            embryo_id=draft.embryo_id,
        )
        candidate.embryo_reports[key] = record
        target_draft = candidate.report_drafts[draft_id]
        target_draft.draft_status = "EXPORTED"
        target_draft.exported_at = self.config.current_time
        target_draft.updated_at = self.config.current_time
        candidate.accessions[accession.accession_id].accession_status = "REPORTED"
        failure = self._commit(candidate)
        if failure is not None:
            return failure
        return self._report_wire(self.config.embryo_reports[key])

    # ---------------- report readback ----------------

    @tool
    def list_embryo_reports(
        self,
        embryo_report_id: Optional[str] = None,
        version: Optional[int] = None,
        flush_request_id: Optional[str] = None,
        mare_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported embryo-report versions, including superseded and VOID ones.

        Every exported version is retained with the exact 14-key wire object plus local
        exported_at, accession_id, embryo_id and computed is_current (true only for the highest
        version of each embryo_report_id). Filters combine conjunctively; version is only valid
        together with embryo_report_id. Read-only: no state is changed.

        Args:
            embryo_report_id: Exact report business ID to filter.
            version: Exact version to return; requires embryo_report_id.
            flush_request_id: Filter by cited flush-request ID.
            mare_id: Filter by donor mare ID.
            status: Filter by FINAL, CORRECTED or VOID.
            current_only: When true, return only the highest version of each report ID.
            limit: Page size from 1 to 200.
            offset: Zero-based page offset.

        Returns:
            reports (each with the embryo_report wire object, exported_at, is_current,
            accession_id and embryo_id), plus total, limit and offset for paging.
        """
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _error("INVALID_PARAMETER", "limit must be an integer from 1 to 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("INVALID_PARAMETER", "offset must be an integer greater than or equal to 0.", "offset")
        if not isinstance(current_only, bool):
            return _error("INVALID_TYPE", "current_only must be a boolean.", "current_only")
        if version is not None:
            if embryo_report_id is None:
                return _error("INVALID_PARAMETER", "version may only be used together with embryo_report_id.", "version")
            if not _is_int(version) or version < 1:
                return _error("INVALID_PARAMETER", "version must be a positive integer.", "version")
        if status is not None and status not in ("FINAL", "CORRECTED", "VOID"):
            return _error("INVALID_PARAMETER", "status must be FINAL, CORRECTED or VOID.", "status")

        all_rows = list(self.config.embryo_reports.values())
        current_versions = {}
        for row in all_rows:
            current_versions[row.embryo_report_id] = max(
                current_versions.get(row.embryo_report_id, 0), row.version
            )
        matched = []
        for row in all_rows:
            is_current = row.version == current_versions[row.embryo_report_id]
            if embryo_report_id is not None and row.embryo_report_id != embryo_report_id:
                continue
            if version is not None and row.version != version:
                continue
            if flush_request_id is not None and row.flush_request_id != flush_request_id:
                continue
            if mare_id is not None and row.mare_id != mare_id:
                continue
            if status is not None and row.status != status:
                continue
            if current_only and not is_current:
                continue
            matched.append((row, is_current))
        matched.sort(key=lambda pair: (pair[0].embryo_report_id, pair[0].version))
        total = len(matched)
        page = matched[offset:offset + limit]
        return {
            "success": True,
            "reports": [
                {
                    "embryo_report": self._report_wire(row),
                    "exported_at": row.exported_at,
                    "is_current": is_current,
                    "accession_id": row.accession_id,
                    "embryo_id": row.embryo_id,
                }
                for row, is_current in page
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ---------------- accession readback ----------------

    @tool
    def list_accessions(
        self,
        accession_id: Optional[str] = None,
        flush_request_id: Optional[str] = None,
        mare_id: Optional[str] = None,
        accession_status: Optional[Literal["OPEN", "RECOVERED", "NO_EMBRYO", "REPORTED", "VOID"]] = None,
        flush_date_from: Optional[str] = None,
        flush_date_to: Optional[str] = None,
        include_voided: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List accessions with their request version, recovery set and linked reports.

        Each accession carries the cited flush-request version, donor mare, flush date, recovery
        total and timestamps, every embryo record (ACTIVE and RETIRED) with its local grade,
        stage, outcome, recipient, check date, cryostorage and vitrification kit, and
        linked_reports with the current version and status of each report ID. Voided accessions
        are included unless include_voided is false. Read-only: no state is changed.

        Args:
            accession_id: Exact local accession ID to filter.
            flush_request_id: Filter by authorizing flush-request ID.
            mare_id: Filter by donor mare ID.
            accession_status: Filter by OPEN, RECOVERED, NO_EMBRYO, REPORTED or VOID.
            flush_date_from: Inclusive earliest flush date, YYYY-MM-DD.
            flush_date_to: Inclusive latest flush date, YYYY-MM-DD.
            include_voided: When false, omit VOID accessions.
            limit: Page size from 1 to 200.
            offset: Zero-based page offset.

        Returns:
            accessions (each with embryos and linked_reports), plus total, limit and offset for
            paging through the retained history.
        """
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _error("INVALID_PARAMETER", "limit must be an integer from 1 to 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("INVALID_PARAMETER", "offset must be an integer greater than or equal to 0.", "offset")
        if not isinstance(include_voided, bool):
            return _error("INVALID_TYPE", "include_voided must be a boolean.", "include_voided")
        if accession_status is not None and accession_status not in (
                "OPEN", "RECOVERED", "NO_EMBRYO", "REPORTED", "VOID"):
            return _error(
                "INVALID_PARAMETER",
                "accession_status must be OPEN, RECOVERED, NO_EMBRYO, REPORTED or VOID.",
                "accession_status",
            )
        low = high = None
        if flush_date_from is not None:
            if _parse_date(flush_date_from) is None:
                return _error("INVALID_DATE", "flush_date_from must be a real calendar date in YYYY-MM-DD format.", "flush_date_from")
            low = flush_date_from
        if flush_date_to is not None:
            if _parse_date(flush_date_to) is None:
                return _error("INVALID_DATE", "flush_date_to must be a real calendar date in YYYY-MM-DD format.", "flush_date_to")
            high = flush_date_to

        matched = []
        for acc in self.config.accessions.values():
            if accession_id is not None and acc.accession_id != accession_id:
                continue
            if flush_request_id is not None and acc.flush_request_id != flush_request_id:
                continue
            if mare_id is not None and acc.mare_id != mare_id:
                continue
            if accession_status is not None and acc.accession_status != accession_status:
                continue
            if not include_voided and acc.accession_status == "VOID":
                continue
            if low is not None and acc.flush_date < low:
                continue
            if high is not None and acc.flush_date > high:
                continue
            matched.append(acc)
        matched.sort(key=lambda acc: acc.accession_id)
        total = len(matched)
        page = matched[offset:offset + limit]
        return {
            "success": True,
            "accessions": [self._accession_out(acc) for acc in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ---------------- draft readback ----------------

    @tool
    def list_embryo_report_drafts(
        self,
        draft_id: Optional[str] = None,
        accession_id: Optional[str] = None,
        draft_status: Optional[Literal["EDITABLE", "EXPORTED", "DISCARDED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local embryo-report drafts with their complete candidate wire values.

        Exported and discarded drafts remain readable; discarded drafts can never be exported.
        Filters combine conjunctively. Read-only: no state is changed.

        Args:
            draft_id: Exact local draft ID to filter.
            accession_id: Filter by local accession ID.
            draft_status: Filter by EDITABLE, EXPORTED or DISCARDED.
            limit: Page size from 1 to 200.
            offset: Zero-based page offset.

        Returns:
            drafts (each with its cited request version, candidate wire values, draft_status and
            timestamps), plus total, limit and offset for paging.
        """
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _error("INVALID_PARAMETER", "limit must be an integer from 1 to 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("INVALID_PARAMETER", "offset must be an integer greater than or equal to 0.", "offset")
        if draft_status is not None and draft_status not in ("EDITABLE", "EXPORTED", "DISCARDED"):
            return _error("INVALID_PARAMETER", "draft_status must be EDITABLE, EXPORTED or DISCARDED.", "draft_status")

        matched = []
        for draft in self.config.report_drafts.values():
            if draft_id is not None and draft.draft_id != draft_id:
                continue
            if accession_id is not None and draft.accession_id != accession_id:
                continue
            if draft_status is not None and draft.draft_status != draft_status:
                continue
            matched.append(draft)
        matched.sort(key=lambda draft: draft.draft_id)
        total = len(matched)
        page = matched[offset:offset + limit]
        return {
            "success": True,
            "drafts": [self._draft_out(draft) for draft in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ---------------- reference readback ----------------

    @tool
    def list_reference_entries(
        self,
        reference_type: Optional[Literal["LAB_PROFILE", "SEASON", "PARTY", "MARE", "STALLION", "STAFF", "MEDIA_LOT", "CRYOSTORAGE"]] = None,
        reference_id: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """List the laboratory profile, season, shared reference copies, staff, lots and storage.

        These rows are lookups used by accessioning and recovery, not a closed eligibility
        catalog: legal flush requests may introduce new mare, stallion, farm or recipient IDs
        without a local row. Read-only: no state is changed.

        Args:
            reference_type: LAB_PROFILE, SEASON, PARTY, MARE, STALLION, STAFF, MEDIA_LOT or CRYOSTORAGE.
            reference_id: Exact reference ID to filter, for example LAB-003, HOLD-2603 or CRYO-A1.
            limit: Page size from 1 to 200.
            offset: Zero-based page offset.

        Returns:
            reference_entries (type, subtype, ID, display name, description, time zone, effective
            dates and location code), plus total, limit and offset for paging.
        """
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _error("INVALID_PARAMETER", "limit must be an integer from 1 to 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("INVALID_PARAMETER", "offset must be an integer greater than or equal to 0.", "offset")
        if reference_type is not None and reference_type not in (
                "LAB_PROFILE", "SEASON", "PARTY", "MARE", "STALLION", "STAFF",
                "MEDIA_LOT", "CRYOSTORAGE"):
            return _error(
                "INVALID_PARAMETER",
                "reference_type must be LAB_PROFILE, SEASON, PARTY, MARE, STALLION, STAFF, "
                "MEDIA_LOT or CRYOSTORAGE.",
                "reference_type",
            )

        matched = []
        for row in self.config.reference_entries.values():
            if reference_type is not None and row.reference_type != reference_type:
                continue
            if reference_id is not None and row.reference_id != reference_id:
                continue
            matched.append(row)
        matched.sort(key=lambda row: (row.reference_type, row.reference_id))
        total = len(matched)
        page = matched[offset:offset + limit]
        return {
            "success": True,
            "reference_entries": [
                {
                    "reference_type": row.reference_type,
                    "reference_subtype": row.reference_subtype,
                    "reference_id": row.reference_id,
                    "display_name": row.display_name,
                    "role_or_description": row.role_or_description,
                    "time_zone": row.time_zone,
                    "effective_from": row.effective_from,
                    "effective_until": row.effective_until,
                    "location_code": row.location_code,
                }
                for row in page
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }


TOOL_CLASS = PegasusEmbryoLab
