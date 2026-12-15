"""CalibrationBench: MeterLab's meter calibration bench for Larkin Municipal Utilities."""

import math
from datetime import datetime
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


ACCURACY_CLASS = "CL-0.5"
TOLERANCE_PERCENT = 0.5

TEST_POINT_ORDER: List[str] = ["TP-5", "TP-50", "TP-100"]
TEST_POINT_LOADS: Dict[str, int] = {"TP-5": 5, "TP-50": 50, "TP-100": 100}
TEST_POINT_CATALOG: List[Dict[str, Union[str, int]]] = [
    {"test_point_code": "TP-5", "load_percent": 5},
    {"test_point_code": "TP-50", "load_percent": 50},
    {"test_point_code": "TP-100", "load_percent": 100},
]


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the bench's error envelope."""
    return {"error": {"code": code, "message": message, "field": field}}


def _is_number(value) -> bool:
    """True only for finite JSON numbers (booleans are not numbers)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _is_int(value) -> bool:
    """True only for JSON integers (booleans are not integers)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value) -> bool:
    """True for a non-blank string."""
    return isinstance(value, str) and value.strip() != ""


def _parse_instant(value):
    """Parse an ISO 8601 instant that carries a UTC offset; None when invalid."""
    if not isinstance(value, str) or value.strip() == "":
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _parse_local(value):
    """Parse a naive America/Chicago local bound used for archive windows."""
    if not isinstance(value, str) or value.strip() == "":
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def _ref_sequence(ref: str) -> int:
    """Trailing integer of a local reference such as EV-2026-0719-03."""
    digits = ""
    for char in reversed(ref):
        if char.isdigit():
            digits = char + digits
        else:
            break
    return int(digits) if digits else 0


def _docket_token(dispute_case_id: str) -> str:
    """Docket token used in local references, e.g. BD-2026-0719 -> 2026-0719."""
    token = dispute_case_id.strip()
    if token.upper().startswith("BD-"):
        token = token[3:].strip()
    return token or "CASE"


def _round_error(value: float) -> float:
    """Report a percentage registration error rounded to 4 decimals."""
    return round(value, 4)


class CalibrationCase(BaseModel):
    """The bench docket for one disputed meter under one billing dispute."""

    case_ref: str = Field(description="Local docket reference, e.g. CASE-2026-0719-01.")
    dispute_case_id: str = Field(description="Billing dispute served by this case, e.g. BD-2026-0719.")
    meter_serial: str = Field(description="Three-phase meter under test, e.g. M-44871.")
    account_number: str = Field(description="Commercial account served by the meter, e.g. SVC-20418.")
    accuracy_class: Literal["CL-0.5"] = Field(description="Accuracy class CL-0.5, whose uniform tolerance is +/-0.5000 percent.")
    quantity_code: Literal["KWH"] = Field(description="Quantity under comparison; fixed at KWH for the energy comparison.")
    window_start: str = Field(description="America/Chicago local start of the disputed archive window, no offset, e.g. 2026-07-06T00:00:00.")
    window_end: str = Field(description="America/Chicago local inclusive end of the disputed archive window, no offset, e.g. 2026-07-19T23:59:00.")
    status: Literal["OPEN", "CERTIFIED"] = Field(description="OPEN before any certificate is issued, then CERTIFIED.")
    opened_at: str = Field(description="Instant the docket entered the bench; never caller-supplied.")


class ExtractionEvidence(BaseModel):
    """Immutable local mirror of one numbered ReadingArchive extraction version."""

    evidence_ref: str = Field(description="Local evidence reference, e.g. EV-2026-0719-01.")
    case_ref: str = Field(description="CalibrationCase this evidence belongs to.")
    extraction_ref: str = Field(description="ReadingArchive extraction reference exactly as supplied.")
    extraction_version: int = Field(ge=1, description="ReadingArchive integer extraction version, at least 1.")
    quantity_code: Literal["KWH"] = Field(description="Quantity mirrored; only KWH is accepted.")
    window_start: str = Field(description="America/Chicago local start of the mirrored window.")
    window_end: str = Field(description="America/Chicago local inclusive end of the mirrored window.")
    interval_count: int = Field(ge=1, description="Number of intervals in the extraction, at least 1.")
    total_kwh: float = Field(ge=0, description="Window total energy in kWh, at least 0.")
    valid_interval_count: int = Field(ge=0, description="Intervals flagged VALID.")
    estimated_interval_count: int = Field(ge=0, description="Intervals flagged ESTIMATED.")
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE while usable as run evidence; VOID after a void.")
    void_reason: Optional[str] = Field(description="Non-blank explanation recorded when the mirror is voided.")
    voided_at: Optional[str] = Field(description="Instant of voiding; null while ACTIVE.")
    mirrored_at: str = Field(description="Instant the mirror was recorded, from current_time.")


class TestPointMeasurement(BaseModel):
    """Paired reference-standard and meter-under-test energy at one shared test point."""

    test_point_code: Literal["TP-5", "TP-50", "TP-100"] = Field(description="Shared test-point code.")
    load_percent: Literal[5, 50, 100] = Field(description="Rated-load percentage from the catalog.")
    reference_energy_kwh: float = Field(gt=0, description="Energy registered by the lab reference standard, greater than 0.")
    measured_energy_kwh: float = Field(ge=0, description="Energy registered by the meter under test, at least 0.")
    error_percent: float = Field(description="Percentage registration error (measured - reference) / reference x 100, full precision.")
    within_tolerance: bool = Field(description="True when the absolute error rounded to 4 decimals is at most 0.5000 percent.")


