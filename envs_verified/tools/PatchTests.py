"""PatchTests: CodePatchBench QA regression-inventory and manifest-review desk.

The QA reviewer owns the required pytest regression inventory for
``halcyon/pricing-core`` (``inv-2041-v1``), imports the complete run manifests the
bench produced, and approves or rejects each manifest by exact node-ID comparison,
skip policy and recomputed totals. This member never executes tests and never
edits source, diffs or stored imports.
"""

import hashlib
import json
import re
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SERVICE = "halcyon/pricing-core"
BRANCH = "main"
REVIEWER = "qa.reviewer"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
BASE_LABEL = "8e5a2f0"
BASE_DIGEST = "8e5a2f0c1d7b4a6f9e3c2d8b1f0a7c6e5d4b3a21"

_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_NODE_ID = re.compile(r"^[^\s:]+\.py(::[^\s:]+)+$")
_VERSIONED = re.compile(r"^(?P<prefix>.*-v)(?P<num>\d+)$")

INV_2041_NODES = [
    "tests/test_discounts.py::test_flat_discount",
    "tests/test_discounts.py::test_negative_rate_rejected",
    "tests/test_discounts.py::test_rate_above_one_rejected",
    "tests/test_quotes.py::test_quote_total_rounding",
    "tests/test_quotes.py::test_currency_pair",
    "tests/test_shipping.py::test_zone_matrix",
]

INV_2036_NODES = [
    "tests/test_quotes.py::test_currency_pair",
    "tests/test_quotes.py::test_invalid_currency_rejected",
    "tests/test_refunds.py::test_refund_rounding",
]


# ---------------------------------------------------------------------------
# helpers (module level, undecorated)
# ---------------------------------------------------------------------------
def _is_int(value) -> bool:
    """JSON integer check: JSON booleans arrive as Python bools and are not ints."""
    return isinstance(value, int) and not isinstance(value, bool)


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _fingerprint(node_ids: List[str]) -> str:
    """First 16 lowercase hex chars of sha256 over sorted node ids joined by newline."""
    payload = "\n".join(sorted(node_ids))
    return hashlib.sha256(payload.encode("utf-8")).digest().hex()[:16]


def _valid_node_id(node_id) -> bool:
    if not isinstance(node_id, str) or not _NODE_ID.match(node_id):
        return False
    return True


def _node_path(node_id: str) -> str:
    return node_id.split("::", 1)[0]


def _page_check(offset, limit) -> Optional[dict]:
    if not _is_int(offset) or offset < 0:
        return _err("invalid_page", "offset must be an integer >= 0", "offset")
    if not _is_int(limit) or limit < 1 or limit > 50:
        return _err("invalid_page", "limit must be between 1 and 50", "limit")
    return None


def _slice(rows: List, offset: int, limit: int):
    chunk = rows[offset:offset + limit]
    consumed = offset + len(chunk)
    next_offset = consumed if consumed < len(rows) else None
    return chunk, next_offset, next_offset is not None


def _mk_nodes(inventory_id: str, node_ids: List[str]) -> List["InventoryNode"]:
    return [
        InventoryNode(
            inventory_id=inventory_id,
            node_id=node_id,
            path=_node_path(node_id),
            ordinal=index + 1,
        )
        for index, node_id in enumerate(node_ids)
    ]


def _content_sha(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).digest().hex()


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class InventoryNode(BaseModel):
    """One required pytest node ID of an inventory."""

    inventory_id: str = Field(description="Owning inventory id.")
    node_id: str = Field(description="Exact pytest node ID, compared as an opaque string.")
    path: str = Field(description="Test file portion of the node ID before the first '::'.")
    ordinal: int = Field(ge=1, description="1-based stable position within the inventory.")
    required: bool = Field(default=True, description="Every row in this store is required.")
    expected_status: Literal["passed"] = Field(default="passed")
    allow_skip: bool = Field(default=False)


class RegressionInventory(BaseModel):
    """QA-owned, revision-independent requirement record."""

    inventory_id: str
    ticket_id: str
    service: str = SERVICE
    branch: str = BRANCH
    skip_policy: Literal["no_skips"] = "no_skips"
    status: Literal["draft", "active", "closed"] = "active"
    supersedes: Optional[str] = None
    node_set_fingerprint: str
    created_at: str
    created_by: str = REVIEWER


class BaseRevisionReference(BaseModel):
    """Fixed lookup naming the base revision, so a base-bound manifest is never a candidate."""

    ticket_id: str
    label: str
    digest: str
    role: Literal["base"] = "base"


class ManifestNode(BaseModel):
    """Per-test observation received from the bench, stored verbatim."""

    node_id: str
    status: Literal["passed", "failed", "skipped"]
    reason: Optional[str] = None


class ManifestTotals(BaseModel):
    collected: int = Field(ge=0)
    passed: int = Field(ge=0)
    skipped: int = Field(ge=0)
    failed: int = Field(ge=0)


