"""French Broad Veterinary Clinic — shelter veterinarian clinical console.

Imports versioned exam requests from Blue Ridge Animal Shelter, records local
clinical encounters, and exports versioned exam reports through the declared
handoff. The clinic holds temporary clinical custody only; it does not own
impound, kennel placement, quarantine order, rabies testing or rescue transfer.
"""

import math
import re
from datetime import datetime, timedelta
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------- code sets
SPECIES_CODES = ("DOG", "CAT", "OTHER", "BAT")
SEX_CODES = ("MALE", "FEMALE", "UNKNOWN")
PRIORITY_CODES = ("ROUTINE", "PRIORITY")
SERVICE_CODES = ("SPAY_NEUTER", "VACCINATION", "HEALTH_CERTIFICATE", "DENTAL", "TREATMENT")
PROCEDURE_CODES = ("SPAY", "NEUTER", "VACCINATION", "DENTAL", "TREATMENT")
FINDING_CODES = ("HEALTHY", "NEEDS_TREATMENT", "UNFIT")
STATUS_CODES = ("ACTIVE", "VOID")
DRAFT_MODES = ("NEW", "CORRECTION", "VOID")
DRAFT_STATUSES = ("DRAFT", "EXPORTED", "DISCARDED")

SpeciesCode = Literal["DOG", "CAT", "OTHER", "BAT"]
SexCode = Literal["MALE", "FEMALE", "UNKNOWN"]
PriorityCode = Literal["ROUTINE", "PRIORITY"]
ServiceCode = Literal["SPAY_NEUTER", "VACCINATION", "HEALTH_CERTIFICATE", "DENTAL", "TREATMENT"]
ProcedureCode = Literal["SPAY", "NEUTER", "VACCINATION", "DENTAL", "TREATMENT"]
FindingCode = Literal["HEALTHY", "NEEDS_TREATMENT", "UNFIT"]
StatusCode = Literal["ACTIVE", "VOID"]
DraftModeCode = Literal["NEW", "CORRECTION", "VOID"]
DraftStatusCode = Literal["DRAFT", "EXPORTED", "DISCARDED"]

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    _NY_ZONE = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY_ZONE = None


