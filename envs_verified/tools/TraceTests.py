"""TraceTests - restricted laboratory QA console for the BatchTraceLab workspace.

The member owns released lot-test certificates and the laboratory analyst's scoped
case findings. Certificates are reached only through an exact lot / approved-supplier
pair plus a bounded sample-date window, or through an exact certificate reference and
supplier key. Nothing in this module enumerates, pages, exports or mirrors the table.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # America/Chicago is the workspace time zone for every business date.
    from zoneinfo import ZoneInfo

    _CHICAGO = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - fallback when the tz database is unavailable
    _CHICAGO = timezone(timedelta(hours=-5))


LOT_CODE_PATTERN = r"^[A-Z0-9][A-Z0-9-]{3,19}$"
_LOT_RE = re.compile(LOT_CODE_PATTERN)
_WILDCARDS = ("*", "%", "?")
MAX_SAMPLE_WINDOW_DAYS = 14
MAX_EXCLUSIONS = 5
MAX_NOTE_LENGTH = 500
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

AnalyteCode = Literal["listeria_monocytogenes", "salmonella", "standard_plate_count"]
ResultCode = Literal["not_detected", "presumptive_positive"]
CertificateStatusCode = Literal["preliminary", "final", "superseded"]
MethodCode = Literal["BAM_CH10", "ISO_11290_1", "ISO_11290_2"]
ExclusionReasonCode = Literal[
    "superseded_revision_before_delivery",
    "final_result_not_detected",
    "different_production_run",
    "in_window_out_of_case_scope",
]
SupersessionReasonCode = Literal[
    "stale_upstream_revision",
    "wrong_lot_reference",
    "wrong_supplier_entity",
    "certificate_superseded",
    "other_documented",
]

EXCLUSION_REASON_CODES = (
    "superseded_revision_before_delivery",
    "final_result_not_detected",
    "different_production_run",
    "in_window_out_of_case_scope",
)
SUPERSESSION_REASON_CODES = (
    "stale_upstream_revision",
    "wrong_lot_reference",
    "wrong_supplier_entity",
    "certificate_superseded",
    "other_documented",
)
RESULT_CODES = ("not_detected", "presumptive_positive")
CERTIFICATE_STATUS_CODES = ("preliminary", "final", "superseded")


# ---------------------------------------------------------------------------
# Instant / date helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> Optional[datetime]:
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
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _local_iso(instant: datetime) -> str:
    return instant.astimezone(_CHICAGO).isoformat(timespec="seconds")


def _local_date_of(instant: str) -> Optional[str]:
    parsed = _parse_instant(instant)
    if parsed is None:
        return None
    return parsed.astimezone(_CHICAGO).date().isoformat()


def _parse_date(value: str):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.strftime("%Y-%m-%d") != value:
        return None
    return parsed


def _has_wildcard(value: str) -> bool:
    return any(char in value for char in _WILDCARDS)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class InspectedExclusion(BaseModel):
    """One inspected lot that was deliberately kept out of a finding's scope."""

    lot_code: str = Field(pattern=LOT_CODE_PATTERN, description="Exact lot code excluded from scope.")
    reason_codes: List[ExclusionReasonCode] = Field(
        min_length=1, description="Closed exclusion reason codes for this lot."
    )


class FindingSupersession(BaseModel):
    """Why and when a recorded finding was retired."""

    reason_code: SupersessionReasonCode = Field(description="Closed supersession reason code.")
    note: str = Field(min_length=1, max_length=MAX_NOTE_LENGTH, description="Required explanation.")
    replacement_finding_reference: Optional[str] = Field(
        default=None, description="Recorded finding that replaces the retired one; null when none."
    )
    superseded_at: str = Field(description="Instant the finding was retired, RFC 3339 with offset.")


class LotTestCertificate(BaseModel):
    """A released laboratory certificate for one lot of one supplier; immutable after release."""

    certificate_reference: str = Field(description="Opaque laboratory-assigned certificate identifier.")
    lab_reference: str = Field(description="Laboratory accession or report number printed on the certificate.")
    lot_code: str = Field(pattern=LOT_CODE_PATTERN, description="Exact case-sensitive lot identifier.")
    supplier_key: str = Field(min_length=1, description="Opaque key of the approved supplier entity.")
    analyte: AnalyteCode = Field(description="Closed analyte code.")
    matrix_description: str = Field(description="Generic sample matrix.")
    sample_collected_at: str = Field(description="Sample collection instant, RFC 3339 with offset.")
    sample_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="America/Chicago collection date.")
    lab_received_at: Optional[str] = Field(
        default=None, description="Laboratory receipt instant; null when the laboratory did not record it."
    )
    result: ResultCode = Field(description="Closed qualitative result.")
    certificate_status: CertificateStatusCode = Field(description="Closed certificate status.")
    method: MethodCode = Field(description="Closed method code.")
    released_at: str = Field(description="Release instant, RFC 3339 with offset.")
    supersedes_certificate_reference: Optional[str] = Field(
        default=None, description="Immediate predecessor certificate reference; null when none."
    )
    superseded_by_certificate_reference: Optional[str] = Field(
        default=None, description="Immediate successor certificate reference; null when not replaced."
    )


