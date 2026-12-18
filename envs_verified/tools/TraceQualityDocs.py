"""TraceQualityDocs: document-control workspace for Northfield Foods' Dock 4 cold warehouse.

The document control specialist opens supplier quality reports by exact reference, reads the
immutable revision history, resolves the revision that was effective as of a stated receipt
date, and records an inspectable lot snapshot for downstream testing and recall work.
"""

from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

TIME_ZONE_NAME = "America/Chicago"
_FALLBACK_TZ = timezone(timedelta(hours=-5), "CDT")

ProductFamily = Literal["cultured dairy", "cheese", "fluid milk", "butter"]
RevisionStatus = Literal["effective", "superseded", "withdrawn"]
ResolutionState = Literal["active", "superseded"]

PRODUCT_FAMILIES: List[str] = ["cultured dairy", "cheese", "fluid milk", "butter"]
REVISION_STATUSES: List[str] = ["effective", "superseded", "withdrawn"]
RESOLUTION_STATES: List[str] = ["active", "superseded"]
DOC_CONTROL_OPERATOR = "Document Control Specialist"
SEARCH_LIMIT = 25
SEARCH_MAX_SPAN_DAYS = 31
WILDCARD_CHARS = ("*", "?", "%")

SELECTION_RULE = (
    "The effective revision is the one whose interval [effective_date 00:00 America/Chicago, "
    "effective_to_date 00:00 America/Chicago) contains as_of_date; status and corroborating "
    "values never override date selection."
)


# --------------------------------------------------------------------------- helpers