class _Refusal(ValueError):
    """A controlled refusal: the call is rejected and no state is written."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


# ------------------------------------------------------------------ helpers
def _error(exc: _Refusal) -> dict:
    body = {"code": exc.code, "message": exc.message}
    if exc.field:
        body["field"] = exc.field
    return {"error": body}


def _version_key(business_id, version) -> str:
    return "{}#v{}".format(business_id, version)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_field", "{} must be a non-empty string.".format(field), field)
    return value


def _require_code(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_code",
            "{} must be one of {}; got {!r}.".format(field, list(allowed), value),
            field,
        )
    return value


def _require_code_list(value, allowed, field: str) -> List[str]:
    if isinstance(value, tuple):
        value = list(value)
    if not isinstance(value, list):
        raise _Refusal(
            "invalid_field",
            "{} must be a JSON array of {}; got {!r}.".format(field, list(allowed), value),
            field,
        )
    cleaned: List[str] = []
    for item in value:
        if not isinstance(item, str) or item not in allowed:
            raise _Refusal(
                "invalid_code",
                "{} entries must be one of {}; got {!r}.".format(field, list(allowed), item),
                field,
            )
        cleaned.append(item)
    return cleaned


def _parse_utc(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_timestamp",
            "{} must be an ISO 8601 UTC timestamp string such as 2026-06-15T12:45:00Z.".format(field),
            field,
        )
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            "{} {!r} is not an ISO 8601 timestamp; use e.g. 2026-06-15T12:45:00Z.".format(field, value),
            field,
        )
    if moment.tzinfo is None or moment.utcoffset() != timedelta(0):
        raise _Refusal(
            "invalid_timestamp",
            "{} {!r} must be a UTC instant ending in 'Z' or '+00:00'.".format(field, value),
            field,
        )
    return moment


def _ny_year(timestamp: str) -> int:
    moment = _parse_utc(timestamp, "current_time")
    if _NY_ZONE is None:  # pragma: no cover
        return moment.year
    return moment.astimezone(_NY_ZONE).year


def _unauthorized(services, procedures, sex) -> Optional[str]:
    """Return a refusal message when a procedure is not authorized by the request."""
    service_list = list(services or [])
    proc_list = list(procedures or [])
    if "SPAY" in proc_list and "NEUTER" in proc_list:
        return "procedures cannot contain both SPAY and NEUTER; record the one performed for the examined sex"
    for proc in proc_list:
        if proc == "SPAY":
            if "SPAY_NEUTER" not in service_list:
                return (
                    "SPAY requires the examined request version to authorize SPAY_NEUTER; "
                    "requested_services are {}".format(service_list or "empty")
                )
            if sex is not None and sex != "FEMALE":
                return "SPAY requires clinical sex FEMALE but the clinical record has sex {!r}".format(sex)
        elif proc == "NEUTER":
            if "SPAY_NEUTER" not in service_list:
                return (
                    "NEUTER requires the examined request version to authorize SPAY_NEUTER; "
                    "requested_services are {}".format(service_list or "empty")
                )
            if sex is not None and sex != "MALE":
                return "NEUTER requires clinical sex MALE but the clinical record has sex {!r}".format(sex)
        elif proc in ("VACCINATION", "DENTAL", "TREATMENT"):
            if proc not in service_list:
                return (
                    "{} requires the examined request version to authorize {}; "
                    "requested_services are {}".format(proc, proc, service_list or "empty")
                )
        else:
            return "unknown procedure {!r}; accepted procedures are {}".format(proc, list(PROCEDURE_CODES))
    return None


def _request_wire(row: "ReceivedExamRequest") -> dict:
    return {
        "exam_request_id": row.exam_request_id,
        "version": row.version,
        "animal_id": row.animal_id,
        "shelter_id": row.shelter_id,
        "species": row.species,
        "requested_services": list(row.requested_services),
        "bite_quarantine": row.bite_quarantine,
        "requested_at": row.requested_at,
        "priority": row.priority,
        "status": row.status,
    }


def _report_wire(row: "ExamReport") -> dict:
    return {
        "exam_report_id": row.exam_report_id,
        "version": row.version,
        "exam_request_id": row.exam_request_id,
        "exam_request_version": row.exam_request_version,
        "animal_id": row.animal_id,
        "exam_at": row.exam_at,
        "procedures": list(row.procedures),
        "findings": row.findings,
        "weight_lb": row.weight_lb,
        "fit_for_adoption": row.fit_for_adoption,
        "status": row.status,
    }


# ------------------------------------------------------------------- models
class ReceivedExamRequest(BaseModel):
    """One verbatim version of an exam request received from Blue Ridge Animal Shelter."""

    exam_request_id: str = Field(description="Business ID from the BRAS wire; stable across versions.")
    version: int = Field(ge=1, description="Version from the BRAS wire; integer starting at 1.")
    animal_id: str = Field(description="Opaque animal business ID that any report against this version must match.")
    shelter_id: Literal["BRAS"] = Field(description="Authorizing shelter; BRAS for this handoff.")
    species: SpeciesCode = Field(description="Clinical context code: DOG, CAT, OTHER or BAT.")
    requested_services: List[ServiceCode] = Field(
        default_factory=list,
        description="Services authorized by this request version; may be empty.",
    )
    bite_quarantine: bool = Field(
        description="Imported clinical context only; no FBVC tool alters quarantine."
    )
    requested_at: str = Field(description="ISO 8601 UTC timestamp of the request event, not the receipt time.")
    priority: PriorityCode = Field(description="Queue context ROUTINE or PRIORITY; no deadline is defined.")
    status: StatusCode = Field(description="Record validity ACTIVE or VOID; VOID retires the business ID.")


class ExamDraft(BaseModel):
    """Local clinical encounter and proposed report version; not a peer record until exported."""

    draft_id: str = Field(description="Local draft identifier allocated by the create tools.")
    mode: DraftModeCode = Field(description="NEW, CORRECTION or VOID; decides what export creates.")
    exam_report_id: Optional[str] = Field(
        default=None,
        description="Null for NEW; otherwise the existing report business ID being revised or retired.",
    )
    base_report_version: Optional[int] = Field(
        default=None,
        description="Null for NEW; otherwise the report version the revision was prepared against.",
    )
    exam_request_id: str = Field(description="Received request business ID that authorized the clinical event.")
    exam_request_version: int = Field(ge=1, description="The request version actually examined.")
    animal_id: str = Field(description="Derived from the named request version; never caller-set.")
    exam_at: str = Field(description="ISO 8601 UTC clinical event time.")
    procedures: List[ProcedureCode] = Field(
        default_factory=list, description="Procedures performed and authorized; may be empty."
    )
    findings: FindingCode = Field(description="Clinical finding category: HEALTHY, NEEDS_TREATMENT or UNFIT.")
    weight_lb: float = Field(gt=0, description="Measured exam weight in decimal pounds; greater than zero.")
    fit_for_adoption: bool = Field(
        description="Clinical opinion only; not adoption approval, legal clearance or custody."
    )
    sex: SexCode = Field(
        description="Local clinical sex; needed to validate SPAY versus NEUTER and not carried on the wire."
    )
    clinical_notes: str = Field(
        default="", description="Local clinical narrative; not carried on the wire."
    )
    draft_status: DraftStatusCode = Field(
        default="DRAFT", description="Local lifecycle DRAFT, EXPORTED or DISCARDED."
    )


class ExamReport(BaseModel):
    """One immutable version of an exam report exported to Blue Ridge Animal Shelter."""

    exam_report_id: str = Field(description="Report business ID, stable across same-event corrections and voids.")
    version: int = Field(ge=1, description="Report version; the highest version under the ID is current.")
    exam_request_id: str = Field(description="Received request business ID that authorized the exam.")
    exam_request_version: int = Field(ge=1, description="The exact request version examined.")
    animal_id: str = Field(description="Must equal the animal of the named request version.")
    exam_at: str = Field(description="ISO 8601 UTC clinical event time; preserved across corrections.")
    procedures: List[ProcedureCode] = Field(
        default_factory=list, description="Performed and authorized procedures; may be empty."
    )
    findings: FindingCode = Field(description="Clinical finding category: HEALTHY, NEEDS_TREATMENT or UNFIT.")
    weight_lb: float = Field(gt=0, description="Measured exam weight in decimal pounds.")
    fit_for_adoption: bool = Field(description="Clinical opinion only; not adoption approval or custody.")
    status: StatusCode = Field(description="Record validity ACTIVE or VOID; VOID is terminal for the business ID.")
    source_draft_id: str = Field(
        default="", description="Internal local link to the draft that produced this version; not returned publicly."
    )


_OPENING_REQUESTS = {
    "EXR-2026-0016#v1": ReceivedExamRequest(
        exam_request_id="EXR-2026-0016",
        version=1,
        animal_id="ANI-2026-0175",
        shelter_id="BRAS",
        species="DOG",
        requested_services=["SPAY_NEUTER", "HEALTH_CERTIFICATE"],
        bite_quarantine=False,
        requested_at="2026-06-15T12:45:00Z",
        priority="ROUTINE",
        status="ACTIVE",
    )
}


def _opening_exam_requests() -> Dict[str, ReceivedExamRequest]:
    return {key: row.model_copy(deep=True) for key, row in _OPENING_REQUESTS.items()}


class MainModel(BaseModel):
    """Complete French Broad Veterinary Clinic console state."""

    current_time: str = Field(
        default="2026-06-15T13:00:00+00:00",
        description="Current instant as an ISO 8601 UTC timestamp; the runtime advances it.",
    )
    exam_requests: Dict[str, ReceivedExamRequest] = Field(
        default_factory=_opening_exam_requests,
        description="Received BRAS exam request versions keyed by '<exam_request_id>#v<version>'.",
    )
    exam_drafts: Dict[str, ExamDraft] = Field(
        default_factory=dict,
        description="Local clinical encounter drafts keyed by draft_id.",
    )
    exam_reports: Dict[str, ExamReport] = Field(
        default_factory=dict,
        description="Exported exam report versions keyed by '<exam_report_id>#v<version>'.",
    )


DATABASE_SCHEMA = [ReceivedExamRequest, ExamDraft, ExamReport, MainModel]

AUTHORING_POLICY = {
    "seed": ["/exam_requests", "/exam_drafts", "/exam_reports"],
    "advance": [],
    "protected": [],
}


def _authoring_clinical(label: str, kind: str, request: dict, exam_at, weight_lb, procedures, sex, notes) -> None:
    moment = _parse_utc(exam_at, "exam_at")
    requested = _parse_utc(request.get("requested_at"), "requested_at")
    if moment < requested:
        raise _Refusal(
            "invalid_time",
            "{} {!r} exam_at {!r} precedes exam request {!r} v{} requested_at {!r}; use an exam_at at or "
            "after the request time.".format(
                kind, label, exam_at, request.get("exam_request_id"), request.get("version"),
                request.get("requested_at"),
            ),
            "exam_at",
        )
    if not _is_number(weight_lb) or not math.isfinite(float(weight_lb)) or float(weight_lb) <= 0.0:
        raise _Refusal(
            "invalid_weight",
            "{} {!r} weight_lb must be a finite number greater than zero; got {!r}.".format(
                kind, label, weight_lb
            ),
            "weight_lb",
        )
    procs = _require_code_list(procedures, PROCEDURE_CODES, "procedures")
    problem = _unauthorized(request.get("requested_services") or [], procs, sex)
    if problem:
        raise _Refusal("unauthorized_procedure", "{} {!r}: {}.".format(kind, label, problem), "procedures")
    if not isinstance(notes, str) or not notes.strip():
        raise _Refusal(
            "invalid_notes",
            "{} {!r} clinical_notes must be a non-empty narrative string.".format(kind, label),
            "clinical_notes",
        )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of clinic state (read-only check)."""
    if mode not in ("seed", "advance"):
        raise ValueError("unknown authoring mode {!r}; expected 'seed' or 'advance'".format(mode))

    requests_after = after.get("exam_requests") or {}
    drafts_after = after.get("exam_drafts") or {}
    reports_after = after.get("exam_reports") or {}

    index: Dict[tuple, dict] = {}
    for key, row in requests_after.items():
        if not isinstance(row, dict):
            raise ValueError("exam_requests[{!r}] must be an exam request object.".format(key))
        expected = _version_key(row.get("exam_request_id"), row.get("version"))
        if key != expected:
            raise ValueError(
                "exam_requests[{!r}] must be keyed by {!r} (business ID plus version).".format(key, expected)
            )
        index[(row.get("exam_request_id"), row.get("version"))] = row

    for key, draft in drafts_after.items():
        if not isinstance(draft, dict):
            raise ValueError("exam_drafts[{!r}] must be an exam draft object.".format(key))
        if key != draft.get("draft_id"):
            raise ValueError(
                "exam_drafts[{!r}] must be keyed by draft_id {!r}.".format(key, draft.get("draft_id"))
            )
        ident = (draft.get("exam_request_id"), draft.get("exam_request_version"))
        request = index.get(ident)
        if request is None:
            raise ValueError(
                "exam draft {!r} names exam request {!r} version {!r}, which was never received; import that "
                "wire first.".format(key, ident[0], ident[1])
            )
        if draft.get("animal_id") != request.get("animal_id"):
            raise ValueError(
                "exam draft {!r} animal_id {!r} must equal exam request {!r} v{} animal_id {!r}.".format(
                    key, draft.get("animal_id"), ident[0], ident[1], request.get("animal_id")
                )
            )
        if draft.get("mode") in ("CORRECTION", "VOID") and not draft.get("exam_report_id"):
            raise ValueError(
                "exam draft {!r} in mode {!r} must name the exam_report_id it revises.".format(
                    key, draft.get("mode")
                )
            )
        if draft.get("mode") in ("NEW", "CORRECTION"):
            _authoring_clinical(
                key, "exam draft", request, draft.get("exam_at"), draft.get("weight_lb"),
                draft.get("procedures") or [], draft.get("sex"), draft.get("clinical_notes"),
            )

    for key, report in reports_after.items():
        if not isinstance(report, dict):
            raise ValueError("exam_reports[{!r}] must be an exam report object.".format(key))
        expected = _version_key(report.get("exam_report_id"), report.get("version"))
        if key != expected:
            raise ValueError(
                "exam_reports[{!r}] must be keyed by {!r} (business ID plus version).".format(key, expected)
            )
        ident = (report.get("exam_request_id"), report.get("exam_request_version"))
        request = index.get(ident)
        if request is None:
            raise ValueError(
                "exam report {!r} names exam request {!r} version {!r}, which was never received.".format(
                    key, ident[0], ident[1]
                )
            )
        if report.get("animal_id") != request.get("animal_id"):
            raise ValueError(
                "exam report {!r} animal_id {!r} must equal exam request {!r} v{} animal_id {!r}.".format(
                    key, report.get("animal_id"), ident[0], ident[1], request.get("animal_id")
                )
            )
        if _parse_utc(report.get("exam_at"), "exam_at") < _parse_utc(request.get("requested_at"), "requested_at"):
            raise ValueError(
                "exam report {!r} exam_at {!r} precedes exam request {!r} v{} requested_at {!r}; use an exam_at "
                "at or after the request time.".format(
                    key, report.get("exam_at"), ident[0], ident[1], request.get("requested_at")
                )
            )
        if not _is_number(report.get("weight_lb")) or float(report.get("weight_lb")) <= 0.0:
            raise ValueError(
                "exam report {!r} weight_lb must be a finite number greater than zero.".format(key)
            )
        source = drafts_after.get(report.get("source_draft_id")) or {}
        problem = _unauthorized(
            request.get("requested_services") or [],
            report.get("procedures") or [],
            source.get("sex") if isinstance(source, dict) and source else None,
        )
        if problem:
            raise ValueError("exam report {!r}: {}.".format(key, problem))
        if isinstance(source, dict) and source:
            if _parse_utc(report.get("exam_at"), "exam_at") != _parse_utc(source.get("exam_at"), "exam_at"):
                raise ValueError(
                    "exam report {!r} exam_at {!r} must match source draft {!r} exam_at {!r}.".format(
                        key, report.get("exam_at"), source.get("draft_id"), source.get("exam_at")
                    )
                )
            if report.get("animal_id") != source.get("animal_id"):
                raise ValueError(
                    "exam report {!r} animal_id {!r} must match source draft {!r} animal_id {!r}.".format(
                        key, report.get("animal_id"), source.get("draft_id"), source.get("animal_id")
                    )
                )

    if mode == "seed":
        for collection in ("exam_requests", "exam_reports"):
            before_rows = before.get(collection) or {}
            after_rows = after.get(collection) or {}
            for key, row in before_rows.items():
                if row is None:
                    continue
                if after_rows.get(key) != row:
                    raise ValueError(
                        "seed may not rewrite committed {} version {!r}; import or export a new version "
                        "instead.".format(collection, key)
                    )


