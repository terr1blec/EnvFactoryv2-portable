"""WikiSpace — the documentation editor's wiki for Ridgeline Project Office.

One space per client engagement, pages made of ordered blocks, page comments and
immutable numbered published page versions that downstream desks cite.
"""

import json
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


ACCOUNT_ID = "557058:9c1f"
BASE_URL = "https://ridgeline.atlassian.net/wiki"
SPACE_KEY = "MP2026DELIVERY"

TASK_LISTS = ("Intake", "Sprint 11", "Sprint 12", "Client review", "Done")

# ---- public parameter aliases (concrete, non-recursive shapes) ---------------
AdfLeaf = Dict[str, Union[str, int, bool]]
AdfLevel3 = Dict[str, Union[str, int, bool, List[AdfLeaf]]]
AdfLevel2 = Dict[str, Union[str, int, bool, List[AdfLevel3]]]
AdfLevel1 = Dict[str, Union[str, int, bool, List[AdfLevel2]]]
AdfContent = List[AdfLevel1]
AttrsInput = Dict[str, Union[str, int]]
CitationInput = Dict[str, str]
DecisionInput = Dict[str, Union[str, int, bool, None, List[CitationInput]]]

INLINE_TYPES = {"text", "inlineCard", "hardBreak", "mention", "emoji", "status", "date", "link"}
BLOCK_TYPES = {"paragraph", "heading", "bulletList", "orderedList", "table", "panel", "codeBlock", "rule"}
NODE_TYPES = BLOCK_TYPES | {"decision"}

CHILD_RULES: Dict[str, set] = {
    "paragraph": INLINE_TYPES,
    "heading": INLINE_TYPES,
    "bulletList": {"listItem"},
    "orderedList": {"listItem"},
    "listItem": {"paragraph", "bulletList", "orderedList"},
    "table": {"tableRow"},
    "tableRow": {"tableHeader", "tableCell"},
    "tableHeader": BLOCK_TYPES,
    "tableCell": BLOCK_TYPES,
    "panel": BLOCK_TYPES,
    "codeBlock": {"text"},
    "rule": set(),
    "text": set(),
}


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------
class AdfMark(BaseModel):
    type: str
    attrs: Optional[Dict[str, Union[str, int]]] = None


class AdfNode(BaseModel):
    type: str
    text: Optional[str] = None
    attrs: Optional[Dict[str, Union[str, int]]] = None
    marks: Optional[List[AdfMark]] = None
    content: Optional[List["AdfNode"]] = None


AdfNode.model_rebuild()


class Citation(BaseModel):
    type: Literal["document", "channel_reply", "task", "email_message"]
    reference: str


class Decision(BaseModel):
    decision_reference: str
    decision_state: Literal["APPROVED", "SUSPENDED", "WITHDRAWN"]
    decision_date: str
    workstream: Literal["METER", "BILL", "PORTAL"]
    effective_date: Optional[str] = None
    task_key: Optional[str] = None
    task_list: Optional[Literal["Intake", "Sprint 11", "Sprint 12", "Client review", "Done"]] = None
    task_due_date: Optional[str] = None
    citations: List[Citation] = Field(default_factory=list)
    suspension_reason: Optional[str] = None


class Block(BaseModel):
    block_id: str
    holder_type: Literal["draft", "version"]
    holder_id: str
    position: int
    type: Literal[
        "paragraph", "heading", "bulletList", "orderedList", "table",
        "panel", "codeBlock", "rule", "decision",
    ]
    attrs: Dict[str, Union[str, int]] = Field(default_factory=dict)
    content: List[AdfNode] = Field(default_factory=list)
    decision: Optional[Decision] = None


class Space(BaseModel):
    id: str
    key: str
    name: str
    type: Literal["global", "collaboration", "knowledge"]
    status: Literal["current", "archived"]
    homepage_id: str
    description_plain: str
    webui_link: str


class Page(BaseModel):
    id: str
    title: str
    space_id: str
    parent_id: Optional[str] = None
    status: Literal["current", "draft", "archived", "trashed"]
    author_id: str
    owner_id: str
    created_at: str
    position: int
    version_number: int
    version_message: str
    version_minor_edit: bool
    version_author_id: str
    version_created_at: str
    webui_link: str


class PageVersion(BaseModel):
    page_id: str
    number: int
    message: str
    minor_edit: bool
    author_id: str
    created_at: str
    citation_handle: str
    status: Literal["current", "superseded", "withdrawn"]
    superseded_by: Optional[int] = None
    status_reason: Optional[str] = None
    status_changed_at: Optional[str] = None
    blocks: List[Block] = Field(default_factory=list)


class PageDraft(BaseModel):
    draft_id: str
    page_id: str
    base_version: int
    title: str
    message: str
    minor_edit: bool
    status: Literal["open", "published", "discarded"]
    author_id: str
    created_at: str
    published_version: Optional[int] = None
    blocks: List[Block] = Field(default_factory=list)


class AdfBody(BaseModel):
    representation: str
    value: str


class CommentBody(BaseModel):
    atlas_doc_format: AdfBody


class Comment(BaseModel):
    id: str
    page_id: str
    parent_comment_id: Optional[str] = None
    author_id: str
    created_at: str
    status: Literal["current"]
    body: CommentBody


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------
def _text(value: str) -> AdfNode:
    return AdfNode(type="text", text=value)


def _seed_block(holder_id, position, node_type, attrs=None, content=None, decision=None):
    return Block(
        block_id=f"blk_{holder_id}_{position + 1:04d}",
        holder_type="version",
        holder_id=holder_id,
        position=position,
        type=node_type,
        attrs=attrs or {},
        content=content or [],
        decision=decision,
    )


def _default_spaces() -> Dict[str, Space]:
    space = Space(
        id="98306",
        key=SPACE_KEY,
        name="MP-2026 Delivery",
        type="global",
        status="current",
        homepage_id="98307",
        description_plain="",
        webui_link="/spaces/MP2026DELIVERY",
    )
    return {space.id: space}


def _default_pages() -> Dict[str, Page]:
    overview = Page(
        id="98307",
        title="Overview",
        space_id="98306",
        parent_id=None,
        status="current",
        author_id=ACCOUNT_ID,
        owner_id=ACCOUNT_ID,
        created_at="2026-07-09T16:20:00.000Z",
        position=0,
        version_number=1,
        version_message="Created page",
        version_minor_edit=False,
        version_author_id=ACCOUNT_ID,
        version_created_at="2026-07-09T16:20:00.000Z",
        webui_link="/spaces/MP2026DELIVERY/pages/98307/Overview",
    )
    log = Page(
        id="98310",
        title="Decision log",
        space_id="98306",
        parent_id="98307",
        status="current",
        author_id=ACCOUNT_ID,
        owner_id=ACCOUNT_ID,
        created_at="2026-07-09T16:20:00.000Z",
        position=0,
        version_number=3,
        version_message="Added D-6",
        version_minor_edit=False,
        version_author_id=ACCOUNT_ID,
        version_created_at="2026-07-16T22:10:00.000Z",
        webui_link="/spaces/MP2026DELIVERY/pages/98310/Decision+log",
    )
    return {overview.id: overview, log.id: log}


