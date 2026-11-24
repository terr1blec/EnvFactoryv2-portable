"""CascadeBallotPress — ballot printing and mail vendor production manager console.

Millbrook County's contracted ballot printer and mail vendor for the 2026 Millbrook
Municipal General Election. It receives versioned ballot production orders from
MillbrookElectionOffice, schedules print/insert jobs, records spoilage, and exports
versioned mailing manifests (to the election office) and mail inductions (to
PacificMailConsolidator). It owns no voter registration, signature verification,
envelope acceptance or certification records.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Callable, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PACIFIC = ZoneInfo("America/Los_Angeles")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SERIAL_RE = re.compile(r"^(\D*)(\d+)$")


# ----------------------------------------------------------------------------- helpers


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the native refusal envelope."""
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_local_date(text) -> date:
    if not isinstance(text, str) or not _DATE_RE.match(text):
        raise ValueError("date must be YYYY-MM-DD")
    return date.fromisoformat(text)


def _parse_instant(text) -> datetime:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("timestamp must be an ISO 8601 string")
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pacific_date_of(moment: datetime) -> date:
    return moment.astimezone(PACIFIC).date()


def _split_serial(serial) -> Optional[tuple]:
    if not isinstance(serial, str):
        return None
    match = _SERIAL_RE.match(serial)
    if not match:
        return None
    return match.group(1), int(match.group(2))


def _range_count(start, end) -> Optional[int]:
    first = _split_serial(start)
    last = _split_serial(end)
    if first is None or last is None or first[0] != last[0]:
        return None
    if last[1] < first[1]:
        return None
    return last[1] - first[1] + 1


# ------------------------------------------------------------------------------- models


class OrderStyleLine(BaseModel):
    """One ballot-style quantity line on a production order or a job plan."""

    style_code: Literal["BS-NORTH", "BS-SOUTH", "BS-AT-LARGE"] = Field(
        default="BS-NORTH",
        description="Ballot style reference code: BS-NORTH, BS-SOUTH or BS-AT-LARGE.",
    )
    quantity: int = Field(
        default=0,
        ge=0,
        description="Integer ballot count for this style; zero or more.",
    )


class BallotProductionOrder(BaseModel):
    """Versioned ballot production order received verbatim from MillbrookElectionOffice."""

    order_key: str = Field(
        default="",
        description="Local store key '<order_id>#v<order_version>'; the value this row is stored under.",
    )
    order_id: str = Field(
        default="",
        description="County production-order business key; corrections keep this value.",
    )
    order_version: int = Field(
        default=1,
        ge=1,
        description="Version integer >= 1; the highest version per order_id is current.",
    )
    election_id: str = Field(
        default="",
        description="Election reference; ELE-2026-11 for this county.",
    )
    jurisdiction_id: str = Field(
        default="",
        description="Jurisdiction reference; JUR-MC-01 for Millbrook County.",
    )
    ballot_styles: List[OrderStyleLine] = Field(
        default_factory=list,
        description="Per-style ordered ballot quantities; the quantities sum to total_ballots.",
    )
    total_ballots: int = Field(
        default=0,
        ge=0,
        description="Positive total ballots ordered; equals the sum of ballot_styles quantities.",
    )
    mail_window_start: str = Field(
        default="",
        description="Inclusive America/Los_Angeles mail-window start date in YYYY-MM-DD format.",
    )
    mail_window_end: str = Field(
        default="",
        description="Inclusive America/Los_Angeles mail-window end date in YYYY-MM-DD format.",
    )
    production_due_date: str = Field(
        default="",
        description="America/Los_Angeles date in YYYY-MM-DD format by which a new job must complete.",
    )
    status: Literal["ISSUED", "CANCELED"] = Field(
        default="ISSUED",
        description="Received wire status: ISSUED or CANCELED; never rewritten in place.",
    )


class ProductionJob(BaseModel):
    """Press-local print and insert run against one received order version."""

    job_id: str = Field(
        default="",
        description="Press-generated vendor job number in JOB-MC-YYYY-NNNN format.",
    )
    order_id: str = Field(default="", description="Cited county order_id.")
    order_version: int = Field(default=1, ge=1, description="Exact cited order version produced by this job.")
    line_id: str = Field(default="", description="Production line reference that must be active at scheduling.")
    scheduled_print_date: str = Field(
        default="", description="Planned America/Los_Angeles print date in YYYY-MM-DD format."
    )
    scheduled_insert_date: str = Field(
        default="",
        description="Planned America/Los_Angeles insert/completion date in YYYY-MM-DD format.",
    )
    planned_ballot_styles: List[OrderStyleLine] = Field(
        default_factory=list,
        description="Per-style planned quantities, exactly matching the cited order version.",
    )
    status: Literal["ACTIVE", "CLOSED", "CANCELED"] = Field(
        default="ACTIVE",
        description="ACTIVE until first manifested, then CLOSED; CANCELED only before any manifest.",
    )
    completed_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC completion timestamp; null until completion is recorded."
    )
    good_packets_produced: Optional[int] = Field(
        default=None, description="Good ballot packets produced; must equal the cited order total_ballots."
    )
    spoiled_ballots: Optional[int] = Field(
        default=None,
        description="Non-negative count of additional printed packets destroyed, misprinted or rejected.",
    )
    completion_revision: int = Field(
        default=0,
        ge=0,
        description="0 before completion, 1 after the first completion, incremented by each correction.",
    )
    manifest_id: Optional[str] = Field(
        default=None, description="Mailing manifest business key once this job is cited by a manifest."
    )


class EnvelopeAllocation(BaseModel):
    """County-owned envelope serial block recorded locally against a production job."""

    allocation_reference: str = Field(
        default="", description="County-issued allocation reference; unique in this console."
    )
    job_id: str = Field(default="", description="ProductionJob receiving this serial block.")
    order_id: str = Field(default="", description="Cited order_id derived from the job.")
    order_version: int = Field(default=1, ge=1, description="Cited order_version derived from the job.")
    envelope_serial_start: str = Field(default="", description="First serial in the county block.")
    envelope_serial_end: str = Field(default="", description="Last serial in the county block.")
    serial_count: int = Field(
        default=0, ge=0, description="Derived inclusive count end minus start plus one."
    )
    recorded_at: str = Field(default="", description="ISO 8601 UTC timestamp when the block was recorded.")


class MailingManifest(BaseModel):
    """Outbound mailing-manifest wire record attesting what was mailed for one completed job."""

    manifest_key: str = Field(
        default="",
        description="Local store key '<manifest_id>#v<manifest_version>'; the value this row is stored under.",
    )
    manifest_id: str = Field(
        default="", description="Mailing manifest business key assigned by the press on first export."
    )
    manifest_version: int = Field(
        default=1, ge=1, description="Version integer >= 1; the highest version per manifest_id is current."
    )
    order_id: str = Field(default="", description="Cited county order_id.")
    order_version: int = Field(default=1, ge=1, description="Exact order version produced by the cited job.")
    job_id: str = Field(default="", description="Completed ProductionJob that backs this manifest version.")
    mailed_at: str = Field(
        default="", description="ISO 8601 UTC mailing timestamp inside the cited order mail window."
    )
    envelope_serial_start: str = Field(
        default="", description="First envelope serial actually mailed, copied from the allocation."
    )
    envelope_serial_end: str = Field(
        default="", description="Last envelope serial actually mailed, copied from the allocation."
    )
    ballots_mailed: int = Field(
        default=0, ge=0, description="Integer ballots mailed, derived from the cited order total_ballots."
    )
    spoiled_ballots: int = Field(
        default=0, ge=0, description="Integer spoiled ballots from the cited completed job."
    )
    status: Literal["MAILED"] = Field(default="MAILED", description="Wire status MAILED.")


class MailInduction(BaseModel):
    """Outbound mail-induction wire record attesting the manifest version tendered to the hub."""

    induction_key: str = Field(
        default="",
        description="Local store key '<induction_id>#v<induction_version>'; the value this row is stored under.",
    )
    induction_id: str = Field(
        default="", description="Mail induction business key assigned by the press on first export."
    )
    induction_version: int = Field(
        default=1, ge=1, description="Version integer >= 1; the highest version per induction_id is current."
    )
    manifest_id: str = Field(default="", description="Cited mailing manifest_id.")
    manifest_version: int = Field(default=1, ge=1, description="Exact cited manifest version.")
    order_id: str = Field(default="", description="Order_id copied from the cited manifest.")
    order_version: int = Field(default=1, ge=1, description="Order_version copied from the cited manifest.")
    envelope_serial_start: str = Field(default="", description="First serial copied from the cited manifest.")
    envelope_serial_end: str = Field(default="", description="Last serial copied from the cited manifest.")
    ballots_inducted: int = Field(
        default=0, ge=0, description="Integer ballots inducted, copied from the manifest ballots_mailed."
    )
    induction_date: str = Field(
        default="", description="America/Los_Angeles induction date in YYYY-MM-DD format."
    )
    status: Literal["INDUCTED"] = Field(default="INDUCTED", description="Wire status INDUCTED.")


