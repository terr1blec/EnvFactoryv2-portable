"""ContactGraph - ClientDesk member: client-scoped identity graph.

Every operation, envelope and identifier here is simulator-local and unverified
against any vendor API. State lives entirely in ``self.config``.
"""

import re
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


OPENING_INSTANT = "2026-10-06T09:00:00+00:00"
ERASED_MARKER = "[erased]"

NodeKind = Literal["person", "organization", "project"]
RelationType = Literal["works_at", "has_project"]
EdgeStatus = Literal["active", "removed"]
ObservationStatus = Literal["active", "superseded", "removed", "erased"]

NODE_KINDS = ("person", "organization", "project")
RELATION_TYPES = ("works_at", "has_project")

# Runs of digits, spaces and phone punctuation used to recognise formatted copies
# of an erased payload such as ``0117 555 0104`` or ``(0117) 555-0104``.
_PHONE_LIKE = re.compile(r"\+?\d[\d\s().\-]{4,}\d")


def _digit_key(text: str) -> str:
    """Digits-only projection used to recognise formatted copies of one payload."""
    return "".join(char for char in text if char.isdigit())


def _scrub_text_value(value: str, payload: str, keys: List[str]) -> str:
    """Replace every retrievable copy of an erased payload with the marker."""
    if not value:
        return value
    out = value.replace(payload, ERASED_MARKER) if payload else value

    def _replace(match: "re.Match[str]") -> str:
        key = _digit_key(match.group(0))
        if key and key in keys:
            return ERASED_MARKER
        return match.group(0)

    return _PHONE_LIKE.sub(_replace, out)


class GraphNode(BaseModel):
    node_id: str = Field(description="Member-local namespaced node identifier.")
    client_scope: str = Field(description="Selected CL-### scope that owns the node.")
    kind: NodeKind = Field(description="person, organization or project.")
    display_name: str = Field(description="Human-readable name used by name search.")
    external_refs: Dict[str, str] = Field(
        default_factory=dict,
        description="Opaque refs such as client_ref CL-### and project_ref PR-###.",
    )
    attributes: Dict[str, str] = Field(
        default_factory=dict, description="Small string-to-string descriptors."
    )
    source_refs: List[str] = Field(
        default_factory=list, description="Reference strings supporting the node."
    )
    recorded_at: str = Field(description="ISO-8601 instant the node was recorded.")
    updated_at: str = Field(description="ISO-8601 instant of the last correction.")


class GraphEdge(BaseModel):
    edge_id: str = Field(description="Member-local namespaced edge identifier.")
    client_scope: str = Field(description="Owning CL-### scope; both endpoints match it.")
    from_node_id: str = Field(description="Source node_id in the same client scope.")
    to_node_id: str = Field(description="Target node_id in the same client scope.")
    relation_type: RelationType = Field(description="works_at or has_project.")
    source_refs: List[str] = Field(
        default_factory=list, description="Reference strings supporting the relationship."
    )
    status: EdgeStatus = Field(description="active or removed; removed edges stay inspectable.")
    recorded_at: str = Field(description="ISO-8601 instant the edge was created.")
    removed_at: Optional[str] = Field(default=None, description="ISO-8601 removal instant.")
    removal_reason: Optional[str] = Field(
        default=None, description="Content-free removal reason."
    )


class GraphObservation(BaseModel):
    observation_id: str = Field(description="Member-local namespaced observation identifier.")
    client_scope: str = Field(description="Owning CL-### scope; the subject matches it.")
    subject_node_id: str = Field(description="Node the observation is about.")
    text: Optional[str] = Field(
        default=None,
        description="Payload; retained for active and superseded rows, null once removed or erased.",
    )
    source_refs: List[str] = Field(
        default_factory=list, description="At least one reference such as VIS-104-03."
    )
    observed_at: str = Field(description="ISO-8601 source date-time of the fact.")
    recorded_at: str = Field(description="ISO-8601 instant the observation was inserted.")
    status: ObservationStatus = Field(
        description="active, superseded, removed or erased; erased is terminal."
    )
    superseded_by: Optional[str] = Field(
        default=None, description="Replacement observation_id when superseded."
    )
    removed_at: Optional[str] = Field(
        default=None, description="ISO-8601 instant of ordinary retraction."
    )
    removal_reason: Optional[str] = Field(
        default=None, description="Content-free retraction reason."
    )
    erased_at: Optional[str] = Field(default=None, description="ISO-8601 erasure instant.")
    erasure_ref: Optional[str] = Field(
        default=None, description="Operator-supplied ProfileStore forget receipt reference."
    )
    requester_scope: Optional[str] = Field(
        default=None, description="Client scope that requested the erasure."
    )
    receipt_id: Optional[str] = Field(
        default=None, description="Runtime-owned content-free erasure receipt id."
    )


class ErasureReceipt(BaseModel):
    receipt_id: str = Field(description="Runtime-generated content-free receipt identifier.")
    client_scope: str = Field(description="Owning scope of the erased observation.")
    observation_id: str = Field(description="Erased observation identifier.")
    subject_node_id: str = Field(description="Node the erased observation was about.")
    erased_at: str = Field(description="ISO-8601 erasure instant.")
    erasure_ref: str = Field(description="Operator-supplied forget receipt reference.")
    requester_scope: str = Field(description="Client scope that requested the erasure.")
    description: str = Field(description="Content-free phrase such as payload removed.")