def _default_versions() -> Dict[str, PageVersion]:
    out: Dict[str, PageVersion] = {}

    h1 = "98307@1"
    out[h1] = PageVersion(
        page_id="98307",
        number=1,
        message="Created page",
        minor_edit=False,
        author_id=ACCOUNT_ID,
        created_at="2026-07-09T16:20:00.000Z",
        citation_handle=h1,
        status="current",
        blocks=[
            _seed_block(h1, 0, "heading", {"level": 1}, [_text("Overview")]),
            _seed_block(h1, 1, "paragraph", None,
                        [_text("MP-2026 Meter Portal Rollout delivery space for Tamarack Utilities.")]),
        ],
    )

    v1 = "98310@1"
    v1_blocks = [
        _seed_block(v1, 0, "heading", {"level": 1}, [_text("Decision log")]),
        _seed_block(v1, 1, "paragraph", None,
                    [_text("Steering decisions for the MP-2026 Meter Portal Rollout engagement.")]),
    ]
    out[v1] = PageVersion(
        page_id="98310", number=1, message="Created page", minor_edit=False,
        author_id=ACCOUNT_ID, created_at="2026-07-09T16:20:00.000Z",
        citation_handle=v1, status="superseded", superseded_by=2,
        status_changed_at="2026-07-14T21:05:00.000Z", blocks=v1_blocks,
    )

    v2 = "98310@2"
    d5 = Decision(
        decision_reference="D-5",
        decision_state="APPROVED",
        decision_date="2026-07-09",
        workstream="PORTAL",
        effective_date="2026-07-13",
        task_key="MP-139",
        task_list="Sprint 11",
        task_due_date="2026-07-17",
        citations=[
            Citation(type="document", reference="FR-DOC-000101"),
            Citation(type="channel_reply", reference="MSG-4310"),
        ],
    )
    v2_blocks = [
        _seed_block(v2, 0, "heading", {"level": 1}, [_text("Decision log")]),
        _seed_block(v2, 1, "paragraph", None,
                    [_text("Steering decisions for the MP-2026 Meter Portal Rollout engagement.")]),
        _seed_block(v2, 2, "decision", {"panel_type": "info"}, None, d5),
    ]
    out[v2] = PageVersion(
        page_id="98310", number=2, message="Added D-5", minor_edit=False,
        author_id=ACCOUNT_ID, created_at="2026-07-14T21:05:00.000Z",
        citation_handle=v2, status="superseded", superseded_by=3,
        status_changed_at="2026-07-16T22:10:00.000Z", blocks=v2_blocks,
    )

    v3 = "98310@3"
    d6 = Decision(
        decision_reference="D-6",
        decision_state="APPROVED",
        decision_date="2026-07-14",
        workstream="BILL",
        effective_date="2026-07-20",
        task_key="MP-142",
        task_list="Sprint 12",
        task_due_date="2026-07-29",
        citations=[
            Citation(type="document", reference="FR-DOC-000104"),
            Citation(type="channel_reply", reference="MSG-4388"),
        ],
    )
    v3_blocks = [
        _seed_block(v3, 0, "heading", {"level": 1}, [_text("Decision log")]),
        _seed_block(v3, 1, "paragraph", None,
                    [_text("Steering decisions for the MP-2026 Meter Portal Rollout engagement.")]),
        _seed_block(v3, 2, "decision", {"panel_type": "info"}, None, d5),
        _seed_block(v3, 3, "decision", {"panel_type": "info"}, None, d6),
    ]
    out[v3] = PageVersion(
        page_id="98310", number=3, message="Added D-6", minor_edit=False,
        author_id=ACCOUNT_ID, created_at="2026-07-16T22:10:00.000Z",
        citation_handle=v3, status="current", blocks=v3_blocks,
    )
    return out


class MainModel(BaseModel):
    current_time: str = "2026-07-20T15:00:00+00:00"
    account_id: str = ACCOUNT_ID
    spaces: Dict[str, Space] = Field(default_factory=_default_spaces)
    pages: Dict[str, Page] = Field(default_factory=_default_pages)
    versions: Dict[str, PageVersion] = Field(default_factory=_default_versions)
    drafts: Dict[str, PageDraft] = Field(default_factory=dict)
    comments: Dict[str, Comment] = Field(default_factory=dict)
    block_seq: int = 0
    comment_seq: int = 204800


AUTHORING_POLICY = {
    "seed": ["/spaces", "/pages", "/versions", "/comments", "/account_id"],
    "advance": [],
    "protected": [
        "/spaces/*/id",
        "/spaces/*/key",
        "/pages/*/id",
        "/versions/*/citation_handle",
        "/versions/*/number",
        "/versions/*/page_id",
        "/versions/*/blocks",
    ],
    "collections": {
        "/spaces": {"key": "id"},
        "/pages": {"key": "id"},
        "/versions": {"key": "citation_handle"},
        "/drafts": {"key": "draft_id"},
        "/comments": {"key": "id"},
    },
}


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def _err(status: int, code: str, title: str, detail: str) -> dict:
    return {"errors": [{"status": status, "code": code, "title": title, "detail": detail}]}


def _validation_error(detail: str) -> dict:
    return _err(400, "VALIDATION_FAILED", "Invalid request", detail)


def _not_found(detail: str) -> dict:
    return _err(404, "NOT_FOUND", "Not found", detail)


def _conflict(detail: str) -> dict:
    return _err(409, "CONFLICT", "Version conflict", detail)


def _require_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD string")
    if len(value) != 10:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date, got {value!r}")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date, got {value!r}")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date, got {value!r}")
    return parsed


def _blank(value) -> bool:
    return not isinstance(value, str) or value.strip() == ""


