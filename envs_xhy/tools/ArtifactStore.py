"""ArtifactStore: Ridgeway Model Lab run-output artifact registry."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


INSPECTION_LIMIT_BYTES = 65536

CONTENT_TYPES: List[str] = [
    "application/json",
    "application/x-ndjson",
    "text/csv",
    "text/plain",
    "application/gzip",
    "application/zip",
    "image/png",
    "application/octet-stream",
]

TEXT_CONTENT_TYPES: List[str] = [
    "application/json",
    "application/x-ndjson",
    "text/csv",
    "text/plain",
]

CONTENT_ENCODING_BY_TYPE: Dict[str, str] = {
    item: ("utf-8" if item in TEXT_CONTENT_TYPES else "base64") for item in CONTENT_TYPES
}

EXTENSION_CONTENT_TYPE: Dict[str, str] = {
    "json": "application/json",
    "ndjson": "application/x-ndjson",
    "jsonl": "application/x-ndjson",
    "csv": "text/csv",
    "txt": "text/plain",
    "log": "text/plain",
    "md": "text/plain",
    "gz": "application/gzip",
    "zip": "application/zip",
    "png": "image/png",
    "parquet": "application/octet-stream",
    "bin": "application/octet-stream",
    "pt": "application/octet-stream",
}

OBJECT_STATES: List[str] = ["committed", "replaced", "voided"]

VOID_REASON_CODES: List[str] = [
    "WRONG_RUN_REFERENCE",
    "WRONG_OBJECT_NAME",
    "CORRUPT_CONTENT",
    "WRONG_CONTENT_TYPE",
    "DUPLICATE_REGISTRATION",
    "EVIDENCE_RETRACTED",
]

REFUSAL_CODES: List[str] = [
    "RUN_NOT_FOUND",
    "RUN_NOT_TERMINAL",
    "RUN_NOT_SUCCEEDED",
    "OBJECT_NOT_DECLARED",
    "NAME_INVALID",
    "NAME_EXISTS_USE_REPLACE",
    "DUPLICATE_CONTENT",
    "CHECKSUM_FORMAT_INVALID",
    "CHECKSUM_MISMATCH",
    "SIZE_MISMATCH",
    "CONTENT_TYPE_UNSUPPORTED",
    "REGISTERED_BEFORE_RUN_END",
    "TIMESTAMP_INVALID",
    "INVALID_VOID_REASON",
    "INVALID_CORRECTION",
    "INVALID_FILTER",
    "OBJECT_NOT_FOUND",
    "OBJECT_ALREADY_VOIDED",
    "OBJECT_REPLACED",
    "CONTENT_TOO_LARGE_FOR_INSPECTION",
    "IMMUTABLE_FIELD",
]

EVENT_TYPES: List[str] = [
    "handoff_recorded",
    "handoff_refreshed",
    "object_registered",
    "object_replaced",
    "object_voided",
    "metadata_corrected",
]

TERMINAL_STATUSES: List[str] = ["succeeded", "failed", "cancelled"]

CHECKSUM_PATTERN = re.compile(r"^[0-9a-f]{64}$")
NAME_PATTERN = re.compile(r"^[A-Za-z0-9._\-/]+$")

ContentType = Literal[
    "application/json",
    "application/x-ndjson",
    "text/csv",
    "text/plain",
    "application/gzip",
    "application/zip",
    "image/png",
    "application/octet-stream",
]
ObjectState = Literal["committed", "replaced", "voided"]
VoidReasonCode = Literal[
    "WRONG_RUN_REFERENCE",
    "WRONG_OBJECT_NAME",
    "CORRUPT_CONTENT",
    "WRONG_CONTENT_TYPE",
    "DUPLICATE_REGISTRATION",
    "EVIDENCE_RETRACTED",
]
EventType = Literal[
    "handoff_recorded",
    "handoff_refreshed",
    "object_registered",
    "object_replaced",
    "object_voided",
    "metadata_corrected",
]
TerminalStatus = Literal["succeeded", "failed", "cancelled"]


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant with an offset into an aware UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


class FrozenLineage(BaseModel):
    """Provenance copied verbatim from the run handoff at registration."""

    configuration_hash: str = Field(description="RunDesk frozen configuration hash.")
    dataset_revision_reference: str = Field(description="DataVault dataset revision cited by the run configuration.")
    dataset_checksum: str = Field(description="SHA-256 of the cited dataset revision.")
    model_revision_reference: str = Field(description="ModelShelf model revision cited by the run configuration.")
    campaign: str = Field(description="Research campaign label.")


class MetadataCorrection(BaseModel):
    """One append-only before/after entry for correctable local metadata."""

    field: Literal["object_name", "content_type"] = Field(description="Corrected metadata field.")
    before: str = Field(description="Value before the correction.")
    after: str = Field(description="Value after the correction.")
    note: str = Field(description="Why the metadata was corrected.")
    corrected_at: str = Field(description="UTC instant of the correction.")


class ChangedField(BaseModel):
    """One field changed by a recorded event."""

    field: str = Field(description="Name of the changed field.")
    before: Optional[Union[str, int, List[str]]] = Field(default=None, description="Value before the change.")
    after: Optional[Union[str, int, List[str]]] = Field(default=None, description="Value after the change.")


class RunOutputHandoff(BaseModel):
    """The custodian's read-only mirror of one terminal run."""

    run_request_reference: str = Field(description="Shared run request reference issued by RunDesk.")
    configuration_hash: str = Field(description="RunDesk frozen configuration hash, 64 lowercase hex characters.")
    config_hash_algorithm: str = Field(default="sha256", description="Algorithm of configuration_hash.")
    dataset_revision_reference: str = Field(description="DataVault dataset revision cited by the configuration.")
    dataset_checksum: str = Field(description="SHA-256 of the cited dataset revision.")
    model_revision_reference: str = Field(description="ModelShelf model revision cited by the configuration.")
    campaign: str = Field(description="Research campaign label.")
    declared_artifact_names: List[str] = Field(default_factory=list, description="Output names declared in the frozen configuration.")
    terminal_status: TerminalStatus = Field(description="Mirrored JobFloor terminal status.")
    exit_code: int = Field(description="Process exit code recorded by JobFloor.")
    log_reference: str = Field(description="Locator of the job log held by JobFloor.")
    failure_reason: Optional[str] = Field(default=None, description="Why the run failed or was cancelled.")
    started_at: str = Field(description="UTC instant the job started.")
    ended_at: str = Field(description="UTC instant the job reached its terminal status.")
    recorded_at: str = Field(description="UTC instant the run was first mirrored.")
    refreshed_at: Optional[str] = Field(default=None, description="UTC instant of the most recent refresh.")


class ArtifactObject(BaseModel):
    """One registered named output object version for one run."""

    artifact_reference: str = Field(description="Custodian-issued stable identifier, art_ plus 24 lowercase hex characters.")
    run_request_reference: str = Field(description="Run handoff this object belongs to.")
    object_name: str = Field(description="Relative path of the object within the run output.")
    version_number: int = Field(ge=1, description="Version of this name within this run.")
    content_type: ContentType = Field(description="MIME content type from the closed catalogue.")
    content_type_extension_mismatch: bool = Field(default=False, description="Advisory: extension does not match the declared content type.")
    size_bytes: int = Field(ge=0, description="Exact byte length of the object.")
    checksum_algorithm: str = Field(default="sha256", description="Checksum algorithm, always sha256.")
    checksum_value: str = Field(description="SHA-256 of the object, 64 lowercase hex characters.")
    state: ObjectState = Field(default="committed", description="committed, replaced or voided.")
    content_served: bool = Field(default=False, description="True only when the custodian holds the object's bytes.")
    frozen_lineage: FrozenLineage = Field(description="Lineage copied verbatim from the run handoff.")
    registered_at: str = Field(description="UTC instant of registration.")
    registered_by: str = Field(default="artifact_custodian", description="Operator that registered the object.")
    replaced_by_artifact_reference: Optional[str] = Field(default=None, description="Reference of the successor version.")
    replaced_at: Optional[str] = Field(default=None, description="UTC instant the successor was registered.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant the object was voided.")
    void_reason_code: Optional[VoidReasonCode] = Field(default=None, description="Closed void reason code.")
    void_note: Optional[str] = Field(default=None, description="Optional custodian explanation for the void.")
    metadata_corrections: List[MetadataCorrection] = Field(default_factory=list, description="Append-only metadata correction trail.")


class ObjectContent(BaseModel):
    """Held bytes of one small object version."""

    artifact_reference: str = Field(description="The object version these bytes belong to.")
    content_encoding: Literal["utf-8", "base64"] = Field(description="Encoding of body.")
    body: str = Field(description="The object's bytes as utf-8 text or base64.")
    byte_length: int = Field(ge=0, description="Decoded byte length of body.")


