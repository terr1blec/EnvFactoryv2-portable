"""DiscoveryVault: restricted contract-exhibit registry for Harlow & Finch LLP (Boston, MA)."""

import re
from datetime import date, datetime
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

SHARED_INITIAL_TIME = "2026-07-20T14:00:00+00:00"

AUDIENCE_CODES = ("OUTSIDE-COUNSEL", "EXPERT-ONLY", "COURT")
CONFIDENTIALITY_CODES = ("CONF-ATT", "CONF-AC", "PUBLIC")
VERSION_STATUS_CODES = ("ACTIVE", "VOID", "WITHDRAWN")
TERMINAL_STATUS_CODES = ("VOID", "WITHDRAWN")
DOCUMENT_TYPE_CODES = ("MASTER-SERVICES-AGREEMENT", "AMENDMENT", "STATEMENT-OF-WORK", "ORDER", "OTHER")
STATUS_REASON_CODES = (
    "COUNSEL-WITHDRAWAL",
    "COURT-ORDER",
    "SUPERSEDED-BY-NEW-VERSION",
    "CLERICAL-CORRECTION",
)
MANUAL_RETRACTION_CODES = ("WRONG-VERSION", "WRONG-AUDIENCE", "WRONG-EXHIBIT", "CLERICAL")

AudienceCode = Literal["OUTSIDE-COUNSEL", "EXPERT-ONLY", "COURT"]
ConfidentialityCode = Literal["CONF-ATT", "CONF-AC", "PUBLIC"]
VersionStatusCode = Literal["ACTIVE", "VOID", "WITHDRAWN"]
DocumentTypeCode = Literal[
    "MASTER-SERVICES-AGREEMENT", "AMENDMENT", "STATEMENT-OF-WORK", "ORDER", "OTHER"
]
StatusReasonCode = Literal[
    "COUNSEL-WITHDRAWAL", "COURT-ORDER", "SUPERSEDED-BY-NEW-VERSION", "CLERICAL-CORRECTION"
]
RetractionReasonCode = Literal[
    "WRONG-VERSION", "WRONG-AUDIENCE", "WRONG-EXHIBIT", "CLERICAL", "VERSION-CHANGED"
]
ConditionName = Literal["CASE-MATCH", "VERSION-CURRENT-ACTIVE", "EXECUTED", "AUDIENCE-PERMITTED"]
ConditionResultCode = Literal["PASS", "FAIL", "NOT-EVALUATED"]

EXHIBIT_REFERENCE_PATTERN = r"HF-VLT-\d{2}-\d{4}"
VERIFICATION_REFERENCE_PATTERN = r"VRF-\d{4}-\d{4}-\d{4}"
MATTER_NUMBER_PATTERN = r"\d{4}-CV-\d{5}"
CYCLE_CODE_PATTERN = r"[A-Z]{2,6}-\d{4}-\d{2}"
VERSION_LABEL_PATTERN = r"v\d+"
DATE_PATTERN = r"\d{4}-\d{2}-\d{2}"