def _coerce_level(value, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer between 1 and 6")
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        value = int(value.strip())
    if not isinstance(value, int):
        raise ValueError(f"{field} must be an integer between 1 and 6")
    if value < 1 or value > 6:
        raise ValueError(f"{field} must be an integer between 1 and 6, got {value}")
    return value


def _validate_node(node, allowed, path: str) -> None:
    if not isinstance(node, dict):
        raise ValueError(f"{path} must be an ADF node object")
    node_type = node.get("type")
    if not isinstance(node_type, str):
        raise ValueError(f"{path}.type must be a string")
    if node_type not in allowed:
        raise ValueError(
            f"{path}.type {node_type!r} is not allowed here; expected one of {sorted(allowed)}"
        )
    if node_type == "text" and not isinstance(node.get("text"), str):
        raise ValueError(f"{path}.text is required for a text node")
    children = node.get("content")
    if children is None:
        children = []
    if not isinstance(children, list):
        raise ValueError(f"{path}.content must be an array of ADF nodes")
    rule = CHILD_RULES.get(node_type, set())
    if children and not rule:
        raise ValueError(f"{path}.content is not allowed for a {node_type} node")
    for index, child in enumerate(children):
        _validate_node(child, rule, f"{path}.content[{index}]")


def _validate_decision_payload(payload, path: str) -> None:
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must be a decision object")
    reference = payload.get("decision_reference")
    if _blank(reference):
        raise ValueError(f"{path}.decision_reference is required, e.g. \"D-7\"")
    state = payload.get("decision_state")
    if state not in ("APPROVED", "SUSPENDED", "WITHDRAWN"):
        raise ValueError(
            f"{path}.decision_state must be APPROVED, SUSPENDED or WITHDRAWN, got {state!r}"
        )
    workstream = payload.get("workstream")
    if workstream not in ("METER", "BILL", "PORTAL"):
        raise ValueError(f"{path}.workstream must be METER, BILL or PORTAL, got {workstream!r}")
    _require_date(payload.get("decision_date"), f"{path}.decision_date")
    for optional_field in (
        "effective_date", "task_key", "task_list", "task_due_date", "suspension_reason"
    ):
        optional_value = payload.get(optional_field)
        if optional_value is not None and not isinstance(optional_value, str):
            raise ValueError(f"{path}.{optional_field} must be a string")

    citations = payload.get("citations")
    if citations is None:
        citations = []
    if not isinstance(citations, list):
        raise ValueError(f"{path}.citations must be an array of {{type, reference}} objects")
    non_task = 0
    for index, citation in enumerate(citations):
        cpath = f"{path}.citations[{index}]"
        if not isinstance(citation, dict):
            raise ValueError(f"{cpath} must be an object with type and reference")
        ctype = citation.get("type")
        if ctype not in ("document", "channel_reply", "task", "email_message"):
            raise ValueError(
                f"{cpath}.type must be document, channel_reply, task or email_message, got {ctype!r}"
            )
        if _blank(citation.get("reference")):
            raise ValueError(f"{cpath}.reference is required")
        if ctype != "task":
            non_task += 1
    if non_task < 1:
        raise ValueError(
            f"{path}.citations must include at least one non-task citation "
            "(document, channel_reply or email_message)"
        )

    effective = payload.get("effective_date")
    reason = payload.get("suspension_reason")
    task_key = payload.get("task_key")
    task_list = payload.get("task_list")
    task_due = payload.get("task_due_date")

    if state == "APPROVED":
        _require_date(effective, f"{path}.effective_date")
        if _blank(task_key):
            raise ValueError(f"{path}.task_key is required for an APPROVED decision")
        if task_list not in TASK_LISTS:
            raise ValueError(f"{path}.task_list must be one of {list(TASK_LISTS)} for an APPROVED decision")
        _require_date(task_due, f"{path}.task_due_date")
        if reason is not None:
            raise ValueError(f"{path}.suspension_reason is only allowed for a SUSPENDED decision")
    elif state == "SUSPENDED":
        if effective is not None:
            raise ValueError(f"{path}.effective_date is refused for a SUSPENDED decision")
        if _blank(reason):
            raise ValueError(f"{path}.suspension_reason is required for a SUSPENDED decision")
        if _blank(task_key):
            raise ValueError(f"{path}.task_key is required for a SUSPENDED decision")
        if task_list not in TASK_LISTS:
            raise ValueError(f"{path}.task_list must be one of {list(TASK_LISTS)} for a SUSPENDED decision")
        _require_date(task_due, f"{path}.task_due_date")
    else:
        if effective is not None:
            raise ValueError(f"{path}.effective_date is refused for a WITHDRAWN decision")
        if reason is not None:
            raise ValueError(f"{path}.suspension_reason is refused for a WITHDRAWN decision")
        if task_list is not None:
            raise ValueError(f"{path}.task_list is refused for a WITHDRAWN decision (no task change)")
        if task_due is not None:
            raise ValueError(f"{path}.task_due_date is refused for a WITHDRAWN decision (no task change)")


def _validate_block_input(node_type, attrs, content, decision, path: str) -> None:
    if node_type not in NODE_TYPES:
        raise ValueError(f"{path}.type must be one of {sorted(NODE_TYPES)}, got {node_type!r}")

    attrs = attrs if attrs is not None else {}
    if not isinstance(attrs, dict):
        raise ValueError(f"{path}.attrs must be an object")
    for key in attrs:
        if key not in ("level", "panel_type", "language"):
            raise ValueError(f"{path}.attrs.{key} is not supported; allowed keys are level, panel_type, language")
    if node_type == "heading":
        if "level" not in attrs:
            raise ValueError(f"{path}.attrs.level is required for a heading block (1-6)")
        _coerce_level(attrs["level"], f"{path}.attrs.level")
    elif "level" in attrs:
        raise ValueError(f"{path}.attrs.level is only allowed on a heading block")
    if node_type in ("decision", "panel"):
        panel = attrs.get("panel_type")
        if panel is not None and panel not in ("info", "note", "warning"):
            raise ValueError(f"{path}.attrs.panel_type must be info, note or warning, got {panel!r}")
    elif "panel_type" in attrs:
        raise ValueError(f"{path}.attrs.panel_type is only allowed on a panel or decision block")
    if node_type == "codeBlock":
        language = attrs.get("language")
        if language is not None and not isinstance(language, str):
            raise ValueError(f"{path}.attrs.language must be a string")
    elif "language" in attrs:
        raise ValueError(f"{path}.attrs.language is only allowed on a codeBlock")
    if node_type == "rule" and attrs:
        raise ValueError(f"{path}.attrs must be empty for a rule block")

    content = content if content is not None else []
    if not isinstance(content, list):
        raise ValueError(f"{path}.content must be an array of ADF child nodes")
    if node_type in ("rule", "decision") and content:
        raise ValueError(f"{path}.content must be empty for a {node_type} block")
    rule = CHILD_RULES.get(node_type, set())
    if content and not rule:
        raise ValueError(f"{path}.content is not allowed for a {node_type} block")
    for index, child in enumerate(content):
        _validate_node(child, rule, f"{path}.content[{index}]")

    if node_type == "decision":
        if decision is None:
            raise ValueError(f"{path}.decision is required when type is decision")
        _validate_decision_payload(decision, f"{path}.decision")
    elif decision is not None:
        raise ValueError(f"{path}.decision is only allowed on a block whose type is decision")


def _prepare_block(node_type, attrs, content, decision):
    """Validate one block input and return (attrs, child nodes, Decision or None)."""
    _validate_block_input(node_type, attrs, content, decision, "block")
    new_attrs: Dict[str, Union[str, int]] = {}
    if attrs:
        for attr_key, attr_value in attrs.items():
            if attr_key == "level":
                new_attrs["level"] = _coerce_level(attr_value, "block.attrs.level")
            else:
                new_attrs[attr_key] = attr_value
    nodes = [AdfNode.model_validate(node) for node in (content or [])]
    dec: Optional[Decision] = None
    if node_type == "decision":
        dec = Decision(
            decision_reference=decision["decision_reference"],
            decision_state=decision["decision_state"],
            decision_date=decision["decision_date"],
            workstream=decision["workstream"],
            effective_date=decision.get("effective_date"),
            task_key=decision.get("task_key"),
            task_list=decision.get("task_list"),
            task_due_date=decision.get("task_due_date"),
            citations=[
                Citation(type=item["type"], reference=item["reference"])
                for item in (decision.get("citations") or [])
            ],
            suspension_reason=decision.get("suspension_reason"),
        )
    return new_attrs, nodes, dec


def _reindex(blocks: List[Block]) -> List[Block]:
    for index, block in enumerate(blocks):
        block.position = index
    return blocks


def _node_dump(node: AdfNode) -> dict:
    out: dict = {"type": node.type}
    if node.text is not None:
        out["text"] = node.text
    if node.attrs:
        out["attrs"] = dict(node.attrs)
    if node.marks:
        out["marks"] = [mark.model_dump(exclude_none=True) for mark in node.marks]
    if node.content:
        out["content"] = [_node_dump(child) for child in node.content]
    return out


def _decision_summary(decision: Decision) -> str:
    parts = [
        f"{decision.decision_reference} — {decision.decision_state}",
        f"workstream {decision.workstream}",
        f"decision date {decision.decision_date}",
    ]
    if decision.effective_date:
        parts.append(f"effective {decision.effective_date}")
    if decision.task_key:
        parts.append(f"task {decision.task_key}")
    if decision.task_list:
        parts.append(f"list {decision.task_list}")
    if decision.task_due_date:
        parts.append(f"due {decision.task_due_date}")
    if decision.suspension_reason:
        parts.append(f"suspension reason: {decision.suspension_reason}")
    if decision.citations:
        parts.append("citations: " + ", ".join(f"{c.type} {c.reference}" for c in decision.citations))
    return "; ".join(parts) + "."


def _block_node(block: Block) -> dict:
    if block.type == "decision" and block.decision is not None:
        panel_type = block.attrs.get("panel_type") or "info"
        return {
            "type": "panel",
            "attrs": {"panelType": panel_type},
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": _decision_summary(block.decision)}],
                }
            ],
        }
    out: dict = {"type": block.type}
    if block.attrs:
        out["attrs"] = dict(block.attrs)
    if block.content:
        out["content"] = [_node_dump(child) for child in block.content]
    return out


def _adf_value(blocks: List[Block]) -> str:
    doc = {"type": "doc", "version": 1, "content": [_block_node(b) for b in blocks]}
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"))


def _adf_body(blocks: List[Block]) -> dict:
    return {"atlas_doc_format": {"representation": "atlas_doc_format", "value": _adf_value(blocks)}}


def _block_out(block: Block) -> dict:
    return {
        "block_id": block.block_id,
        "position": block.position,
        "type": block.type,
        "attrs": dict(block.attrs),
        "content": [_node_dump(child) for child in block.content],
        "decision": block.decision.model_dump() if block.decision is not None else None,
    }


