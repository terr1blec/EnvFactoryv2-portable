"""RepairDesk — the meter-shop maintenance planner's work-order system at MeterLab.

Larkin Municipal Utilities, Larkin, Iowa.  Calibration certificate versions arrive as
claims from the lab bench; exactly one repair order may be opened per failed meter
certificate, its completion is recorded with evidence, and it is closed only against a
superseding PASS certificate that names the same meter and the same order lineage.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, time as dtime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # America/Chicago; fixed CDT offset fallback for environments without tzdata
    from zoneinfo import ZoneInfo

    _CHICAGO = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - fallback only
    _CHICAGO = timezone(timedelta(hours=-5))

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

#: Shared, read-only mirror of the accuracy classes in service: class -> tolerance (percent).
ACCURACY_CLASSES: Dict[str, float] = {"CL-0.5": 0.5}
TEST_POINTS: Tuple[str, ...] = ("TP-5", "TP-50", "TP-100")
DISPOSITIONS: Tuple[str, ...] = ("ADJUSTED", "REPAIRED", "NO_DEFECT_FOUND")
ORDER_STATUSES: Tuple[str, ...] = ("OPEN", "COMPLETION_RECORDED", "CLOSED", "VOID")
STANDINGS: Tuple[str, ...] = ("PASS", "FAIL")
CURRENCY_STATUSES: Tuple[str, ...] = ("CURRENT", "SUPERSEDED")

LAB_OPEN = dtime(7, 30)
LAB_CLOSE = dtime(16, 0)

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# --------------------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------------------
class FailedTestPoint(BaseModel):
    """One test point the bench measured outside tolerance."""

    test_point_code: Literal["TP-5", "TP-50", "TP-100"]
    error_percent: float


class ReceivedCertificateVersion(BaseModel):
    """Immutable local mirror of one calibration certificate version claimed by the bench."""

    certificate_ref: str
    version: int = Field(ge=1)
    standing: Literal["PASS", "FAIL"]
    meter_serial: str
    account: str
    case_ref: str
    accuracy_class: Literal["CL-0.5"]
    tolerance_percent: float
    failed_test_points: List[FailedTestPoint] = Field(default_factory=list)
    repair_order_ref: Optional[str] = None
    issued_at: str
    received_at: str
    currency_status: Literal["CURRENT", "SUPERSEDED"] = "CURRENT"
    superseded_by_version: Optional[int] = None


class OriginatingCertificate(BaseModel):
    """Immutable snapshot of the FAIL version that justified a repair order."""

    certificate_ref: str
    version: int
    standing: Literal["PASS", "FAIL"]
    failed_test_points: List[FailedTestPoint] = Field(default_factory=list)


class ClosingCertificate(BaseModel):
    """Evidence accepted at closure: the superseding PASS version."""

    certificate_ref: str
    version: int
    standing: Literal["PASS"]
    issued_at: str


class OrderEvent(BaseModel):
    """Append-only record of one repair-order transition."""

    at: str
    event_type: Literal["OPENED", "COMPLETION_RECORDED", "CLOSED", "VOIDED"]
    from_status: Optional[Literal["OPEN", "COMPLETION_RECORDED", "CLOSED", "VOID"]] = None
    to_status: Literal["OPEN", "COMPLETION_RECORDED", "CLOSED", "VOID"]
    certificate_ref: Optional[str] = None
    certificate_version: Optional[int] = None
    note: str


class RepairOrder(BaseModel):
    """The planner's repair record for one failed meter certificate version."""

    ro_ref: str
    status: Literal["OPEN", "COMPLETION_RECORDED", "CLOSED", "VOID"]
    meter_serial: str
    account: str
    case_ref: str
    accuracy_class: Literal["CL-0.5"]
    tolerance_percent: float
    originating_certificate: OriginatingCertificate
    opened_at: str
    disposition_code: Optional[Literal["ADJUSTED", "REPAIRED", "NO_DEFECT_FOUND"]] = None
    work_performed: Optional[str] = None
    completion_evidence: Optional[str] = None
    completed_at: Optional[str] = None
    closed_at: Optional[str] = None
    closing_certificate: Optional[ClosingCertificate] = None
    void_reason: Optional[str] = None
    voided_at: Optional[str] = None
    history: List[OrderEvent] = Field(default_factory=list)


class RepairDeskState(BaseModel):
    """Complete RepairDesk state; a valid state exists from an empty dict."""

    current_time: str = OPENING_INSTANT
    certificates: Dict[str, ReceivedCertificateVersion] = Field(default_factory=dict)
    repair_orders: Dict[str, RepairOrder] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    FailedTestPoint,
    ReceivedCertificateVersion,
    OriginatingCertificate,
    ClosingCertificate,
    OrderEvent,
    RepairOrder,
    RepairDeskState,
]

#: The opening world holds no certificate and no repair order: every record below is
#: either a wire received by a public tool or an order a public tool creates, so neither
#: Seed nor Advance may author them.
AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": ["/certificates", "/repair_orders", "/current_time"],
    "collections": {"/repair_orders": {"key": "ro_ref"}},
}


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------
def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _cert_key(certificate_ref: str, version: int) -> str:
    return "%s#%d" % (certificate_ref, version)


