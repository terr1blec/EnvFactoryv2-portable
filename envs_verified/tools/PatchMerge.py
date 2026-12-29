"""PatchMerge: CodePatchBench's evidence-bound merge-approval desk.

The release manager of Halcyon Systems' Quote Platform registers the five peer
readbacks for CHG-2041 as immutable evidence references, runs a repeatable
read-only gate preflight against one exact 40-hex revision digest, and issues the
single apr-2041-NN merge approval that PatchRepo consumes. This member never
reads repository files, runs tests, computes lint findings or promotes a branch.
"""

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Fixed bench constants (shared opening facts)
# ---------------------------------------------------------------------------
TICKET_ID = "CHG-2041"
BRANCH = "main"
DECIDED_BY_ROLE = "release.manager"
BASE_DIGEST = "8e5a2f0c1d7b4a6f9e3c2d8b1f0a7c6e5d4b3a21"
DIGEST_R_2041_A = "3f9c1a7d5b2e6480c9d1b0a6f4e2d7c8b5a19034"
DIGEST_R_2041_B = "b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
WINDOW_END_INSTANT = "2026-07-21T18:00:00+00:00"

SLOT_ORDER = ["inventory_ref", "run_ref", "coverage_ref", "lint_ref", "log_ref"]
SLOT_KIND = {
    "inventory_ref": "inventory",
    "run_ref": "run",
    "coverage_ref": "coverage",
    "lint_ref": "lint",
    "log_ref": "log",
}
SLOT_SOURCE = {
    "inventory_ref": "patchtests",
    "run_ref": "patchrepo",
    "coverage_ref": "patchrepo",
    "lint_ref": "patchlint",
    "log_ref": "patchlogs",
}
KIND_SOURCE = {
    "inventory": "patchtests",
    "run": "patchrepo",
    "coverage": "patchrepo",
    "lint": "patchlint",
    "log": "patchlogs",
}
KIND_VERDICTS = {
    "inventory": ("approved", "rejected"),
    "run": ("verified", "partial", "incomplete_skipped", "failed"),
    "coverage": ("verified", "incomplete"),
    "lint": ("clean", "open_findings"),
    "log": ("intact", "broken"),
}
KINDS = ("inventory", "run", "coverage", "lint", "log")
SOURCE_MEMBERS = ("patchtests", "patchrepo", "patchlint", "patchlogs")
VERDICTS = (
    "approved",
    "rejected",
    "verified",
    "partial",
    "incomplete_skipped",
    "failed",
    "incomplete",
    "clean",
    "open_findings",
    "intact",
    "broken",
)
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_APPROVAL_ID = re.compile(r"^apr-2041-(\d+)$")

AttributeValue = Union[str, int, float, bool, List[str], Dict[str, int]]

# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class RunTotals(BaseModel):
    """pytest totals reported by a run manifest."""

    collected: int = Field(ge=0)
    passed: int = Field(ge=0)
    skipped: int = Field(ge=0)
    failed: int = Field(ge=0)


class GateSlot(BaseModel):
    """One fixed pass predicate of the CHG-2041 gate catalog."""

    slot: str
    kind: Literal["inventory", "run", "coverage", "lint", "log"]
    source_member: Literal["patchtests", "patchrepo", "patchlint", "patchlogs"]
    required_verdict: str
    required_count: Optional[int] = None
    observed_count: Optional[int] = None
    must_be_empty: List[str] = Field(default_factory=list)
    required_mode: Optional[str] = None
    totals: Optional[RunTotals] = None
    node_count: Optional[int] = None
    changed_lines_covered_equals_total: bool = False
    policy_id: Optional[str] = None
    finding_count: Optional[int] = None
    chain_state: Optional[str] = None
    min_line_count: Optional[int] = None


class MergeGateCatalog(BaseModel):
    """Static, non-editable pass predicates for one ticket."""

    ticket_id: str
    branch: str
    accepted_inventory_id: str
    accepted_policy_id: str
    coverage_min_changed_lines: Dict[str, int]
    slots: List[GateSlot]


class EvidenceAttributes(BaseModel):
    """Kind-scoped gate attributes copied from a producer readback."""

    inventory_id: Optional[str] = None
    required_count: Optional[int] = None
    observed_count: Optional[int] = None
    missing: List[str] = Field(default_factory=list)
    extra: List[str] = Field(default_factory=list)
    skipped: List[str] = Field(default_factory=list)
    reason_code: Optional[str] = None
    run_id: Optional[str] = None
    mode: Optional[Literal["full", "selected"]] = None
    totals: Optional[RunTotals] = None
    node_count: Optional[int] = None
    statements: Optional[int] = None
    covered: Optional[int] = None
    ratio: Optional[float] = None
    changed_lines_covered: Optional[int] = None
    changed_lines_total: Optional[int] = None
    policy_id: Optional[str] = None
    finding_count: Optional[int] = None
    line_count: Optional[int] = None
    chain_state: Optional[str] = None


class EvidenceReference(BaseModel):
    """Immutable local ingestion of one producer readback."""

    ref_id: str
    kind: Literal["inventory", "run", "coverage", "lint", "log"]
    source_member: Literal["patchtests", "patchrepo", "patchlint", "patchlogs"]
    ticket_id: str
    revision_digest: str
    verdict: Literal[
        "approved",
        "rejected",
        "verified",
        "partial",
        "incomplete_skipped",
        "failed",
        "incomplete",
        "clean",
        "open_findings",
        "intact",
        "broken",
    ]
    attributes: EvidenceAttributes
    registered_at: str
    content_fingerprint: str