class RunManifestImport(BaseModel):
    """Immutable stored copy of one full run manifest."""

    import_id: str
    import_seq: int
    run_id: str
    revision_label: str
    revision_digest: str
    inventory_id: str
    nodes: List[ManifestNode]
    totals: ManifestTotals
    node_count: int
    verdict: Literal["verified", "partial", "incomplete_skipped", "failed"]
    received_at: str
    content_sha256: str


class ManifestReview(BaseModel):
    """Immutable adjudication of one import against one inventory."""

    review_id: str
    ticket_id: str
    inventory_id: str
    run_id: str
    revision_label: str
    revision_digest: str
    required_count: int
    observed_count: int
    missing: List[str]
    extra: List[str]
    skipped: List[str]
    failed: List[str]
    verdict: Literal["approved", "rejected"]
    reason_code: Literal[
        "all_required_passed",
        "partial_selection",
        "required_case_skipped",
        "required_case_failed",
        "required_case_missing",
        "unexpected_case",
        "totals_mismatch",
        "not_candidate_revision",
        "stale_revision",
        "inventory_mismatch",
    ]
    reviewed_at: str
    reviewer: str
    import_seq: int


def _default_inventories() -> Dict[str, RegressionInventory]:
    return {
        "inv-2041-v1": RegressionInventory(
            inventory_id="inv-2041-v1",
            ticket_id="CHG-2041",
            status="active",
            node_set_fingerprint=_fingerprint(INV_2041_NODES),
            created_at="2026-07-17T10:00:00Z",
        ),
        "inv-2036-v2": RegressionInventory(
            inventory_id="inv-2036-v2",
            ticket_id="CHG-2036",
            status="closed",
            node_set_fingerprint=_fingerprint(INV_2036_NODES),
            created_at="2026-05-04T08:30:00Z",
        ),
    }


def _default_inventory_nodes() -> Dict[str, List[InventoryNode]]:
    return {
        "inv-2041-v1": _mk_nodes("inv-2041-v1", INV_2041_NODES),
        "inv-2036-v2": _mk_nodes("inv-2036-v2", INV_2036_NODES),
    }


def _default_base_revisions() -> Dict[str, BaseRevisionReference]:
    return {
        "CHG-2041": BaseRevisionReference(
            ticket_id="CHG-2041", label=BASE_LABEL, digest=BASE_DIGEST, role="base"
        )
    }