class ArtifactObjectEvent(BaseModel):
    """One append-only entry of the registry trail."""

    event_id: str = Field(description="Stable identifier, evt_ plus 16 lowercase hex characters.")
    event_type: EventType = Field(description="Kind of accepted change.")
    artifact_reference: Optional[str] = Field(default=None, description="Affected object version, null for handoff events.")
    run_request_reference: Optional[str] = Field(default=None, description="Run the event belongs to.")
    at: str = Field(description="UTC instant of the change.")
    reason_code: Optional[VoidReasonCode] = Field(default=None, description="Void reason code for object_voided.")
    note: Optional[str] = Field(default=None, description="Custodian note carried from the void or correction.")
    changed_fields: List[ChangedField] = Field(default_factory=list, description="Fields the event changed.")


class ArtifactStoreState(BaseModel):
    """Complete ArtifactStore state; an empty dict yields the opening world."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Custodian clock as a UTC ISO-8601 instant.")
    run_handoffs: Dict[str, RunOutputHandoff] = Field(default_factory=dict, description="Mirrored terminal runs keyed by run_request_reference.")
    artifact_objects: Dict[str, ArtifactObject] = Field(default_factory=dict, description="Registered object versions keyed by artifact_reference.")
    object_contents: Dict[str, ObjectContent] = Field(default_factory=dict, description="Held bytes keyed by artifact_reference.")
    events: Dict[str, ArtifactObjectEvent] = Field(default_factory=dict, description="Append-only trail keyed by event_id.")
    artifact_seq: int = Field(default=0, description="Last issued artifact reference sequence number.")
    event_seq: int = Field(default=0, description="Last issued event sequence number.")


AUTHORING_POLICY = {
    "seed": ["/run_handoffs", "/artifact_objects", "/object_contents"],
    "advance": [],
    "protected": [
        "/events",
        "/run_handoffs/*/run_request_reference",
        "/run_handoffs/*/configuration_hash",
        "/run_handoffs/*/dataset_revision_reference",
        "/run_handoffs/*/dataset_checksum",
        "/run_handoffs/*/model_revision_reference",
        "/run_handoffs/*/campaign",
        "/run_handoffs/*/recorded_at",
        "/artifact_objects/*/artifact_reference",
        "/artifact_objects/*/run_request_reference",
        "/artifact_objects/*/version_number",
        "/artifact_objects/*/size_bytes",
        "/artifact_objects/*/checksum_value",
        "/artifact_objects/*/checksum_algorithm",
        "/artifact_objects/*/frozen_lineage",
        "/artifact_objects/*/registered_at",
        "/object_contents/*/artifact_reference",
    ],
    "collections": {
        "/run_handoffs": {"key": "run_request_reference"},
        "/artifact_objects": {
            "key": "artifact_reference",
            "counter": "/artifact_seq",
            "counter_prefix": "art_",
            "counter_offset": 0,
        },
        "/object_contents": {"key": "artifact_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored Seed/Advance state."""
    before_handoffs = before.get("run_handoffs") or {}
    after_handoffs = after.get("run_handoffs") or {}
    before_objects = before.get("artifact_objects") or {}
    after_objects = after.get("artifact_objects") or {}
    before_contents = before.get("object_contents") or {}
    after_contents = after.get("object_contents") or {}
    before_events = before.get("events") or {}
    after_events = after.get("events") or {}

    if after_events != before_events:
        raise ValueError(
            "events: the append-only trail is written only by public tools; authored events are not accepted."
        )

    for ref, previous in before_handoffs.items():
        current = after_handoffs.get(ref)
        if current is None:
            raise ValueError(f"run_handoffs[{ref}]: a recorded run handoff cannot be removed.")
        for name in (
            "run_request_reference",
            "configuration_hash",
            "dataset_revision_reference",
            "dataset_checksum",
            "model_revision_reference",
            "campaign",
            "recorded_at",
        ):
            if current.get(name) != previous.get(name):
                raise ValueError(
                    f"run_handoffs[{ref}].{name}: fixed at first record; got {current.get(name)!r} "
                    f"but {previous.get(name)!r} is already recorded."
                )
        kept = current.get("declared_artifact_names") or []
        for name in previous.get("declared_artifact_names") or []:
            if name in kept:
                continue
            if any(
                obj.get("run_request_reference") == ref and obj.get("object_name") == name
                for obj in after_objects.values()
            ):
                raise ValueError(
                    f"run_handoffs[{ref}].declared_artifact_names: {name!r} already carries a registered "
                    f"object version and cannot be dropped."
                )

    for ref, handoff in after_handoffs.items():
        if handoff.get("run_request_reference") != ref:
            raise ValueError(
                f"run_handoffs[{ref}].run_request_reference: key and field must agree; got "
                f"{handoff.get('run_request_reference')!r}."
            )
        if handoff.get("terminal_status") not in TERMINAL_STATUSES:
            raise ValueError(
                f"run_handoffs[{ref}].terminal_status: must be one of succeeded, failed, cancelled; "
                f"got {handoff.get('terminal_status')!r}."
            )

    for ref, previous in before_objects.items():
        current = after_objects.get(ref)
        if current is None:
            raise ValueError(f"artifact_objects[{ref}]: a registered object version cannot be deleted.")
        for name in (
            "artifact_reference",
            "run_request_reference",
            "version_number",
            "size_bytes",
            "checksum_value",
            "checksum_algorithm",
            "frozen_lineage",
            "registered_at",
        ):
            if current.get(name) != previous.get(name):
                raise ValueError(
                    f"artifact_objects[{ref}].{name}: immutable after registration; got {current.get(name)!r} "
                    f"but {previous.get(name)!r} is recorded."
                )
        if previous.get("state") in ("replaced", "voided") and current.get("state") != previous.get("state"):
            raise ValueError(
                f"artifact_objects[{ref}].state: {previous.get('state')!r} is terminal; "
                f"got {current.get('state')!r}."
            )
        previous_trail = previous.get("metadata_corrections") or []
        current_trail = current.get("metadata_corrections") or []
        if current_trail[: len(previous_trail)] != previous_trail:
            raise ValueError(
                f"artifact_objects[{ref}].metadata_corrections: append-only; earlier entries cannot be edited "
                f"or removed."
            )

    seen_committed: Dict[tuple, str] = {}
    seen_versions: Dict[tuple, str] = {}
    for ref, obj in after_objects.items():
        if obj.get("artifact_reference") != ref:
            raise ValueError(
                f"artifact_objects[{ref}].artifact_reference: key and field must agree; got "
                f"{obj.get('artifact_reference')!r}."
            )
        run_ref = obj.get("run_request_reference")
        handoff = after_handoffs.get(run_ref)
        if handoff is None:
            raise ValueError(
                f"artifact_objects[{ref}].run_request_reference: {run_ref!r} has no run handoff; "
                f"record the handoff before registering objects."
            )
        lineage = obj.get("frozen_lineage") or {}
        for name in (
            "configuration_hash",
            "dataset_revision_reference",
            "dataset_checksum",
            "model_revision_reference",
            "campaign",
        ):
            if lineage.get(name) != handoff.get(name):
                raise ValueError(
                    f"artifact_objects[{ref}].frozen_lineage.{name}: must equal the run handoff value "
                    f"{handoff.get(name)!r}; got {lineage.get(name)!r}."
                )
        if obj.get("checksum_algorithm") != "sha256":
            raise ValueError(f"artifact_objects[{ref}].checksum_algorithm: only sha256 is accepted.")
        if not CHECKSUM_PATTERN.match(str(obj.get("checksum_value") or "")):
            raise ValueError(
                f"artifact_objects[{ref}].checksum_value: must be 64 lowercase hex characters; "
                f"got {obj.get('checksum_value')!r}."
            )
        size = obj.get("size_bytes")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise ValueError(f"artifact_objects[{ref}].size_bytes: must be a non-negative integer; got {size!r}.")
        content = after_contents.get(ref)
        if content is None:
            if obj.get("content_served"):
                raise ValueError(
                    f"artifact_objects[{ref}].content_served: true requires held bytes in object_contents."
                )
        else:
            body = content.get("body")
            if not isinstance(body, str):
                raise ValueError(f"object_contents[{ref}].body: must be a string.")
            if content.get("content_encoding") == "base64":
                try:
                    raw = base64.b64decode(body.encode("ascii"), validate=True)
                except (binascii.Error, ValueError, UnicodeEncodeError):
                    raise ValueError(f"object_contents[{ref}].body: not valid base64.")
            else:
                raw = body.encode("utf-8")
            if len(raw) != size:
                raise ValueError(
                    f"object_contents[{ref}].body: decoded length {len(raw)} does not equal "
                    f"artifact_objects[{ref}].size_bytes {size}."
                )
            if size > INSPECTION_LIMIT_BYTES:
                raise ValueError(
                    f"object_contents[{ref}]: bytes above the {INSPECTION_LIMIT_BYTES}-byte inspection limit "
                    f"are not held; size is {size}."
                )
            if hashlib.sha256(raw).hexdigest() != obj.get("checksum_value"):
                raise ValueError(
                    f"object_contents[{ref}]: SHA-256 of the held bytes does not equal "
                    f"artifact_objects[{ref}].checksum_value."
                )
            if not obj.get("content_served"):
                raise ValueError(
                    f"artifact_objects[{ref}].content_served: must be true when held bytes exist."
                )
        state = obj.get("state")
        if state == "voided":
            if obj.get("void_reason_code") not in VOID_REASON_CODES:
                raise ValueError(
                    f"artifact_objects[{ref}].void_reason_code: must be one of "
                    f"{', '.join(VOID_REASON_CODES)}; got {obj.get('void_reason_code')!r}."
                )
            if not obj.get("voided_at"):
                raise ValueError(f"artifact_objects[{ref}].voided_at: required for a voided object.")
        if state == "replaced":
            successor_ref = obj.get("replaced_by_artifact_reference")
            successor = after_objects.get(successor_ref) if successor_ref else None
            if (
                successor is None
                or successor.get("run_request_reference") != run_ref
                or successor.get("object_name") != obj.get("object_name")
                or (successor.get("version_number") or 0) <= (obj.get("version_number") or 0)
            ):
                raise ValueError(
                    f"artifact_objects[{ref}].replaced_by_artifact_reference: must name an existing later "
                    f"version of the same run and object name; got {successor_ref!r}."
                )
            if not obj.get("replaced_at"):
                raise ValueError(f"artifact_objects[{ref}].replaced_at: required for a replaced object.")
        if state == "committed":
            key = (run_ref, obj.get("object_name"))
            if key in seen_committed:
                raise ValueError(
                    f"artifact_objects[{ref}]: run {run_ref!r} already has committed object "
                    f"{seen_committed[key]} for object_name {obj.get('object_name')!r}; only one committed "
                    f"version per run and name is allowed."
                )
            seen_committed[key] = ref
        version_key = (run_ref, obj.get("object_name"), obj.get("version_number"))
        if version_key in seen_versions:
            raise ValueError(
                f"artifact_objects[{ref}].version_number: version {obj.get('version_number')} of "
                f"{obj.get('object_name')!r} in run {run_ref!r} is already used by {seen_versions[version_key]}."
            )
        seen_versions[version_key] = ref

    for ref, previous in before_contents.items():
        if after_contents.get(ref) != previous:
            raise ValueError(f"object_contents[{ref}]: held bytes are immutable once stored.")
    for ref in after_contents:
        if ref not in after_objects:
            raise ValueError(f"object_contents[{ref}]: no artifact object exists for this reference.")