class GateSlotSnapshot(BaseModel):
    """Frozen record of the values judged for one slot of an approval."""

    ref_id: str
    status: str
    verdict: str
    inventory_id: Optional[str] = None
    required_count: Optional[int] = None
    observed_count: Optional[int] = None
    mode: Optional[str] = None
    totals: Optional[RunTotals] = None
    node_count: Optional[int] = None
    changed_lines_covered: Optional[int] = None
    changed_lines_total: Optional[int] = None
    policy_id: Optional[str] = None
    finding_count: Optional[int] = None
    line_count: Optional[int] = None
    chain_state: Optional[str] = None


class MergeApproval(BaseModel):
    """The single consumable decision for a ticket and exact revision digest."""

    approval_id: str
    ticket_id: str
    branch: str
    revision_digest: str
    decision: Literal["approved"]
    evidence_refs: List[str]
    decided_at: str
    decided_by_role: str
    gate_snapshot: Dict[str, GateSlotSnapshot]


def _default_catalogs() -> Dict[str, MergeGateCatalog]:
    """Seed the fixed CHG-2041 gate catalog."""
    return {
        TICKET_ID: MergeGateCatalog(
            ticket_id=TICKET_ID,
            branch=BRANCH,
            accepted_inventory_id="inv-2041-v1",
            accepted_policy_id="lint-policy-v3",
            coverage_min_changed_lines={DIGEST_R_2041_A: 18, DIGEST_R_2041_B: 34},
            slots=[
                GateSlot(
                    slot="inventory_ref",
                    kind="inventory",
                    source_member="patchtests",
                    required_verdict="approved",
                    required_count=6,
                    observed_count=6,
                    must_be_empty=["missing", "extra", "skipped"],
                ),
                GateSlot(
                    slot="run_ref",
                    kind="run",
                    source_member="patchrepo",
                    required_verdict="verified",
                    required_mode="full",
                    totals=RunTotals(collected=6, passed=6, skipped=0, failed=0),
                    node_count=6,
                ),
                GateSlot(
                    slot="coverage_ref",
                    kind="coverage",
                    source_member="patchrepo",
                    required_verdict="verified",
                    changed_lines_covered_equals_total=True,
                ),
                GateSlot(
                    slot="lint_ref",
                    kind="lint",
                    source_member="patchlint",
                    required_verdict="clean",
                    policy_id="lint-policy-v3",
                    finding_count=0,
                ),
                GateSlot(
                    slot="log_ref",
                    kind="log",
                    source_member="patchlogs",
                    required_verdict="intact",
                    chain_state="intact",
                    min_line_count=1,
                ),
            ],
        )
    }


class PatchMergeState(BaseModel):
    """Complete PatchMerge store: static catalog, evidence refs, approvals."""

    current_time: str = OPENING_INSTANT
    approval_seq: int = Field(default=0, ge=0)
    gate_catalogs: Dict[str, MergeGateCatalog] = Field(default_factory=_default_catalogs)
    evidence: Dict[str, EvidenceReference] = Field(default_factory=dict)
    approvals: Dict[str, MergeApproval] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": ["/gate_catalogs"],
    "advance": [],
    "protected": [
        "/approvals/*/decision",
        "/approvals/*/revision_digest",
        "/evidence/*/revision_digest",
        "/evidence/*/content_fingerprint",
    ],
    "collections": {
        "/evidence": {"key": "ref_id"},
        "/approvals": {
            "key": "approval_id",
            "counter": "/approval_seq",
            "counter_prefix": "apr-2041-",
            "counter_offset": 0,
            "counter_pattern": r"^apr-2041-(\d{2,})$",
        },
    },
}


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return (isinstance(value, int) or isinstance(value, float)) and not isinstance(value, bool)


def _parse_instant(value: object):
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
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _window_bounds():
    return _parse_instant(OPENING_INSTANT), _parse_instant(WINDOW_END_INSTANT)


def _fingerprint(payload: dict) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _attribute_spec(kind: str) -> Dict[str, str]:
    if kind == "inventory":
        return {
            "inventory_id": "str",
            "required_count": "int",
            "observed_count": "int",
            "missing": "strlist",
            "extra": "strlist",
            "skipped": "strlist",
            "reason_code": "str",
        }
    if kind == "run":
        return {
            "run_id": "str",
            "mode": "mode",
            "inventory_id": "str",
            "totals": "totals",
            "node_count": "int",
        }
    if kind == "coverage":
        return {
            "statements": "int",
            "covered": "int",
            "ratio": "ratio",
            "changed_lines_covered": "int",
            "changed_lines_total": "int",
        }
    if kind == "lint":
        return {"policy_id": "str", "finding_count": "int"}
    return {"run_id": "str", "line_count": "int", "chain_state": "str"}