def _seed_nodes() -> Dict[str, GraphNode]:
    at = OPENING_INSTANT
    rows = [
        GraphNode(
            node_id="node:CL-104:person:alex-morgan",
            client_scope="CL-104",
            kind="person",
            display_name="Alex Morgan",
            external_refs={"client_ref": "CL-104"},
            attributes={},
            source_refs=["FOLLOW-104"],
            recorded_at=at,
            updated_at=at,
        ),
        GraphNode(
            node_id="node:CL-104:organization:north-quay-books",
            client_scope="CL-104",
            kind="organization",
            display_name="North Quay Books",
            external_refs={"client_ref": "CL-104"},
            attributes={},
            source_refs=["FOLLOW-104"],
            recorded_at=at,
            updated_at=at,
        ),
        GraphNode(
            node_id="node:CL-104:project:autumn-pack",
            client_scope="CL-104",
            kind="project",
            display_name="PR-104 Autumn Pack",
            external_refs={"client_ref": "CL-104", "project_ref": "PR-104"},
            attributes={},
            source_refs=["FOLLOW-104"],
            recorded_at=at,
            updated_at=at,
        ),
        GraphNode(
            node_id="node:CL-208:person:alex-morgan",
            client_scope="CL-208",
            kind="person",
            display_name="Alex Morgan",
            external_refs={"client_ref": "CL-208"},
            attributes={},
            source_refs=["FOLLOW-208"],
            recorded_at=at,
            updated_at=at,
        ),
        GraphNode(
            node_id="node:CL-208:organization:orchard-school",
            client_scope="CL-208",
            kind="organization",
            display_name="Orchard School",
            external_refs={"client_ref": "CL-208"},
            attributes={},
            source_refs=["FOLLOW-208"],
            recorded_at=at,
            updated_at=at,
        ),
        GraphNode(
            node_id="node:CL-208:project:school-guide",
            client_scope="CL-208",
            kind="project",
            display_name="PR-208 School Guide",
            external_refs={"client_ref": "CL-208", "project_ref": "PR-208"},
            attributes={},
            source_refs=["FOLLOW-208"],
            recorded_at=at,
            updated_at=at,
        ),
    ]
    return {row.node_id: row for row in rows}


def _seed_edges() -> Dict[str, GraphEdge]:
    at = OPENING_INSTANT
    rows = [
        GraphEdge(
            edge_id=(
                "edge:CL-104:works_at:node:CL-104:person:alex-morgan:"
                "node:CL-104:organization:north-quay-books"
            ),
            client_scope="CL-104",
            from_node_id="node:CL-104:person:alex-morgan",
            to_node_id="node:CL-104:organization:north-quay-books",
            relation_type="works_at",
            source_refs=["FOLLOW-104"],
            status="active",
            recorded_at=at,
            removed_at=None,
            removal_reason=None,
        ),
        GraphEdge(
            edge_id=(
                "edge:CL-104:has_project:node:CL-104:organization:north-quay-books:"
                "node:CL-104:project:autumn-pack"
            ),
            client_scope="CL-104",
            from_node_id="node:CL-104:organization:north-quay-books",
            to_node_id="node:CL-104:project:autumn-pack",
            relation_type="has_project",
            source_refs=["FOLLOW-104"],
            status="active",
            recorded_at=at,
            removed_at=None,
            removal_reason=None,
        ),
        GraphEdge(
            edge_id=(
                "edge:CL-208:works_at:node:CL-208:person:alex-morgan:"
                "node:CL-208:organization:orchard-school"
            ),
            client_scope="CL-208",
            from_node_id="node:CL-208:person:alex-morgan",
            to_node_id="node:CL-208:organization:orchard-school",
            relation_type="works_at",
            source_refs=["FOLLOW-208"],
            status="active",
            recorded_at=at,
            removed_at=None,
            removal_reason=None,
        ),
        GraphEdge(
            edge_id=(
                "edge:CL-208:has_project:node:CL-208:organization:orchard-school:"
                "node:CL-208:project:school-guide"
            ),
            client_scope="CL-208",
            from_node_id="node:CL-208:organization:orchard-school",
            to_node_id="node:CL-208:project:school-guide",
            relation_type="has_project",
            source_refs=["FOLLOW-208"],
            status="active",
            recorded_at=at,
            removed_at=None,
            removal_reason=None,
        ),
    ]
    return {row.edge_id: row for row in rows}


def _seed_observations() -> Dict[str, GraphObservation]:
    at = OPENING_INSTANT
    rows = [
        GraphObservation(
            observation_id="obs:CL-104:phone",
            client_scope="CL-104",
            subject_node_id="node:CL-104:person:alex-morgan",
            text="0117-555-0104",
            source_refs=["VIS-104-03"],
            observed_at="2026-10-01T10:00:00+00:00",
            recorded_at=at,
            status="active",
        ),
        GraphObservation(
            observation_id="obs:CL-208:logo",
            client_scope="CL-208",
            subject_node_id="node:CL-208:organization:orchard-school",
            text="Prefers the orange logo for Orchard School materials",
            source_refs=["FOLLOW-208"],
            observed_at="2026-09-30T10:00:00+00:00",
            recorded_at=at,
            status="active",
        ),
    ]
    return {row.observation_id: row for row in rows}


class ContactGraphState(BaseModel):
    current_time: str = Field(
        default=OPENING_INSTANT, description="Runtime-owned logical clock (ISO-8601)."
    )
    nodes: Dict[str, GraphNode] = Field(
        default_factory=_seed_nodes, description="Graph nodes keyed by namespaced node_id."
    )
    edges: Dict[str, GraphEdge] = Field(
        default_factory=_seed_edges, description="Graph edges keyed by namespaced edge_id."
    )
    observations: Dict[str, GraphObservation] = Field(
        default_factory=_seed_observations,
        description="Observations keyed by namespaced observation_id.",
    )
    erasures: Dict[str, ErasureReceipt] = Field(
        default_factory=dict,
        description="Runtime-owned erasure receipts keyed by receipt_id.",
    )