def _paragraph_body(text_value: str) -> CommentBody:
    doc = {
        "type": "doc",
        "version": 1,
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": text_value}]}],
    }
    return CommentBody(
        atlas_doc_format=AdfBody(
            representation="atlas_doc_format",
            value=json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
        )
    )


def _slug(title: str) -> str:
    return title.replace(" ", "+")


def _clamp_limit(limit) -> int:
    if limit is None:
        return 25
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("limit must be an integer between 1 and 250")
    return max(1, min(250, limit))


def _cursor_offset(cursor) -> int:
    if cursor is None:
        return 0
    if not isinstance(cursor, str):
        raise ValueError("cursor must be the opaque string from a previous _links.next")
    try:
        offset = int(cursor)
    except ValueError:
        raise ValueError("cursor is not a valid cursor from a previous _links.next")
    if offset < 0:
        raise ValueError("cursor is not a valid cursor from a previous _links.next")
    return offset


def _paginate(items: List[dict], limit: int, offset: int, base_path: str):
    window = items[offset:offset + limit]
    next_link = None
    if offset + limit < len(items):
        next_link = f"{base_path}?cursor={offset + limit}&limit={limit}"
    return window, next_link


def _page_webui(space_key: str, page_id: str, title: str) -> str:
    return f"/spaces/{space_key}/pages/{page_id}/{_slug(title)}"


