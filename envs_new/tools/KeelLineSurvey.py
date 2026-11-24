"""KeelLineSurvey — the licensed marine surveyor's desk at Sable Point Harbor, Maine.

State module (Pydantic v2) plus the agent-facing tool class for the surveyor
member of the SablePointHarbor ecosystem: versioned survey orders received from
NorthReefMarine, local report drafts, and immutable exported survey-report
revisions.  This member never binds, declines or otherwise opines on coverage.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed vocabularies (wire values, kept verbatim)
# ---------------------------------------------------------------------------

SURVEY_TYPES: List[str] = ["CONDITION_AND_VALUATION", "PRE_PURCHASE", "DAMAGE_CLAIM"]
OVERALL_CONDITIONS: List[str] = ["EXCELLENT", "GOOD", "FAIR", "POOR"]
SEVERITIES: List[str] = ["REQUIRED", "RECOMMENDED", "ADVISORY"]
RECOMMENDATIONS: List[str] = ["BIND", "BIND_WITH_REQUIREMENTS", "DECLINE"]

FINDING_CODE_PATTERN = r"^[A-Z][A-Z0-9_]*$"
_FINDING_CODE_RE = re.compile(FINDING_CODE_PATTERN)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")

WIRE_REPORT_FIELDS: List[str] = [
    "survey_report_id",
    "revision",
    "previous_revision",
    "survey_order_id",
    "survey_order_revision",
    "policy_id",
    "vessel_id",
    "survey_date",
    "overall_condition",
    "market_value_cents",
    "recommendation",
    "findings",
    "surveyor_license",
    "finalized_at",
]


# ---------------------------------------------------------------------------
# Time helpers — America/New_York calendar dates without external tzdata
# ---------------------------------------------------------------------------

def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    delta = (weekday - first.weekday()) % 7
    return first + timedelta(days=delta + 7 * (n - 1))


def _dst_start_utc(year: int) -> datetime:
    day = _nth_weekday(year, 3, 6, 2)  # second Sunday of March
    return datetime(day.year, day.month, day.day, 7, 0, tzinfo=timezone.utc)


def _dst_end_utc(year: int) -> datetime:
    day = _nth_weekday(year, 11, 6, 1)  # first Sunday of November
    return datetime(day.year, day.month, day.day, 6, 0, tzinfo=timezone.utc)


def _utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp {value!r} carries no UTC offset")
    return parsed.astimezone(timezone.utc)


def _ny_date(moment: datetime) -> date:
    moment = moment.astimezone(timezone.utc)
    offset = -4 if (_dst_start_utc(moment.year) <= moment < _dst_end_utc(moment.year)) else -5
    return (moment + timedelta(hours=offset)).date()


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: dict = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

class SurveyFinding(BaseModel):
    finding_code: str = Field(
        ...,
        description="Uppercase token naming the inspected item or defect, e.g. SHAFT_LOG_HOSE.",
        pattern=FINDING_CODE_PATTERN,
    )
    severity: Literal["REQUIRED", "RECOMMENDED", "ADVISORY"] = Field(
        ...,
        description="Closed severity enum: REQUIRED, RECOMMENDED or ADVISORY.",
    )
    note: str = Field(..., description="Human-readable finding text carried on the wire.")


class ReceivedSurveyOrderVersion(BaseModel):
    survey_order_id: str = Field(
        ...,
        description="Survey-order business ID stable across revisions, e.g. SO-2026-0003.",
    )
    revision: int = Field(..., ge=1, description="Integer revision starting at 1; highest held revision is locally current.")
    previous_revision: Optional[int] = Field(
        None,
        description="Immediate prior revision of the same survey_order_id, or null for revision 1.",
    )
    policy_id: str = Field(..., description="Shared policy reference such as POL-2026-4412; creates no policy record.")
    vessel_id: str = Field(..., description="Shared vessel reference such as VSL-0107; creates no vessel record.")
    owner_id: str = Field(..., description="Shared owner reference such as OWN-0231; creates no owner record.")
    survey_type: Literal["CONDITION_AND_VALUATION", "PRE_PURCHASE", "DAMAGE_CLAIM"] = Field(
        ...,
        description="Closed survey-type enum ordered by the insurer.",
    )
    due_date: str = Field(
        ...,
        description="Calendar due date in America/New_York (YYYY-MM-DD); used only for the local overdue flag.",
    )
    ordered_at: str = Field(..., description="ISO 8601 UTC timestamp ending in Z when the insurer ordered the survey.")


class SurveyReportRevision(BaseModel):
    survey_report_id: str = Field(
        ...,
        description="Report business ID stable across revisions, e.g. SR-2026-0012.",
    )
    revision: int = Field(..., ge=1, description="Integer revision of this survey_report_id, starting at 1.")
    previous_revision: Optional[int] = Field(
        None,
        description="Immediate prior revision of the same survey_report_id, or null for revision 1; tool-assigned.",
    )
    survey_order_id: str = Field(..., description="Fixed reference to the received survey order being fulfilled.")
    survey_order_revision: int = Field(..., ge=1, description="Held revision of survey_order_id fulfilled by this report.")
    policy_id: str = Field(..., description="Policy derived from the fulfilled order revision; fixed for the report ID.")
    vessel_id: str = Field(..., description="Vessel derived from the fulfilled order revision; fixed for the report ID.")
    survey_date: str = Field(..., description="America/New_York calendar date of attendance (YYYY-MM-DD).")
    overall_condition: Literal["EXCELLENT", "GOOD", "FAIR", "POOR"] = Field(
        ...,
        description="Closed overall-condition enum.",
    )
    market_value_cents: int = Field(
        ...,
        ge=1,
        description="Positive integer US cents: fair market value as of survey_date.",
    )
    recommendation: Literal["BIND", "BIND_WITH_REQUIREMENTS", "DECLINE"] = Field(
        ...,
        description="Closed survey-recommendation enum; a professional opinion, never a coverage status.",
    )
    findings: List[SurveyFinding] = Field(
        default_factory=list,
        description="Finding set carried on the wire; replaced wholesale by each update or revision.",
    )
    surveyor_license: str = Field(
        ...,
        description="Opaque credential/accreditation identifier that must exist in the credential lookup.",
    )
    finalized_at: Optional[str] = Field(
        None,
        description="ISO 8601 UTC timestamp ending in Z set at export; null while the revision is a draft.",
    )
    local_status: Literal["DRAFT", "EXPORTED"] = Field(
        default="DRAFT",
        description="Local-only lifecycle status; never added to the survey-report wire.",
    )
    retired_at: Optional[str] = Field(
        None,
        description="Local-only ISO 8601 UTC timestamp ending in Z set by retire_survey_report; null unless retired.",
    )


class Vessel(BaseModel):
    vessel_id: str = Field(..., description="Shared vessel identifier such as VSL-0107.")
    vessel_name: str = Field(..., description="Display name, e.g. Aster.")
    vessel_type: str = Field(..., description="Display description, e.g. sloop or powerboat.")
    vessel_length_ft: float = Field(..., ge=0, description="Decimal feet, e.g. 32.5; display only.")
    owner_id: str = Field(..., description="Shared owner identifier such as OWN-0231.")
    home_slip_code: str = Field(..., description="Home slip such as B-14; display only.")


class PolicyReference(BaseModel):
    policy_id: str = Field(..., description="Shared policy identifier such as POL-2026-4412.")
    vessel_id: str = Field(..., description="Vessel referenced by the policy.")
    owner_id: str = Field(..., description="Owner referenced by the policy.")
    insurer: str = Field(..., description="Insurer name, e.g. NorthReefMarine.")
    term_start: str = Field(..., description="Calendar start date of the policy term in America/New_York.")
    term_end: str = Field(..., description="Calendar end date of the policy term in America/New_York.")


class SurveyorCredential(BaseModel):
    surveyor_license: str = Field(
        ...,
        description="Opaque credential/accreditation identifier such as ME-MI-1187; never a state licence.",
    )
    surveyor_name: str = Field(..., description="Display name of the credentialed surveyor.")
    accreditation: str = Field(..., description="Accreditation label such as AMS or NAMS-CMS.")


class FindingCode(BaseModel):
    finding_code: str = Field(
        ...,
        description="Uppercase token suggestion such as SHAFT_LOG_HOSE.",
        pattern=FINDING_CODE_PATTERN,
    )
    description: str = Field(..., description="Human-readable description of the suggested finding code.")


def _default_vessels() -> Dict[str, Vessel]:
    return {
        "VSL-0107": Vessel(
            vessel_id="VSL-0107",
            vessel_name="Aster",
            vessel_type="sloop",
            vessel_length_ft=32.5,
            owner_id="OWN-0231",
            home_slip_code="B-14",
        ),
        "VSL-0114": Vessel(
            vessel_id="VSL-0114",
            vessel_name="Gull",
            vessel_type="powerboat",
            vessel_length_ft=27.0,
            owner_id="OWN-0288",
            home_slip_code="C-06",
        ),
    }


def _default_policies() -> Dict[str, PolicyReference]:
    return {
        "POL-2026-4412": PolicyReference(
            policy_id="POL-2026-4412",
            vessel_id="VSL-0107",
            owner_id="OWN-0231",
            insurer="NorthReefMarine",
            term_start="2025-06-01",
            term_end="2026-05-31",
        )
    }


def _default_credentials() -> Dict[str, SurveyorCredential]:
    return {
        "ME-MI-1187": SurveyorCredential(
            surveyor_license="ME-MI-1187",
            surveyor_name="KeelLine Principal",
            accreditation="AMS",
        ),
        "ME-MI-0642": SurveyorCredential(
            surveyor_license="ME-MI-0642",
            surveyor_name="Hollis Vance",
            accreditation="NAMS-CMS",
        ),
    }


def _default_finding_codes() -> Dict[str, FindingCode]:
    rows = [
        ("SHAFT_LOG_HOSE", "Shaft log hose condition and corrosion."),
        ("HULL_BLISTERS", "Hull blistering below the waterline."),
        ("DECK_CORE_MOISTURE", "Elevated moisture readings in cored deck panels."),
        ("THRU_HULL_FITTING", "Through-hull fitting and seacock condition."),
        ("FUEL_HOSE_AGE", "Fuel hose age and serviceability."),
        ("NAV_LIGHTS", "Navigation light operation and mounting."),
        ("FIRE_EXTINGUISHER_STOWAGE", "Fire extinguisher charge and stowage."),
        ("BILGE_PUMP", "Bilge pump capacity and float switch operation."),
    ]
    return {code: FindingCode(finding_code=code, description=text) for code, text in rows}


def _default_survey_orders() -> Dict[str, ReceivedSurveyOrderVersion]:
    order = ReceivedSurveyOrderVersion(
        survey_order_id="SO-2026-0003",
        revision=1,
        previous_revision=None,
        policy_id="POL-2026-4412",
        vessel_id="VSL-0107",
        owner_id="OWN-0231",
        survey_type="CONDITION_AND_VALUATION",
        due_date="2026-05-01",
        ordered_at="2026-04-02T15:00:00Z",
    )
    return {"SO-2026-0003|1": order}


class KeelLineSurveyState(BaseModel):
    current_time: str = Field(
        default="2026-04-06T12:00:00+00:00",
        description="Current instant as ISO 8601 UTC; the runtime owns and advances it.",
    )
    vessels: Dict[str, Vessel] = Field(
        default_factory=_default_vessels,
        description="Read-only shared vessel register rows keyed by vessel_id.",
    )
    policies: Dict[str, PolicyReference] = Field(
        default_factory=_default_policies,
        description="Read-only policy context mirror keyed by policy_id; never evidence of coverage.",
    )
    surveyor_credentials: Dict[str, SurveyorCredential] = Field(
        default_factory=_default_credentials,
        description="Usable surveyor credentials keyed by surveyor_license.",
    )
    finding_codes: Dict[str, FindingCode] = Field(
        default_factory=_default_finding_codes,
        description="Suggested finding codes keyed by finding_code; a suggestion list, not a gate.",
    )
    survey_orders: Dict[str, ReceivedSurveyOrderVersion] = Field(
        default_factory=_default_survey_orders,
        description="Received survey-order revisions keyed by '<survey_order_id>|<revision>'.",
    )
    report_revisions: Dict[str, SurveyReportRevision] = Field(
        default_factory=dict,
        description="Local report revisions (draft and exported) keyed by '<survey_report_id>|<revision>'.",
    )


DATABASE_SCHEMA = [
    SurveyFinding,
    ReceivedSurveyOrderVersion,
    SurveyReportRevision,
    Vessel,
    PolicyReference,
    SurveyorCredential,
    FindingCode,
    KeelLineSurveyState,
]


AUTHORING_POLICY = {
    "seed": [
        "/vessels",
        "/policies",
        "/surveyor_credentials",
        "/finding_codes",
        "/survey_orders",
    ],
    "advance": [],
    "protected": ["/report_revisions"],
    "collections": {
        "/vessels": {"key": "vessel_id"},
        "/policies": {"key": "policy_id"},
        "/surveyor_credentials": {"key": "surveyor_license"},
        "/finding_codes": {"key": "finding_code"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored edits that break survey-order or report-revision invariants.

    Checks only the links and committed copies authoring could break: the
    survey-order predecessor chain, the report-revision chain per business ID,
    the fixed (survey_order_id, policy_id, vessel_id) triple, held-order links,
    and immutability of stored report wire content.
    """
    after_orders = after.get("survey_orders") or {}
    for key, order in after_orders.items():
        order_id = order.get("survey_order_id")
        revision = order.get("revision")
        previous = order.get("previous_revision")
        if not isinstance(order_id, str) or not order_id:
            raise ValueError(
                f"survey_orders[{key!r}].survey_order_id must be a non-empty string such as 'SO-2026-0003'; got {order_id!r}"
            )
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
            raise ValueError(f"survey_orders[{key!r}].revision must be an integer >= 1; got {revision!r}")
        if key != f"{order_id}|{revision}":
            raise ValueError(
                f"survey_orders[{key!r}] must be keyed '<survey_order_id>|<revision>'; the record is {order_id!r}|{revision!r}"
            )
        if revision == 1 and previous is not None:
            raise ValueError(f"survey_orders[{key!r}].previous_revision must be null for revision 1; got {previous!r}")
        if revision > 1 and previous != revision - 1:
            raise ValueError(
                f"survey_orders[{key!r}].previous_revision must be {revision - 1} (the immediately prior revision of "
                f"{order_id!r}); got {previous!r}"
            )

    before_reports = before.get("report_revisions") or {}
    after_reports = after.get("report_revisions") or {}
    for key in before_reports:
        if key not in after_reports:
            raise ValueError(
                f"report_revisions[{key!r}] is stored history and cannot be deleted by authoring; "
                "unsent drafts are removed only through discard_survey_report_draft"
            )

    groups: Dict[str, List[dict]] = {}
    for key, report in after_reports.items():
        report_id = report.get("survey_report_id")
        revision = report.get("revision")
        if key != f"{report_id}|{revision}":
            raise ValueError(
                f"report_revisions[{key!r}] must be keyed '<survey_report_id>|<revision>'; "
                f"the record is {report_id!r}|{revision!r}"
            )
        previous_row = before_reports.get(key)
        if previous_row is not None:
            for field in WIRE_REPORT_FIELDS:
                if previous_row.get(field) != report.get(field):
                    raise ValueError(
                        f"report_revisions[{key!r}].{field} is committed and cannot change from "
                        f"{previous_row.get(field)!r} to {report.get(field)!r}; draft the next revision instead"
                    )
            if previous_row.get("local_status") == "EXPORTED" and report.get("local_status") != "EXPORTED":
                raise ValueError(
                    f"report_revisions[{key!r}].local_status must stay 'EXPORTED' once exported; "
                    f"got {report.get('local_status')!r}"
                )
        status = report.get("local_status")
        if status == "DRAFT":
            if report.get("finalized_at") is not None or report.get("retired_at") is not None:
                raise ValueError(
                    f"report_revisions[{key!r}] has local_status 'DRAFT', so finalized_at and retired_at must be null; "
                    f"got finalized_at={report.get('finalized_at')!r}, retired_at={report.get('retired_at')!r}"
                )
        elif status == "EXPORTED":
            if not report.get("finalized_at"):
                raise ValueError(
                    f"report_revisions[{key!r}].finalized_at must be an ISO 8601 UTC timestamp once "
                    f"local_status is 'EXPORTED'; got {report.get('finalized_at')!r}"
                )
        else:
            raise ValueError(
                f"report_revisions[{key!r}].local_status must be 'DRAFT' or 'EXPORTED'; got {status!r}"
            )
        value = report.get("market_value_cents")
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(
                f"report_revisions[{key!r}].market_value_cents must be a positive integer count of US cents; "
                f"got {value!r}"
            )
        findings = report.get("findings") or []
        for index, finding in enumerate(findings):
            if finding.get("severity") not in SEVERITIES:
                raise ValueError(
                    f"report_revisions[{key!r}].findings[{index}].severity must be one of "
                    f"{', '.join(SEVERITIES)}; got {finding.get('severity')!r}"
                )
        if report.get("recommendation") == "BIND_WITH_REQUIREMENTS" and not any(
            finding.get("severity") == "REQUIRED" for finding in findings
        ):
            raise ValueError(
                f"report_revisions[{key!r}] recommends 'BIND_WITH_REQUIREMENTS' but carries no finding with severity "
                "'REQUIRED'; add a REQUIRED finding or use 'BIND' or 'DECLINE'"
            )
        order_key = f"{report.get('survey_order_id')}|{report.get('survey_order_revision')}"
        order = after_orders.get(order_key)
        if order is None:
            raise ValueError(
                f"report_revisions[{key!r}].survey_order_revision must cite a held survey order; "
                f"{order_key!r} is not in survey_orders"
            )
        if report.get("policy_id") != order.get("policy_id") or report.get("vessel_id") != order.get("vessel_id"):
            raise ValueError(
                f"report_revisions[{key!r}] must carry the fulfilled order's references policy_id "
                f"{order.get('policy_id')!r} and vessel_id {order.get('vessel_id')!r}; got "
                f"{report.get('policy_id')!r} and {report.get('vessel_id')!r}"
            )
        groups.setdefault(report_id, []).append(report)

    for report_id, rows in groups.items():
        rows.sort(key=lambda row: row["revision"])
        base = rows[0]
        if base["revision"] != 1 or base.get("previous_revision") is not None:
            raise ValueError(
                f"report_revisions for {report_id!r} must start at revision 1 with previous_revision null; found "
                f"revision {base['revision']!r} with previous_revision {base.get('previous_revision')!r}"
            )
        for prior, row in zip(rows, rows[1:]):
            if row["revision"] != prior["revision"] + 1 or row.get("previous_revision") != prior["revision"]:
                raise ValueError(
                    f"report_revisions[{report_id!r}|{row['revision']!r}].previous_revision must be "
                    f"{prior['revision']} (the immediately prior revision of {report_id!r}); "
                    f"got {row.get('previous_revision')!r}"
                )
            if (row.get("survey_order_id"), row.get("policy_id"), row.get("vessel_id")) != (
                base.get("survey_order_id"),
                base.get("policy_id"),
                base.get("vessel_id"),
            ):
                raise ValueError(
                    f"report_revisions[{report_id!r}|{row['revision']!r}] must keep survey_order_id "
                    f"{base.get('survey_order_id')!r}, policy_id {base.get('policy_id')!r} and vessel_id "
                    f"{base.get('vessel_id')!r}; got {row.get('survey_order_id')!r}, {row.get('policy_id')!r} and "
                    f"{row.get('vessel_id')!r}"
                )
            if prior.get("retired_at") is None and row.get("survey_date") != prior.get("survey_date"):
                raise ValueError(
                    f"report_revisions[{report_id!r}|{row['revision']!r}].survey_date must remain "
                    f"{prior.get('survey_date')!r} while revision {prior['revision']} is unretired; "
                    "retire it with retire_survey_report first, or keep the original attendance date"
                )


