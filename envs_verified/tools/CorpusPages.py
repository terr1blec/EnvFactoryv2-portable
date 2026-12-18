"""CorpusPages - offline versioned edition archive for the Harborline Tenant Relocation Handbook.

Sole authority for bulk handbook text: two materialized editions, canonical 1-based
source lines, a rebuildable term index, bounded page/search paging and exact-slice
receipts with runtime SHA-256 digests.
"""

import hashlib
import math
import re
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool

PAGE_SIZE = 120
SEARCH_PAGE_SIZE = 2
OPENING_TIME = "2026-07-20T14:00:00+00:00"
_STATUS_RANK = {"current": 0, "superseded": 1, "draft": 2}
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_HEX64_ANY = re.compile(r"^[0-9a-fA-F]{64}$")
_TOKEN = re.compile(r"[a-z0-9]+")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------- helpers


def _line_key(edition_id: str, revision_id: str, line_number: int) -> str:
    return "%s|%s|%d" % (edition_id, revision_id, line_number)


def _sha256_hex(texts: List[str]) -> str:
    payload = "\n".join(texts).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _tokenize(text: str) -> List[str]:
    return _TOKEN.findall(text.lower())


def _page_of(line_number: int, page_size: int) -> int:
    return (line_number - 1) // page_size + 1


