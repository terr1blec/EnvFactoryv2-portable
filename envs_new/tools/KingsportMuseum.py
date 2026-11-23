"""KingsportMuseum — lender-side collections registrar workspace (HarborlightExhibition)."""

from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


LENDER_MUSEUM_ID = "KM-GB-014"
BORROWER_MUSEUM_ID = "HM-US-001"
EXHIBITION_ID = "EXH-2026-03"
EXHIBITION_TITLE = "Harborlight and the Sea"
VENUE_SITE_ID = "HM-GALLERY-2"
LOADING_SITE_ID = "KM-LOADING-1"
OPENING_TIME = "2026-08-03T13:00:00+00:00"
LOCAL_ZONE = "America/New_York"


# ---------------------------------------------------------------------------
# small value helpers (no coercion of caller-supplied JSON types)
# ---------------------------------------------------------------------------

class _Refusal(Exception):
    """Controlled business refusal; nothing is written when one is raised."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD form")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} is not a valid calendar date: {value!r}")


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO 8601 UTC timestamp such as 2026-08-04T15:30:00Z")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field} must be an ISO 8601 UTC timestamp such as 2026-08-04T15:30:00Z")
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must carry a UTC offset (wire timestamps are UTC)")
    return parsed.astimezone(timezone.utc)


def _rank_ts(value) -> datetime:
    try:
        return _parse_ts(value, "timestamp")
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (nth - 1))


def _ny_date_fallback(dt_utc: datetime) -> date:
    start = datetime.combine(_nth_sunday(dt_utc.year, 3, 2), dtime(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(dt_utc.year, 11, 1), dtime(6, 0), tzinfo=timezone.utc)
    offset = -4 if start <= dt_utc < end else -5
    return (dt_utc + timedelta(hours=offset)).date()


def _local_date(dt_utc: datetime, zone_name: str) -> date:
    try:
        from zoneinfo import ZoneInfo

        return dt_utc.astimezone(ZoneInfo(zone_name)).date()
    except Exception:
        pass
    if zone_name == LOCAL_ZONE:
        return _ny_date_fallback(dt_utc)
    return dt_utc.date()


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _req_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _req_str(value, field)


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be >= {minimum}.", field)
    return value


def _str_list(value, field: str) -> List[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a list of non-empty strings.", field)
    if not value:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must contain at least one identifier.", field)
    return list(value)


def _req_date(value, field: str) -> date:
    try:
        return _parse_date(value, field)
    except ValueError as exc:
        raise _Refusal("INVALID_ARGUMENT", str(exc), field)


def _req_ts(value, field: str) -> datetime:
    try:
        return _parse_ts(value, field)
    except ValueError as exc:
        raise _Refusal("INVALID_ARGUMENT", str(exc), field)


def _paging(limit, offset) -> tuple:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise _Refusal("INVALID_ARGUMENT", "limit must be an integer.", "limit")
    if isinstance(offset, bool) or not isinstance(offset, int):
        raise _Refusal("INVALID_ARGUMENT", "offset must be an integer.", "offset")
    return max(1, limit), max(0, offset)


# ---------------------------------------------------------------------------
# entity models
# ---------------------------------------------------------------------------

class Museum(BaseModel):
    museum_id: str = Field(description="Museum identifier shared by every wire, such as KM-GB-014.")
    name: str = Field(description="Museum name.")
    role: Literal["LENDER", "BORROWER"] = Field(description="This member's role in the loan: LENDER or BORROWER.")
    city: str = Field(description="City of the museum.")
    region: str = Field(description="State or region of the museum.")
    country: str = Field(description="Country of the museum.")
    iana_time_zone: str = Field(description="IANA time zone the museum evaluates calendar dates in.")


class Site(BaseModel):
    site_id: str = Field(description="Site identifier shared by every wire, such as HM-GALLERY-2.")
    name: str = Field(description="Site name.")
    museum_id: str = Field(description="Museum that owns the site.")
    city: str = Field(description="City of the site.")
    region: str = Field(description="State or region of the site.")
    country: str = Field(description="Country of the site.")


class CatalogObject(BaseModel):
    object_id: str = Field(description="Kingsport catalog identifier, such as OBJ-K-114.")
    title: str = Field(description="Object title used to identify the loaned work.")
    object_date: str = Field(description="Date or date range of the object, such as 1841.")
    medium: str = Field(description="Materials or medium of the object.")
    dimensions: str = Field(description="Object dimensions as recorded in the lender catalog.")
    accession_number: str = Field(description="Kingsport accession number for the object.")
    lender_museum_id: str = Field(description="Owning lender museum; always KM-GB-014 in this scope.")
    appraised_value_usd: int = Field(ge=0, description="Appraised value in whole USD used for the insurance requirement.")


class LoanRequestWire(BaseModel):
    loan_request_id: str = Field(description="Business identifier of the loan-request document; versions share this ID.")
    version: int = Field(ge=1, description="Document version; currentness is the highest version for the same ID.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately prior version of the same ID; null only at version 1.")
    replaces_id: Optional[str] = Field(default=None, description="Terminal withdrawn loan_request_id replaced by this new ID; null when not a replacement.")
    status: Literal["PENDING", "WITHDRAWN"] = Field(description="Loan-request status.")
    exhibition_id: str = Field(description="Borrowing exhibition identifier.")
    exhibition_title: str = Field(description="Borrowing exhibition title.")
    borrower_museum_id: str = Field(description="Borrowing museum; HM-US-001 in this scope.")
    lender_museum_id: str = Field(description="Lending museum; KM-GB-014 in this scope.")
    object_ids: List[str] = Field(default_factory=list, description="Requested lender catalog object identifiers.")
    requested_from: str = Field(description="First requested loan date as a calendar date.")
    requested_through: str = Field(description="Last requested loan date as a calendar date, inclusive.")
    venue_site_id: str = Field(description="Borrower display venue.")
    insurance_limit_usd: int = Field(ge=0, description="Borrower-proposed coverage limit in whole USD.")
    requested_at: str = Field(description="ISO 8601 UTC timestamp when this request version was issued.")


class ConditionRequestWire(BaseModel):
    condition_request_id: str = Field(description="Business identifier of the condition-request document.")
    version: int = Field(ge=1, description="Document version; currentness is the highest version for the same ID.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately prior version of the same ID; null only at version 1.")
    replaces_id: Optional[str] = Field(default=None, description="Terminal withdrawn condition_request_id replaced by this new ID.")
    status: Literal["PENDING", "WITHDRAWN"] = Field(description="Condition-request status; WITHDRAWN is terminal.")
    loan_request_id: str = Field(description="Loan-request business ID this assessment supports.")
    loan_request_version: int = Field(ge=1, description="Version of the loan request used when the request was created.")
    borrower_museum_id: str = Field(description="Borrowing museum copied from the loan request.")
    lender_museum_id: str = Field(description="Lending museum; KM-GB-014 in this scope.")
    object_ids: List[str] = Field(default_factory=list, description="Objects to be assessed; a subset of the referenced loan request version.")
    requested_by: str = Field(description="Assessment due date as a calendar date.")
    requested_at: str = Field(description="ISO 8601 UTC timestamp when this condition-request version was issued.")


class ConditionReportWire(BaseModel):
    condition_report_id: str = Field(description="Business identifier of the condition report.")
    version: int = Field(ge=1, description="Document version; currentness is the highest version for the same ID.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately prior version of the same ID; null only at version 1.")
    replaces_id: Optional[str] = Field(default=None, description="Terminal VOID condition_report_id replaced by this new ID.")
    status: Literal["FINAL", "VOID"] = Field(description="Report status; VOID is terminal and never usable as evidence.")
    condition_request_id: str = Field(description="Condition-request business ID this report answers.")
    condition_request_version: int = Field(ge=1, description="Exported condition-request version referenced by the report.")
    lender_museum_id: str = Field(description="Lending museum; must be KM-GB-014.")
    object_id: str = Field(description="Exactly one catalog object assessed by this report.")
    observed_at: str = Field(description="ISO 8601 UTC timestamp of the conservator's observation.")
    condition_grade: Literal["STABLE", "FRAGILE", "UNSTABLE"] = Field(description="Object-level condition grade.")
    observation: str = Field(description="Conservator's free-text condition observation.")
    next_review_date: str = Field(description="Calendar date for the next condition review.")
    issued_at: str = Field(description="ISO 8601 UTC timestamp when the conservator issued the report.")


class LoanEvaluation(BaseModel):
    evaluation_id: str = Field(description="Local evaluation identifier in EVAL-YYYY-NNNN form.")
    loan_request_id: str = Field(description="Loan request being evaluated.")
    loan_request_version: int = Field(ge=1, description="Current loan-request version at the time of evaluation.")
    decision: Literal["APPROVED", "ON_HOLD", "DECLINED"] = Field(description="Registrar's documented lending decision.")
    rationale: str = Field(description="Required registrar explanation of the decision.")
    condition_report_ids: List[str] = Field(default_factory=list, description="Current FINAL report IDs considered.")
    condition_report_versions: Dict[str, int] = Field(default_factory=dict, description="Exact report versions relied on, keyed by report ID.")
    evaluated_at: str = Field(description="ISO 8601 UTC timestamp set from current_time.")
    superseded_by: Optional[str] = Field(default=None, description="Later evaluation_id that superseded this one; null when current.")


class LoanAgreementWire(BaseModel):
    loan_agreement_id: str = Field(description="Business identifier of the loan-agreement document.")
    version: int = Field(ge=1, description="Document version; currentness is the highest version for the same ID.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately prior version of the same ID; null only at version 1.")
    replaces_id: Optional[str] = Field(default=None, description="Terminal cancelled loan_agreement_id replaced by this new ID.")
    status: Literal["ISSUED", "AMENDED", "CANCELLED"] = Field(description="Agreement status; CANCELLED is terminal.")
    loan_request_id: str = Field(description="Loan-request business ID relied on by the agreement.")
    loan_request_version: int = Field(ge=1, description="Current loan-request version referenced at issuance or amendment.")
    exhibition_id: str = Field(description="Exhibition identifier copied from the current loan request.")
    borrower_museum_id: str = Field(description="Borrowing museum copied from the current loan request.")
    lender_museum_id: str = Field(description="Lending museum; KM-GB-014 in this scope.")
    object_ids: List[str] = Field(default_factory=list, description="Exactly the referenced loan request version's object_ids, in order.")
    approved_from: str = Field(description="First approved loan date as a calendar date.")
    approved_through: str = Field(description="Last approved loan date as a calendar date, inclusive.")
    condition_report_ids: List[str] = Field(default_factory=list, description="Wire-carried report IDs, one per loaned object, in object_ids order.")
    insurance_required_usd: int = Field(ge=0, description="Lender requirement in whole USD, the exact integer sum of appraised values.")
    issued_at: str = Field(description="ISO 8601 UTC timestamp when this agreement version was issued.")
    condition_report_versions: Dict[str, int] = Field(default_factory=dict, description="Internal reliance audit mapping each relied-on report ID to its version; not part of the wire.")


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------

def _seed_museums() -> Dict[str, Museum]:
    return {
        "HM-US-001": Museum(
            museum_id="HM-US-001",
            name="Harborlight Museum",
            role="BORROWER",
            city="Harborlight",
            region="Massachusetts",
            country="United States",
            iana_time_zone=LOCAL_ZONE,
        ),
        "KM-GB-014": Museum(
            museum_id="KM-GB-014",
            name="Kingsport Museum",
            role="LENDER",
            city="Harborlight",
            region="Massachusetts",
            country="United States",
            iana_time_zone=LOCAL_ZONE,
        ),
    }


def _seed_sites() -> Dict[str, Site]:
    return {
        "HM-GALLERY-2": Site(
            site_id="HM-GALLERY-2",
            name="Harborlight Gallery 2",
            museum_id="HM-US-001",
            city="Harborlight",
            region="Massachusetts",
            country="United States",
        ),
        "KM-LOADING-1": Site(
            site_id="KM-LOADING-1",
            name="Kingsport loading dock",
            museum_id="KM-GB-014",
            city="Harborlight",
            region="Massachusetts",
            country="United States",
        ),
    }


def _seed_catalog() -> Dict[str, CatalogObject]:
    return {
        "OBJ-K-114": CatalogObject(
            object_id="OBJ-K-114",
            title="Bronze sextant",
            object_date="1841",
            medium="bronze",
            dimensions="22 x 18 x 9 cm",
            accession_number="KM-1841-114",
            lender_museum_id=LENDER_MUSEUM_ID,
            appraised_value_usd=5200000,
        ),
        "OBJ-K-118": CatalogObject(
            object_id="OBJ-K-118",
            title="Whaling logbook",
            object_date="1837",
            medium="ink on paper, leather binding",
            dimensions="31 x 24 x 4 cm",
            accession_number="KM-1837-118",
            lender_museum_id=LENDER_MUSEUM_ID,
            appraised_value_usd=3800000,
        ),
        "OBJ-K-121": CatalogObject(
            object_id="OBJ-K-121",
            title="Harbor chart",
            object_date="1852",
            medium="ink and watercolour on paper",
            dimensions="68 x 92 cm",
            accession_number="KM-1852-121",
            lender_museum_id=LENDER_MUSEUM_ID,
            appraised_value_usd=3000000,
        ),
    }


def _seed_loan_requests() -> Dict[str, List[LoanRequestWire]]:
    return {
        "LR-2026-0007": [
            LoanRequestWire(
                loan_request_id="LR-2026-0007",
                version=1,
                predecessor_version=None,
                replaces_id=None,
                status="PENDING",
                exhibition_id=EXHIBITION_ID,
                exhibition_title=EXHIBITION_TITLE,
                borrower_museum_id=BORROWER_MUSEUM_ID,
                lender_museum_id=LENDER_MUSEUM_ID,
                object_ids=["OBJ-K-114", "OBJ-K-118", "OBJ-K-121"],
                requested_from="2026-09-08",
                requested_through="2027-01-10",
                venue_site_id=VENUE_SITE_ID,
                insurance_limit_usd=12000000,
                requested_at="2026-08-03T13:00:00Z",
            )
        ]
    }


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------

class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="ISO 8601 UTC timestamp of the member's clock; runtime-owned.")
    local_time_zone: str = Field(default=LOCAL_ZONE, description="IANA time zone in which calendar dates and season windows are evaluated.")
    museums: Dict[str, Museum] = Field(default_factory=_seed_museums, description="Museum registry keyed by museum_id.")
    sites: Dict[str, Site] = Field(default_factory=_seed_sites, description="Site registry keyed by site_id.")
    catalog: Dict[str, CatalogObject] = Field(default_factory=_seed_catalog, description="Lender object catalog keyed by object_id.")
    loan_requests: Dict[str, List[LoanRequestWire]] = Field(default_factory=_seed_loan_requests, description="Received loan-request wires keyed by business ID, each value the version history.")
    condition_requests: Dict[str, List[ConditionRequestWire]] = Field(default_factory=dict, description="Exported condition requests keyed by business ID, each value the version history.")
    condition_reports: Dict[str, List[ConditionReportWire]] = Field(default_factory=dict, description="Received condition reports keyed by business ID, each value the version history.")
    evaluations: Dict[str, LoanEvaluation] = Field(default_factory=dict, description="Local lending evaluations keyed by evaluation_id.")
    loan_agreements: Dict[str, List[LoanAgreementWire]] = Field(default_factory=dict, description="Exported loan agreements keyed by business ID, each value the version history.")
    condition_request_seq: int = Field(default=0, description="Counter for CRQ-YYYY-NNNN allocation.")
    loan_agreement_seq: int = Field(default=0, description="Counter for LA-YYYY-NNNN allocation.")
    evaluation_seq: int = Field(default=0, description="Counter for EVAL-YYYY-NNNN allocation.")


AUTHORING_POLICY = {
    "seed": [
        "/museums",
        "/sites",
        "/catalog",
        "/loan_requests",
        "/condition_requests",
        "/condition_reports",
        "/evaluations",
        "/loan_agreements",
    ],
    "advance": [],
    "protected": [
        "/museums/*/museum_id",
        "/sites/*/site_id",
        "/catalog/*/object_id",
        "/loan_requests/*/*/loan_request_id",
        "/condition_requests/*/*/condition_request_id",
        "/condition_reports/*/*/condition_report_id",
        "/loan_agreements/*/*/loan_agreement_id",
    ],
    "collections": {
        "/museums": {"key": "museum_id"},
        "/sites": {"key": "site_id"},
        "/catalog": {"key": "object_id"},
    },
}


# ---------------------------------------------------------------------------
# shared derivation helpers
# ---------------------------------------------------------------------------

def _current_version(history):
    if not history:
        return None
    return max(history, key=lambda row: row.version)


def _replaced_set(collection) -> set:
    replaced = set()
    for history in collection.values():
        for row in history:
            if getattr(row, "replaces_id", None):
                replaced.add(row.replaces_id)
    return replaced


def _group_replaced(collection, business_id: str) -> bool:
    return business_id in _replaced_set(collection)


def _request_replaces(cfg: MainModel, new_lr_id: str, old_lr_id: str) -> bool:
    """True when the current version of new_lr_id is a replacement chain reaching old_lr_id."""
    seen = set()
    cursor = new_lr_id
    while cursor and cursor not in seen:
        seen.add(cursor)
        row = _current_version(cfg.loan_requests.get(cursor) or [])
        if row is None or not row.replaces_id:
            return False
        if row.replaces_id == old_lr_id:
            return True
        cursor = row.replaces_id
    return False


def _active_condition_request(cfg: MainModel, loan_request_id: str):
    best = None
    replaced = _replaced_set(cfg.condition_requests)
    for crq_id, history in cfg.condition_requests.items():
        row = _current_version(history)
        if row is None or crq_id in replaced:
            continue
        if row.loan_request_id != loan_request_id or row.status != "PENDING":
            continue
        key = (row.version, crq_id)
        if best is None or key > best[0]:
            best = (key, crq_id, row)
    if best is None:
        return None
    return best[1], best[2]


def _usable_report(cfg: MainModel, condition_request_id: str, object_id: str):
    candidates = []
    for report_id, history in cfg.condition_reports.items():
        row = _current_version(history)
        if row is None or row.status != "FINAL":
            continue
        if row.condition_request_id != condition_request_id or row.object_id != object_id:
            continue
        candidates.append((report_id, row))
    if not candidates:
        return None
    replaced = {row.replaces_id for _, row in candidates if row.replaces_id}
    live = [(rid, row) for rid, row in candidates if rid not in replaced]
    if not live:
        live = candidates
    live.sort(key=lambda pair: (_rank_ts(pair[1].issued_at), pair[1].version, pair[0]))
    return live[-1]


def _evidence(cfg: MainModel, loan_request_id: str):
    request = _current_version(cfg.loan_requests.get(loan_request_id) or [])
    active = _active_condition_request(cfg, loan_request_id)
    entries = []
    missing = []
    if request is None:
        return active, entries, missing
    crq_id = active[0] if active else None
    for object_id in request.object_ids:
        found = _usable_report(cfg, crq_id, object_id) if crq_id else None
        if found is None:
            missing.append(object_id)
        else:
            entries.append((object_id, found[0], found[1].version))
    return active, entries, missing


def _latest_evaluation(cfg: MainModel, loan_request_id: str):
    best = None
    for evaluation_id, row in cfg.evaluations.items():
        if row.loan_request_id != loan_request_id or row.superseded_by is not None:
            continue
        if best is None or evaluation_id > best.evaluation_id:
            best = row
    return best


def _evaluation_stale(cfg: MainModel, row: LoanEvaluation) -> bool:
    _, entries, _ = _evidence(cfg, row.loan_request_id)
    current = {report_id: version for _, report_id, version in entries}
    return dict(row.condition_report_versions) != current


def _evaluation_view(cfg: MainModel, row: LoanEvaluation) -> dict:
    return {
        "evaluation_id": row.evaluation_id,
        "loan_request_id": row.loan_request_id,
        "loan_request_version": row.loan_request_version,
        "decision": row.decision,
        "rationale": row.rationale,
        "condition_report_ids": list(row.condition_report_ids),
        "condition_report_versions": dict(row.condition_report_versions),
        "evaluated_at": row.evaluated_at,
        "superseded_by": row.superseded_by,
        "is_current": row.superseded_by is None,
        "is_stale": _evaluation_stale(cfg, row),
    }


def _agreement_wire(row: LoanAgreementWire) -> dict:
    data = row.model_dump()
    data.pop("condition_report_versions", None)
    return data


def _agreement_stale(cfg: MainModel, row: LoanAgreementWire) -> bool:
    if row.status == "CANCELLED":
        return False
    active = _active_condition_request(cfg, row.loan_request_id)
    if active is None:
        return True
    crq_id = active[0]
    for report_id in row.condition_report_ids:
        current = _current_version(cfg.condition_reports.get(report_id) or [])
        if current is None or current.status != "FINAL":
            return True
        if current.condition_request_id != crq_id:
            return True
        if row.condition_report_versions.get(report_id) != current.version:
            return True
    return False


def _allocate_id(cfg: MainModel, kind: str, year: int) -> str:
    if kind == "condition_request":
        while True:
            cfg.condition_request_seq += 1
            candidate = f"CRQ-{year}-{cfg.condition_request_seq:04d}"
            if candidate not in cfg.condition_requests:
                return candidate
    if kind == "loan_agreement":
        while True:
            cfg.loan_agreement_seq += 1
            candidate = f"LA-{year}-{cfg.loan_agreement_seq:04d}"
            if candidate not in cfg.loan_agreements:
                return candidate
    while True:
        cfg.evaluation_seq += 1
        candidate = f"EVAL-{year}-{cfg.evaluation_seq:04d}"
        if candidate not in cfg.evaluations:
            return candidate


def _check_scope(cfg: MainModel, object_ids: List[str], request: LoanRequestWire) -> None:
    for object_id in object_ids:
        if object_id not in cfg.catalog:
            raise _Refusal(
                "UNKNOWN_OBJECT",
                f"Object {object_id} is not in the lender catalog; accepted values are {sorted(cfg.catalog)}.",
                "object_ids",
            )
        if object_id not in request.object_ids:
            raise _Refusal(
                "OBJECT_NOT_REQUESTED",
                f"Object {object_id} is not requested in loan request {request.loan_request_id} version {request.version} "
                f"({request.object_ids}).",
                "object_ids",
            )


# ---------------------------------------------------------------------------
# authoring validation
# ---------------------------------------------------------------------------

def _versions_by_number(history) -> dict:
    return {row.get("version"): row for row in (history or [])}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the Kingsport state."""
    museums = after.get("museums") or {}
    sites = after.get("sites") or {}
    catalog = after.get("catalog") or {}
    loan_requests = after.get("loan_requests") or {}
    condition_requests = after.get("condition_requests") or {}
    condition_reports = after.get("condition_reports") or {}
    loan_agreements = after.get("loan_agreements") or {}
    evaluations = after.get("evaluations") or {}

    for museum_id, museum in museums.items():
        if museum.get("museum_id") != museum_id:
            raise ValueError(
                f"/museums/{museum_id}/museum_id: must equal the registry key {museum_id!r}; "
                f"got {museum.get('museum_id')!r}."
            )
    for site_id, site in sites.items():
        if site.get("site_id") != site_id:
            raise ValueError(
                f"/sites/{site_id}/site_id: must equal the registry key {site_id!r}; got {site.get('site_id')!r}."
            )
        if site.get("museum_id") not in museums:
            raise ValueError(
                f"/sites/{site_id}/museum_id: {site.get('museum_id')!r} is not a registered museum; "
                f"accepted values are {sorted(museums)}."
            )
    for object_id, obj in catalog.items():
        if obj.get("object_id") != object_id:
            raise ValueError(
                f"/catalog/{object_id}/object_id: must equal the catalog key {object_id!r}; "
                f"got {obj.get('object_id')!r}."
            )
        if obj.get("lender_museum_id") != LENDER_MUSEUM_ID:
            raise ValueError(
                f"/catalog/{object_id}/lender_museum_id: must be {LENDER_MUSEUM_ID!r}; "
                f"got {obj.get('lender_museum_id')!r}."
            )
        value = obj.get("appraised_value_usd")
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(
                f"/catalog/{object_id}/appraised_value_usd: must be a whole non-negative USD integer; got {value!r}."
            )

    for lr_id, history in loan_requests.items():
        if not history:
            raise ValueError(f"/loan_requests/{lr_id}: at least one received version is required.")
        for row in history:
            label = f"/loan_requests/{lr_id}/v{row.get('version')}"
            if row.get("loan_request_id") != lr_id:
                raise ValueError(
                    f"{label}/loan_request_id: must equal the business key {lr_id!r}; "
                    f"got {row.get('loan_request_id')!r}."
                )
            if row.get("lender_museum_id") != LENDER_MUSEUM_ID:
                raise ValueError(
                    f"{label}/lender_museum_id: must be {LENDER_MUSEUM_ID!r}; got {row.get('lender_museum_id')!r}."
                )
            if row.get("borrower_museum_id") not in museums:
                raise ValueError(
                    f"{label}/borrower_museum_id: {row.get('borrower_museum_id')!r} is not a registered museum; "
                    f"accepted values are {sorted(museums)}."
                )
            if row.get("venue_site_id") not in sites:
                raise ValueError(
                    f"{label}/venue_site_id: {row.get('venue_site_id')!r} is not a registered site; "
                    f"accepted values are {sorted(sites)}."
                )
            for object_id in row.get("object_ids") or []:
                if object_id not in catalog:
                    raise ValueError(
                        f"{label}/object_ids: {object_id!r} is not in the lender catalog; "
                        f"accepted values are {sorted(catalog)}."
                    )

    for crq_id, history in condition_requests.items():
        for row in history:
            label = f"/condition_requests/{crq_id}/v{row.get('version')}"
            if row.get("condition_request_id") != crq_id:
                raise ValueError(
                    f"{label}/condition_request_id: must equal the business key {crq_id!r}; "
                    f"got {row.get('condition_request_id')!r}."
                )
            versions = _versions_by_number(loan_requests.get(row.get("loan_request_id")))
            referenced = versions.get(row.get("loan_request_version"))
            if referenced is None:
                raise ValueError(
                    f"{label}/loan_request_version: loan request {row.get('loan_request_id')!r} version "
                    f"{row.get('loan_request_version')!r} is not held; accepted versions are {sorted(v for v in versions if v is not None)}."
                )
            for object_id in row.get("object_ids") or []:
                if object_id not in referenced.get("object_ids"):
                    raise ValueError(
                        f"{label}/object_ids: {object_id!r} is not requested in loan request "
                        f"{referenced.get('loan_request_id')} v{referenced.get('version')} "
                        f"({referenced.get('object_ids')})."
                    )

    for report_id, history in condition_reports.items():
        for row in history:
            label = f"/condition_reports/{report_id}/v{row.get('version')}"
            if row.get("condition_report_id") != report_id:
                raise ValueError(
                    f"{label}/condition_report_id: must equal the business key {report_id!r}; "
                    f"got {row.get('condition_report_id')!r}."
                )
            versions = _versions_by_number(condition_requests.get(row.get("condition_request_id")))
            referenced = versions.get(row.get("condition_request_version"))
            if referenced is None:
                raise ValueError(
                    f"{label}/condition_request_version: condition request {row.get('condition_request_id')!r} version "
                    f"{row.get('condition_request_version')!r} was never exported; accepted versions are "
                    f"{sorted(v for v in versions if v is not None)}."
                )
            if row.get("object_id") not in referenced.get("object_ids"):
                raise ValueError(
                    f"{label}/object_id: {row.get('object_id')!r} is not in condition request "
                    f"{referenced.get('condition_request_id')} v{referenced.get('version')} "
                    f"({referenced.get('object_ids')})."
                )

    for la_id, history in loan_agreements.items():
        for row in history:
            label = f"/loan_agreements/{la_id}/v{row.get('version')}"
            if row.get("loan_agreement_id") != la_id:
                raise ValueError(
                    f"{label}/loan_agreement_id: must equal the business key {la_id!r}; "
                    f"got {row.get('loan_agreement_id')!r}."
                )
            versions = _versions_by_number(loan_requests.get(row.get("loan_request_id")))
            referenced = versions.get(row.get("loan_request_version"))
            if referenced is None:
                raise ValueError(
                    f"{label}/loan_request_version: loan request {row.get('loan_request_id')!r} version "
                    f"{row.get('loan_request_version')!r} is not held; accepted versions are {sorted(v for v in versions if v is not None)}."
                )
            if list(row.get("object_ids") or []) != list(referenced.get("object_ids") or []):
                raise ValueError(
                    f"{label}/object_ids: must equal loan request {referenced.get('loan_request_id')} "
                    f"v{referenced.get('version')} object_ids {referenced.get('object_ids')}; "
                    f"got {row.get('object_ids')}."
                )
            try:
                start = date.fromisoformat(row.get("approved_from"))
                end = date.fromisoformat(row.get("approved_through"))
                window_start = date.fromisoformat(referenced.get("requested_from"))
                window_end = date.fromisoformat(referenced.get("requested_through"))
            except (TypeError, ValueError):
                raise ValueError(
                    f"{label}: approved_from/approved_through and the referenced request window must be "
                    f"YYYY-MM-DD calendar dates."
                )
            if start > end or start < window_start or end > window_end:
                raise ValueError(
                    f"{label}: approved_from..approved_through must be ordered and inside "
                    f"{referenced.get('requested_from')}..{referenced.get('requested_through')}; "
                    f"got {row.get('approved_from')}..{row.get('approved_through')}."
                )
            expected = 0
            for object_id in row.get("object_ids") or []:
                obj = catalog.get(object_id)
                if obj is None:
                    raise ValueError(
                        f"{label}/object_ids: {object_id!r} is not in the lender catalog; "
                        f"accepted values are {sorted(catalog)}."
                    )
                expected += obj.get("appraised_value_usd") or 0
            if row.get("insurance_required_usd") != expected:
                raise ValueError(
                    f"{label}/insurance_required_usd: must equal the appraised sum {expected} of "
                    f"{row.get('object_ids')}; got {row.get('insurance_required_usd')!r}."
                )
            for report_id in row.get("condition_report_ids") or []:
                if report_id not in condition_reports:
                    raise ValueError(
                        f"{label}/condition_report_ids: condition report {report_id!r} has not been received; "
                        f"accepted values are {sorted(condition_reports)}."
                    )

    for evaluation_id, row in evaluations.items():
        if row.get("evaluation_id") != evaluation_id:
            raise ValueError(
                f"/evaluations/{evaluation_id}/evaluation_id: must equal the business key {evaluation_id!r}; "
                f"got {row.get('evaluation_id')!r}."
            )
        if row.get("loan_request_id") not in loan_requests:
            raise ValueError(
                f"/evaluations/{evaluation_id}/loan_request_id: {row.get('loan_request_id')!r} has not been "
                f"received; accepted values are {sorted(loan_requests)}."
            )
        for report_id in row.get("condition_report_ids") or []:
            if report_id not in condition_reports:
                raise ValueError(
                    f"/evaluations/{evaluation_id}/condition_report_ids: condition report {report_id!r} has not "
                    f"been received; accepted values are {sorted(condition_reports)}."
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class KingsportMuseum:
    """Kingsport Museum's lender-side collections registrar workspace."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal clock ----------------------------------------------------
    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _now_wire(self) -> str:
        return self._now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _today(self) -> date:
        return _local_date(self._now(), self.config.local_time_zone)

    # -- loan requests -----------------------------------------------------
    @tool
    def import_loan_request(
        self,
        loan_request_id: str,
        version: int,
        predecessor_version: Optional[int],
        replaces_id: Optional[str],
        status: str,
        exhibition_id: str,
        exhibition_title: str,
        borrower_museum_id: str,
        lender_museum_id: str,
        object_ids: List[str],
        requested_from: str,
        requested_through: str,
        venue_site_id: str,
        insurance_limit_usd: int,
        requested_at: str,
    ) -> dict:
        """Receive Harborlight Museum's versioned loan-request wire and make the highest received version current.

        Args:
            loan_request_id: Business ID of the request document, such as LR-2026-0007.
            version: Document version, starting at 1 and incrementing by 1 per correction.
            predecessor_version: Immediately prior version of the same ID; null only at version 1.
            replaces_id: Terminal withdrawn loan_request_id this new ID replaces; null when not a replacement.
            status: PENDING or WITHDRAWN.
            exhibition_id: Borrowing exhibition; must be EXH-2026-03.
            exhibition_title: Borrowing exhibition title, retained verbatim.
            borrower_museum_id: Borrowing museum; must be HM-US-001.
            lender_museum_id: Lending museum; must be KM-GB-014.
            object_ids: Requested catalog object IDs, each present in the lender catalog.
            requested_from: First requested loan date, YYYY-MM-DD.
            requested_through: Last requested loan date, YYYY-MM-DD, inclusive.
            venue_site_id: Borrower display venue; must be HM-GALLERY-2.
            insurance_limit_usd: Borrower-proposed coverage limit in whole USD.
            requested_at: ISO 8601 UTC timestamp of this request version, not after current_time.

        Returns:
            The stored wire with exactly the loan-request keys, or an error envelope such as DUPLICATE_IMPORT,
            VERSION_CONFLICT, INVALID_REPLACEMENT or NOT_FOUND.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            lr_id = _req_str(loan_request_id, "loan_request_id")
            ver = _req_int(version, "version", 1)
            pred = None if predecessor_version is None else _req_int(predecessor_version, "predecessor_version", 1)
            repl = _opt_str(replaces_id, "replaces_id")
            stat = _req_str(status, "status")
            if stat not in ("PENDING", "WITHDRAWN"):
                raise _Refusal("INVALID_STATUS", "status must be PENDING or WITHDRAWN.", "status")
            exhibition = _req_str(exhibition_id, "exhibition_id")
            title = _req_str(exhibition_title, "exhibition_title")
            borrower = _req_str(borrower_museum_id, "borrower_museum_id")
            lender = _req_str(lender_museum_id, "lender_museum_id")
            objects = _str_list(object_ids, "object_ids")
            window_start = _req_date(requested_from, "requested_from")
            window_end = _req_date(requested_through, "requested_through")
            venue = _req_str(venue_site_id, "venue_site_id")
            limit_usd = _req_int(insurance_limit_usd, "insurance_limit_usd", 0)
            raised_at = _req_ts(requested_at, "requested_at")

            wire = {
                "loan_request_id": lr_id,
                "version": ver,
                "predecessor_version": pred,
                "replaces_id": repl,
                "status": stat,
                "exhibition_id": exhibition,
                "exhibition_title": title,
                "borrower_museum_id": borrower,
                "lender_museum_id": lender,
                "object_ids": objects,
                "requested_from": requested_from,
                "requested_through": requested_through,
                "venue_site_id": venue,
                "insurance_limit_usd": limit_usd,
                "requested_at": requested_at,
            }

            for row in cfg.loan_requests.get(lr_id) or []:
                if row.version == ver:
                    if row.model_dump() == wire:
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"Loan request {lr_id} version {ver} has already been received.",
                            "version",
                        )
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"Loan request {lr_id} version {ver} was already received with different content; "
                        "a correction is a new version.",
                        "version",
                    )

            if ver == 1:
                if pred is not None:
                    raise _Refusal(
                        "INVALID_VERSION",
                        "predecessor_version must be null at version 1.",
                        "predecessor_version",
                    )
            elif pred != ver - 1:
                raise _Refusal(
                    "INVALID_VERSION",
                    f"predecessor_version must be {ver - 1} for version {ver}.",
                    "predecessor_version",
                )

            if exhibition != EXHIBITION_ID:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    f"exhibition_id must be {EXHIBITION_ID}; got {exhibition!r}.",
                    "exhibition_id",
                )
            if borrower != BORROWER_MUSEUM_ID or borrower not in cfg.museums:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    f"borrower_museum_id must be {BORROWER_MUSEUM_ID}; got {borrower!r}.",
                    "borrower_museum_id",
                )
            if lender != LENDER_MUSEUM_ID or lender not in cfg.museums:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    f"lender_museum_id must be {LENDER_MUSEUM_ID}; got {lender!r}.",
                    "lender_museum_id",
                )
            if venue != VENUE_SITE_ID or venue not in cfg.sites:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    f"venue_site_id must be {VENUE_SITE_ID}; got {venue!r}.",
                    "venue_site_id",
                )
            for object_id in objects:
                if object_id not in cfg.catalog:
                    raise _Refusal(
                        "UNKNOWN_OBJECT",
                        f"Object {object_id} is not in the lender catalog; accepted values are {sorted(cfg.catalog)}.",
                        "object_ids",
                    )
            if window_start > window_end:
                raise _Refusal(
                    "INVALID_DATE_RANGE",
                    f"requested_from {requested_from} must not be after requested_through {requested_through}.",
                    "requested_through",
                )
            if raised_at > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"requested_at {requested_at} is after current_time {self.config.current_time}.",
                    "requested_at",
                )

            if repl is not None:
                if ver != 1:
                    raise _Refusal(
                        "INVALID_REPLACEMENT",
                        "A replacement is a new business ID at version 1 with predecessor_version null.",
                        "replaces_id",
                    )
                if repl == lr_id:
                    raise _Refusal(
                        "INVALID_REPLACEMENT",
                        "replaces_id must name a different, terminal loan request.",
                        "replaces_id",
                    )
                target = _current_version(cfg.loan_requests.get(repl) or [])
                if target is None:
                    raise _Refusal(
                        "INVALID_REPLACEMENT",
                        f"replaces_id {repl} is not a loan request held here.",
                        "replaces_id",
                    )
                if target.status != "WITHDRAWN":
                    raise _Refusal(
                        "INVALID_REPLACEMENT",
                        f"Loan request {repl} is {target.status}, not WITHDRAWN, and cannot be replaced.",
                        "replaces_id",
                    )
                if _group_replaced(cfg.loan_requests, repl):
                    raise _Refusal(
                        "ALREADY_REPLACED",
                        f"Loan request {repl} has already been replaced.",
                        "replaces_id",
                    )

            row = LoanRequestWire(**wire)
            history = list(cfg.loan_requests.get(lr_id) or [])
            history.append(row)
            history.sort(key=lambda item: item.version)
            cfg.loan_requests[lr_id] = history
            self.config = cfg
            return row.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive, state untouched
            return _Refusal("INTERNAL_ERROR", str(exc)).envelope()

    @tool
    def list_loan_requests(
        self,
        loan_request_id: Optional[str] = None,
        object_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read received loan requests with every wire field, the full version history and the current version.

        Args:
            loan_request_id: Exact business ID to filter; omit to list all received requests.
            object_id: Only return requests whose current version contains this object_id.
            status: Filter by PENDING or WITHDRAWN on the current version; omit for either.
            current_only: When true, skip business IDs already replaced by a newer replacement ID.
            limit: Maximum business IDs to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            {"loan_requests": [{loan_request_id, current_version, is_current, versions: [wire...]}], "total", "limit",
            "offset"}; unknown filter values yield an empty list, and every received null is retained.
        """
        try:
            limit, offset = _paging(limit, offset)
        except _Refusal as exc:
            return exc.envelope()
        replaced = _replaced_set(self.config.loan_requests)
        groups = []
        for lr_id in sorted(self.config.loan_requests):
            history = sorted(self.config.loan_requests[lr_id], key=lambda item: item.version)
            if not history:
                continue
            current = history[-1]
            if loan_request_id is not None and lr_id != loan_request_id:
                continue
            if object_id is not None and object_id not in current.object_ids:
                continue
            if status is not None and current.status != status:
                continue
            if current_only and lr_id in replaced:
                continue
            groups.append(
                {
                    "loan_request_id": lr_id,
                    "current_version": current.version,
                    "is_current": lr_id not in replaced,
                    "versions": [row.model_dump() for row in history],
                }
            )
        total = len(groups)
        return {"loan_requests": groups[offset : offset + limit], "total": total, "limit": limit, "offset": offset}

    # -- condition requests ------------------------------------------------
    @tool
    def export_condition_request(
        self,
        action: Literal["CREATE", "CORRECT", "WITHDRAW", "REPLACE"],
        condition_request_id: Optional[str] = None,
        loan_request_id: Optional[str] = None,
        object_ids: Optional[List[str]] = None,
        requested_by: Optional[str] = None,
    ) -> dict:
        """Create, correct, withdraw or replace the versioned condition-assessment request sent to Pinewood Conservation.

        Args:
            action: CREATE, CORRECT, WITHDRAW or REPLACE.
            condition_request_id: Required for CORRECT and WITHDRAW (current PENDING request) and for REPLACE (current
                WITHDRAWN request); omit for CREATE.
            loan_request_id: Required for CREATE and REPLACE; for CORRECT it may be supplied only if unchanged.
            object_ids: Required for CREATE and REPLACE as a non-empty subset of the current loan request's
                object_ids; for CORRECT it may be supplied only if the scope is unchanged.
            requested_by: Assessment due date, YYYY-MM-DD, in America/New_York; required for CREATE and REPLACE,
                optional new value for CORRECT.

        Returns:
            The emitted wire with exactly the condition-request keys (version, predecessor_version, replaces_id,
            status, loan_request_version, requested_at from current_time), or an error envelope such as
            REPLACEMENT_REQUIRED, CONDITION_REQUEST_EXISTS or NO_CHANGE.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            now = self._now()
            now_wire = self._now_wire()
            if action not in ("CREATE", "CORRECT", "WITHDRAW", "REPLACE"):
                raise _Refusal(
                    "INVALID_ARGUMENT", "action must be CREATE, CORRECT, WITHDRAW or REPLACE.", "action"
                )

            wire = None
            if action == "CREATE":
                if condition_request_id is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "CREATE omits condition_request_id; a new CRQ-YYYY-NNNN is allocated.",
                        "condition_request_id",
                    )
                lr_id = _req_str(loan_request_id, "loan_request_id")
                objects = _str_list(object_ids, "object_ids")
                due = _req_date(requested_by, "requested_by")
                request = _current_version(cfg.loan_requests.get(lr_id) or [])
                if request is None:
                    raise _Refusal(
                        "NOT_FOUND", f"Loan request {lr_id} has not been received.", "loan_request_id"
                    )
                if request.status != "PENDING":
                    raise _Refusal(
                        "LOAN_REQUEST_NOT_PENDING",
                        f"Loan request {lr_id} version {request.version} is {request.status}; a condition "
                        "assessment can only be ordered for a PENDING request.",
                        "loan_request_id",
                    )
                _check_scope(cfg, objects, request)
                active = _active_condition_request(cfg, lr_id)
                if active is not None:
                    raise _Refusal(
                        "CONDITION_REQUEST_EXISTS",
                        f"Loan request {lr_id} already has PENDING condition request {active[0]} version "
                        f"{active[1].version}; correct or withdraw it instead.",
                        "loan_request_id",
                    )
                new_id = _allocate_id(cfg, "condition_request", now.year)
                wire = {
                    "condition_request_id": new_id,
                    "version": 1,
                    "predecessor_version": None,
                    "replaces_id": None,
                    "status": "PENDING",
                    "loan_request_id": request.loan_request_id,
                    "loan_request_version": request.version,
                    "borrower_museum_id": request.borrower_museum_id,
                    "lender_museum_id": request.lender_museum_id,
                    "object_ids": objects,
                    "requested_by": due.isoformat(),
                    "requested_at": now_wire,
                }
                cfg.condition_requests.setdefault(new_id, []).append(ConditionRequestWire(**wire))

            elif action == "CORRECT":
                crq_id = _req_str(condition_request_id, "condition_request_id")
                history = cfg.condition_requests.get(crq_id)
                if not history:
                    raise _Refusal(
                        "NOT_FOUND", f"Condition request {crq_id} has not been issued.", "condition_request_id"
                    )
                current = _current_version(history)
                if current.status != "PENDING":
                    raise _Refusal(
                        "REPLACEMENT_REQUIRED",
                        f"Condition request {crq_id} version {current.version} is {current.status} and terminal; "
                        "issue a replacement with a new condition_request_id instead of correcting it.",
                        "condition_request_id",
                    )
                if loan_request_id is not None:
                    lr_id = _req_str(loan_request_id, "loan_request_id")
                    if lr_id != current.loan_request_id:
                        raise _Refusal(
                            "REPLACEMENT_REQUIRED",
                            f"A correction keeps loan_request_id {current.loan_request_id}; changing it requires "
                            "withdrawal and a replacement with a new ID.",
                            "loan_request_id",
                        )
                if object_ids is not None:
                    objects = _str_list(object_ids, "object_ids")
                    if sorted(objects) != sorted(current.object_ids):
                        raise _Refusal(
                            "REPLACEMENT_REQUIRED",
                            f"A correction keeps object scope {current.object_ids}; changing it requires "
                            "withdrawal and a replacement with a new ID.",
                            "object_ids",
                        )
                new_due = current.requested_by
                if requested_by is not None:
                    new_due = _req_date(requested_by, "requested_by").isoformat()
                if new_due == current.requested_by:
                    raise _Refusal(
                        "NO_CHANGE",
                        f"Condition request {crq_id} version {current.version} already has requested_by "
                        f"{current.requested_by}; nothing to correct.",
                        "requested_by",
                    )
                wire = {
                    "condition_request_id": crq_id,
                    "version": current.version + 1,
                    "predecessor_version": current.version,
                    "replaces_id": None,
                    "status": "PENDING",
                    "loan_request_id": current.loan_request_id,
                    "loan_request_version": current.loan_request_version,
                    "borrower_museum_id": current.borrower_museum_id,
                    "lender_museum_id": current.lender_museum_id,
                    "object_ids": list(current.object_ids),
                    "requested_by": new_due,
                    "requested_at": now_wire,
                }
                history.append(ConditionRequestWire(**wire))
                history.sort(key=lambda item: item.version)

            elif action == "WITHDRAW":
                crq_id = _req_str(condition_request_id, "condition_request_id")
                for name, value in (
                    ("loan_request_id", loan_request_id),
                    ("object_ids", object_ids),
                    ("requested_by", requested_by),
                ):
                    if value is not None:
                        raise _Refusal(
                            "INVALID_ARGUMENT",
                            f"WITHDRAW takes only condition_request_id; {name} must be omitted.",
                            name,
                        )
                history = cfg.condition_requests.get(crq_id)
                if not history:
                    raise _Refusal(
                        "NOT_FOUND", f"Condition request {crq_id} has not been issued.", "condition_request_id"
                    )
                current = _current_version(history)
                if current.status != "PENDING":
                    raise _Refusal(
                        "REPLACEMENT_REQUIRED",
                        f"Condition request {crq_id} version {current.version} is already {current.status} and "
                        "terminal; issue a replacement with a new condition_request_id instead.",
                        "condition_request_id",
                    )
                wire = {
                    "condition_request_id": crq_id,
                    "version": current.version + 1,
                    "predecessor_version": current.version,
                    "replaces_id": None,
                    "status": "WITHDRAWN",
                    "loan_request_id": current.loan_request_id,
                    "loan_request_version": current.loan_request_version,
                    "borrower_museum_id": current.borrower_museum_id,
                    "lender_museum_id": current.lender_museum_id,
                    "object_ids": list(current.object_ids),
                    "requested_by": current.requested_by,
                    "requested_at": now_wire,
                }
                history.append(ConditionRequestWire(**wire))
                history.sort(key=lambda item: item.version)

            else:  # REPLACE
                crq_id = _req_str(condition_request_id, "condition_request_id")
                history = cfg.condition_requests.get(crq_id)
                if not history:
                    raise _Refusal(
                        "NOT_FOUND", f"Condition request {crq_id} has not been issued.", "condition_request_id"
                    )
                current = _current_version(history)
                if current.status != "WITHDRAWN":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"Condition request {crq_id} version {current.version} is {current.status}; only a "
                        "WITHDRAWN request can be replaced.",
                        "condition_request_id",
                    )
                if _group_replaced(cfg.condition_requests, crq_id):
                    raise _Refusal(
                        "ALREADY_REPLACED",
                        f"Condition request {crq_id} has already been replaced.",
                        "condition_request_id",
                    )
                lr_id = _req_str(loan_request_id, "loan_request_id")
                objects = _str_list(object_ids, "object_ids")
                due = _req_date(requested_by, "requested_by")
                request = _current_version(cfg.loan_requests.get(lr_id) or [])
                if request is None:
                    raise _Refusal(
                        "NOT_FOUND", f"Loan request {lr_id} has not been received.", "loan_request_id"
                    )
                if request.status != "PENDING":
                    raise _Refusal(
                        "LOAN_REQUEST_NOT_PENDING",
                        f"Loan request {lr_id} version {request.version} is {request.status}; a replacement "
                        "condition request needs a PENDING loan request.",
                        "loan_request_id",
                    )
                _check_scope(cfg, objects, request)
                active = _active_condition_request(cfg, lr_id)
                if active is not None:
                    raise _Refusal(
                        "CONDITION_REQUEST_EXISTS",
                        f"Loan request {lr_id} already has PENDING condition request {active[0]} version "
                        f"{active[1].version}; withdraw it before replacing {crq_id}.",
                        "loan_request_id",
                    )
                new_id = _allocate_id(cfg, "condition_request", now.year)
                wire = {
                    "condition_request_id": new_id,
                    "version": 1,
                    "predecessor_version": None,
                    "replaces_id": crq_id,
                    "status": "PENDING",
                    "loan_request_id": request.loan_request_id,
                    "loan_request_version": request.version,
                    "borrower_museum_id": request.borrower_museum_id,
                    "lender_museum_id": request.lender_museum_id,
                    "object_ids": objects,
                    "requested_by": due.isoformat(),
                    "requested_at": now_wire,
                }
                cfg.condition_requests.setdefault(new_id, []).append(ConditionRequestWire(**wire))

            self.config = cfg
            return wire
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive, state untouched
            return _Refusal("INTERNAL_ERROR", str(exc)).envelope()

    @tool
    def list_condition_requests(
        self,
        condition_request_id: Optional[str] = None,
        loan_request_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read produced condition requests with every wire field, the version history and computed overdue flag.

        Args:
            condition_request_id: Exact business ID to filter; omit to list all.
            loan_request_id: Only return requests supporting this loan_request_id.
            status: Filter by PENDING or WITHDRAWN on the current version; omit for either.
            current_only: When true, skip business IDs already replaced by a newer replacement ID.
            limit: Maximum business IDs to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            {"condition_requests": [{condition_request_id, current_version, is_current, overdue, versions}], "total",
            "limit", "offset"}; overdue is true when the current version is PENDING and the America/New_York date is
            past requested_by.
        """
        try:
            limit, offset = _paging(limit, offset)
        except _Refusal as exc:
            return exc.envelope()
        replaced = _replaced_set(self.config.condition_requests)
        today = self._today()
        groups = []
        for crq_id in sorted(self.config.condition_requests):
            history = sorted(self.config.condition_requests[crq_id], key=lambda item: item.version)
            if not history:
                continue
            current = history[-1]
            if condition_request_id is not None and crq_id != condition_request_id:
                continue
            if loan_request_id is not None and current.loan_request_id != loan_request_id:
                continue
            if status is not None and current.status != status:
                continue
            if current_only and crq_id in replaced:
                continue
            overdue = False
            if current.status == "PENDING":
                try:
                    overdue = today > date.fromisoformat(current.requested_by)
                except ValueError:
                    overdue = False
            groups.append(
                {
                    "condition_request_id": crq_id,
                    "current_version": current.version,
                    "is_current": crq_id not in replaced,
                    "overdue": overdue,
                    "versions": [row.model_dump() for row in history],
                }
            )
        total = len(groups)
        return {"condition_requests": groups[offset : offset + limit], "total": total, "limit": limit, "offset": offset}

    # -- condition reports -------------------------------------------------
    @tool
    def import_condition_report(
        self,
        condition_report_id: str,
        version: int,
        predecessor_version: Optional[int],
        replaces_id: Optional[str],
        status: str,
        condition_request_id: str,
        condition_request_version: int,
        lender_museum_id: str,
        object_id: str,
        observed_at: str,
        condition_grade: str,
        observation: str,
        next_review_date: str,
        issued_at: str,
    ) -> dict:
        """Receive Pinewood Conservation's versioned condition report and make the highest received version current.

        Args:
            condition_report_id: Business ID of the report, such as CRP-2026-0009.
            version: Document version, starting at 1 and incrementing by 1 per correction or VOID.
            predecessor_version: Immediately prior version of the same ID; null only at version 1.
            replaces_id: Terminal VOID condition_report_id this new ID replaces; null when not a replacement.
            status: FINAL or VOID; VOID is terminal and never usable as evidence.
            condition_request_id: Condition-request business ID this report answers.
            condition_request_version: A condition-request version Kingsport actually exported.
            lender_museum_id: Lending museum; must be KM-GB-014.
            object_id: The single catalog object assessed; must be inside that condition-request version.
            observed_at: ISO 8601 UTC observation timestamp, not before the request's requested_at.
            condition_grade: STABLE, FRAGILE or UNSTABLE.
            observation: Conservator's free-text observation.
            next_review_date: Next review calendar date, YYYY-MM-DD.
            issued_at: ISO 8601 UTC issuance timestamp, not before observed_at nor after current_time.

        Returns:
            The stored wire with exactly the condition-report keys, or an error envelope such as DUPLICATE_IMPORT,
            VERSION_CONFLICT, REPLACEMENT_REQUIRED or NOT_FOUND.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            report_id = _req_str(condition_report_id, "condition_report_id")
            ver = _req_int(version, "version", 1)
            pred = None if predecessor_version is None else _req_int(predecessor_version, "predecessor_version", 1)
            repl = _opt_str(replaces_id, "replaces_id")
            stat = _req_str(status, "status")
            if stat not in ("FINAL", "VOID"):
                raise _Refusal("INVALID_STATUS", "status must be FINAL or VOID.", "status")
            crq_id = _req_str(condition_request_id, "condition_request_id")
            crq_ver = _req_int(condition_request_version, "condition_request_version", 1)
            lender = _req_str(lender_museum_id, "lender_museum_id")
            object_id_value = _req_str(object_id, "object_id")
            observed = _req_ts(observed_at, "observed_at")
            grade = _req_str(condition_grade, "condition_grade")
            if grade not in ("STABLE", "FRAGILE", "UNSTABLE"):
                raise _Refusal(
                    "INVALID_GRADE",
                    "condition_grade must be STABLE, FRAGILE or UNSTABLE.",
                    "condition_grade",
                )
            narrative = _req_text(observation, "observation")
            review = _req_date(next_review_date, "next_review_date")
            issued = _req_ts(issued_at, "issued_at")

            wire = {
                "condition_report_id": report_id,
                "version": ver,
                "predecessor_version": pred,
                "replaces_id": repl,
                "status": stat,
                "condition_request_id": crq_id,
                "condition_request_version": crq_ver,
                "lender_museum_id": lender,
                "object_id": object_id_value,
                "observed_at": observed_at,
                "condition_grade": grade,
                "observation": narrative,
                "next_review_date": next_review_date,
                "issued_at": issued_at,
            }

            for row in cfg.condition_reports.get(report_id) or []:
                if row.version == ver:
                    if row.model_dump() == wire:
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"Condition report {report_id} version {ver} has already been received.",
                            "version",
                        )
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"Condition report {report_id} version {ver} was already received with different content; "
                        "a correction is a new version.",
                        "version",
                    )

            if ver == 1:
                if pred is not None:
                    raise _Refusal(
                        "INVALID_VERSION", "predecessor_version must be null at version 1.", "predecessor_version"
                    )
            elif pred != ver - 1:
                raise _Refusal(
                    "INVALID_VERSION",
                    f"predecessor_version must be {ver - 1} for version {ver}.",
                    "predecessor_version",
                )

            if lender != LENDER_MUSEUM_ID:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    f"lender_museum_id must be {LENDER_MUSEUM_ID}; got {lender!r}.",
                    "lender_museum_id",
                )

            crq_history = cfg.condition_requests.get(crq_id) or []
            referenced = next((row for row in crq_history if row.version == crq_ver), None)
            if referenced is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Condition request {crq_id} version {crq_ver} has not been exported by Kingsport; accepted "
                    f"versions are {sorted(row.version for row in crq_history)}.",
                    "condition_request_version",
                )
            if object_id_value not in cfg.catalog:
                raise _Refusal(
                    "UNKNOWN_OBJECT",
                    f"Object {object_id_value} is not in the lender catalog; accepted values are "
                    f"{sorted(cfg.catalog)}.",
                    "object_id",
                )
            if object_id_value not in referenced.object_ids:
                raise _Refusal(
                    "OBJECT_NOT_REQUESTED",
                    f"Object {object_id_value} is not in condition request {crq_id} version {crq_ver} "
                    f"({referenced.object_ids}).",
                    "object_id",
                )
            if observed < _rank_ts(referenced.requested_at):
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"observed_at {observed_at} is before condition request {crq_id} version {crq_ver} was issued "
                    f"({referenced.requested_at}).",
                    "observed_at",
                )
            if issued < observed:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"issued_at {issued_at} is before observed_at {observed_at}.",
                    "issued_at",
                )
            if issued > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"issued_at {issued_at} is after current_time {self.config.current_time}.",
                    "issued_at",
                )

            prior = next((row for row in (cfg.condition_reports.get(report_id) or []) if row.version == ver - 1), None)
            if ver > 1 and prior is not None:
                if prior.object_id != object_id_value:
                    raise _Refusal(
                        "REPLACEMENT_REQUIRED",
                        f"A correction keeps object_id {prior.object_id}; a wrong object requires a VOID and a "
                        "replacement report with a new condition_report_id and replaces_id.",
                        "object_id",
                    )
                if _rank_ts(prior.observed_at) != observed:
                    raise _Refusal(
                        "REPLACEMENT_REQUIRED",
                        f"A correction keeps observed_at {prior.observed_at}; a wrong observation time requires a "
                        "VOID and a replacement report with a new condition_report_id and replaces_id.",
                        "observed_at",
                    )

            if repl is not None:
                if ver != 1:
                    raise _Refusal(
                        "INVALID_REPLACEMENT",
                        "A replacement is a new business ID at version 1 with predecessor_version null.",
                        "replaces_id",
                    )
                if repl == report_id:
                    raise _Refusal(
                        "INVALID_REPLACEMENT",
                        "replaces_id must name a different, terminal condition report.",
                        "replaces_id",
                    )
                target = _current_version(cfg.condition_reports.get(repl) or [])
                if target is None:
                    raise _Refusal(
                        "INVALID_REPLACEMENT",
                        f"replaces_id {repl} is not a condition report held here.",
                        "replaces_id",
                    )
                if target.status != "VOID":
                    raise _Refusal(
                        "INVALID_REPLACEMENT",
                        f"Condition report {repl} is {target.status}, not VOID, and cannot be replaced.",
                        "replaces_id",
                    )
                if _group_replaced(cfg.condition_reports, repl):
                    raise _Refusal(
                        "ALREADY_REPLACED",
                        f"Condition report {repl} has already been replaced.",
                        "replaces_id",
                    )
                if issued < _rank_ts(target.issued_at):
                    raise _Refusal(
                        "INVALID_TIMESTAMP",
                        f"issued_at {issued_at} is before the VOID report {repl} was issued ({target.issued_at}).",
                        "issued_at",
                    )

            row = ConditionReportWire(**wire)
            history = list(cfg.condition_reports.get(report_id) or [])
            history.append(row)
            history.sort(key=lambda item: item.version)
            cfg.condition_reports[report_id] = history
            self.config = cfg
            return row.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive, state untouched
            return _Refusal("INTERNAL_ERROR", str(exc)).envelope()

    @tool
    def list_condition_reports(
        self,
        condition_report_id: Optional[str] = None,
        condition_request_id: Optional[str] = None,
        object_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read received condition reports with every wire field, the version history and the current version.

        Args:
            condition_report_id: Exact business ID to filter; omit to list all.
            condition_request_id: Only return reports whose current version answers this condition request.
            object_id: Only return reports whose current version assesses this catalog object.
            status: Filter by FINAL or VOID on the current version; omit for either.
            current_only: When true, skip business IDs already replaced by a newer replacement ID.
            limit: Maximum business IDs to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            {"condition_reports": [{condition_report_id, current_version, is_current, versions: [wire...]}], "total",
            "limit", "offset"}; a lower version received later stays in versions but is never current.
        """
        try:
            limit, offset = _paging(limit, offset)
        except _Refusal as exc:
            return exc.envelope()
        replaced = _replaced_set(self.config.condition_reports)
        groups = []
        for report_id in sorted(self.config.condition_reports):
            history = sorted(self.config.condition_reports[report_id], key=lambda item: item.version)
            if not history:
                continue
            current = history[-1]
            if condition_report_id is not None and report_id != condition_report_id:
                continue
            if condition_request_id is not None and current.condition_request_id != condition_request_id:
                continue
            if object_id is not None and current.object_id != object_id:
                continue
            if status is not None and current.status != status:
                continue
            if current_only and report_id in replaced:
                continue
            groups.append(
                {
                    "condition_report_id": report_id,
                    "current_version": current.version,
                    "is_current": report_id not in replaced,
                    "versions": [row.model_dump() for row in history],
                }
            )
        total = len(groups)
        return {"condition_reports": groups[offset : offset + limit], "total": total, "limit": limit, "offset": offset}

    # -- lending evaluations -----------------------------------------------
    @tool
    def record_lending_evaluation(
        self,
        loan_request_id: str,
        decision: Literal["APPROVED", "ON_HOLD", "DECLINED"],
        rationale: str,
    ) -> dict:
        """Record the registrar's documented lending decision over the current request and current condition evidence.

        Args:
            loan_request_id: Current loan request being evaluated; must be PENDING.
            decision: APPROVED, ON_HOLD or DECLINED; APPROVED requires a current FINAL report for every requested object.
            rationale: Required registrar explanation, stored and read back through list_lending_evaluations.

        Returns:
            The stored evaluation with evaluation_id, decision, condition_report_ids, condition_report_versions,
            evaluated_at, superseded_by and computed is_current and is_stale; the prior active evaluation for the same
            loan request is marked superseded_by the new ID.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            lr_id = _req_str(loan_request_id, "loan_request_id")
            if decision not in ("APPROVED", "ON_HOLD", "DECLINED"):
                raise _Refusal("INVALID_ARGUMENT", "decision must be APPROVED, ON_HOLD or DECLINED.", "decision")
            narrative = _req_text(rationale, "rationale")
            if not narrative.strip():
                raise _Refusal("INVALID_ARGUMENT", "rationale must be a non-empty explanation.", "rationale")

            request = _current_version(cfg.loan_requests.get(lr_id) or [])
            if request is None:
                raise _Refusal("NOT_FOUND", f"Loan request {lr_id} has not been received.", "loan_request_id")
            if request.status != "PENDING":
                raise _Refusal(
                    "LOAN_REQUEST_NOT_PENDING",
                    f"Loan request {lr_id} version {request.version} is {request.status}; only a PENDING request can "
                    "be evaluated.",
                    "loan_request_id",
                )

            _, entries, missing = _evidence(cfg, lr_id)
            if decision == "APPROVED" and missing:
                raise _Refusal(
                    "MISSING_FINAL_REPORT",
                    "APPROVED requires a current FINAL condition report for every requested object; uncovered: "
                    + ", ".join(missing)
                    + ".",
                    "decision",
                )
            report_ids = [report_id for _, report_id, _ in entries]
            versions = {report_id: version for _, report_id, version in entries}

            now = self._now()
            new_id = _allocate_id(cfg, "evaluation", now.year)
            prior = _latest_evaluation(cfg, lr_id)
            if prior is not None:
                prior.superseded_by = new_id
            row = LoanEvaluation(
                evaluation_id=new_id,
                loan_request_id=lr_id,
                loan_request_version=request.version,
                decision=decision,
                rationale=narrative,
                condition_report_ids=report_ids,
                condition_report_versions=versions,
                evaluated_at=now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                superseded_by=None,
            )
            cfg.evaluations[new_id] = row
            self.config = cfg
            return _evaluation_view(cfg, row)
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive, state untouched
            return _Refusal("INTERNAL_ERROR", str(exc)).envelope()

    @tool
    def list_lending_evaluations(
        self,
        evaluation_id: Optional[str] = None,
        loan_request_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read lending evaluations with the decision, rationale, report versions considered and computed staleness.

        Args:
            evaluation_id: Exact evaluation ID to filter; omit to list all.
            loan_request_id: Only return evaluations for this loan request.
            current_only: When true, skip evaluations already superseded by a later decision.
            limit: Maximum evaluations to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            {"evaluations": [{evaluation_id, loan_request_id, decision, rationale, condition_report_ids,
            condition_report_versions, evaluated_at, superseded_by, is_current, is_stale}], "total", "limit", "offset"};
            a stale current evaluation blocks agreement export until a new one is recorded.
        """
        try:
            limit, offset = _paging(limit, offset)
        except _Refusal as exc:
            return exc.envelope()
        rows = []
        for current_id in sorted(self.config.evaluations):
            row = self.config.evaluations[current_id]
            if evaluation_id is not None and row.evaluation_id != evaluation_id:
                continue
            if loan_request_id is not None and row.loan_request_id != loan_request_id:
                continue
            if current_only and row.superseded_by is not None:
                continue
            rows.append(_evaluation_view(self.config, row))
        total = len(rows)
        return {"evaluations": rows[offset : offset + limit], "total": total, "limit": limit, "offset": offset}

    # -- loan agreements ---------------------------------------------------
    def _agreement_basis(self, cfg: MainModel, loan_request_id: str):
        request = _current_version(cfg.loan_requests.get(loan_request_id) or [])
        if request is None:
            raise _Refusal("NOT_FOUND", f"Loan request {loan_request_id} has not been received.", "loan_request_id")
        if request.status != "PENDING":
            raise _Refusal(
                "LOAN_REQUEST_NOT_PENDING",
                f"Loan request {loan_request_id} version {request.version} is {request.status}; the current request "
                "must be PENDING to issue or amend an agreement.",
                "loan_request_id",
            )
        active, entries, missing = _evidence(cfg, loan_request_id)
        if active is None:
            raise _Refusal(
                "CONDITION_REQUEST_REQUIRED",
                f"No PENDING condition request exists for loan request {loan_request_id}; order a condition "
                "assessment first.",
                "loan_request_id",
            )
        if missing:
            raise _Refusal(
                "MISSING_FINAL_REPORT",
                "No current FINAL condition report covers object(s) "
                + ", ".join(missing)
                + f" under condition request {active[0]}.",
                "object_ids",
            )
        versions = {report_id: version for _, report_id, version in entries}
        latest = _latest_evaluation(cfg, loan_request_id)
        if latest is None or latest.decision != "APPROVED":
            raise _Refusal(
                "EVALUATION_STALE",
                f"The latest active lending evaluation for loan request {loan_request_id} is not an APPROVED "
                "decision over the current condition evidence; record a new evaluation.",
                "loan_request_id",
            )
        if dict(latest.condition_report_versions) != versions:
            raise _Refusal(
                "EVALUATION_STALE",
                f"Evaluation {latest.evaluation_id} records condition report versions "
                f"{latest.condition_report_versions} but current evidence is {versions}; record a new evaluation.",
                "loan_request_id",
            )
        insurance = 0
        for object_id in request.object_ids:
            insurance += cfg.catalog[object_id].appraised_value_usd
        basis = {
            "loan_request_id": request.loan_request_id,
            "loan_request_version": request.version,
            "exhibition_id": request.exhibition_id,
            "borrower_museum_id": request.borrower_museum_id,
            "lender_museum_id": request.lender_museum_id,
            "object_ids": list(request.object_ids),
            "condition_report_ids": [report_id for _, report_id, _ in entries],
            "insurance_required_usd": insurance,
        }
        return basis, versions, request

    def _term(self, approved_from, approved_through, request: LoanRequestWire) -> tuple:
        start = _req_date(approved_from, "approved_from")
        end = _req_date(approved_through, "approved_through")
        if start > end:
            raise _Refusal(
                "INVALID_DATE_RANGE",
                f"approved_from {approved_from} must not be after approved_through {approved_through}.",
                "approved_through",
            )
        try:
            window_start = date.fromisoformat(request.requested_from)
            window_end = date.fromisoformat(request.requested_through)
        except ValueError:  # pragma: no cover - stored wire is validated on import
            raise _Refusal("INVALID_STATE", "The referenced loan request window is not a pair of dates.", "loan_request_id")
        if start < window_start or end > window_end:
            raise _Refusal(
                "DATE_OUT_OF_WINDOW",
                f"approved_from..approved_through must fall inside the current request window "
                f"{request.requested_from}..{request.requested_through}; got {approved_from}..{approved_through}.",
                "approved_from",
            )
        return start.isoformat(), end.isoformat()

    @tool
    def export_loan_agreement(
        self,
        action: Literal["CREATE", "AMEND", "CANCEL", "REPLACE"],
        loan_agreement_id: Optional[str] = None,
        loan_request_id: Optional[str] = None,
        approved_from: Optional[str] = None,
        approved_through: Optional[str] = None,
    ) -> dict:
        """Issue, amend, cancel or replace the versioned loan agreement sent to Harborlight Museum.

        Args:
            action: CREATE (first agreement for a request), AMEND (same ID, version+1), CANCEL (terminal version+1) or
                REPLACE (new ID for a cancelled agreement). REPLACE must name the cancelled agreement's own loan
                request or a withdrawal/replacement request derived from it, and is refused with AGREEMENT_EXISTS
                when that request already holds a current ISSUED or AMENDED agreement.
            loan_agreement_id: Required for AMEND and CANCEL as the current agreement ID; for REPLACE the current
                CANCELLED agreement ID; omit for CREATE.
            loan_request_id: Required for CREATE and REPLACE; for AMEND only if it matches the existing agreement.
            approved_from: First approved loan date, YYYY-MM-DD; required for CREATE and REPLACE, optional for AMEND.
            approved_through: Last approved loan date, YYYY-MM-DD, inclusive; required for CREATE and REPLACE, optional
                for AMEND.

        Returns:
            The emitted wire with exactly the loan-agreement keys (status, loan_request_version, object_ids,
            condition_report_ids, insurance_required_usd, issued_at). Issuing and amending require a PENDING current
            request, current FINAL reports for every object and a matching APPROVED evaluation, else EVALUATION_STALE.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            now_wire = self._now_wire()
            if action not in ("CREATE", "AMEND", "CANCEL", "REPLACE"):
                raise _Refusal(
                    "INVALID_ARGUMENT", "action must be CREATE, AMEND, CANCEL or REPLACE.", "action"
                )

            wire = None
            if action == "CREATE":
                if loan_agreement_id is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "CREATE omits loan_agreement_id; a new LA-YYYY-NNNN is allocated.",
                        "loan_agreement_id",
                    )
                lr_id = _req_str(loan_request_id, "loan_request_id")
                for existing_id, history in cfg.loan_agreements.items():
                    if any(row.loan_request_id == lr_id for row in history):
                        raise _Refusal(
                            "AGREEMENT_EXISTS",
                            f"Loan request {lr_id} already has loan agreement {existing_id}; amend, cancel or "
                            "replace it instead of creating another.",
                            "loan_request_id",
                        )
                basis, versions, request = self._agreement_basis(cfg, lr_id)
                start, end = self._term(approved_from, approved_through, request)
                new_id = _allocate_id(cfg, "loan_agreement", self._now().year)
                wire = {
                    "loan_agreement_id": new_id,
                    "version": 1,
                    "predecessor_version": None,
                    "replaces_id": None,
                    "status": "ISSUED",
                    "loan_request_id": basis["loan_request_id"],
                    "loan_request_version": basis["loan_request_version"],
                    "exhibition_id": basis["exhibition_id"],
                    "borrower_museum_id": basis["borrower_museum_id"],
                    "lender_museum_id": basis["lender_museum_id"],
                    "object_ids": basis["object_ids"],
                    "approved_from": start,
                    "approved_through": end,
                    "condition_report_ids": basis["condition_report_ids"],
                    "insurance_required_usd": basis["insurance_required_usd"],
                    "issued_at": now_wire,
                }
                row = LoanAgreementWire(**wire, condition_report_versions=versions)
                cfg.loan_agreements.setdefault(new_id, []).append(row)

            elif action == "AMEND":
                la_id = _req_str(loan_agreement_id, "loan_agreement_id")
                history = cfg.loan_agreements.get(la_id)
                if not history:
                    raise _Refusal(
                        "NOT_FOUND", f"Loan agreement {la_id} has not been issued.", "loan_agreement_id"
                    )
                current = _current_version(history)
                if current.status not in ("ISSUED", "AMENDED"):
                    raise _Refusal(
                        "REPLACEMENT_REQUIRED",
                        f"Loan agreement {la_id} version {current.version} is {current.status} and terminal; issue a "
                        "replacement with a new loan_agreement_id and replaces_id instead.",
                        "loan_agreement_id",
                    )
                lr_id = current.loan_request_id
                if loan_request_id is not None:
                    supplied = _req_str(loan_request_id, "loan_request_id")
                    if supplied != lr_id:
                        raise _Refusal(
                            "REPLACEMENT_REQUIRED",
                            f"An amendment keeps loan_request_id {lr_id}; changing the loan-request identity "
                            "requires cancellation and a replacement with a new ID.",
                            "loan_request_id",
                        )
                basis, versions, request = self._agreement_basis(cfg, lr_id)
                if list(basis["object_ids"]) != list(current.object_ids):
                    raise _Refusal(
                        "REPLACEMENT_REQUIRED",
                        f"The current request's object set {basis['object_ids']} differs from agreement object set "
                        f"{list(current.object_ids)}; cancel and issue a replacement with a new ID.",
                        "loan_request_id",
                    )
                start_value = approved_from if approved_from is not None else current.approved_from
                end_value = approved_through if approved_through is not None else current.approved_through
                start, end = self._term(start_value, end_value, request)
                wire = {
                    "loan_agreement_id": la_id,
                    "version": current.version + 1,
                    "predecessor_version": current.version,
                    "replaces_id": None,
                    "status": "AMENDED",
                    "loan_request_id": basis["loan_request_id"],
                    "loan_request_version": basis["loan_request_version"],
                    "exhibition_id": basis["exhibition_id"],
                    "borrower_museum_id": basis["borrower_museum_id"],
                    "lender_museum_id": basis["lender_museum_id"],
                    "object_ids": basis["object_ids"],
                    "approved_from": start,
                    "approved_through": end,
                    "condition_report_ids": basis["condition_report_ids"],
                    "insurance_required_usd": basis["insurance_required_usd"],
                    "issued_at": now_wire,
                }
                row = LoanAgreementWire(**wire, condition_report_versions=versions)
                history.append(row)
                history.sort(key=lambda item: item.version)

            elif action == "CANCEL":
                la_id = _req_str(loan_agreement_id, "loan_agreement_id")
                for name, value in (
                    ("loan_request_id", loan_request_id),
                    ("approved_from", approved_from),
                    ("approved_through", approved_through),
                ):
                    if value is not None:
                        raise _Refusal(
                            "INVALID_ARGUMENT",
                            f"CANCEL takes only loan_agreement_id; {name} must be omitted.",
                            name,
                        )
                history = cfg.loan_agreements.get(la_id)
                if not history:
                    raise _Refusal(
                        "NOT_FOUND", f"Loan agreement {la_id} has not been issued.", "loan_agreement_id"
                    )
                current = _current_version(history)
                if current.status not in ("ISSUED", "AMENDED"):
                    raise _Refusal(
                        "TERMINAL_DOCUMENT",
                        f"Loan agreement {la_id} version {current.version} is already {current.status}; nothing to "
                        "cancel.",
                        "loan_agreement_id",
                    )
                wire = {
                    "loan_agreement_id": la_id,
                    "version": current.version + 1,
                    "predecessor_version": current.version,
                    "replaces_id": None,
                    "status": "CANCELLED",
                    "loan_request_id": current.loan_request_id,
                    "loan_request_version": current.loan_request_version,
                    "exhibition_id": current.exhibition_id,
                    "borrower_museum_id": current.borrower_museum_id,
                    "lender_museum_id": current.lender_museum_id,
                    "object_ids": list(current.object_ids),
                    "approved_from": current.approved_from,
                    "approved_through": current.approved_through,
                    "condition_report_ids": list(current.condition_report_ids),
                    "insurance_required_usd": current.insurance_required_usd,
                    "issued_at": now_wire,
                }
                row = LoanAgreementWire(**wire, condition_report_versions=dict(current.condition_report_versions))
                history.append(row)
                history.sort(key=lambda item: item.version)

            else:  # REPLACE
                la_id = _req_str(loan_agreement_id, "loan_agreement_id")
                history = cfg.loan_agreements.get(la_id)
                if not history:
                    raise _Refusal(
                        "NOT_FOUND", f"Loan agreement {la_id} has not been issued.", "loan_agreement_id"
                    )
                current = _current_version(history)
                if current.status != "CANCELLED":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"Loan agreement {la_id} version {current.version} is {current.status}; only a CANCELLED "
                        "agreement can be replaced.",
                        "loan_agreement_id",
                    )
                if _group_replaced(cfg.loan_agreements, la_id):
                    raise _Refusal(
                        "ALREADY_REPLACED",
                        f"Loan agreement {la_id} has already been replaced.",
                        "loan_agreement_id",
                    )
                lr_id = _req_str(loan_request_id, "loan_request_id")
                if lr_id != current.loan_request_id and not _request_replaces(
                    cfg, lr_id, current.loan_request_id
                ):
                    raise _Refusal(
                        "REPLACEMENT_REQUIRED",
                        f"Loan agreement {la_id} authorizes loan request {current.loan_request_id}; a replacement "
                        f"must name that request or a withdrawal/replacement request derived from it, not {lr_id}.",
                        "loan_request_id",
                    )
                for other_id, other_history in cfg.loan_agreements.items():
                    if other_id == la_id:
                        continue
                    other_current = _current_version(other_history)
                    if other_current is None or other_current.loan_request_id != lr_id:
                        continue
                    if other_current.status in ("ISSUED", "AMENDED"):
                        raise _Refusal(
                            "AGREEMENT_EXISTS",
                            f"Loan request {lr_id} already has current loan agreement {other_id} version "
                            f"{other_current.version} ({other_current.status}); cancel it before replacing {la_id}.",
                            "loan_request_id",
                        )
                basis, versions, request = self._agreement_basis(cfg, lr_id)
                start, end = self._term(approved_from, approved_through, request)
                new_id = _allocate_id(cfg, "loan_agreement", self._now().year)
                wire = {
                    "loan_agreement_id": new_id,
                    "version": 1,
                    "predecessor_version": None,
                    "replaces_id": la_id,
                    "status": "ISSUED",
                    "loan_request_id": basis["loan_request_id"],
                    "loan_request_version": basis["loan_request_version"],
                    "exhibition_id": basis["exhibition_id"],
                    "borrower_museum_id": basis["borrower_museum_id"],
                    "lender_museum_id": basis["lender_museum_id"],
                    "object_ids": basis["object_ids"],
                    "approved_from": start,
                    "approved_through": end,
                    "condition_report_ids": basis["condition_report_ids"],
                    "insurance_required_usd": basis["insurance_required_usd"],
                    "issued_at": now_wire,
                }
                row = LoanAgreementWire(**wire, condition_report_versions=versions)
                cfg.loan_agreements.setdefault(new_id, []).append(row)

            self.config = cfg
            return wire
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive, state untouched
            return _Refusal("INTERNAL_ERROR", str(exc)).envelope()

    @tool
    def list_loan_agreements(
        self,
        loan_agreement_id: Optional[str] = None,
        loan_request_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read produced loan agreements with every wire field, the version history and computed evidence staleness.

        Args:
            loan_agreement_id: Exact business ID to filter; omit to list all.
            loan_request_id: Only return agreements for this loan request.
            status: Filter by ISSUED, AMENDED or CANCELLED on the current version; omit for any.
            current_only: When true, skip business IDs already replaced by a newer replacement ID.
            limit: Maximum business IDs to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            {"loan_agreements": [{loan_agreement_id, current_version, is_current, condition_evidence_stale, versions}],
            "total", "limit", "offset"}; condition_evidence_stale is true when a relied-on report is no longer the
            current FINAL report under the current condition request.
        """
        try:
            limit, offset = _paging(limit, offset)
        except _Refusal as exc:
            return exc.envelope()
        replaced = _replaced_set(self.config.loan_agreements)
        groups = []
        for la_id in sorted(self.config.loan_agreements):
            history = sorted(self.config.loan_agreements[la_id], key=lambda item: item.version)
            if not history:
                continue
            current = history[-1]
            if loan_agreement_id is not None and la_id != loan_agreement_id:
                continue
            if loan_request_id is not None and current.loan_request_id != loan_request_id:
                continue
            if status is not None and current.status != status:
                continue
            if current_only and la_id in replaced:
                continue
            groups.append(
                {
                    "loan_agreement_id": la_id,
                    "current_version": current.version,
                    "is_current": la_id not in replaced,
                    "condition_evidence_stale": _agreement_stale(self.config, current),
                    "versions": [_agreement_wire(row) for row in history],
                }
            )
        total = len(groups)
        return {"loan_agreements": groups[offset : offset + limit], "total": total, "limit": limit, "offset": offset}

    # -- reference data ----------------------------------------------------
    @tool
    def list_catalog_objects(
        self,
        object_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read Kingsport's loanable object catalog with appraised values and lender identity.

        Args:
            object_id: Exact catalog object ID to filter; omit to list the whole catalog.
            limit: Maximum objects to return; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            {"objects": [{object_id, title, object_date, medium, dimensions, accession_number, lender_museum_id,
            appraised_value_usd}], "total", "limit", "offset"}; USD values are whole integers, never rounded.
        """
        try:
            limit, offset = _paging(limit, offset)
        except _Refusal as exc:
            return exc.envelope()
        rows = []
        for current_id in sorted(self.config.catalog):
            row = self.config.catalog[current_id]
            if object_id is not None and row.object_id != object_id:
                continue
            rows.append(row.model_dump())
        total = len(rows)
        return {"objects": rows[offset : offset + limit], "total": total, "limit": limit, "offset": offset}


DATABASE_SCHEMA = [
    Museum,
    Site,
    CatalogObject,
    LoanRequestWire,
    ConditionRequestWire,
    ConditionReportWire,
    LoanEvaluation,
    LoanAgreementWire,
    MainModel,
]

TOOL_CLASS = KingsportMuseum