# ---------------------------------------------------------------------------
# Tool class
# ---------------------------------------------------------------------------

class KeelLineSurvey:
    """Surveyor's desk: versioned survey orders in, versioned survey reports out."""

    def __init__(self, config: dict):
        self.config = KeelLineSurveyState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _utc(self.config.current_time)

    def _today_ny(self) -> date:
        return _ny_date(self._now())

    @staticmethod
    def _order_key(survey_order_id: str, revision: int) -> str:
        return f"{survey_order_id}|{revision}"

    @staticmethod
    def _report_key(survey_report_id: str, revision: int) -> str:
        return f"{survey_report_id}|{revision}"

    def _held_order(self, survey_order_id: str, revision: int) -> Optional[ReceivedSurveyOrderVersion]:
        return self.config.survey_orders.get(self._order_key(survey_order_id, revision))

    def _highest_held_order_revision(self, survey_order_id: str) -> int:
        highest = 0
        for order in self.config.survey_orders.values():
            if order.survey_order_id == survey_order_id and order.revision > highest:
                highest = order.revision
        return highest

    def _revisions_for(self, survey_report_id: str) -> List[SurveyReportRevision]:
        rows = [rep for rep in self.config.report_revisions.values() if rep.survey_report_id == survey_report_id]
        rows.sort(key=lambda rep: rep.revision)
        return rows

    def _highest_exported(self, survey_report_id: str) -> Optional[SurveyReportRevision]:
        rows = [
            rep
            for rep in self.config.report_revisions.values()
            if rep.survey_report_id == survey_report_id and rep.local_status == "EXPORTED"
        ]
        if not rows:
            return None
        rows.sort(key=lambda rep: rep.revision)
        return rows[-1]

    def _is_processed(self, survey_order_id: str, revision: int) -> bool:
        for rep in self.config.report_revisions.values():
            if rep.survey_order_id == survey_order_id and rep.survey_order_revision == revision:
                return True
        return False

    def _order_payload(self, order: ReceivedSurveyOrderVersion) -> dict:
        return {
            "survey_order_id": order.survey_order_id,
            "revision": order.revision,
            "previous_revision": order.previous_revision,
            "policy_id": order.policy_id,
            "vessel_id": order.vessel_id,
            "owner_id": order.owner_id,
            "survey_type": order.survey_type,
            "due_date": order.due_date,
            "ordered_at": order.ordered_at,
        }

    def _wire_payload(self, rep: SurveyReportRevision) -> dict:
        return {
            "survey_report_id": rep.survey_report_id,
            "revision": rep.revision,
            "previous_revision": rep.previous_revision,
            "survey_order_id": rep.survey_order_id,
            "survey_order_revision": rep.survey_order_revision,
            "policy_id": rep.policy_id,
            "vessel_id": rep.vessel_id,
            "survey_date": rep.survey_date,
            "overall_condition": rep.overall_condition,
            "market_value_cents": rep.market_value_cents,
            "recommendation": rep.recommendation,
            "findings": [
                {"finding_code": finding.finding_code, "severity": finding.severity, "note": finding.note}
                for finding in rep.findings
            ],
            "surveyor_license": rep.surveyor_license,
            "finalized_at": rep.finalized_at,
        }

    def _draft_payload(self, rep: SurveyReportRevision) -> dict:
        payload = self._wire_payload(rep)
        payload["local_status"] = rep.local_status
        return payload

    def _parse_date_arg(self, value, field: str):
        if not isinstance(value, str) or _DATE_RE.match(value) is None:
            return None, _error(
                "invalid_" + field,
                f"{field} must be a calendar date in America/New_York formatted YYYY-MM-DD; got {value!r}.",
                field,
            )
        try:
            return date.fromisoformat(value), None
        except ValueError:
            return None, _error(
                "invalid_" + field,
                f"{field} {value!r} is not a real calendar date; use YYYY-MM-DD.",
                field,
            )

    def _validate_findings(self, raw):
        if not isinstance(raw, list):
            return None, _error(
                "invalid_findings",
                "findings must be an array of objects with finding_code, severity and note; got "
                f"{type(raw).__name__}.",
                "findings",
            )
        parsed: List[SurveyFinding] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, _error(
                    "invalid_finding",
                    f"findings[{index}] must be an object with finding_code, severity and note; got "
                    f"{type(item).__name__}.",
                    "findings",
                )
            keys = sorted(item.keys())
            if keys != ["finding_code", "note", "severity"]:
                return None, _error(
                    "invalid_finding",
                    f"findings[{index}] must contain exactly finding_code, severity and note; got {keys}.",
                    "findings",
                )
            code = item["finding_code"]
            severity = item["severity"]
            note = item["note"]
            if not isinstance(code, str) or _FINDING_CODE_RE.match(code) is None:
                return None, _error(
                    "invalid_finding_code",
                    f"findings[{index}].finding_code must be an uppercase token matching {FINDING_CODE_PATTERN} "
                    f"such as SHAFT_LOG_HOSE; got {code!r}.",
                    "findings",
                )
            if severity not in SEVERITIES:
                return None, _error(
                    "invalid_severity",
                    f"findings[{index}].severity must be one of {', '.join(SEVERITIES)}; got {severity!r}.",
                    "findings",
                )
            if not isinstance(note, str):
                return None, _error(
                    "invalid_finding_note",
                    f"findings[{index}].note must be a string; got {type(note).__name__}.",
                    "findings",
                )
            parsed.append(SurveyFinding(finding_code=code, severity=severity, note=note))
        return parsed, None

    def _check_content(
        self,
        overall_condition,
        market_value_cents,
        recommendation,
        findings: List[SurveyFinding],
        surveyor_license,
    ) -> Optional[dict]:
        if not isinstance(market_value_cents, int) or isinstance(market_value_cents, bool) or market_value_cents <= 0:
            return _error(
                "invalid_market_value",
                f"market_value_cents must be a positive integer count of US cents (fair market value, not replacement "
                f"cost); got {market_value_cents!r}.",
                "market_value_cents",
            )
        if overall_condition not in OVERALL_CONDITIONS:
            return _error(
                "invalid_overall_condition",
                f"overall_condition must be one of {', '.join(OVERALL_CONDITIONS)}; got {overall_condition!r}.",
                "overall_condition",
            )
        if recommendation not in RECOMMENDATIONS:
            return _error(
                "invalid_recommendation",
                f"recommendation must be one of {', '.join(RECOMMENDATIONS)}; got {recommendation!r}.",
                "recommendation",
            )
        if not isinstance(surveyor_license, str) or surveyor_license not in self.config.surveyor_credentials:
            return _error(
                "unknown_surveyor_license",
                f"surveyor_license {surveyor_license!r} is not a usable credential; use one of "
                f"{sorted(self.config.surveyor_credentials)} from list_reference_data.",
                "surveyor_license",
            )
        if recommendation == "BIND_WITH_REQUIREMENTS" and not any(
            finding.severity == "REQUIRED" for finding in findings
        ):
            return _error(
                "missing_required_finding",
                "recommendation BIND_WITH_REQUIREMENTS requires at least one finding with severity REQUIRED; add a "
                "REQUIRED finding or choose BIND or DECLINE.",
                "findings",
            )
        return None

    def _check_report(self, rep: SurveyReportRevision) -> Optional[dict]:
        order = self._held_order(rep.survey_order_id, rep.survey_order_revision)
        if order is None:
            return _error(
                "survey_order_revision_not_held",
                f"survey order {rep.survey_order_id} revision {rep.survey_order_revision} is not held locally; import it "
                "with import_survey_order or cite a held revision from list_survey_orders.",
                "survey_order_revision",
            )
        if rep.policy_id != order.policy_id or rep.vessel_id != order.vessel_id:
            return _error(
                "order_reference_mismatch",
                f"{rep.survey_report_id} cites policy {rep.policy_id} and vessel {rep.vessel_id}, but survey order "
                f"{order.survey_order_id} revision {order.revision} names policy {order.policy_id} and vessel "
                f"{order.vessel_id}.",
                "survey_order_revision",
            )
        for row in self._revisions_for(rep.survey_report_id):
            if (row.survey_order_id, row.policy_id, row.vessel_id) != (
                rep.survey_order_id,
                rep.policy_id,
                rep.vessel_id,
            ):
                return _error(
                    "fixed_reference_changed",
                    f"{rep.survey_report_id} is fixed to survey order {row.survey_order_id}, policy {row.policy_id} and "
                    f"vessel {row.vessel_id} (revision {row.revision}); revision {rep.revision} would name survey order "
                    f"{rep.survey_order_id}, policy {rep.policy_id} and vessel {rep.vessel_id}. Start a new "
                    "survey_report_id for a different subject.",
                    "survey_order_id",
                )
        try:
            survey_day = date.fromisoformat(rep.survey_date)
        except ValueError:
            return _error(
                "invalid_survey_date",
                f"survey_date {rep.survey_date!r} is not a real calendar date; use YYYY-MM-DD in America/New_York.",
                "survey_date",
            )
        today = self._today_ny()
        if survey_day > today:
            return _error(
                "survey_date_in_future",
                f"survey_date {rep.survey_date} is after the current America/New_York date {today.isoformat()}; "
                "advance time before recording attendance on a future date.",
                "survey_date",
            )
        ordered_day = _ny_date(_utc(order.ordered_at))
        if survey_day < ordered_day:
            return _error(
                "survey_date_before_order",
                f"survey_date {rep.survey_date} precedes the America/New_York order date {ordered_day.isoformat()} of "
                f"{order.survey_order_id} revision {order.revision}.",
                "survey_date",
            )
        content_error = self._check_content(
            rep.overall_condition,
            rep.market_value_cents,
            rep.recommendation,
            rep.findings,
            rep.surveyor_license,
        )
        if content_error is not None:
            return content_error
        if rep.previous_revision is not None:
            prior = self.config.report_revisions.get(self._report_key(rep.survey_report_id, rep.previous_revision))
            if (
                prior is not None
                and prior.local_status == "EXPORTED"
                and prior.retired_at is None
                and rep.survey_date != prior.survey_date
            ):
                return _error(
                    "survey_date_change_requires_retirement",
                    f"survey_date must remain {prior.survey_date} for {rep.survey_report_id} revision {rep.revision}; "
                    f"retire revision {prior.revision} with retire_survey_report first to reissue with a corrected "
                    "attendance date.",
                    "survey_date",
                )
        return None

    def _is_current(self, rep: SurveyReportRevision) -> bool:
        highest = self._highest_exported(rep.survey_report_id)
        return highest is not None and highest.revision == rep.revision and highest.retired_at is None

    def _is_overdue(self, rep: SurveyReportRevision) -> bool:
        order = self._held_order(rep.survey_order_id, rep.survey_order_revision)
        if order is None or not rep.finalized_at:
            return False
        try:
            due = date.fromisoformat(order.due_date)
            finalized_day = _ny_date(_utc(rep.finalized_at))
        except ValueError:
            return False
        return finalized_day > due

    def _order_revision_superseded(self, rep: SurveyReportRevision) -> bool:
        return self._highest_held_order_revision(rep.survey_order_id) > rep.survey_order_revision

    # -- receiving handoff --------------------------------------------------

    @tool
    def import_survey_order(
        self,
        survey_order_id: str,
        revision: int,
        previous_revision: Optional[int],
        policy_id: str,
        vessel_id: str,
        owner_id: str,
        survey_type: Literal["CONDITION_AND_VALUATION", "PRE_PURCHASE", "DAMAGE_CLAIM"],
        due_date: str,
        ordered_at: str,
    ) -> dict:
        """Store one versioned survey order received from NorthReefMarine.

        The order is the only authority to survey: it fixes policy, vessel, owner
        and scope, and creates no vessel, policy, coverage or engagement record.
        A new revision is accepted in any arrival order; an exact duplicate of the
        same survey_order_id and revision is refused without a write.

        Args:
            survey_order_id: Survey-order business ID such as SO-2026-0003, stable across revisions.
            revision: Integer revision starting at 1.
            previous_revision: Immediate prior revision of the same survey_order_id; null for revision 1, otherwise revision - 1.
            policy_id: Policy reference named by the insurer, e.g. POL-2026-4412.
            vessel_id: Vessel reference named by the insurer, e.g. VSL-0107.
            owner_id: Owner reference named by the insurer, e.g. OWN-0231.
            survey_type: CONDITION_AND_VALUATION, PRE_PURCHASE or DAMAGE_CLAIM.
            due_date: Calendar due date in America/New_York, YYYY-MM-DD.
            ordered_at: Order timestamp, ISO 8601 UTC ending in Z.

        Returns:
            The stored order revision with every wire field plus derived processed, or an error envelope when refused.
        """
        if not isinstance(survey_order_id, str) or not survey_order_id.strip():
            return _error(
                "invalid_survey_order_id",
                f"survey_order_id must be a non-empty string such as SO-2026-0003; got {survey_order_id!r}.",
                "survey_order_id",
            )
        survey_order_id = survey_order_id.strip()
        if not isinstance(revision, int) or isinstance(revision, bool):
            return _error("invalid_revision", f"revision must be an integer >= 1; got {revision!r}.", "revision")
        if revision < 1:
            return _error("invalid_revision", f"revision must be an integer >= 1; got {revision!r}.", "revision")
        if revision == 1:
            if previous_revision is not None:
                return _error(
                    "invalid_previous_revision",
                    f"revision 1 must carry previous_revision null; got {previous_revision!r}.",
                    "previous_revision",
                )
        else:
            if (
                not isinstance(previous_revision, int)
                or isinstance(previous_revision, bool)
                or previous_revision != revision - 1
            ):
                return _error(
                    "invalid_previous_revision",
                    f"revision {revision} must carry previous_revision {revision - 1} (the immediately prior revision "
                    f"of {survey_order_id}); got {previous_revision!r}.",
                    "previous_revision",
                )
        for field, value in (("policy_id", policy_id), ("vessel_id", vessel_id), ("owner_id", owner_id)):
            if not isinstance(value, str) or not value.strip():
                return _error(
                    "invalid_" + field,
                    f"{field} must be a non-empty shared reference string; got {value!r}.",
                    field,
                )
        if survey_type not in SURVEY_TYPES:
            return _error(
                "invalid_survey_type",
                f"survey_type must be one of {', '.join(SURVEY_TYPES)}; got {survey_type!r}.",
                "survey_type",
            )
        parsed_due, err = self._parse_date_arg(due_date, "due_date")
        if err is not None:
            return err
        if not isinstance(ordered_at, str) or _TS_RE.match(ordered_at) is None:
            return _error(
                "invalid_ordered_at",
                f"ordered_at must be an ISO 8601 UTC timestamp ending in Z, e.g. 2026-04-02T15:00:00Z; got "
                f"{ordered_at!r}.",
                "ordered_at",
            )
        try:
            _utc(ordered_at)
        except ValueError:
            return _error(
                "invalid_ordered_at",
                f"ordered_at {ordered_at!r} is not a real timestamp; use ISO 8601 UTC ending in Z.",
                "ordered_at",
            )

        candidate = ReceivedSurveyOrderVersion(
            survey_order_id=survey_order_id,
            revision=revision,
            previous_revision=previous_revision,
            policy_id=policy_id.strip(),
            vessel_id=vessel_id.strip(),
            owner_id=owner_id.strip(),
            survey_type=survey_type,
            due_date=parsed_due.isoformat(),
            ordered_at=ordered_at,
        )
        key = self._order_key(survey_order_id, revision)
        stored = self.config.survey_orders.get(key)
        if stored is not None:
            if stored.model_dump() == candidate.model_dump():
                return _error(
                    "duplicate_survey_order",
                    f"Survey order {survey_order_id} revision {revision} already exists with identical values.",
                    "survey_order_id",
                )
            return _error(
                "conflicting_survey_order_revision",
                f"Survey order {survey_order_id} revision {revision} is already stored with different values; a "
                "corrected order must arrive as the next revision of the same survey_order_id.",
                "revision",
            )
        self.config.survey_orders[key] = candidate
        payload = self._order_payload(candidate)
        payload["processed"] = self._is_processed(survey_order_id, revision)
        return payload

    @tool
    def list_survey_orders(
        self,
        survey_order_id: Optional[str] = None,
        revision: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """List received survey-order revisions with derived processed and current flags.

        Pure read: nothing is written. Rows are ordered by survey_order_id then
        revision ascending; current marks the highest held revision of each
        survey_order_id regardless of arrival order.

        Args:
            survey_order_id: Optional exact survey-order business ID filter.
            revision: Optional exact revision filter.
            current_only: When true, keep only the highest held revision per survey_order_id.

        Returns:
            {"orders": [...]} rows carrying every wire field plus processed and current, ordered by survey_order_id then revision.
        """
        if survey_order_id is not None and not isinstance(survey_order_id, str):
            return _error("invalid_survey_order_id", "survey_order_id filter must be a string.", "survey_order_id")
        if revision is not None and (not isinstance(revision, int) or isinstance(revision, bool)):
            return _error("invalid_revision", "revision filter must be an integer.", "revision")
        if not isinstance(current_only, bool):
            return _error("invalid_current_only", "current_only must be a boolean.", "current_only")

        rows = list(self.config.survey_orders.values())
        if survey_order_id is not None:
            rows = [order for order in rows if order.survey_order_id == survey_order_id]
        if revision is not None:
            rows = [order for order in rows if order.revision == revision]
        rows.sort(key=lambda order: (order.survey_order_id, order.revision))

        highest: Dict[str, int] = {}
        for order in self.config.survey_orders.values():
            if order.revision > highest.get(order.survey_order_id, 0):
                highest[order.survey_order_id] = order.revision

        orders: List[dict] = []
        for order in rows:
            is_current = highest.get(order.survey_order_id) == order.revision
            if current_only and not is_current:
                continue
            payload = self._order_payload(order)
            payload["processed"] = self._is_processed(order.survey_order_id, order.revision)
            payload["current"] = is_current
            orders.append(payload)
        return {"orders": orders}

    # -- drafting -----------------------------------------------------------

    @tool
    def create_survey_report_draft(
        self,
        survey_report_id: str,
        survey_order_id: str,
        survey_order_revision: int,
        survey_date: str,
        overall_condition: Literal["EXCELLENT", "GOOD", "FAIR", "POOR"],
        market_value_cents: int,
        recommendation: Literal["BIND", "BIND_WITH_REQUIREMENTS", "DECLINE"],
        findings: List[Dict[str, str]],
        surveyor_license: str,
    ) -> dict:
        """Open an unsent report draft for a locally held survey-order revision.

        Policy and vessel are derived from the cited order revision and can never
        be supplied by the caller. For a new survey_report_id the draft is
        revision 1 with previous_revision null; otherwise it is the highest
        exported revision plus one. survey_date must be an America/New_York date
        no later than today and no earlier than the cited order's order date, and
        it must equal the prior exported revision's survey_date unless that
        revision has been retired.

        Args:
            survey_report_id: Report business ID, e.g. SR-2026-0012; reuse it for a correction.
            survey_order_id: Locally held survey-order business ID to fulfil.
            survey_order_revision: Locally held revision of survey_order_id to fulfil.
            survey_date: Attendance date in America/New_York, YYYY-MM-DD.
            overall_condition: EXCELLENT, GOOD, FAIR or POOR.
            market_value_cents: Positive integer US cents of fair market value at survey_date.
            recommendation: BIND, BIND_WITH_REQUIREMENTS or DECLINE; BIND_WITH_REQUIREMENTS needs a REQUIRED finding.
            findings: Array of {finding_code, severity, note}; severity is REQUIRED, RECOMMENDED or ADVISORY; may be empty.
            surveyor_license: Credential identifier from list_reference_data, e.g. ME-MI-1187.

        Returns:
            The stored draft with every report field, finalized_at null and local_status DRAFT, or an error envelope.
        """
        if not isinstance(survey_report_id, str) or not survey_report_id.strip():
            return _error(
                "invalid_survey_report_id",
                f"survey_report_id must be a non-empty string such as SR-2026-0012; got {survey_report_id!r}.",
                "survey_report_id",
            )
        survey_report_id = survey_report_id.strip()
        if not isinstance(survey_order_id, str) or not survey_order_id.strip():
            return _error(
                "invalid_survey_order_id",
                f"survey_order_id must be a non-empty string such as SO-2026-0003; got {survey_order_id!r}.",
                "survey_order_id",
            )
        survey_order_id = survey_order_id.strip()
        if (
            not isinstance(survey_order_revision, int)
            or isinstance(survey_order_revision, bool)
            or survey_order_revision < 1
        ):
            return _error(
                "invalid_survey_order_revision",
                f"survey_order_revision must be an integer >= 1; got {survey_order_revision!r}.",
                "survey_order_revision",
            )
        order = self._held_order(survey_order_id, survey_order_revision)
        if order is None:
            return _error(
                "survey_order_revision_not_held",
                f"survey order {survey_order_id} revision {survey_order_revision} is not held locally; import it with "
                "import_survey_order or cite a held revision from list_survey_orders.",
                "survey_order_revision",
            )
        parsed_date, err = self._parse_date_arg(survey_date, "survey_date")
        if err is not None:
            return err
        parsed_findings, err = self._validate_findings(findings)
        if err is not None:
            return err
        err = self._check_content(
            overall_condition, market_value_cents, recommendation, parsed_findings, surveyor_license
        )
        if err is not None:
            return err

        existing = self._revisions_for(survey_report_id)
        for row in existing:
            if (row.survey_order_id, row.policy_id, row.vessel_id) != (
                survey_order_id,
                order.policy_id,
                order.vessel_id,
            ):
                return _error(
                    "fixed_reference_changed",
                    f"{survey_report_id} is fixed to survey order {row.survey_order_id}, policy {row.policy_id} and "
                    f"vessel {row.vessel_id} (revision {row.revision}); this draft would cite survey order "
                    f"{survey_order_id}, policy {order.policy_id} and vessel {order.vessel_id}. Start a new "
                    "survey_report_id for a different subject.",
                    "survey_order_id",
                )
        highest = self._highest_exported(survey_report_id)
        revision = (highest.revision + 1) if highest is not None else 1
        previous_revision = highest.revision if highest is not None else None
        for row in existing:
            if row.revision == revision:
                return _error(
                    "draft_revision_in_use",
                    f"{survey_report_id} already holds revision {revision}; export it with export_survey_report or "
                    "discard it with discard_survey_report_draft before drafting it again.",
                    "revision",
                )

        candidate = SurveyReportRevision(
            survey_report_id=survey_report_id,
            revision=revision,
            previous_revision=previous_revision,
            survey_order_id=survey_order_id,
            survey_order_revision=survey_order_revision,
            policy_id=order.policy_id,
            vessel_id=order.vessel_id,
            survey_date=parsed_date.isoformat(),
            overall_condition=overall_condition,
            market_value_cents=market_value_cents,
            recommendation=recommendation,
            findings=parsed_findings,
            surveyor_license=surveyor_license,
            finalized_at=None,
            local_status="DRAFT",
            retired_at=None,
        )
        err = self._check_report(candidate)
        if err is not None:
            return err
        self.config.report_revisions[self._report_key(survey_report_id, revision)] = candidate
        return self._draft_payload(candidate)

    @tool
    def update_survey_report_draft(
        self,
        survey_report_id: str,
        revision: int,
        survey_order_revision: Optional[int] = None,
        survey_date: Optional[str] = None,
        overall_condition: Optional[Literal["EXCELLENT", "GOOD", "FAIR", "POOR"]] = None,
        market_value_cents: Optional[int] = None,
        recommendation: Optional[Literal["BIND", "BIND_WITH_REQUIREMENTS", "DECLINE"]] = None,
        findings: Optional[List[Dict[str, str]]] = None,
        surveyor_license: Optional[str] = None,
    ) -> dict:
        """Edit an unsent draft revision before export, including replacing the finding set.

        Only DRAFT revisions may be edited; exported revisions are immutable and
        are corrected by drafting the next revision. Omitted arguments keep their
        current value, an empty findings array clears the finding set, and every
        create-time rule is revalidated on the complete resulting draft.

        Args:
            survey_report_id: Report business ID of the draft.
            revision: Draft revision number to edit.
            survey_order_revision: Optional replacement held survey-order revision; policy and vessel must stay fixed.
            survey_date: Optional attendance date in America/New_York, YYYY-MM-DD; unchanged while the prior revision is unretired.
            overall_condition: Optional EXCELLENT, GOOD, FAIR or POOR.
            market_value_cents: Optional positive integer US cents.
            recommendation: Optional BIND, BIND_WITH_REQUIREMENTS or DECLINE.
            findings: Optional replacement array of {finding_code, severity, note}; an empty array clears findings.
            surveyor_license: Optional credential identifier that must exist in list_reference_data.

        Returns:
            The updated draft with every report field, finalized_at null and local_status DRAFT, or an error envelope.
        """
        if not isinstance(survey_report_id, str) or not survey_report_id.strip():
            return _error(
                "invalid_survey_report_id",
                f"survey_report_id must be a non-empty string such as SR-2026-0012; got {survey_report_id!r}.",
                "survey_report_id",
            )
        survey_report_id = survey_report_id.strip()
        if not isinstance(revision, int) or isinstance(revision, bool):
            return _error("invalid_revision", f"revision must be an integer >= 1; got {revision!r}.", "revision")
        draft = self.config.report_revisions.get(self._report_key(survey_report_id, revision))
        if draft is None:
            return _error(
                "draft_not_found",
                f"{survey_report_id} revision {revision} is not stored; list_survey_report_drafts shows the drafts "
                "available for editing.",
                "revision",
            )
        if draft.local_status != "DRAFT":
            return _error(
                "not_a_draft",
                f"{survey_report_id} revision {revision} is EXPORTED and immutable; draft revision {revision + 1} to "
                "correct it.",
                "revision",
            )
        if all(
            value is None
            for value in (
                survey_order_revision,
                survey_date,
                overall_condition,
                market_value_cents,
                recommendation,
                findings,
                surveyor_license,
            )
        ):
            return _error(
                "no_editable_field",
                "update_survey_report_draft needs at least one of survey_order_revision, survey_date, "
                "overall_condition, market_value_cents, recommendation, findings or surveyor_license.",
            )

        new_order_revision = draft.survey_order_revision
        if survey_order_revision is not None:
            if (
                not isinstance(survey_order_revision, int)
                or isinstance(survey_order_revision, bool)
                or survey_order_revision < 1
            ):
                return _error(
                    "invalid_survey_order_revision",
                    f"survey_order_revision must be an integer >= 1; got {survey_order_revision!r}.",
                    "survey_order_revision",
                )
            new_order_revision = survey_order_revision
        order = self._held_order(draft.survey_order_id, new_order_revision)
        if order is None:
            return _error(
                "survey_order_revision_not_held",
                f"survey order {draft.survey_order_id} revision {new_order_revision} is not held locally; cite a held "
                "revision from list_survey_orders.",
                "survey_order_revision",
            )
        for row in self._revisions_for(survey_report_id):
            if row.revision == draft.revision:
                continue
            if (row.policy_id, row.vessel_id) != (order.policy_id, order.vessel_id):
                return _error(
                    "fixed_reference_changed",
                    f"{survey_report_id} is fixed to policy {row.policy_id} and vessel {row.vessel_id} (revision "
                    f"{row.revision}); survey order {order.survey_order_id} revision {order.revision} names policy "
                    f"{order.policy_id} and vessel {order.vessel_id}.",
                    "survey_order_revision",
                )

        new_date = draft.survey_date
        if survey_date is not None:
            parsed_date, err = self._parse_date_arg(survey_date, "survey_date")
            if err is not None:
                return err
            new_date = parsed_date.isoformat()
        new_condition = draft.overall_condition if overall_condition is None else overall_condition
        new_value = draft.market_value_cents if market_value_cents is None else market_value_cents
        new_recommendation = draft.recommendation if recommendation is None else recommendation
        new_license = draft.surveyor_license if surveyor_license is None else surveyor_license
        if findings is None:
            new_findings = list(draft.findings)
        else:
            new_findings, err = self._validate_findings(findings)
            if err is not None:
                return err

        err = self._check_content(new_condition, new_value, new_recommendation, new_findings, new_license)
        if err is not None:
            return err

        candidate = SurveyReportRevision(
            survey_report_id=draft.survey_report_id,
            revision=draft.revision,
            previous_revision=draft.previous_revision,
            survey_order_id=draft.survey_order_id,
            survey_order_revision=new_order_revision,
            policy_id=order.policy_id,
            vessel_id=order.vessel_id,
            survey_date=new_date,
            overall_condition=new_condition,
            market_value_cents=new_value,
            recommendation=new_recommendation,
            findings=new_findings,
            surveyor_license=new_license,
            finalized_at=None,
            local_status="DRAFT",
            retired_at=None,
        )
        err = self._check_report(candidate)
        if err is not None:
            return err
        self.config.report_revisions[self._report_key(survey_report_id, revision)] = candidate
        return self._draft_payload(candidate)

    @tool
    def discard_survey_report_draft(self, survey_report_id: str, revision: int) -> dict:
        """Delete an unsent draft revision so nothing reaches NorthReefMarine.

        The revision number becomes reusable because discarded drafts never
        consume it, and exported revisions are untouched.

        Args:
            survey_report_id: Report business ID of the draft to delete.
            revision: Draft revision number to delete.

        Returns:
            {"survey_report_id", "revision", "discarded": true} on success, or an error envelope when refused.
        """
        if not isinstance(survey_report_id, str) or not survey_report_id.strip():
            return _error(
                "invalid_survey_report_id",
                f"survey_report_id must be a non-empty string such as SR-2026-0012; got {survey_report_id!r}.",
                "survey_report_id",
            )
        survey_report_id = survey_report_id.strip()
        if not isinstance(revision, int) or isinstance(revision, bool):
            return _error("invalid_revision", f"revision must be an integer >= 1; got {revision!r}.", "revision")
        key = self._report_key(survey_report_id, revision)
        draft = self.config.report_revisions.get(key)
        if draft is None:
            return _error(
                "draft_not_found",
                f"{survey_report_id} revision {revision} is not stored; list_survey_report_drafts shows the drafts "
                "available for discard.",
                "revision",
            )
        if draft.local_status != "DRAFT":
            return _error(
                "not_a_draft",
                f"{survey_report_id} revision {revision} is EXPORTED and cannot be discarded; exported revisions stay "
                "readable and may only be retired locally.",
                "revision",
            )
        del self.config.report_revisions[key]
        return {"survey_report_id": survey_report_id, "revision": revision, "discarded": True}

    @tool
    def export_survey_report(self, survey_report_id: str, revision: int) -> dict:
        """Finalize one draft revision as the fixed survey-report handoff to NorthReefMarine.

        All draft rules are revalidated. finalized_at is set from current_time as
        ISO 8601 UTC ending in Z, so it is never caller-set. On success the
        revision becomes immutable and exported; a second export of the same
        revision is refused.

        Args:
            survey_report_id: Report business ID of the draft to export.
            revision: Draft revision number to finalize and export.

        Returns:
            Exactly the survey-report wire object with its finalized_at timestamp, or an error envelope when refused.
        """
        if not isinstance(survey_report_id, str) or not survey_report_id.strip():
            return _error(
                "invalid_survey_report_id",
                f"survey_report_id must be a non-empty string such as SR-2026-0012; got {survey_report_id!r}.",
                "survey_report_id",
            )
        survey_report_id = survey_report_id.strip()
        if not isinstance(revision, int) or isinstance(revision, bool):
            return _error("invalid_revision", f"revision must be an integer >= 1; got {revision!r}.", "revision")
        key = self._report_key(survey_report_id, revision)
        draft = self.config.report_revisions.get(key)
        if draft is None:
            return _error(
                "draft_not_found",
                f"{survey_report_id} revision {revision} is not stored; list_survey_report_drafts shows the drafts "
                "available for export.",
                "revision",
            )
        if draft.local_status == "EXPORTED":
            return _error(
                "already_exported",
                f"{survey_report_id} revision {revision} is already exported and immutable; draft revision "
                f"{revision + 1} to correct it.",
                "revision",
            )
        err = self._check_report(draft)
        if err is not None:
            return err
        finalized_at = _iso_z(self._now())
        exported = draft.model_copy(update={"finalized_at": finalized_at, "local_status": "EXPORTED"})
        self.config.report_revisions[key] = exported
        return self._wire_payload(exported)

    @tool
    def retire_survey_report(self, survey_report_id: str, revision: int) -> dict:
        """Mark an exported report revision retired locally, clearing the way for a corrected reissue.

        Retirement is local only and changes no wire field, so nothing is added to
        the fixed survey-report payload and nothing is sent to NorthReefMarine.
        Retiring the highest exported revision leaves the business ID with no
        current report until the corrected revision is exported; retiring never
        makes a lower revision current again.

        Args:
            survey_report_id: Report business ID of the exported revision to retire.
            revision: Exported revision number to retire locally.

        Returns:
            {"survey_report_id", "revision", "retired": true, "retired_at", "current": false} or an error envelope.
        """
        if not isinstance(survey_report_id, str) or not survey_report_id.strip():
            return _error(
                "invalid_survey_report_id",
                f"survey_report_id must be a non-empty string such as SR-2026-0012; got {survey_report_id!r}.",
                "survey_report_id",
            )
        survey_report_id = survey_report_id.strip()
        if not isinstance(revision, int) or isinstance(revision, bool):
            return _error("invalid_revision", f"revision must be an integer >= 1; got {revision!r}.", "revision")
        key = self._report_key(survey_report_id, revision)
        stored = self.config.report_revisions.get(key)
        if stored is None:
            return _error(
                "report_revision_not_found",
                f"{survey_report_id} revision {revision} is not stored; list_survey_reports shows exported revisions.",
                "revision",
            )
        if stored.local_status != "EXPORTED":
            return _error(
                "not_exported",
                f"{survey_report_id} revision {revision} is a local DRAFT and cannot be retired; discard it with "
                "discard_survey_report_draft instead.",
                "revision",
            )
        if stored.retired_at is not None:
            return _error(
                "already_retired",
                f"{survey_report_id} revision {revision} was already retired at {stored.retired_at}.",
                "revision",
            )
        retired_at = _iso_z(self._now())
        retired = stored.model_copy(update={"retired_at": retired_at})
        self.config.report_revisions[key] = retired
        return {
            "survey_report_id": survey_report_id,
            "revision": revision,
            "retired": True,
            "retired_at": retired_at,
            "current": self._is_current(retired),
        }

    # -- readback -----------------------------------------------------------

    @tool
    def list_survey_reports(
        self,
        survey_report_id: Optional[str] = None,
        survey_order_id: Optional[str] = None,
        vessel_id: Optional[str] = None,
        revision: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported survey-report revisions with local current, retired and due flags.

        Pure read: nothing is written. Rows are ordered by survey_report_id then
        revision ascending and drafts are excluded. current marks the highest
        exported revision of a business ID only while it is not retired; overdue
        compares the finalized_at America/New_York date with the fulfilled order
        revision's due_date, and order_revision_superseded flags a report whose
        cited order revision has since been superseded locally.

        Args:
            survey_report_id: Optional exact report business ID filter.
            survey_order_id: Optional exact survey-order business ID filter.
            vessel_id: Optional exact vessel ID filter.
            revision: Optional exact report revision filter.
            current_only: When true, keep only the current revision per survey_report_id.

        Returns:
            {"reports": [...]} rows with every wire field plus current, retired, overdue and order_revision_superseded.
        """
        for name, value in (
            ("survey_report_id", survey_report_id),
            ("survey_order_id", survey_order_id),
            ("vessel_id", vessel_id),
        ):
            if value is not None and not isinstance(value, str):
                return _error("invalid_" + name, f"{name} filter must be a string.", name)
        if revision is not None and (not isinstance(revision, int) or isinstance(revision, bool)):
            return _error("invalid_revision", "revision filter must be an integer.", "revision")
        if not isinstance(current_only, bool):
            return _error("invalid_current_only", "current_only must be a boolean.", "current_only")

        rows = [rep for rep in self.config.report_revisions.values() if rep.local_status == "EXPORTED"]
        if survey_report_id is not None:
            rows = [rep for rep in rows if rep.survey_report_id == survey_report_id]
        if survey_order_id is not None:
            rows = [rep for rep in rows if rep.survey_order_id == survey_order_id]
        if vessel_id is not None:
            rows = [rep for rep in rows if rep.vessel_id == vessel_id]
        if revision is not None:
            rows = [rep for rep in rows if rep.revision == revision]
        rows.sort(key=lambda rep: (rep.survey_report_id, rep.revision))

        reports: List[dict] = []
        for rep in rows:
            is_current = self._is_current(rep)
            if current_only and not is_current:
                continue
            payload = self._wire_payload(rep)
            payload["current"] = is_current
            payload["retired"] = rep.retired_at is not None
            payload["overdue"] = self._is_overdue(rep)
            payload["order_revision_superseded"] = self._order_revision_superseded(rep)
            reports.append(payload)
        return {"reports": reports}

    @tool
    def list_survey_report_drafts(
        self,
        survey_report_id: Optional[str] = None,
        survey_order_id: Optional[str] = None,
        revision: Optional[int] = None,
    ) -> dict:
        """List unsent draft revisions with every retained report field.

        Pure read: nothing is written. Rows are ordered by survey_report_id then
        revision ascending and no current or overdue flags are computed for
        drafts because nothing has been sent to NorthReefMarine.

        Args:
            survey_report_id: Optional exact report business ID filter.
            survey_order_id: Optional exact survey-order business ID filter.
            revision: Optional exact draft revision filter.

        Returns:
            {"drafts": [...]} rows with every report field, finalized_at null and local_status DRAFT.
        """
        for name, value in (("survey_report_id", survey_report_id), ("survey_order_id", survey_order_id)):
            if value is not None and not isinstance(value, str):
                return _error("invalid_" + name, f"{name} filter must be a string.", name)
        if revision is not None and (not isinstance(revision, int) or isinstance(revision, bool)):
            return _error("invalid_revision", "revision filter must be an integer.", "revision")

        rows = [rep for rep in self.config.report_revisions.values() if rep.local_status == "DRAFT"]
        if survey_report_id is not None:
            rows = [rep for rep in rows if rep.survey_report_id == survey_report_id]
        if survey_order_id is not None:
            rows = [rep for rep in rows if rep.survey_order_id == survey_order_id]
        if revision is not None:
            rows = [rep for rep in rows if rep.revision == revision]
        rows.sort(key=lambda rep: (rep.survey_report_id, rep.revision))
        return {"drafts": [self._draft_payload(rep) for rep in rows]}

    @tool
    def list_reference_data(self) -> dict:
        """Read vessels, policy mirrors, surveyor credentials, finding-code suggestions and closed enums.

        Pure read: nothing is created or updated. Unknown vessel, owner or policy
        references on imported orders are accepted without adding rows, and the
        finding-code catalog is a suggestion list rather than a gate.

        Returns:
            {"vessels", "policies", "surveyor_credentials", "finding_codes", "enums"} for use before drafting.
        """
        vessels = [self.config.vessels[key] for key in sorted(self.config.vessels)]
        policies = [self.config.policies[key] for key in sorted(self.config.policies)]
        credentials = [self.config.surveyor_credentials[key] for key in sorted(self.config.surveyor_credentials)]
        finding_codes = [self.config.finding_codes[key] for key in sorted(self.config.finding_codes)]
        return {
            "vessels": [
                {
                    "vessel_id": vessel.vessel_id,
                    "vessel_name": vessel.vessel_name,
                    "vessel_type": vessel.vessel_type,
                    "vessel_length_ft": vessel.vessel_length_ft,
                    "owner_id": vessel.owner_id,
                    "home_slip_code": vessel.home_slip_code,
                }
                for vessel in vessels
            ],
            "policies": [
                {
                    "policy_id": policy.policy_id,
                    "vessel_id": policy.vessel_id,
                    "owner_id": policy.owner_id,
                    "insurer": policy.insurer,
                    "term_start": policy.term_start,
                    "term_end": policy.term_end,
                }
                for policy in policies
            ],
            "surveyor_credentials": [
                {
                    "surveyor_license": credential.surveyor_license,
                    "surveyor_name": credential.surveyor_name,
                    "accreditation": credential.accreditation,
                }
                for credential in credentials
            ],
            "finding_codes": [
                {"finding_code": row.finding_code, "description": row.description} for row in finding_codes
            ],
            "enums": {
                "survey_type": list(SURVEY_TYPES),
                "overall_condition": list(OVERALL_CONDITIONS),
                "severity": list(SEVERITIES),
                "recommendation": list(RECOMMENDATIONS),
            },
        }


TOOL_CLASS = KeelLineSurvey