class CalibrationRun(BaseModel):
    """One immutable bench run with its ambient conditions and three paired measurements."""

    run_number: int = Field(ge=1, description="Sequential run number on the case, beginning at 1.")
    case_ref: str = Field(description="CalibrationCase being run.")
    performed_at: str = Field(description="Instant of the run, from current_time.")
    trigger: Literal["INITIAL", "REPAIR_RETEST", "CORRECTION_REISSUE"] = Field(description="INITIAL, REPAIR_RETEST or CORRECTION_REISSUE.")
    evidence_ref: str = Field(description="ExtractionEvidence tested against.")
    temperature_c: float = Field(description="Ambient temperature in degrees Celsius recorded for the run.")
    relative_humidity_pct: float = Field(description="Relative humidity in percent recorded for the run.")
    test_voltage_v: float = Field(description="Three-phase test voltage in volts recorded for the run.")
    test_points: List[TestPointMeasurement] = Field(description="Exactly three measurements ordered by load percentage.")
    overall_standing: Literal["PASS", "FAIL"] = Field(description="PASS when every test point is within tolerance, otherwise FAIL.")
    repair_order_ref: Optional[str] = Field(description="RepairDesk repair order for a REPAIR_RETEST run; null otherwise.")
    repair_completed_at: Optional[str] = Field(description="Caller-supplied repair completion instant for a REPAIR_RETEST run; null otherwise.")
    correction_reason: Optional[str] = Field(description="Reason for a CORRECTION_REISSUE run; null otherwise.")
    replaces_version: Optional[int] = Field(description="Certificate version replaced by a CORRECTION_REISSUE run; null otherwise.")


class CalibrationCertificate(BaseModel):
    """Versioned, immutable accuracy determination for one run."""

    certificate_ref: str = Field(description="Version-bearing certificate reference, e.g. CERT-2026-0719-V1.")
    version: int = Field(ge=1, description="Certificate version, beginning at 1.")
    case_ref: str = Field(description="CalibrationCase this certificate determines.")
    run_number: int = Field(ge=1, description="CalibrationRun that produced this certificate.")
    meter_serial: str = Field(description="Meter serial copied from the case.")
    account_number: str = Field(description="Account number copied from the case.")
    dispute_case_id: str = Field(description="Billing dispute copied from the case.")
    standing: Literal["PASS", "FAIL"] = Field(description="PASS if all three test points are within tolerance, otherwise FAIL.")
    accuracy_class: Literal["CL-0.5"] = Field(description="Accuracy class copied from the case.")
    tolerance_percent: float = Field(description="Fixed uniform tolerance 0.5 percent applied at every test point.")
    test_points: List[TestPointMeasurement] = Field(description="Full copy of the run's three measurements, ordered by load percentage.")
    failed_test_points: List[str] = Field(description="Test-point codes whose absolute error exceeded 0.5000 percent, in load order.")
    temperature_c: float = Field(description="Ambient temperature in degrees Celsius copied from the run.")
    relative_humidity_pct: float = Field(description="Relative humidity in percent copied from the run.")
    test_voltage_v: float = Field(description="Test voltage in volts copied from the run.")
    evidence_ref: str = Field(description="ExtractionEvidence record used by the run.")
    extraction_ref: str = Field(description="ReadingArchive extraction reference recorded through the mirror.")
    extraction_version: int = Field(ge=1, description="ReadingArchive extraction version recorded through the mirror.")
    supersedes_version: Optional[int] = Field(description="Prior certificate version replaced by this one; null on version 1.")
    superseded_by_version: Optional[int] = Field(description="Later version that superseded or replaced this one; null while latest.")
    status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"] = Field(description="ISSUED while current, SUPERSEDED or WITHDRAWN otherwise.")
    repair_order_ref: Optional[str] = Field(description="Repair order whose completion claim triggered a REPAIR_RETEST; null otherwise.")
    repair_completed_at: Optional[str] = Field(description="Repair completion instant supplied with a REPAIR_RETEST; null otherwise.")
    correction_reason: Optional[str] = Field(description="Reason for a CORRECTION_REISSUE certificate; null otherwise.")
    issued_at: str = Field(description="Issuance instant, from current_time.")
    issued_by: Literal["calibration_technician"] = Field(description="Issuing role; the bench has no role selector.")
    withdrawal_reason: Optional[str] = Field(description="Reason recorded by withdraw_certificate; null unless withdrawn.")
    withdrawn_at: Optional[str] = Field(description="Instant of withdrawal; null unless withdrawn.")


def _seed_cases() -> Dict[str, CalibrationCase]:
    """Opening docket: BD-2026-0719 for meter M-44871, with no evidence, runs or certificates."""
    case = CalibrationCase(
        case_ref="CASE-2026-0719-01",
        dispute_case_id="BD-2026-0719",
        meter_serial="M-44871",
        account_number="SVC-20418",
        accuracy_class=ACCURACY_CLASS,
        quantity_code="KWH",
        window_start="2026-07-06T00:00:00",
        window_end="2026-07-19T23:59:00",
        status="OPEN",
        opened_at="2026-07-20T14:00:00Z",
    )
    return {case.case_ref: case}