def _tz(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except Exception:
        return _FALLBACK_TZ


def _parse_instant(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_FALLBACK_TZ)
    return dt


def _local_now_at(current_time: str, zone: str) -> datetime:
    return _parse_instant(current_time).astimezone(_tz(zone))


def _parse_business_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _stored_date(value: Optional[str]) -> Optional[date]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _has_wildcard(text: str) -> bool:
    return any(ch in text for ch in WILDCARD_CHARS)


def _norm_reference(value: str) -> str:
    return value.strip().upper()


def _norm_site(value: str) -> str:
    return value.strip().upper()


def _norm_line(value: str) -> str:
    text = value.strip().upper()
    if text.startswith("LINE"):
        text = text[4:].strip()
    elif len(text) > 1 and text.startswith("L"):
        text = text[1:].strip()
    return text


# --------------------------------------------------------------------------- schema


class QualityReportRevision(BaseModel):
    """One immutable revision of a supplier quality report; carries lot identity and standing."""

    revision_number: int = Field(ge=1, description="1-based revision number within the report.")
    status: RevisionStatus = Field(description="effective, superseded or withdrawn.")
    effective_date: str = Field(description="Inclusive interval start, YYYY-MM-DD America/Chicago.")
    effective_to_date: Optional[str] = Field(
        default=None, description="Exclusive interval end, or null while open ended."
    )
    supersedes_revision_number: Optional[int] = Field(default=None)
    superseded_by_revision_number: Optional[int] = Field(default=None)
    withdrawn_at: Optional[str] = Field(default=None)
    withdrawal_reason: Optional[str] = Field(default=None)
    lot_code: str = Field(description="Supplier traceability lot code released by this revision.")
    production_date: str = Field(description="Lot production date, YYYY-MM-DD.")
    best_before_date: str = Field(description="Best-before business date, YYYY-MM-DD.")
    packing_line: str = Field(description="Packing line as printed, for example '3'.")
    case_allocation: int = Field(ge=1, description="Cases of this lot released under this revision.")
    qa_signed_by: Optional[str] = Field(default=None)
    qa_signed_role: Optional[str] = Field(default=None)
    qa_signed_at: Optional[str] = Field(default=None)


class QualityReport(BaseModel):
    """Supplier-origin quality document header with its immutable revision history."""

    document_reference: str = Field(description="Exact key printed on the report.")
    title: str = Field(description="Printed report title.")
    product_description: str = Field(description="Product as printed on the report.")
    product_family: ProductFamily = Field(description="Closed search-filter family.")
    supplier_legal_name_as_printed: str = Field(description="Supplier name as printed on the document.")
    supplier_site_code_as_printed: str = Field(description="Facility site code as printed on the document.")
    report_prepared_date: str = Field(description="Original report date, YYYY-MM-DD America/Chicago.")
    revisions: List[QualityReportRevision] = Field(description="Revisions ordered ascending by number.")


class EffectiveRevisionResolution(BaseModel):
    """Recorded determination that one revision governs one case as of one date."""

    resolution_id: str = Field(description="Local identifier RES-{yyyyMMdd}-{NNNN}.")
    case_reference: str = Field(description="Opaque upstream case handle, recorded verbatim.")
    receipt_reference: str = Field(description="Opaque upstream receipt reference, recorded verbatim.")
    document_reference: str = Field(description="Quality report used for the determination.")
    as_of_date: str = Field(description="Business date used to select the revision, YYYY-MM-DD.")
    revision_number: int = Field(ge=1, description="Revision selected and validated at record time.")
    lot_code: str = Field(description="Frozen lot code snapshot.")
    product_description: str = Field(description="Frozen product snapshot.")
    production_date: str = Field(description="Frozen production date snapshot.")
    best_before_date: str = Field(description="Frozen best-before snapshot.")
    packing_line: str = Field(description="Frozen packing line snapshot.")
    case_allocation: int = Field(ge=1, description="Frozen released-case snapshot.")
    expected_case_count: int = Field(ge=0, description="Receipt case count supplied and corroborated.")
    expected_packing_line: str = Field(description="Receipt packing line supplied and corroborated.")
    expected_supplier_site_code: str = Field(description="Receipt-confirmed gate site code supplied.")
    corroboration: Literal["matched"] = Field(default="matched", description="Always matched on a record.")
    state: ResolutionState = Field(description="active or superseded.")
    supersedes_resolution_id: Optional[str] = Field(default=None)
    superseded_by_resolution_id: Optional[str] = Field(default=None)
    resolved_by: str = Field(default=DOC_CONTROL_OPERATOR)
    resolved_at: str = Field(description="Creation timestamp in America/Chicago with its UTC offset.")
    note: Optional[str] = Field(default=None)


def _rev(
    number: int,
    status: str,
    start: str,
    end: Optional[str],
    lot: str,
    produced: str,
    best_before: str,
    line: str,
    cases: int,
    signed_at: str,
    supersedes: Optional[int] = None,
    superseded_by: Optional[int] = None,
    withdrawn_at: Optional[str] = None,
    withdrawal_reason: Optional[str] = None,
) -> QualityReportRevision:
    return QualityReportRevision(
        revision_number=number,
        status=status,
        effective_date=start,
        effective_to_date=end,
        supersedes_revision_number=supersedes,
        superseded_by_revision_number=superseded_by,
        withdrawn_at=withdrawn_at,
        withdrawal_reason=withdrawal_reason,
        lot_code=lot,
        production_date=produced,
        best_before_date=best_before,
        packing_line=line,
        case_allocation=cases,
        qa_signed_by="Dana Whitfield" if lot.startswith("HM") else "Priya Raman",
        qa_signed_role="Supplier QA Manager",
        qa_signed_at=signed_at,
    )


def _opening_reports() -> Dict[str, QualityReport]:
    reports = [
        QualityReport(
            document_reference="QDR-2026-0618-HM-04",
            title="Supplier Quality Report - Greek Yogurt Whole Milk 5.3 oz",
            product_description="Greek yogurt whole milk 5.3 oz cup 12/case",
            product_family="cultured dairy",
            supplier_legal_name_as_printed="Highmoor Creamery",
            supplier_site_code_as_printed="MW-D-2214",
            report_prepared_date="2026-06-18",
            revisions=[
                _rev(
                    1,
                    "superseded",
                    "2026-06-18",
                    "2026-06-25",
                    "HM-2606-118",
                    "2026-06-17",
                    "2026-07-15",
                    "2",
                    180,
                    "2026-06-17T15:05:00-05:00",
                    superseded_by=2,
                ),
                _rev(
                    2,
                    "effective",
                    "2026-06-25",
                    None,
                    "HM-2606-181",
                    "2026-06-24",
                    "2026-07-22",
                    "3",
                    240,
                    "2026-06-24T14:20:00-05:00",
                    supersedes=1,
                ),
            ],
        ),
        QualityReport(
            document_reference="QDR-2026-0618-HC-02",
            title="Supplier Quality Report - Buttermilk 1 qt",
            product_description="Buttermilk 1 qt",
            product_family="cultured dairy",
            supplier_legal_name_as_printed="Highmoor Creamery Co-operative",
            supplier_site_code_as_printed="MW-D-3390",
            report_prepared_date="2026-06-18",
            revisions=[
                _rev(
                    1,
                    "effective",
                    "2026-06-20",
                    None,
                    "HC-2606-090",
                    "2026-06-19",
                    "2026-07-10",
                    "1",
                    96,
                    "2026-06-19T11:40:00-05:00",
                )
            ],
        ),
        QualityReport(
            document_reference="QDR-2026-0709-HM-02",
            title="Supplier Quality Report - Sour Cream 16 oz",
            product_description="Sour cream 16 oz",
            product_family="cultured dairy",
            supplier_legal_name_as_printed="Highmoor Creamery",
            supplier_site_code_as_printed="MW-D-2214",
            report_prepared_date="2026-07-09",
            revisions=[
                _rev(
                    1,
                    "withdrawn",
                    "2026-07-09",
                    "2026-07-10",
                    "HM-2607-204",
                    "2026-07-08",
                    "2026-07-30",
                    "1",
                    120,
                    "2026-07-08T16:10:00-05:00",
                    superseded_by=2,
                    withdrawn_at="2026-07-10T08:15:00-05:00",
                    withdrawal_reason="best-before date transcribed from the prior run",
                ),
                _rev(
                    2,
                    "effective",
                    "2026-07-11",
                    None,
                    "HM-2607-204",
                    "2026-07-08",
                    "2026-08-05",
                    "1",
                    120,
                    "2026-07-10T09:30:00-05:00",
                    supersedes=1,
                ),
            ],
        ),
        QualityReport(
            document_reference="QDR-2026-0714-CV-03",
            title="Supplier Quality Report - Cottage Cheese 24 oz",
            product_description="Cottage cheese 24 oz",
            product_family="cultured dairy",
            supplier_legal_name_as_printed="Cedar Valley Creamery",
            supplier_site_code_as_printed="MW-D-1877",
            report_prepared_date="2026-07-14",
            revisions=[
                _rev(
                    1,
                    "effective",
                    "2026-07-14",
                    None,
                    "CV-2607-332",
                    "2026-07-13",
                    "2026-07-28",
                    "2",
                    150,
                    "2026-07-13T13:05:00-05:00",
                )
            ],
        ),
    ]
    return {report.document_reference: report for report in reports}


class TraceQualityDocsModel(BaseModel):
    """Complete state of the TraceQualityDocs member."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00")
    time_zone: str = Field(default=TIME_ZONE_NAME)
    reports: Dict[str, QualityReport] = Field(default_factory=_opening_reports)
    resolutions: Dict[str, EffectiveRevisionResolution] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": ["/reports"],
    "advance": [],
    "protected": ["/reports/*/document_reference", "/resolutions", "/current_time"],
    "collections": {"/reports": {"key": "document_reference"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Pure domain checks for Seed/Advance edits of TraceQualityDocs state."""
    reports = after.get("reports") or {}
    resolutions = after.get("resolutions") or {}

    for key, report in reports.items():
        reference = report.get("document_reference")
        if key != reference:
            raise ValueError(
                f"reports['{key}'].document_reference is {reference!r}; a report row must be stored "
                f"under its document_reference, so use key {reference!r}."
            )
        revisions = report.get("revisions") or []
        if not revisions:
            raise ValueError(
                f"reports['{key}'].revisions is empty; a quality report needs at least one revision."
            )
        by_number = {}
        for revision in revisions:
            number = revision.get("revision_number")
            if number in by_number:
                raise ValueError(
                    f"reports['{key}'].revisions has two rows with revision_number {number!r}; "
                    f"each revision number must be unique within its report."
                )
            by_number[number] = revision
        for number, revision in by_number.items():
            status = revision.get("status")
            if status not in REVISION_STATUSES:
                raise ValueError(
                    f"reports['{key}'].revisions[{number}].status is {status!r}; accepted values are "
                    f"{', '.join(REVISION_STATUSES)}."
                )
            if status == "effective" and revision.get("effective_to_date") is not None:
                raise ValueError(
                    f"reports['{key}'].revisions[{number}].effective_to_date is "
                    f"{revision.get('effective_to_date')!r}; an effective revision must leave it null."
                )
            if status == "superseded":
                if revision.get("effective_to_date") is None:
                    raise ValueError(
                        f"reports['{key}'].revisions[{number}].effective_to_date is null; a superseded "
                        f"revision must carry the successor's effective date as its exclusive end."
                    )
                successor = revision.get("superseded_by_revision_number")
                if successor not in by_number:
                    raise ValueError(
                        f"reports['{key}'].revisions[{number}].superseded_by_revision_number is "
                        f"{successor!r}; it must name a revision of the same report "
                        f"(one of {sorted(by_number)})."
                    )
            if status == "withdrawn" and (
                not revision.get("withdrawn_at") or not revision.get("withdrawal_reason")
            ):
                raise ValueError(
                    f"reports['{key}'].revisions[{number}] is withdrawn but withdrawn_at/"
                    f"withdrawal_reason is missing; record both or use status 'effective'."
                )

    active_by_case: Dict[str, str] = {}
    for key, resolution in resolutions.items():
        if key != resolution.get("resolution_id"):
            raise ValueError(
                f"resolutions['{key}'].resolution_id is {resolution.get('resolution_id')!r}; "
                f"store the row under its resolution_id."
            )
        reference = resolution.get("document_reference")
        report = reports.get(reference)
        if report is None:
            raise ValueError(
                f"resolutions['{key}'].document_reference is {reference!r}; it must name an existing "
                f"report (one of {sorted(reports)})."
            )
        numbers = [rev.get("revision_number") for rev in report.get("revisions") or []]
        if resolution.get("revision_number") not in numbers:
            raise ValueError(
                f"resolutions['{key}'].revision_number is {resolution.get('revision_number')!r}; "
                f"report {reference} has revisions {sorted(numbers)}."
            )
        frozen_revision = None
        for candidate in report.get("revisions") or []:
            if candidate.get("revision_number") == resolution.get("revision_number"):
                frozen_revision = candidate
                break
        if frozen_revision is not None:
            for field in (
                "lot_code",
                "production_date",
                "best_before_date",
                "packing_line",
                "case_allocation",
            ):
                if resolution.get(field) != frozen_revision.get(field):
                    raise ValueError(
                        f"resolutions['{key}'].{field} is {resolution.get(field)!r} but report "
                        f"{reference} revision {resolution.get('revision_number')} carries "
                        f"{frozen_revision.get(field)!r}; a recorded snapshot must keep the lot facts "
                        f"of the revision it named."
                    )
            if resolution.get("product_description") != report.get("product_description"):
                raise ValueError(
                    f"resolutions['{key}'].product_description is "
                    f"{resolution.get('product_description')!r} but report {reference} prints "
                    f"{report.get('product_description')!r}; keep the frozen product copy in step "
                    f"with the report it came from."
                )
        state = resolution.get("state")
        if state not in RESOLUTION_STATES:
            raise ValueError(
                f"resolutions['{key}'].state is {state!r}; accepted values are "
                f"{', '.join(RESOLUTION_STATES)}."
            )
        if state == "active":
            case = resolution.get("case_reference")
            if case in active_by_case:
                raise ValueError(
                    f"resolutions['{key}'] and resolutions['{active_by_case[case]}'] are both active for "
                    f"case_reference {case!r}; only one active resolution per case is allowed - supersede "
                    f"the earlier row instead."
                )
            active_by_case[case] = key
        previous = resolution.get("supersedes_resolution_id")
        if previous is not None:
            if previous not in resolutions:
                raise ValueError(
                    f"resolutions['{key}'].supersedes_resolution_id is {previous!r}; it must name an "
                    f"existing resolution (one of {sorted(resolutions)})."
                )
            back_link = resolutions[previous].get("superseded_by_resolution_id")
            if back_link != key:
                raise ValueError(
                    f"resolutions['{previous}'].superseded_by_resolution_id is {back_link!r}; it must be "
                    f"{key!r} so the supersession link is recorded in both directions."
                )


class TraceQualityDocs:
    """Document-control workspace for Northfield Foods' Dock 4 cold warehouse."""

    def __init__(self, config: dict):
        self.config = TraceQualityDocsModel(**config)

    # ---------------------------------------------------------------- core helpers
    def _local_now(self) -> datetime:
        return _local_now_at(self.config.current_time, self.config.time_zone)

    def _local_today(self) -> date:
        return self._local_now().date()

    def _report(self, document_reference: str) -> Optional[QualityReport]:
        return self.config.reports.get(_norm_reference(document_reference))

    @staticmethod
    def _sorted_revisions(report: QualityReport) -> List[QualityReportRevision]:
        return sorted(report.revisions, key=lambda item: item.revision_number)

    @staticmethod
    def _revision(report: QualityReport, number: int) -> Optional[QualityReportRevision]:
        for revision in report.revisions:
            if revision.revision_number == number:
                return revision
        return None

    @staticmethod
    def _covers(revision: QualityReportRevision, as_of: date) -> bool:
        start = _stored_date(revision.effective_date)
        if start is None or as_of < start:
            return False
        if revision.effective_to_date is None:
            return True
        end = _stored_date(revision.effective_to_date)
        if end is None:
            return True
        return as_of < end

    def _current_effective(self, report: QualityReport) -> Optional[QualityReportRevision]:
        today = self._local_today()
        best: Optional[QualityReportRevision] = None
        for revision in self._sorted_revisions(report):
            if revision.status != "effective" or not self._covers(revision, today):
                continue
            if best is None or revision.revision_number > best.revision_number:
                best = revision
        return best

    @staticmethod
    def _refusal(code: str, message: str, field: str) -> dict:
        return {"success": False, "error": {"code": code, "message": message, "field": field}}

    def _revision_standing(self, revision: QualityReportRevision) -> tuple:
        if revision.status == "effective" and self._covers(revision, self._local_today()):
            return True, None
        if revision.status == "superseded":
            return False, (
                f"Superseded by revision {revision.superseded_by_revision_number} effective "
                f"{revision.effective_to_date}; readable for audit only."
            )
        if revision.status == "withdrawn":
            return False, (
                f"Withdrawn {revision.withdrawn_at or 'at an unrecorded time'}: "
                f"{revision.withdrawal_reason or 'no reason recorded'}; readable for audit only."
            )
        return False, f"Not yet in force; effective from {revision.effective_date}."

    @staticmethod
    def _report_header(report: QualityReport) -> dict:
        return {
            "document_reference": report.document_reference,
            "title": report.title,
            "product_description": report.product_description,
            "product_family": report.product_family,
            "supplier_legal_name_as_printed": report.supplier_legal_name_as_printed,
            "supplier_site_code_as_printed": report.supplier_site_code_as_printed,
            "report_prepared_date": report.report_prepared_date,
        }

    @staticmethod
    def _revision_summary(revision: QualityReportRevision) -> dict:
        return {
            "revision_number": revision.revision_number,
            "status": revision.status,
            "effective_date": revision.effective_date,
            "effective_to_date": revision.effective_to_date,
            "lot_code": revision.lot_code,
            "superseded_by_revision_number": revision.superseded_by_revision_number,
            "withdrawn_at": revision.withdrawn_at,
            "withdrawal_reason": revision.withdrawal_reason,
        }

    def _revision_detail(self, revision: QualityReportRevision) -> dict:
        usable, reason = self._revision_standing(revision)
        detail = self._revision_summary(revision)
        detail.update(
            {
                "supersedes_revision_number": revision.supersedes_revision_number,
                "production_date": revision.production_date,
                "best_before_date": revision.best_before_date,
                "packing_line": revision.packing_line,
                "case_allocation": revision.case_allocation,
                "qa_signed_by": revision.qa_signed_by,
                "qa_signed_role": revision.qa_signed_role,
                "qa_signed_at": revision.qa_signed_at,
                "usable_for_current_delivery": usable,
                "audit_only_reason": reason,
            }
        )
        return detail

    def _resolution_view(self, resolution: EffectiveRevisionResolution) -> dict:
        report = self.config.reports.get(resolution.document_reference)
        current = self._current_effective(report) if report is not None else None
        revision = self._revision(report, resolution.revision_number) if report is not None else None
        snapshot_status = revision.status if revision is not None else None
        current_number = current.revision_number if current is not None else None
        stale = current_number is not None and current_number > resolution.revision_number
        usable = resolution.state == "active" and snapshot_status != "withdrawn"
        view = {
            "resolution_id": resolution.resolution_id,
            "case_reference": resolution.case_reference,
            "receipt_reference": resolution.receipt_reference,
            "document_reference": resolution.document_reference,
            "as_of_date": resolution.as_of_date,
            "revision_number": resolution.revision_number,
            "lot_code": resolution.lot_code,
            "product_description": resolution.product_description,
            "production_date": resolution.production_date,
            "best_before_date": resolution.best_before_date,
            "packing_line": resolution.packing_line,
            "case_allocation": resolution.case_allocation,
            "expected_case_count": resolution.expected_case_count,
            "expected_packing_line": resolution.expected_packing_line,
            "expected_supplier_site_code": resolution.expected_supplier_site_code,
            "corroboration": resolution.corroboration,
            "state": resolution.state,
            "supersedes_resolution_id": resolution.supersedes_resolution_id,
            "superseded_by_resolution_id": resolution.superseded_by_resolution_id,
            "resolved_by": resolution.resolved_by,
            "resolved_at": resolution.resolved_at,
            "note": resolution.note,
            "current_effective_revision_number": current_number,
            "snapshot_revision_status": snapshot_status,
            "stale": stale,
            "usable_for_current_delivery": usable,
        }
        return view

    # --------------------------------------------------------------------- tools
    @tool
    def open_quality_report(self, document_reference: str) -> dict:
        """Open one supplier quality report by the exact reference attached to the receipt.

        Read-only. Surrounding whitespace is ignored and ASCII case is normalized; blank,
        wildcard, partial and unknown references all return the same report_not_found refusal
        without pointing at any other report. Every revision of the held report is returned in
        ascending revision number, superseded and withdrawn ones included, so the specialist can
        see which revision is current and which may only be read for audit.

        Args:
            document_reference: Exact reference printed on the report and attached to the
                receipt, for example QDR-2026-0618-HM-04. No wildcard or partial match is
                accepted.

        Returns:
            Dict with `report` (header plus revision_count, current_effective_revision_number and
            recorded_resolution_count) and `revisions`, one summary row per revision carrying
            status, effective interval, lot_code and supersede/withdrawal markers.
        """
        if (
            not isinstance(document_reference, str)
            or not document_reference.strip()
            or _has_wildcard(document_reference)
        ):
            return self._refusal(
                "report_not_found",
                "No quality report matches that exact reference.",
                "document_reference",
            )
        report = self._report(document_reference)
        if report is None:
            return self._refusal(
                "report_not_found",
                "No quality report matches that exact reference.",
                "document_reference",
            )
        current = self._current_effective(report)
        header = self._report_header(report)
        header["revision_count"] = len(report.revisions)
        header["current_effective_revision_number"] = current.revision_number if current else None
        header["recorded_resolution_count"] = sum(
            1
            for resolution in self.config.resolutions.values()
            if resolution.document_reference == report.document_reference
        )
        return {
            "success": True,
            "report": header,
            "revisions": [self._revision_summary(rev) for rev in self._sorted_revisions(report)],
        }

    @tool
    def get_report_revision(self, document_reference: str, revision_number: int) -> dict:
        """Read one revision of a held report in full, including superseded and withdrawn ones.

        Read-only. The revision is returned with its lot identity, effective interval, QA sign-off,
        supersede and withdrawal links, plus a standing banner: usable_for_current_delivery is true
        only for a revision that is effective and in force today, and audit_only_reason explains a
        supersession or withdrawal when it is not.

        Args:
            document_reference: Exact quality-report reference from TraceWaybills; surrounding
                whitespace is ignored and ASCII case is normalized.
            revision_number: 1-based revision number taken from open_quality_report rows; this is
                not the trailing -NN sequence of the document reference.

        Returns:
            Dict with the `report` header and the full `revision`, including lot_code,
            production_date, best_before_date, packing_line, case_allocation and the audit standing
            banner usable_for_current_delivery / audit_only_reason.
        """
        if (
            not isinstance(document_reference, str)
            or not document_reference.strip()
            or _has_wildcard(document_reference)
        ):
            return self._refusal(
                "report_not_found",
                "No quality report matches that exact reference.",
                "document_reference",
            )
        report = self._report(document_reference)
        if report is None:
            return self._refusal(
                "report_not_found",
                "No quality report matches that exact reference.",
                "document_reference",
            )
        if (
            isinstance(revision_number, bool)
            or not isinstance(revision_number, int)
            or revision_number < 1
        ):
            return self._refusal(
                "revision_not_found",
                "No revision matches that report and revision number.",
                "revision_number",
            )
        revision = self._revision(report, revision_number)
        if revision is None:
            return self._refusal(
                "revision_not_found",
                "No revision matches that report and revision number.",
                "revision_number",
            )
        return {
            "success": True,
            "report": self._report_header(report),
            "revision": self._revision_detail(revision),
        }

    @tool
    def resolve_effective_revision(
        self,
        document_reference: str,
        as_of_date: str,
        expected_case_count: Optional[int] = None,
        expected_packing_line: Optional[str] = None,
        expected_supplier_site_code: Optional[str] = None,
    ) -> dict:
        """Resolve which report revision governed a stated receipt date, with every exclusion shown.

        Read-only. The revision whose effective interval contains as_of_date is selected by date
        alone; case count, packing line and printed site code only corroborate it and never pick it.
        A covering revision that is now superseded or withdrawn is still returned for audit with
        usable_for_current_delivery false, and a date no interval covers yields no_effective_revision
        with no lot facts.

        Args:
            document_reference: Exact quality-report reference attached to the receipt.
            as_of_date: Receipt or business date in YYYY-MM-DD format, interpreted in
                America/Chicago; it cannot be later than the current local date.
            expected_case_count: Optional receipt case count for corroboration.
            expected_packing_line: Optional receipt packing line; trim, ASCII case and an optional
                leading LINE or L prefix are normalized before comparison.
            expected_supplier_site_code: Optional receipt-confirmed gate site code, compared after
                trim and ASCII uppercase with the report's printed site code.

        Returns:
            Dict with selection_rule, outcome, selected_revision (or null), considered_revisions with
            each covers_as_of_date / excluded_reason, and a corroboration block stating
            matched, mismatched or not_evaluated.
        """
        if (
            not isinstance(document_reference, str)
            or not document_reference.strip()
            or _has_wildcard(document_reference)
        ):
            return self._refusal(
                "report_not_found",
                "No quality report matches that exact reference.",
                "document_reference",
            )
        report = self._report(document_reference)
        if report is None:
            return self._refusal(
                "report_not_found",
                "No quality report matches that exact reference.",
                "document_reference",
            )
        as_of = _parse_business_date(as_of_date)
        if as_of is None:
            return self._refusal(
                "invalid_as_of_date",
                "as_of_date must be a calendar date written as YYYY-MM-DD.",
                "as_of_date",
            )
        if as_of > self._local_today():
            return self._refusal(
                "as_of_date_in_future",
                "as_of_date cannot be later than the current local date in America/Chicago.",
                "as_of_date",
            )
        if expected_case_count is not None and (
            isinstance(expected_case_count, bool) or not isinstance(expected_case_count, int)
        ):
            return self._refusal(
                "invalid_expected_value",
                "expected_case_count must be a whole number of cases.",
                "expected_case_count",
            )
        if expected_packing_line is not None and not isinstance(expected_packing_line, str):
            return self._refusal(
                "invalid_expected_value",
                "expected_packing_line must be the packing line as printed, for example '3'.",
                "expected_packing_line",
            )
        if expected_supplier_site_code is not None and not isinstance(expected_supplier_site_code, str):
            return self._refusal(
                "invalid_expected_value",
                "expected_supplier_site_code must be the printed facility site code.",
                "expected_supplier_site_code",
            )

        considered: List[dict] = []
        covering: Optional[QualityReportRevision] = None
        for revision in self._sorted_revisions(report):
            covers = self._covers(revision, as_of)
            start = _stored_date(revision.effective_date)
            end = _stored_date(revision.effective_to_date)
            if covers:
                excluded = None
                covering = revision
            elif end is not None and start is not None and end <= start:
                excluded = "no_interval"
            elif revision.status == "withdrawn":
                excluded = "withdrawn"
            elif start is not None and start > as_of:
                excluded = "effective_after_as_of"
            else:
                excluded = "superseded_before_as_of"
            usable, _reason = self._revision_standing(revision)
            considered.append(
                {
                    "revision_number": revision.revision_number,
                    "status": revision.status,
                    "effective_date": revision.effective_date,
                    "effective_to_date": revision.effective_to_date,
                    "lot_code": revision.lot_code,
                    "covers_as_of_date": covers,
                    "excluded_reason": excluded,
                    "usable_for_current_delivery": usable and covers,
                }
            )

        selected = None
        outcome = "no_effective_revision"
        if covering is not None:
            usable, reason = self._revision_standing(covering)
            selected = {
                "revision_number": covering.revision_number,
                "status": covering.status,
                "effective_date": covering.effective_date,
                "effective_to_date": covering.effective_to_date,
                "lot_code": covering.lot_code,
                "production_date": covering.production_date,
                "best_before_date": covering.best_before_date,
                "packing_line": covering.packing_line,
                "case_allocation": covering.case_allocation,
                "usable_for_current_delivery": usable,
                "audit_only_reason": reason,
            }
            if covering.status == "effective":
                outcome = "resolved"
            elif covering.status == "superseded":
                outcome = "resolved_historical_audit_only"
            else:
                outcome = "covered_by_withdrawn_revision"

        case_count_matches = None
        packing_line_matches = None
        supplier_site_matches = None
        if covering is not None:
            if expected_case_count is not None:
                case_count_matches = expected_case_count == covering.case_allocation
            if expected_packing_line is not None:
                packing_line_matches = _norm_line(expected_packing_line) == _norm_line(covering.packing_line)
            if expected_supplier_site_code is not None:
                supplier_site_matches = _norm_site(expected_supplier_site_code) == _norm_site(
                    report.supplier_site_code_as_printed
                )
        flags = [f for f in (case_count_matches, packing_line_matches, supplier_site_matches) if f is not None]
        if covering is None or not flags:
            corroboration_result = "not_evaluated"
        elif all(flags):
            corroboration_result = "matched"
        else:
            corroboration_result = "mismatched"

        return {
            "success": True,
            "document_reference": report.document_reference,
            "as_of_date": as_of.isoformat(),
            "selection_rule": SELECTION_RULE,
            "outcome": outcome,
            "selected_revision": selected,
            "considered_revisions": considered,
            "corroboration": {
                "result": corroboration_result,
                "expected_case_count": expected_case_count,
                "expected_packing_line": expected_packing_line,
                "expected_supplier_site_code": expected_supplier_site_code,
                "case_count_matches": case_count_matches,
                "packing_line_matches": packing_line_matches,
                "supplier_site_matches": supplier_site_matches,
            },
        }

    def _next_resolution_id(self) -> str:
        stamp = self._local_now().strftime("%Y%m%d")
        sequence = 1
        while "RES-%s-%04d" % (stamp, sequence) in self.config.resolutions:
            sequence += 1
        return "RES-%s-%04d" % (stamp, sequence)

    def _active_resolution_for(self, case_reference: str) -> Optional[EffectiveRevisionResolution]:
        matches = [
            resolution
            for resolution in self.config.resolutions.values()
            if resolution.case_reference == case_reference and resolution.state == "active"
        ]
        if not matches:
            return None
        matches.sort(key=lambda item: (item.resolved_at, item.resolution_id))
        return matches[-1]

    @tool
    def record_document_resolution(
        self,
        case_reference: str,
        receipt_reference: str,
        document_reference: str,
        as_of_date: str,
        revision_number: int,
        expected_case_count: int,
        expected_packing_line: str,
        expected_supplier_site_code: str,
        note: Optional[str] = None,
        supersedes_resolution_id: Optional[str] = None,
    ) -> dict:
        """Record the determination that one revision governs one case, freezing the lot facts.

        Requires the revision to be the one effective at as_of_date and still effective now, the
        report's printed site code to equal the receipt-confirmed site code, and the receipt case
        count and packing line to match the revision. A refused call writes nothing. Correcting a
        prior determination records a new resolution naming supersedes_resolution_id, which marks
        the earlier record superseded while keeping its basis and lot facts readable.

        Args:
            case_reference: Opaque upstream case handle, for example SHP-2026-0716-4821; trimmed,
                otherwise recorded verbatim.
            receipt_reference: Opaque receipt reference from TraceWaybills, for example
                RCV-2026-0716-0913.
            document_reference: Exact quality-report reference attached to the receipt.
            as_of_date: Receipt date in YYYY-MM-DD, interpreted in America/Chicago.
            revision_number: Revision number from open_quality_report or resolve_effective_revision.
            expected_case_count: Receipt case count, compared with the revision's case_allocation.
            expected_packing_line: Receipt packing line, compared after normalization.
            expected_supplier_site_code: Receipt-confirmed gate site code, compared with the
                report's printed site code.
            note: Optional correction context retained in the snapshot.
            supersedes_resolution_id: Active resolution ID being replaced, or omit for a first
                resolution for the case.

        Returns:
            Dict with the new `resolution` snapshot including resolution_id, lot_code, state and
            current_effective_revision_number / stale / usable flags, plus `superseded_resolution`
            (the replaced record, or null). Downstream hands over the frozen lot_code and
            revision_number for test lookup and notice scope.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return self._refusal(
                "invalid_case_reference",
                "case_reference must be the opaque case handle as received, not blank.",
                "case_reference",
            )
        if not isinstance(receipt_reference, str) or not receipt_reference.strip():
            return self._refusal(
                "invalid_receipt_reference",
                "receipt_reference must be the receipt reference as received, not blank.",
                "receipt_reference",
            )
        if note is not None and not isinstance(note, str):
            return self._refusal(
                "invalid_note",
                "note must be text, or omit it.",
                "note",
            )
        if supersedes_resolution_id is not None and not isinstance(supersedes_resolution_id, str):
            return self._refusal(
                "supersede_target_invalid",
                "supersedes_resolution_id must be an active resolution ID, or omit it.",
                "supersedes_resolution_id",
            )
        if (
            not isinstance(document_reference, str)
            or not document_reference.strip()
            or _has_wildcard(document_reference)
        ):
            return self._refusal(
                "report_not_found",
                "No quality report matches that exact reference.",
                "document_reference",
            )
        report = self._report(document_reference)
        if report is None:
            return self._refusal(
                "report_not_found",
                "No quality report matches that exact reference.",
                "document_reference",
            )
        as_of = _parse_business_date(as_of_date)
        if as_of is None:
            return self._refusal(
                "invalid_as_of_date",
                "as_of_date must be a calendar date written as YYYY-MM-DD.",
                "as_of_date",
            )
        if as_of > self._local_today():
            return self._refusal(
                "as_of_date_in_future",
                "as_of_date cannot be later than the current local date in America/Chicago.",
                "as_of_date",
            )
        if (
            isinstance(revision_number, bool)
            or not isinstance(revision_number, int)
            or revision_number < 1
        ):
            return self._refusal(
                "revision_not_found",
                "No revision matches that report and revision number.",
                "revision_number",
            )
        revision = self._revision(report, revision_number)
        if revision is None:
            return self._refusal(
                "revision_not_found",
                "No revision matches that report and revision number.",
                "revision_number",
            )
        if not self._covers(revision, as_of):
            return self._refusal(
                "revision_not_effective_at_as_of",
                "The named revision was not in force on as_of_date; resolve the revision effective "
                "as of the receipt date and record that one.",
                "revision_number",
            )
        if revision.status != "effective":
            return self._refusal(
                "revision_withdrawn_or_superseded",
                "Only a revision that is currently effective can be recorded; this revision is "
                "readable for audit only.",
                "revision_number",
            )
        if isinstance(expected_case_count, bool) or not isinstance(expected_case_count, int):
            return self._refusal(
                "invalid_expected_value",
                "expected_case_count must be a whole number of cases.",
                "expected_case_count",
            )
        if not isinstance(expected_packing_line, str) or not isinstance(expected_supplier_site_code, str):
            return self._refusal(
                "invalid_expected_value",
                "expected_packing_line and expected_supplier_site_code must be text.",
                "expected_packing_line",
            )
        if _norm_site(expected_supplier_site_code) != _norm_site(report.supplier_site_code_as_printed):
            return self._refusal(
                "supplier_site_mismatch",
                "The supplied site code does not match the site code printed on this report.",
                "expected_supplier_site_code",
            )
        if expected_case_count != revision.case_allocation:
            return self._refusal(
                "corroboration_mismatch",
                "expected_case_count does not match the case allocation of the selected revision.",
                "expected_case_count",
            )
        if _norm_line(expected_packing_line) != _norm_line(revision.packing_line):
            return self._refusal(
                "corroboration_mismatch",
                "expected_packing_line does not match the packing line of the selected revision.",
                "expected_packing_line",
            )

        case_value = case_reference.strip()
        target_id: Optional[str] = None
        active = self._active_resolution_for(case_value)
        if supersedes_resolution_id is not None:
            target = self.config.resolutions.get(supersedes_resolution_id.strip().upper())
            if target is None or target.state != "active":
                return self._refusal(
                    "supersede_target_invalid",
                    "supersedes_resolution_id must name an existing resolution that is still active.",
                    "supersedes_resolution_id",
                )
            target_id = target.resolution_id
        elif active is not None:
            return self._refusal(
                "active_resolution_exists",
                "This case already has an active resolution (%s); supersede it with a new resolution "
                "instead of recording a second active one." % active.resolution_id,
                "case_reference",
            )

        resolution = EffectiveRevisionResolution(
            resolution_id=self._next_resolution_id(),
            case_reference=case_value,
            receipt_reference=receipt_reference.strip(),
            document_reference=report.document_reference,
            as_of_date=as_of.isoformat(),
            revision_number=revision.revision_number,
            lot_code=revision.lot_code,
            product_description=report.product_description,
            production_date=revision.production_date,
            best_before_date=revision.best_before_date,
            packing_line=revision.packing_line,
            case_allocation=revision.case_allocation,
            expected_case_count=expected_case_count,
            expected_packing_line=expected_packing_line.strip(),
            expected_supplier_site_code=_norm_site(expected_supplier_site_code),
            corroboration="matched",
            state="active",
            supersedes_resolution_id=target_id,
            superseded_by_resolution_id=None,
            resolved_by=DOC_CONTROL_OPERATOR,
            resolved_at=self._local_now().isoformat(timespec="seconds"),
            note=note.strip() if isinstance(note, str) and note.strip() else None,
        )

        candidate = self.config.model_copy(deep=True)
        candidate.resolutions[resolution.resolution_id] = resolution
        replaced = None
        if target_id is not None:
            previous = candidate.resolutions[target_id]
            previous.state = "superseded"
            previous.superseded_by_resolution_id = resolution.resolution_id
            replaced = previous
        try:
            checked = TraceQualityDocsModel(**candidate.model_dump())
            validate_authoring(self.config.model_dump(), checked.model_dump(), "tool")
        except ValueError as exc:
            return self._refusal(
                "resolution_not_recordable",
                "The determination could not be recorded: %s" % exc,
                "document_reference",
            )
        self.config = checked
        return {
            "success": True,
            "resolution": self._resolution_view(self.config.resolutions[resolution.resolution_id]),
            "superseded_resolution": (
                self._resolution_view(self.config.resolutions[replaced.resolution_id]) if replaced else None
            ),
        }

    def _resolution_chain(self, start: EffectiveRevisionResolution) -> List[EffectiveRevisionResolution]:
        collected: Dict[str, EffectiveRevisionResolution] = {}
        queue: List[str] = [start.resolution_id]
        while queue:
            identifier = queue.pop()
            if identifier in collected or identifier not in self.config.resolutions:
                continue
            record = self.config.resolutions[identifier]
            collected[identifier] = record
            if record.supersedes_resolution_id:
                queue.append(record.supersedes_resolution_id)
            if record.superseded_by_resolution_id:
                queue.append(record.superseded_by_resolution_id)
        return sorted(collected.values(), key=lambda item: (item.resolved_at, item.resolution_id))

    @tool
    def get_resolution(self, resolution_id: Optional[str] = None, case_reference: Optional[str] = None) -> dict:
        """Read a recorded resolution, its audit state and its supersession chain.

        Read-only. Supply exactly one lookup key: a resolution_id returns that record even when it is
        superseded, and a case_reference returns the active resolution for that case, or the most
        recent one when every record for the case has been superseded. The frozen snapshot is never
        rewritten; a newer effective revision only sets stale true with the report's
        current_effective_revision_number, and a since-withdrawn snapshot reports
        usable_for_current_delivery false.

        Args:
            resolution_id: Resolution ID from record_document_resolution or this tool, for exact
                read-back including superseded records.
            case_reference: Opaque case handle recorded with the resolution; surrounding whitespace
                is trimmed for the exact lookup.

        Returns:
            Dict with the frozen `resolution` (lot_code, dates, packing_line, case_allocation,
            revision_number, state and computed stale/usable flags), the `report` block with its
            current effective revision, and `chain` from oldest to newest.
        """
        if (resolution_id is None) == (case_reference is None):
            return self._refusal(
                "resolution_lookup_scope_required",
                "Supply exactly one of resolution_id or case_reference.",
                "resolution_id",
            )
        record: Optional[EffectiveRevisionResolution] = None
        field_name = "resolution_id"
        if resolution_id is not None:
            if not isinstance(resolution_id, str) or not resolution_id.strip():
                return self._refusal(
                    "resolution_lookup_scope_required",
                    "resolution_id must be the identifier returned when the resolution was recorded.",
                    "resolution_id",
                )
            record = self.config.resolutions.get(resolution_id.strip().upper())
        else:
            field_name = "case_reference"
            if not isinstance(case_reference, str) or not case_reference.strip():
                return self._refusal(
                    "resolution_lookup_scope_required",
                    "case_reference must be the case handle recorded with the resolution.",
                    "case_reference",
                )
            case_value = case_reference.strip()
            matches = [
                resolution
                for resolution in self.config.resolutions.values()
                if resolution.case_reference == case_value
            ]
            if matches:
                matches.sort(key=lambda item: (item.resolved_at, item.resolution_id))
                active_matches = [item for item in matches if item.state == "active"]
                record = active_matches[-1] if active_matches else matches[-1]
        if record is None:
            return self._refusal(
                "resolution_not_found",
                "No recorded resolution matches that exact lookup.",
                field_name,
            )

        view = self._resolution_view(record)
        report = self.config.reports.get(record.document_reference)
        report_block = None
        if report is not None:
            current = self._current_effective(report)
            report_block = {
                "document_reference": report.document_reference,
                "title": report.title,
                "product_description": report.product_description,
                "supplier_legal_name_as_printed": report.supplier_legal_name_as_printed,
                "supplier_site_code_as_printed": report.supplier_site_code_as_printed,
                "current_effective_revision_number": current.revision_number if current else None,
                "current_effective_effective_date": current.effective_date if current else None,
            }
        chain = [
            {
                "resolution_id": item.resolution_id,
                "case_reference": item.case_reference,
                "revision_number": item.revision_number,
                "as_of_date": item.as_of_date,
                "state": item.state,
                "resolved_at": item.resolved_at,
                "superseded_by_resolution_id": item.superseded_by_resolution_id,
            }
            for item in self._resolution_chain(record)
        ]
        return {
            "success": True,
            "resolution": view,
            "report": report_block,
            "chain": chain,
            "stale": view["stale"],
        }

    @tool
    def search_quality_reports(
        self,
        supplier_site_code: str,
        from_date: str,
        to_date: str,
        product_family: Optional[ProductFamily] = None,
    ) -> dict:
        """Recover a report reference by exact site code and a bounded prepared-date window.

        Read-only recovery path for an unreadable attached reference. Requires an exact site code
        plus inclusive prepared dates spanning at most 31 days; wildcard, blank or out-of-scope
        requests are refused. Rows are headers only - they carry no lot codes and no revision
        contents - and an empty result is a successful zero-row result, not an error and not a hint.
        After recovering a reference the specialist still opens the report and resolves the revision
        effective as of the receipt date.

        Args:
            supplier_site_code: Exact printed site code, for example MW-D-2214; trimmed and ASCII
                uppercased, no wildcard or blank value.
            from_date: Inclusive lower bound in YYYY-MM-DD for report_prepared_date.
            to_date: Inclusive upper bound in YYYY-MM-DD for report_prepared_date.
            product_family: Optional exact family filter: cultured dairy, cheese, fluid milk or
                butter.

        Returns:
            Dict with `results` (at most 25 header rows ordered prepared date descending, each with
            revision_count and current_effective_revision_number), `count`, `limit`, `truncated` and
            the applied `filters`.
        """
        if (
            not isinstance(supplier_site_code, str)
            or not supplier_site_code.strip()
            or _has_wildcard(supplier_site_code)
        ):
            return self._refusal(
                "search_scope_required",
                "Search needs one exact supplier site code; blank, wildcard and partial values are "
                "not accepted.",
                "supplier_site_code",
            )
        if not isinstance(from_date, str) or not from_date.strip() or not isinstance(to_date, str) or not to_date.strip():
            return self._refusal(
                "search_scope_required",
                "Search needs both an inclusive from_date and to_date written as YYYY-MM-DD.",
                "from_date",
            )
        start = _parse_business_date(from_date)
        if start is None:
            return self._refusal(
                "invalid_date",
                "from_date must be a calendar date written as YYYY-MM-DD.",
                "from_date",
            )
        end = _parse_business_date(to_date)
        if end is None:
            return self._refusal(
                "invalid_date",
                "to_date must be a calendar date written as YYYY-MM-DD.",
                "to_date",
            )
        if start > end:
            return self._refusal(
                "invalid_date_range",
                "from_date cannot be later than to_date.",
                "from_date",
            )
        if (end - start).days + 1 > SEARCH_MAX_SPAN_DAYS:
            return self._refusal(
                "date_span_too_wide",
                "The prepared-date window must span no more than 31 days inclusive.",
                "to_date",
            )
        if product_family is not None and product_family not in PRODUCT_FAMILIES:
            return self._refusal(
                "invalid_product_family",
                "product_family must be one of: %s." % ", ".join(PRODUCT_FAMILIES),
                "product_family",
            )

        site = _norm_site(supplier_site_code)
        rows: List[dict] = []
        for report in self.config.reports.values():
            if _norm_site(report.supplier_site_code_as_printed) != site:
                continue
            prepared = _stored_date(report.report_prepared_date)
            if prepared is None or prepared < start or prepared > end:
                continue
            if product_family is not None and report.product_family != product_family:
                continue
            current = self._current_effective(report)
            row = self._report_header(report)
            row["revision_count"] = len(report.revisions)
            row["current_effective_revision_number"] = current.revision_number if current else None
            row["current_effective_effective_date"] = current.effective_date if current else None
            rows.append(row)
        rows.sort(key=lambda row: row["document_reference"])
        rows.sort(key=lambda row: row["report_prepared_date"], reverse=True)
        truncated = len(rows) > SEARCH_LIMIT
        rows = rows[:SEARCH_LIMIT]
        return {
            "success": True,
            "results": rows,
            "count": len(rows),
            "limit": SEARCH_LIMIT,
            "truncated": truncated,
            "filters": {
                "supplier_site_code": site,
                "from_date": start.isoformat(),
                "to_date": end.isoformat(),
                "product_family": product_family,
            },
        }


DATABASE_SCHEMA = [
    QualityReportRevision,
    QualityReport,
    EffectiveRevisionResolution,
    TraceQualityDocsModel,
]

TOOL_CLASS = TraceQualityDocs