# ---------------------------------------------------------------------------
# Authoring validation (Seed / Advance)
# ---------------------------------------------------------------------------
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    spaces = after.get("spaces", {}) or {}
    pages = after.get("pages", {}) or {}
    versions = after.get("versions", {}) or {}
    drafts = after.get("drafts", {}) or {}
    comments = after.get("comments", {}) or {}

    for space_id, space in spaces.items():
        if space.get("id") != space_id:
            raise ValueError(
                f"/spaces/{space_id}.id is {space.get('id')!r}; the key must equal the id"
            )

    for page_id, page in pages.items():
        if page.get("id") != page_id:
            raise ValueError(f"/pages/{page_id}.id is {page.get('id')!r}; the key must equal the id")
        if page.get("space_id") not in spaces:
            raise ValueError(
                f"/pages/{page_id}.space_id {page.get('space_id')!r} does not exist; "
                f"accepted space ids are {sorted(spaces)}"
            )
        parent = page.get("parent_id")
        if parent is not None and parent not in pages:
            raise ValueError(
                f"/pages/{page_id}.parent_id {parent!r} does not exist; "
                f"accepted parent ids are {sorted(pages)} or null"
            )
        handle = f"{page_id}@{page.get('version_number')}"
        if handle not in versions:
            raise ValueError(
                f"/pages/{page_id}.version_number {page.get('version_number')} has no matching "
                f"/versions/{handle} record; add that version snapshot"
            )

    for handle, version in versions.items():
        expected = f"{version.get('page_id')}@{version.get('number')}"
        if handle != expected:
            raise ValueError(
                f"/versions/{handle} must be keyed by its citation handle {expected!r}"
            )
        if version.get("page_id") not in pages:
            raise ValueError(
                f"/versions/{handle}.page_id {version.get('page_id')!r} does not exist in /pages"
            )
        for block in version.get("blocks", []):
            if block.get("holder_id") != handle:
                raise ValueError(
                    f"/versions/{handle}.blocks[{block.get('position')}].holder_id "
                    f"{block.get('holder_id')!r} must equal {handle!r}"
                )

    for draft_id, draft in drafts.items():
        if draft.get("draft_id") != draft_id:
            raise ValueError(f"/drafts/{draft_id}.draft_id must equal {draft_id!r}")
        page = pages.get(draft.get("page_id"))
        if page is None:
            raise ValueError(
                f"/drafts/{draft_id}.page_id {draft.get('page_id')!r} does not exist in /pages"
            )
        if draft.get("base_version", 0) > page.get("version_number", 0):
            raise ValueError(
                f"/drafts/{draft_id}.base_version {draft.get('base_version')} is ahead of "
                f"/pages/{page.get('id')}.version_number {page.get('version_number')}"
            )

    for comment_id, comment in comments.items():
        if comment.get("id") != comment_id:
            raise ValueError(f"/comments/{comment_id}.id must equal {comment_id!r}")
        if comment.get("page_id") not in pages:
            raise ValueError(
                f"/comments/{comment_id}.page_id {comment.get('page_id')!r} does not exist in /pages"
            )
        parent = comment.get("parent_comment_id")
        if parent is not None:
            if parent not in comments:
                raise ValueError(
                    f"/comments/{comment_id}.parent_comment_id {parent!r} does not exist; "
                    f"accepted comment ids are {sorted(comments)} or null"
                )
            if comments[parent].get("page_id") != comment.get("page_id"):
                raise ValueError(
                    f"/comments/{comment_id}.parent_comment_id {parent!r} belongs to page "
                    f"{comments[parent].get('page_id')!r}, not {comment.get('page_id')!r}"
                )

    for handle, old in (before.get("versions", {}) or {}).items():
        new = versions.get(handle)
        if new is None:
            raise ValueError(f"/versions/{handle} cannot be removed; published versions are immutable")
        for field in ("page_id", "number", "message", "minor_edit", "author_id", "created_at"):
            if new.get(field) != old.get(field):
                raise ValueError(
                    f"/versions/{handle}.{field} cannot change from {old.get(field)!r} to "
                    f"{new.get(field)!r}; a published version is immutable"
                )
        if new.get("blocks") != old.get("blocks"):
            raise ValueError(
                f"/versions/{handle}.blocks cannot change; publish a new version instead of "
                f"rewriting the frozen blocks of {handle}"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
DATABASE_SCHEMA = [
    AdfMark,
    AdfNode,
    Citation,
    Decision,
    Block,
    Space,
    Page,
    PageVersion,
    PageDraft,
    AdfBody,
    CommentBody,
    Comment,
    MainModel,
]


class WikiSpace:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> str:
        raw = self.config.current_time
        try:
            moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            moment = datetime(2026, 7, 20, 15, 0, tzinfo=timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        moment = moment.astimezone(timezone.utc)
        return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"

    def _space_key_for(self, page: Page) -> str:
        space = self.config.spaces.get(page.space_id)
        return space.key if space is not None else SPACE_KEY

    def _page_link(self, page: Page) -> str:
        return _page_webui(self._space_key_for(page), page.id, page.title)

    def _all_block_ids(self) -> set:
        taken = set()
        for version in self.config.versions.values():
            for block in version.blocks:
                taken.add(block.block_id)
        for draft in self.config.drafts.values():
            for block in draft.blocks:
                taken.add(block.block_id)
        return taken

    def _alloc_block_id(self, model: MainModel, holder_id: str, taken: set) -> str:
        while True:
            model.block_seq += 1
            candidate = f"blk_{holder_id}_{model.block_seq:04d}"
            if candidate not in taken:
                taken.add(candidate)
                return candidate

    def _open_draft_id(self, page_id: str):
        for draft in self.config.drafts.values():
            if draft.page_id == page_id and draft.status == "open":
                return draft.draft_id
        return None

    def _space_out(self, space: Space) -> dict:
        return {
            "id": space.id,
            "key": space.key,
            "name": space.name,
            "type": space.type,
            "status": space.status,
            "homepageId": space.homepage_id,
            "description": {"plain": {"value": space.description_plain, "representation": "plain"}},
            "_links": {"webui": space.webui_link},
        }

    def _page_summary(self, page: Page) -> dict:
        return {
            "id": page.id,
            "status": page.status,
            "title": page.title,
            "spaceId": page.space_id,
            "parentId": page.parent_id,
            "position": page.position,
            "version": {
                "number": page.version_number,
                "message": page.version_message,
                "minorEdit": page.version_minor_edit,
                "authorId": page.version_author_id,
                "createdAt": page.version_created_at,
            },
            "_links": {"webui": self._page_link(page)},
        }

    def _version_blocks(self, page: Page) -> List[Block]:
        version = self.config.versions.get(f"{page.id}@{page.version_number}")
        return list(version.blocks) if version is not None else []

    def _page_full(self, page: Page) -> dict:
        blocks = self._version_blocks(page)
        comments = sorted(
            (c for c in self.config.comments.values() if c.page_id == page.id),
            key=lambda c: (c.created_at, int(c.id) if c.id.isdigit() else 0),
        )
        return {
            "id": page.id,
            "status": page.status,
            "title": page.title,
            "spaceId": page.space_id,
            "parentId": page.parent_id,
            "parentType": "page" if page.parent_id is not None else None,
            "position": page.position,
            "authorId": page.author_id,
            "ownerId": page.owner_id,
            "createdAt": page.created_at,
            "version": {
                "number": page.version_number,
                "message": page.version_message,
                "minorEdit": page.version_minor_edit,
                "authorId": page.version_author_id,
                "createdAt": page.version_created_at,
            },
            "body": _adf_body(blocks),
            "blocks": [_block_out(block) for block in blocks],
            "comments": [self._comment_out(comment) for comment in comments],
            "open_draft_id": self._open_draft_id(page.id),
            "_links": {
                "webui": self._page_link(page),
                "editui": f"/pages/resumedraft.action?draftId={page.id}",
                "tinyui": f"/x/{page.id}",
            },
        }

    def _version_out(self, version: PageVersion, include_blocks: bool) -> dict:
        out = {
            "number": version.number,
            "message": version.message,
            "minorEdit": version.minor_edit,
            "authorId": version.author_id,
            "createdAt": version.created_at,
            "citation_handle": version.citation_handle,
            "status": version.status,
            "superseded_by": version.superseded_by,
            "status_reason": version.status_reason,
        }
        if include_blocks:
            out["pageId"] = version.page_id
            out["status_changed_at"] = version.status_changed_at
            out["body"] = _adf_body(version.blocks)
            out["blocks"] = [_block_out(block) for block in version.blocks]
        return out

    def _draft_out(self, draft: PageDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "page_id": draft.page_id,
            "base_version": draft.base_version,
            "title": draft.title,
            "message": draft.message,
            "minor_edit": draft.minor_edit,
            "status": draft.status,
            "author_id": draft.author_id,
            "created_at": draft.created_at,
            "published_version": draft.published_version,
            "blocks": [_block_out(block) for block in draft.blocks],
        }

    def _comment_out(self, comment: Comment) -> dict:
        page = self.config.pages.get(comment.page_id)
        key = self._space_key_for(page) if page is not None else SPACE_KEY
        title = page.title if page is not None else ""
        return {
            "id": comment.id,
            "status": comment.status,
            "pageId": comment.page_id,
            "parentCommentId": comment.parent_comment_id,
            "authorId": comment.author_id,
            "createdAt": comment.created_at,
            "body": {
                "atlas_doc_format": {
                    "representation": comment.body.atlas_doc_format.representation,
                    "value": comment.body.atlas_doc_format.value,
                }
            },
            "_links": {
                "webui": f"/spaces/{key}/pages/{comment.page_id}/{_slug(title)}"
                         f"?focusedCommentId={comment.id}"
            },
        }

    def _apply(self, mutate):
        candidate = MainModel(**self.config.model_dump())
        result = mutate(candidate)
        self.config = candidate
        return result

    def _require_page(self, page_id):
        if not isinstance(page_id, str):
            return None, _validation_error("page_id must be a string such as \"98310\"")
        page = self.config.pages.get(page_id)
        if page is None:
            return None, _not_found(f"No page with id {page_id!r} exists in this wiki.")
        return page, None

    def _require_draft(self, draft_id):
        if not isinstance(draft_id, str):
            return None, _validation_error("draft_id must be a string such as \"draft_98310_1\"")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return None, _not_found(f"No draft with id {draft_id!r} exists.")
        return draft, None

    # -- read tools ---------------------------------------------------------
    @tool
    def list_spaces(
        self,
        key: Optional[str] = None,
        name: Optional[str] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict:
        """List wiki spaces, optionally filtered by exact key or by a name substring.

        Args:
            key: Space key matched case-insensitively and exactly, e.g. "MP2026DELIVERY".
            name: Case-insensitive substring of the space display name, e.g. "MP-2026".
            limit: Page size, 1-250; values outside the range are clamped. Defaults to 25.
            cursor: Opaque cursor from a previous response's `_links.next`.

        Returns:
            Object with `results` (each space's id, key, name, type, status, homepageId and
            links) and `_links.next` for the following page, or null at the end.
        """
        try:
            size = _clamp_limit(limit)
            offset = _cursor_offset(cursor)
        except ValueError as exc:
            return _validation_error(str(exc))
        if key is not None and not isinstance(key, str):
            return _validation_error("key must be a space key string such as \"MP2026DELIVERY\"")
        if name is not None and not isinstance(name, str):
            return _validation_error("name must be a substring of a space name")
        rows = []
        for space in self.config.spaces.values():
            if key is not None and space.key.lower() != key.lower():
                continue
            if name is not None and name.lower() not in space.name.lower():
                continue
            rows.append(space)
        rows.sort(key=lambda s: s.key, reverse=True)
        items = [self._space_out(space) for space in rows]
        window, nxt = _paginate(items, size, offset, "/wiki/api/v2/spaces")
        return {"results": window, "_links": {"base": BASE_URL, "next": nxt}}

    @tool
    def list_space_pages(
        self,
        space_id: str,
        title: Optional[str] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict:
        """List the pages of one space with each page's current version number and message.

        Args:
            space_id: Space id from list_spaces, e.g. "98306".
            title: Exact page title matched case-insensitively, e.g. "Decision log"; omit for all.
            limit: Page size, 1-250; values outside the range are clamped. Defaults to 25.
            cursor: Opaque cursor from a previous response's `_links.next`.

        Returns:
            Object with `results` (page id, status, title, spaceId, parentId, position and
            current version) and `_links.next`, or null at the end.
        """
        if not isinstance(space_id, str):
            return _validation_error("space_id must be a string such as \"98306\"")
        if space_id not in self.config.spaces:
            return _not_found(f"No space with id {space_id!r} exists in this wiki.")
        if title is not None and not isinstance(title, str):
            return _validation_error("title must be a page title string such as \"Decision log\"")
        try:
            size = _clamp_limit(limit)
            offset = _cursor_offset(cursor)
        except ValueError as exc:
            return _validation_error(str(exc))
        rows = []
        for page in self.config.pages.values():
            if page.space_id != space_id:
                continue
            if title is not None and page.title.lower() != title.lower():
                continue
            rows.append(page)
        rows.sort(key=lambda p: (p.position, p.id))
        items = [self._page_summary(page) for page in rows]
        window, nxt = _paginate(
            items, size, offset, f"/wiki/api/v2/spaces/{space_id}/pages"
        )
        return {"results": window, "_links": {"base": BASE_URL, "next": nxt}}

    @tool
    def get_page(self, page_id: str) -> dict:
        """Read a page at its current version: title, status, version, ADF body, blocks and comments.

        Args:
            page_id: Page id from list_space_pages, e.g. "98310".

        Returns:
            Page object with `version.number` and `message`, `body.atlas_doc_format.value`, the
            ordered `blocks` with any `decision` payload, the page `comments`, and
            `open_draft_id` when a draft is already staged.
        """
        page, error = self._require_page(page_id)
        if error is not None:
            return error
        return self._page_full(page)

    @tool
    def list_page_versions(
        self,
        page_id: str,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict:
        """List a page's published versions newest-first with their citable status.

        Args:
            page_id: Page id, e.g. "98310".
            limit: Page size, 1-250; values outside the range are clamped. Defaults to 25.
            cursor: Opaque cursor from a previous response's `_links.next`.

        Returns:
            Object with `results` (number, message, author, createdAt, citation_handle, status,
            superseded_by, status_reason; bodies omitted) and `_links.next`, or null.
        """
        page, error = self._require_page(page_id)
        if error is not None:
            return error
        try:
            size = _clamp_limit(limit)
            offset = _cursor_offset(cursor)
        except ValueError as exc:
            return _validation_error(str(exc))
        rows = [v for v in self.config.versions.values() if v.page_id == page.id]
        rows.sort(key=lambda v: v.number, reverse=True)
        items = [self._version_out(v, include_blocks=False) for v in rows]
        window, nxt = _paginate(items, size, offset, f"/wiki/api/v2/pages/{page.id}/versions")
        return {"results": window, "_links": {"base": BASE_URL, "next": nxt}}

    @tool
    def get_page_version(self, page_id: str, version_number: int) -> dict:
        """Read exactly what one published version says, including its frozen blocks.

        Args:
            page_id: Page id, e.g. "98310".
            version_number: 1-based version number to read, e.g. 4.

        Returns:
            Version snapshot with `citation_handle`, citable `status` plus `superseded_by` and
            `status_reason`, the serialized `body.atlas_doc_format.value` and frozen `blocks`;
            superseded and withdrawn versions still return their body.
        """
        page, error = self._require_page(page_id)
        if error is not None:
            return error
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _validation_error("version_number must be an integer such as 4")
        version = self.config.versions.get(f"{page.id}@{version_number}")
        if version is None:
            return _not_found(
                f"Page {page.id!r} has no version {version_number}; read list_page_versions first."
            )
        return self._version_out(version, include_blocks=True)

    # -- draft tools --------------------------------------------------------
    @tool
    def open_page_draft(self, page_id: str) -> dict:
        """Stage the next page version by pinning the current version and copying its blocks.

        Args:
            page_id: Page to stage a new version of, e.g. "98310".

        Returns:
            Draft record with `draft_id`, `base_version` (the page's current version), the
            staged title and `blocks`; no version number is consumed and the page is unchanged.
        """
        page, error = self._require_page(page_id)
        if error is not None:
            return error
        existing = self._open_draft_id(page.id)
        if existing is not None:
            return _conflict(
                f"Page {page.id!r} already has open draft {existing!r}; edit or discard it first."
            )

        def mutate(model: MainModel):
            taken = self._all_block_ids()
            seq = 0
            while True:
                seq += 1
                draft_id = f"draft_{page.id}_{seq}"
                if draft_id not in model.drafts:
                    break
            blocks: List[Block] = []
            for block in self._version_blocks(page):
                blocks.append(
                    Block(
                        block_id=self._alloc_block_id(model, draft_id, taken),
                        holder_type="draft",
                        holder_id=draft_id,
                        position=len(blocks),
                        type=block.type,
                        attrs=dict(block.attrs),
                        content=[AdfNode.model_validate(_node_dump(node)) for node in block.content],
                        decision=Decision(**block.decision.model_dump())
                        if block.decision is not None else None,
                    )
                )
            draft = PageDraft(
                draft_id=draft_id,
                page_id=page.id,
                base_version=page.version_number,
                title=page.title,
                message="",
                minor_edit=False,
                status="open",
                author_id=model.account_id,
                created_at=self._now(),
                published_version=None,
                blocks=_reindex(blocks),
            )
            model.drafts[draft_id] = draft
            return self._draft_out(draft)

        return self._apply(mutate)

    @tool
    def get_draft(self, draft_id: str) -> dict:
        """Read a draft's staged title, change note, base version, status and ordered blocks.

        Args:
            draft_id: Draft id from open_page_draft or get_page's `open_draft_id`.

        Returns:
            Draft record with `base_version`, `status` (open, published or discarded),
            `published_version` and the ordered `blocks`, so a prior publish stays observable.
        """
        draft, error = self._require_draft(draft_id)
        if error is not None:
            return error
        return self._draft_out(draft)

    @tool
    def update_draft(
        self,
        draft_id: str,
        title: Optional[str] = None,
        message: Optional[str] = None,
        minor_edit: Optional[bool] = None,
    ) -> dict:
        """Set the staged page title, version change note and minor-edit flag on an open draft.

        Args:
            draft_id: Open draft id, e.g. "draft_98310_1".
            title: Staged page title, non-blank; written to the page at publish.
            message: Non-blank change note cited with the new version, e.g.
                "Added D-7 — MP-148 moved to Sprint 12, due 2026-07-31".
            minor_edit: Minor-edit flag for the published version; defaults to false.

        Returns:
            Full draft record with the applied values; a draft that is not open is refused.
        """
        draft, error = self._require_draft(draft_id)
        if error is not None:
            return error
        if title is None and message is None and minor_edit is None:
            return _validation_error("Supply at least one of title, message or minor_edit.")
        if title is not None and _blank(title):
            return _validation_error("title must be a non-blank page title.")
        if message is not None and _blank(message):
            return _validation_error("message must be a non-blank version change note.")
        if minor_edit is not None and not isinstance(minor_edit, bool):
            return _validation_error("minor_edit must be a boolean.")
        if draft.status != "open":
            return _conflict(
                f"Draft {draft.draft_id!r} is {draft.status}; only an open draft accepts changes."
            )

        def mutate(model: MainModel):
            target = model.drafts[draft.draft_id]
            if title is not None:
                target.title = title
            if message is not None:
                target.message = message
            if minor_edit is not None:
                target.minor_edit = minor_edit
            return self._draft_out(target)

        return self._apply(mutate)

    @tool
    def add_draft_block(
        self,
        draft_id: str,
        type: Literal[
            "paragraph", "heading", "bulletList", "orderedList", "table",
            "panel", "codeBlock", "rule", "decision",
        ],
        attrs: Optional[AttrsInput] = None,
        content: Optional[AdfContent] = None,
        decision: Optional[DecisionInput] = None,
        position: Optional[int] = None,
    ) -> dict:
        """Insert one ordered block into an open draft, validating its ADF shape and decision payload.

        Args:
            draft_id: Open draft id, e.g. "draft_98310_1".
            type: Block node type: paragraph, heading, bulletList, orderedList, table, panel,
                codeBlock, rule or decision.
            attrs: Node attributes; heading requires {"level": 1-6}, decision and panel accept
                an optional {"panel_type": "info"|"note"|"warning"}.
            content: Ordered ADF child nodes; must be empty for rule and decision blocks.
            decision: Decision payload, required only when type is decision. Keys:
                decision_reference, decision_state (APPROVED|SUSPENDED|WITHDRAWN), decision_date
                (YYYY-MM-DD), workstream (METER|BILL|PORTAL), effective_date (APPROVED only),
                task_key, task_list, task_due_date, citations (array of {type, reference} with at
                least one non-task citation), suspension_reason (SUSPENDED only).
            position: 0-based insertion index; defaults to the end of the draft body.

        Returns:
            Full draft record with blocks in order and contiguous positions; an invalid block is
            refused and the draft is unchanged.
        """
        draft, error = self._require_draft(draft_id)
        if error is not None:
            return error
        if not isinstance(type, str):
            return _validation_error("type must be a block node type string.")
        if attrs is not None and not isinstance(attrs, dict):
            return _validation_error("attrs must be an object of node attributes.")
        if content is not None and not isinstance(content, list):
            return _validation_error("content must be an array of ADF child nodes.")
        if decision is not None and not isinstance(decision, dict):
            return _validation_error("decision must be an object of decision payload keys.")
        if position is not None and (isinstance(position, bool) or not isinstance(position, int)):
            return _validation_error("position must be an integer index among top-level blocks.")
        if draft.status != "open":
            return _conflict(
                f"Draft {draft.draft_id!r} is {draft.status}; only an open draft accepts new blocks."
            )
        try:
            new_attrs, nodes, dec = _prepare_block(type, attrs, content, decision)
        except ValueError as exc:
            return _validation_error(str(exc))

        def mutate(model: MainModel):
            target = model.drafts[draft.draft_id]
            taken = self._all_block_ids()
            blocks = list(target.blocks)
            index = len(blocks) if position is None else max(0, min(len(blocks), position))
            block = Block(
                block_id=self._alloc_block_id(model, target.draft_id, taken),
                holder_type="draft",
                holder_id=target.draft_id,
                position=index,
                type=type,
                attrs=new_attrs,
                content=nodes,
                decision=dec,
            )
            blocks.insert(index, block)
            target.blocks = _reindex(blocks)
            return self._draft_out(target)

        return self._apply(mutate)

    @tool
    def update_draft_block(
        self,
        draft_id: str,
        block_id: str,
        attrs: Optional[AttrsInput] = None,
        content: Optional[AdfContent] = None,
        decision: Optional[DecisionInput] = None,
        position: Optional[int] = None,
    ) -> dict:
        """Correct or reorder one block in an open draft, revalidating it as add_draft_block does.

        Args:
            draft_id: Open draft id, e.g. "draft_98310_1".
            block_id: Block id inside that draft, e.g. "blk_draft_98310_1_0004".
            attrs: Replacement node attributes for the block, validated against its type.
            content: Replacement ordered child ADF nodes for the block.
            decision: Replacement decision payload (same keys as add_draft_block); only valid on
                a block whose type is decision.
            position: New 0-based position among top-level blocks; others shift to stay contiguous.

        Returns:
            Full draft record with the corrected block in its new position; an unknown block or
            non-open draft is refused without changing anything.
        """
        draft, error = self._require_draft(draft_id)
        if error is not None:
            return error
        if not isinstance(block_id, str):
            return _validation_error("block_id must be a string block id from this draft.")
        if attrs is None and content is None and decision is None and position is None:
            return _validation_error(
                "Supply at least one of attrs, content, decision or position."
            )
        if attrs is not None and not isinstance(attrs, dict):
            return _validation_error("attrs must be an object of node attributes.")
        if content is not None and not isinstance(content, list):
            return _validation_error("content must be an array of ADF child nodes.")
        if decision is not None and not isinstance(decision, dict):
            return _validation_error("decision must be an object of decision payload keys.")
        if position is not None and (isinstance(position, bool) or not isinstance(position, int)):
            return _validation_error("position must be an integer index among top-level blocks.")
        if draft.status != "open":
            return _conflict(
                f"Draft {draft.draft_id!r} is {draft.status}; only an open draft accepts changes."
            )
        existing = next((b for b in draft.blocks if b.block_id == block_id), None)
        if existing is None:
            return _not_found(
                f"Block {block_id!r} is not part of draft {draft.draft_id!r}; read get_draft for its blocks."
            )

        def mutate(model: MainModel):
            target = model.drafts[draft.draft_id]
            block = next(b for b in target.blocks if b.block_id == block_id)
            if decision is not None and block.type != "decision":
                raise ValueError(
                    f"block.decision is only allowed on a block whose type is decision, not {block.type!r}"
                )
            new_attrs = dict(block.attrs)
            if attrs is not None:
                new_attrs = {}
                for attr_key, attr_value in attrs.items():
                    new_attrs[attr_key] = (
                        _coerce_level(attr_value, "block.attrs.level")
                        if attr_key == "level" else attr_value
                    )
            new_decision = block.decision
            if decision is not None:
                new_decision = _prepare_block("decision", new_attrs, None, decision)[2]
            nodes = block.content
            if content is not None:
                nodes = [AdfNode.model_validate(node) for node in content]
            _validate_block_input(
                block.type,
                new_attrs,
                [
                    _node_dump(node) if isinstance(node, AdfNode) else node
                    for node in (nodes or [])
                ],
                new_decision.model_dump() if new_decision is not None else None,
                "block",
            )
            block.attrs = new_attrs
            block.content = nodes
            block.decision = new_decision
            blocks = list(target.blocks)
            if position is not None:
                index = max(0, min(len(blocks) - 1, position))
                blocks.remove(block)
                blocks.insert(index, block)
            target.blocks = _reindex(blocks)
            return self._draft_out(target)

        try:
            return self._apply(mutate)
        except ValueError as exc:
            return _validation_error(str(exc))

    @tool
    def remove_draft_block(self, draft_id: str, block_id: str) -> dict:
        """Remove one block from an open draft and close the gap in block positions.

        Args:
            draft_id: Open draft id, e.g. "draft_98310_1".
            block_id: Block id to remove from that draft.

        Returns:
            Full draft record with the remaining blocks at contiguous positions; no version
            number is consumed and published versions are untouched.
        """
        draft, error = self._require_draft(draft_id)
        if error is not None:
            return error
        if not isinstance(block_id, str):
            return _validation_error("block_id must be a string block id from this draft.")
        if draft.status != "open":
            return _conflict(
                f"Draft {draft.draft_id!r} is {draft.status}; only an open draft accepts changes."
            )
        if not any(b.block_id == block_id for b in draft.blocks):
            return _not_found(
                f"Block {block_id!r} is not part of draft {draft.draft_id!r}; read get_draft for its blocks."
            )

        def mutate(model: MainModel):
            target = model.drafts[draft.draft_id]
            target.blocks = _reindex([b for b in target.blocks if b.block_id != block_id])
            return self._draft_out(target)

        return self._apply(mutate)

    @tool
    def discard_draft(self, draft_id: str) -> dict:
        """Throw away an open draft's staged changes without consuming a version number.

        Args:
            draft_id: Draft id to discard, e.g. "draft_98310_1".

        Returns:
            Draft record with `status` "discarded" and its staged blocks still readable; the
            page and all published versions are untouched. Published drafts are refused.
        """
        draft, error = self._require_draft(draft_id)
        if error is not None:
            return error
        if draft.status != "open":
            return _conflict(
                f"Draft {draft.draft_id!r} is {draft.status}; only an open draft can be discarded. "
                "A published version is retired with withdraw_page_version or a new version."
            )

        def mutate(model: MainModel):
            target = model.drafts[draft.draft_id]
            target.status = "discarded"
            return self._draft_out(target)

        return self._apply(mutate)

    @tool
    def publish_draft(self, draft_id: str) -> dict:
        """Publish an open draft as the page's next numbered version and return its citation handle.

        Args:
            draft_id: Open, gate-passing draft id, e.g. "draft_98310_1".

        Returns:
            Page object with the new `version.number`, `message` and `citation_handle` such as
            "98310@4", plus `previous_version_status` and `draft_status`. The draft must be open,
            its message non-blank, its `base_version` equal to the page's current version, and
            each decision block complete for its decision_state with one block per reference.
        """
        draft, error = self._require_draft(draft_id)
        if error is not None:
            return error
        if draft.status != "open":
            return _conflict(
                f"Draft {draft.draft_id!r} is {draft.status}; only an open draft can be published."
            )
        page = self.config.pages.get(draft.page_id)
        if page is None:
            return _not_found(f"Draft {draft.draft_id!r} points at unknown page {draft.page_id!r}.")
        if draft.base_version != page.version_number:
            return _conflict(
                f"{page.title} changed since you opened the draft — reload version "
                f"{page.version_number} and re-stage."
            )
        if _blank(draft.message):
            return _validation_error(
                "message must be a non-blank version change note before publishing; "
                "call update_draft first."
            )
        if _blank(draft.title):
            return _validation_error("title must be a non-blank page title before publishing.")

        seen: Dict[str, int] = {}
        try:
            for block in draft.blocks:
                if block.type != "decision":
                    continue
                if block.decision is None:
                    raise ValueError(
                        f"block {block.block_id} of type decision carries no decision payload"
                    )
                payload = block.decision.model_dump()
                _validate_decision_payload(payload, f"block {block.block_id}.decision")
                reference = payload["decision_reference"]
                if reference in seen:
                    raise ValueError(
                        f"block {block.block_id}.decision.decision_reference {reference!r} is already "
                        f"recorded by block position {seen[reference]}; keep exactly one decision "
                        "block per decision reference"
                    )
                seen[reference] = block.position
        except ValueError as exc:
            return _validation_error(f"Publish gate failed: {exc}")

        new_number = draft.base_version + 1
        handle = f"{page.id}@{new_number}"
        now = self._now()
        previous_number = page.version_number

        def mutate(model: MainModel):
            target_page = model.pages[page.id]
            target_draft = model.drafts[draft.draft_id]
            taken = self._all_block_ids()
            frozen: List[Block] = []
            for block in target_draft.blocks:
                frozen.append(
                    Block(
                        block_id=self._alloc_block_id(model, handle, taken),
                        holder_type="version",
                        holder_id=handle,
                        position=len(frozen),
                        type=block.type,
                        attrs=dict(block.attrs),
                        content=[AdfNode.model_validate(_node_dump(node)) for node in block.content],
                        decision=Decision(**block.decision.model_dump())
                        if block.decision is not None else None,
                    )
                )
            version = PageVersion(
                page_id=target_page.id,
                number=new_number,
                message=target_draft.message,
                minor_edit=target_draft.minor_edit,
                author_id=model.account_id,
                created_at=now,
                citation_handle=handle,
                status="current",
                superseded_by=None,
                status_reason=None,
                status_changed_at=None,
                blocks=_reindex(frozen),
            )
            previous_handle = f"{target_page.id}@{previous_number}"
            previous = model.versions.get(previous_handle)
            previous_status = None
            if previous is not None:
                if previous.status == "current":
                    previous.status = "superseded"
                    previous.status_changed_at = now
                previous.superseded_by = new_number
                previous_status = {
                    "number": previous.number,
                    "status": previous.status,
                    "superseded_by": previous.superseded_by,
                }
            model.versions[handle] = version
            target_page.title = target_draft.title
            target_page.version_number = new_number
            target_page.version_message = target_draft.message
            target_page.version_minor_edit = target_draft.minor_edit
            target_page.version_author_id = model.account_id
            target_page.version_created_at = now
            target_page.webui_link = self._page_link(target_page)
            target_draft.status = "published"
            target_draft.published_version = new_number
            return {
                "id": target_page.id,
                "status": target_page.status,
                "title": target_page.title,
                "spaceId": target_page.space_id,
                "parentId": target_page.parent_id,
                "version": {
                    "number": new_number,
                    "message": version.message,
                    "minorEdit": version.minor_edit,
                    "authorId": version.author_id,
                    "createdAt": version.created_at,
                },
                "citation_handle": handle,
                "body": _adf_body(version.blocks),
                "blocks": [_block_out(block) for block in version.blocks],
                "previous_version_status": previous_status,
                "draft_status": "published",
                "_links": {"webui": target_page.webui_link},
            }

        return self._apply(mutate)

    @tool
    def withdraw_page_version(self, page_id: str, version_number: int, reason: str) -> dict:
        """Retire the page's latest published version with a reason while keeping its body readable.

        Args:
            page_id: Page id, e.g. "98310".
            version_number: Number of the version to withdraw; must be the page's current
                version, e.g. 4.
            reason: Non-blank reason recorded on the version, e.g. "Client withdrew TAM-SC-014
                pending finance sign-off".

        Returns:
            Version record with `status` "withdrawn", `citation_handle`, `status_reason` and
            `status_changed_at`, plus its frozen blocks; the page and earlier versions stay
            readable and the next publish still takes the next integer.
        """
        page, error = self._require_page(page_id)
        if error is not None:
            return error
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _validation_error("version_number must be an integer such as 4.")
        if _blank(reason):
            return _validation_error("reason must be a non-blank withdrawal reason.")
        version = self.config.versions.get(f"{page.id}@{version_number}")
        if version is None:
            return _not_found(
                f"Page {page.id!r} has no version {version_number}; read list_page_versions first."
            )
        if version_number != page.version_number:
            return _conflict(
                f"Version {version_number} of page {page.id!r} is {version.status}; only the current "
                f"version {page.version_number} can be withdrawn."
            )
        if version.status == "withdrawn":
            return _conflict(
                f"Version {version_number} of page {page.id!r} is already withdrawn: "
                f"{version.status_reason!r}."
            )

        def mutate(model: MainModel):
            target = model.versions[f"{page.id}@{version_number}"]
            target.status = "withdrawn"
            target.status_reason = reason
            target.status_changed_at = self._now()
            return {
                "pageId": target.page_id,
                "page_status": model.pages[target.page_id].status,
                "citation_handle": target.citation_handle,
                "number": target.number,
                "message": target.message,
                "createdAt": target.created_at,
                "status": target.status,
                "superseded_by": target.superseded_by,
                "status_reason": target.status_reason,
                "status_changed_at": target.status_changed_at,
                "blocks": [_block_out(block) for block in target.blocks],
            }

        return self._apply(mutate)

    @tool
    def add_page_comment(
        self,
        page_id: str,
        body_text: str,
        parent_comment_id: Optional[str] = None,
    ) -> dict:
        """Add a page-level (footer) comment recording a note that is not part of any version body.

        Args:
            page_id: Page to comment on, e.g. "98310".
            body_text: Plain-text comment, non-blank, e.g. "MP-148 revised to due 2026-07-31 per
                D-7 and TAM-SC-014 (page version 4)."
            parent_comment_id: Existing comment id on the same page to reply under; omit for a
                top-level comment.

        Returns:
            Created comment with its `id`, `pageId`, `authorId`, `createdAt` and ADF `body`;
            the page's version number and published versions are unchanged.
        """
        page, error = self._require_page(page_id)
        if error is not None:
            return error
        if _blank(body_text):
            return _validation_error("body_text must be a non-blank comment.")
        if parent_comment_id is not None:
            if not isinstance(parent_comment_id, str):
                return _validation_error("parent_comment_id must be a comment id string.")
            parent = self.config.comments.get(parent_comment_id)
            if parent is None or parent.page_id != page.id:
                return _not_found(
                    f"No comment {parent_comment_id!r} on page {page.id!r}; read list_page_comments "
                    "for that page's comment ids."
                )

        def mutate(model: MainModel):
            while True:
                model.comment_seq += 1
                comment_id = str(model.comment_seq)
                if comment_id not in model.comments:
                    break
            comment = Comment(
                id=comment_id,
                page_id=page.id,
                parent_comment_id=parent_comment_id,
                author_id=model.account_id,
                created_at=self._now(),
                status="current",
                body=_paragraph_body(body_text),
            )
            model.comments[comment_id] = comment
            return self._comment_out(comment)

        return self._apply(mutate)

    @tool
    def list_page_comments(
        self,
        page_id: str,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict:
        """List a page's footer comments oldest-first, across every version.

        Args:
            page_id: Page id, e.g. "98310".
            limit: Page size, 1-250; values outside the range are clamped. Defaults to 25.
            cursor: Opaque cursor from a previous response's `_links.next`.

        Returns:
            Object with `results` (id, status, pageId, parentCommentId, authorId, createdAt and
            ADF `body`) and `_links.next`, or null at the end.
        """
        page, error = self._require_page(page_id)
        if error is not None:
            return error
        try:
            size = _clamp_limit(limit)
            offset = _cursor_offset(cursor)
        except ValueError as exc:
            return _validation_error(str(exc))
        rows = [c for c in self.config.comments.values() if c.page_id == page.id]
        rows.sort(key=lambda c: (c.created_at, int(c.id) if c.id.isdigit() else 0))
        items = [self._comment_out(comment) for comment in rows]
        window, nxt = _paginate(items, size, offset, f"/wiki/api/v2/pages/{page.id}/footer-comments")
        return {"results": window, "_links": {"base": BASE_URL, "next": nxt}}


TOOL_CLASS = WikiSpace