class Jurisdiction(BaseModel):
    """Seeded jurisdiction reference row."""

    jurisdiction_id: str = Field(default="", description="Reference code JUR-MC-01.")
    name: str = Field(default="", description="Millbrook County, Oregon.")
    state: str = Field(default="", description="Oregon.")
    time_zone: str = Field(default="", description="America/Los_Angeles.")


class Election(BaseModel):
    """Seeded election reference row."""

    election_id: str = Field(default="", description="Reference code ELE-2026-11.")
    name: str = Field(default="", description="2026 Millbrook Municipal General Election.")
    election_day: str = Field(default="", description="Election day 2026-11-03 in America/Los_Angeles.")


class BallotStyle(BaseModel):
    """Seeded ballot style reference row."""

    style_code: str = Field(default="", description="One of BS-NORTH, BS-SOUTH, BS-AT-LARGE.")
    name: str = Field(default="", description="Human-readable style name.")


class ProductionLine(BaseModel):
    """Seeded press-local production line and inserter reference row."""

    line_id: str = Field(default="", description="Reference code LINE-MC-01.")
    name: str = Field(default="", description="Millbrook Press/Inserter 1.")
    kind: str = Field(default="", description="PRESS_INSERT for the combined print and insert line.")
    active: bool = Field(default=True, description="Whether the line may be selected for a new production job.")


def _seed_jurisdictions() -> Dict[str, Jurisdiction]:
    row = Jurisdiction(
        jurisdiction_id="JUR-MC-01",
        name="Millbrook County, Oregon",
        state="Oregon",
        time_zone="America/Los_Angeles",
    )
    return {row.jurisdiction_id: row}


def _seed_elections() -> Dict[str, Election]:
    row = Election(
        election_id="ELE-2026-11",
        name="2026 Millbrook Municipal General Election",
        election_day="2026-11-03",
    )
    return {row.election_id: row}


def _seed_ballot_styles() -> Dict[str, BallotStyle]:
    rows = [
        BallotStyle(style_code="BS-NORTH", name="North District"),
        BallotStyle(style_code="BS-SOUTH", name="South District"),
        BallotStyle(style_code="BS-AT-LARGE", name="At-Large"),
    ]
    return {row.style_code: row for row in rows}


def _seed_production_lines() -> Dict[str, ProductionLine]:
    row = ProductionLine(
        line_id="LINE-MC-01",
        name="Millbrook Press/Inserter 1",
        kind="PRESS_INSERT",
        active=True,
    )
    return {row.line_id: row}


class MainModel(BaseModel):
    """Complete CascadeBallotPress state."""

    current_time: str = Field(
        default="2026-09-14T16:00:00+00:00",
        description="Current simulation instant as an ISO 8601 UTC timestamp.",
    )
    jurisdictions: Dict[str, Jurisdiction] = Field(
        default_factory=_seed_jurisdictions, description="Seeded jurisdiction reference rows keyed by jurisdiction_id."
    )
    elections: Dict[str, Election] = Field(
        default_factory=_seed_elections, description="Seeded election reference rows keyed by election_id."
    )
    ballot_styles: Dict[str, BallotStyle] = Field(
        default_factory=_seed_ballot_styles, description="Seeded ballot style reference rows keyed by style_code."
    )
    production_lines: Dict[str, ProductionLine] = Field(
        default_factory=_seed_production_lines, description="Seeded press lines keyed by line_id."
    )
    production_orders: Dict[str, BallotProductionOrder] = Field(
        default_factory=dict,
        description="Received county ballot production orders keyed by '<order_id>#v<order_version>'.",
    )
    production_jobs: Dict[str, ProductionJob] = Field(
        default_factory=dict, description="Press-local production jobs keyed by job_id."
    )
    envelope_allocations: Dict[str, EnvelopeAllocation] = Field(
        default_factory=dict,
        description="County envelope serial allocations keyed by allocation_reference.",
    )
    mailing_manifests: Dict[str, MailingManifest] = Field(
        default_factory=dict,
        description="Exported mailing manifests keyed by '<manifest_id>#v<manifest_version>'.",
    )
    mail_inductions: Dict[str, MailInduction] = Field(
        default_factory=dict,
        description="Exported mail inductions keyed by '<induction_id>#v<induction_version>'.",
    )


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/jurisdictions",
        "/elections",
        "/ballot_styles",
        "/production_lines",
        "/production_orders",
        "/production_jobs",
        "/envelope_allocations",
        "/mailing_manifests",
        "/mail_inductions",
    ],
    "collections": {
        "/jurisdictions": {"key": "jurisdiction_id"},
        "/elections": {"key": "election_id"},
        "/ballot_styles": {"key": "style_code"},
        "/production_lines": {"key": "line_id"},
        "/production_orders": {"key": "order_key"},
        "/production_jobs": {"key": "job_id"},
        "/envelope_allocations": {"key": "allocation_reference"},
        "/mailing_manifests": {"key": "manifest_key"},
        "/mail_inductions": {"key": "induction_key"},
    },
}

_RECORD_COLLECTIONS = (
    "jurisdictions",
    "elections",
    "ballot_styles",
    "production_lines",
    "production_orders",
    "production_jobs",
    "envelope_allocations",
    "mailing_manifests",
    "mail_inductions",
)