class MeterLabState(BaseModel):
    """Complete CalibrationBench state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current UTC instant, advanced by the runtime.")
    cases: Dict[str, CalibrationCase] = Field(default_factory=_seed_cases, description="Calibration dockets keyed by case_ref.")
    evidence: Dict[str, ExtractionEvidence] = Field(default_factory=dict, description="Immutable extraction mirrors keyed by evidence_ref.")
    runs: Dict[str, CalibrationRun] = Field(default_factory=dict, description="Calibration runs keyed by case_ref and run number.")
    certificates: Dict[str, CalibrationCertificate] = Field(default_factory=dict, description="Certificates keyed by certificate_ref.")


DATABASE_SCHEMA = [
    CalibrationCase,
    ExtractionEvidence,
    TestPointMeasurement,
    CalibrationRun,
    CalibrationCertificate,
    MeterLabState,
]


AUTHORING_POLICY = {
    "seed": ["/cases"],
    "advance": [],
    "protected": [
        "/cases/*/case_ref",
        "/cases/*/dispute_case_id",
        "/cases/*/meter_serial",
        "/cases/*/account_number",
        "/cases/*/accuracy_class",
        "/cases/*/quantity_code",
        "/cases/*/window_start",
        "/cases/*/window_end",
        "/cases/*/opened_at",
    ],
    "collections": {"/cases": {"key": "case_ref"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed and Advance edits of the case docket."""
    cases = after.get("cases") or {}
    for key, case in cases.items():
        if key != case.get("case_ref"):
            raise ValueError(
                "cases[%s].case_ref: a case row must be stored under its own case_ref, got %r."
                % (key, case.get("case_ref"))
            )
        if case.get("accuracy_class") != ACCURACY_CLASS:
            raise ValueError(
                "cases[%s].accuracy_class: only %r is accepted, got %r."
                % (key, ACCURACY_CLASS, case.get("accuracy_class"))
            )
        if case.get("quantity_code") != "KWH":
            raise ValueError(
                "cases[%s].quantity_code: only 'KWH' is accepted, got %r." % (key, case.get("quantity_code"))
            )
        if case.get("status") not in ("OPEN", "CERTIFIED"):
            raise ValueError(
                "cases[%s].status: accepted values are 'OPEN' and 'CERTIFIED', got %r."
                % (key, case.get("status"))
            )
        for field_name in ("meter_serial", "account_number", "dispute_case_id"):
            if not _is_text(case.get(field_name)):
                raise ValueError("cases[%s].%s: a non-blank string is required." % (key, field_name))
        start = _parse_local(case.get("window_start"))
        end = _parse_local(case.get("window_end"))
        if start is None or end is None:
            raise ValueError(
                "cases[%s].window_start/window_end: ISO 8601 local bounds are required." % key
            )
        if start > end:
            raise ValueError(
                "cases[%s].window_start: must not be after window_end (got %r and %r)."
                % (key, case.get("window_start"), case.get("window_end"))
            )
        opened = _parse_instant(case.get("opened_at"))
        if opened is None:
            raise ValueError("cases[%s].opened_at: an ISO 8601 instant with offset is required." % key)

    for key, old in (before.get("cases") or {}).items():
        new = cases.get(key)
        if new is None:
            continue
        for field_name in (
            "dispute_case_id",
            "meter_serial",
            "account_number",
            "accuracy_class",
            "quantity_code",
            "window_start",
            "window_end",
            "opened_at",
        ):
            if new.get(field_name) != old.get(field_name):
                raise ValueError(
                    "cases[%s].%s: committed identity is immutable; kept %r, refusing %r."
                    % (key, field_name, old.get(field_name), new.get(field_name))
                )

    for key, ev in (after.get("evidence") or {}).items():
        if ev.get("case_ref") not in cases:
            raise ValueError(
                "evidence[%s].case_ref: %r does not name an existing case." % (key, ev.get("case_ref"))
            )
    for key, cert in (after.get("certificates") or {}).items():
        if cert.get("case_ref") not in cases:
            raise ValueError(
                "certificates[%s].case_ref: %r does not name an existing case." % (key, cert.get("case_ref"))
            )


def _evidence_row(ev: ExtractionEvidence) -> dict:
    return {
        "evidence_ref": ev.evidence_ref,
        "case_ref": ev.case_ref,
        "extraction_ref": ev.extraction_ref,
        "extraction_version": ev.extraction_version,
        "quantity_code": ev.quantity_code,
        "window_start": ev.window_start,
        "window_end": ev.window_end,
        "interval_count": ev.interval_count,
        "total_kwh": ev.total_kwh,
        "valid_interval_count": ev.valid_interval_count,
        "estimated_interval_count": ev.estimated_interval_count,
        "status": ev.status,
        "void_reason": ev.void_reason,
        "voided_at": ev.voided_at,
        "mirrored_at": ev.mirrored_at,
    }


def _test_point_row(tp: TestPointMeasurement) -> dict:
    return {
        "test_point_code": tp.test_point_code,
        "load_percent": tp.load_percent,
        "reference_energy_kwh": tp.reference_energy_kwh,
        "measured_energy_kwh": tp.measured_energy_kwh,
        "error_percent": _round_error(tp.error_percent),
        "within_tolerance": tp.within_tolerance,
    }


def _run_row(run: CalibrationRun) -> dict:
    return {
        "run_number": run.run_number,
        "case_ref": run.case_ref,
        "performed_at": run.performed_at,
        "trigger": run.trigger,
        "evidence_ref": run.evidence_ref,
        "temperature_c": run.temperature_c,
        "relative_humidity_pct": run.relative_humidity_pct,
        "test_voltage_v": run.test_voltage_v,
        "test_points": [_test_point_row(tp) for tp in run.test_points],
        "overall_standing": run.overall_standing,
        "repair_order_ref": run.repair_order_ref,
        "repair_completed_at": run.repair_completed_at,
        "correction_reason": run.correction_reason,
        "replaces_version": run.replaces_version,
    }


def _certificate_row(cert: CalibrationCertificate) -> dict:
    return {
        "certificate_ref": cert.certificate_ref,
        "version": cert.version,
        "case_ref": cert.case_ref,
        "run_number": cert.run_number,
        "meter_serial": cert.meter_serial,
        "account_number": cert.account_number,
        "dispute_case_id": cert.dispute_case_id,
        "standing": cert.standing,
        "accuracy_class": cert.accuracy_class,
        "tolerance_percent": cert.tolerance_percent,
        "test_points": [_test_point_row(tp) for tp in cert.test_points],
        "failed_test_points": list(cert.failed_test_points),
        "temperature_c": cert.temperature_c,
        "relative_humidity_pct": cert.relative_humidity_pct,
        "test_voltage_v": cert.test_voltage_v,
        "evidence_ref": cert.evidence_ref,
        "extraction_ref": cert.extraction_ref,
        "extraction_version": cert.extraction_version,
        "supersedes_version": cert.supersedes_version,
        "superseded_by_version": cert.superseded_by_version,
        "status": cert.status,
        "repair_order_ref": cert.repair_order_ref,
        "repair_completed_at": cert.repair_completed_at,
        "correction_reason": cert.correction_reason,
        "issued_at": cert.issued_at,
        "issued_by": cert.issued_by,
        "withdrawal_reason": cert.withdrawal_reason,
        "withdrawn_at": cert.withdrawn_at,
    }