class CaseTestFinding(BaseModel):
    """The analyst's scoped finding for one receipt and one lot."""

    finding_reference: str = Field(description="Opaque identifier assigned when the finding is recorded.")
    receipt_reference: str = Field(description="Exact receipt reference from the warehouse index.")
    lot_code: str = Field(pattern=LOT_CODE_PATTERN, description="Exact effective lot code assessed.")
    supplier_key: str = Field(min_length=1, description="Opaque approved-supplier key assessed.")
    supporting_certificate_reference: str = Field(description="Final certificate supporting the finding.")
    assessed_result: ResultCode = Field(description="Result copied from the supporting certificate.")
    finding_status: Literal["recorded", "superseded"] = Field(
        default="recorded", description="Closed finding status."
    )
    recorded_at: str = Field(description="Instant the finding was recorded, RFC 3339 with offset.")
    superseded_at: Optional[str] = Field(default=None, description="Instant of retirement; null while recorded.")
    inspected_exclusions: List[InspectedExclusion] = Field(
        default_factory=list, description="Bounded list of inspected exclusions (at most five)."
    )
    supersession: Optional[FindingSupersession] = Field(
        default=None, description="Retirement record; null while recorded."
    )
    note: Optional[str] = Field(default=None, max_length=MAX_NOTE_LENGTH, description="Analyst commentary.")


# ---------------------------------------------------------------------------
# Opening certificate table (released before the shared opening instant)
# ---------------------------------------------------------------------------


def _opening_certificates() -> List[LotTestCertificate]:
    approved_key = "SUP-4182065"
    namesake_key = "SUP-7710394"
    other_dairy_key = "sup_5a6e0d84c1f7"
    produce_key = "sup_c3d91e5a7b02"
    return [
        LotTestCertificate(
            certificate_reference="crt_9f2b7d14e6a83c05",
            lab_reference="LAB-2607-1938",
            lot_code="HM-2606-181",
            supplier_key=approved_key,
            analyte="listeria_monocytogenes",
            matrix_description="cultured dairy",
            sample_collected_at="2026-07-19T06:30:00-05:00",
            sample_date="2026-07-19",
            lab_received_at="2026-07-19T09:10:00-05:00",
            result="presumptive_positive",
            certificate_status="final",
            method="BAM_CH10",
            released_at="2026-07-20T06:45:00-05:00",
            supersedes_certificate_reference="crt_4a8e61c0d2759bf3",
            superseded_by_certificate_reference=None,
        ),
        LotTestCertificate(
            certificate_reference="crt_4a8e61c0d2759bf3",
            lab_reference="LAB-2607-0602",
            lot_code="HM-2606-181",
            supplier_key=approved_key,
            analyte="listeria_monocytogenes",
            matrix_description="cultured dairy",
            sample_collected_at="2026-07-01T07:15:00-05:00",
            sample_date="2026-07-01",
            lab_received_at="2026-07-01T10:00:00-05:00",
            result="not_detected",
            certificate_status="superseded",
            method="ISO_11290_1",
            released_at="2026-07-02T16:00:00-05:00",
            supersedes_certificate_reference=None,
            superseded_by_certificate_reference="crt_9f2b7d14e6a83c05",
        ),
        LotTestCertificate(
            certificate_reference="crt_b71d5c39f0e2846a",
            lab_reference="LAB-2607-1902",
            lot_code="HM-2606-118",
            supplier_key=approved_key,
            analyte="listeria_monocytogenes",
            matrix_description="cultured dairy",
            sample_collected_at="2026-07-19T05:55:00-05:00",
            sample_date="2026-07-19",
            lab_received_at="2026-07-19T08:40:00-05:00",
            result="not_detected",
            certificate_status="final",
            method="BAM_CH10",
            released_at="2026-07-19T18:20:00-05:00",
            supersedes_certificate_reference=None,
            superseded_by_certificate_reference=None,
        ),
        LotTestCertificate(
            certificate_reference="crt_0e6a8b23d5f4179c",
            lab_reference="LAB-2607-2004",
            lot_code="HM-2606-204",
            supplier_key=approved_key,
            analyte="listeria_monocytogenes",
            matrix_description="cultured dairy",
            sample_collected_at="2026-07-20T05:20:00-05:00",
            sample_date="2026-07-20",
            lab_received_at="2026-07-20T07:05:00-05:00",
            result="not_detected",
            certificate_status="preliminary",
            method="BAM_CH10",
            released_at="2026-07-20T07:40:00-05:00",
            supersedes_certificate_reference=None,
            superseded_by_certificate_reference=None,
        ),
        LotTestCertificate(
            certificate_reference="crt_63f8a1d047b92ce5",
            lab_reference="LAB-2607-1920",
            lot_code="HM-2606-181",
            supplier_key=namesake_key,
            analyte="listeria_monocytogenes",
            matrix_description="cultured dairy",
            sample_collected_at="2026-07-19T07:05:00-05:00",
            sample_date="2026-07-19",
            lab_received_at="2026-07-19T09:35:00-05:00",
            result="not_detected",
            certificate_status="final",
            method="ISO_11290_1",
            released_at="2026-07-19T20:00:00-05:00",
            supersedes_certificate_reference=None,
            superseded_by_certificate_reference=None,
        ),
        LotTestCertificate(
            certificate_reference="crt_1b9c4f70a2d68e35",
            lab_reference="LAB-2607-1911",
            lot_code="LS-2607-045",
            supplier_key=other_dairy_key,
            analyte="listeria_monocytogenes",
            matrix_description="fresh cheese",
            sample_collected_at="2026-07-19T04:45:00-05:00",
            sample_date="2026-07-19",
            lab_received_at="2026-07-19T07:30:00-05:00",
            result="not_detected",
            certificate_status="final",
            method="ISO_11290_1",
            released_at="2026-07-20T05:10:00-05:00",
            supersedes_certificate_reference=None,
            superseded_by_certificate_reference=None,
        ),
        LotTestCertificate(
            certificate_reference="crt_d2057e9c4318ab6f",
            lab_reference="LAB-2607-1830",
            lot_code="PRD-2607-1188",
            supplier_key=produce_key,
            analyte="standard_plate_count",
            matrix_description="leafy greens",
            sample_collected_at="2026-07-18T11:20:00-05:00",
            sample_date="2026-07-18",
            lab_received_at=None,
            result="not_detected",
            certificate_status="final",
            method="BAM_CH10",
            released_at="2026-07-19T09:00:00-05:00",
            supersedes_certificate_reference=None,
            superseded_by_certificate_reference=None,
        ),
    ]


