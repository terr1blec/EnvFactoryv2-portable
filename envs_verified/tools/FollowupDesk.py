"""FollowupDesk — Linden Design Studio's simulator-local follow-up case and unsent draft desk.

All request/response shapes here are simulator-local and unverified against any vendor API.
FollowupDesk owns open follow-up cases, immutable inbound brief receipts and unsent draft
versions. It never sends messages and never mutates ProfileStore or ContactGraph.
"""

import re
from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

OPERATOR = "service_lead_linden"
OPENING_TIME = "2026-10-06T09:00:00+00:00"

CASE_STATUSES = ("open", "brief_received", "drafted")
EVENT_TYPES = (
    "case_opened",
    "brief_received",
    "brief_superseded",
    "draft_created",
    "draft_superseded",
    "draft_revised",
    "draft_withdrawn",
)
SOURCE_SYSTEMS = ("profile_store", "contact_graph")
DRAFT_STATUSES = ("current", "superseded", "withdrawn")


# --------------------------------------------------------------------------- models


class Citation(BaseModel):
    """Provenance value object: a source reference preserved as given, not cryptographic verification."""

    source_system: Literal["profile_store", "contact_graph"] = Field(
        description="Upstream member that asserted the reference."
    )
    ref: str = Field(description="Opaque upstream reference preserved verbatim, e.g. VIS-104-02 or PR-104.")
    client_ref: str = Field(description="Client scope asserted by the upstream member for this reference.")
    label: Optional[str] = Field(default=None, description="Optional short human label for the cited fact.")
    as_of: Optional[str] = Field(default=None, description="Optional YYYY-MM-DD date the cited fact applies to.")


class FollowupCase(BaseModel):
    """One open client-service follow-up request scoped to exactly one client."""

    followup_id: str = Field(description="Case id in FOLLOW-### form.")
    client_ref: str = Field(description="The single authorized client scope in CL-### form; immutable.")
    contact_display_name: str = Field(description="Display-name hint only; never used as an identity key.")
    project_ref: Optional[str] = Field(default=None, description="Optional peer-supplied PR-### project reference.")
    review_window_start: str = Field(description="Europe/London review window start date, YYYY-MM-DD.")
    review_window_end: str = Field(description="Europe/London review window end date, YYYY-MM-DD.")
    due_date: str = Field(description="Europe/London due date, YYYY-MM-DD.")
    status: Literal["open", "brief_received", "drafted"] = Field(
        default="open", description="Derived case status from whether a current brief and current draft exist."
    )
    assigned_lead: str = Field(description="Operator identity allowed to write this case.")
    opening_evidence_refs: List[str] = Field(
        default_factory=list, description="Evidence reference ids only, never archive text or phone digits."
    )
    opened_at: str = Field(description="ISO-8601 instant the case was opened.")
    updated_at: str = Field(description="ISO-8601 instant of the last accepted write to the case.")


class BriefReceipt(BaseModel):
    """An immutable local receipt of one inbound ProfileStore brief version."""

    receipt_id: str = Field(description="Local receipt id in BR-#### form.")
    followup_id: str = Field(description="The FOLLOW-### case this receipt belongs to.")
    client_ref: str = Field(description="Client scope asserted for the receipt; equals the case scope.")
    source_system: Literal["profile_store"] = Field(
        default="profile_store", description="Fixed upstream member for inbound brief receipts."
    )
    brief_ref: str = Field(description="ProfileStore's opaque brief identity, preserved verbatim.")
    brief_version: str = Field(description="ProfileStore's opaque version token, preserved verbatim.")
    issued_at: str = Field(description="ISO-8601 instant supplied by ProfileStore when the brief version was issued.")
    received_at: str = Field(description="ISO-8601 runtime clock instant when FollowupDesk accepted the receipt.")
    summary_text: str = Field(description="Bounded ProfileStore-authored summary, stored verbatim.")
    citations: List[Citation] = Field(default_factory=list, description="Recorded provenance, not verification.")
    erasure_refs: List[str] = Field(default_factory=list, description="Content-free tombstone or receipt ids.")
    status: Literal["current", "superseded"] = Field(default="current", description="Receipt status.")
    superseded_by_receipt_id: Optional[str] = Field(
        default=None, description="Local receipt id that superseded this one, or null while current."
    )


class DraftVersion(BaseModel):
    """One immutable unsent draft edition for a case."""

    draft_id: str = Field(description="Local draft id in DR-#### form.")
    followup_id: str = Field(description="The FOLLOW-### case this draft belongs to.")
    client_ref: str = Field(description="Client scope; equals the case scope.")
    version: int = Field(ge=1, description="1-based draft version, monotonic within the case.")
    status: Literal["current", "superseded", "withdrawn"] = Field(default="current", description="Draft status.")
    subject: str = Field(description="Operator-authored draft subject.")
    body: str = Field(description="Operator-authored plain-text body; no recipient or channel is stored.")
    citations: List[Citation] = Field(default_factory=list, description="Recorded provenance, not verification.")
    brief_receipt_id: str = Field(description="The current BriefReceipt id this draft was written against.")
    brief_version: str = Field(description="Copied from the controlling receipt for readback.")
    supersedes_draft_id: Optional[str] = Field(default=None, description="Draft id explicitly replaced, or null.")
    superseded_by_draft_id: Optional[str] = Field(default=None, description="Draft id that replaced this one.")
    superseded_by_brief_receipt_id: Optional[str] = Field(
        default=None, description="Receipt id whose acceptance superseded this draft."
    )
    withdrawn_reason: Optional[str] = Field(default=None, description="Operator reason stored on withdrawal.")
    change_reason: Optional[str] = Field(default=None, description="Operator reason stored on a revised replacement.")
    created_at: str = Field(description="ISO-8601 runtime clock instant when this draft version was created.")
    created_by: str = Field(description="Signed-in operator identity that created the draft.")
    sent: bool = Field(default=False, description="Always false; FollowupDesk has no send capability.")


class CaseActivity(BaseModel):
    """A content-free, append-only case log row used for readback."""

    event_id: str = Field(description="Local event id in EV-#### form.")
    followup_id: str = Field(description="The FOLLOW-### case this event belongs to.")
    at: str = Field(description="ISO-8601 runtime clock instant of the accepted write.")
    event_type: Literal[
        "case_opened",
        "brief_received",
        "brief_superseded",
        "draft_created",
        "draft_superseded",
        "draft_revised",
        "draft_withdrawn",
    ] = Field(description="Closed event catalogue value.")
    refs: List[str] = Field(default_factory=list, description="Ids only; never business payload text.")
    actor: str = Field(description="Signed-in operator identity that caused the accepted event.")


