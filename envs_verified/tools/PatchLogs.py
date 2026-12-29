"""PatchLogs - append-only, tamper-evident execution-log archive for CodePatchBench.

Halcyon Systems' CodePatchBench archives PatchRepo run-log exports here: the audit
engineer ingests one revision-bound export, reads bounded log pages and verifies the
SHA-256 predecessor chain the release manager cites as merge evidence. The store opens
empty at 2026-07-20T14:00:00Z and nothing is ever updated, deleted or dispositioned.
"""

import hashlib
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.utils.decorator import tool

GENESIS_HASH = "0" * 64
MAX_LINES = 1000
MAX_TEXT_CHARS = 500
MAX_PAGE = 50
LEVELS = ("info", "error")

EXPORT_ID_RE = re.compile(r"exp-[A-Za-z0-9._-]+")
DIGEST_RE = re.compile(r"[0-9a-f]{40}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": ["/exports", "/exports/*", "/chain", "/chain/*", "/current_time"],
    "collections": {},
}


def _sha256_hex(value: str) -> str:
    """Return the lowercase hex SHA-256 of a UTF-8 rendered string."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _content_sha256(lines: List["LogLine"]) -> str:
    """Store-side content hash over "{seq}\\t{level}\\t{text}\\n" in seq order."""
    ordered = sorted(lines, key=lambda line: line.seq)
    canonical = "".join(f"{line.seq}\t{line.level}\t{line.text}\n" for line in ordered)
    return _sha256_hex(canonical)


def _entry_hash(
    prev_entry_hash: str,
    log_ref: str,
    run_id: str,
    revision_digest: str,
    export_sha256: str,
    line_count: int,
) -> str:
    """Chain hash over prev|log_ref|run_id|digest|export_sha256|decimal(line_count)."""
    joined = "|".join(
        [prev_entry_hash, log_ref, run_id, revision_digest, export_sha256, str(line_count)]
    )
    return _sha256_hex(joined)


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant to UTC, or None when it is not a valid instant."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _format_instant(moment: datetime) -> str:
    """Render a UTC instant as ISO-8601 ending in Z, preserving the instant."""
    rendered = moment.astimezone(timezone.utc).isoformat()
    if rendered.endswith("+00:00"):
        rendered = rendered[:-6] + "Z"
    return rendered


class LogLine(BaseModel):
    """One physical log line; served only through bounded read_log_lines pages."""

    seq: int = Field(..., ge=1, description="1-based line sequence inside its export.")
    level: Literal["info", "error"] = Field(
        ..., description="Closed log level vocabulary: info or error."
    )
    text: str = Field(
        ...,
        min_length=1,
        max_length=MAX_TEXT_CHARS,
        description="One physical line, 1-500 characters, no newline or carriage return.",
    )

    @field_validator("text")
    @classmethod
    def _single_physical_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("text must be a single physical line with no newline or carriage return")
        return value


class RunLogExport(BaseModel):
    """Immutable record of one ingested run-log export, bound to one revision digest."""

    export_id: str = Field(..., description="Producer identifier such as exp-2041-003.")
    log_ref: str = Field(..., description="Stable store reference such as log-2041-003.")
    run_id: str = Field(..., description="PatchRepo run that produced the log.")
    revision_digest: str = Field(
        ..., pattern=r"^[0-9a-f]{40}$", description="40 lowercase hex revision digest."
    )
    line_count: int = Field(..., ge=1, description="Derived count of stored lines.")
    export_sha256: str = Field(
        ..., pattern=r"^[0-9a-f]{64}$", description="Opaque producer-declared export hash."
    )
    content_sha256: str = Field(
        ..., pattern=r"^[0-9a-f]{64}$", description="Store-side canonical content hash."
    )
    received_at: str = Field(..., description="Ingest instant, ISO-8601 UTC ending in Z.")
    chain_index: int = Field(..., ge=1, description="1-based position in global ingest order.")
    prev_entry_hash: str = Field(..., description="Previous chain entry hash, or 64 zeros.")
    entry_hash: str = Field(..., description="This chain entry's hash.")
    lines: List[LogLine] = Field(..., description="Stored log lines in seq order.")


class ChainEntry(BaseModel):
    """One immutable link of the single SHA-256 predecessor chain."""

    chain_index: int = Field(..., ge=1, description="1-based ingest position of this link.")
    log_ref: str = Field(..., description="Reference of the export this link commits to.")
    export_id: str = Field(..., description="Export identifier this link commits to.")
    prev_entry_hash: str = Field(..., description="Previous link hash, or 64 zeros at genesis.")
    entry_hash: str = Field(..., description="Hash of this link.")
    content_sha256: str = Field(..., description="Content hash committed by this link.")


class HashChain(BaseModel):
    """Internal chain state: genesis predecessor, current head and the ordered links."""

    genesis_prev_hash: str = Field(default=GENESIS_HASH, description="Fixed 64-zero genesis.")
    head_hash: str = Field(default=GENESIS_HASH, description="entry_hash of the highest link.")
    entry_count: int = Field(default=0, ge=0, description="Number of chained entries.")
    entries: List[ChainEntry] = Field(
        default_factory=list, description="Chain links in ascending chain_index order."
    )


class PatchLogsState(BaseModel):
    """Complete PatchLogs store: the member clock, exports and the tamper-evident chain."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Member clock; ingest stamps received_at from it and never from a caller.",
    )
    exports: Dict[str, RunLogExport] = Field(
        default_factory=dict, description="Stored exports keyed by export_id."
    )
    chain: HashChain = Field(default_factory=HashChain, description="Global hash chain.")