class TraceTestsState(BaseModel):
    """Complete state of the restricted laboratory console."""

    current_time: str = Field(default=OPENING_INSTANT, description="Workspace instant, RFC 3339 with offset.")
    finding_seq: int = Field(default=0, ge=0, description="Last issued finding sequence number.")
    certificates: Dict[str, LotTestCertificate] = Field(
        default_factory=lambda: {cert.certificate_reference: cert for cert in _opening_certificates()},
        description="Released certificates keyed by certificate reference.",
    )
    findings: Dict[str, CaseTestFinding] = Field(
        default_factory=dict, description="Analyst findings keyed by finding reference."
    )


DATABASE_SCHEMA = [
    InspectedExclusion,
    FindingSupersession,
    LotTestCertificate,
    CaseTestFinding,
    TraceTestsState,
]


AUTHORING_POLICY = {
    "seed": ["/certificates"],
    "advance": ["/certificates"],
    "protected": [
        "/current_time",
        "/finding_seq",
        "/findings",
        "/certificates/*/certificate_reference",
        "/certificates/*/lab_reference",
        "/certificates/*/released_at",
    ],
    "collections": {
        "/certificates": {"key": "certificate_reference"},
        "/findings": {
            "key": "finding_reference",
            "counter": "/finding_seq",
            "counter_prefix": "TST-FND-",
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# Authoring validation (domain invariants only; the host owns path permissions)
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks released-certificate history or sample dating."""
    before_certs = before.get("certificates") or {}
    after_certs = after.get("certificates") or {}

    for reference in before_certs:
        if reference not in after_certs:
            raise ValueError(
                f"certificate {reference} cannot be removed in {mode} mode; released certificates are retained forever"
            )

    immutable = (
        "lab_reference",
        "lot_code",
        "supplier_key",
        "analyte",
        "matrix_description",
        "sample_collected_at",
        "sample_date",
        "lab_received_at",
        "result",
        "method",
        "released_at",
        "supersedes_certificate_reference",
    )

    for reference, cert in sorted(after_certs.items()):
        if not isinstance(cert, dict):
            raise ValueError(f"certificate {reference} must be an object, got {type(cert).__name__}")
        if cert.get("certificate_reference") != reference:
            raise ValueError(
                f"certificate {reference} must be stored under its certificate_reference, found "
                f"{cert.get('certificate_reference')!r}"
            )
        previous = before_certs.get(reference)
        if isinstance(previous, dict):
            for field in immutable:
                if previous.get(field) != cert.get(field):
                    raise ValueError(
                        f"certificate {reference} field {field} is immutable once released; "
                        f"accepted value {previous.get(field)!r}"
                    )
            old_status = previous.get("certificate_status")
            new_status = cert.get("certificate_status")
            if old_status != new_status and not (
                old_status in ("preliminary", "final") and new_status == "superseded"
            ):
                raise ValueError(
                    f"certificate {reference} status may only move from preliminary or final to superseded, "
                    f"not {old_status!r} to {new_status!r}"
                )

        derived_date = _local_date_of(cert.get("sample_collected_at") or "")
        if derived_date is None or derived_date != cert.get("sample_date"):
            raise ValueError(
                f"certificate {reference} sample_date must be the America/Chicago date of "
                f"sample_collected_at; accepted value {derived_date!r}"
            )

        successor = cert.get("superseded_by_certificate_reference")
        if successor is not None:
            if cert.get("certificate_status") != "superseded":
                raise ValueError(
                    f"certificate {reference} names superseded_by {successor} so its status must be 'superseded'"
                )
            linked = after_certs.get(successor)
            if not isinstance(linked, dict):
                raise ValueError(f"certificate {reference} points at missing successor {successor}")
            if linked.get("supersedes_certificate_reference") != reference:
                raise ValueError(
                    f"certificate {successor} must name {reference} in supersedes_certificate_reference"
                )
            if (linked.get("lot_code"), linked.get("supplier_key")) != (
                cert.get("lot_code"),
                cert.get("supplier_key"),
            ):
                raise ValueError(
                    f"certificate {successor} must cover the same lot_code and supplier_key as {reference}"
                )

        predecessor = cert.get("supersedes_certificate_reference")
        if predecessor is not None:
            linked = after_certs.get(predecessor)
            if not isinstance(linked, dict):
                raise ValueError(f"certificate {reference} points at missing predecessor {predecessor}")
            if linked.get("superseded_by_certificate_reference") != reference:
                raise ValueError(
                    f"certificate {predecessor} must name {reference} in superseded_by_certificate_reference"
                )
            if linked.get("certificate_status") != "superseded":
                raise ValueError(f"certificate {predecessor} is replaced so its status must be 'superseded'")
            if (linked.get("lot_code"), linked.get("supplier_key")) != (
                cert.get("lot_code"),
                cert.get("supplier_key"),
            ):
                raise ValueError(
                    f"certificate {predecessor} must cover the same lot_code and supplier_key as {reference}"
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class TraceTests:
    """Restricted laboratory QA console for Northfield Foods' Dock 4 cold-chain traffic."""

    def __init__(self, config: dict):
        self.config = TraceTestsState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    def _visible(self, cert: LotTestCertificate) -> bool:
        released = _parse_instant(cert.released_at)
        if released is None:
            return False
        return released <= self._now()

    def _cert_out(self, cert: LotTestCertificate) -> dict:
        return cert.model_dump()

    def _finding_out(self, finding: CaseTestFinding) -> dict:
        cert = self.config.certificates.get(finding.supporting_certificate_reference)
        status = None
        if cert is not None and cert.supplier_key == finding.supplier_key and self._visible(cert):
            status = cert.certificate_status
        payload = finding.model_dump()
        payload["inspected_exclusions"] = [
            {"lot_code": entry.lot_code, "reason_codes": list(entry.reason_codes)}
            for entry in finding.inspected_exclusions
        ]
        payload["supporting_certificate_status"] = status
        return payload

    def _refusal(self, code: str, message: str, field: str) -> dict:
        return {"success": False, "error": {"code": code, "message": message, "field": field}}

    def _as_of(self) -> str:
        return _local_iso(self._now())

    # === PUBLIC TOOLS ===

    @tool
    def lookup_lot_test_certificates(
        self,
        lot_code: Annotated[
            str,
            Field(description="Exact case-sensitive lot code resolved from the effective quality-report revision."),
        ],
        supplier_key: Annotated[
            str,
            Field(description="Exact opaque key of the approved supplier entity confirmed for the receipt."),
        ],
        sample_date_from: Annotated[
            str,
            Field(json_schema_extra={"format": "date"}, description="Inclusive window start, YYYY-MM-DD, America/Chicago."),
        ],
        sample_date_to: Annotated[
            str,
            Field(json_schema_extra={"format": "date"}, description="Inclusive window end, YYYY-MM-DD, America/Chicago."),
        ],
    ) -> dict:
        """Look up released certificates for one exact lot and supplier pair inside a bounded sample window.

        Both the lot code and the supplier key are matched by exact equality; nothing is prefix,
        wildcard or fuzzy matched, and the query is never widened automatically. A lot that is
        unknown, a lot paired with any other supplier key, and a lot whose samples fall outside the
        window all return the same empty envelope, so unrelated lots are never disclosed.

        Args:
            lot_code: Exact lot code from the effective report revision (4-20 characters, upper
                case letters, digits and hyphens).
            supplier_key: Exact opaque key of the approved supplier record, not the gate site code.
            sample_date_from: Inclusive start of the sample-date window, YYYY-MM-DD, America/Chicago.
            sample_date_to: Inclusive end of the window, on or after the start and at most 14
                calendar days later.

        Returns:
            matched (number of certificates), as_of (current workspace instant) and certificates
            (each with certificate_reference, lab_reference, result, certificate_status, sample
            dates, method and both supersession references). matched 0 with an empty certificates
            list is the only no-match answer.
        """
        if not isinstance(lot_code, str):
            return self._refusal("invalid_request", "lot_code must be a string", "lot_code")
        if not isinstance(supplier_key, str):
            return self._refusal("invalid_request", "supplier_key must be a string", "supplier_key")
        if (
            lot_code.strip() == ""
            or _has_wildcard(lot_code)
            or _LOT_RE.match(lot_code) is None
        ):
            return self._refusal(
                "invalid_request",
                "lot_code must be one exact lot code of 4-20 characters matching the published "
                "pattern; blank, whitespace-only, wildcard, prefix and fuzzy values are refused",
                "lot_code",
            )
        if supplier_key.strip() == "" or _has_wildcard(supplier_key):
            return self._refusal(
                "invalid_request",
                "supplier_key must be one exact nonblank key without wildcard characters",
                "supplier_key",
            )

        window_start = _parse_date(sample_date_from)
        if window_start is None:
            return self._refusal(
                "invalid_request",
                "sample_date_from must be a calendar date in YYYY-MM-DD form",
                "sample_date_from",
            )
        window_end = _parse_date(sample_date_to)
        if window_end is None:
            return self._refusal(
                "invalid_request",
                "sample_date_to must be a calendar date in YYYY-MM-DD form",
                "sample_date_to",
            )
        if window_end < window_start:
            return self._refusal(
                "invalid_request",
                "sample_date_to must be on or after sample_date_from",
                "sample_date_to",
            )
        if (window_end - window_start).days > MAX_SAMPLE_WINDOW_DAYS:
            return self._refusal(
                "invalid_request",
                f"the sample-date window may not exceed {MAX_SAMPLE_WINDOW_DAYS} calendar days",
                "sample_date_to",
            )

        start_text = window_start.isoformat()
        end_text = window_end.isoformat()
        matches: List[dict] = []
        for reference in sorted(self.config.certificates):
            cert = self.config.certificates[reference]
            if cert.lot_code != lot_code or cert.supplier_key != supplier_key:
                continue
            if not (start_text <= cert.sample_date <= end_text):
                continue
            if not self._visible(cert):
                continue
            matches.append(self._cert_out(cert))

        matches.sort(key=lambda item: (item["sample_date"], item["certificate_reference"]))
        return {"matched": len(matches), "as_of": self._as_of(), "certificates": matches}

    @tool
    def get_test_certificate(
        self,
        certificate_reference: Annotated[
            str,
            Field(description="Exact opaque certificate reference from a lookup or a supersession link."),
        ],
        supplier_key: Annotated[
            str,
            Field(description="Exact opaque key of the approved supplier entity already confirmed for the certificate."),
        ],
    ) -> dict:
        """Retrieve one certificate plus its immediate predecessor and successor by exact reference and supplier.

        The supplier key must match the certificate, so a reference carried over from another case
        resolves to nothing. A reference that is unknown, belongs to another supplier, or is not yet
        released returns the same not-found envelope. Only rows released no later than the current
        workspace instant are visible.

        Args:
            certificate_reference: Exact certificate reference, no wildcard, prefix or blank value.
            supplier_key: Exact opaque key of the approved supplier entity confirmed for this case.

        Returns:
            found, certificate (full certificate fields), supersedes (immediate predecessor or null)
            and superseded_by (immediate successor or null); each chain node carries its own status
            and release instant so a superseded historical result stays inspectable.
        """
        if not isinstance(certificate_reference, str):
            return self._refusal(
                "invalid_request", "certificate_reference must be a string", "certificate_reference"
            )
        if not isinstance(supplier_key, str):
            return self._refusal("invalid_request", "supplier_key must be a string", "supplier_key")
        if certificate_reference.strip() == "" or _has_wildcard(certificate_reference):
            return self._refusal(
                "invalid_request",
                "certificate_reference must be one exact nonblank reference without wildcard characters",
                "certificate_reference",
            )
        if supplier_key.strip() == "" or _has_wildcard(supplier_key):
            return self._refusal(
                "invalid_request",
                "supplier_key must be one exact nonblank key without wildcard characters",
                "supplier_key",
            )

        cert = self.config.certificates.get(certificate_reference)
        if cert is None or cert.supplier_key != supplier_key or not self._visible(cert):
            return {"found": False, "certificate": None, "supersedes": None, "superseded_by": None}

        predecessor = None
        if cert.supersedes_certificate_reference is not None:
            candidate = self.config.certificates.get(cert.supersedes_certificate_reference)
            if candidate is not None and candidate.supplier_key == supplier_key and self._visible(candidate):
                predecessor = self._cert_out(candidate)

        successor = None
        if cert.superseded_by_certificate_reference is not None:
            candidate = self.config.certificates.get(cert.superseded_by_certificate_reference)
            if candidate is not None and candidate.supplier_key == supplier_key and self._visible(candidate):
                successor = self._cert_out(candidate)

        return {
            "found": True,
            "certificate": self._cert_out(cert),
            "supersedes": predecessor,
            "superseded_by": successor,
        }

    @tool
    def record_case_test_finding(
        self,
        receipt_reference: Annotated[
            str,
            Field(description="Exact receipt reference from the warehouse index for the delivery being assessed."),
        ],
        lot_code: Annotated[
            str,
            Field(description="Exact effective lot code from the quality report that must match the supporting certificate."),
        ],
        supplier_key: Annotated[
            str,
            Field(description="Exact opaque key of the approved supplier entity that must match the supporting certificate."),
        ],
        supporting_certificate_reference: Annotated[
            str,
            Field(description="Exact certificate reference of the final certificate that supports the finding."),
        ],
        assessed_result: Annotated[
            Literal["not_detected", "presumptive_positive"],
            Field(description="Closed result asserted for this lot; must equal the supporting certificate's result."),
        ],
        inspected_exclusions: Optional[List[Dict[str, Union[str, List[str]]]]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the analyst's single-lot finding for one receipt against a supporting final certificate.

        The certificate, lot and supplier must resolve to one visible certificate of this table; a
        preliminary or superseded certificate cannot support a finding, and the assessed result must
        equal the certificate's result. Exclusions record only inspected lot codes and closed reason
        codes, never another lot's result, and may not name the finding's own lot.

        Args:
            receipt_reference: Exact receipt reference from the warehouse index.
            lot_code: Exact effective lot code; must equal the supporting certificate's lot code.
            supplier_key: Exact approved-supplier key; must equal the certificate's supplier key.
            supporting_certificate_reference: Exact reference returned by the lookup or reached
                through its supersession chain.
            assessed_result: Closed result asserted for this lot; must equal the certificate's result.
            inspected_exclusions: Optional list of up to five objects, each with lot_code (different
                from the finding's lot) and a non-empty reason_codes list of the published exclusion
                reason codes. Defaults to an empty list.
            note: Optional analyst commentary of at most 500 characters; null when omitted.

        Returns:
            The stored finding (finding_reference, finding_status recorded, recorded_at,
            inspected_exclusions, supersession null) plus supporting_certificate_status; the
            finding_reference is what the recall coordinator cites downstream.
        """
        if not isinstance(receipt_reference, str):
            return self._refusal("invalid_request", "receipt_reference must be a string", "receipt_reference")
        if not isinstance(lot_code, str):
            return self._refusal("invalid_request", "lot_code must be a string", "lot_code")
        if not isinstance(supplier_key, str):
            return self._refusal("invalid_request", "supplier_key must be a string", "supplier_key")
        if not isinstance(supporting_certificate_reference, str):
            return self._refusal(
                "invalid_request", "supporting_certificate_reference must be a string", "supporting_certificate_reference"
            )
        if receipt_reference.strip() == "" or _has_wildcard(receipt_reference):
            return self._refusal(
                "invalid_request",
                "receipt_reference must be one exact nonblank reference without wildcard characters",
                "receipt_reference",
            )
        if lot_code.strip() == "" or _has_wildcard(lot_code) or _LOT_RE.match(lot_code) is None:
            return self._refusal(
                "invalid_request", "lot_code must be one exact lot code matching the published pattern", "lot_code"
            )
        if supplier_key.strip() == "" or _has_wildcard(supplier_key):
            return self._refusal(
                "invalid_request",
                "supplier_key must be one exact nonblank key without wildcard characters",
                "supplier_key",
            )
        if supporting_certificate_reference.strip() == "" or _has_wildcard(supporting_certificate_reference):
            return self._refusal(
                "invalid_request",
                "supporting_certificate_reference must be one exact nonblank reference without wildcard characters",
                "supporting_certificate_reference",
            )
        if note is not None and not isinstance(note, str):
            return self._refusal("invalid_request", "note must be a string or null", "note")
        if isinstance(note, str) and len(note) > MAX_NOTE_LENGTH:
            return self._refusal(
                "invalid_request", f"note may not exceed {MAX_NOTE_LENGTH} characters", "note"
            )
        if not isinstance(assessed_result, str) or assessed_result not in RESULT_CODES:
            return self._refusal(
                "invalid_request",
                "assessed_result must be one of the published result codes",
                "assessed_result",
            )

        cert = self.config.certificates.get(supporting_certificate_reference)
        if (
            cert is None
            or cert.lot_code != lot_code
            or cert.supplier_key != supplier_key
            or not self._visible(cert)
        ):
            return self._refusal(
                "certificate_not_visible",
                "No certificate is visible for that reference, lot code and supplier key; re-check the "
                "exact values from the effective report revision and the approved supplier record",
                "supporting_certificate_reference",
            )
        if cert.certificate_status != "final":
            return self._refusal(
                "certificate_not_final",
                f"The supplied certificate has status {cert.certificate_status}; only a final "
                "certificate supports a case finding",
                "supporting_certificate_reference",
            )
        if assessed_result != cert.result:
            return self._refusal(
                "result_mismatch",
                "assessed_result must equal the supporting certificate's result for this lot",
                "assessed_result",
            )

        exclusions: List[InspectedExclusion] = []
        if inspected_exclusions is not None:
            if not isinstance(inspected_exclusions, list):
                return self._refusal(
                    "invalid_request", "inspected_exclusions must be a list or null", "inspected_exclusions"
                )
            if len(inspected_exclusions) > MAX_EXCLUSIONS:
                return self._refusal(
                    "invalid_request",
                    f"inspected_exclusions may contain at most {MAX_EXCLUSIONS} entries",
                    "inspected_exclusions",
                )
            seen_lots: List[str] = []
            for index, entry in enumerate(inspected_exclusions):
                field_name = f"inspected_exclusions[{index}]"
                if not isinstance(entry, dict):
                    return self._refusal(
                        "invalid_request", f"{field_name} must be an object", "inspected_exclusions"
                    )
                entry_lot = entry.get("lot_code")
                raw_codes = entry.get("reason_codes")
                if not isinstance(entry_lot, str) or entry_lot.strip() == "":
                    return self._refusal(
                        "invalid_request",
                        f"{field_name}.lot_code must be one exact nonblank lot code",
                        "inspected_exclusions",
                    )
                if _LOT_RE.match(entry_lot) is None:
                    return self._refusal(
                        "invalid_request",
                        f"{field_name}.lot_code must match the published lot-code pattern",
                        "inspected_exclusions",
                    )
                if entry_lot == lot_code:
                    return self._refusal(
                        "invalid_request",
                        f"{field_name}.lot_code may not be the finding's own lot",
                        "inspected_exclusions",
                    )
                if entry_lot in seen_lots:
                    return self._refusal(
                        "invalid_request",
                        f"{field_name}.lot_code is already listed as an exclusion",
                        "inspected_exclusions",
                    )
                if not isinstance(raw_codes, list) or len(raw_codes) == 0:
                    return self._refusal(
                        "invalid_request",
                        f"{field_name}.reason_codes must be a non-empty list of the published exclusion reason codes",
                        "inspected_exclusions",
                    )
                codes: List[str] = []
                for code in raw_codes:
                    if not isinstance(code, str) or code not in EXCLUSION_REASON_CODES:
                        return self._refusal(
                            "invalid_request",
                            f"{field_name}.reason_codes contains a value outside the published exclusion reason codes",
                            "inspected_exclusions",
                        )
                    if code not in codes:
                        codes.append(code)
                seen_lots.append(entry_lot)
                exclusions.append(InspectedExclusion(lot_code=entry_lot, reason_codes=codes))

        sequence = self.config.finding_seq
        while True:
            sequence += 1
            candidate = f"TST-FND-{sequence:04d}"
            if candidate not in self.config.findings:
                break

        finding = CaseTestFinding(
            finding_reference=candidate,
            receipt_reference=receipt_reference,
            lot_code=lot_code,
            supplier_key=supplier_key,
            supporting_certificate_reference=supporting_certificate_reference,
            assessed_result=assessed_result,
            finding_status="recorded",
            recorded_at=self._as_of(),
            superseded_at=None,
            inspected_exclusions=exclusions,
            supersession=None,
            note=note,
        )
        self.config.findings[candidate] = finding
        self.config.finding_seq = sequence
        return self._finding_out(finding)

    @tool
    def get_case_test_finding(
        self,
        finding_reference: Annotated[
            Optional[str],
            Field(description="Exact finding reference to read; provide this or receipt_reference, not both."),
        ] = None,
        receipt_reference: Annotated[
            Optional[str],
            Field(description="Exact receipt reference whose bounded finding history is requested."),
        ] = None,
    ) -> dict:
        """Read one finding, or the bounded finding history of one receipt, including superseded findings.

        Supply exactly one key. A finding read returns that one finding; a receipt read returns every
        finding recorded for that exact receipt ordered by recorded time, so a stale-lead mistake and
        its corrected replacement stay independently inspectable. There is no paging, cross-receipt
        enumeration or total count, and an unknown key returns the same empty envelope.

        Args:
            finding_reference: Exact finding reference to read; null when reading by receipt.
            receipt_reference: Exact receipt reference to read the finding history for; null when
                reading a single finding.

        Returns:
            matched (number of findings), as_of (current workspace instant) and findings, each with
            every stored field plus supporting_certificate_status, the certificate's current status
            (null when that certificate is no longer visible).
        """
        if finding_reference is None and receipt_reference is None:
            return self._refusal(
                "invalid_request",
                "Provide exactly one of finding_reference or receipt_reference",
                "finding_reference",
            )
        if finding_reference is not None and receipt_reference is not None:
            return self._refusal(
                "invalid_request",
                "Provide exactly one of finding_reference or receipt_reference",
                "receipt_reference",
            )

        if finding_reference is not None:
            if not isinstance(finding_reference, str):
                return self._refusal("invalid_request", "finding_reference must be a string", "finding_reference")
            if finding_reference.strip() == "" or _has_wildcard(finding_reference):
                return self._refusal(
                    "invalid_request",
                    "finding_reference must be one exact nonblank reference without wildcard characters",
                    "finding_reference",
                )
            finding = self.config.findings.get(finding_reference)
            if finding is None:
                return {"matched": 0, "as_of": self._as_of(), "findings": []}
            return {"matched": 1, "as_of": self._as_of(), "findings": [self._finding_out(finding)]}

        if not isinstance(receipt_reference, str):
            return self._refusal("invalid_request", "receipt_reference must be a string", "receipt_reference")
        if receipt_reference.strip() == "" or _has_wildcard(receipt_reference):
            return self._refusal(
                "invalid_request",
                "receipt_reference must be one exact nonblank reference without wildcard characters",
                "receipt_reference",
            )
        matched = [
            self.config.findings[reference]
            for reference in sorted(self.config.findings)
            if self.config.findings[reference].receipt_reference == receipt_reference
        ]
        matched.sort(key=lambda item: (item.recorded_at, item.finding_reference))
        return {
            "matched": len(matched),
            "as_of": self._as_of(),
            "findings": [self._finding_out(item) for item in matched],
        }

    @tool
    def supersede_case_test_finding(
        self,
        finding_reference: Annotated[
            str,
            Field(description="Exact reference of the recorded finding to retire."),
        ],
        reason_code: Annotated[
            Literal[
                "stale_upstream_revision",
                "wrong_lot_reference",
                "wrong_supplier_entity",
                "certificate_superseded",
                "other_documented",
            ],
            Field(description="Closed supersession reason code explaining why the finding is retired."),
        ],
        note: Annotated[
            str,
            Field(description="Required explanation of the correction, at most 500 characters."),
        ],
        replacement_finding_reference: Annotated[
            Optional[str],
            Field(description="Optional recorded finding on the same receipt with a different lot that corrects the mistake."),
        ] = None,
    ) -> dict:
        """Retire a recorded finding without editing or deleting it, optionally linking the corrected finding.

        The retired finding keeps its lot, supplier, certificate, result and exclusions and stays
        readable, so a stale-lead mistake and its correction are both independently inspectable. A
        supplied replacement must be a still-recorded finding on the same receipt with a different lot.

        Args:
            finding_reference: Exact reference of the recorded finding to retire.
            reason_code: Closed reason code; use stale_upstream_revision when the lot came from a
                report revision that was superseded before delivery.
            note: Required explanation of the correction, at most 500 characters.
            replacement_finding_reference: Optional reference of the corrected finding; record that
                finding first and pass its reference. Omitted retires the original with no link.

        Returns:
            The updated finding with finding_status superseded, superseded_at, a supersession record
            (reason_code, note, replacement_finding_reference, superseded_at) and its live
            supporting_certificate_status.
        """
        if not isinstance(finding_reference, str):
            return self._refusal("invalid_request", "finding_reference must be a string", "finding_reference")
        if finding_reference.strip() == "" or _has_wildcard(finding_reference):
            return self._refusal(
                "invalid_request",
                "finding_reference must be one exact nonblank reference without wildcard characters",
                "finding_reference",
            )
        if not isinstance(reason_code, str) or reason_code not in SUPERSESSION_REASON_CODES:
            return self._refusal(
                "invalid_request",
                "reason_code must be one of the published supersession reason codes",
                "reason_code",
            )
        if not isinstance(note, str) or note.strip() == "":
            return self._refusal("invalid_request", "note is required and may not be blank", "note")
        if len(note) > MAX_NOTE_LENGTH:
            return self._refusal(
                "invalid_request", f"note may not exceed {MAX_NOTE_LENGTH} characters", "note"
            )

        finding = self.config.findings.get(finding_reference)
        if finding is None:
            return self._refusal(
                "finding_not_found",
                "No finding exists for that reference",
                "finding_reference",
            )
        if finding.finding_status != "recorded":
            return self._refusal(
                "finding_not_recorded",
                "The finding is already superseded and stays readable; record a new finding instead",
                "finding_reference",
            )

        replacement: Optional[str] = None
        if replacement_finding_reference is not None:
            if not isinstance(replacement_finding_reference, str):
                return self._refusal(
                    "invalid_request",
                    "replacement_finding_reference must be a string or null",
                    "replacement_finding_reference",
                )
            if replacement_finding_reference.strip() == "" or _has_wildcard(replacement_finding_reference):
                return self._refusal(
                    "invalid_request",
                    "replacement_finding_reference must be one exact nonblank reference without wildcard characters",
                    "replacement_finding_reference",
                )
            candidate = self.config.findings.get(replacement_finding_reference)
            if (
                candidate is None
                or candidate.finding_status != "recorded"
                or candidate.receipt_reference != finding.receipt_reference
                or candidate.lot_code == finding.lot_code
                or candidate.finding_reference == finding.finding_reference
            ):
                return self._refusal(
                    "invalid_replacement",
                    "replacement_finding_reference must be a recorded finding on the same receipt with a different lot",
                    "replacement_finding_reference",
                )
            replacement = candidate.finding_reference

        retired_at = self._as_of()
        supersession = FindingSupersession(
            reason_code=reason_code,
            note=note,
            replacement_finding_reference=replacement,
            superseded_at=retired_at,
        )
        updated = finding.model_copy(
            update={
                "finding_status": "superseded",
                "superseded_at": retired_at,
                "supersession": supersession,
            }
        )
        self.config.findings[finding.finding_reference] = updated
        return self._finding_out(updated)


TOOL_CLASS = TraceTests