AUTHORING_POLICY = {
    "seed": ["/nodes", "/edges", "/observations"],
    "advance": [],
    "protected": ["/erasures"],
    "collections": {
        "/nodes": {"key": "node_id"},
        "/edges": {"key": "edge_id"},
        "/observations": {"key": "observation_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the ContactGraph state."""
    try:
        old = ContactGraphState.model_validate(before)
        new = ContactGraphState.model_validate(after)
    except Exception as exc:  # pragma: no cover - defensive
        raise ValueError(f"authoring produced an unloadable ContactGraph state: {exc}") from exc

    if old.erasures != new.erasures:
        raise ValueError(
            "erasures: runtime-owned erasure receipts may not be created, changed or deleted by authors"
        )

    for key, node in new.nodes.items():
        if key != node.node_id:
            raise ValueError(f"node {key}: node_id must equal its key ({node.node_id!r})")
        client_ref = node.external_refs.get("client_ref")
        if client_ref is not None and client_ref != node.client_scope:
            raise ValueError(
                f"node {key}: external_refs.client_ref {client_ref!r} must equal "
                f"client_scope {node.client_scope!r}"
            )

    for pid, project in new.nodes.items():
        if project.kind != "project":
            continue
        ref = project.external_refs.get("project_ref")
        if ref is None:
            continue
        for other_id, other in new.nodes.items():
            if (
                other.kind == "project"
                and other.external_refs.get("project_ref") == ref
                and other.client_scope != project.client_scope
            ):
                raise ValueError(
                    f"project node {pid}: project_ref {ref!r} is already owned by client scope "
                    f"{other.client_scope!r} (node {other_id})"
                )

    for key, edge in new.edges.items():
        if key != edge.edge_id:
            raise ValueError(f"edge {key}: edge_id must equal its key ({edge.edge_id!r})")
        endpoints = {}
        for side in ("from_node_id", "to_node_id"):
            nid = getattr(edge, side)
            node = new.nodes.get(nid)
            if node is None or node.client_scope != edge.client_scope:
                raise ValueError(
                    f"edge {key}: {side} {nid!r} must exist in client scope "
                    f"{edge.client_scope!r}"
                )
            endpoints[side] = node
        src = endpoints["from_node_id"]
        dst = endpoints["to_node_id"]
        if edge.relation_type == "works_at" and (src.kind != "person" or dst.kind != "organization"):
            raise ValueError(f"edge {key}: works_at requires a person -> organization pair")
        if edge.relation_type == "has_project" and (
            src.kind != "organization" or dst.kind != "project"
        ):
            raise ValueError(f"edge {key}: has_project requires an organization -> project pair")

    for key, obs in new.observations.items():
        if key != obs.observation_id:
            raise ValueError(
                f"observation {key}: observation_id must equal its key ({obs.observation_id!r})"
            )
        subject = new.nodes.get(obs.subject_node_id)
        if subject is None or subject.client_scope != obs.client_scope:
            raise ValueError(
                f"observation {key}: subject_node_id {obs.subject_node_id!r} must exist in "
                f"client scope {obs.client_scope!r}"
            )
        if not obs.source_refs:
            raise ValueError(f"observation {key}: source_refs must contain at least one reference")
        if obs.status == "erased" and obs.text is not None:
            raise ValueError(f"observation {key}: an erased observation must carry no text payload")
        previous = old.observations.get(key)
        if previous is not None:
            if previous.status == "erased" and previous != obs:
                raise ValueError(
                    f"observation {key}: erased observations are terminal and may not be changed"
                )
            if (
                previous.client_scope != obs.client_scope
                or previous.subject_node_id != obs.subject_node_id
            ):
                raise ValueError(
                    f"observation {key}: client_scope and subject_node_id are immutable"
                )


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _need_scope(value) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise _Refusal(
            "invalid_client_scope",
            "client_scope must be a non-empty CL-### style reference",
            "client_scope",
        )
    return value


def _need_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if not allow_empty and value == "":
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string", field)
    return value


def _need_kind(value) -> str:
    if not isinstance(value, str) or value not in NODE_KINDS:
        raise _Refusal(
            "invalid_kind", "kind must be one of person, organization or project", "kind"
        )
    return value


def _need_relation(value) -> str:
    if not isinstance(value, str) or value not in RELATION_TYPES:
        raise _Refusal(
            "invalid_relation_type", "relation_type must be works_at or has_project", "relation_type"
        )
    return value


def _need_refs(value, field: str, required: bool) -> List[str]:
    if value is None:
        if required:
            raise _Refusal(
                "invalid_source_refs", f"{field} must contain at least one reference string", field
            )
        return []
    if not isinstance(value, list):
        raise _Refusal("invalid_source_refs", f"{field} must be a list of reference strings", field)
    refs: List[str] = []
    for item in value:
        if not isinstance(item, str) or item == "":
            raise _Refusal(
                "invalid_source_refs", f"{field} must contain non-empty reference strings", field
            )
        refs.append(item)
    if required and not refs:
        raise _Refusal(
            "invalid_source_refs", f"{field} must contain at least one reference string", field
        )
    return refs


def _need_str_map(value, field: str) -> Dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _Refusal("invalid_argument", f"{field} must be an object of string values", field)
    result: Dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise _Refusal("invalid_argument", f"{field} must map strings to strings", field)
        result[key] = item
    return result


def _parse_instant(raw) -> datetime:
    if not isinstance(raw, str) or raw.strip() == "":
        raise ValueError("not an ISO-8601 date-time string")
    text = raw.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _slug(text: str) -> str:
    chars: List[str] = []
    for char in text.lower():
        if char.isalnum():
            chars.append(char)
        elif chars and chars[-1] != "-":
            chars.append("-")
    slug = "".join(chars).strip("-")
    return slug or "entry"


def _node_out(node: GraphNode) -> dict:
    return {
        "node_id": node.node_id,
        "client_scope": node.client_scope,
        "kind": node.kind,
        "display_name": node.display_name,
        "external_refs": dict(node.external_refs),
        "attributes": dict(node.attributes),
        "source_refs": list(node.source_refs),
        "recorded_at": node.recorded_at,
        "updated_at": node.updated_at,
    }


def _edge_out(edge: GraphEdge) -> dict:
    return {
        "edge_id": edge.edge_id,
        "client_scope": edge.client_scope,
        "from_node_id": edge.from_node_id,
        "to_node_id": edge.to_node_id,
        "relation_type": edge.relation_type,
        "source_refs": list(edge.source_refs),
        "status": edge.status,
        "recorded_at": edge.recorded_at,
        "removed_at": edge.removed_at,
        "removal_reason": edge.removal_reason,
    }


def _obs_out(obs: GraphObservation) -> dict:
    text = obs.text if obs.status in ("active", "superseded") else None
    return {
        "observation_id": obs.observation_id,
        "client_scope": obs.client_scope,
        "subject_node_id": obs.subject_node_id,
        "text": text,
        "source_refs": list(obs.source_refs),
        "observed_at": obs.observed_at,
        "recorded_at": obs.recorded_at,
        "status": obs.status,
        "superseded_by": obs.superseded_by,
        "removed_at": obs.removed_at,
        "removal_reason": obs.removal_reason,
        "erased_at": obs.erased_at,
        "erasure_ref": obs.erasure_ref,
        "requester_scope": obs.requester_scope,
        "receipt_id": obs.receipt_id,
    }


def _receipt_out(receipt: ErasureReceipt) -> dict:
    return {
        "receipt_id": receipt.receipt_id,
        "client_scope": receipt.client_scope,
        "observation_id": receipt.observation_id,
        "subject_node_id": receipt.subject_node_id,
        "erased_at": receipt.erased_at,
        "erasure_ref": receipt.erasure_ref,
        "requester_scope": receipt.requester_scope,
        "description": receipt.description,
    }


class ContactGraph:
    """Client-scoped identity graph member of the ClientDesk ecosystem."""

    def __init__(self, config: dict) -> None:
        self.config = ContactGraphState(**config)

    # ------------------------------------------------------------------ reads

    @tool
    def search_nodes(
        self,
        query: str,
        kind: Optional[Literal["person", "organization", "project"]] = None,
        limit: int = 20,
    ) -> dict:
        """Search display names across all client scopes to resolve same-name clients.

        Case-folded substring/token match on display names only; observations and
        attributes are never searched. This is the single intentional cross-scope read
        and returns safe identity projections, never private graph payloads. No writes.

        Args:
            query: Display-name text to match; must not be empty or whitespace only.
            kind: Optional filter of person, organization or project; omit for all kinds.
            limit: Maximum matches returned; positive integer, default 20.

        Returns:
            dict with matches (node_id, kind, display_name, client_scope, external_refs,
            organization_display_name) ordered by client_scope, kind and node_id, plus
            match_count and ambiguous; or an error envelope.
        """
        try:
            if not isinstance(query, str) or query.strip() == "":
                raise _Refusal(
                    "invalid_query", "query must be a non-empty string", "query"
                )
            kind_filter = None
            if kind is not None:
                kind_filter = _need_kind(kind)
            if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
                raise _Refusal("invalid_limit", "limit must be a positive integer", "limit")
            folded = query.strip().casefold()
            tokens = [token for token in folded.split() if token]
            hits: List[GraphNode] = []
            for node in self.config.nodes.values():
                if kind_filter is not None and node.kind != kind_filter:
                    continue
                name = node.display_name.casefold()
                if folded in name or any(token in name for token in tokens):
                    hits.append(node)
            hits.sort(key=lambda node: (node.client_scope, node.kind, node.node_id))
            selected = hits[:limit]
            matches = []
            for node in selected:
                matches.append(
                    {
                        "node_id": node.node_id,
                        "kind": node.kind,
                        "display_name": node.display_name,
                        "client_scope": node.client_scope,
                        "external_refs": dict(node.external_refs),
                        "organization_display_name": self._organization_name(node),
                    }
                )
            return {
                "matches": matches,
                "match_count": len(matches),
                "ambiguous": len(matches) > 1,
            }
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def open_node(self, client_scope: str, node_id: str) -> dict:
        """Open one node inside the selected client scope with its relationships and observations.

        Only the caller-selected scope is read. A node owned by another client scope is
        refused without echoing foreign payloads. Active incident edges are returned with
        every observation about the node; removed and erased observations appear as
        content-free stubs. No writes.

        Args:
            client_scope: Selected CL-### scope carried from the open case.
            node_id: Namespaced node id from search_nodes or read_graph.

        Returns:
            dict with node, edges (active incident edges) and observations; erased or
            removed observations carry no text. Or an error envelope.
        """
        try:
            scope = _need_scope(client_scope)
            nid = _need_str(node_id, "node_id")
            node = self._node_in_scope(scope, nid)
            edges = [
                _edge_out(edge)
                for edge in sorted(self.config.edges.values(), key=lambda e: e.edge_id)
                if edge.client_scope == scope
                and edge.status == "active"
                and (edge.from_node_id == nid or edge.to_node_id == nid)
            ]
            observations = [
                _obs_out(obs)
                for obs in self._scope_observations(scope)
                if obs.subject_node_id == nid
            ]
            return {
                "node": _node_out(node),
                "edges": edges,
                "observations": observations,
            }
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def read_graph(self, client_scope: str) -> dict:
        """Reload the complete private graph of one client scope.

        Returns every node, every edge including removed stubs, every observation
        including active/superseded payloads and removed/erased stubs, and every erasure
        receipt for exactly the selected scope. Another client's graph is never returned.
        No writes.

        Args:
            client_scope: Selected CL-### scope whose private graph is read.

        Returns:
            dict with client_scope, nodes, edges, observations and erasures arrays
            (empty for an unknown scope); tombstone stubs carry no payload.
        """
        try:
            scope = _need_scope(client_scope)
            nodes = [
                _node_out(node)
                for node in sorted(self.config.nodes.values(), key=lambda n: n.node_id)
                if node.client_scope == scope
            ]
            edges = [
                _edge_out(edge)
                for edge in sorted(self.config.edges.values(), key=lambda e: e.edge_id)
                if edge.client_scope == scope
            ]
            observations = [_obs_out(obs) for obs in self._scope_observations(scope)]
            erasures = [
                _receipt_out(receipt)
                for receipt in sorted(
                    (
                        receipt
                        for receipt in self.config.erasures.values()
                        if receipt.client_scope == scope
                    ),
                    key=lambda r: (r.erased_at, r.receipt_id),
                )
            ]
            return {
                "client_scope": scope,
                "nodes": nodes,
                "edges": edges,
                "observations": observations,
                "erasures": erasures,
            }
        except _Refusal as refusal:
            return refusal.as_dict()

    # ----------------------------------------------------------------- writes

    @tool
    def add_node(
        self,
        client_scope: str,
        kind: Literal["person", "organization", "project"],
        display_name: str,
        external_refs: Optional[Dict[str, str]] = None,
        attributes: Optional[Dict[str, str]] = None,
        source_refs: Optional[List[str]] = None,
    ) -> dict:
        """Create a namespaced person, organization or project in a client scope.

        Creates a new node whose id is unique in the member namespace, stamped with the
        runtime current_time. A supplied external_refs.client_ref must equal client_scope
        and a project_ref already owned by another client scope is refused. Atomic.

        Args:
            client_scope: Selected CL-### scope that will own the node.
            kind: person, organization or project.
            display_name: Human-readable name; must be non-empty.
            external_refs: Optional opaque refs, e.g. {"client_ref": "CL-104"}.
            attributes: Optional string-to-string descriptors.
            source_refs: Optional reference strings such as FOLLOW-104 or VIS-104-02.

        Returns:
            dict with node (node_id, client_scope, kind, display_name, refs, attributes,
            source_refs, recorded_at, updated_at); or an error envelope with nothing written.
        """
        try:
            scope = _need_scope(client_scope)
            node_kind = _need_kind(kind)
            name = _need_str(display_name, "display_name")
            refs = self._checked_external_refs(external_refs, scope)
            attrs = _need_str_map(attributes, "attributes")
            sources = _need_refs(source_refs, "source_refs", required=False)
            now = self.config.current_time
            node_id = self._alloc_node_id(scope, node_kind, name)
            node = GraphNode(
                node_id=node_id,
                client_scope=scope,
                kind=node_kind,
                display_name=name,
                external_refs=refs,
                attributes=attrs,
                source_refs=sources,
                recorded_at=now,
                updated_at=now,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.nodes[node_id] = node
            self._commit(candidate)
            return {"node": _node_out(self.config.nodes[node_id])}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def update_node(
        self,
        client_scope: str,
        node_id: str,
        display_name: Optional[str] = None,
        external_refs: Optional[Dict[str, str]] = None,
        attributes: Optional[Dict[str, str]] = None,
        source_refs: Optional[List[str]] = None,
    ) -> dict:
        """Correct a node's display name, refs, attributes or source references in place.

        Namespaced identity and client scope never change. display_name, external_refs
        and attributes replace the stored values; source_refs are appended uniquely. The
        same client_ref/project_ref scope checks as add_node apply. Atomic.

        Args:
            client_scope: Selected CL-### scope that owns the node.
            node_id: Namespaced node id to correct.
            display_name: Optional replacement name; non-empty when supplied.
            external_refs: Optional replacement refs object.
            attributes: Optional replacement string-to-string attribute map.
            source_refs: Optional reference strings to append uniquely.

        Returns:
            dict with the updated node (fresh updated_at); or an error envelope with
            nothing written.
        """
        try:
            scope = _need_scope(client_scope)
            nid = _need_str(node_id, "node_id")
            if display_name is None and external_refs is None and attributes is None and source_refs is None:
                raise _Refusal(
                    "no_fields",
                    "supply at least one of display_name, external_refs, attributes or source_refs",
                    None,
                )
            node = self._node_in_scope(scope, nid)
            updated = node.model_copy(deep=True)
            if display_name is not None:
                updated.display_name = _need_str(display_name, "display_name")
            if external_refs is not None:
                updated.external_refs = self._checked_external_refs(external_refs, scope)
            if attributes is not None:
                updated.attributes = _need_str_map(attributes, "attributes")
            if source_refs is not None:
                for ref in _need_refs(source_refs, "source_refs", required=False):
                    if ref not in updated.source_refs:
                        updated.source_refs.append(ref)
            updated.updated_at = self.config.current_time
            candidate = self.config.model_copy(deep=True)
            candidate.nodes[nid] = updated
            self._commit(candidate)
            return {"node": _node_out(self.config.nodes[nid])}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def add_edge(
        self,
        client_scope: str,
        from_node_id: str,
        to_node_id: str,
        relation_type: Literal["works_at", "has_project"],
        source_refs: Optional[List[str]] = None,
    ) -> dict:
        """Create a first-class works_at or has_project relationship inside one client scope.

        Both endpoints must already exist in the selected scope and their kinds must match
        the relation catalogue (person to organization, organization to project). A
        duplicate active edge with the same endpoints and type is refused. Atomic.

        Args:
            client_scope: Selected CL-### scope that owns both endpoints.
            from_node_id: Source node id in the same client scope.
            to_node_id: Target node id in the same client scope.
            relation_type: works_at (person to organization) or has_project (organization
                to project).
            source_refs: Optional reference strings supporting the relationship.

        Returns:
            dict with edge (edge_id, endpoints, relation_type, source_refs, status active,
            recorded_at); or an error envelope with nothing written.
        """
        try:
            scope = _need_scope(client_scope)
            frm = self._node_in_scope(scope, _need_str(from_node_id, "from_node_id"))
            to = self._node_in_scope(scope, _need_str(to_node_id, "to_node_id"))
            relation = _need_relation(relation_type)
            self._check_relation_kinds(relation, frm, to)
            sources = _need_refs(source_refs, "source_refs", required=False)
            for edge in self.config.edges.values():
                if (
                    edge.status == "active"
                    and edge.client_scope == scope
                    and edge.from_node_id == frm.node_id
                    and edge.to_node_id == to.node_id
                    and edge.relation_type == relation
                ):
                    raise _Refusal(
                        "duplicate_edge",
                        "an active edge with the same endpoints and relation_type already exists",
                        "relation_type",
                    )
            now = self.config.current_time
            edge_id = self._alloc_edge_id(scope, relation, frm.node_id, to.node_id)
            edge = GraphEdge(
                edge_id=edge_id,
                client_scope=scope,
                from_node_id=frm.node_id,
                to_node_id=to.node_id,
                relation_type=relation,
                source_refs=sources,
                status="active",
                recorded_at=now,
                removed_at=None,
                removal_reason=None,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.edges[edge_id] = edge
            self._commit(candidate)
            return {"edge": _edge_out(self.config.edges[edge_id])}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def delete_edge(self, client_scope: str, edge_id: str, reason: str) -> dict:
        """Retract an edge, leaving an inspectable removed-edge stub.

        The edge must be active and owned by the selected scope. Its endpoints and other
        edges are untouched; a removed edge keeps its identifiers and timestamps but
        carries no payload. Atomic.

        Args:
            client_scope: Selected CL-### scope that owns the edge.
            edge_id: Namespaced edge id to remove.
            reason: Content-free removal reason; non-empty.

        Returns:
            dict with the removed edge stub (status removed, removed_at, removal_reason);
            or an error envelope with nothing written.
        """
        try:
            scope = _need_scope(client_scope)
            eid = _need_str(edge_id, "edge_id")
            why = _need_str(reason, "reason")
            edge = self._edge_in_scope(scope, eid)
            if edge.status != "active":
                raise _Refusal(
                    "edge_not_active", "only an active edge can be removed", "edge_id"
                )
            updated = edge.model_copy(deep=True)
            updated.status = "removed"
            updated.removed_at = self.config.current_time
            updated.removal_reason = why
            candidate = self.config.model_copy(deep=True)
            candidate.edges[eid] = updated
            self._commit(candidate)
            return {"edge": _edge_out(self.config.edges[eid])}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def add_observation(
        self,
        client_scope: str,
        subject_node_id: str,
        text: str,
        source_refs: List[str],
        observed_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Attach a source-referenced fact about a node in the selected client scope.

        Creates an active observation. observed_at defaults to the runtime current_time,
        may be historical, and may not be strictly future. At least one source reference
        is required so later corrections and erasures have an auditable origin. Atomic.

        Args:
            client_scope: Selected CL-### scope that owns the subject node.
            subject_node_id: Node id in the same client scope.
            text: Observation payload; must be non-empty.
            source_refs: At least one reference string such as VIS-104-03.
            observed_at: Optional ISO-8601 source date-time; defaults to current_time.

        Returns:
            dict with the new active observation (observation_id, text, refs, timestamps,
            status); or an error envelope with nothing written.
        """
        try:
            scope = _need_scope(client_scope)
            subject = self._node_in_scope(scope, _need_str(subject_node_id, "subject_node_id"))
            payload = _need_str(text, "text")
            sources = _need_refs(source_refs, "source_refs", required=True)
            stamp = self._resolved_observed_at(observed_at)
            now = self.config.current_time
            observation_id = self._alloc_observation_id(scope)
            observation = GraphObservation(
                observation_id=observation_id,
                client_scope=scope,
                subject_node_id=subject.node_id,
                text=payload,
                source_refs=sources,
                observed_at=stamp,
                recorded_at=now,
                status="active",
            )
            candidate = self.config.model_copy(deep=True)
            candidate.observations[observation_id] = observation
            self._commit(candidate)
            return {"observation": _obs_out(self.config.observations[observation_id])}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def supersede_observation(
        self,
        client_scope: str,
        observation_id: str,
        new_text: str,
        source_refs: List[str],
        observed_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Correct an active observation by superseding it with a replacement revision.

        The old row becomes superseded and keeps its payload (supersession is not
        erasure); a new active observation carries the replacement text and at least one
        source reference. observed_at defaults to current_time and may not be future.
        Atomic.

        Args:
            client_scope: Selected CL-### scope that owns the observation.
            observation_id: Active observation id to supersede.
            new_text: Replacement payload; must be non-empty.
            source_refs: At least one reference string for the replacement.
            observed_at: Optional ISO-8601 source date-time for the replacement.

        Returns:
            dict with superseded_observation (status superseded, superseded_by) and
            new_observation; or an error envelope with nothing written.
        """
        try:
            scope = _need_scope(client_scope)
            oid = _need_str(observation_id, "observation_id")
            payload = _need_str(new_text, "new_text")
            sources = _need_refs(source_refs, "source_refs", required=True)
            stamp = self._resolved_observed_at(observed_at)
            observation = self._observation_in_scope(scope, oid)
            if observation.status != "active":
                raise _Refusal(
                    "observation_not_active",
                    "only an active observation can be superseded",
                    "observation_id",
                )
            now = self.config.current_time
            replacement_id = self._alloc_observation_id(scope)
            candidate = self.config.model_copy(deep=True)
            previous = candidate.observations[oid]
            previous.status = "superseded"
            previous.superseded_by = replacement_id
            candidate.observations[replacement_id] = GraphObservation(
                observation_id=replacement_id,
                client_scope=scope,
                subject_node_id=previous.subject_node_id,
                text=payload,
                source_refs=sources,
                observed_at=stamp,
                recorded_at=now,
                status="active",
            )
            self._commit(candidate)
            return {
                "superseded_observation": _obs_out(self.config.observations[oid]),
                "new_observation": _obs_out(self.config.observations[replacement_id]),
            }
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def remove_observation(self, client_scope: str, observation_id: str, reason: str) -> dict:
        """Retract an active observation as an ordinary void, keeping a content-free stub.

        The payload is withdrawn from every public read but this is not privacy erasure;
        the identifier, subject, refs and timestamps stay inspectable. Only an active
        observation can be removed, and an erased observation is terminal. Atomic.

        Args:
            client_scope: Selected CL-### scope that owns the observation.
            observation_id: Active observation id to retract.
            reason: Content-free retraction reason; non-empty.

        Returns:
            dict with the removed observation stub (status removed, removed_at,
            removal_reason, no text); or an error envelope with nothing written.
        """
        try:
            scope = _need_scope(client_scope)
            oid = _need_str(observation_id, "observation_id")
            why = _need_str(reason, "reason")
            observation = self._observation_in_scope(scope, oid)
            if observation.status == "erased":
                raise _Refusal(
                    "erased_terminal", "an erased observation cannot be removed", "observation_id"
                )
            if observation.status != "active":
                raise _Refusal(
                    "observation_not_active",
                    "only an active observation can be removed",
                    "observation_id",
                )
            updated = observation.model_copy(deep=True)
            updated.status = "removed"
            updated.text = None
            updated.removed_at = self.config.current_time
            updated.removal_reason = why
            candidate = self.config.model_copy(deep=True)
            candidate.observations[oid] = updated
            self._commit(candidate)
            return {"observation": _obs_out(self.config.observations[oid])}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def erase_observation(self, client_scope: str, observation_id: str, erasure_ref: str) -> dict:
        """Privacy-erase an observation payload using a carried ProfileStore forget receipt.

        Destroys the payload, scrubs it and its formatted copies from every
        ContactGraph-owned retrievable text in the same client scope (node names,
        attributes, other observation text, removal reasons), and leaves a content-free
        tombstone plus a receipt for downstream citation. Repeating the call returns the
        same receipt without re-exposing content. Erasure is terminal and local to this
        member. Atomic.

        Args:
            client_scope: Selected CL-### scope that owns the observation.
            observation_id: Observation id whose payload is erased.
            erasure_ref: Non-empty ProfileStore forget receipt reference, e.g.
                FORGET-VIS-104-03.

        Returns:
            dict with receipt (receipt_id, scope, observation, erased_at, erasure_ref,
            description) and the erased observation stub; or an error envelope.
        """
        try:
            scope = _need_scope(client_scope)
            oid = _need_str(observation_id, "observation_id")
            reference = _need_str(erasure_ref, "erasure_ref")
            observation = self._observation_in_scope(scope, oid)
            if observation.status == "erased":
                receipt = None
                if observation.receipt_id is not None:
                    receipt = self.config.erasures.get(observation.receipt_id)
                if receipt is None:
                    raise _Refusal(
                        "erasure_receipt_missing",
                        "the erased observation has no stored receipt",
                        "observation_id",
                    )
                return {
                    "receipt": _receipt_out(receipt),
                    "observation": _obs_out(observation),
                }
            payload = observation.text
            now = self.config.current_time
            receipt_id = self._alloc_receipt_id(scope)
            candidate = self.config.model_copy(deep=True)
            target = candidate.observations[oid]
            target.text = None
            target.removal_reason = None
            target.status = "erased"
            target.erased_at = now
            target.erasure_ref = reference
            target.requester_scope = scope
            target.receipt_id = receipt_id
            if payload:
                self._scrub_payload(candidate, scope, payload)
            candidate.erasures[receipt_id] = ErasureReceipt(
                receipt_id=receipt_id,
                client_scope=scope,
                observation_id=oid,
                subject_node_id=target.subject_node_id,
                erased_at=now,
                erasure_ref=reference,
                requester_scope=scope,
                description="payload removed",
            )
            self._commit(candidate)
            return {
                "receipt": _receipt_out(self.config.erasures[receipt_id]),
                "observation": _obs_out(self.config.observations[oid]),
            }
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def list_erasures(self, client_scope: str) -> dict:
        """List content-free erasure tombstones and receipts for one client scope.

        Returns only receipts owned by the selected scope, ordered by erased_at then
        receipt_id, so an erasure can be cited downstream and inspected after the fact.
        No observation payload and no other client's data is returned. No writes.

        Args:
            client_scope: Selected CL-### scope whose erasure receipts are listed.

        Returns:
            dict with client_scope and erasures (receipt_id, observation_id,
            subject_node_id, erased_at, erasure_ref, requester_scope, description).
        """
        try:
            scope = _need_scope(client_scope)
            erasures = [
                _receipt_out(receipt)
                for receipt in sorted(
                    (
                        receipt
                        for receipt in self.config.erasures.values()
                        if receipt.client_scope == scope
                    ),
                    key=lambda r: (r.erased_at, r.receipt_id),
                )
            ]
            return {"client_scope": scope, "erasures": erasures}
        except _Refusal as refusal:
            return refusal.as_dict()

    # ---------------------------------------------------------------- helpers

    def _commit(self, candidate: ContactGraphState) -> None:
        self.config = ContactGraphState.model_validate(candidate.model_dump())

    def _node_in_scope(self, scope: str, node_id: str) -> GraphNode:
        node = self.config.nodes.get(node_id)
        if node is None:
            raise _Refusal("node_not_found", "no node with that node_id in ContactGraph", "node_id")
        if node.client_scope != scope:
            raise _Refusal(
                "scope_mismatch", "node_id is not in the selected client scope", "node_id"
            )
        return node

    def _edge_in_scope(self, scope: str, edge_id: str) -> GraphEdge:
        edge = self.config.edges.get(edge_id)
        if edge is None:
            raise _Refusal("edge_not_found", "no edge with that edge_id in ContactGraph", "edge_id")
        if edge.client_scope != scope:
            raise _Refusal(
                "scope_mismatch", "edge_id is not in the selected client scope", "edge_id"
            )
        return edge

    def _observation_in_scope(self, scope: str, observation_id: str) -> GraphObservation:
        observation = self.config.observations.get(observation_id)
        if observation is None:
            raise _Refusal(
                "observation_not_found",
                "no observation with that observation_id in ContactGraph",
                "observation_id",
            )
        if observation.client_scope != scope:
            raise _Refusal(
                "scope_mismatch",
                "observation_id is not in the selected client scope",
                "observation_id",
            )
        return observation

    def _scope_observations(self, scope: str) -> List[GraphObservation]:
        rows = [
            obs for obs in self.config.observations.values() if obs.client_scope == scope
        ]
        rows.sort(key=lambda obs: (obs.observed_at, obs.observation_id))
        return rows

    def _organization_name(self, node: GraphNode) -> Optional[str]:
        if node.kind == "organization":
            return node.display_name
        for edge in sorted(self.config.edges.values(), key=lambda e: e.edge_id):
            if edge.status != "active" or edge.client_scope != node.client_scope:
                continue
            if node.kind == "person" and edge.relation_type == "works_at" and edge.from_node_id == node.node_id:
                organization = self.config.nodes.get(edge.to_node_id)
                if organization is not None and organization.client_scope == node.client_scope:
                    return organization.display_name
            if node.kind == "project" and edge.relation_type == "has_project" and edge.to_node_id == node.node_id:
                organization = self.config.nodes.get(edge.from_node_id)
                if organization is not None and organization.client_scope == node.client_scope:
                    return organization.display_name
        return None

    def _checked_external_refs(self, value, scope: str) -> Dict[str, str]:
        refs = _need_str_map(value, "external_refs")
        client_ref = refs.get("client_ref")
        if client_ref is not None and client_ref != scope:
            raise _Refusal(
                "invalid_external_ref",
                "external_refs.client_ref must equal the selected client_scope",
                "external_refs",
            )
        project_ref = refs.get("project_ref")
        if project_ref is not None:
            for other in self.config.nodes.values():
                if (
                    other.kind == "project"
                    and other.external_refs.get("project_ref") == project_ref
                    and other.client_scope != scope
                ):
                    raise _Refusal(
                        "invalid_external_ref",
                        "external_refs.project_ref is already owned by a different client scope",
                        "external_refs",
                    )
        return refs

    @staticmethod
    def _check_relation_kinds(relation: str, from_node: GraphNode, to_node: GraphNode) -> None:
        if relation == "works_at":
            if from_node.kind != "person" or to_node.kind != "organization":
                raise _Refusal(
                    "relation_type_mismatch",
                    "works_at requires a person source and an organization target",
                    "relation_type",
                )
        elif relation == "has_project":
            if from_node.kind != "organization" or to_node.kind != "project":
                raise _Refusal(
                    "relation_type_mismatch",
                    "has_project requires an organization source and a project target",
                    "relation_type",
                )

    def _resolved_observed_at(self, value, field: str = "observed_at") -> str:
        if value is None:
            return self.config.current_time
        if not isinstance(value, str):
            raise _Refusal(
                "invalid_observed_at", f"{field} must be an ISO-8601 date-time string", field
            )
        try:
            instant = _parse_instant(value)
        except ValueError:
            raise _Refusal(
                "invalid_observed_at", f"{field} must be an ISO-8601 date-time string", field
            )
        try:
            now_instant = _parse_instant(self.config.current_time)
        except ValueError:
            now_instant = _parse_instant(OPENING_INSTANT)
        if instant > now_instant:
            raise _Refusal(
                "future_observed_at",
                f"{field} may not be later than the ContactGraph current time",
                field,
            )
        return instant.isoformat()

    def _alloc_node_id(self, scope: str, kind: str, display_name: str) -> str:
        base = f"node:{scope}:{kind}:{_slug(display_name)}"
        if base not in self.config.nodes:
            return base
        suffix = 2
        while f"{base}-{suffix}" in self.config.nodes:
            suffix += 1
        return f"{base}-{suffix}"

    def _alloc_edge_id(self, scope: str, relation: str, from_id: str, to_id: str) -> str:
        base = f"edge:{scope}:{relation}:{from_id}:{to_id}"
        if base not in self.config.edges:
            return base
        suffix = 2
        while f"{base}-{suffix}" in self.config.edges:
            suffix += 1
        return f"{base}-{suffix}"

    def _alloc_observation_id(self, scope: str) -> str:
        counter = 1
        while f"obs:{scope}:{counter}" in self.config.observations:
            counter += 1
        return f"obs:{scope}:{counter}"

    def _alloc_receipt_id(self, scope: str) -> str:
        counter = 1
        while f"ERASE-{scope}-{counter:02d}" in self.config.erasures:
            counter += 1
        return f"ERASE-{scope}-{counter:02d}"

    @classmethod
    def _scrub_payload(cls, state: ContactGraphState, scope: str, payload: str) -> None:
        """Remove the payload and its formatted copies from this scope's text fields.

        Exact occurrences are replaced, and any phone-shaped token whose digits equal
        the erased digits is replaced as well, so a spaced or punctuated copy of the
        same number cannot survive in a node name, attribute, observation or reason.
        """
        digits = _digit_key(payload)
        keys = [digits] if len(digits) >= 7 else []
        for node in state.nodes.values():
            if node.client_scope != scope:
                continue
            node.display_name = _scrub_text_value(node.display_name, payload, keys)
            for key, value in list(node.attributes.items()):
                node.attributes[key] = _scrub_text_value(value, payload, keys)
        for edge in state.edges.values():
            if edge.client_scope != scope:
                continue
            if edge.removal_reason:
                edge.removal_reason = _scrub_text_value(
                    edge.removal_reason, payload, keys
                )
        for observation in state.observations.values():
            if observation.client_scope != scope:
                continue
            if observation.text:
                observation.text = _scrub_text_value(observation.text, payload, keys)
            if observation.removal_reason:
                observation.removal_reason = _scrub_text_value(
                    observation.removal_reason, payload, keys
                )


DATABASE_SCHEMA = [GraphNode, GraphEdge, GraphObservation, ErasureReceipt, ContactGraphState]

TOOL_CLASS = ContactGraph