def _build_attributes(kind: str, raw: object):
    """Validate a raw attributes object for one kind; return (model, error)."""
    if not isinstance(raw, dict):
        return None, _err("invalid_evidence", "attributes must be a JSON object", "attributes")
    spec = _attribute_spec(kind)
    given = set(raw.keys())
    expected = set(spec.keys())
    if given != expected:
        parts = []
        missing = sorted(expected - given)
        extra = sorted(given - expected)
        if missing:
            parts.append("missing " + ", ".join(missing))
        if extra:
            parts.append("unexpected " + ", ".join(extra))
        return None, _err(
            "invalid_evidence",
            "attributes for kind " + kind + " must carry exactly " + ", ".join(sorted(expected))
            + " (" + "; ".join(parts) + ")",
            "attributes",
        )
    values: Dict[str, object] = {}
    for key, rule in spec.items():
        value = raw[key]
        if rule == "str":
            if not isinstance(value, str):
                return None, _err(
                    "invalid_evidence", f"attributes.{key} must be a string", f"attributes.{key}"
                )
            values[key] = value
        elif rule == "int":
            if not _is_int(value) or value < 0:
                return None, _err(
                    "invalid_evidence",
                    f"attributes.{key} must be a non-negative integer",
                    f"attributes.{key}",
                )
            values[key] = value
        elif rule == "strlist":
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                return None, _err(
                    "invalid_evidence",
                    f"attributes.{key} must be a list of node-id strings",
                    f"attributes.{key}",
                )
            values[key] = list(value)
        elif rule == "mode":
            if value not in ("full", "selected") or not isinstance(value, str):
                return None, _err(
                    "invalid_evidence",
                    "attributes.mode must be full or selected",
                    "attributes.mode",
                )
            values[key] = value
        elif rule == "ratio":
            if not _is_number(value):
                return None, _err(
                    "invalid_evidence",
                    "attributes.ratio must be a decimal fraction between 0.0 and 1.0",
                    "attributes.ratio",
                )
            number = float(value)
            if not math.isfinite(number) or number < 0.0 or number > 1.0:
                return None, _err(
                    "invalid_evidence",
                    "attributes.ratio must be a decimal fraction between 0.0 and 1.0",
                    "attributes.ratio",
                )
            values[key] = number
        elif rule == "totals":
            if not isinstance(value, dict):
                return None, _err(
                    "invalid_evidence", "attributes.totals must be a JSON object", "attributes.totals"
                )
            if set(value.keys()) != {"collected", "passed", "skipped", "failed"}:
                return None, _err(
                    "invalid_evidence",
                    "attributes.totals must carry exactly collected, passed, skipped and failed",
                    "attributes.totals",
                )
            totals = {}
            for name in ("collected", "passed", "skipped", "failed"):
                count = value[name]
                if not _is_int(count) or count < 0:
                    return None, _err(
                        "invalid_evidence",
                        f"attributes.totals.{name} must be a non-negative integer",
                        f"attributes.totals.{name}",
                    )
                totals[name] = count
            values[key] = RunTotals(**totals)
    return EvidenceAttributes(**values), None


def _attr_out(row: EvidenceReference) -> dict:
    a = row.attributes
    if row.kind == "inventory":
        return {
            "inventory_id": a.inventory_id,
            "required_count": a.required_count,
            "observed_count": a.observed_count,
            "missing": list(a.missing),
            "extra": list(a.extra),
            "skipped": list(a.skipped),
            "reason_code": a.reason_code,
        }
    if row.kind == "run":
        return {
            "run_id": a.run_id,
            "mode": a.mode,
            "inventory_id": a.inventory_id,
            "totals": a.totals.model_dump() if a.totals is not None else None,
            "node_count": a.node_count,
        }
    if row.kind == "coverage":
        return {
            "statements": a.statements,
            "covered": a.covered,
            "ratio": a.ratio,
            "changed_lines_covered": a.changed_lines_covered,
            "changed_lines_total": a.changed_lines_total,
        }
    if row.kind == "lint":
        return {"policy_id": a.policy_id, "finding_count": a.finding_count}
    return {"run_id": a.run_id, "line_count": a.line_count, "chain_state": a.chain_state}


def _evidence_out(row: EvidenceReference) -> dict:
    return {
        "ref_id": row.ref_id,
        "kind": row.kind,
        "source_member": row.source_member,
        "ticket_id": row.ticket_id,
        "revision_digest": row.revision_digest,
        "verdict": row.verdict,
        "attributes": _attr_out(row),
        "registered_at": row.registered_at,
        "content_fingerprint": row.content_fingerprint,
    }


def _approval_out(row: MergeApproval) -> dict:
    snapshot = {
        slot: snap.model_dump(exclude_none=True) for slot, snap in row.gate_snapshot.items()
    }
    return {
        "approval_id": row.approval_id,
        "ticket_id": row.ticket_id,
        "branch": row.branch,
        "revision_digest": row.revision_digest,
        "decision": row.decision,
        "evidence_refs": list(row.evidence_refs),
        "decided_at": row.decided_at,
        "decided_by_role": row.decided_by_role,
        "gate_snapshot": snapshot,
    }