def _rehash_state(
    state: "PatchLogsState", upto_index: Optional[int] = None
) -> Tuple[str, int, str, Optional[int]]:
    """Recompute the chain from genesis, optionally only through one chain_index."""
    by_log_ref = {record.log_ref: record for record in state.exports.values()}
    previous = state.chain.genesis_prev_hash or GENESIS_HASH
    checked = 0
    first_broken: Optional[int] = None
    for entry in sorted(state.chain.entries, key=lambda link: link.chain_index):
        if upto_index is not None and entry.chain_index > upto_index:
            break
        checked += 1
        record = by_log_ref.get(entry.log_ref)
        if record is None:
            if first_broken is None:
                first_broken = entry.chain_index
            previous = entry.entry_hash
            continue
        recomputed_content = _content_sha256(record.lines)
        recomputed_entry = _entry_hash(
            previous,
            record.log_ref,
            record.run_id,
            record.revision_digest,
            record.export_sha256,
            record.line_count,
        )
        if (
            entry.chain_index != checked
            or entry.prev_entry_hash != previous
            or entry.entry_hash != recomputed_entry
            or entry.content_sha256 != recomputed_content
            or record.content_sha256 != recomputed_content
            or record.entry_hash != recomputed_entry
            or record.line_count != len(record.lines)
        ):
            if first_broken is None:
                first_broken = entry.chain_index
        previous = recomputed_entry
    status = "intact" if first_broken is None else "broken"
    return status, checked, previous, first_broken


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the append-only log store."""
    before_state = PatchLogsState(**before)
    try:
        after_state = PatchLogsState(**after)
    except ValidationError as exc:
        raise ValueError(f"authored PatchLogs state does not validate: {exc}") from exc

    for export_id, record in before_state.exports.items():
        if export_id not in after_state.exports:
            raise ValueError(
                f"export {export_id} ({record.log_ref}) cannot be removed: the log store is append-only"
            )
        current = after_state.exports[export_id]
        if current.model_dump() != record.model_dump():
            raise ValueError(
                f"export {export_id} ({record.log_ref}) cannot be modified after ingest; "
                f"append the corrected lines under a new export_id instead"
            )

    for entry in before_state.chain.entries:
        match = next(
            (
                link
                for link in after_state.chain.entries
                if link.chain_index == entry.chain_index
            ),
            None,
        )
        if match is None or match.model_dump() != entry.model_dump():
            raise ValueError(
                f"chain entry {entry.chain_index} ({entry.log_ref}) cannot be removed or "
                f"rewritten: the hash chain is append-only"
            )

    entries = sorted(after_state.chain.entries, key=lambda link: link.chain_index)
    if after_state.chain.entry_count != len(entries):
        raise ValueError(
            f"chain.entry_count must equal the number of chain entries ({len(entries)}), "
            f"got {after_state.chain.entry_count}"
        )
    for position, entry in enumerate(entries, start=1):
        if entry.chain_index != position:
            raise ValueError(
                f"chain entry {entry.log_ref} has chain_index {entry.chain_index}; expected "
                f"{position} because chain_index is the 1-based ingest order"
            )
    by_log_ref = {record.log_ref: record for record in after_state.exports.values()}
    if set(by_log_ref) != {entry.log_ref for entry in entries}:
        raise ValueError(
            "every stored export needs exactly one chain entry and every chain entry needs "
            "its export record; add both or neither"
        )
    expected_head = entries[-1].entry_hash if entries else after_state.chain.genesis_prev_hash
    if after_state.chain.head_hash != expected_head:
        raise ValueError(
            f"chain.head_hash must equal the last entry_hash ({expected_head}), "
            f"got {after_state.chain.head_hash}"
        )

    previous_stamp: Optional[datetime] = None
    for entry in entries:
        record = by_log_ref[entry.log_ref]
        stamp = _parse_instant(record.received_at)
        if stamp is None:
            raise ValueError(
                f"export {record.export_id} field received_at is {record.received_at!r}; use an "
                f"ISO-8601 UTC instant such as 2026-07-20T14:00:00Z"
            )
        if previous_stamp is not None and stamp < previous_stamp:
            raise ValueError(
                f"export {record.export_id} field received_at {record.received_at} precedes the "
                f"previous chain entry; received_at must be monotonic non-decreasing"
            )
        previous_stamp = stamp

    status, checked, head, broken = _rehash_state(after_state)
    if status != "intact":
        raise ValueError(
            f"the authored hash chain breaks at chain_index {broken} after {checked} entries "
            f"(chain_head {head}); recompute entry_hash and content_sha256 from the stored "
            f"fields instead of editing them"
        )

    before_clock = _parse_instant(before_state.current_time)
    after_clock = _parse_instant(after_state.current_time)
    if before_clock is None or after_clock is None:
        raise ValueError(
            f"current_time must be an ISO-8601 instant such as 2026-07-20T14:00:00Z; got "
            f"{after_state.current_time!r}"
        )
    if after_clock < before_clock:
        raise ValueError(
            f"current_time cannot move backwards: {after_state.current_time} precedes "
            f"{before_state.current_time}"
        )


class PatchLogs:
    """Append-only execution-log archive owned by the CodePatchBench audit engineer."""

    def __init__(self, config: dict):
        self.config = PatchLogsState(**config)

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _find_by_log_ref(self, log_ref: str) -> Optional[RunLogExport]:
        for record in self.config.exports.values():
            if record.log_ref == log_ref:
                return record
        return None

    def _ordered_exports(self) -> List[RunLogExport]:
        return sorted(self.config.exports.values(), key=lambda record: record.chain_index)

    def _page_args(self, offset: int, limit: int) -> Union[dict, Tuple[int, int]]:
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return self._refuse(
                "invalid_argument", "offset must be an integer greater than or equal to 0", "offset"
            )
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > MAX_PAGE:
            return self._refuse(
                "invalid_argument", f"limit must be between 1 and {MAX_PAGE}", "limit"
            )
        return offset, limit

    def _chain_block(self, upto_index: Optional[int]) -> dict:
        status, checked, head, _broken = _rehash_state(self.config, upto_index)
        return {"status": status, "entries_checked": checked, "chain_head": head}

    def _received_at(self, moment: datetime) -> str:
        last_stamp: Optional[datetime] = None
        entries = sorted(self.config.chain.entries, key=lambda link: link.chain_index)
        if entries:
            last_record = self._find_by_log_ref(entries[-1].log_ref)
            if last_record is not None:
                last_stamp = _parse_instant(last_record.received_at)
        if last_stamp is not None and moment < last_stamp:
            moment = last_stamp
        return _format_instant(moment)

    def _export_payload(
        self,
        record: RunLogExport,
        chain: dict,
        appended: Optional[bool] = None,
    ) -> dict:
        payload = {
            "export_id": record.export_id,
            "log_ref": record.log_ref,
            "run_id": record.run_id,
            "revision_digest": record.revision_digest,
            "line_count": record.line_count,
            "export_sha256": record.export_sha256,
            "content_sha256": record.content_sha256,
            "received_at": record.received_at,
            "chain_index": record.chain_index,
            "prev_entry_hash": record.prev_entry_hash,
            "entry_hash": record.entry_hash,
            "chain": chain,
        }
        if appended is not None:
            payload["appended"] = appended
        return payload

    def _metadata_row(self, record: RunLogExport) -> dict:
        return {
            "export_id": record.export_id,
            "log_ref": record.log_ref,
            "run_id": record.run_id,
            "revision_digest": record.revision_digest,
            "line_count": record.line_count,
            "export_sha256": record.export_sha256,
            "content_sha256": record.content_sha256,
            "received_at": record.received_at,
            "chain_index": record.chain_index,
            "prev_entry_hash": record.prev_entry_hash,
            "entry_hash": record.entry_hash,
        }

    # ------------------------------------------------------------- public tools

    @tool
    def ingest_log_export(
        self,
        export_id: str,
        run_id: str,
        revision_digest: str,
        lines: List[Dict[str, Union[str, int]]],
        line_count: int,
        export_sha256: str,
    ) -> dict:
        """Ingest one PatchRepo run-log export as immutable, revision-bound evidence.

        All gates run before anything is written: export id shape, run id, 40-hex
        revision digest, 64-hex producer hash, 1-1000 delivered lines whose text is 1-500
        characters with no newline, a declared line_count equal to len(lines), seq exactly
        1..n ascending, and levels limited to info/error. A repeat of a stored export_id
        with identical sha, content, run_id and digest is an idempotent replay; any
        difference is refused and changes nothing.

        Args:
            export_id: Producer identifier such as ``exp-2041-003``; must start with
                ``exp-`` and is unique forever because it allocates the log reference.
            run_id: PatchRepo run that produced the log, e.g. ``run-2041-003``.
            revision_digest: 40 lowercase hex digest of the revision the log belongs to,
                e.g. ``b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14``; fixed forever.
            lines: Delivered log lines in run order; each item is
                {seq int 1..n, level "info"|"error", text 1-500 chars, single line}.
            line_count: Producer-declared line count; must equal ``len(lines)``, and the
                stored count is derived from the delivered lines.
            export_sha256: 64 lowercase hex producer hash, shape-checked only and used as
                duplicate and chain input.

        Returns:
            The stored export metadata with log_ref, chain_index, content_sha256,
            received_at, prev_entry_hash, entry_hash, appended (false on an idempotent
            replay) and the chain block {status, entries_checked, chain_head}; a refused
            export returns an error object and stores nothing.
        """
        if not isinstance(export_id, str) or EXPORT_ID_RE.fullmatch(export_id) is None:
            return self._refuse(
                "invalid_export_id",
                "export_id must start with 'exp-' and use only letters, digits, '.', '_' or "
                "'-', e.g. exp-2041-003",
                "export_id",
            )
        if not isinstance(run_id, str) or run_id == "":
            return self._refuse(
                "invalid_run_id", "run_id must be a non-empty string, e.g. run-2041-003", "run_id"
            )
        if not isinstance(revision_digest, str) or DIGEST_RE.fullmatch(revision_digest) is None:
            return self._refuse(
                "invalid_digest", "revision_digest must be 40 lowercase hex characters", "revision_digest"
            )
        if not isinstance(export_sha256, str) or SHA256_RE.fullmatch(export_sha256) is None:
            return self._refuse(
                "invalid_sha256", "export_sha256 must be 64 lowercase hex characters", "export_sha256"
            )
        if not isinstance(lines, list):
            return self._refuse(
                "invalid_argument", "lines must be a list of {seq, level, text} objects", "lines"
            )
        if len(lines) == 0:
            return self._refuse(
                "empty_export", "lines must hold at least one log line; an empty export is not evidence", "lines"
            )
        if len(lines) > MAX_LINES:
            return self._refuse(
                "export_too_large",
                f"lines holds {len(lines)} entries; at most {MAX_LINES} lines per export",
                "lines",
            )

        delivered: List[Tuple[Union[str, int], Union[str, int], str]] = []
        for index, item in enumerate(lines):
            if not isinstance(item, dict):
                return self._refuse(
                    "invalid_argument",
                    f"lines[{index}] must be an object with seq, level and text",
                    "lines",
                )
            if "seq" not in item or "level" not in item or "text" not in item:
                return self._refuse(
                    "invalid_line_text",
                    f"lines[{index}] must carry seq, level and text",
                    "lines",
                )
            text = item["text"]
            if not isinstance(text, str):
                return self._refuse(
                    "invalid_line_text", f"lines[{index}].text must be a string", "lines"
                )
            if len(text) < 1 or len(text) > MAX_TEXT_CHARS:
                return self._refuse(
                    "invalid_line_text",
                    f"lines[{index}].text must be 1-{MAX_TEXT_CHARS} characters, got {len(text)}",
                    "lines",
                )
            if "\n" in text or "\r" in text:
                return self._refuse(
                    "invalid_line_text",
                    f"lines[{index}].text must be one physical line with no newline or carriage return",
                    "lines",
                )
            delivered.append((item["seq"], item["level"], text))

        if (
            not isinstance(line_count, int)
            or isinstance(line_count, bool)
            or line_count != len(delivered)
        ):
            declared = (
                line_count
                if isinstance(line_count, int) and not isinstance(line_count, bool)
                else "not an integer"
            )
            return self._refuse(
                "line_count_mismatch",
                f"line_count is {declared} but {len(delivered)} lines were delivered; the stored "
                f"count is derived from the lines",
                "line_count",
            )

        total = len(delivered)
        seqs: List[int] = []
        for index, (seq, _level, _text) in enumerate(delivered):
            if not isinstance(seq, int) or isinstance(seq, bool):
                return self._refuse(
                    "sequence_invalid",
                    f"lines[{index}].seq must be an integer from 1 to {total}",
                    "lines",
                )
            seqs.append(seq)
        if seqs != list(range(1, total + 1)):
            return self._refuse(
                "sequence_invalid",
                f"seq values must be exactly 1..{total} ascending with no gaps or repeats",
                "lines",
            )

        for index, (_seq, level, _text) in enumerate(delivered):
            if not isinstance(level, str) or level not in LEVELS:
                return self._refuse(
                    "invalid_level", f"lines[{index}].level must be 'info' or 'error'", "lines"
                )

        stored_lines = [
            LogLine(seq=seq, level=level, text=text) for (seq, level, text) in delivered
        ]
        content_sha = _content_sha256(stored_lines)

        existing = self.config.exports.get(export_id)
        if existing is not None:
            identical = (
                existing.export_sha256 == export_sha256
                and existing.content_sha256 == content_sha
                and existing.run_id == run_id
                and existing.revision_digest == revision_digest
            )
            if identical:
                return self._export_payload(
                    existing, chain=self._chain_block(None), appended=False
                )
            field, detail = "export_sha256", "export_sha256"
            if existing.export_sha256 == export_sha256:
                if existing.revision_digest != revision_digest:
                    field, detail = "revision_digest", "revision_digest"
                elif existing.run_id != run_id:
                    field, detail = "run_id", "run_id"
                else:
                    field, detail = "lines", "line content"
            return self._refuse(
                "duplicate_conflict",
                f"{export_id} is already stored as {existing.log_ref} for "
                f"{existing.revision_digest} with a different {detail}; ingest a new export_id "
                f"instead of rewriting stored evidence",
                field,
            )

        moment = _parse_instant(self.config.current_time)
        if moment is None:
            return self._refuse(
                "invalid_clock", "current_time must be an ISO-8601 instant", "current_time"
            )

        log_ref = "log-" + export_id[len("exp-"):]
        if self._find_by_log_ref(log_ref) is not None:
            return self._refuse(
                "duplicate_conflict",
                f"log_ref {log_ref} is already allocated; ingest a new export_id",
                "export_id",
            )

        chain_index = self.config.chain.entry_count + 1
        prev_hash = self.config.chain.head_hash or GENESIS_HASH
        entry_hash = _entry_hash(
            prev_hash, log_ref, run_id, revision_digest, export_sha256, total
        )
        record = RunLogExport(
            export_id=export_id,
            log_ref=log_ref,
            run_id=run_id,
            revision_digest=revision_digest,
            line_count=total,
            export_sha256=export_sha256,
            content_sha256=content_sha,
            received_at=self._received_at(moment),
            chain_index=chain_index,
            prev_entry_hash=prev_hash,
            entry_hash=entry_hash,
            lines=stored_lines,
        )

        candidate = PatchLogsState(**self.config.model_dump())
        candidate.exports[export_id] = record
        candidate.chain.entries.append(
            ChainEntry(
                chain_index=chain_index,
                log_ref=log_ref,
                export_id=export_id,
                prev_entry_hash=prev_hash,
                entry_hash=entry_hash,
                content_sha256=content_sha,
            )
        )
        candidate.chain.entry_count = chain_index
        candidate.chain.head_hash = entry_hash
        rendered = candidate.model_dump()
        self.config = PatchLogsState(**rendered)

        stored = self.config.exports[export_id]
        return self._export_payload(stored, chain=self._chain_block(None), appended=True)

    @tool
    def get_log_export(self, log_ref: str) -> dict:
        """Read one stored export's immutable metadata by log_ref; no line text is returned.

        Args:
            log_ref: Stable store reference such as ``log-2041-003``, returned by
                ingest_log_export or listed by list_log_exports.

        Returns:
            The export identity, revision_digest, line_count, export_sha256,
            content_sha256, received_at, chain_index and hash links, plus the chain block
            for the prefix through this entry; an unknown reference returns an error object.
        """
        if not isinstance(log_ref, str) or log_ref == "":
            return self._refuse(
                "invalid_argument",
                "log_ref must be a non-empty string such as log-2041-003",
                "log_ref",
            )
        record = self._find_by_log_ref(log_ref)
        if record is None:
            return self._refuse(
                "unknown_log_ref", f"no stored export for log_ref {log_ref}", "log_ref"
            )
        return self._export_payload(
            record, chain=self._chain_block(record.chain_index), appended=None
        )

    @tool
    def read_log_lines(self, log_ref: str, offset: int = 0, limit: int = 50) -> dict:
        """Read a bounded page of one stored export's log lines in seq order.

        Args:
            log_ref: Stable store reference such as ``log-2041-003``.
            offset: Zero-based line index to start at; default 0; an offset at or past the
                end returns an empty page rather than an error.
            limit: Maximum lines to return, 1-50, default 50; values outside that bound are
                refused instead of silently clamped.

        Returns:
            Page items [{seq, level, text}] with log_ref, revision_digest, content_sha256,
            total_lines, offset, limit, next_offset (int or null) and truncated, so the
            caller can bind the lines to a revision and page to the end.
        """
        if not isinstance(log_ref, str) or log_ref == "":
            return self._refuse(
                "invalid_argument",
                "log_ref must be a non-empty string such as log-2041-003",
                "log_ref",
            )
        record = self._find_by_log_ref(log_ref)
        if record is None:
            return self._refuse(
                "unknown_log_ref", f"no stored export for log_ref {log_ref}", "log_ref"
            )
        page_args = self._page_args(offset, limit)
        if not isinstance(page_args, tuple):
            return page_args
        start, size = page_args
        ordered = sorted(record.lines, key=lambda line: line.seq)
        total_lines = len(ordered)
        window = ordered[start:start + size]
        end = start + len(window)
        truncated = end < total_lines
        return {
            "log_ref": record.log_ref,
            "revision_digest": record.revision_digest,
            "content_sha256": record.content_sha256,
            "total_lines": total_lines,
            "offset": start,
            "limit": size,
            "items": [
                {"seq": line.seq, "level": line.level, "text": line.text}
                for line in window
            ],
            "next_offset": end if truncated else None,
            "truncated": truncated,
        }

    @tool
    def list_log_exports(
        self, revision_digest: Optional[str] = None, offset: int = 0, limit: int = 50
    ) -> dict:
        """List stored export metadata in ingest order, optionally for one revision digest.

        Args:
            revision_digest: Optional exact 40 lowercase hex digest filter, e.g.
                ``b41d7e0a92c3f586d0e1a4b7c9f2d8365a0e7c14``; omit to list every export.
            offset: Zero-based index of the first matching row to return; default 0.
            limit: Maximum rows to return, 1-50, default 50.

        Returns:
            Rows without line text (export_id, log_ref, run_id, revision_digest, counts and
            hashes) with the echoed filter, offset, limit, total, next_offset (int or null)
            and truncated; a digest with no export returns an empty page with total 0.
        """
        if revision_digest is not None:
            if (
                not isinstance(revision_digest, str)
                or DIGEST_RE.fullmatch(revision_digest) is None
            ):
                return self._refuse(
                    "invalid_digest",
                    "revision_digest must be 40 lowercase hex characters",
                    "revision_digest",
                )
        page_args = self._page_args(offset, limit)
        if not isinstance(page_args, tuple):
            return page_args
        start, size = page_args
        matching = [
            record
            for record in self._ordered_exports()
            if revision_digest is None or record.revision_digest == revision_digest
        ]
        total = len(matching)
        window = matching[start:start + size]
        end = start + len(window)
        truncated = end < total
        return {
            "revision_digest": revision_digest,
            "offset": start,
            "limit": size,
            "total": total,
            "items": [self._metadata_row(record) for record in window],
            "next_offset": end if truncated else None,
            "truncated": truncated,
        }

    @tool
    def verify_log_chain(self, log_ref: Optional[str] = None) -> dict:
        """Recompute the stored SHA-256 chain from genesis as an independent integrity check.

        Verification states only that the stored bytes rehash correctly; it never reads log
        text as a pass/fail verdict, so a run whose chain is intact may still be incomplete.

        Args:
            log_ref: Optional reference such as ``log-2041-003`` to verify only the prefix
                through that entry; omit to verify the whole store.

        Returns:
            status intact or broken, entries_checked, chain_head (64 hex, all zeros on an
            empty store), first_broken_chain_index (int or null) and entries_rehashed; an
            unknown reference returns an error object.
        """
        upto_index: Optional[int] = None
        if log_ref is not None:
            if not isinstance(log_ref, str) or log_ref == "":
                return self._refuse(
                    "invalid_argument",
                    "log_ref must be a non-empty string such as log-2041-003",
                    "log_ref",
                )
            record = self._find_by_log_ref(log_ref)
            if record is None:
                return self._refuse(
                    "unknown_log_ref", f"no stored export for log_ref {log_ref}", "log_ref"
                )
            upto_index = record.chain_index
        status, checked, head, broken = _rehash_state(self.config, upto_index)
        return {
            "status": status,
            "entries_checked": checked,
            "chain_head": head,
            "first_broken_chain_index": broken,
            "entries_rehashed": checked,
        }


DATABASE_SCHEMA = [LogLine, RunLogExport, ChainEntry, HashChain, PatchLogsState]

TOOL_CLASS = PatchLogs