class ArtifactStore:
    """Ridgeway Model Lab artifact custodian registry."""

    def __init__(self, config: dict):
        self.config = ArtifactStoreState(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _get_handoff(self, run_request_reference):
        if not isinstance(run_request_reference, str):
            return None
        return self.config.run_handoffs.get(run_request_reference)

    def _get_object(self, artifact_reference):
        if not isinstance(artifact_reference, str):
            return None
        return self.config.artifact_objects.get(artifact_reference)

    def _refuse(self, code: str, message: str, field: Optional[str] = None):
        return {"success": False, "error": {"code": code, "message": message, "field": field}}

    def _run_objects(self, run_request_reference: str) -> List[ArtifactObject]:
        return [
            obj
            for obj in self.config.artifact_objects.values()
            if obj.run_request_reference == run_request_reference
        ]

    def _allocate_artifact_reference(self):
        taken = self.config.artifact_objects
        seq = self.config.artifact_seq
        while True:
            seq += 1
            reference = "art_" + format(seq, "024d")
            if reference not in taken:
                return reference, seq

    def _normalize_name(self, raw) -> Optional[str]:
        if not isinstance(raw, str):
            return None
        name = raw[2:] if raw.startswith("./") else raw
        if not name or len(name) > 255:
            return None
        if name.startswith("/") or not NAME_PATTERN.match(name):
            return None
        if any(segment == ".." for segment in name.split("/")):
            return None
        return name

    def _extension_mismatch(self, name: str, content_type: str) -> bool:
        base = name.rsplit("/", 1)[-1]
        if "." not in base:
            return False
        expected = EXTENSION_CONTENT_TYPE.get(base.rsplit(".", 1)[-1].lower())
        if expected is None:
            return False
        return expected != content_type

    def _prepare_content(
        self,
        content_type: str,
        size_bytes: int,
        checksum_value: str,
        content_text: Optional[str],
        content_base64: Optional[str],
    ):
        """Validate inline content; returns (content_dict_or_None, refusal_or_None)."""
        if size_bytes > INSPECTION_LIMIT_BYTES:
            if content_text is not None or content_base64 is not None:
                return None, self._refuse(
                    "CONTENT_TOO_LARGE_FOR_INSPECTION",
                    f"Objects above the {INSPECTION_LIMIT_BYTES}-byte inspection limit are registered as metadata only; omit inline content.",
                    "content_text",
                )
            return None, None
        if content_text is not None and content_base64 is not None:
            return None, self._refuse(
                "INVALID_FILTER",
                "Supply exactly one of content_text or content_base64, not both.",
                "content_text",
            )
        if content_type in TEXT_CONTENT_TYPES:
            if content_text is None:
                return None, self._refuse(
                    "SIZE_MISMATCH",
                    f"Objects at or below the {INSPECTION_LIMIT_BYTES}-byte inspection limit require content_text for a text content type.",
                    "content_text",
                )
            if not isinstance(content_text, str):
                return None, self._refuse("INVALID_FILTER", "content_text must be a string.", "content_text")
            encoding, body, raw = "utf-8", content_text, content_text.encode("utf-8")
        else:
            if content_base64 is None:
                return None, self._refuse(
                    "SIZE_MISMATCH",
                    f"Objects at or below the {INSPECTION_LIMIT_BYTES}-byte inspection limit require content_base64 for a binary content type.",
                    "content_base64",
                )
            if not isinstance(content_base64, str):
                return None, self._refuse("INVALID_FILTER", "content_base64 must be a string.", "content_base64")
            try:
                raw = base64.b64decode(content_base64.encode("ascii"), validate=True)
            except (binascii.Error, ValueError, UnicodeEncodeError):
                return None, self._refuse("INVALID_FILTER", "content_base64 is not valid base64.", "content_base64")
            encoding, body = "base64", content_base64
        if len(raw) != size_bytes:
            return None, self._refuse(
                "SIZE_MISMATCH",
                f"size_bytes is {size_bytes} but the supplied content decodes to {len(raw)} bytes.",
                "size_bytes",
            )
        if hashlib.sha256(raw).hexdigest() != checksum_value:
            return None, self._refuse(
                "CHECKSUM_MISMATCH",
                "The SHA-256 of the supplied content does not equal checksum_value.",
                "checksum_value",
            )
        return {"content_encoding": encoding, "body": body, "byte_length": len(raw)}, None

    def _held_bytes(self, obj: ArtifactObject):
        content = self.config.object_contents.get(obj.artifact_reference)
        if content is None or obj.size_bytes > INSPECTION_LIMIT_BYTES:
            return None
        if content.content_encoding == "base64":
            try:
                return base64.b64decode(content.body.encode("ascii"), validate=True)
            except (binascii.Error, ValueError, UnicodeEncodeError):
                return None
        return content.body.encode("utf-8")

    def _append_event(
        self,
        event_type: str,
        run_request_reference: Optional[str],
        artifact_reference: Optional[str],
        reason_code: Optional[str],
        note: Optional[str],
        changed_fields: List[dict],
    ) -> None:
        seq = self.config.event_seq
        while True:
            seq += 1
            event_id = "evt_" + format(seq, "016x")
            if event_id not in self.config.events:
                break
        self.config.event_seq = seq
        self.config.events[event_id] = ArtifactObjectEvent(
            event_id=event_id,
            event_type=event_type,
            artifact_reference=artifact_reference,
            run_request_reference=run_request_reference,
            at=self._now(),
            reason_code=reason_code,
            note=note,
            changed_fields=[ChangedField(**entry) for entry in changed_fields],
        )

    def _handoff_payload(self, handoff: RunOutputHandoff):
        return {
            "run_request_reference": handoff.run_request_reference,
            "configuration_hash": handoff.configuration_hash,
            "config_hash_algorithm": handoff.config_hash_algorithm,
            "dataset_revision_reference": handoff.dataset_revision_reference,
            "dataset_checksum": handoff.dataset_checksum,
            "model_revision_reference": handoff.model_revision_reference,
            "campaign": handoff.campaign,
            "declared_artifact_names": list(handoff.declared_artifact_names),
            "terminal_status": handoff.terminal_status,
            "exit_code": handoff.exit_code,
            "log_reference": handoff.log_reference,
            "failure_reason": handoff.failure_reason,
            "started_at": handoff.started_at,
            "ended_at": handoff.ended_at,
            "recorded_at": handoff.recorded_at,
            "refreshed_at": handoff.refreshed_at,
        }

    def _object_payload(self, obj: ArtifactObject):
        return {
            "artifact_reference": obj.artifact_reference,
            "run_request_reference": obj.run_request_reference,
            "object_name": obj.object_name,
            "version_number": obj.version_number,
            "content_type": obj.content_type,
            "content_type_extension_mismatch": obj.content_type_extension_mismatch,
            "size_bytes": obj.size_bytes,
            "checksum_algorithm": obj.checksum_algorithm,
            "checksum_value": obj.checksum_value,
            "state": obj.state,
            "content_served": obj.content_served,
            "frozen_lineage": obj.frozen_lineage.model_dump(),
            "registered_at": obj.registered_at,
            "registered_by": obj.registered_by,
            "replaced_by_artifact_reference": obj.replaced_by_artifact_reference,
            "replaced_at": obj.replaced_at,
            "voided_at": obj.voided_at,
            "void_reason_code": obj.void_reason_code,
            "void_note": obj.void_note,
            "metadata_corrections": [entry.model_dump() for entry in obj.metadata_corrections],
        }

    def _page(self, items: List[dict], limit: int, offset: int):
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return None, self._refuse("INVALID_FILTER", "limit must be an integer between 1 and 100.", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return None, self._refuse("INVALID_FILTER", "offset must be an integer of 0 or greater.", "offset")
        total = len(items)
        return (
            {
                "items": items[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
                "has_more": offset + limit < total,
            },
            None,
        )

    # ------------------------------------------------------------------- reads
    @tool
    def get_reference_data(self) -> dict:
        """Return the closed vocabularies the custodian validates every write against.

        Returns:
            A dict with content_types, object_states, void_reason_codes, refusal_codes, checksum_spec,
            object_name_rule, inspection_limit_bytes, default_content_encoding_by_type,
            run_terminal_statuses and list_page_bounds.
        """
        return {
            "content_types": list(CONTENT_TYPES),
            "object_states": list(OBJECT_STATES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "refusal_codes": list(REFUSAL_CODES),
            "checksum_spec": {"algorithm": "sha256", "encoding": "lowercase hex", "length": 64},
            "object_name_rule": {
                "max_length": 255,
                "allowed_characters": "A-Za-z0-9._-/",
                "leading_slash": False,
                "dot_dot_segment": False,
                "leading_dot_slash_stripped": True,
            },
            "inspection_limit_bytes": INSPECTION_LIMIT_BYTES,
            "default_content_encoding_by_type": dict(CONTENT_ENCODING_BY_TYPE),
            "run_terminal_statuses": {
                "succeeded": "registrable",
                "failed": "visible_not_registrable",
                "cancelled": "visible_not_registrable",
            },
            "list_page_bounds": {"limit_min": 1, "limit_max": 100, "limit_default": 20},
        }

    @tool
    def get_run_handoff(self, run_request_reference: str) -> dict:
        """Read back one mirrored run and the object versions registered against it.

        Args:
            run_request_reference: RunDesk run request reference previously mirrored with record_run_handoff.

        Returns:
            The stored handoff plus registrable and registered_object_count, and objects listing each version's
            artifact_reference, object_name, version_number, state and content_type.
        """
        handoff = self._get_handoff(run_request_reference)
        if handoff is None:
            return self._refuse(
                "RUN_NOT_FOUND",
                "No run handoff is recorded for this run_request_reference.",
                "run_request_reference",
            )
        payload = self._handoff_payload(handoff)
        objects = sorted(
            self._run_objects(run_request_reference),
            key=lambda obj: (obj.object_name, obj.version_number),
        )
        payload["registrable"] = handoff.terminal_status == "succeeded"
        payload["registered_object_count"] = len(objects)
        payload["objects"] = [
            {
                "artifact_reference": obj.artifact_reference,
                "object_name": obj.object_name,
                "version_number": obj.version_number,
                "state": obj.state,
                "content_type": obj.content_type,
            }
            for obj in objects
        ]
        return payload

    @tool
    def list_run_handoffs(
        self,
        campaign: Optional[str] = None,
        terminal_status: Optional[TerminalStatus] = None,
        has_artifacts: Optional[bool] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Discover mirrored runs by campaign, terminal status and whether any object exists.

        Args:
            campaign: Exact campaign label filter, e.g. july-2026-sparse-attention; omit for all campaigns.
            terminal_status: succeeded, failed or cancelled; omit for all statuses.
            has_artifacts: true keeps runs with at least one object version of any state; false keeps runs with none.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of matching runs to skip; defaults to 0.

        Returns:
            A page object with items ordered by recorded_at ascending, plus total, limit, offset and has_more.
        """
        if terminal_status is not None and terminal_status not in TERMINAL_STATUSES:
            return self._refuse(
                "RUN_NOT_TERMINAL",
                "terminal_status must be one of succeeded, failed, cancelled.",
                "terminal_status",
            )
        if has_artifacts is not None and not isinstance(has_artifacts, bool):
            return self._refuse("INVALID_FILTER", "has_artifacts must be true or false.", "has_artifacts")
        items: List[dict] = []
        for handoff in sorted(
            self.config.run_handoffs.values(), key=lambda item: (item.recorded_at, item.run_request_reference)
        ):
            if campaign is not None and handoff.campaign != campaign:
                continue
            if terminal_status is not None and handoff.terminal_status != terminal_status:
                continue
            objects = self._run_objects(handoff.run_request_reference)
            if has_artifacts is not None and bool(objects) != has_artifacts:
                continue
            items.append(
                {
                    "run_request_reference": handoff.run_request_reference,
                    "campaign": handoff.campaign,
                    "terminal_status": handoff.terminal_status,
                    "dataset_revision_reference": handoff.dataset_revision_reference,
                    "model_revision_reference": handoff.model_revision_reference,
                    "ended_at": handoff.ended_at,
                    "registrable": handoff.terminal_status == "succeeded",
                    "declared_artifact_names": list(handoff.declared_artifact_names),
                    "registered_object_count": len(objects),
                    "committed_object_count": sum(1 for obj in objects if obj.state == "committed"),
                }
            )
        page, refusal = self._page(items, limit, offset)
        return refusal if refusal is not None else page

    # ------------------------------------------------------------------ writes
    @tool
    def record_run_handoff(
        self,
        run_request_reference: str,
        configuration_hash: str,
        dataset_revision_reference: str,
        dataset_checksum: str,
        model_revision_reference: str,
        campaign: str,
        declared_artifact_names: List[str],
        terminal_status: TerminalStatus,
        exit_code: int,
        log_reference: str,
        started_at: str,
        ended_at: str,
        failure_reason: Optional[str] = None,
    ) -> dict:
        """Mirror one terminal run from JobFloor, or refresh an existing mirror of the same run.

        A refresh may correct terminal_status, exit_code, log_reference, failure_reason, ended_at and add
        declared names; the lineage fields are fixed at first record, and a changed configuration is a
        distinct run. Only a succeeded run admits object registrations.

        Args:
            run_request_reference: RunDesk run request reference, matched in JobFloor; the shared key.
            configuration_hash: RunDesk frozen configuration hash, 64 lowercase hex characters.
            dataset_revision_reference: DataVault dataset revision cited by the run configuration.
            dataset_checksum: SHA-256 of that revision as cited, 64 lowercase hex characters.
            model_revision_reference: ModelShelf model revision cited by the run configuration.
            campaign: Research campaign label, e.g. july-2026-sparse-attention.
            declared_artifact_names: Declared output names, e.g. ["eval_summary.json", "metrics/train.csv"].
            terminal_status: succeeded, failed or cancelled.
            exit_code: Process exit code recorded by JobFloor; 0 when succeeded.
            log_reference: Locator of the job log held by JobFloor.
            started_at: UTC instant the job started, e.g. 2026-07-20T13:20:00+00:00.
            ended_at: UTC instant the run reached its terminal status; not before started_at, not after now.
            failure_reason: Why the run failed or was cancelled; required then, omitted when succeeded.

        Returns:
            The stored handoff with registrable and registered_object_count, or a refusal with an error code.
        """
        if not isinstance(run_request_reference, str) or not run_request_reference.strip():
            return self._refuse(
                "RUN_NOT_FOUND", "run_request_reference must be a non-empty string.", "run_request_reference"
            )
        if not isinstance(configuration_hash, str) or not CHECKSUM_PATTERN.match(configuration_hash):
            return self._refuse(
                "CHECKSUM_FORMAT_INVALID",
                "configuration_hash must be 64 lowercase hex characters.",
                "configuration_hash",
            )
        if not isinstance(dataset_checksum, str) or not CHECKSUM_PATTERN.match(dataset_checksum):
            return self._refuse(
                "CHECKSUM_FORMAT_INVALID",
                "dataset_checksum must be 64 lowercase hex characters.",
                "dataset_checksum",
            )
        for field_name, value in (
            ("dataset_revision_reference", dataset_revision_reference),
            ("model_revision_reference", model_revision_reference),
            ("campaign", campaign),
            ("log_reference", log_reference),
        ):
            if not isinstance(value, str) or not value.strip():
                return self._refuse("INVALID_FILTER", f"{field_name} must be a non-empty string.", field_name)
        if terminal_status not in TERMINAL_STATUSES:
            return self._refuse(
                "RUN_NOT_TERMINAL",
                "terminal_status must be one of succeeded, failed, cancelled.",
                "terminal_status",
            )
        if not isinstance(exit_code, int) or isinstance(exit_code, bool):
            return self._refuse("INVALID_FILTER", "exit_code must be an integer.", "exit_code")
        if terminal_status == "succeeded" and exit_code != 0:
            return self._refuse(
                "INVALID_FILTER", "A succeeded run must carry exit_code 0.", "exit_code"
            )
        if terminal_status == "succeeded":
            if failure_reason is not None and failure_reason != "":
                return self._refuse(
                    "INVALID_FILTER",
                    "failure_reason must be omitted or null for a succeeded run.",
                    "failure_reason",
                )
            failure_reason = None
        else:
            if not isinstance(failure_reason, str) or not failure_reason.strip():
                return self._refuse(
                    "INVALID_FILTER",
                    "failure_reason is required when terminal_status is failed or cancelled.",
                    "failure_reason",
                )
        started = _parse_instant(started_at) if isinstance(started_at, str) else None
        ended = _parse_instant(ended_at) if isinstance(ended_at, str) else None
        now = _parse_instant(self._now())
        if started is None or ended is None or now is None:
            return self._refuse(
                "TIMESTAMP_INVALID",
                "started_at and ended_at must be ISO-8601 UTC instants such as 2026-07-20T13:20:00+00:00.",
                "ended_at" if started is not None else "started_at",
            )
        if ended < started:
            return self._refuse(
                "TIMESTAMP_INVALID", "ended_at must not precede started_at.", "ended_at"
            )
        if ended > now:
            return self._refuse(
                "TIMESTAMP_INVALID",
                "ended_at must not be later than the custodian's current clock.",
                "ended_at",
            )
        if not isinstance(declared_artifact_names, list) or not declared_artifact_names:
            return self._refuse(
                "NAME_INVALID",
                "declared_artifact_names must be a non-empty list of declared output names.",
                "declared_artifact_names",
            )
        names: List[str] = []
        for raw in declared_artifact_names:
            normalized = self._normalize_name(raw)
            if normalized is None:
                return self._refuse(
                    "NAME_INVALID",
                    f"declared output name {raw!r} is not a valid relative path of 1-255 characters from A-Za-z0-9._-/, with no leading slash and no '..' segment.",
                    "declared_artifact_names",
                )
            if normalized not in names:
                names.append(normalized)

        existing = self._get_handoff(run_request_reference)
        lineage = {
            "configuration_hash": configuration_hash,
            "dataset_revision_reference": dataset_revision_reference,
            "dataset_checksum": dataset_checksum,
            "model_revision_reference": model_revision_reference,
            "campaign": campaign,
        }
        if existing is None:
            handoff = RunOutputHandoff(
                run_request_reference=run_request_reference,
                configuration_hash=configuration_hash,
                dataset_revision_reference=dataset_revision_reference,
                dataset_checksum=dataset_checksum,
                model_revision_reference=model_revision_reference,
                campaign=campaign,
                declared_artifact_names=names,
                terminal_status=terminal_status,
                exit_code=exit_code,
                log_reference=log_reference,
                failure_reason=failure_reason,
                started_at=started_at,
                ended_at=ended_at,
                recorded_at=self._now(),
                refreshed_at=None,
            )
            self.config.run_handoffs[run_request_reference] = handoff
            self._append_event("handoff_recorded", run_request_reference, None, None, None, [])
        else:
            for field_name, value in lineage.items():
                if getattr(existing, field_name) != value:
                    return self._refuse(
                        "IMMUTABLE_FIELD",
                        "configuration_hash, dataset_revision_reference, dataset_checksum, model_revision_reference and campaign are fixed when a run is first recorded; a changed configuration is a distinct run.",
                        field_name,
                    )
            dropped = [name for name in existing.declared_artifact_names if name not in names]
            for name in dropped:
                if any(
                    obj.run_request_reference == run_request_reference and obj.object_name == name
                    for obj in self.config.artifact_objects.values()
                ):
                    return self._refuse(
                        "IMMUTABLE_FIELD",
                        f"Declared name {name!r} already carries a registered object version and cannot be dropped from the handoff.",
                        "declared_artifact_names",
                    )
            changed: List[dict] = []
            for field_name, new_value in (
                ("terminal_status", terminal_status),
                ("exit_code", exit_code),
                ("log_reference", log_reference),
                ("failure_reason", failure_reason),
                ("ended_at", ended_at),
            ):
                old_value = getattr(existing, field_name)
                if old_value != new_value:
                    changed.append({"field": field_name, "before": old_value, "after": new_value})
            if existing.declared_artifact_names != names:
                changed.append(
                    {
                        "field": "declared_artifact_names",
                        "before": list(existing.declared_artifact_names),
                        "after": list(names),
                    }
                )
            updated = existing.model_copy(
                update={
                    "terminal_status": terminal_status,
                    "exit_code": exit_code,
                    "log_reference": log_reference,
                    "failure_reason": failure_reason,
                    "ended_at": ended_at,
                    "declared_artifact_names": names,
                    "refreshed_at": self._now(),
                }
            )
            self.config.run_handoffs[run_request_reference] = updated
            self._append_event(
                "handoff_refreshed", run_request_reference, None, None, None, changed
            )
            handoff = updated
        payload = self._handoff_payload(handoff)
        payload["registrable"] = handoff.terminal_status == "succeeded"
        payload["registered_object_count"] = len(self._run_objects(run_request_reference))
        return payload

    def _next_version(self, run_request_reference: str, object_name: str) -> int:
        versions = [
            obj.version_number
            for obj in self.config.artifact_objects.values()
            if obj.run_request_reference == run_request_reference and obj.object_name == object_name
        ]
        return (max(versions) + 1) if versions else 1

    @tool
    def register_artifact_object(
        self,
        run_request_reference: str,
        object_name: str,
        content_type: ContentType,
        size_bytes: int,
        checksum_value: str,
        content_text: Optional[str] = None,
        content_base64: Optional[str] = None,
    ) -> dict:
        """Register one named output object against a succeeded run, freezing its lineage.

        Only a succeeded mirrored run admits registrations, and the name must be one the researcher
        declared in the frozen configuration. Bytes must be supplied for objects at or below the
        65536-byte inspection limit; larger objects are registered as metadata only.

        Args:
            run_request_reference: Run reference of a handoff recorded with record_run_handoff.
            object_name: Declared output name such as eval_summary.json or metrics/train.csv; a leading
                './' is stripped; 1-255 characters of A-Za-z0-9._-/ with no leading slash and no '..' segment.
            content_type: MIME type from get_reference_data, e.g. application/json or text/csv.
            size_bytes: Exact byte length of the object, 0 or greater; must equal the decoded content length.
            checksum_value: SHA-256 of the object, 64 lowercase hex characters; must equal the content hash.
            content_text: The bytes as utf-8 text, for text or JSON content types at or below the limit.
            content_base64: The bytes as base64, for binary content types at or below the limit.

        Returns:
            The registered object record with artifact_reference, version_number, frozen_lineage and the
            advisory content_type_extension_mismatch, or a refusal with an error code.
        """
        handoff = self._get_handoff(run_request_reference)
        if handoff is None:
            return self._refuse(
                "RUN_NOT_FOUND",
                "No run handoff is recorded for this run_request_reference; record the terminal run first.",
                "run_request_reference",
            )
        if handoff.terminal_status != "succeeded":
            return self._refuse(
                "RUN_NOT_SUCCEEDED",
                f"Run {run_request_reference} is {handoff.terminal_status}; only a succeeded run admits object registrations.",
                "run_request_reference",
            )
        normalized = self._normalize_name(object_name)
        if normalized is None:
            return self._refuse(
                "NAME_INVALID",
                "object_name must be a relative path of 1-255 characters from A-Za-z0-9._-/, with no leading slash and no '..' segment.",
                "object_name",
            )
        if normalized not in handoff.declared_artifact_names:
            return self._refuse(
                "OBJECT_NOT_DECLARED",
                f"object_name {normalized!r} is not among this run's declared output names: {', '.join(handoff.declared_artifact_names)}.",
                "object_name",
            )
        if content_type not in CONTENT_TYPES:
            return self._refuse(
                "CONTENT_TYPE_UNSUPPORTED",
                "content_type must be one of the closed MIME catalogue returned by get_reference_data.",
                "content_type",
            )
        if not isinstance(checksum_value, str) or not CHECKSUM_PATTERN.match(checksum_value):
            return self._refuse(
                "CHECKSUM_FORMAT_INVALID",
                "checksum_value must be 64 lowercase hex characters (SHA-256).",
                "checksum_value",
            )
        if not isinstance(size_bytes, int) or isinstance(size_bytes, bool) or size_bytes < 0:
            return self._refuse(
                "SIZE_MISMATCH", "size_bytes must be an integer of 0 or greater.", "size_bytes"
            )
        for obj in self.config.artifact_objects.values():
            if (
                obj.run_request_reference == run_request_reference
                and obj.object_name == normalized
                and obj.state == "committed"
            ):
                if obj.checksum_value == checksum_value:
                    return self._refuse(
                        "DUPLICATE_CONTENT",
                        f"A committed object with this run, object name and checksum already exists as {obj.artifact_reference}; register each output object once.",
                        "checksum_value",
                    )
                return self._refuse(
                    "NAME_EXISTS_USE_REPLACE",
                    f"A committed object {obj.artifact_reference} already exists for this run and object name with different content; use replace_artifact_object to register a successor version.",
                    "object_name",
                )
        now = _parse_instant(self._now())
        ended = _parse_instant(handoff.ended_at)
        if ended is not None and now is not None and ended > now:
            return self._refuse(
                "REGISTERED_BEFORE_RUN_END",
                "The mirrored run ends after the custodian's current clock; an object cannot be registered before its run ended.",
                "run_request_reference",
            )
        prepared, refusal = self._prepare_content(
            content_type, size_bytes, checksum_value, content_text, content_base64
        )
        if refusal is not None:
            return refusal
        reference, seq = self._allocate_artifact_reference()
        obj = ArtifactObject(
            artifact_reference=reference,
            run_request_reference=run_request_reference,
            object_name=normalized,
            version_number=self._next_version(run_request_reference, normalized),
            content_type=content_type,
            content_type_extension_mismatch=self._extension_mismatch(normalized, content_type),
            size_bytes=size_bytes,
            checksum_value=checksum_value,
            state="committed",
            content_served=prepared is not None,
            frozen_lineage=FrozenLineage(
                configuration_hash=handoff.configuration_hash,
                dataset_revision_reference=handoff.dataset_revision_reference,
                dataset_checksum=handoff.dataset_checksum,
                model_revision_reference=handoff.model_revision_reference,
                campaign=handoff.campaign,
            ),
            registered_at=self._now(),
        )
        self.config.artifact_seq = seq
        self.config.artifact_objects[reference] = obj
        if prepared is not None:
            self.config.object_contents[reference] = ObjectContent(
                artifact_reference=reference, **prepared
            )
        self._append_event("object_registered", run_request_reference, reference, None, None, [])
        return self._object_payload(obj)

    @tool
    def replace_artifact_object(
        self,
        artifact_reference: str,
        content_type: ContentType,
        size_bytes: int,
        checksum_value: str,
        content_text: Optional[str] = None,
        content_base64: Optional[str] = None,
    ) -> dict:
        """Register a successor version of the same run and object name with corrected content.

        The predecessor becomes replaced and stays readable with its bytes, checksum and lineage; the
        successor carries the same frozen lineage and the next version number.

        Args:
            artifact_reference: Reference of the committed object version being superseded.
            content_type: MIME type of the replacement content, from the closed catalogue.
            size_bytes: Exact byte length of the replacement content, 0 or greater.
            checksum_value: SHA-256 of the replacement content, 64 lowercase hex characters; must differ
                from the predecessor's.
            content_text: Replacement bytes as utf-8 text, for text or JSON content types at or below the limit.
            content_base64: Replacement bytes as base64, for binary content types at or below the limit.

        Returns:
            The successor object record plus predecessor with its reference, version, state and replaced_at,
            or a refusal with an error code.
        """
        predecessor = self._get_object(artifact_reference)
        if predecessor is None:
            return self._refuse(
                "OBJECT_NOT_FOUND",
                "No object version exists for this artifact_reference.",
                "artifact_reference",
            )
        if predecessor.state == "voided":
            return self._refuse(
                "OBJECT_ALREADY_VOIDED",
                "This object version is voided and terminal; register a new object for the name instead of replacing it.",
                "artifact_reference",
            )
        if predecessor.state == "replaced":
            return self._refuse(
                "OBJECT_REPLACED",
                "This version is already replaced and terminal; replace the successor version instead.",
                "artifact_reference",
            )
        handoff = self.config.run_handoffs.get(predecessor.run_request_reference)
        if handoff is None:
            return self._refuse(
                "RUN_NOT_FOUND",
                "The run handoff behind this object is missing.",
                "artifact_reference",
            )
        if handoff.terminal_status != "succeeded":
            return self._refuse(
                "RUN_NOT_SUCCEEDED",
                f"Run {handoff.run_request_reference} is {handoff.terminal_status}; only a succeeded run admits object registrations.",
                "run_request_reference",
            )
        if content_type not in CONTENT_TYPES:
            return self._refuse(
                "CONTENT_TYPE_UNSUPPORTED",
                "content_type must be one of the closed MIME catalogue returned by get_reference_data.",
                "content_type",
            )
        if not isinstance(checksum_value, str) or not CHECKSUM_PATTERN.match(checksum_value):
            return self._refuse(
                "CHECKSUM_FORMAT_INVALID",
                "checksum_value must be 64 lowercase hex characters (SHA-256).",
                "checksum_value",
            )
        if checksum_value == predecessor.checksum_value:
            return self._refuse(
                "DUPLICATE_CONTENT",
                "The replacement checksum equals the predecessor's; use correct_artifact_object for a metadata-only repair.",
                "checksum_value",
            )
        if not isinstance(size_bytes, int) or isinstance(size_bytes, bool) or size_bytes < 0:
            return self._refuse(
                "SIZE_MISMATCH", "size_bytes must be an integer of 0 or greater.", "size_bytes"
            )
        prepared, refusal = self._prepare_content(
            content_type, size_bytes, checksum_value, content_text, content_base64
        )
        if refusal is not None:
            return refusal
        run_ref = predecessor.run_request_reference
        object_name = predecessor.object_name
        reference, seq = self._allocate_artifact_reference()
        successor = ArtifactObject(
            artifact_reference=reference,
            run_request_reference=run_ref,
            object_name=object_name,
            version_number=self._next_version(run_ref, object_name),
            content_type=content_type,
            content_type_extension_mismatch=self._extension_mismatch(object_name, content_type),
            size_bytes=size_bytes,
            checksum_value=checksum_value,
            state="committed",
            content_served=prepared is not None,
            frozen_lineage=predecessor.frozen_lineage.model_copy(deep=True),
            registered_at=self._now(),
        )
        retired = predecessor.model_copy(
            update={
                "state": "replaced",
                "replaced_by_artifact_reference": reference,
                "replaced_at": self._now(),
            }
        )
        self.config.artifact_seq = seq
        self.config.artifact_objects[retired.artifact_reference] = retired
        self.config.artifact_objects[reference] = successor
        if prepared is not None:
            self.config.object_contents[reference] = ObjectContent(
                artifact_reference=reference, **prepared
            )
        self._append_event(
            "object_replaced",
            run_ref,
            retired.artifact_reference,
            None,
            None,
            [
                {"field": "state", "before": "committed", "after": "replaced"},
                {"field": "replaced_by_artifact_reference", "before": None, "after": reference},
                {"field": "replaced_at", "before": None, "after": self._now()},
            ],
        )
        self._append_event("object_registered", run_ref, reference, None, None, [])
        payload = self._object_payload(successor)
        payload["predecessor"] = {
            "artifact_reference": retired.artifact_reference,
            "version_number": retired.version_number,
            "state": retired.state,
            "replaced_at": retired.replaced_at,
        }
        return payload

    @tool
    def void_artifact_object(
        self,
        artifact_reference: str,
        reason_code: VoidReasonCode,
        void_note: Optional[str] = None,
    ) -> dict:
        """Retire a mis-registered committed object while keeping its bytes, checksum and lineage readable.

        The object leaves the run manifest and committed-only discovery. A wrong-run object is voided
        here and re-registered under the correct run as a new artifact reference; it is never moved.

        Args:
            artifact_reference: Reference of the committed object version to retire.
            reason_code: WRONG_RUN_REFERENCE, WRONG_OBJECT_NAME, CORRUPT_CONTENT, WRONG_CONTENT_TYPE,
                DUPLICATE_REGISTRATION or EVIDENCE_RETRACTED.
            void_note: Optional custodian explanation stored with the void and copied into the event.

        Returns:
            The voided object record with state, voided_at, void_reason_code and void_note, or a refusal.
        """
        obj = self._get_object(artifact_reference)
        if obj is None:
            return self._refuse(
                "OBJECT_NOT_FOUND",
                "No object version exists for this artifact_reference.",
                "artifact_reference",
            )
        if obj.state == "voided":
            return self._refuse(
                "OBJECT_ALREADY_VOIDED",
                "This object version is already voided and terminal.",
                "artifact_reference",
            )
        if obj.state == "replaced":
            return self._refuse(
                "OBJECT_REPLACED",
                "This version is already replaced and terminal; void the successor version instead.",
                "artifact_reference",
            )
        if reason_code not in VOID_REASON_CODES:
            return self._refuse(
                "INVALID_VOID_REASON",
                "reason_code must be one of the closed void reason codes returned by get_reference_data.",
                "reason_code",
            )
        if void_note is not None and not isinstance(void_note, str):
            return self._refuse("INVALID_VOID_REASON", "void_note must be a string.", "void_note")
        retired = obj.model_copy(
            update={
                "state": "voided",
                "voided_at": self._now(),
                "void_reason_code": reason_code,
                "void_note": void_note,
            }
        )
        self.config.artifact_objects[artifact_reference] = retired
        self._append_event(
            "object_voided",
            retired.run_request_reference,
            artifact_reference,
            reason_code,
            void_note,
            [{"field": "state", "before": "committed", "after": "voided"}],
        )
        return self._object_payload(retired)

    @tool
    def correct_artifact_object(
        self,
        artifact_reference: str,
        note: str,
        new_object_name: Optional[str] = None,
        new_content_type: Optional[ContentType] = None,
    ) -> dict:
        """Repair a committed object's object name or content type in place with a before/after trail.

        Bytes, size_bytes and checksum_value cannot be corrected here; wrong content must be replaced or
        voided instead.

        Args:
            artifact_reference: Reference of the committed object version being repaired.
            note: Why the metadata is being corrected; stored on every correction entry and the event.
            new_object_name: Corrected relative object name; omit to leave the name unchanged.
            new_content_type: Corrected MIME type from the closed catalogue; omit to leave it unchanged.

        Returns:
            The object record with corrected fields and its accumulated metadata_corrections trail, or a refusal.
        """
        obj = self._get_object(artifact_reference)
        if obj is None:
            return self._refuse(
                "OBJECT_NOT_FOUND",
                "No object version exists for this artifact_reference.",
                "artifact_reference",
            )
        if obj.state == "voided":
            return self._refuse(
                "OBJECT_ALREADY_VOIDED",
                "This object version is voided and terminal; a correction is no longer accepted.",
                "artifact_reference",
            )
        if obj.state == "replaced":
            return self._refuse(
                "OBJECT_REPLACED",
                "This version is replaced and terminal; correct the successor version instead.",
                "artifact_reference",
            )
        if (new_object_name is None and new_content_type is None) or not isinstance(note, str) or not note.strip():
            return self._refuse(
                "INVALID_CORRECTION",
                "Supply new_object_name or new_content_type together with a note; bytes, size and checksum can only change through replace_artifact_object.",
                "new_object_name",
            )
        changes: List[dict] = []
        corrected_name = obj.object_name
        corrected_type = obj.content_type
        if new_object_name is not None:
            normalized = self._normalize_name(new_object_name)
            if normalized is None:
                return self._refuse(
                    "NAME_INVALID",
                    "new_object_name must be a relative path of 1-255 characters from A-Za-z0-9._-/, with no leading slash and no '..' segment.",
                    "new_object_name",
                )
            if normalized != obj.object_name:
                for other in self.config.artifact_objects.values():
                    if (
                        other.artifact_reference != artifact_reference
                        and other.run_request_reference == obj.run_request_reference
                        and other.object_name == normalized
                        and other.state == "committed"
                    ):
                        return self._refuse(
                            "NAME_EXISTS_USE_REPLACE",
                            f"Another committed object {other.artifact_reference} of this run already uses object_name {normalized!r}.",
                            "new_object_name",
                        )
                changes.append(
                    {"field": "object_name", "before": obj.object_name, "after": normalized}
                )
                corrected_name = normalized
        if new_content_type is not None:
            if new_content_type not in CONTENT_TYPES:
                return self._refuse(
                    "CONTENT_TYPE_UNSUPPORTED",
                    "new_content_type must be one of the closed MIME catalogue returned by get_reference_data.",
                    "new_content_type",
                )
            if new_content_type != obj.content_type:
                changes.append(
                    {"field": "content_type", "before": obj.content_type, "after": new_content_type}
                )
                corrected_type = new_content_type
        if not changes:
            return self._refuse(
                "INVALID_CORRECTION",
                "The supplied values equal the current metadata; a correction must change object_name or content_type.",
                "new_object_name",
            )
        trail = [entry.model_copy(deep=True) for entry in obj.metadata_corrections]
        for change in changes:
            trail.append(
                MetadataCorrection(
                    field=change["field"],
                    before=change["before"],
                    after=change["after"],
                    note=note,
                    corrected_at=self._now(),
                )
            )
        corrected = obj.model_copy(
            update={
                "object_name": corrected_name,
                "content_type": corrected_type,
                "content_type_extension_mismatch": self._extension_mismatch(
                    corrected_name, corrected_type
                ),
                "metadata_corrections": trail,
            }
        )
        self.config.artifact_objects[artifact_reference] = corrected
        self._append_event(
            "metadata_corrected",
            corrected.run_request_reference,
            artifact_reference,
            None,
            note,
            changes,
        )
        return self._object_payload(corrected)

    # -------------------------------------------------------------- object reads
    @tool
    def get_artifact_object(self, artifact_reference: str) -> dict:
        """Read back one object version in full, whatever its state.

        Args:
            artifact_reference: Custodian-issued object reference, e.g. art_000000000000000000000001.

        Returns:
            The whole object record including frozen_lineage, metadata_corrections, replacement or void
            pointers, plus run_context with the mirrored terminal status and log_reference, or a refusal.
        """
        obj = self._get_object(artifact_reference)
        if obj is None:
            return self._refuse(
                "OBJECT_NOT_FOUND",
                "No object version exists for this artifact_reference.",
                "artifact_reference",
            )
        payload = self._object_payload(obj)
        handoff = self.config.run_handoffs.get(obj.run_request_reference)
        payload["run_context"] = {
            "terminal_status": handoff.terminal_status if handoff else None,
            "exit_code": handoff.exit_code if handoff else None,
            "log_reference": handoff.log_reference if handoff else None,
            "configuration_hash": obj.frozen_lineage.configuration_hash,
            "dataset_revision_reference": obj.frozen_lineage.dataset_revision_reference,
            "dataset_checksum": obj.frozen_lineage.dataset_checksum,
            "model_revision_reference": obj.frozen_lineage.model_revision_reference,
            "campaign": obj.frozen_lineage.campaign,
        }
        return payload

    @tool
    def inspect_artifact_object(self, artifact_reference: str, include_historical: bool = False) -> dict:
        """Serve a small object's content whole, or its metadata only when the object is too large.

        Content is served only when the custodian holds the bytes, i.e. the object is at or below the
        65536-byte inspection limit and inline content was supplied at registration; inspection never
        truncates.

        Args:
            artifact_reference: Reference of the object version to inspect.
            include_historical: Set true to read a replaced or voided version's content as a historical
                read; defaults to false, which refuses non-committed versions.

        Returns:
            The metadata with content_encoding, body, byte_length and truncated=false when served, plus
            state and replacement or void pointers; otherwise a refusal with an error code.
        """
        obj = self._get_object(artifact_reference)
        if obj is None:
            return self._refuse(
                "OBJECT_NOT_FOUND",
                "No object version exists for this artifact_reference.",
                "artifact_reference",
            )
        if not isinstance(include_historical, bool):
            return self._refuse(
                "INVALID_FILTER", "include_historical must be true or false.", "include_historical"
            )
        if obj.state != "committed" and not include_historical:
            if obj.state == "voided":
                return self._refuse(
                    "OBJECT_ALREADY_VOIDED",
                    "This version is voided; pass include_historical=true to read it as a historical record.",
                    "artifact_reference",
                )
            return self._refuse(
                "OBJECT_REPLACED",
                "This version is replaced; pass include_historical=true to read it as a historical record.",
                "artifact_reference",
            )
        content = self.config.object_contents.get(artifact_reference)
        raw = self._held_bytes(obj)
        if raw is None or content is None:
            refusal = self._refuse(
                "CONTENT_TOO_LARGE_FOR_INSPECTION",
                f"The custodian holds no bytes for this object (size {obj.size_bytes} bytes; the inspection limit is {INSPECTION_LIMIT_BYTES} bytes), so only metadata is available.",
                "artifact_reference",
            )
            refusal.update(
                {
                    "artifact_reference": obj.artifact_reference,
                    "run_request_reference": obj.run_request_reference,
                    "object_name": obj.object_name,
                    "version_number": obj.version_number,
                    "state": obj.state,
                    "content_type": obj.content_type,
                    "size_bytes": obj.size_bytes,
                    "checksum_algorithm": obj.checksum_algorithm,
                    "checksum_value": obj.checksum_value,
                    "content_served": False,
                    "truncated": False,
                    "inspection_limit_bytes": INSPECTION_LIMIT_BYTES,
                    "replaced_by_artifact_reference": obj.replaced_by_artifact_reference,
                    "void_reason_code": obj.void_reason_code,
                }
            )
            return refusal
        return {
            "artifact_reference": obj.artifact_reference,
            "run_request_reference": obj.run_request_reference,
            "object_name": obj.object_name,
            "version_number": obj.version_number,
            "state": obj.state,
            "content_type": obj.content_type,
            "content_encoding": content.content_encoding,
            "size_bytes": obj.size_bytes,
            "byte_length": len(raw),
            "checksum_algorithm": obj.checksum_algorithm,
            "checksum_value": obj.checksum_value,
            "content_served": True,
            "truncated": False,
            "body": content.body,
            "replaced_by_artifact_reference": obj.replaced_by_artifact_reference,
            "void_reason_code": obj.void_reason_code,
            "served_at": self._now(),
        }

    @tool
    def verify_artifact_object_checksum(self, artifact_reference: str) -> dict:
        """Recompute SHA-256 over the held bytes and compare it with the registered checksum.

        Args:
            artifact_reference: Reference of the object version whose held bytes are re-hashed.

        Returns:
            match, computed and recorded checksum values and verification_available with the object's
            state; for an object without held bytes, verification_available is false with a reason.
        """
        obj = self._get_object(artifact_reference)
        if obj is None:
            return self._refuse(
                "OBJECT_NOT_FOUND",
                "No object version exists for this artifact_reference.",
                "artifact_reference",
            )
        raw = self._held_bytes(obj)
        if raw is None:
            return {
                "artifact_reference": obj.artifact_reference,
                "run_request_reference": obj.run_request_reference,
                "object_name": obj.object_name,
                "version_number": obj.version_number,
                "state": obj.state,
                "checksum_algorithm": obj.checksum_algorithm,
                "recorded_checksum_value": obj.checksum_value,
                "computed_checksum_value": None,
                "verification_available": False,
                "verification_unavailable_reason": "NO_HELD_BYTES",
                "match": None,
                "size_bytes": obj.size_bytes,
                "verified_at": self._now(),
            }
        computed = hashlib.sha256(raw).hexdigest()
        return {
            "artifact_reference": obj.artifact_reference,
            "run_request_reference": obj.run_request_reference,
            "object_name": obj.object_name,
            "version_number": obj.version_number,
            "state": obj.state,
            "checksum_algorithm": obj.checksum_algorithm,
            "recorded_checksum_value": obj.checksum_value,
            "computed_checksum_value": computed,
            "verification_available": True,
            "verification_unavailable_reason": None,
            "match": computed == obj.checksum_value,
            "size_bytes": obj.size_bytes,
            "verified_at": self._now(),
        }

    @tool
    def get_run_artifact_manifest(self, run_request_reference: str) -> dict:
        """Return a run's current committed objects with the run's configuration hash and dataset citation.

        Args:
            run_request_reference: Run whose current committed object manifest is requested.

        Returns:
            The run's configuration_hash, dataset_revision_reference, dataset_checksum, model revision,
            campaign, terminal_status and log_reference, with objects ordered by object_name and a
            superseded_object_count; unknown runs are refused.
        """
        handoff = self._get_handoff(run_request_reference)
        if handoff is None:
            return self._refuse(
                "RUN_NOT_FOUND",
                "No run handoff is recorded for this run_request_reference.",
                "run_request_reference",
            )
        objects = self._run_objects(run_request_reference)
        committed = sorted(
            (obj for obj in objects if obj.state == "committed"), key=lambda obj: obj.object_name
        )
        return {
            "run_request_reference": handoff.run_request_reference,
            "terminal_status": handoff.terminal_status,
            "log_reference": handoff.log_reference,
            "configuration_hash": handoff.configuration_hash,
            "dataset_revision_reference": handoff.dataset_revision_reference,
            "dataset_checksum": handoff.dataset_checksum,
            "model_revision_reference": handoff.model_revision_reference,
            "campaign": handoff.campaign,
            "object_count": len(committed),
            "superseded_object_count": sum(1 for obj in objects if obj.state != "committed"),
            "objects": [
                {
                    "artifact_reference": obj.artifact_reference,
                    "object_name": obj.object_name,
                    "version_number": obj.version_number,
                    "content_type": obj.content_type,
                    "size_bytes": obj.size_bytes,
                    "checksum_value": obj.checksum_value,
                    "content_served": obj.content_served,
                }
                for obj in committed
            ],
        }

    @tool
    def list_artifact_objects(
        self,
        run_request_reference: Optional[str] = None,
        object_name: Optional[str] = None,
        state: Optional[ObjectState] = None,
        content_type: Optional[ContentType] = None,
        campaign: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Discover object versions by run, object name, state, content type and campaign.

        Args:
            run_request_reference: Restrict to one run; omit for all runs.
            object_name: Restrict to this exact stored object name, e.g. eval_summary.json.
            state: committed, replaced or voided; omit for all states.
            content_type: Restrict to this MIME type from the closed catalogue.
            campaign: Restrict to objects whose frozen lineage carries this campaign.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of matching versions to skip; defaults to 0.

        Returns:
            A page object with items ordered by registered_at then version_number, each carrying its
            artifact_reference, state, checksum, replacement pointer and campaign, plus total and has_more.
        """
        if state is not None and state not in OBJECT_STATES:
            return self._refuse(
                "INVALID_FILTER",
                "state must be one of committed, replaced, voided.",
                "state",
            )
        if content_type is not None and content_type not in CONTENT_TYPES:
            return self._refuse(
                "INVALID_FILTER",
                "content_type must be in the closed content-type catalogue returned by get_reference_data.",
                "content_type",
            )
        items: List[dict] = []
        for obj in sorted(
            self.config.artifact_objects.values(),
            key=lambda item: (item.registered_at, item.version_number, item.artifact_reference),
        ):
            if run_request_reference is not None and obj.run_request_reference != run_request_reference:
                continue
            if object_name is not None and obj.object_name != object_name:
                continue
            if state is not None and obj.state != state:
                continue
            if content_type is not None and obj.content_type != content_type:
                continue
            if campaign is not None and obj.frozen_lineage.campaign != campaign:
                continue
            items.append(
                {
                    "artifact_reference": obj.artifact_reference,
                    "run_request_reference": obj.run_request_reference,
                    "object_name": obj.object_name,
                    "version_number": obj.version_number,
                    "state": obj.state,
                    "content_type": obj.content_type,
                    "size_bytes": obj.size_bytes,
                    "checksum_value": obj.checksum_value,
                    "content_served": obj.content_served,
                    "registered_at": obj.registered_at,
                    "replaced_by_artifact_reference": obj.replaced_by_artifact_reference,
                    "void_reason_code": obj.void_reason_code,
                    "campaign": obj.frozen_lineage.campaign,
                }
            )
        page, refusal = self._page(items, limit, offset)
        return refusal if refusal is not None else page

    @tool
    def list_artifact_object_events(
        self,
        run_request_reference: Optional[str] = None,
        artifact_reference: Optional[str] = None,
        event_type: Optional[EventType] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Read the append-only trail of handoff and object changes, including voids and corrections.

        Args:
            run_request_reference: Restrict to events of one run; omit for all runs.
            artifact_reference: Restrict to events of one object version; omit for all objects.
            event_type: handoff_recorded, handoff_refreshed, object_registered, object_replaced,
                object_voided or metadata_corrected.
            since: Inclusive lower bound on the event instant, ISO-8601 UTC, e.g. 2026-07-20T14:00:00+00:00.
            until: Inclusive upper bound on the event instant, ISO-8601 UTC.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of matching events to skip; defaults to 0.

        Returns:
            A page object with items ordered by at then event_id, each with its reason_code, note and
            changed_fields, plus total and has_more. Refused requests append nothing.
        """
        if event_type is not None and event_type not in EVENT_TYPES:
            return self._refuse(
                "INVALID_FILTER",
                "event_type must be one of handoff_recorded, handoff_refreshed, object_registered, object_replaced, object_voided, metadata_corrected.",
                "event_type",
            )
        since_at = _parse_instant(since) if since is not None else None
        until_at = _parse_instant(until) if until is not None else None
        if since is not None and since_at is None:
            return self._refuse(
                "INVALID_FILTER", "since must be an ISO-8601 UTC instant.", "since"
            )
        if until is not None and until_at is None:
            return self._refuse(
                "INVALID_FILTER", "until must be an ISO-8601 UTC instant.", "until"
            )
        items: List[dict] = []
        for event in sorted(
            self.config.events.values(), key=lambda item: (item.at, item.event_id)
        ):
            if run_request_reference is not None and event.run_request_reference != run_request_reference:
                continue
            if artifact_reference is not None and event.artifact_reference != artifact_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            event_at = _parse_instant(event.at)
            if since_at is not None and (event_at is None or event_at < since_at):
                continue
            if until_at is not None and (event_at is None or event_at > until_at):
                continue
            items.append(
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "artifact_reference": event.artifact_reference,
                    "run_request_reference": event.run_request_reference,
                    "at": event.at,
                    "reason_code": event.reason_code,
                    "note": event.note,
                    "changed_fields": [entry.model_dump() for entry in event.changed_fields],
                }
            )
        page, refusal = self._page(items, limit, offset)
        return refusal if refusal is not None else page



DATABASE_SCHEMA = [
    FrozenLineage,
    MetadataCorrection,
    ChangedField,
    RunOutputHandoff,
    ArtifactObject,
    ObjectContent,
    ArtifactObjectEvent,
    ArtifactStoreState,
]

TOOL_CLASS = ArtifactStore
