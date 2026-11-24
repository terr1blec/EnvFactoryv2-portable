"""BadgerClaims — valuation-claims adjuster console for the 2026 NorthStarRelocation program.

Receives versioned household-goods valuation claims from RelocationDesk, records
item-level repair / replacement / total-loss / no-damage evidence, previews the
coverage-based disposition and exports exactly one terminal settlement naming the
exact claim version.  BadgerClaims takes no custody, dispatch or salvage role.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


LOCAL_TZ = ZoneInfo("America/Chicago")
OPENING_TIME = "2026-06-15T13:00:00+00:00"

FULL_VALUE_BASIS = (
    "Repair to prior condition or replace with like kind and quality; no depreciation."
)
BASIC_BASIS = (
    "BASIC replacement or total loss uses floor(replacement_cost_usd * depreciation_factor). "
    "The local depreciation_factor is the remaining-value fraction, not the depreciation rate: "
    "0 means zero retained value, 1 means full retained value, and 0.3 means 30% retained value. "
    "Repair uses repair cost. The 60 cents per pound per article cap is documented but not "
    "enforced because the claim wire carries no weight."
)

LINE_METHOD: Dict[str, Optional[str]] = {
    "REPAIR_ESTIMATE": "REPAIR",
    "REPLACEMENT_QUOTE": "REPLACE",
    "TOTAL_LOSS": "CASH",
    "NO_DAMAGE": None,
}


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.tzinfo.utcoffset(parsed) is None:
        return None
    return parsed


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _add_days(instant_text: str, days: int) -> str:
    """Add calendar days in America/Chicago, preserving local time-of-day."""
    parsed = _parse_instant(instant_text)
    if parsed is None:
        return instant_text
    local = parsed.astimezone(LOCAL_TZ)
    naive = local.replace(tzinfo=None) + timedelta(days=days)
    return _iso(naive.replace(tzinfo=LOCAL_TZ))


def _derive_cav(
    assessment_type: Optional[str],
    repair_cost_usd: Optional[int],
    replacement_cost_usd: Optional[int],
    depreciation_factor: Optional[float],
    valuation_coverage: Optional[str],
) -> int:
    """current_actual_value_usd for one assessment: repair cost, replacement cost,
    or floor(replacement cost * remaining-value fraction) under BASIC; 0 for no damage."""
    if assessment_type == "NO_DAMAGE":
        return 0
    if assessment_type == "REPAIR_ESTIMATE":
        return int(repair_cost_usd or 0)
    base = int(replacement_cost_usd or 0)
    if valuation_coverage == "BASIC":
        if depreciation_factor is None:
            return 0
        return int(Decimal(str(depreciation_factor)) * Decimal(base))
    return base


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------
class ClaimLineItem(BaseModel):
    item_id: str = Field(description="Claimed item ID exactly as received.")
    damage_type: str = Field(description="Damage type exactly as received.")
    claimed_amount_usd: int = Field(ge=0, description="Integer USD claimed for the item.")


class ReceivedClaimVersion(BaseModel):
    claim_id: str = Field(description="Business claim ID exactly as received.")
    version: int = Field(ge=1, description="Positive integer version; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on a first version, else the exact prior integer version."
    )
    move_id: str
    move_version: int = Field(ge=1)
    client_id: str
    employee_id: str
    delivery_confirmation_id: str
    delivery_confirmation_version: int = Field(ge=1)
    valuation_coverage: Literal["BASIC", "FULL_VALUE"]
    claimed_amount_usd: int = Field(ge=0)
    status: Literal["OPEN", "UNDER_REVIEW", "WITHDRAWN"]
    line_items: List[ClaimLineItem] = Field(default_factory=list)
    received_at: str = Field(description="Timezone-aware instant of local receipt.")
    claim_file_no: int = Field(ge=1)


class ClaimFile(BaseModel):
    claim_file_no: int = Field(ge=1)
    claim_id: str
    opened_at: str = Field(description="Instant of first receipt; base of the regulatory clocks.")
    current_version: int = Field(ge=1)
    acknowledgment_ids: List[str] = Field(default_factory=list)
    status_advice_ids: List[str] = Field(default_factory=list)
    assessment_ids: List[str] = Field(default_factory=list)
    settlement_ids: List[str] = Field(default_factory=list)


class ItemAssessment(BaseModel):
    assessment_id: str
    claim_id: str
    claim_version: int = Field(ge=1)
    item_id: str
    item_description: str
    assessment_type: Literal[
        "REPAIR_ESTIMATE", "REPLACEMENT_QUOTE", "TOTAL_LOSS", "NO_DAMAGE"
    ]
    repair_cost_usd: Optional[int] = Field(default=None, ge=0)
    replacement_cost_usd: Optional[int] = Field(default=None, ge=0)
    depreciation_factor: Optional[float] = Field(
        default=None, ge=0, le=1,
        description="Remaining-value fraction, not depreciation rate: 0 means zero retained value, "
        "1 means full retained value, and 0.3 means 30% retained value. Required for BASIC "
        "replacement or total loss; null for FULL_VALUE, repair or no damage.",
    )
    current_actual_value_usd: int = Field(ge=0)
    evidence_reference: str
    assessed_at: str
    status: Literal["ACTIVE", "VOID"]
    supersedes_assessment_id: Optional[str] = None
    superseded_by_assessment_id: Optional[str] = None
    voided_at: Optional[str] = None


class ClaimSettlement(BaseModel):
    settlement_id: str
    claim_id: str
    claim_version: int = Field(ge=1)
    status: Literal["APPROVED", "PARTIAL", "DENIED"]
    approved_amount_usd: int = Field(ge=0)
    deductible_usd: int = Field(ge=0)
    settlement_method: Optional[Literal["CASH", "REPAIR", "REPLACE"]] = None
    settled_at: str


class ClaimAcknowledgment(BaseModel):
    acknowledgment_id: str
    claim_id: str
    claim_version: int = Field(ge=1)
    acknowledged_at: str
    due_at: str
    required_evidence: str
    late: bool


class ClaimStatusAdvice(BaseModel):
    advice_id: str
    claim_id: str
    claim_version: int = Field(ge=1)
    advice_no: int = Field(ge=1)
    period_due_at: str
    advised_at: str
    reason: str
    late: bool


class MoveReference(BaseModel):
    move_id: str
    move_version: int = Field(ge=1)
    client_id: str
    client_name: str
    employee_id: str
    employee_name: str
    valuation_coverage: Literal["BASIC", "FULL_VALUE"]
    program_year: int


class ProgramCoverageReference(BaseModel):
    client_id: str
    valuation_coverage: Literal["BASIC", "FULL_VALUE"]
    valuation_basis: str
    deductible_usd: int = Field(ge=0)
    per_pound_caps_enforced: bool


class ProgramPolicy(BaseModel):
    arbitration_threshold_usd: int = 10000
    acknowledgment_days: int = 30
    disposition_days: int = 120
    status_advice_interval_days: int = 60


def _default_move_references() -> Dict[str, MoveReference]:
    return {
        "MOVE-2026-0142": MoveReference(
            move_id="MOVE-2026-0142",
            move_version=1,
            client_id="MER-0142",
            client_name="Meridian Medical",
            employee_id="EMP-0142",
            employee_name="Employee 0142",
            valuation_coverage="FULL_VALUE",
            program_year=2026,
        )
    }


def _default_coverage_references() -> Dict[str, ProgramCoverageReference]:
    return {
        "MER-0142:FULL_VALUE": ProgramCoverageReference(
            client_id="MER-0142",
            valuation_coverage="FULL_VALUE",
            valuation_basis=FULL_VALUE_BASIS,
            deductible_usd=0,
            per_pound_caps_enforced=False,
        ),
        "MER-0142:BASIC": ProgramCoverageReference(
            client_id="MER-0142",
            valuation_coverage="BASIC",
            valuation_basis=BASIC_BASIS,
            deductible_usd=250,
            per_pound_caps_enforced=False,
        ),
    }


class BadgerClaimsConfig(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned instant.")
    move_references: Dict[str, MoveReference] = Field(default_factory=_default_move_references)
    coverage_references: Dict[str, ProgramCoverageReference] = Field(
        default_factory=_default_coverage_references
    )
    program_policy: ProgramPolicy = Field(default_factory=ProgramPolicy)
    claim_files: Dict[str, ClaimFile] = Field(default_factory=dict)
    claim_versions: Dict[str, ReceivedClaimVersion] = Field(default_factory=dict)
    assessments: Dict[str, ItemAssessment] = Field(default_factory=dict)
    settlements: Dict[str, ClaimSettlement] = Field(default_factory=dict)
    acknowledgments: Dict[str, ClaimAcknowledgment] = Field(default_factory=dict)
    status_advices: Dict[str, ClaimStatusAdvice] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/move_references",
        "/coverage_references",
        "/program_policy",
        "/claim_files",
        "/claim_versions",
        "/assessments",
        "/settlements",
        "/acknowledgments",
        "/status_advices",
    ],
    "advance": ["/claim_files", "/claim_versions"],
    "protected": [
        "/move_references/*/move_id",
        "/move_references/*/client_id",
        "/move_references/*/employee_id",
        "/claim_versions/*/claim_id",
        "/claim_versions/*/version",
        "/claim_versions/*/received_at",
        "/settlements/*/settlement_id",
        "/settlements/*/claim_id",
        "/settlements/*/claim_version",
        "/settlements/*/settled_at",
        "/assessments/*/assessment_id",
        "/assessments/*/assessed_at",
    ],
    "collections": {
        "/claim_files": {"key": "claim_id"},
        "/assessments": {"key": "assessment_id"},
        "/settlements": {"key": "settlement_id"},
        "/acknowledgments": {"key": "acknowledgment_id"},
        "/status_advices": {"key": "advice_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring.  No input is mutated."""
    cfg = after or {}
    files = cfg.get("claim_files") or {}
    versions = cfg.get("claim_versions") or {}
    assessments = cfg.get("assessments") or {}
    settlements = cfg.get("settlements") or {}
    acks = cfg.get("acknowledgments") or {}
    advices = cfg.get("status_advices") or {}
    refs = cfg.get("move_references") or {}

    by_claim: Dict[str, List[dict]] = {}
    for key, row in versions.items():
        cid = row.get("claim_id")
        ver = row.get("version")
        if key != "%s:%s" % (cid, ver):
            raise ValueError(
                "claim_versions row %r must be keyed claim_id:version (%s:%s)." % (key, cid, ver)
            )
        move = refs.get(row.get("move_id"))
        if move is None:
            raise ValueError(
                "Claim version %s cites move_id %r, which has no move reference row; known moves: %s."
                % (key, row.get("move_id"), sorted(refs))
            )
        if (
            row.get("client_id") != move.get("client_id")
            or row.get("employee_id") != move.get("employee_id")
        ):
            raise ValueError(
                "Claim version %s cites client %r / employee %r; move %s requires %r / %r."
                % (
                    key,
                    row.get("client_id"),
                    row.get("employee_id"),
                    move.get("move_id"),
                    move.get("client_id"),
                    move.get("employee_id"),
                )
            )
        by_claim.setdefault(cid, []).append(row)

    for cid, rows in by_claim.items():
        cf = files.get(cid)
        if cf is None:
            raise ValueError(
                "Claim %s has received versions but no claim file; add claim_files[%r] with "
                "current_version %s." % (cid, cid, max(r["version"] for r in rows))
            )
        highest = max(r["version"] for r in rows)
        if cf.get("current_version") != highest:
            raise ValueError(
                "Claim file %s current_version is %r but the highest received version is %s; "
                "set current_version to %s." % (cid, cf.get("current_version"), highest, highest)
            )
        ordered = sorted(rows, key=lambda r: r["version"])
        first = ordered[0]
        if cf.get("opened_at") != first.get("received_at"):
            raise ValueError(
                "Claim file %s opened_at %r must equal the first received version received_at %r."
                % (cid, cf.get("opened_at"), first.get("received_at"))
            )
        for row in ordered:
            prior = [r["version"] for r in ordered if r["version"] < row["version"]]
            expected = max(prior) if prior else None
            if row.get("supersedes_version") != expected:
                raise ValueError(
                    "Claim version %s:%s supersedes_version %r must be %r for the chain to verify."
                    % (cid, row["version"], row.get("supersedes_version"), expected)
                )

    for cid in files:
        if cid not in by_claim:
            raise ValueError(
                "Claim file %s has no received claim version; import a version before authoring "
                "the file." % cid
            )

    active_seen: Dict[tuple, str] = {}
    for aid in sorted(assessments):
        row = assessments[aid]
        key = "%s:%s" % (row.get("claim_id"), row.get("claim_version"))
        version = versions.get(key)
        if version is None:
            raise ValueError(
                "Assessment %s is scoped to claim version %s, which does not exist." % (aid, key)
            )
        claimed_items = [li.get("item_id") for li in version.get("line_items") or []]
        if row.get("item_id") not in claimed_items:
            raise ValueError(
                "Assessment %s targets item %r, which is not claimed on %s; claimed items: %s."
                % (aid, row.get("item_id"), key, claimed_items)
            )
        expected_cav = _derive_cav(
            row.get("assessment_type"),
            row.get("repair_cost_usd"),
            row.get("replacement_cost_usd"),
            row.get("depreciation_factor"),
            version.get("valuation_coverage"),
        )
        if row.get("current_actual_value_usd") != expected_cav:
            raise ValueError(
                "Assessment %s current_actual_value_usd is %r; derived value for %s under %s is %s."
                % (
                    aid,
                    row.get("current_actual_value_usd"),
                    row.get("assessment_type"),
                    version.get("valuation_coverage"),
                    expected_cav,
                )
            )
        if row.get("status") == "ACTIVE":
            slot = (row.get("claim_id"), row.get("claim_version"), row.get("item_id"))
            if slot in active_seen:
                raise ValueError(
                    "Claim version %s item %r has two ACTIVE assessments (%s and %s); void one."
                    % (key, row.get("item_id"), active_seen[slot], aid)
                )
            active_seen[slot] = aid
        if row.get("status") == "VOID" and not row.get("voided_at"):
            raise ValueError(
                "Assessment %s is VOID but voided_at is null; set the instant it was retired." % aid
            )
        pred = row.get("supersedes_assessment_id")
        if pred is not None:
            prior = assessments.get(pred)
            if prior is None:
                raise ValueError(
                    "Assessment %s supersedes missing assessment %r; void or add it first."
                    % (aid, pred)
                )
            if prior.get("superseded_by_assessment_id") != aid:
                raise ValueError(
                    "Assessment %s superseded_by_assessment_id is %r; set it to %r."
                    % (pred, prior.get("superseded_by_assessment_id"), aid)
                )
            if prior.get("status") != "VOID":
                raise ValueError(
                    "Assessment %s superseded %r, which must be VOID (currently %r)."
                    % (aid, pred, prior.get("status"))
                )

    settled: Dict[str, str] = {}
    for sid in sorted(settlements):
        row = settlements[sid]
        key = "%s:%s" % (row.get("claim_id"), row.get("claim_version"))
        version = versions.get(key)
        if version is None:
            raise ValueError(
                "Settlement %s names claim version %s, which does not exist." % (sid, key)
            )
        if key in settled:
            raise ValueError(
                "Claim version %s already has terminal settlement %s; one settlement per claim "
                "version." % (key, settled[key])
            )
        settled[key] = sid
        if version.get("status") == "WITHDRAWN":
            raise ValueError("Claim version %s is WITHDRAWN and can never be settled." % key)
        approved = row.get("approved_amount_usd")
        method = row.get("settlement_method")
        if row.get("status") == "DENIED":
            if approved != 0 or method is not None:
                raise ValueError(
                    "Settlement %s is DENIED; approved_amount_usd must be 0 and settlement_method "
                    "null (got %r, %r)." % (sid, approved, method)
                )
        else:
            if not isinstance(approved, int) or approved <= 0 or method is None:
                raise ValueError(
                    "Settlement %s is %s; approved_amount_usd must be positive and "
                    "settlement_method one of CASH/REPAIR/REPLACE (got %r, %r)."
                    % (sid, row.get("status"), approved, method)
                )
        if isinstance(approved, int) and approved > int(version.get("claimed_amount_usd") or 0):
            raise ValueError(
                "Settlement %s approves %s USD but claim version %s claims only %s USD."
                % (sid, approved, key, version.get("claimed_amount_usd"))
            )
        if version.get("valuation_coverage") == "FULL_VALUE" and row.get("deductible_usd") != 0:
            raise ValueError(
                "Settlement %s covers FULL_VALUE claim version %s; deductible_usd must be 0."
                % (sid, key)
            )

    for cid in sorted(files):
        cf = files[cid]
        for aid in cf.get("assessment_ids") or []:
            if aid not in assessments:
                raise ValueError("Claim file %s links missing assessment %r." % (cid, aid))
        for sid in cf.get("settlement_ids") or []:
            if sid not in settlements:
                raise ValueError("Claim file %s links missing settlement %r." % (cid, sid))
        for kid in cf.get("acknowledgment_ids") or []:
            if kid not in acks:
                raise ValueError("Claim file %s links missing acknowledgment %r." % (cid, kid))
        for vid in cf.get("status_advice_ids") or []:
            if vid not in advices:
                raise ValueError("Claim file %s links missing status advice %r." % (cid, vid))
        for sid in cf.get("settlement_ids") or []:
            if settlements[sid].get("claim_id") != cid:
                raise ValueError(
                    "Claim file %s links settlement %s, which belongs to claim %r."
                    % (cid, sid, settlements[sid].get("claim_id"))
                )

    if mode == "advance":
        for coll in (
            "claim_versions",
            "assessments",
            "settlements",
            "acknowledgments",
            "status_advices",
            "move_references",
            "coverage_references",
            "program_policy",
        ):
            prior = before.get(coll)
            now = after.get(coll)
            if isinstance(prior, dict):
                for key, value in prior.items():
                    if (now or {}).get(key) != value:
                        raise ValueError(
                            "%s[%r] is committed history and cannot be rewritten by Advance."
                            % (coll, key)
                        )
            elif prior is not None and now != prior:
                raise ValueError("%s is committed history and cannot be rewritten by Advance." % coll)


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class BadgerClaims:
    """Valuation-claims adjuster console for the 2026 Minneapolis-Saint Paul to Madison
    corporate moving program."""

    def __init__(self, config: dict):
        self.config = BadgerClaimsConfig(**config)

    # -- read-only helpers ---------------------------------------------------
    def _claim_versions(self, claim_id: str) -> List[ReceivedClaimVersion]:
        rows = [v for v in self.config.claim_versions.values() if v.claim_id == claim_id]
        rows.sort(key=lambda v: v.version)
        return rows

    def _current_version(self, cf: ClaimFile) -> Optional[ReceivedClaimVersion]:
        return self.config.claim_versions.get("%s:%s" % (cf.claim_id, cf.current_version))

    def _settlement_for(self, claim_id: str, version: int) -> Optional[ClaimSettlement]:
        for sid in sorted(self.config.settlements):
            row = self.config.settlements[sid]
            if row.claim_id == claim_id and row.claim_version == version:
                return row
        return None

    def _active_assessments(self, claim_id: str, claim_version: int) -> Dict[str, ItemAssessment]:
        active: Dict[str, ItemAssessment] = {}
        for aid in sorted(self.config.assessments):
            row = self.config.assessments[aid]
            if (
                row.claim_id == claim_id
                and row.claim_version == claim_version
                and row.status == "ACTIVE"
            ):
                active[row.item_id] = row
        return active

    def _coverage_reference(self, client_id: str, coverage: str):
        ref = self.config.coverage_references.get("%s:%s" % (client_id, coverage))
        if ref is not None:
            return ref.valuation_basis, ref.deductible_usd
        if coverage == "BASIC":
            return BASIC_BASIS, 250
        return FULL_VALUE_BASIS, 0

    def _blockers(self, version: ReceivedClaimVersion, cf: ClaimFile) -> List[dict]:
        out: List[dict] = []
        if cf.current_version != version.version:
            out.append(
                {
                    "code": "CLAIM_VERSION_NOT_CURRENT",
                    "message": "Claim %s version %s is current; version %s is historical and "
                    "cannot be settled." % (version.claim_id, cf.current_version, version.version),
                    "item_id": None,
                }
            )
        if version.status == "WITHDRAWN":
            out.append(
                {
                    "code": "CLAIM_WITHDRAWN",
                    "message": "Claim %s version %s is WITHDRAWN and is never settled."
                    % (version.claim_id, version.version),
                    "item_id": None,
                }
            )
        if self._settlement_for(version.claim_id, version.version) is not None:
            out.append(
                {
                    "code": "SETTLEMENT_EXISTS",
                    "message": "A terminal settlement already exists for claim %s version %s."
                    % (version.claim_id, version.version),
                    "item_id": None,
                }
            )
        if not version.line_items:
            out.append(
                {
                    "code": "NO_LINE_ITEMS",
                    "message": "Claim %s version %s carries no line items to adjudicate."
                    % (version.claim_id, version.version),
                    "item_id": None,
                }
            )
        active = self._active_assessments(version.claim_id, version.version)
        for item in version.line_items:
            if item.item_id not in active:
                out.append(
                    {
                        "code": "MISSING_ASSESSMENT",
                        "message": "Item %s on claim %s version %s has no ACTIVE assessment."
                        % (item.item_id, version.claim_id, version.version),
                        "item_id": item.item_id,
                    }
                )
        return out

    def _compute(self, version: ReceivedClaimVersion) -> dict:
        basis, program_deductible = self._coverage_reference(
            version.client_id, version.valuation_coverage
        )
        active = self._active_assessments(version.claim_id, version.version)
        lines: List[dict] = []
        gross = 0
        positive_methods: List[str] = []
        zero_line = False
        for item in version.line_items:
            assessment = active.get(item.item_id)
            if assessment is None:
                zero_line = True
                lines.append(
                    {
                        "item_id": item.item_id,
                        "claimed_amount_usd": item.claimed_amount_usd,
                        "assessment_id": None,
                        "assessment_type": None,
                        "current_actual_value_usd": None,
                        "allowed_amount_usd": 0,
                        "line_method": None,
                    }
                )
                continue
            allowed = min(item.claimed_amount_usd, assessment.current_actual_value_usd)
            method = LINE_METHOD.get(assessment.assessment_type)
            if allowed == 0:
                zero_line = True
            elif method is not None:
                positive_methods.append(method)
            gross += allowed
            lines.append(
                {
                    "item_id": item.item_id,
                    "claimed_amount_usd": item.claimed_amount_usd,
                    "assessment_id": assessment.assessment_id,
                    "assessment_type": assessment.assessment_type,
                    "current_actual_value_usd": assessment.current_actual_value_usd,
                    "allowed_amount_usd": allowed,
                    "line_method": method,
                }
            )
        capped = min(gross, version.claimed_amount_usd)
        if version.valuation_coverage == "FULL_VALUE":
            deductible = 0
        else:
            deductible = min(program_deductible, gross, version.claimed_amount_usd)
        approved = max(0, capped - deductible)
        if approved == 0:
            settlement_status = "DENIED"
        elif zero_line:
            settlement_status = "PARTIAL"
        else:
            settlement_status = "APPROVED"
        if settlement_status == "DENIED":
            settlement_method = None
        elif positive_methods and all(m == positive_methods[0] for m in positive_methods):
            settlement_method = positive_methods[0]
        else:
            settlement_method = "CASH"
        return {
            "coverage_basis": basis,
            "program_deductible_usd": program_deductible,
            "gross_allowed_usd": gross,
            "deductible_usd": deductible,
            "approved_amount_usd": approved,
            "settlement_status": settlement_status,
            "settlement_method": settlement_method,
            "line_assessments": lines,
            "zero_line": zero_line,
        }

    @staticmethod
    def _next_prefixed_id(taken: List[str], prefix: str, width: int = 6) -> str:
        used = []
        for existing in taken:
            if existing.startswith(prefix):
                suffix = existing[len(prefix):]
                if suffix.isdigit():
                    used.append(int(suffix))
        number = (max(used) + 1) if used else 1
        return "%s%0*d" % (prefix, width, number)

    def _next_claim_file_no(self) -> int:
        used = [cf.claim_file_no for cf in self.config.claim_files.values()]
        return (max(used) + 1) if used else 1

    def _next_settlement_id(self, claim_id: str) -> str:
        taken = sorted(self.config.settlements)
        base = claim_id[4:] if claim_id.startswith("CLM-") and len(claim_id) > 4 else None
        if base:
            candidate = "SET-%s" % base
            if candidate not in taken:
                return candidate
            index = 2
            while "SET-%s-%d" % (base, index) in taken:
                index += 1
            return "SET-%s-%d" % (base, index)
        return self._next_prefixed_id(taken, "SET-")

    def _eligibility(self, version: ReceivedClaimVersion, cf: ClaimFile) -> Optional[dict]:
        if cf.current_version != version.version:
            return _err(
                "claim_version_not_current",
                "Claim %s version %s is current; assessments attach only to the current version."
                % (version.claim_id, cf.current_version),
                "claim_version",
            )
        if version.status == "WITHDRAWN":
            return _err(
                "claim_withdrawn",
                "Claim %s version %s is WITHDRAWN; no evidence can be recorded."
                % (version.claim_id, version.version),
                "claim_id",
            )
        if self._settlement_for(version.claim_id, version.version) is not None:
            return _err(
                "settlement_exists",
                "Claim %s version %s already has a terminal settlement; its evidence is frozen."
                % (version.claim_id, version.version),
                "claim_version",
            )
        return None

    def _evidence_values(
        self,
        version: ReceivedClaimVersion,
        assessment_type: str,
        repair_cost_usd: Optional[int],
        replacement_cost_usd: Optional[int],
        depreciation_factor: Optional[float],
        evidence_reference: str,
    ):
        valid_types = ("REPAIR_ESTIMATE", "REPLACEMENT_QUOTE", "TOTAL_LOSS", "NO_DAMAGE")
        if not isinstance(assessment_type, str) or assessment_type not in valid_types:
            return None, _err(
                "invalid_assessment_type",
                "assessment_type must be REPAIR_ESTIMATE, REPLACEMENT_QUOTE, TOTAL_LOSS or NO_DAMAGE.",
                "assessment_type",
            )
        if not isinstance(evidence_reference, str):
            return None, _err(
                "invalid_evidence_reference", "evidence_reference must be a string.", "evidence_reference"
            )
        if repair_cost_usd is not None and (
            type(repair_cost_usd) is not int or repair_cost_usd < 0
        ):
            return None, _err(
                "invalid_repair_cost",
                "repair_cost_usd must be a non-negative integer USD amount or null.",
                "repair_cost_usd",
            )
        if replacement_cost_usd is not None and (
            type(replacement_cost_usd) is not int or replacement_cost_usd < 0
        ):
            return None, _err(
                "invalid_replacement_cost",
                "replacement_cost_usd must be a non-negative integer USD amount or null.",
                "replacement_cost_usd",
            )
        if depreciation_factor is not None:
            if type(depreciation_factor) not in (int, float) or not (
                0.0 <= float(depreciation_factor) <= 1.0
            ):
                return None, _err(
                    "invalid_depreciation_factor",
                    "depreciation_factor must be a decimal between 0 and 1 or null.",
                    "depreciation_factor",
                )

        coverage = version.valuation_coverage
        repair = None
        replacement = None
        depreciation = None

        if assessment_type == "REPAIR_ESTIMATE":
            if repair_cost_usd is None:
                return None, _err(
                    "missing_repair_cost",
                    "REPAIR_ESTIMATE requires repair_cost_usd.",
                    "repair_cost_usd",
                )
            if replacement_cost_usd is not None:
                return None, _err(
                    "unexpected_replacement_cost",
                    "replacement_cost_usd applies only to REPLACEMENT_QUOTE or TOTAL_LOSS.",
                    "replacement_cost_usd",
                )
            if depreciation_factor is not None:
                return None, _err(
                    "unexpected_depreciation_factor",
                    "depreciation_factor must be null for a repair estimate.",
                    "depreciation_factor",
                )
            if not evidence_reference:
                return None, _err(
                    "missing_evidence_reference",
                    "evidence_reference must name the repair bill or estimate; only NO_DAMAGE may be empty.",
                    "evidence_reference",
                )
            repair = repair_cost_usd
        elif assessment_type in ("REPLACEMENT_QUOTE", "TOTAL_LOSS"):
            if replacement_cost_usd is None:
                return None, _err(
                    "missing_replacement_cost",
                    "%s requires replacement_cost_usd." % assessment_type,
                    "replacement_cost_usd",
                )
            if repair_cost_usd is not None:
                return None, _err(
                    "unexpected_repair_cost",
                    "repair_cost_usd applies only to REPAIR_ESTIMATE.",
                    "repair_cost_usd",
                )
            if not evidence_reference:
                return None, _err(
                    "missing_evidence_reference",
                    "evidence_reference must name the replacement quote; only NO_DAMAGE may be empty.",
                    "evidence_reference",
                )
            replacement = replacement_cost_usd
            if coverage == "BASIC":
                if depreciation_factor is None:
                    return None, _err(
                        "missing_depreciation_factor",
                        "BASIC replacement or total-loss evidence requires the recorded depreciation_factor.",
                        "depreciation_factor",
                    )
                depreciation = float(depreciation_factor)
            else:
                if depreciation_factor is not None:
                    return None, _err(
                        "unexpected_depreciation_factor",
                        "depreciation_factor must be null under FULL_VALUE coverage.",
                        "depreciation_factor",
                    )
        else:
            if repair_cost_usd is not None or replacement_cost_usd is not None:
                return None, _err(
                    "unexpected_cost",
                    "NO_DAMAGE records no repair or replacement cost.",
                    "repair_cost_usd",
                )
            if depreciation_factor is not None:
                return None, _err(
                    "unexpected_depreciation_factor",
                    "depreciation_factor must be null for NO_DAMAGE.",
                    "depreciation_factor",
                )

        return (
            {
                "assessment_type": assessment_type,
                "repair_cost_usd": repair,
                "replacement_cost_usd": replacement,
                "depreciation_factor": depreciation,
                "current_actual_value_usd": _derive_cav(
                    assessment_type, repair, replacement, depreciation, coverage
                ),
            },
            None,
        )

    @staticmethod
    def _version_payload(version: ReceivedClaimVersion) -> dict:
        return {
            "claim_id": version.claim_id,
            "version": version.version,
            "supersedes_version": version.supersedes_version,
            "move_id": version.move_id,
            "move_version": version.move_version,
            "client_id": version.client_id,
            "employee_id": version.employee_id,
            "delivery_confirmation_id": version.delivery_confirmation_id,
            "delivery_confirmation_version": version.delivery_confirmation_version,
            "valuation_coverage": version.valuation_coverage,
            "claimed_amount_usd": version.claimed_amount_usd,
            "status": version.status,
            "line_items": [item.model_dump() for item in version.line_items],
            "received_at": version.received_at,
        }

    # -- tools ---------------------------------------------------------------
    @tool
    def import_valuation_claim(
        self,
        claim_id: str,
        version: int,
        supersedes_version: Optional[int],
        move_id: str,
        move_version: int,
        client_id: str,
        employee_id: str,
        delivery_confirmation_id: str,
        delivery_confirmation_version: int,
        valuation_coverage: Literal["BASIC", "FULL_VALUE"],
        claimed_amount_usd: int,
        status: Literal["OPEN", "UNDER_REVIEW", "WITHDRAWN"],
        line_items: List[Dict[str, Union[str, int]]],
    ) -> dict:
        """Receive one versioned valuation claim exported by RelocationDesk and make it current.

        Opens or continues the local claim file, preserves every wire value verbatim and records
        the receipt instant. An exact re-import, an existing claim_id plus version, a broken
        predecessor chain, an unknown or mismatched move citation, or an out-of-vocabulary value
        is refused without any write. The cited delivery confirmation is preserved but never
        verified here.

        Args:
            claim_id: Business claim ID exactly as received (for example CLM-2026-0142).
            version: Positive claim version; the highest received version becomes current.
            supersedes_version: Null on a first version, otherwise the exact current maximum
                version this correction replaces.
            move_id: Cited move ID; must match a shipped move reference (MOVE-2026-0142).
            move_version: Cited positive move version; must match that reference's version.
            client_id: Cited client ID; must match the move reference (MER-0142).
            employee_id: Cited pseudonymous employee ID; must match the move reference (EMP-0142).
            delivery_confirmation_id: Peer delivery-confirmation ID, preserved unverified.
            delivery_confirmation_version: Peer delivery-confirmation version, preserved unverified.
            valuation_coverage: BASIC or FULL_VALUE; the claim's own tier governs adjudication.
            claimed_amount_usd: Non-negative integer USD amount asserted by the claim.
            status: OPEN, UNDER_REVIEW or WITHDRAWN; WITHDRAWN is never settled.
            line_items: Array of objects with exactly item_id (string), damage_type (string) and
                claimed_amount_usd (non-negative integer); item_id must be unique per version.

        Returns:
            The received wire record plus received_at, claim_file_no and is_current, or an error
            object whose code explains the refusal and leaves state unchanged.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _err("invalid_claim_id", "claim_id must be a non-empty string.", "claim_id")
        if type(version) is not int or version < 1:
            return _err("invalid_version", "version must be a positive integer.", "version")
        if supersedes_version is not None and (
            type(supersedes_version) is not int or supersedes_version < 1
        ):
            return _err(
                "invalid_supersedes_version",
                "supersedes_version must be null or a positive integer.",
                "supersedes_version",
            )
        if not isinstance(move_id, str) or not move_id:
            return _err("invalid_move_id", "move_id must be a non-empty string.", "move_id")
        if type(move_version) is not int or move_version < 1:
            return _err("invalid_move_version", "move_version must be a positive integer.", "move_version")
        if not isinstance(client_id, str) or not client_id:
            return _err("invalid_client_id", "client_id must be a non-empty string.", "client_id")
        if not isinstance(employee_id, str) or not employee_id:
            return _err("invalid_employee_id", "employee_id must be a non-empty string.", "employee_id")
        if not isinstance(delivery_confirmation_id, str) or not delivery_confirmation_id:
            return _err(
                "invalid_delivery_confirmation_id",
                "delivery_confirmation_id must be a non-empty string.",
                "delivery_confirmation_id",
            )
        if (
            type(delivery_confirmation_version) is not int
            or delivery_confirmation_version < 1
        ):
            return _err(
                "invalid_delivery_confirmation_version",
                "delivery_confirmation_version must be a positive integer.",
                "delivery_confirmation_version",
            )
        if valuation_coverage not in ("BASIC", "FULL_VALUE"):
            return _err(
                "invalid_valuation_coverage",
                "valuation_coverage must be BASIC or FULL_VALUE.",
                "valuation_coverage",
            )
        if type(claimed_amount_usd) is not int or claimed_amount_usd < 0:
            return _err(
                "invalid_claimed_amount",
                "claimed_amount_usd must be a non-negative integer USD amount.",
                "claimed_amount_usd",
            )
        if status not in ("OPEN", "UNDER_REVIEW", "WITHDRAWN"):
            return _err(
                "invalid_claim_status",
                "status must be OPEN, UNDER_REVIEW or WITHDRAWN.",
                "status",
            )

        reference = self.config.move_references.get(move_id)
        if reference is None:
            return _err(
                "unknown_move",
                "No move reference row exists for move_id %r; known moves: %s."
                % (move_id, sorted(self.config.move_references)),
                "move_id",
            )
        if move_version != reference.move_version:
            return _err(
                "move_version_mismatch",
                "Move %s is held at version %s; a claim citing move_version %s cannot be verified here."
                % (move_id, reference.move_version, move_version),
                "move_version",
            )
        if client_id != reference.client_id:
            return _err(
                "client_mismatch",
                "Move %s belongs to client %s, not %r." % (move_id, reference.client_id, client_id),
                "client_id",
            )
        if employee_id != reference.employee_id:
            return _err(
                "employee_mismatch",
                "Move %s belongs to employee %s, not %r."
                % (move_id, reference.employee_id, employee_id),
                "employee_id",
            )

        items: List[ClaimLineItem] = []
        seen_items = []
        if not isinstance(line_items, list):
            return _err("invalid_line_items", "line_items must be an array of objects.", "line_items")
        for entry in line_items:
            if not isinstance(entry, dict):
                return _err(
                    "invalid_line_items",
                    "Each line item must be an object with item_id, damage_type and claimed_amount_usd.",
                    "line_items",
                )
            if set(entry.keys()) != {"item_id", "damage_type", "claimed_amount_usd"}:
                return _err(
                    "invalid_line_items",
                    "Each line item must carry exactly the wire keys item_id, damage_type and "
                    "claimed_amount_usd.",
                    "line_items",
                )
            item_id = entry["item_id"]
            damage_type = entry["damage_type"]
            amount = entry["claimed_amount_usd"]
            if not isinstance(item_id, str) or not item_id:
                return _err(
                    "invalid_line_item",
                    "line item item_id must be a non-empty string.",
                    "line_items",
                )
            if not isinstance(damage_type, str) or not damage_type:
                return _err(
                    "invalid_line_item",
                    "line item damage_type must be a non-empty string.",
                    "line_items",
                )
            if type(amount) is not int or amount < 0:
                return _err(
                    "invalid_line_item",
                    "line item claimed_amount_usd must be a non-negative integer USD amount.",
                    "line_items",
                )
            if item_id in seen_items:
                return _err(
                    "duplicate_line_item",
                    "item_id %r appears more than once on claim %s version %s."
                    % (item_id, claim_id, version),
                    "line_items",
                )
            seen_items.append(item_id)
            items.append(
                ClaimLineItem(
                    item_id=item_id, damage_type=damage_type, claimed_amount_usd=amount
                )
            )

        key = "%s:%s" % (claim_id, version)
        if key in self.config.claim_versions:
            return _err(
                "duplicate_claim_version",
                "Claim %s version %s already exists." % (claim_id, version),
                "version",
            )
        existing = [v.version for v in self._claim_versions(claim_id)]
        current_max = max(existing) if existing else None
        if current_max is None:
            if supersedes_version is not None:
                return _err(
                    "invalid_supersedes_version",
                    "Claim %s has no received version; a first version must set "
                    "supersedes_version to null." % claim_id,
                    "supersedes_version",
                )
        else:
            if version <= current_max:
                return _err(
                    "invalid_version",
                    "Claim %s current maximum version is %s; a new version must be greater."
                    % (claim_id, current_max),
                    "version",
                )
            if supersedes_version is None:
                return _err(
                    "invalid_supersedes_version",
                    "Claim %s version %s is current; this correction must cite supersedes_version %s."
                    % (claim_id, current_max, current_max),
                    "supersedes_version",
                )
            if supersedes_version != current_max:
                return _err(
                    "broken_predecessor_chain",
                    "Claim %s: supersedes_version %s is not the current maximum version %s, so the "
                    "chain cannot be verified." % (claim_id, supersedes_version, current_max),
                    "supersedes_version",
                )

        claim_file = self.config.claim_files.get(claim_id)
        file_no = (
            claim_file.claim_file_no
            if claim_file is not None
            else self._next_claim_file_no()
        )
        record = ReceivedClaimVersion(
            claim_id=claim_id,
            version=version,
            supersedes_version=supersedes_version,
            move_id=move_id,
            move_version=move_version,
            client_id=client_id,
            employee_id=employee_id,
            delivery_confirmation_id=delivery_confirmation_id,
            delivery_confirmation_version=delivery_confirmation_version,
            valuation_coverage=valuation_coverage,
            claimed_amount_usd=claimed_amount_usd,
            status=status,
            line_items=items,
            received_at=self.config.current_time,
            claim_file_no=file_no,
        )
        if claim_file is None:
            claim_file = ClaimFile(
                claim_file_no=file_no,
                claim_id=claim_id,
                opened_at=self.config.current_time,
                current_version=version,
            )
            self.config.claim_files[claim_id] = claim_file
        claim_file.current_version = version
        self.config.claim_versions[key] = record

        payload = self._version_payload(record)
        payload["claim_file_no"] = record.claim_file_no
        payload["is_current"] = True
        return payload

    @tool
    def list_claims(
        self,
        claim_id: Optional[str] = None,
        move_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "UNDER_REVIEW", "WITHDRAWN"]] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """List claim files with the current version's status, coverage and settlement flag.

        Pure read. Filters are exact and ANDed; rows are ordered by claim file number and
        paginated. Use claim_id from a row with get_claim to see versions, assessments and
        settlements.

        Args:
            claim_id: Optional exact claim ID filter.
            move_id: Optional exact move ID filter applied to the current version.
            status: Optional current-version status filter: OPEN, UNDER_REVIEW or WITHDRAWN.
            page: 1-based page number, default 1.
            page_size: Rows per page from 1 to 200, default 50.

        Returns:
            An object with items (claim_id, claim_file_no, current_version, status, move_id,
            client_id, employee_id, valuation_coverage, claimed_amount_usd, received_at, settled),
            page, page_size and total, or an error object when a page or filter is invalid.
        """
        if claim_id is not None and (not isinstance(claim_id, str) or not claim_id):
            return _err("invalid_filter", "claim_id filter must be a non-empty string.", "claim_id")
        if move_id is not None and (not isinstance(move_id, str) or not move_id):
            return _err("invalid_filter", "move_id filter must be a non-empty string.", "move_id")
        if status is not None and status not in ("OPEN", "UNDER_REVIEW", "WITHDRAWN"):
            return _err(
                "invalid_status",
                "status filter must be OPEN, UNDER_REVIEW or WITHDRAWN.",
                "status",
            )
        if type(page) is not int or type(page_size) is not int:
            return _err("invalid_page", "page and page_size must be integers.", "page")
        if page < 1 or page_size < 1 or page_size > 200:
            return _err(
                "invalid_page",
                "Page and page_size must be positive and page_size must not exceed 200.",
                "page",
            )

        rows = []
        for cid in sorted(self.config.claim_files):
            cf = self.config.claim_files[cid]
            current = self._current_version(cf)
            if current is None:
                continue
            if claim_id is not None and cid != claim_id:
                continue
            if move_id is not None and current.move_id != move_id:
                continue
            if status is not None and current.status != status:
                continue
            rows.append((cf, current))
        rows.sort(key=lambda pair: (pair[0].claim_file_no, pair[0].claim_id))

        total = len(rows)
        last_page = max(1, (total + page_size - 1) // page_size)
        if page > last_page:
            return _err(
                "invalid_page",
                "Page %s is out of range; %s page(s) exist for %s matching row(s)."
                % (page, last_page, total),
                "page",
            )
        start = (page - 1) * page_size
        window = rows[start:start + page_size]
        items = []
        for cf, current in window:
            items.append(
                {
                    "claim_id": current.claim_id,
                    "claim_file_no": cf.claim_file_no,
                    "current_version": cf.current_version,
                    "status": current.status,
                    "move_id": current.move_id,
                    "client_id": current.client_id,
                    "employee_id": current.employee_id,
                    "valuation_coverage": current.valuation_coverage,
                    "claimed_amount_usd": current.claimed_amount_usd,
                    "received_at": current.received_at,
                    "settled": self._settlement_for(current.claim_id, current.version) is not None,
                }
            )
        return {"items": items, "page": page, "page_size": page_size, "total": total}

    @tool
    def get_claim(self, claim_id: str, version: Optional[int] = None) -> dict:
        """Read one claim file with every received version, its clock dates and local records.

        Pure read. Each version row carries all wire values, received_at, is_current, the
        settlement_id that names it (if any) and the blocker codes that currently prevent
        settlement. Use version to repeat one exact version in selected_version.

        Args:
            claim_id: Claim business ID from list_claims or import_valuation_claim.
            version: Optional exact claim version to repeat in selected_version.

        Returns:
            An object with claim_file (numbers, current_version, acknowledgment_due_at,
            disposition_due_at, next_status_advice_due_at and the acknowledgment, status-advice,
            assessment and settlement records), versions, current_version and selected_version,
            or an error object when the claim or version does not exist.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _err("invalid_claim_id", "claim_id must be a non-empty string.", "claim_id")
        if version is not None and (type(version) is not int or version < 1):
            return _err("invalid_version", "version must be a positive integer.", "version")
        cf = self.config.claim_files.get(claim_id)
        if cf is None:
            return _err(
                "claim_not_found",
                "No claim file exists for claim_id %r." % claim_id,
                "claim_id",
            )

        policy = self.config.program_policy
        current = self._current_version(cf)
        closed = current is not None and (
            current.status == "WITHDRAWN"
            or self._settlement_for(current.claim_id, current.version) is not None
        )
        next_advice = None
        if not closed:
            next_advice = _add_days(
                cf.opened_at,
                policy.disposition_days
                + policy.status_advice_interval_days * len(cf.status_advice_ids),
            )

        versions_out = []
        selected = None
        for row in self._claim_versions(claim_id):
            settlement = self._settlement_for(row.claim_id, row.version)
            blockers = []
            for blocker in self._blockers(row, cf):
                if blocker["code"] not in blockers:
                    blockers.append(blocker["code"])
            payload = self._version_payload(row)
            payload["is_current"] = cf.current_version == row.version
            payload["settlement_id"] = settlement.settlement_id if settlement else None
            payload["settlement_blockers"] = blockers
            versions_out.append(payload)
            if version is not None and row.version == version:
                selected = dict(payload)
        if version is not None and selected is None:
            return _err(
                "claim_version_not_found",
                "Claim %s has no received version %s." % (claim_id, version),
                "version",
            )

        claim_file = {
            "claim_file_no": cf.claim_file_no,
            "claim_id": cf.claim_id,
            "opened_at": cf.opened_at,
            "current_version": cf.current_version,
            "acknowledgment_due_at": _add_days(cf.opened_at, policy.acknowledgment_days),
            "disposition_due_at": _add_days(cf.opened_at, policy.disposition_days),
            "next_status_advice_due_at": next_advice,
            "acknowledgment_recorded": bool(cf.acknowledgment_ids),
            "acknowledgment_ids": list(cf.acknowledgment_ids),
            "status_advice_ids": list(cf.status_advice_ids),
            "assessment_ids": list(cf.assessment_ids),
            "settlement_ids": list(cf.settlement_ids),
            "acknowledgments": [
                self.config.acknowledgments[aid].model_dump()
                for aid in cf.acknowledgment_ids
                if aid in self.config.acknowledgments
            ],
            "status_advices": [
                self.config.status_advices[aid].model_dump()
                for aid in cf.status_advice_ids
                if aid in self.config.status_advices
            ],
            "assessments": [
                self.config.assessments[aid].model_dump()
                for aid in cf.assessment_ids
                if aid in self.config.assessments
            ],
            "settlements": [
                self.config.settlements[sid].model_dump()
                for sid in cf.settlement_ids
                if sid in self.config.settlements
            ],
        }
        return {
            "claim_file": claim_file,
            "versions": versions_out,
            "current_version": cf.current_version,
            "selected_version": selected,
        }

    @tool
    def record_item_assessment(
        self,
        claim_id: str,
        claim_version: int,
        item_id: str,
        item_description: str,
        assessment_type: Literal[
            "REPAIR_ESTIMATE", "REPLACEMENT_QUOTE", "TOTAL_LOSS", "NO_DAMAGE"
        ],
        evidence_reference: str,
        assessed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        repair_cost_usd: Optional[int] = None,
        replacement_cost_usd: Optional[int] = None,
        depreciation_factor: Optional[float] = None,
    ) -> dict:
        """Record the adjuster's repair, replacement, total-loss or no-damage evidence for one item.

        The claim version must be current, not WITHDRAWN and unsettled, and the item must be one
        of that version's claimed line items with no ACTIVE assessment yet. Costs are integer USD.

        Args:
            claim_id: Claim business ID from list_claims or get_claim.
            claim_version: Exact current claim version the evidence supports.
            item_id: Claimed item ID taken from that version's line_items.
            item_description: Human-readable item description; non-empty.
            assessment_type: REPAIR_ESTIMATE, REPLACEMENT_QUOTE, TOTAL_LOSS or NO_DAMAGE.
            evidence_reference: Repair bill or replacement quote reference; may be empty only for
                NO_DAMAGE.
            assessed_at: Timezone-aware ISO 8601 instant of the evidence event; at or after the
                claim version receipt and at or before current_time.
            repair_cost_usd: Integer USD repair estimate; required for REPAIR_ESTIMATE, otherwise null.
            replacement_cost_usd: Integer USD replacement quote; required for REPLACEMENT_QUOTE or
                TOTAL_LOSS, otherwise null.
            depreciation_factor: Remaining-value fraction 0-1, not depreciation rate. 0 means zero
                retained value, 1 means full retained value, and 0.3 means 30% retained value.
                BASIC replacement or total loss uses floor(replacement_cost_usd * depreciation_factor).
                Required for BASIC replacement or total loss; null under FULL_VALUE, repair or no damage.

        Returns:
            The ACTIVE assessment including its derived current_actual_value_usd and linkage fields,
            or an error object naming the refused field with state unchanged.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _err("invalid_claim_id", "claim_id must be a non-empty string.", "claim_id")
        if type(claim_version) is not int or claim_version < 1:
            return _err(
                "invalid_claim_version", "claim_version must be a positive integer.", "claim_version"
            )
        if not isinstance(item_id, str) or not item_id:
            return _err("invalid_item_id", "item_id must be a non-empty string.", "item_id")
        if not isinstance(item_description, str) or not item_description.strip():
            return _err(
                "invalid_item_description",
                "item_description must be a non-empty string.",
                "item_description",
            )
        cf = self.config.claim_files.get(claim_id)
        if cf is None:
            return _err("claim_not_found", "No claim file exists for claim_id %r." % claim_id, "claim_id")
        key = "%s:%s" % (claim_id, claim_version)
        row = self.config.claim_versions.get(key)
        if row is None:
            return _err(
                "claim_version_not_found",
                "Claim %s has no received version %s." % (claim_id, claim_version),
                "claim_version",
            )
        blocked = self._eligibility(row, cf)
        if blocked is not None:
            return blocked
        if item_id not in [item.item_id for item in row.line_items]:
            return _err(
                "item_not_claimed",
                "Item %r is not a claimed line item on claim %s version %s; claimed items: %s."
                % (item_id, claim_id, claim_version, [i.item_id for i in row.line_items]),
                "item_id",
            )
        if item_id in self._active_assessments(claim_id, claim_version):
            return _err(
                "assessment_already_active",
                "An ACTIVE assessment already exists for claim %s version %s item %s; amend or void it."
                % (claim_id, claim_version, item_id),
                "item_id",
            )
        values, invalid = self._evidence_values(
            row,
            assessment_type,
            repair_cost_usd,
            replacement_cost_usd,
            depreciation_factor,
            evidence_reference,
        )
        if invalid is not None:
            return invalid
        moment = _parse_instant(assessed_at)
        if moment is None:
            return _err(
                "invalid_assessed_at",
                "assessed_at must be a timezone-aware ISO 8601 instant.",
                "assessed_at",
            )
        received = _parse_instant(row.received_at)
        now = _parse_instant(self.config.current_time)
        if received is not None and moment < received:
            return _err(
                "assessed_at_precedes_receipt",
                "assessed_at must not precede the claim version receipt at %s." % row.received_at,
                "assessed_at",
            )
        if now is not None and moment > now:
            return _err(
                "assessed_at_in_future",
                "assessed_at must not be later than current_time %s." % self.config.current_time,
                "assessed_at",
            )

        assessment_id = self._next_prefixed_id(sorted(self.config.assessments), "ASM-")
        record = ItemAssessment(
            assessment_id=assessment_id,
            claim_id=claim_id,
            claim_version=claim_version,
            item_id=item_id,
            item_description=item_description,
            assessment_type=values["assessment_type"],
            repair_cost_usd=values["repair_cost_usd"],
            replacement_cost_usd=values["replacement_cost_usd"],
            depreciation_factor=values["depreciation_factor"],
            current_actual_value_usd=values["current_actual_value_usd"],
            evidence_reference=evidence_reference,
            assessed_at=assessed_at,
            status="ACTIVE",
        )
        self.config.assessments[assessment_id] = record
        cf.assessment_ids.append(assessment_id)
        return record.model_dump()

    @tool
    def amend_item_assessment(
        self,
        assessment_id: str,
        item_description: str,
        assessment_type: Literal[
            "REPAIR_ESTIMATE", "REPLACEMENT_QUOTE", "TOTAL_LOSS", "NO_DAMAGE"
        ],
        evidence_reference: str,
        assessed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        repair_cost_usd: Optional[int] = None,
        replacement_cost_usd: Optional[int] = None,
        depreciation_factor: Optional[float] = None,
    ) -> dict:
        """Replace an ACTIVE assessment with corrected evidence, retaining and voiding the original.

        The new record keeps the same claim, version and item, cites the predecessor through
        supersedes_assessment_id and becomes the only ACTIVE evidence for that item. The claim
        version must still be current, not WITHDRAWN and unsettled.

        Args:
            assessment_id: ACTIVE assessment ID from record_item_assessment or get_claim.
            item_description: Corrected human-readable item description; non-empty.
            assessment_type: REPAIR_ESTIMATE, REPLACEMENT_QUOTE, TOTAL_LOSS or NO_DAMAGE.
            evidence_reference: Corrected repair bill or replacement quote reference; may be empty
                only for NO_DAMAGE.
            assessed_at: Timezone-aware ISO 8601 instant of the corrected evidence; at or after the
                original assessed_at and at or before current_time.
            repair_cost_usd: Integer USD repair estimate; required for REPAIR_ESTIMATE, otherwise null.
            replacement_cost_usd: Integer USD replacement quote; required for REPLACEMENT_QUOTE or
                TOTAL_LOSS, otherwise null.
            depreciation_factor: Remaining-value fraction 0-1, not depreciation rate. 0 means zero
                retained value, 1 means full retained value, and 0.3 means 30% retained value.
                BASIC replacement or total loss uses floor(replacement_cost_usd * depreciation_factor).
                Required for BASIC replacement or total loss; null under FULL_VALUE, repair or no damage.

        Returns:
            The new ACTIVE assessment with supersedes_assessment_id set, or an error object naming
            the refused field with state unchanged.
        """
        if not isinstance(assessment_id, str) or not assessment_id:
            return _err(
                "invalid_assessment_id", "assessment_id must be a non-empty string.", "assessment_id"
            )
        original = self.config.assessments.get(assessment_id)
        if original is None:
            return _err(
                "assessment_not_found",
                "No assessment exists for assessment_id %r." % assessment_id,
                "assessment_id",
            )
        if original.status != "ACTIVE":
            return _err(
                "assessment_not_active",
                "Only an ACTIVE assessment can be amended; %s is %s."
                % (assessment_id, original.status),
                "assessment_id",
            )
        if not isinstance(item_description, str) or not item_description.strip():
            return _err(
                "invalid_item_description",
                "item_description must be a non-empty string.",
                "item_description",
            )
        cf = self.config.claim_files.get(original.claim_id)
        if cf is None:
            return _err(
                "claim_not_found",
                "No claim file exists for claim_id %r." % original.claim_id,
                "claim_id",
            )
        row = self.config.claim_versions.get(
            "%s:%s" % (original.claim_id, original.claim_version)
        )
        if row is None:
            return _err(
                "claim_version_not_found",
                "Claim %s has no received version %s."
                % (original.claim_id, original.claim_version),
                "claim_version",
            )
        blocked = self._eligibility(row, cf)
        if blocked is not None:
            return blocked
        values, invalid = self._evidence_values(
            row,
            assessment_type,
            repair_cost_usd,
            replacement_cost_usd,
            depreciation_factor,
            evidence_reference,
        )
        if invalid is not None:
            return invalid
        moment = _parse_instant(assessed_at)
        if moment is None:
            return _err(
                "invalid_assessed_at",
                "assessed_at must be a timezone-aware ISO 8601 instant.",
                "assessed_at",
            )
        prior_moment = _parse_instant(original.assessed_at)
        now = _parse_instant(self.config.current_time)
        if prior_moment is not None and moment < prior_moment:
            return _err(
                "assessed_at_precedes_original",
                "assessed_at must not precede the original assessed_at %s." % original.assessed_at,
                "assessed_at",
            )
        if now is not None and moment > now:
            return _err(
                "assessed_at_in_future",
                "assessed_at must not be later than current_time %s." % self.config.current_time,
                "assessed_at",
            )

        new_id = self._next_prefixed_id(sorted(self.config.assessments), "ASM-")
        record = ItemAssessment(
            assessment_id=new_id,
            claim_id=original.claim_id,
            claim_version=original.claim_version,
            item_id=original.item_id,
            item_description=item_description,
            assessment_type=values["assessment_type"],
            repair_cost_usd=values["repair_cost_usd"],
            replacement_cost_usd=values["replacement_cost_usd"],
            depreciation_factor=values["depreciation_factor"],
            current_actual_value_usd=values["current_actual_value_usd"],
            evidence_reference=evidence_reference,
            assessed_at=assessed_at,
            status="ACTIVE",
            supersedes_assessment_id=original.assessment_id,
        )
        original.status = "VOID"
        original.superseded_by_assessment_id = new_id
        original.voided_at = self.config.current_time
        self.config.assessments[new_id] = record
        cf.assessment_ids.append(new_id)
        return record.model_dump()

    @tool
    def void_item_assessment(self, assessment_id: str) -> dict:
        """Retire an ACTIVE assessment so it no longer supports a settlement, keeping the original.

        The assessment is marked VOID with voided_at set to current_time and every original field
        is retained. The claim version must still be current, not WITHDRAWN and unsettled.

        Args:
            assessment_id: ACTIVE assessment ID from record_item_assessment or get_claim.

        Returns:
            The retired assessment record with status VOID and voided_at, or an error object naming
            the refused field with state unchanged.
        """
        if not isinstance(assessment_id, str) or not assessment_id:
            return _err(
                "invalid_assessment_id", "assessment_id must be a non-empty string.", "assessment_id"
            )
        record = self.config.assessments.get(assessment_id)
        if record is None:
            return _err(
                "assessment_not_found",
                "No assessment exists for assessment_id %r." % assessment_id,
                "assessment_id",
            )
        if record.status != "ACTIVE":
            return _err(
                "assessment_not_active",
                "Only an ACTIVE assessment can be voided; %s is %s."
                % (assessment_id, record.status),
                "assessment_id",
            )
        cf = self.config.claim_files.get(record.claim_id)
        if cf is None:
            return _err(
                "claim_not_found",
                "No claim file exists for claim_id %r." % record.claim_id,
                "claim_id",
            )
        row = self.config.claim_versions.get("%s:%s" % (record.claim_id, record.claim_version))
        if row is None:
            return _err(
                "claim_version_not_found",
                "Claim %s has no received version %s."
                % (record.claim_id, record.claim_version),
                "claim_version",
            )
        blocked = self._eligibility(row, cf)
        if blocked is not None:
            return blocked
        record.status = "VOID"
        record.voided_at = self.config.current_time
        return record.model_dump()

    @tool
    def preview_claim_settlement(self, claim_id: str, claim_version: int) -> dict:
        """Compute, without writing, the disposition the current evidence supports.

        Applies the claim version's own coverage: each claimed item needs one ACTIVE assessment for
        that exact version; the allowed line is min(claimed line, assessed current actual value);
        the gross allowed is capped by the claimed amount; the program BASIC deductible is applied
        once and FULL_VALUE applies none. APPROVED means every claimed line is positive, PARTIAL
        means at least one line is zero with at least one positive, DENIED means zero approved.

        Args:
            claim_id: Claim business ID from list_claims or get_claim.
            claim_version: Exact claim version to preview.

        Returns:
            An object with coverage, coverage_basis, program_deductible_usd, gross_allowed_usd,
            deductible_usd, approved_amount_usd, variance_usd, settlement_status,
            settlement_method, line_assessments, blockers, can_settle and the acknowledgment,
            disposition and arbitration clock fields, or an error object when the version is missing.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _err("invalid_claim_id", "claim_id must be a non-empty string.", "claim_id")
        if type(claim_version) is not int or claim_version < 1:
            return _err(
                "invalid_claim_version", "claim_version must be a positive integer.", "claim_version"
            )
        cf = self.config.claim_files.get(claim_id)
        if cf is None:
            return _err("claim_not_found", "No claim file exists for claim_id %r." % claim_id, "claim_id")
        row = self.config.claim_versions.get("%s:%s" % (claim_id, claim_version))
        if row is None:
            return _err(
                "claim_version_not_found",
                "The supplied claim version does not exist.",
                "claim_version",
            )
        policy = self.config.program_policy
        computed = self._compute(row)
        blockers = self._blockers(row, cf)
        can_settle = not blockers
        now = _parse_instant(self.config.current_time)
        opened = _parse_instant(cf.opened_at)
        disposition_due = _add_days(cf.opened_at, policy.disposition_days)
        days_since = None
        if now is not None and opened is not None:
            days_since = (
                now.astimezone(LOCAL_TZ).date() - opened.astimezone(LOCAL_TZ).date()
            ).days
        disposition_late = False
        due_moment = _parse_instant(disposition_due)
        if now is not None and due_moment is not None:
            disposition_late = now > due_moment
        return {
            "claim_id": claim_id,
            "claim_version": claim_version,
            "is_current": cf.current_version == claim_version,
            "claim_status": row.status,
            "valuation_coverage": row.valuation_coverage,
            "coverage_basis": computed["coverage_basis"],
            "claimed_amount_usd": row.claimed_amount_usd,
            "program_deductible_usd": computed["program_deductible_usd"],
            "gross_allowed_usd": computed["gross_allowed_usd"],
            "deductible_usd": computed["deductible_usd"],
            "approved_amount_usd": computed["approved_amount_usd"] if can_settle else None,
            "variance_usd": (
                row.claimed_amount_usd - computed["approved_amount_usd"] if can_settle else None
            ),
            "settlement_status": computed["settlement_status"] if can_settle else None,
            "settlement_method": computed["settlement_method"] if can_settle else None,
            "line_assessments": computed["line_assessments"],
            "blockers": blockers,
            "can_settle": can_settle,
            "disposition_due_at": disposition_due,
            "days_since_receipt": days_since,
            "disposition_late": disposition_late,
            "acknowledgment_due_at": _add_days(cf.opened_at, policy.acknowledgment_days),
            "acknowledgment_recorded": bool(cf.acknowledgment_ids),
            "arbitration_threshold_usd": policy.arbitration_threshold_usd,
            "binding_arbitration_available": (
                row.claimed_amount_usd <= policy.arbitration_threshold_usd
            ),
        }

    @tool
    def export_claim_settlement(
        self,
        claim_id: str,
        claim_version: int,
        settled_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Export one terminal settlement naming the exact current claim version.

        Recomputes the same coverage rule as the preview and refuses while any blocker remains: the
        version is not current, is WITHDRAWN, already has a settlement, has no line items or is
        missing ACTIVE assessment evidence for a claimed item. settled_at must be a timezone-aware
        instant at or after the claim version receipt, every retained acknowledgment, status advice
        and contributing ACTIVE assessment, and at or before current_time. A settlement is terminal
        and unversioned; a later claim version requires a new export.

        Args:
            claim_id: Claim business ID from get_claim or list_claims.
            claim_version: Exact current claim version to settle.
            settled_at: Timezone-aware ISO 8601 instant of the terminal disposition.

        Returns:
            Exactly the settlement wire keys settlement_id, claim_id, claim_version, status,
            approved_amount_usd, deductible_usd, settlement_method and settled_at, or an error object
            with state unchanged.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _err("invalid_claim_id", "claim_id must be a non-empty string.", "claim_id")
        if type(claim_version) is not int or claim_version < 1:
            return _err(
                "invalid_claim_version", "claim_version must be a positive integer.", "claim_version"
            )
        cf = self.config.claim_files.get(claim_id)
        if cf is None:
            return _err("claim_not_found", "No claim file exists for claim_id %r." % claim_id, "claim_id")
        row = self.config.claim_versions.get("%s:%s" % (claim_id, claim_version))
        if row is None:
            return _err(
                "claim_version_not_found",
                "Claim %s has no received version %s." % (claim_id, claim_version),
                "claim_version",
            )
        blockers = self._blockers(row, cf)
        if blockers:
            mapping = {
                "CLAIM_VERSION_NOT_CURRENT": ("claim_version_not_current", "claim_version"),
                "CLAIM_WITHDRAWN": ("claim_withdrawn", "claim_id"),
                "SETTLEMENT_EXISTS": ("settlement_exists", "claim_version"),
                "NO_LINE_ITEMS": ("no_line_items", "line_items"),
                "MISSING_ASSESSMENT": ("missing_assessment", "item_id"),
            }
            first = blockers[0]
            code, field = mapping[first["code"]]
            return _err(code, first["message"], field)

        moment = _parse_instant(settled_at)
        if moment is None:
            return _err(
                "invalid_settled_at",
                "settled_at must be a timezone-aware ISO 8601 instant.",
                "settled_at",
            )
        received = _parse_instant(row.received_at)
        if received is not None and moment < received:
            return _err(
                "settled_at_precedes_receipt",
                "settled_at must not precede the claim version receipt at %s." % row.received_at,
                "settled_at",
            )
        for ack_id in cf.acknowledgment_ids:
            ack = self.config.acknowledgments.get(ack_id)
            prior = _parse_instant(ack.acknowledged_at) if ack else None
            if prior is not None and moment < prior:
                return _err(
                    "settled_at_precedes_evidence",
                    "settled_at must not precede acknowledgment %s at %s."
                    % (ack_id, ack.acknowledged_at),
                    "settled_at",
                )
        for advice_id in cf.status_advice_ids:
            advice = self.config.status_advices.get(advice_id)
            prior = _parse_instant(advice.advised_at) if advice else None
            if prior is not None and moment < prior:
                return _err(
                    "settled_at_precedes_evidence",
                    "settled_at must not precede status advice %s at %s."
                    % (advice_id, advice.advised_at),
                    "settled_at",
                )
        for item_id, assessment in sorted(
            self._active_assessments(claim_id, claim_version).items()
        ):
            prior = _parse_instant(assessment.assessed_at)
            if prior is not None and moment < prior:
                return _err(
                    "settled_at_precedes_evidence",
                    "settled_at must not precede assessment %s for item %s at %s."
                    % (assessment.assessment_id, item_id, assessment.assessed_at),
                    "settled_at",
                )
        now = _parse_instant(self.config.current_time)
        if now is not None and moment > now:
            return _err(
                "settled_at_in_future",
                "settled_at must not be later than current_time %s." % self.config.current_time,
                "settled_at",
            )

        computed = self._compute(row)
        settlement_id = self._next_settlement_id(claim_id)
        record = ClaimSettlement(
            settlement_id=settlement_id,
            claim_id=claim_id,
            claim_version=claim_version,
            status=computed["settlement_status"],
            approved_amount_usd=computed["approved_amount_usd"],
            deductible_usd=computed["deductible_usd"],
            settlement_method=computed["settlement_method"],
            settled_at=settled_at,
        )
        self.config.settlements[settlement_id] = record
        cf.settlement_ids.append(settlement_id)
        return {
            "settlement_id": record.settlement_id,
            "claim_id": record.claim_id,
            "claim_version": record.claim_version,
            "status": record.status,
            "approved_amount_usd": record.approved_amount_usd,
            "deductible_usd": record.deductible_usd,
            "settlement_method": record.settlement_method,
            "settled_at": record.settled_at,
        }

    @tool
    def record_claim_acknowledgment(
        self,
        claim_id: str,
        acknowledged_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        required_evidence: str,
    ) -> dict:
        """Record the written claim acknowledgment and any additional documentary evidence required.

        One acknowledgment per claim file. The current version must not be WITHDRAWN and must have no
        settlement. The 30-day due date is computed from the claim file opening in America/Chicago and
        lateness is recorded, not refused. An acknowledgment is not a settlement and authorizes no
        payment.

        Args:
            claim_id: Claim business ID from list_claims or get_claim.
            acknowledged_at: Timezone-aware ISO 8601 instant the acknowledgment was issued; at or
                after claim-file opening and at or before current_time.
            required_evidence: Additional documentary evidence requested; may be empty.

        Returns:
            The acknowledgment record with claim_version, due_at and late, or an error object naming
            the refused field with state unchanged.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _err("invalid_claim_id", "claim_id must be a non-empty string.", "claim_id")
        if not isinstance(required_evidence, str):
            return _err(
                "invalid_required_evidence",
                "required_evidence must be a string; it may be empty.",
                "required_evidence",
            )
        cf = self.config.claim_files.get(claim_id)
        if cf is None:
            return _err("claim_not_found", "No claim file exists for claim_id %r." % claim_id, "claim_id")
        current = self._current_version(cf)
        if current is None:
            return _err(
                "claim_version_not_found",
                "Claim %s has no received current version." % claim_id,
                "claim_id",
            )
        if current.status == "WITHDRAWN":
            return _err(
                "claim_withdrawn",
                "Claim %s version %s is WITHDRAWN; no acknowledgment is owed."
                % (claim_id, current.version),
                "claim_id",
            )
        if self._settlement_for(claim_id, current.version) is not None:
            return _err(
                "settlement_exists",
                "Claim %s version %s is already settled; no acknowledgment is owed."
                % (claim_id, current.version),
                "claim_id",
            )
        if cf.acknowledgment_ids:
            return _err(
                "acknowledgment_exists",
                "This claim file already has an acknowledgment.",
                "claim_id",
            )
        moment = _parse_instant(acknowledged_at)
        if moment is None:
            return _err(
                "invalid_acknowledged_at",
                "acknowledged_at must be a timezone-aware ISO 8601 instant.",
                "acknowledged_at",
            )
        opened = _parse_instant(cf.opened_at)
        now = _parse_instant(self.config.current_time)
        if opened is not None and moment < opened:
            return _err(
                "acknowledged_at_precedes_receipt",
                "acknowledged_at must not precede the claim file opening at %s." % cf.opened_at,
                "acknowledged_at",
            )
        if now is not None and moment > now:
            return _err(
                "acknowledged_at_in_future",
                "acknowledged_at must not be later than current_time %s." % self.config.current_time,
                "acknowledged_at",
            )
        due_at = _add_days(cf.opened_at, self.config.program_policy.acknowledgment_days)
        due_moment = _parse_instant(due_at)
        acknowledgment_id = self._next_prefixed_id(
            sorted(self.config.acknowledgments), "ACK-"
        )
        record = ClaimAcknowledgment(
            acknowledgment_id=acknowledgment_id,
            claim_id=claim_id,
            claim_version=current.version,
            acknowledged_at=acknowledged_at,
            due_at=due_at,
            required_evidence=required_evidence,
            late=bool(due_moment is not None and moment > due_moment),
        )
        self.config.acknowledgments[acknowledgment_id] = record
        cf.acknowledgment_ids.append(acknowledgment_id)
        return record.model_dump()

    @tool
    def record_claim_status_advice(
        self,
        claim_id: str,
        advised_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reason: str,
    ) -> dict:
        """Record written status advice and the reason for delay for an undisposed claim.

        Advice is due at 120 days from claim-file opening and every 60 days thereafter, computed in
        America/Chicago. The current version must not be WITHDRAWN and must have no settlement.
        Lateness is recorded, not refused; early advice is refused. Status advice is not a settlement
        and authorizes no payment.

        Args:
            claim_id: Claim business ID from list_claims or get_claim.
            advised_at: Timezone-aware ISO 8601 instant the advice was issued; at or after the next
                period due and at or before current_time.
            reason: Non-empty reason for the delay.

        Returns:
            The status-advice record with advice_no, claim_version, period_due_at and late, or an
            error object naming the refused field with state unchanged.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _err("invalid_claim_id", "claim_id must be a non-empty string.", "claim_id")
        if not isinstance(reason, str) or not reason.strip():
            return _err("invalid_reason", "reason must be a non-empty string.", "reason")
        cf = self.config.claim_files.get(claim_id)
        if cf is None:
            return _err("claim_not_found", "No claim file exists for claim_id %r." % claim_id, "claim_id")
        current = self._current_version(cf)
        if current is None:
            return _err(
                "claim_version_not_found",
                "Claim %s has no received current version." % claim_id,
                "claim_id",
            )
        if current.status == "WITHDRAWN":
            return _err(
                "claim_withdrawn",
                "Claim %s version %s is WITHDRAWN; no status advice is owed."
                % (claim_id, current.version),
                "claim_id",
            )
        if self._settlement_for(claim_id, current.version) is not None:
            return _err(
                "settlement_exists",
                "Claim %s version %s is already disposed by settlement."
                % (claim_id, current.version),
                "claim_id",
            )
        moment = _parse_instant(advised_at)
        if moment is None:
            return _err(
                "invalid_advised_at",
                "advised_at must be a timezone-aware ISO 8601 instant.",
                "advised_at",
            )
        now = _parse_instant(self.config.current_time)
        if now is not None and moment > now:
            return _err(
                "advised_at_in_future",
                "advised_at must not be later than current_time %s." % self.config.current_time,
                "advised_at",
            )
        policy = self.config.program_policy
        advice_no = len(cf.status_advice_ids) + 1
        period_due_at = _add_days(
            cf.opened_at,
            policy.disposition_days + policy.status_advice_interval_days * (advice_no - 1),
        )
        due_moment = _parse_instant(period_due_at)
        if due_moment is not None and moment < due_moment:
            return _err(
                "status_advice_not_due",
                "Status advice %s is not due until %s." % (advice_no, period_due_at),
                "advised_at",
            )
        advice_id = self._next_prefixed_id(sorted(self.config.status_advices), "ADV-")
        record = ClaimStatusAdvice(
            advice_id=advice_id,
            claim_id=claim_id,
            claim_version=current.version,
            advice_no=advice_no,
            period_due_at=period_due_at,
            advised_at=advised_at,
            reason=reason,
            late=bool(due_moment is not None and moment > due_moment),
        )
        self.config.status_advices[advice_id] = record
        cf.status_advice_ids.append(advice_id)
        return record.model_dump()

    @tool
    def get_reference_data(self) -> dict:
        """Read the shipped move reference, program coverage tiers and program timing policy.

        Pure read. The coverage rows expose the FULL_VALUE zero deductible, the BASIC 250 USD
        program-policy deductible and per_pound_caps_enforced=false, because the claim wire carries
        no shipment or article weight and the per-pound limits cannot be computed here. Use these
        rules before recording evidence or previewing a disposition.

        Returns:
            An object with move (the shipped move, client and employee reference), coverage_tiers (one
            row per valuation tier for the move's client) and policy (arbitration threshold plus
            acknowledgment, disposition and status-advice day counts).
        """
        move_rows = [self.config.move_references[key] for key in sorted(self.config.move_references)]
        move = move_rows[0] if move_rows else None
        tiers = []
        if move is not None:
            keys = [
                key
                for key in sorted(self.config.coverage_references)
                if self.config.coverage_references[key].client_id == move.client_id
            ]
            tiers = [
                {
                    "client_id": self.config.coverage_references[key].client_id,
                    "valuation_coverage": self.config.coverage_references[key].valuation_coverage,
                    "valuation_basis": self.config.coverage_references[key].valuation_basis,
                    "deductible_usd": self.config.coverage_references[key].deductible_usd,
                    "per_pound_caps_enforced": self.config.coverage_references[
                        key
                    ].per_pound_caps_enforced,
                }
                for key in keys
            ]
        policy = self.config.program_policy
        return {
            "move": move.model_dump() if move is not None else None,
            "coverage_tiers": tiers,
            "policy": {
                "arbitration_threshold_usd": policy.arbitration_threshold_usd,
                "acknowledgment_days": policy.acknowledgment_days,
                "disposition_days": policy.disposition_days,
                "status_advice_interval_days": policy.status_advice_interval_days,
            },
        }


DATABASE_SCHEMA = [
    ClaimLineItem,
    ReceivedClaimVersion,
    ClaimFile,
    ItemAssessment,
    ClaimSettlement,
    ClaimAcknowledgment,
    ClaimStatusAdvice,
    MoveReference,
    ProgramCoverageReference,
    ProgramPolicy,
    BadgerClaimsConfig,
]

TOOL_CLASS = BadgerClaims