def _parse_instant(value: object) -> Optional[datetime]:
    """Parse an ISO 8601 date-time instant; naive values are America/Chicago local."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if "T" not in raw and "t" not in raw:
        return None
    candidate = raw.replace("Z", "+00:00").replace("z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_CHICAGO)
    return parsed.astimezone(timezone.utc)


def _render_local(instant: datetime) -> str:
    return instant.astimezone(_CHICAGO).isoformat()


def _now_instant(state: RepairDeskState) -> datetime:
    now = _parse_instant(state.current_time)
    if now is None:
        raise ValueError("The environment clock current_time is not a valid ISO 8601 date-time.")
    return now


def _in_lab_hours(instant: datetime) -> bool:
    local = instant.astimezone(_CHICAGO)
    if local.weekday() > 4:
        return False
    moment = local.time().replace(tzinfo=None)
    return LAB_OPEN <= moment <= LAB_CLOSE


def _parse_failed_points(raw: object) -> Tuple[List[FailedTestPoint], Optional[dict]]:
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return [], _error(
            "INVALID_ARGUMENT",
            "failed_test_points must be a list of {test_point_code, error_percent} objects.",
            "failed_test_points",
        )
    points: List[FailedTestPoint] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            return [], _error(
                "INVALID_ARGUMENT",
                "failed_test_points[%d] must be an object with test_point_code and error_percent." % index,
                "failed_test_points",
            )
        code = item.get("test_point_code")
        if not isinstance(code, str) or code not in TEST_POINTS:
            return [], _error(
                "INVALID_ARGUMENT",
                "failed_test_points[%d].test_point_code must be one of TP-5, TP-50, TP-100." % index,
                "failed_test_points",
            )
        error_percent = item.get("error_percent")
        if not _is_number(error_percent):
            return [], _error(
                "INVALID_ARGUMENT",
                "failed_test_points[%d].error_percent must be a finite number of percent." % index,
                "failed_test_points",
            )
        points.append(FailedTestPoint(test_point_code=code, error_percent=float(error_percent)))
    return points, None


def _case_suffix(case_ref: str) -> str:
    """BD-2026-0719 -> 2026-0719 (the case reference without its leading letter prefix)."""
    match = re.match(r"^[A-Za-z]+[-_]?", case_ref)
    suffix = case_ref[match.end():] if match else case_ref
    return suffix or case_ref or "CASE"


def _next_ro_ref(orders: Dict[str, dict], case_ref: str) -> str:
    prefix = "RO-%s-" % _case_suffix(case_ref)
    highest = 0
    for ref in orders:
        if ref.startswith(prefix):
            tail = ref[len(prefix):]
            if tail.isdigit():
                highest = max(highest, int(tail))
    sequence = highest + 1
    candidate = "%s%02d" % (prefix, sequence)
    while candidate in orders:
        sequence += 1
        candidate = "%s%02d" % (prefix, sequence)
    return candidate


def _certificate_payload(cert: ReceivedCertificateVersion) -> dict:
    return {
        "certificate_ref": cert.certificate_ref,
        "version": cert.version,
        "standing": cert.standing,
        "meter_serial": cert.meter_serial,
        "account": cert.account,
        "case_ref": cert.case_ref,
        "accuracy_class": cert.accuracy_class,
        "tolerance_percent": cert.tolerance_percent,
        "failed_test_points": [
            {"test_point_code": point.test_point_code, "error_percent": point.error_percent}
            for point in cert.failed_test_points
        ],
        "repair_order_ref": cert.repair_order_ref,
        "issued_at": cert.issued_at,
        "received_at": cert.received_at,
        "currency_status": cert.currency_status,
        "superseded_by_version": cert.superseded_by_version,
    }


def _order_payload(order: RepairOrder) -> dict:
    closing = None
    if order.closing_certificate is not None:
        closing = {
            "certificate_ref": order.closing_certificate.certificate_ref,
            "version": order.closing_certificate.version,
            "standing": order.closing_certificate.standing,
            "issued_at": order.closing_certificate.issued_at,
        }
    return {
        "ro_ref": order.ro_ref,
        "status": order.status,
        "meter_serial": order.meter_serial,
        "account": order.account,
        "case_ref": order.case_ref,
        "accuracy_class": order.accuracy_class,
        "tolerance_percent": order.tolerance_percent,
        "originating_certificate": {
            "certificate_ref": order.originating_certificate.certificate_ref,
            "version": order.originating_certificate.version,
            "standing": order.originating_certificate.standing,
            "failed_test_points": [
                {"test_point_code": point.test_point_code, "error_percent": point.error_percent}
                for point in order.originating_certificate.failed_test_points
            ],
        },
        "opened_at": order.opened_at,
        "disposition_code": order.disposition_code,
        "work_performed": order.work_performed,
        "completion_evidence": order.completion_evidence,
        "completed_at": order.completed_at,
        "closed_at": order.closed_at,
        "closing_certificate": closing,
        "void_reason": order.void_reason,
        "voided_at": order.voided_at,
        "history": [
            {
                "at": event.at,
                "event_type": event.event_type,
                "from_status": event.from_status,
                "to_status": event.to_status,
                "certificate_ref": event.certificate_ref,
                "certificate_version": event.certificate_version,
                "note": event.note,
            }
            for event in order.history
        ],
    }


def _same_claim(existing: ReceivedCertificateVersion, candidate: ReceivedCertificateVersion) -> bool:
    if existing.standing != candidate.standing:
        return False
    if existing.meter_serial != candidate.meter_serial:
        return False
    if existing.account != candidate.account:
        return False
    if existing.case_ref != candidate.case_ref:
        return False
    if existing.accuracy_class != candidate.accuracy_class:
        return False
    if existing.repair_order_ref != candidate.repair_order_ref:
        return False
    left = [(point.test_point_code, point.error_percent) for point in existing.failed_test_points]
    right = [(point.test_point_code, point.error_percent) for point in candidate.failed_test_points]
    if left != right:
        return False
    return _parse_instant(existing.issued_at) == _parse_instant(candidate.issued_at)


# --------------------------------------------------------------------------------------
# Authoring invariant hook (Seed / Advance)
# --------------------------------------------------------------------------------------
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants Seed/Advance must respect; the host owns paths, clock and counters."""
    if mode not in ("seed", "advance"):
        raise ValueError("Unknown authoring mode %r; expected 'seed' or 'advance'." % (mode,))

    certificates = after.get("certificates") or {}
    orders = after.get("repair_orders") or {}
    before_certificates = before.get("certificates") or {}
    before_orders = before.get("repair_orders") or {}

    for key, cert in certificates.items():
        if key != _cert_key(cert.get("certificate_ref"), cert.get("version")):
            raise ValueError(
                "Certificate record %r must be keyed by '<certificate_ref>#<version>' for %r version %r."
                % (key, cert.get("certificate_ref"), cert.get("version"))
            )

    families: Dict[str, List[int]] = {}
    for cert in certificates.values():
        families.setdefault(cert.get("certificate_ref"), []).append(cert.get("version"))
    for ref, versions in families.items():
        highest = max(versions)
        for cert in certificates.values():
            if cert.get("certificate_ref") != ref:
                continue
            if cert.get("version") == highest:
                if cert.get("currency_status") != "CURRENT" or cert.get("superseded_by_version") is not None:
                    raise ValueError(
                        "Certificate %r version %r is the highest received version, so its currency_status must be "
                        "CURRENT with superseded_by_version null; got %r / %r."
                        % (ref, cert.get("version"), cert.get("currency_status"), cert.get("superseded_by_version"))
                    )
            else:
                if cert.get("currency_status") != "SUPERSEDED" or cert.get("superseded_by_version") != highest:
                    raise ValueError(
                        "Certificate %r version %r is superseded by version %r, so currency_status must be "
                        "SUPERSEDED with superseded_by_version %r; got %r / %r."
                        % (
                            ref,
                            cert.get("version"),
                            highest,
                            highest,
                            cert.get("currency_status"),
                            cert.get("superseded_by_version"),
                        )
                    )

    for key, previous in before_certificates.items():
        current = certificates.get(key)
        if current is None:
            raise ValueError(
                "Received certificate %r version %r cannot be removed; received evidence is immutable."
                % (previous.get("certificate_ref"), previous.get("version"))
            )
        for field in (
            "certificate_ref",
            "version",
            "standing",
            "meter_serial",
            "account",
            "case_ref",
            "accuracy_class",
            "tolerance_percent",
            "failed_test_points",
            "repair_order_ref",
            "issued_at",
            "received_at",
        ):
            if current.get(field) != previous.get(field):
                raise ValueError(
                    "Certificate %r version %r field %r cannot be changed once received."
                    % (previous.get("certificate_ref"), previous.get("version"), field)
                )

    slots: Dict[Tuple[str, str], str] = {}
    for ro_ref, order in orders.items():
        if order.get("ro_ref") != ro_ref:
            raise ValueError(
                "Repair order record %r must be keyed by its own ro_ref; got %r." % (ro_ref, order.get("ro_ref"))
            )
        origin = order.get("originating_certificate") or {}
        cert = certificates.get(_cert_key(origin.get("certificate_ref"), origin.get("version")))
        if cert is None:
            raise ValueError(
                "Repair order %r field originating_certificate names certificate %r version %r, which has not been "
                "received; receive that certificate version first."
                % (ro_ref, origin.get("certificate_ref"), origin.get("version"))
            )
        if cert.get("standing") != "FAIL":
            raise ValueError(
                "Repair order %r field originating_certificate names certificate %r version %r standing %r; only a "
                "FAIL version may authorise a repair order."
                % (ro_ref, cert.get("certificate_ref"), cert.get("version"), cert.get("standing"))
            )
        if (
            cert.get("meter_serial") != order.get("meter_serial")
            or cert.get("account") != order.get("account")
            or cert.get("case_ref") != order.get("case_ref")
        ):
            raise ValueError(
                "Repair order %r field meter_serial/account/case_ref must equal the originating certificate's "
                "%r/%r/%r; got %r/%r/%r."
                % (
                    ro_ref,
                    cert.get("meter_serial"),
                    cert.get("account"),
                    cert.get("case_ref"),
                    order.get("meter_serial"),
                    order.get("account"),
                    order.get("case_ref"),
                )
            )
        if order.get("status") != "VOID":
            slot = (order.get("meter_serial"), order.get("case_ref"))
            if slot in slots:
                raise ValueError(
                    "Repair orders %r and %r both stand for meter %r case %r; at most one non-void order is allowed "
                    "per meter and case." % (slots[slot], ro_ref, slot[0], slot[1])
                )
            slots[slot] = ro_ref
        if order.get("status") == "CLOSED":
            closing = order.get("closing_certificate") or {}
            closing_cert = certificates.get(_cert_key(closing.get("certificate_ref"), closing.get("version")))
            if closing_cert is None:
                raise ValueError(
                    "Repair order %r field closing_certificate names certificate %r version %r, which has not been "
                    "received." % (ro_ref, closing.get("certificate_ref"), closing.get("version"))
                )
            if closing_cert.get("standing") != "PASS":
                raise ValueError(
                    "Repair order %r field closing_certificate names certificate %r version %r standing %r; only a "
                    "PASS version may close an order."
                    % (ro_ref, closing_cert.get("certificate_ref"), closing_cert.get("version"), closing_cert.get("standing"))
                )
            if closing_cert.get("repair_order_ref") != ro_ref:
                raise ValueError(
                    "Repair order %r field closing_certificate names certificate %r version %r whose "
                    "repair_order_ref is %r; closure requires the certificate to name %r."
                    % (
                        ro_ref,
                        closing_cert.get("certificate_ref"),
                        closing_cert.get("version"),
                        closing_cert.get("repair_order_ref"),
                        ro_ref,
                    )
                )
            if closing_cert.get("version") <= origin.get("version"):
                raise ValueError(
                    "Repair order %r field closing_certificate version %r must be strictly newer than the "
                    "originating version %r." % (ro_ref, closing_cert.get("version"), origin.get("version"))
                )

    for ro_ref, previous in before_orders.items():
        current = orders.get(ro_ref)
        if current is None:
            raise ValueError("Repair order %r cannot be removed; maintenance history is retained." % ro_ref)
        if previous.get("status") in ("CLOSED", "VOID") and current != previous:
            raise ValueError(
                "Repair order %r is %r and terminal; its originating certificate, completion, closure and history "
                "records cannot be changed." % (ro_ref, previous.get("status"))
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class RepairDesk:
    """MeterLab repair desk: certificate intake, repair orders and evidence-gated closure."""

    def __init__(self, config: dict):
        self.config = RepairDeskState(**config)

    # -- plumbing ----------------------------------------------------------------------
    def _candidate(self) -> dict:
        return self.config.model_dump()

    def _install(self, candidate: dict) -> None:
        self.config = RepairDeskState(**candidate)

    def _certificate(self, certificate_ref: str, version: int) -> Optional[ReceivedCertificateVersion]:
        return self.config.certificates.get(_cert_key(certificate_ref, version))

    def _order(self, ro_ref: str) -> Optional[RepairOrder]:
        return self.config.repair_orders.get(ro_ref)

    # -- certificate intake and reads --------------------------------------------------
    @tool
    def receive_certificate(
        self,
        certificate_ref: str,
        version: int,
        standing: Literal["PASS", "FAIL"],
        meter_serial: str,
        account: str,
        case_ref: str,
        accuracy_class: Literal["CL-0.5"],
        issued_at: DateTimeStr,
        failed_test_points: Optional[List[Dict[str, Union[str, int, float]]]] = None,
        repair_order_ref: Optional[str] = None,
    ) -> dict:
        """Record a calibration certificate version issued by the lab bench as received evidence.

        The claim is mirrored, never re-graded. A FAIL claim must name at least one failed test
        point whose error magnitude exceeds the CL-0.5 tolerance of 0.5 percent; a PASS claim must
        name none. Identity is (certificate_ref, version): re-posting an identical claim returns
        the existing record with created=false, a different payload under that identity is
        refused, and a newer received version persistently marks lower versions SUPERSEDED.

        Args:
            certificate_ref: Opaque certificate family reference exactly as the bench issued it.
            version: Certificate version number, 1 or greater; higher versions supersede lower ones.
            standing: Bench standing, PASS or FAIL.
            meter_serial: Meter serial named by the bench, for example M-44871.
            account: Service account named by the bench, for example SVC-20418.
            case_ref: Dispute case reference named by the bench, for example BD-2026-0719.
            accuracy_class: Accuracy class of the tested meter; only CL-0.5 is in service.
            issued_at: Instant the bench issued this version, ISO 8601 date-time, not later than
                the current time.
            failed_test_points: List of {test_point_code: TP-5|TP-50|TP-100, error_percent: number}
                objects outside tolerance; non-empty for FAIL, omitted or empty for PASS.
            repair_order_ref: Repair order reference this version names as lineage, or null.

        Returns:
            {created, certificate} where certificate carries the full mirrored record including
            tolerance_percent, currency_status and superseded_by_version. Refusals return
            {error: {code, message, field}} and leave state unchanged.
        """
        if not isinstance(certificate_ref, str):
            return _error("INVALID_ARGUMENT", "certificate_ref must be a string.", "certificate_ref")
        if not _is_int(version):
            return _error("INVALID_ARGUMENT", "version must be an integer.", "version")
        if version < 1:
            return _error("INVALID_ARGUMENT", "version must be 1 or greater.", "version")
        if not isinstance(standing, str) or standing not in STANDINGS:
            return _error("INVALID_ARGUMENT", "standing must be PASS or FAIL.", "standing")
        for name, value in (("meter_serial", meter_serial), ("account", account), ("case_ref", case_ref)):
            if not isinstance(value, str):
                return _error("INVALID_ARGUMENT", "%s must be a string." % name, name)
        if not isinstance(accuracy_class, str) or accuracy_class not in ACCURACY_CLASSES:
            return _error(
                "INVALID_ARGUMENT",
                "accuracy_class must be CL-0.5, the only class in service.",
                "accuracy_class",
            )
        if repair_order_ref is not None and not isinstance(repair_order_ref, str):
            return _error(
                "INVALID_ARGUMENT", "repair_order_ref must be a string or null.", "repair_order_ref"
            )
        points, problem = _parse_failed_points(failed_test_points)
        if problem is not None:
            return problem
        issued = _parse_instant(issued_at)
        if issued is None:
            return _error(
                "INVALID_ARGUMENT",
                "issued_at must be an ISO 8601 date-time such as 2026-07-20T08:40:00-05:00.",
                "issued_at",
            )
        now = _now_instant(self.config)
        if issued > now:
            return _error(
                "CERTIFICATE_ISSUED_IN_FUTURE",
                "issued_at %s is later than the current time %s."
                % (_render_local(issued), _render_local(now)),
                "issued_at",
            )
        tolerance = ACCURACY_CLASSES[accuracy_class]
        if standing == "FAIL":
            if not points or not any(abs(point.error_percent) > tolerance for point in points):
                return _error(
                    "CLAIM_INCONSISTENT",
                    "A FAIL certificate must name at least one failed test point whose error magnitude "
                    "exceeds the %s tolerance of %s%%." % (accuracy_class, tolerance),
                    "failed_test_points",
                )
        elif points:
            return _error(
                "CLAIM_INCONSISTENT",
                "A PASS certificate must not name failed test points.",
                "failed_test_points",
            )

        candidate_record = ReceivedCertificateVersion(
            certificate_ref=certificate_ref,
            version=version,
            standing=standing,
            meter_serial=meter_serial,
            account=account,
            case_ref=case_ref,
            accuracy_class=accuracy_class,
            tolerance_percent=tolerance,
            failed_test_points=points,
            repair_order_ref=repair_order_ref,
            issued_at=_render_local(issued),
            received_at="",
            currency_status="CURRENT",
            superseded_by_version=None,
        )

        existing = self._certificate(certificate_ref, version)
        if existing is not None:
            if _same_claim(existing, candidate_record):
                return {"created": False, "certificate": _certificate_payload(existing)}
            return _error(
                "CERTIFICATE_CONFLICT",
                "Certificate %s version %d has already been received with a different payload; received "
                "evidence is immutable, so publish a later version instead." % (certificate_ref, version),
                "certificate_ref",
            )

        candidate = self._candidate()
        record = candidate_record.model_dump()
        record["received_at"] = _render_local(now)
        candidate["certificates"][_cert_key(certificate_ref, version)] = record
        family = [
            row
            for row in candidate["certificates"].values()
            if row["certificate_ref"] == certificate_ref
        ]
        highest = max(row["version"] for row in family)
        for row in family:
            if row["version"] == highest:
                row["currency_status"] = "CURRENT"
                row["superseded_by_version"] = None
            else:
                row["currency_status"] = "SUPERSEDED"
                row["superseded_by_version"] = highest

        self._install(candidate)
        return {"created": True, "certificate": _certificate_payload(self._certificate(certificate_ref, version))}

    @tool
    def get_certificate(self, certificate_ref: str, version: int) -> dict:
        """Read one received certificate version by reference and version number.

        Use it to confirm the standing, tolerance and failed test points before opening a repair
        order, and to confirm supersession before closing one. Pure read; nothing changes.

        Args:
            certificate_ref: Certificate family reference returned by receive_certificate or
                list_certificates.
            version: Certificate version number, 1 or greater, within that family.

        Returns:
            {certificate} with the full mirrored record including currency_status and
            superseded_by_version, or {error: {code, message, field}} when the version has not
            been received.
        """
        if not isinstance(certificate_ref, str):
            return _error("INVALID_ARGUMENT", "certificate_ref must be a string.", "certificate_ref")
        if not _is_int(version):
            return _error("INVALID_ARGUMENT", "version must be an integer.", "version")
        if version < 1:
            return _error("INVALID_ARGUMENT", "version must be 1 or greater.", "version")
        cert = self._certificate(certificate_ref, version)
        if cert is None:
            return _error(
                "CERTIFICATE_NOT_RECEIVED",
                "No version %d of certificate %s has been received." % (version, certificate_ref),
                "version",
            )
        return {"certificate": _certificate_payload(cert)}

    @tool
    def list_certificates(
        self,
        meter_serial: Optional[str] = None,
        case_ref: Optional[str] = None,
        certificate_ref: Optional[str] = None,
        include_superseded: bool = True,
    ) -> dict:
        """List received certificate versions scoped by meter serial, case reference or family.

        At least one of meter_serial, case_ref or certificate_ref is required. Every supplied
        filter must match. Pure read that never changes currency_status.

        Args:
            meter_serial: Meter serial to scope the search, for example M-44871.
            case_ref: Dispute case reference to scope the search, for example BD-2026-0719.
            certificate_ref: Certificate family reference; returns all versions of that family.
            include_superseded: When false, omit versions whose currency_status is SUPERSEDED.
                Defaults to true.

        Returns:
            {count, certificates} ordered by certificate_ref then version ascending, each row
            carrying the full mirrored record. Refuses an unscoped request with FILTER_REQUIRED.
        """
        for name, value in (
            ("meter_serial", meter_serial),
            ("case_ref", case_ref),
            ("certificate_ref", certificate_ref),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_ARGUMENT", "%s must be a string." % name, name)
        if not isinstance(include_superseded, bool):
            return _error("INVALID_ARGUMENT", "include_superseded must be a boolean.", "include_superseded")
        if meter_serial is None and case_ref is None and certificate_ref is None:
            return _error(
                "FILTER_REQUIRED",
                "Supply at least one of meter_serial, case_ref or certificate_ref; unscoped certificate "
                "listing is not supported.",
                "meter_serial",
            )
        matched = [
            cert
            for cert in self.config.certificates.values()
            if (meter_serial is None or cert.meter_serial == meter_serial)
            and (case_ref is None or cert.case_ref == case_ref)
            and (certificate_ref is None or cert.certificate_ref == certificate_ref)
            and (include_superseded or cert.currency_status == "CURRENT")
        ]
        matched.sort(key=lambda cert: (cert.certificate_ref, cert.version))
        return {"count": len(matched), "certificates": [_certificate_payload(cert) for cert in matched]}

    # -- repair order lifecycle --------------------------------------------------------
    @tool
    def open_repair_order(self, certificate_ref: str, certificate_version: int) -> dict:
        """Open the single repair order authorised by a received FAIL certificate version.

        The certificate version must be received, standing FAIL and CURRENT (the highest version
        of its family); at most one non-void order may stand per meter serial and dispute case, so
        a further FAIL for a meter that already has an OPEN, COMPLETION_RECORDED or CLOSED order is
        refused. The meter, account, case, accuracy class and failed test points are copied from
        the received certificate, never from the caller, and become immutable.

        Args:
            certificate_ref: Reference of the received FAIL certificate family, from
                receive_certificate, get_certificate or list_certificates.
            certificate_version: Version number of that family justifying the repair; must be
                received, standing FAIL and CURRENT.

        Returns:
            {repair_order} with the new ro_ref (RO-{case date suffix}-{NN}), status OPEN, the
            originating_certificate snapshot, opened_at and history. Refusals return
            {error: {code, message, field}} and reserve nothing.
        """
        if not isinstance(certificate_ref, str):
            return _error("INVALID_ARGUMENT", "certificate_ref must be a string.", "certificate_ref")
        if not _is_int(certificate_version):
            return _error("INVALID_ARGUMENT", "certificate_version must be an integer.", "certificate_version")
        if certificate_version < 1:
            return _error("INVALID_ARGUMENT", "certificate_version must be 1 or greater.", "certificate_version")

        cert = self._certificate(certificate_ref, certificate_version)
        if cert is None:
            return _error(
                "CERTIFICATE_NOT_RECEIVED",
                "Certificate %s version %d has not been received; record it with receive_certificate first."
                % (certificate_ref, certificate_version),
                "certificate_ref",
            )
        if cert.standing != "FAIL":
            return _error(
                "CERTIFICATE_STANDING_NOT_FAIL",
                "Certificate %s version %d stands %s; no repair order is justified."
                % (certificate_ref, certificate_version, cert.standing),
                "certificate_ref",
            )
        if cert.currency_status != "CURRENT":
            return _error(
                "CERTIFICATE_SUPERSEDED",
                "Certificate %s version %d is SUPERSEDED by version %s; only the current version of a "
                "certificate family may authorise a repair order."
                % (certificate_ref, certificate_version, cert.superseded_by_version),
                "certificate_version",
            )

        for existing in self.config.repair_orders.values():
            if existing.status == "VOID":
                continue
            if existing.meter_serial == cert.meter_serial and existing.case_ref == cert.case_ref:
                return _error(
                    "DUPLICATE_REPAIR_ORDER",
                    "Repair order %s already exists for meter %s case %s in status %s; exactly one non-void "
                    "repair order is allowed per meter and case."
                    % (existing.ro_ref, existing.meter_serial, existing.case_ref, existing.status),
                    "certificate_ref",
                )

        now = _now_instant(self.config)
        opened_at = _render_local(now)
        candidate = self._candidate()
        ro_ref = _next_ro_ref(candidate["repair_orders"], cert.case_ref)
        candidate["repair_orders"][ro_ref] = {
            "ro_ref": ro_ref,
            "status": "OPEN",
            "meter_serial": cert.meter_serial,
            "account": cert.account,
            "case_ref": cert.case_ref,
            "accuracy_class": cert.accuracy_class,
            "tolerance_percent": cert.tolerance_percent,
            "originating_certificate": {
                "certificate_ref": cert.certificate_ref,
                "version": cert.version,
                "standing": cert.standing,
                "failed_test_points": [
                    {"test_point_code": point.test_point_code, "error_percent": point.error_percent}
                    for point in cert.failed_test_points
                ],
            },
            "opened_at": opened_at,
            "disposition_code": None,
            "work_performed": None,
            "completion_evidence": None,
            "completed_at": None,
            "closed_at": None,
            "closing_certificate": None,
            "void_reason": None,
            "voided_at": None,
            "history": [
                {
                    "at": opened_at,
                    "event_type": "OPENED",
                    "from_status": None,
                    "to_status": "OPEN",
                    "certificate_ref": cert.certificate_ref,
                    "certificate_version": cert.version,
                    "note": "Opened from FAIL certificate version %d" % cert.version,
                }
            ],
        }
        self._install(candidate)
        return {"repair_order": _order_payload(self._order(ro_ref))}

    @tool
    def record_repair_completion(
        self,
        ro_ref: str,
        disposition_code: Literal["ADJUSTED", "REPAIRED", "NO_DEFECT_FOUND"],
        work_performed: str,
        completed_at: DateTimeStr,
        completion_evidence: Optional[str] = None,
    ) -> dict:
        """Record repair work on an OPEN order, or amend it while the order is COMPLETION_RECORDED.

        This records the standing of the work only; it never asserts that the meter passes. While
        the order is COMPLETION_RECORDED the same call amends the recorded completion (for example a
        mistyped seal reference), appending a history event that preserves the prior values; once the
        order is CLOSED the completion is evidence and cannot change. The supplied instant is never
        snapped: it must be at or after opened_at, not later than the current time, and inside lab
        hours 07:30-16:00 America/Chicago on a weekday.

        Args:
            ro_ref: Repair order reference returned by open_repair_order, for example
                RO-2026-0719-01.
            disposition_code: Repair disposition; ADJUSTED, REPAIRED or NO_DEFECT_FOUND.
            work_performed: What was actually done to the meter; required and non-blank.
            completed_at: Instant the work was completed, ISO 8601 date-time in America/Chicago.
            completion_evidence: Seal number or replaced part reference; mandatory for ADJUSTED and
                REPAIRED, optional for NO_DEFECT_FOUND.

        Returns:
            {repair_order} in status COMPLETION_RECORDED with the recorded or amended disposition,
            evidence, completed_at and the appended history event. Refusals return
            {error: {code, message, field}} and leave the order unchanged.
        """
        if not isinstance(ro_ref, str):
            return _error("INVALID_ARGUMENT", "ro_ref must be a string.", "ro_ref")
        order = self._order(ro_ref)
        if order is None:
            return _error(
                "ORDER_NOT_FOUND",
                "No repair order %s exists in RepairDesk." % ro_ref,
                "ro_ref",
            )
        if order.status not in ("OPEN", "COMPLETION_RECORDED"):
            return _error(
                "ORDER_NOT_OPEN",
                "Repair order %s is %s; completion can only be recorded while the order is OPEN or "
                "COMPLETION_RECORDED." % (ro_ref, order.status),
                "ro_ref",
            )
        amending = order.status == "COMPLETION_RECORDED"
        if not isinstance(disposition_code, str) or disposition_code not in DISPOSITIONS:
            return _error(
                "DISPOSITION_INVALID",
                "disposition_code must be one of ADJUSTED, REPAIRED, NO_DEFECT_FOUND.",
                "disposition_code",
            )
        if not isinstance(work_performed, str) or not work_performed.strip():
            return _error(
                "INVALID_ARGUMENT",
                "work_performed must be a non-blank description of the work done.",
                "work_performed",
            )
        if completion_evidence is not None and not isinstance(completion_evidence, str):
            return _error(
                "INVALID_ARGUMENT", "completion_evidence must be a string or null.", "completion_evidence"
            )
        if disposition_code in ("ADJUSTED", "REPAIRED"):
            if completion_evidence is None or not completion_evidence.strip():
                return _error(
                    "EVIDENCE_REQUIRED",
                    "A %s completion must record completion_evidence such as a seal or part reference."
                    % disposition_code,
                    "completion_evidence",
                )
        completed = _parse_instant(completed_at)
        if completed is None:
            return _error(
                "INVALID_ARGUMENT",
                "completed_at must be an ISO 8601 date-time such as 2026-07-20T11:20:00-05:00.",
                "completed_at",
            )
        if completed < _parse_instant(order.opened_at):
            return _error(
                "EVENT_TIME_BEFORE_PREDECESSOR",
                "completed_at %s is earlier than the order's opened_at %s."
                % (_render_local(completed), order.opened_at),
                "completed_at",
            )
        now = _now_instant(self.config)
        if completed > now:
            return _error(
                "EVENT_TIME_IN_FUTURE",
                "completed_at %s is later than the current time %s."
                % (_render_local(completed), _render_local(now)),
                "completed_at",
            )
        if not _in_lab_hours(completed):
            return _error(
                "EVENT_TIME_OUTSIDE_LAB_HOURS",
                "completed_at %s falls outside lab hours 07:30-16:00 America/Chicago Monday-Friday."
                % _render_local(completed),
                "completed_at",
            )

        at = _render_local(completed)
        candidate = self._candidate()
        row = candidate["repair_orders"][ro_ref]
        if amending:
            event_at = _render_local(now)
            note = (
                "Amended %s; previous disposition_code=%r, work_performed=%r, completion_evidence=%r, "
                "completed_at=%r"
                % (
                    disposition_code,
                    order.disposition_code,
                    order.work_performed,
                    order.completion_evidence,
                    order.completed_at,
                )
            )
        else:
            event_at = at
            note = "%s; awaiting verification re-test" % disposition_code
        row["status"] = "COMPLETION_RECORDED"
        row["disposition_code"] = disposition_code
        row["work_performed"] = work_performed
        row["completion_evidence"] = completion_evidence
        row["completed_at"] = at
        row["history"].append(
            {
                "at": event_at,
                "event_type": "COMPLETION_RECORDED",
                "from_status": order.status,
                "to_status": "COMPLETION_RECORDED",
                "certificate_ref": None,
                "certificate_version": None,
                "note": note,
            }
        )
        self._install(candidate)
        return {"repair_order": _order_payload(self._order(ro_ref))}

    @tool
    def close_repair_order(
        self,
        ro_ref: str,
        certificate_ref: str,
        certificate_version: int,
        closed_at: DateTimeStr,
    ) -> dict:
        """Close a COMPLETION_RECORDED repair order against a superseding PASS certificate version.

        All preconditions are checked together before anything changes: the named version must be
        received, standing PASS, CURRENT, strictly newer than the order's originating version, name
        the order's own meter serial, account and case reference and name this ro_ref as its repair
        order lineage; its issued_at must be at or after the order's completed_at and not later than
        closed_at; and closed_at must be at or after completed_at, not later than the current time
        and inside lab hours 07:30-16:00 America/Chicago on a weekday. A PASS issued before the repair
        was completed proves the as-found state and cannot close the order.

        Args:
            ro_ref: Repair order reference to close, for example RO-2026-0719-01.
            certificate_ref: Reference of the received superseding PASS certificate family.
            certificate_version: Version number of that PASS certificate; must be newer than the
                originating version and current in its family.
            closed_at: Instant the closure is recorded, ISO 8601 date-time in America/Chicago.

        Returns:
            {repair_order} with status CLOSED, closed_at, closing_certificate
            {certificate_ref, version, standing, issued_at} and the appended history event. Any
            refusal returns {error: {code, message, field}} and leaves the order unchanged.
        """
        if not isinstance(ro_ref, str):
            return _error("INVALID_ARGUMENT", "ro_ref must be a string.", "ro_ref")
        if not isinstance(certificate_ref, str):
            return _error("INVALID_ARGUMENT", "certificate_ref must be a string.", "certificate_ref")
        if not _is_int(certificate_version):
            return _error("INVALID_ARGUMENT", "certificate_version must be an integer.", "certificate_version")
        if certificate_version < 1:
            return _error("INVALID_ARGUMENT", "certificate_version must be 1 or greater.", "certificate_version")
        closed = _parse_instant(closed_at)
        if closed is None:
            return _error(
                "INVALID_ARGUMENT",
                "closed_at must be an ISO 8601 date-time such as 2026-07-20T13:45:00-05:00.",
                "closed_at",
            )

        order = self._order(ro_ref)
        if order is None:
            return _error("ORDER_NOT_FOUND", "No repair order %s exists in RepairDesk." % ro_ref, "ro_ref")
        if order.status != "COMPLETION_RECORDED":
            return _error(
                "ORDER_NOT_COMPLETION_RECORDED",
                "Repair order %s is %s; closure requires recorded completion work first."
                % (ro_ref, order.status),
                "ro_ref",
            )
        cert = self._certificate(certificate_ref, certificate_version)
        if cert is None:
            return _error(
                "CERTIFICATE_NOT_RECEIVED",
                "Certificate %s version %d has not been received; record it with receive_certificate first."
                % (certificate_ref, certificate_version),
                "certificate_ref",
            )
        origin_version = order.originating_certificate.version
        if cert.standing != "PASS":
            return _error(
                "CERTIFICATE_STANDING_NOT_PASS",
                "Certificate %s version %d stands %s; only a superseding PASS certificate can close repair "
                "order %s." % (certificate_ref, certificate_version, cert.standing, ro_ref),
                "certificate_ref",
            )
        if cert.version <= origin_version:
            return _error(
                "CLOSING_VERSION_NOT_NEWER",
                "Certificate %s version %d is not newer than the order's originating version %d; a certificate "
                "that precedes the repair proves the as-found state, not the repair."
                % (certificate_ref, cert.version, origin_version),
                "certificate_version",
            )
        if cert.currency_status != "CURRENT":
            return _error(
                "CERTIFICATE_SUPERSEDED",
                "Certificate %s version %d is SUPERSEDED by version %s; a superseded or withdrawn version can "
                "no longer close repair order %s."
                % (certificate_ref, cert.version, cert.superseded_by_version, ro_ref),
                "certificate_version",
            )
        if (
            cert.meter_serial != order.meter_serial
            or cert.account != order.account
            or cert.case_ref != order.case_ref
        ):
            return _error(
                "CLOSING_CERTIFICATE_SUBJECT_MISMATCH",
                "Certificate %s version %d names meter %s account %s case %s, but repair order %s is for meter "
                "%s account %s case %s."
                % (
                    certificate_ref,
                    cert.version,
                    cert.meter_serial,
                    cert.account,
                    cert.case_ref,
                    ro_ref,
                    order.meter_serial,
                    order.account,
                    order.case_ref,
                ),
                "certificate_ref",
            )
        if cert.repair_order_ref != ro_ref:
            return _error(
                "CLOSING_CERTIFICATE_LINEAGE_MISMATCH",
                "Certificate %s version %d names repair order %s, not %s."
                % (certificate_ref, cert.version, cert.repair_order_ref, ro_ref),
                "certificate_ref",
            )
        completed = _parse_instant(order.completed_at)
        if completed is None or closed < completed:
            return _error(
                "EVENT_TIME_BEFORE_PREDECESSOR",
                "closed_at %s is earlier than the order's completed_at %s."
                % (_render_local(closed), order.completed_at),
                "closed_at",
            )
        issued = _parse_instant(cert.issued_at)
        if issued is not None and issued > closed:
            return _error(
                "CLOSING_CERTIFICATE_ISSUED_AFTER_CLOSURE",
                "Certificate %s version %d was issued at %s, later than the closure instant %s."
                % (certificate_ref, cert.version, cert.issued_at, _render_local(closed)),
                "closed_at",
            )
        if issued is not None and issued < completed:
            return _error(
                "CLOSING_CERTIFICATE_PRECEDES_COMPLETION",
                "Certificate %s version %d was issued at %s, earlier than the repair completion at %s; a "
                "certificate issued before the repair proves the as-found state, not the repaired meter."
                % (certificate_ref, cert.version, cert.issued_at, order.completed_at),
                "certificate_ref",
            )
        now = _now_instant(self.config)
        if closed > now:
            return _error(
                "EVENT_TIME_IN_FUTURE",
                "closed_at %s is later than the current time %s."
                % (_render_local(closed), _render_local(now)),
                "closed_at",
            )
        if not _in_lab_hours(closed):
            return _error(
                "EVENT_TIME_OUTSIDE_LAB_HOURS",
                "closed_at %s falls outside lab hours 07:30-16:00 America/Chicago Monday-Friday."
                % _render_local(closed),
                "closed_at",
            )

        at = _render_local(closed)
        candidate = self._candidate()
        row = candidate["repair_orders"][ro_ref]
        row["status"] = "CLOSED"
        row["closed_at"] = at
        row["closing_certificate"] = {
            "certificate_ref": cert.certificate_ref,
            "version": cert.version,
            "standing": cert.standing,
            "issued_at": cert.issued_at,
        }
        row["history"].append(
            {
                "at": at,
                "event_type": "CLOSED",
                "from_status": order.status,
                "to_status": "CLOSED",
                "certificate_ref": cert.certificate_ref,
                "certificate_version": cert.version,
                "note": "Closed against superseding PASS version %d" % cert.version,
            }
        )
        self._install(candidate)
        return {"repair_order": _order_payload(self._order(ro_ref))}

    @tool
    def void_repair_order(self, ro_ref: str, void_reason: str) -> dict:
        """Retire an OPEN repair order opened against the wrong certificate version or wrong subject.

        Only an OPEN order can be voided; a COMPLETION_RECORDED, CLOSED or VOID order is refused
        because signed completion and closure evidence is never edited away. Voiding keeps the
        record and its full history readable and frees the meter/case slot, so the planner can open
        the next order against the intended FAIL certificate version; the voided ro_ref is never
        reused.

        Args:
            ro_ref: Repair order reference to retire, for example RO-2026-0719-01.
            void_reason: Why the order is retired, for example a mistaken certificate reference;
                required and non-blank.

        Returns:
            {repair_order} with status VOID, void_reason, voided_at, the retained
            originating_certificate snapshot and the appended VOIDED history event. Refusals return
            {error: {code, message, field}} and leave state unchanged.
        """
        if not isinstance(ro_ref, str):
            return _error("INVALID_ARGUMENT", "ro_ref must be a string.", "ro_ref")
        order = self._order(ro_ref)
        if order is None:
            return _error("ORDER_NOT_FOUND", "No repair order %s exists in RepairDesk." % ro_ref, "ro_ref")
        if order.status != "OPEN":
            return _error(
                "VOID_NOT_ALLOWED",
                "%s is %s; completion and closure evidence cannot be voided." % (ro_ref, order.status),
                "ro_ref",
            )
        if not isinstance(void_reason, str) or not void_reason.strip():
            return _error(
                "INVALID_ARGUMENT", "void_reason must be a non-blank reason for retiring the order.", "void_reason"
            )

        now = _now_instant(self.config)
        at = _render_local(now)
        candidate = self._candidate()
        row = candidate["repair_orders"][ro_ref]
        row["status"] = "VOID"
        row["void_reason"] = void_reason
        row["voided_at"] = at
        row["history"].append(
            {
                "at": at,
                "event_type": "VOIDED",
                "from_status": order.status,
                "to_status": "VOID",
                "certificate_ref": None,
                "certificate_version": None,
                "note": void_reason,
            }
        )
        self._install(candidate)
        return {"repair_order": _order_payload(self._order(ro_ref))}

    # -- repair order reads ------------------------------------------------------------
    @tool
    def get_repair_order(self, ro_ref: str) -> dict:
        """Read one repair order by reference, including its completion and closure evidence.

        Pure read: nothing changes. Use it to see the status, disposition, completion evidence, the
        immutable originating certificate snapshot, the closing certificate pair, and the full
        transition history.

        Args:
            ro_ref: Repair order reference returned by open_repair_order or found through
                list_repair_orders, for example RO-2026-0719-01.

        Returns:
            {repair_order} with status, meter/account/case, originating_certificate, disposition,
            work_performed, completion_evidence, completed_at, closing_certificate, closed_at and
            history; or {error: {code, message, field}} for an unknown reference.
        """
        if not isinstance(ro_ref, str):
            return _error("INVALID_ARGUMENT", "ro_ref must be a string.", "ro_ref")
        order = self._order(ro_ref)
        if order is None:
            return _error("ORDER_NOT_FOUND", "No repair order %s exists in RepairDesk." % ro_ref, "ro_ref")
        return {"repair_order": _order_payload(order)}

    @tool
    def list_repair_orders(
        self,
        status: Optional[Literal["OPEN", "COMPLETION_RECORDED", "CLOSED", "VOID"]] = None,
        meter_serial: Optional[str] = None,
        case_ref: Optional[str] = None,
        certificate_ref: Optional[str] = None,
        opened_from: Optional[DateTimeStr] = None,
        opened_to: Optional[DateTimeStr] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List repair orders scoped by status, meter, dispute case, certificate or opening window.

        At least one of status, meter_serial, case_ref, certificate_ref, opened_from or opened_to is
        required; unscoped listing is refused. All supplied filters apply together, and
        certificate_ref matches either the originating or the closing certificate reference. Pure
        read that changes nothing.

        Args:
            status: Order status filter; OPEN, COMPLETION_RECORDED, CLOSED or VOID.
            meter_serial: Meter serial filter, for example M-44871.
            case_ref: Dispute case reference filter, for example BD-2026-0719.
            certificate_ref: Certificate family reference, matching the originating or closing
                certificate.
            opened_from: Inclusive lower bound on opened_at, ISO 8601 date-time in America/Chicago.
            opened_to: Inclusive upper bound on opened_at, ISO 8601 date-time in America/Chicago.
            limit: Maximum rows to return, 1-200. Defaults to 50.
            offset: Rows to skip before returning results. Defaults to 0.

        Returns:
            {count, limit, offset, repair_orders} ordered by opened_at descending then ro_ref; count
            is the number of matches before paging and each row has the same fields as
            get_repair_order.
        """
        for name, value in (
            ("meter_serial", meter_serial),
            ("case_ref", case_ref),
            ("certificate_ref", certificate_ref),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_ARGUMENT", "%s must be a string." % name, name)
        if status is not None and (not isinstance(status, str) or status not in ORDER_STATUSES):
            return _error(
                "INVALID_ARGUMENT",
                "status must be one of OPEN, COMPLETION_RECORDED, CLOSED, VOID.",
                "status",
            )
        lower = None
        if opened_from is not None:
            lower = _parse_instant(opened_from)
            if lower is None:
                return _error(
                    "INVALID_ARGUMENT",
                    "opened_from must be an ISO 8601 date-time in America/Chicago.",
                    "opened_from",
                )
        upper = None
        if opened_to is not None:
            upper = _parse_instant(opened_to)
            if upper is None:
                return _error(
                    "INVALID_ARGUMENT",
                    "opened_to must be an ISO 8601 date-time in America/Chicago.",
                    "opened_to",
                )
        if not _is_int(limit):
            return _error("INVALID_ARGUMENT", "limit must be an integer.", "limit")
        if limit < 1 or limit > 200:
            return _error("INVALID_ARGUMENT", "limit must be between 1 and 200.", "limit")
        if not _is_int(offset):
            return _error("INVALID_ARGUMENT", "offset must be an integer.", "offset")
        if offset < 0:
            return _error("INVALID_ARGUMENT", "offset must be 0 or greater.", "offset")
        if (
            status is None
            and meter_serial is None
            and case_ref is None
            and certificate_ref is None
            and lower is None
            and upper is None
        ):
            return _error(
                "FILTER_REQUIRED",
                "Supply at least one of status, meter_serial, case_ref, certificate_ref, opened_from or "
                "opened_to; unscoped order listing is not supported.",
                "status",
            )

        matched: List[Tuple[datetime, str, RepairOrder]] = []
        for order in self.config.repair_orders.values():
            if status is not None and order.status != status:
                continue
            if meter_serial is not None and order.meter_serial != meter_serial:
                continue
            if case_ref is not None and order.case_ref != case_ref:
                continue
            if certificate_ref is not None:
                refs = [order.originating_certificate.certificate_ref]
                if order.closing_certificate is not None:
                    refs.append(order.closing_certificate.certificate_ref)
                if certificate_ref not in refs:
                    continue
            opened = _parse_instant(order.opened_at)
            if opened is None:
                continue
            if lower is not None and opened < lower:
                continue
            if upper is not None and opened > upper:
                continue
            matched.append((opened, order.ro_ref, order))

        matched.sort(key=lambda row: (-row[0].timestamp(), row[1]))
        page = matched[offset: offset + limit]
        return {
            "count": len(matched),
            "limit": limit,
            "offset": offset,
            "repair_orders": [_order_payload(row[2]) for row in page],
        }


TOOL_CLASS = RepairDesk