class MainModel(BaseModel):
    """Complete PatchTests state."""

    current_time: str = OPENING_TIME
    inventories: Dict[str, RegressionInventory] = Field(default_factory=_default_inventories)
    inventory_nodes: Dict[str, List[InventoryNode]] = Field(default_factory=_default_inventory_nodes)
    base_revisions: Dict[str, BaseRevisionReference] = Field(default_factory=_default_base_revisions)
    imports: Dict[str, RunManifestImport] = Field(default_factory=dict)
    reviews: Dict[str, ManifestReview] = Field(default_factory=dict)
    import_seq: int = 0


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": ["/inventories", "/inventory_nodes", "/base_revisions"],
    "advance": [],
    "protected": [
        "/current_time",
        "/import_seq",
        "/base_revisions",
        "/imports",
        "/reviews",
        "/inventories/*/inventory_id",
        "/inventories/*/ticket_id",
        "/inventories/*/created_at",
        "/inventories/*/created_by",
        "/inventories/*/node_set_fingerprint",
        "/inventory_nodes/*/*/inventory_id",
        "/inventory_nodes/*/*/node_id",
    ],
    "collections": {"/inventories": {"key": "inventory_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check by path alone (links, copies, rosters)."""
    inventories = after.get("inventories") or {}
    nodes_map = after.get("inventory_nodes") or {}
    base_refs = after.get("base_revisions") or {}

    for key, inv in inventories.items():
        if inv.get("inventory_id") != key:
            raise ValueError(
                "inventories[%r].inventory_id is %r; it must equal the mapping key %r"
                % (key, inv.get("inventory_id"), key)
            )
        if inv.get("status") not in ("draft", "active", "closed"):
            raise ValueError(
                "inventories[%r].status is %r; accepted values are 'draft', 'active', 'closed'"
                % (key, inv.get("status"))
            )

    for group, rows in nodes_map.items():
        if group not in inventories:
            raise ValueError(
                "inventory_nodes[%r] has no inventories entry; add inventories[%r] first"
                % (group, group)
            )
        seen = set()
        for index, row in enumerate(rows):
            if row.get("inventory_id") != group:
                raise ValueError(
                    "inventory_nodes[%r][%d].inventory_id is %r; it must equal %r"
                    % (group, index, row.get("inventory_id"), group)
                )
            node_id = row.get("node_id")
            if not _valid_node_id(node_id):
                raise ValueError(
                    "inventory_nodes[%r][%d].node_id %r is not a well-formed pytest node id "
                    "such as 'tests/test_x.py::test_y'" % (group, index, node_id)
                )
            if node_id in seen:
                raise ValueError(
                    "inventory_nodes[%r][%d].node_id %r is duplicated; each required node id "
                    "may appear once per inventory" % (group, index, node_id)
                )
            seen.add(node_id)
        expected = _fingerprint([row.get("node_id") for row in rows])
        if inventories[group].get("node_set_fingerprint") != expected:
            raise ValueError(
                "inventories[%r].node_set_fingerprint is %r but its %d node ids hash to %r"
                % (group, inventories[group].get("node_set_fingerprint"), len(rows), expected)
            )

    for ticket, ref in base_refs.items():
        if ref.get("ticket_id") != ticket:
            raise ValueError(
                "base_revisions[%r].ticket_id is %r; it must equal %r"
                % (ticket, ref.get("ticket_id"), ticket)
            )
        if not _HEX40.match(ref.get("digest") or ""):
            raise ValueError(
                "base_revisions[%r].digest %r is not 40 lowercase hex characters"
                % (ticket, ref.get("digest"))
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class PatchTests:
    """QA review desk: required regression inventory plus manifest adjudication."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _nodes_of(self, inventory_id: str) -> List[InventoryNode]:
        return list(self.config.inventory_nodes.get(inventory_id, []))

    def _inventory_body(self, inv: RegressionInventory) -> dict:
        rows = self._nodes_of(inv.inventory_id)
        return {
            "inventory_id": inv.inventory_id,
            "ticket_id": inv.ticket_id,
            "service": inv.service,
            "branch": inv.branch,
            "status": inv.status,
            "skip_policy": inv.skip_policy,
            "required_count": sum(1 for row in rows if row.required),
            "node_set_fingerprint": _fingerprint([row.node_id for row in rows]),
            "supersedes": inv.supersedes,
            "created_at": inv.created_at,
            "created_by": inv.created_by,
        }

    def _find_import(self, run_id: str) -> Optional[RunManifestImport]:
        matches = [imp for imp in self.config.imports.values() if imp.run_id == run_id]
        if not matches:
            return None
        matches.sort(key=lambda imp: (imp.import_seq, imp.import_id))
        return matches[-1]

    def _find_review_for_run(self, run_id: str) -> Optional[ManifestReview]:
        rows = [rev for rev in self.config.reviews.values() if rev.run_id == run_id]
        if not rows:
            return None
        rows.sort(key=lambda rev: rev.review_id)
        return rows[0]

    def _ticket_of_import(self, imp: RunManifestImport) -> str:
        inv = self.config.inventories.get(imp.inventory_id)
        return inv.ticket_id if inv is not None else ""

    @staticmethod
    def _import_body(imp: RunManifestImport, stored: bool) -> dict:
        return {
            "import_id": imp.import_id,
            "import_seq": imp.import_seq,
            "run_id": imp.run_id,
            "revision_label": imp.revision_label,
            "revision_digest": imp.revision_digest,
            "inventory_id": imp.inventory_id,
            "node_count": imp.node_count,
            "totals": {
                "collected": imp.totals.collected,
                "passed": imp.totals.passed,
                "skipped": imp.totals.skipped,
                "failed": imp.totals.failed,
            },
            "verdict": imp.verdict,
            "received_at": imp.received_at,
            "content_sha256": imp.content_sha256,
            "stored": stored,
        }

    @staticmethod
    def _review_body(rev: ManifestReview) -> dict:
        return {
            "review_id": rev.review_id,
            "ticket_id": rev.ticket_id,
            "inventory_id": rev.inventory_id,
            "run_id": rev.run_id,
            "revision_label": rev.revision_label,
            "revision_digest": rev.revision_digest,
            "required_count": rev.required_count,
            "observed_count": rev.observed_count,
            "missing": list(rev.missing),
            "extra": list(rev.extra),
            "skipped": list(rev.skipped),
            "failed": list(rev.failed),
            "verdict": rev.verdict,
            "reason_code": rev.reason_code,
            "reviewed_at": rev.reviewed_at,
            "reviewer": rev.reviewer,
        }

    @tool
    def get_inventory(self, inventory_id: str) -> dict:
        """Read one QA regression inventory header, including the required count.

        Read-only: the required count and the node-set fingerprint are recomputed
        from the stored roster on every call, so this is also the readback proving a
        rejection never moved the requirement.

        Args:
            inventory_id: Requirement id, e.g. ``inv-2041-v1``; the closed decoy
                ``inv-2036-v2`` also resolves.

        Returns:
            The inventory header with status, skip_policy, required_count,
            node_set_fingerprint and supersedes, or an ``unknown_inventory`` error.
        """
        if not isinstance(inventory_id, str) or not inventory_id.strip():
            return _err(
                "unknown_inventory",
                "inventory_id must be a non-empty string such as inv-2041-v1",
                "inventory_id",
            )
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            return _err(
                "unknown_inventory",
                "no inventory %s in this store" % inventory_id,
                "inventory_id",
            )
        return self._inventory_body(inv)

    @tool
    def list_inventory_nodes(
        self, inventory_id: str, offset: int = 0, limit: int = 20
    ) -> dict:
        """Page the exact required pytest node IDs of an inventory, in ordinal order.

        Read-only bounded roster view: node IDs are shown as opaque exact strings, so
        this is what a manifest must match node by node.

        Args:
            inventory_id: Inventory whose roster is paged, e.g. ``inv-2041-v1``.
            offset: Number of rows already read, normally the previous next_offset;
                default 0.
            limit: Rows per page, 1-50 inclusive; default 20.

        Returns:
            ``items`` of {ordinal, node_id, path, required, allow_skip,
            expected_status} plus ``next_offset`` (null on the last page) and
            ``truncated``; or ``invalid_page`` / ``unknown_inventory``.
        """
        page_error = _page_check(offset, limit)
        if page_error is not None:
            return page_error
        if not isinstance(inventory_id, str) or not inventory_id.strip():
            return _err(
                "unknown_inventory",
                "inventory_id must be a non-empty string such as inv-2041-v1",
                "inventory_id",
            )
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            return _err(
                "unknown_inventory",
                "no inventory %s in this store" % inventory_id,
                "inventory_id",
            )
        rows = sorted(self._nodes_of(inventory_id), key=lambda row: row.ordinal)
        chunk, next_offset, truncated = _slice(rows, offset, limit)
        return {
            "inventory_id": inventory_id,
            "offset": offset,
            "limit": limit,
            "items": [
                {
                    "ordinal": row.ordinal,
                    "node_id": row.node_id,
                    "path": row.path,
                    "required": row.required,
                    "allow_skip": row.allow_skip,
                    "expected_status": row.expected_status,
                }
                for row in chunk
            ],
            "next_offset": next_offset,
            "truncated": truncated,
        }

    @tool
    def import_run_manifest(
        self,
        run_id: str,
        revision_label: str,
        revision_digest: str,
        inventory_id: str,
        nodes: List[Dict[str, Optional[str]]],
        totals: Dict[str, int],
        verdict: Literal["verified", "partial", "incomplete_skipped", "failed"],
    ) -> dict:
        """Store one complete bench run manifest verbatim as immutable QA evidence.

        Nothing is read from the bench at call time: the operator copies the fields
        from the PatchRepo run readback. The node list is validated, the four totals
        are recomputed from the node statuses, and an identical re-import returns the
        stored record with ``stored=false`` instead of creating a new sequence.

        Args:
            run_id: Run identifier from PatchRepo, e.g. ``run-2041-002``.
            revision_label: Candidate revision label, e.g. ``r-2041-a``.
            revision_digest: 40 lowercase hex revision digest the run executed against.
            inventory_id: Inventory the producer ran against; must already exist here.
            nodes: Per-test observations, each ``{node_id, status, reason?}`` where
                status is ``passed``, ``failed`` or ``skipped`` and reason is optional
                producer text (skip reason or assertion text).
            totals: Producer rollup with integer keys ``collected``, ``passed``,
                ``skipped`` and ``failed``.
            verdict: Producer verdict: ``verified``, ``partial``,
                ``incomplete_skipped`` or ``failed``.

        Returns:
            The stored import header (import_id, import_seq, run_id, digest,
            inventory_id, node_count, totals, verdict, received_at, content_sha256,
            stored) or an ``invalid_manifest`` / ``totals_mismatch`` /
            ``unknown_inventory`` / ``duplicate_conflict`` error. Importing never
            approves or rejects anything.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return _err("invalid_manifest", "run_id must be a non-empty string", "run_id")
        if not isinstance(revision_label, str) or not revision_label.strip():
            return _err(
                "invalid_manifest",
                "revision_label must be a non-empty string such as r-2041-a",
                "revision_label",
            )
        if not isinstance(revision_digest, str) or not _HEX40.match(revision_digest):
            return _err(
                "invalid_manifest",
                "revision_digest must be 40 lowercase hex characters",
                "revision_digest",
            )
        if not isinstance(inventory_id, str) or not inventory_id.strip():
            return _err(
                "unknown_inventory",
                "inventory_id must name an existing inventory such as inv-2041-v1",
                "inventory_id",
            )
        if not isinstance(nodes, list):
            return _err("invalid_manifest", "nodes must be a list of node objects", "nodes")
        if not isinstance(totals, dict):
            return _err(
                "invalid_manifest",
                "totals must be an object with collected, passed, skipped and failed",
                "totals",
            )
        if verdict not in ("verified", "partial", "incomplete_skipped", "failed"):
            return _err(
                "invalid_manifest",
                "verdict must be verified, partial, incomplete_skipped or failed",
                "verdict",
            )

        parsed: List[ManifestNode] = []
        seen_nodes = set()
        normalized: List[dict] = []
        for index, item in enumerate(nodes):
            if not isinstance(item, dict):
                return _err(
                    "invalid_manifest",
                    "nodes[%d] must be an object with node_id and status" % index,
                    "nodes",
                )
            node_id = item.get("node_id")
            status = item.get("status")
            reason = item.get("reason")
            if not _valid_node_id(node_id):
                return _err(
                    "invalid_manifest",
                    "nodes[%d].node_id %r is not a well-formed pytest node id such as "
                    "'tests/test_shipping.py::test_zone_matrix'" % (index, node_id),
                    "nodes",
                )
            if status not in ("passed", "failed", "skipped"):
                return _err(
                    "invalid_manifest",
                    "nodes[%d].status %r must be passed, failed or skipped"
                    % (index, status),
                    "nodes",
                )
            if reason is not None and not isinstance(reason, str):
                return _err(
                    "invalid_manifest",
                    "nodes[%d].reason must be a string when supplied" % index,
                    "nodes",
                )
            if node_id in seen_nodes:
                return _err(
                    "invalid_manifest",
                    "nodes[%d].node_id %r appears twice; one collection reports a node "
                    "id at most once" % (index, node_id),
                    "nodes",
                )
            seen_nodes.add(node_id)
            parsed.append(ManifestNode(node_id=node_id, status=status, reason=reason))
            entry = {"node_id": node_id, "status": status}
            if reason is not None:
                entry["reason"] = reason
            normalized.append(entry)

        required_total_keys = ("collected", "passed", "skipped", "failed")
        if set(totals.keys()) != set(required_total_keys):
            return _err(
                "invalid_manifest",
                "totals must have exactly the integer keys collected, passed, skipped "
                "and failed; got %s" % ", ".join(sorted(str(key) for key in totals.keys())),
                "totals",
            )
        for key in required_total_keys:
            value = totals[key]
            if not _is_int(value) or value < 0:
                return _err(
                    "totals_mismatch",
                    "totals.%s must be a non-negative integer, got %r" % (key, value),
                    "totals",
                )

        recounts = {
            "passed": sum(1 for node in parsed if node.status == "passed"),
            "skipped": sum(1 for node in parsed if node.status == "skipped"),
            "failed": sum(1 for node in parsed if node.status == "failed"),
        }
        if totals["collected"] != len(parsed):
            return _err(
                "totals_mismatch",
                "totals.collected is %d but %d node observations were supplied; "
                "collected must equal len(nodes)" % (totals["collected"], len(parsed)),
                "totals",
            )
        for key, recomputed in recounts.items():
            if totals[key] != recomputed:
                return _err(
                    "totals_mismatch",
                    "totals.%s is %d but %d node observations report %s"
                    % (key, totals[key], recomputed, key),
                    "totals",
                )
        if recounts["passed"] + recounts["skipped"] + recounts["failed"] != totals["collected"]:
            return _err(
                "totals_mismatch",
                "passed + skipped + failed must equal collected",
                "totals",
            )
        if verdict == "verified" and (recounts["skipped"] or recounts["failed"]):
            return _err(
                "invalid_manifest",
                "verdict verified contradicts the node statuses: %d skipped and %d failed"
                % (recounts["skipped"], recounts["failed"]),
                "verdict",
            )
        if verdict == "incomplete_skipped" and not recounts["skipped"]:
            return _err(
                "invalid_manifest",
                "verdict incomplete_skipped requires at least one skipped node",
                "verdict",
            )
        if verdict == "failed" and not recounts["failed"]:
            return _err(
                "invalid_manifest",
                "verdict failed requires at least one failed node",
                "verdict",
            )

        if inventory_id not in self.config.inventories:
            return _err(
                "unknown_inventory",
                "no inventory %s in this store" % inventory_id,
                "inventory_id",
            )

        payload = {
            "run_id": run_id,
            "revision_label": revision_label,
            "revision_digest": revision_digest,
            "inventory_id": inventory_id,
            "nodes": normalized,
            "totals": {key: totals[key] for key in required_total_keys},
            "verdict": verdict,
        }
        content_sha = _content_sha(payload)

        existing = self._find_import(run_id)
        if existing is not None:
            if existing.content_sha256 == content_sha:
                return self._import_body(existing, False)
            return _err(
                "duplicate_conflict",
                "%s is already stored with different content as %s; import a new run_id "
                "instead of overwriting" % (run_id, existing.import_id),
                "run_id",
            )

        seq = self.config.import_seq + 1
        while ("imp-%03d" % seq) in self.config.imports:
            seq += 1
        record = RunManifestImport(
            import_id="imp-%03d" % seq,
            import_seq=seq,
            run_id=run_id,
            revision_label=revision_label,
            revision_digest=revision_digest,
            inventory_id=inventory_id,
            nodes=parsed,
            totals=ManifestTotals(
                collected=totals["collected"],
                passed=totals["passed"],
                skipped=totals["skipped"],
                failed=totals["failed"],
            ),
            node_count=len(parsed),
            verdict=verdict,
            received_at=self.config.current_time,
            content_sha256=content_sha,
        )

        self.config.import_seq = seq
        self.config.imports[record.import_id] = record
        return self._import_body(record, True)

    @tool
    def review_manifest(self, run_id: str, inventory_id: str) -> dict:
        """Adjudicate a stored manifest against an inventory and persist the verdict.

        Counts and the four node-ID lists are recomputed from the stored nodes, never
        taken from producer totals, and the first matching rule decides the outcome:
        inventory_mismatch, not_candidate_revision, stale_revision, partial_selection,
        required_case_failed, required_case_skipped, required_case_missing,
        unexpected_case, all_required_passed. A manifest is adjudicated once: an
        identical request returns the stored review, and a different inventory id for
        an already-reviewed run is refused with ``review_exists``.

        Args:
            run_id: Run id of an already imported manifest, e.g. ``run-2041-002``.
            inventory_id: Requirement to judge against, from ``get_inventory``, e.g.
                ``inv-2041-v1``. An approval is possible only when it equals the
                import's inventory id and that inventory is not closed.

        Returns:
            The review (review_id, ticket_id, inventory_id, run_id, revision_label,
            revision_digest, required_count, observed_count, missing, extra, skipped,
            failed, verdict, reason_code, reviewed_at, reviewer) or an error such as
            ``unknown_run``, ``unknown_inventory`` or ``review_exists``.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return _err("unknown_run", "run_id must be a non-empty string", "run_id")
        if not isinstance(inventory_id, str) or not inventory_id.strip():
            return _err(
                "unknown_inventory",
                "inventory_id must be a non-empty string such as inv-2041-v1",
                "inventory_id",
            )

        record = self._find_import(run_id)
        if record is None:
            return _err(
                "unknown_run",
                "no manifest with run_id %s has been imported" % run_id,
                "run_id",
            )
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            return _err(
                "unknown_inventory",
                "no inventory %s in this store" % inventory_id,
                "inventory_id",
            )

        existing = self._find_review_for_run(run_id)
        if existing is not None:
            if existing.inventory_id == inventory_id:
                return self._review_body(existing)
            return _err(
                "review_exists",
                "%s is already adjudicated as %s against %s; a stored verdict is never "
                "overwritten" % (run_id, existing.review_id, existing.inventory_id),
                "inventory_id",
            )

        required_ids = [row.node_id for row in self._nodes_of(inventory_id)]
        observed_ids: List[str] = []
        seen = set()
        for node in record.nodes:
            if node.node_id not in seen:
                seen.add(node.node_id)
                observed_ids.append(node.node_id)

        missing = sorted(set(required_ids) - set(observed_ids))
        extra = sorted(set(observed_ids) - set(required_ids))
        skipped = sorted(node.node_id for node in record.nodes if node.status == "skipped")
        failed = sorted(node.node_id for node in record.nodes if node.status == "failed")
        required_count = len(required_ids)
        observed_count = len(observed_ids)

        ticket_id = inv.ticket_id
        base = self.config.base_revisions.get(ticket_id)
        base_digest = base.digest if base is not None else BASE_DIGEST
        newest_seq = max(
            [
                other.import_seq
                for other in self.config.imports.values()
                if self._ticket_of_import(other) == ticket_id
            ]
            or [record.import_seq]
        )

        if inventory_id != record.inventory_id or inv.status == "closed":
            reason_code = "inventory_mismatch"
        elif record.revision_digest == base_digest:
            reason_code = "not_candidate_revision"
        elif record.import_seq != newest_seq:
            reason_code = "stale_revision"
        elif record.verdict == "partial" or observed_count < required_count:
            reason_code = "partial_selection"
        elif failed:
            reason_code = "required_case_failed"
        elif skipped:
            reason_code = "required_case_skipped"
        elif missing:
            reason_code = "required_case_missing"
        elif extra:
            reason_code = "unexpected_case"
        else:
            reason_code = "all_required_passed"

        approved = reason_code == "all_required_passed"
        suffix = run_id[4:] if run_id.startswith("run-") else run_id
        review_id = "inv-review-%s" % suffix
        if review_id in self.config.reviews:
            bump = 2
            while ("%s-%d" % (review_id, bump)) in self.config.reviews:
                bump += 1
            review_id = "%s-%d" % (review_id, bump)

        review = ManifestReview(
            review_id=review_id,
            ticket_id=ticket_id,
            inventory_id=inventory_id,
            run_id=record.run_id,
            revision_label=record.revision_label,
            revision_digest=record.revision_digest,
            required_count=required_count,
            observed_count=observed_count,
            missing=missing,
            extra=extra,
            skipped=skipped,
            failed=failed,
            verdict="approved" if approved else "rejected",
            reason_code=reason_code,
            reviewed_at=self.config.current_time,
            reviewer=REVIEWER,
            import_seq=record.import_seq,
        )

        self.config.reviews[review.review_id] = review
        if approved and inv.status == "draft":
            inv.status = "active"
            predecessor = inv.supersedes
            if predecessor is not None:
                previous = self.config.inventories.get(predecessor)
                if previous is not None and previous.status == "active":
                    previous.status = "closed"
        return self._review_body(review)

    @tool
    def get_review(self, review_id: str) -> dict:
        """Read one stored review back exactly as it was recorded.

        Read-only: PatchDiff, PatchMerge and auditors cite the verdict, reason code,
        digest and node lists from here without re-running the adjudication.

        Args:
            review_id: Review handle, e.g. ``inv-review-2041-002``, as returned by
                ``review_manifest``.

        Returns:
            The same review body ``review_manifest`` returned, or an
            ``unknown_review`` error.
        """
        if not isinstance(review_id, str) or not review_id.strip():
            return _err(
                "unknown_review", "review_id must be a non-empty string", "review_id"
            )
        review = self.config.reviews.get(review_id)
        if review is None:
            return _err(
                "unknown_review",
                "no review %s in this store" % review_id,
                "review_id",
            )
        return self._review_body(review)

    @tool
    def list_reviews(
        self,
        ticket_id: Optional[str] = None,
        verdict: Optional[Literal["approved", "rejected"]] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> dict:
        """List stored reviews newest import first, optionally filtered.

        Read-only bounded index so an operator can find a verdict without already
        knowing a review id; at the opening state the store is legitimately empty.

        Args:
            ticket_id: Optional ticket filter, e.g. ``CHG-2041``; omit to list every
                ticket.
            verdict: Optional filter, ``approved`` or ``rejected``; omit to list both.
            offset: Number of rows already read, normally the previous next_offset;
                default 0.
            limit: Rows per page, 1-50 inclusive; default 20.

        Returns:
            ``items`` of review summaries (review_id, ticket_id, inventory_id, run_id,
            revision_digest, verdict, reason_code, reviewed_at) plus ``next_offset``
            (null on the last page) and ``truncated``; use ``get_review`` for the node
            lists. Errors: ``invalid_page`` or ``invalid_filter``.
        """
        page_error = _page_check(offset, limit)
        if page_error is not None:
            return page_error
        if ticket_id is not None and (not isinstance(ticket_id, str) or not ticket_id.strip()):
            return _err(
                "invalid_filter",
                "ticket_id must be a non-empty string when supplied, e.g. CHG-2041",
                "ticket_id",
            )
        if verdict is not None and verdict not in ("approved", "rejected"):
            return _err(
                "invalid_filter",
                "verdict must be approved or rejected when supplied",
                "verdict",
            )

        rows = [review for review in self.config.reviews.values()]
        if ticket_id is not None:
            rows = [review for review in rows if review.ticket_id == ticket_id]
        if verdict is not None:
            rows = [review for review in rows if review.verdict == verdict]
        rows.sort(key=lambda review: (-review.import_seq, review.review_id))

        chunk, next_offset, truncated = _slice(rows, offset, limit)
        return {
            "offset": offset,
            "limit": limit,
            "items": [
                {
                    "review_id": review.review_id,
                    "ticket_id": review.ticket_id,
                    "inventory_id": review.inventory_id,
                    "run_id": review.run_id,
                    "revision_digest": review.revision_digest,
                    "verdict": review.verdict,
                    "reason_code": review.reason_code,
                    "reviewed_at": review.reviewed_at,
                }
                for review in chunk
            ],
            "next_offset": next_offset,
            "truncated": truncated,
        }

    @tool
    def read_manifest_nodes(
        self,
        run_id: str,
        offset: int = 0,
        limit: int = 20,
        status: Optional[Literal["passed", "failed", "skipped"]] = None,
        matched: Optional[bool] = None,
    ) -> dict:
        """Reproducible read-only per-node comparison of a stored manifest.

        Recomputes each row's inventory membership and match flag from current state
        without writing anything, so the per-node proof behind a review (or the
        independent check after an approval) can be repeated at any time.

        Args:
            run_id: Run id of an already imported manifest, e.g. ``run-2041-003``.
            offset: Number of rows to skip in the filtered view; default 0.
            limit: Rows per page, 1-50 inclusive; default 20.
            status: Optional filter on the observed status: ``passed``, ``failed`` or
                ``skipped``.
            matched: Optional filter on the match flag: false shows only rows that break
                the requirement, true only conforming rows.

        Returns:
            ``items`` of {node_id, observed_status, reason, in_inventory,
            expected_status, match} in arrival order plus run_id, revision_digest,
            inventory_id, ``next_offset`` (null on the last page) and ``truncated``.
            Errors: ``unknown_run``, ``invalid_page`` or ``invalid_filter``.
        """
        page_error = _page_check(offset, limit)
        if page_error is not None:
            return page_error
        if status is not None and status not in ("passed", "failed", "skipped"):
            return _err(
                "invalid_filter",
                "status must be passed, failed or skipped when supplied",
                "status",
            )
        if matched is not None and not isinstance(matched, bool):
            return _err(
                "invalid_filter",
                "matched must be a boolean when supplied",
                "matched",
            )
        if not isinstance(run_id, str) or not run_id.strip():
            return _err("unknown_run", "run_id must be a non-empty string", "run_id")

        record = self._find_import(run_id)
        if record is None:
            return _err(
                "unknown_run",
                "no manifest with run_id %s has been imported" % run_id,
                "run_id",
            )

        expected = {
            row.node_id: row.expected_status for row in self._nodes_of(record.inventory_id)
        }
        rows: List[dict] = []
        for node in record.nodes:
            in_inventory = node.node_id in expected
            expected_status = expected.get(node.node_id)
            is_match = bool(in_inventory and node.status == expected_status)
            rows.append(
                {
                    "node_id": node.node_id,
                    "observed_status": node.status,
                    "reason": node.reason,
                    "in_inventory": in_inventory,
                    "expected_status": expected_status,
                    "match": is_match,
                }
            )
        if status is not None:
            rows = [row for row in rows if row["observed_status"] == status]
        if matched is not None:
            rows = [row for row in rows if row["match"] is matched]

        chunk, next_offset, truncated = _slice(rows, offset, limit)
        return {
            "run_id": record.run_id,
            "revision_digest": record.revision_digest,
            "inventory_id": record.inventory_id,
            "offset": offset,
            "limit": limit,
            "items": chunk,
            "next_offset": next_offset,
            "truncated": truncated,
        }

    @tool
    def open_inventory_revision(
        self, ticket_id: str, supersedes: str, node_ids: List[str]
    ) -> dict:
        """Open a draft successor inventory when the required node set really changed.

        The executable node-set-change rule: an added or removed required test is
        handled by a new inventory id, never by bending an existing inventory. The
        draft is reviewable; it becomes ``active`` only when a manifest bound to it is
        approved, and the superseded inventory then becomes ``closed``.

        Args:
            ticket_id: Ticket the new requirement belongs to, e.g. ``CHG-2041``; must
                match the superseded inventory's ticket.
            supersedes: Active inventory id being replaced, e.g. ``inv-2041-v1``.
            node_ids: Complete new required node-ID list (1-50 unique exact pytest node
                IDs in ``path::[Class::]name`` form) in the order to be numbered; the
                set must differ from the predecessor's.

        Returns:
            The new draft inventory header (inventory_id, status ``draft``,
            required_count, node_set_fingerprint, supersedes, created_at) or an error:
            ``unknown_inventory``, ``not_active``, ``ticket_mismatch``,
            ``invalid_manifest`` or ``unchanged_node_set``.
        """
        if not isinstance(ticket_id, str) or not ticket_id.strip():
            return _err(
                "invalid_manifest", "ticket_id must be a non-empty string", "ticket_id"
            )
        if not isinstance(supersedes, str) or not supersedes.strip():
            return _err(
                "unknown_inventory",
                "supersedes must name an inventory such as inv-2041-v1",
                "supersedes",
            )
        previous = self.config.inventories.get(supersedes)
        if previous is None:
            return _err(
                "unknown_inventory",
                "no inventory %s in this store" % supersedes,
                "supersedes",
            )
        if previous.status != "active":
            return _err(
                "not_active",
                "inventory %s is %s; only an active inventory can be superseded"
                % (supersedes, previous.status),
                "supersedes",
            )
        if previous.ticket_id != ticket_id:
            return _err(
                "ticket_mismatch",
                "inventory %s belongs to %s, not %s"
                % (supersedes, previous.ticket_id, ticket_id),
                "ticket_id",
            )
        if not isinstance(node_ids, list) or not node_ids:
            return _err(
                "invalid_manifest",
                "node_ids must be a non-empty list of pytest node ids",
                "node_ids",
            )
        if len(node_ids) > 50:
            return _err(
                "invalid_manifest",
                "node_ids may hold at most 50 entries, got %d" % len(node_ids),
                "node_ids",
            )
        seen = set()
        for index, node_id in enumerate(node_ids):
            if not _valid_node_id(node_id):
                return _err(
                    "invalid_manifest",
                    "node_ids[%d] %r is not a well-formed pytest node id such as "
                    "'tests/test_x.py::test_y'" % (index, node_id),
                    "node_ids",
                )
            if node_id in seen:
                return _err(
                    "invalid_manifest",
                    "node_ids[%d] %r is duplicated; each required node id may appear once"
                    % (index, node_id),
                    "node_ids",
                )
            seen.add(node_id)
        previous_ids = {row.node_id for row in self._nodes_of(supersedes)}
        if seen == previous_ids:
            return _err(
                "unchanged_node_set",
                "node_ids match %s exactly; an unchanged set reuses the existing inventory"
                % supersedes,
                "node_ids",
            )

        match = _VERSIONED.match(supersedes)
        if match is not None:
            prefix = match.group("prefix")
            number = int(match.group("num")) + 1
        else:
            prefix = supersedes + "-v"
            number = 2
        new_id = "%s%d" % (prefix, number)
        while new_id in self.config.inventories:
            number += 1
            new_id = "%s%d" % (prefix, number)

        inventory = RegressionInventory(
            inventory_id=new_id,
            ticket_id=previous.ticket_id,
            service=previous.service,
            branch=previous.branch,
            status="draft",
            supersedes=supersedes,
            node_set_fingerprint=_fingerprint(node_ids),
            created_at=self.config.current_time,
            created_by=REVIEWER,
        )
        roster = _mk_nodes(new_id, node_ids)

        self.config.inventories[new_id] = inventory
        self.config.inventory_nodes[new_id] = roster
        return self._inventory_body(inventory)


DATABASE_SCHEMA = [
    RegressionInventory,
    InventoryNode,
    BaseRevisionReference,
    ManifestNode,
    ManifestTotals,
    RunManifestImport,
    ManifestReview,
    MainModel,
]

TOOL_CLASS = PatchTests