class _Refusal(Exception):
    """Internal control-flow carrier for a controlled refusal (never escapes a tool)."""

    def __init__(
        self,
        code: str,
        message: str,
        field: str = "request",
        extra: Optional[Dict[str, Optional[str]]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra or {}


def _require_full_key(value: str, field: str, pattern: str, label: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "EXACT-KEY-REQUIRED",
            "Supply " + label + " as a full exact value; no wildcard, blank or partial value is accepted.",
            field,
        )
    if not value.strip() or value != value.strip() or any(ch in value for ch in "*%?"):
        raise _Refusal(
            "EXACT-KEY-REQUIRED",
            "Supply " + label + " as a full exact value; no wildcard, blank or partial value is accepted.",
            field,
        )
    if re.fullmatch(pattern, value) is None:
        raise _Refusal(
            "EXACT-KEY-REQUIRED",
            "Supply " + label + " as a full exact value; no wildcard, blank or partial value is accepted.",
            field,
        )
    return value


def _require_version_label(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip() or any(
        ch in value for ch in "*%?"
    ):
        raise _Refusal(
            "EXACT-KEY-REQUIRED",
            "Supply the exact document version label published by the case-folder descriptor; no wildcard, blank or partial value is accepted.",
            "document_version",
        )
    return value


def _require_cycle_code(value: str) -> str:
    if not isinstance(value, str) or re.fullmatch(CYCLE_CODE_PATTERN, value) is None:
        raise _Refusal(
            "INVALID-VALUE",
            "cycle_code must be a disclosure-cycle citation such as SUPP-2026-07; nothing was recorded.",
            "cycle_code",
        )
    return value


def _require_iso_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("INVALID-VALUE", "Supply a calendar date in YYYY-MM-DD form.", field)
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise _Refusal("INVALID-VALUE", "Supply a calendar date in YYYY-MM-DD form.", field)
    if parsed.isoformat() != value:
        raise _Refusal("INVALID-VALUE", "Supply a calendar date in YYYY-MM-DD form.", field)
    return parsed


def _as_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise _Refusal("INVALID-VALUE", "A registry date is not a calendar date; the read cannot be completed.", "executed_on")


def _render_audiences(values: List[str]) -> str:
    return ", ".join(values) if values else "EMPTY"


def _allocate_verification_reference(existing, now: str) -> str:
    try:
        instant = datetime.fromisoformat(now)
    except ValueError:
        raise _Refusal("INVALID-VALUE", "The vault clock is unreadable; nothing was recorded.", "current_time")
    prefix = "VRF-" + instant.strftime("%Y-%m%d") + "-"
    highest = 0
    for reference in existing:
        if isinstance(reference, str) and reference.startswith(prefix):
            suffix = reference[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    return prefix + format(highest + 1, "04d")


class RegistryAuditEntry(BaseModel):
    changed_at: str = Field(description="Vault clock instant of the designation change.")
    change_type: Literal["STATUS", "AUDIENCE"] = Field(
        description="STATUS for a one-way termination, AUDIENCE for a replacement of the permitted audience set."
    )
    from_value: str = Field(
        description="Previous value: the prior status, or the prior audience set rendered comma-separated with EMPTY for none."
    )
    to_value: str = Field(description="New value rendered the same way as from_value.")
    reason_code: StatusReasonCode = Field(description="Reason recorded with the designation change.")
    authority_reference: Optional[str] = Field(
        default=None, description="Citation supplied with the change, or null when it was a narrowing without a citation."
    )


class ExhibitVersion(BaseModel):
    version_id: str = Field(
        pattern=VERSION_LABEL_PATTERN,
        description="Exact version label unique within the exhibit, for example v2; the document version the case-folder descriptor publishes.",
    )
    status: VersionStatusCode = Field(
        description="ACTIVE, VOID or WITHDRAWN; only an ACTIVE version that is also the exhibit's current version can clear a disclosure."
    )
    executed_on: Optional[str] = Field(
        default=None,
        pattern=DATE_PATTERN,
        description="Execution date YYYY-MM-DD, or null for drafts and unexecuted redlines; null is never disclosable.",
    )
    document_date: Optional[str] = Field(
        default=None,
        pattern=DATE_PATTERN,
        description="Date printed on the document when it differs from execution; shown in history and never an eligibility input.",
    )
    confidentiality: ConfidentialityCode = Field(
        description="Designation label CONF-ATT, CONF-AC or PUBLIC; displayed only, never the disclosure test."
    )
    permitted_audiences: List[AudienceCode] = Field(
        default_factory=list,
        description="Complete set of audiences allowed to see this version; the only input to the audience check, may be empty.",
    )
    designation_changed_on: str = Field(
        description="Timestamp of the last status or audience designation change on this version."
    )
    status_changed_on: Optional[str] = Field(
        default=None, description="Timestamp of the one-way termination of this version, or null while never terminated."
    )
    status_reason_code: Optional[StatusReasonCode] = Field(
        default=None, description="Reason recorded with the termination, or null until terminated."
    )
    authority_reference: Optional[str] = Field(
        default=None,
        description="Citation of the counsel or protective-order authority for the latest status change or audience addition; null otherwise.",
    )
    supersedes_version: Optional[str] = Field(
        default=None,
        description="Earlier version this version replaced, as a version_id within this exhibit or exhibit/version for a cross-exhibit link, or null.",
    )
    superseded_by_version: Optional[str] = Field(
        default=None,
        description="Later version that replaced this one, in the same forms, or null.",
    )
    designation_history: List[RegistryAuditEntry] = Field(
        default_factory=list, description="Append-only audit rows for this version, oldest first."
    )


class ExhibitRecord(BaseModel):
    exhibit_reference: str = Field(
        pattern=EXHIBIT_REFERENCE_PATTERN,
        description="Opaque, immutable, unique vault accession obtained from the case-folder attachment descriptor; it does not encode the matter number.",
    )
    title: str = Field(description="Human document title shown in the exhibit header; near-identical titles exist across matters, so a title never identifies a record.")
    document_type: DocumentTypeCode = Field(
        description="MASTER-SERVICES-AGREEMENT, AMENDMENT, STATEMENT-OF-WORK, ORDER or OTHER; a selective composite filter."
    )
    matter_number: str = Field(
        pattern=MATTER_NUMBER_PATTERN,
        description="Massachusetts Superior Court docket number in the form YYYY-CV-NNNNN; the public correlation key shared with the case folders and disclosure register.",
    )
    court_name: str = Field(description="Court holding the matter, for example Suffolk Superior Court.")
    caption: str = Field(description="Case caption used to sanity-check the parties; not a lookup key.")
    current_version: Optional[str] = Field(
        default=None,
        description="version_id of the exhibit's single current ACTIVE version, or null when no version is ACTIVE.",
    )
    lodged_on: str = Field(
        pattern=DATE_PATTERN, description="Date the vault received the document; registry provenance only, never an eligibility input."
    )
    versions: List[ExhibitVersion] = Field(
        default_factory=list, description="Every dated version of this exhibit, oldest first; append-only history."
    )


class EvidenceSnapshot(BaseModel):
    title: str = Field(description="Exhibit title at verification time.")
    document_type: DocumentTypeCode = Field(description="Document type of the verified exhibit.")
    executed_on: Optional[str] = Field(default=None, pattern=DATE_PATTERN, description="Execution date of the verified version.")
    confidentiality: ConfidentialityCode = Field(description="Confidentiality label of the verified version.")
    permitted_audiences: List[AudienceCode] = Field(
        default_factory=list, description="Permitted audiences recorded on the verified version at verification time."
    )
    status: VersionStatusCode = Field(description="Version status at verification time.")


class ConditionResult(BaseModel):
    condition: ConditionName = Field(
        description="Condition evaluated, in the fixed order CASE-MATCH, VERSION-CURRENT-ACTIVE, EXECUTED, AUDIENCE-PERMITTED."
    )
    result: ConditionResultCode = Field(
        description="PASS, FAIL, or NOT-EVALUATED when an earlier condition already failed."
    )
    observed: Optional[str] = Field(
        default=None,
        description="Value seen at the failing step, such as VOID, WITHDRAWN or AUDIENCE-MISMATCH; null on PASS and NOT-EVALUATED.",
    )


class DisclosureVerification(BaseModel):
    verification_reference: str = Field(
        pattern=VERIFICATION_REFERENCE_PATTERN,
        description="Exact, unique identifier of the verification, issued at lodge time and cited by the disclosure register.",
    )
    cycle_code: str = Field(
        description="Disclosure-cycle citation supplied by the caller, for example SUPP-2026-07; recorded verbatim, neither owned nor validated as a cycle."
    )
    exhibit_reference: str = Field(description="Exact exhibit key supplied at lodge time, recorded verbatim so a refusal stays inspectable.")
    matter_number: str = Field(description="Matter number supplied at lodge time, recorded verbatim.")
    document_version: str = Field(description="Document version supplied at lodge time, recorded verbatim.")
    audience: AudienceCode = Field(description="Proposed audience recorded verbatim and checked against the version's permitted audiences.")
    requested_at: str = Field(description="Vault clock instant at which the verification was lodged.")
    as_of: str = Field(description="Evaluation instant, always the vault clock at lodge time; callers cannot choose it.")
    checks: List[ConditionResult] = Field(
        default_factory=list, description="Ordered condition results for the four disclosure conditions."
    )
    outcome: Literal["VERIFIED", "REFUSED"] = Field(
        description="VERIFIED only when all four conditions PASS; otherwise REFUSED, which is still a referenceable record."
    )
    evidence_snapshot: Optional[EvidenceSnapshot] = Field(
        default=None, description="Present only when outcome is VERIFIED; always null on a refusal so a refusal cannot be used as a probe."
    )
    status: Literal["ACTIVE", "RETRACTED"] = Field(
        description="ACTIVE while the verification may still be relied on; RETRACTED once withdrawn or invalidated by a designation change."
    )
    retraction_reason_code: Optional[RetractionReasonCode] = Field(
        default=None, description="WRONG-VERSION, WRONG-AUDIENCE, WRONG-EXHIBIT, CLERICAL or VERSION-CHANGED; null while ACTIVE."
    )
    retracted_on: Optional[str] = Field(default=None, description="Timestamp of the retraction, or null while ACTIVE.")
    retraction_note: Optional[str] = Field(
        default=None, description="Optional custodian note recorded with a manual retraction; null when none was given."
    )


def _audit(
    changed_at: str,
    change_type: str,
    from_value: str,
    to_value: str,
    reason_code: str,
    authority_reference: Optional[str] = None,
) -> dict:
    return {
        "changed_at": changed_at,
        "change_type": change_type,
        "from_value": from_value,
        "to_value": to_value,
        "reason_code": reason_code,
        "authority_reference": authority_reference,
    }


def _version(
    version_id: str,
    status: str,
    executed_on: Optional[str],
    document_date: Optional[str],
    confidentiality: str,
    audiences: List[str],
    designation_changed_on: str,
    status_changed_on: Optional[str] = None,
    status_reason_code: Optional[str] = None,
    authority_reference: Optional[str] = None,
    supersedes_version: Optional[str] = None,
    superseded_by_version: Optional[str] = None,
    history: Optional[List[dict]] = None,
) -> dict:
    return {
        "version_id": version_id,
        "status": status,
        "executed_on": executed_on,
        "document_date": document_date,
        "confidentiality": confidentiality,
        "permitted_audiences": list(audiences),
        "designation_changed_on": designation_changed_on,
        "status_changed_on": status_changed_on,
        "status_reason_code": status_reason_code,
        "authority_reference": authority_reference,
        "supersedes_version": supersedes_version,
        "superseded_by_version": superseded_by_version,
        "designation_history": list(history or []),
    }


def _opening_exhibits() -> Dict[str, ExhibitRecord]:
    tessellate = "Tessellate Systems, Inc. v. North Quarry Logistics LLC"
    raw = {
        "HF-VLT-23-0358": {
            "exhibit_reference": "HF-VLT-23-0358",
            "title": "Master Services Agreement (2023 predecessor)",
            "document_type": "MASTER-SERVICES-AGREEMENT",
            "matter_number": "2026-CV-04187",
            "court_name": "Suffolk Superior Court",
            "caption": tessellate,
            "current_version": None,
            "lodged_on": "2023-07-05",
            "versions": [
                _version(
                    "v1",
                    "WITHDRAWN",
                    "2023-06-30",
                    None,
                    "CONF-ATT",
                    ["OUTSIDE-COUNSEL"],
                    "2025-11-04T09:00:00-05:00",
                    status_changed_on="2025-11-04T09:00:00-05:00",
                    status_reason_code="SUPERSEDED-BY-NEW-VERSION",
                    authority_reference="Protective Order entered 2023-07-12",
                    superseded_by_version="HF-VLT-24-0117/v2",
                    history=[
                        _audit(
                            "2025-11-04T09:00:00-05:00",
                            "STATUS",
                            "ACTIVE",
                            "WITHDRAWN",
                            "SUPERSEDED-BY-NEW-VERSION",
                            "Protective Order entered 2023-07-12",
                        )
                    ],
                )
            ],
        },
        "HF-VLT-24-0117": {
            "exhibit_reference": "HF-VLT-24-0117",
            "title": "Master Services Agreement — Tessellate / North Quarry",
            "document_type": "MASTER-SERVICES-AGREEMENT",
            "matter_number": "2026-CV-04187",
            "court_name": "Suffolk Superior Court",
            "caption": tessellate,
            "current_version": "v2",
            "lodged_on": "2024-11-15",
            "versions": [
                _version(
                    "v1",
                    "VOID",
                    None,
                    "2024-08-19",
                    "CONF-AC",
                    ["EXPERT-ONLY"],
                    "2024-10-02T11:20:00-04:00",
                    status_changed_on="2024-10-02T11:20:00-04:00",
                    status_reason_code="CLERICAL-CORRECTION",
                    authority_reference="Counsel instruction 2024-10-02 (draft circulated in error)",
                    superseded_by_version="v2",
                    history=[
                        _audit(
                            "2024-10-02T11:20:00-04:00",
                            "STATUS",
                            "ACTIVE",
                            "VOID",
                            "CLERICAL-CORRECTION",
                            "Counsel instruction 2024-10-02 (draft circulated in error)",
                        )
                    ],
                ),
                _version(
                    "v2",
                    "ACTIVE",
                    "2024-11-12",
                    None,
                    "CONF-ATT",
                    ["OUTSIDE-COUNSEL", "COURT"],
                    "2024-11-15T09:00:00-05:00",
                    supersedes_version="v1",
                ),
                _version(
                    "v3",
                    "WITHDRAWN",
                    None,
                    "2026-01-20",
                    "CONF-ATT",
                    ["EXPERT-ONLY"],
                    "2026-02-03T10:15:00-05:00",
                    status_changed_on="2026-02-03T10:15:00-05:00",
                    status_reason_code="COUNSEL-WITHDRAWAL",
                    authority_reference="Counsel instruction 2026-02-03",
                    history=[
                        _audit(
                            "2026-02-03T10:15:00-05:00",
                            "STATUS",
                            "ACTIVE",
                            "WITHDRAWN",
                            "COUNSEL-WITHDRAWAL",
                            "Counsel instruction 2026-02-03",
                        )
                    ],
                ),
            ],
        },
        "HF-VLT-25-0092": {
            "exhibit_reference": "HF-VLT-25-0092",
            "title": "Statement of Work — Phase 1 (draft)",
            "document_type": "STATEMENT-OF-WORK",
            "matter_number": "2026-CV-04187",
            "court_name": "Suffolk Superior Court",
            "caption": tessellate,
            "current_version": None,
            "lodged_on": "2025-02-05",
            "versions": [
                _version(
                    "v1",
                    "VOID",
                    None,
                    "2025-02-03",
                    "CONF-AC",
                    ["EXPERT-ONLY"],
                    "2025-02-10T14:00:00-05:00",
                    status_changed_on="2025-02-10T14:00:00-05:00",
                    status_reason_code="SUPERSEDED-BY-NEW-VERSION",
                    authority_reference="Counsel instruction 2025-02-10",
                    history=[
                        _audit(
                            "2025-02-10T14:00:00-05:00",
                            "STATUS",
                            "ACTIVE",
                            "VOID",
                            "SUPERSEDED-BY-NEW-VERSION",
                            "Counsel instruction 2025-02-10",
                        )
                    ],
                )
            ],
        },
        "HF-VLT-26-0044": {
            "exhibit_reference": "HF-VLT-26-0044",
            "title": "Amendment No. 2 to Master Services Agreement (unredacted)",
            "document_type": "AMENDMENT",
            "matter_number": "2026-CV-04187",
            "court_name": "Suffolk Superior Court",
            "caption": tessellate,
            "current_version": "v1",
            "lodged_on": "2026-05-18",
            "versions": [
                _version(
                    "v1",
                    "ACTIVE",
                    "2026-05-14",
                    None,
                    "CONF-ATT",
                    ["EXPERT-ONLY"],
                    "2026-05-20T10:00:00-04:00",
                )
            ],
        },
        "HF-VLT-25-0306": {
            "exhibit_reference": "HF-VLT-25-0306",
            "title": "Master Services Agreement — North Quarry / Camden Freight",
            "document_type": "MASTER-SERVICES-AGREEMENT",
            "matter_number": "2026-CV-04178",
            "court_name": "Suffolk Superior Court",
            "caption": "Camden Freight Brokers LLC v. North Quarry Logistics LLC",
            "current_version": "v1",
            "lodged_on": "2024-11-15",
            "versions": [
                _version(
                    "v1",
                    "ACTIVE",
                    "2024-11-12",
                    None,
                    "CONF-ATT",
                    ["OUTSIDE-COUNSEL"],
                    "2024-11-15T09:00:00-05:00",
                )
            ],
        },
    }
    return {key: ExhibitRecord(**value) for key, value in raw.items()}


def _opening_verifications() -> Dict[str, DisclosureVerification]:
    raw = {
        "VRF-2025-0912-0003": {
            "verification_reference": "VRF-2025-0912-0003",
            "cycle_code": "SUPP-2025-09",
            "exhibit_reference": "HF-VLT-23-0358",
            "matter_number": "2026-CV-04187",
            "document_version": "v1",
            "audience": "OUTSIDE-COUNSEL",
            "requested_at": "2025-09-12T16:40:00-04:00",
            "as_of": "2025-09-12T16:40:00-04:00",
            "checks": [
                {"condition": "CASE-MATCH", "result": "PASS"},
                {"condition": "VERSION-CURRENT-ACTIVE", "result": "PASS"},
                {"condition": "EXECUTED", "result": "PASS"},
                {"condition": "AUDIENCE-PERMITTED", "result": "PASS"},
            ],
            "outcome": "VERIFIED",
            "evidence_snapshot": {
                "title": "Master Services Agreement (2023 predecessor)",
                "document_type": "MASTER-SERVICES-AGREEMENT",
                "executed_on": "2023-06-30",
                "confidentiality": "CONF-ATT",
                "permitted_audiences": ["OUTSIDE-COUNSEL"],
                "status": "ACTIVE",
            },
            "status": "RETRACTED",
            "retraction_reason_code": "VERSION-CHANGED",
            "retracted_on": "2025-11-04T09:00:00-05:00",
            "retraction_note": "The pinned version was withdrawn on this date; a fresh verification is required before relying on this exhibit.",
        }
    }
    return {key: DisclosureVerification(**value) for key, value in raw.items()}


class DiscoveryVaultModel(BaseModel):
    current_time: str = Field(
        default=SHARED_INITIAL_TIME,
        description="Vault clock instant stamped on new records and read as now; the runtime advances it.",
    )
    exhibits: Dict[str, ExhibitRecord] = Field(
        default_factory=_opening_exhibits,
        description="Restricted exhibit registry keyed by exhibit_reference.",
    )
    verifications: Dict[str, DisclosureVerification] = Field(
        default_factory=_opening_verifications,
        description="Lodged disclosure verifications keyed by verification_reference.",
    )


AUTHORING_POLICY = {
    "seed": ["/exhibits", "/verifications"],
    "advance": [],
    "protected": [
        "/exhibits/*/exhibit_reference",
        "/exhibits/*/versions/*/version_id",
    ],
    "collections": {
        "/exhibits": {"key": "exhibit_reference"},
        "/verifications": {"key": "verification_reference"},
    },
}


def _retract_pinned(
    data, exhibit_reference: str, version_id: str, now: str
) -> List[Dict[str, str]]:
    """Retract every still-ACTIVE verification pinned to one exhibit version."""
    retracted: List[Dict[str, str]] = []
    for reference in sorted(data["verifications"]):
        record = data["verifications"][reference]
        if record.get("status") != "ACTIVE":
            continue
        if record.get("exhibit_reference") != exhibit_reference:
            continue
        if record.get("document_version") != version_id:
            continue
        record["status"] = "RETRACTED"
        record["retraction_reason_code"] = "VERSION-CHANGED"
        record["retracted_on"] = now
        record["retraction_note"] = (
            "The designation of the pinned exhibit version changed; lodge a fresh verification before relying on this record."
        )
        retracted.append({"verification_reference": reference, "reason_code": "VERSION-CHANGED"})
    return retracted


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for Seed/Advance edits: links, history and committed evidence."""
    exhibits = after.get("exhibits") or {}
    if not isinstance(exhibits, dict):
        raise ValueError("/exhibits must be an object keyed by exhibit_reference.")
    for key, exhibit in exhibits.items():
        if not isinstance(exhibit, dict):
            raise ValueError("/exhibits/" + str(key) + " must be an object.")
        if exhibit.get("exhibit_reference") != key:
            raise ValueError("/exhibits/" + str(key) + "/exhibit_reference must equal the key '" + str(key) + "'.")
        matter = exhibit.get("matter_number")
        if not isinstance(matter, str) or re.fullmatch(MATTER_NUMBER_PATTERN, matter) is None:
            raise ValueError(
                "/exhibits/" + str(key) + "/matter_number must be a docket number such as 2026-CV-04187, got " + repr(matter) + "."
            )
        versions = exhibit.get("versions") or []
        ids: List[str] = []
        actives: List[str] = []
        for version in versions:
            if not isinstance(version, dict):
                raise ValueError("/exhibits/" + str(key) + "/versions must contain objects.")
            version_id = version.get("version_id")
            if version_id in ids:
                raise ValueError(
                    "/exhibits/" + str(key) + "/versions has a duplicate version_id " + repr(version_id) + "; every version_id must be unique within its exhibit."
                )
            ids.append(version_id)
            if version.get("status") == "ACTIVE":
                actives.append(version_id)
        current = exhibit.get("current_version")
        if current is not None:
            if current not in ids:
                raise ValueError(
                    "/exhibits/" + str(key) + "/current_version " + repr(current) + " is not one of that exhibit's versions " + repr(ids) + "."
                )
            if current not in actives:
                raise ValueError("/exhibits/" + str(key) + "/current_version " + repr(current) + " must be an ACTIVE version.")
        if len(actives) > 1:
            raise ValueError(
                "/exhibits/" + str(key) + " has more than one ACTIVE version " + repr(actives) + "; exactly one version may be current."
            )
        if actives and current != actives[0]:
            raise ValueError("/exhibits/" + str(key) + "/current_version must be " + repr(actives[0]) + " while that version is ACTIVE.")
        for version in versions:
            if not isinstance(version, dict):
                continue
            for link_field in ("supersedes_version", "superseded_by_version"):
                link = version.get(link_field)
                if link is None:
                    continue
                if not isinstance(link, str):
                    raise ValueError("/exhibits/" + str(key) + "/" + link_field + " must be text or null.")
                if "/" in link:
                    target_ref, target_version = link.split("/", 1)
                else:
                    target_ref, target_version = key, link
                target = exhibits.get(target_ref)
                if not isinstance(target, dict):
                    raise ValueError(
                        "/exhibits/" + str(key) + "/versions/" + str(version.get("version_id")) + "/" + link_field
                        + " points to unknown exhibit " + repr(target_ref) + "."
                    )
                target_ids = [v.get("version_id") for v in target.get("versions") or [] if isinstance(v, dict)]
                if target_version not in target_ids:
                    raise ValueError(
                        "/exhibits/" + str(key) + "/versions/" + str(version.get("version_id")) + "/" + link_field
                        + " points to unknown version " + repr(target_version) + " in " + repr(target_ref) + "."
                    )

    verifications = after.get("verifications") or {}
    if not isinstance(verifications, dict):
        raise ValueError("/verifications must be an object keyed by verification_reference.")
    for reference, record in verifications.items():
        if not isinstance(record, dict):
            raise ValueError("/verifications/" + str(reference) + " must be an object.")
        if record.get("verification_reference") != reference:
            raise ValueError("/verifications/" + str(reference) + "/verification_reference must equal the key '" + str(reference) + "'.")
        exhibit = exhibits.get(record.get("exhibit_reference"))
        if not isinstance(exhibit, dict):
            raise ValueError(
                "/verifications/" + str(reference) + "/exhibit_reference " + repr(record.get("exhibit_reference"))
                + " is not a registered exhibit."
            )
        version_ids = [v.get("version_id") for v in exhibit.get("versions") or [] if isinstance(v, dict)]
        if record.get("document_version") not in version_ids:
            raise ValueError(
                "/verifications/" + str(reference) + "/document_version " + repr(record.get("document_version"))
                + " is not a version of " + str(record.get("exhibit_reference")) + " " + repr(version_ids) + "."
            )
        results = [c.get("result") for c in record.get("checks") or [] if isinstance(c, dict)]
        if record.get("outcome") == "VERIFIED":
            if results != ["PASS", "PASS", "PASS", "PASS"]:
                raise ValueError(
                    "/verifications/" + str(reference) + "/checks must all be PASS for outcome VERIFIED, got " + repr(results) + "."
                )
            if not isinstance(record.get("evidence_snapshot"), dict):
                raise ValueError("/verifications/" + str(reference) + "/evidence_snapshot is required for outcome VERIFIED.")
        if record.get("outcome") == "REFUSED" and record.get("evidence_snapshot") is not None:
            raise ValueError("/verifications/" + str(reference) + "/evidence_snapshot must be null for outcome REFUSED.")
        if record.get("status") == "RETRACTED":
            if record.get("retraction_reason_code") is None or record.get("retracted_on") is None:
                raise ValueError(
                    "/verifications/" + str(reference) + " is RETRACTED and needs retraction_reason_code and retracted_on."
                )
        elif record.get("retraction_reason_code") is not None or record.get("retracted_on") is not None:
            raise ValueError("/verifications/" + str(reference) + " is ACTIVE and must not carry retraction metadata.")

    before_verifications = before.get("verifications") or {}
    if isinstance(before_verifications, dict):
        for reference, record in before_verifications.items():
            if not isinstance(record, dict):
                continue
            current_record = verifications.get(reference)
            if not isinstance(current_record, dict):
                raise ValueError("/verifications/" + str(reference) + " was removed; verifications cannot be deleted.")
            for field_name in (
                "cycle_code",
                "exhibit_reference",
                "matter_number",
                "document_version",
                "audience",
                "requested_at",
                "as_of",
                "checks",
                "outcome",
                "evidence_snapshot",
            ):
                if current_record.get(field_name) != record.get(field_name):
                    raise ValueError(
                        "/verifications/" + str(reference) + "/" + field_name + " cannot change after the verification was lodged."
                    )
    before_exhibits = before.get("exhibits") or {}
    if isinstance(before_exhibits, dict):
        for key, exhibit in before_exhibits.items():
            if not isinstance(exhibit, dict):
                continue
            current_exhibit = exhibits.get(key)
            if not isinstance(current_exhibit, dict):
                continue
            for version in exhibit.get("versions") or []:
                if not isinstance(version, dict):
                    continue
                version_id = version.get("version_id")
                current_version = None
                for candidate in current_exhibit.get("versions") or []:
                    if isinstance(candidate, dict) and candidate.get("version_id") == version_id:
                        current_version = candidate
                        break
                if current_version is None:
                    raise ValueError(
                        "/exhibits/" + str(key) + "/versions/" + str(version_id) + " was removed; exhibit versions are append-only history."
                    )
                old_history = version.get("designation_history") or []
                new_history = current_version.get("designation_history") or []
                if new_history[: len(old_history)] != old_history:
                    raise ValueError(
                        "/exhibits/" + str(key) + "/versions/" + str(version_id)
                        + "/designation_history is append-only; its earlier entries cannot change."
                    )


class DiscoveryVault:
    """Restricted contract-exhibit registry console for the evidence vault custodian."""

    def __init__(self, config: dict) -> None:
        self.config = DiscoveryVaultModel(**config)

    def __eq__(self, other) -> bool:
        if not isinstance(other, DiscoveryVault):
            return NotImplemented
        return self.config.model_dump() == other.config.model_dump()

    # ---------------------------------------------------------------- helpers
    def _error(self, refusal: _Refusal) -> dict:
        error: Dict[str, Optional[str]] = {
            "code": refusal.code,
            "message": refusal.message,
            "field": refusal.field,
        }
        error.update(refusal.extra)
        return {"success": False, "error": error}

    def _install(self, data) -> None:
        try:
            self.config = DiscoveryVaultModel(**data)
        except ValidationError:
            raise _Refusal(
                "INVALID-VALUE",
                "The resulting registry state would be invalid; nothing was written.",
                "request",
            )

    def _require_authority(self, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal(
                "AUTHORITY-REQUIRED",
                "A non-blank authority_reference citing the counsel instruction or protective order is required for this act.",
                "authority_reference",
            )
        return value

    def _resolve_version(
        self, exhibit_reference: str, matter_number: str, document_version: str
    ) -> Tuple[ExhibitRecord, ExhibitVersion]:
        exhibit = self.config.exhibits.get(exhibit_reference)
        if exhibit is None:
            raise _Refusal("NO-MATCH", "No exhibit matches that exact reference.", "exhibit_reference")
        if exhibit.matter_number != matter_number:
            raise _Refusal("MATTER-MISMATCH", "The exhibit does not belong to the supplied matter.", "matter_number")
        for version in exhibit.versions:
            if version.version_id == document_version:
                return exhibit, version
        raise _Refusal("VERSION-NOT-FOUND", "The exhibit has no version with that exact label.", "document_version")

    def _exhibit_payload(self, exhibit: ExhibitRecord) -> dict:
        return {
            "exhibit_reference": exhibit.exhibit_reference,
            "title": exhibit.title,
            "document_type": exhibit.document_type,
            "matter_number": exhibit.matter_number,
            "court_name": exhibit.court_name,
            "caption": exhibit.caption,
            "current_version": exhibit.current_version,
            "lodged_on": exhibit.lodged_on,
            "versions": [version.model_dump() for version in exhibit.versions],
        }

    def _candidate_row(self, exhibit: ExhibitRecord, version: ExhibitVersion) -> dict:
        """Audience-free candidate row for the selective composite lookup."""
        return {
            "exhibit_reference": exhibit.exhibit_reference,
            "version_id": version.version_id,
            "title": exhibit.title,
            "document_type": exhibit.document_type,
            "status": version.status,
            "executed_on": version.executed_on,
            "confidentiality": version.confidentiality,
        }

    # ----------------------------------------------------------------- tools
    @tool
    def open_exhibit_version(
        self, exhibit_reference: str, matter_number: str, document_version: str
    ) -> dict:
        """Open one restricted exhibit by its exact vault reference, matter and version.

        Args:
            exhibit_reference: Exact vault accession discovered in the effective case-folder attachment descriptor (full key only, never a wildcard, prefix or blank).
            matter_number: Public Superior Court docket number the disclosure concerns, for example 2026-CV-04187; checked independently against the exhibit's recorded matter.
            document_version: Exact version label published by the case-folder descriptor, for example v2.

        Returns:
            {\"exhibit\": {header plus every version with status, execution and document dates, confidentiality, permitted audiences, designation timestamps, reason, authority, supersession links and designation_history}, \"as_of\": instant}. Reading changes nothing.
        """
        try:
            reference = _require_full_key(
                exhibit_reference, "exhibit_reference", EXHIBIT_REFERENCE_PATTERN, "the exhibit reference"
            )
            matter = _require_full_key(matter_number, "matter_number", MATTER_NUMBER_PATTERN, "the matter number")
            version_label = _require_version_label(document_version)
            exhibit, _version_row = self._resolve_version(reference, matter, version_label)
        except _Refusal as refusal:
            return self._error(refusal)
        return {"exhibit": self._exhibit_payload(exhibit), "as_of": self.config.current_time}

    @tool
    def find_exhibit_versions(
        self,
        matter_number: str,
        court_name: Optional[str] = None,
        document_type: Optional[str] = None,
        executed_from: Optional[str] = None,
        executed_to: Optional[str] = None,
        status: Optional[str] = None,
        confidentiality: Optional[str] = None,
    ) -> dict:
        """Recover a lost or stale exhibit key with a selective composite inside one exact matter.

        Args:
            matter_number: Exact docket number to search within, for example 2026-CV-04187; the tool never searches across matters.
            court_name: Exact court name filter, for example Suffolk Superior Court; not selective enough on its own.
            document_type: MASTER-SERVICES-AGREEMENT, AMENDMENT, STATEMENT-OF-WORK, ORDER or OTHER; counts as a selective criterion.
            executed_from: Inclusive lower bound on executed_on in YYYY-MM-DD form; counts as a selective criterion.
            executed_to: Inclusive upper bound on executed_on in YYYY-MM-DD form; counts as a selective criterion.
            status: ACTIVE, VOID or WITHDRAWN.
            confidentiality: CONF-ATT, CONF-AC or PUBLIC.

        Returns:
            {\"matter_number\", \"as_of\", \"candidates\": at most five audience-free rows of exhibit_reference, version_id, title, document_type, status, executed_on and confidentiality}. No audiences, history, page marker or total count.
        """
        try:
            matter = _require_full_key(matter_number, "matter_number", MATTER_NUMBER_PATTERN, "the matter number")
            court: Optional[str] = None
            if court_name is not None:
                if (
                    not isinstance(court_name, str)
                    or not court_name.strip()
                    or court_name != court_name.strip()
                    or any(ch in court_name for ch in "*%?")
                ):
                    raise _Refusal(
                        "INVALID-VALUE",
                        "court_name must be an exact court name such as Suffolk Superior Court.",
                        "court_name",
                    )
                court = court_name
            type_filter: Optional[str] = None
            if document_type is not None:
                if document_type not in DOCUMENT_TYPE_CODES:
                    raise _Refusal(
                        "INVALID-VALUE",
                        "document_type must be MASTER-SERVICES-AGREEMENT, AMENDMENT, STATEMENT-OF-WORK, ORDER or OTHER.",
                        "document_type",
                    )
                type_filter = document_type
            status_filter: Optional[str] = None
            if status is not None:
                if status not in VERSION_STATUS_CODES:
                    raise _Refusal(
                        "INVALID-VALUE", "status must be ACTIVE, VOID or WITHDRAWN.", "status"
                    )
                status_filter = status
            confidentiality_filter: Optional[str] = None
            if confidentiality is not None:
                if confidentiality not in CONFIDENTIALITY_CODES:
                    raise _Refusal(
                        "INVALID-VALUE", "confidentiality must be CONF-ATT, CONF-AC or PUBLIC.", "confidentiality"
                    )
                confidentiality_filter = confidentiality
            lower: Optional[date] = None
            upper: Optional[date] = None
            if executed_from is not None:
                lower = _require_iso_date(executed_from, "executed_from")
            if executed_to is not None:
                upper = _require_iso_date(executed_to, "executed_to")
            if lower is not None and upper is not None and lower > upper:
                raise _Refusal(
                    "INVALID-VALUE", "executed_from must not be later than executed_to.", "executed_from"
                )
            criteria = sum(
                1
                for value in (court, type_filter, lower, upper, status_filter, confidentiality_filter)
                if value is not None
            )
            selective = type_filter is not None or lower is not None or upper is not None
            if criteria < 2 or not selective:
                raise _Refusal(
                    "LOOKUP-TOO-BROAD",
                    "Supply the exact matter number plus at least two criteria, at least one of them the document type or an execution-date bound.",
                    "criteria",
                )
            rows = []
            for reference in sorted(self.config.exhibits):
                exhibit = self.config.exhibits[reference]
                if exhibit.matter_number != matter:
                    continue
                if court is not None and exhibit.court_name != court:
                    continue
                if type_filter is not None and exhibit.document_type != type_filter:
                    continue
                for version in exhibit.versions:
                    if status_filter is not None and version.status != status_filter:
                        continue
                    if confidentiality_filter is not None and version.confidentiality != confidentiality_filter:
                        continue
                    if lower is not None or upper is not None:
                        if version.executed_on is None:
                            continue
                        executed = _as_date(version.executed_on)
                        if lower is not None and executed < lower:
                            continue
                        if upper is not None and executed > upper:
                            continue
                    rows.append(self._candidate_row(exhibit, version))
            if not rows:
                raise _Refusal(
                    "NO-MATCH", "No version in that matter matches the supplied composite.", "criteria"
                )
            if len(rows) > 5:
                raise _Refusal(
                    "LOOKUP-TOO-BROAD",
                    "That composite matches more than five versions; narrow it with the document type or an execution-date bound. No partial list is returned.",
                    "criteria",
                )
        except _Refusal as refusal:
            return self._error(refusal)
        return {"matter_number": matter, "as_of": self.config.current_time, "candidates": rows}

    @tool
    def read_verification(self, verification_reference: str, cycle_code: Optional[str] = None) -> dict:
        """Re-inspect one stored verification, including any retraction, before relying on it.

        Args:
            verification_reference: Exact reference issued by lodge_disclosure_verification and cited by the disclosure register.
            cycle_code: Optional corroborating cycle citation, for example SUPP-2026-07; when supplied it must equal the recorded cycle.

        Returns:
            {\"verification\": the immutable snapshot (inputs, ordered checks, outcome, evidence_snapshot only when VERIFIED) with its current status and any retraction reason, time and note}. There is no verification list.
        """
        try:
            reference = _require_full_key(
                verification_reference,
                "verification_reference",
                VERIFICATION_REFERENCE_PATTERN,
                "the verification reference",
            )
            record = self.config.verifications.get(reference)
            if record is None:
                raise _Refusal(
                    "NO-MATCH", "No verification matches that exact reference.", "verification_reference"
                )
            if cycle_code is not None:
                if not isinstance(cycle_code, str):
                    raise _Refusal("INVALID-VALUE", "cycle_code must be text when supplied.", "cycle_code")
                if cycle_code != record.cycle_code:
                    raise _Refusal(
                        "CYCLE-MISMATCH",
                        "The supplied cycle does not match the cycle recorded on that verification.",
                        "cycle_code",
                    )
        except _Refusal as refusal:
            return self._error(refusal)
        return {"verification": record.model_dump()}

    @tool
    def lodge_disclosure_verification(
        self,
        exhibit_reference: str,
        matter_number: str,
        document_version: str,
        audience: str,
        cycle_code: str,
    ) -> dict:
        """Lodge the four-condition disclosure check for one candidate version and audience.

        Args:
            exhibit_reference: Exact vault accession discovered in the effective case-folder attachment descriptor; full key only.
            matter_number: Docket number the disclosure concerns, for example 2026-CV-04187, checked independently against the exhibit's recorded matter.
            document_version: Exact version label the case-folder descriptor published, for example v2.
            audience: Proposed audience: OUTSIDE-COUNSEL, EXPERT-ONLY or COURT.
            cycle_code: Disclosure-cycle citation matching ^[A-Z]{2,6}-\\d{4}-\\d{2}$ such as SUPP-2026-07; recorded for the register to join on, not owned here.

        Returns:
            {\"outcome\", \"verification\": the stored record with its reference, ordered checks, outcome and evidence_snapshot (VERIFIED only)}. A rejected candidate is still recorded, with recorded true, outcome REFUSED and evidence_snapshot null; nothing in that body claims success.
        """
        try:
            reference = _require_full_key(
                exhibit_reference, "exhibit_reference", EXHIBIT_REFERENCE_PATTERN, "the exhibit reference"
            )
            matter = _require_full_key(matter_number, "matter_number", MATTER_NUMBER_PATTERN, "the matter number")
            version_label = _require_version_label(document_version)
            if audience not in AUDIENCE_CODES:
                raise _Refusal(
                    "INVALID-VALUE",
                    "audience must be OUTSIDE-COUNSEL, EXPERT-ONLY or COURT; nothing was recorded.",
                    "audience",
                )
            cycle = _require_cycle_code(cycle_code)
            exhibit = self.config.exhibits.get(reference)
            if exhibit is None:
                raise _Refusal(
                    "NO-MATCH", "No exhibit matches that exact reference; nothing was recorded.", "exhibit_reference"
                )
            version = None
            for candidate in exhibit.versions:
                if candidate.version_id == version_label:
                    version = candidate
                    break
            if version is None:
                raise _Refusal(
                    "VERSION-NOT-FOUND",
                    "The exhibit has no version with that exact label; nothing was recorded.",
                    "document_version",
                )
        except _Refusal as refusal:
            return self._error(refusal)

        now = self.config.current_time
        checks: List[dict] = []
        evidence = None
        failed = False
        if exhibit.matter_number != matter:
            checks.append({"condition": "CASE-MATCH", "result": "FAIL", "observed": "MATTER-MISMATCH"})
            checks.append({"condition": "VERSION-CURRENT-ACTIVE", "result": "NOT-EVALUATED"})
            checks.append({"condition": "EXECUTED", "result": "NOT-EVALUATED"})
            checks.append({"condition": "AUDIENCE-PERMITTED", "result": "NOT-EVALUATED"})
            failed = True
        else:
            checks.append({"condition": "CASE-MATCH", "result": "PASS"})
            if version.status != "ACTIVE" or exhibit.current_version != version.version_id:
                observed = version.status if version.status != "ACTIVE" else "NOT-CURRENT"
                checks.append({"condition": "VERSION-CURRENT-ACTIVE", "result": "FAIL", "observed": observed})
                checks.append({"condition": "EXECUTED", "result": "NOT-EVALUATED"})
                checks.append({"condition": "AUDIENCE-PERMITTED", "result": "NOT-EVALUATED"})
                failed = True
            else:
                checks.append({"condition": "VERSION-CURRENT-ACTIVE", "result": "PASS"})
                if version.executed_on is None:
                    checks.append({"condition": "EXECUTED", "result": "FAIL", "observed": "NOT-EXECUTED"})
                    checks.append({"condition": "AUDIENCE-PERMITTED", "result": "NOT-EVALUATED"})
                    failed = True
                else:
                    checks.append({"condition": "EXECUTED", "result": "PASS"})
                    if audience not in version.permitted_audiences:
                        checks.append(
                            {"condition": "AUDIENCE-PERMITTED", "result": "FAIL", "observed": "AUDIENCE-MISMATCH"}
                        )
                        failed = True
                    else:
                        checks.append({"condition": "AUDIENCE-PERMITTED", "result": "PASS"})
                        evidence = {
                            "title": exhibit.title,
                            "document_type": exhibit.document_type,
                            "executed_on": version.executed_on,
                            "confidentiality": version.confidentiality,
                            "permitted_audiences": list(version.permitted_audiences),
                            "status": version.status,
                        }

        try:
            data = self.config.model_dump()
            issued = _allocate_verification_reference(data["verifications"], now)
            data["verifications"][issued] = {
                "verification_reference": issued,
                "cycle_code": cycle,
                "exhibit_reference": reference,
                "matter_number": matter,
                "document_version": version_label,
                "audience": audience,
                "requested_at": now,
                "as_of": now,
                "checks": checks,
                "outcome": "REFUSED" if failed else "VERIFIED",
                "evidence_snapshot": evidence,
                "status": "ACTIVE",
                "retraction_reason_code": None,
                "retracted_on": None,
                "retraction_note": None,
            }
            self._install(data)
        except _Refusal as refusal:
            return self._error(refusal)
        stored = self.config.verifications[issued].model_dump()
        if failed:
            return {
                "recorded": True,
                "outcome": "REFUSED",
                "vault_evidence_released": False,
                "verification": stored,
            }
        return {"outcome": "VERIFIED", "verification": stored}

    @tool
    def change_version_status(
        self,
        exhibit_reference: str,
        matter_number: str,
        document_version: str,
        new_status: str,
        reason_code: str,
        authority_reference: str,
    ) -> dict:
        """Record counsel withdrawal or court-ordered termination of one exhibit version (one-way).

        Args:
            exhibit_reference: Exact vault accession of the exhibit whose version is being terminated; full key only.
            matter_number: Docket number the exhibit must belong to, for example 2026-CV-04187.
            document_version: Exact version label to terminate, for example v2; it must currently be ACTIVE.
            new_status: Terminal status VOID or WITHDRAWN; ACTIVE is refused because reinstatement is not offered.
            reason_code: COUNSEL-WITHDRAWAL, COURT-ORDER, SUPERSEDED-BY-NEW-VERSION or CLERICAL-CORRECTION.
            authority_reference: Citation of the counsel instruction or protective order authorising the change; must not be blank.

        Returns:
            {exhibit_reference, matter_number, document_version, status, current_version after the change, status_changed_on, designation_changed_on, status_reason_code, authority_reference, retracted_verifications}. The version and its history stay readable.
        """
        try:
            if not isinstance(new_status, str) or new_status not in TERMINAL_STATUS_CODES:
                raise _Refusal(
                    "INVALID-VALUE",
                    "new_status must be VOID or WITHDRAWN; reinstatement is not offered.",
                    "new_status",
                )
            if not isinstance(reason_code, str) or reason_code not in STATUS_REASON_CODES:
                raise _Refusal(
                    "INVALID-VALUE",
                    "reason_code must be COUNSEL-WITHDRAWAL, COURT-ORDER, SUPERSEDED-BY-NEW-VERSION or CLERICAL-CORRECTION.",
                    "reason_code",
                )
            authority = self._require_authority(authority_reference)
            reference = _require_full_key(
                exhibit_reference, "exhibit_reference", EXHIBIT_REFERENCE_PATTERN, "the exhibit reference"
            )
            matter = _require_full_key(matter_number, "matter_number", MATTER_NUMBER_PATTERN, "the matter number")
            version_label = _require_version_label(document_version)
            exhibit, version = self._resolve_version(reference, matter, version_label)
            if version.status != "ACTIVE":
                raise _Refusal(
                    "STATUS-NOT-ACTIVE",
                    "The version is already " + version.status + "; termination is one-way and cannot be repeated.",
                    "document_version",
                )
            data = self.config.model_dump()
            record = data["exhibits"][reference]
            target = None
            for candidate in record["versions"]:
                if candidate["version_id"] == version_label:
                    target = candidate
                    break
            now = self.config.current_time
            target["status"] = new_status
            target["status_changed_on"] = now
            target["designation_changed_on"] = now
            target["status_reason_code"] = reason_code
            target["authority_reference"] = authority
            target["designation_history"] = list(target["designation_history"]) + [
                _audit(now, "STATUS", "ACTIVE", new_status, reason_code, authority)
            ]
            if record["current_version"] == version_label:
                record["current_version"] = None
            retracted = _retract_pinned(data, reference, version_label, now)
            self._install(data)
        except _Refusal as refusal:
            return self._error(refusal)
        updated = self.config.exhibits[reference]
        stored = None
        for candidate in updated.versions:
            if candidate.version_id == version_label:
                stored = candidate
                break
        return {
            "exhibit_reference": reference,
            "matter_number": matter,
            "document_version": version_label,
            "status": stored.status,
            "current_version": updated.current_version,
            "status_changed_on": stored.status_changed_on,
            "designation_changed_on": stored.designation_changed_on,
            "status_reason_code": stored.status_reason_code,
            "authority_reference": stored.authority_reference,
            "retracted_verifications": retracted,
        }

    @tool
    def change_permitted_audiences(
        self,
        exhibit_reference: str,
        matter_number: str,
        document_version: str,
        permitted_audiences: List[str],
        reason_code: str,
        authority_reference: Optional[str] = None,
    ) -> dict:
        """Replace the permitted audience set on one exhibit version.

        Args:
            exhibit_reference: Exact vault accession of the exhibit whose version audience set is replaced; full key only.
            matter_number: Docket number the exhibit must belong to, for example 2026-CV-04187.
            document_version: Exact version label whose permitted audiences are replaced, for example v2.
            permitted_audiences: Complete replacement set, each OUTSIDE-COUNSEL, EXPERT-ONLY or COURT; an empty array clears the set and duplicates are refused.
            reason_code: COUNSEL-WITHDRAWAL, COURT-ORDER, SUPERSEDED-BY-NEW-VERSION or CLERICAL-CORRECTION.
            authority_reference: Citation of the protective-order or counsel authority; required and must not be blank when the set adds or restores an audience, optional when it only narrows.

        Returns:
            {exhibit_reference, document_version, permitted_audiences after the change, changed, designation_changed_on, reason_code, authority_reference, retracted_verifications}. Every still-ACTIVE verification pinned to that version is retracted with reason VERSION-CHANGED even when the requested audience remains permitted; an identical set returns changed false with no audit entry and no retraction.
        """
        try:
            if not isinstance(permitted_audiences, list):
                raise _Refusal(
                    "INVALID-VALUE",
                    "permitted_audiences must be an array of audience codes; an empty array clears the set.",
                    "permitted_audiences",
                )
            requested: List[str] = []
            for item in permitted_audiences:
                if not isinstance(item, str) or item not in AUDIENCE_CODES:
                    raise _Refusal(
                        "INVALID-VALUE",
                        "Unknown audience code " + repr(item) + "; permitted audiences are OUTSIDE-COUNSEL, EXPERT-ONLY and COURT.",
                        "permitted_audiences",
                    )
                if item in requested:
                    raise _Refusal(
                        "INVALID-VALUE",
                        "Duplicate audience code " + repr(item) + " in permitted_audiences.",
                        "permitted_audiences",
                    )
                requested.append(item)
            if not isinstance(reason_code, str) or reason_code not in STATUS_REASON_CODES:
                raise _Refusal(
                    "INVALID-VALUE",
                    "reason_code must be COUNSEL-WITHDRAWAL, COURT-ORDER, SUPERSEDED-BY-NEW-VERSION or CLERICAL-CORRECTION.",
                    "reason_code",
                )
            authority: Optional[str] = None
            if authority_reference is not None:
                if not isinstance(authority_reference, str):
                    raise _Refusal(
                        "INVALID-VALUE", "authority_reference must be text when supplied.", "authority_reference"
                    )
                authority = authority_reference if authority_reference.strip() else None
            reference = _require_full_key(
                exhibit_reference, "exhibit_reference", EXHIBIT_REFERENCE_PATTERN, "the exhibit reference"
            )
            matter = _require_full_key(matter_number, "matter_number", MATTER_NUMBER_PATTERN, "the matter number")
            version_label = _require_version_label(document_version)
            exhibit, version = self._resolve_version(reference, matter, version_label)
            current_set = list(version.permitted_audiences)
            added = [code for code in requested if code not in current_set]
            if added and authority is None:
                raise _Refusal(
                    "AUTHORITY-REQUIRED",
                    "Adding or restoring a permitted audience requires a non-blank authority_reference citing the protective order or counsel instruction.",
                    "authority_reference",
                )
            if set(requested) == set(current_set):
                return {
                    "exhibit_reference": reference,
                    "document_version": version_label,
                    "permitted_audiences": current_set,
                    "changed": False,
                    "designation_changed_on": version.designation_changed_on,
                    "reason_code": reason_code,
                    "authority_reference": authority,
                    "retracted_verifications": [],
                }
            data = self.config.model_dump()
            record = data["exhibits"][reference]
            target = None
            for candidate in record["versions"]:
                if candidate["version_id"] == version_label:
                    target = candidate
                    break
            now = self.config.current_time
            previous = list(target["permitted_audiences"])
            target["permitted_audiences"] = requested
            target["designation_changed_on"] = now
            if added:
                target["authority_reference"] = authority
            target["designation_history"] = list(target["designation_history"]) + [
                _audit(
                    now,
                    "AUDIENCE",
                    _render_audiences(previous),
                    _render_audiences(requested),
                    reason_code,
                    authority,
                )
            ]
            retracted = _retract_pinned(data, reference, version_label, now)
            self._install(data)
        except _Refusal as refusal:
            return self._error(refusal)
        return {
            "exhibit_reference": reference,
            "document_version": version_label,
            "permitted_audiences": requested,
            "changed": True,
            "designation_changed_on": now,
            "reason_code": reason_code,
            "authority_reference": authority,
            "retracted_verifications": retracted,
        }

    @tool
    def retract_verification(
        self,
        verification_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retract a mistaken verification while keeping its original snapshot as read-only evidence.

        Args:
            verification_reference: Exact reference of the verification to retract, as issued at lodge time.
            reason_code: WRONG-VERSION, WRONG-AUDIENCE, WRONG-EXHIBIT or CLERICAL.
            note: Optional custodian note explaining the correction; stored and returned on later reads of the verification.

        Returns:
            {\"verification\": the same snapshot with status RETRACTED plus retraction_reason_code, retracted_on and retraction_note}. A replacement verification must be lodged separately; nothing is deleted.
        """
        try:
            reference = _require_full_key(
                verification_reference,
                "verification_reference",
                VERIFICATION_REFERENCE_PATTERN,
                "the verification reference",
            )
            if not isinstance(reason_code, str) or reason_code not in MANUAL_RETRACTION_CODES:
                raise _Refusal(
                    "INVALID-VALUE",
                    "reason_code must be WRONG-VERSION, WRONG-AUDIENCE, WRONG-EXHIBIT or CLERICAL.",
                    "reason_code",
                )
            if note is not None and not isinstance(note, str):
                raise _Refusal("INVALID-VALUE", "note must be text when supplied.", "note")
            record = self.config.verifications.get(reference)
            if record is None:
                raise _Refusal(
                    "NO-MATCH", "No verification matches that exact reference.", "verification_reference"
                )
            if record.status == "RETRACTED":
                raise _Refusal(
                    "ALREADY-RETRACTED",
                    "That verification is already retracted; a replacement must be lodged separately.",
                    "verification_reference",
                    extra={
                        "retraction_reason_code": record.retraction_reason_code,
                        "retracted_on": record.retracted_on,
                        "retraction_note": record.retraction_note,
                    },
                )
            data = self.config.model_dump()
            stored = data["verifications"][reference]
            now = self.config.current_time
            stored["status"] = "RETRACTED"
            stored["retraction_reason_code"] = reason_code
            stored["retracted_on"] = now
            stored["retraction_note"] = note
            self._install(data)
        except _Refusal as refusal:
            return self._error(refusal)
        return {"verification": self.config.verifications[reference].model_dump()}


DATABASE_SCHEMA = [
    RegistryAuditEntry,
    ExhibitVersion,
    ExhibitRecord,
    EvidenceSnapshot,
    ConditionResult,
    DisclosureVerification,
    DiscoveryVaultModel,
]

TOOL_CLASS = DiscoveryVault
