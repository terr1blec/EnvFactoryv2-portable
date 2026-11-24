"""Alder Art Insurance fine-art underwriting desk for the HarborlightExhibition programme."""

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


WIRE_REQUEST_FIELDS = (
    "coverage_request_id",
    "version",
    "predecessor_version",
    "replaces_id",
    "status",
    "loan_agreement_id",
    "loan_agreement_version",
    "exhibition_id",
    "insured_museum_id",
    "object_ids",
    "coverage_from",
    "coverage_through",
    "requested_limit_usd",
    "transit_included",
    "submitted_at",
)

WIRE_CERTIFICATE_FIELDS = (
    "certificate_id",
    "version",
    "predecessor_version",
    "replaces_id",
    "status",
    "coverage_request_id",
    "coverage_request_version",
    "policy_id",
    "insured_museum_id",
    "object_ids",
    "coverage_from",
    "coverage_through",
    "limit_usd",
    "deductible_usd",
    "transit_coverage",
    "issued_at",
)

DECISION_VALUES = ("APPROVED", "DECLINED", "ON_HOLD-INFO-REQUIRED")
NEGATIVE_DECISIONS = ("DECLINED", "ON_HOLD-INFO-REQUIRED")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _parse_date(value: str):
    if not isinstance(value, str):
        raise ValueError("calendar date must be a string")
    return datetime.strptime(value.strip(), "%Y-%m-%d").date()


def _parse_ts(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    stamp = datetime.fromisoformat(text)
    if stamp.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return stamp.astimezone(timezone.utc)


class MasterPolicy(BaseModel):
    policy_id: str = Field(default="POL-ART-2026-014", description="Master policy identifier.")
    insurer: str = Field(default="Alder Art Insurance", description="Issuing insurer.")
    named_insured_museum_id: str = Field(
        default="HM-US-001", description="Museum the master policy names as insured."
    )
    period_start: str = Field(
        default="2026-07-01", description="Inclusive America/New_York policy period start date."
    )
    period_end: str = Field(
        default="2027-03-31", description="Inclusive America/New_York policy period end date."
    )
    per_risk_capacity_usd: int = Field(
        default=50000000, ge=0, description="Per-risk capacity in integer USD."
    )
    standard_deductible_usd: int = Field(
        default=25000, ge=0, description="Standard per-claim deductible in integer USD."
    )
    coverage_basis: str = Field(
        default="ALL_RISK_AGREED_VALUE", description="Coverage basis reference text."
    )
    transit_grant: bool = Field(
        default=True, description="Whether wall-to-wall transit cover is granted."
    )
    transit_sub_limit_usd: int = Field(
        default=50000000, ge=0, description="Transit sub-limit in integer USD."
    )
    territory: str = Field(default="WORLDWIDE", description="Coverage territory reference text.")
    exclusions: List[str] = Field(
        default_factory=lambda: [
            "INHERENT_VICE",
            "GRADUAL_DETERIORATION",
            "NUCLEAR",
            "WAR",
            "GOVERNMENTAL_SEIZURE",
        ],
        description="Reference exclusion list; not adjudicated by these workflows.",
    )
    approved_site_ids: List[str] = Field(
        default_factory=lambda: ["HM-GALLERY-2"],
        description="Approved exhibition site identifiers.",
    )


class CatalogObject(BaseModel):
    object_id: str = Field(default="", description="Shared catalog object identifier.")
    title: str = Field(default="", description="Object title from the shared catalog.")
    appraised_value_usd: int = Field(
        default=0, ge=0, description="Agreed-value appraisal in integer USD."
    )
    condition_grade: Literal["STABLE", "FRAGILE", "UNSTABLE"] = Field(
        default="STABLE", description="Reference condition grade; not an underwriting test here."
    )


class ReferenceMuseum(BaseModel):
    museum_id: str = Field(default="", description="Museum identifier.")
    name: str = Field(default="", description="Museum name.")
    role: Literal["INSURED", "LENDER"] = Field(
        default="INSURED", description="Role of the museum in the exhibition loan."
    )


class ReferenceSite(BaseModel):
    site_id: str = Field(default="", description="Site identifier.")
    museum_id: str = Field(default="", description="Owning museum identifier.")
    name: str = Field(default="", description="Site name.")
    role: Literal["EXHIBITION_VENUE", "TRANSIT_ORIGIN"] = Field(
        default="EXHIBITION_VENUE", description="Role of the site in the exhibition loan."
    )


class CoverageRequest(BaseModel):
    coverage_request_id: str = Field(
        default="", description="Producer business identifier of the coverage request document."
    )
    version: int = Field(
        default=1, ge=1, description="Document version; corrections and status changes increment by 1."
    )
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately prior version of the same ID; null only at version 1."
    )
    replaces_id: Optional[str] = Field(
        default=None, description="Terminal prior coverage_request_id when this is a replacement."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="Wire status; only SUBMITTED can be bound."
    )
    loan_agreement_id: str = Field(
        default="", description="Loan-agreement identifier declared by Harborlight Museum."
    )
    loan_agreement_version: int = Field(
        default=1, ge=1, description="Declared version of that loan agreement."
    )
    exhibition_id: str = Field(default="", description="Exhibition identifier.")
    insured_museum_id: str = Field(default="", description="Museum to be insured.")
    object_ids: List[str] = Field(
        default_factory=list, description="Object identifiers requested for cover."
    )
    coverage_from: str = Field(
        default="2026-09-08", description="Inclusive America/New_York coverage start date."
    )
    coverage_through: str = Field(
        default="2027-01-10", description="Inclusive America/New_York coverage end date."
    )
    requested_limit_usd: int = Field(
        default=0, ge=0, description="Requested coverage limit in integer USD."
    )
    transit_included: bool = Field(
        default=False, description="Whether transit coverage was requested."
    )
    submitted_at: str = Field(
        default="2026-08-03T13:00:00Z", description="Producer ISO 8601 UTC submission timestamp."
    )
    received_at: str = Field(
        default="2026-08-03T13:00:00+00:00",
        description="Local ISO 8601 UTC import timestamp; outside the wire.",
    )
    is_current: bool = Field(
        default=True, description="Local marker; true only for the highest version of this ID."
    )
    superseded_by_version: Optional[int] = Field(
        default=None, description="Local pointer to the higher version that superseded this row."
    )


class LoanAgreementReference(BaseModel):
    loan_agreement_id: str = Field(default="", description="Declared loan-agreement identifier.")
    highest_declared_version: int = Field(
        default=1, ge=1, description="Highest loan-agreement version ever declared to Alder."
    )


class CoverageCertificate(BaseModel):
    certificate_id: str = Field(default="", description="Alder certificate business identifier.")
    version: int = Field(default=1, ge=1, description="Certificate version; amendments and cancellations increment by 1.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately prior version of the same ID; null only at version 1."
    )
    replaces_id: Optional[str] = Field(
        default=None, description="Terminal prior certificate_id when this certificate replaces one."
    )
    status: Literal["BOUND", "CANCELLED"] = Field(
        default="BOUND", description="Wire status of the certificate."
    )
    coverage_request_id: str = Field(
        default="", description="Coverage request bound by this certificate."
    )
    coverage_request_version: int = Field(
        default=1, ge=1, description="Exact received coverage-request version bound."
    )
    policy_id: str = Field(default="POL-ART-2026-014", description="Master policy identifier.")
    insured_museum_id: str = Field(default="", description="Insured museum copied from the request.")
    object_ids: List[str] = Field(
        default_factory=list, description="Covered object identifiers copied from the request."
    )
    coverage_from: str = Field(default="", description="Inclusive America/New_York coverage start date.")
    coverage_through: str = Field(default="", description="Inclusive America/New_York coverage end date.")
    limit_usd: int = Field(default=0, ge=0, description="Bound limit in integer USD.")
    deductible_usd: int = Field(default=0, ge=0, description="Deductible in integer USD from the policy schedule.")
    transit_coverage: bool = Field(
        default=False, description="Whether transit cover attaches to this certificate."
    )
    issued_at: str = Field(default="", description="ISO 8601 UTC issue timestamp taken from current_time.")