# -------------------------------------------------------------- environment
class FrenchBroadVetClinic:
    """Shelter veterinarian's clinical console for Blue Ridge Animal Shelter."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------- internal
    def _request_versions(self, exam_request_id: str) -> List[ReceivedExamRequest]:
        rows = [r for r in self.config.exam_requests.values() if r.exam_request_id == exam_request_id]
        return sorted(rows, key=lambda r: r.version)

    def _request(self, exam_request_id, version=None) -> Optional[ReceivedExamRequest]:
        rows = self._request_versions(exam_request_id) if isinstance(exam_request_id, str) else []
        if not rows:
            return None
        if version is None:
            return rows[-1]
        for row in rows:
            if row.version == version:
                return row
        return None

    def _report_versions(self, exam_report_id: str) -> List[ExamReport]:
        rows = [r for r in self.config.exam_reports.values() if r.exam_report_id == exam_report_id]
        return sorted(rows, key=lambda r: r.version)

    def _report(self, exam_report_id, version=None) -> Optional[ExamReport]:
        rows = self._report_versions(exam_report_id) if isinstance(exam_report_id, str) else []
        if not rows:
            return None
        if version is None:
            return rows[-1]
        for row in rows:
            if row.version == version:
                return row
        return None

    def _pending_draft_for_report(self, exam_report_id: str) -> Optional[ExamDraft]:
        for draft in self.config.exam_drafts.values():
            if draft.exam_report_id == exam_report_id and draft.draft_status == "DRAFT":
                return draft
        return None

    def _alloc_draft_id(self) -> str:
        prefix = "DRF-{}-".format(_ny_year(self.config.current_time))
        pattern = re.compile("^" + re.escape(prefix) + r"(\d+)$")
        next_number = 1
        for existing in self.config.exam_drafts.keys():
            match = pattern.match(existing)
            if match:
                next_number = max(next_number, int(match.group(1)) + 1)
        while "{}{:04d}".format(prefix, next_number) in self.config.exam_drafts:
            next_number += 1
        return "{}{:04d}".format(prefix, next_number)

    def _alloc_report_id(self) -> str:
        prefix = "EXRPT-{}-".format(_ny_year(self.config.current_time))
        pattern = re.compile("^" + re.escape(prefix) + r"(\d+)$")
        used = set()
        next_number = 1
        for row in self.config.exam_reports.values():
            used.add(row.exam_report_id)
        for existing in used:
            match = pattern.match(existing)
            if match:
                next_number = max(next_number, int(match.group(1)) + 1)
        while "{}{:04d}".format(prefix, next_number) in used:
            next_number += 1
        return "{}{:04d}".format(prefix, next_number)

    def _check_clinical(self, request: ReceivedExamRequest, exam_at, weight_lb, procedures, sex, clinical_notes):
        procs = _require_code_list(procedures, PROCEDURE_CODES, "procedures")
        moment = _parse_utc(exam_at, "exam_at")
        requested = _parse_utc(request.requested_at, "requested_at")
        if moment < requested:
            raise _Refusal(
                "invalid_time",
                "exam_at {!r} must not precede exam request {!r} v{} requested_at {!r}.".format(
                    exam_at, request.exam_request_id, request.version, request.requested_at
                ),
                "exam_at",
            )
        if moment > _parse_utc(self.config.current_time, "current_time"):
            raise _Refusal(
                "invalid_time",
                "exam_at {!r} must not be after the current time {!r}.".format(exam_at, self.config.current_time),
                "exam_at",
            )
        if not _is_number(weight_lb) or not math.isfinite(float(weight_lb)) or float(weight_lb) <= 0.0:
            raise _Refusal(
                "invalid_weight",
                "weight_lb must be a finite number greater than zero; got {!r}.".format(weight_lb),
                "weight_lb",
            )
        if not isinstance(sex, str) or sex not in SEX_CODES:
            raise _Refusal(
                "invalid_code", "sex must be one of {}; got {!r}.".format(list(SEX_CODES), sex), "sex"
            )
        problem = _unauthorized(request.requested_services, procs, sex)
        if problem:
            raise _Refusal("unauthorized_procedure", problem + ".", "procedures")
        if not isinstance(clinical_notes, str) or not clinical_notes.strip():
            raise _Refusal(
                "invalid_notes", "clinical_notes must be a non-empty clinical narrative.", "clinical_notes"
            )
        return procs

    # ------------------------------------------------------------- handoff in
    @tool
    def import_exam_request(
        self,
        exam_request_id: str,
        version: int,
        animal_id: str,
        shelter_id: str,
        species: SpeciesCode,
        requested_services: List[ServiceCode],
        bite_quarantine: bool,
        requested_at: str,
        priority: PriorityCode,
        status: StatusCode,
    ) -> dict:
        """Receive Blue Ridge Animal Shelter's exact versioned ExamRequest wire.

        This is the only way the clinic receives authority to examine an animal. Every wire
        value is stored verbatim; the highest received version becomes current and prior
        versions stay readable. A higher version may change requested_services, priority,
        bite_quarantine or set status VOID, but must preserve animal_id, species, shelter_id
        and requested_at. No draft or report is created.

        Args:
            exam_request_id: Business ID from the BRAS wire; stable across versions.
            version: Wire version, an integer starting at 1.
            animal_id: Opaque animal business ID from the wire.
            shelter_id: Authorizing shelter; must be BRAS for this handoff.
            species: DOG, CAT, OTHER or BAT.
            requested_services: Array of SPAY_NEUTER, VACCINATION, HEALTH_CERTIFICATE, DENTAL,
                TREATMENT; may be empty.
            bite_quarantine: Imported clinical context only; no clinic tool alters quarantine.
            requested_at: ISO 8601 UTC request event time, e.g. 2026-06-15T12:45:00Z.
            priority: ROUTINE or PRIORITY.
            status: ACTIVE or VOID; VOID retires the request business ID.

        Returns:
            The stored wire record with every wire key, or an error object when the wire is
            invalid, stale, a duplicate, or would resurrect a VOID request.
        """
        try:
            _require_str(exam_request_id, "exam_request_id")
            if not _is_int(version) or version < 1:
                raise _Refusal("invalid_request", "version must be an integer starting at 1.", "version")
            _require_str(animal_id, "animal_id")
            if shelter_id != "BRAS":
                raise _Refusal(
                    "invalid_shelter",
                    "shelter_id must be BRAS for this handoff; got {!r}.".format(shelter_id),
                    "shelter_id",
                )
            _require_code(species, SPECIES_CODES, "species")
            services = _require_code_list(requested_services, SERVICE_CODES, "requested_services")
            if not isinstance(bite_quarantine, bool):
                raise _Refusal(
                    "invalid_field", "bite_quarantine must be a JSON boolean.", "bite_quarantine"
                )
            _parse_utc(requested_at, "requested_at")
            _require_code(priority, PRIORITY_CODES, "priority")
            _require_code(status, STATUS_CODES, "status")

            key = _version_key(exam_request_id, version)
            try:
                candidate = ReceivedExamRequest(
                    exam_request_id=exam_request_id,
                    version=version,
                    animal_id=animal_id,
                    shelter_id=shelter_id,
                    species=species,
                    requested_services=services,
                    bite_quarantine=bite_quarantine,
                    requested_at=requested_at,
                    priority=priority,
                    status=status,
                )
            except Exception as exc:  # pydantic validation of the wire record
                raise _Refusal("invalid_request", "exam request wire is invalid: {}".format(exc))

            existing = self.config.exam_requests.get(key)
            if existing is not None:
                if _request_wire(existing) == _request_wire(candidate):
                    raise _Refusal(
                        "duplicate_import",
                        "exam request {!r} version {} was already imported with these values.".format(
                            exam_request_id, version
                        ),
                        "version",
                    )
                raise _Refusal(
                    "version_conflict",
                    "exam request {!r} version {} already exists with different values; bytes for one "
                    "ID and version cannot differ.".format(exam_request_id, version),
                    "version",
                )

            versions = self._request_versions(exam_request_id)
            if versions:
                current = versions[-1]
                if version < current.version:
                    raise _Refusal(
                        "stale_version",
                        "exam request {!r} version {} is lower than the current received version {}; a lower "
                        "version never becomes current.".format(exam_request_id, version, current.version),
                        "version",
                    )
                if current.status == "VOID":
                    raise _Refusal(
                        "void_request",
                        "exam request {!r} version {} is VOID; a later version would be invalid resurrection. "
                        "A fresh exam_request_id is required.".format(exam_request_id, current.version),
                        "version",
                    )
                first = versions[0]
                for field_name in ("animal_id", "species", "shelter_id", "requested_at"):
                    if getattr(candidate, field_name) != getattr(first, field_name):
                        raise _Refusal(
                            "identity_change",
                            "exam request {!r} version {} changes {} to {!r}; the received value {!r} is not "
                            "repairable in place. Void the request and issue a fresh exam_request_id.".format(
                                exam_request_id, version, field_name,
                                getattr(candidate, field_name), getattr(first, field_name),
                            ),
                            field_name,
                        )

            self.config.exam_requests[key] = candidate
            return _request_wire(candidate)
        except _Refusal as exc:
            return _error(exc)

    # ------------------------------------------------------------ read tools
    @tool
    def get_exam_request(self, exam_request_id: str, version: Optional[int] = None) -> dict:
        """Read one received ExamRequest version by business ID.

        Use it to confirm the exact version, animal, authorized services and status before
        drafting or correcting a report.

        Args:
            exam_request_id: Business ID to read; discover IDs with list_exam_requests.
            version: Specific version to read, including superseded or VOID versions; omit for
                the current highest received version.

        Returns:
            The stored wire record with every wire key plus is_current, or an error object when
            the ID or version was never received.
        """
        try:
            _require_str(exam_request_id, "exam_request_id")
            current = self._request(exam_request_id)
            if current is None:
                raise _Refusal(
                    "not_found",
                    "No exam request {!r} was received; discover IDs with list_exam_requests.".format(
                        exam_request_id
                    ),
                    "exam_request_id",
                )
            if version is None:
                row = current
            else:
                if not _is_int(version) or version < 1:
                    raise _Refusal("invalid_field", "version must be an integer starting at 1.", "version")
                row = self._request(exam_request_id, version)
                if row is None:
                    raise _Refusal(
                        "not_found",
                        "Exam request {!r} version {} was never received; received versions are {}.".format(
                            exam_request_id, version,
                            [r.version for r in self._request_versions(exam_request_id)],
                        ),
                        "version",
                    )
            payload = _request_wire(row)
            payload["is_current"] = row.version == current.version
            return payload
        except _Refusal as exc:
            return _error(exc)

    @tool
    def list_exam_requests(
        self,
        exam_request_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[StatusCode] = None,
    ) -> dict:
        """List received ExamRequest versions for discovery and history.

        Every matching version is returned, including superseded and VOID versions, in
        business-ID then version order.

        Args:
            exam_request_id: Optional exact business ID filter.
            animal_id: Optional exact animal business ID filter.
            status: Optional ACTIVE or VOID filter; any other value is refused.

        Returns:
            An object with an exam_requests array of wire records plus is_current each; an
            unknown filter value yields an empty array.
        """
        try:
            if status is not None:
                if not isinstance(status, str) or status not in STATUS_CODES:
                    raise _Refusal(
                        "invalid_filter",
                        "The status filter must be ACTIVE or VOID; got {!r}.".format(status),
                        "status",
                    )
            if exam_request_id is not None:
                _require_str(exam_request_id, "exam_request_id")
            if animal_id is not None:
                _require_str(animal_id, "animal_id")
            rows = sorted(
                self.config.exam_requests.values(),
                key=lambda r: (r.exam_request_id, r.version),
            )
            current_versions = {
                rid: self._request(rid).version for rid in {r.exam_request_id for r in rows}
            }
            result = []
            for row in rows:
                if exam_request_id is not None and row.exam_request_id != exam_request_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if status is not None and row.status != status:
                    continue
                payload = _request_wire(row)
                payload["is_current"] = row.version == current_versions.get(row.exam_request_id)
                result.append(payload)
            return {"exam_requests": result}
        except _Refusal as exc:
            return _error(exc)

    @tool
    def get_exam_report(self, exam_report_id: str, version: Optional[int] = None) -> dict:
        """Read one exported ExamReport version by business ID.

        Use it to confirm the current report, its authorizing request version and its status
        before preparing a correction or void.

        Args:
            exam_report_id: Report business ID; discover IDs with list_exam_reports.
            version: Specific version to read, including superseded or VOID versions; omit for
                the current highest version.

        Returns:
            The exported wire record with every wire key plus is_current, or an error object
            when the ID or version does not exist.
        """
        try:
            _require_str(exam_report_id, "exam_report_id")
            current = self._report(exam_report_id)
            if current is None:
                raise _Refusal(
                    "not_found",
                    "No exam report {!r} exists; discover report IDs with list_exam_reports.".format(
                        exam_report_id
                    ),
                    "exam_report_id",
                )
            if version is None:
                row = current
            else:
                if not _is_int(version) or version < 1:
                    raise _Refusal("invalid_field", "version must be an integer starting at 1.", "version")
                row = self._report(exam_report_id, version)
                if row is None:
                    raise _Refusal(
                        "not_found",
                        "Exam report {!r} version {} was never exported; exported versions are {}.".format(
                            exam_report_id, version,
                            [r.version for r in self._report_versions(exam_report_id)],
                        ),
                        "version",
                    )
            payload = _report_wire(row)
            payload["is_current"] = row.version == current.version
            return payload
        except _Refusal as exc:
            return _error(exc)

    @tool
    def list_exam_reports(
        self,
        exam_report_id: Optional[str] = None,
        exam_request_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[StatusCode] = None,
    ) -> dict:
        """List exported ExamReport versions for discovery and history.

        Every matching version is returned, including superseded ACTIVE versions and VOID
        versions, in report-ID then version order.

        Args:
            exam_report_id: Optional exact report business ID filter.
            exam_request_id: Optional request business ID filter.
            animal_id: Optional animal business ID filter.
            status: Optional ACTIVE or VOID filter; any other value is refused.

        Returns:
            An object with an exam_reports array of wire records plus is_current each; an
            unknown filter value yields an empty array.
        """
        try:
            if status is not None:
                if not isinstance(status, str) or status not in STATUS_CODES:
                    raise _Refusal(
                        "invalid_filter",
                        "The status filter must be ACTIVE or VOID; got {!r}.".format(status),
                        "status",
                    )
            for name, value in (
                ("exam_report_id", exam_report_id),
                ("exam_request_id", exam_request_id),
                ("animal_id", animal_id),
            ):
                if value is not None:
                    _require_str(value, name)
            rows = sorted(
                self.config.exam_reports.values(),
                key=lambda r: (r.exam_report_id, r.version),
            )
            current_versions = {
                rid: self._report(rid).version for rid in {r.exam_report_id for r in rows}
            }
            result = []
            for row in rows:
                if exam_report_id is not None and row.exam_report_id != exam_report_id:
                    continue
                if exam_request_id is not None and row.exam_request_id != exam_request_id:
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if status is not None and row.status != status:
                    continue
                payload = _report_wire(row)
                payload["is_current"] = row.version == current_versions.get(row.exam_report_id)
                result.append(payload)
            return {"exam_reports": result}
        except _Refusal as exc:
            return _error(exc)

    @tool
    def list_exam_drafts(
        self,
        draft_id: Optional[str] = None,
        exam_report_id: Optional[str] = None,
        exam_request_id: Optional[str] = None,
        mode: Optional[DraftModeCode] = None,
        draft_status: Optional[DraftStatusCode] = None,
    ) -> dict:
        """List local ExamDraft records for discovery and readback.

        Includes the local-only clinical sex and narrative that never travel on the wire, and
        shows whether each draft is DRAFT, EXPORTED or DISCARDED.

        Args:
            draft_id: Optional exact local draft ID filter.
            exam_report_id: Optional target report business ID filter.
            exam_request_id: Optional request business ID filter.
            mode: Optional NEW, CORRECTION or VOID filter; other values are refused.
            draft_status: Optional DRAFT, EXPORTED or DISCARDED filter; other values are refused.

        Returns:
            An object with an exam_drafts array of full local draft records in draft_id order;
            unknown filter values yield an empty array.
        """
        try:
            if mode is not None:
                if not isinstance(mode, str) or mode not in DRAFT_MODES:
                    raise _Refusal(
                        "invalid_filter",
                        "The mode filter must be NEW, CORRECTION or VOID; got {!r}.".format(mode),
                        "mode",
                    )
            if draft_status is not None:
                if not isinstance(draft_status, str) or draft_status not in DRAFT_STATUSES:
                    raise _Refusal(
                        "invalid_filter",
                        "The draft_status filter must be DRAFT, EXPORTED or DISCARDED; got {!r}.".format(
                            draft_status
                        ),
                        "draft_status",
                    )
            for name, value in (
                ("draft_id", draft_id),
                ("exam_report_id", exam_report_id),
                ("exam_request_id", exam_request_id),
            ):
                if value is not None:
                    _require_str(value, name)
            rows = sorted(self.config.exam_drafts.values(), key=lambda d: d.draft_id)
            result = []
            for row in rows:
                if draft_id is not None and row.draft_id != draft_id:
                    continue
                if exam_report_id is not None and row.exam_report_id != exam_report_id:
                    continue
                if exam_request_id is not None and row.exam_request_id != exam_request_id:
                    continue
                if mode is not None and row.mode != mode:
                    continue
                if draft_status is not None and row.draft_status != draft_status:
                    continue
                result.append(row.model_dump())
            return {"exam_drafts": result}
        except _Refusal as exc:
            return _error(exc)

    # ---------------------------------------------------- local draft writers
    @tool
    def create_exam_draft(
        self,
        exam_request_id: str,
        exam_request_version: int,
        exam_at: str,
        weight_lb: float,
        sex: SexCode,
        procedures: List[ProcedureCode],
        findings: FindingCode,
        fit_for_adoption: bool,
        clinical_notes: str,
    ) -> dict:
        """Record a local clinical encounter against the current ACTIVE exam request version.

        The draft is the editable source of a later exam report; it is not a peer record until
        exported. animal_id is derived from the named request version. Procedures must be
        authorized by that version: SPAY_NEUTER becomes SPAY for FEMALE or NEUTER for MALE, and
        HEALTH_CERTIFICATE never becomes a procedure.

        Args:
            exam_request_id: Received request business ID; source is get_exam_request or
                list_exam_requests.
            exam_request_version: The current highest received ACTIVE request version being
                examined.
            exam_at: ISO 8601 UTC clinical event time, at or after requested_at and not after
                the current time.
            weight_lb: Measured exam weight in decimal pounds, greater than zero.
            sex: Local clinical sex MALE, FEMALE or UNKNOWN, needed to validate SPAY versus
                NEUTER.
            procedures: Array of SPAY, NEUTER, VACCINATION, DENTAL, TREATMENT; may be empty and
                must be authorized by the examined request version.
            findings: HEALTHY, NEEDS_TREATMENT or UNFIT.
            fit_for_adoption: Clinical opinion only, independent of findings.
            clinical_notes: Non-empty local clinical narrative for the medical record.

        Returns:
            The full local draft record including draft_id and draft_status DRAFT, or an error
            object when the request version is missing, not current, not ACTIVE, or the clinical
            values are invalid.
        """
        try:
            _require_str(exam_request_id, "exam_request_id")
            if not _is_int(exam_request_version) or exam_request_version < 1:
                raise _Refusal(
                    "invalid_field",
                    "exam_request_version must be an integer starting at 1.",
                    "exam_request_version",
                )
            current = self._request(exam_request_id)
            if current is None:
                raise _Refusal(
                    "not_found",
                    "No exam request {!r} was received; import the BRAS wire first.".format(exam_request_id),
                    "exam_request_id",
                )
            if exam_request_version != current.version:
                raise _Refusal(
                    "stale_request",
                    "Exam request {!r} current received version is {}; create the exam against that "
                    "version.".format(exam_request_id, current.version),
                    "exam_request_version",
                )
            if current.status != "ACTIVE":
                raise _Refusal(
                    "void_request",
                    "Exam request {!r} v{} is VOID and cannot authorize an exam.".format(
                        exam_request_id, current.version
                    ),
                    "exam_request_version",
                )
            procs = self._check_clinical(current, exam_at, weight_lb, procedures, sex, clinical_notes)
            _require_code(findings, FINDING_CODES, "findings")
            if not isinstance(fit_for_adoption, bool):
                raise _Refusal(
                    "invalid_field", "fit_for_adoption must be a JSON boolean.", "fit_for_adoption"
                )
            draft = ExamDraft(
                draft_id=self._alloc_draft_id(),
                mode="NEW",
                exam_report_id=None,
                base_report_version=None,
                exam_request_id=current.exam_request_id,
                exam_request_version=current.version,
                animal_id=current.animal_id,
                exam_at=exam_at,
                procedures=procs,
                findings=findings,
                weight_lb=float(weight_lb),
                fit_for_adoption=fit_for_adoption,
                sex=sex,
                clinical_notes=clinical_notes,
                draft_status="DRAFT",
            )
            self.config.exam_drafts[draft.draft_id] = draft
            return draft.model_dump()
        except _Refusal as exc:
            return _error(exc)

    @tool
    def update_exam_draft(
        self,
        draft_id: str,
        exam_at: Optional[str] = None,
        weight_lb: Optional[float] = None,
        sex: Optional[SexCode] = None,
        procedures: Optional[List[ProcedureCode]] = None,
        findings: Optional[FindingCode] = None,
        fit_for_adoption: Optional[bool] = None,
        clinical_notes: Optional[str] = None,
    ) -> dict:
        """Edit an unsent NEW or CORRECTION draft; nothing is sent to Blue Ridge Animal Shelter.

        Only a draft with draft_status DRAFT and mode NEW or CORRECTION may be edited. NEW
        drafts may change exam_at; CORRECTION drafts must preserve the exam_at of the exported
        report. The resulting draft is revalidated against the request version it names.

        Args:
            draft_id: Local draft identifier returned by a create tool.
            exam_at: New ISO 8601 UTC clinical event time; allowed only for NEW drafts.
            weight_lb: New measured weight in decimal pounds, greater than zero.
            sex: New local clinical sex MALE, FEMALE or UNKNOWN.
            procedures: New array of SPAY, NEUTER, VACCINATION, DENTAL, TREATMENT; may be empty.
            findings: New finding HEALTHY, NEEDS_TREATMENT or UNFIT.
            fit_for_adoption: New clinical fit opinion.
            clinical_notes: New non-empty local narrative.

        Returns:
            The updated full local draft record, or an error object when the draft is missing,
            not editable, or the resulting values are invalid.
        """
        try:
            _require_str(draft_id, "draft_id")
            supplied = [
                exam_at, weight_lb, sex, procedures, findings, fit_for_adoption, clinical_notes
            ]
            if all(value is None for value in supplied):
                raise _Refusal(
                    "invalid_update",
                    "Supply at least one editable field: exam_at, weight_lb, sex, procedures, findings, "
                    "fit_for_adoption or clinical_notes.",
                    "draft_id",
                )
            draft = self.config.exam_drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "not_found",
                    "No exam draft {!r} exists; discover draft IDs with list_exam_drafts.".format(draft_id),
                    "draft_id",
                )
            if draft.draft_status != "DRAFT":
                raise _Refusal(
                    "invalid_draft_state",
                    "Exam draft {!r} is {} and can no longer be edited.".format(draft_id, draft.draft_status),
                    "draft_id",
                )
            if draft.mode not in ("NEW", "CORRECTION"):
                raise _Refusal(
                    "invalid_draft_state",
                    "Exam draft {!r} is mode {} and is fixed; only NEW and CORRECTION drafts are "
                    "editable.".format(draft_id, draft.mode),
                    "draft_id",
                )
            request = self._request(draft.exam_request_id, draft.exam_request_version)
            if request is None:
                raise _Refusal(
                    "not_found",
                    "Exam draft {!r} names exam request {!r} version {}, which is not in received "
                    "history.".format(draft_id, draft.exam_request_id, draft.exam_request_version),
                    "exam_request_version",
                )

            new_exam_at = draft.exam_at if exam_at is None else exam_at
            if draft.mode == "CORRECTION" and exam_at is not None:
                if _parse_utc(exam_at, "exam_at") != _parse_utc(draft.exam_at, "exam_at"):
                    raise _Refusal(
                        "invalid_update",
                        "A same-event correction must preserve exam_at {!r}; to change the event time, void "
                        "the current report and export a fresh exam_report_id.".format(draft.exam_at),
                        "exam_at",
                    )
            new_weight = draft.weight_lb if weight_lb is None else weight_lb
            new_sex = draft.sex if sex is None else sex
            new_procedures = list(draft.procedures) if procedures is None else procedures
            new_findings = draft.findings if findings is None else findings
            new_fit = draft.fit_for_adoption if fit_for_adoption is None else fit_for_adoption
            new_notes = draft.clinical_notes if clinical_notes is None else clinical_notes

            procs = self._check_clinical(
                request, new_exam_at, new_weight, new_procedures, new_sex, new_notes
            )
            _require_code(new_findings, FINDING_CODES, "findings")
            if not isinstance(new_fit, bool):
                raise _Refusal(
                    "invalid_field", "fit_for_adoption must be a JSON boolean.", "fit_for_adoption"
                )

            updated = draft.model_copy(
                update={
                    "exam_at": new_exam_at,
                    "weight_lb": float(new_weight),
                    "sex": new_sex,
                    "procedures": procs,
                    "findings": new_findings,
                    "fit_for_adoption": new_fit,
                    "clinical_notes": new_notes,
                }
            )
            self.config.exam_drafts[draft_id] = updated
            return updated.model_dump()
        except _Refusal as exc:
            return _error(exc)

    @tool
    def discard_exam_draft(self, draft_id: str) -> dict:
        """Discard an unsent draft without creating or correcting any wire record.

        Only a DRAFT may be discarded; all local values stay readable with draft_status
        DISCARDED and nothing is sent to Blue Ridge Animal Shelter.

        Args:
            draft_id: Local draft identifier returned by a create tool.

        Returns:
            The full local draft record with draft_status DISCARDED, or an error object when the
            draft is missing, exported or already discarded.
        """
        try:
            _require_str(draft_id, "draft_id")
            draft = self.config.exam_drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "not_found",
                    "No exam draft {!r} exists; discover draft IDs with list_exam_drafts.".format(draft_id),
                    "draft_id",
                )
            if draft.draft_status != "DRAFT":
                raise _Refusal(
                    "invalid_draft_state",
                    "Exam draft {!r} is {}; only a DRAFT can be discarded.".format(
                        draft_id, draft.draft_status
                    ),
                    "draft_id",
                )
            discarded = draft.model_copy(update={"draft_status": "DISCARDED"})
            self.config.exam_drafts[draft_id] = discarded
            return discarded.model_dump()
        except _Refusal as exc:
            return _error(exc)

    # --------------------------------------------------- revision draft writers
    @tool
    def create_report_correction(
        self,
        exam_report_id: str,
        procedures: Optional[List[ProcedureCode]] = None,
        findings: Optional[FindingCode] = None,
        weight_lb: Optional[float] = None,
        fit_for_adoption: Optional[bool] = None,
        exam_request_version: Optional[int] = None,
        sex: Optional[SexCode] = None,
        clinical_notes: Optional[str] = None,
    ) -> dict:
        """Prepare a same-event correction to the current exported exam report.

        The report must exist with an ACTIVE current version and no pending draft. animal_id and
        exam_at are copied from the current report and cannot be changed here. The correction is
        exported later through export_exam_report as a higher ACTIVE version under the same
        exam_report_id; nothing is sent to Blue Ridge Animal Shelter by this call.

        Args:
            exam_report_id: Current report business ID; source is get_exam_report or
                list_exam_reports.
            procedures: Corrected array of SPAY, NEUTER, VACCINATION, DENTAL, TREATMENT; may be
                empty.
            findings: Corrected finding HEALTHY, NEEDS_TREATMENT or UNFIT.
            weight_lb: Corrected decimal-pound exam weight, greater than zero.
            fit_for_adoption: Corrected clinical fit opinion.
            exam_request_version: Corrected received request version actually examined; it must
                belong to the same animal and authorize the procedures.
            sex: Corrected local clinical sex MALE, FEMALE or UNKNOWN; defaults to the current
                report's clinical record.
            clinical_notes: Corrected non-empty local narrative; local only, not on the wire.

        Returns:
            The full CORRECTION draft with base_report_version set to the current report version,
            or an error object when the report is missing, VOID, already has a pending draft, or
            the proposed values are not authorizable.
        """
        try:
            _require_str(exam_report_id, "exam_report_id")
            supplied = [procedures, findings, weight_lb, fit_for_adoption, exam_request_version]
            if all(value is None for value in supplied):
                raise _Refusal(
                    "invalid_correction",
                    "Supply at least one wire-affecting change: procedures, findings, weight_lb, "
                    "fit_for_adoption or exam_request_version.",
                    "exam_report_id",
                )
            current = self._report(exam_report_id)
            if current is None:
                raise _Refusal(
                    "not_found",
                    "No exam report {!r} exists; discover report IDs with list_exam_reports.".format(
                        exam_report_id
                    ),
                    "exam_report_id",
                )
            if current.status != "ACTIVE":
                raise _Refusal(
                    "invalid_correction",
                    "Exam report {!r} current version {} is VOID; a VOID report ID is terminal. Export a "
                    "fresh exam_report_id instead.".format(exam_report_id, current.version),
                    "exam_report_id",
                )
            pending = self._pending_draft_for_report(exam_report_id)
            if pending is not None:
                raise _Refusal(
                    "pending_draft",
                    "Exam report {!r} already has pending draft {!r}; export or discard it first.".format(
                        exam_report_id, pending.draft_id
                    ),
                    "draft_id",
                )
            source = self.config.exam_drafts.get(current.source_draft_id)
            new_procedures = list(current.procedures) if procedures is None else procedures
            new_findings = current.findings if findings is None else findings
            new_weight = current.weight_lb if weight_lb is None else weight_lb
            new_fit = current.fit_for_adoption if fit_for_adoption is None else fit_for_adoption
            new_request_version = (
                current.exam_request_version if exam_request_version is None else exam_request_version
            )
            if not _is_int(new_request_version) or new_request_version < 1:
                raise _Refusal(
                    "invalid_field",
                    "exam_request_version must be an integer starting at 1.",
                    "exam_request_version",
                )
            new_sex = sex if sex is not None else (source.sex if source is not None else "UNKNOWN")
            if clinical_notes is not None:
                new_notes = clinical_notes
            elif source is not None:
                new_notes = source.clinical_notes
            else:
                new_notes = ""

            request = self._request(current.exam_request_id, new_request_version)
            if request is None:
                raise _Refusal(
                    "not_found",
                    "Exam request {!r} version {} was never received; received versions are {}".format(
                        current.exam_request_id, new_request_version,
                        [r.version for r in self._request_versions(current.exam_request_id)],
                    ),
                    "exam_request_version",
                )
            if request.animal_id != current.animal_id:
                raise _Refusal(
                    "animal_mismatch",
                    "Exam request {!r} v{} is for animal {!r} but report {!r} is for animal {!r}.".format(
                        request.exam_request_id, request.version, request.animal_id,
                        exam_report_id, current.animal_id,
                    ),
                    "exam_request_version",
                )
            procs = self._check_clinical(
                request, current.exam_at, new_weight, new_procedures, new_sex, new_notes
            )
            _require_code(new_findings, FINDING_CODES, "findings")
            if not isinstance(new_fit, bool):
                raise _Refusal(
                    "invalid_field", "fit_for_adoption must be a JSON boolean.", "fit_for_adoption"
                )

            draft = ExamDraft(
                draft_id=self._alloc_draft_id(),
                mode="CORRECTION",
                exam_report_id=current.exam_report_id,
                base_report_version=current.version,
                exam_request_id=current.exam_request_id,
                exam_request_version=request.version,
                animal_id=current.animal_id,
                exam_at=current.exam_at,
                procedures=procs,
                findings=new_findings,
                weight_lb=float(new_weight),
                fit_for_adoption=new_fit,
                sex=new_sex,
                clinical_notes=new_notes,
                draft_status="DRAFT",
            )
            self.config.exam_drafts[draft.draft_id] = draft
            return draft.model_dump()
        except _Refusal as exc:
            return _error(exc)

    @tool
    def create_report_void(self, exam_report_id: str) -> dict:
        """Prepare a VOID version for the current exported exam report.

        The report must exist with an ACTIVE current version and no pending draft. Every wire
        field is copied from the current report; the VOID is exported later through
        export_exam_report and permanently retires that exam_report_id. Nothing is sent to Blue
        Ridge Animal Shelter by this call.

        Args:
            exam_report_id: Current ACTIVE report business ID; source is get_exam_report or
                list_exam_reports.

        Returns:
            The full VOID draft with base_report_version set to the current report version, or an
            error object when the report is missing, already VOID, or already has a pending draft.
        """
        try:
            _require_str(exam_report_id, "exam_report_id")
            current = self._report(exam_report_id)
            if current is None:
                raise _Refusal(
                    "not_found",
                    "No exam report {!r} exists; discover report IDs with list_exam_reports.".format(
                        exam_report_id
                    ),
                    "exam_report_id",
                )
            if current.status != "ACTIVE":
                raise _Refusal(
                    "invalid_void",
                    "Exam report {!r} current version {} is already VOID; a VOID report ID is "
                    "terminal.".format(exam_report_id, current.version),
                    "exam_report_id",
                )
            pending = self._pending_draft_for_report(exam_report_id)
            if pending is not None:
                raise _Refusal(
                    "pending_draft",
                    "Exam report {!r} already has pending draft {!r}; export or discard it first.".format(
                        exam_report_id, pending.draft_id
                    ),
                    "draft_id",
                )
            source = self.config.exam_drafts.get(current.source_draft_id)
            draft = ExamDraft(
                draft_id=self._alloc_draft_id(),
                mode="VOID",
                exam_report_id=current.exam_report_id,
                base_report_version=current.version,
                exam_request_id=current.exam_request_id,
                exam_request_version=current.exam_request_version,
                animal_id=current.animal_id,
                exam_at=current.exam_at,
                procedures=list(current.procedures),
                findings=current.findings,
                weight_lb=current.weight_lb,
                fit_for_adoption=current.fit_for_adoption,
                sex=source.sex if source is not None else "UNKNOWN",
                clinical_notes=source.clinical_notes if source is not None else "",
                draft_status="DRAFT",
            )
            self.config.exam_drafts[draft.draft_id] = draft
            return draft.model_dump()
        except _Refusal as exc:
            return _error(exc)

    # ------------------------------------------------------------ handoff out
    @tool
    def export_exam_report(self, draft_id: str) -> dict:
        """Send a NEW, corrected or VOID ExamReport to Blue Ridge Animal Shelter.

        This is the only outbound report handoff. NEW allocates a fresh EXRPT-YYYY-NNNN and
        exports version 1 ACTIVE; CORRECTION adds a higher ACTIVE version under the same
        exam_report_id preserving exam_at and animal_id; VOID adds a higher VOID version that
        permanently retires the ID. The named exam_request_version must have been received for
        the same animal, have requested_at not after exam_at, and authorize every procedure.

        Args:
            draft_id: A DRAFT returned by create_exam_draft, create_report_correction or
                create_report_void.

        Returns:
            Exactly the exported wire keys (exam_report_id, version, exam_request_id,
            exam_request_version, animal_id, exam_at, procedures, findings, weight_lb,
            fit_for_adoption, status), or an error object; a refused export writes nothing.
        """
        try:
            _require_str(draft_id, "draft_id")
            draft = self.config.exam_drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "not_found",
                    "No exam draft {!r} exists; discover draft IDs with list_exam_drafts.".format(draft_id),
                    "draft_id",
                )
            if draft.draft_status != "DRAFT":
                raise _Refusal(
                    "invalid_draft_state",
                    "Exam draft {!r} is {}; only a DRAFT can be exported.".format(
                        draft_id, draft.draft_status
                    ),
                    "draft_id",
                )
            request = self._request(draft.exam_request_id, draft.exam_request_version)
            if request is None:
                raise _Refusal(
                    "not_found",
                    "Exam draft {!r} names exam request {!r} version {}, which was never received.".format(
                        draft_id, draft.exam_request_id, draft.exam_request_version
                    ),
                    "exam_request_version",
                )
            if request.animal_id != draft.animal_id:
                raise _Refusal(
                    "animal_mismatch",
                    "Exam request {!r} v{} is for animal {!r} but draft {!r} is for animal {!r}.".format(
                        request.exam_request_id, request.version, request.animal_id,
                        draft_id, draft.animal_id,
                    ),
                    "animal_id",
                )

            if draft.mode == "NEW":
                if draft.exam_report_id is not None or draft.base_report_version is not None:
                    raise _Refusal(
                        "invalid_draft_state",
                        "NEW draft {!r} must not carry an exam_report_id or base_report_version.".format(
                            draft_id
                        ),
                        "draft_id",
                    )
                procs = self._check_clinical(
                    request, draft.exam_at, draft.weight_lb, draft.procedures, draft.sex, draft.clinical_notes
                )
                report_id = self._alloc_report_id()
                key = _version_key(report_id, 1)
                if key in self.config.exam_reports:
                    raise _Refusal(
                        "duplicate_version",
                        "Exam report {!r} version 1 already exists; a fresh business ID is needed.".format(
                            report_id
                        ),
                        "exam_report_id",
                    )
                report = ExamReport(
                    exam_report_id=report_id,
                    version=1,
                    exam_request_id=request.exam_request_id,
                    exam_request_version=request.version,
                    animal_id=draft.animal_id,
                    exam_at=draft.exam_at,
                    procedures=procs,
                    findings=draft.findings,
                    weight_lb=float(draft.weight_lb),
                    fit_for_adoption=draft.fit_for_adoption,
                    status="ACTIVE",
                    source_draft_id=draft_id,
                )

            elif draft.mode == "CORRECTION":
                current = self._report(draft.exam_report_id)
                if current is None:
                    raise _Refusal(
                        "not_found",
                        "Correction draft {!r} targets exam report {!r}, which does not exist.".format(
                            draft_id, draft.exam_report_id
                        ),
                        "exam_report_id",
                    )
                if current.status != "ACTIVE":
                    raise _Refusal(
                        "invalid_correction",
                        "Exam report {!r} current version {} is VOID; a VOID report ID is terminal. Export a "
                        "fresh exam_report_id instead.".format(current.exam_report_id, current.version),
                        "exam_report_id",
                    )
                if draft.base_report_version != current.version:
                    raise _Refusal(
                        "stale_draft",
                        "Correction draft {!r} was prepared against version {} but report {!r} current "
                        "version is {}; prepare a new correction.".format(
                            draft_id, draft.base_report_version, current.exam_report_id, current.version
                        ),
                        "base_report_version",
                    )
                if draft.exam_request_id != current.exam_request_id:
                    raise _Refusal(
                        "invalid_correction",
                        "Correction draft {!r} names exam request {!r} but report {!r} was performed under "
                        "{!r}.".format(
                            draft_id, draft.exam_request_id, current.exam_report_id, current.exam_request_id
                        ),
                        "exam_request_id",
                    )
                if draft.animal_id != current.animal_id:
                    raise _Refusal(
                        "animal_mismatch",
                        "A same-event correction must preserve animal_id {!r}; to change the animal, void the "
                        "current report and export a fresh exam_report_id.".format(current.animal_id),
                        "animal_id",
                    )
                if _parse_utc(draft.exam_at, "exam_at") != _parse_utc(current.exam_at, "exam_at"):
                    raise _Refusal(
                        "invalid_correction",
                        "A same-event correction must preserve exam_at {!r}; to change the event time, void "
                        "the current report and export a fresh exam_report_id.".format(current.exam_at),
                        "exam_at",
                    )
                procs = self._check_clinical(
                    request, draft.exam_at, draft.weight_lb, draft.procedures, draft.sex, draft.clinical_notes
                )
                new_version = current.version + 1
                key = _version_key(current.exam_report_id, new_version)
                if key in self.config.exam_reports:
                    raise _Refusal(
                        "duplicate_version",
                        "Exam report {!r} version {} already exists.".format(
                            current.exam_report_id, new_version
                        ),
                        "exam_report_id",
                    )
                report = ExamReport(
                    exam_report_id=current.exam_report_id,
                    version=new_version,
                    exam_request_id=request.exam_request_id,
                    exam_request_version=request.version,
                    animal_id=current.animal_id,
                    exam_at=current.exam_at,
                    procedures=procs,
                    findings=draft.findings,
                    weight_lb=float(draft.weight_lb),
                    fit_for_adoption=draft.fit_for_adoption,
                    status="ACTIVE",
                    source_draft_id=draft_id,
                )

            elif draft.mode == "VOID":
                current = self._report(draft.exam_report_id)
                if current is None:
                    raise _Refusal(
                        "not_found",
                        "Void draft {!r} targets exam report {!r}, which does not exist.".format(
                            draft_id, draft.exam_report_id
                        ),
                        "exam_report_id",
                    )
                if current.status != "ACTIVE":
                    raise _Refusal(
                        "invalid_void",
                        "Exam report {!r} current version {} is already VOID; a VOID report ID cannot be "
                        "resurrected.".format(current.exam_report_id, current.version),
                        "exam_report_id",
                    )
                if draft.base_report_version != current.version:
                    raise _Refusal(
                        "stale_draft",
                        "Void draft {!r} was prepared against version {} but report {!r} current version is "
                        "{}; prepare a new void.".format(
                            draft_id, draft.base_report_version, current.exam_report_id, current.version
                        ),
                        "base_report_version",
                    )
                new_version = current.version + 1
                key = _version_key(current.exam_report_id, new_version)
                if key in self.config.exam_reports:
                    raise _Refusal(
                        "duplicate_version",
                        "Exam report {!r} version {} already exists.".format(
                            current.exam_report_id, new_version
                        ),
                        "exam_report_id",
                    )
                report = ExamReport(
                    exam_report_id=current.exam_report_id,
                    version=new_version,
                    exam_request_id=current.exam_request_id,
                    exam_request_version=current.exam_request_version,
                    animal_id=current.animal_id,
                    exam_at=current.exam_at,
                    procedures=list(current.procedures),
                    findings=current.findings,
                    weight_lb=float(current.weight_lb),
                    fit_for_adoption=current.fit_for_adoption,
                    status="VOID",
                    source_draft_id=draft_id,
                )
            else:
                raise _Refusal(
                    "invalid_draft_state",
                    "Exam draft {!r} has unknown mode {!r}; expected NEW, CORRECTION or VOID.".format(
                        draft_id, draft.mode
                    ),
                    "draft_id",
                )

            self.config.exam_reports[key] = report
            self.config.exam_drafts[draft_id] = draft.model_copy(update={"draft_status": "EXPORTED"})
            return _report_wire(report)
        except _Refusal as exc:
            return _error(exc)


TOOL_CLASS = FrenchBroadVetClinic
