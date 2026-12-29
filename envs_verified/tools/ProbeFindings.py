"""ProbeFindings: City of Larkspur Office of Internal Audit findings register.

State module for the audit-findings member of the ComplianceProbe ecosystem. The
register holds locally authored findings, their evidence citations, the audit
manager's attested final checks and the immutable revision history. It never
mirrors the restricted voucher ledger and never stores a tipster identity.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CONFIDENTIALITY_TAG = "CONFIDENTIAL_SOURCE"
PROVENANCE_NOTE = (
    "Source: confidential informant; identity withheld by intake — see confidential-source tag"
)
REVIEW_DEADLINE = "2026-07-24T17:00:00-06:00"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

DispositionT = Literal["SUBSTANTIATED", "UNSUBSTANTIATED", "PROCEDURAL"]
CitationRoleT = Literal["SELECTED", "EXCLUDED"]
CitationTypeT = Literal[
    "MEETING_MINUTES",
    "FILE_VERSION",
    "STAFF_ASSIGNMENT",
    "VOUCHER_CERTIFICATION",
    "VOUCHER_POSTING",
]
ReasonCodeT = Literal[
    "DUPLICATE_POSTING",
    "POSTING_REVERSED",
    "SUPERSEDED_PACKET",
    "WRONG_NAMESAKE",
    "DIFFERENT_TRIP_WINDOW",
    "OUTSIDE_EXPENSE_WINDOW",
    "ASSIGNMENT_NOT_EFFECTIVE",
]
RetireReasonT = Literal[
    "INCORRECT_REFERENCE",
    "INCORRECT_ROLE",
    "SUPERSEDED_EVIDENCE",
    "SUBJECT_CHANGED",
]
CorrectionReasonT = Literal[
    "POSTING_REVERSED",
    "CERTIFICATION_SUPERSEDED",
    "EVIDENCE_CORRECTED",
    "FINDING_ERROR",
]
CheckOutcomeT = Literal[
    "CONFIRMED_DUPLICATE", "DUPLICATE_REVERSED", "NO_DUPLICATE", "INCONSISTENT"
]
LineStateT = Literal["POSTED", "REVERSED"]
ObservedStateT = Literal[
    "APPROVED", "CURRENT", "SUPERSEDED", "ISSUED", "VOIDED", "FINAL", "POSTED", "REVERSED"
]
CitationStateT = Literal["ACTIVE", "RETIRED"]

_STATES_BY_TYPE: Dict[str, List[str]] = {
    "MEETING_MINUTES": ["APPROVED"],
    "FILE_VERSION": ["CURRENT", "SUPERSEDED"],
    "STAFF_ASSIGNMENT": ["ISSUED", "VOIDED"],
    "VOUCHER_CERTIFICATION": ["FINAL", "SUPERSEDED"],
    "VOUCHER_POSTING": ["POSTED", "REVERSED", "SUPERSEDED"],
}
_BASIS_TYPES = [
    "MEETING_MINUTES",
    "FILE_VERSION",
    "STAFF_ASSIGNMENT",
    "VOUCHER_CERTIFICATION",
]
_REASON_CODES = set(ReasonCodeT.__args__)  # type: ignore[attr-defined]
_RETIRE_REASONS = set(RetireReasonT.__args__)  # type: ignore[attr-defined]
_CORRECTION_REASONS = set(CorrectionReasonT.__args__)  # type: ignore[attr-defined]
_OUTCOMES = set(CheckOutcomeT.__args__)  # type: ignore[attr-defined]
_DISPOSITIONS = set(DispositionT.__args__)  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- helpers


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _money(value, field: str):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, _err(
            "INVALID_AMOUNT", f"{field} must be a USD number with at most 2 decimal places.", field
        )
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None, _err("INVALID_AMOUNT", f"{field} must be a finite USD number.", field)
    if not amount.is_finite():
        return None, _err("INVALID_AMOUNT", f"{field} must be a finite USD number.", field)
    if amount < 0:
        return None, _err("INVALID_AMOUNT", f"{field} must be non-negative.", field)
    if -amount.as_tuple().exponent > 2:  # type: ignore[operator]
        return None, _err(
            "INVALID_AMOUNT", f"{field} must have at most 2 decimal places.", field
        )
    return float(amount.quantize(Decimal("0.01"))), None


def _cents(value: float) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value())


def _ts(value, field: str):
    if not isinstance(value, str) or not value.strip():
        return None, _err(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 timestamp with an explicit UTC offset.",
            field,
        )
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None, _err(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 timestamp with an explicit UTC offset, e.g. "
            "2026-07-20T14:00:00+00:00.",
            field,
        )
    if parsed.tzinfo is None:
        return None, _err(
            "INVALID_TIMESTAMP", f"{field} must carry an explicit UTC offset.", field
        )
    return parsed, None


def _req_str(value, field: str, no_whitespace: bool = False):
    if not isinstance(value, str):
        return None, _err("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not value.strip():
        return None, _err("INVALID_ARGUMENT", f"{field} must not be blank.", field)
    if no_whitespace and any(ch.isspace() for ch in value):
        return None, _err("INVALID_ARGUMENT", f"{field} must not contain whitespace.", field)
    return value, None


def _opt_str(value, field: str, max_len: Optional[int] = None):
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, _err("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not value.strip():
        return None, _err("INVALID_ARGUMENT", f"{field} must not be blank when supplied.", field)
    if max_len is not None and len(value) > max_len:
        return None, _err(
            "INVALID_ARGUMENT", f"{field} must be at most {max_len} characters.", field
        )
    return value, None


# ---------------------------------------------------------------------------- models


class PostingState(BaseModel):
    posting_reference: str = Field(description="Exact voucher posting reference observed.")
    state: LineStateT = Field(description="Observed posting state: POSTED or REVERSED.")
    observed_amount_usd: Optional[float] = Field(
        default=None, description="Observed posting amount in USD when the check records one."
    )


class Finding(BaseModel):
    finding_ref: str = Field(description="Local finding identifier.")
    case_ref: str = Field(description="Released case identifier; unique across findings.")
    release_ref: str = Field(description="Released-tip handoff citation.")
    confidentiality_tag: Literal["CONFIDENTIAL_SOURCE"] = Field(
        default=CONFIDENTIALITY_TAG, description="Fixed confidential-source tag."
    )
    provenance_note: str = Field(
        default=PROVENANCE_NOTE, description="Fixed source-redacted provenance phrase."
    )
    status: Literal["DRAFT", "FINAL"] = Field(default="DRAFT", description="DRAFT or FINAL.")
    revision: int = Field(default=1, ge=1, description="Published revision number.")
    supersedes_finding_revision: Optional[int] = Field(
        default=None, description="Prior published revision superseded by this one."
    )
    meeting_reference: Optional[str] = Field(
        default=None, description="Exact ProbeMinutes committee-and-date meeting reference."
    )
    subject_staff_id: Optional[str] = Field(
        default=None, description="Exact staff ID confirmed for the travel dates."
    )
    subject_confirmation_id: Optional[str] = Field(
        default=None, description="Exact assignment-confirmation reference for the subject."
    )
    attachment_version_ref: Optional[str] = Field(
        default=None, description="Exact attachment version cited as the evidentiary basis."
    )
    attachment_observed_state: Optional[Literal["CURRENT", "SUPERSEDED"]] = Field(
        default=None, description="State observed for the cited attachment version."
    )
    condition_summary: Optional[str] = Field(
        default=None, description="Bounded condition and effect statement."
    )
    criteria_summary: Optional[str] = Field(
        default=None, description="Bounded criteria and rule statement."
    )
    disposition: Optional[DispositionT] = Field(default=None, description="Published disposition.")
    reviewed_total_usd: Optional[float] = Field(
        default=None, description="Reviewed lodging total in USD."
    )
    duplicated_amount_usd: Optional[float] = Field(
        default=None, description="Duplicated amount in USD."
    )
    recoverable_amount_usd: float = Field(default=0.0, description="Recoverable amount in USD.")
    final_check_id: Optional[str] = Field(
        default=None, description="Active attested final check identifier."
    )
    review_deadline: str = Field(default=REVIEW_DEADLINE, description="Fixed review deadline.")
    late_basis_reason: Optional[str] = Field(
        default=None, description="Recorded basis for finalizing after the review deadline."
    )
    correction_reason_code: Optional[CorrectionReasonT] = Field(
        default=None, description="Reason code for the latest published correction."
    )
    correction_note: Optional[str] = Field(
        default=None, description="Bounded correction rationale for the latest correction."
    )
    evidence_updated_at: str = Field(description="Timestamp of the latest basis or citation change.")
    created_at: str = Field(description="Creation timestamp.")
    updated_at: str = Field(description="Latest update timestamp.")
    finalized_at: Optional[str] = Field(default=None, description="Publication timestamp.")


class EvidenceCitation(BaseModel):
    citation_id: str = Field(description="Local citation identifier.")
    finding_ref: str = Field(description="Owning finding identifier.")
    role: CitationRoleT = Field(description="SELECTED or EXCLUDED.")
    citation_type: CitationTypeT = Field(description="Kind of upstream evidence cited.")
    ref: str = Field(description="Exact upstream reference.")
    observed_state: ObservedStateT = Field(description="Upstream marker observed at citation time.")
    observed_amount_usd: Optional[float] = Field(
        default=None, description="Cited USD amount (duplicated amount for certifications)."
    )
    observed_reviewed_total_usd: Optional[float] = Field(
        default=None, description="Cited reviewed USD total for a certification."
    )
    observed_staff_id: Optional[str] = Field(
        default=None, description="Staff ID the cited evidence is asserted to belong to."
    )
    certification_reference: Optional[str] = Field(
        default=None, description="Owning certification for a voucher posting citation."
    )
    reason_code: Optional[ReasonCodeT] = Field(
        default=None, description="Reason code, required for exclusions."
    )
    note: Optional[str] = Field(default=None, description="Bounded evidence rationale.")
    citation_state: CitationStateT = Field(default="ACTIVE", description="ACTIVE or RETIRED.")
    retired_reason_code: Optional[RetireReasonT] = Field(
        default=None, description="Reason the citation was retired."
    )
    retired_note: Optional[str] = Field(default=None, description="Bounded retirement rationale.")
    created_at: str = Field(description="Citation timestamp.")
    retired_at: Optional[str] = Field(default=None, description="Retirement timestamp.")


class FinalCheck(BaseModel):
    final_check_id: str = Field(description="Local final check identifier.")
    finding_ref: str = Field(description="Owning finding identifier.")
    voucher_reference: str = Field(description="Exact voucher reference re-opened.")
    certification_reference: str = Field(description="Certification reference verified.")
    observed_staff_id: str = Field(description="Staff ID observed on the voucher evidence.")
    observed_ledger_revision: int = Field(ge=1, description="Ledger revision observed.")
    observed_as_of: str = Field(description="As-of timestamp reported by the voucher evidence.")
    observed_posting_states: List[PostingState] = Field(
        default_factory=list, description="Observed state of each cited posting reference."
    )
    observed_reviewed_total_usd: float = Field(description="Reviewed total observed in USD.")
    observed_duplicated_amount_usd: float = Field(description="Duplicated amount observed in USD.")
    check_outcome: CheckOutcomeT = Field(description="Attested verification outcome.")
    check_state: Literal["ACTIVE", "REPLACED"] = Field(
        default="ACTIVE", description="ACTIVE or REPLACED."
    )
    replaced_by_final_check_id: Optional[str] = Field(
        default=None, description="Check that replaced this one."
    )
    checked_at: str = Field(description="Attestation timestamp.")
    note: Optional[str] = Field(default=None, description="Bounded verification rationale.")


class FindingRevision(BaseModel):
    revision_id: str = Field(description="Local revision-record identifier.")
    finding_ref: str = Field(description="Owning finding identifier.")
    revision: int = Field(ge=1, description="Published revision number.")
    disposition: Optional[DispositionT] = Field(default=None, description="Published disposition.")
    reviewed_total_usd: Optional[float] = Field(default=None, description="Reviewed total in USD.")
    duplicated_amount_usd: Optional[float] = Field(default=None, description="Duplicated amount.")
    recoverable_amount_usd: float = Field(default=0.0, description="Recoverable amount in USD.")
    final_check_id: Optional[str] = Field(default=None, description="Check attested at publication.")
    correction_reason_code: Optional[CorrectionReasonT] = Field(
        default=None, description="Correction reason code, null for revision 1."
    )
    correction_note: Optional[str] = Field(default=None, description="Correction rationale.")
    finalized_at: str = Field(description="Publication timestamp of the revision.")
    selected_evidence: List[EvidenceCitation] = Field(
        default_factory=list, description="Selected citations as published."
    )
    excluded_evidence: List[EvidenceCitation] = Field(
        default_factory=list, description="Excluded citations as published."
    )
    final_check: Optional[FinalCheck] = Field(
        default=None, description="Final check as attested at publication."
    )


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Current instant in state.")
    findings: Dict[str, Finding] = Field(default_factory=dict, description="Findings by finding_ref.")
    citations: Dict[str, EvidenceCitation] = Field(
        default_factory=dict, description="Evidence citations by citation_id."
    )
    final_checks: Dict[str, FinalCheck] = Field(
        default_factory=dict, description="Final checks by final_check_id."
    )
    revisions: Dict[str, FindingRevision] = Field(
        default_factory=dict, description="Published revision snapshots by revision_id."
    )
    finding_seq: int = Field(default=0, description="Last issued finding sequence number.")
    citation_seq: int = Field(default=0, description="Last issued citation sequence number.")
    check_seq: int = Field(default=0, description="Last issued check sequence number.")
    revision_seq: int = Field(default=0, description="Last issued revision sequence number.")


AUTHORING_POLICY = {
    "seed": ["/findings", "/citations", "/final_checks", "/revisions"],
    "advance": [],
    "protected": [
        "/current_time",
        "/findings/*/finding_ref",
        "/findings/*/confidentiality_tag",
        "/findings/*/provenance_note",
        "/findings/*/review_deadline",
        "/findings/*/created_at",
        "/findings/*/finalized_at",
        "/citations/*/citation_id",
        "/citations/*/finding_ref",
        "/citations/*/citation_type",
        "/citations/*/ref",
        "/citations/*/created_at",
        "/final_checks/*/final_check_id",
        "/final_checks/*/finding_ref",
        "/final_checks/*/checked_at",
        "/revisions/*/revision_id",
        "/revisions/*/finding_ref",
        "/revisions/*/revision",
    ],
    "collections": {
        "/findings": {
            "key": "finding_ref",
            "counter": "/finding_seq",
            "counter_prefix": "FND-2026-",
            "counter_offset": 0,
        },
        "/citations": {
            "key": "citation_id",
            "counter": "/citation_seq",
            "counter_prefix": "CIT-2026-",
            "counter_offset": 0,
        },
        "/final_checks": {
            "key": "final_check_id",
            "counter": "/check_seq",
            "counter_prefix": "CHK-2026-",
            "counter_offset": 0,
        },
        "/revisions": {
            "key": "revision_id",
            "counter": "/revision_seq",
            "counter_prefix": "REV-2026-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks register identity or committed history."""

    findings = after.get("findings") or {}
    citations = after.get("citations") or {}
    checks = after.get("final_checks") or {}
    revisions = after.get("revisions") or {}
    old_findings = before.get("findings") or {}
    old_citations = before.get("citations") or {}
    old_revisions = before.get("revisions") or {}

    case_seen: Dict[str, str] = {}
    release_seen: Dict[str, str] = {}
    for key in sorted(findings):
        row = findings[key]
        if row.get("finding_ref") != key:
            raise ValueError(
                f"finding {key}: field finding_ref is {row.get('finding_ref')!r}; "
                f"it must equal the dictionary key {key!r}"
            )
        if row.get("confidentiality_tag") != CONFIDENTIALITY_TAG:
            raise ValueError(
                f"finding {key}: field confidentiality_tag must be {CONFIDENTIALITY_TAG!r}"
            )
        case_ref = row.get("case_ref")
        release_ref = row.get("release_ref")
        if not isinstance(case_ref, str) or not case_ref.strip():
            raise ValueError(f"finding {key}: field case_ref must be a non-blank string")
        if not isinstance(release_ref, str) or not release_ref.strip():
            raise ValueError(f"finding {key}: field release_ref must be a non-blank string")
        if case_ref in case_seen:
            raise ValueError(
                f"finding {key}: field case_ref {case_ref!r} is already used by "
                f"{case_seen[case_ref]!r}; case_ref must be unique (one finding per case)"
            )
        case_seen[case_ref] = key
        if release_ref in release_seen:
            raise ValueError(
                f"finding {key}: field release_ref {release_ref!r} is already paired with "
                f"{release_seen[release_ref]!r}; each release authorizes exactly one case"
            )
        release_seen[release_ref] = key
        check_id = row.get("final_check_id")
        if check_id is not None:
            check_row = checks.get(check_id)
            if check_row is None or check_row.get("finding_ref") != key:
                raise ValueError(
                    f"finding {key}: field final_check_id {check_id!r} must reference a final "
                    "check of this same finding"
                )
        old = old_findings.get(key)
        if old is not None:
            for immutable in ("case_ref", "release_ref", "confidentiality_tag", "created_at"):
                if old.get(immutable) != row.get(immutable):
                    raise ValueError(
                        f"finding {key}: field {immutable} is immutable on an existing finding; "
                        f"keep {old.get(immutable)!r}"
                    )
            if old.get("status") == "FINAL":
                for frozen in ("disposition", "finalized_at", "recoverable_amount_usd"):
                    if old.get(frozen) != row.get(frozen):
                        raise ValueError(
                            f"finding {key}: field {frozen} of a FINAL finding is committed "
                            "history; publish a correction revision instead of editing it"
                        )

    for key in sorted(citations):
        row = citations[key]
        if row.get("citation_id") != key:
            raise ValueError(
                f"citation {key}: field citation_id must equal the dictionary key {key!r}"
            )
        if row.get("finding_ref") not in findings:
            raise ValueError(
                f"citation {key}: field finding_ref {row.get('finding_ref')!r} must name an "
                "existing finding"
            )
        if row.get("role") == "EXCLUDED" and not row.get("reason_code"):
            raise ValueError(
                f"citation {key}: field reason_code is required for an EXCLUDED citation; "
                "use one of the published reason codes"
            )
        if row.get("citation_state") == "RETIRED" and not row.get("retired_reason_code"):
            raise ValueError(
                f"citation {key}: field retired_reason_code is required for a RETIRED citation"
            )
        old = old_citations.get(key)
        if old is not None:
            if old.get("citation_state") == "RETIRED" and row.get("citation_state") != "RETIRED":
                raise ValueError(
                    f"citation {key}: a RETIRED citation is committed history and cannot become "
                    "ACTIVE again"
                )

    for key in sorted(checks):
        row = checks[key]
        if row.get("final_check_id") != key:
            raise ValueError(
                f"final check {key}: field final_check_id must equal the dictionary key {key!r}"
            )
        if row.get("finding_ref") not in findings:
            raise ValueError(
                f"final check {key}: field finding_ref {row.get('finding_ref')!r} must name an "
                "existing finding"
            )

    for key in sorted(revisions):
        row = revisions[key]
        if row.get("revision_id") != key:
            raise ValueError(
                f"revision {key}: field revision_id must equal the dictionary key {key!r}"
            )
        if row.get("finding_ref") not in findings:
            raise ValueError(
                f"revision {key}: field finding_ref {row.get('finding_ref')!r} must name an "
                "existing finding"
            )
        old = old_revisions.get(key)
        if old is not None and old != row:
            raise ValueError(
                f"revision {key}: a published revision snapshot is committed history and cannot "
                "be rewritten"
            )