class DecisionCheck(BaseModel):
    check: str = Field(default="", description="Name of the underwriting check.")
    passed: bool = Field(default=False, description="Whether the check passed.")
    detail: Optional[str] = Field(default=None, description="Human-readable check detail.")


class UnderwritingDecision(BaseModel):
    decision_id: str = Field(default="", description="Local decision identifier.")
    coverage_request_id: str = Field(default="", description="Coverage request the decision applies to.")
    coverage_request_version: int = Field(
        default=1, ge=1, description="Exact coverage-request version decided."
    )
    decision: Literal["APPROVED", "DECLINED", "ON_HOLD-INFO-REQUIRED"] = Field(
        default="ON_HOLD-INFO-REQUIRED", description="Local underwriting decision."
    )
    rationale: str = Field(default="", description="Underwriter rationale for the decision.")
    checks: List[DecisionCheck] = Field(
        default_factory=list, description="Snapshot of the underwriting checks at decision time."
    )
    decided_at: str = Field(default="", description="ISO 8601 UTC decision timestamp from current_time.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-08-03T13:00:00+00:00",
        description="ISO 8601 timestamp of the desk's current instant; advanced by the runtime.",
    )
    policy: MasterPolicy = Field(
        default_factory=MasterPolicy, description="Alder master policy POL-ART-2026-014."
    )
    museums: Dict[str, ReferenceMuseum] = Field(
        default_factory=lambda: {
            "HM-US-001": ReferenceMuseum(
                museum_id="HM-US-001", name="Harborlight Museum", role="INSURED"
            ),
            "KM-GB-014": ReferenceMuseum(
                museum_id="KM-GB-014", name="Kingsport Museum", role="LENDER"
            ),
        },
        description="Museum reference rows keyed by museum_id.",
    )
    sites: Dict[str, ReferenceSite] = Field(
        default_factory=lambda: {
            "HM-GALLERY-2": ReferenceSite(
                site_id="HM-GALLERY-2",
                museum_id="HM-US-001",
                name="Harborlight Gallery 2",
                role="EXHIBITION_VENUE",
            ),
            "KM-LOADING-1": ReferenceSite(
                site_id="KM-LOADING-1",
                museum_id="KM-GB-014",
                name="Kingsport loading dock",
                role="TRANSIT_ORIGIN",
            ),
        },
        description="Site reference rows keyed by site_id.",
    )
    catalog_objects: Dict[str, CatalogObject] = Field(
        default_factory=lambda: {
            "OBJ-K-114": CatalogObject(
                object_id="OBJ-K-114",
                title="Bronze sextant 1841",
                appraised_value_usd=4500000,
                condition_grade="STABLE",
            ),
            "OBJ-K-118": CatalogObject(
                object_id="OBJ-K-118",
                title="Whaling logbook 1837",
                appraised_value_usd=3200000,
                condition_grade="FRAGILE",
            ),
            "OBJ-K-121": CatalogObject(
                object_id="OBJ-K-121",
                title="Harbor chart 1852",
                appraised_value_usd=2800000,
                condition_grade="STABLE",
            ),
        },
        description="Read-only object catalog keyed by object_id.",
    )
    coverage_requests: Dict[str, CoverageRequest] = Field(
        default_factory=dict,
        description="Received coverage-request versions keyed by '<coverage_request_id>#<version>'.",
    )
    certificates: Dict[str, CoverageCertificate] = Field(
        default_factory=dict,
        description="Issued certificate versions keyed by '<certificate_id>#<version>'.",
    )
    decisions: Dict[str, UnderwritingDecision] = Field(
        default_factory=dict, description="Local underwriting decisions keyed by decision_id."
    )
    loan_agreements: Dict[str, LoanAgreementReference] = Field(
        default_factory=dict,
        description="Highest loan-agreement version declared to Alder, keyed by loan_agreement_id.",
    )
    decision_seq: int = Field(
        default=0, ge=0, description="Allocator counter for local decision identifiers."
    )