def _opening_cases() -> Dict[str, FollowupCase]:
    return {
        "FOLLOW-104": FollowupCase(
            followup_id="FOLLOW-104",
            client_ref="CL-104",
            contact_display_name="Alex Morgan",
            project_ref="PR-104",
            review_window_start="2026-09-20",
            review_window_end="2026-10-06",
            due_date="2026-10-09",
            status="open",
            assigned_lead=OPERATOR,
            opening_evidence_refs=["VIS-104-01", "VIS-104-02", "VIS-104-03"],
            opened_at="2026-09-20T09:00:00+01:00",
            updated_at=OPENING_TIME,
        ),
        "FOLLOW-208": FollowupCase(
            followup_id="FOLLOW-208",
            client_ref="CL-208",
            contact_display_name="Alex Morgan",
            project_ref="PR-208",
            review_window_start="2026-10-01",
            review_window_end="2026-10-14",
            due_date="2026-10-16",
            status="open",
            assigned_lead="service_lead_redland",
            opening_evidence_refs=[],
            opened_at="2026-10-01T09:00:00+01:00",
            updated_at=OPENING_TIME,
        ),
    }


class MainModel(BaseModel):
    """Complete FollowupDesk state; an empty dict yields a valid opening world."""

    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned ISO-8601 clock.")
    operator: str = Field(default=OPERATOR, description="Signed-in service lead identity.")
    followup_seq: int = Field(default=300, description="Next FOLLOW-### numeric suffix to allocate.")
    receipt_seq: int = Field(default=0, description="Next BR-#### receipt sequence to allocate.")
    draft_seq: int = Field(default=0, description="Next DR-#### draft sequence to allocate.")
    event_seq: int = Field(default=0, description="Next EV-#### activity sequence to allocate.")
    cases: Dict[str, FollowupCase] = Field(default_factory=_opening_cases, description="Cases keyed by followup_id.")
    receipts: Dict[str, BriefReceipt] = Field(default_factory=dict, description="Brief receipts keyed by receipt_id.")
    drafts: Dict[str, DraftVersion] = Field(default_factory=dict, description="Draft versions keyed by draft_id.")
    activity: Dict[str, CaseActivity] = Field(default_factory=dict, description="Activity rows keyed by event_id.")


# --------------------------------------------------------------------------- policy


AUTHORING_POLICY = {
    "seed": ["/cases"],
    "advance": [],
    "protected": [
        "/current_time",
        "/operator",
        "/followup_seq",
        "/receipt_seq",
        "/draft_seq",
        "/event_seq",
        "/receipts",
        "/drafts",
        "/activity",
    ],
    "collections": {
        "/cases": {"key": "followup_id", "counter": "/followup_seq", "counter_prefix": "FOLLOW-", "counter_offset": 1},
        "/receipts": {"key": "receipt_id", "counter": "/receipt_seq", "counter_prefix": "BR-", "counter_offset": 1},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DR-", "counter_offset": 1},
        "/activity": {"key": "event_id", "counter": "/event_seq", "counter_prefix": "EV-", "counter_offset": 1},
    },
}


# --------------------------------------------------------------------------- helpers


def _error(code: str, message: str, field: Optional[str] = None) -> Dict[str, str]:
    payload: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return payload


class _Refusal(Exception):
    def __init__(self, payload: Dict[str, str]):
        super().__init__(payload.get("message", "refused"))
        self.payload = payload


def _refuse(code: str, message: str, field: Optional[str] = None) -> _Refusal:
    return _Refusal(_error(code, message, field))


def _id_seq(prefix: str, value: str) -> int:
    if not isinstance(value, str):
        return 0
    match = re.match(re.escape(prefix) + r"(\d+)$", value)
    return int(match.group(1)) if match else 0


def _alloc_id(data: dict, counter_field: str, prefix: str, width: int, collection: dict, floor: int = 1) -> str:
    seq = data.get(counter_field)
    if not isinstance(seq, int) or isinstance(seq, bool):
        seq = 0
    highest = 0
    pattern = re.compile(re.escape(prefix) + r"(\d+)$")
    for key in collection:
        if not isinstance(key, str):
            continue
        match = pattern.match(key)
        if match:
            highest = max(highest, int(match.group(1)))
    seq = max(seq, highest + 1, floor)
    new_id = "{0}{1:0{2}d}".format(prefix, seq, width)
    while new_id in collection:
        seq += 1
        new_id = "{0}{1:0{2}d}".format(prefix, seq, width)
    data[counter_field] = seq + 1
    return new_id


