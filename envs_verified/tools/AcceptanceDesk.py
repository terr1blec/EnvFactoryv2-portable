"""AcceptanceDesk: the account manager's client-acceptance desk at Blue Heron Web Studio.

It mirrors one CutoverDesk migration case and the five shared evidence kinds from the studio's
other desks, refuses to assemble a numbered acceptance record when a citation is missing, void,
future-stamped or out of order, sends the record to the client, and records the client's own
accept or coded revision decision for the coordinator to mirror.
"""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

EVIDENCE_KINDS: List[str] = [
    "domain-delegation",
    "hosting-documentation",
    "rendered-page",
    "public-record",
    "form-return",
]

EvidenceKind = Literal[
    "domain-delegation",
    "hosting-documentation",
    "rendered-page",
    "public-record",
    "form-return",
]

Standing = Literal[
    "DRAFT", "SENT", "ACCEPTED", "REVISION_REQUESTED", "SUPERSEDED", "WITHDRAWN"
]

VoidReason = Literal[
    "WRONG_CASE", "RECORDED_IN_ERROR", "PEER_VOIDED", "EVIDENCE_RETAKEN", "CLIENT_DISPUTED"
]

WithdrawalReason = Literal[
    "WRONG_CASE",
    "EVIDENCE_RETAKEN",
    "EVIDENCE_RESTATED",
    "DOCUMENTATION_REPINNED",
    "CLIENT_DISPUTED",
    "SIGNER_ERROR",
    "SUPERSEDED_BY_REISSUE",
    "RECORDED_IN_ERROR",
]

DocStanding = Literal["current", "withdrawn", "superseded"]
MirrorState = Literal["current", "superseded", "void"]
RecordType = Literal["store_visit_record", "contact_record", "location_hours_record"]
FormOutcome = Literal["returned_record", "no_record", "observed_error"]

Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

READINESS_CODES: List[str] = [
    "CASE_NOT_MIRRORED",
    "EVIDENCE_MISSING",
    "EVIDENCE_VOID",
    "EVIDENCE_FUTURE_STAMPED",
    "DOC_NOT_CURRENT",
    "DOC_NOT_BEFORE_CHANGE",
    "CHANGE_PIN_MISMATCH",
    "CHECK_PIN_MISMATCH",
    "CHECK_INCOMPLETE",
    "SAVE_AHEAD_NOT_ELAPSED",
    "DELEGATION_MISMATCH",
    "CAPTURE_BEFORE_CHECK",
    "CAPTURE_NOT_CURRENT",
    "CAPTURE_NOT_SUCCESSFUL",
    "RECORD_NOT_ON_CAPTURE",
    "RECORD_FIELDS_MISSING",
    "FORM_NOT_RETURNED",
    "FORM_AGAINST_STALE_CAPTURE",
]

REQUIRED_RECORD_FIELDS: Dict[str, List[str]] = {
    "store_visit_record": ["address", "hours"],
    "location_hours_record": ["address", "hours"],
    "contact_record": [],
}

STUDIO_SIGNER_NAMES: List[str] = [
    "dana whitfield",
    "account manager",
    "account-manager",
    "blue heron web studio",
]

_MIRROR_COLLECTIONS: Dict[str, str] = {
    "hosting-documentation": "documentation_evidence",
    "domain-delegation": "domain_checks",
    "rendered-page": "render_captures",
    "public-record": "public_records",
    "form-return": "form_returns",
}

_REF_FIELD: Dict[str, str] = {
    "hosting-documentation": "documentation_pin_id",
    "domain-delegation": "check_reference",
    "rendered-page": "capture_reference",
    "public-record": "extraction_reference",
    "form-return": "form_check_reference",
}

_SUPERSEDED_FIELD: Dict[str, str] = {
    "hosting-documentation": "superseded_by_pin_id",
    "domain-delegation": "superseded_by_check_reference",
    "rendered-page": "retaken_by_capture_reference",
    "public-record": "superseded_by_extraction_reference",
    "form-return": "superseded_by_form_check_reference",
}

# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Citation(BaseModel):
    reference: str = Field(description="Peer reference cited for this evidence kind.")
    instant: str = Field(description="RFC 3339 UTC instant the citation carries.")
    label: str = Field(description="Short human label for the citation.")


class Citations(BaseModel):
    domain_delegation: Citation
    hosting_documentation: Citation
    rendered_page: Citation
    public_record: Citation
    form_return: Citation

    def as_kind_map(self) -> Dict[str, Citation]:
        return {
            "domain-delegation": self.domain_delegation,
            "hosting-documentation": self.hosting_documentation,
            "rendered-page": self.rendered_page,
            "public-record": self.public_record,
            "form-return": self.form_return,
        }


class ClientDecision(BaseModel):
    outcome: Literal["ACCEPTED", "REVISION_REQUESTED"]
    signer_name: str
    signer_role: Literal["CLIENT_OWNER", "CLIENT_DELEGATE"]
    signer_email: str
    signed_at: str
    decision_evidence_reference: str
    disputed_evidence_kinds: List[EvidenceKind] = Field(default_factory=list)
    note: Optional[str] = None


class Correction(BaseModel):
    field: str
    before: Optional[str] = None
    after: Optional[str] = None
    corrected_at: str


class CaseHandover(BaseModel):
    case_reference: str
    hostname: str
    client_name: str
    client_owner_name: str
    client_recipient_email: str
    source_host: str
    target_host: str
    required_evidence_kinds: List[EvidenceKind]
    client_acceptance_due_at: str
    mirrored_at: str
    disputed_kinds_pending: List[EvidenceKind] = Field(default_factory=list)


class DocumentationEvidence(BaseModel):
    mirror_key: str
    case_reference: str
    documentation_pin_id: str
    doc_version_label: str
    doc_source_url: str
    doc_published_at: str
    doc_standing_at_read: DocStanding
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None
    documented_nameserver_pair: List[str]
    documented_network: str
    ttl_seconds: int
    save_ahead_seconds: int
    state: MirrorState = "current"
    superseded_by_pin_id: Optional[str] = None
    void_reason_code: Optional[VoidReason] = None
    recorded_at: str


class ChangeEvidence(BaseModel):
    mirror_key: str
    case_reference: str
    change_id: str
    changed_at: str
    operator_name: str
    saved_nameservers: List[str]
    documentation_pin_id: str
    state: MirrorState = "current"
    superseded_by_change_id: Optional[str] = None
    void_reason_code: Optional[VoidReason] = None
    recorded_at: str


class DomainCheckEvidence(BaseModel):
    mirror_key: str
    case_reference: str
    check_reference: str
    hostname: str
    documentation_pin_id: str
    documented_nameserver_pair: List[str]
    documented_network: str
    network_registrant_name: str
    pre_change_read_reference: str
    post_change_read_reference: Optional[str] = None
    post_change_checked_as_of: Optional[str] = None
    completeness: Literal["pre-and-post", "pre-only"]
    delegation_verdict: Optional[Literal["match", "mismatch"]] = None
    state: MirrorState = "current"
    superseded_by_check_reference: Optional[str] = None
    void_reason_code: Optional[VoidReason] = None
    recorded_at: str


class RenderCaptureEvidence(BaseModel):
    mirror_key: str
    case_reference: str
    capture_reference: str
    hostname: str
    page_path: str
    captured_at: str
    follows_check_reference: str
    follows_checked_as_of: str
    http_status: int
    final_url: str
    title: str
    headings: List[str]
    asset_count: int
    snapshot_checksum: str
    state: MirrorState = "current"
    retaken_by_capture_reference: Optional[str] = None
    void_reason_code: Optional[VoidReason] = None
    recorded_at: str


class PublicRecordEvidence(BaseModel):
    mirror_key: str
    case_reference: str
    extraction_reference: str
    capture_reference: str
    capture_checksum: str
    record_type: RecordType
    record_label: str
    fields: Dict[str, str]
    extracted_at: str
    state: MirrorState = "current"
    superseded_by_extraction_reference: Optional[str] = None
    void_reason_code: Optional[VoidReason] = None
    recorded_at: str


class FormReturnEvidence(BaseModel):
    mirror_key: str
    case_reference: str
    form_check_reference: str
    capture_reference: str
    outcome: FormOutcome
    submission_reference: Optional[str] = None
    acknowledgement_text: Optional[str] = None
    received_at: Optional[str] = None
    test_marked: bool
    observed_error: Optional[str] = None
    state: MirrorState = "current"
    superseded_by_form_check_reference: Optional[str] = None
    void_reason_code: Optional[VoidReason] = None
    recorded_at: str


class AcceptanceRecord(BaseModel):
    acceptance_reference: str
    case_reference: str
    version_number: int
    standing: Standing
    citations: Citations
    cited_change_id: str
    cited_documentation_pin_id: str
    client_recipient_name: str
    client_recipient_email: str
    assembled_at: str
    assembled_by: str = "account-manager"
    sent_at: Optional[str] = None
    decision: Optional[ClientDecision] = None
    supersedes_acceptance_reference: Optional[str] = None
    superseded_by_acceptance_reference: Optional[str] = None
    withdrawal_reason_code: Optional[WithdrawalReason] = None
    withdrawn_at: Optional[str] = None
    corrections: List[Correction] = Field(default_factory=list)