DATABASE_SCHEMA = [
    MasterPolicy,
    CatalogObject,
    ReferenceMuseum,
    ReferenceSite,
    CoverageRequest,
    LoanAgreementReference,
    CoverageCertificate,
    DecisionCheck,
    UnderwritingDecision,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/coverage_requests", "/loan_agreements", "/certificates", "/decisions"],
    "advance": [],
    "protected": ["/policy", "/museums", "/sites", "/catalog_objects"],
    "collections": {"/decisions": {"key": "decision_id", "counter": "/decision_seq"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Alder-local links and derived copies for authored state."""
    requests = after.get("coverage_requests", {}) or {}
    certificates = after.get("certificates", {}) or {}
    decisions = after.get("decisions", {}) or {}
    registers = after.get("loan_agreements", {}) or {}
    policy = after.get("policy", {}) or {}

    for key, row in requests.items():
        request_id = row.get("coverage_request_id")
        version = row.get("version")
        if key != f"{request_id}#{version}":
            raise ValueError(
                f"coverage request row {key} must be keyed '<coverage_request_id>#<version>'; "
                f"got {request_id} v{version}"
            )
        predecessor = row.get("predecessor_version")
        if version == 1 and predecessor is not None:
            raise ValueError(
                f"coverage request {request_id} v1 must have predecessor_version null; got {predecessor}"
            )
        if version != 1 and predecessor != version - 1:
            raise ValueError(
                f"coverage request {request_id} v{version} must have predecessor_version "
                f"{version - 1}; got {predecessor}"
            )
        siblings = [r for r in requests.values() if r.get("coverage_request_id") == request_id]
        top = max(r.get("version") for r in siblings)
        if bool(row.get("is_current")) != (version == top):
            raise ValueError(
                f"coverage request {request_id} v{version} has is_current={row.get('is_current')}; "
                f"only the highest version v{top} may be current"
            )
        superseded = row.get("superseded_by_version")
        if superseded is not None:
            if superseded <= version or f"{request_id}#{superseded}" not in requests:
                raise ValueError(
                    f"coverage request {request_id} v{version} has superseded_by_version "
                    f"{superseded}; it must name an imported higher version of the same ID"
                )

    declared: Dict[str, int] = {}
    for row in requests.values():
        loan_id = row.get("loan_agreement_id")
        declared[loan_id] = max(declared.get(loan_id, 0), row.get("loan_agreement_version") or 0)
    for loan_id, register in registers.items():
        if loan_id != register.get("loan_agreement_id"):
            raise ValueError(
                f"loan agreement register {loan_id} must be keyed by its loan_agreement_id; "
                f"got {register.get('loan_agreement_id')}"
            )
        expected = declared.get(loan_id, 0)
        if register.get("highest_declared_version") != expected:
            raise ValueError(
                f"loan agreement {loan_id} register says highest_declared_version "
                f"{register.get('highest_declared_version')}; the highest version declared by "
                f"received coverage requests is {expected}"
            )
    for loan_id in declared:
        if loan_id not in registers:
            raise ValueError(
                f"loan agreement {loan_id} is declared by a coverage request but has no register row; "
                f"add highest_declared_version {declared[loan_id]}"
            )

    decided_pairs = set()
    for key, row in decisions.items():
        if key != row.get("decision_id"):
            raise ValueError(f"decision row {key} must be keyed by its decision_id")
        pair = (row.get("coverage_request_id"), row.get("coverage_request_version"))
        if f"{pair[0]}#{pair[1]}" not in requests:
            raise ValueError(
                f"decision {key} names coverage request {pair[0]} v{pair[1]}, which is not imported; "
                f"import that version or retarget the decision"
            )
        if pair in decided_pairs:
            raise ValueError(
                f"decision {key} duplicates a decision already recorded for {pair[0]} v{pair[1]}"
            )
        decided_pairs.add(pair)

    for key, row in certificates.items():
        certificate_id = row.get("certificate_id")
        version = row.get("version")
        if key != f"{certificate_id}#{version}":
            raise ValueError(
                f"certificate row {key} must be keyed '<certificate_id>#<version>'; "
                f"got {certificate_id} v{version}"
            )
        predecessor = row.get("predecessor_version")
        if version == 1 and predecessor is not None:
            raise ValueError(
                f"certificate {certificate_id} v1 must have predecessor_version null; got {predecessor}"
            )
        if version != 1 and predecessor != version - 1:
            raise ValueError(
                f"certificate {certificate_id} v{version} must have predecessor_version "
                f"{version - 1}; got {predecessor}"
            )
        bound_request = f"{row.get('coverage_request_id')}#{row.get('coverage_request_version')}"
        if bound_request not in requests:
            raise ValueError(
                f"certificate {certificate_id} v{version} binds coverage request "
                f"{bound_request}, which is not imported"
            )
        if row.get("policy_id") != policy.get("policy_id"):
            raise ValueError(
                f"certificate {certificate_id} v{version} cites policy {row.get('policy_id')}; "
                f"the master policy is {policy.get('policy_id')}"
            )
        if row.get("deductible_usd") != policy.get("standard_deductible_usd"):
            raise ValueError(
                f"certificate {certificate_id} v{version} deductible {row.get('deductible_usd')} "
                f"must equal the policy schedule {policy.get('standard_deductible_usd')}"
            )
        if row.get("insured_museum_id") != policy.get("named_insured_museum_id"):
            raise ValueError(
                f"certificate {certificate_id} v{version} insures "
                f"{row.get('insured_museum_id')}; the master policy names "
                f"{policy.get('named_insured_museum_id')}"
            )
        replaces = row.get("replaces_id")
        if replaces is not None:
            if replaces == certificate_id:
                raise ValueError(f"certificate {certificate_id} cannot replace itself")
            targets = [r for r in certificates.values() if r.get("certificate_id") == replaces]
            if not targets:
                raise ValueError(
                    f"certificate {certificate_id} v{version} replaces {replaces}, which is not stored"
                )
            terminal = max(targets, key=lambda r: r.get("version"))
            if terminal.get("status") != "CANCELLED":
                raise ValueError(
                    f"certificate {certificate_id} v{version} replaces {replaces}, whose current "
                    f"version is {terminal.get('status')}; only a CANCELLED certificate can be replaced"
                )

    if mode == "advance":
        for collection in ("coverage_requests", "certificates", "decisions"):
            for key in after.get(collection, {}) or {}:
                if key not in (before.get(collection, {}) or {}):
                    raise ValueError(
                        f"{collection} record {key} cannot be created in advance mode; "
                        f"records arrive through the desk's receiving tools"
                    )

    for collection in ("coverage_requests", "certificates", "decisions"):
        previous = before.get(collection, {}) or {}
        current = after.get(collection, {}) or {}
        for key, row in previous.items():
            if key not in current:
                raise ValueError(
                    f"{collection} record {key} was removed; received wires and issued documents are "
                    f"retained for the whole season"
                )
            if collection == "coverage_requests":
                for field in WIRE_REQUEST_FIELDS + ("received_at",):
                    if current[key].get(field) != row.get(field):
                        raise ValueError(
                            f"coverage request {key} field {field} changed from {row.get(field)} to "
                            f"{current[key].get(field)}; received wires are immutable"
                        )
            elif current[key] != row:
                raise ValueError(
                    f"{collection} record {key} was modified; committed history is immutable"
                )


class AlderArtInsurance:
    """Fine-art underwriting desk for Alder Art Insurance."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _request_wire(self, row: CoverageRequest) -> dict:
        wire = {}
        for field in WIRE_REQUEST_FIELDS:
            value = getattr(row, field)
            wire[field] = list(value) if isinstance(value, list) else value
        return wire

    def _certificate_wire(self, row: CoverageCertificate) -> dict:
        wire = {}
        for field in WIRE_CERTIFICATE_FIELDS:
            value = getattr(row, field)
            wire[field] = list(value) if isinstance(value, list) else value
        return wire

    def _request_rows(self, coverage_request_id: str) -> List[CoverageRequest]:
        rows = [
            row
            for row in self.config.coverage_requests.values()
            if row.coverage_request_id == coverage_request_id
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_request(self, coverage_request_id: str) -> Optional[CoverageRequest]:
        rows = self._request_rows(coverage_request_id)
        return rows[-1] if rows else None

    def _current_certificate(self, certificate_id: str) -> Optional[CoverageCertificate]:
        rows = [
            row for row in self.config.certificates.values() if row.certificate_id == certificate_id
        ]
        if not rows:
            return None
        rows.sort(key=lambda row: row.version)
        return rows[-1]

    def _current_certificate_ids(self) -> List[str]:
        return sorted({row.certificate_id for row in self.config.certificates.values()})

    def _current_bound_ids(self) -> List[str]:
        bound = []
        for certificate_id in self._current_certificate_ids():
            current = self._current_certificate(certificate_id)
            if current is not None and current.status == "BOUND":
                bound.append(certificate_id)
        return bound

    def _current_cancelled_ids(self) -> List[str]:
        cancelled = []
        for certificate_id in self._current_certificate_ids():
            current = self._current_certificate(certificate_id)
            if current is not None and current.status == "CANCELLED":
                cancelled.append(certificate_id)
        return cancelled

    def _is_replaced(self, certificate_id: str) -> bool:
        return any(
            row.replaces_id == certificate_id for row in self.config.certificates.values()
        )

    def _transit_coverage(self, request: CoverageRequest) -> bool:
        policy = self.config.policy
        return bool(
            request.transit_included
            and policy.transit_grant
            and policy.transit_sub_limit_usd >= request.requested_limit_usd
        )

    def _evaluate(self, request: CoverageRequest):
        policy = self.config.policy
        register = self.config.loan_agreements.get(request.loan_agreement_id)
        register_version = (
            register.highest_declared_version
            if register is not None
            else request.loan_agreement_version
        )
        checks: List[dict] = []

        checks.append(
            {
                "check": "status_submitted",
                "passed": request.status == "SUBMITTED",
                "detail": f"status={request.status}",
            }
        )
        checks.append(
            {
                "check": "loan_agreement_current",
                "passed": request.loan_agreement_version >= register_version,
                "detail": f"request={request.loan_agreement_version}, register={register_version}",
            }
        )
        checks.append(
            {
                "check": "insured_museum_matches_policy",
                "passed": request.insured_museum_id == policy.named_insured_museum_id,
                "detail": request.insured_museum_id,
            }
        )

        try:
            start = _parse_date(request.coverage_from)
            end = _parse_date(request.coverage_through)
            policy_start = _parse_date(policy.period_start)
            policy_end = _parse_date(policy.period_end)
            window_ok = policy_start <= start <= end <= policy_end
            window_detail = (
                f"{request.coverage_from}..{request.coverage_through} inside "
                f"{policy.period_start}..{policy.period_end}"
            )
        except (TypeError, ValueError):
            window_ok = False
            window_detail = "coverage dates or policy period are not valid calendar dates"
        checks.append(
            {"check": "coverage_window_in_policy", "passed": window_ok, "detail": window_detail}
        )

        checks.append(
            {
                "check": "limit_within_capacity",
                "passed": request.requested_limit_usd <= policy.per_risk_capacity_usd,
                "detail": f"{request.requested_limit_usd} <= {policy.per_risk_capacity_usd}",
            }
        )

        unknown = [oid for oid in request.object_ids if oid not in self.config.catalog_objects]
        if unknown:
            checks.append(
                {
                    "check": "agreed_value_adequate",
                    "passed": False,
                    "detail": f"unknown_object_ids={','.join(unknown)}",
                }
            )
        else:
            total = sum(
                self.config.catalog_objects[oid].appraised_value_usd for oid in request.object_ids
            )
            checks.append(
                {
                    "check": "agreed_value_adequate",
                    "passed": total <= request.requested_limit_usd,
                    "detail": f"appraised_value_sum_usd={total} <= {request.requested_limit_usd}",
                }
            )

        if not request.transit_included:
            checks.append(
                {
                    "check": "transit_grant",
                    "passed": True,
                    "detail": "transit not requested",
                }
            )
        elif not policy.transit_grant:
            checks.append(
                {
                    "check": "transit_grant",
                    "passed": False,
                    "detail": "policy transit grant unavailable",
                }
            )
        else:
            checks.append(
                {
                    "check": "transit_grant",
                    "passed": policy.transit_sub_limit_usd >= request.requested_limit_usd,
                    "detail": f"transit sub-limit {policy.transit_sub_limit_usd} >= "
                    f"{request.requested_limit_usd}",
                }
            )

        eligible = all(check["passed"] for check in checks)
        proposed = {
            "policy_id": policy.policy_id,
            "limit_usd": request.requested_limit_usd,
            "deductible_usd": policy.standard_deductible_usd,
            "transit_coverage": self._transit_coverage(request),
        }
        return checks, eligible, proposed, register_version

    def _negative_decision(self, coverage_request_id: str, version: int):
        matches = [
            row
            for row in self.config.decisions.values()
            if row.coverage_request_id == coverage_request_id
            and row.coverage_request_version == version
            and row.decision in NEGATIVE_DECISIONS
        ]
        matches.sort(key=lambda row: row.decision_id)
        return matches[0] if matches else None

    def _bindability_error(self, request: CoverageRequest) -> Optional[dict]:
        if request.status != "SUBMITTED":
            return _err(
                "REQUEST_NOT_SUBMITTED",
                f"Current coverage request {request.coverage_request_id} v{request.version} is "
                f"{request.status}; only a SUBMITTED request can be bound.",
                "coverage_request_id",
            )
        blocking = self._negative_decision(request.coverage_request_id, request.version)
        if blocking is not None:
            return _err(
                "DECISION_BLOCKS_BIND",
                f"The current request {request.coverage_request_id} v{request.version} carries a "
                f"{blocking.decision} decision ({blocking.decision_id}); import and decide a later "
                f"request version before binding.",
                "coverage_request_id",
            )
        checks, eligible, _proposed, _register = self._evaluate(request)
        if not eligible:
            failed = ", ".join(check["check"] for check in checks if not check["passed"])
            return _err(
                "CHECKS_FAILED",
                f"Underwriting checks fail for {request.coverage_request_id} v{request.version}: "
                f"{failed}. Run preview_underwriting for the details.",
                "coverage_request_id",
            )
        try:
            issued = _parse_ts(self.config.current_time)
            submitted = _parse_ts(request.submitted_at)
        except (TypeError, ValueError):
            return _err(
                "INVALID_STATE_TIME",
                "current_time or the request submitted_at is not a valid ISO 8601 UTC timestamp.",
                "submitted_at",
            )
        if issued < submitted:
            return _err(
                "ISSUED_AT_PRECEDES_SUBMITTED",
                f"A certificate issued at {self.config.current_time} would precede the request "
                f"submitted_at {request.submitted_at}.",
                "submitted_at",
            )
        return None

    def _next_certificate_id(self) -> str:
        taken = {row.certificate_id for row in self.config.certificates.values()}
        sequence = 0
        while True:
            sequence += 1
            candidate = f"CERT-2026-{sequence:04d}"
            if candidate not in taken:
                return candidate

    def _store_certificate(self, record: dict) -> Optional[dict]:
        state = self.config.model_dump()
        key = f"{record['certificate_id']}#{record['version']}"
        state["certificates"][key] = record
        try:
            self.config = MainModel(**state)
        except Exception as exc:  # noqa: BLE001 - surfaced as a controlled refusal
            return _err("INVALID_STATE", f"The certificate could not be stored: {exc}.")
        return None

    # -------------------------------------------------------------------- tools

    @tool
    def import_coverage_request(
        self,
        coverage_request_id: str,
        version: int,
        predecessor_version: Optional[int],
        replaces_id: Optional[str],
        status: str,
        loan_agreement_id: str,
        loan_agreement_version: int,
        exhibition_id: str,
        insured_museum_id: str,
        object_ids: List[str],
        coverage_from: str,
        coverage_through: str,
        requested_limit_usd: int,
        transit_included: bool,
        submitted_at: str,
    ) -> dict:
        """Import one Harborlight Museum coverage-request wire verbatim and keep version currentness.

        Stores every received version unchanged; the highest version for a coverage_request_id becomes
        current regardless of submitted_at, and a lower version arriving later is retained but not
        current. Also refreshes the local register of the highest loan-agreement version ever declared.

        Args:
            coverage_request_id: Producer business ID of the request document.
            version: Document version, starting at 1 and incrementing by 1 for corrections.
            predecessor_version: Null at version 1, otherwise the immediately prior version of the
                same coverage_request_id.
            replaces_id: Null unless this record replaces a withdrawn request; otherwise that
                terminal coverage_request_id.
            status: SUBMITTED or WITHDRAWN.
            loan_agreement_id: Loan-agreement ID declared by Harborlight; Alder never receives the
                loan agreement itself.
            loan_agreement_version: Version of that declared loan agreement.
            exhibition_id: Exhibition identifier, EXH-2026-03 in the shared season.
            insured_museum_id: Museum to be insured; must match the master policy named insured.
            object_ids: Array of object IDs to be covered; each must exist in the object reference.
            coverage_from: America/New_York calendar date (YYYY-MM-DD), inclusive.
            coverage_through: America/New_York calendar date (YYYY-MM-DD), inclusive.
            requested_limit_usd: Requested coverage limit in integer USD.
            transit_included: Whether wall-to-wall transit cover was requested.
            submitted_at: ISO 8601 UTC producer submission timestamp.

        Returns:
            The stored wire object with exactly the shared coverage-request keys, or an error envelope
            with code DUPLICATE_IMPORT, VERSION_CONFLICT, REPLACES_TARGET_NOT_TERMINAL,
            REPLACES_TARGET_ALREADY_REPLACED or INVALID_ARGUMENT; refusals write nothing.
        """
        for name, value in (
            ("coverage_request_id", coverage_request_id),
            ("loan_agreement_id", loan_agreement_id),
            ("exhibition_id", exhibition_id),
            ("insured_museum_id", insured_museum_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_ARGUMENT", f"{name} must be a non-empty string.", name)

        if not _is_int(version) or version < 1:
            return _err(
                "INVALID_ARGUMENT", "version must be an integer of at least 1.", "version"
            )
        if predecessor_version is not None:
            if not _is_int(predecessor_version) or predecessor_version < 1:
                return _err(
                    "INVALID_ARGUMENT",
                    "predecessor_version must be null or an integer of at least 1.",
                    "predecessor_version",
                )
            if version == 1:
                return _err(
                    "INVALID_ARGUMENT",
                    "predecessor_version must be null at version 1.",
                    "predecessor_version",
                )
            if predecessor_version != version - 1:
                return _err(
                    "INVALID_ARGUMENT",
                    f"predecessor_version must be {version - 1} for version {version} of "
                    f"{coverage_request_id}.",
                    "predecessor_version",
                )
        elif version > 1:
            return _err(
                "INVALID_ARGUMENT",
                f"predecessor_version must be {version - 1} for version {version} of "
                f"{coverage_request_id}.",
                "predecessor_version",
            )

        if replaces_id is not None:
            if not isinstance(replaces_id, str) or not replaces_id.strip():
                return _err(
                    "INVALID_ARGUMENT",
                    "replaces_id must be null or a non-empty business ID.",
                    "replaces_id",
                )
            if replaces_id == coverage_request_id:
                return _err(
                    "INVALID_ARGUMENT",
                    "replaces_id must name a different coverage_request_id; a correction keeps its ID.",
                    "replaces_id",
                )

        if status not in ("SUBMITTED", "WITHDRAWN"):
            return _err(
                "INVALID_ARGUMENT", "status must be SUBMITTED or WITHDRAWN.", "status"
            )
        if not _is_int(loan_agreement_version) or loan_agreement_version < 1:
            return _err(
                "INVALID_ARGUMENT",
                "loan_agreement_version must be an integer of at least 1.",
                "loan_agreement_version",
            )

        if not isinstance(object_ids, list) or not object_ids:
            return _err(
                "INVALID_ARGUMENT", "object_ids must be a non-empty array of object IDs.", "object_ids"
            )
        clean_objects: List[str] = []
        for item in object_ids:
            if not isinstance(item, str) or not item.strip():
                return _err(
                    "INVALID_ARGUMENT",
                    "every object_ids entry must be a non-empty string.",
                    "object_ids",
                )
            if item in clean_objects:
                return _err(
                    "INVALID_ARGUMENT",
                    f"object_ids lists {item} more than once.",
                    "object_ids",
                )
            clean_objects.append(item)

        try:
            _parse_date(coverage_from)
        except (TypeError, ValueError):
            return _err(
                "INVALID_ARGUMENT",
                "coverage_from must be an America/New_York calendar date in YYYY-MM-DD form.",
                "coverage_from",
            )
        try:
            _parse_date(coverage_through)
        except (TypeError, ValueError):
            return _err(
                "INVALID_ARGUMENT",
                "coverage_through must be an America/New_York calendar date in YYYY-MM-DD form.",
                "coverage_through",
            )

        if not _is_int(requested_limit_usd) or requested_limit_usd < 0:
            return _err(
                "INVALID_ARGUMENT",
                "requested_limit_usd must be an integer of at least 0 USD.",
                "requested_limit_usd",
            )
        if not isinstance(transit_included, bool):
            return _err(
                "INVALID_ARGUMENT", "transit_included must be a boolean.", "transit_included"
            )
        try:
            _parse_ts(submitted_at)
        except (TypeError, ValueError):
            return _err(
                "INVALID_ARGUMENT",
                "submitted_at must be an ISO 8601 UTC timestamp.",
                "submitted_at",
            )

        if replaces_id is not None:
            target_rows = self._request_rows(replaces_id)
            if target_rows:
                target_current = target_rows[-1]
                if target_current.status != "WITHDRAWN":
                    return _err(
                        "REPLACES_TARGET_NOT_TERMINAL",
                        f"coverage request {replaces_id} v{target_current.version} is "
                        f"{target_current.status}; only the WITHDRAWN current version of a request "
                        f"can be replaced.",
                        "replaces_id",
                    )
            for row in self.config.coverage_requests.values():
                if row.replaces_id == replaces_id:
                    return _err(
                        "REPLACES_TARGET_ALREADY_REPLACED",
                        f"coverage request {replaces_id} is already replaced by "
                        f"{row.coverage_request_id} v{row.version}.",
                        "replaces_id",
                    )

        incoming = {
            "coverage_request_id": coverage_request_id,
            "version": version,
            "predecessor_version": predecessor_version,
            "replaces_id": replaces_id,
            "status": status,
            "loan_agreement_id": loan_agreement_id,
            "loan_agreement_version": loan_agreement_version,
            "exhibition_id": exhibition_id,
            "insured_museum_id": insured_museum_id,
            "object_ids": list(clean_objects),
            "coverage_from": coverage_from,
            "coverage_through": coverage_through,
            "requested_limit_usd": requested_limit_usd,
            "transit_included": transit_included,
            "submitted_at": submitted_at,
        }

        key = f"{coverage_request_id}#{version}"
        existing = self.config.coverage_requests.get(key)
        if existing is not None:
            if self._request_wire(existing) == incoming:
                return _err(
                    "DUPLICATE_IMPORT",
                    f"Coverage request {coverage_request_id} v{version} has already been imported.",
                    "version",
                )
            return _err(
                "VERSION_CONFLICT",
                f"Coverage request {coverage_request_id} v{version} is already stored with different "
                f"values; a correction must arrive as a higher version under the same ID.",
                "version",
            )

        try:
            row = CoverageRequest(
                **incoming,
                received_at=self.config.current_time,
                is_current=False,
                superseded_by_version=None,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as a controlled refusal
            return _err("INVALID_ARGUMENT", f"The coverage request was rejected: {exc}.")

        state = self.config.model_dump()
        state["coverage_requests"][key] = row.model_dump()

        siblings = [
            item
            for item in state["coverage_requests"].values()
            if item["coverage_request_id"] == coverage_request_id
        ]
        versions = sorted(item["version"] for item in siblings)
        top = versions[-1]
        for item in siblings:
            item["is_current"] = item["version"] == top
            higher = [value for value in versions if value > item["version"]]
            item["superseded_by_version"] = higher[0] if higher else None

        register = state["loan_agreements"].get(loan_agreement_id)
        if register is None:
            state["loan_agreements"][loan_agreement_id] = {
                "loan_agreement_id": loan_agreement_id,
                "highest_declared_version": loan_agreement_version,
            }
        else:
            register["highest_declared_version"] = max(
                register["highest_declared_version"], loan_agreement_version
            )

        try:
            self.config = MainModel(**state)
        except Exception as exc:  # noqa: BLE001 - surfaced as a controlled refusal
            return _err("INVALID_ARGUMENT", f"The coverage request was rejected: {exc}.")

        return self._request_wire(self.config.coverage_requests[key])

    @tool
    def list_coverage_requests(
        self,
        coverage_request_id: Optional[str] = None,
        loan_agreement_id: Optional[str] = None,
        status: Optional[str] = None,
        object_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List received coverage-request versions with every stored wire value and local currentness.

        Args:
            coverage_request_id: Filter to one request business ID, including all its versions.
            loan_agreement_id: Filter to requests declaring this loan-agreement ID.
            status: Filter by SUBMITTED or WITHDRAWN; an unknown value simply matches nothing.
            object_id: Filter to requests whose object_ids array contains this object ID.
            current_only: When true, return only the highest version of each coverage_request_id.

        Returns:
            An object with coverage_requests (each row carrying the shared wire keys plus received_at,
            is_current and superseded_by_version, ordered by coverage_request_id then version) and
            total, the number of rows returned.
        """
        for name, value in (
            ("coverage_request_id", coverage_request_id),
            ("loan_agreement_id", loan_agreement_id),
            ("status", status),
            ("object_id", object_id),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string when supplied.", name)
        if not isinstance(current_only, bool):
            return _err("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")

        rows = sorted(
            self.config.coverage_requests.values(),
            key=lambda row: (row.coverage_request_id, row.version),
        )
        selected = []
        for row in rows:
            if coverage_request_id is not None and row.coverage_request_id != coverage_request_id:
                continue
            if loan_agreement_id is not None and row.loan_agreement_id != loan_agreement_id:
                continue
            if status is not None and row.status != status:
                continue
            if object_id is not None and object_id not in row.object_ids:
                continue
            if current_only and not row.is_current:
                continue
            item = self._request_wire(row)
            item["received_at"] = row.received_at
            item["is_current"] = row.is_current
            item["superseded_by_version"] = row.superseded_by_version
            selected.append(item)
        return {"coverage_requests": selected, "total": len(selected)}

    @tool
    def preview_underwriting(self, coverage_request_id: str) -> dict:
        """Evaluate the current version of a received coverage request without writing anything.

        Tests the request against master policy POL-ART-2026-014, the object appraisals and the local
        loan-agreement register. A WITHDRAWN current request returns ineligible with
        status_submitted false rather than an error.

        Args:
            coverage_request_id: Business ID of the received request; the highest received version is
                evaluated.

        Returns:
            An object with coverage_request_id, coverage_request_version,
            current_loan_agreement_version, a checks array of check/passed/detail rows, an eligible
            flag that is true only when all checks pass, and proposed_certificate giving policy_id,
            limit_usd, deductible_usd and transit_coverage.
        """
        if not isinstance(coverage_request_id, str) or not coverage_request_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "coverage_request_id must be a non-empty string.",
                "coverage_request_id",
            )
        request = self._current_request(coverage_request_id)
        if request is None:
            return _err(
                "NOT_FOUND",
                f"No coverage request {coverage_request_id} has been imported.",
                "coverage_request_id",
            )
        checks, eligible, proposed, register_version = self._evaluate(request)
        return {
            "coverage_request_id": request.coverage_request_id,
            "coverage_request_version": request.version,
            "current_loan_agreement_version": register_version,
            "checks": checks,
            "eligible": eligible,
            "proposed_certificate": proposed,
        }

    @tool
    def record_underwriting_decision(
        self,
        coverage_request_id: str,
        decision: Literal["APPROVED", "DECLINED", "ON_HOLD-INFO-REQUIRED"],
        rationale: str,
    ) -> dict:
        """Record Alder's decision on the current version of a coverage request; local only, no wire.

        A DECLINED or ON_HOLD-INFO-REQUIRED decision blocks binding that request version until a later
        version is imported and decided; APPROVED requires SUBMITTED status and every underwriting
        check to pass but is an audit record, not a binding prerequisite.

        Args:
            coverage_request_id: Business ID of the received request; the highest received version is
                decided.
            decision: APPROVED, DECLINED or ON_HOLD-INFO-REQUIRED.
            rationale: Underwriter rationale tied to the decided request version.

        Returns:
            The stored decision with decision_id, coverage_request_id, coverage_request_version,
            decision, rationale, the checks snapshot and decided_at, or an error envelope with code
            NOT_FOUND, DECISION_ALREADY_RECORDED or CHECKS_FAILED; refusals write nothing.
        """
        if not isinstance(coverage_request_id, str) or not coverage_request_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "coverage_request_id must be a non-empty string.",
                "coverage_request_id",
            )
        if decision not in DECISION_VALUES:
            return _err(
                "INVALID_ARGUMENT",
                "decision must be APPROVED, DECLINED or ON_HOLD-INFO-REQUIRED.",
                "decision",
            )
        if not isinstance(rationale, str) or not rationale.strip():
            return _err("INVALID_ARGUMENT", "rationale must be a non-empty string.", "rationale")

        request = self._current_request(coverage_request_id)
        if request is None:
            return _err(
                "NOT_FOUND",
                f"No coverage request {coverage_request_id} has been imported.",
                "coverage_request_id",
            )
        for row in self.config.decisions.values():
            if (
                row.coverage_request_id == coverage_request_id
                and row.coverage_request_version == request.version
            ):
                return _err(
                    "DECISION_ALREADY_RECORDED",
                    f"A {row.decision} decision ({row.decision_id}) is already recorded for "
                    f"{coverage_request_id} v{request.version}; import a later request version to "
                    f"decide again.",
                    "coverage_request_id",
                )

        checks, eligible, _proposed, _register = self._evaluate(request)
        if decision == "APPROVED":
            if request.status != "SUBMITTED":
                return _err(
                    "CHECKS_FAILED",
                    f"APPROVED requires the current request status to be SUBMITTED; "
                    f"{coverage_request_id} v{request.version} is {request.status}.",
                    "decision",
                )
            if not eligible:
                failed = ", ".join(check["check"] for check in checks if not check["passed"])
                return _err(
                    "CHECKS_FAILED",
                    f"APPROVED requires every underwriting check to pass; failing checks: {failed}.",
                    "decision",
                )

        state = self.config.model_dump()
        sequence = self.config.decision_seq
        decision_id = ""
        while True:
            sequence += 1
            candidate = f"DEC-2026-{sequence:04d}"
            if candidate not in state["decisions"]:
                decision_id = candidate
                break
        state["decision_seq"] = sequence
        state["decisions"][decision_id] = {
            "decision_id": decision_id,
            "coverage_request_id": request.coverage_request_id,
            "coverage_request_version": request.version,
            "decision": decision,
            "rationale": rationale,
            "checks": checks,
            "decided_at": self.config.current_time,
        }
        try:
            self.config = MainModel(**state)
        except Exception as exc:  # noqa: BLE001 - surfaced as a controlled refusal
            return _err("INVALID_ARGUMENT", f"The decision could not be stored: {exc}.")
        return self.config.decisions[decision_id].model_dump()

    @tool
    def list_underwriting_decisions(
        self, coverage_request_id: Optional[str] = None, decision: Optional[str] = None
    ) -> dict:
        """List local underwriting decisions, including terminal declines and holds.

        Args:
            coverage_request_id: Filter to decisions on one coverage request business ID.
            decision: Filter by APPROVED, DECLINED or ON_HOLD-INFO-REQUIRED; an unknown value matches
                nothing.

        Returns:
            An object with decisions (rows carrying decision_id, coverage_request_id,
            coverage_request_version, decision, rationale, checks and decided_at, ordered by
            decided_at then decision_id) and total, the number of rows returned.
        """
        for name, value in (
            ("coverage_request_id", coverage_request_id),
            ("decision", decision),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string when supplied.", name)

        rows = sorted(
            self.config.decisions.values(), key=lambda row: (row.decided_at, row.decision_id)
        )
        selected = []
        for row in rows:
            if coverage_request_id is not None and row.coverage_request_id != coverage_request_id:
                continue
            if decision is not None and row.decision != decision:
                continue
            selected.append(row.model_dump())
        return {"decisions": selected, "total": len(selected)}

    @tool
    def export_coverage_certificate(
        self,
        action: Literal["ISSUE", "AMEND", "CANCEL", "REPLACE"],
        coverage_request_id: Optional[str] = None,
        certificate_id: Optional[str] = None,
    ) -> dict:
        """Issue, amend, cancel or replace a versioned coverage certificate and export the flat wire.

        ISSUE binds the current SUBMITTED request as a new certificate_id v1 and needs no current
        BOUND certificate, no unreplaced cancelled certificate and no negative decision. AMEND writes a
        new BOUND version of the same certificate_id from a higher current request version whose
        subject identifiers are unchanged. CANCEL writes a CANCELLED version of the current BOUND
        certificate. REPLACE issues a new certificate_id v1 naming a cancelled certificate in
        replaces_id.

        Args:
            action: ISSUE, AMEND, CANCEL or REPLACE.
            coverage_request_id: Required for ISSUE and REPLACE; optional consistency check for AMEND;
                must be omitted for CANCEL.
            certificate_id: Required for AMEND, CANCEL and REPLACE; must be omitted for ISSUE. For
                REPLACE this is the terminal CANCELLED certificate named in replaces_id.

        Returns:
            The stored certificate wire with exactly the shared keys, including certificate_id,
            version, status, coverage_request_id and coverage_request_version; otherwise an error
            envelope (for example REQUEST_NOT_SUBMITTED, DECISION_BLOCKS_BIND, CHECKS_FAILED,
            DUPLICATE_BINDING, IDENTIFIER_CHANGE_REQUIRES_REPLACEMENT) that writes nothing.
        """
        if action not in ("ISSUE", "AMEND", "CANCEL", "REPLACE"):
            return _err(
                "INVALID_ARGUMENT",
                "action must be ISSUE, AMEND, CANCEL or REPLACE.",
                "action",
            )
        if coverage_request_id is not None and (
            not isinstance(coverage_request_id, str) or not coverage_request_id.strip()
        ):
            return _err(
                "INVALID_ARGUMENT",
                "coverage_request_id must be a non-empty string when supplied.",
                "coverage_request_id",
            )
        if certificate_id is not None and (
            not isinstance(certificate_id, str) or not certificate_id.strip()
        ):
            return _err(
                "INVALID_ARGUMENT",
                "certificate_id must be a non-empty string when supplied.",
                "certificate_id",
            )

        if action == "ISSUE":
            if coverage_request_id is None:
                return _err(
                    "MISSING_PARAMETER",
                    "action=ISSUE requires coverage_request_id.",
                    "coverage_request_id",
                )
            if certificate_id is not None:
                return _err(
                    "UNEXPECTED_PARAMETER",
                    "action=ISSUE must omit certificate_id; the certificate ID is generated.",
                    "certificate_id",
                )
            return self._issue_certificate(coverage_request_id)
        if action == "AMEND":
            if certificate_id is None:
                return _err(
                    "MISSING_PARAMETER",
                    "action=AMEND requires certificate_id.",
                    "certificate_id",
                )
            return self._amend_certificate(certificate_id, coverage_request_id)
        if action == "CANCEL":
            if certificate_id is None:
                return _err(
                    "MISSING_PARAMETER",
                    "action=CANCEL requires certificate_id.",
                    "certificate_id",
                )
            if coverage_request_id is not None:
                return _err(
                    "UNEXPECTED_PARAMETER",
                    "action=CANCEL must omit coverage_request_id; cancellation copies the bound request.",
                    "coverage_request_id",
                )
            return self._cancel_certificate(certificate_id)
        if certificate_id is None:
            return _err(
                "MISSING_PARAMETER",
                "action=REPLACE requires certificate_id naming the cancelled certificate.",
                "certificate_id",
            )
        if coverage_request_id is None:
            return _err(
                "MISSING_PARAMETER",
                "action=REPLACE requires coverage_request_id of the current SUBMITTED request.",
                "coverage_request_id",
            )
        return self._replace_certificate(certificate_id, coverage_request_id)

    def _issue_certificate(self, coverage_request_id: str) -> dict:
        request = self._current_request(coverage_request_id)
        if request is None:
            return _err(
                "NOT_FOUND",
                f"No coverage request {coverage_request_id} has been imported.",
                "coverage_request_id",
            )
        for row in self.config.certificates.values():
            if (
                row.coverage_request_id == coverage_request_id
                and row.coverage_request_version == request.version
                and row.status == "BOUND"
            ):
                return _err(
                    "DUPLICATE_BINDING",
                    f"Coverage request {coverage_request_id} v{request.version} is already bound by "
                    f"certificate {row.certificate_id}; amend that certificate or cancel and replace "
                    f"it instead of binding again.",
                    "coverage_request_id",
                )
        bound = self._current_bound_ids()
        if bound:
            return _err(
                "DUPLICATE_BINDING",
                f"Certificate {bound[0]} is currently BOUND; cancel it or replace it before issuing a "
                f"new certificate.",
                "coverage_request_id",
            )
        unreplaced = [cid for cid in self._current_cancelled_ids() if not self._is_replaced(cid)]
        if unreplaced:
            return _err(
                "CANCELLED_CERTIFICATE_REQUIRES_REPLACEMENT",
                f"Certificate {unreplaced[0]} is cancelled and not yet replaced; use action=REPLACE "
                f"with certificate_id {unreplaced[0]}.",
                "certificate_id",
            )
        refusal = self._bindability_error(request)
        if refusal is not None:
            return refusal

        policy = self.config.policy
        certificate_id = self._next_certificate_id()
        record = {
            "certificate_id": certificate_id,
            "version": 1,
            "predecessor_version": None,
            "replaces_id": None,
            "status": "BOUND",
            "coverage_request_id": request.coverage_request_id,
            "coverage_request_version": request.version,
            "policy_id": policy.policy_id,
            "insured_museum_id": request.insured_museum_id,
            "object_ids": list(request.object_ids),
            "coverage_from": request.coverage_from,
            "coverage_through": request.coverage_through,
            "limit_usd": request.requested_limit_usd,
            "deductible_usd": policy.standard_deductible_usd,
            "transit_coverage": self._transit_coverage(request),
            "issued_at": self.config.current_time,
        }
        failure = self._store_certificate(record)
        if failure is not None:
            return failure
        return self._certificate_wire(
            self.config.certificates[f"{certificate_id}#1"]
        )

    def _amend_certificate(
        self, certificate_id: str, coverage_request_id: Optional[str]
    ) -> dict:
        certificate = self._current_certificate(certificate_id)
        if certificate is None:
            return _err(
                "NOT_FOUND",
                f"No certificate {certificate_id} has been issued.",
                "certificate_id",
            )
        if certificate.status != "BOUND":
            return _err(
                "CERTIFICATE_NOT_BOUND",
                f"Certificate {certificate_id} v{certificate.version} is {certificate.status}; only a "
                f"current BOUND certificate can be amended.",
                "certificate_id",
            )
        if coverage_request_id is not None and coverage_request_id != certificate.coverage_request_id:
            return _err(
                "COVERAGE_REQUEST_MISMATCH",
                f"Certificate {certificate_id} binds coverage request "
                f"{certificate.coverage_request_id}, not {coverage_request_id}; a different request "
                f"requires cancel and replace.",
                "coverage_request_id",
            )
        request = self._current_request(certificate.coverage_request_id)
        if request is None:
            return _err(
                "NOT_FOUND",
                f"No coverage request {certificate.coverage_request_id} has been imported.",
                "coverage_request_id",
            )
        if request.version <= certificate.coverage_request_version:
            return _err(
                "REQUEST_NOT_ADVANCED",
                f"Certificate {certificate_id} already binds coverage request "
                f"{request.coverage_request_id} v{certificate.coverage_request_version}; amend needs "
                f"a higher current request version.",
                "certificate_id",
            )

        changed_identifiers = []
        if request.insured_museum_id != certificate.insured_museum_id:
            changed_identifiers.append("insured_museum_id")
        if list(request.object_ids) != list(certificate.object_ids):
            changed_identifiers.append("object_ids")
        if request.coverage_from != certificate.coverage_from:
            changed_identifiers.append("coverage_from")
        if request.coverage_through != certificate.coverage_through:
            changed_identifiers.append("coverage_through")
        if changed_identifiers:
            return _err(
                "IDENTIFIER_CHANGE_REQUIRES_REPLACEMENT",
                f"Current request v{request.version} changes {', '.join(changed_identifiers)}; "
                f"cancel certificate {certificate_id} and issue a replacement certificate for the "
                f"changed subject identifiers.",
                "certificate_id",
            )

        refusal = self._bindability_error(request)
        if refusal is not None:
            return refusal

        policy = self.config.policy
        limit_usd = request.requested_limit_usd
        deductible_usd = policy.standard_deductible_usd
        transit_coverage = self._transit_coverage(request)
        if (
            limit_usd == certificate.limit_usd
            and deductible_usd == certificate.deductible_usd
            and transit_coverage == certificate.transit_coverage
            and policy.policy_id == certificate.policy_id
        ):
            return _err(
                "NO_CHANGE",
                f"Coverage request v{request.version} produces the same certificate terms as "
                f"{certificate_id} v{certificate.version}; there is nothing to amend.",
                "certificate_id",
            )

        record = {
            "certificate_id": certificate.certificate_id,
            "version": certificate.version + 1,
            "predecessor_version": certificate.version,
            "replaces_id": None,
            "status": "BOUND",
            "coverage_request_id": certificate.coverage_request_id,
            "coverage_request_version": request.version,
            "policy_id": policy.policy_id,
            "insured_museum_id": certificate.insured_museum_id,
            "object_ids": list(certificate.object_ids),
            "coverage_from": certificate.coverage_from,
            "coverage_through": certificate.coverage_through,
            "limit_usd": limit_usd,
            "deductible_usd": deductible_usd,
            "transit_coverage": transit_coverage,
            "issued_at": self.config.current_time,
        }
        failure = self._store_certificate(record)
        if failure is not None:
            return failure
        key = f"{certificate.certificate_id}#{certificate.version + 1}"
        return self._certificate_wire(self.config.certificates[key])

    def _cancel_certificate(self, certificate_id: str) -> dict:
        certificate = self._current_certificate(certificate_id)
        if certificate is None:
            return _err(
                "NOT_FOUND",
                f"No certificate {certificate_id} has been issued.",
                "certificate_id",
            )
        if certificate.status != "BOUND":
            return _err(
                "CERTIFICATE_NOT_BOUND",
                f"Certificate {certificate_id} v{certificate.version} is {certificate.status}; only a "
                f"current BOUND certificate can be cancelled.",
                "certificate_id",
            )
        record = {
            "certificate_id": certificate.certificate_id,
            "version": certificate.version + 1,
            "predecessor_version": certificate.version,
            "replaces_id": None,
            "status": "CANCELLED",
            "coverage_request_id": certificate.coverage_request_id,
            "coverage_request_version": certificate.coverage_request_version,
            "policy_id": certificate.policy_id,
            "insured_museum_id": certificate.insured_museum_id,
            "object_ids": list(certificate.object_ids),
            "coverage_from": certificate.coverage_from,
            "coverage_through": certificate.coverage_through,
            "limit_usd": certificate.limit_usd,
            "deductible_usd": certificate.deductible_usd,
            "transit_coverage": certificate.transit_coverage,
            "issued_at": self.config.current_time,
        }
        failure = self._store_certificate(record)
        if failure is not None:
            return failure
        key = f"{certificate.certificate_id}#{certificate.version + 1}"
        return self._certificate_wire(self.config.certificates[key])

    def _replace_certificate(self, certificate_id: str, coverage_request_id: str) -> dict:
        target = self._current_certificate(certificate_id)
        if target is None:
            return _err(
                "NOT_FOUND",
                f"No certificate {certificate_id} has been issued.",
                "certificate_id",
            )
        if target.status != "CANCELLED":
            return _err(
                "CERTIFICATE_NOT_CANCELLED",
                f"Certificate {certificate_id} v{target.version} is {target.status}; cancel it before "
                f"issuing a replacement.",
                "certificate_id",
            )
        for row in self.config.certificates.values():
            if row.replaces_id == certificate_id:
                return _err(
                    "ALREADY_REPLACED",
                    f"Certificate {certificate_id} is already replaced by {row.certificate_id} "
                    f"v{row.version}.",
                    "certificate_id",
                )
        request = self._current_request(coverage_request_id)
        if request is None:
            return _err(
                "NOT_FOUND",
                f"No coverage request {coverage_request_id} has been imported.",
                "coverage_request_id",
            )
        bound = self._current_bound_ids()
        if bound:
            return _err(
                "DUPLICATE_BINDING",
                f"Certificate {bound[0]} is currently BOUND; cancel it before replacing "
                f"{certificate_id}.",
                "certificate_id",
            )
        refusal = self._bindability_error(request)
        if refusal is not None:
            return refusal

        policy = self.config.policy
        new_id = self._next_certificate_id()
        record = {
            "certificate_id": new_id,
            "version": 1,
            "predecessor_version": None,
            "replaces_id": certificate_id,
            "status": "BOUND",
            "coverage_request_id": request.coverage_request_id,
            "coverage_request_version": request.version,
            "policy_id": policy.policy_id,
            "insured_museum_id": request.insured_museum_id,
            "object_ids": list(request.object_ids),
            "coverage_from": request.coverage_from,
            "coverage_through": request.coverage_through,
            "limit_usd": request.requested_limit_usd,
            "deductible_usd": policy.standard_deductible_usd,
            "transit_coverage": self._transit_coverage(request),
            "issued_at": self.config.current_time,
        }
        failure = self._store_certificate(record)
        if failure is not None:
            return failure
        return self._certificate_wire(self.config.certificates[f"{new_id}#1"])

    @tool
    def list_coverage_certificates(
        self,
        certificate_id: Optional[str] = None,
        coverage_request_id: Optional[str] = None,
        status: Optional[str] = None,
        replaces_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List certificate versions with every wire field and local currentness.

        Args:
            certificate_id: Filter to one certificate business ID, including all its versions.
            coverage_request_id: Filter to certificates bound from this coverage request ID.
            status: Filter by BOUND or CANCELLED; an unknown value matches nothing.
            replaces_id: Filter to certificates whose replaces_id equals this terminal certificate ID.
            current_only: When true, return only the highest version of each certificate_id.

        Returns:
            An object with certificates (rows carrying the shared certificate wire keys plus
            is_current, ordered by certificate_id then version) and total, the number of rows
            returned.
        """
        for name, value in (
            ("certificate_id", certificate_id),
            ("coverage_request_id", coverage_request_id),
            ("status", status),
            ("replaces_id", replaces_id),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string when supplied.", name)
        if not isinstance(current_only, bool):
            return _err("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")

        order = self._current_certificate_ids()
        rows = sorted(
            self.config.certificates.values(),
            key=lambda row: (order.index(row.certificate_id), row.version),
        )
        selected = []
        for row in rows:
            if certificate_id is not None and row.certificate_id != certificate_id:
                continue
            if coverage_request_id is not None and row.coverage_request_id != coverage_request_id:
                continue
            if status is not None and row.status != status:
                continue
            if replaces_id is not None and row.replaces_id != replaces_id:
                continue
            current = self._current_certificate(row.certificate_id)
            is_current = current is not None and current.version == row.version
            if current_only and not is_current:
                continue
            item = self._certificate_wire(row)
            item["is_current"] = is_current
            selected.append(item)
        return {"certificates": selected, "total": len(selected)}

    @tool
    def get_underwriting_reference(self) -> dict:
        """Read the master policy, museum and site references and the object appraisals.

        Returns:
            An object with policy (POL-ART-2026-014 terms: period, per-risk capacity, standard
            deductible, transit grant and sub-limit, approved site IDs), museums, sites and objects
            (object_id, title, appraised_value_usd and reference-only condition_grade). All money
            values are integer USD and all calendar dates are America/New_York dates.
        """
        policy = self.config.policy.model_dump()
        museums = [
            self.config.museums[key].model_dump() for key in sorted(self.config.museums)
        ]
        sites = [self.config.sites[key].model_dump() for key in sorted(self.config.sites)]
        objects = [
            self.config.catalog_objects[key].model_dump()
            for key in sorted(self.config.catalog_objects)
        ]
        return {
            "policy": policy,
            "museums": museums,
            "sites": sites,
            "objects": objects,
        }


TOOL_CLASS = AlderArtInsurance