def _parse_calendar_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _refuse("invalid_request", "{0} must be a calendar date string in YYYY-MM-DD form".format(field), field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _refuse("invalid_request", "{0} must be a calendar date string in YYYY-MM-DD form".format(field), field)
    if parsed.isoformat() != value:
        raise _refuse("invalid_request", "{0} must be an exact YYYY-MM-DD calendar date".format(field), field)
    return parsed


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or "T" not in value:
        raise _refuse(
            "invalid_request",
            "{0} must be an ISO-8601 date-time string such as 2026-10-06T09:00:00+00:00".format(field),
            field,
        )
    raw = value.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise _refuse(
            "invalid_request",
            "{0} must be an ISO-8601 date-time string such as 2026-10-06T09:00:00+00:00".format(field),
            field,
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _instant(text: str) -> datetime:
    raw = str(text or "").strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _version_key(token: str):
    match = re.search(r"(\d+)", token or "")
    if match:
        return (1, int(match.group(1)), token or "")
    return (0, 0, token or "")


def _derive_status(data: dict, followup_id: str) -> str:
    for draft in data["drafts"].values():
        if draft["followup_id"] == followup_id and draft["status"] == "current":
            return "drafted"
    for receipt in data["receipts"].values():
        if receipt["followup_id"] == followup_id and receipt["status"] == "current":
            return "brief_received"
    return "open"


def _build_citations(raw, field: str) -> List[Citation]:
    if not isinstance(raw, list):
        raise _refuse("invalid_request", "{0} must be a list of citation objects".format(field), field)
    built: List[Citation] = []
    for index, item in enumerate(raw):
        where = "{0}[{1}]".format(field, index)
        if not isinstance(item, dict):
            raise _refuse(
                "invalid_request",
                "{0} must be an object with source_system, ref and client_ref".format(where),
                where,
            )
        source = item.get("source_system")
        ref = item.get("ref")
        client_ref = item.get("client_ref")
        label = item.get("label")
        as_of = item.get("as_of")
        if source not in SOURCE_SYSTEMS:
            raise _refuse(
                "invalid_request",
                "{0}.source_system must be profile_store or contact_graph".format(where),
                "{0}.source_system".format(where),
            )
        if not isinstance(ref, str) or not ref:
            raise _refuse(
                "invalid_request", "{0}.ref must be a non-empty reference string".format(where), "{0}.ref".format(where)
            )
        if not isinstance(client_ref, str) or not client_ref:
            raise _refuse(
                "invalid_request",
                "{0}.client_ref must be a non-empty client reference such as CL-104".format(where),
                "{0}.client_ref".format(where),
            )
        if label is not None and not isinstance(label, str):
            raise _refuse(
                "invalid_request", "{0}.label must be a string or null".format(where), "{0}.label".format(where)
            )
        if as_of is not None:
            _parse_calendar_date(as_of, "{0}.as_of".format(where))
        built.append(Citation(source_system=source, ref=ref, client_ref=client_ref, label=label, as_of=as_of))
    return built


def _clean_ref_list(raw, field: str) -> List[str]:
    if not isinstance(raw, list):
        raise _refuse("invalid_request", "{0} must be a list of reference strings".format(field), field)
    cleaned: List[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, str) or not item:
            raise _refuse(
                "invalid_request",
                "{0}[{1}] must be a non-empty reference string".format(field, index),
                field,
            )
        cleaned.append(item)
    return cleaned


def _require_text(value, field: str, maximum: int) -> str:
    if not isinstance(value, str):
        raise _refuse("invalid_request", "{0} must be a text string".format(field), field)
    if len(value) < 1 or len(value) > maximum:
        raise _refuse(
            "invalid_request", "{0} must be between 1 and {1} characters".format(field, maximum), field
        )
    return value


# --------------------------------------------------------------------------- authoring hook


def _seed_case_date(case_id: str, case: dict, field: str) -> date:
    value = case.get(field)
    if not isinstance(value, str):
        raise ValueError(
            "case {0}: {1} must be a YYYY-MM-DD date string, received {2!r}".format(case_id, field, value)
        )
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(
            "case {0}: {1} must be a YYYY-MM-DD date string, received {2!r}".format(case_id, field, value)
        )
    if parsed.isoformat() != value:
        raise ValueError(
            "case {0}: {1} must be an exact YYYY-MM-DD calendar date, received {2!r}".format(case_id, field, value)
        )
    return parsed


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed/Advance authoring; the host owns permissions and clocks."""

    before_cases = before.get("cases") or {}
    after_cases = after.get("cases") or {}
    for case_id, case in after_cases.items():
        if not isinstance(case, dict):
            raise ValueError("case {0}: must be an object".format(case_id))
        if case.get("followup_id") != case_id:
            raise ValueError(
                "case {0}: followup_id must equal the collection key, received {1!r}".format(
                    case_id, case.get("followup_id")
                )
            )
        if case.get("status") not in CASE_STATUSES:
            raise ValueError(
                "case {0}: status must be one of {1}, received {2!r}".format(
                    case_id, ", ".join(CASE_STATUSES), case.get("status")
                )
            )
        previous = before_cases.get(case_id)
        if previous is not None:
            for field in ("followup_id", "client_ref", "assigned_lead", "opened_at"):
                if case.get(field) != previous.get(field):
                    raise ValueError(
                        "case {0}: {1} is immutable; accepted value {2!r}, received {3!r}".format(
                            case_id, field, previous.get(field), case.get(field)
                        )
                    )
            continue
        client_ref = case.get("client_ref")
        if not isinstance(client_ref, str) or not re.match(r"^CL-\d{3}$", client_ref):
            raise ValueError(
                "case {0}: client_ref must be a CL-### client reference, received {1!r}".format(case_id, client_ref)
            )
        start = _seed_case_date(case_id, case, "review_window_start")
        end = _seed_case_date(case_id, case, "review_window_end")
        due = _seed_case_date(case_id, case, "due_date")
        if end < start:
            raise ValueError(
                "case {0}: review_window_end {1} must not precede review_window_start {2}".format(
                    case_id, end.isoformat(), start.isoformat()
                )
            )
        if due < end:
            raise ValueError(
                "case {0}: due_date {1} must not precede review_window_end {2}".format(
                    case_id, due.isoformat(), end.isoformat()
                )
            )
        refs = case.get("opening_evidence_refs")
        if not isinstance(refs, list) or any(not isinstance(item, str) or not item for item in refs):
            raise ValueError(
                "case {0}: opening_evidence_refs must be a list of non-empty reference strings".format(case_id)
            )

    for receipt_id, receipt in (after.get("receipts") or {}).items():
        if not isinstance(receipt, dict) or receipt.get("receipt_id") != receipt_id:
            raise ValueError("receipt {0}: receipt_id must equal the collection key".format(receipt_id))
        owner = after_cases.get(receipt.get("followup_id"))
        if owner is None:
            raise ValueError(
                "receipt {0}: followup_id {1!r} does not exist".format(receipt_id, receipt.get("followup_id"))
            )
        if receipt.get("client_ref") != owner.get("client_ref"):
            raise ValueError(
                "receipt {0}: client_ref {1!r} must equal case scope {2!r}".format(
                    receipt_id, receipt.get("client_ref"), owner.get("client_ref")
                )
            )

    for draft_id, draft in (after.get("drafts") or {}).items():
        if not isinstance(draft, dict) or draft.get("draft_id") != draft_id:
            raise ValueError("draft {0}: draft_id must equal the collection key".format(draft_id))
        owner = after_cases.get(draft.get("followup_id"))
        if owner is None:
            raise ValueError(
                "draft {0}: followup_id {1!r} does not exist".format(draft_id, draft.get("followup_id"))
            )
        if draft.get("client_ref") != owner.get("client_ref"):
            raise ValueError(
                "draft {0}: client_ref {1!r} must equal case scope {2!r}".format(
                    draft_id, draft.get("client_ref"), owner.get("client_ref")
                )
            )
        receipt = (after.get("receipts") or {}).get(draft.get("brief_receipt_id"))
        if receipt is None:
            raise ValueError(
                "draft {0}: brief_receipt_id {1!r} does not exist".format(draft_id, draft.get("brief_receipt_id"))
            )
        if receipt.get("followup_id") != draft.get("followup_id"):
            raise ValueError(
                "draft {0}: brief_receipt_id {1!r} belongs to another case".format(
                    draft_id, draft.get("brief_receipt_id")
                )
            )

    for event_id, event in (after.get("activity") or {}).items():
        if not isinstance(event, dict) or event.get("event_id") != event_id:
            raise ValueError("activity {0}: event_id must equal the collection key".format(event_id))
        if event.get("followup_id") not in after_cases:
            raise ValueError(
                "activity {0}: followup_id {1!r} does not exist".format(event_id, event.get("followup_id"))
            )
        if event.get("event_type") not in EVENT_TYPES:
            raise ValueError(
                "activity {0}: event_type must be one of {1}, received {2!r}".format(
                    event_id, ", ".join(EVENT_TYPES), event.get("event_type")
                )
            )


# --------------------------------------------------------------------------- environment


class FollowupDesk:
    """Simulator-local staff desk for open follow-up cases and unsent draft versions."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------

    def _begin(self) -> dict:
        return self.config.model_dump()

    def _commit(self, data: dict) -> None:
        try:
            self.config = MainModel(**data)
        except ValidationError:
            raise _refuse("invalid_request", "the requested change would produce an invalid state and was refused")

    def _case_view(self, data: dict, case: dict) -> dict:
        return {
            "followup_id": case["followup_id"],
            "client_ref": case["client_ref"],
            "contact_display_name": case["contact_display_name"],
            "project_ref": case["project_ref"],
            "review_window_start": case["review_window_start"],
            "review_window_end": case["review_window_end"],
            "due_date": case["due_date"],
            "status": _derive_status(data, case["followup_id"]),
            "assigned_lead": case["assigned_lead"],
            "writable": case["assigned_lead"] == data["operator"],
            "opening_evidence_refs": list(case["opening_evidence_refs"]),
            "opened_at": case["opened_at"],
            "updated_at": case["updated_at"],
        }

    def _writable_case(self, data: dict, followup_id, client_ref=None) -> dict:
        if not isinstance(followup_id, str) or not followup_id:
            raise _refuse(
                "invalid_request", "followup_id must be a non-empty case id such as FOLLOW-104", "followup_id"
            )
        case = data["cases"].get(followup_id)
        if case is None:
            raise _refuse("case_not_found", "case not found", "followup_id")
        if case["assigned_lead"] != data["operator"]:
            raise _refuse("out_of_scope", "case is not assigned to the signed-in operator", "followup_id")
        if client_ref is not None:
            if not isinstance(client_ref, str) or not client_ref:
                raise _refuse(
                    "invalid_request",
                    "client_ref must be a non-empty client reference such as CL-104",
                    "client_ref",
                )
            if client_ref != case["client_ref"]:
                raise _refuse("client_scope_mismatch", "client_ref does not match the case scope", "client_ref")
        return case

    def _receipts_for(self, data: dict, followup_id: str) -> List[dict]:
        rows = [r for r in data["receipts"].values() if r["followup_id"] == followup_id]
        rows.sort(key=lambda r: (_instant(r["received_at"]), _id_seq("BR-", r["receipt_id"])), reverse=True)
        return rows

    def _current_receipt(self, data: dict, followup_id: str) -> Optional[dict]:
        for receipt in self._receipts_for(data, followup_id):
            if receipt["status"] == "current":
                return receipt
        return None

    def _drafts_for(self, data: dict, followup_id: str) -> List[dict]:
        rows = [d for d in data["drafts"].values() if d["followup_id"] == followup_id]
        rows.sort(key=lambda d: d["version"], reverse=True)
        return rows

    def _current_draft(self, data: dict, followup_id: str) -> Optional[dict]:
        for draft in self._drafts_for(data, followup_id):
            if draft["status"] == "current":
                return draft
        return None

    def _append_activity(self, data: dict, followup_id: str, event_type: str, refs: List[str]) -> str:
        event_id = _alloc_id(data, "event_seq", "EV-", 4, data["activity"])
        data["activity"][event_id] = {
            "event_id": event_id,
            "followup_id": followup_id,
            "at": data["current_time"],
            "event_type": event_type,
            "refs": [str(ref) for ref in refs if isinstance(ref, str) and ref],
            "actor": data["operator"],
        }
        return event_id

    def _receipt_history(self, data: dict, followup_id: str, exclude_id: Optional[str]) -> List[dict]:
        rows = []
        for receipt in self._receipts_for(data, followup_id):
            if exclude_id is not None and receipt["receipt_id"] == exclude_id:
                continue
            rows.append(
                {
                    "receipt_id": receipt["receipt_id"],
                    "brief_ref": receipt["brief_ref"],
                    "brief_version": receipt["brief_version"],
                    "issued_at": receipt["issued_at"],
                    "received_at": receipt["received_at"],
                    "status": receipt["status"],
                    "superseded_by_receipt_id": receipt["superseded_by_receipt_id"],
                }
            )
        return rows

    def _draft_history(self, data: dict, followup_id: str, exclude_id: Optional[str]) -> List[dict]:
        rows = []
        for draft in self._drafts_for(data, followup_id):
            if exclude_id is not None and draft["draft_id"] == exclude_id:
                continue
            rows.append(
                {
                    "draft_id": draft["draft_id"],
                    "version": draft["version"],
                    "status": draft["status"],
                    "brief_receipt_id": draft["brief_receipt_id"],
                    "brief_version": draft["brief_version"],
                    "created_at": draft["created_at"],
                }
            )
        return rows

    def _validate_draft_payload(
        self, data: dict, case: dict, receipt: dict, subject, body, citations_raw
    ) -> List[Citation]:
        subject = _require_text(subject, "subject", 200)
        body = _require_text(body, "body", 5000)
        citations = _build_citations(citations_raw, "citations")
        for index, citation in enumerate(citations):
            if citation.client_ref != case["client_ref"]:
                raise _refuse(
                    "citation_client_mismatch",
                    "citations[{0}] asserts client {1} but this case is scoped to {2}".format(
                        index, citation.client_ref, case["client_ref"]
                    ),
                    "citations",
                )
        sources = [c.source_system for c in citations]
        if "profile_store" not in sources or "contact_graph" not in sources:
            raise _refuse(
                "invalid_request",
                "citations must include at least one profile_store and one contact_graph citation",
                "citations",
            )
        allowed = set()
        for citation in receipt["citations"]:
            allowed.add(citation["ref"])
        for ref in receipt["erasure_refs"]:
            allowed.add(ref)
        for ref in case["opening_evidence_refs"]:
            allowed.add(ref)
        for index, citation in enumerate(citations):
            if citation.ref not in allowed:
                raise _refuse(
                    "unknown_citation",
                    "citations[{0}].ref is not present in the controlling brief receipt or the case opening "
                    "evidence refs".format(index),
                    "citations",
                )
        return citations

    # -- tools -------------------------------------------------------------

    @tool
    def followup_list(
        self,
        client_ref: Optional[str] = None,
        status: Optional[Literal["open", "brief_received", "drafted"]] = None,
        due_before: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
    ) -> dict:
        """List the follow-up cases visible to the desk, including same-name clients on different scopes.

        Args:
            client_ref: Optional exact CL-### client scope filter.
            status: Optional derived case status filter: open, brief_received, or drafted.
            due_before: Optional Europe/London calendar date (YYYY-MM-DD); keeps cases due on or before it.

        Returns:
            {"success": true, "cases": [...], "total": n}. Each row carries followup_id, client_ref,
            contact_display_name, project_ref, review window, due_date, status, assigned_lead, writable and
            updated_at; no brief text, citations or draft bodies are returned. Rows are sorted by case number.
        """
        try:
            if client_ref is not None and not isinstance(client_ref, str):
                raise _refuse(
                    "invalid_request", "client_ref must be a client reference string such as CL-104", "client_ref"
                )
            if status is not None and status not in CASE_STATUSES:
                raise _refuse("invalid_request", "status must be open, brief_received, or drafted", "status")
            cutoff = None
            if due_before is not None:
                cutoff = _parse_calendar_date(due_before, "due_before")
            data = self._begin()
            rows = []
            for case in data["cases"].values():
                if client_ref is not None and case["client_ref"] != client_ref:
                    continue
                if status is not None and _derive_status(data, case["followup_id"]) != status:
                    continue
                if cutoff is not None and _parse_calendar_date(case["due_date"], "due_date") > cutoff:
                    continue
                rows.append(self._case_view(data, case))
            rows.sort(key=lambda row: (_id_seq("FOLLOW-", row["followup_id"]), row["followup_id"]))
            return {"success": True, "cases": rows, "total": len(rows)}
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}

    @tool
    def followup_read(self, followup_id: str) -> dict:
        """Open one case and read its scope, dates, opening evidence refs, current brief and draft index.

        Cases assigned to another lead stay visible for discovery only: their current_brief is null and
        brief_history and drafts are empty, so no other client's private material is exposed.

        Args:
            followup_id: Case id in FOLLOW-### form, from followup_list or the seeded FOLLOW-104.

        Returns:
            {"success": true, "case": {...metadata with writable...}, "current_brief": full receipt or null,
            "brief_history": receipt index rows newest first, "drafts": draft index rows newest version first}.
        """
        try:
            if not isinstance(followup_id, str) or not followup_id:
                raise _refuse(
                    "invalid_request", "followup_id must be a non-empty case id such as FOLLOW-104", "followup_id"
                )
            data = self._begin()
            case = data["cases"].get(followup_id)
            if case is None:
                raise _refuse("case_not_found", "case not found", "followup_id")
            view = self._case_view(data, case)
            current_brief = None
            history: List[dict] = []
            drafts: List[dict] = []
            if view["writable"]:
                current = self._current_receipt(data, followup_id)
                current_brief = current
                history = self._receipt_history(data, followup_id, current["receipt_id"] if current else None)
                drafts = self._draft_history(data, followup_id, None)
            return {
                "success": True,
                "case": view,
                "current_brief": current_brief,
                "brief_history": history,
                "drafts": drafts,
            }
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}

    @tool
    def followup_create(
        self,
        client_ref: str,
        contact_display_name: str,
        review_window_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        review_window_end: Annotated[str, Field(json_schema_extra={"format": "date"})],
        due_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        opening_evidence_refs: List[str],
        project_ref: Optional[str] = None,
    ) -> dict:
        """Author a fresh follow-up case beyond the seeds, scoped immutably to one client.

        The new case is assigned to the signed-in lead, opens in status open, and allocates the next
        FOLLOW-### id. A second active case for the same client and exact review window is refused.

        Args:
            client_ref: Client scope in CL-### form; becomes the immutable case scope.
            contact_display_name: Display-name hint only; never used as an identity key.
            review_window_start: Europe/London review window start date, YYYY-MM-DD.
            review_window_end: Europe/London review window end date, YYYY-MM-DD; not before the start.
            due_date: Europe/London due date, YYYY-MM-DD; not before the window end.
            opening_evidence_refs: Evidence reference ids such as VIS-###-##; ids only, may be empty.
            project_ref: Optional PR-### project reference from the case, stored as metadata only.

        Returns:
            The created case object: followup_id, client_ref, contact_display_name, project_ref, review window,
            due_date, status, assigned_lead, writable, opening_evidence_refs, opened_at and updated_at.
        """
        try:
            if not isinstance(client_ref, str) or not re.match(r"^CL-\d{3}$", client_ref):
                raise _refuse(
                    "invalid_request", "client_ref must be a CL-### client reference such as CL-300", "client_ref"
                )
            if not isinstance(contact_display_name, str) or not contact_display_name.strip():
                raise _refuse(
                    "invalid_request", "contact_display_name must be a non-blank display name", "contact_display_name"
                )
            if project_ref is not None:
                if not isinstance(project_ref, str) or not re.match(r"^PR-\d{3}$", project_ref):
                    raise _refuse(
                        "invalid_request",
                        "project_ref must be a PR-### project reference such as PR-300",
                        "project_ref",
                    )
            start = _parse_calendar_date(review_window_start, "review_window_start")
            end = _parse_calendar_date(review_window_end, "review_window_end")
            due = _parse_calendar_date(due_date, "due_date")
            if end < start:
                raise _refuse(
                    "invalid_request",
                    "review_window_end must not precede review_window_start",
                    "review_window_end",
                )
            if due < end:
                raise _refuse("invalid_request", "due_date must not precede review_window_end", "due_date")
            refs = _clean_ref_list(opening_evidence_refs, "opening_evidence_refs")

            data = self._begin()
            for existing in data["cases"].values():
                if (
                    existing["client_ref"] == client_ref
                    and existing["review_window_start"] == start.isoformat()
                    and existing["review_window_end"] == end.isoformat()
                ):
                    raise _refuse(
                        "duplicate_case",
                        "an active case already exists for this client and review window",
                        "review_window_start",
                    )
            followup_id = _alloc_id(data, "followup_seq", "FOLLOW-", 3, data["cases"], floor=300)
            case = {
                "followup_id": followup_id,
                "client_ref": client_ref,
                "contact_display_name": contact_display_name,
                "project_ref": project_ref,
                "review_window_start": start.isoformat(),
                "review_window_end": end.isoformat(),
                "due_date": due.isoformat(),
                "status": "open",
                "assigned_lead": data["operator"],
                "opening_evidence_refs": refs,
                "opened_at": data["current_time"],
                "updated_at": data["current_time"],
            }
            data["cases"][followup_id] = case
            self._append_activity(data, followup_id, "case_opened", [followup_id])
            self._commit(data)
            return self._case_view(data, data["cases"][followup_id])
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}

    @tool
    def brief_receive(
        self,
        followup_id: str,
        client_ref: str,
        brief_ref: str,
        brief_version: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        summary_text: str,
        citations: List[Dict[str, Optional[str]]],
        erasure_refs: List[str],
        supersedes_receipt_id: Optional[str] = None,
    ) -> dict:
        """Receive a ProfileStore brief version as an immutable, client-scoped receipt for one case.

        The receipt becomes current when it is the first, when it explicitly supersedes the current receipt
        with a not-earlier issued_at, or when its issued_at is later than the current receipt's. Accepting a
        new current receipt marks the prior receipt and any current draft written against it as superseded,
        leaving draft payloads untouched. An identical re-send returns the existing receipt unchanged.

        Args:
            followup_id: Case id in FOLLOW-### form.
            client_ref: Client scope asserted by ProfileStore; must equal the case scope.
            brief_ref: ProfileStore's opaque brief identity, preserved verbatim.
            brief_version: ProfileStore's opaque version token, preserved verbatim.
            issued_at: ISO-8601 instant when ProfileStore issued this brief version.
            summary_text: ProfileStore-authored bounded summary, 1-2000 characters, stored verbatim.
            citations: Objects {source_system: profile_store|contact_graph, ref, client_ref, label?, as_of?}
                recorded as provenance only; every client_ref must equal the case scope.
            erasure_refs: Content-free tombstone or receipt id strings from the upstream members.
            supersedes_receipt_id: Optional current receipt id that this version explicitly supersedes.

        Returns:
            {"success": true, "created": bool, "receipt": full receipt, "current_receipt_id",
            "superseded_receipt_id", "superseded_draft_ids"} so the operator can map the cited version onward.
        """
        try:
            data = self._begin()
            case = self._writable_case(data, followup_id, client_ref)
            if not isinstance(brief_ref, str) or not brief_ref:
                raise _refuse(
                    "invalid_request", "brief_ref must be a non-empty upstream brief identity", "brief_ref"
                )
            if not isinstance(brief_version, str) or not brief_version:
                raise _refuse(
                    "invalid_request", "brief_version must be a non-empty upstream version token", "brief_version"
                )
            issued_dt = _parse_instant(issued_at, "issued_at")
            summary_text = _require_text(summary_text, "summary_text", 2000)
            citation_models = _build_citations(citations, "citations")
            for index, citation in enumerate(citation_models):
                if citation.client_ref != case["client_ref"]:
                    raise _refuse(
                        "client_scope_mismatch",
                        "citations[{0}] asserts client {1} but this case is scoped to {2}".format(
                            index, citation.client_ref, case["client_ref"]
                        ),
                        "client_ref",
                    )
            citation_dicts = [citation.model_dump() for citation in citation_models]
            erasure_list = _clean_ref_list(erasure_refs, "erasure_refs")
            if supersedes_receipt_id is not None and (
                not isinstance(supersedes_receipt_id, str) or not supersedes_receipt_id
            ):
                raise _refuse(
                    "invalid_request",
                    "supersedes_receipt_id must be a receipt id such as BR-0001",
                    "supersedes_receipt_id",
                )

            current = self._current_receipt(data, followup_id)
            existing = [
                receipt
                for receipt in data["receipts"].values()
                if receipt["followup_id"] == followup_id
                and receipt["brief_ref"] == brief_ref
                and receipt["brief_version"] == brief_version
            ]
            if existing:
                existing.sort(key=lambda receipt: _id_seq("BR-", receipt["receipt_id"]))
                prior = existing[-1]
                unchanged = (
                    prior["summary_text"] == summary_text
                    and prior["citations"] == citation_dicts
                    and prior["erasure_refs"] == erasure_list
                    and prior["issued_at"] == issued_at
                    and prior["client_ref"] == client_ref
                )
                if unchanged:
                    return {
                        "success": True,
                        "created": False,
                        "receipt": prior,
                        "current_receipt_id": current["receipt_id"] if current else None,
                        "superseded_receipt_id": None,
                        "superseded_draft_ids": [],
                    }
                raise _refuse(
                    "version_conflict",
                    "brief_ref and brief_version were already received with a different payload; receipts are "
                    "immutable",
                    "brief_version",
                )

            becomes_current = True
            if current is None:
                becomes_current = True
            elif supersedes_receipt_id is not None:
                if supersedes_receipt_id != current["receipt_id"]:
                    raise _refuse(
                        "invalid_request",
                        "supersedes_receipt_id must be the case's current receipt id",
                        "supersedes_receipt_id",
                    )
                if issued_dt < _instant(current["issued_at"]):
                    raise _refuse(
                        "invalid_request",
                        "issued_at must not be earlier than the current receipt's issued_at",
                        "issued_at",
                    )
                becomes_current = True
            else:
                current_dt = _instant(current["issued_at"])
                if issued_dt > current_dt:
                    becomes_current = True
                elif issued_dt == current_dt and _version_key(brief_version) > _version_key(current["brief_version"]):
                    becomes_current = True
                else:
                    becomes_current = False

            receipt_id = _alloc_id(data, "receipt_seq", "BR-", 4, data["receipts"])
            receipt = {
                "receipt_id": receipt_id,
                "followup_id": followup_id,
                "client_ref": client_ref,
                "source_system": "profile_store",
                "brief_ref": brief_ref,
                "brief_version": brief_version,
                "issued_at": issued_at,
                "received_at": data["current_time"],
                "summary_text": summary_text,
                "citations": citation_dicts,
                "erasure_refs": erasure_list,
                "status": "current" if becomes_current else "superseded",
                "superseded_by_receipt_id": None if becomes_current else current["receipt_id"],
            }
            data["receipts"][receipt_id] = receipt

            superseded_receipt_id = None
            superseded_draft_ids: List[str] = []
            refs: List[str] = [receipt_id, brief_ref, brief_version]
            if becomes_current and current is not None:
                superseded_receipt_id = current["receipt_id"]
                data["receipts"][current["receipt_id"]]["status"] = "superseded"
                data["receipts"][current["receipt_id"]]["superseded_by_receipt_id"] = receipt_id
                refs.append(superseded_receipt_id)
                for draft in data["drafts"].values():
                    if (
                        draft["followup_id"] == followup_id
                        and draft["status"] == "current"
                        and draft["brief_receipt_id"] == superseded_receipt_id
                    ):
                        draft["status"] = "superseded"
                        draft["superseded_by_brief_receipt_id"] = receipt_id
                        superseded_draft_ids.append(draft["draft_id"])
                        refs.append(draft["draft_id"])
            refs.extend(erasure_list)
            refs.extend(citation.ref for citation in citation_models)

            case["status"] = _derive_status(data, followup_id)
            case["updated_at"] = data["current_time"]
            self._append_activity(data, followup_id, "brief_received", refs)
            self._commit(data)
            return {
                "success": True,
                "created": True,
                "receipt": data["receipts"][receipt_id],
                "current_receipt_id": receipt_id if becomes_current else self._current_receipt_id(data, followup_id),
                "superseded_receipt_id": superseded_receipt_id,
                "superseded_draft_ids": superseded_draft_ids,
            }
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}

    def _current_receipt_id(self, data: dict, followup_id: str) -> Optional[str]:
        current = self._current_receipt(data, followup_id)
        return current["receipt_id"] if current else None

    @tool
    def brief_read(
        self,
        followup_id: str,
        receipt_id: Optional[str] = None,
        brief_version: Optional[str] = None,
    ) -> dict:
        """Read a specific or current brief receipt plus the receipt history index for a writable case.

        Args:
            followup_id: Case id in FOLLOW-### form.
            receipt_id: Optional local receipt id from brief_receive or a previous brief_read; takes precedence.
            brief_version: Optional ProfileStore version token; the most recently received match is returned.

        Returns:
            {"success": true, "followup_id", "client_ref", "current_receipt_id", "receipt": full receipt or null,
            "history": index rows (receipt_id, brief_ref, brief_version, issued_at, received_at, status) newest
            first} so the operator can confirm which version is current.
        """
        try:
            data = self._begin()
            case = self._writable_case(data, followup_id)
            current = self._current_receipt(data, followup_id)
            selected = None
            if isinstance(receipt_id, str) and receipt_id:
                receipt = data["receipts"].get(receipt_id)
                if receipt is None or receipt["followup_id"] != followup_id:
                    raise _refuse("not_found", "no receipt with this receipt_id exists for the case", "receipt_id")
                selected = receipt
            elif isinstance(brief_version, str) and brief_version:
                matches = [r for r in self._receipts_for(data, followup_id) if r["brief_version"] == brief_version]
                if not matches:
                    raise _refuse(
                        "not_found", "no receipt with this brief_version exists for the case", "brief_version"
                    )
                selected = matches[0]
            elif receipt_id is not None:
                raise _refuse("invalid_request", "receipt_id must be a receipt id such as BR-0001", "receipt_id")
            elif brief_version is not None:
                raise _refuse(
                    "invalid_request", "brief_version must be a version token string", "brief_version"
                )
            if selected is None:
                selected = current
            return {
                "success": True,
                "followup_id": followup_id,
                "client_ref": case["client_ref"],
                "current_receipt_id": current["receipt_id"] if current else None,
                "receipt": selected,
                "history": self._receipt_history(
                    data, followup_id, selected["receipt_id"] if selected else None
                ),
            }
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}

    @tool
    def draft_create(
        self,
        followup_id: str,
        client_ref: str,
        brief_receipt_id: str,
        subject: str,
        body: str,
        citations: List[Dict[str, Optional[str]]],
        supersedes_draft_id: Optional[str] = None,
    ) -> dict:
        """Create an unsent draft version for a case, citing the current brief receipt and its evidence refs.

        The draft is written against the case's current receipt; a superseded receipt is refused as stale.
        Citations are recorded provenance, not verification, and must include at least one profile_store and
        one contact_graph reference already present in the receipt or the case opening evidence refs. When a
        prior draft exists but none is current, supersedes_draft_id must name the highest-version prior draft.

        Args:
            followup_id: Case id in FOLLOW-### form.
            client_ref: Client scope for the draft; must equal the case scope.
            brief_receipt_id: Current receipt id from brief_receive or brief_read.
            subject: Draft subject, 1-200 characters.
            body: Operator-authored plain-text body, 1-5000 characters; no recipient or channel is stored.
            citations: Objects {source_system, ref, client_ref, label?, as_of?} for the brief and graph evidence.
            supersedes_draft_id: Optional highest-version prior draft (superseded or withdrawn) this replaces.

        Returns:
            The created draft object with draft_id, version, status current, citations, brief_receipt_id,
            brief_version, supersession fields and sent false. Nothing is sent.
        """
        try:
            data = self._begin()
            case = self._writable_case(data, followup_id, client_ref)
            current_receipt = self._current_receipt(data, followup_id)
            if not isinstance(brief_receipt_id, str) or not brief_receipt_id:
                raise _refuse(
                    "invalid_request", "brief_receipt_id must be a receipt id such as BR-0001", "brief_receipt_id"
                )
            if current_receipt is None:
                raise _refuse(
                    "missing_current_brief",
                    "the case has no current brief receipt; receive a brief before drafting",
                    "brief_receipt_id",
                )
            if brief_receipt_id != current_receipt["receipt_id"]:
                raise _refuse(
                    "stale_brief_version", "brief_receipt_id is not the current receipt", "brief_receipt_id"
                )
            if self._current_draft(data, followup_id) is not None:
                raise _refuse(
                    "invalid_request",
                    "a current draft already exists; replace it with draft_revise",
                    "followup_id",
                )
            prior_drafts = self._drafts_for(data, followup_id)
            target = None
            if prior_drafts:
                highest = prior_drafts[0]
                if supersedes_draft_id is None:
                    raise _refuse(
                        "draft_not_current",
                        "supersedes_draft_id is required to replace the previous draft",
                        "supersedes_draft_id",
                    )
                if not isinstance(supersedes_draft_id, str) or not supersedes_draft_id:
                    raise _refuse(
                        "invalid_request",
                        "supersedes_draft_id must be a draft id such as DR-0001",
                        "supersedes_draft_id",
                    )
                candidate = data["drafts"].get(supersedes_draft_id)
                if (
                    candidate is None
                    or candidate["followup_id"] != followup_id
                    or supersedes_draft_id != highest["draft_id"]
                    or candidate["status"] not in ("superseded", "withdrawn")
                ):
                    raise _refuse(
                        "draft_not_current",
                        "supersedes_draft_id must identify the highest-version prior draft, which must be "
                        "superseded or withdrawn",
                        "supersedes_draft_id",
                    )
                target = candidate
            elif supersedes_draft_id is not None:
                raise _refuse(
                    "draft_not_current",
                    "supersedes_draft_id does not identify a prior draft of this case",
                    "supersedes_draft_id",
                )

            citation_models = self._validate_draft_payload(
                data, case, current_receipt, subject, body, citations
            )

            version = (target["version"] + 1) if target is not None else 1
            draft_id = _alloc_id(data, "draft_seq", "DR-", 4, data["drafts"])
            draft = {
                "draft_id": draft_id,
                "followup_id": followup_id,
                "client_ref": case["client_ref"],
                "version": version,
                "status": "current",
                "subject": subject,
                "body": body,
                "citations": [citation.model_dump() for citation in citation_models],
                "brief_receipt_id": current_receipt["receipt_id"],
                "brief_version": current_receipt["brief_version"],
                "supersedes_draft_id": target["draft_id"] if target is not None else None,
                "superseded_by_draft_id": None,
                "superseded_by_brief_receipt_id": None,
                "withdrawn_reason": None,
                "change_reason": None,
                "created_at": data["current_time"],
                "created_by": data["operator"],
                "sent": False,
            }
            data["drafts"][draft_id] = draft
            if target is not None:
                data["drafts"][target["draft_id"]]["superseded_by_draft_id"] = draft_id
            case["status"] = _derive_status(data, followup_id)
            case["updated_at"] = data["current_time"]
            refs: List[str] = [draft_id, current_receipt["receipt_id"], current_receipt["brief_version"]]
            if target is not None:
                refs.append(target["draft_id"])
            refs.extend(citation.ref for citation in citation_models)
            self._append_activity(data, followup_id, "draft_created", refs)
            self._commit(data)
            return data["drafts"][draft_id]
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}

    @tool
    def draft_revise(
        self,
        followup_id: str,
        supersedes_draft_id: str,
        client_ref: str,
        brief_receipt_id: str,
        subject: str,
        body: str,
        citations: List[Dict[str, Optional[str]]],
        change_reason: str,
    ) -> dict:
        """Create a new draft version that explicitly supersedes the current draft, never editing it in place.

        The prior version is marked superseded with superseded_by_draft_id and keeps its payload; the new
        version becomes current. The receipt must still be the case's current brief.

        Args:
            followup_id: Case id in FOLLOW-### form.
            supersedes_draft_id: Current draft id from draft_read or followup_read; becomes superseded.
            client_ref: Client scope for the replacement; must equal the case scope.
            brief_receipt_id: Current receipt id from brief_receive or brief_read.
            subject: Replacement subject, 1-200 characters.
            body: Replacement plain-text body, 1-5000 characters; no recipient or channel is stored.
            citations: Objects {source_system, ref, client_ref, label?, as_of?}; same rules as draft_create.
            change_reason: Operator reason for the replacement, 1-500 characters, stored on the new version.

        Returns:
            The new draft object with incremented version, status current, supersedes_draft_id set,
            change_reason readable and sent false. The previous version stays readable as superseded.
        """
        try:
            data = self._begin()
            case = self._writable_case(data, followup_id, client_ref)
            if not isinstance(supersedes_draft_id, str) or not supersedes_draft_id:
                raise _refuse(
                    "invalid_request",
                    "supersedes_draft_id must be a draft id such as DR-0001",
                    "supersedes_draft_id",
                )
            target = data["drafts"].get(supersedes_draft_id)
            if target is None or target["followup_id"] != followup_id:
                raise _refuse(
                    "draft_not_current", "supersedes_draft_id is not the current draft", "supersedes_draft_id"
                )
            current_draft = self._current_draft(data, followup_id)
            if current_draft is None or current_draft["draft_id"] != supersedes_draft_id:
                raise _refuse(
                    "draft_not_current", "supersedes_draft_id is not the current draft", "supersedes_draft_id"
                )
            current_receipt = self._current_receipt(data, followup_id)
            if not isinstance(brief_receipt_id, str) or not brief_receipt_id:
                raise _refuse(
                    "invalid_request", "brief_receipt_id must be a receipt id such as BR-0001", "brief_receipt_id"
                )
            if current_receipt is None:
                raise _refuse(
                    "missing_current_brief",
                    "the case has no current brief receipt; receive a brief before revising",
                    "brief_receipt_id",
                )
            if brief_receipt_id != current_receipt["receipt_id"]:
                raise _refuse(
                    "stale_brief_version", "brief_receipt_id is not the current receipt", "brief_receipt_id"
                )
            change_reason = _require_text(change_reason, "change_reason", 500)
            citation_models = self._validate_draft_payload(
                data, case, current_receipt, subject, body, citations
            )

            draft_id = _alloc_id(data, "draft_seq", "DR-", 4, data["drafts"])
            draft = {
                "draft_id": draft_id,
                "followup_id": followup_id,
                "client_ref": case["client_ref"],
                "version": target["version"] + 1,
                "status": "current",
                "subject": subject,
                "body": body,
                "citations": [citation.model_dump() for citation in citation_models],
                "brief_receipt_id": current_receipt["receipt_id"],
                "brief_version": current_receipt["brief_version"],
                "supersedes_draft_id": target["draft_id"],
                "superseded_by_draft_id": None,
                "superseded_by_brief_receipt_id": None,
                "withdrawn_reason": None,
                "change_reason": change_reason,
                "created_at": data["current_time"],
                "created_by": data["operator"],
                "sent": False,
            }
            data["drafts"][draft_id] = draft
            data["drafts"][target["draft_id"]]["status"] = "superseded"
            data["drafts"][target["draft_id"]]["superseded_by_draft_id"] = draft_id
            case["status"] = _derive_status(data, followup_id)
            case["updated_at"] = data["current_time"]
            refs: List[str] = [
                draft_id,
                target["draft_id"],
                current_receipt["receipt_id"],
                current_receipt["brief_version"],
            ]
            refs.extend(citation.ref for citation in citation_models)
            self._append_activity(data, followup_id, "draft_revised", refs)
            self._commit(data)
            return data["drafts"][draft_id]
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}

    @tool
    def draft_read(
        self,
        followup_id: str,
        draft_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read a specific or current unsent draft version and its version history for a writable case.

        Args:
            followup_id: Case id in FOLLOW-### form.
            draft_id: Optional local draft id from draft_create, draft_revise or draft_withdraw; preferred.
            version: Optional 1-based draft version within the case.

        Returns:
            {"success": true, "followup_id", "client_ref", "current_draft_id", "draft": full draft or null,
            "history": index rows (draft_id, version, status, brief_receipt_id, brief_version, created_at)} so
            the operator can confirm the unsent draft and its superseded predecessors.
        """
        try:
            data = self._begin()
            case = self._writable_case(data, followup_id)
            current = self._current_draft(data, followup_id)
            selected = None
            if isinstance(draft_id, str) and draft_id:
                draft = data["drafts"].get(draft_id)
                if draft is None or draft["followup_id"] != followup_id:
                    raise _refuse("not_found", "no draft with this draft_id exists for the case", "draft_id")
                selected = draft
            elif draft_id is not None:
                raise _refuse("invalid_request", "draft_id must be a draft id such as DR-0001", "draft_id")
            if selected is None and version is not None:
                if isinstance(version, bool) or not isinstance(version, (int, float)) or int(version) != version:
                    raise _refuse("invalid_request", "version must be a 1-based integer draft version", "version")
                wanted = int(version)
                matches = [d for d in self._drafts_for(data, followup_id) if d["version"] == wanted]
                if not matches:
                    raise _refuse("not_found", "no draft with this version exists for the case", "version")
                selected = matches[0]
            if selected is None:
                selected = current
            return {
                "success": True,
                "followup_id": followup_id,
                "client_ref": case["client_ref"],
                "current_draft_id": current["draft_id"] if current else None,
                "draft": selected,
                "history": self._draft_history(data, followup_id, selected["draft_id"] if selected else None),
            }
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}

    @tool
    def draft_withdraw(self, followup_id: str, draft_id: str, reason: str) -> dict:
        """Withdraw the current unsent draft as a recovery path, keeping its history readable.

        The case returns to brief_received. Recovery then uses draft_create with supersedes_draft_id naming
        this withdrawn version and the current receipt. Nothing is sent or deleted.

        Args:
            followup_id: Case id in FOLLOW-### form.
            draft_id: Current draft id from draft_read or followup_read.
            reason: Operator reason for withdrawal, 1-500 characters, stored on the draft and readable.

        Returns:
            The withdrawn draft object with status withdrawn, withdrawn_reason set and sent false.
        """
        try:
            data = self._begin()
            case = self._writable_case(data, followup_id)
            if not isinstance(draft_id, str) or not draft_id:
                raise _refuse("invalid_request", "draft_id must be a draft id such as DR-0001", "draft_id")
            draft = data["drafts"].get(draft_id)
            if draft is None or draft["followup_id"] != followup_id:
                raise _refuse("not_found", "no draft with this draft_id exists for the case", "draft_id")
            if draft["status"] != "current":
                raise _refuse("draft_not_current", "draft_id is not the current draft", "draft_id")
            reason = _require_text(reason, "reason", 500)
            draft["status"] = "withdrawn"
            draft["withdrawn_reason"] = reason
            case["status"] = _derive_status(data, followup_id)
            case["updated_at"] = data["current_time"]
            self._append_activity(data, followup_id, "draft_withdrawn", [draft_id])
            self._commit(data)
            return data["drafts"][draft_id]
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}

    @tool
    def followup_activity(
        self,
        followup_id: str,
        since: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        event_type: Optional[
            Literal[
                "case_opened",
                "brief_received",
                "brief_superseded",
                "draft_created",
                "draft_superseded",
                "draft_revised",
                "draft_withdrawn",
            ]
        ] = None,
    ) -> dict:
        """Read the content-free event trail for a case: ids and statuses only, never payload text.

        Args:
            followup_id: Case id in FOLLOW-### form.
            since: Optional ISO-8601 instant; keeps events at or after it.
            event_type: Optional exact event type such as draft_created or draft_revised.

        Returns:
            {"success": true, "followup_id", "events": [...], "total": n} where each event carries event_id,
            at, event_type, refs (ids only) and actor, sorted by time ascending.
        """
        try:
            if event_type is not None and event_type not in EVENT_TYPES:
                raise _refuse("invalid_request", "event_type is not in the supported set", "event_type")
            since_dt = None
            if since is not None:
                since_dt = _parse_instant(since, "since")
            data = self._begin()
            self._writable_case(data, followup_id)
            rows = []
            for event in data["activity"].values():
                if event["followup_id"] != followup_id:
                    continue
                if event_type is not None and event["event_type"] != event_type:
                    continue
                if since_dt is not None and _instant(event["at"]) < since_dt:
                    continue
                rows.append(event)
            rows.sort(key=lambda event: (_instant(event["at"]), _id_seq("EV-", event["event_id"])))
            return {"success": True, "followup_id": followup_id, "events": rows, "total": len(rows)}
        except _Refusal as exc:
            return {"error": exc.payload, "success": False}


DATABASE_SCHEMA = [Citation, FollowupCase, BriefReceipt, DraftVersion, CaseActivity, MainModel]

TOOL_CLASS = FollowupDesk