def _as_state(value) -> dict:
    if isinstance(value, dict):
        return value
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump()
    raise ValueError("state must be a JSON-compatible dict")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants for authored state; raises ValueError without mutating inputs."""
    previous_state = _as_state(before)
    state = _as_state(after)

    for collection in _RECORD_COLLECTIONS:
        previous = previous_state.get(collection) or {}
        current = state.get(collection) or {}
        for key, row in previous.items():
            if key not in current:
                raise ValueError(
                    f"{collection}[{key}] was removed; committed records must be preserved as received"
                )
            if current[key] != row:
                raise ValueError(
                    f"{collection}[{key}] would be rewritten; committed records are immutable "
                    f"(add a new version instead)"
                )

    orders = state.get("production_orders") or {}
    jobs = state.get("production_jobs") or {}
    manifests = state.get("mailing_manifests") or {}
    inductions = state.get("mail_inductions") or {}

    for key, order in orders.items():
        style_total = sum(line["quantity"] for line in order["ballot_styles"])
        if style_total != order["total_ballots"]:
            raise ValueError(
                f"production_orders[{key}].total_ballots {order['total_ballots']} must equal the "
                f"ballot_styles sum {style_total}"
            )

    for key, job in jobs.items():
        order_key = f"{job['order_id']}#v{job['order_version']}"
        order = orders.get(order_key)
        if order is None:
            raise ValueError(
                f"production_jobs[{key}].order_version {job['order_version']} must cite a stored "
                f"production_orders[{order_key}]"
            )
        plan = {line["style_code"]: line["quantity"] for line in job["planned_ballot_styles"]}
        wanted = {line["style_code"]: line["quantity"] for line in order["ballot_styles"]}
        if plan != wanted:
            raise ValueError(
                f"production_jobs[{key}].planned_ballot_styles {plan} must match "
                f"production_orders[{order_key}].ballot_styles {wanted}"
            )
        if job["manifest_id"] is not None and job["manifest_id"] not in {
            row["manifest_id"] for row in manifests.values()
        }:
            raise ValueError(
                f"production_jobs[{key}].manifest_id {job['manifest_id']} must cite a stored mailing manifest"
            )

    for key, manifest in manifests.items():
        if manifest["job_id"] not in jobs:
            raise ValueError(
                f"mailing_manifests[{key}].job_id {manifest['job_id']} must cite a stored production job"
            )
        serial_count = _range_count(manifest["envelope_serial_start"], manifest["envelope_serial_end"])
        if serial_count is None or serial_count != manifest["ballots_mailed"]:
            raise ValueError(
                f"mailing_manifests[{key}] serial range "
                f"{manifest['envelope_serial_start']}..{manifest['envelope_serial_end']} must contain "
                f"exactly ballots_mailed {manifest['ballots_mailed']} serials"
            )

    for key, induction in inductions.items():
        manifest_key = f"{induction['manifest_id']}#v{induction['manifest_version']}"
        manifest = manifests.get(manifest_key)
        if manifest is None:
            raise ValueError(
                f"mail_inductions[{key}].manifest_version {induction['manifest_version']} must cite a "
                f"stored mailing_manifests[{manifest_key}]"
            )
        for field in ("order_id", "order_version", "envelope_serial_start", "envelope_serial_end"):
            if induction[field] != manifest[field]:
                raise ValueError(
                    f"mail_inductions[{key}].{field} {induction[field]} must copy "
                    f"mailing_manifests[{manifest_key}].{field} {manifest[field]}"
                )
        if induction["ballots_inducted"] != manifest["ballots_mailed"]:
            raise ValueError(
                f"mail_inductions[{key}].ballots_inducted {induction['ballots_inducted']} must copy "
                f"mailing_manifests[{manifest_key}].ballots_mailed {manifest['ballots_mailed']}"
            )


# -------------------------------------------------------------------------- environment


class CascadeBallotPress:
    """Ballot printing and mail vendor production manager console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------

    def _apply(self, mutate: Callable[[MainModel], None]) -> None:
        candidate = self.config.model_copy(deep=True)
        mutate(candidate)
        self.config = MainModel(**candidate.model_dump())

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_local_date(self) -> date:
        return _pacific_date_of(self._now())

    def _order_key(self, order_id: str, order_version: int) -> str:
        return f"{order_id}#v{order_version}"

    def _find_order(self, order_id: str, order_version: int) -> Optional[BallotProductionOrder]:
        return self.config.production_orders.get(self._order_key(order_id, order_version))

    def _order_current_version(self, order_id: str) -> Optional[int]:
        versions = [
            order.order_version
            for order in self.config.production_orders.values()
            if order.order_id == order_id
        ]
        return max(versions) if versions else None

    def _find_manifest(self, manifest_id: str, manifest_version: int) -> Optional[MailingManifest]:
        return self.config.mailing_manifests.get(f"{manifest_id}#v{manifest_version}")

    def _manifest_current(self, manifest_id: str) -> Optional[MailingManifest]:
        rows = [
            row for row in self.config.mailing_manifests.values() if row.manifest_id == manifest_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.manifest_version)

    def _induction_current(self, induction_id: str) -> Optional[MailInduction]:
        rows = [
            row for row in self.config.mail_inductions.values() if row.induction_id == induction_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.induction_version)

    def _induction_for_manifest(self, manifest_id: str) -> Optional[str]:
        """Return the induction_id already bound to a manifest_id, if any."""
        ids = sorted(
            {
                row.induction_id
                for row in self.config.mail_inductions.values()
                if row.manifest_id == manifest_id
            }
        )
        return ids[0] if ids else None

    def _manifest_stale_reason(self, manifest: MailingManifest) -> Optional[str]:
        job = self.config.production_jobs.get(manifest.job_id)
        if job is None:
            return "its cited job is missing"
        if job.status == "CANCELED":
            return "its cited job is CANCELED"
        if job.completion_revision < 1 or job.completed_at is None:
            return "its cited job has no recorded completion"
        if (job.spoiled_ballots or 0) != manifest.spoiled_ballots:
            return "its recorded completion no longer matches the manifest spoiled count"
        if _parse_instant(job.completed_at) > _parse_instant(manifest.mailed_at):
            return "its cited job completed after the manifest mailed_at"
        order = self._find_order(manifest.order_id, manifest.order_version)
        if order is None:
            return "its cited order version is missing"
        current_version = self._order_current_version(manifest.order_id)
        if current_version != manifest.order_version or order.status != "ISSUED":
            return "its cited order version is not the current ISSUED version"
        return None

    def _requires_manifest_correction(self, job: ProductionJob) -> bool:
        if job.manifest_id is None:
            return False
        current = self._manifest_current(job.manifest_id)
        if current is None:
            return False
        if current.spoiled_ballots != (job.spoiled_ballots or 0):
            return True
        if job.completed_at is not None and _parse_instant(job.completed_at) > _parse_instant(
            current.mailed_at
        ):
            return True
        return False

    def _next_job_id(self) -> str:
        prefix = f"JOB-MC-{self._now_local_date().year}-"
        used = set()
        for job_id in self.config.production_jobs:
            if job_id.startswith(prefix) and job_id[len(prefix):].isdigit():
                used.add(int(job_id[len(prefix):]))
        sequence = max(used) + 1 if used else 1
        while f"{prefix}{sequence:04d}" in self.config.production_jobs:
            sequence += 1
        return f"{prefix}{sequence:04d}"

    def _next_manifest_id(self) -> str:
        prefix = f"MM-{self._now_local_date().year}-"
        taken = {row.manifest_id for row in self.config.mailing_manifests.values()}
        used = set()
        for manifest_id in taken:
            if manifest_id.startswith(prefix) and manifest_id[len(prefix):].isdigit():
                used.add(int(manifest_id[len(prefix):]))
        sequence = max(used) + 1 if used else 1
        while f"{prefix}{sequence:04d}" in taken:
            sequence += 1
        return f"{prefix}{sequence:04d}"

    def _next_induction_id(self) -> str:
        prefix = f"IND-{self._now_local_date().year}-"
        taken = {row.induction_id for row in self.config.mail_inductions.values()}
        used = set()
        for induction_id in taken:
            if induction_id.startswith(prefix) and induction_id[len(prefix):].isdigit():
                used.add(int(induction_id[len(prefix):]))
        sequence = max(used) + 1 if used else 1
        while f"{prefix}{sequence:04d}" in taken:
            sequence += 1
        return f"{prefix}{sequence:04d}"

    def _parse_style_lines(self, lines, error_code: str, field: str):
        """Return (error, parsed_lines) for a list of {style_code, quantity} objects."""
        if not isinstance(lines, list) or not lines:
            return (
                _err(
                    error_code,
                    f"{field} must be a non-empty array of {{style_code, quantity}} objects.",
                    field,
                ),
                None,
            )
        parsed: List[OrderStyleLine] = []
        seen = set()
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                return (
                    _err(error_code, f"{field}[{index}] must be a {{style_code, quantity}} object.", field),
                    None,
                )
            style_code = raw.get("style_code")
            quantity = raw.get("quantity")
            if not isinstance(style_code, str) or style_code not in self.config.ballot_styles:
                return (
                    _err(
                        "UNKNOWN_STYLE_CODE",
                        f"{field}[{index}].style_code must be one of "
                        f"{sorted(self.config.ballot_styles)}.",
                        f"{field}[{index}].style_code",
                    ),
                    None,
                )
            if style_code in seen:
                return (
                    _err(
                        error_code,
                        f"{field}[{index}].style_code {style_code} appears more than once.",
                        field,
                    ),
                    None,
                )
            if not _is_int(quantity) or quantity < 0:
                return (
                    _err(
                        "INVALID_QUANTITY",
                        f"{field}[{index}].quantity must be an integer >= 0.",
                        f"{field}[{index}].quantity",
                    ),
                    None,
                )
            seen.add(style_code)
            parsed.append(OrderStyleLine(style_code=style_code, quantity=quantity))
        return None, parsed

    def _order_wire(self, order: BallotProductionOrder) -> dict:
        return {
            "order_id": order.order_id,
            "order_version": order.order_version,
            "election_id": order.election_id,
            "jurisdiction_id": order.jurisdiction_id,
            "ballot_styles": [
                {"style_code": line.style_code, "quantity": line.quantity}
                for line in order.ballot_styles
            ],
            "total_ballots": order.total_ballots,
            "mail_window_start": order.mail_window_start,
            "mail_window_end": order.mail_window_end,
            "production_due_date": order.production_due_date,
            "status": order.status,
        }

    def _job_wire(self, job: ProductionJob, include_correction_flag: bool = False) -> dict:
        payload = {
            "job_id": job.job_id,
            "order_id": job.order_id,
            "order_version": job.order_version,
            "line_id": job.line_id,
            "scheduled_print_date": job.scheduled_print_date,
            "scheduled_insert_date": job.scheduled_insert_date,
            "planned_ballot_styles": [
                {"style_code": line.style_code, "quantity": line.quantity}
                for line in job.planned_ballot_styles
            ],
            "status": job.status,
            "completion_revision": job.completion_revision,
        }
        if job.completed_at is not None:
            payload["completed_at"] = job.completed_at
        if job.good_packets_produced is not None:
            payload["good_packets_produced"] = job.good_packets_produced
        if job.spoiled_ballots is not None:
            payload["spoiled_ballots"] = job.spoiled_ballots
        if job.manifest_id is not None:
            payload["manifest_id"] = job.manifest_id
        if job.completed_at is not None:
            order = self._find_order(job.order_id, job.order_version)
            if order is not None:
                payload["completed_after_due_date"] = _pacific_date_of(
                    _parse_instant(job.completed_at)
                ) > _parse_local_date(order.production_due_date)
        if include_correction_flag:
            payload["requires_manifest_correction"] = self._requires_manifest_correction(job)
        return payload

    def _allocation_wire(self, allocation: EnvelopeAllocation) -> dict:
        return {
            "allocation_reference": allocation.allocation_reference,
            "job_id": allocation.job_id,
            "order_id": allocation.order_id,
            "order_version": allocation.order_version,
            "envelope_serial_start": allocation.envelope_serial_start,
            "envelope_serial_end": allocation.envelope_serial_end,
            "serial_count": allocation.serial_count,
            "recorded_at": allocation.recorded_at,
        }

    def _manifest_wire(self, manifest: MailingManifest) -> dict:
        return {
            "manifest_id": manifest.manifest_id,
            "manifest_version": manifest.manifest_version,
            "order_id": manifest.order_id,
            "order_version": manifest.order_version,
            "job_id": manifest.job_id,
            "mailed_at": manifest.mailed_at,
            "envelope_serial_start": manifest.envelope_serial_start,
            "envelope_serial_end": manifest.envelope_serial_end,
            "ballots_mailed": manifest.ballots_mailed,
            "spoiled_ballots": manifest.spoiled_ballots,
            "status": manifest.status,
        }

    def _induction_wire(self, induction: MailInduction) -> dict:
        return {
            "induction_id": induction.induction_id,
            "induction_version": induction.induction_version,
            "manifest_id": induction.manifest_id,
            "manifest_version": induction.manifest_version,
            "order_id": induction.order_id,
            "order_version": induction.order_version,
            "envelope_serial_start": induction.envelope_serial_start,
            "envelope_serial_end": induction.envelope_serial_end,
            "ballots_inducted": induction.ballots_inducted,
            "induction_date": induction.induction_date,
            "status": induction.status,
        }

    def _manifest_comparable(self, manifest: MailingManifest) -> dict:
        """Wire fields compared to detect a no-change manifest correction (version excluded)."""
        payload = self._manifest_wire(manifest)
        payload.pop("manifest_version", None)
        return payload

    def _induction_comparable(self, induction: MailInduction) -> dict:
        """Wire fields compared to detect a no-change induction correction (version excluded)."""
        payload = self._induction_wire(induction)
        payload.pop("induction_version", None)
        return payload

    def _check_completion_inputs(self, job: ProductionJob, completed_at, good_packets_produced, spoiled_ballots):
        """Validate completion values for a job; returns (error, normalized_completed_at, dt)."""
        order = self._find_order(job.order_id, job.order_version)
        if order is None:
            return _err("UNKNOWN_ORDER_VERSION", "The job cites an order version that is not stored.", "job_id"), None, None
        try:
            completed_dt = _parse_instant(completed_at)
        except (ValueError, TypeError):
            return _err("INVALID_TIMESTAMP", "completed_at must be a valid ISO 8601 UTC timestamp.", "completed_at"), None, None
        if completed_dt > self._now():
            return _err("COMPLETION_IN_FUTURE", "completed_at must not be later than current_time.", "completed_at"), None, None
        if _pacific_date_of(completed_dt) < _parse_local_date(job.scheduled_print_date):
            return (
                _err(
                    "COMPLETION_BEFORE_SCHEDULE",
                    f"completed_at Pacific date must be on or after scheduled_print_date {job.scheduled_print_date}.",
                    "completed_at",
                ),
                None,
                None,
            )
        if _pacific_date_of(completed_dt) > _parse_local_date(order.mail_window_end):
            return (
                _err(
                    "COMPLETION_AFTER_MAIL_WINDOW",
                    f"completed_at Pacific date must not be after the order mail_window_end "
                    f"{order.mail_window_end}; no later mailed_at could satisfy both the "
                    f"completion chronology and the mail window.",
                    "completed_at",
                ),
                None,
                None,
            )
        if not _is_int(good_packets_produced):
            return _err("GOOD_PACKET_MISMATCH", "good_packets_produced must be an integer.", "good_packets_produced"), None, None
        if good_packets_produced != order.total_ballots:
            return (
                _err(
                    "GOOD_PACKET_MISMATCH",
                    f"good_packets_produced must equal the order total_ballots {order.total_ballots}.",
                    "good_packets_produced",
                ),
                None,
                None,
            )
        if not _is_int(spoiled_ballots) or spoiled_ballots < 0:
            return _err("INVALID_SPOILAGE", "spoiled_ballots must be an integer >= 0.", "spoiled_ballots"), None, None
        return None, _utc_text(completed_dt), completed_dt

    # -- tools -------------------------------------------------------------

    @tool
    def import_ballot_production_order(
        self,
        order_id: str,
        order_version: int,
        election_id: str,
        jurisdiction_id: str,
        ballot_styles: list,
        total_ballots: int,
        mail_window_start: str,
        mail_window_end: str,
        production_due_date: str,
        status: Literal["ISSUED", "CANCELED"],
    ) -> dict:
        """Import one versioned county ballot production order.

        Stores the MillbrookElectionOffice wire verbatim; the highest order_version per order_id
        becomes the current order that jobs must cite. An exact duplicate import is refused
        without writing, and a re-used order_id/order_version with different values is refused;
        a lower version arriving after a higher one is stored but is not current.

        Args:
            order_id: County production-order business key; corrections keep this value.
            order_version: Integer >= 1; the highest version for the order_id becomes current.
            election_id: Election reference; must be ELE-2026-11 from list_reference_data.
            jurisdiction_id: Jurisdiction reference; must be JUR-MC-01 from list_reference_data.
            ballot_styles: Array of {style_code, quantity} objects; style_code is BS-NORTH,
                BS-SOUTH or BS-AT-LARGE and quantity an integer >= 0.
            total_ballots: Positive integer total ballots ordered; equals the style quantity sum.
            mail_window_start: Inclusive America/Los_Angeles mail-window start (YYYY-MM-DD).
            mail_window_end: Inclusive America/Los_Angeles mail-window end (YYYY-MM-DD).
            production_due_date: America/Los_Angeles date (YYYY-MM-DD) by which a new job must
                complete; must not be after mail_window_start.
            status: Received wire status, ISSUED or CANCELED.

        Returns:
            The stored wire object (order_id, order_version, ballot_styles, total_ballots, mail
            window, production_due_date, status), or an error envelope whose code is
            DUPLICATE_IMPORT, VERSION_CONFLICT, TOTAL_MISMATCH or a validation code.
        """
        if not isinstance(order_id, str) or not order_id.strip():
            return _err("INVALID_ORDER_ID", "order_id must be a non-empty string.", "order_id")
        if not _is_int(order_version) or order_version < 1:
            return _err("INVALID_ORDER_VERSION", "order_version must be an integer >= 1.", "order_version")
        if status not in ("ISSUED", "CANCELED"):
            return _err("INVALID_STATUS", "status must be ISSUED or CANCELED.", "status")
        if not isinstance(election_id, str) or election_id not in self.config.elections:
            return _err(
                "UNKNOWN_ELECTION",
                f"election_id must be one of {sorted(self.config.elections)}.",
                "election_id",
            )
        if not isinstance(jurisdiction_id, str) or jurisdiction_id not in self.config.jurisdictions:
            return _err(
                "UNKNOWN_JURISDICTION",
                f"jurisdiction_id must be one of {sorted(self.config.jurisdictions)}.",
                "jurisdiction_id",
            )
        style_error, parsed_styles = self._parse_style_lines(ballot_styles, "INVALID_BALLOT_STYLES", "ballot_styles")
        if style_error is not None:
            return style_error
        if not _is_int(total_ballots) or total_ballots <= 0:
            return _err("INVALID_TOTAL_BALLOTS", "total_ballots must be a positive integer.", "total_ballots")
        style_sum = sum(line.quantity for line in parsed_styles or [])
        if style_sum != total_ballots:
            return (
                _err(
                    "TOTAL_MISMATCH",
                    f"total_ballots {total_ballots} must equal the ballot_styles sum {style_sum}.",
                    "total_ballots",
                )
            )
        try:
            window_start = _parse_local_date(mail_window_start)
            window_end = _parse_local_date(mail_window_end)
            due_date = _parse_local_date(production_due_date)
        except (ValueError, TypeError):
            return _err(
                "INVALID_DATE",
                "mail_window_start, mail_window_end and production_due_date must be YYYY-MM-DD dates.",
                "mail_window_start",
            )
        if window_start > window_end:
            return _err("INVALID_DATE_RANGE", "mail_window_start must not be after mail_window_end.", "mail_window_start")
        if due_date > window_start:
            return _err(
                "INVALID_DATE_RANGE",
                "production_due_date must not be after mail_window_start.",
                "production_due_date",
            )

        record = BallotProductionOrder(
            order_key=self._order_key(order_id, order_version),
            order_id=order_id,
            order_version=order_version,
            election_id=election_id,
            jurisdiction_id=jurisdiction_id,
            ballot_styles=list(parsed_styles or []),
            total_ballots=total_ballots,
            mail_window_start=mail_window_start,
            mail_window_end=mail_window_end,
            production_due_date=production_due_date,
            status=status,
        )
        wire = self._order_wire(record)
        existing = self.config.production_orders.get(record.order_key)
        if existing is not None:
            if self._order_wire(existing) == wire:
                return _err(
                    "DUPLICATE_IMPORT",
                    "The same order_id and order_version was already imported with identical values.",
                    "order_version",
                )
            return _err(
                "VERSION_CONFLICT",
                "This order_id and order_version was already imported with different values; "
                "issue a higher order_version for a correction.",
                "order_version",
            )

        self._apply(lambda state: state.production_orders.__setitem__(record.order_key, record))
        return wire

    @tool
    def list_ballot_production_orders(
        self,
        order_id: Optional[str] = None,
        include_all_versions: bool = True,
    ) -> dict:
        """List received county production orders with every stored wire field.

        Reads state without writing. Superseded versions remain readable; current_versions maps
        each returned order_id to its highest stored order_version so scheduling can cite it.

        Args:
            order_id: Optional production-order business key; omit to list every received order.
                An unknown key returns an empty orders array and an empty current_versions map.
            include_all_versions: When true (default) every stored version is returned; when
                false only the highest order_version per order_id is returned.

        Returns:
            {orders: [...], current_versions: {order_id: version}} where each order is the stored
            wire object (order_id, order_version, election_id, jurisdiction_id, ballot_styles,
            total_ballots, mail windows, production_due_date, status).
        """
        if order_id is not None and not isinstance(order_id, str):
            order_id = str(order_id)
        matched = [
            row
            for row in self.config.production_orders.values()
            if order_id is None or row.order_id == order_id
        ]
        current: Dict[str, BallotProductionOrder] = {}
        for row in matched:
            seen = current.get(row.order_id)
            if seen is None or row.order_version > seen.order_version:
                current[row.order_id] = row
        rows = sorted(matched, key=lambda row: (row.order_id, row.order_version))
        if not include_all_versions:
            rows = sorted(current.values(), key=lambda row: (row.order_id, row.order_version))
        return {
            "orders": [self._order_wire(row) for row in rows],
            "current_versions": {key: row.order_version for key, row in sorted(current.items())},
        }

    @tool
    def schedule_production_job(
        self,
        order_id: str,
        order_version: int,
        line_id: str,
        scheduled_print_date: str,
        scheduled_insert_date: str,
        planned_ballot_styles: list,
    ) -> dict:
        """Schedule the press job that reserves a current county order version.

        The cited order version must be the highest stored version and ISSUED, the line must be
        active, the plan must match the order quantities exactly, and the planned insert date
        must not exceed the order production_due_date, and the current Pacific date must not be past
        that due date (a later new job needs a higher order version with a later due date). Only one
        non-CANCELED job may reserve an order version.

        Args:
            order_id: Current order_id from list_ballot_production_orders.
            order_version: Current order_version; must be the highest stored version.
            line_id: Active production line from list_reference_data (LINE-MC-01).
            scheduled_print_date: Planned America/Los_Angeles print date (YYYY-MM-DD).
            scheduled_insert_date: Planned America/Los_Angeles insert/completion date
                (YYYY-MM-DD); cannot exceed the order production_due_date.
            planned_ballot_styles: Array of {style_code, quantity} exactly matching the cited
                order ballot_styles.

        Returns:
            The new job with job_id (JOB-MC-YYYY-NNNN), status ACTIVE, completion_revision 0,
            planned_ballot_styles and scheduled dates, or an error envelope such as PLAN_MISMATCH,
            PRODUCTION_DUE_DATE_MISSED or ORDER_VERSION_ALREADY_SCHEDULED.
        """
        if not _is_int(order_version) or order_version < 1:
            return _err("INVALID_ORDER_VERSION", "order_version must be an integer >= 1.", "order_version")
        order = self._find_order(order_id, order_version) if isinstance(order_id, str) else None
        if order is None:
            return _err(
                "UNKNOWN_ORDER_VERSION",
                "No stored production order has this order_id and order_version.",
                "order_version",
            )
        if self._order_current_version(order.order_id) != order.order_version:
            return _err(
                "ORDER_VERSION_NOT_CURRENT",
                f"order_version {order.order_version} is superseded; cite the highest stored version "
                f"{self._order_current_version(order.order_id)}.",
                "order_version",
            )
        if order.status != "ISSUED":
            return _err("ORDER_NOT_ISSUED", "The cited order version is not ISSUED.", "order_id")
        line = self.config.production_lines.get(line_id) if isinstance(line_id, str) else None
        if line is None:
            return _err(
                "UNKNOWN_LINE",
                f"line_id must be one of {sorted(self.config.production_lines)}.",
                "line_id",
            )
        if not line.active:
            return _err("INACTIVE_LINE", "The selected production line is not active.", "line_id")
        plan_error, parsed_plan = self._parse_style_lines(
            planned_ballot_styles, "PLAN_MISMATCH", "planned_ballot_styles"
        )
        if plan_error is not None:
            return plan_error
        wanted = {row.style_code: row.quantity for row in order.ballot_styles}
        planned = {row.style_code: row.quantity for row in parsed_plan or []}
        if planned != wanted:
            return _err(
                "PLAN_MISMATCH",
                f"planned_ballot_styles must match the order ballot_styles exactly: {wanted}.",
                "planned_ballot_styles",
            )
        try:
            print_date = _parse_local_date(scheduled_print_date)
            insert_date = _parse_local_date(scheduled_insert_date)
        except (ValueError, TypeError):
            return _err(
                "INVALID_DATE_RANGE",
                "scheduled_print_date and scheduled_insert_date must be YYYY-MM-DD dates.",
                "scheduled_print_date",
            )
        if print_date > insert_date:
            return _err(
                "INVALID_DATE_RANGE",
                "scheduled_print_date must not be after scheduled_insert_date.",
                "scheduled_insert_date",
            )
        due_date = _parse_local_date(order.production_due_date)
        if insert_date > due_date:
            return _err(
                "PRODUCTION_DUE_DATE_MISSED",
                f"scheduled_insert_date must not be after the order production_due_date "
                f"{order.production_due_date}; schedule against a higher order version with a later "
                f"due date instead.",
                "scheduled_insert_date",
            )
        today = self._now_local_date()
        if today > due_date:
            return _err(
                "PRODUCTION_DUE_DATE_MISSED",
                f"The current Pacific date {today.isoformat()} is past the order production_due_date "
                f"{order.production_due_date}; a new job after the due date requires a higher order "
                f"version with a later due date.",
                "order_id",
            )
        for job in self.config.production_jobs.values():
            if (
                job.status != "CANCELED"
                and job.order_id == order.order_id
                and job.order_version == order.order_version
            ):
                return _err(
                    "ORDER_VERSION_ALREADY_SCHEDULED",
                    f"A non-CANCELED production job ({job.job_id}) already reserves this order version.",
                    "order_version",
                )

        record = ProductionJob(
            job_id=self._next_job_id(),
            order_id=order.order_id,
            order_version=order.order_version,
            line_id=line.line_id,
            scheduled_print_date=scheduled_print_date,
            scheduled_insert_date=scheduled_insert_date,
            planned_ballot_styles=list(parsed_plan or []),
            status="ACTIVE",
            completion_revision=0,
        )
        self._apply(lambda state: state.production_jobs.__setitem__(record.job_id, record))
        return self._job_wire(self.config.production_jobs[record.job_id])

    @tool
    def list_production_jobs(
        self,
        job_id: Optional[str] = None,
        order_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "CLOSED", "CANCELED"]] = None,
    ) -> dict:
        """List press-local production jobs with completion and manifest linkage.

        Reads state without writing. Each job shows whether it is ACTIVE, CLOSED or CANCELED, its
        recorded completion and spoilage, and its manifest_id once manifested.

        Args:
            job_id: Optional press job number filter.
            order_id: Optional cited order_id filter.
            status: Optional status filter; ACTIVE, CLOSED or CANCELED only.

        Returns:
            {jobs: [...]} ordered by job_id, each with job_id, order_id, order_version, line_id,
            scheduled dates, planned_ballot_styles, status, completion_revision and any
            completed_at, good_packets_produced, spoiled_ballots, manifest_id and
            completed_after_due_date.
        """
        if status is not None and status not in ("ACTIVE", "CLOSED", "CANCELED"):
            return _err(
                "INVALID_STATUS",
                "The status filter must be ACTIVE, CLOSED or CANCELED.",
                "status",
            )
        rows = []
        for job in self.config.production_jobs.values():
            if job_id is not None and job.job_id != job_id:
                continue
            if order_id is not None and job.order_id != order_id:
                continue
            if status is not None and job.status != status:
                continue
            rows.append(job)
        rows.sort(key=lambda job: job.job_id)
        return {"jobs": [self._job_wire(job) for job in rows]}

    @tool
    def record_print_completion(
        self,
        job_id: str,
        completed_at: str,
        good_packets_produced: int,
        spoiled_ballots: int,
    ) -> dict:
        """Record actual print/insert completion and spoilage for an ACTIVE job.

        Completion is the evidence required before a mailing manifest can be exported. A late
        completion after the order production_due_date is accepted and shown as
        completed_after_due_date true; completion may not be in the future, before the scheduled
        print date, or on a Pacific date after the cited order mail-window end.

        Args:
            job_id: ACTIVE job_id from schedule_production_job or list_production_jobs.
            completed_at: Actual completion timestamp, ISO 8601 UTC, not later than current_time.
            good_packets_produced: Good ballot packets produced; must equal the order total_ballots.
            spoiled_ballots: Additional integer packets destroyed, misprinted or rejected; >= 0.

        Returns:
            The updated ACTIVE job with completed_at, good_packets_produced, spoiled_ballots,
            completion_revision 1 and completed_after_due_date, or an error envelope such as
            GOOD_PACKET_MISMATCH, JOB_ALREADY_COMPLETED or COMPLETION_IN_FUTURE.
        """
        job = self.config.production_jobs.get(job_id) if isinstance(job_id, str) else None
        if job is None:
            return _err("UNKNOWN_JOB", "No production job has this job_id.", "job_id")
        if job.status == "CANCELED":
            return _err("JOB_NOT_ACTIVE", "The job is CANCELED and cannot record completion.", "job_id")
        if job.status != "ACTIVE":
            return _err("JOB_NOT_ACTIVE", "The job is not ACTIVE.", "job_id")
        if job.completion_revision >= 1:
            return _err(
                "JOB_ALREADY_COMPLETED",
                "Completion was already recorded; use correct_print_completion to change it.",
                "job_id",
            )
        error, completed_text, _ = self._check_completion_inputs(
            job, completed_at, good_packets_produced, spoiled_ballots
        )
        if error is not None:
            return error

        def mutate(state: MainModel) -> None:
            target = state.production_jobs[job.job_id]
            target.completed_at = completed_text
            target.good_packets_produced = good_packets_produced
            target.spoiled_ballots = spoiled_ballots
            target.completion_revision = 1

        self._apply(mutate)
        return self._job_wire(self.config.production_jobs[job.job_id])

    @tool
    def correct_print_completion(
        self,
        job_id: str,
        completed_at: str,
        good_packets_produced: int,
        spoiled_ballots: int,
    ) -> dict:
        """Correct completion time, good-packet count or spoilage on a completed job.

        Applies the same validity checks as record_print_completion, including a completed_at
        Pacific date inside the cited order mail window, and increments completion_revision
        without rewriting any manifest version already exported. When the corrected spoilage
        differs from the job's current manifest version, or the corrected completed_at is later
        than that manifest's mailed_at, that manifest (and any induction citing it) stays readable
        but stale until a higher manifest_version with a later mailed_at is exported from the
        corrected job.

        Args:
            job_id: Completed job_id from record_print_completion or list_production_jobs.
            completed_at: Corrected completion timestamp, ISO 8601 UTC, not later than current_time.
            good_packets_produced: Corrected good packets produced; must equal the order total_ballots.
            spoiled_ballots: Corrected additional spoiled-ballot count; must be >= 0.

        Returns:
            The updated job with completion_revision incremented, status ACTIVE or CLOSED, and
            requires_manifest_correction telling whether the current manifest must be re-exported,
            or an error envelope such as JOB_NOT_COMPLETED or JOB_CANCELED.
        """
        job = self.config.production_jobs.get(job_id) if isinstance(job_id, str) else None
        if job is None:
            return _err("UNKNOWN_JOB", "No production job has this job_id.", "job_id")
        if job.status == "CANCELED":
            return _err("JOB_CANCELED", "A CANCELED job's completion cannot be corrected.", "job_id")
        if job.completion_revision < 1:
            return _err(
                "JOB_NOT_COMPLETED",
                "Completion must be recorded before it can be corrected.",
                "job_id",
            )
        error, completed_text, _ = self._check_completion_inputs(
            job, completed_at, good_packets_produced, spoiled_ballots
        )
        if error is not None:
            return error
        next_revision = job.completion_revision + 1

        def mutate(state: MainModel) -> None:
            target = state.production_jobs[job.job_id]
            target.completed_at = completed_text
            target.good_packets_produced = good_packets_produced
            target.spoiled_ballots = spoiled_ballots
            target.completion_revision = next_revision

        self._apply(mutate)
        return self._job_wire(self.config.production_jobs[job.job_id], include_correction_flag=True)

    @tool
    def cancel_production_job(self, job_id: str) -> dict:
        """Cancel a scheduled job that no manifest cites, releasing its order quantity.

        The job's completion fields and any recorded envelope allocation stay readable for audit
        but no longer reserve the order version or its serial range, so a corrected job can be
        scheduled. A job cited by a manifest cannot be canceled.

        Args:
            job_id: ACTIVE job_id from schedule_production_job or list_production_jobs.

        Returns:
            The canceled job with status CANCELED and its recorded completion fields, or an error
            envelope with code JOB_ALREADY_MANIFESTED or JOB_CANCELED.
        """
        job = self.config.production_jobs.get(job_id) if isinstance(job_id, str) else None
        if job is None:
            return _err("UNKNOWN_JOB", "No production job has this job_id.", "job_id")
        if job.manifest_id is not None:
            return _err(
                "JOB_ALREADY_MANIFESTED",
                "A job cited by a manifest cannot be canceled.",
                "job_id",
            )
        if job.status == "CANCELED":
            return _err("JOB_CANCELED", "The job is already CANCELED.", "job_id")

        def mutate(state: MainModel) -> None:
            state.production_jobs[job.job_id].status = "CANCELED"

        self._apply(mutate)
        return self._job_wire(self.config.production_jobs[job.job_id])

    @tool
    def record_envelope_allocation(
        self,
        allocation_reference: str,
        job_id: str,
        envelope_serial_start: str,
        envelope_serial_end: str,
    ) -> dict:
        """Record a county-owned envelope serial block against a production job.

        The press never generates envelope serials; the operator records the block the county
        assigned. The block must hold exactly the cited order total_ballots serials and must not
        overlap a block held by another non-CANCELED job.

        Args:
            allocation_reference: County-issued allocation reference; must be unique here.
            job_id: Non-CANCELED job_id whose order version is current and ISSUED.
            envelope_serial_start: First county-assigned serial, example MC-0000001.
            envelope_serial_end: Last county-assigned serial sharing the start prefix.

        Returns:
            The stored allocation with allocation_reference, job_id, order_id, order_version,
            serial range, serial_count and recorded_at, or an error envelope such as
            DUPLICATE_ALLOCATION, ALLOCATION_COUNT_MISMATCH or SERIAL_RANGE_ALREADY_ALLOCATED.
        """
        if not isinstance(allocation_reference, str) or not allocation_reference.strip():
            return _err(
                "INVALID_ALLOCATION_REFERENCE",
                "allocation_reference must be a non-empty string.",
                "allocation_reference",
            )
        if allocation_reference in self.config.envelope_allocations:
            return _err(
                "DUPLICATE_ALLOCATION",
                "This allocation_reference is already recorded; record a new reference for a new block.",
                "allocation_reference",
            )
        job = self.config.production_jobs.get(job_id) if isinstance(job_id, str) else None
        if job is None:
            return _err("UNKNOWN_JOB", "No production job has this job_id.", "job_id")
        if job.status == "CANCELED":
            return _err("JOB_CANCELED", "A CANCELED job cannot receive an envelope allocation.", "job_id")
        order = self._find_order(job.order_id, job.order_version)
        if order is None:
            return _err("UNKNOWN_ORDER_VERSION", "The job cites an order version that is not stored.", "job_id")
        if self._order_current_version(order.order_id) != order.order_version:
            return _err(
                "ORDER_VERSION_NOT_CURRENT",
                f"The job cites order version {order.order_version}, which is superseded.",
                "job_id",
            )
        if order.status != "ISSUED":
            return _err("ORDER_NOT_ISSUED", "The cited order version is not ISSUED.", "job_id")
        start = _split_serial(envelope_serial_start)
        end = _split_serial(envelope_serial_end)
        if start is None or end is None or start[0] != end[0] or end[1] < start[1]:
            return _err(
                "INVALID_SERIAL_RANGE",
                "envelope_serial_start and envelope_serial_end must share one prefix with numeric "
                "suffixes and start must not be after end.",
                "envelope_serial_start",
            )
        serial_count = end[1] - start[1] + 1
        if serial_count != order.total_ballots:
            return _err(
                "ALLOCATION_COUNT_MISMATCH",
                f"The serial block holds {serial_count} serials but the order total_ballots is "
                f"{order.total_ballots}.",
                "envelope_serial_end",
            )
        for existing in self.config.envelope_allocations.values():
            if existing.job_id == job.job_id:
                continue
            holder = self.config.production_jobs.get(existing.job_id)
            if holder is None or holder.status == "CANCELED":
                continue
            other_start = _split_serial(existing.envelope_serial_start)
            other_end = _split_serial(existing.envelope_serial_end)
            if other_start is None or other_end is None or other_start[0] != start[0]:
                continue
            if start[1] <= other_end[1] and other_start[1] <= end[1]:
                return _err(
                    "SERIAL_RANGE_ALREADY_ALLOCATED",
                    f"The serial range overlaps allocation {existing.allocation_reference} held by "
                    f"job {existing.job_id}.",
                    "envelope_serial_start",
                )

        record = EnvelopeAllocation(
            allocation_reference=allocation_reference,
            job_id=job.job_id,
            order_id=order.order_id,
            order_version=order.order_version,
            envelope_serial_start=envelope_serial_start,
            envelope_serial_end=envelope_serial_end,
            serial_count=serial_count,
            recorded_at=_utc_text(self._now()),
        )
        self._apply(
            lambda state: state.envelope_allocations.__setitem__(
                record.allocation_reference, record
            )
        )
        return self._allocation_wire(self.config.envelope_allocations[record.allocation_reference])

    @tool
    def list_envelope_allocations(
        self,
        allocation_reference: Optional[str] = None,
        job_id: Optional[str] = None,
    ) -> dict:
        """List recorded county envelope serial allocations.

        Reads state without writing. Use it to pick the allocation_reference cited by
        export_mailing_manifest; allocations of canceled jobs remain readable for audit.

        Args:
            allocation_reference: Optional county allocation reference filter.
            job_id: Optional job_id filter.

        Returns:
            {allocations: [...]} ordered by allocation_reference, each with
            allocation_reference, job_id, order_id, order_version, envelope_serial_start,
            envelope_serial_end, serial_count and recorded_at.
        """
        rows = []
        for allocation in self.config.envelope_allocations.values():
            if allocation_reference is not None and allocation.allocation_reference != allocation_reference:
                continue
            if job_id is not None and allocation.job_id != job_id:
                continue
            rows.append(allocation)
        rows.sort(key=lambda row: row.allocation_reference)
        return {"allocations": [self._allocation_wire(row) for row in rows]}

    @tool
    def export_mailing_manifest(
        self,
        job_id: str,
        allocation_reference: str,
        mailed_at: str,
        manifest_id: Optional[str] = None,
    ) -> dict:
        """Export the mailing manifest handoff to MillbrookElectionOffice.

        Requires a completed, non-CANCELED job whose order version is current and ISSUED, plus a
        county allocation for that job holding exactly the order total_ballots serials. The
        mailing timestamp must not be in the future, must not precede the job's recorded
        completion, and its America/Los_Angeles date must fall inside the order mail window. Omit
        manifest_id for the first export; pass it to export a higher version correction.

        Args:
            job_id: Completed job_id from record_print_completion or list_production_jobs.
            allocation_reference: County allocation from record_envelope_allocation.
            mailed_at: Actual mailing timestamp ISO 8601 UTC, at or after the job's completed_at
                and inside the order mail window.
            manifest_id: Optional existing manifest_id to correct; omit to create the first
                manifest for this job.

        Returns:
            The flat wire payload (manifest_id, manifest_version, order_id, order_version, job_id,
            mailed_at, envelope serial range, ballots_mailed, spoiled_ballots, status MAILED) or
            an error envelope such as OUTSIDE_MAIL_WINDOW, NO_MANIFEST_CHANGE or
            JOB_ALREADY_MANIFESTED.
        """
        job = self.config.production_jobs.get(job_id) if isinstance(job_id, str) else None
        if job is None:
            return _err("UNKNOWN_JOB", "No production job has this job_id.", "job_id")
        if job.status == "CANCELED":
            return _err("JOB_CANCELED", "A CANCELED job cannot back a mailing manifest.", "job_id")
        if job.completion_revision < 1 or job.completed_at is None:
            return _err(
                "JOB_NOT_COMPLETED",
                "Record print completion before exporting a mailing manifest.",
                "job_id",
            )
        allocation = (
            self.config.envelope_allocations.get(allocation_reference)
            if isinstance(allocation_reference, str)
            else None
        )
        if allocation is None:
            return _err(
                "UNKNOWN_ALLOCATION",
                "No envelope allocation has this allocation_reference.",
                "allocation_reference",
            )
        if allocation.job_id != job.job_id:
            return _err(
                "ALLOCATION_JOB_MISMATCH",
                f"Allocation {allocation.allocation_reference} belongs to job {allocation.job_id}.",
                "allocation_reference",
            )
        order = self._find_order(job.order_id, job.order_version)
        if order is None:
            return _err("UNKNOWN_ORDER_VERSION", "The job cites an order version that is not stored.", "job_id")
        if self._order_current_version(order.order_id) != order.order_version:
            return _err(
                "ORDER_VERSION_NOT_CURRENT",
                f"The job cites order version {order.order_version}, which is superseded by version "
                f"{self._order_current_version(order.order_id)}.",
                "order_version",
            )
        if order.status != "ISSUED":
            return _err("ORDER_NOT_ISSUED", "The cited order version is not ISSUED.", "order_id")
        if (job.good_packets_produced or 0) != order.total_ballots:
            return _err(
                "GOOD_PACKET_MISMATCH",
                f"good_packets_produced must equal the order total_ballots {order.total_ballots}.",
                "job_id",
            )
        if allocation.serial_count != order.total_ballots:
            return _err(
                "ALLOCATION_COUNT_MISMATCH",
                f"The allocation holds {allocation.serial_count} serials but the order total_ballots "
                f"is {order.total_ballots}.",
                "allocation_reference",
            )
        try:
            mailed_dt = _parse_instant(mailed_at)
        except (ValueError, TypeError):
            return _err("INVALID_TIMESTAMP", "mailed_at must be a valid ISO 8601 UTC timestamp.", "mailed_at")
        if mailed_dt > self._now():
            return _err(
                "MAILED_AT_IN_FUTURE",
                f"mailed_at must not be later than current_time {self.config.current_time}.",
                "mailed_at",
            )
        if job.completed_at is not None:
            completed_dt = _parse_instant(job.completed_at)
            if mailed_dt < completed_dt:
                return _err(
                    "MAILED_BEFORE_COMPLETION",
                    f"mailed_at {_utc_text(mailed_dt)} must not precede the job completion "
                    f"{job.completed_at}.",
                    "mailed_at",
                )
        mailed_local = _pacific_date_of(mailed_dt)
        if not (
            _parse_local_date(order.mail_window_start)
            <= mailed_local
            <= _parse_local_date(order.mail_window_end)
        ):
            return _err(
                "OUTSIDE_MAIL_WINDOW",
                f"mailed_at Pacific date {mailed_local.isoformat()} is outside the cited order mail "
                f"window {order.mail_window_start}..{order.mail_window_end}.",
                "mailed_at",
            )

        if manifest_id is None:
            if job.manifest_id is not None:
                return _err(
                    "JOB_ALREADY_MANIFESTED",
                    f"This job is already cited by manifest {job.manifest_id}; pass that manifest_id "
                    f"to export a higher version.",
                    "job_id",
                )
            target_manifest_id = self._next_manifest_id()
            next_version = 1
            current = None
        else:
            current = self._manifest_current(manifest_id) if isinstance(manifest_id, str) else None
            if current is None:
                return _err("UNKNOWN_MANIFEST", "No mailing manifest has this manifest_id.", "manifest_id")
            if job.manifest_id is not None and job.manifest_id != manifest_id:
                return _err(
                    "JOB_ALREADY_MANIFESTED",
                    f"Job {job.job_id} is already cited by manifest {job.manifest_id}.",
                    "job_id",
                )
            target_manifest_id = manifest_id
            next_version = current.manifest_version + 1

        record = MailingManifest(
            manifest_key=f"{target_manifest_id}#v{next_version}",
            manifest_id=target_manifest_id,
            manifest_version=next_version,
            order_id=order.order_id,
            order_version=order.order_version,
            job_id=job.job_id,
            mailed_at=_utc_text(mailed_dt),
            envelope_serial_start=allocation.envelope_serial_start,
            envelope_serial_end=allocation.envelope_serial_end,
            ballots_mailed=order.total_ballots,
            spoiled_ballots=job.spoiled_ballots or 0,
            status="MAILED",
        )
        wire = self._manifest_wire(record)
        if current is not None and self._manifest_comparable(current) == self._manifest_comparable(record):
            return _err(
                "NO_MANIFEST_CHANGE",
                "The correction is identical to the current manifest version.",
                "manifest_id",
            )

        def mutate(state: MainModel) -> None:
            state.mailing_manifests[record.manifest_key] = record
            target = state.production_jobs[job.job_id]
            target.manifest_id = target_manifest_id
            target.status = "CLOSED"

        self._apply(mutate)
        return wire

    @tool
    def list_mailing_manifests(
        self,
        manifest_id: Optional[str] = None,
        job_id: Optional[str] = None,
        include_all_versions: bool = True,
    ) -> dict:
        """List exported mailing manifests with every stored wire field.

        Reads state without writing. Superseded versions stay readable; current_versions maps each
        returned manifest_id to its highest version, and stale_manifest_ids names current manifests
        whose cited job or order version no longer supports them.

        Args:
            manifest_id: Optional manifest business key filter.
            job_id: Optional cited job_id filter.
            include_all_versions: When true (default) every stored version is returned; when false
                only the highest manifest_version per manifest_id.

        Returns:
            {manifests: [...], current_versions: {manifest_id: version}, stale_manifest_ids: [...]}
            where each manifest is the exact stored wire record.
        """
        matched = []
        for row in self.config.mailing_manifests.values():
            if manifest_id is not None and row.manifest_id != manifest_id:
                continue
            if job_id is not None and row.job_id != job_id:
                continue
            matched.append(row)
        current: Dict[str, MailingManifest] = {}
        for row in matched:
            seen = current.get(row.manifest_id)
            if seen is None or row.manifest_version > seen.manifest_version:
                current[row.manifest_id] = row
        rows = sorted(matched, key=lambda row: (row.manifest_id, row.manifest_version))
        if not include_all_versions:
            rows = sorted(current.values(), key=lambda row: (row.manifest_id, row.manifest_version))
        stale = sorted(
            key for key, row in current.items() if self._manifest_stale_reason(row) is not None
        )
        return {
            "manifests": [self._manifest_wire(row) for row in rows],
            "current_versions": {
                key: row.manifest_version for key, row in sorted(current.items())
            },
            "stale_manifest_ids": stale,
        }

    @tool
    def export_mail_induction(
        self,
        manifest_id: str,
        manifest_version: int,
        induction_date: str,
        induction_id: Optional[str] = None,
    ) -> dict:
        """Export the mail induction handoff to PacificMailConsolidator.

        The cited manifest version must be the highest version for its manifest_id and must not be
        stale. The induction copies that version's order citation, serial range and mailed count;
        its America/Los_Angeles date may not precede the manifest mailed date nor be in the
        future. Omit induction_id for the first export of a manifest_id; once an induction_id
        exists for that manifest_id, pass it to export a higher induction_version.

        Args:
            manifest_id: Current manifest_id from export_mailing_manifest.
            manifest_version: Current manifest_version; must be the highest and not stale.
            induction_date: America/Los_Angeles induction date in YYYY-MM-DD format.
            induction_id: Optional existing induction_id to correct; omit to create the first
                induction for this manifest version.

        Returns:
            The flat wire payload (induction_id, induction_version, manifest_id,
            manifest_version, order_id, order_version, envelope serial range,
            ballots_inducted, induction_date, status INDUCTED) or an error envelope such as
            INDUCTION_BEFORE_MAILING, STALE_MANIFEST or MANIFEST_ALREADY_INDUCTED.
        """
        if not _is_int(manifest_version) or manifest_version < 1:
            return _err(
                "UNKNOWN_MANIFEST_VERSION",
                "manifest_version must be an integer >= 1.",
                "manifest_version",
            )
        manifest = self._find_manifest(manifest_id, manifest_version) if isinstance(manifest_id, str) else None
        if manifest is None:
            return _err(
                "UNKNOWN_MANIFEST_VERSION",
                "No mailing manifest has this manifest_id and manifest_version.",
                "manifest_version",
            )
        current_manifest = self._manifest_current(manifest.manifest_id)
        if current_manifest is None or current_manifest.manifest_version != manifest.manifest_version:
            return _err(
                "MANIFEST_VERSION_NOT_CURRENT",
                f"manifest_version {manifest.manifest_version} is superseded; cite the highest version "
                f"{current_manifest.manifest_version if current_manifest else 'unknown'}.",
                "manifest_version",
            )
        stale_reason = self._manifest_stale_reason(manifest)
        if stale_reason is not None:
            return _err(
                "STALE_MANIFEST",
                f"Manifest {manifest.manifest_id} v{manifest.manifest_version} cannot be inducted "
                f"because {stale_reason}; export a higher manifest version first.",
                "manifest_id",
            )
        try:
            local_date = _parse_local_date(induction_date)
        except (ValueError, TypeError):
            return _err(
                "INVALID_INDUCTION_DATE",
                "induction_date must be an America/Los_Angeles date in YYYY-MM-DD format.",
                "induction_date",
            )
        if local_date > self._now_local_date():
            return _err(
                "INDUCTION_DATE_IN_FUTURE",
                f"induction_date must not be after the current Pacific date "
                f"{self._now_local_date().isoformat()}.",
                "induction_date",
            )
        mailed_local = _pacific_date_of(_parse_instant(manifest.mailed_at))
        if local_date < mailed_local:
            return _err(
                "INDUCTION_BEFORE_MAILING",
                f"induction_date cannot precede the manifest mailed date "
                f"{mailed_local.isoformat()} in America/Los_Angeles.",
                "induction_date",
            )

        bound_id = self._induction_for_manifest(manifest.manifest_id)
        current_induction = None
        if induction_id is None:
            if bound_id is not None:
                return _err(
                    "MANIFEST_ALREADY_INDUCTED",
                    f"Manifest {manifest.manifest_id} is already cited by induction {bound_id}; pass "
                    f"that induction_id to export a higher induction_version.",
                    "induction_id",
                )
            target_induction_id = self._next_induction_id()
            next_version = 1
        else:
            current_induction = self._induction_current(induction_id) if isinstance(induction_id, str) else None
            if current_induction is None:
                return _err("UNKNOWN_INDUCTION", "No mail induction has this induction_id.", "induction_id")
            if current_induction.manifest_id != manifest.manifest_id:
                return _err(
                    "MANIFEST_ALREADY_INDUCTED",
                    f"Induction {induction_id} cites manifest {current_induction.manifest_id}; a "
                    f"correction must keep the cited manifest_id.",
                    "induction_id",
                )
            if bound_id is not None and bound_id != induction_id:
                return _err(
                    "MANIFEST_ALREADY_INDUCTED",
                    f"Manifest {manifest.manifest_id} is already cited by induction {bound_id}; a "
                    f"correction must reuse that induction_id.",
                    "induction_id",
                )
            target_induction_id = induction_id
            next_version = current_induction.induction_version + 1

        record = MailInduction(
            induction_key=f"{target_induction_id}#v{next_version}",
            induction_id=target_induction_id,
            induction_version=next_version,
            manifest_id=manifest.manifest_id,
            manifest_version=manifest.manifest_version,
            order_id=manifest.order_id,
            order_version=manifest.order_version,
            envelope_serial_start=manifest.envelope_serial_start,
            envelope_serial_end=manifest.envelope_serial_end,
            ballots_inducted=manifest.ballots_mailed,
            induction_date=induction_date,
            status="INDUCTED",
        )
        wire = self._induction_wire(record)
        if (
            current_induction is not None
            and self._induction_comparable(current_induction) == self._induction_comparable(record)
        ):
            return _err(
                "NO_INDUCTION_CHANGE",
                "The correction is identical to the current induction version.",
                "induction_id",
            )

        self._apply(lambda state: state.mail_inductions.__setitem__(record.induction_key, record))
        return wire

    @tool
    def list_mail_inductions(
        self,
        induction_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        include_all_versions: bool = True,
    ) -> dict:
        """List exported mail inductions with every stored wire field.

        Reads state without writing. Superseded versions stay readable; current_versions maps each
        returned induction_id to its highest version, and stale_induction_ids names current
        inductions whose cited manifest version is no longer current or has gone stale.

        Args:
            induction_id: Optional induction business key filter.
            manifest_id: Optional cited manifest_id filter.
            include_all_versions: When true (default) every stored version is returned; when false
                only the highest induction_version per induction_id.

        Returns:
            {inductions: [...], current_versions: {induction_id: version}, stale_induction_ids:
            [...]} where each induction is the exact stored wire record.
        """
        matched = []
        for row in self.config.mail_inductions.values():
            if induction_id is not None and row.induction_id != induction_id:
                continue
            if manifest_id is not None and row.manifest_id != manifest_id:
                continue
            matched.append(row)
        current: Dict[str, MailInduction] = {}
        for row in matched:
            seen = current.get(row.induction_id)
            if seen is None or row.induction_version > seen.induction_version:
                current[row.induction_id] = row
        rows = sorted(matched, key=lambda row: (row.induction_id, row.induction_version))
        if not include_all_versions:
            rows = sorted(current.values(), key=lambda row: (row.induction_id, row.induction_version))

        stale = []
        for key, row in sorted(current.items()):
            manifest = self._find_manifest(row.manifest_id, row.manifest_version)
            if manifest is None:
                stale.append(key)
                continue
            current_manifest = self._manifest_current(row.manifest_id)
            if current_manifest is None or current_manifest.manifest_version != row.manifest_version:
                stale.append(key)
                continue
            if self._manifest_stale_reason(manifest) is not None:
                stale.append(key)
        return {
            "inductions": [self._induction_wire(row) for row in rows],
            "current_versions": {
                key: row.induction_version for key, row in sorted(current.items())
            },
            "stale_induction_ids": stale,
        }

    @tool
    def list_reference_data(self) -> dict:
        """List the seeded reference rows used to validate orders and schedule jobs.

        Reads static reference data without writing: the jurisdiction, election, ballot style and
        press line codes every import and job citation must use.

        Returns:
            {jurisdictions: [...], elections: [...], ballot_styles: [...], production_lines: [...]}
            with jurisdiction JUR-MC-01, election ELE-2026-11, styles BS-NORTH, BS-SOUTH and
            BS-AT-LARGE, and active line LINE-MC-01.
        """
        return {
            "jurisdictions": [
                {
                    "jurisdiction_id": row.jurisdiction_id,
                    "name": row.name,
                    "state": row.state,
                    "time_zone": row.time_zone,
                }
                for _, row in sorted(self.config.jurisdictions.items())
            ],
            "elections": [
                {
                    "election_id": row.election_id,
                    "name": row.name,
                    "election_day": row.election_day,
                }
                for _, row in sorted(self.config.elections.items())
            ],
            "ballot_styles": [
                {"style_code": row.style_code, "name": row.name}
                for _, row in sorted(self.config.ballot_styles.items())
            ],
            "production_lines": [
                {
                    "line_id": row.line_id,
                    "name": row.name,
                    "kind": row.kind,
                    "active": row.active,
                }
                for _, row in sorted(self.config.production_lines.items())
            ],
        }


def advance(state: dict, new_time: str) -> dict:
    """Runtime time-advance hook; the press has no time-driven effects to apply."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


DATABASE_SCHEMA = [
    OrderStyleLine,
    BallotProductionOrder,
    ProductionJob,
    EnvelopeAllocation,
    MailingManifest,
    MailInduction,
    Jurisdiction,
    Election,
    BallotStyle,
    ProductionLine,
    MainModel,
]

TOOL_CLASS = CascadeBallotPress