# ------------------------------------------------------------------------ environment


class ProbeFindings:
    """Findings register for the City of Larkspur Office of Internal Audit."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ internals

    def _now(self) -> str:
        return self.config.current_time

    def _lookup_finding(self, finding_ref):
        if not isinstance(finding_ref, str) or not finding_ref.strip():
            return None, _err(
                "FINDING_NOT_FOUND",
                "finding_ref must be an exact finding identifier returned by open_case.",
                "finding_ref",
            )
        finding = self.config.findings.get(finding_ref)
        if finding is None:
            return None, _err(
                "FINDING_NOT_FOUND",
                "No finding matches that exact identifier; use the finding_ref returned by "
                "open_case or by an earlier refusal-free call.",
                "finding_ref",
            )
        return finding, None

    def _find_by_case(self, case_ref: str):
        for finding in self.config.findings.values():
            if finding.case_ref == case_ref:
                return finding
        return None

    def _find_by_release(self, release_ref: str):
        for finding in self.config.findings.values():
            if finding.release_ref == release_ref:
                return finding
        return None

    def _alloc_id(self, seq_attr: str, prefix: str, existing: List[str]) -> str:
        value = getattr(self.config, seq_attr)
        number = value if isinstance(value, int) and value > 0 else 0
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in existing:
                break
        setattr(self.config, seq_attr, number)
        return candidate

    def _citation_ids_in_use(self) -> List[str]:
        used = list(self.config.citations.keys())
        for revision in self.config.revisions.values():
            used.extend(c.citation_id for c in revision.selected_evidence)
            used.extend(c.citation_id for c in revision.excluded_evidence)
        return used

    def _finding_citations(self, finding_ref: str) -> List[EvidenceCitation]:
        rows = [c for c in self.config.citations.values() if c.finding_ref == finding_ref]
        rows.sort(key=lambda c: (c.created_at, c.citation_id))
        return rows

    def _active_citations(
        self, finding_ref: str, role: Optional[str] = None, citation_type: Optional[str] = None
    ) -> List[EvidenceCitation]:
        rows = [c for c in self._finding_citations(finding_ref) if c.citation_state == "ACTIVE"]
        if role is not None:
            rows = [c for c in rows if c.role == role]
        if citation_type is not None:
            rows = [c for c in rows if c.citation_type == citation_type]
        return rows

    def _finding_checks(self, finding_ref: str) -> List[FinalCheck]:
        rows = [c for c in self.config.final_checks.values() if c.finding_ref == finding_ref]
        rows.sort(key=lambda c: (c.checked_at, c.final_check_id))
        return rows

    def _active_check(self, finding_ref: str) -> Optional[FinalCheck]:
        for check in self._finding_checks(finding_ref):
            if check.check_state == "ACTIVE":
                return check
        return None

    # -------------------------------------------------------------------- views

    def _finding_view(self, f: Finding) -> dict:
        return {
            "finding_ref": f.finding_ref,
            "case_ref": f.case_ref,
            "release_ref": f.release_ref,
            "confidentiality_tag": f.confidentiality_tag,
            "provenance_note": f.provenance_note,
            "status": f.status,
            "revision": f.revision,
            "supersedes_finding_revision": f.supersedes_finding_revision,
            "meeting_reference": f.meeting_reference,
            "subject_staff_id": f.subject_staff_id,
            "subject_confirmation_id": f.subject_confirmation_id,
            "attachment_version_ref": f.attachment_version_ref,
            "attachment_observed_state": f.attachment_observed_state,
            "condition_summary": f.condition_summary,
            "criteria_summary": f.criteria_summary,
            "disposition": f.disposition,
            "reviewed_total_usd": f.reviewed_total_usd,
            "duplicated_amount_usd": f.duplicated_amount_usd,
            "recoverable_amount_usd": f.recoverable_amount_usd,
            "final_check_id": f.final_check_id,
            "review_deadline": f.review_deadline,
            "late_basis_reason": f.late_basis_reason,
            "correction_reason_code": f.correction_reason_code,
            "correction_note": f.correction_note,
            "evidence_updated_at": f.evidence_updated_at,
            "created_at": f.created_at,
            "updated_at": f.updated_at,
            "finalized_at": f.finalized_at,
        }

    def _citation_view(self, c: EvidenceCitation) -> dict:
        return {
            "citation_id": c.citation_id,
            "role": c.role,
            "citation_type": c.citation_type,
            "ref": c.ref,
            "observed_state": c.observed_state,
            "observed_amount_usd": c.observed_amount_usd,
            "observed_reviewed_total_usd": c.observed_reviewed_total_usd,
            "observed_staff_id": c.observed_staff_id,
            "certification_reference": c.certification_reference,
            "reason_code": c.reason_code,
            "note": c.note,
            "citation_state": c.citation_state,
            "retired_reason_code": c.retired_reason_code,
            "retired_note": c.retired_note,
            "created_at": c.created_at,
            "retired_at": c.retired_at,
        }

    def _check_view(self, chk: FinalCheck) -> dict:
        return {
            "final_check_id": chk.final_check_id,
            "finding_ref": chk.finding_ref,
            "voucher_reference": chk.voucher_reference,
            "certification_reference": chk.certification_reference,
            "observed_staff_id": chk.observed_staff_id,
            "observed_ledger_revision": chk.observed_ledger_revision,
            "observed_as_of": chk.observed_as_of,
            "observed_posting_states": [
                {
                    "posting_reference": p.posting_reference,
                    "state": p.state,
                    "observed_amount_usd": p.observed_amount_usd,
                }
                for p in chk.observed_posting_states
            ],
            "observed_reviewed_total_usd": chk.observed_reviewed_total_usd,
            "observed_duplicated_amount_usd": chk.observed_duplicated_amount_usd,
            "check_outcome": chk.check_outcome,
            "check_state": chk.check_state,
            "replaced_by_final_check_id": chk.replaced_by_final_check_id,
            "checked_at": chk.checked_at,
            "note": chk.note,
        }

    def _revision_view(self, rev: FindingRevision) -> dict:
        return {
            "revision_id": rev.revision_id,
            "finding_ref": rev.finding_ref,
            "revision": rev.revision,
            "disposition": rev.disposition,
            "reviewed_total_usd": rev.reviewed_total_usd,
            "duplicated_amount_usd": rev.duplicated_amount_usd,
            "recoverable_amount_usd": rev.recoverable_amount_usd,
            "final_check_id": rev.final_check_id,
            "correction_reason_code": rev.correction_reason_code,
            "correction_note": rev.correction_note,
            "finalized_at": rev.finalized_at,
            "selected_evidence": [self._citation_view(c) for c in rev.selected_evidence],
            "excluded_evidence": [self._citation_view(c) for c in rev.excluded_evidence],
            "final_check": self._check_view(rev.final_check) if rev.final_check else None,
        }

    def _posting_states(self, entries, field: str, with_amount: bool):
        if not isinstance(entries, list) or not entries:
            return None, _err(
                "INVALID_ARGUMENT",
                f"{field} must be a non-empty array of objects with posting_reference and state.",
                field,
            )
        rows: List[PostingState] = []
        seen: List[str] = []
        for entry in entries:
            if not isinstance(entry, dict):
                return None, _err(
                    "INVALID_ARGUMENT",
                    f"{field} entries must be objects with posting_reference and state.",
                    field,
                )
            ref = entry.get("posting_reference")
            if not isinstance(ref, str) or not ref.strip():
                return None, _err(
                    "INVALID_ARGUMENT",
                    f"{field} entry posting_reference must be a non-blank string.",
                    "posting_reference",
                )
            if ref in seen:
                return None, _err(
                    "DUPLICATE_POSTING_REFERENCE",
                    f"{field} lists posting_reference {ref!r} more than once.",
                    field,
                )
            seen.append(ref)
            state = entry.get("state")
            if state not in ("POSTED", "REVERSED"):
                return None, _err(
                    "INVALID_ARGUMENT",
                    f"{field} entry state must be POSTED or REVERSED.",
                    "state",
                )
            amount = None
            if with_amount:
                amount, amount_err = _money(entry.get("observed_amount_usd"), "observed_amount_usd")
                if amount_err:
                    return None, amount_err
            rows.append(PostingState(posting_reference=ref, state=state, observed_amount_usd=amount))
        return rows, None

    def _outcome_consistent(
        self, outcome: str, states: List[PostingState], duplicated_cents: int, allow_inconsistent: bool
    ) -> bool:
        posted = [s for s in states if s.state == "POSTED"]
        reversed_rows = [s for s in states if s.state == "REVERSED"]
        if outcome == "CONFIRMED_DUPLICATE":
            return (
                len(states) >= 2
                and len(reversed_rows) == 0
                and len(posted) == len(states)
                and duplicated_cents > 0
            )
        if outcome == "DUPLICATE_REVERSED":
            return len(states) >= 2 and len(reversed_rows) >= 1
        if outcome == "NO_DUPLICATE":
            return duplicated_cents == 0 and len(posted) >= 1
        if outcome == "INCONSISTENT":
            return allow_inconsistent
        return False

    def _snapshot(self, finding: Finding, check: Optional[FinalCheck]) -> FindingRevision:
        active = [
            c.model_copy(deep=True)
            for c in self._finding_citations(finding.finding_ref)
            if c.citation_state == "ACTIVE"
        ]
        revision_id = self._alloc_id(
            "revision_seq", "REV-2026-", list(self.config.revisions.keys())
        )
        return FindingRevision(
            revision_id=revision_id,
            finding_ref=finding.finding_ref,
            revision=finding.revision,
            disposition=finding.disposition,
            reviewed_total_usd=finding.reviewed_total_usd,
            duplicated_amount_usd=finding.duplicated_amount_usd,
            recoverable_amount_usd=finding.recoverable_amount_usd,
            final_check_id=finding.final_check_id,
            correction_reason_code=finding.correction_reason_code,
            correction_note=finding.correction_note,
            finalized_at=finding.finalized_at or self._now(),
            selected_evidence=[c for c in active if c.role == "SELECTED"],
            excluded_evidence=[c for c in active if c.role == "EXCLUDED"],
            final_check=check.model_copy(deep=True) if check is not None else None,
        )

    # ------------------------------------------------------------------ tools

    @tool
    def open_case(self, release_ref: str, case_ref: str) -> dict:
        """Open the findings-register case from the exact released-tip citation pair.

        Args:
            release_ref: Exact non-blank release citation published by the confidential-tip
                intake; it must contain no whitespace and is stored only as provenance.
            case_ref: Exact released case identifier for the same tip; unique across findings
                and the alternate exact lookup key for get_finding.

        Returns:
            dict: created flag, finding_ref, case_ref, status, revision, confidentiality_tag and
            provenance_note. Re-opening the same pair returns created=false and changes nothing.
        """
        release_ref, release_err = _req_str(release_ref, "release_ref", no_whitespace=True)
        if release_err:
            return release_err
        case_ref, case_err = _req_str(case_ref, "case_ref")
        if case_err:
            return case_err
        existing = self._find_by_case(case_ref)
        if existing is not None:
            if existing.release_ref != release_ref:
                return _err(
                    "CASE_IDENTITY_CONFLICT",
                    "The case and release references do not form the existing one-to-one case "
                    "pair; open the recorded finding by its own case identifier.",
                    "case_ref",
                )
            return {
                "created": False,
                "finding_ref": existing.finding_ref,
                "case_ref": existing.case_ref,
                "status": existing.status,
                "revision": existing.revision,
                "confidentiality_tag": existing.confidentiality_tag,
                "provenance_note": existing.provenance_note,
            }
        paired = self._find_by_release(release_ref)
        if paired is not None:
            return _err(
                "CASE_IDENTITY_CONFLICT",
                "That release citation already authorizes a different case; one release pairs "
                "with exactly one case identifier.",
                "release_ref",
            )
        now = self._now()
        finding_ref = self._alloc_id("finding_seq", "FND-2026-", list(self.config.findings.keys()))
        finding = Finding(
            finding_ref=finding_ref,
            case_ref=case_ref,
            release_ref=release_ref,
            created_at=now,
            updated_at=now,
            evidence_updated_at=now,
        )
        self.config.findings[finding_ref] = finding
        return {
            "created": True,
            "finding_ref": finding.finding_ref,
            "case_ref": finding.case_ref,
            "status": finding.status,
            "revision": finding.revision,
            "confidentiality_tag": finding.confidentiality_tag,
            "provenance_note": finding.provenance_note,
        }

    @tool
    def set_finding_basis(
        self,
        finding_ref: str,
        case_ref: Optional[str] = None,
        release_ref: Optional[str] = None,
        meeting_reference: Optional[str] = None,
        subject_staff_id: Optional[str] = None,
        subject_confirmation_id: Optional[str] = None,
        attachment_version_ref: Optional[str] = None,
        attachment_observed_state: Optional[str] = None,
        condition_summary: Optional[str] = None,
        criteria_summary: Optional[str] = None,
    ) -> dict:
        """Set or correct the case identity, subject, meeting, attachment basis and summaries.

        Only a DRAFT finding can be changed, omitted fields stay as they are, and no citation is
        rewritten, so citations must stay consistent with the resulting basis.

        Args:
            finding_ref: Exact finding identifier returned by open_case.
            case_ref: Optional replacement exact case reference; omit to keep the current value.
            release_ref: Optional replacement exact release citation; omit to keep the current one.
            meeting_reference: Optional exact committee-and-date meeting reference from the release.
            subject_staff_id: Optional exact staff ID confirmed for the travel dates; supply with
                subject_confirmation_id.
            subject_confirmation_id: Optional exact assignment-confirmation reference; supply with
                subject_staff_id.
            attachment_version_ref: Optional exact attachment version reference; supply with
                attachment_observed_state.
            attachment_observed_state: CURRENT or SUPERSEDED; only CURRENT is accepted as basis.
            condition_summary: Optional condition/effect statement, at most 2000 characters.
            criteria_summary: Optional criteria/rule statement, at most 2000 characters.

        Returns:
            dict: the updated basis fields plus evidence_updated_at; later citations and the final
            check must match the recorded subject and attachment version.
        """
        finding, finding_err = self._lookup_finding(finding_ref)
        if finding_err:
            return finding_err
        if finding.status != "DRAFT":
            return _err(
                "FINDING_FINAL",
                "A FINAL finding is immutable; publish a correction revision instead of editing "
                "its basis.",
                "finding_ref",
            )
        patch = {}
        if case_ref is not None:
            value, value_err = _req_str(case_ref, "case_ref")
            if value_err:
                return value_err
            patch["case_ref"] = value
        if release_ref is not None:
            value, value_err = _req_str(release_ref, "release_ref", no_whitespace=True)
            if value_err:
                return value_err
            patch["release_ref"] = value
        if meeting_reference is not None:
            value, value_err = _req_str(meeting_reference, "meeting_reference")
            if value_err:
                return value_err
            patch["meeting_reference"] = value
        if (subject_staff_id is None) != (subject_confirmation_id is None):
            return _err(
                "INCOMPLETE_PAIR",
                "subject_staff_id and subject_confirmation_id must be supplied together.",
                "subject_staff_id" if subject_staff_id is None else "subject_confirmation_id",
            )
        if subject_staff_id is not None:
            value, value_err = _req_str(subject_staff_id, "subject_staff_id")
            if value_err:
                return value_err
            patch["subject_staff_id"] = value
            value, value_err = _req_str(subject_confirmation_id, "subject_confirmation_id")
            if value_err:
                return value_err
            patch["subject_confirmation_id"] = value
        if (attachment_version_ref is None) != (attachment_observed_state is None):
            return _err(
                "INCOMPLETE_PAIR",
                "attachment_version_ref and attachment_observed_state must be supplied together.",
                "attachment_version_ref"
                if attachment_version_ref is None
                else "attachment_observed_state",
            )
        if attachment_version_ref is not None:
            value, value_err = _req_str(attachment_version_ref, "attachment_version_ref")
            if value_err:
                return value_err
            patch["attachment_version_ref"] = value
            if attachment_observed_state not in ("CURRENT", "SUPERSEDED"):
                return _err(
                    "INVALID_ARGUMENT",
                    "attachment_observed_state must be CURRENT or SUPERSEDED for a file version.",
                    "attachment_observed_state",
                )
            if attachment_observed_state != "CURRENT":
                return _err(
                    "ATTACHMENT_NOT_CURRENT",
                    "Only an attachment version observed CURRENT may be recorded as the "
                    "evidentiary basis; a SUPERSEDED version is citable only as an exclusion.",
                    "attachment_observed_state",
                )
            patch["attachment_observed_state"] = attachment_observed_state
        if condition_summary is not None:
            value, value_err = _opt_str(condition_summary, "condition_summary", 2000)
            if value_err:
                return value_err
            patch["condition_summary"] = value
        if criteria_summary is not None:
            value, value_err = _opt_str(criteria_summary, "criteria_summary", 2000)
            if value_err:
                return value_err
            patch["criteria_summary"] = value
        if not patch:
            return _err(
                "EMPTY_PATCH",
                "Supply at least one basis field to set or correct.",
                "finding_ref",
            )
        new_case = patch.get("case_ref", finding.case_ref)
        new_release = patch.get("release_ref", finding.release_ref)
        other = self._find_by_case(new_case)
        if other is not None and other.finding_ref != finding.finding_ref:
            return _err(
                "CASE_IDENTITY_CONFLICT",
                "That case reference already identifies another finding; one finding exists per "
                "released case.",
                "case_ref",
            )
        other = self._find_by_release(new_release)
        if other is not None and other.finding_ref != finding.finding_ref:
            return _err(
                "CASE_IDENTITY_CONFLICT",
                "That release citation already authorizes another finding; one release pairs with "
                "exactly one case.",
                "release_ref",
            )
        now = self._now()
        patch["updated_at"] = now
        patch["evidence_updated_at"] = now
        updated = finding.model_copy(update=patch)
        self.config.findings[finding.finding_ref] = updated
        return {
            "finding_ref": updated.finding_ref,
            "status": updated.status,
            "case_ref": updated.case_ref,
            "release_ref": updated.release_ref,
            "meeting_reference": updated.meeting_reference,
            "subject_staff_id": updated.subject_staff_id,
            "subject_confirmation_id": updated.subject_confirmation_id,
            "attachment_version_ref": updated.attachment_version_ref,
            "attachment_observed_state": updated.attachment_observed_state,
            "condition_summary": updated.condition_summary,
            "criteria_summary": updated.criteria_summary,
            "evidence_updated_at": updated.evidence_updated_at,
        }

    @tool
    def cite_evidence(
        self,
        finding_ref: str,
        role: str,
        citation_type: str,
        ref: str,
        observed_state: str,
        observed_amount_usd: Optional[float] = None,
        observed_reviewed_total_usd: Optional[float] = None,
        observed_staff_id: Optional[str] = None,
        certification_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Append one selected or excluded evidence citation to a draft finding.

        The citation stores the exact upstream reference plus the single fact observed when it
        was cited. Replacement means retire-then-cite, and only one active selected citation of
        each basis type (minutes, file version, staff assignment, voucher certification) may
        count at a time.

        Args:
            finding_ref: Exact draft finding identifier.
            role: SELECTED or EXCLUDED; an exclusion needs a reason code and must not describe
                the subject as its own exclusion.
            citation_type: MEETING_MINUTES, FILE_VERSION, STAFF_ASSIGNMENT,
                VOUCHER_CERTIFICATION or VOUCHER_POSTING.
            ref: Exact upstream reference: meeting reference, file version reference, staff
                confirmation reference, voucher certification reference or posting reference.
            observed_state: APPROVED for minutes; CURRENT or SUPERSEDED for files; ISSUED or
                VOIDED for staff assignments; FINAL or SUPERSEDED for certifications; POSTED,
                REVERSED or SUPERSEDED for postings.
            observed_amount_usd: 2-decimal USD amount, required for postings and certifications
                (the duplicated amount), omitted for other types.
            observed_reviewed_total_usd: 2-decimal reviewed USD total, required for
                certifications and omitted otherwise.
            observed_staff_id: Exact staff ID asserted by a staff assignment or certification
                citation; required for those types and omitted otherwise.
            certification_reference: For a voucher posting only, the exact active selected
                certification reference that covers the posting.
            reason_code: DUPLICATE_POSTING, POSTING_REVERSED, SUPERSEDED_PACKET, WRONG_NAMESAKE,
                DIFFERENT_TRIP_WINDOW, OUTSIDE_EXPENSE_WINDOW or ASSIGNMENT_NOT_EFFECTIVE;
                required for exclusions and for a selected reversed posting.
            note: Optional bounded rationale, at most 500 characters; no source identity.

        Returns:
            dict: the stored citation with citation_id, role, type, ref, observed state and
            amounts, reason code and citation_state ACTIVE; finalization later consumes it.
        """
        finding, finding_err = self._lookup_finding(finding_ref)
        if finding_err:
            return finding_err
        if finding.status != "DRAFT":
            return _err(
                "FINDING_FINAL",
                "A FINAL finding is immutable; publish a correction revision instead of citing "
                "new evidence.",
                "finding_ref",
            )
        if role not in ("SELECTED", "EXCLUDED"):
            return _err("INVALID_ARGUMENT", "role must be SELECTED or EXCLUDED.", "role")
        if citation_type not in _STATES_BY_TYPE:
            return _err(
                "INVALID_ARGUMENT",
                "citation_type must be MEETING_MINUTES, FILE_VERSION, STAFF_ASSIGNMENT, "
                "VOUCHER_CERTIFICATION or VOUCHER_POSTING.",
                "citation_type",
            )
        ref, ref_err = _req_str(ref, "ref")
        if ref_err:
            return ref_err
        if observed_state not in _STATES_BY_TYPE[citation_type]:
            allowed = ", ".join(_STATES_BY_TYPE[citation_type])
            return _err(
                "INVALID_STATE",
                f"Observed state for a {citation_type} citation must be one of {allowed}.",
                "observed_state",
            )
        note, note_err = _opt_str(note, "note", 500)
        if note_err:
            return note_err
        reason = None
        if reason_code is not None:
            if reason_code not in _REASON_CODES:
                return _err(
                    "INVALID_REASON_CODE",
                    "Unsupported reason code; use one of the published evidence reason codes.",
                    "reason_code",
                )
            reason = reason_code
        if role == "EXCLUDED" and reason is None:
            return _err(
                "REASON_CODE_REQUIRED",
                "An EXCLUDED citation requires a reason code so the exclusion is inspectable.",
                "reason_code",
            )
        subject = finding.subject_staff_id
        amount = None
        reviewed = None
        if citation_type in ("MEETING_MINUTES", "FILE_VERSION", "STAFF_ASSIGNMENT"):
            if observed_amount_usd is not None or observed_reviewed_total_usd is not None:
                return _err(
                    "FIELD_NOT_ALLOWED",
                    f"A {citation_type} citation records no USD amount; omit the amount fields.",
                    "observed_amount_usd",
                )
        elif citation_type == "VOUCHER_CERTIFICATION":
            amount, amount_err = _money(observed_amount_usd, "observed_amount_usd")
            if amount_err:
                return amount_err
            reviewed, reviewed_err = _money(
                observed_reviewed_total_usd, "observed_reviewed_total_usd"
            )
            if reviewed_err:
                return reviewed_err
            if _cents(reviewed) < _cents(amount):
                return _err(
                    "AMOUNT_MISMATCH",
                    "observed_reviewed_total_usd must be at least observed_amount_usd (the "
                    "duplicated amount) and neither may be negative.",
                    "observed_reviewed_total_usd",
                )
        else:
            if observed_reviewed_total_usd is not None:
                return _err(
                    "FIELD_NOT_ALLOWED",
                    "A VOUCHER_POSTING citation records only its own amount; omit "
                    "observed_reviewed_total_usd.",
                    "observed_reviewed_total_usd",
                )
            amount, amount_err = _money(observed_amount_usd, "observed_amount_usd")
            if amount_err:
                return amount_err
        staff = None
        if citation_type in ("STAFF_ASSIGNMENT", "VOUCHER_CERTIFICATION"):
            staff, staff_err = _req_str(observed_staff_id, "observed_staff_id")
            if staff_err:
                return _err(
                    "STAFF_REQUIRED",
                    "A STAFF_ASSIGNMENT or VOUCHER_CERTIFICATION citation must state the exact "
                    "observed_staff_id it belongs to so namesakes stay separable.",
                    "observed_staff_id",
                )
        elif observed_staff_id is not None:
            return _err(
                "FIELD_NOT_ALLOWED",
                "This citation type does not record a staff ID; omit observed_staff_id.",
                "observed_staff_id",
            )
        cert_ref = None
        if citation_type == "VOUCHER_POSTING":
            cert_ref, cert_err = _req_str(certification_reference, "certification_reference")
            if cert_err:
                return self._cert_not_selected()
            certs = [
                c
                for c in self._active_citations(
                    finding.finding_ref, "SELECTED", "VOUCHER_CERTIFICATION"
                )
                if c.ref == cert_ref
            ]
            if not certs:
                return self._cert_not_selected()
        elif certification_reference is not None:
            return _err(
                "FIELD_NOT_ALLOWED",
                "certification_reference applies only to a VOUCHER_POSTING citation.",
                "certification_reference",
            )
        if role == "EXCLUDED" and staff is not None and subject is not None and staff == subject:
            return _err(
                "SAME_SUBJECT_EXCLUSION",
                "An excluded citation must carry a different staff ID from the finding subject; "
                "the subject cannot be its own exclusion.",
                "observed_staff_id",
            )
        if citation_type in ("STAFF_ASSIGNMENT", "VOUCHER_CERTIFICATION") and subject is None:
            return _err(
                "SUBJECT_REQUIRED",
                "Record the finding subject with set_finding_basis before citing staff or "
                "certification evidence, so the citation can be matched to it.",
                "finding_ref",
            )
        if citation_type == "MEETING_MINUTES" and role == "SELECTED":
            if finding.meeting_reference is None:
                return _err(
                    "SUBJECT_REQUIRED",
                    "Record the released meeting pointer with set_finding_basis before citing "
                    "selected minutes.",
                    "finding_ref",
                )
            if ref != finding.meeting_reference:
                return _err(
                    "MEETING_MISMATCH",
                    "A selected minutes citation must cite the meeting reference recorded on the "
                    "finding.",
                    "ref",
                )
        if citation_type == "FILE_VERSION":
            if role == "SELECTED" and observed_state != "CURRENT":
                return _err(
                    "FILE_VERSION_NOT_CURRENT",
                    "A selected file version must be observed CURRENT; a SUPERSEDED version is "
                    "admissible only as an excluded history citation.",
                    "observed_state",
                )
            if role == "EXCLUDED":
                if observed_state != "SUPERSEDED" or reason != "SUPERSEDED_PACKET":
                    return _err(
                        "INVALID_STATE",
                        "An excluded file version must be observed SUPERSEDED and carry reason "
                        "SUPERSEDED_PACKET.",
                        "observed_state" if observed_state != "SUPERSEDED" else "reason_code",
                    )
        if citation_type == "STAFF_ASSIGNMENT":
            if role == "SELECTED":
                if observed_state != "ISSUED":
                    return _err(
                        "INVALID_STATE",
                        "A selected staff assignment must be observed ISSUED.",
                        "observed_state",
                    )
                if staff != subject:
                    return _err(
                        "STAFF_MISMATCH",
                        "A selected staff assignment must carry the finding subject staff ID.",
                        "observed_staff_id",
                    )
            else:
                if staff == subject:
                    return _err(
                        "SAME_SUBJECT_EXCLUSION",
                        "An excluded staff assignment must carry a different staff ID from the "
                        "finding subject.",
                        "observed_staff_id",
                    )
                if reason not in ("WRONG_NAMESAKE", "ASSIGNMENT_NOT_EFFECTIVE"):
                    return _err(
                        "INVALID_REASON_CODE",
                        "An excluded staff assignment requires reason WRONG_NAMESAKE or "
                        "ASSIGNMENT_NOT_EFFECTIVE.",
                        "reason_code",
                    )
        if citation_type == "VOUCHER_CERTIFICATION":
            if role == "SELECTED":
                if observed_state != "FINAL":
                    return _err(
                        "INVALID_STATE",
                        "A selected voucher certification must be observed FINAL.",
                        "observed_state",
                    )
                if staff != subject:
                    return _err(
                        "STAFF_MISMATCH",
                        "A selected voucher certification must carry the finding subject staff ID.",
                        "observed_staff_id",
                    )
            else:
                if staff == subject:
                    return _err(
                        "SAME_SUBJECT_EXCLUSION",
                        "An excluded voucher certification must carry a different staff ID from "
                        "the finding subject.",
                        "observed_staff_id",
                    )
                if reason not in ("DIFFERENT_TRIP_WINDOW", "OUTSIDE_EXPENSE_WINDOW"):
                    return _err(
                        "INVALID_REASON_CODE",
                        "An excluded voucher certification requires reason "
                        "DIFFERENT_TRIP_WINDOW or OUTSIDE_EXPENSE_WINDOW.",
                        "reason_code",
                    )
        if citation_type == "VOUCHER_POSTING":
            if role == "SELECTED":
                if observed_state == "REVERSED" and reason != "POSTING_REVERSED":
                    return _err(
                        "REASON_CODE_REQUIRED",
                        "A selected posting observed REVERSED requires reason POSTING_REVERSED.",
                        "reason_code",
                    )
            elif observed_state != "SUPERSEDED":
                return _err(
                    "INVALID_STATE",
                    "An excluded posting citation must be observed SUPERSEDED history.",
                    "observed_state",
                )
        for existing in self._active_citations(finding.finding_ref):
            if existing.citation_type == citation_type and existing.ref == ref:
                return _err(
                    "DUPLICATE_CITATION",
                    "An active citation for this type and reference already exists; retire it "
                    "before citing again.",
                    "ref",
                )
        if role == "SELECTED" and citation_type in _BASIS_TYPES:
            if self._active_citations(finding.finding_ref, "SELECTED", citation_type):
                return _err(
                    "SELECTED_BASIS_EXISTS",
                    "Only one active selected citation of this basis type may count; retire the "
                    "existing one first so the replacement stays visible as history.",
                    "citation_type",
                )
        now = self._now()
        citation_id = self._alloc_id("citation_seq", "CIT-2026-", self._citation_ids_in_use())
        citation = EvidenceCitation(
            citation_id=citation_id,
            finding_ref=finding.finding_ref,
            role=role,
            citation_type=citation_type,
            ref=ref,
            observed_state=observed_state,
            observed_amount_usd=amount,
            observed_reviewed_total_usd=reviewed,
            observed_staff_id=staff,
            certification_reference=cert_ref,
            reason_code=reason,
            note=note,
            created_at=now,
        )
        self.config.citations[citation_id] = citation
        self.config.findings[finding.finding_ref] = finding.model_copy(
            update={"updated_at": now, "evidence_updated_at": now}
        )
        result = {"finding_ref": citation.finding_ref}
        result.update(self._citation_view(citation))
        return result

    def _cert_not_selected(self) -> dict:
        return _err(
            "CERTIFICATION_NOT_SELECTED",
            "A VOUCHER_POSTING citation must name the exact active selected certification "
            "that covers the posting.",
            "certification_reference",
        )

    @tool
    def retire_citation(
        self,
        finding_ref: str,
        citation_id: str,
        retired_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a mistaken active citation on a draft finding while preserving its history.

        A retired citation stays readable but no longer satisfies finalization prerequisites;
        this is the recovery path for a wrong reference, wrong role or superseded evidence.

        Args:
            finding_ref: Exact finding identifier that owns the citation.
            citation_id: Exact citation identifier returned by cite_evidence or get_finding.
            retired_reason_code: INCORRECT_REFERENCE, INCORRECT_ROLE, SUPERSEDED_EVIDENCE or
                SUBJECT_CHANGED.
            note: Optional bounded retirement rationale, at most 500 characters.

        Returns:
            dict: citation_id, finding_ref, citation_state RETIRED, retired_reason_code and
            retired_at; cite the corrected evidence afterwards.
        """
        finding, finding_err = self._lookup_finding(finding_ref)
        if finding_err:
            return finding_err
        if finding.status != "DRAFT":
            return _err(
                "FINDING_FINAL",
                "A citation on a FINAL finding cannot be retired; publish a correction revision "
                "instead.",
                "finding_ref",
            )
        citation_id, citation_err = _req_str(citation_id, "citation_id")
        if citation_err:
            return citation_err
        citation = self.config.citations.get(citation_id)
        if citation is None or citation.finding_ref != finding.finding_ref:
            return _err(
                "CITATION_NOT_ACTIVE",
                "Only an active citation of this finding can be retired; use the citation_id "
                "returned by cite_evidence.",
                "citation_id",
            )
        if citation.citation_state != "ACTIVE":
            return _err(
                "CITATION_NOT_ACTIVE",
                "Only an active citation of this finding can be retired; it is already retired.",
                "citation_id",
            )
        if retired_reason_code not in _RETIRE_REASONS:
            return _err(
                "INVALID_REASON_CODE",
                "retired_reason_code must be INCORRECT_REFERENCE, INCORRECT_ROLE, "
                "SUPERSEDED_EVIDENCE or SUBJECT_CHANGED.",
                "retired_reason_code",
            )
        note, note_err = _opt_str(note, "note", 500)
        if note_err:
            return note_err
        now = self._now()
        retired = citation.model_copy(
            update={
                "citation_state": "RETIRED",
                "retired_reason_code": retired_reason_code,
                "retired_note": note,
                "retired_at": now,
            }
        )
        self.config.citations[citation_id] = retired
        self.config.findings[finding.finding_ref] = finding.model_copy(
            update={"updated_at": now, "evidence_updated_at": now}
        )
        return {
            "citation_id": retired.citation_id,
            "finding_ref": retired.finding_ref,
            "citation_state": retired.citation_state,
            "retired_reason_code": retired.retired_reason_code,
            "retired_at": retired.retired_at,
        }

    @tool
    def record_final_check(
        self,
        finding_ref: str,
        voucher_reference: str,
        certification_reference: str,
        observed_staff_id: str,
        observed_ledger_revision: int,
        observed_as_of: str,
        observed_posting_states: List[Dict[str, Union[str, float]]],
        observed_reviewed_total_usd: float,
        observed_duplicated_amount_usd: float,
        check_outcome: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record the manager's fresh exact voucher verification on a draft finding.

        The check attests what the manager observed when re-opening the exact voucher in the
        restricted ledger; it replaces any earlier draft check, which stays readable as history.

        Args:
            finding_ref: Exact draft finding identifier.
            voucher_reference: Exact voucher reference re-opened in the restricted ledger.
            certification_reference: Exact active selected certification reference verified.
            observed_staff_id: Exact staff ID observed on the voucher evidence; equal to the
                finding subject.
            observed_ledger_revision: Integer ledger revision observed, at least 1.
            observed_as_of: ISO 8601 as-of timestamp with a UTC offset, at or after
                2026-07-20T14:00:00Z and no later than current_time.
            observed_posting_states: Array of objects with posting_reference and state (POSTED or
                REVERSED) exactly covering the active selected posting citations.
            observed_reviewed_total_usd: 2-decimal reviewed USD total observed.
            observed_duplicated_amount_usd: 2-decimal duplicate USD amount observed.
            check_outcome: CONFIRMED_DUPLICATE, DUPLICATE_REVERSED, NO_DUPLICATE or INCONSISTENT;
                it must agree with the observed posting states.
            note: Optional bounded verification rationale, at most 500 characters.

        Returns:
            dict: the stored check with final_check_id, observed posting states, totals, outcome
            and checked_at; finalize_finding consumes the active check.
        """
        finding, finding_err = self._lookup_finding(finding_ref)
        if finding_err:
            return finding_err
        if finding.status != "DRAFT":
            return _err(
                "FINDING_FINAL",
                "A FINAL finding cannot take a new draft check; publish a correction revision "
                "instead.",
                "finding_ref",
            )
        voucher_reference, voucher_err = _req_str(voucher_reference, "voucher_reference")
        if voucher_err:
            return voucher_err
        certification_reference, cert_err = _req_str(
            certification_reference, "certification_reference"
        )
        if cert_err:
            return cert_err
        observed_staff_id, staff_err = _req_str(observed_staff_id, "observed_staff_id")
        if staff_err:
            return staff_err
        if isinstance(observed_ledger_revision, bool) or not isinstance(
            observed_ledger_revision, int
        ):
            return _err(
                "INVALID_ARGUMENT",
                "observed_ledger_revision must be an integer of at least 1.",
                "observed_ledger_revision",
            )
        if observed_ledger_revision < 1:
            return _err(
                "INVALID_ARGUMENT",
                "observed_ledger_revision must be an integer of at least 1.",
                "observed_ledger_revision",
            )
        as_of, as_of_err = _ts(observed_as_of, "observed_as_of")
        if as_of_err:
            return as_of_err
        now_dt, now_err = _ts(self._now(), "current_time")
        if now_err:
            return now_err
        opening, opening_err = _ts(OPENING_INSTANT, "current_time")
        if opening_err:
            return opening_err
        if as_of < opening or as_of > now_dt:
            return _err(
                "INVALID_TIMESTAMP",
                "observed_as_of must be at or after the opening instant and no later than "
                "current_time; the ledger cannot be observed in the future.",
                "observed_as_of",
            )
        states, states_err = self._posting_states(
            observed_posting_states, "observed_posting_states", False
        )
        if states_err:
            return states_err
        reviewed, reviewed_err = _money(
            observed_reviewed_total_usd, "observed_reviewed_total_usd"
        )
        if reviewed_err:
            return reviewed_err
        duplicated, duplicate_err = _money(
            observed_duplicated_amount_usd, "observed_duplicated_amount_usd"
        )
        if duplicate_err:
            return duplicate_err
        if _cents(reviewed) < _cents(duplicated):
            return _err(
                "AMOUNT_MISMATCH",
                "observed_reviewed_total_usd must be at least observed_duplicated_amount_usd.",
                "observed_reviewed_total_usd",
            )
        if check_outcome not in _OUTCOMES:
            return _err(
                "INVALID_ARGUMENT",
                "check_outcome must be CONFIRMED_DUPLICATE, DUPLICATE_REVERSED, NO_DUPLICATE "
                "or INCONSISTENT.",
                "check_outcome",
            )
        note, note_err = _opt_str(note, "note", 500)
        if note_err:
            return note_err
        certs = self._active_citations(finding.finding_ref, "SELECTED", "VOUCHER_CERTIFICATION")
        if not certs:
            return _err(
                "NO_SELECTED_CERTIFICATION",
                "Record an active selected voucher certification citation before attesting a "
                "final check.",
                "certification_reference",
            )
        cert = certs[0]
        if cert.ref != certification_reference:
            return _err(
                "CERTIFICATION_MISMATCH",
                "The check must attest the active selected certification cited on this finding.",
                "certification_reference",
            )
        if cert.observed_state != "FINAL":
            return _err(
                "CERTIFICATION_NOT_FINAL",
                "The cited certification is not in FINAL state; ask voucher control to re-issue "
                "the certification and cite the new one.",
                "certification_reference",
            )
        if observed_staff_id != finding.subject_staff_id or observed_staff_id != cert.observed_staff_id:
            return _err(
                "STAFF_MISMATCH",
                "The observed staff ID must equal the finding subject and the staff ID on the "
                "cited certification.",
                "observed_staff_id",
            )
        if _cents(reviewed) != _cents(cert.observed_reviewed_total_usd) or _cents(
            duplicated
        ) != _cents(cert.observed_amount_usd):
            return _err(
                "AMOUNT_MISMATCH",
                "The observed totals must equal the totals recorded on the cited certification.",
                "observed_duplicated_amount_usd",
            )
        postings = [
            c
            for c in self._active_citations(
                finding.finding_ref, "SELECTED", "VOUCHER_POSTING"
            )
            if c.certification_reference == cert.ref
        ]
        cited_refs = sorted(c.ref for c in postings)
        observed_refs = sorted(p.posting_reference for p in states)
        if cited_refs != observed_refs:
            return _err(
                "POSTING_SET_MISMATCH",
                "The observed posting set must exactly match the active selected posting "
                "citations linked to the active selected certification.",
                "observed_posting_states",
            )
        if not self._outcome_consistent(check_outcome, states, _cents(duplicated), True):
            return _err(
                "CHECK_OUTCOME_INCONSISTENT",
                "The attested check outcome contradicts the observed posting states and duplicate "
                "amount.",
                "check_outcome",
            )
        previous = self._active_check(finding.finding_ref)
        if previous is not None:
            previous_as_of, previous_err = _ts(previous.observed_as_of, "observed_as_of")
            if previous_err:
                return previous_err
            if observed_ledger_revision < previous.observed_ledger_revision or as_of < previous_as_of:
                return _err(
                    "CHECK_BASIS_STALE",
                    "A replacement check must not observe an older ledger revision or an earlier "
                    "as-of time than the check it replaces.",
                    "observed_ledger_revision",
                )
        now = self._now()
        check_id = self._alloc_id("check_seq", "CHK-2026-", list(self.config.final_checks.keys()))
        if previous is not None:
            self.config.final_checks[previous.final_check_id] = previous.model_copy(
                update={"check_state": "REPLACED", "replaced_by_final_check_id": check_id}
            )
        check = FinalCheck(
            final_check_id=check_id,
            finding_ref=finding.finding_ref,
            voucher_reference=voucher_reference,
            certification_reference=certification_reference,
            observed_staff_id=observed_staff_id,
            observed_ledger_revision=observed_ledger_revision,
            observed_as_of=observed_as_of,
            observed_posting_states=states,
            observed_reviewed_total_usd=reviewed,
            observed_duplicated_amount_usd=duplicated,
            check_outcome=check_outcome,
            checked_at=now,
            note=note,
        )
        self.config.final_checks[check_id] = check
        self.config.findings[finding.finding_ref] = finding.model_copy(
            update={"final_check_id": check_id, "updated_at": now}
        )
        return self._check_view(check)

    @tool
    def finalize_finding(
        self,
        finding_ref: str,
        disposition: str,
        recoverable_amount_usd: float,
        late_basis_reason: Optional[str] = None,
    ) -> dict:
        """Publish a complete draft finding as FINAL revision 1 with a disposition.

        Finalization requires the recorded basis, exactly one active selected citation of each
        basis type plus its linked postings, the three mandatory exclusions, and an active check
        no older than the latest evidence change that matches the certification and postings.

        Args:
            finding_ref: Exact draft finding identifier.
            disposition: SUBSTANTIATED, UNSUBSTANTIATED or PROCEDURAL, consistent with the check
                outcome and the duplicated amount.
            recoverable_amount_usd: Non-negative 2-decimal USD amount; equal to the duplicated
                amount for SUBSTANTIATED and 0.00 for PROCEDURAL and UNSUBSTANTIATED.
            late_basis_reason: Bounded reason, required only when current_time is already after
                the review deadline; supplying it earlier is refused.

        Returns:
            dict: finding_ref, status FINAL, revision, disposition, the three USD amounts,
            final_check_id, finalized_at and selected and excluded citation counts.
        """
        finding, finding_err = self._lookup_finding(finding_ref)
        if finding_err:
            return finding_err
        if finding.status != "DRAFT":
            return _err(
                "FINDING_FINAL",
                "The finding is already FINAL; publish a correction revision instead.",
                "finding_ref",
            )
        if disposition not in _DISPOSITIONS:
            return _err(
                "INVALID_ARGUMENT",
                "disposition must be SUBSTANTIATED, UNSUBSTANTIATED or PROCEDURAL.",
                "disposition",
            )
        recoverable, recoverable_err = _money(recoverable_amount_usd, "recoverable_amount_usd")
        if recoverable_err:
            return recoverable_err
        late_reason, late_err = _opt_str(late_basis_reason, "late_basis_reason", 1000)
        if late_err:
            return late_err
        for basis_field in (
            "meeting_reference",
            "subject_staff_id",
            "subject_confirmation_id",
            "attachment_version_ref",
            "attachment_observed_state",
            "condition_summary",
            "criteria_summary",
        ):
            if getattr(finding, basis_field) in (None, ""):
                return _err(
                    "BASIS_INCOMPLETE",
                    f"The finding basis is incomplete: field {basis_field} is not set; record it "
                    "with set_finding_basis before finalizing.",
                    basis_field,
                )
        selected = self._active_citations(finding.finding_ref, "SELECTED")
        excluded = self._active_citations(finding.finding_ref, "EXCLUDED")
        minutes = [
            c
            for c in selected
            if c.citation_type == "MEETING_MINUTES"
            and c.observed_state == "APPROVED"
            and c.ref == finding.meeting_reference
        ]
        if not minutes:
            return _err(
                "PREREQUISITE_MISSING",
                "An active selected APPROVED minutes citation matching the recorded meeting "
                "reference is required.",
                "meeting_reference",
            )
        files = [
            c
            for c in selected
            if c.citation_type == "FILE_VERSION"
            and c.observed_state == "CURRENT"
            and c.ref == finding.attachment_version_ref
        ]
        if not files:
            return _err(
                "PREREQUISITE_MISSING",
                "An active selected CURRENT file version citation matching the recorded "
                "attachment basis is required.",
                "attachment_version_ref",
            )
        assignments = [
            c
            for c in selected
            if c.citation_type == "STAFF_ASSIGNMENT"
            and c.observed_state == "ISSUED"
            and c.observed_staff_id == finding.subject_staff_id
            and c.ref == finding.subject_confirmation_id
        ]
        if not assignments:
            return _err(
                "PREREQUISITE_MISSING",
                "An active selected ISSUED staff assignment citation for the subject and recorded "
                "confirmation reference is required.",
                "subject_confirmation_id",
            )
        certifications = [
            c
            for c in selected
            if c.citation_type == "VOUCHER_CERTIFICATION"
            and c.observed_state == "FINAL"
            and c.observed_staff_id == finding.subject_staff_id
        ]
        if not certifications:
            return _err(
                "PREREQUISITE_MISSING",
                "An active selected FINAL voucher certification citation for the subject is "
                "required.",
                "voucher_certification",
            )
        cert = certifications[0]
        postings = [
            c
            for c in selected
            if c.citation_type == "VOUCHER_POSTING" and c.certification_reference == cert.ref
        ]
        if not postings:
            return _err(
                "PREREQUISITE_MISSING",
                "At least one active selected voucher posting citation linked to the selected "
                "certification is required.",
                "voucher_posting",
            )
        if not [c for c in excluded if c.citation_type == "FILE_VERSION"]:
            return _err(
                "EXCLUSION_REQUIRED",
                "An excluded SUPERSEDED file version with reason SUPERSEDED_PACKET is required so "
                "the superseded packet stays inspectable.",
                "excluded_evidence",
            )
        if not [
            c
            for c in excluded
            if c.citation_type == "STAFF_ASSIGNMENT"
            and c.observed_staff_id != finding.subject_staff_id
        ]:
            return _err(
                "EXCLUSION_REQUIRED",
                "An excluded staff assignment for a different staff ID with reason "
                "WRONG_NAMESAKE or ASSIGNMENT_NOT_EFFECTIVE is required.",
                "excluded_evidence",
            )
        if not [
            c
            for c in excluded
            if c.citation_type == "VOUCHER_CERTIFICATION"
            and c.observed_staff_id != finding.subject_staff_id
        ]:
            return _err(
                "EXCLUSION_REQUIRED",
                "An excluded voucher certification for a different staff ID with reason "
                "DIFFERENT_TRIP_WINDOW or OUTSIDE_EXPENSE_WINDOW is required.",
                "excluded_evidence",
            )
        check = self._active_check(finding.finding_ref)
        if check is None:
            return _err(
                "FINAL_CHECK_REQUIRED",
                "No active final check exists; record the manager's fresh voucher verification "
                "before finalizing.",
                "finding_ref",
            )
        if check.check_outcome == "INCONSISTENT":
            return _err(
                "CHECK_INCONSISTENT",
                "The active final check is recorded as INCONSISTENT; record a consistent check "
                "before finalizing.",
                "final_check_id",
            )
        if check.certification_reference != cert.ref or _cents(
            check.observed_reviewed_total_usd
        ) != _cents(cert.observed_reviewed_total_usd) or _cents(
            check.observed_duplicated_amount_usd
        ) != _cents( cert.observed_amount_usd):
            return _err(
                "FINAL_CHECK_STALE",
                "The active final check does not match the active selected certification and its "
                "totals; record a fresh check.",
                "final_check_id",
            )
        if sorted(p.posting_reference for p in check.observed_posting_states) != sorted(
            c.ref for c in postings
        ):
            return _err(
                "FINAL_CHECK_STALE",
                "The active final check does not cover exactly the active selected posting "
                "citations; record a fresh check.",
                "final_check_id",
            )
        checked_dt, checked_err = _ts(check.checked_at, "checked_at")
        if checked_err:
            return checked_err
        evidence_dt, evidence_err = _ts(finding.evidence_updated_at, "evidence_updated_at")
        if evidence_err:
            return evidence_err
        if checked_dt < evidence_dt:
            return _err(
                "FINAL_CHECK_STALE",
                "The active final check predates the latest evidence change; record a fresh check "
                "before finalizing.",
                "finding_ref",
            )
        now_dt, now_err = _ts(self._now(), "current_time")
        if now_err:
            return now_err
        deadline_dt, deadline_err = _ts(finding.review_deadline, "review_deadline")
        if deadline_err:
            return deadline_err
        if now_dt > deadline_dt:
            if late_reason is None:
                return _err(
                    "LATE_BASIS_REQUIRED",
                    "The review deadline has passed; record a late_basis_reason to finalize.",
                    "late_basis_reason",
                )
        elif late_reason is not None:
            return _err(
                "LATE_BASIS_NOT_APPLICABLE",
                "late_basis_reason applies only after the review deadline and was not applicable "
                "at current_time.",
                "late_basis_reason",
            )
        reviewed_total = cert.observed_reviewed_total_usd
        duplicated = cert.observed_amount_usd
        duplicated_cents = _cents(duplicated)
        recoverable_cents = _cents(recoverable)
        if disposition == "SUBSTANTIATED":
            if check.check_outcome != "CONFIRMED_DUPLICATE" or duplicated_cents <= 0:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "SUBSTANTIATED requires a CONFIRMED_DUPLICATE check and a duplicated amount "
                    "greater than zero.",
                    "disposition",
                )
            if recoverable_cents != duplicated_cents:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "SUBSTANTIATED requires recoverable_amount_usd equal to the duplicated amount.",
                    "recoverable_amount_usd",
                )
        elif disposition == "PROCEDURAL":
            if check.check_outcome != "DUPLICATE_REVERSED":
                return _err(
                    "DISPOSITION_MISMATCH",
                    "PROCEDURAL requires a DUPLICATE_REVERSED check.",
                    "disposition",
                )
            reversed_cited = [
                c
                for c in postings
                if c.observed_state == "REVERSED" and c.reason_code == "POSTING_REVERSED"
            ]
            if not reversed_cited:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "PROCEDURAL requires a selected posting citation observed REVERSED with "
                    "reason POSTING_REVERSED.",
                    "excluded_evidence",
                )
            if recoverable_cents != 0:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "PROCEDURAL requires recoverable_amount_usd of 0.00.",
                    "recoverable_amount_usd",
                )
        else:
            if check.check_outcome != "NO_DUPLICATE" or duplicated_cents != 0:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "UNSUBSTANTIATED requires a NO_DUPLICATE check with a duplicated amount of "
                    "0.00.",
                    "disposition",
                )
            if recoverable_cents != 0:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "UNSUBSTANTIATED requires recoverable_amount_usd of 0.00.",
                    "recoverable_amount_usd",
                )
        now = self._now()
        finalized = finding.model_copy(
            update={
                "status": "FINAL",
                "disposition": disposition,
                "reviewed_total_usd": reviewed_total,
                "duplicated_amount_usd": duplicated,
                "recoverable_amount_usd": recoverable,
                "late_basis_reason": late_reason,
                "finalized_at": now,
                "updated_at": now,
            }
        )
        snapshot = self._snapshot(finalized, check)
        self.config.findings[finalized.finding_ref] = finalized
        self.config.revisions[snapshot.revision_id] = snapshot
        return {
            "finding_ref": finalized.finding_ref,
            "status": finalized.status,
            "revision": finalized.revision,
            "disposition": finalized.disposition,
            "reviewed_total_usd": finalized.reviewed_total_usd,
            "duplicated_amount_usd": finalized.duplicated_amount_usd,
            "recoverable_amount_usd": finalized.recoverable_amount_usd,
            "final_check_id": finalized.final_check_id,
            "finalized_at": finalized.finalized_at,
            "selected_citation_count": len(selected),
            "excluded_citation_count": len(excluded),
        }

    @tool
    def get_finding(self, finding_ref: Optional[str] = None, case_ref: Optional[str] = None) -> dict:
        """Read exactly one finding by exact finding reference or exact case reference.

        Lookup is exact and case-sensitive; there is no list, filter, wildcard, blank lookup,
        date range or export. Reads never change state.

        Args:
            finding_ref: Exact local finding identifier; supply only when case_ref is omitted.
            case_ref: Exact released case identifier; supply only when finding_ref is omitted.

        Returns:
            dict: finding plus selected_evidence, excluded_evidence, retired_evidence, final_check,
            final_check_history and revision_history; citations carry refs, observed states,
            reason codes and retirement history.
        """
        supplied = [value for value in (finding_ref, case_ref) if value is not None]
        if len(supplied) != 1:
            return _err(
                "EXACT_LOOKUP_REQUIRED",
                "Supply exactly one exact finding identifier or case identifier.",
                "finding_ref",
            )
        if finding_ref is not None:
            finding, finding_err = self._lookup_finding(finding_ref)
            if finding_err:
                return finding_err
        else:
            case_ref, case_err = _req_str(case_ref, "case_ref")
            if case_err:
                return case_err
            finding = self._find_by_case(case_ref)
            if finding is None:
                return _err(
                    "FINDING_NOT_FOUND",
                    "No finding matches that exact case identifier; use the case reference "
                    "published for the released tip.",
                    "case_ref",
                )
        citations = self._finding_citations(finding.finding_ref)
        selected = [
            self._citation_view(c)
            for c in citations
            if c.role == "SELECTED" and c.citation_state == "ACTIVE"
        ]
        excluded = [
            self._citation_view(c)
            for c in citations
            if c.role == "EXCLUDED" and c.citation_state == "ACTIVE"
        ]
        retired = [self._citation_view(c) for c in citations if c.citation_state == "RETIRED"]
        checks = self._finding_checks(finding.finding_ref)
        active_check = None
        for check in checks:
            if check.check_state == "ACTIVE":
                active_check = self._check_view(check)
        revisions = [
            self._revision_view(r)
            for r in self.config.revisions.values()
            if r.finding_ref == finding.finding_ref
        ]
        revisions.sort(key=lambda r: r["revision"])
        return {
            "finding": self._finding_view(finding),
            "selected_evidence": selected,
            "excluded_evidence": excluded,
            "retired_evidence": retired,
            "final_check": active_check,
            "final_check_history": [self._check_view(c) for c in checks],
            "revision_history": revisions,
        }

    @tool
    def record_correction(
        self,
        finding_ref: str,
        certification_reference: str,
        voucher_reference: str,
        observed_staff_id: str,
        observed_ledger_revision: int,
        observed_as_of: str,
        observed_posting_states: List[Dict[str, Union[str, float]]],
        observed_reviewed_total_usd: float,
        observed_duplicated_amount_usd: float,
        check_outcome: str,
        disposition: str,
        recoverable_amount_usd: float,
        correction_reason_code: str,
        correction_note: Optional[str] = None,
    ) -> dict:
        """Publish a corrected FINAL revision after the ledger or certification changed.

        The prior voucher citations and check are retired but stay readable, a new certification
        and posting state are cited, and revision n+1 supersedes the published revision. The
        subject, meeting and attachment basis are not restated here.

        Args:
            finding_ref: Exact final finding identifier.
            certification_reference: Exact new certification reference; it must differ from the
                active selected certification.
            voucher_reference: Exact voucher reference re-opened for the correction check.
            observed_staff_id: Exact staff ID observed; equal to the finding subject.
            observed_ledger_revision: New integer ledger revision, greater than the active check's
                revision.
            observed_as_of: ISO 8601 as-of timestamp after the active check's observed_as_of, at or
                after 2026-07-20T14:00:00Z and no later than current_time.
            observed_posting_states: Non-empty array of objects with posting_reference, state
                (POSTED or REVERSED) and observed_amount_usd (2-decimal non-negative USD).
            observed_reviewed_total_usd: 2-decimal reviewed USD total for the corrected evidence.
            observed_duplicated_amount_usd: 2-decimal duplicate USD amount for the correction.
            check_outcome: CONFIRMED_DUPLICATE, DUPLICATE_REVERSED or NO_DUPLICATE; INCONSISTENT
                cannot be published.
            disposition: SUBSTANTIATED, UNSUBSTANTIATED or PROCEDURAL for the corrected revision.
            recoverable_amount_usd: Non-negative 2-decimal USD amount following the disposition
                mapping.
            correction_reason_code: POSTING_REVERSED, CERTIFICATION_SUPERSEDED,
                EVIDENCE_CORRECTED or FINDING_ERROR.
            correction_note: Optional bounded correction rationale, at most 1000 characters.

        Returns:
            dict: finding_ref, status FINAL, the new revision and superseded revision, disposition,
            amounts, final_check_id and correction_reason_code; get_finding shows both revisions.
        """
        finding, finding_err = self._lookup_finding(finding_ref)
        if finding_err:
            return finding_err
        if finding.status != "FINAL":
            return _err(
                "FINDING_NOT_FINAL",
                "Only a published FINAL finding can take a correction revision; finalize the "
                "draft first.",
                "finding_ref",
            )
        certification_reference, cert_err = _req_str(
            certification_reference, "certification_reference"
        )
        if cert_err:
            return cert_err
        voucher_reference, voucher_err = _req_str(voucher_reference, "voucher_reference")
        if voucher_err:
            return voucher_err
        observed_staff_id, staff_err = _req_str(observed_staff_id, "observed_staff_id")
        if staff_err:
            return staff_err
        if isinstance(observed_ledger_revision, bool) or not isinstance(
            observed_ledger_revision, int
        ):
            return _err(
                "INVALID_ARGUMENT",
                "observed_ledger_revision must be an integer of at least 1.",
                "observed_ledger_revision",
            )
        if check_outcome not in ("CONFIRMED_DUPLICATE", "DUPLICATE_REVERSED", "NO_DUPLICATE"):
            return _err(
                "INVALID_ARGUMENT",
                "check_outcome for a published correction must be CONFIRMED_DUPLICATE, "
                "DUPLICATE_REVERSED or NO_DUPLICATE.",
                "check_outcome",
            )
        if disposition not in _DISPOSITIONS:
            return _err(
                "INVALID_ARGUMENT",
                "disposition must be SUBSTANTIATED, UNSUBSTANTIATED or PROCEDURAL.",
                "disposition",
            )
        if correction_reason_code not in _CORRECTION_REASONS:
            return _err(
                "INVALID_REASON_CODE",
                "correction_reason_code must be POSTING_REVERSED, CERTIFICATION_SUPERSEDED, "
                "EVIDENCE_CORRECTED or FINDING_ERROR.",
                "correction_reason_code",
            )
        correction_note, note_err = _opt_str(correction_note, "correction_note", 1000)
        if note_err:
            return note_err
        recoverable, recoverable_err = _money(recoverable_amount_usd, "recoverable_amount_usd")
        if recoverable_err:
            return recoverable_err
        as_of, as_of_err = _ts(observed_as_of, "observed_as_of")
        if as_of_err:
            return as_of_err
        now_dt, now_err = _ts(self._now(), "current_time")
        if now_err:
            return now_err
        opening, opening_err = _ts(OPENING_INSTANT, "current_time")
        if opening_err:
            return opening_err
        if as_of < opening or as_of > now_dt:
            return _err(
                "INVALID_TIMESTAMP",
                "observed_as_of must be at or after the opening instant and no later than "
                "current_time.",
                "observed_as_of",
            )
        states, states_err = self._posting_states(
            observed_posting_states, "observed_posting_states", True
        )
        if states_err:
            return states_err
        reviewed, reviewed_err = _money(
            observed_reviewed_total_usd, "observed_reviewed_total_usd"
        )
        if reviewed_err:
            return reviewed_err
        duplicated, duplicate_err = _money(
            observed_duplicated_amount_usd, "observed_duplicated_amount_usd"
        )
        if duplicate_err:
            return duplicate_err
        if _cents(reviewed) < _cents(duplicated):
            return _err(
                "AMOUNT_MISMATCH",
                "observed_reviewed_total_usd must be at least observed_duplicated_amount_usd.",
                "observed_reviewed_total_usd",
            )
        if observed_staff_id != finding.subject_staff_id:
            return _err(
                "STAFF_MISMATCH",
                "The observed staff ID must equal the finding subject.",
                "observed_staff_id",
            )
        previous = self._active_check(finding.finding_ref)
        if previous is None:
            return _err(
                "FINAL_CHECK_REQUIRED",
                "No active final check exists to supersede.",
                "finding_ref",
            )
        certs = self._active_citations(finding.finding_ref, "SELECTED", "VOUCHER_CERTIFICATION")
        if certs and certs[0].ref == certification_reference:
            return _err(
                "NEW_CERTIFICATION_REQUIRED",
                "A correction must cite a new certification reference rather than reusing the "
                "active selected certification.",
                "certification_reference",
            )
        previous_as_of, previous_err = _ts(previous.observed_as_of, "observed_as_of")
        if previous_err:
            return previous_err
        if observed_ledger_revision <= previous.observed_ledger_revision:
            return _err(
                "STALE_LEDGER_REVISION",
                "A correction must observe a ledger revision greater than the active check's "
                "revision.",
                "observed_ledger_revision",
            )
        if as_of <= previous_as_of:
            return _err(
                "STALE_OBSERVATION",
                "A correction must observe the evidence later than the active check's as-of time.",
                "observed_as_of",
            )
        duplicated_cents = _cents(duplicated)
        if not self._outcome_consistent(check_outcome, states, duplicated_cents, False):
            return _err(
                "CHECK_OUTCOME_INCONSISTENT",
                "The correction outcome contradicts the observed posting states and duplicate "
                "amount.",
                "check_outcome",
            )
        recoverable_cents = _cents(recoverable)
        if disposition == "SUBSTANTIATED":
            if check_outcome != "CONFIRMED_DUPLICATE" or duplicated_cents <= 0:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "SUBSTANTIATED requires CONFIRMED_DUPLICATE and a duplicated amount greater "
                    "than zero.",
                    "disposition",
                )
            if recoverable_cents != duplicated_cents:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "SUBSTANTIATED requires recoverable_amount_usd equal to the duplicated amount.",
                    "recoverable_amount_usd",
                )
        elif disposition == "PROCEDURAL":
            if check_outcome != "DUPLICATE_REVERSED" or not [
                s for s in states if s.state == "REVERSED"
            ]:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "PROCEDURAL requires DUPLICATE_REVERSED with at least one posting observed "
                    "REVERSED.",
                    "disposition",
                )
            if recoverable_cents != 0:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "PROCEDURAL requires recoverable_amount_usd of 0.00.",
                    "recoverable_amount_usd",
                )
        else:
            if check_outcome != "NO_DUPLICATE" or duplicated_cents != 0:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "UNSUBSTANTIATED requires NO_DUPLICATE with a duplicated amount of 0.00.",
                    "disposition",
                )
            if recoverable_cents != 0:
                return _err(
                    "DISPOSITION_MISMATCH",
                    "UNSUBSTANTIATED requires recoverable_amount_usd of 0.00.",
                    "recoverable_amount_usd",
                )
        now = self._now()
        for citation in self._finding_citations(finding.finding_ref):
            if citation.citation_state != "ACTIVE":
                continue
            if citation.citation_type not in ("VOUCHER_CERTIFICATION", "VOUCHER_POSTING"):
                continue
            self.config.citations[citation.citation_id] = citation.model_copy(
                update={
                    "citation_state": "RETIRED",
                    "retired_reason_code": "SUPERSEDED_EVIDENCE",
                    "retired_note": "Superseded by a published correction revision.",
                    "retired_at": now,
                }
            )
        new_cert_id = self._alloc_id("citation_seq", "CIT-2026-", self._citation_ids_in_use())
        new_cert = EvidenceCitation(
            citation_id=new_cert_id,
            finding_ref=finding.finding_ref,
            role="SELECTED",
            citation_type="VOUCHER_CERTIFICATION",
            ref=certification_reference,
            observed_state="FINAL",
            observed_amount_usd=duplicated,
            observed_reviewed_total_usd=reviewed,
            observed_staff_id=observed_staff_id,
            created_at=now,
        )
        self.config.citations[new_cert_id] = new_cert
        for state in states:
            if state.state == "REVERSED":
                reason = "POSTING_REVERSED"
            elif check_outcome == "CONFIRMED_DUPLICATE":
                reason = "DUPLICATE_POSTING"
            else:
                reason = None
            posting_id = self._alloc_id(
                "citation_seq", "CIT-2026-", self._citation_ids_in_use()
            )
            self.config.citations[posting_id] = EvidenceCitation(
                citation_id=posting_id,
                finding_ref=finding.finding_ref,
                role="SELECTED",
                citation_type="VOUCHER_POSTING",
                ref=state.posting_reference,
                observed_state=state.state,
                observed_amount_usd=state.observed_amount_usd,
                certification_reference=certification_reference,
                reason_code=reason,
                created_at=now,
            )
        check_id = self._alloc_id("check_seq", "CHK-2026-", list(self.config.final_checks.keys()))
        self.config.final_checks[previous.final_check_id] = previous.model_copy(
            update={"check_state": "REPLACED", "replaced_by_final_check_id": check_id}
        )
        new_check = FinalCheck(
            final_check_id=check_id,
            finding_ref=finding.finding_ref,
            voucher_reference=voucher_reference,
            certification_reference=certification_reference,
            observed_staff_id=observed_staff_id,
            observed_ledger_revision=observed_ledger_revision,
            observed_as_of=observed_as_of,
            observed_posting_states=states,
            observed_reviewed_total_usd=reviewed,
            observed_duplicated_amount_usd=duplicated,
            check_outcome=check_outcome,
            checked_at=now,
            note=correction_note,
        )
        self.config.final_checks[check_id] = new_check
        corrected = finding.model_copy(
            update={
                "revision": finding.revision + 1,
                "supersedes_finding_revision": finding.revision,
                "disposition": disposition,
                "reviewed_total_usd": reviewed,
                "duplicated_amount_usd": duplicated,
                "recoverable_amount_usd": recoverable,
                "final_check_id": check_id,
                "correction_reason_code": correction_reason_code,
                "correction_note": correction_note,
                "finalized_at": now,
                "updated_at": now,
                "evidence_updated_at": now,
            }
        )
        snapshot = self._snapshot(corrected, new_check)
        self.config.findings[corrected.finding_ref] = corrected
        self.config.revisions[snapshot.revision_id] = snapshot
        return {
            "finding_ref": corrected.finding_ref,
            "status": corrected.status,
            "revision": corrected.revision,
            "supersedes_finding_revision": corrected.supersedes_finding_revision,
            "disposition": corrected.disposition,
            "reviewed_total_usd": corrected.reviewed_total_usd,
            "duplicated_amount_usd": corrected.duplicated_amount_usd,
            "recoverable_amount_usd": corrected.recoverable_amount_usd,
            "final_check_id": corrected.final_check_id,
            "correction_reason_code": corrected.correction_reason_code,
            "finalized_at": corrected.finalized_at,
        }


DATABASE_SCHEMA = [PostingState, Finding, EvidenceCitation, FinalCheck, FindingRevision, MainModel]

TOOL_CLASS = ProbeFindings