def _parse_date(value: Any) -> Optional[date]:
    if not isinstance(value, str) or not _ISO_DATE.match(value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _error(code: str, message: str, **extra: Any) -> Dict[str, Any]:
    body: Dict[str, Any] = {"code": code, "message": message}
    body.update(extra)
    return {"success": False, "error": body}


# ------------------------------------------------------- deterministic source filler

_FILLER_LINES = [
    "The Housing Stability Office keeps a written record of each determination.",
    "An application is numbered in the order it arrives at the front desk.",
    "A tenant may request a copy of the record at any time during business hours.",
    "Staff review each file in the order the file was received.",
    "The notice is sent by mail and, when the tenant agrees, by electronic message.",
    "A landlord must keep the signed receipt for a period of three years.",
    "Each page of the form must be completed before the form is submitted.",
    "The office publishes its weekly schedule on the public notice board.",
    "A tenant who moves within the district must report the new address.",
    "The district office verifies the address against the property register.",
    "Staff answer questions at the counter from nine in the morning until four.",
    "The office keeps paper files in locked cabinets in the records room.",
    "A request for a hearing is filed with the hearing clerk, not the case worker.",
    "The office does not accept a filing that is missing a signature.",
    "A tenant may bring an advocate or a family member to a meeting.",
    "The office sends a written acknowledgement within three working days.",
    "Records are filed by case number and by the date of the filing.",
    "A case worker records each contact in the case log on the same day.",
    "The office reviews its public notices every quarter of the calendar year.",
    "Interpreters are available on request at no cost to the tenant.",
    "The office posts the annual summary in the lobby and on its website.",
    "A tenant may ask the office to correct a spelling error in a name.",
    "The office stores archived files in the basement records room.",
    "The office calculates each allowance from the published rate table.",
]

_FIXTURE_LINES: Dict[str, Dict[int, str]] = {
    "TRH-2026.1|r7": {
        1195: "(c) Emergency Closure Relocation Payment.",
        1196: "A household displaced by a documented emergency closure of its",
        1197: "primary residence is eligible for a relocation payment under",
        1198: "category RELOC-EMERG when the Housing Stability Office confirms",
        1199: "the closure and the household's income is at or below 80 percent",
        1200: "of area median income. The payment must be issued within",
        1201: "ten business days after the relocation agreement is signed.",
    },
    "TRH-2024.2|r4": {
        1189: "(c) Temporary Emergency Closure Relocation Payment.",
        1190: "A household displaced by an emergency closure may receive a",
        1191: "temporary relocation payment under category RELOC-TEMP if the",
        1192: "Housing Stability Office confirms the closure. The payment",
        1193: "is discretionary and is limited to three months of interim",
        1194: "lodging. An appeal must be filed under RELOC-APPEAL within",
        1195: "five business days.",
    },
}


# --------------------------------------------------------------------------- models


class Document(BaseModel):
    document_id: str = Field(description="Stable document identifier, for example TRH-HANDBOOK")
    corpus_id: str = Field(description="Corpus the document belongs to, TRH")
    title: str = Field(description="Human readable document title")
    language: str = Field(default="en", description="Language tag of the canonical text")
    page_size: int = Field(default=PAGE_SIZE, ge=1, description="Lines per archive page")


class Edition(BaseModel):
    edition_id: str = Field(description="Edition identifier, for example TRH-2026.1")
    revision_id: str = Field(description="Revision identifier inside the edition, for example r7")
    corpus_id: str = Field(default="TRH", description="Corpus the edition belongs to")
    document_id: str = Field(default="TRH-HANDBOOK", description="Document the edition renders")
    edition_status: Literal["current", "superseded", "draft"] = Field(description="Lifecycle status of the edition")
    effective_from: str = Field(description="First calendar date the edition is in force, YYYY-MM-DD")
    effective_to: Optional[str] = Field(default=None, description="Last date in force, YYYY-MM-DD, or null when open-ended")
    line_count: int = Field(ge=1, description="Number of canonical source lines")
    page_count: int = Field(ge=1, description="Number of 1-based pages, ceil(line_count/page_size)")
    page_size: int = Field(default=PAGE_SIZE, ge=1, description="Lines per page")
    content_digest: str = Field(default="", description="Lowercase 64-hex SHA-256 over all canonical lines of this revision")

    @field_validator("content_digest")
    @classmethod
    def _digest_shape(cls, value: str) -> str:
        if value and not _HEX64.match(value):
            raise ValueError("content_digest must be a lowercase 64-character SHA-256 hex string")
        return value

    @model_validator(mode="after")
    def _page_consistency(self) -> "Edition":
        expected = math.ceil(self.line_count / self.page_size)
        if self.page_count != expected:
            raise ValueError(
                "editions/%s/page_count: %d does not match ceil(line_count/page_size) = %d"
                % (self.edition_id, self.page_count, expected)
            )
        return self


class Line(BaseModel):
    edition_id: str = Field(description="Edition holding the line")
    revision_id: str = Field(description="Revision holding the line")
    line_number: int = Field(ge=1, description="1-based line number inside the edition")
    text: str = Field(description="Canonical text of the line with no line-feed characters")

    @field_validator("text")
    @classmethod
    def _single_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("canonical source line text must not contain line-feed or carriage-return characters")
        return value


class Passage(BaseModel):
    passage_id: str = Field(description="Stable passage identifier")
    edition_id: str = Field(description="Edition the passage is annotated in")
    revision_id: str = Field(description="Revision the passage is annotated in")
    corpus_id: str = Field(default="TRH", description="Corpus of the passage")
    document_id: str = Field(default="TRH-HANDBOOK", description="Document of the passage")
    topic_code: Literal["RELOC-EMERG", "RELOC-TEMP", "RELOC-APPEAL"] = Field(description="Closed topic vocabulary")
    line_start: int = Field(ge=1, description="1-based inclusive first line")
    line_end: int = Field(ge=1, description="1-based inclusive last line")
    page_start: int = Field(ge=1, description="1-based page holding line_start")
    page_end: int = Field(ge=1, description="1-based page holding line_end")


class IndexBuild(BaseModel):
    build_id: str = Field(description="Identifier of one index build")
    edition_id: str = Field(description="Edition that was indexed")
    revision_id: str = Field(description="Revision that was indexed")
    built_at: str = Field(description="UTC ISO 8601 timestamp of the build")
    line_count: int = Field(ge=1, description="Canonical lines indexed")
    term_count: int = Field(ge=0, description="Distinct index terms")
    posting_count: int = Field(default=0, ge=0, description="Term to line postings written")
    content_digest: str = Field(description="Whole-revision digest the build was derived from")


class IndexPosting(BaseModel):
    posting_id: str = Field(description="build_id|term key of the posting")
    build_id: str = Field(description="Index build owning the posting")
    edition_id: str = Field(description="Edition owning the posting")
    revision_id: str = Field(description="Revision owning the posting")
    term: str = Field(description="Lowercase analysed term")
    line_numbers: List[int] = Field(description="Ascending 1-based line numbers holding the term; never line text")


class CorpusPagesState(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="UTC ISO 8601 archive clock")
    documents: Dict[str, Document] = Field(default_factory=lambda: _opening_documents())
    editions: Dict[str, Edition] = Field(default_factory=lambda: _opening_editions())
    lines: Dict[str, Line] = Field(default_factory=dict, description="Canonical source lines keyed edition_id|revision_id|line_number")
    passages: Dict[str, Passage] = Field(default_factory=lambda: _opening_passages())
    index_builds: Dict[str, IndexBuild] = Field(default_factory=dict)
    postings: Dict[str, IndexPosting] = Field(default_factory=dict)
    build_seq: int = Field(default=0, ge=0, description="Sequence for index build identifiers")
    receipt_seq: int = Field(default=0, ge=0, description="Sequence for slice receipt references")


def _opening_documents() -> Dict[str, Document]:
    row = Document(
        document_id="TRH-HANDBOOK",
        corpus_id="TRH",
        title="Harborline Tenant Relocation Handbook",
        language="en",
        page_size=PAGE_SIZE,
    )
    return {row.document_id: row}


def _opening_editions() -> Dict[str, Edition]:
    rows = [
        Edition(
            edition_id="TRH-2026.1",
            revision_id="r7",
            edition_status="current",
            effective_from="2026-02-01",
            effective_to=None,
            line_count=1380,
            page_count=12,
            page_size=PAGE_SIZE,
        ),
        Edition(
            edition_id="TRH-2024.2",
            revision_id="r4",
            edition_status="superseded",
            effective_from="2024-07-01",
            effective_to="2026-01-31",
            line_count=1260,
            page_count=11,
            page_size=PAGE_SIZE,
        ),
    ]
    return {row.edition_id: row for row in rows}


def _opening_passages() -> Dict[str, Passage]:
    rows = [
        Passage(
            passage_id="PSG-TRH-2026.1-1195",
            edition_id="TRH-2026.1",
            revision_id="r7",
            topic_code="RELOC-EMERG",
            line_start=1195,
            line_end=1201,
            page_start=10,
            page_end=11,
        ),
        Passage(
            passage_id="PSG-TRH-2024.2-1189",
            edition_id="TRH-2024.2",
            revision_id="r4",
            topic_code="RELOC-TEMP",
            line_start=1189,
            line_end=1195,
            page_start=10,
            page_end=10,
        ),
    ]
    return {row.passage_id: row for row in rows}


DATABASE_SCHEMA = [Document, Edition, Line, Passage, IndexBuild, IndexPosting, CorpusPagesState]


AUTHORING_POLICY = {
    "seed": ["/documents", "/editions", "/passages"],
    "advance": [],
    "protected": [
        "/current_time",
        "/lines",
        "/index_builds",
        "/postings",
        "/build_seq",
        "/receipt_seq",
    ],
    "collections": {
        "/documents": {"key": "document_id"},
        "/editions": {"key": "edition_id"},
        "/passages": {"key": "passage_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the archive."""
    documents = after.get("documents") or {}
    editions = after.get("editions") or {}
    passages = after.get("passages") or {}
    lines = after.get("lines") or {}

    for document_id in sorted(documents):
        corpus_id = documents[document_id].get("corpus_id")
        if corpus_id != "TRH":
            raise ValueError(
                "documents/%s/corpus_id: %r is not an archived corpus; accepted: 'TRH'" % (document_id, corpus_id)
            )

    for edition_id in sorted(editions):
        row = editions[edition_id]
        if row.get("document_id") not in documents:
            raise ValueError(
                "editions/%s/document_id: %r is not an archived document; accepted: %s"
                % (edition_id, row.get("document_id"), sorted(documents))
            )
        size = row.get("page_size")
        count = row.get("line_count")
        pages = row.get("page_count")
        if not _is_int(size) or size < 1:
            raise ValueError("editions/%s/page_size: %r must be a positive integer" % (edition_id, size))
        if not _is_int(count) or count < 1:
            raise ValueError("editions/%s/line_count: %r must be a positive integer" % (edition_id, count))
        expected_pages = math.ceil(count / size)
        if pages != expected_pages:
            raise ValueError(
                "editions/%s/page_count: %r must equal ceil(%d/%d) = %d"
                % (edition_id, pages, count, size, expected_pages)
            )
        start = _parse_date(row.get("effective_from"))
        if start is None:
            raise ValueError(
                "editions/%s/effective_from: %r is not a YYYY-MM-DD calendar date"
                % (edition_id, row.get("effective_from"))
            )
        if row.get("effective_to") is not None:
            end = _parse_date(row.get("effective_to"))
            if end is None:
                raise ValueError(
                    "editions/%s/effective_to: %r is not a YYYY-MM-DD calendar date"
                    % (edition_id, row.get("effective_to"))
                )
            if end < start:
                raise ValueError(
                    "editions/%s/effective_to: %r is before effective_from %r"
                    % (edition_id, row.get("effective_to"), row.get("effective_from"))
                )

    for edition_id in sorted(before.get("editions") or {}):
        old = (before.get("editions") or {})[edition_id]
        row = editions.get(edition_id)
        if row is None:
            raise ValueError(
                "editions/%s: an archived revision cannot be removed; keep the row and change edition_status instead"
                % edition_id
            )
        for field in (
            "corpus_id",
            "document_id",
            "revision_id",
            "effective_from",
            "effective_to",
            "line_count",
            "page_count",
            "page_size",
            "content_digest",
        ):
            if old.get(field) != row.get(field):
                raise ValueError(
                    "editions/%s/%s: %r is immutable for an archived revision; accepted value %r"
                    % (edition_id, field, row.get(field), old.get(field))
                )

    for passage_id in sorted(passages):
        row = passages[passage_id]
        edition = editions.get(row.get("edition_id"))
        if edition is None:
            raise ValueError(
                "passages/%s/edition_id: %r is not an archived edition; accepted: %s"
                % (passage_id, row.get("edition_id"), sorted(editions))
            )
        if row.get("revision_id") != edition.get("revision_id"):
            raise ValueError(
                "passages/%s/revision_id: %r must match the edition revision %r"
                % (passage_id, row.get("revision_id"), edition.get("revision_id"))
            )
        line_start = row.get("line_start")
        line_end = row.get("line_end")
        count = edition.get("line_count") or 0
        if (
            not _is_int(line_start)
            or not _is_int(line_end)
            or line_start < 1
            or line_end < line_start
            or line_end > count
        ):
            raise ValueError(
                "passages/%s: line bounds %r-%r must satisfy 1 <= line_start <= line_end <= %d"
                % (passage_id, line_start, line_end, count)
            )
        size = edition.get("page_size") or PAGE_SIZE
        want_start = _page_of(line_start, size)
        want_end = _page_of(line_end, size)
        if row.get("page_start") != want_start or row.get("page_end") != want_end:
            raise ValueError(
                "passages/%s: page bounds %r-%r must be %d-%d for lines %d-%d"
                % (passage_id, row.get("page_start"), row.get("page_end"), want_start, want_end, line_start, line_end)
            )

    before_lines = before.get("lines") or {}
    for key in sorted(lines):
        row = lines[key]
        if before_lines.get(key) == row:
            continue
        edition = editions.get(row.get("edition_id"))
        if edition is None:
            raise ValueError(
                "lines/%s/edition_id: %r is not an archived edition; accepted: %s"
                % (key, row.get("edition_id"), sorted(editions))
            )
        number = row.get("line_number")
        count = edition.get("line_count") or 0
        if not _is_int(number) or not 1 <= number <= count:
            raise ValueError(
                "lines/%s/line_number: %r must be within 1..%d" % (key, number, count)
            )
        if row.get("revision_id") != edition.get("revision_id"):
            raise ValueError(
                "lines/%s/revision_id: %r must match the edition revision %r"
                % (key, row.get("revision_id"), edition.get("revision_id"))
            )
        text = row.get("text")
        if not isinstance(text, str) or "\n" in text or "\r" in text:
            raise ValueError(
                "lines/%s/text: a canonical source line is a single string with no line-feed characters" % key
            )
        if key != "%s|%s|%d" % (row.get("edition_id"), row.get("revision_id"), number):
            raise ValueError(
                "lines/%s: key must be 'edition_id|revision_id|line_number'" % key
            )


# ---------------------------------------------------------------------- environment


class CorpusPages:
    """Offline edition archive for the Harborline Tenant Relocation Handbook."""

    def __init__(self, config: dict):
        self.config = CorpusPagesState(**config)
        if not self.config.lines:
            self._materialize_lines()

    # -- materialization ---------------------------------------------------

    def _materialize_lines(self) -> None:
        pool_size = len(_FILLER_LINES)
        for edition_id in sorted(self.config.editions):
            edition = self.config.editions[edition_id]
            overrides = _FIXTURE_LINES.get("%s|%s" % (edition.edition_id, edition.revision_id), {})
            offset = 1 if edition.edition_status == "current" else 0
            texts: List[str] = []
            for number in range(1, edition.line_count + 1):
                if number in overrides:
                    text = overrides[number]
                elif number % 40 == 1:
                    text = "Section %d. Administrative Provisions" % (number // 40 + 1)
                else:
                    text = _FILLER_LINES[(number * 7 + offset) % pool_size]
                texts.append(text)
                key = _line_key(edition.edition_id, edition.revision_id, number)
                self.config.lines[key] = Line(
                    edition_id=edition.edition_id,
                    revision_id=edition.revision_id,
                    line_number=number,
                    text=text,
                )
            if not edition.content_digest:
                edition.content_digest = _sha256_hex(texts)

    # -- clock -------------------------------------------------------------

    def _now(self) -> Optional[datetime]:
        try:
            stamp = datetime.fromisoformat(str(self.config.current_time).replace("Z", "+00:00"))
        except ValueError:
            return None
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc)

    def _now_z(self) -> str:
        stamp = self._now()
        if stamp is None:
            return str(self.config.current_time)
        return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _today(self) -> str:
        stamp = self._now()
        if stamp is None:
            return str(self.config.current_time)[:10]
        return stamp.date().isoformat()

    # -- source access -----------------------------------------------------

    def _slice_lines(self, edition: Edition, first: int, last: int) -> List[Line]:
        rows: List[Line] = []
        for number in range(first, last + 1):
            row = self.config.lines.get(_line_key(edition.edition_id, edition.revision_id, number))
            if row is not None:
                rows.append(row)
        return rows

    def _edition_lines(self, edition: Edition) -> List[Line]:
        prefix = "%s|%s|" % (edition.edition_id, edition.revision_id)
        rows = [line for key, line in self.config.lines.items() if key.startswith(prefix)]
        rows.sort(key=lambda line: line.line_number)
        return rows

    def _latest_build(self, edition_id: str) -> Optional[IndexBuild]:
        builds = [build for build in self.config.index_builds.values() if build.edition_id == edition_id]
        if not builds:
            return None
        builds.sort(key=lambda build: build.build_id)
        return builds[-1]

    def _passage_for_line(self, edition: Edition, line_number: int) -> Optional[Passage]:
        matches = [
            passage
            for passage in self.config.passages.values()
            if passage.edition_id == edition.edition_id
            and passage.revision_id == edition.revision_id
            and passage.line_start <= line_number <= passage.line_end
        ]
        if not matches:
            return None
        matches.sort(key=lambda passage: (passage.line_start, passage.passage_id))
        return matches[0]

    def _term_line_numbers(self, edition: Edition, terms: List[str]) -> Dict[str, List[int]]:
        build = self._latest_build(edition.edition_id)
        if build is not None and build.revision_id == edition.revision_id:
            result: Dict[str, List[int]] = {}
            for term in terms:
                posting = self.config.postings.get("%s|%s" % (build.build_id, term))
                result[term] = list(posting.line_numbers) if posting is not None else []
            return result
        result = {term: [] for term in terms}
        for row in self._edition_lines(edition):
            tokens = set(_tokenize(row.text))
            for term in terms:
                if term in tokens:
                    result[term].append(row.line_number)
        return result

    def _current_edition(self, corpus_id: str, document_id: str) -> Optional[Edition]:
        rows = [
            edition
            for edition in self.config.editions.values()
            if edition.corpus_id == corpus_id
            and edition.document_id == document_id
            and edition.edition_status == "current"
        ]
        if not rows:
            return None
        rows.sort(key=lambda edition: edition.edition_id)
        return rows[0]

    def _within_window(self, edition: Edition, iso_date: str) -> bool:
        target = _parse_date(iso_date)
        start = _parse_date(edition.effective_from)
        end = _parse_date(edition.effective_to) if edition.effective_to else None
        if target is None or start is None:
            return False
        if target < start:
            return False
        if end is not None and target > end:
            return False
        return True

    def _edition_or_error(self, edition_id: Any) -> Any:
        if not isinstance(edition_id, str) or not edition_id.strip():
            return _error(
                "invalid_argument",
                "edition_id must be a non-blank string such as 'TRH-2026.1'",
                accepted=sorted(self.config.editions),
            )
        edition = self.config.editions.get(edition_id)
        if edition is None:
            return _error(
                "unknown_edition",
                "edition_id %r is not archived; archived editions: %s"
                % (edition_id, sorted(self.config.editions)),
                accepted=sorted(self.config.editions),
            )
        return edition

    def _bounds_or_error(self, edition: Edition, line_start: Any, line_end: Any) -> Any:
        if not _is_int(line_start) or not _is_int(line_end):
            return _error(
                "invalid_argument",
                "line_start and line_end must be integers with 1 <= line_start <= line_end",
                edition_id=edition.edition_id,
                revision_id=edition.revision_id,
                line_count=edition.line_count,
            )
        if line_start < 1 or line_end < 1 or line_start > line_end:
            return _error(
                "invalid_bounds",
                "line bounds %r-%r must satisfy 1 <= line_start <= line_end"
                % (line_start, line_end),
                edition_id=edition.edition_id,
                revision_id=edition.revision_id,
                line_count=edition.line_count,
            )
        if line_end > edition.line_count or line_start > edition.line_count:
            return _error(
                "range_not_satisfiable",
                "line bounds %d-%d are outside 1..%d for %s/%s"
                % (line_start, line_end, edition.line_count, edition.edition_id, edition.revision_id),
                edition_id=edition.edition_id,
                revision_id=edition.revision_id,
                line_count=edition.line_count,
            )
        return None

    # -- public tools ------------------------------------------------------

    @tool
    def list_editions(
        self,
        corpus_id: Optional[str] = None,
        document_id: Optional[str] = None,
        edition_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List archived editions with status, effective window, line/page facts and latest index build.

        Args:
            corpus_id: Optional corpus filter; only the archived corpus TRH is accepted.
            document_id: Optional document filter, for example TRH-HANDBOOK.
            edition_id: Optional single-edition filter, for example TRH-2026.1 or TRH-2024.2.

        Returns:
            dict with current_time, edition_count and editions, each row carrying edition_id, revision_id,
            edition_status, effective_from, effective_to, line_count, page_count, page_size, content_digest
            and latest_build (build_id, built_at, term_count, posting_count) or null.
        """
        if corpus_id is not None:
            if not isinstance(corpus_id, str) or not corpus_id.strip():
                return _error("invalid_argument", "corpus_id must be a non-blank string such as 'TRH'")
            known = sorted({document.corpus_id for document in self.config.documents.values()})
            if corpus_id not in known:
                return _error(
                    "unknown_corpus",
                    "corpus_id %r is not archived; archived corpora: %s" % (corpus_id, known),
                    accepted=known,
                )
        if document_id is not None:
            if not isinstance(document_id, str) or not document_id.strip():
                return _error("invalid_argument", "document_id must be a non-blank string such as 'TRH-HANDBOOK'")
            if document_id not in self.config.documents:
                return _error(
                    "unknown_document",
                    "document_id %r is not archived; archived documents: %s"
                    % (document_id, sorted(self.config.documents)),
                    accepted=sorted(self.config.documents),
                )
        if edition_id is not None:
            resolved = self._edition_or_error(edition_id)
            if isinstance(resolved, dict):
                return resolved
        rows: List[Dict[str, Any]] = []
        ordered = sorted(
            self.config.editions.values(),
            key=lambda edition: (_STATUS_RANK[edition.edition_status], edition.edition_id),
        )
        for edition in ordered:
            if corpus_id is not None and edition.corpus_id != corpus_id:
                continue
            if document_id is not None and edition.document_id != document_id:
                continue
            if edition_id is not None and edition.edition_id != edition_id:
                continue
            build = self._latest_build(edition.edition_id)
            rows.append(
                {
                    "corpus_id": edition.corpus_id,
                    "document_id": edition.document_id,
                    "edition_id": edition.edition_id,
                    "revision_id": edition.revision_id,
                    "edition_status": edition.edition_status,
                    "effective_from": edition.effective_from,
                    "effective_to": edition.effective_to,
                    "line_count": edition.line_count,
                    "page_count": edition.page_count,
                    "page_size": edition.page_size,
                    "content_digest": edition.content_digest or None,
                    "is_current": edition.edition_status == "current",
                    "latest_build": None
                    if build is None
                    else {
                        "build_id": build.build_id,
                        "revision_id": build.revision_id,
                        "built_at": build.built_at,
                        "line_count": build.line_count,
                        "term_count": build.term_count,
                        "posting_count": build.posting_count,
                        "content_digest": build.content_digest,
                    },
                }
            )
        return {
            "success": True,
            "current_time": self._now_z(),
            "today": self._today(),
            "corpus_id": corpus_id,
            "document_id": document_id,
            "edition_count": len(rows),
            "editions": rows,
        }

    @tool
    def rebuild_index(self, edition_id: str) -> Dict[str, Any]:
        """Rebuild the term index of one archived edition from its canonical source lines.

        Args:
            edition_id: Edition to reindex, for example TRH-2026.1; it must already be archived and its
                canonical lines must still hash to the archived revision digest.

        Returns:
            dict with build_id, edition_id, revision_id, built_at, line_count, term_count, posting_count and
            content_digest; revision_id and content_digest are unchanged by a rebuild, only build_id moves.
        """
        resolved = self._edition_or_error(edition_id)
        if isinstance(resolved, dict):
            return resolved
        edition = resolved
        rows = self._edition_lines(edition)
        if len(rows) != edition.line_count:
            return _error(
                "content_mismatch",
                "edition %s/%s holds %d canonical lines but line_count is %d; restore the source lines before rebuilding"
                % (edition.edition_id, edition.revision_id, len(rows), edition.line_count),
                edition_id=edition.edition_id,
                revision_id=edition.revision_id,
                expected_line_count=edition.line_count,
                actual_line_count=len(rows),
            )
        texts = [row.text for row in rows]
        digest = _sha256_hex(texts)
        if edition.content_digest and edition.content_digest != digest:
            return _error(
                "content_mismatch",
                "source lines of %s/%s hash to %s but the archived revision digest is %s; the source text changed so the index was not rebuilt"
                % (edition.edition_id, edition.revision_id, digest, edition.content_digest),
                edition_id=edition.edition_id,
                revision_id=edition.revision_id,
                archived_digest=edition.content_digest,
                computed_digest=digest,
            )
        postings: Dict[str, List[int]] = {}
        for row in rows:
            for term in sorted(set(_tokenize(row.text))):
                postings.setdefault(term, []).append(row.line_number)
        previous_ids = sorted(
            build.build_id for build in self.config.index_builds.values() if build.edition_id == edition.edition_id
        )
        taken = set(self.config.index_builds)
        seq = self.config.build_seq
        build_id = ""
        while True:
            seq += 1
            build_id = "IDX-%s-%04d" % (edition.edition_id, seq)
            if build_id not in taken:
                break
        built_at = self._now_z()
        new_postings: Dict[str, IndexPosting] = {}
        for term in sorted(postings):
            posting_id = "%s|%s" % (build_id, term)
            new_postings[posting_id] = IndexPosting(
                posting_id=posting_id,
                build_id=build_id,
                edition_id=edition.edition_id,
                revision_id=edition.revision_id,
                term=term,
                line_numbers=list(postings[term]),
            )
        build = IndexBuild(
            build_id=build_id,
            edition_id=edition.edition_id,
            revision_id=edition.revision_id,
            built_at=built_at,
            line_count=len(rows),
            term_count=len(postings),
            posting_count=sum(len(numbers) for numbers in postings.values()),
            content_digest=digest,
        )
        for old_id in previous_ids:
            self.config.index_builds.pop(old_id, None)
        if previous_ids:
            stale = [
                key
                for key in self.config.postings
                if any(key.startswith(old_id + "|") for old_id in previous_ids)
            ]
            for key in stale:
                del self.config.postings[key]
        self.config.postings.update(new_postings)
        self.config.index_builds[build_id] = build
        self.config.build_seq = seq
        if not edition.content_digest:
            edition.content_digest = digest
        return {
            "success": True,
            "build_id": build_id,
            "previous_build_id": previous_ids[-1] if previous_ids else None,
            "corpus_id": edition.corpus_id,
            "document_id": edition.document_id,
            "edition_id": edition.edition_id,
            "revision_id": edition.revision_id,
            "built_at": built_at,
            "line_count": build.line_count,
            "term_count": build.term_count,
            "posting_count": build.posting_count,
            "content_digest": build.content_digest,
            "edition_status": edition.edition_status,
        }

    @tool
    def read_page(
        self,
        edition_id: str,
        page_number: Optional[int] = None,
        line_start: Optional[int] = None,
        line_end: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read one bounded archive page or line span, never more than 120 lines per call.

        Args:
            edition_id: Edition to read, for example TRH-2026.1 or the superseded TRH-2024.2.
            page_number: 1-based page number; page p covers lines (p-1)*120+1 .. min(p*120, line_count). It may not
                be combined with line_start or line_end; such a mixed request is refused.
            line_start: Alternative 1-based first line of a span; pass the previous next_offset here to continue.
            line_end: Optional 1-based inclusive last line of the span; it must be <= the edition line_count,
                and a span longer than 120 lines is cut at 120 lines with truncated true. It is only valid together
                with line_start, never with page_number.

        Returns:
            dict with edition_id, revision_id, document_id, page_number, line_start, line_end, line_count,
            edition_line_count, lines (line_number and text), next_offset and truncated; pass next_offset as
            line_start while truncated is true.
        """
        resolved = self._edition_or_error(edition_id)
        if isinstance(resolved, dict):
            return resolved
        edition = resolved
        if page_number is not None and (line_start is not None or line_end is not None):
            return _error(
                "invalid_argument",
                "provide either page_number or a line_start/line_end span, never both; page_number combined with a line bound is refused",
                edition_id=edition.edition_id,
                revision_id=edition.revision_id,
            )
        if page_number is None and line_start is None:
            return _error(
                "invalid_argument",
                "provide page_number, or line_start (and optional line_end) for a bounded line span",
            )
        truncated = False
        if page_number is not None:
            if not _is_int(page_number):
                return _error("invalid_argument", "page_number must be an integer")
            if page_number < 1 or page_number > edition.page_count:
                return _error(
                    "range_not_satisfiable",
                    "page_number %d is outside 1..%d for %s/%s"
                    % (page_number, edition.page_count, edition.edition_id, edition.revision_id),
                    edition_id=edition.edition_id,
                    revision_id=edition.revision_id,
                    page_count=edition.page_count,
                )
            first = (page_number - 1) * edition.page_size + 1
            last = min(page_number * edition.page_size, edition.line_count)
            requested_end = last
        else:
            if not _is_int(line_start):
                return _error("invalid_argument", "line_start must be an integer >= 1")
            if line_start < 1:
                return _error(
                    "invalid_bounds",
                    "line_start %d must be >= 1" % line_start,
                    edition_id=edition.edition_id,
                    line_count=edition.line_count,
                )
            requested_end = edition.line_count if line_end is None else line_end
            if not _is_int(requested_end):
                return _error("invalid_argument", "line_end must be an integer >= line_start")
            if requested_end < line_start:
                return _error(
                    "invalid_bounds",
                    "line_end %d must be >= line_start %d" % (requested_end, line_start),
                    edition_id=edition.edition_id,
                    line_count=edition.line_count,
                )
            if line_start > edition.line_count or requested_end > edition.line_count:
                return _error(
                    "range_not_satisfiable",
                    "line bounds %d-%d are outside 1..%d for %s/%s"
                    % (line_start, requested_end, edition.line_count, edition.edition_id, edition.revision_id),
                    edition_id=edition.edition_id,
                    revision_id=edition.revision_id,
                    line_count=edition.line_count,
                )
            first = line_start
            last = min(requested_end, line_start + edition.page_size - 1)
            truncated = last < requested_end
        rows = self._slice_lines(edition, first, last)
        return {
            "success": True,
            "corpus_id": edition.corpus_id,
            "document_id": edition.document_id,
            "edition_id": edition.edition_id,
            "revision_id": edition.revision_id,
            "page_number": _page_of(first, edition.page_size),
            "line_start": first,
            "line_end": last,
            "line_count": len(rows),
            "edition_line_count": edition.line_count,
            "page_size": edition.page_size,
            "lines": [{"line_number": row.line_number, "text": row.text} for row in rows],
            "next_offset": (last + 1) if truncated else None,
            "truncated": truncated,
        }

    @tool
    def search_archive(
        self,
        query_text: str,
        edition_scope: Optional[str] = None,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Search archived text for lines containing every query term, two matches per page.

        Args:
            query_text: Case-insensitive whole-word search terms; a line matches only when it contains all of
                them, for example "emergency closure relocation payment". A hit inside an annotated section is
                reported at that section bounds, so a match may span two pages.
            edition_scope: Optional edition_id such as TRH-2026.1, or "all" (the default when omitted) to search
                every archived edition including superseded ones.
            offset: 0-based count of already delivered matches, normally the previous next_offset.

        Returns:
            dict with query_text, edition_scope, match_count (total matches in scope), returned_count, matches
            (corpus_id, edition_id, revision_id, document_id, line_start, line_end, page_number, page_start,
            page_end, topic_code), offset, next_offset and truncated. Zero matches is an empty list, not an error.
        """
        if not isinstance(query_text, str) or not query_text.strip():
            return _error(
                "invalid_argument",
                "query_text must be a non-blank string such as 'emergency closure relocation payment'",
            )
        terms: List[str] = []
        for token in _tokenize(query_text):
            if token not in terms:
                terms.append(token)
        if not terms:
            return _error("invalid_argument", "query_text must contain at least one searchable word")
        if not _is_int(offset) or offset < 0:
            return _error("invalid_argument", "offset must be an integer >= 0")
        scope = "all" if edition_scope is None else edition_scope
        if not isinstance(scope, str) or not scope.strip():
            return _error(
                "invalid_argument",
                "edition_scope must be an archived edition_id such as 'TRH-2026.1' or 'all'",
            )
        if scope == "all":
            editions = sorted(
                self.config.editions.values(),
                key=lambda edition: (_STATUS_RANK[edition.edition_status], edition.edition_id),
            )
        else:
            edition = self.config.editions.get(scope)
            if edition is None:
                return _error(
                    "unknown_scope",
                    "edition_scope %r is not an archived edition and is not 'all'; archived editions: %s"
                    % (scope, sorted(self.config.editions)),
                    accepted=sorted(self.config.editions) + ["all"],
                )
            editions = [edition]
        matches: List[Dict[str, Any]] = []
        for edition in editions:
            term_lines = self._term_line_numbers(edition, terms)
            candidate_sets = [set(term_lines[term]) for term in terms]
            hits = sorted(set.intersection(*candidate_sets)) if candidate_sets else []
            seen: List[Any] = []
            edition_matches: List[Dict[str, Any]] = []
            for line_number in hits:
                passage = self._passage_for_line(edition, line_number)
                if passage is not None:
                    line_start = passage.line_start
                    line_end = passage.line_end
                    page_start = passage.page_start
                    page_end = passage.page_end
                    topic_code: Optional[str] = passage.topic_code
                    passage_id: Optional[str] = passage.passage_id
                else:
                    line_start = line_number
                    line_end = line_number
                    page_start = _page_of(line_number, edition.page_size)
                    page_end = page_start
                    topic_code = None
                    passage_id = None
                marker = (line_start, line_end)
                if marker in seen:
                    continue
                seen.append(marker)
                edition_matches.append(
                    {
                        "corpus_id": edition.corpus_id,
                        "document_id": edition.document_id,
                        "edition_id": edition.edition_id,
                        "revision_id": edition.revision_id,
                        "edition_status": edition.edition_status,
                        "passage_id": passage_id,
                        "topic_code": topic_code,
                        "line_start": line_start,
                        "line_end": line_end,
                        "page_number": _page_of(line_start, edition.page_size),
                        "page_start": page_start,
                        "page_end": page_end,
                    }
                )
            edition_matches.sort(key=lambda row: (row["line_start"], row["line_end"]))
            matches.extend(edition_matches)
        total = len(matches)
        page = matches[offset:offset + SEARCH_PAGE_SIZE]
        truncated = offset + SEARCH_PAGE_SIZE < total
        return {
            "success": True,
            "query_text": query_text,
            "terms": terms,
            "edition_scope": scope,
            "match_count": total,
            "returned_count": len(page),
            "matches": page,
            "offset": offset,
            "next_offset": (offset + SEARCH_PAGE_SIZE) if truncated else None,
            "truncated": truncated,
        }

    @tool
    def read_slice(
        self,
        edition_id: str,
        document_id: str,
        line_start: int,
        line_end: int,
        expected_revision_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Issue an exact-slice receipt for one archive line range, capped at 120 lines per call.

        Args:
            edition_id: Archived edition holding the slice, for example TRH-2026.1 or the superseded TRH-2024.2.
            document_id: Document the caller expects, normally TRH-HANDBOOK; it must be the edition document.
            line_start: 1-based inclusive first line; it must be >= 1 and <= line_end.
            line_end: 1-based inclusive last line; it must be <= the edition line_count.
            expected_revision_id: Optional guard such as r7; the read is refused when the edition is on another
                revision, so a caller cannot silently cite a rebuilt revision.

        Returns:
            A receipt with receipt_ref, corpus_id, edition_id, revision_id, document_id, line_start, line_end,
            page_start, page_end, effective_from, effective_to, text (source lines joined by one line-feed),
            digest, read_at, truncated and next_offset. A range over 120 lines returns the first 120 lines with
            truncated true, next_offset and receipt_ref and digest null; nothing is issued for a partial slice.
        """
        resolved = self._edition_or_error(edition_id)
        if isinstance(resolved, dict):
            return resolved
        edition = resolved
        if not isinstance(document_id, str) or not document_id.strip():
            return _error("invalid_argument", "document_id must be a non-blank string such as 'TRH-HANDBOOK'")
        document = self.config.documents.get(document_id)
        if document is None:
            return _error(
                "unknown_document",
                "document_id %r is not archived; archived documents: %s"
                % (document_id, sorted(self.config.documents)),
                accepted=sorted(self.config.documents),
            )
        if document.document_id != edition.document_id:
            return _error(
                "unknown_document",
                "document_id %r does not match edition %r which belongs to document %r"
                % (document_id, edition.edition_id, edition.document_id),
                accepted=[edition.document_id],
            )
        if expected_revision_id is not None:
            if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
                return _error("invalid_argument", "expected_revision_id must be a non-blank string such as 'r7'")
            if expected_revision_id != edition.revision_id:
                return _error(
                    "revision_mismatch",
                    "edition %s is on revision %r, not the expected %r; re-read the edition before citing it"
                    % (edition.edition_id, edition.revision_id, expected_revision_id),
                    edition_id=edition.edition_id,
                    revision_id=edition.revision_id,
                )
        failed = self._bounds_or_error(edition, line_start, line_end)
        if failed is not None:
            return failed
        span = line_end - line_start + 1
        if span > edition.page_size:
            last = line_start + edition.page_size - 1
            rows = self._slice_lines(edition, line_start, last)
            return {
                "success": True,
                "partial": True,
                "receipt_ref": None,
                "digest": None,
                "corpus_id": edition.corpus_id,
                "edition_id": edition.edition_id,
                "revision_id": edition.revision_id,
                "document_id": edition.document_id,
                "line_start": line_start,
                "line_end": line_end,
                "delivered_line_start": line_start,
                "delivered_line_end": last,
                "line_count": len(rows),
                "page_start": _page_of(line_start, edition.page_size),
                "page_end": _page_of(last, edition.page_size),
                "effective_from": edition.effective_from,
                "effective_to": edition.effective_to,
                "text": "\n".join(row.text for row in rows),
                "read_at": self._now_z(),
                "next_offset": last + 1,
                "truncated": True,
                "message": "requested %d lines; the first %d were delivered and no receipt was issued. Request lines %d-%d or follow next_offset."
                % (span, len(rows), line_start, last),
            }
        rows = self._slice_lines(edition, line_start, line_end)
        texts = [row.text for row in rows]
        self.config.receipt_seq += 1
        receipt_ref = "RCPT-%06d" % self.config.receipt_seq
        return {
            "success": True,
            "partial": False,
            "receipt_ref": receipt_ref,
            "corpus_id": edition.corpus_id,
            "edition_id": edition.edition_id,
            "revision_id": edition.revision_id,
            "document_id": edition.document_id,
            "line_start": line_start,
            "line_end": line_end,
            "delivered_line_start": line_start,
            "delivered_line_end": line_end,
            "line_count": len(rows),
            "page_start": _page_of(line_start, edition.page_size),
            "page_end": _page_of(line_end, edition.page_size),
            "effective_from": edition.effective_from,
            "effective_to": edition.effective_to,
            "text": "\n".join(texts),
            "digest": _sha256_hex(texts),
            "read_at": self._now_z(),
            "next_offset": None,
            "truncated": False,
        }

    @tool
    def verify_slice(
        self,
        edition_id: str,
        revision_id: str,
        line_start: int,
        line_end: int,
        digest: str,
        evaluation_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Recompute a slice digest from current source lines and compare it with a supplied digest.

        Args:
            edition_id: Archived edition to check, for example TRH-2026.1 or the superseded TRH-2024.2.
            revision_id: Revision the caller's receipt names, for example r7; it is only compared, a mismatch is
                reported as revision_matches false rather than refused.
            line_start: 1-based inclusive first line of the checked slice.
            line_end: 1-based inclusive last line of the checked slice; it must be <= the edition line_count.
            digest: Lowercase 64-hex SHA-256 the caller received; it is compared only, never stored.
            evaluation_date: Optional YYYY-MM-DD date tested against the edition effective window; defaults to
                today's date taken from the archive clock.

        Returns:
            dict with supplied_digest, recomputed_digest, digest_matches, revision_matches, archive_current_revision,
            edition_status, effective_from, effective_to, evaluation_date, within_effective_window_for_date and
            checked_at; nothing is written and no receipt is consumed.
        """
        resolved = self._edition_or_error(edition_id)
        if isinstance(resolved, dict):
            return resolved
        edition = resolved
        if not isinstance(revision_id, str) or not revision_id.strip():
            return _error("invalid_argument", "revision_id must be a non-blank string such as 'r7'")
        if not isinstance(digest, str) or not _HEX64_ANY.match(digest.strip()):
            return _error(
                "invalid_digest",
                "digest must be the 64-character SHA-256 hex string the archive returned, for example a lowercase 64-hex value",
                edition_id=edition.edition_id,
                revision_id=edition.revision_id,
            )
        supplied = digest.strip().lower()
        failed = self._bounds_or_error(edition, line_start, line_end)
        if failed is not None:
            return failed
        if evaluation_date is None:
            eval_date = self._today()
        else:
            parsed = _parse_date(evaluation_date)
            if parsed is None:
                return _error(
                    "invalid_argument",
                    "evaluation_date must be a YYYY-MM-DD calendar date such as '2026-07-20'",
                    edition_id=edition.edition_id,
                )
            eval_date = evaluation_date
        rows = self._slice_lines(edition, line_start, line_end)
        recomputed = _sha256_hex([row.text for row in rows])
        current = self._current_edition(edition.corpus_id, edition.document_id)
        return {
            "success": True,
            "corpus_id": edition.corpus_id,
            "document_id": edition.document_id,
            "edition_id": edition.edition_id,
            "revision_id": edition.revision_id,
            "line_start": line_start,
            "line_end": line_end,
            "page_start": _page_of(line_start, edition.page_size),
            "page_end": _page_of(line_end, edition.page_size),
            "supplied_digest": supplied,
            "recomputed_digest": recomputed,
            "digest_matches": recomputed == supplied,
            "revision_matches": revision_id == edition.revision_id,
            "archive_current_revision": None if current is None else current.revision_id,
            "archive_current_edition": None if current is None else current.edition_id,
            "edition_status": edition.edition_status,
            "effective_from": edition.effective_from,
            "effective_to": edition.effective_to,
            "evaluation_date": eval_date,
            "within_effective_window_for_date": self._within_window(edition, eval_date),
            "checked_at": self._now_z(),
        }


TOOL_CLASS = CorpusPages