class CalibrationBench:
    """MeterLab calibration bench environment."""

    def __init__(self, config: dict):
        self.config = MeterLabState(**config)

    # ---------------------------------------------------------------- helpers

    def _case_certificates(self, case_ref: str) -> List[CalibrationCertificate]:
        return sorted(
            [c for c in self.config.certificates.values() if c.case_ref == case_ref],
            key=lambda c: c.version,
        )

    def _latest_certificate(self, case_ref: str) -> Optional[CalibrationCertificate]:
        certs = self._case_certificates(case_ref)
        return certs[-1] if certs else None

    def _current_certificate(self, case_ref: str) -> Optional[CalibrationCertificate]:
        for cert in reversed(self._case_certificates(case_ref)):
            if cert.status == "ISSUED":
                return cert
        return None

    # ------------------------------------------------------------------ tools

    @tool
    def list_test_points(self) -> dict:
        """Return the closed catalog of calibration test points in load order.

        Returns:
            A dict with `test_points`, a list of objects carrying `test_point_code`
            (TP-5, TP-50 or TP-100) and `load_percent` (5, 50 or 100).
        """
        return {"test_points": [dict(tp) for tp in TEST_POINT_CATALOG]}

    @tool
    def find_cases(
        self,
        meter_serial: Optional[str] = None,
        dispute_case_id: Optional[str] = None,
        account_number: Optional[str] = None,
        status: Optional[Literal["OPEN", "CERTIFIED"]] = None,
    ) -> dict:
        """Find bench dockets by exact meter, dispute or account scope.

        A call with none of the three scope fields is refused with UNSCOPED_QUERY and
        changes nothing. No match returns an empty `cases` list.

        Args:
            meter_serial: Exact meter serial, e.g. M-44871.
            dispute_case_id: Exact billing-dispute identifier, e.g. BD-2026-0719.
            account_number: Exact utility account number, e.g. SVC-20418.
            status: Optional case-status filter, OPEN or CERTIFIED.

        Returns:
            A dict with `cases`, a list of compact summaries carrying `case_ref`,
            `dispute_case_id`, `meter_serial`, `account_number`, `accuracy_class`,
            `window_start`, `window_end`, `status`, `current_certificate_ref` and
            `current_standing`; the case_ref feeds get_case and the write tools.
        """
        scopes = (
            ("meter_serial", meter_serial),
            ("dispute_case_id", dispute_case_id),
            ("account_number", account_number),
        )
        provided = 0
        for field_name, value in scopes:
            if value is None:
                continue
            if not isinstance(value, str):
                return _refusal(
                    "INVALID_SCOPE",
                    "%s must be a string when supplied." % field_name,
                    field_name,
                )
            provided += 1
        if provided == 0:
            return _refusal(
                "UNSCOPED_QUERY",
                "At least one of meter_serial, dispute_case_id or account_number is required.",
                None,
            )
        if status is not None and status not in ("OPEN", "CERTIFIED"):
            return _refusal(
                "INVALID_SCOPE",
                "status accepts OPEN or CERTIFIED.",
                "status",
            )

        rows = []
        for case in sorted(self.config.cases.values(), key=lambda c: c.case_ref):
            if meter_serial is not None and case.meter_serial != meter_serial:
                continue
            if dispute_case_id is not None and case.dispute_case_id != dispute_case_id:
                continue
            if account_number is not None and case.account_number != account_number:
                continue
            if status is not None and case.status != status:
                continue
            current = self._current_certificate(case.case_ref)
            rows.append(
                {
                    "case_ref": case.case_ref,
                    "dispute_case_id": case.dispute_case_id,
                    "meter_serial": case.meter_serial,
                    "account_number": case.account_number,
                    "accuracy_class": case.accuracy_class,
                    "window_start": case.window_start,
                    "window_end": case.window_end,
                    "status": case.status,
                    "current_certificate_ref": current.certificate_ref if current else None,
                    "current_standing": current.standing if current else None,
                }
            )
        return {"cases": rows}

    @tool
    def get_case(self, case_ref: str) -> dict:
        """Return one bench docket with its evidence mirrors, runs and certificate chain.

        Args:
            case_ref: Exact case reference from find_cases, e.g. CASE-2026-0719-01.

        Returns:
            A dict with the docket fields, `evidence` (every mirror with its ACTIVE or VOID
            status), `runs` (each with its three test-point rows) and `certificates` (a chain
            summary per version with standing, status, supersession links and issued_at).
        """
        if not isinstance(case_ref, str) or case_ref.strip() == "":
            return _refusal(
                "CASE_NOT_FOUND",
                "No calibration case has that case_ref.",
                "case_ref",
            )
        case = self.config.cases.get(case_ref)
        if case is None:
            return _refusal(
                "CASE_NOT_FOUND",
                "No calibration case has that case_ref.",
                "case_ref",
            )

        evidence_rows = [
            _evidence_row(ev)
            for ev in sorted(
                [e for e in self.config.evidence.values() if e.case_ref == case.case_ref],
                key=lambda e: (_ref_sequence(e.evidence_ref), e.evidence_ref),
            )
        ]
        run_rows = [
            _run_row(run)
            for run in sorted(
                [r for r in self.config.runs.values() if r.case_ref == case.case_ref],
                key=lambda r: r.run_number,
            )
        ]
        cert_rows = [
            {
                "certificate_ref": cert.certificate_ref,
                "version": cert.version,
                "standing": cert.standing,
                "status": cert.status,
                "supersedes_version": cert.supersedes_version,
                "superseded_by_version": cert.superseded_by_version,
                "repair_order_ref": cert.repair_order_ref,
                "issued_at": cert.issued_at,
            }
            for cert in self._case_certificates(case.case_ref)
        ]
        return {
            "case_ref": case.case_ref,
            "dispute_case_id": case.dispute_case_id,
            "meter_serial": case.meter_serial,
            "account_number": case.account_number,
            "accuracy_class": case.accuracy_class,
            "quantity_code": case.quantity_code,
            "window_start": case.window_start,
            "window_end": case.window_end,
            "status": case.status,
            "opened_at": case.opened_at,
            "evidence": evidence_rows,
            "runs": run_rows,
            "certificates": cert_rows,
        }

    @tool
    def mirror_extraction_evidence(
        self,
        case_ref: str,
        extraction_ref: str,
        extraction_version: int,
        quantity_code: str,
        window_start: str,
        window_end: str,
        interval_count: int,
        total_kwh: float,
        valid_interval_count: int,
        estimated_interval_count: int,
    ) -> dict:
        """Mirror one ReadingArchive extraction version onto a case as immutable evidence.

        Refusals create nothing and leave state unchanged: CASE_NOT_FOUND,
        UNSUPPORTED_QUANTITY (only KWH; KW is out of scope), INVALID_EXTRACTION,
        WINDOW_MISMATCH, INVALID_COUNTS, INVALID_TOTAL, DUPLICATE_EVIDENCE.

        Args:
            case_ref: Case receiving the evidence, e.g. CASE-2026-0719-01.
            extraction_ref: ReadingArchive extraction reference exactly as published.
            extraction_version: ReadingArchive numbered version, an integer of at least 1.
            quantity_code: Quantity mirrored; KWH is accepted, KW is refused.
            window_start: America/Chicago local start without offset; must equal the case window_start.
            window_end: America/Chicago local inclusive end without offset; must equal the case window_end.
            interval_count: Number of intervals supplied by ReadingArchive, at least 1.
            total_kwh: Window total energy in kWh, at least 0.
            valid_interval_count: Intervals flagged VALID, at least 0.
            estimated_interval_count: Intervals flagged ESTIMATED, at least 0; VALID plus ESTIMATED must equal interval_count.

        Returns:
            The new evidence record with `evidence_ref`, `status` ACTIVE, the mirrored counts,
            `total_kwh` and `mirrored_at`; pass its evidence_ref to record_calibration_run.
        """
        if not isinstance(case_ref, str) or case_ref.strip() == "":
            return _refusal("CASE_NOT_FOUND", "No calibration case has that case_ref.", "case_ref")
        state = self.config.model_dump()
        case = state["cases"].get(case_ref)
        if case is None:
            return _refusal("CASE_NOT_FOUND", "No calibration case has that case_ref.", "case_ref")

        if not isinstance(quantity_code, str) or quantity_code != "KWH":
            return _refusal(
                "UNSUPPORTED_QUANTITY",
                "The bench compares energy only; quantity_code must be KWH (KW is out of scope).",
                "quantity_code",
            )
        if not _is_text(extraction_ref):
            return _refusal(
                "INVALID_EXTRACTION",
                "extraction_ref must be the non-blank ReadingArchive extraction reference.",
                "extraction_ref",
            )
        if not _is_int(extraction_version) or extraction_version < 1:
            return _refusal(
                "INVALID_EXTRACTION",
                "extraction_version must be an integer of at least 1.",
                "extraction_version",
            )
        if not isinstance(window_start, str) or window_start != case["window_start"]:
            return _refusal(
                "WINDOW_MISMATCH",
                "window_start must equal the case window_start %r." % case["window_start"],
                "window_start",
            )
        if not isinstance(window_end, str) or window_end != case["window_end"]:
            return _refusal(
                "WINDOW_MISMATCH",
                "window_end must equal the case window_end %r." % case["window_end"],
                "window_end",
            )
        if (
            not _is_int(interval_count)
            or interval_count < 1
            or not _is_int(valid_interval_count)
            or valid_interval_count < 0
            or not _is_int(estimated_interval_count)
            or estimated_interval_count < 0
            or valid_interval_count + estimated_interval_count != interval_count
        ):
            return _refusal(
                "INVALID_COUNTS",
                "interval_count must be an integer of at least 1 and equal valid_interval_count plus estimated_interval_count.",
                "interval_count",
            )
        if not _is_number(total_kwh) or float(total_kwh) < 0:
            return _refusal(
                "INVALID_TOTAL",
                "total_kwh must be a finite number of at least 0.",
                "total_kwh",
            )
        for existing in state["evidence"].values():
            if (
                existing["case_ref"] == case_ref
                and existing["status"] == "ACTIVE"
                and existing["extraction_ref"] == extraction_ref
                and existing["extraction_version"] == extraction_version
            ):
                return _refusal(
                    "DUPLICATE_EVIDENCE",
                    "An ACTIVE mirror with this extraction_ref and extraction_version already exists on the case.",
                    "extraction_version",
                )

        token = _docket_token(case["dispute_case_id"])
        sequence = 0
        while True:
            sequence += 1
            evidence_ref = "EV-%s-%02d" % (token, sequence)
            if evidence_ref not in state["evidence"]:
                break

        state["evidence"][evidence_ref] = {
            "evidence_ref": evidence_ref,
            "case_ref": case_ref,
            "extraction_ref": extraction_ref,
            "extraction_version": extraction_version,
            "quantity_code": "KWH",
            "window_start": window_start,
            "window_end": window_end,
            "interval_count": interval_count,
            "total_kwh": float(total_kwh),
            "valid_interval_count": valid_interval_count,
            "estimated_interval_count": estimated_interval_count,
            "status": "ACTIVE",
            "void_reason": None,
            "voided_at": None,
            "mirrored_at": state["current_time"],
        }
        new_state = MeterLabState(**state)
        self.config = new_state
        return _evidence_row(new_state.evidence[evidence_ref])

    @tool
    def void_extraction_evidence(self, evidence_ref: str, reason: str) -> dict:
        """Retire a locally mistranscribed evidence mirror without editing its content.

        The mirror keeps its source extraction_ref, version, counts, total and mirrored_at;
        it becomes VOID and can no longer support a new run. Certificates already issued
        keep naming it.

        Args:
            evidence_ref: Exact local evidence reference, e.g. EV-2026-0719-01.
            reason: Non-blank explanation of the local transcription error, stored verbatim.

        Returns:
            The updated evidence record with `status` VOID, `void_reason` and `voided_at`;
            refusals are EVIDENCE_NOT_FOUND, INVALID_REASON, EVIDENCE_ALREADY_VOID and
            EVIDENCE_IN_USE.
        """
        if not isinstance(evidence_ref, str) or evidence_ref.strip() == "":
            return _refusal(
                "EVIDENCE_NOT_FOUND", "No evidence mirror has that evidence_ref.", "evidence_ref"
            )
        state = self.config.model_dump()
        evidence = state["evidence"].get(evidence_ref)
        if evidence is None:
            return _refusal(
                "EVIDENCE_NOT_FOUND", "No evidence mirror has that evidence_ref.", "evidence_ref"
            )
        if not _is_text(reason):
            return _refusal(
                "INVALID_REASON",
                "reason must be a non-blank explanation of the transcription error.",
                "reason",
            )
        if evidence["status"] == "VOID":
            return _refusal(
                "EVIDENCE_ALREADY_VOID",
                "That evidence mirror is already VOID.",
                "evidence_ref",
            )
        for cert in state["certificates"].values():
            if (
                cert["case_ref"] == evidence["case_ref"]
                and cert["status"] == "ISSUED"
                and cert["evidence_ref"] == evidence_ref
            ):
                return _refusal(
                    "EVIDENCE_IN_USE",
                    "A current ISSUED certificate names this evidence; withdraw or supersede it before voiding the mirror.",
                    "evidence_ref",
                )
        evidence["status"] = "VOID"
        evidence["void_reason"] = reason
        evidence["voided_at"] = state["current_time"]
        new_state = MeterLabState(**state)
        self.config = new_state
        return _evidence_row(new_state.evidence[evidence_ref])

    @tool
    def record_calibration_run(
        self,
        case_ref: str,
        temperature_c: float,
        relative_humidity_pct: float,
        test_voltage_v: float,
        test_points: List[Dict[str, Union[str, int, float]]],
        trigger: Literal["INITIAL", "REPAIR_RETEST", "CORRECTION_REISSUE"],
        repair_order_ref: Optional[str] = None,
        repair_completed_at: Optional[str] = None,
        correction_reason: Optional[str] = None,
        replaces_version: Optional[int] = None,
        evidence_ref: Optional[str] = None,
    ) -> dict:
        """Run the three-point check and atomically issue its numbered PASS or FAIL certificate.

        The standing is derived only from the paired energies against the fixed CL-0.5
        +/-0.5000 percent tolerance, and the case must already carry an ACTIVE evidence mirror.
        INITIAL requires no earlier certificate. REPAIR_RETEST requires the current certificate
        to be ISSUED with FAIL standing plus a repair order reference and a completion instant
        at or after the case's earliest FAIL issuance and not after the current time.
        CORRECTION_REISSUE requires a non-blank reason and replaces_version equal to the latest
        certificate version. Every later issuance supersedes the prior latest version.

        Args:
            case_ref: Case being run, e.g. CASE-2026-0719-01.
            temperature_c: Ambient temperature in degrees Celsius, -10 through 50.
            relative_humidity_pct: Relative humidity in percent, 0 through 100.
            test_voltage_v: Three-phase test voltage in volts, greater than 0.
            test_points: Exactly three objects, one per catalog code, each with test_point_code
                (TP-5, TP-50 or TP-100), reference_energy_kwh (greater than 0) and
                measured_energy_kwh (at least 0).
            trigger: INITIAL, REPAIR_RETEST or CORRECTION_REISSUE.
            repair_order_ref: RepairDesk repair order, required for REPAIR_RETEST and ignored otherwise.
            repair_completed_at: ISO 8601 repair completion instant with offset, required for REPAIR_RETEST.
            correction_reason: Non-blank reason, required for CORRECTION_REISSUE.
            replaces_version: Certificate version being replaced, required for CORRECTION_REISSUE.
            evidence_ref: ACTIVE mirror on the case; defaults to the latest ACTIVE mirror.

        Returns:
            The issued certificate with `certificate_ref`, `version`, `standing`,
            `failed_test_points`, the full `test_points` table, supersession links and
            `issued_at`; refusals list their code under `error` and leave state unchanged.
        """
        if not isinstance(case_ref, str) or case_ref.strip() == "":
            return _refusal("CASE_NOT_FOUND", "No calibration case has that case_ref.", "case_ref")
        state = self.config.model_dump()
        case = state["cases"].get(case_ref)
        if case is None:
            return _refusal("CASE_NOT_FOUND", "No calibration case has that case_ref.", "case_ref")

        case_evidence = [e for e in state["evidence"].values() if e["case_ref"] == case_ref]
        if evidence_ref is None:
            active = [e for e in case_evidence if e["status"] == "ACTIVE"]
            if not active:
                return _refusal(
                    "NO_EVIDENCE",
                    "No ACTIVE extraction evidence is mirrored on this case; call mirror_extraction_evidence first.",
                    "evidence_ref",
                )
            evidence = sorted(
                active, key=lambda e: (_ref_sequence(e["evidence_ref"]), e["evidence_ref"])
            )[-1]
        else:
            if not isinstance(evidence_ref, str) or evidence_ref.strip() == "":
                return _refusal(
                    "NO_EVIDENCE",
                    "evidence_ref must be an evidence reference mirrored on this case.",
                    "evidence_ref",
                )
            evidence = state["evidence"].get(evidence_ref)
            if evidence is None or evidence["case_ref"] != case_ref:
                return _refusal(
                    "NO_EVIDENCE",
                    "No evidence mirror on this case has that evidence_ref.",
                    "evidence_ref",
                )
            if evidence["status"] != "ACTIVE":
                return _refusal(
                    "EVIDENCE_VOID",
                    "That evidence mirror is VOID; mirror a corrected transcription and run against it.",
                    "evidence_ref",
                )

        if not _is_number(temperature_c) or not (-10 <= float(temperature_c) <= 50):
            return _refusal(
                "INVALID_AMBIENT",
                "temperature_c must be a number from -10 through 50 degrees Celsius.",
                "temperature_c",
            )
        if not _is_number(relative_humidity_pct) or not (0 <= float(relative_humidity_pct) <= 100):
            return _refusal(
                "INVALID_AMBIENT",
                "relative_humidity_pct must be a number from 0 through 100 percent.",
                "relative_humidity_pct",
            )
        if not _is_number(test_voltage_v) or float(test_voltage_v) <= 0:
            return _refusal(
                "INVALID_AMBIENT",
                "test_voltage_v must be a number greater than 0 volts.",
                "test_voltage_v",
            )

        if not isinstance(test_points, list):
            return _refusal(
                "INVALID_TEST_POINTS",
                "test_points must be a list with exactly one entry each for TP-5, TP-50 and TP-100.",
                "test_points",
            )
        computed: Dict[str, dict] = {}
        for entry in test_points:
            if not isinstance(entry, dict):
                return _refusal(
                    "INVALID_TEST_POINTS",
                    "Each test point must be an object with test_point_code, reference_energy_kwh and measured_energy_kwh.",
                    "test_points",
                )
            code = entry.get("test_point_code")
            if not isinstance(code, str) or code not in TEST_POINT_LOADS:
                return _refusal(
                    "INVALID_TEST_POINTS",
                    "Each test point needs test_point_code TP-5, TP-50 or TP-100.",
                    "test_point_code",
                )
            if code in computed:
                return _refusal(
                    "INVALID_TEST_POINTS",
                    "Duplicate test point %s; exactly one entry per catalog code is required." % code,
                    "test_points",
                )
            reference = entry.get("reference_energy_kwh")
            measured = entry.get("measured_energy_kwh")
            if not _is_number(reference) or float(reference) <= 0:
                return _refusal(
                    "INVALID_TEST_POINTS",
                    "reference_energy_kwh must be a finite number greater than 0 for %s." % code,
                    "reference_energy_kwh",
                )
            if not _is_number(measured) or float(measured) < 0:
                return _refusal(
                    "INVALID_TEST_POINTS",
                    "measured_energy_kwh must be a finite number of at least 0 for %s." % code,
                    "measured_energy_kwh",
                )
            error = (float(measured) - float(reference)) / float(reference) * 100.0
            if not math.isfinite(error):
                return _refusal(
                    "INVALID_TEST_POINTS",
                    "The percentage error for %s is not a finite number." % code,
                    "reference_energy_kwh",
                )
            computed[code] = {
                "test_point_code": code,
                "load_percent": TEST_POINT_LOADS[code],
                "reference_energy_kwh": float(reference),
                "measured_energy_kwh": float(measured),
                "error_percent": error,
                "within_tolerance": abs(_round_error(error)) <= TOLERANCE_PERCENT,
            }
        if len(computed) != len(TEST_POINT_ORDER):
            missing = [code for code in TEST_POINT_ORDER if code not in computed]
            return _refusal(
                "INVALID_TEST_POINTS",
                "The full three-point set is required for a determination; missing %s."
                % ", ".join(missing),
                "test_points",
            )
        point_rows = [computed[code] for code in TEST_POINT_ORDER]
        failed = [row["test_point_code"] for row in point_rows if not row["within_tolerance"]]
        standing = "FAIL" if failed else "PASS"

        if not isinstance(trigger, str) or trigger not in (
            "INITIAL",
            "REPAIR_RETEST",
            "CORRECTION_REISSUE",
        ):
            return _refusal(
                "INVALID_TRIGGER",
                "trigger accepts INITIAL, REPAIR_RETEST or CORRECTION_REISSUE.",
                "trigger",
            )

        case_certs = sorted(
            [c for c in state["certificates"].values() if c["case_ref"] == case_ref],
            key=lambda c: c["version"],
        )
        latest = case_certs[-1] if case_certs else None
        run_repair_order: Optional[str] = None
        run_repair_completed: Optional[str] = None
        run_correction_reason: Optional[str] = None
        run_replaces: Optional[int] = None

        if trigger == "INITIAL":
            if latest is not None:
                return _refusal(
                    "INITIAL_ALREADY_CERTIFIED",
                    "This case already has certificate %s; use REPAIR_RETEST or CORRECTION_REISSUE."
                    % latest["certificate_ref"],
                    "trigger",
                )
        elif trigger == "REPAIR_RETEST":
            if latest is None or latest["status"] != "ISSUED" or latest["standing"] != "FAIL":
                return _refusal(
                    "NO_CURRENT_FAILURE",
                    "A repair re-test needs a current ISSUED certificate with FAIL standing.",
                    "trigger",
                )
            if not _is_text(repair_order_ref):
                return _refusal(
                    "INVALID_REPAIR_CLAIM",
                    "repair_order_ref must be the non-blank RepairDesk repair-order reference.",
                    "repair_order_ref",
                )
            completed = _parse_instant(repair_completed_at)
            now_instant = _parse_instant(state["current_time"])
            fail_instants = [
                _parse_instant(c["issued_at"])
                for c in case_certs
                if c["standing"] == "FAIL"
            ]
            fail_instants = [instant for instant in fail_instants if instant is not None]
            if completed is None or now_instant is None or not fail_instants:
                return _refusal(
                    "INVALID_REPAIR_CLAIM",
                    "repair_completed_at must be an ISO 8601 instant with offset between the earliest FAIL issuance and the current time.",
                    "repair_completed_at",
                )
            if completed < min(fail_instants) or completed > now_instant:
                return _refusal(
                    "INVALID_REPAIR_CLAIM",
                    "repair_completed_at must be at or after the earliest FAIL certificate issued_at and not after current_time.",
                    "repair_completed_at",
                )
            run_repair_order = repair_order_ref
            run_repair_completed = repair_completed_at
        else:
            if not _is_text(correction_reason):
                return _refusal(
                    "INVALID_CORRECTION",
                    "correction_reason must be a non-blank explanation of the corrected record.",
                    "correction_reason",
                )
            if (
                not _is_int(replaces_version)
                or latest is None
                or latest["version"] != replaces_version
                or latest["status"] not in ("ISSUED", "WITHDRAWN")
            ):
                return _refusal(
                    "INVALID_CORRECTION",
                    "replaces_version must equal the latest certificate version on the case, whose status is ISSUED or WITHDRAWN.",
                    "replaces_version",
                )
            run_correction_reason = correction_reason
            run_replaces = replaces_version

        version = (latest["version"] + 1) if latest is not None else 1
        token = _docket_token(case["dispute_case_id"])
        cert_ref = "CERT-%s-V%d" % (token, version)
        now = state["current_time"]

        if latest is not None:
            prior = state["certificates"][latest["certificate_ref"]]
            prior["superseded_by_version"] = version
            if prior["status"] == "ISSUED":
                prior["status"] = "SUPERSEDED"

        run_key = "%s#%d" % (case_ref, version)
        state["runs"][run_key] = {
            "run_number": version,
            "case_ref": case_ref,
            "performed_at": now,
            "trigger": trigger,
            "evidence_ref": evidence["evidence_ref"],
            "temperature_c": float(temperature_c),
            "relative_humidity_pct": float(relative_humidity_pct),
            "test_voltage_v": float(test_voltage_v),
            "test_points": [dict(row) for row in point_rows],
            "overall_standing": standing,
            "repair_order_ref": run_repair_order,
            "repair_completed_at": run_repair_completed,
            "correction_reason": run_correction_reason,
            "replaces_version": run_replaces,
        }
        state["certificates"][cert_ref] = {
            "certificate_ref": cert_ref,
            "version": version,
            "case_ref": case_ref,
            "run_number": version,
            "meter_serial": case["meter_serial"],
            "account_number": case["account_number"],
            "dispute_case_id": case["dispute_case_id"],
            "standing": standing,
            "accuracy_class": case["accuracy_class"],
            "tolerance_percent": TOLERANCE_PERCENT,
            "test_points": [dict(row) for row in point_rows],
            "failed_test_points": failed,
            "temperature_c": float(temperature_c),
            "relative_humidity_pct": float(relative_humidity_pct),
            "test_voltage_v": float(test_voltage_v),
            "evidence_ref": evidence["evidence_ref"],
            "extraction_ref": evidence["extraction_ref"],
            "extraction_version": evidence["extraction_version"],
            "supersedes_version": latest["version"] if latest is not None else None,
            "superseded_by_version": None,
            "status": "ISSUED",
            "repair_order_ref": run_repair_order,
            "repair_completed_at": run_repair_completed,
            "correction_reason": run_correction_reason,
            "issued_at": now,
            "issued_by": "calibration_technician",
            "withdrawal_reason": None,
            "withdrawn_at": None,
        }
        state["cases"][case_ref]["status"] = "CERTIFIED"
        new_state = MeterLabState(**state)
        self.config = new_state
        return _certificate_row(new_state.certificates[cert_ref])

    @tool
    def get_certificate(self, certificate_ref: str) -> dict:
        """Read one exact certificate version, including superseded and withdrawn versions.

        Args:
            certificate_ref: Exact version-bearing reference, e.g. CERT-2026-0719-V1.

        Returns:
            The complete immutable certificate: `standing`, `status`, `failed_test_points`,
            the full `test_points` table with each `error_percent`, `tolerance_percent`, the
            ambient snapshot, `evidence_ref`/`extraction_ref`/`extraction_version`,
            `repair_order_ref`, and the `supersedes_version`/`superseded_by_version` chain.
            Unknown references return a CERTIFICATE_NOT_FOUND refusal.
        """
        if not isinstance(certificate_ref, str) or certificate_ref.strip() == "":
            return _refusal(
                "CERTIFICATE_NOT_FOUND",
                "No certificate has that certificate_ref.",
                "certificate_ref",
            )
        cert = self.config.certificates.get(certificate_ref)
        if cert is None:
            return _refusal(
                "CERTIFICATE_NOT_FOUND",
                "No certificate has that certificate_ref.",
                "certificate_ref",
            )
        return _certificate_row(cert)

    @tool
    def withdraw_certificate(self, certificate_ref: str, reason: str) -> dict:
        """Retire a mistaken current certificate without editing its recorded content.

        The certificate becomes WITHDRAWN and keeps its standing, test-point table, evidence
        identity and repair lineage; a later CORRECTION_REISSUE naming its version may replace it.

        Args:
            certificate_ref: Exact current certificate reference, e.g. CERT-2026-0719-V1.
            reason: Non-blank explanation of the invalid issuance, stored verbatim.

        Returns:
            The updated certificate with `status` WITHDRAWN, `withdrawal_reason` and
            `withdrawn_at`; refusals are CERTIFICATE_NOT_FOUND, INVALID_REASON,
            SUPERSEDED_CERTIFICATE and ALREADY_WITHDRAWN.
        """
        if not isinstance(certificate_ref, str) or certificate_ref.strip() == "":
            return _refusal(
                "CERTIFICATE_NOT_FOUND",
                "No certificate has that certificate_ref.",
                "certificate_ref",
            )
        state = self.config.model_dump()
        cert = state["certificates"].get(certificate_ref)
        if cert is None:
            return _refusal(
                "CERTIFICATE_NOT_FOUND",
                "No certificate has that certificate_ref.",
                "certificate_ref",
            )
        if not _is_text(reason):
            return _refusal(
                "INVALID_REASON",
                "reason must be a non-blank explanation of the invalid issuance.",
                "reason",
            )
        if cert["status"] == "SUPERSEDED":
            return _refusal(
                "SUPERSEDED_CERTIFICATE",
                "Only a current ISSUED certificate can be withdrawn.",
                "certificate_ref",
            )
        if cert["status"] == "WITHDRAWN":
            return _refusal(
                "ALREADY_WITHDRAWN",
                "That certificate is already WITHDRAWN.",
                "certificate_ref",
            )
        cert["status"] = "WITHDRAWN"
        cert["withdrawal_reason"] = reason
        cert["withdrawn_at"] = state["current_time"]
        new_state = MeterLabState(**state)
        self.config = new_state
        return _certificate_row(new_state.certificates[certificate_ref])


TOOL_CLASS = CalibrationBench