# ---------------------------------------------------------------------------
# Authoring hook
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authors of this store."""
    catalogs = after.get("gate_catalogs") or {}
    if TICKET_ID not in catalogs:
        raise ValueError(
            "gate_catalogs must retain the seeded CHG-2041 catalog; accepted values: any map "
            "that still contains the key CHG-2041"
        )
    evidence = after.get("evidence") or {}
    for key, row in evidence.items():
        if row.get("ref_id") != key:
            raise ValueError(
                f"evidence row stored under {key!r} declares ref_id {row.get('ref_id')!r}; "
                "accepted value: the ref_id equal to its own key"
            )
        digest = row.get("revision_digest") or ""
        if not _HEX40.match(digest):
            raise ValueError(
                f"evidence {key} revision_digest {digest!r} is not 40 lowercase hex; "
                "accepted value: the producer's exact 40-hex revision digest"
            )
        if row.get("kind") and row.get("source_member") != KIND_SOURCE.get(row.get("kind")):
            raise ValueError(
                f"evidence {key} pairs kind {row.get('kind')!r} with source_member "
                f"{row.get('source_member')!r}; accepted value: {KIND_SOURCE.get(row.get('kind'))!r}"
            )
    approvals = after.get("approvals") or {}
    highest = 0
    for key, row in approvals.items():
        if row.get("approval_id") != key:
            raise ValueError(
                f"approval stored under {key!r} declares approval_id {row.get('approval_id')!r}; "
                "accepted value: the approval_id equal to its own key"
            )
        refs = row.get("evidence_refs") or []
        if len(refs) != 5:
            raise ValueError(
                f"approval {key} cites {len(refs)} evidence refs; accepted value: exactly five in "
                "slot order inventory, run, coverage, lint, log"
            )
        for ref in refs:
            cited = evidence.get(ref)
            if cited is None:
                raise ValueError(
                    f"approval {key} cites evidence {ref!r} that is not registered; accepted value: "
                    "a ref_id present in /evidence"
                )
            if cited.get("revision_digest") != row.get("revision_digest"):
                raise ValueError(
                    f"approval {key} at digest {row.get('revision_digest')} cites evidence {ref} at "
                    f"digest {cited.get('revision_digest')}; accepted value: every cited ref bound to "
                    "the approval digest"
                )
        found = _APPROVAL_ID.match(key)
        if found:
            highest = max(highest, int(found.group(1)))
    seq = after.get("approval_seq", 0)
    if not _is_int(seq) or seq < highest:
        raise ValueError(
            f"approval_seq {seq!r} is behind the highest issued approval number {highest}; "
            f"accepted value: an integer of at least {highest}"
        )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PatchMerge:
    """Evidence-bound merge-approval desk for ticket CHG-2041."""

    def __init__(self, config: dict):
        self.config = PatchMergeState(**config)

    # -- private helpers ---------------------------------------------------
    def _slot_def(self, catalog: Optional[MergeGateCatalog], slot: str) -> Optional[GateSlot]:
        if catalog is None:
            return None
        for definition in catalog.slots:
            if definition.slot == slot:
                return definition
        return None

    def _evidence_map(self, evidence: object):
        if not isinstance(evidence, dict):
            return None, _err(
                "invalid_evidence",
                "evidence must be a JSON object with the five gate slots",
                "evidence",
            )
        given = set(evidence.keys())
        expected = set(SLOT_ORDER)
        if given != expected:
            parts = []
            missing = [slot for slot in SLOT_ORDER if slot not in given]
            extra = sorted(given - expected)
            if missing:
                parts.append("missing " + ", ".join(missing))
            if extra:
                parts.append("unexpected " + ", ".join(extra))
            return None, _err(
                "invalid_evidence",
                "evidence must contain exactly inventory_ref, run_ref, coverage_ref, lint_ref and "
                "log_ref (" + "; ".join(parts) + ")",
                "evidence",
            )
        for slot in SLOT_ORDER:
            value = evidence[slot]
            if not isinstance(value, str) or not value.strip():
                return None, _err(
                    "invalid_evidence",
                    f"evidence.{slot} must be a non-empty reference id string",
                    f"evidence.{slot}",
                )
        return {slot: evidence[slot] for slot in SLOT_ORDER}, None

    def _resolve_slots(self, revision_digest: str, evidence_map: Dict[str, str]) -> List[dict]:
        catalog = self.config.gate_catalogs.get(TICKET_ID)
        resolved = []
        for slot in SLOT_ORDER:
            ref_id = evidence_map[slot]
            row = self.config.evidence.get(ref_id)
            if row is None:
                resolved.append(
                    {
                        "slot": slot,
                        "ref_id": ref_id,
                        "status": "missing",
                        "reason_code": "missing_evidence",
                        "row": None,
                    }
                )
                continue
            if row.kind != SLOT_KIND[slot]:
                resolved.append(
                    {
                        "slot": slot,
                        "ref_id": ref_id,
                        "status": "wrong_kind",
                        "reason_code": "wrong_kind",
                        "row": None,
                    }
                )
                continue
            if row.revision_digest != revision_digest:
                resolved.append(
                    {
                        "slot": slot,
                        "ref_id": ref_id,
                        "status": "stale",
                        "reason_code": "digest_mismatch",
                        "row": None,
                    }
                )
                continue
            code = self._gate_code(slot, row, catalog, revision_digest)
            if code is None:
                resolved.append(
                    {
                        "slot": slot,
                        "ref_id": ref_id,
                        "status": "ok",
                        "reason_code": None,
                        "row": row,
                    }
                )
            else:
                resolved.append(
                    {
                        "slot": slot,
                        "ref_id": ref_id,
                        "status": "not_ready",
                        "reason_code": code,
                        "row": None,
                    }
                )
        return resolved

    def _gate_code(
        self,
        slot: str,
        row: EvidenceReference,
        catalog: Optional[MergeGateCatalog],
        revision_digest: str,
    ) -> Optional[str]:
        attrs = row.attributes
        definition = self._slot_def(catalog, slot)
        accepted_inventory = catalog.accepted_inventory_id if catalog else "inv-2041-v1"
        accepted_policy = catalog.accepted_policy_id if catalog else "lint-policy-v3"
        if slot == "inventory_ref":
            if attrs.inventory_id != accepted_inventory:
                return "inventory_mismatch"
            if row.verdict != "approved":
                return "inventory_not_approved"
            required = (
                definition.required_count
                if definition is not None and definition.required_count is not None
                else 6
            )
            observed = (
                definition.observed_count
                if definition is not None and definition.observed_count is not None
                else 6
            )
            if attrs.required_count != required or attrs.observed_count != observed:
                return "inventory_not_approved"
            if attrs.missing or attrs.extra or attrs.skipped:
                return "inventory_not_approved"
            return None
        if slot == "run_ref":
            if attrs.mode != "full" or attrs.totals is None:
                return "partial_run"
            if row.verdict == "failed" or attrs.totals.failed > 0:
                return "run_failed"
            if row.verdict == "incomplete_skipped" or attrs.totals.skipped > 0:
                return "required_case_skipped"
            if row.verdict != "verified":
                return "partial_run"
            if (
                attrs.totals.collected != 6
                or attrs.totals.passed != 6
                or attrs.totals.skipped != 0
                or attrs.totals.failed != 0
                or attrs.node_count != 6
                or attrs.totals.collected != attrs.node_count
            ):
                return "partial_run"
            return None
        if slot == "coverage_ref":
            if row.verdict != "verified":
                return "coverage_incomplete"
            if attrs.changed_lines_covered is None or attrs.changed_lines_total is None:
                return "coverage_incomplete"
            if attrs.changed_lines_covered != attrs.changed_lines_total:
                return "coverage_incomplete"
            minimum = 1
            if catalog is not None:
                minimum = catalog.coverage_min_changed_lines.get(revision_digest, 1)
            if attrs.changed_lines_total < minimum:
                return "coverage_incomplete"
            return None
        if slot == "lint_ref":
            if row.verdict != "clean" or attrs.finding_count != 0:
                return "lint_open_findings"
            if attrs.policy_id != accepted_policy:
                return "policy_mismatch"
            return None
        if attrs.chain_state != "intact" or row.verdict != "intact":
            return "log_chain_not_intact"
        if attrs.line_count is None or attrs.line_count < 1:
            return "log_chain_not_intact"
        return None

    def _snapshot(self, slot: str, row: EvidenceReference) -> GateSlotSnapshot:
        attrs = row.attributes
        snap = GateSlotSnapshot(ref_id=row.ref_id, status="ok", verdict=row.verdict)
        if slot == "inventory_ref":
            snap.inventory_id = attrs.inventory_id
            snap.required_count = attrs.required_count
            snap.observed_count = attrs.observed_count
        elif slot == "run_ref":
            snap.mode = attrs.mode
            snap.totals = attrs.totals
            snap.node_count = attrs.node_count
        elif slot == "coverage_ref":
            snap.changed_lines_covered = attrs.changed_lines_covered
            snap.changed_lines_total = attrs.changed_lines_total
        elif slot == "lint_ref":
            snap.policy_id = attrs.policy_id
            snap.finding_count = attrs.finding_count
        else:
            snap.line_count = attrs.line_count
            snap.chain_state = attrs.chain_state
        return snap

    def _next_approval_number(self) -> int:
        number = self.config.approval_seq
        while True:
            number += 1
            candidate = f"apr-2041-{number:02d}"
            if candidate not in self.config.approvals:
                return number

    def _active_approval(self, ticket_id: str, revision_digest: str) -> Optional[MergeApproval]:
        for approval in sorted(self.config.approvals.values(), key=lambda row: row.approval_id):
            if approval.ticket_id == ticket_id and approval.revision_digest == revision_digest:
                return approval
        return None

    def _slot_report(self, resolved: List[dict]) -> List[dict]:
        return [
            {
                "slot": item["slot"],
                "ref_id": item["ref_id"],
                "status": item["status"],
                "reason_code": item["reason_code"],
            }
            for item in resolved
        ]

    def _blockers(self, resolved: List[dict]) -> List[str]:
        return [
            item["slot"] + ": " + str(item["reason_code"])
            for item in resolved
            if item["status"] != "ok"
        ]

    def _check_decision_inputs(self, ticket_id: object, revision_digest: object, evidence: object):
        if not isinstance(ticket_id, str) or not ticket_id:
            return None, None, _err(
                "invalid_evidence", "ticket_id must be the join string CHG-2041", "ticket_id"
            )
        if ticket_id != TICKET_ID:
            return None, None, _err(
                "invalid_evidence",
                "ticket_id " + ticket_id + " has no gate catalog here; accepted value: " + TICKET_ID,
                "ticket_id",
            )
        if not isinstance(revision_digest, str) or not _HEX40.match(revision_digest):
            return None, None, _err(
                "invalid_evidence",
                "revision_digest must be 40 lowercase hex characters",
                "revision_digest",
            )
        slots, problem = self._evidence_map(evidence)
        if problem is not None:
            return None, None, problem
        return revision_digest, slots, None

    # -- evidence intake ---------------------------------------------------
    @tool
    def ingest_evidence(
        self,
        source_member: str,
        kind: str,
        ref_id: str,
        ticket_id: str,
        revision_digest: str,
        verdict: str,
        attributes: Dict[str, AttributeValue],
        registered_at: str,
    ) -> dict:
        """Register one producer readback as an immutable evidence reference.

        The producer ids are opaque join strings; this desk stores the readback it is
        given and never fetches a peer store. A repeat of the same ref_id with the same
        payload returns the stored row unchanged; the same ref_id with a different
        digest, verdict or attributes is refused, so a relabelled or mutated peer record
        is detectable. Ingesting evidence never creates an approval.

        Args:
            source_member: Producer member: patchtests (inventory), patchrepo (run,
                coverage), patchlint (lint) or patchlogs (log).
            kind: Evidence kind: inventory, run, coverage, lint or log.
            ref_id: Producer-owned reference id, e.g. inv-2041-v1, run-2041-003,
                cov-2041-003, lint-2041-b or log-2041-003; later cited in evidence_refs.
            ticket_id: Exact ticket join; CHG-2041.
            revision_digest: Lowercase 40-hex revision digest the readback is bound to,
                e.g. b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14.
            verdict: Kind-scoped verdict: inventory approved|rejected; run verified|
                partial|incomplete_skipped|failed; coverage verified|incomplete; lint
                clean|open_findings; log intact|broken.
            attributes: Kind-scoped attributes with exact keys. inventory:
                inventory_id, required_count, observed_count, missing, extra, skipped,
                reason_code. run: run_id, mode (full|selected), inventory_id, totals
                {collected, passed, skipped, failed}, node_count. coverage: statements,
                covered, ratio (0.0-1.0), changed_lines_covered, changed_lines_total.
                lint: policy_id, finding_count. log: run_id, line_count, chain_state.
            registered_at: ISO-8601 UTC event time inside 2026-07-20T14:00:00Z ..
                2026-07-21T18:00:00Z.

        Returns:
            The stored reference with ref_id, kind, source_member, ticket_id,
            revision_digest, verdict, attributes, registered_at and
            content_fingerprint, or an error with code invalid_evidence, evidence_conflict
            or invalid_time.
        """
        if not isinstance(kind, str) or kind not in KINDS:
            return _err(
                "invalid_evidence",
                "kind must be one of inventory, run, coverage, lint or log",
                "kind",
            )
        if not isinstance(source_member, str) or source_member not in SOURCE_MEMBERS:
            return _err(
                "invalid_evidence",
                "source_member must be one of patchtests, patchrepo, patchlint or patchlogs",
                "source_member",
            )
        expected_source = KIND_SOURCE[kind]
        if source_member != expected_source:
            return _err(
                "invalid_evidence",
                "kind " + kind + " is produced by " + expected_source
                + ", not " + source_member,
                "source_member",
            )
        if not isinstance(ref_id, str) or not ref_id.strip():
            return _err(
                "invalid_evidence",
                "ref_id must be the producer's non-empty reference id string",
                "ref_id",
            )
        if not isinstance(ticket_id, str) or ticket_id != TICKET_ID:
            return _err(
                "invalid_evidence",
                "ticket_id must be " + TICKET_ID + " for this bench",
                "ticket_id",
            )
        if not isinstance(revision_digest, str) or not _HEX40.match(revision_digest):
            return _err(
                "invalid_evidence",
                "revision_digest must be 40 lowercase hex characters",
                "revision_digest",
            )
        if not isinstance(verdict, str) or verdict not in KIND_VERDICTS[kind]:
            return _err(
                "invalid_evidence",
                "verdict for kind " + kind + " must be one of "
                + ", ".join(KIND_VERDICTS[kind]),
                "verdict",
            )
        built, problem = _build_attributes(kind, attributes)
        if problem is not None:
            return problem
        instant = _parse_instant(registered_at)
        if instant is None:
            return _err(
                "invalid_time",
                "registered_at must be an ISO-8601 UTC timestamp such as 2026-07-20T15:10:00Z",
                "registered_at",
            )
        start, end = _window_bounds()
        if instant < start or instant > end:
            return _err(
                "invalid_time",
                "registered_at " + registered_at + " is outside the merge window "
                "2026-07-20T14:00:00Z .. 2026-07-21T18:00:00Z",
                "registered_at",
            )
        payload = {
            "ref_id": ref_id,
            "kind": kind,
            "source_member": source_member,
            "ticket_id": ticket_id,
            "revision_digest": revision_digest,
            "verdict": verdict,
            "attributes": built.model_dump(exclude_none=True),
        }
        fingerprint = _fingerprint(payload)
        existing = self.config.evidence.get(ref_id)
        if existing is not None:
            if existing.content_fingerprint == fingerprint:
                return _evidence_out(existing)
            return _err(
                "evidence_conflict",
                "ref_id " + ref_id + " is already registered at digest "
                + existing.revision_digest + " with verdict " + existing.verdict
                + "; a new readback needs its own ref_id",
                "ref_id",
            )
        row = EvidenceReference(
            ref_id=ref_id,
            kind=kind,
            source_member=source_member,
            ticket_id=ticket_id,
            revision_digest=revision_digest,
            verdict=verdict,
            attributes=built,
            registered_at=registered_at,
            content_fingerprint=fingerprint,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.evidence[ref_id] = row
        candidate = PatchMergeState.model_validate(candidate.model_dump())
        self.config = candidate
        return _evidence_out(self.config.evidence[ref_id])

    @tool
    def list_evidence(
        self,
        revision_digest: Optional[str] = None,
        kind: Optional[str] = None,
        ref_id: Optional[str] = None,
        ticket_id: Optional[str] = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict:
        """List registered evidence references with bounded pagination.

        Pure read: repeating it never registers evidence or allocates an approval id.
        Filters are combined with AND and rows are ordered by registered_at then ref_id.
        A digest with nothing registered, such as base digest
        8e5a2f0c1d7b4a6f9e3c2d8b1f0a7c6e5d4b3a21, returns an empty page.

        Args:
            revision_digest: Optional exact 40-hex digest filter.
            kind: Optional kind filter: inventory, run, coverage, lint or log.
            ref_id: Optional exact producer reference id filter, used as the readback
                after ingestion.
            ticket_id: Optional exact ticket filter; CHG-2041 for this bench.
            offset: Zero-based result offset, >= 0. Default 0.
            limit: Page size 1..50. Default 50.

        Returns:
            items (full reference rows), next_offset (int or null), truncated (bool) and
            total matching count. Pass next_offset back as offset to read the next page.
        """
        if not _is_int(offset) or offset < 0:
            return _err("invalid_pagination", "offset must be an integer >= 0", "offset")
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _err(
                "invalid_pagination", "limit must be an integer between 1 and 50", "limit"
            )
        if revision_digest is not None and (
            not isinstance(revision_digest, str) or not _HEX40.match(revision_digest)
        ):
            return _err(
                "invalid_evidence",
                "revision_digest filter must be 40 lowercase hex characters",
                "revision_digest",
            )
        if kind is not None and (not isinstance(kind, str) or kind not in KINDS):
            return _err(
                "invalid_evidence",
                "kind filter must be one of inventory, run, coverage, lint or log",
                "kind",
            )
        for name, value in (("ref_id", ref_id), ("ticket_id", ticket_id)):
            if value is not None and not isinstance(value, str):
                return _err("invalid_evidence", name + " filter must be a string", name)
        matches = []
        for row in self.config.evidence.values():
            if revision_digest is not None and row.revision_digest != revision_digest:
                continue
            if kind is not None and row.kind != kind:
                continue
            if ref_id is not None and row.ref_id != ref_id:
                continue
            if ticket_id is not None and row.ticket_id != ticket_id:
                continue
            matches.append(row)

        def sort_key(row: EvidenceReference):
            instant = _parse_instant(row.registered_at)
            return (instant.isoformat() if instant is not None else "", row.ref_id)

        matches.sort(key=sort_key)
        total = len(matches)
        page = matches[offset : offset + limit]
        end = offset + len(page)
        next_offset = end if end < total else None
        return {
            "items": [_evidence_out(row) for row in page],
            "next_offset": next_offset,
            "truncated": next_offset is not None,
            "total": total,
        }

    # -- fixed gate catalog and decisions ---------------------------------
    @tool
    def get_gate_catalog(self) -> dict:
        """Read the fixed CHG-2041 gate catalog.

        Pure read with no state change. The catalog has no write path: a successor
        inventory id or a different lint policy cannot be approved by this member.

        Returns:
            ticket_id, branch main, accepted_inventory_id, accepted_policy_id,
            coverage_min_changed_lines keyed by revision digest, and the five slot
            definitions with required kind, source_member, verdict and thresholds.
        """
        catalog = self.config.gate_catalogs.get(TICKET_ID)
        if catalog is None:
            return _err(
                "invalid_evidence",
                "the CHG-2041 gate catalog is missing from this store",
                "ticket_id",
            )
        return {
            "ticket_id": catalog.ticket_id,
            "branch": catalog.branch,
            "accepted_inventory_id": catalog.accepted_inventory_id,
            "accepted_policy_id": catalog.accepted_policy_id,
            "coverage_min_changed_lines": dict(catalog.coverage_min_changed_lines),
            "slots": [definition.model_dump(exclude_none=True) for definition in catalog.slots],
        }

    @tool
    def preflight_merge(
        self,
        ticket_id: str,
        revision_digest: str,
        evidence: Dict[str, str],
    ) -> dict:
        """Run the read-only CHG-2041 gate catalog over the five named evidence refs.

        Pure read, repeatable and independent of whether an approval exists. Every ref is
        resolved against this store, so a caller assertion never substitutes for a stored
        verdict; a ref bound to another digest makes its slot stale and the decision
        blocked, no matter how good its own verdict is.

        Args:
            ticket_id: Exact ticket join; CHG-2041.
            revision_digest: Lowercase 40-hex candidate digest being proposed for main.
            evidence: Object with exactly five string refs: inventory_ref, run_ref,
                coverage_ref, lint_ref, log_ref. Canonical values are inv-2041-v1,
                run-2041-003, cov-2041-003, lint-2041-b and log-2041-003.

        Returns:
            decision approved or blocked, slots with slot, ref_id, status (ok, missing,
            stale, not_ready, wrong_kind) and reason_code, plus blockers for each non-ok
            slot. Nothing is written.
        """
        revision, slots, problem = self._check_decision_inputs(
            ticket_id, revision_digest, evidence
        )
        if problem is not None:
            return problem
        resolved = self._resolve_slots(revision, slots)
        blockers = self._blockers(resolved)
        return {
            "ticket_id": ticket_id,
            "revision_digest": revision,
            "decision": "blocked" if blockers else "approved",
            "slots": self._slot_report(resolved),
            "blockers": blockers,
        }

    @tool
    def issue_approval(
        self,
        ticket_id: str,
        revision_digest: str,
        evidence: Dict[str, str],
        decided_at: str,
    ) -> dict:
        """Issue the digest-bound CHG-2041 merge approval only when every gate passes.

        The five refs are resolved and judged exactly as in preflight_merge, reading the
        stored verdicts and attributes rather than any caller assertion. A failing gate
        returns the completed blocked outcome with approval_id null and written false and
        changes nothing, so no approval id is consumed. The returned approval is the
        record PatchRepo consumes with the same digest to promote main; this tool does not
        update PatchRepo.

        Args:
            ticket_id: Exact ticket join; CHG-2041.
            revision_digest: Lowercase 40-hex candidate digest the approval authorizes;
                every cited ref must be bound to it.
            evidence: Object with exactly five string refs: inventory_ref, run_ref,
                coverage_ref, lint_ref, log_ref. Canonical values are inv-2041-v1,
                run-2041-003, cov-2041-003, lint-2041-b and log-2041-003.
            decided_at: ISO-8601 UTC decision time inside 2026-07-20T14:00:00Z ..
                2026-07-21T18:00:00Z and not before any cited evidence registered_at;
                canonical value 2026-07-20T15:40:00Z.

        Returns:
            The stored approval apr-2041-NN with decision, evidence_refs, decided_at and
            gate_snapshot, or a blocked outcome, or an error with code
            active_approval_exists, evidence_not_yet_available or outside_merge_window.
        """
        revision, slots, problem = self._check_decision_inputs(
            ticket_id, revision_digest, evidence
        )
        if problem is not None:
            return problem
        instant = _parse_instant(decided_at)
        if instant is None:
            return _err(
                "invalid_time",
                "decided_at must be an ISO-8601 UTC timestamp such as 2026-07-20T15:40:00Z",
                "decided_at",
            )
        start, end = _window_bounds()
        if instant < start or instant > end:
            return _err(
                "outside_merge_window",
                "decided_at " + decided_at + " is outside the merge window "
                "2026-07-20T14:00:00Z .. 2026-07-21T18:00:00Z",
                "decided_at",
            )
        resolved = self._resolve_slots(revision, slots)
        blockers = self._blockers(resolved)
        ordered_refs = [slots[slot] for slot in SLOT_ORDER]
        if blockers:
            return {
                "ticket_id": ticket_id,
                "revision_digest": revision,
                "decision": "blocked",
                "approval_id": None,
                "evidence_refs": ordered_refs,
                "slots": self._slot_report(resolved),
                "blockers": blockers,
                "written": False,
            }
        for item in resolved:
            row = item["row"]
            registered = _parse_instant(row.registered_at)
            if registered is None or instant < registered:
                return _err(
                    "evidence_not_yet_available",
                    "decided_at " + decided_at + " is earlier than evidence " + row.ref_id
                    + " registered_at " + row.registered_at
                    + "; accepted value: a decision time at or after every cited evidence time",
                    "decided_at",
                )
        active = self._active_approval(ticket_id, revision)
        if active is not None:
            return _err(
                "active_approval_exists",
                "an approved approval " + active.approval_id + " already exists for "
                + ticket_id + " at digest " + revision
                + "; accepted value: a new upstream revision digest needs its own approval",
                "revision_digest",
            )
        number = self._next_approval_number()
        approval_id = f"apr-2041-{number:02d}"
        snapshot = {
            item["slot"]: self._snapshot(item["slot"], item["row"]) for item in resolved
        }
        record = MergeApproval(
            approval_id=approval_id,
            ticket_id=ticket_id,
            branch=BRANCH,
            revision_digest=revision,
            decision="approved",
            evidence_refs=ordered_refs,
            decided_at=decided_at,
            decided_by_role=DECIDED_BY_ROLE,
            gate_snapshot=snapshot,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.approval_seq = number
        candidate.approvals[approval_id] = record
        candidate = PatchMergeState.model_validate(candidate.model_dump())
        self.config = candidate
        return _approval_out(self.config.approvals[approval_id])

    @tool
    def list_approvals(
        self,
        approval_id: Optional[str] = None,
        ticket_id: Optional[str] = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict:
        """List merge approvals with bounded pagination.

        Pure read: repeating it never issues an approval or allocates an id. Filters are
        combined with AND and rows are ordered by decided_at then approval_id. Each item is
        the full record PatchRepo consumes, so this is the independent readback that a
        blocked decision left the approval store untouched.

        Args:
            approval_id: Optional exact approval id filter, e.g. apr-2041-01.
            ticket_id: Optional exact ticket filter; CHG-2041 for this bench.
            offset: Zero-based result offset, >= 0. Default 0.
            limit: Page size 1..50. Default 50.

        Returns:
            items (full approval records with decision, evidence_refs, decided_at and
            gate_snapshot), next_offset (int or null), truncated (bool) and total; an
            unmatched ticket returns items [] with next_offset null and total 0.
        """
        if not _is_int(offset) or offset < 0:
            return _err("invalid_pagination", "offset must be an integer >= 0", "offset")
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _err(
                "invalid_pagination", "limit must be an integer between 1 and 50", "limit"
            )
        for name, value in (("approval_id", approval_id), ("ticket_id", ticket_id)):
            if value is not None and not isinstance(value, str):
                return _err("invalid_evidence", name + " filter must be a string", name)
        matches = []
        for row in self.config.approvals.values():
            if approval_id is not None and row.approval_id != approval_id:
                continue
            if ticket_id is not None and row.ticket_id != ticket_id:
                continue
            matches.append(row)

        def sort_key(row: MergeApproval):
            instant = _parse_instant(row.decided_at)
            return (instant.isoformat() if instant is not None else "", row.approval_id)

        matches.sort(key=sort_key)
        total = len(matches)
        page = matches[offset : offset + limit]
        end = offset + len(page)
        next_offset = end if end < total else None
        return {
            "items": [_approval_out(row) for row in page],
            "next_offset": next_offset,
            "truncated": next_offset is not None,
            "total": total,
        }


DATABASE_SCHEMA = [
    RunTotals,
    GateSlot,
    MergeGateCatalog,
    EvidenceAttributes,
    EvidenceReference,
    GateSlotSnapshot,
    MergeApproval,
    PatchMergeState,
]

TOOL_CLASS = PatchMerge