class MainModel(BaseModel):
    current_time: str = "2026-07-20T16:00:00+00:00"
    cases: Dict[str, CaseHandover] = Field(default_factory=dict)
    documentation_evidence: Dict[str, DocumentationEvidence] = Field(default_factory=dict)
    change_evidence: Dict[str, ChangeEvidence] = Field(default_factory=dict)
    domain_checks: Dict[str, DomainCheckEvidence] = Field(default_factory=dict)
    render_captures: Dict[str, RenderCaptureEvidence] = Field(default_factory=dict)
    public_records: Dict[str, PublicRecordEvidence] = Field(default_factory=dict)
    form_returns: Dict[str, FormReturnEvidence] = Field(default_factory=dict)
    acceptances: Dict[str, AcceptanceRecord] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    Citation,
    Citations,
    ClientDecision,
    Correction,
    CaseHandover,
    DocumentationEvidence,
    ChangeEvidence,
    DomainCheckEvidence,
    RenderCaptureEvidence,
    PublicRecordEvidence,
    FormReturnEvidence,
    AcceptanceRecord,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/cases",
        "/documentation_evidence",
        "/change_evidence",
        "/domain_checks",
        "/render_captures",
        "/public_records",
        "/form_returns",
        "/acceptances",
    ],
    "advance": [],
    "protected": [
        "/cases/*/case_reference",
        "/acceptances/*/acceptance_reference",
        "/acceptances/*/version_number",
        "/acceptances/*/citations",
    ],
    "collections": {
        "/cases": {"key": "case_reference"},
        "/documentation_evidence": {"key": "mirror_key"},
        "/change_evidence": {"key": "mirror_key"},
        "/domain_checks": {"key": "mirror_key"},
        "/render_captures": {"key": "mirror_key"},
        "/public_records": {"key": "mirror_key"},
        "/form_returns": {"key": "mirror_key"},
        "/acceptances": {"key": "acceptance_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: case links, mirror identity and frozen citations."""
    cases = after.get("cases") or {}
    for key, case in cases.items():
        if key != case.get("case_reference"):
            raise ValueError(
                "case row {0} must be stored under its case_reference field ({1})".format(
                    key, case.get("case_reference")
                )
            )
        kinds = case.get("required_evidence_kinds") or []
        if sorted(kinds) != sorted(EVIDENCE_KINDS):
            raise ValueError(
                "case {0} field required_evidence_kinds must be exactly {1}; got {2}".format(
                    key, EVIDENCE_KINDS, kinds
                )
            )
    seen_current: Dict[str, str] = {}
    for field in (
        "documentation_evidence",
        "change_evidence",
        "domain_checks",
        "render_captures",
        "public_records",
        "form_returns",
    ):
        for key, row in (after.get(field) or {}).items():
            if key != row.get("mirror_key"):
                raise ValueError(
                    "{0} row {1} must be stored under its mirror_key field ({2})".format(
                        field, key, row.get("mirror_key")
                    )
                )
            case_ref = row.get("case_reference")
            if case_ref not in cases:
                raise ValueError(
                    "{0} row {1} field case_reference names unmirrored case {2}".format(
                        field, key, case_ref
                    )
                )
            if row.get("state") == "current":
                slot = "{0}|{1}".format(case_ref, field)
                if slot in seen_current:
                    raise ValueError(
                        "{0} rows {1} and {2} are both current for case {3}; only one current "
                        "mirror per evidence kind is accepted".format(
                            field, seen_current[slot], key, case_ref
                        )
                    )
                seen_current[slot] = key
    for key, rec in (after.get("acceptances") or {}).items():
        if key != rec.get("acceptance_reference"):
            raise ValueError(
                "acceptance row {0} must be stored under its acceptance_reference field".format(key)
            )
        if rec.get("case_reference") not in cases:
            raise ValueError(
                "acceptance {0} field case_reference names unmirrored case {1}".format(
                    key, rec.get("case_reference")
                )
            )
        standing = rec.get("standing")
        if standing == "SENT" and not rec.get("sent_at"):
            raise ValueError(
                "acceptance {0} field sent_at must be set while standing is SENT".format(key)
            )
        if standing in ("ACCEPTED", "REVISION_REQUESTED") and not rec.get("decision"):
            raise ValueError(
                "acceptance {0} field decision must be set while standing is {1}".format(
                    key, standing
                )
            )


# ---------------------------------------------------------------------------
# Module helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    payload.update(extra)
    return {"error": payload}


def _parse_instant(value: Optional[str]) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _latest_row(rows: List) -> Optional[object]:
    best = None
    best_key = None
    for index, row in enumerate(rows):
        stamp = _parse_instant(getattr(row, "recorded_at", None))
        key = (stamp or datetime.min.replace(tzinfo=timezone.utc), index)
        if best_key is None or key > best_key:
            best, best_key = row, key
    return best


def _pair(values: Optional[List[str]]) -> List[str]:
    if not values:
        return []
    return sorted({str(v).strip().lower() for v in values if str(v).strip()})


def _url_host(url: str) -> Optional[str]:
    text = (url or "").strip()
    if not text:
        return None
    rest = text.split("//", 1)[1] if "//" in text else text
    host = rest.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if "@" in host:
        host = host.rsplit("@", 1)[1]
    if ":" in host:
        host = host.split(":", 1)[0]
    host = host.strip().lower()
    return host or None


def _blank(value: Optional[str]) -> bool:
    return not isinstance(value, str) or not value.strip()


def _decision_out(decision: Optional[ClientDecision]) -> Optional[dict]:
    if decision is None:
        return None
    return {
        "outcome": decision.outcome,
        "signer_name": decision.signer_name,
        "signer_role": decision.signer_role,
        "signer_email": decision.signer_email,
        "signed_at": decision.signed_at,
        "decision_evidence_reference": decision.decision_evidence_reference,
        "disputed_evidence_kinds": list(decision.disputed_evidence_kinds),
        "note": decision.note,
    }


def _citations_out(citations: Citations) -> dict:
    return {
        kind: {"reference": cit.reference, "instant": cit.instant, "label": cit.label}
        for kind, cit in citations.as_kind_map().items()
    }


def _accepted_late(record: AcceptanceRecord, due_at: Optional[str]) -> bool:
    """Derive lateness from the decision's signed_at against the case's current due instant."""
    if record.decision is None:
        return False
    signed_dt = _parse_instant(record.decision.signed_at)
    due_dt = _parse_instant(due_at)
    return bool(signed_dt is not None and due_dt is not None and signed_dt > due_dt)


def _acceptance_out(record: AcceptanceRecord, due_at: Optional[str] = None) -> dict:
    return {
        "acceptance_reference": record.acceptance_reference,
        "case_reference": record.case_reference,
        "version_number": record.version_number,
        "standing": record.standing,
        "citations": _citations_out(record.citations),
        "cited_change_id": record.cited_change_id,
        "cited_documentation_pin_id": record.cited_documentation_pin_id,
        "client_recipient_name": record.client_recipient_name,
        "client_recipient_email": record.client_recipient_email,
        "assembled_at": record.assembled_at,
        "assembled_by": record.assembled_by,
        "sent_at": record.sent_at,
        "decision": _decision_out(record.decision),
        "accepted_late": _accepted_late(record, due_at),
        "supersedes_acceptance_reference": record.supersedes_acceptance_reference,
        "superseded_by_acceptance_reference": record.superseded_by_acceptance_reference,
        "withdrawal_reason_code": record.withdrawal_reason_code,
        "withdrawn_at": record.withdrawn_at,
        "corrections": [c.model_dump() for c in record.corrections],
    }


def _case_out(case: CaseHandover) -> dict:
    return {
        "case_reference": case.case_reference,
        "hostname": case.hostname,
        "client_name": case.client_name,
        "client_owner_name": case.client_owner_name,
        "client_recipient_email": case.client_recipient_email,
        "source_host": case.source_host,
        "target_host": case.target_host,
        "required_evidence_kinds": list(case.required_evidence_kinds),
        "client_acceptance_due_at": case.client_acceptance_due_at,
        "mirrored_at": case.mirrored_at,
    }


def _evidence_out(row) -> dict:
    return row.model_dump(exclude={"mirror_key"})


class AcceptanceDesk:
    """The account manager's numbered client-acceptance desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 16, 0, 0, tzinfo=timezone.utc)
        return parsed

    def _instant(self, value: Optional[str], field: str):
        if _blank(value):
            return None, _error("MISSING_FIELD", "{0} is required.".format(field), field)
        parsed = _parse_instant(value)
        if parsed is None:
            return None, _error(
                "INVALID_INSTANT",
                "{0} must be an RFC 3339 instant such as 2026-07-20T16:00:00Z.".format(field),
                field,
            )
        return parsed, None

    def _case(self, case_reference: str) -> Optional[CaseHandover]:
        return self.config.cases.get(case_reference)

    def _case_or_error(self, case_reference: str):
        case = self._case(case_reference)
        if case is None:
            return None, _error(
                "CASE_NOT_MIRRORED",
                "No case {0} has been mirrored into this desk.".format(case_reference),
                "case_reference",
            )
        return case, None

    def _rows_for(self, case_reference: str, kind: str) -> List:
        collection = getattr(self.config, _MIRROR_COLLECTIONS[kind])
        return [row for row in collection.values() if row.case_reference == case_reference]

    def _latest(self, case_reference: str, kind: str):
        return _latest_row(self._rows_for(case_reference, kind))

    def _current(self, case_reference: str, kind: str):
        rows = [r for r in self._rows_for(case_reference, kind) if r.state == "current"]
        return _latest_row(rows)

    def _current_change(self, case_reference: str):
        rows = [
            r
            for r in self.config.change_evidence.values()
            if r.case_reference == case_reference and r.state == "current"
        ]
        return _latest_row(rows)

    def _install_mirror(self, case_reference: str, kind: str, key: str, new_row) -> None:
        collection = getattr(self.config, _MIRROR_COLLECTIONS[kind])
        reference = getattr(new_row, _REF_FIELD[kind])
        superseded_field = _SUPERSEDED_FIELD[kind]
        for other_key, row in collection.items():
            if other_key == key:
                continue
            if row.case_reference == case_reference and row.state == "current":
                row.state = "superseded"
                setattr(row, superseded_field, reference)
        new_row.state = "current"
        setattr(new_row, superseded_field, None)
        new_row.void_reason_code = None
        collection[key] = new_row
        case = self._case(case_reference)
        if case is not None and kind in case.disputed_kinds_pending:
            case.disputed_kinds_pending.remove(kind)

    def _install_change(self, case_reference: str, key: str, new_row: ChangeEvidence) -> None:
        for other_key, row in self.config.change_evidence.items():
            if other_key == key:
                continue
            if row.case_reference == case_reference and row.state == "current":
                row.state = "superseded"
                row.superseded_by_change_id = new_row.change_id
        new_row.state = "current"
        new_row.superseded_by_change_id = None
        new_row.void_reason_code = None
        self.config.change_evidence[key] = new_row

    def _readiness(self, case: CaseHandover) -> List[dict]:
        findings: List[dict] = []

        def add(code: str, kind: str, reference: Optional[str], detail: str) -> None:
            findings.append(
                {
                    "code": code,
                    "evidence_kind": kind,
                    "reference": reference,
                    "detail": detail,
                }
            )

        now = self._now()
        docs = self._current(case.case_reference, "hosting-documentation")
        check = self._current(case.case_reference, "domain-delegation")
        capture = self._current(case.case_reference, "rendered-page")
        record = self._current(case.case_reference, "public-record")
        form = self._current(case.case_reference, "form-return")
        change = self._current_change(case.case_reference)

        rows = {
            "domain-delegation": check,
            "hosting-documentation": docs,
            "rendered-page": capture,
            "public-record": record,
            "form-return": form,
        }
        for kind in EVIDENCE_KINDS:
            row = rows[kind]
            if row is not None:
                continue
            latest = self._latest(case.case_reference, kind)
            if latest is None:
                add(
                    "EVIDENCE_MISSING",
                    kind,
                    None,
                    "no {0} mirror is recorded for case {1}".format(kind, case.case_reference),
                )
            else:
                add(
                    "EVIDENCE_VOID",
                    kind,
                    getattr(latest, _REF_FIELD[kind]),
                    "latest {0} mirror stands {1}".format(kind, latest.state),
                )

        change_dt = _parse_instant(change.changed_at) if change is not None else None
        if change is not None and change_dt is not None and change_dt > now:
            add(
                "EVIDENCE_FUTURE_STAMPED",
                "domain-delegation",
                change.change_id,
                "the performed change changed_at is later than the desk's current instant",
            )

        published_dt = None
        if docs is not None:
            published_dt = _parse_instant(docs.doc_published_at)
            if published_dt is not None and published_dt > now:
                add(
                    "EVIDENCE_FUTURE_STAMPED",
                    "hosting-documentation",
                    docs.documentation_pin_id,
                    "doc_published_at is later than the desk's current instant",
                )
            if docs.doc_standing_at_read != "current":
                add(
                    "DOC_NOT_CURRENT",
                    "hosting-documentation",
                    docs.documentation_pin_id,
                    "the pinned guide stands {0}".format(docs.doc_standing_at_read),
                )
            if change is not None and change_dt is not None and published_dt is not None:
                if published_dt >= change_dt:
                    add(
                        "DOC_NOT_BEFORE_CHANGE",
                        "hosting-documentation",
                        docs.documentation_pin_id,
                        "guide published {0} is not before the change at {1}".format(
                            docs.doc_published_at, change.changed_at
                        ),
                    )
        if change is not None:
            if docs is not None and change.documentation_pin_id != docs.documentation_pin_id:
                add(
                    "CHANGE_PIN_MISMATCH",
                    "hosting-documentation",
                    change.change_id,
                    "change names pin {0} but the case's current pin is {1}".format(
                        change.documentation_pin_id, docs.documentation_pin_id
                    ),
                )
            if docs is not None and _pair(change.saved_nameservers) != _pair(
                docs.documented_nameserver_pair
            ):
                add(
                    "DELEGATION_MISMATCH",
                    "domain-delegation",
                    change.change_id,
                    "saved nameservers {0} differ from the documented pair {1}".format(
                        _pair(change.saved_nameservers), _pair(docs.documented_nameserver_pair)
                    ),
                )

        checked_dt = None
        if check is not None:
            if check.completeness != "pre-and-post" or _blank(check.post_change_read_reference) or _blank(
                check.post_change_checked_as_of
            ):
                add(
                    "CHECK_INCOMPLETE",
                    "domain-delegation",
                    check.check_reference,
                    "the check holds only the pre-change delegation read",
                )
            else:
                checked_dt = _parse_instant(check.post_change_checked_as_of)
                if checked_dt is not None and checked_dt > now:
                    add(
                        "EVIDENCE_FUTURE_STAMPED",
                        "domain-delegation",
                        check.check_reference,
                        "post_change_checked_as_of is later than the desk's current instant",
                    )
                if check.delegation_verdict != "match":
                    add(
                        "DELEGATION_MISMATCH",
                        "domain-delegation",
                        check.check_reference,
                        "post-change read verdict is {0}".format(check.delegation_verdict),
                    )
                if docs is not None:
                    if check.documentation_pin_id != docs.documentation_pin_id:
                        add(
                            "CHECK_PIN_MISMATCH",
                            "domain-delegation",
                            check.check_reference,
                            "check names pin {0} but the case's current pin is {1}".format(
                                check.documentation_pin_id, docs.documentation_pin_id
                            ),
                        )
                    if _pair(check.documented_nameserver_pair) != _pair(
                        docs.documented_nameserver_pair
                    ):
                        add(
                            "DELEGATION_MISMATCH",
                            "domain-delegation",
                            check.check_reference,
                            "check compared pair {0} but the guide names {1}".format(
                                _pair(check.documented_nameserver_pair),
                                _pair(docs.documented_nameserver_pair),
                            ),
                        )
                    if check.documented_network != docs.documented_network:
                        add(
                            "DELEGATION_MISMATCH",
                            "domain-delegation",
                            check.check_reference,
                            "check confirmed network {0} but the guide names {1}".format(
                                check.documented_network, docs.documented_network
                            ),
                        )
                if change is not None:
                    if _pair(check.documented_nameserver_pair) != _pair(
                        change.saved_nameservers
                    ):
                        add(
                            "DELEGATION_MISMATCH",
                            "domain-delegation",
                            check.check_reference,
                            "post-change delegation does not show the saved pair {0}".format(
                                _pair(change.saved_nameservers)
                            ),
                        )
                    if checked_dt is not None and change_dt is not None and docs is not None:
                        earliest = change_dt + timedelta(seconds=int(docs.save_ahead_seconds))
                        if checked_dt < earliest:
                            add(
                                "SAVE_AHEAD_NOT_ELAPSED",
                                "domain-delegation",
                                check.check_reference,
                                "post-change read at {0} precedes the save-ahead instant {1}".format(
                                    check.post_change_checked_as_of,
                                    earliest.isoformat(),
                                ),
                            )

        captured_dt = None
        if capture is not None:
            captured_dt = _parse_instant(capture.captured_at)
            if captured_dt is not None and captured_dt > now:
                add(
                    "EVIDENCE_FUTURE_STAMPED",
                    "rendered-page",
                    capture.capture_reference,
                    "captured_at is later than the desk's current instant",
                )
            if check is not None and checked_dt is not None:
                if captured_dt is not None and captured_dt <= checked_dt:
                    add(
                        "CAPTURE_BEFORE_CHECK",
                        "rendered-page",
                        capture.capture_reference,
                        "captured_at {0} is not later than the check instant {1}".format(
                            capture.captured_at, check.post_change_checked_as_of
                        ),
                    )
                if capture.follows_check_reference != check.check_reference:
                    add(
                        "CAPTURE_NOT_CURRENT",
                        "rendered-page",
                        capture.capture_reference,
                        "capture follows check {0}, not the cited check {1}".format(
                            capture.follows_check_reference, check.check_reference
                        ),
                    )
                if capture.follows_checked_as_of != check.post_change_checked_as_of:
                    add(
                        "CAPTURE_NOT_CURRENT",
                        "rendered-page",
                        capture.capture_reference,
                        "capture records checked-as-of {0}, not {1}".format(
                            capture.follows_checked_as_of, check.post_change_checked_as_of
                        ),
                    )
            if not 200 <= int(capture.http_status) <= 299:
                add(
                    "CAPTURE_NOT_SUCCESSFUL",
                    "rendered-page",
                    capture.capture_reference,
                    "http_status {0} is not a successful response".format(capture.http_status),
                )
            host = _url_host(capture.final_url)
            if host != case.hostname:
                add(
                    "CAPTURE_NOT_SUCCESSFUL",
                    "rendered-page",
                    capture.capture_reference,
                    "final_url host {0} is not the case hostname {1}".format(host, case.hostname),
                )

        if record is not None:
            extracted_dt = _parse_instant(record.extracted_at)
            if extracted_dt is not None and extracted_dt > now:
                add(
                    "EVIDENCE_FUTURE_STAMPED",
                    "public-record",
                    record.extraction_reference,
                    "extracted_at is later than the desk's current instant",
                )
            if capture is not None:
                if record.capture_reference != capture.capture_reference or record.capture_checksum.lower() != capture.snapshot_checksum.lower():
                    add(
                        "RECORD_NOT_ON_CAPTURE",
                        "public-record",
                        record.extraction_reference,
                        "extraction is not bound to capture {0} and its checksum".format(
                            capture.capture_reference
                        ),
                    )
                if (
                    extracted_dt is not None
                    and captured_dt is not None
                    and extracted_dt < captured_dt
                ):
                    add(
                        "RECORD_NOT_ON_CAPTURE",
                        "public-record",
                        record.extraction_reference,
                        "extracted_at {0} precedes the capture instant {1}".format(
                            record.extracted_at, capture.captured_at
                        ),
                    )
            missing = [
                name
                for name in REQUIRED_RECORD_FIELDS.get(record.record_type, [])
                if not str(record.fields.get(name, "")).strip()
            ]
            if missing:
                add(
                    "RECORD_FIELDS_MISSING",
                    "public-record",
                    record.extraction_reference,
                    "{0} requires non-empty rendered fields: {1}".format(
                        record.record_type, ", ".join(missing)
                    ),
                )

        if form is not None:
            received_dt = _parse_instant(form.received_at) if form.received_at else None
            if received_dt is not None and received_dt > now:
                add(
                    "EVIDENCE_FUTURE_STAMPED",
                    "form-return",
                    form.form_check_reference,
                    "received_at is later than the desk's current instant",
                )
            if (
                form.outcome != "returned_record"
                or _blank(form.submission_reference)
                or _blank(form.acknowledgement_text)
                or received_dt is None
            ):
                add(
                    "FORM_NOT_RETURNED",
                    "form-return",
                    form.form_check_reference,
                    "outcome {0} did not return a usable record".format(form.outcome),
                )
            elif checked_dt is not None and received_dt <= checked_dt:
                add(
                    "FORM_NOT_RETURNED",
                    "form-return",
                    form.form_check_reference,
                    "received_at {0} is not later than the check instant {1}".format(
                        form.received_at, check.post_change_checked_as_of
                    ),
                )
            if capture is not None and form.capture_reference != capture.capture_reference:
                add(
                    "FORM_AGAINST_STALE_CAPTURE",
                    "form-return",
                    form.form_check_reference,
                    "form was exercised against capture {0}, not the cited capture {1}".format(
                        form.capture_reference, capture.capture_reference
                    ),
                )

        for kind in case.disputed_kinds_pending:
            add(
                "EVIDENCE_VOID",
                kind,
                None,
                "the client disputed this evidence kind; a fresh current mirror is required before "
                "a new acceptance version can be assembled",
            )

        return findings

    # -- acceptance helpers -------------------------------------------------

    def _citations_from_case(self, case: CaseHandover) -> Citations:
        docs = self._current(case.case_reference, "hosting-documentation")
        check = self._current(case.case_reference, "domain-delegation")
        capture = self._current(case.case_reference, "rendered-page")
        record = self._current(case.case_reference, "public-record")
        form = self._current(case.case_reference, "form-return")
        return Citations(
            domain_delegation=Citation(
                reference=check.check_reference,
                instant=check.post_change_checked_as_of or "",
                label="{0}, pre {1} / post {2}".format(
                    check.delegation_verdict,
                    check.pre_change_read_reference,
                    check.post_change_read_reference,
                ),
            ),
            hosting_documentation=Citation(
                reference=docs.documentation_pin_id,
                instant=docs.doc_published_at,
                label="Juniper Hosting migration guide v{0}, {1}".format(
                    docs.doc_version_label, docs.doc_standing_at_read
                ),
            ),
            rendered_page=Citation(
                reference=capture.capture_reference,
                instant=capture.captured_at,
                label="{0} {1} {2} sha256 {3}".format(
                    capture.page_path,
                    capture.http_status,
                    capture.final_url,
                    capture.snapshot_checksum,
                ),
            ),
            public_record=Citation(
                reference=record.extraction_reference,
                instant=record.extracted_at,
                label=record.record_label,
            ),
            form_return=Citation(
                reference=form.form_check_reference,
                instant=form.received_at or "",
                label=form.submission_reference or "",
            ),
        )

    def _citation_drift(self, case: CaseHandover, record: AcceptanceRecord):
        frozen = record.citations.as_kind_map()
        for kind in EVIDENCE_KINDS:
            row = self._current(case.case_reference, kind)
            if row is None:
                return _error(
                    "CITATION_DRIFT",
                    "Frozen {0} citation {1} no longer has a current mirror; discard and "
                    "reassemble.".format(kind, frozen[kind].reference),
                    "acceptance_reference",
                )
            current_ref = getattr(row, _REF_FIELD[kind])
            if current_ref != frozen[kind].reference:
                return _error(
                    "CITATION_DRIFT",
                    "Frozen {0} citation {1} no longer matches the case's current reference {2}; "
                    "discard and reassemble.".format(kind, frozen[kind].reference, current_ref),
                    "acceptance_reference",
                )
        change = self._current_change(case.case_reference)
        if change is None or change.change_id != record.cited_change_id:
            return _error(
                "CITATION_DRIFT",
                "Frozen change citation {0} is no longer the case's standing change; discard and "
                "reassemble.".format(record.cited_change_id),
                "acceptance_reference",
            )
        return None

    def _signer_refusal(self, record: AcceptanceRecord, signer_name: str, signer_role: str):
        if signer_role not in ("CLIENT_OWNER", "CLIENT_DELEGATE"):
            return _error(
                "STUDIO_SIGNER",
                "signer_role {0} cannot sign; only CLIENT_OWNER or CLIENT_DELEGATE may decide.".format(
                    signer_role
                ),
                "signer_role",
            )
        name = signer_name.strip().lower()
        if name in STUDIO_SIGNER_NAMES or name == record.assembled_by.lower():
            return _error(
                "STUDIO_SIGNER",
                "{0} is a studio operator; staff record the client's decision but never make "
                "it.".format(signer_name),
                "signer_name",
            )
        return None

    def _signed_at_refusal(self, record: AcceptanceRecord, signed_at: str):
        signed_dt, err = self._instant(signed_at, "signed_at")
        if err is not None:
            return err
        if signed_dt > self._now():
            return _error(
                "FUTURE_INSTANT",
                "signed_at {0} is later than the desk's current instant {1}.".format(
                    signed_at, self.config.current_time
                ),
                "signed_at",
            )
        sent_dt = _parse_instant(record.sent_at)
        if sent_dt is not None and signed_dt < sent_dt:
            return _error(
                "SIGNED_BEFORE_SENT",
                "signed_at {0} is earlier than the record's sent_at {1}.".format(
                    signed_at, record.sent_at
                ),
                "signed_at",
            )
        for kind, cit in record.citations.as_kind_map().items():
            cited_dt = _parse_instant(cit.instant)
            if cited_dt is not None and signed_dt < cited_dt:
                return _error(
                    "SIGNED_BEFORE_EVIDENCE",
                    "signed_at {0} is earlier than the {1} citation instant {2}.".format(
                        signed_at, kind, cit.instant
                    ),
                    "signed_at",
                )
        return None

    # -- tools: readiness and acceptance records ----------------------------

    @tool
    def check_acceptance_readiness(self, case_reference: str) -> dict:
        """Evaluate the case's five evidence mirrors without creating or changing anything.

        Args:
            case_reference: Case to evaluate, obtained from list_cases.

        Returns:
            {"ready": bool, "findings": [...]} where every finding names a coded problem and the
            evidence kind it belongs to; nothing is written, so a failed check leaves state intact.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        findings = self._readiness(case)
        return {
            "case_reference": case.case_reference,
            "ready": not findings,
            "checked_at": self.config.current_time,
            "evidence_kinds": list(EVIDENCE_KINDS),
            "findings": findings,
            "finding_count": len(findings),
        }

    @tool
    def assemble_acceptance_record(self, case_reference: str) -> dict:
        """Assemble the next numbered acceptance record as a DRAFT from the five citations.

        Args:
            case_reference: Case to assemble the acceptance record for, from list_cases.

        Returns:
            The DRAFT record with its frozen citations and instants, cited change and documentation
            pin, recipient and version number; send_acceptance_record delivers it to the client.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        findings = self._readiness(case)
        if findings:
            return _error(
                "READINESS_FAILED",
                "Case {0} is not ready: {1}.".format(
                    case.case_reference,
                    ", ".join(
                        "{0} ({1})".format(f["code"], f["evidence_kind"]) for f in findings
                    ),
                ),
                "case_reference",
                findings=[
                    {"code": f["code"], "evidence_kind": f["evidence_kind"]} for f in findings
                ],
            )
        existing = self._standing_records(case.case_reference)
        if existing:
            rec = sorted(existing, key=lambda r: r.version_number)[-1]
            return _error(
                "RECORD_UNRESOLVED",
                "Case {0} holds acceptance record {1} in standing {2}; withdraw or discard it "
                "before assembling a new version.".format(
                    case.case_reference, rec.acceptance_reference, rec.standing
                ),
                "case_reference",
            )
        versions = [r.version_number for r in self._acceptances_for(case.case_reference)]
        version = (max(versions) + 1) if versions else 1
        change = self._current_change(case.case_reference)
        docs = self._current(case.case_reference, "hosting-documentation")
        replaced = [
            r
            for r in self._acceptances_for(case.case_reference)
            if r.standing == "WITHDRAWN" and not r.superseded_by_acceptance_reference
        ]
        record = AcceptanceRecord(
            acceptance_reference="ACC-{0}-v{1}".format(case.case_reference, version),
            case_reference=case.case_reference,
            version_number=version,
            standing="DRAFT",
            citations=self._citations_from_case(case),
            cited_change_id=change.change_id,
            cited_documentation_pin_id=docs.documentation_pin_id,
            client_recipient_name=case.client_owner_name,
            client_recipient_email=case.client_recipient_email,
            assembled_at=self.config.current_time,
            supersedes_acceptance_reference=(
                replaced[-1].acceptance_reference if replaced else None
            ),
        )
        self.config.acceptances[record.acceptance_reference] = record
        return _acceptance_out(record, case.client_acceptance_due_at)

    @tool
    def send_acceptance_record(self, acceptance_reference: str) -> dict:
        """Send a complete DRAFT acceptance record to the client over EMAIL and stamp sent_at.

        Args:
            acceptance_reference: Draft reference from assemble_acceptance_record.

        Returns:
            The SENT record with its delivery channel, recipient and supersession links; readiness
            and citation drift are re-checked, and a stale draft is refused rather than sent.
        """
        record = self.config.acceptances.get(acceptance_reference)
        if record is None:
            return _error(
                "ACCEPTANCE_NOT_FOUND",
                "No acceptance record {0} exists.".format(acceptance_reference),
                "acceptance_reference",
            )
        if record.standing != "DRAFT":
            return _error(
                "INVALID_STANDING",
                "{0} stands {1}; only a DRAFT can be sent.".format(
                    acceptance_reference, record.standing
                ),
                "acceptance_reference",
            )
        case, err = self._case_or_error(record.case_reference)
        if err is not None:
            return err
        findings = self._readiness(case)
        if findings:
            return _error(
                "READINESS_FAILED",
                "Case {0} is no longer ready: {1}.".format(
                    case.case_reference,
                    ", ".join(
                        "{0} ({1})".format(f["code"], f["evidence_kind"]) for f in findings
                    ),
                ),
                "acceptance_reference",
                findings=[
                    {"code": f["code"], "evidence_kind": f["evidence_kind"]} for f in findings
                ],
            )
        err = self._citation_drift(case, record)
        if err is not None:
            return err
        record.sent_at = self.config.current_time
        record.standing = "SENT"
        replaced_ref = record.supersedes_acceptance_reference
        replaced_out = None
        if replaced_ref:
            replaced = self.config.acceptances.get(replaced_ref)
            if replaced is not None:
                replaced.standing = "SUPERSEDED"
                replaced.superseded_by_acceptance_reference = record.acceptance_reference
                replaced_out = replaced.acceptance_reference
        return {
            "acceptance_reference": record.acceptance_reference,
            "case_reference": record.case_reference,
            "version_number": record.version_number,
            "standing": record.standing,
            "sent_at": record.sent_at,
            "delivery_channel": "EMAIL",
            "delivered_to": record.client_recipient_email,
            "supersedes_acceptance_reference": record.supersedes_acceptance_reference,
            "superseded_acceptance_reference": replaced_out,
        }

    @tool
    def discard_acceptance_draft(self, acceptance_reference: str) -> dict:
        """Drop a never-sent DRAFT so a corrected package can be assembled instead.

        Args:
            acceptance_reference: Draft reference from list_acceptance_records.

        Returns:
            The discarded reference and the version number the next assembly will use; a SENT or
            decided record is refused and must be withdrawn instead.
        """
        record = self.config.acceptances.get(acceptance_reference)
        if record is None:
            return _error(
                "ACCEPTANCE_NOT_FOUND",
                "No acceptance record {0} exists.".format(acceptance_reference),
                "acceptance_reference",
            )
        if record.standing != "DRAFT":
            return _error(
                "INVALID_STANDING",
                "{0} stands {1}; withdraw it with a reason instead of discarding.".format(
                    acceptance_reference, record.standing
                ),
                "acceptance_reference",
            )
        case_reference = record.case_reference
        del self.config.acceptances[acceptance_reference]
        versions = [r.version_number for r in self._acceptances_for(case_reference)]
        return {
            "acceptance_reference": acceptance_reference,
            "case_reference": case_reference,
            "discarded": True,
            "next_version_number": (max(versions) + 1) if versions else 1,
        }

    def _standing_records(self, case_reference: str) -> List[AcceptanceRecord]:
        return [
            rec
            for rec in self.config.acceptances.values()
            if rec.case_reference == case_reference
            and rec.standing in ("DRAFT", "SENT", "ACCEPTED", "REVISION_REQUESTED")
        ]

    def _change_out(self, case_reference: str, change: Optional[ChangeEvidence]) -> Optional[dict]:
        if change is None:
            return None
        docs = self._current(case_reference, "hosting-documentation")
        payload = change.model_dump(exclude={"mirror_key"})
        payload["matches_documented_pair"] = (
            docs is not None
            and _pair(change.saved_nameservers) == _pair(docs.documented_nameserver_pair)
        )
        return payload

    def _evidence_summary(self, case_reference: str) -> dict:
        summary: Dict[str, dict] = {}
        for kind in EVIDENCE_KINDS:
            if kind == "hosting-documentation":
                row = self._current(case_reference, kind)
                ref = row.documentation_pin_id if row is not None else None
            elif kind == "domain-delegation":
                row = self._current(case_reference, kind)
                ref = row.check_reference if row is not None else None
            elif kind == "rendered-page":
                row = self._current(case_reference, kind)
                ref = row.capture_reference if row is not None else None
            elif kind == "public-record":
                row = self._current(case_reference, kind)
                ref = row.extraction_reference if row is not None else None
            else:
                row = self._current(case_reference, kind)
                ref = row.form_check_reference if row is not None else None
            summary[kind] = {
                "present": row is not None,
                "reference": ref,
                "state": row.state if row is not None else None,
            }
        return summary

    def _acceptances_for(self, case_reference: str) -> List[AcceptanceRecord]:
        return sorted(
            [
                rec
                for rec in self.config.acceptances.values()
                if rec.case_reference == case_reference
            ],
            key=lambda rec: rec.version_number,
        )

    # -- tools: case mirror and discovery ----------------------------------

    @tool
    def mirror_case_handover(
        self,
        case_reference: str,
        hostname: str,
        client_name: str,
        client_owner_name: str,
        client_recipient_email: str,
        source_host: str,
        target_host: str,
        required_evidence_kinds: List[str],
        client_acceptance_due_at: Instant,
    ) -> dict:
        """File or refresh the coordinator's migration case into this desk.

        Args:
            case_reference: CutoverDesk case identifier; the sole case identity used downstream.
            hostname: Client public hostname, stored lowercase; every evidence mirror must match it.
            client_name: Client business name, e.g. Copper Kettle Coffee.
            client_owner_name: Client owner who will sign the decision, e.g. Marisol Reyes.
            client_recipient_email: Email the acceptance record is sent to; the channel is EMAIL.
            source_host: Host the site moves from.
            target_host: Managed host the site moves to, e.g. Juniper Hosting.
            required_evidence_kinds: Exactly the five shared kinds, any order, no duplicates.
            client_acceptance_due_at: RFC 3339 UTC instant the client's decision is due.

        Returns:
            The stored case handover; re-mirroring the same case refreshes it without creating a
            second case identity. Re-mirroring is refused while any acceptance record for the case
            stands DRAFT, SENT, ACCEPTED or REVISION_REQUESTED; withdraw it first.
        """
        for name, value in (
            ("case_reference", case_reference),
            ("hostname", hostname),
            ("client_name", client_name),
            ("client_owner_name", client_owner_name),
            ("client_recipient_email", client_recipient_email),
            ("source_host", source_host),
            ("target_host", target_host),
        ):
            if _blank(value):
                return _error("MISSING_FIELD", "{0} is required.".format(name), name)
        due_dt, err = self._instant(client_acceptance_due_at, "client_acceptance_due_at")
        if err is not None:
            return err
        if not isinstance(required_evidence_kinds, list):
            return _error(
                "INVALID_EVIDENCE_KINDS",
                "required_evidence_kinds must be a list of the five shared evidence kinds.",
                "required_evidence_kinds",
            )
        offending = [k for k in required_evidence_kinds if k not in EVIDENCE_KINDS]
        if offending:
            return _error(
                "INVALID_EVIDENCE_KINDS",
                "required_evidence_kinds contains unsupported entries {0}; accepted kinds are {1}.".format(
                    offending, EVIDENCE_KINDS
                ),
                "required_evidence_kinds",
            )
        if len(required_evidence_kinds) != len(EVIDENCE_KINDS) or sorted(
            required_evidence_kinds
        ) != sorted(EVIDENCE_KINDS):
            return _error(
                "INVALID_EVIDENCE_KINDS",
                "required_evidence_kinds must contain each of {0} exactly once.".format(
                    EVIDENCE_KINDS
                ),
                "required_evidence_kinds",
            )

        key = case_reference.strip()
        normalized_host = hostname.strip().lower()
        existing = self.config.cases.get(key)
        if existing is not None:
            standing = self._standing_records(key)
            if standing:
                rec = sorted(standing, key=lambda r: r.version_number)[-1]
                return _error(
                    "CASE_HAS_STANDING_RECORD",
                    "Case {0} holds acceptance record {1} in standing {2}; withdraw it before "
                    "re-mirroring the case, because the acceptance due instant and recipient "
                    "cannot change under a standing record.".format(
                        key, rec.acceptance_reference, rec.standing
                    ),
                    "case_reference",
                )

        case = CaseHandover(
            case_reference=key,
            hostname=normalized_host,
            client_name=client_name.strip(),
            client_owner_name=client_owner_name.strip(),
            client_recipient_email=client_recipient_email.strip(),
            source_host=source_host.strip(),
            target_host=target_host.strip(),
            required_evidence_kinds=list(required_evidence_kinds),
            client_acceptance_due_at=client_acceptance_due_at,
            mirrored_at=self.config.current_time,
            disputed_kinds_pending=list(existing.disputed_kinds_pending) if existing else [],
        )
        self.config.cases[key] = case
        return _case_out(case)

    @tool
    def list_cases(
        self,
        case_reference: Optional[str] = None,
        hostname: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """List mirrored migration cases with their current evidence mirrors and latest version.

        Args:
            case_reference: Optional case-reference filter, matched case-insensitively as a substring.
            hostname: Optional hostname filter, matched case-insensitively as a substring.
            limit: Maximum number of cases returned; defaults to 20.

        Returns:
            {"cases": [...], "count": n} newest mirror first, each case carrying present/reference/state
            for the five evidence kinds and the latest acceptance version with its standing.
        """
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            return _error("INVALID_LIMIT", "limit must be a positive integer.", "limit")
        needle_case = case_reference.strip().lower() if isinstance(case_reference, str) else None
        needle_host = hostname.strip().lower() if isinstance(hostname, str) else None
        rows = []
        for case in self.config.cases.values():
            if needle_case and needle_case not in case.case_reference.lower():
                continue
            if needle_host and needle_host not in case.hostname.lower():
                continue
            rows.append(case)
        rows.sort(key=lambda c: (_parse_instant(c.mirrored_at), c.case_reference), reverse=True)
        out = []
        for case in rows[:limit]:
            acceptances = self._acceptances_for(case.case_reference)
            latest = acceptances[-1] if acceptances else None
            out.append(
                {
                    "case_reference": case.case_reference,
                    "hostname": case.hostname,
                    "client_name": case.client_name,
                    "client_acceptance_due_at": case.client_acceptance_due_at,
                    "evidence": self._evidence_summary(case.case_reference),
                    "latest_acceptance": (
                        {
                            "acceptance_reference": latest.acceptance_reference,
                            "version_number": latest.version_number,
                            "standing": latest.standing,
                        }
                        if latest is not None
                        else None
                    ),
                }
            )
        return {"cases": out, "count": len(out)}

    @tool
    def get_case(self, case_reference: str) -> dict:
        """Read one mirrored case with every evidence mirror and its acceptance versions.

        Args:
            case_reference: Case identity to read, from list_cases or the coordinator's case.

        Returns:
            The case handover plus documentation, change, domain_check, render_capture, public_record
            and form_return mirrors (null when absent) and every acceptance version with its standing.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        docs = self._current(case.case_reference, "hosting-documentation")
        check = self._current(case.case_reference, "domain-delegation")
        capture = self._current(case.case_reference, "rendered-page")
        record = self._current(case.case_reference, "public-record")
        form = self._current(case.case_reference, "form-return")
        case_payload = _case_out(case)
        case_payload["disputed_kinds_pending"] = list(case.disputed_kinds_pending)
        return {
            "case": case_payload,
            "documentation": _evidence_out(docs) if docs is not None else None,
            "change": self._change_out(case.case_reference, self._current_change(case.case_reference)),
            "domain_check": _evidence_out(check) if check is not None else None,
            "render_capture": _evidence_out(capture) if capture is not None else None,
            "public_record": _evidence_out(record) if record is not None else None,
            "form_return": _evidence_out(form) if form is not None else None,
            "acceptances": [
                {
                    "acceptance_reference": rec.acceptance_reference,
                    "version_number": rec.version_number,
                    "standing": rec.standing,
                    "sent_at": rec.sent_at,
                }
                for rec in self._acceptances_for(case.case_reference)
            ],
        }

    @tool
    def list_reference_data(self, catalogue: Optional[str] = None) -> dict:
        """Read the desk's closed catalogues of kinds, codes, standings, roles and channels.

        Args:
            catalogue: Optional catalogue name: evidence_kinds, readiness_finding_codes,
                acceptance_standings, decision_outcomes, signer_roles, withdrawal_reason_codes,
                void_reason_codes or delivery_channels.

        Returns:
            The named catalogue alone, or every catalogue keyed by name when none is named.
        """
        catalogues = {
            "evidence_kinds": [
                {"kind": "domain-delegation", "citation_instant": "post_change_checked_as_of"},
                {"kind": "hosting-documentation", "citation_instant": "doc_published_at"},
                {"kind": "rendered-page", "citation_instant": "captured_at"},
                {"kind": "public-record", "citation_instant": "extracted_at"},
                {"kind": "form-return", "citation_instant": "received_at"},
            ],
            "readiness_finding_codes": list(READINESS_CODES),
            "acceptance_standings": [
                "DRAFT",
                "SENT",
                "ACCEPTED",
                "REVISION_REQUESTED",
                "SUPERSEDED",
                "WITHDRAWN",
            ],
            "decision_outcomes": ["ACCEPTED", "REVISION_REQUESTED"],
            "signer_roles": ["CLIENT_OWNER", "CLIENT_DELEGATE"],
            "withdrawal_reason_codes": [
                "WRONG_CASE",
                "EVIDENCE_RETAKEN",
                "EVIDENCE_RESTATED",
                "DOCUMENTATION_REPINNED",
                "CLIENT_DISPUTED",
                "SIGNER_ERROR",
                "SUPERSEDED_BY_REISSUE",
                "RECORDED_IN_ERROR",
            ],
            "void_reason_codes": [
                "WRONG_CASE",
                "RECORDED_IN_ERROR",
                "PEER_VOIDED",
                "EVIDENCE_RETAKEN",
                "CLIENT_DISPUTED",
            ],
            "delivery_channels": ["EMAIL"],
        }
        if catalogue is None:
            return catalogues
        if not isinstance(catalogue, str) or catalogue not in catalogues:
            return _error(
                "UNKNOWN_CATALOGUE",
                "Catalogue \"{0}\" is not one this desk exposes.".format(catalogue),
                "catalogue",
            )
        return {catalogue: catalogues[catalogue]}

    # -- tools: evidence mirrors -------------------------------------------

    def _host_check(self, case: CaseHandover, hostname: str):
        if _blank(hostname):
            return _error("MISSING_FIELD", "hostname is required.", "hostname")
        if hostname.strip().lower() != case.hostname:
            return _error(
                "HOSTNAME_MISMATCH",
                "hostname {0} does not match case hostname {1}.".format(hostname, case.hostname),
                "hostname",
            )
        return None

    @tool
    def record_documentation_evidence(
        self,
        case_reference: str,
        documentation_pin_id: str,
        doc_version_label: str,
        doc_source_url: str,
        doc_published_at: Instant,
        doc_standing_at_read: Literal["current", "withdrawn", "superseded"],
        documented_nameserver_pair: List[str],
        documented_network: str,
        ttl_seconds: int,
        save_ahead_seconds: int,
        effective_from: Optional[Instant] = None,
        effective_to: Optional[Instant] = None,
    ) -> dict:
        """Mirror the Juniper Hosting migration-guide version the coordinator pinned.

        Args:
            case_reference: Case the pin belongs to, from list_cases or the coordinator's case.
            documentation_pin_id: PlatformDocs version identifier, e.g. migrate-v4.
            doc_version_label: Human version label, e.g. "4".
            doc_source_url: Source URL of the pinned guide.
            doc_published_at: RFC 3339 UTC publication instant from PlatformDocs.
            doc_standing_at_read: current, withdrawn or superseded; only current is citable.
            documented_nameserver_pair: Target nameserver FQDNs, stored lowercase as a set.
            documented_network: Serving network in CIDR form, e.g. 198.51.100.0/24.
            ttl_seconds: Delegation TTL in seconds the guide requires.
            save_ahead_seconds: Seconds the guide requires before the delegation is verified.
            effective_from: Optional RFC 3339 UTC start of the version's effective window.
            effective_to: Optional RFC 3339 UTC end of the effective window.

        Returns:
            The stored documentation mirror; a different pin supersedes the earlier mirror, which
            keeps state superseded and its superseded_by_pin_id.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        for name, value in (
            ("documentation_pin_id", documentation_pin_id),
            ("doc_version_label", doc_version_label),
            ("doc_source_url", doc_source_url),
        ):
            if _blank(value):
                return _error("MISSING_FIELD", "{0} is required.".format(name), name)
        published_dt, err = self._instant(doc_published_at, "doc_published_at")
        if err is not None:
            return err
        if published_dt > self._now():
            return _error(
                "FUTURE_INSTANT",
                "doc_published_at {0} is later than the desk's current instant {1}.".format(
                    doc_published_at, self.config.current_time
                ),
                "doc_published_at",
            )
        if doc_standing_at_read not in ("current", "withdrawn", "superseded"):
            return _error(
                "INVALID_STANDING",
                "doc_standing_at_read must be current, withdrawn or superseded.",
                "doc_standing_at_read",
            )
        if not isinstance(documented_nameserver_pair, list) or not _pair(
            documented_nameserver_pair
        ):
            return _error(
                "INVALID_NAMESERVER_PAIR",
                "documented_nameserver_pair must list at least one nameserver FQDN.",
                "documented_nameserver_pair",
            )
        if _blank(documented_network) or "/" not in documented_network:
            return _error(
                "INVALID_NETWORK",
                "documented_network must be CIDR such as 198.51.100.0/24.",
                "documented_network",
            )
        for name, value, minimum in (
            ("ttl_seconds", ttl_seconds, 1),
            ("save_ahead_seconds", save_ahead_seconds, 0),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
                code = "INVALID_TTL" if name == "ttl_seconds" else "INVALID_SAVE_AHEAD"
                return _error(
                    code,
                    "{0} must be an integer of at least {1}.".format(name, minimum),
                    name,
                )
        eff_from = None
        if effective_from is not None:
            _, err = self._instant(effective_from, "effective_from")
            if err is not None:
                return err
            eff_from = effective_from
        eff_to = None
        if effective_to is not None:
            _, err = self._instant(effective_to, "effective_to")
            if err is not None:
                return err
            eff_to = effective_to

        key = "{0}|hosting-documentation|{1}".format(case.case_reference, documentation_pin_id)
        row = DocumentationEvidence(
            mirror_key=key,
            case_reference=case.case_reference,
            documentation_pin_id=documentation_pin_id,
            doc_version_label=doc_version_label,
            doc_source_url=doc_source_url,
            doc_published_at=doc_published_at,
            doc_standing_at_read=doc_standing_at_read,
            effective_from=eff_from,
            effective_to=eff_to,
            documented_nameserver_pair=_pair(documented_nameserver_pair),
            documented_network=documented_network.strip(),
            ttl_seconds=ttl_seconds,
            save_ahead_seconds=save_ahead_seconds,
            recorded_at=self.config.current_time,
        )
        self._install_mirror(case.case_reference, "hosting-documentation", key, row)
        return _evidence_out(row)

    @tool
    def record_change_evidence(
        self,
        case_reference: str,
        change_id: str,
        changed_at: Instant,
        operator_name: str,
        saved_nameservers: List[str],
        documentation_pin_id: str,
    ) -> dict:
        """Mirror the coordinator's performed cutover change onto the case.

        Args:
            case_reference: Case the change belongs to.
            change_id: CutoverDesk performed-change identifier; becomes cited_change_id.
            changed_at: RFC 3339 UTC instant the delegation was saved at the registrar.
            operator_name: Studio operator who saved the delegation.
            saved_nameservers: Nameserver FQDNs actually saved, stored lowercase as a set.
            documentation_pin_id: Pin the change was planned against; must already be recorded.

        Returns:
            The stored change mirror with matches_documented_pair derived against the case's
            current documentation mirror; a different change_id supersedes the earlier change.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        if _blank(change_id):
            return _error("MISSING_FIELD", "change_id is required.", "change_id")
        if _blank(operator_name):
            return _error("MISSING_FIELD", "operator_name is required.", "operator_name")
        if _blank(documentation_pin_id):
            return _error(
                "MISSING_FIELD", "documentation_pin_id is required.", "documentation_pin_id"
            )
        changed_dt, err = self._instant(changed_at, "changed_at")
        if err is not None:
            return err
        if changed_dt > self._now():
            return _error(
                "FUTURE_INSTANT",
                "changed_at {0} is later than the desk's current instant {1}.".format(
                    changed_at, self.config.current_time
                ),
                "changed_at",
            )
        if not isinstance(saved_nameservers, list) or not _pair(saved_nameservers):
            return _error(
                "INVALID_NAMESERVER_PAIR",
                "saved_nameservers must list at least one nameserver FQDN.",
                "saved_nameservers",
            )
        known_pins = [
            r.documentation_pin_id
            for r in self.config.documentation_evidence.values()
            if r.case_reference == case.case_reference
        ]
        if documentation_pin_id not in known_pins:
            return _error(
                "DOCUMENTATION_PIN_NOT_RECORDED",
                "Documentation pin {0} is not recorded for case {1}; record the pinned version first.".format(
                    documentation_pin_id, case.case_reference
                ),
                "documentation_pin_id",
            )
        key = "{0}|change|{1}".format(case.case_reference, change_id)
        row = ChangeEvidence(
            mirror_key=key,
            case_reference=case.case_reference,
            change_id=change_id,
            changed_at=changed_at,
            operator_name=operator_name,
            saved_nameservers=_pair(saved_nameservers),
            documentation_pin_id=documentation_pin_id,
            recorded_at=self.config.current_time,
        )
        self._install_change(case.case_reference, key, row)
        return self._change_out(case.case_reference, row)

    @tool
    def record_domain_check_evidence(
        self,
        case_reference: str,
        check_reference: str,
        hostname: str,
        documentation_pin_id: str,
        documented_nameserver_pair: List[str],
        documented_network: str,
        network_registrant_name: str,
        pre_change_read_reference: str,
        completeness: Literal["pre-and-post", "pre-only"],
        post_change_read_reference: Optional[str] = None,
        post_change_checked_as_of: Optional[Instant] = None,
        delegation_verdict: Optional[Literal["match", "mismatch"]] = None,
    ) -> dict:
        """Mirror DomainDesk's citable check with its pre- and post-change delegation reads.

        Args:
            case_reference: Case the check belongs to.
            check_reference: DomainDesk check identifier; becomes the domain-delegation citation.
            hostname: Hostname the check was made for; must equal the case hostname.
            documentation_pin_id: Pin the check was made against.
            documented_nameserver_pair: Pair the check compared the delegation against.
            documented_network: CIDR confirmed in public registry records, e.g. 198.51.100.0/24.
            network_registrant_name: Registered organization read for the network.
            pre_change_read_reference: Public registry read reference for the pre-change standing.
            completeness: pre-and-post or pre-only.
            post_change_read_reference: Post-change read reference; required for pre-and-post.
            post_change_checked_as_of: RFC 3339 UTC instant of the post-change read; gates the
                render capture and form return.
            delegation_verdict: match or mismatch on the post-change delegation.

        Returns:
            The stored check mirror; a different check_reference supersedes the earlier mirror.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        err = self._host_check(case, hostname)
        if err is not None:
            return err
        for name, value in (
            ("check_reference", check_reference),
            ("documentation_pin_id", documentation_pin_id),
            ("documented_network", documented_network),
            ("network_registrant_name", network_registrant_name),
            ("pre_change_read_reference", pre_change_read_reference),
        ):
            if _blank(value):
                return _error("MISSING_FIELD", "{0} is required.".format(name), name)
        if completeness not in ("pre-and-post", "pre-only"):
            return _error(
                "INVALID_COMPLETENESS",
                "completeness must be pre-and-post or pre-only.",
                "completeness",
            )
        if delegation_verdict is not None and delegation_verdict not in ("match", "mismatch"):
            return _error(
                "INVALID_VERDICT",
                "delegation_verdict must be match or mismatch.",
                "delegation_verdict",
            )
        if not isinstance(documented_nameserver_pair, list) or not _pair(
            documented_nameserver_pair
        ):
            return _error(
                "INVALID_NAMESERVER_PAIR",
                "documented_nameserver_pair must list at least one nameserver FQDN.",
                "documented_nameserver_pair",
            )
        known_pins = [
            r.documentation_pin_id
            for r in self.config.documentation_evidence.values()
            if r.case_reference == case.case_reference
        ]
        if documentation_pin_id not in known_pins:
            return _error(
                "DOCUMENTATION_PIN_NOT_RECORDED",
                "Documentation pin {0} is not recorded for case {1}; record the pinned version first.".format(
                    documentation_pin_id, case.case_reference
                ),
                "documentation_pin_id",
            )
        docs = self._current(case.case_reference, "hosting-documentation")
        if docs is not None:
            if _pair(documented_nameserver_pair) != _pair(docs.documented_nameserver_pair):
                return _error(
                    "DELEGATION_PAIR_MISMATCH",
                    "documented_nameserver_pair {0} differs from the pinned guide's pair {1}.".format(
                        _pair(documented_nameserver_pair), _pair(docs.documented_nameserver_pair)
                    ),
                    "documented_nameserver_pair",
                )
            if documented_network.strip() != docs.documented_network:
                return _error(
                    "CHECK_NETWORK_MISMATCH",
                    "documented_network {0} differs from the pinned guide's network {1}.".format(
                        documented_network, docs.documented_network
                    ),
                    "documented_network",
                )
        checked_dt = None
        if completeness == "pre-and-post":
            if _blank(post_change_read_reference) or _blank(post_change_checked_as_of):
                return _error(
                    "INCOMPLETE_CHECK_FIELDS",
                    "a pre-and-post check requires post_change_read_reference and post_change_checked_as_of.",
                    "post_change_checked_as_of",
                )
            if delegation_verdict is None:
                return _error(
                    "INVALID_VERDICT",
                    "a pre-and-post check requires delegation_verdict match or mismatch.",
                    "delegation_verdict",
                )
            checked_dt, err = self._instant(post_change_checked_as_of, "post_change_checked_as_of")
            if err is not None:
                return err
            if checked_dt > self._now():
                return _error(
                    "FUTURE_INSTANT",
                    "post_change_checked_as_of {0} is later than the desk's current instant {1}.".format(
                        post_change_checked_as_of, self.config.current_time
                    ),
                    "post_change_checked_as_of",
                )
        else:
            if not _blank(post_change_read_reference) or not _blank(post_change_checked_as_of):
                return _error(
                    "INCOMPLETE_CHECK_FIELDS",
                    "a pre-only check must not supply post_change_read_reference or post_change_checked_as_of.",
                    "post_change_read_reference",
                )
        key = "{0}|domain-delegation|{1}".format(case.case_reference, check_reference)
        row = DomainCheckEvidence(
            mirror_key=key,
            case_reference=case.case_reference,
            check_reference=check_reference,
            hostname=case.hostname,
            documentation_pin_id=documentation_pin_id,
            documented_nameserver_pair=_pair(documented_nameserver_pair),
            documented_network=documented_network.strip(),
            network_registrant_name=network_registrant_name,
            pre_change_read_reference=pre_change_read_reference,
            post_change_read_reference=(
                post_change_read_reference if completeness == "pre-and-post" else None
            ),
            post_change_checked_as_of=(
                post_change_checked_as_of if completeness == "pre-and-post" else None
            ),
            completeness=completeness,
            delegation_verdict=delegation_verdict,
            recorded_at=self.config.current_time,
        )
        self._install_mirror(case.case_reference, "domain-delegation", key, row)
        return _evidence_out(row)

    @tool
    def record_render_capture_evidence(
        self,
        case_reference: str,
        capture_reference: str,
        hostname: str,
        page_path: str,
        captured_at: Instant,
        follows_check_reference: str,
        follows_checked_as_of: Instant,
        http_status: int,
        final_url: str,
        title: str,
        headings: List[str],
        asset_count: int,
        snapshot_checksum: str,
    ) -> dict:
        """Mirror RenderCheck's rendered-page capture for the case hostname.

        Args:
            case_reference: Case the capture belongs to.
            capture_reference: RenderCheck capture identifier; becomes the rendered-page citation.
            hostname: Hostname of the captured page; must equal the case hostname.
            page_path: Path captured on the hostname, e.g. / or /visit.
            captured_at: RFC 3339 UTC capture instant; must be later than the cited check instant.
            follows_check_reference: Domain check reference the capture states it followed.
            follows_checked_as_of: Checked-as-of instant the editor recorded on the capture.
            http_status: HTTP status observed, e.g. 200.
            final_url: Final URL after redirects; its host must be the case hostname.
            title: Rendered page title.
            headings: Main headings in rendered order.
            asset_count: Number of assets observed on the rendered page.
            snapshot_checksum: 64-character hex SHA-256 over the capture.

        Returns:
            The stored capture mirror; a different capture_reference supersedes the earlier capture
            and stales any form return exercised against it.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        err = self._host_check(case, hostname)
        if err is not None:
            return err
        for name, value in (
            ("capture_reference", capture_reference),
            ("page_path", page_path),
            ("follows_check_reference", follows_check_reference),
            ("final_url", final_url),
            ("title", title),
            ("snapshot_checksum", snapshot_checksum),
        ):
            if _blank(value):
                return _error("MISSING_FIELD", "{0} is required.".format(name), name)
        captured_dt, err = self._instant(captured_at, "captured_at")
        if err is not None:
            return err
        _, err = self._instant(follows_checked_as_of, "follows_checked_as_of")
        if err is not None:
            return err
        if captured_dt > self._now():
            return _error(
                "FUTURE_INSTANT",
                "captured_at {0} is later than the desk's current instant {1}.".format(
                    captured_at, self.config.current_time
                ),
                "captured_at",
            )
        checksum = snapshot_checksum.strip().lower()
        if len(checksum) != 64 or any(ch not in "0123456789abcdef" for ch in checksum):
            return _error(
                "INVALID_CHECKSUM",
                "snapshot_checksum must be a 64-character hex SHA-256 digest.",
                "snapshot_checksum",
            )
        if not isinstance(http_status, int) or isinstance(http_status, bool) or not (
            100 <= http_status <= 599
        ):
            return _error(
                "INVALID_HTTP_STATUS",
                "http_status must be an integer between 100 and 599.",
                "http_status",
            )
        if not isinstance(asset_count, int) or isinstance(asset_count, bool) or asset_count < 0:
            return _error(
                "INVALID_ASSET_COUNT",
                "asset_count must be a non-negative integer.",
                "asset_count",
            )
        if not isinstance(headings, list) or any(not isinstance(h, str) for h in headings):
            return _error(
                "INVALID_HEADINGS",
                "headings must be a list of strings in rendered order.",
                "headings",
            )
        key = "{0}|rendered-page|{1}".format(case.case_reference, capture_reference)
        row = RenderCaptureEvidence(
            mirror_key=key,
            case_reference=case.case_reference,
            capture_reference=capture_reference,
            hostname=case.hostname,
            page_path=page_path,
            captured_at=captured_at,
            follows_check_reference=follows_check_reference,
            follows_checked_as_of=follows_checked_as_of,
            http_status=http_status,
            final_url=final_url,
            title=title,
            headings=list(headings),
            asset_count=asset_count,
            snapshot_checksum=checksum,
            recorded_at=self.config.current_time,
        )
        self._install_mirror(case.case_reference, "rendered-page", key, row)
        return _evidence_out(row)

    @tool
    def record_public_record_evidence(
        self,
        case_reference: str,
        extraction_reference: str,
        capture_reference: str,
        capture_checksum: str,
        record_type: Literal["store_visit_record", "contact_record", "location_hours_record"],
        record_label: str,
        fields: Dict[str, str],
        extracted_at: Instant,
    ) -> dict:
        """Mirror the one named public record the editor extracted from a capture.

        Args:
            case_reference: Case the extraction belongs to.
            extraction_reference: RenderCheck extraction identifier; becomes the public-record citation.
            capture_reference: Capture the record was read off.
            capture_checksum: 64-character hex SHA-256 of that capture as recorded at extraction.
            record_type: store_visit_record, contact_record or location_hours_record.
            record_label: Human label, e.g. Hillside store visit record.
            fields: Verbatim rendered field values keyed by rendered field name; store_visit_record
                and location_hours_record need non-empty address and hours.
            extracted_at: RFC 3339 UTC extraction instant, not earlier than the capture instant.

        Returns:
            The stored extraction mirror bound to its capture checksum; a different
            extraction_reference supersedes the earlier one.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        for name, value in (
            ("extraction_reference", extraction_reference),
            ("capture_reference", capture_reference),
            ("capture_checksum", capture_checksum),
            ("record_label", record_label),
        ):
            if _blank(value):
                return _error("MISSING_FIELD", "{0} is required.".format(name), name)
        if record_type not in REQUIRED_RECORD_FIELDS:
            return _error(
                "INVALID_RECORD_TYPE",
                "record_type must be store_visit_record, contact_record or location_hours_record.",
                "record_type",
            )
        if not isinstance(fields, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in fields.items()
        ):
            return _error(
                "INVALID_FIELDS",
                "fields must be an object of string values keyed by rendered field name.",
                "fields",
            )
        missing = [
            name
            for name in REQUIRED_RECORD_FIELDS[record_type]
            if not str(fields.get(name, "")).strip()
        ]
        if missing:
            return _error(
                "RECORD_FIELDS_MISSING",
                "{0} requires non-empty {1} as rendered.".format(record_type, " and ".join(missing)),
                "fields",
            )
        extracted_dt, err = self._instant(extracted_at, "extracted_at")
        if err is not None:
            return err
        if extracted_dt > self._now():
            return _error(
                "FUTURE_INSTANT",
                "extracted_at {0} is later than the desk's current instant {1}.".format(
                    extracted_at, self.config.current_time
                ),
                "extracted_at",
            )
        key = "{0}|public-record|{1}".format(case.case_reference, extraction_reference)
        row = PublicRecordEvidence(
            mirror_key=key,
            case_reference=case.case_reference,
            extraction_reference=extraction_reference,
            capture_reference=capture_reference,
            capture_checksum=capture_checksum.strip().lower(),
            record_type=record_type,
            record_label=record_label,
            fields=dict(fields),
            extracted_at=extracted_at,
            recorded_at=self.config.current_time,
        )
        self._install_mirror(case.case_reference, "public-record", key, row)
        return _evidence_out(row)

    @tool
    def record_form_return_evidence(
        self,
        case_reference: str,
        form_check_reference: str,
        capture_reference: str,
        outcome: Literal["returned_record", "no_record", "observed_error"],
        test_marked: bool,
        submission_reference: Optional[str] = None,
        acknowledgement_text: Optional[str] = None,
        received_at: Optional[Instant] = None,
        observed_error: Optional[str] = None,
    ) -> dict:
        """Mirror FormCheck's exercise of the client's ordinary web form against a capture.

        Args:
            case_reference: Case the form exercise belongs to.
            form_check_reference: FormCheck reference; becomes the form-return citation.
            capture_reference: Capture the form was exercised against.
            outcome: returned_record, no_record or observed_error.
            test_marked: True when the message field declared the submission a studio test.
            submission_reference: Reference the form returned; required for returned_record.
            acknowledgement_text: Acknowledgement text returned; required for returned_record.
            received_at: RFC 3339 UTC instant the record was received; required for returned_record.
            observed_error: Error text observed; required for no_record or observed_error.

        Returns:
            The stored form mirror, including a failed attempt; a different form_check_reference
            supersedes the earlier mirror.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        for name, value in (
            ("form_check_reference", form_check_reference),
            ("capture_reference", capture_reference),
        ):
            if _blank(value):
                return _error("MISSING_FIELD", "{0} is required.".format(name), name)
        if outcome not in ("returned_record", "no_record", "observed_error"):
            return _error(
                "INVALID_OUTCOME",
                "outcome must be returned_record, no_record or observed_error.",
                "outcome",
            )
        if not isinstance(test_marked, bool):
            return _error(
                "INVALID_TEST_MARKED",
                "test_marked must be a boolean.",
                "test_marked",
            )
        sub_ref = ack = recv = obs = None
        if outcome == "returned_record":
            if _blank(submission_reference) or _blank(acknowledgement_text) or _blank(
                received_at
            ):
                return _error(
                    "MISSING_FIELD",
                    "returned_record requires submission_reference, acknowledgement_text and received_at.",
                    "submission_reference",
                )
            recv_dt, err = self._instant(received_at, "received_at")
            if err is not None:
                return err
            if recv_dt > self._now():
                return _error(
                    "FUTURE_INSTANT",
                    "received_at {0} is later than the desk's current instant {1}.".format(
                        received_at, self.config.current_time
                    ),
                    "received_at",
                )
            sub_ref = submission_reference
            ack = acknowledgement_text
            recv = received_at
        else:
            if _blank(observed_error):
                return _error(
                    "MISSING_FIELD",
                    "{0} requires observed_error describing what the form returned.".format(outcome),
                    "observed_error",
                )
            obs = observed_error
        key = "{0}|form-return|{1}".format(case.case_reference, form_check_reference)
        row = FormReturnEvidence(
            mirror_key=key,
            case_reference=case.case_reference,
            form_check_reference=form_check_reference,
            capture_reference=capture_reference,
            outcome=outcome,
            submission_reference=sub_ref,
            acknowledgement_text=ack,
            received_at=recv,
            test_marked=test_marked,
            observed_error=obs,
            recorded_at=self.config.current_time,
        )
        self._install_mirror(case.case_reference, "form-return", key, row)
        return _evidence_out(row)

    @tool
    def retire_evidence_mirror(
        self,
        case_reference: str,
        evidence_kind: EvidenceKind,
        void_reason_code: VoidReason,
    ) -> dict:
        """Retire a current evidence mirror recorded against the wrong case or read wrongly.

        Args:
            case_reference: Case holding the mirror to retire.
            evidence_kind: domain-delegation, hosting-documentation, rendered-page, public-record
                or form-return.
            void_reason_code: WRONG_CASE, RECORDED_IN_ERROR, PEER_VOIDED, EVIDENCE_RETAKEN or
                CLIENT_DISPUTED.

        Returns:
            The retired mirror's reference, its new void state and reason, and the acceptance
            references affected; nothing is deleted, so earlier records stay readable.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        if evidence_kind not in EVIDENCE_KINDS:
            return _error(
                "INVALID_EVIDENCE_KIND",
                "evidence_kind must be one of {0}.".format(EVIDENCE_KINDS),
                "evidence_kind",
            )
        if void_reason_code not in (
            "WRONG_CASE",
            "RECORDED_IN_ERROR",
            "PEER_VOIDED",
            "EVIDENCE_RETAKEN",
            "CLIENT_DISPUTED",
        ):
            return _error(
                "INVALID_VOID_REASON",
                "void_reason_code must be WRONG_CASE, RECORDED_IN_ERROR, PEER_VOIDED, "
                "EVIDENCE_RETAKEN or CLIENT_DISPUTED.",
                "void_reason_code",
            )
        row = self._current(case.case_reference, evidence_kind)
        if row is None:
            return _error(
                "EVIDENCE_MISSING",
                "Case {0} holds no current {1} mirror to retire.".format(
                    case.case_reference, evidence_kind
                ),
                "evidence_kind",
            )
        reference = getattr(row, _REF_FIELD[evidence_kind])
        drafts = [r for r in self._standing_records(case.case_reference) if r.standing == "DRAFT"]
        if drafts:
            return _error(
                "DRAFT_IN_FLIGHT",
                "Acceptance {0} is a DRAFT; discard it before voiding a cited mirror.".format(
                    drafts[0].acceptance_reference
                ),
                "evidence_kind",
            )
        cited = []
        for rec in self._acceptances_for(case.case_reference):
            citation = rec.citations.as_kind_map().get(evidence_kind)
            if citation is not None and citation.reference == reference:
                if rec.standing == "ACCEPTED":
                    return _error(
                        "RECORD_HAS_STANDING_DECISION",
                        "Acceptance {0} is ACCEPTED and cites {1}; withdraw the record instead of "
                        "voiding its citation.".format(rec.acceptance_reference, reference),
                        "evidence_kind",
                    )
                cited.append(rec.acceptance_reference)
        row.state = "void"
        row.void_reason_code = void_reason_code
        row.recorded_at = self.config.current_time
        return {
            "case_reference": case.case_reference,
            "evidence_kind": evidence_kind,
            "retired_reference": reference,
            "state": "void",
            "void_reason_code": void_reason_code,
            "recorded_at": self.config.current_time,
            "affected_acceptances": cited,
        }

    @tool
    def record_client_decision(
        self,
        acceptance_reference: str,
        outcome: Literal["ACCEPTED", "REVISION_REQUESTED"],
        signer_name: str,
        signer_role: Literal["CLIENT_OWNER", "CLIENT_DELEGATE"],
        signer_email: str,
        signed_at: Instant,
        decision_evidence_reference: str,
        disputed_evidence_kinds: List[EvidenceKind],
        note: Optional[str] = None,
    ) -> dict:
        """Record the client's own acceptance or coded revision request against a sent record.

        Args:
            acceptance_reference: Sent reference the client is deciding on.
            outcome: ACCEPTED or REVISION_REQUESTED.
            signer_name: Client person who signed, e.g. Marisol Reyes or her named delegate; a
                studio operator name is refused.
            signer_role: CLIENT_OWNER or CLIENT_DELEGATE; studio roles are refused.
            signer_email: Email address of the client signer.
            signed_at: RFC 3339 UTC signing instant, not earlier than sent_at or any cited instant
                and not later than the desk's current instant.
            decision_evidence_reference: Reference to the client's own reply the decision was read
                from, e.g. a reply message id.
            disputed_evidence_kinds: For REVISION_REQUESTED, the evidence kinds the client
                disputes; must be empty for ACCEPTED.
            note: Optional short note transcribed from the client reply.

        Returns:
            The decided record with its standing, decision and accepted_late flag; a revision
            request marks the disputed kinds against the case without voiding peer records.
        """
        record = self.config.acceptances.get(acceptance_reference)
        if record is None:
            return _error(
                "ACCEPTANCE_NOT_FOUND",
                "No acceptance record {0} exists.".format(acceptance_reference),
                "acceptance_reference",
            )
        if record.standing != "SENT":
            return _error(
                "INVALID_STANDING",
                "{0} stands {1}; only a SENT record can receive the client's decision.".format(
                    acceptance_reference, record.standing
                ),
                "acceptance_reference",
            )
        if outcome not in ("ACCEPTED", "REVISION_REQUESTED"):
            return _error(
                "INVALID_OUTCOME",
                "outcome must be ACCEPTED or REVISION_REQUESTED.",
                "outcome",
            )
        for name, value in (
            ("signer_name", signer_name),
            ("signer_email", signer_email),
            ("decision_evidence_reference", decision_evidence_reference),
        ):
            if _blank(value):
                return _error("MISSING_FIELD", "{0} is required.".format(name), name)
        err = self._signer_refusal(record, signer_name, signer_role)
        if err is not None:
            return err
        err = self._signed_at_refusal(record, signed_at)
        if err is not None:
            return err
        if not isinstance(disputed_evidence_kinds, list):
            return _error(
                "DISPUTED_KIND_REQUIRED",
                "disputed_evidence_kinds must be a list of the five evidence kinds.",
                "disputed_evidence_kinds",
            )
        offending = [k for k in disputed_evidence_kinds if k not in EVIDENCE_KINDS]
        if offending:
            return _error(
                "INVALID_DISPUTED_KIND",
                "disputed_evidence_kinds contains unsupported entries {0}; accepted kinds are "
                "{1}.".format(offending, EVIDENCE_KINDS),
                "disputed_evidence_kinds",
            )
        if outcome == "REVISION_REQUESTED" and not disputed_evidence_kinds:
            return _error(
                "DISPUTED_KIND_REQUIRED",
                "REVISION_REQUESTED requires at least one disputed_evidence_kinds entry naming the "
                "evidence the client disputes.",
                "disputed_evidence_kinds",
            )
        if outcome == "ACCEPTED" and disputed_evidence_kinds:
            return _error(
                "DISPUTED_KIND_REQUIRED",
                "ACCEPTED requires disputed_evidence_kinds to be empty.",
                "disputed_evidence_kinds",
            )
        case, err = self._case_or_error(record.case_reference)
        if err is not None:
            return err
        record.decision = ClientDecision(
            outcome=outcome,
            signer_name=signer_name.strip(),
            signer_role=signer_role,
            signer_email=signer_email.strip(),
            signed_at=signed_at,
            decision_evidence_reference=decision_evidence_reference.strip(),
            disputed_evidence_kinds=list(dict.fromkeys(disputed_evidence_kinds)),
            note=note,
        )
        record.standing = outcome
        case.disputed_kinds_pending = (
            list(record.decision.disputed_evidence_kinds)
            if outcome == "REVISION_REQUESTED"
            else []
        )
        return {
            "acceptance_reference": record.acceptance_reference,
            "case_reference": record.case_reference,
            "version_number": record.version_number,
            "standing": record.standing,
            "sent_at": record.sent_at,
            "decision": _decision_out(record.decision),
            "accepted_late": _accepted_late(record, case.client_acceptance_due_at),
        }

    @tool
    def correct_client_decision(
        self,
        acceptance_reference: str,
        signer_name: Optional[str] = None,
        signer_role: Optional[Literal["CLIENT_OWNER", "CLIENT_DELEGATE"]] = None,
        signer_email: Optional[str] = None,
        signed_at: Optional[Instant] = None,
        decision_evidence_reference: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed signer identity or signing instant with before/after audit.

        Args:
            acceptance_reference: Decided acceptance reference to correct.
            signer_name: Corrected client signer name; omit to leave unchanged.
            signer_role: Corrected role, CLIENT_OWNER or CLIENT_DELEGATE; omit to leave unchanged.
            signer_email: Corrected client signer email; omit to leave unchanged.
            signed_at: Corrected RFC 3339 UTC signing instant; omit to leave unchanged.
            decision_evidence_reference: Corrected client reply reference; omit to leave unchanged.

        Returns:
            The corrected record with its standing unchanged and one corrections entry per changed
            field; the outcome and disputed kinds cannot be corrected.
        """
        record = self.config.acceptances.get(acceptance_reference)
        if record is None:
            return _error(
                "ACCEPTANCE_NOT_FOUND",
                "No acceptance record {0} exists.".format(acceptance_reference),
                "acceptance_reference",
            )
        if record.decision is None:
            return _error(
                "NO_DECISION_RECORDED",
                "{0} carries no decision to correct.".format(acceptance_reference),
                "acceptance_reference",
            )
        supplied = {
            "signer_name": signer_name,
            "signer_role": signer_role,
            "signer_email": signer_email,
            "signed_at": signed_at,
            "decision_evidence_reference": decision_evidence_reference,
        }
        supplied = {k: v for k, v in supplied.items() if v is not None}
        if not supplied:
            return _error(
                "MISSING_FIELD",
                "Supply at least one of signer_name, signer_role, signer_email, signed_at or "
                "decision_evidence_reference.",
                "signer_name",
            )
        decision = record.decision
        new_name = supplied.get("signer_name", decision.signer_name)
        new_role = supplied.get("signer_role", decision.signer_role)
        new_email = supplied.get("signer_email", decision.signer_email)
        new_signed = supplied.get("signed_at", decision.signed_at)
        new_ref = supplied.get("decision_evidence_reference", decision.decision_evidence_reference)
        for name, value in (
            ("signer_name", new_name),
            ("signer_email", new_email),
            ("decision_evidence_reference", new_ref),
        ):
            if _blank(value):
                return _error("MISSING_FIELD", "{0} must not be blank.".format(name), name)
        err = self._signer_refusal(record, new_name, new_role)
        if err is not None:
            return err
        err = self._signed_at_refusal(record, new_signed)
        if err is not None:
            return err
        case, err = self._case_or_error(record.case_reference)
        if err is not None:
            return err
        corrected_at = self.config.current_time
        before = {
            "signer_name": decision.signer_name,
            "signer_role": decision.signer_role,
            "signer_email": decision.signer_email,
            "signed_at": decision.signed_at,
            "decision_evidence_reference": decision.decision_evidence_reference,
        }
        after = {
            "signer_name": new_name,
            "signer_role": new_role,
            "signer_email": new_email,
            "signed_at": new_signed,
            "decision_evidence_reference": new_ref,
        }
        for field in (
            "signer_name",
            "signer_role",
            "signer_email",
            "signed_at",
            "decision_evidence_reference",
        ):
            if field in supplied and before[field] != after[field]:
                record.corrections.append(
                    Correction(
                        field=field,
                        before=str(before[field]),
                        after=str(after[field]),
                        corrected_at=corrected_at,
                    )
                )
        decision.signer_name = new_name.strip()
        decision.signer_role = new_role
        decision.signer_email = new_email.strip()
        decision.signed_at = new_signed
        decision.decision_evidence_reference = new_ref.strip()
        return {
            "acceptance_reference": record.acceptance_reference,
            "case_reference": record.case_reference,
            "standing": record.standing,
            "decision": _decision_out(record.decision),
            "accepted_late": _accepted_late(record, case.client_acceptance_due_at),
            "corrections": [c.model_dump() for c in record.corrections],
        }

    @tool
    def withdraw_acceptance_record(
        self,
        acceptance_reference: str,
        withdrawal_reason_code: WithdrawalReason,
    ) -> dict:
        """Retire a sent or decided acceptance record whose citation went stale or was mis-cased.

        Args:
            acceptance_reference: Sent or decided reference to withdraw.
            withdrawal_reason_code: WRONG_CASE, EVIDENCE_RETAKEN, EVIDENCE_RESTATED,
                DOCUMENTATION_REPINNED, CLIENT_DISPUTED, SIGNER_ERROR, SUPERSEDED_BY_REISSUE or
                RECORDED_IN_ERROR.

        Returns:
            The withdrawn record with its reason, instant and case standing; nothing is deleted, so
            the frozen citations and decision stay readable and a fresh version can follow.
        """
        record = self.config.acceptances.get(acceptance_reference)
        if record is None:
            return _error(
                "ACCEPTANCE_NOT_FOUND",
                "No acceptance record {0} exists.".format(acceptance_reference),
                "acceptance_reference",
            )
        if withdrawal_reason_code not in (
            "WRONG_CASE",
            "EVIDENCE_RETAKEN",
            "EVIDENCE_RESTATED",
            "DOCUMENTATION_REPINNED",
            "CLIENT_DISPUTED",
            "SIGNER_ERROR",
            "SUPERSEDED_BY_REISSUE",
            "RECORDED_IN_ERROR",
        ):
            return _error(
                "INVALID_WITHDRAWAL_REASON",
                "{0} is not a coded withdrawal reason this desk accepts.".format(
                    withdrawal_reason_code
                ),
                "withdrawal_reason_code",
            )
        case, err = self._case_or_error(record.case_reference)
        if err is not None:
            return err
        if record.standing in ("WITHDRAWN", "SUPERSEDED"):
            return {
                "acceptance_reference": record.acceptance_reference,
                "case_reference": record.case_reference,
                "version_number": record.version_number,
                "standing": record.standing,
                "withdrawal_reason_code": record.withdrawal_reason_code,
                "withdrawn_at": record.withdrawn_at,
                "decision": _decision_out(record.decision),
                "citations": _citations_out(record.citations),
                "case_standing": {
                    "case_reference": case.case_reference,
                    "standing": record.standing,
                    "accepted": False,
                },
                "note": "ALREADY_RETIRED",
            }
        if record.standing == "DRAFT":
            return _error(
                "INVALID_STANDING",
                "{0} is still DRAFT; discard it instead of withdrawing.".format(
                    acceptance_reference
                ),
                "acceptance_reference",
            )
        record.standing = "WITHDRAWN"
        record.withdrawal_reason_code = withdrawal_reason_code
        record.withdrawn_at = self.config.current_time
        if record.decision is not None and record.decision.outcome == "REVISION_REQUESTED":
            case.disputed_kinds_pending = []
        return {
            "acceptance_reference": record.acceptance_reference,
            "case_reference": record.case_reference,
            "version_number": record.version_number,
            "standing": record.standing,
            "withdrawal_reason_code": record.withdrawal_reason_code,
            "withdrawn_at": record.withdrawn_at,
            "decision": _decision_out(record.decision),
            "citations": _citations_out(record.citations),
            "case_standing": {
                "case_reference": case.case_reference,
                "standing": record.standing,
                "accepted": False,
            },
        }

    @tool
    def list_acceptance_records(
        self,
        case_reference: str,
        standing: Optional[Standing] = None,
        limit: int = 20,
    ) -> dict:
        """List a case's acceptance versions newest first with standings and supersession links.

        Args:
            case_reference: Case whose acceptance versions to list.
            standing: Optional filter: DRAFT, SENT, ACCEPTED, REVISION_REQUESTED, SUPERSEDED or
                WITHDRAWN.
            limit: Maximum records returned; defaults to 20.

        Returns:
            {"records": [...], "count": n} newest version first, each with standing, instants,
            decision outcome and signer, accepted_late, supersession and withdrawal fields.
        """
        case, err = self._case_or_error(case_reference)
        if err is not None:
            return err
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            return _error("INVALID_LIMIT", "limit must be a positive integer.", "limit")
        if standing is not None and standing not in (
            "DRAFT",
            "SENT",
            "ACCEPTED",
            "REVISION_REQUESTED",
            "SUPERSEDED",
            "WITHDRAWN",
        ):
            return _error(
                "INVALID_STANDING",
                "standing must be DRAFT, SENT, ACCEPTED, REVISION_REQUESTED, SUPERSEDED or "
                "WITHDRAWN.",
                "standing",
            )
        records = list(reversed(self._acceptances_for(case.case_reference)))
        if standing is not None:
            records = [r for r in records if r.standing == standing]
        out = []
        for rec in records[:limit]:
            decision = _decision_out(rec.decision)
            out.append(
                {
                    "acceptance_reference": rec.acceptance_reference,
                    "version_number": rec.version_number,
                    "standing": rec.standing,
                    "assembled_at": rec.assembled_at,
                    "sent_at": rec.sent_at,
                    "decision": (
                        {
                            "outcome": decision["outcome"],
                            "signer_name": decision["signer_name"],
                            "signer_role": decision["signer_role"],
                            "signed_at": decision["signed_at"],
                        }
                        if decision is not None
                        else None
                    ),
                    "accepted_late": _accepted_late(rec, case.client_acceptance_due_at),
                    "supersedes_acceptance_reference": rec.supersedes_acceptance_reference,
                    "superseded_by_acceptance_reference": rec.superseded_by_acceptance_reference,
                    "withdrawal_reason_code": rec.withdrawal_reason_code,
                }
            )
        return {"case_reference": case.case_reference, "records": out, "count": len(out)}

    @tool
    def get_acceptance_record(self, acceptance_reference: str) -> dict:
        """Read one numbered acceptance record with its citations, decision and audit trail.

        Args:
            acceptance_reference: Acceptance reference from list_acceptance_records.

        Returns:
            Every field of the record: frozen citations keyed by the five kinds with reference,
            instant and label, cited change and pin, recipient, instants, decision, accepted_late,
            supersession links, withdrawal reason and corrections.
        """
        record = self.config.acceptances.get(acceptance_reference)
        if record is None:
            return _error(
                "ACCEPTANCE_NOT_FOUND",
                "No acceptance record {0} exists.".format(acceptance_reference),
                "acceptance_reference",
            )
        case = self.config.cases.get(record.case_reference)
        return _acceptance_out(
            record, case.client_acceptance_due_at if case is not None else None
        )

    @tool
    def get_acceptance_standing_payload(self, acceptance_reference: str) -> dict:
        """Expose the exact payload CutoverDesk's record_acceptance_standing consumes.

        Args:
            acceptance_reference: Sent or decided acceptance reference to hand over.

        Returns:
            {"payload": {...}, "accepted_late": bool, "client_acceptance_due_at": str} where the
            payload carries the coordinator's contract keys and signer fields are null before a
            decision; a DRAFT is refused.
        """
        record = self.config.acceptances.get(acceptance_reference)
        if record is None:
            return _error(
                "ACCEPTANCE_NOT_FOUND",
                "No acceptance record {0} exists.".format(acceptance_reference),
                "acceptance_reference",
            )
        if record.sent_at is None:
            return _error(
                "DRAFT_NOT_SENT",
                "{0} is still DRAFT; send it before handing over a standing.".format(
                    acceptance_reference
                ),
                "acceptance_reference",
            )
        case, err = self._case_or_error(record.case_reference)
        if err is not None:
            return err
        decision = record.decision
        disputed = (
            list(decision.disputed_evidence_kinds)
            if decision is not None and decision.outcome == "REVISION_REQUESTED"
            else []
        )
        payload = {
            "case_reference": record.case_reference,
            "acceptance_reference": record.acceptance_reference,
            "standing": record.standing,
            "signer_name": decision.signer_name if decision is not None else None,
            "signer_role": decision.signer_role if decision is not None else None,
            "signed_at": decision.signed_at if decision is not None else None,
            "cited_change_id": record.cited_change_id,
            "cited_documentation_pin_id": record.cited_documentation_pin_id,
            "cited_evidence": _citations_out(record.citations),
            "disputed_evidence_kinds": disputed,
        }
        return {
            "payload": payload,
            "accepted_late": _accepted_late(record, case.client_acceptance_due_at),
            "client_acceptance_due_at": case.client_acceptance_due_at,
        }


TOOL_CLASS = AcceptanceDesk
