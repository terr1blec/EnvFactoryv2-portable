"""ErrataDesk — the corrections librarian's register at Marston Library.

Tracks DOIs, ISBNs and study registration identifiers supplied by peer desks,
records post-publication notices and supersession relations, and issues
immutable per-identifier standing reads.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------
# Reference catalogs (closed vocabularies)
# --------------------------------------------------------------------------

SCHEMES = ["doi", "isbn", "study_registration"]

OWNING_DESKS = ["ScholarIndex", "TitleIndex", "StudyRegistry"]

NOTICE_TYPE_STANDING: Dict[str, str] = {
    "correction": "corrected",
    "corrigendum": "corrected",
    "erratum": "corrected",
    "addendum": "corrected",
    "clarification": "corrected",
    "expression_of_concern": "concern",
    "retraction": "retracted",
    "removal": "removed",
    "withdrawal": "withdrawn",
    "reinstatement": "reinstated",
}

CORRECTION_TYPES = [
    "correction",
    "corrigendum",
    "erratum",
    "addendum",
    "clarification",
]
TERMINAL_TYPES = ["retraction", "removal", "withdrawal"]
STATEMENT_REQUIRED_TYPES = [
    "expression_of_concern",
    "retraction",
    "removal",
    "withdrawal",
]

REASON_CODES = [
    "fabrication_of_data",
    "falsification_of_data",
    "plagiarism",
    "duplicate_publication",
    "duplicate_image",
    "error_in_analysis",
    "error_in_data",
    "error_in_text",
    "concern_about_results",
    "ethical_violation_by_author",
    "publisher_or_journal_error",
    "withdrawn_by_author",
    "prior_notice_upgraded",
    "investigation_concluded_no_misconduct",
]

RELATION_SCHEMES: Dict[str, tuple] = {
    "preprint_superseded_by_version_of_record": ("doi", "doi"),
    "corrected_and_republished_as": ("doi", "doi"),
    "replaced_by_new_edition": ("isbn", "isbn"),
    "superseded_results_posting": ("study_registration", "study_registration"),
}

CORRECTED_FACT_FIELD_CODES = [
    "publication_year",
    "author_order",
    "author_name",
    "title",
    "page_range",
    "publisher",
    "sponsor",
    "registration_date",
]

STANDING_CODES = [
    "current",
    "corrected",
    "concern",
    "retracted",
    "removed",
    "withdrawn",
    "superseded",
    "reinstated",
]

STANDING_BEHAVIOUR: Dict[str, dict] = {
    "current": {"reliance_permitted": True, "template": None},
    "corrected": {
        "reliance_permitted": True,
        "template": "Corrected, effective {effective_date}.",
    },
    "concern": {
        "reliance_permitted": True,
        "template": (
            "Expression of concern, effective {effective_date}; "
            "re-verify before reliance."
        ),
    },
    "retracted": {
        "reliance_permitted": False,
        "template": "Retracted, effective {effective_date}.",
    },
    "removed": {
        "reliance_permitted": False,
        "template": "Removed, effective {effective_date}.",
    },
    "withdrawn": {
        "reliance_permitted": False,
        "template": "Withdrawn, effective {effective_date}.",
    },
    "superseded": {
        "reliance_permitted": False,
        "template": "Superseded, effective {effective_date}; cite {cite_instead}.",
    },
    "reinstated": {
        "reliance_permitted": True,
        "template": (
            "Reinstated, effective {effective_date}; earlier retraction "
            "effective {terminal_effective_date}."
        ),
    },
}

NOTICE_STATUSES = ["active", "corrected", "withdrawn"]
IDENTIFIER_STATUSES = ["active", "retired"]
READ_STATUSES = ["active", "void"]
RELATION_STATUSES = ["active", "withdrawn"]

RETIREMENT_REASON_CODES = [
    "recorded_in_error",
    "duplicate_watch_entry",
    "identifier_retired_by_owning_desk",
]
NOTICE_WITHDRAWAL_REASON_CODES = [
    "recorded_in_error",
    "never_issued",
    "duplicate_notice",
]
RELATION_WITHDRAWAL_REASON_CODES = [
    "recorded_in_error",
    "never_asserted",
    "duplicate_relation",
]
VOID_REASON_CODES = ["wrong_identifier_set", "wrong_as_of"]

ASSERTED_BY = ["publisher", "registry", "library"]

EVENT_TYPES = [
    "identifier_tracked",
    "identifier_retired",
    "notice_recorded",
    "notice_corrected",
    "notice_withdrawn",
    "supersession_recorded",
    "supersession_withdrawn",
    "standing_reported",
    "standing_voided",
]

WATCH_CURRENCY_AS_OF = "2026-07-17"
TIME_ZONE = "America/Chicago"
# America/Chicago is CDT (UTC-5) on the shared opening date.
LOCAL_OFFSET = timedelta(hours=-5)


# --------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------


class CorrectedFact(BaseModel):
    field_code: str = Field(description="Closed catalog field code.")
    value_as_stated_before: str = Field(description="Value the notice quotes as before.")
    value_as_corrected: str = Field(description="Value the notice states as corrected.")


class NoticeCorrection(BaseModel):
    corrected_at: str = Field(description="Instant of the append-only repair.")
    field: str = Field(description="Field repaired.")
    previous_value: str = Field(description="Value before the repair.")
    new_value: str = Field(description="Value after the repair.")


class TrackedIdentifier(BaseModel):
    identifier_id: str = Field(description="Local watch key, e.g. TID-0001.")
    scheme: Literal["doi", "isbn", "study_registration"] = Field(
        description="doi, isbn or study_registration."
    )
    value: str = Field(description="Normalized identifier value.")
    owning_desk: Literal["ScholarIndex", "TitleIndex", "StudyRegistry"] = Field(
        description="Desk that owns this identifier."
    )
    source_reference: Optional[str] = Field(
        default=None, description="Opaque peer reference, echoed as supplied."
    )
    label_as_held: Optional[str] = Field(
        default=None, description="Citation or title string for operator recognition."
    )
    request_ref: Optional[str] = Field(
        default=None, description="Opaque case key, echoed as supplied."
    )
    status: Literal["active", "retired"] = Field(
        default="active", description="active or retired."
    )
    reactivation_justification: Optional[str] = Field(
        default=None, description="Note justifying a fresh watch entry."
    )
    retirement_reason_code: Optional[
        Literal[
            "recorded_in_error",
            "duplicate_watch_entry",
            "identifier_retired_by_owning_desk",
        ]
    ] = Field(default=None)
    retirement_note: Optional[str] = Field(default=None)
    retired_at: Optional[str] = Field(default=None)
    tracked_at: str = Field(description="Instant the watch entry was created.")
    last_updated_at: str = Field(description="Instant of the last touch.")


class CorrectionNotice(BaseModel):
    notice_ref: str = Field(description="Minted opaque notice key, e.g. ERN-2026-0001.")
    identifier_id: str = Field(description="Affected watch entry; immutable.")
    scheme: Literal["doi", "isbn", "study_registration"] = Field(
        description="Echo of the affected identifier's scheme."
    )
    value: str = Field(description="Echo of the affected identifier's value.")
    notice_type: Literal[
        "correction",
        "corrigendum",
        "erratum",
        "addendum",
        "clarification",
        "expression_of_concern",
        "retraction",
        "removal",
        "withdrawal",
        "reinstatement",
    ] = Field(description="Closed notice-type vocabulary member.")
    notice_date: str = Field(description="Date stated on the notice, YYYY-MM-DD.")
    effective_date: str = Field(description="Local date standing changes, YYYY-MM-DD.")
    effective_date_basis: Literal[
        "as_stated", "notice_date_default", "corrected"
    ] = Field(
        default="notice_date_default",
        description="as_stated, notice_date_default or corrected.",
    )
    issuer: str = Field(description="Issuer named on the notice.")
    notice_identifier: Optional[str] = Field(
        default=None, description="The notice's own identifier, distinct from the subject."
    )
    reason_code: Literal[
        "fabrication_of_data",
        "falsification_of_data",
        "plagiarism",
        "duplicate_publication",
        "duplicate_image",
        "error_in_analysis",
        "error_in_data",
        "error_in_text",
        "concern_about_results",
        "ethical_violation_by_author",
        "publisher_or_journal_error",
        "withdrawn_by_author",
        "prior_notice_upgraded",
        "investigation_concluded_no_misconduct",
    ] = Field(description="Closed reason-code catalog member.")
    reason_statement: Optional[str] = Field(default=None)
    affected_version_label: Optional[str] = Field(default=None)
    affected_version_ref: Optional[str] = Field(default=None)
    corrected_facts: List[CorrectedFact] = Field(default_factory=list)
    source_attribution: str = Field(description="Where the librarian read the notice.")
    status: Literal["active", "corrected", "withdrawn"] = Field(
        default="active", description="active, corrected or withdrawn."
    )
    supersedes_notice_ref: Optional[str] = Field(default=None)
    superseded_by_notice_ref: Optional[str] = Field(default=None)
    withdrawal_reason_code: Optional[
        Literal["recorded_in_error", "never_issued", "duplicate_notice"]
    ] = Field(default=None)
    withdrawal_note: Optional[str] = Field(default=None)
    withdrawn_at: Optional[str] = Field(default=None)
    recorded_at: str = Field(description="Instant the notice was recorded.")
    corrections: List[NoticeCorrection] = Field(default_factory=list)


class SupersessionRelation(BaseModel):
    relation_ref: str = Field(description="Minted opaque relation key, e.g. REL-2026-0001.")
    from_identifier_id: str = Field(description="Superseded watch entry.")
    from_scheme: Literal["doi", "isbn", "study_registration"] = Field(
        description="Echo of the from identifier's scheme."
    )
    from_value: str = Field(description="Echo of the from identifier's value.")
    to_scheme: Literal["doi", "isbn", "study_registration"] = Field(
        description="Scheme of the replacing identifier."
    )
    to_value: str = Field(description="Normalized value of the replacing identifier.")
    relation_type: Literal[
        "preprint_superseded_by_version_of_record",
        "corrected_and_republished_as",
        "replaced_by_new_edition",
        "superseded_results_posting",
    ] = Field(description="Closed relation-type vocabulary member.")
    effective_date: str = Field(description="Local date the relation supersedes.")
    asserted_by: Literal["publisher", "registry", "library"] = Field(
        description="publisher, registry or library."
    )
    evidence_note: Optional[str] = Field(default=None)
    status: Literal["active", "withdrawn"] = Field(
        default="active", description="active or withdrawn."
    )
    withdrawal_reason_code: Optional[
        Literal["recorded_in_error", "never_asserted", "duplicate_relation"]
    ] = Field(default=None)
    withdrawal_note: Optional[str] = Field(default=None)
    withdrawn_at: Optional[str] = Field(default=None)
    recorded_at: str = Field(description="Instant the relation was recorded.")


class NoticeEntry(BaseModel):
    notice_ref: str
    notice_type: str
    effective_date: str
    status: str
    withdrawal_reason_code: Optional[str] = None


class StandingEntry(BaseModel):
    identifier_id: str
    scheme: Literal["doi", "isbn", "study_registration"]
    value: str
    owning_desk: Literal["ScholarIndex", "TitleIndex", "StudyRegistry"]
    standing_code: Literal[
        "current",
        "corrected",
        "concern",
        "retracted",
        "removed",
        "withdrawn",
        "superseded",
        "reinstated",
    ]
    controlling_notice_ref: Optional[str] = None
    controlling_notice_type: Optional[str] = None
    controlling_effective_date: Optional[str] = None
    reliance_permitted: bool
    required_statement: Optional[str] = None
    cite_instead: Optional[str] = None
    corrected_facts: List[CorrectedFact] = Field(default_factory=list)
    effective_notices: List[NoticeEntry] = Field(default_factory=list)
    scheduled_notices: List[NoticeEntry] = Field(default_factory=list)
    withdrawn_notices: List[NoticeEntry] = Field(default_factory=list)
    effective_relations: List[Dict[str, str]] = Field(default_factory=list)
    note: Optional[str] = None


class StandingRead(BaseModel):
    standing_ref: str = Field(description="Minted opaque read key, e.g. SR-2026-0001.")
    as_of: str = Field(description="Instant the standing was computed for.")
    request_ref: Optional[str] = Field(default=None)
    watch_currency_as_of: str = Field(description="Watch coverage horizon date.")
    checked_at: str = Field(description="Instant the read was minted.")
    status: Literal["active", "void"] = Field(
        default="active", description="active or void."
    )
    void_reason_code: Optional[
        Literal["wrong_identifier_set", "wrong_as_of"]
    ] = Field(default=None)
    void_note: Optional[str] = Field(default=None)
    replaced_by_standing_ref: Optional[str] = Field(default=None)
    entries: List[StandingEntry] = Field(default_factory=list)


class NoticeEvent(BaseModel):
    event_id: str = Field(description="Minted sequential audit key, e.g. EV-000001.")
    event_type: Literal[
        "identifier_tracked",
        "identifier_retired",
        "notice_recorded",
        "notice_corrected",
        "notice_withdrawn",
        "supersession_recorded",
        "supersession_withdrawn",
        "standing_reported",
        "standing_voided",
    ] = Field(description="Closed event-type vocabulary member.")
    occurred_at: str = Field(description="Desk clock instant of the action.")
    identifier_id: Optional[str] = Field(default=None)
    notice_ref: Optional[str] = Field(default=None)
    relation_ref: Optional[str] = Field(default=None)
    standing_ref: Optional[str] = Field(default=None)
    detail: Dict[str, str] = Field(default_factory=dict)


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T15:00:00+00:00",
        description="Desk clock instant, ISO 8601 with offset.",
    )
    watch_currency_as_of: str = Field(default=WATCH_CURRENCY_AS_OF)
    identifiers: Dict[str, TrackedIdentifier] = Field(default_factory=dict)
    notices: Dict[str, CorrectionNotice] = Field(default_factory=dict)
    relations: Dict[str, SupersessionRelation] = Field(default_factory=dict)
    standing_reads: Dict[str, StandingRead] = Field(default_factory=dict)
    events: List[NoticeEvent] = Field(default_factory=list)
    identifier_seq: int = Field(default=0)
    notice_seq: int = Field(default=0)
    relation_seq: int = Field(default=0)
    standing_seq: int = Field(default=0)
    event_seq: int = Field(default=0)


# --------------------------------------------------------------------------
# Fixtures (opening world)
# --------------------------------------------------------------------------


def _fact(field_code: str, before: str, after: str) -> CorrectedFact:
    return CorrectedFact(
        field_code=field_code,
        value_as_stated_before=before,
        value_as_corrected=after,
    )


def _opening_state() -> dict:
    identifiers = {
        "TID-0001": TrackedIdentifier(
            identifier_id="TID-0001",
            scheme="doi",
            value="10.5555/j.ash.2019.0042",
            owning_desk="ScholarIndex",
            source_reference="article_id: A-20260706-01",
            label_as_held="Okafor & Lindqvist 2019, J Ash Studies",
            tracked_at="2026-07-06T16:20:00+00:00",
            last_updated_at="2026-07-06T16:35:00+00:00",
        ),
        "TID-0002": TrackedIdentifier(
            identifier_id="TID-0002",
            scheme="doi",
            value="10.5555/j.ash.2021.0117",
            owning_desk="ScholarIndex",
            source_reference="article_id: A-20260706-02",
            label_as_held="Mbeki 2021, J Ash Studies 39(4)",
            tracked_at="2026-07-06T17:05:00+00:00",
            last_updated_at="2026-07-07T14:10:00+00:00",
        ),
        "TID-0003": TrackedIdentifier(
            identifier_id="TID-0003",
            scheme="isbn",
            value="9780306406157",
            owning_desk="TitleIndex",
            source_reference="edition_id: E-20260630-11",
            label_as_held="Ashbury Handbook of Field Methods, 2nd printing",
            tracked_at="2026-07-07T15:40:00+00:00",
            last_updated_at="2026-07-07T16:02:00+00:00",
        ),
        "TID-0004": TrackedIdentifier(
            identifier_id="TID-0004",
            scheme="study_registration",
            value="NCT04210017",
            owning_desk="StudyRegistry",
            source_reference="NCT04210017",
            label_as_held="Ashbury sleep-cohort trial",
            tracked_at="2026-07-08T14:15:00+00:00",
            last_updated_at="2026-07-08T14:33:00+00:00",
        ),
        "TID-0005": TrackedIdentifier(
            identifier_id="TID-0005",
            scheme="doi",
            value="10.5555/j.ash.2020.0088",
            owning_desk="ScholarIndex",
            source_reference="article_id: A-20260709-03",
            label_as_held="Rasmussen 2020, J Ash Studies 38(1)",
            tracked_at="2026-05-29T15:10:00+00:00",
            last_updated_at="2026-06-02T15:12:00+00:00",
        ),
    }

    notices = {
        "ERN-2026-0001": CorrectionNotice(
            notice_ref="ERN-2026-0001",
            identifier_id="TID-0001",
            scheme="doi",
            value="10.5555/j.ash.2019.0042",
            notice_type="correction",
            notice_date="2024-02-05",
            effective_date="2024-02-06",
            effective_date_basis="as_stated",
            issuer="Ashbury Journal of Studies",
            reason_code="error_in_text",
            reason_statement=(
                "The publication year was printed as 2019; the corrected year is 2021."
            ),
            affected_version_label="Version of Record",
            affected_version_ref="fv: 2",
            corrected_facts=[_fact("publication_year", "2019", "2021")],
            source_attribution="publisher page, retrieved 2026-07-06",
            recorded_at="2026-07-06T16:35:00+00:00",
        ),
        "ERN-2026-0002": CorrectionNotice(
            notice_ref="ERN-2026-0002",
            identifier_id="TID-0002",
            scheme="doi",
            value="10.5555/j.ash.2021.0117",
            notice_type="expression_of_concern",
            notice_date="2025-11-12",
            effective_date="2025-11-14",
            effective_date_basis="as_stated",
            issuer="Ashbury Journal of Studies",
            reason_code="concern_about_results",
            reason_statement=(
                "The publisher has issued an expression of concern pending an "
                "institutional investigation into the reported effect sizes."
            ),
            affected_version_label="Version of Record",
            affected_version_ref="fv: 1",
            source_attribution="Crossref update-to record, retrieved 2026-07-07",
            recorded_at="2026-07-07T14:10:00+00:00",
        ),
        "ERN-2026-0003": CorrectionNotice(
            notice_ref="ERN-2026-0003",
            identifier_id="TID-0005",
            scheme="doi",
            value="10.5555/j.ash.2020.0088",
            notice_type="erratum",
            notice_date="2026-05-28",
            effective_date="2026-05-30",
            effective_date_basis="as_stated",
            issuer="Ashbury Journal of Studies",
            reason_code="error_in_text",
            reason_statement="A table heading was mislabelled in the printed issue.",
            affected_version_label="Version of Record",
            source_attribution="publisher page, retrieved 2026-05-29",
            status="withdrawn",
            withdrawal_reason_code="recorded_in_error",
            withdrawal_note=(
                "the notice belonged to a different article in the same issue"
            ),
            withdrawn_at="2026-06-02T15:12:00+00:00",
            recorded_at="2026-05-29T16:44:00+00:00",
        ),
    }

    relations = {
        "REL-2026-0001": SupersessionRelation(
            relation_ref="REL-2026-0001",
            from_identifier_id="TID-0003",
            from_scheme="isbn",
            from_value="9780306406157",
            to_scheme="isbn",
            to_value="9780306406164",
            relation_type="replaced_by_new_edition",
            effective_date="2025-09-01",
            asserted_by="publisher",
            evidence_note="publisher catalogue relation metadata",
            recorded_at="2026-07-07T16:02:00+00:00",
        ),
        "REL-2026-0002": SupersessionRelation(
            relation_ref="REL-2026-0002",
            from_identifier_id="TID-0004",
            from_scheme="study_registration",
            from_value="NCT04210017",
            to_scheme="study_registration",
            to_value="NCT04210029",
            relation_type="superseded_results_posting",
            effective_date="2026-01-12",
            asserted_by="registry",
            evidence_note="registry posting link to the superseding results record",
            recorded_at="2026-07-08T14:33:00+00:00",
        ),
    }

    events = [
        NoticeEvent(
            event_id="EV-000001",
            event_type="identifier_tracked",
            occurred_at="2026-07-06T16:20:00+00:00",
            identifier_id="TID-0001",
            detail={"scheme": "doi", "value": "10.5555/j.ash.2019.0042"},
        ),
        NoticeEvent(
            event_id="EV-000002",
            event_type="notice_recorded",
            occurred_at="2026-07-06T16:35:00+00:00",
            identifier_id="TID-0001",
            notice_ref="ERN-2026-0001",
            detail={"notice_type": "correction"},
        ),
        NoticeEvent(
            event_id="EV-000003",
            event_type="identifier_tracked",
            occurred_at="2026-07-06T17:05:00+00:00",
            identifier_id="TID-0002",
            detail={"scheme": "doi", "value": "10.5555/j.ash.2021.0117"},
        ),
        NoticeEvent(
            event_id="EV-000004",
            event_type="notice_recorded",
            occurred_at="2026-07-07T14:10:00+00:00",
            identifier_id="TID-0002",
            notice_ref="ERN-2026-0002",
            detail={"notice_type": "expression_of_concern"},
        ),
        NoticeEvent(
            event_id="EV-000005",
            event_type="identifier_tracked",
            occurred_at="2026-07-07T15:40:00+00:00",
            identifier_id="TID-0003",
            detail={"scheme": "isbn", "value": "9780306406157"},
        ),
        NoticeEvent(
            event_id="EV-000006",
            event_type="supersession_recorded",
            occurred_at="2026-07-07T16:02:00+00:00",
            identifier_id="TID-0003",
            relation_ref="REL-2026-0001",
            detail={"relation_type": "replaced_by_new_edition"},
        ),
        NoticeEvent(
            event_id="EV-000007",
            event_type="identifier_tracked",
            occurred_at="2026-07-08T14:15:00+00:00",
            identifier_id="TID-0004",
            detail={"scheme": "study_registration", "value": "NCT04210017"},
        ),
        NoticeEvent(
            event_id="EV-000008",
            event_type="supersession_recorded",
            occurred_at="2026-07-08T14:33:00+00:00",
            identifier_id="TID-0004",
            relation_ref="REL-2026-0002",
            detail={"relation_type": "superseded_results_posting"},
        ),
        NoticeEvent(
            event_id="EV-000009",
            event_type="identifier_tracked",
            occurred_at="2026-05-29T15:10:00+00:00",
            identifier_id="TID-0005",
            detail={"scheme": "doi", "value": "10.5555/j.ash.2020.0088"},
        ),
        NoticeEvent(
            event_id="EV-000010",
            event_type="notice_recorded",
            occurred_at="2026-05-29T16:44:00+00:00",
            identifier_id="TID-0005",
            notice_ref="ERN-2026-0003",
            detail={"notice_type": "erratum"},
        ),
        NoticeEvent(
            event_id="EV-000011",
            event_type="notice_withdrawn",
            occurred_at="2026-06-02T15:12:00+00:00",
            identifier_id="TID-0005",
            notice_ref="ERN-2026-0003",
            detail={"withdrawal_reason_code": "recorded_in_error"},
        ),
    ]

    return {
        "current_time": "2026-07-20T15:00:00+00:00",
        "watch_currency_as_of": WATCH_CURRENCY_AS_OF,
        "identifiers": {k: v.model_dump() for k, v in identifiers.items()},
        "notices": {k: v.model_dump() for k, v in notices.items()},
        "relations": {k: v.model_dump() for k, v in relations.items()},
        "standing_reads": {},
        "events": [e.model_dump() for e in events],
        "identifier_seq": 5,
        "notice_seq": 3,
        "relation_seq": 2,
        "standing_seq": 0,
        "event_seq": 11,
    }


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------


class ErrataDesk:
    """Corrections librarian's notice register."""

    def __init__(self, config: dict):
        merged = _opening_state()
        merged.update(config or {})
        self.config = MainModel(**merged)

    # -- helpers ---------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _local_date(self, instant: Optional[str] = None) -> str:
        parsed = _parse_instant(instant if instant is not None else self._now())
        return (parsed + LOCAL_OFFSET).date().isoformat()

    def _next_identifier_id(self) -> str:
        self.config.identifier_seq += 1
        while True:
            candidate = "TID-%04d" % self.config.identifier_seq
            if candidate not in self.config.identifiers:
                return candidate
            self.config.identifier_seq += 1

    def _next_notice_ref(self) -> str:
        year = _parse_instant(self._now()).year
        self.config.notice_seq += 1
        while True:
            candidate = "ERN-%d-%04d" % (year, self.config.notice_seq)
            if candidate not in self.config.notices:
                return candidate
            self.config.notice_seq += 1

    def _next_relation_ref(self) -> str:
        year = _parse_instant(self._now()).year
        self.config.relation_seq += 1
        while True:
            candidate = "REL-%d-%04d" % (year, self.config.relation_seq)
            if candidate not in self.config.relations:
                return candidate
            self.config.relation_seq += 1

    def _next_standing_ref(self) -> str:
        year = _parse_instant(self._now()).year
        self.config.standing_seq += 1
        while True:
            candidate = "SR-%d-%04d" % (year, self.config.standing_seq)
            if candidate not in self.config.standing_reads:
                return candidate
            self.config.standing_seq += 1

    def _record_event(
        self,
        event_type: str,
        identifier_id: Optional[str] = None,
        notice_ref: Optional[str] = None,
        relation_ref: Optional[str] = None,
        standing_ref: Optional[str] = None,
        detail: Optional[Dict[str, str]] = None,
    ) -> NoticeEvent:
        self.config.event_seq += 1
        event = NoticeEvent(
            event_id="EV-%06d" % self.config.event_seq,
            event_type=event_type,
            occurred_at=self._now(),
            identifier_id=identifier_id,
            notice_ref=notice_ref,
            relation_ref=relation_ref,
            standing_ref=standing_ref,
            detail=detail or {},
        )
        self.config.events.append(event)
        return event

    def _touch(self, identifier: TrackedIdentifier) -> None:
        identifier.last_updated_at = self._now()

    def _notices_for(self, identifier_id: str) -> List[CorrectionNotice]:
        return [
            n
            for n in self.config.notices.values()
            if n.identifier_id == identifier_id
        ]

    def _relations_for(self, identifier_id: str) -> List[SupersessionRelation]:
        return [
            r
            for r in self.config.relations.values()
            if r.from_identifier_id == identifier_id
        ]

    def _compute_standing(
        self, identifier: TrackedIdentifier, as_of: Optional[str] = None
    ) -> StandingEntry:
        """Derive the standing of one watch entry as of an instant."""
        local_date = self._local_date(as_of)
        notices = self._notices_for(identifier.identifier_id)

        in_force: List[CorrectionNotice] = []
        listed: List[CorrectionNotice] = []
        scheduled: List[NoticeEntry] = []
        withdrawn: List[NoticeEntry] = []

        for notice in notices:
            entry = NoticeEntry(
                notice_ref=notice.notice_ref,
                notice_type=notice.notice_type,
                effective_date=notice.effective_date,
                status=notice.status,
                withdrawal_reason_code=notice.withdrawal_reason_code,
            )
            if notice.status == "withdrawn":
                withdrawn.append(entry)
            elif notice.effective_date > local_date:
                scheduled.append(entry)
            else:
                listed.append(notice)
                if notice.status == "active":
                    in_force.append(notice)

        active_relations = [
            r
            for r in self._relations_for(identifier.identifier_id)
            if r.status == "active"
        ]
        in_force_relations = [
            r for r in active_relations if r.effective_date <= local_date
        ]
        effective_relations = [
            {
                "relation_ref": r.relation_ref,
                "relation_type": r.relation_type,
                "to_scheme": r.to_scheme,
                "to_value": r.to_value,
                "effective_date": r.effective_date,
                "asserted_by": r.asserted_by,
            }
            for r in in_force_relations
        ]

        def _ordered(pool: List[CorrectionNotice]) -> List[CorrectionNotice]:
            return sorted(
                pool, key=lambda n: (n.effective_date, n.recorded_at), reverse=True
            )

        ordered = _ordered(in_force)
        terminals = [n for n in ordered if n.notice_type in TERMINAL_TYPES]
        reinstatements = [n for n in ordered if n.notice_type == "reinstatement"]

        controlling: Optional[CorrectionNotice] = None
        standing_code = "current"
        terminal_for_statement: Optional[CorrectionNotice] = None

        def _linked_terminal(notice: CorrectionNotice) -> Optional[CorrectionNotice]:
            """The terminal notice a reinstatement names as superseded, if any."""
            linked_ref = notice.supersedes_notice_ref
            if linked_ref is None:
                return None
            prior = self.config.notices.get(linked_ref)
            if prior is None or prior.notice_type not in TERMINAL_TYPES:
                return None
            return prior

        if terminals:
            terminal_for_statement = terminals[0]
            later_reinstatement = None
            for reinstatement in reinstatements:
                if (reinstatement.effective_date, reinstatement.recorded_at) > (
                    terminal_for_statement.effective_date,
                    terminal_for_statement.recorded_at,
                ):
                    later_reinstatement = reinstatement
                    break
            if later_reinstatement is not None:
                controlling = later_reinstatement
                standing_code = "reinstated"
            else:
                controlling = terminal_for_statement
                standing_code = NOTICE_TYPE_STANDING[terminal_for_statement.notice_type]
        elif reinstatements:
            controlling = reinstatements[0]
            standing_code = "reinstated"
            terminal_for_statement = _linked_terminal(controlling)
        elif in_force_relations:
            controlling = None
            standing_code = "superseded"
        elif ordered:
            controlling = ordered[0]
            standing_code = NOTICE_TYPE_STANDING[controlling.notice_type]

        behaviour = STANDING_BEHAVIOUR[standing_code]
        cite_instead: Optional[str] = None
        if standing_code == "superseded":
            first = in_force_relations[0]
            cite_instead = "%s:%s" % (first.to_scheme, first.to_value)

        effective_date_for_statement: Optional[str] = None
        terminal_effective_date: Optional[str] = None
        if controlling is not None:
            effective_date_for_statement = controlling.effective_date
        elif standing_code == "superseded":
            effective_date_for_statement = in_force_relations[0].effective_date
        if standing_code == "reinstated" and terminal_for_statement is not None:
            terminal_effective_date = terminal_for_statement.effective_date

        required_statement: Optional[str] = None
        template = behaviour["template"]
        if template is not None:
            if standing_code == "reinstated" and terminal_effective_date is None:
                required_statement = "Reinstated, effective %s." % (
                    effective_date_for_statement
                )
            else:
                required_statement = template.format(
                    effective_date=effective_date_for_statement,
                    cite_instead=cite_instead,
                    terminal_effective_date=terminal_effective_date,
                )

        note: Optional[str] = None
        if standing_code == "current" and not withdrawn:
            note = "no notice on file as of this instant"
        elif standing_code == "current" and withdrawn:
            note = (
                "no in-force notice as of this instant; withdrawn notices remain "
                "readable below"
            )

        return StandingEntry(
            identifier_id=identifier.identifier_id,
            scheme=identifier.scheme,
            value=identifier.value,
            owning_desk=identifier.owning_desk,
            standing_code=standing_code,
            controlling_notice_ref=controlling.notice_ref if controlling else None,
            controlling_notice_type=controlling.notice_type if controlling else None,
            controlling_effective_date=(
                controlling.effective_date if controlling else None
            ),
            reliance_permitted=behaviour["reliance_permitted"],
            required_statement=required_statement,
            cite_instead=cite_instead,
            corrected_facts=(
                [f.model_copy() for f in controlling.corrected_facts]
                if controlling is not None
                else []
            ),
            effective_notices=[
                NoticeEntry(
                    notice_ref=n.notice_ref,
                    notice_type=n.notice_type,
                    effective_date=n.effective_date,
                    status=n.status,
                    withdrawal_reason_code=n.withdrawal_reason_code,
                )
                for n in _ordered(listed)
            ],
            scheduled_notices=sorted(
                scheduled, key=lambda e: e.effective_date
            ),
            withdrawn_notices=sorted(
                withdrawn, key=lambda e: e.effective_date, reverse=True
            ),
            effective_relations=effective_relations,
            note=note,
        )

    def _notice_payload(self, notice: CorrectionNotice) -> dict:
        return {
            "notice_ref": notice.notice_ref,
            "identifier_id": notice.identifier_id,
            "scheme": notice.scheme,
            "value": notice.value,
            "notice_type": notice.notice_type,
            "notice_date": notice.notice_date,
            "effective_date": notice.effective_date,
            "effective_date_basis": notice.effective_date_basis,
            "issuer": notice.issuer,
            "notice_identifier": notice.notice_identifier,
            "reason_code": notice.reason_code,
            "reason_statement": notice.reason_statement,
            "affected_version_label": notice.affected_version_label,
            "affected_version_ref": notice.affected_version_ref,
            "corrected_facts": [f.model_dump() for f in notice.corrected_facts],
            "source_attribution": notice.source_attribution,
            "status": notice.status,
            "supersedes_notice_ref": notice.supersedes_notice_ref,
            "superseded_by_notice_ref": notice.superseded_by_notice_ref,
            "withdrawal_reason_code": notice.withdrawal_reason_code,
            "withdrawal_note": notice.withdrawal_note,
            "withdrawn_at": notice.withdrawn_at,
            "recorded_at": notice.recorded_at,
            "corrections": [c.model_dump() for c in notice.corrections],
        }

    def _relation_payload(self, relation: SupersessionRelation) -> dict:
        return {
            "relation_ref": relation.relation_ref,
            "from_identifier_id": relation.from_identifier_id,
            "from_scheme": relation.from_scheme,
            "from_value": relation.from_value,
            "to_scheme": relation.to_scheme,
            "to_value": relation.to_value,
            "relation_type": relation.relation_type,
            "effective_date": relation.effective_date,
            "asserted_by": relation.asserted_by,
            "evidence_note": relation.evidence_note,
            "status": relation.status,
            "withdrawal_reason_code": relation.withdrawal_reason_code,
            "withdrawal_note": relation.withdrawal_note,
            "withdrawn_at": relation.withdrawn_at,
            "recorded_at": relation.recorded_at,
        }

    def _identifier_payload(self, identifier: TrackedIdentifier) -> dict:
        return {
            "identifier_id": identifier.identifier_id,
            "scheme": identifier.scheme,
            "value": identifier.value,
            "owning_desk": identifier.owning_desk,
            "source_reference": identifier.source_reference,
            "label_as_held": identifier.label_as_held,
            "request_ref": identifier.request_ref,
            "status": identifier.status,
            "reactivation_justification": identifier.reactivation_justification,
            "retirement_reason_code": identifier.retirement_reason_code,
            "retirement_note": identifier.retirement_note,
            "retired_at": identifier.retired_at,
            "tracked_at": identifier.tracked_at,
            "last_updated_at": identifier.last_updated_at,
        }

    def _standing_read_payload(self, read: StandingRead) -> dict:
        return {
            "standing_ref": read.standing_ref,
            "as_of": read.as_of,
            "request_ref": read.request_ref,
            "watch_currency_as_of": read.watch_currency_as_of,
            "checked_at": read.checked_at,
            "status": read.status,
            "void_reason_code": read.void_reason_code,
            "void_note": read.void_note,
            "replaced_by_standing_ref": read.replaced_by_standing_ref,
            "entries": [e.model_dump() for e in read.entries],
        }

    def _check_date(self, text: str, field: str):
        """Validate a YYYY-MM-DD calendar date."""
        if type(text) is not str:
            return None, _error(
                "invalid_parameter",
                "%s must be a YYYY-MM-DD string" % field,
                field,
            )
        parsed = _valid_date(text)
        if parsed is None:
            return None, _error(
                "invalid_parameter",
                "%s must be a calendar date in YYYY-MM-DD form" % field,
                field,
            )
        return parsed, None

    def _check_int(self, value, field: str, low: int, high: int):
        """Validate an integer page parameter."""
        if type(value) is not int:
            return None, _error(
                "invalid_parameter", "%s must be an integer" % field, field
            )
        if value < low or value > high:
            return None, _error(
                "invalid_parameter",
                "%s must be between %d and %d" % (field, low, high),
                field,
            )
        return value, None

    def _check_optional_text(self, value, field: str):
        """Validate an optional string argument (never coerced)."""
        if value is None:
            return None, None
        if type(value) is not str:
            return None, _error(
                "invalid_parameter", "%s must be a string" % field, field
            )
        return value, None

    # -- discovery and reads --------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Load every closed catalog the corrections librarian picks from before a write.

        Args:
            None.

        Returns:
            The desk context (time zone, opening hours, same-day cutoff, watch
            currency date and clock) plus every closed catalog: schemes with
            their formats, owning desks, notice types with the standing code
            each produces, reason codes, relation types with scheme
            constraints, corrected-fact field codes, standing codes with
            reliance behaviour and statement templates, statuses, and the
            retirement, withdrawal and void reason codes.
        """
        return {
            "clock": self._now(),
            "time_zone": TIME_ZONE,
            "desk_open": "09:00-17:00 Mon-Fri",
            "same_day_cutoff_local": "16:00",
            "watch_currency_as_of": self.config.watch_currency_as_of,
            "schemes": [
                {
                    "scheme": "doi",
                    "owning_desk": "ScholarIndex",
                    "format": (
                        "10.<registrant>/<suffix>, prefix lowercased, suffix "
                        "case preserved"
                    ),
                },
                {
                    "scheme": "isbn",
                    "owning_desk": "TitleIndex",
                    "format": (
                        "13 digits, no hyphens; ISBN-10 converted and "
                        "re-check-digited"
                    ),
                },
                {
                    "scheme": "study_registration",
                    "owning_desk": "StudyRegistry",
                    "format": (
                        "NCT######## | ISRCTN######## | ACTRN<digits>, uppercase"
                    ),
                },
            ],
            "owning_desks": OWNING_DESKS,
            "notice_types": [
                {
                    "notice_type": notice_type,
                    "standing_code": standing_code,
                }
                for notice_type, standing_code in NOTICE_TYPE_STANDING.items()
            ],
            "reason_codes": REASON_CODES,
            "relation_types": [
                {
                    "relation_type": relation_type,
                    "from_scheme": ends[0],
                    "to_scheme": ends[1],
                }
                for relation_type, ends in RELATION_SCHEMES.items()
            ],
            "corrected_fact_field_codes": CORRECTED_FACT_FIELD_CODES,
            "standing_codes": [
                {
                    "standing_code": code,
                    "reliance_permitted": STANDING_BEHAVIOUR[code][
                        "reliance_permitted"
                    ],
                    "required_statement": STANDING_BEHAVIOUR[code]["template"],
                }
                for code in STANDING_CODES
            ],
            "notice_statuses": NOTICE_STATUSES,
            "identifier_statuses": IDENTIFIER_STATUSES,
            "read_statuses": READ_STATUSES,
            "relation_statuses": RELATION_STATUSES,
            "asserted_by_values": ASSERTED_BY,
            "event_types": EVENT_TYPES,
            "retirement_reason_codes": RETIREMENT_REASON_CODES,
            "notice_withdrawal_reason_codes": NOTICE_WITHDRAWAL_REASON_CODES,
            "relation_withdrawal_reason_codes": RELATION_WITHDRAWAL_REASON_CODES,
            "void_reason_codes": VOID_REASON_CODES,
        }

    @tool
    def search_identifiers(
        self,
        value: Optional[str] = None,
        scheme: Optional[
            Literal["doi", "isbn", "study_registration"]
        ] = None,
        owning_desk: Optional[
            Literal["ScholarIndex", "TitleIndex", "StudyRegistry"]
        ] = None,
        status: Optional[Literal["active", "retired"]] = None,
        standing_code: Optional[
            Literal[
                "current",
                "corrected",
                "concern",
                "retracted",
                "removed",
                "withdrawn",
                "superseded",
                "reinstated",
            ]
        ] = None,
        label_query: Optional[str] = None,
        request_ref: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Find watch entries so an already-watched identifier is told from an untracked one.

        All filters are optional and combine with AND. Standing is computed as of
        the desk clock; a standing_code filter restricts to active entries.

        Args:
            value: Case-insensitive substring of the normalized identifier value.
            scheme: Restrict to one identifier scheme.
            owning_desk: Restrict to the desk that owns the identifier.
            status: Restrict to active or retired watch entries.
            standing_code: Restrict to the standing computed as of the desk clock.
            label_query: Case-insensitive substring of label_as_held.
            request_ref: Exact case key carried on the watch entry.
            limit: Page size, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            total, limit, offset and items ordered newest tracked_at first; each
            row carries the identifier fields plus standing_code and
            controlling_notice_ref. An empty page is a success.
        """
        for name, raw in (
            ("value", value),
            ("scheme", scheme),
            ("owning_desk", owning_desk),
            ("status", status),
            ("standing_code", standing_code),
            ("label_query", label_query),
            ("request_ref", request_ref),
        ):
            checked, err = self._check_optional_text(raw, name)
            if err is not None:
                return err
            if name == "scheme" and checked is not None and checked not in SCHEMES:
                return _error(
                    "invalid_parameter",
                    "scheme must be one of doi, isbn, study_registration",
                    "scheme",
                )
            if (
                name == "owning_desk"
                and checked is not None
                and checked not in OWNING_DESKS
            ):
                return _error(
                    "invalid_parameter",
                    "owning_desk must be one of %s" % ", ".join(OWNING_DESKS),
                    "owning_desk",
                )
            if (
                name == "status"
                and checked is not None
                and checked not in IDENTIFIER_STATUSES
            ):
                return _error(
                    "invalid_parameter",
                    "status must be active or retired",
                    "status",
                )
            if (
                name == "standing_code"
                and checked is not None
                and checked not in STANDING_CODES
            ):
                return _error(
                    "invalid_parameter",
                    "standing_code must be one of %s"
                    % ", ".join(STANDING_CODES),
                    "standing_code",
                )

        page_limit, err = self._check_int(
            20 if limit is None else limit, "limit", 1, 100
        )
        if err is not None:
            return err
        page_offset, err = self._check_int(
            0 if offset is None else offset, "offset", 0, 1000000
        )
        if err is not None:
            return err

        rows = []
        for identifier in self.config.identifiers.values():
            standing = self._compute_standing(identifier)
            if value is not None and value.lower() not in identifier.value.lower():
                continue
            if scheme is not None and identifier.scheme != scheme:
                continue
            if owning_desk is not None and identifier.owning_desk != owning_desk:
                continue
            if status is not None and identifier.status != status:
                continue
            if standing_code is not None:
                if identifier.status != "active":
                    continue
                if standing.standing_code != standing_code:
                    continue
            if label_query is not None:
                label = identifier.label_as_held or ""
                if label_query.lower() not in label.lower():
                    continue
            if request_ref is not None and identifier.request_ref != request_ref:
                continue
            row = self._identifier_payload(identifier)
            row["standing_code"] = standing.standing_code
            row["controlling_notice_ref"] = standing.controlling_notice_ref
            rows.append(row)

        rows.sort(key=lambda r: (r["tracked_at"], r["identifier_id"]), reverse=True)
        return {
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
            "items": rows[page_offset: page_offset + page_limit],
        }

    @tool
    def get_tracked_identifier(self, identifier_id: str) -> dict:
        """Read one watch entry in full, with its notices, relations, standing and event trail.

        Args:
            identifier_id: Watch key such as TID-0001, from track_identifier or
                search_identifiers. Retired entries are readable in full.

        Returns:
            identifier, its standing as of the desk clock (with effective,
            scheduled and withdrawn notices and effective relations), notices
            newest effective_date first, outgoing and incoming supersession
            relations, and this entry's events oldest first.
        """
        if type(identifier_id) is not str:
            return _error(
                "invalid_parameter", "identifier_id must be a string", "identifier_id"
            )
        identifier = self.config.identifiers.get(identifier_id)
        if identifier is None:
            return _error(
                "identifier_not_found",
                "no watch entry with identifier_id %s" % identifier_id,
                "identifier_id",
            )

        notices = sorted(
            self._notices_for(identifier_id),
            key=lambda n: (n.effective_date, n.recorded_at),
            reverse=True,
        )
        outgoing = sorted(
            self._relations_for(identifier_id), key=lambda r: r.recorded_at
        )
        incoming = sorted(
            [
                r
                for r in self.config.relations.values()
                if r.to_scheme == identifier.scheme and r.to_value == identifier.value
            ],
            key=lambda r: r.recorded_at,
        )
        events = [
            _event_payload(e)
            for e in self.config.events
            if e.identifier_id == identifier_id
        ]

        return {
            "identifier": self._identifier_payload(identifier),
            "standing": self._compute_standing(identifier).model_dump(),
            "notices": [self._notice_payload(n) for n in notices],
            "relations_outgoing": [self._relation_payload(r) for r in outgoing],
            "relations_incoming": [self._relation_payload(r) for r in incoming],
            "events": events,
        }

    # -- watch lifecycle -------------------------------------------------

    @tool
    def track_identifier(
        self,
        scheme: Literal["doi", "isbn", "study_registration"],
        value: str,
        owning_desk: Literal["ScholarIndex", "TitleIndex", "StudyRegistry"],
        source_reference: Optional[str] = None,
        label_as_held: Optional[str] = None,
        request_ref: Optional[str] = None,
        reactivation_justification: Optional[str] = None,
    ) -> dict:
        """Put exactly one peer-supplied identifier under watch and mint its identifier_id.

        The value must match its own scheme; a DOI offered as an ISBN (or any other
        cross-scheme value) is refused and the scheme it actually matches is named.
        An already-active entry on the same scheme and value is refused with the
        existing identifier_id. A retired entry on the same scheme and value does
        not block a fresh entry, but then reactivation_justification is required and
        the new entry gets a new identifier_id.

        Args:
            scheme: The identifier scheme; it selects the shape test and
                normalization.
            value: Identifier as the peer desk supplied it; normalized on storage.
            owning_desk: The desk that owns this identifier and is named in any
                bibliography entry.
            source_reference: Opaque peer value (article_id, edition_id, work_id,
                registration_identifier); echoed, never validated.
            label_as_held: Citation or title string for operator recognition only.
            request_ref: Opaque ReadingRoom/RequestDesk case key, echoed only.
            reactivation_justification: Required only when a retired entry exists on
                the same scheme and value; stored on the new entry.

        Returns:
            The new watch entry: identifier_id (the key every later write takes),
            normalized value, status, tracked_at and last_updated_at.
        """
        if type(scheme) is not str or scheme not in SCHEMES:
            return _error(
                "invalid_parameter",
                "scheme must be one of doi, isbn, study_registration",
                "scheme",
            )
        if type(owning_desk) is not str or owning_desk not in OWNING_DESKS:
            return _error(
                "invalid_parameter",
                "owning_desk must be one of %s" % ", ".join(OWNING_DESKS),
                "owning_desk",
            )
        if type(value) is not str:
            return _error("invalid_parameter", "value must be a string", "value")
        if not value.strip():
            return _error(
                "invalid_parameter", "value must not be blank", "value"
            )
        for name, raw in (
            ("source_reference", source_reference),
            ("label_as_held", label_as_held),
            ("request_ref", request_ref),
            ("reactivation_justification", reactivation_justification),
        ):
            _, err = self._check_optional_text(raw, name)
            if err is not None:
                return err

        normalized = _normalize_for_scheme(scheme, value)
        if normalized is None:
            detected = _detect_scheme(value)
            if detected is not None and detected != scheme:
                return _error(
                    "scheme_mismatch",
                    "value %s is a %s identifier and cannot be tracked as scheme %s"
                    % (value.strip(), detected, scheme),
                    "value",
                )
            return _error(
                "invalid_identifier_value",
                "value %s does not match the %s shape (or fails its check digit); "
                "supply the identifier exactly as the owning desk issued it"
                % (value.strip(), scheme),
                "value",
            )

        retired_exists = False
        for identifier in self.config.identifiers.values():
            if identifier.scheme != scheme or identifier.value != normalized:
                continue
            if identifier.status == "active":
                return _error(
                    "identifier_already_watched",
                    "%s %s is already under watch as %s"
                    % (scheme, normalized, identifier.identifier_id),
                    "value",
                )
            retired_exists = True

        if retired_exists:
            if reactivation_justification is None or not reactivation_justification.strip():
                return _error(
                    "reactivation_justification_required",
                    "a retired watch entry exists on %s %s; supply "
                    "reactivation_justification to open a fresh watch entry"
                    % (scheme, normalized),
                    "reactivation_justification",
                )

        identifier_id = self._next_identifier_id()
        now = self._now()
        identifier = TrackedIdentifier(
            identifier_id=identifier_id,
            scheme=scheme,
            value=normalized,
            owning_desk=owning_desk,
            source_reference=source_reference,
            label_as_held=label_as_held,
            request_ref=request_ref,
            status="active",
            reactivation_justification=reactivation_justification,
            tracked_at=now,
            last_updated_at=now,
        )
        self.config.identifiers[identifier_id] = identifier
        self._record_event(
            "identifier_tracked",
            identifier_id=identifier_id,
            detail={"scheme": scheme, "value": normalized},
        )
        return self._identifier_payload(identifier)

    @tool
    def retire_tracked_identifier(
        self,
        identifier_id: str,
        reason_code: Literal[
            "recorded_in_error",
            "duplicate_watch_entry",
            "identifier_retired_by_owning_desk",
        ],
        note: str,
    ) -> dict:
        """Terminally retire a watch entry recorded in error, duplicated, or retired upstream.

        Notices, relations and standing reads already issued stay readable and are
        untouched, but the entry stops being reportable as verified and accepts no
        new notice or relation. Re-tracking the same scheme and value later needs a
        reactivation_justification and yields a new identifier_id.

        Args:
            identifier_id: Watch key of the active entry to retire.
            reason_code: Why the entry is retired.
            note: Operator justification, stored and readable afterwards.

        Returns:
            identifier_id, scheme, value, status retired, the retirement reason code
            and note, retired_at, and how many notices and relations were retained.
        """
        if type(identifier_id) is not str:
            return _error(
                "invalid_parameter", "identifier_id must be a string", "identifier_id"
            )
        if type(reason_code) is not str or reason_code not in RETIREMENT_REASON_CODES:
            return _error(
                "invalid_parameter",
                "reason_code must be one of %s"
                % ", ".join(RETIREMENT_REASON_CODES),
                "reason_code",
            )
        if type(note) is not str or not note.strip():
            return _error(
                "invalid_parameter", "note must not be blank", "note"
            )
        identifier = self.config.identifiers.get(identifier_id)
        if identifier is None:
            return _error(
                "identifier_not_found",
                "no watch entry with identifier_id %s" % identifier_id,
                "identifier_id",
            )
        if identifier.status != "active":
            return _error(
                "identifier_not_active",
                "%s is already retired" % identifier_id,
                "identifier_id",
            )

        identifier.status = "retired"
        identifier.retirement_reason_code = reason_code
        identifier.retirement_note = note
        identifier.retired_at = self._now()
        self._touch(identifier)
        self._record_event(
            "identifier_retired",
            identifier_id=identifier_id,
            detail={"retirement_reason_code": reason_code, "note": note},
        )
        return {
            "identifier_id": identifier.identifier_id,
            "scheme": identifier.scheme,
            "value": identifier.value,
            "status": identifier.status,
            "retirement_reason_code": identifier.retirement_reason_code,
            "retirement_note": identifier.retirement_note,
            "retired_at": identifier.retired_at,
            "notices_retained": len(self._notices_for(identifier_id)),
            "relations_retained": len(self._relations_for(identifier_id)),
        }

    # -- notice lifecycle ------------------------------------------------

    def _parse_corrected_facts(self, raw):
        """Validate a corrected_facts list and return models."""
        if raw is None:
            return [], None
        if type(raw) is not list:
            return None, _error(
                "invalid_parameter",
                "corrected_facts must be a list of objects",
                "corrected_facts",
            )
        facts = []
        for index, item in enumerate(raw):
            field = "corrected_facts[%d]" % index
            if type(item) is not dict:
                return None, _error(
                    "invalid_parameter",
                    "%s must be an object" % field,
                    field,
                )
            keys = set(item.keys())
            expected = {
                "field_code",
                "value_as_stated_before",
                "value_as_corrected",
            }
            if keys != expected:
                return None, _error(
                    "invalid_parameter",
                    "%s must carry exactly field_code, value_as_stated_before and "
                    "value_as_corrected" % field,
                    field,
                )
            for key in expected:
                if type(item[key]) is not str:
                    return None, _error(
                        "invalid_parameter",
                        "%s.%s must be a string" % (field, key),
                        field,
                    )
            if item["field_code"] not in CORRECTED_FACT_FIELD_CODES:
                return None, _error(
                    "unknown_field_code",
                    "%s.field_code %s is not in the corrected-fact catalog (%s)"
                    % (field, item["field_code"], ", ".join(CORRECTED_FACT_FIELD_CODES)),
                    field,
                )
            facts.append(
                CorrectedFact(
                    field_code=item["field_code"],
                    value_as_stated_before=item["value_as_stated_before"],
                    value_as_corrected=item["value_as_corrected"],
                )
            )
        return facts, None

    @tool
    def record_notice(
        self,
        identifier_id: str,
        notice_type: Literal[
            "correction",
            "corrigendum",
            "erratum",
            "addendum",
            "clarification",
            "expression_of_concern",
            "retraction",
            "removal",
            "withdrawal",
            "reinstatement",
        ],
        notice_date: str,
        issuer: str,
        reason_code: str,
        source_attribution: str,
        effective_date: Optional[str] = None,
        reason_statement: Optional[str] = None,
        notice_identifier: Optional[str] = None,
        affected_version_label: Optional[str] = None,
        affected_version_ref: Optional[str] = None,
        corrected_facts: Optional[List[Dict[str, str]]] = None,
        supersedes_notice_ref: Optional[str] = None,
    ) -> dict:
        """Record a published notice against a watched identifier and mint its notice_ref.

        The notice changes that identifier's correction standing immediately, except
        that a future effective_date only appears as scheduled and never applies
        early. reason_statement is mandatory for expression_of_concern, retraction,
        removal and withdrawal. A reinstatement requires an active terminal notice in
        force; a second retraction, removal or withdrawal is refused while one is in
        force unless supersedes_notice_ref names it, which marks the earlier notice
        corrected.

        Args:
            identifier_id: Active watch entry the notice is published against.
            notice_type: Notice type from the reference catalog.
            notice_date: Date the issuing source states on the notice, YYYY-MM-DD.
            issuer: Publisher, journal, registry or retraction body as named.
            reason_code: Code from the reason catalog, e.g. error_in_text, plagiarism.
            source_attribution: Where the notice was read, e.g. publisher page.
            effective_date: America/Chicago date standing changes, YYYY-MM-DD;
                defaults to notice_date. May be retroactive or in the future.
            reason_statement: The notice's stated reason, quoted or paraphrased.
            notice_identifier: The notice's own identifier; must differ from the
                affected identifier's value.
            affected_version_label: Version the notice names, as stated.
            affected_version_ref: Opaque peer reference to that version; echoed only.
            corrected_facts: Objects with field_code, value_as_stated_before and
                value_as_corrected; field_code from the corrected-fact catalog.
            supersedes_notice_ref: Active notice on the same identifier that this
                notice upgrades or duplicates.

        Returns:
            The recorded notice: notice_ref (the value to cite downstream), its
            dates with basis, status, supersession links and recorded_at.
        """
        if type(identifier_id) is not str:
            return _error(
                "invalid_parameter", "identifier_id must be a string", "identifier_id"
            )
        identifier = self.config.identifiers.get(identifier_id)
        if identifier is None:
            return _error(
                "identifier_not_found",
                "no watch entry with identifier_id %s" % identifier_id,
                "identifier_id",
            )
        if identifier.status != "active":
            return _error(
                "identifier_not_active",
                "%s is retired; no notice can be recorded against a retired watch "
                "entry" % identifier_id,
                "identifier_id",
            )
        if type(notice_type) is not str or notice_type not in NOTICE_TYPE_STANDING:
            return _error(
                "unknown_notice_type",
                "notice_type must be one of %s"
                % ", ".join(NOTICE_TYPE_STANDING.keys()),
                "notice_type",
            )
        if type(reason_code) is not str or reason_code not in REASON_CODES:
            return _error(
                "unknown_reason_code",
                "reason_code must be one of %s" % ", ".join(REASON_CODES),
                "reason_code",
            )
        if type(issuer) is not str or not issuer.strip():
            return _error(
                "invalid_parameter", "issuer must not be blank", "issuer"
            )
        if type(source_attribution) is not str or not source_attribution.strip():
            return _error(
                "invalid_parameter",
                "source_attribution must not be blank",
                "source_attribution",
            )
        stated_date, err = self._check_date(notice_date, "notice_date")
        if err is not None:
            return err
        if effective_date is None:
            effective = stated_date
            basis = "notice_date_default"
        else:
            effective, err = self._check_date(effective_date, "effective_date")
            if err is not None:
                return err
            basis = "as_stated"
        if notice_type in STATEMENT_REQUIRED_TYPES:
            if (
                type(reason_statement) is not str
                or not reason_statement.strip()
            ):
                return _error(
                    "reason_statement_required",
                    "reason_statement is required for notice_type %s" % notice_type,
                    "reason_statement",
                )
        for name, raw in (
            ("reason_statement", reason_statement),
            ("notice_identifier", notice_identifier),
            ("affected_version_label", affected_version_label),
            ("affected_version_ref", affected_version_ref),
            ("supersedes_notice_ref", supersedes_notice_ref),
        ):
            _, err = self._check_optional_text(raw, name)
            if err is not None:
                return err
        if notice_identifier is not None:
            if notice_identifier.strip() == identifier.value:
                return _error(
                    "notice_identifier_conflict",
                    "notice_identifier must differ from the affected identifier value "
                    "%s; a notice is not its own subject" % identifier.value,
                    "notice_identifier",
                )
        facts, err = self._parse_corrected_facts(corrected_facts)
        if err is not None:
            return err

        prior = None
        if supersedes_notice_ref is not None:
            prior = self.config.notices.get(supersedes_notice_ref)
            if prior is None:
                return _error(
                    "notice_not_found",
                    "no notice with notice_ref %s" % supersedes_notice_ref,
                    "supersedes_notice_ref",
                )
            if prior.identifier_id != identifier_id:
                return _error(
                    "supersedes_identifier_mismatch",
                    "%s is recorded against %s, not %s; a notice may only supersede "
                    "another notice on the same identifier"
                    % (supersedes_notice_ref, prior.identifier_id, identifier_id),
                    "supersedes_notice_ref",
                )
            if prior.status != "active":
                return _error(
                    "notice_not_active",
                    "%s is %s and cannot be superseded"
                    % (supersedes_notice_ref, prior.status),
                    "supersedes_notice_ref",
                )

        local_today = self._local_date()
        in_force_terminals = [
            n
            for n in self._notices_for(identifier_id)
            if n.status == "active"
            and n.notice_type in TERMINAL_TYPES
            and n.effective_date <= local_today
        ]
        if notice_type in TERMINAL_TYPES and in_force_terminals:
            if supersedes_notice_ref is None:
                return _error(
                    "terminal_notice_in_force",
                    "%s already has an in-force terminal notice (%s, effective %s); "
                    "cite supersedes_notice_ref to record an upgrade or duplicate"
                    % (
                        identifier_id,
                        in_force_terminals[0].notice_ref,
                        in_force_terminals[0].effective_date,
                    ),
                    "notice_type",
                )
        if notice_type == "reinstatement" and not in_force_terminals:
            return _error(
                "reinstatement_without_terminal_notice",
                "a reinstatement requires an active terminal notice in force on %s as "
                "of %s; none is on file" % (identifier_id, local_today),
                "notice_type",
            )

        notice_ref = self._next_notice_ref()
        notice = CorrectionNotice(
            notice_ref=notice_ref,
            identifier_id=identifier_id,
            scheme=identifier.scheme,
            value=identifier.value,
            notice_type=notice_type,
            notice_date=stated_date,
            effective_date=effective,
            effective_date_basis=basis,
            issuer=issuer,
            notice_identifier=notice_identifier,
            reason_code=reason_code,
            reason_statement=reason_statement,
            affected_version_label=affected_version_label,
            affected_version_ref=affected_version_ref,
            corrected_facts=facts,
            source_attribution=source_attribution,
            status="active",
            supersedes_notice_ref=supersedes_notice_ref,
            recorded_at=self._now(),
        )
        self.config.notices[notice_ref] = notice
        if prior is not None:
            prior.status = "corrected"
            prior.superseded_by_notice_ref = notice_ref
        self._touch(identifier)
        self._record_event(
            "notice_recorded",
            identifier_id=identifier_id,
            notice_ref=notice_ref,
            detail={"notice_type": notice_type, "effective_date": effective},
        )
        payload = self._notice_payload(notice)
        return payload

    @tool
    def correct_notice(
        self,
        notice_ref: str,
        notice_type: Optional[
            Literal[
                "correction",
                "corrigendum",
                "erratum",
                "addendum",
                "clarification",
                "expression_of_concern",
                "retraction",
                "removal",
                "withdrawal",
                "reinstatement",
            ]
        ] = None,
        notice_date: Optional[str] = None,
        effective_date: Optional[str] = None,
        issuer: Optional[str] = None,
        reason_code: Optional[str] = None,
        reason_statement: Optional[str] = None,
        notice_identifier: Optional[str] = None,
        affected_version_label: Optional[str] = None,
        affected_version_ref: Optional[str] = None,
        corrected_facts: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Repair mis-keyed notice fields append-only, retaining every prior value.

        Only the supplied fields change; each change is appended to corrections[]
        with its previous value. The affected identifier is not correctable here: a
        wrong identifier is repaired by withdrawing the notice and recording a fresh
        one against the right entry. The same catalog and reason-statement rules as
        record_notice are re-checked on the repaired record before anything is
        written, and standing is recomputed from the repaired record.

        Args:
            notice_ref: Notice to repair, e.g. ERN-2026-0006.
            notice_type: Corrected notice type from the catalog.
            notice_date: Corrected date stated on the notice, YYYY-MM-DD.
            effective_date: Corrected effective date, YYYY-MM-DD; sets the basis to
                corrected.
            issuer: Corrected issuer as named on the notice.
            reason_code: Corrected reason code from the catalog.
            reason_statement: Corrected stated reason.
            notice_identifier: Corrected identifier of the notice itself.
            affected_version_label: Corrected version label as stated.
            affected_version_ref: Corrected opaque peer version reference, echoed only.
            corrected_facts: Replacement list of field_code, value_as_stated_before
                and value_as_corrected objects; replaces the previous list whole.

        Returns:
            The repaired notice with its corrections[] history and standing_after,
            the recomputed standing of the affected identifier.
        """
        if type(notice_ref) is not str:
            return _error(
                "invalid_parameter", "notice_ref must be a string", "notice_ref"
            )
        notice = self.config.notices.get(notice_ref)
        if notice is None:
            return _error(
                "notice_not_found",
                "no notice with notice_ref %s" % notice_ref,
                "notice_ref",
            )
        identifier = self.config.identifiers.get(notice.identifier_id)
        if identifier is None:
            return _error(
                "identifier_not_found",
                "notice %s names identifier_id %s which is not on the watch list"
                % (notice_ref, notice.identifier_id),
                "notice_ref",
            )

        changes: List[NoticeCorrection] = []
        now = self._now()

        def _record(field: str, previous, new) -> None:
            changes.append(
                NoticeCorrection(
                    corrected_at=now,
                    field=field,
                    previous_value="" if previous is None else str(previous),
                    new_value="" if new is None else str(new),
                )
            )

        candidate_type = notice.notice_type
        if notice_type is not None:
            if type(notice_type) is not str or notice_type not in NOTICE_TYPE_STANDING:
                return _error(
                    "unknown_notice_type",
                    "notice_type must be one of %s"
                    % ", ".join(NOTICE_TYPE_STANDING.keys()),
                    "notice_type",
                )
            candidate_type = notice_type

        candidate_notice_date = notice.notice_date
        if notice_date is not None:
            candidate_notice_date, err = self._check_date(notice_date, "notice_date")
            if err is not None:
                return err

        candidate_effective = notice.effective_date
        candidate_basis = notice.effective_date_basis
        if effective_date is not None:
            candidate_effective, err = self._check_date(
                effective_date, "effective_date"
            )
            if err is not None:
                return err
            if candidate_effective != notice.effective_date:
                candidate_basis = "corrected"

        candidate_issuer = notice.issuer
        if issuer is not None:
            if type(issuer) is not str or not issuer.strip():
                return _error(
                    "invalid_parameter", "issuer must not be blank", "issuer"
                )
            candidate_issuer = issuer

        candidate_reason = notice.reason_code
        if reason_code is not None:
            if type(reason_code) is not str or reason_code not in REASON_CODES:
                return _error(
                    "unknown_reason_code",
                    "reason_code must be one of %s" % ", ".join(REASON_CODES),
                    "reason_code",
                )
            candidate_reason = reason_code

        candidate_statement = notice.reason_statement
        if reason_statement is not None:
            if type(reason_statement) is not str:
                return _error(
                    "invalid_parameter",
                    "reason_statement must be a string",
                    "reason_statement",
                )
            candidate_statement = reason_statement

        candidate_notice_identifier = notice.notice_identifier
        if notice_identifier is not None:
            if type(notice_identifier) is not str:
                return _error(
                    "invalid_parameter",
                    "notice_identifier must be a string",
                    "notice_identifier",
                )
            if notice_identifier.strip() == identifier.value:
                return _error(
                    "notice_identifier_conflict",
                    "notice_identifier must differ from the affected identifier value "
                    "%s; a notice is not its own subject" % identifier.value,
                    "notice_identifier",
                )
            candidate_notice_identifier = notice_identifier

        candidate_version_label = notice.affected_version_label
        if affected_version_label is not None:
            if type(affected_version_label) is not str:
                return _error(
                    "invalid_parameter",
                    "affected_version_label must be a string",
                    "affected_version_label",
                )
            candidate_version_label = affected_version_label

        candidate_version_ref = notice.affected_version_ref
        if affected_version_ref is not None:
            if type(affected_version_ref) is not str:
                return _error(
                    "invalid_parameter",
                    "affected_version_ref must be a string",
                    "affected_version_ref",
                )
            candidate_version_ref = affected_version_ref

        candidate_facts = [f.model_copy() for f in notice.corrected_facts]
        if corrected_facts is not None:
            parsed_facts, err = self._parse_corrected_facts(corrected_facts)
            if err is not None:
                return err
            candidate_facts = parsed_facts

        if (
            candidate_type in STATEMENT_REQUIRED_TYPES
            and (candidate_statement is None or not candidate_statement.strip())
        ):
            return _error(
                "reason_statement_required",
                "reason_statement is required for notice_type %s" % candidate_type,
                "reason_statement",
            )

        if candidate_type in TERMINAL_TYPES and notice.status == "active":
            for other in self._notices_for(identifier.identifier_id):
                if other.notice_ref == notice_ref:
                    continue
                if (
                    other.status == "active"
                    and other.notice_type in TERMINAL_TYPES
                    and other.effective_date <= self._local_date()
                ):
                    return _error(
                        "terminal_notice_in_force",
                        "%s already has an in-force terminal notice (%s); withdraw "
                        "the other notice or cite it as superseded instead"
                        % (identifier.identifier_id, other.notice_ref),
                        "notice_type",
                    )

        if notice_type is not None and candidate_type != notice.notice_type:
            _record("notice_type", notice.notice_type, candidate_type)
        if notice_date is not None and candidate_notice_date != notice.notice_date:
            _record("notice_date", notice.notice_date, candidate_notice_date)
        if effective_date is not None and candidate_effective != notice.effective_date:
            _record("effective_date", notice.effective_date, candidate_effective)
        if issuer is not None and candidate_issuer != notice.issuer:
            _record("issuer", notice.issuer, candidate_issuer)
        if reason_code is not None and candidate_reason != notice.reason_code:
            _record("reason_code", notice.reason_code, candidate_reason)
        if (
            reason_statement is not None
            and candidate_statement != notice.reason_statement
        ):
            _record("reason_statement", notice.reason_statement, candidate_statement)
        if (
            notice_identifier is not None
            and candidate_notice_identifier != notice.notice_identifier
        ):
            _record(
                "notice_identifier", notice.notice_identifier, candidate_notice_identifier
            )
        if (
            affected_version_label is not None
            and candidate_version_label != notice.affected_version_label
        ):
            _record(
                "affected_version_label",
                notice.affected_version_label,
                candidate_version_label,
            )
        if (
            affected_version_ref is not None
            and candidate_version_ref != notice.affected_version_ref
        ):
            _record(
                "affected_version_ref",
                notice.affected_version_ref,
                candidate_version_ref,
            )
        if corrected_facts is not None:
            before_text = "; ".join(
                "%s %s->%s"
                % (f.field_code, f.value_as_stated_before, f.value_as_corrected)
                for f in notice.corrected_facts
            )
            after_text = "; ".join(
                "%s %s->%s"
                % (f.field_code, f.value_as_stated_before, f.value_as_corrected)
                for f in candidate_facts
            )
            if before_text != after_text:
                _record("corrected_facts", before_text, after_text)

        if not changes:
            return _error(
                "no_change_supplied",
                "no supplied field differs from the recorded notice; supply at least "
                "one changed field",
                "notice_ref",
            )

        notice.notice_type = candidate_type
        notice.notice_date = candidate_notice_date
        notice.effective_date = candidate_effective
        notice.effective_date_basis = candidate_basis
        notice.issuer = candidate_issuer
        notice.reason_code = candidate_reason
        notice.reason_statement = candidate_statement
        notice.notice_identifier = candidate_notice_identifier
        notice.affected_version_label = candidate_version_label
        notice.affected_version_ref = candidate_version_ref
        notice.corrected_facts = candidate_facts
        notice.corrections.extend(changes)
        self._touch(identifier)
        self._record_event(
            "notice_corrected",
            identifier_id=identifier.identifier_id,
            notice_ref=notice_ref,
            detail={
                "changes": "; ".join(
                    "%s: %s -> %s"
                    % (c.field, c.previous_value, c.new_value)
                    for c in changes
                )
            },
        )
        payload = self._notice_payload(notice)
        payload["standing_after"] = self._compute_standing(identifier).model_dump()
        return payload

    @tool
    def withdraw_notice(
        self,
        notice_ref: str,
        reason_code: Literal[
            "recorded_in_error", "never_issued", "duplicate_notice"
        ],
        note: str,
    ) -> dict:
        """Withdraw a notice recorded in error, never issued or duplicated.

        The notice stops controlling standing while staying readable with its
        withdrawal reason, and the identifier's standing is recomputed from its
        remaining notices and relations. Standing reads already issued are not
        altered; a peer's own withdrawn file version is not restored here.

        Args:
            notice_ref: Active notice to withdraw.
            reason_code: Why the notice is withdrawn.
            note: Operator note stored as the withdrawal note.

        Returns:
            notice_ref, identifier_id, status withdrawn, the withdrawal reason code,
            note and instant, and standing_after with the recomputed standing.
        """
        if type(notice_ref) is not str:
            return _error(
                "invalid_parameter", "notice_ref must be a string", "notice_ref"
            )
        if (
            type(reason_code) is not str
            or reason_code not in NOTICE_WITHDRAWAL_REASON_CODES
        ):
            return _error(
                "invalid_parameter",
                "reason_code must be one of %s"
                % ", ".join(NOTICE_WITHDRAWAL_REASON_CODES),
                "reason_code",
            )
        if type(note) is not str or not note.strip():
            return _error("invalid_parameter", "note must not be blank", "note")
        notice = self.config.notices.get(notice_ref)
        if notice is None:
            return _error(
                "notice_not_found",
                "no notice with notice_ref %s" % notice_ref,
                "notice_ref",
            )
        if notice.status != "active":
            return _error(
                "notice_not_active",
                "%s is already %s" % (notice_ref, notice.status),
                "notice_ref",
            )
        identifier = self.config.identifiers.get(notice.identifier_id)
        if identifier is None:
            return _error(
                "identifier_not_found",
                "notice %s names identifier_id %s which is not on the watch list"
                % (notice_ref, notice.identifier_id),
                "notice_ref",
            )

        notice.status = "withdrawn"
        notice.withdrawal_reason_code = reason_code
        notice.withdrawal_note = note
        notice.withdrawn_at = self._now()
        self._touch(identifier)
        self._record_event(
            "notice_withdrawn",
            identifier_id=identifier.identifier_id,
            notice_ref=notice_ref,
            detail={"withdrawal_reason_code": reason_code, "note": note},
        )
        return {
            "notice_ref": notice.notice_ref,
            "identifier_id": notice.identifier_id,
            "status": notice.status,
            "withdrawal_reason_code": notice.withdrawal_reason_code,
            "withdrawal_note": notice.withdrawal_note,
            "withdrawn_at": notice.withdrawn_at,
            "standing_after": self._compute_standing(identifier).model_dump(),
        }

    @tool
    def get_notice(self, notice_ref: str) -> dict:
        """Read one notice in full, including its repair history and the standing it produces.

        Args:
            notice_ref: Notice key such as ERN-2026-0001. Withdrawn and corrected
                notices are fully readable.

        Returns:
            The notice with type, dates and basis, issuer, affected identifier and
            version scope, reason, corrected facts, status, supersession links,
            withdrawal record, corrections[] with prior values, and standing_after,
            the current standing of the affected identifier.
        """
        if type(notice_ref) is not str:
            return _error(
                "invalid_parameter", "notice_ref must be a string", "notice_ref"
            )
        notice = self.config.notices.get(notice_ref)
        if notice is None:
            return _error(
                "notice_not_found",
                "no notice with notice_ref %s" % notice_ref,
                "notice_ref",
            )
        payload = self._notice_payload(notice)
        identifier = self.config.identifiers.get(notice.identifier_id)
        payload["standing_after"] = (
            self._compute_standing(identifier).model_dump()
            if identifier is not None
            else None
        )
        return payload

    @tool
    def list_notices(
        self,
        identifier_id: Optional[str] = None,
        scheme: Optional[
            Literal["doi", "isbn", "study_registration"]
        ] = None,
        notice_type: Optional[
            Literal[
                "correction",
                "corrigendum",
                "erratum",
                "addendum",
                "clarification",
                "expression_of_concern",
                "retraction",
                "removal",
                "withdrawal",
                "reinstatement",
            ]
        ] = None,
        effective_date_from: Optional[str] = None,
        effective_date_to: Optional[str] = None,
        status: Optional[Literal["active", "corrected", "withdrawn"]] = None,
        issuer: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Find the notices a bibliography entry must cite and mark which one controls.

        Filters are optional and combine with AND; the effective-date window is
        inclusive on local dates. Rows are ordered by effective_date then recorded_at
        descending, and controls_standing is computed as of the desk clock.

        Args:
            identifier_id: Restrict to notices against this watch entry.
            scheme: Restrict to notices echoing this identifier scheme.
            notice_type: Restrict to one notice type.
            effective_date_from: Inclusive lower bound on effective_date, YYYY-MM-DD.
            effective_date_to: Inclusive upper bound on effective_date, YYYY-MM-DD.
            status: Restrict to active, corrected or withdrawn notices.
            issuer: Case-insensitive substring of the issuer string.
            limit: Page size, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            total, limit, offset and items ordered newest effective_date first; each
            row carries the notice header, status and controls_standing. An empty
            page is a success.
        """
        for name, raw in (
            ("identifier_id", identifier_id),
            ("scheme", scheme),
            ("notice_type", notice_type),
            ("status", status),
            ("issuer", issuer),
        ):
            checked, err = self._check_optional_text(raw, name)
            if err is not None:
                return err
            if name == "scheme" and checked is not None and checked not in SCHEMES:
                return _error(
                    "invalid_parameter",
                    "scheme must be one of doi, isbn, study_registration",
                    "scheme",
                )
            if (
                name == "notice_type"
                and checked is not None
                and checked not in NOTICE_TYPE_STANDING
            ):
                return _error(
                    "unknown_notice_type",
                    "notice_type must be one of %s"
                    % ", ".join(NOTICE_TYPE_STANDING.keys()),
                    "notice_type",
                )
            if (
                name == "status"
                and checked is not None
                and checked not in NOTICE_STATUSES
            ):
                return _error(
                    "invalid_parameter",
                    "status must be active, corrected or withdrawn",
                    "status",
                )

        lower = None
        if effective_date_from is not None:
            lower, err = self._check_date(effective_date_from, "effective_date_from")
            if err is not None:
                return err
        upper = None
        if effective_date_to is not None:
            upper, err = self._check_date(effective_date_to, "effective_date_to")
            if err is not None:
                return err
        if lower is not None and upper is not None and lower > upper:
            return _error(
                "invalid_parameter",
                "effective_date_from %s is after effective_date_to %s"
                % (lower, upper),
                "effective_date_from",
            )

        page_limit, err = self._check_int(
            20 if limit is None else limit, "limit", 1, 100
        )
        if err is not None:
            return err
        page_offset, err = self._check_int(
            0 if offset is None else offset, "offset", 0, 1000000
        )
        if err is not None:
            return err

        controlling: Dict[str, Optional[str]] = {}
        for identifier in self.config.identifiers.values():
            standing = self._compute_standing(identifier)
            controlling[identifier.identifier_id] = standing.controlling_notice_ref

        rows = []
        for notice in self.config.notices.values():
            if identifier_id is not None and notice.identifier_id != identifier_id:
                continue
            if scheme is not None and notice.scheme != scheme:
                continue
            if notice_type is not None and notice.notice_type != notice_type:
                continue
            if lower is not None and notice.effective_date < lower:
                continue
            if upper is not None and notice.effective_date > upper:
                continue
            if status is not None and notice.status != status:
                continue
            if issuer is not None and issuer.lower() not in notice.issuer.lower():
                continue
            rows.append(
                {
                    "notice_ref": notice.notice_ref,
                    "identifier_id": notice.identifier_id,
                    "scheme": notice.scheme,
                    "value": notice.value,
                    "notice_type": notice.notice_type,
                    "notice_date": notice.notice_date,
                    "effective_date": notice.effective_date,
                    "effective_date_basis": notice.effective_date_basis,
                    "issuer": notice.issuer,
                    "reason_code": notice.reason_code,
                    "status": notice.status,
                    "controls_standing": (
                        controlling.get(notice.identifier_id) == notice.notice_ref
                    ),
                }
            )
        order = {
            n.notice_ref: (n.effective_date, n.recorded_at)
            for n in self.config.notices.values()
        }
        rows.sort(key=lambda r: order[r["notice_ref"]], reverse=True)
        return {
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
            "items": rows[page_offset: page_offset + page_limit],
        }

    # -- supersession relations -----------------------------------------

    @tool
    def record_supersession(
        self,
        from_identifier_id: str,
        to_scheme: Literal["doi", "isbn", "study_registration"],
        to_value: str,
        relation_type: Literal[
            "preprint_superseded_by_version_of_record",
            "corrected_and_republished_as",
            "replaced_by_new_edition",
            "superseded_results_posting",
        ],
        asserted_by: Literal["publisher", "registry", "library"],
        effective_date: Optional[str] = None,
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Record a directed identifier-to-identifier replacement relation.

        The from end must be an active watch entry; the to end need not be watched,
        but its value must satisfy its own scheme's shape. Each relation type
        constrains both ends: the two doi relations require doi at both ends,
        replaced_by_new_edition requires isbn, and superseded_results_posting
        requires study_registration. A self-relation or a duplicate active relation
        with the same from, to and type is refused. A future effective_date stays
        scheduled and never applies early.

        Args:
            from_identifier_id: Active watch entry whose content is replaced.
            to_scheme: Scheme of the replacing identifier.
            to_value: The replacing identifier's value, normalized like a watch entry.
            relation_type: Relation type from the reference catalog.
            asserted_by: Who asserts the replacement.
            effective_date: America/Chicago date the relation supersedes, YYYY-MM-DD;
                defaults to the current local date.
            evidence_note: Short note of the evidence read.

        Returns:
            The relation with relation_ref, both ends, type, effective_date, status,
            recorded_at and standing_after (the from entry's recomputed standing).
        """
        if type(from_identifier_id) is not str:
            return _error(
                "invalid_parameter",
                "from_identifier_id must be a string",
                "from_identifier_id",
            )
        identifier = self.config.identifiers.get(from_identifier_id)
        if identifier is None:
            return _error(
                "identifier_not_found",
                "no watch entry with identifier_id %s" % from_identifier_id,
                "from_identifier_id",
            )
        if identifier.status != "active":
            return _error(
                "identifier_not_active",
                "%s is retired; no relation can be recorded against a retired watch "
                "entry" % from_identifier_id,
                "from_identifier_id",
            )
        if type(relation_type) is not str or relation_type not in RELATION_SCHEMES:
            return _error(
                "unknown_relation_type",
                "relation_type must be one of %s"
                % ", ".join(RELATION_SCHEMES.keys()),
                "relation_type",
            )
        if type(asserted_by) is not str or asserted_by not in ASSERTED_BY:
            return _error(
                "invalid_parameter",
                "asserted_by must be one of %s" % ", ".join(ASSERTED_BY),
                "asserted_by",
            )
        if type(to_scheme) is not str or to_scheme not in SCHEMES:
            return _error(
                "invalid_parameter",
                "to_scheme must be one of doi, isbn, study_registration",
                "to_scheme",
            )
        if type(to_value) is not str or not to_value.strip():
            return _error(
                "invalid_parameter", "to_value must not be blank", "to_value"
            )
        _, err = self._check_optional_text(evidence_note, "evidence_note")
        if err is not None:
            return err

        required_from, required_to = RELATION_SCHEMES[relation_type]
        if identifier.scheme != required_from:
            return _error(
                "scheme_constraint_violation",
                "relation_type %s requires %s at both ends; the from end is %s"
                % (relation_type, required_from, identifier.scheme),
                "relation_type",
            )
        if to_scheme != required_to:
            return _error(
                "scheme_constraint_violation",
                "relation_type %s requires %s at both ends; to_scheme is %s"
                % (relation_type, required_to, to_scheme),
                "to_scheme",
            )

        normalized_to = _normalize_for_scheme(to_scheme, to_value)
        if normalized_to is None:
            return _error(
                "invalid_identifier_value",
                "to_value %s does not match the %s shape (or fails its check digit)"
                % (to_value.strip(), to_scheme),
                "to_value",
            )
        if to_scheme == identifier.scheme and normalized_to == identifier.value:
            return _error(
                "self_relation",
                "%s cannot be superseded by itself; supply a different replacing "
                "identifier" % identifier.value,
                "to_value",
            )
        for relation in self._relations_for(from_identifier_id):
            if (
                relation.status == "active"
                and relation.to_scheme == to_scheme
                and relation.to_value == normalized_to
                and relation.relation_type == relation_type
            ):
                return _error(
                    "duplicate_relation",
                    "an active %s relation from %s to %s already exists as %s"
                    % (
                        relation_type,
                        identifier.value,
                        normalized_to,
                        relation.relation_ref,
                    ),
                    "to_value",
                )

        if effective_date is None:
            effective = self._local_date()
        else:
            effective, err = self._check_date(effective_date, "effective_date")
            if err is not None:
                return err

        relation_ref = self._next_relation_ref()
        relation = SupersessionRelation(
            relation_ref=relation_ref,
            from_identifier_id=from_identifier_id,
            from_scheme=identifier.scheme,
            from_value=identifier.value,
            to_scheme=to_scheme,
            to_value=normalized_to,
            relation_type=relation_type,
            effective_date=effective,
            asserted_by=asserted_by,
            evidence_note=evidence_note,
            recorded_at=self._now(),
        )
        self.config.relations[relation_ref] = relation
        self._touch(identifier)
        self._record_event(
            "supersession_recorded",
            identifier_id=from_identifier_id,
            relation_ref=relation_ref,
            detail={
                "relation_type": relation_type,
                "to": "%s:%s" % (to_scheme, normalized_to),
            },
        )
        payload = self._relation_payload(relation)
        payload["standing_after"] = self._compute_standing(identifier).model_dump()
        return payload

    @tool
    def withdraw_supersession(
        self,
        relation_ref: str,
        reason_code: Literal[
            "recorded_in_error", "never_asserted", "duplicate_relation"
        ],
        note: str,
    ) -> dict:
        """Withdraw a supersession relation recorded in error or no longer asserted.

        The relation stops producing superseded standing while staying readable with
        its withdrawal reason; the from entry's standing is recomputed from its
        remaining in-force notices and relations. Standing reads already issued are
        untouched.

        Args:
            relation_ref: Active relation to withdraw, e.g. REL-2026-0003.
            reason_code: Why the relation is withdrawn.
            note: Operator note stored as the withdrawal note.

        Returns:
            relation_ref, from_identifier_id, status withdrawn, the withdrawal reason
            code, note and instant, and standing_after with the recomputed standing.
        """
        if type(relation_ref) is not str:
            return _error(
                "invalid_parameter", "relation_ref must be a string", "relation_ref"
            )
        if (
            type(reason_code) is not str
            or reason_code not in RELATION_WITHDRAWAL_REASON_CODES
        ):
            return _error(
                "invalid_parameter",
                "reason_code must be one of %s"
                % ", ".join(RELATION_WITHDRAWAL_REASON_CODES),
                "reason_code",
            )
        if type(note) is not str or not note.strip():
            return _error("invalid_parameter", "note must not be blank", "note")
        relation = self.config.relations.get(relation_ref)
        if relation is None:
            return _error(
                "relation_not_found",
                "no relation with relation_ref %s" % relation_ref,
                "relation_ref",
            )
        if relation.status != "active":
            return _error(
                "relation_not_active",
                "%s is already %s" % (relation_ref, relation.status),
                "relation_ref",
            )
        identifier = self.config.identifiers.get(relation.from_identifier_id)
        if identifier is None:
            return _error(
                "identifier_not_found",
                "relation %s names from_identifier_id %s which is not on the watch "
                "list" % (relation_ref, relation.from_identifier_id),
                "relation_ref",
            )

        relation.status = "withdrawn"
        relation.withdrawal_reason_code = reason_code
        relation.withdrawal_note = note
        relation.withdrawn_at = self._now()
        self._touch(identifier)
        self._record_event(
            "supersession_withdrawn",
            identifier_id=identifier.identifier_id,
            relation_ref=relation_ref,
            detail={"withdrawal_reason_code": reason_code, "note": note},
        )
        return {
            "relation_ref": relation.relation_ref,
            "from_identifier_id": relation.from_identifier_id,
            "status": relation.status,
            "withdrawal_reason_code": relation.withdrawal_reason_code,
            "withdrawal_note": relation.withdrawal_note,
            "withdrawn_at": relation.withdrawn_at,
            "standing_after": self._compute_standing(identifier).model_dump(),
        }

    # -- standing reports -------------------------------------------------

    @tool
    def report_identifier_standing(
        self,
        identifiers: List[Dict[str, str]],
        as_of: Optional[str] = None,
        request_ref: Optional[str] = None,
    ) -> dict:
        """Issue an immutable standing read for one or more watched identifiers.

        Every supplied identifier must resolve to an active watch entry; an untracked
        or retired one is refused and named so it can be tracked first. A set mixing
        the DOI and the ISBN of the same work is reported as separate entries, never
        merged. as_of defaults to the desk clock, and its America/Chicago local date
        bounds which notices are in force: one dated that local date counts, a later
        one appears only in scheduled_notices.

        Args:
            identifiers: Objects each either {identifier_id} or {scheme, value};
                order is preserved in entries.
            as_of: Instant the standing is computed for, ISO 8601 with offset.
            request_ref: Opaque ReadingRoom/RequestDesk case key stored on the read.

        Returns:
            The read: standing_ref (the value to cite against a bibliography version),
            as_of, watch_currency_as_of, checked_at, status and entries carrying each
            standing_code, controlling notice, reliance_permitted, required_statement,
            cite_instead and the effective, scheduled and withdrawn notice lists.
        """
        if type(identifiers) is not list or not identifiers:
            return _error(
                "invalid_parameter",
                "identifiers must be a non-empty list of identifier objects",
                "identifiers",
            )
        if as_of is None:
            instant = self._now()
        else:
            if type(as_of) is not str:
                return _error(
                    "invalid_parameter",
                    "as_of must be an ISO 8601 instant string",
                    "as_of",
                )
            try:
                parsed = _parse_instant(as_of)
            except (ValueError, TypeError):
                return _error(
                    "invalid_parameter",
                    "as_of must be an ISO 8601 instant with a UTC offset",
                    "as_of",
                )
            instant = parsed.isoformat()
        _, err = self._check_optional_text(request_ref, "request_ref")
        if err is not None:
            return err

        resolved: List[TrackedIdentifier] = []
        for index, item in enumerate(identifiers):
            field = "identifiers[%d]" % index
            if type(item) is not dict:
                return _error(
                    "invalid_parameter",
                    "%s must be an object" % field,
                    field,
                )
            keys = set(item.keys())
            identifier = None
            if keys == {"identifier_id"}:
                if type(item["identifier_id"]) is not str:
                    return _error(
                        "invalid_parameter",
                        "%s.identifier_id must be a string" % field,
                        field,
                    )
                identifier = self.config.identifiers.get(item["identifier_id"])
                if identifier is None:
                    return _error(
                        "identifier_not_watched",
                        "not an active watch entry: identifier_id %s; track it with "
                        "track_identifier before reporting standing"
                        % item["identifier_id"],
                        "%s.identifier_id" % field,
                    )
            elif keys == {"scheme", "value"}:
                scheme = item["scheme"]
                value = item["value"]
                if type(scheme) is not str or type(value) is not str:
                    return _error(
                        "invalid_parameter",
                        "%s.scheme and %s.value must be strings" % (field, field),
                        field,
                    )
                if scheme not in SCHEMES:
                    return _error(
                        "invalid_parameter",
                        "%s.scheme must be one of doi, isbn, study_registration"
                        % field,
                        field,
                    )
                normalized = _normalize_for_scheme(scheme, value)
                if normalized is None:
                    return _error(
                        "invalid_identifier_value",
                        "%s.value %s does not match the %s shape"
                        % (field, value.strip(), scheme),
                        "%s.value" % field,
                    )
                for candidate in self.config.identifiers.values():
                    if (
                        candidate.scheme == scheme
                        and candidate.value == normalized
                        and candidate.status == "active"
                    ):
                        identifier = candidate
                        break
                if identifier is None:
                    return _error(
                        "identifier_not_watched",
                        "not an active watch entry: %s %s; track it with "
                        "track_identifier before reporting standing"
                        % (scheme, normalized),
                        "%s.value" % field,
                    )
            else:
                return _error(
                    "invalid_parameter",
                    "%s must be either {identifier_id} or {scheme, value}" % field,
                    field,
                )
            if identifier.status != "active":
                return _error(
                    "identifier_not_watched",
                    "%s is retired and is no longer reported as verified; re-track it "
                    "with a reactivation_justification to open a fresh watch entry"
                    % identifier.identifier_id,
                    field,
                )
            resolved.append(identifier)

        entries = [self._compute_standing(i, instant) for i in resolved]
        standing_ref = self._next_standing_ref()
        read = StandingRead(
            standing_ref=standing_ref,
            as_of=instant,
            request_ref=request_ref,
            watch_currency_as_of=self.config.watch_currency_as_of,
            checked_at=self._now(),
            status="active",
            entries=entries,
        )
        self.config.standing_reads[standing_ref] = read
        self._record_event(
            "standing_reported",
            standing_ref=standing_ref,
            detail={
                "identifiers": ",".join(e.identifier_id for e in entries),
                "standing_codes": ",".join(e.standing_code for e in entries),
            },
        )
        return self._standing_read_payload(read)

    @tool
    def get_standing_read(self, standing_ref: str) -> dict:
        """Read one standing read exactly as issued, never recomputing it.

        Args:
            standing_ref: Read key such as SR-2026-0001.

        Returns:
            The stored read: as_of, request_ref, watch_currency_as_of, checked_at,
            status (active or void), void reason and replaced_by_standing_ref, and
            every entry exactly as issued.
        """
        if type(standing_ref) is not str:
            return _error(
                "invalid_parameter",
                "standing_ref must be a string",
                "standing_ref",
            )
        read = self.config.standing_reads.get(standing_ref)
        if read is None:
            return _error(
                "standing_read_not_found",
                "no standing read with standing_ref %s" % standing_ref,
                "standing_ref",
            )
        return self._standing_read_payload(read)

    @tool
    def list_standing_reads(
        self,
        identifier_id: Optional[str] = None,
        request_ref: Optional[str] = None,
        as_of_from: Optional[str] = None,
        as_of_to: Optional[str] = None,
        status: Optional[Literal["active", "void"]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Find which standing read a bibliography version was built on.

        Filters are optional and combine with AND; the as_of window is inclusive on
        instants. Rows are ordered by checked_at descending.

        Args:
            identifier_id: Only reads whose entries include this watch entry.
            request_ref: Exact case key stored on the read.
            as_of_from: Inclusive lower bound on the read's as_of instant, ISO 8601.
            as_of_to: Inclusive upper bound on the read's as_of instant, ISO 8601.
            status: Restrict to active or void reads.
            limit: Page size, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            total, limit, offset and items ordered newest checked_at first; each row
            carries the read header, status and a compact per-entry summary. An empty
            page is a success.
        """
        for name, raw in (
            ("identifier_id", identifier_id),
            ("request_ref", request_ref),
            ("status", status),
        ):
            checked, err = self._check_optional_text(raw, name)
            if err is not None:
                return err
            if (
                name == "status"
                and checked is not None
                and checked not in READ_STATUSES
            ):
                return _error(
                    "invalid_parameter",
                    "status must be active or void",
                    "status",
                )

        lower = None
        if as_of_from is not None:
            if type(as_of_from) is not str:
                return _error(
                    "invalid_parameter",
                    "as_of_from must be an ISO 8601 instant",
                    "as_of_from",
                )
            try:
                lower = _parse_instant(as_of_from)
            except (ValueError, TypeError):
                return _error(
                    "invalid_parameter",
                    "as_of_from must be an ISO 8601 instant with a UTC offset",
                    "as_of_from",
                )
        upper = None
        if as_of_to is not None:
            if type(as_of_to) is not str:
                return _error(
                    "invalid_parameter",
                    "as_of_to must be an ISO 8601 instant",
                    "as_of_to",
                )
            try:
                upper = _parse_instant(as_of_to)
            except (ValueError, TypeError):
                return _error(
                    "invalid_parameter",
                    "as_of_to must be an ISO 8601 instant with a UTC offset",
                    "as_of_to",
                )
        if lower is not None and upper is not None and lower > upper:
            return _error(
                "invalid_parameter",
                "as_of_from %s is after as_of_to %s" % (as_of_from, as_of_to),
                "as_of_from",
            )

        page_limit, err = self._check_int(
            20 if limit is None else limit, "limit", 1, 100
        )
        if err is not None:
            return err
        page_offset, err = self._check_int(
            0 if offset is None else offset, "offset", 0, 1000000
        )
        if err is not None:
            return err

        rows = []
        for read in self.config.standing_reads.values():
            entry_ids = [e.identifier_id for e in read.entries]
            if identifier_id is not None and identifier_id not in entry_ids:
                continue
            if request_ref is not None and read.request_ref != request_ref:
                continue
            read_as_of = _parse_instant(read.as_of)
            if lower is not None and read_as_of < lower:
                continue
            if upper is not None and read_as_of > upper:
                continue
            if status is not None and read.status != status:
                continue
            rows.append(
                {
                    "standing_ref": read.standing_ref,
                    "as_of": read.as_of,
                    "request_ref": read.request_ref,
                    "watch_currency_as_of": read.watch_currency_as_of,
                    "checked_at": read.checked_at,
                    "status": read.status,
                    "void_reason_code": read.void_reason_code,
                    "replaced_by_standing_ref": read.replaced_by_standing_ref,
                    "entries": [
                        {
                            "identifier_id": e.identifier_id,
                            "scheme": e.scheme,
                            "value": e.value,
                            "standing_code": e.standing_code,
                        }
                        for e in read.entries
                    ],
                }
            )
        rows.sort(key=lambda r: (r["checked_at"], r["standing_ref"]), reverse=True)
        return {
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
            "items": rows[page_offset: page_offset + page_limit],
        }

    @tool
    def void_standing_read(
        self,
        standing_ref: str,
        reason_code: Literal["wrong_identifier_set", "wrong_as_of"],
        note: str,
        replaced_by_standing_ref: Optional[str] = None,
    ) -> dict:
        """Void a standing read built on a wrong identifier set or a wrong as_of.

        A read that is merely stale because a later notice landed is not voided: issue
        a fresh read instead. The voided read stays readable with its entries exactly
        as issued.

        Args:
            standing_ref: Active standing read to void.
            reason_code: Why the read is wrong.
            note: Operator note stored as the void note.
            replaced_by_standing_ref: The corrected active read that supersedes this
                one, when one was already issued.

        Returns:
            standing_ref, status void, the void reason code, note and replacement
            link, plus entries_retained exactly as issued.
        """
        if type(standing_ref) is not str:
            return _error(
                "invalid_parameter",
                "standing_ref must be a string",
                "standing_ref",
            )
        if type(reason_code) is not str or reason_code not in VOID_REASON_CODES:
            return _error(
                "invalid_parameter",
                "reason_code must be one of %s" % ", ".join(VOID_REASON_CODES),
                "reason_code",
            )
        if type(note) is not str or not note.strip():
            return _error("invalid_parameter", "note must not be blank", "note")
        read = self.config.standing_reads.get(standing_ref)
        if read is None:
            return _error(
                "standing_read_not_found",
                "no standing read with standing_ref %s" % standing_ref,
                "standing_ref",
            )
        if read.status != "active":
            return _error(
                "standing_read_not_active",
                "%s is already void" % standing_ref,
                "standing_ref",
            )
        replacement = None
        if replaced_by_standing_ref is not None:
            if type(replaced_by_standing_ref) is not str:
                return _error(
                    "invalid_parameter",
                    "replaced_by_standing_ref must be a string",
                    "replaced_by_standing_ref",
                )
            replacement = self.config.standing_reads.get(replaced_by_standing_ref)
            if replacement is None:
                return _error(
                    "standing_read_not_found",
                    "no standing read with standing_ref %s"
                    % replaced_by_standing_ref,
                    "replaced_by_standing_ref",
                )
            if replacement.status != "active":
                return _error(
                    "standing_read_not_active",
                    "%s is void and cannot replace another read"
                    % replaced_by_standing_ref,
                    "replaced_by_standing_ref",
                )
            if replaced_by_standing_ref == standing_ref:
                return _error(
                    "invalid_parameter",
                    "a read cannot replace itself",
                    "replaced_by_standing_ref",
                )

        read.status = "void"
        read.void_reason_code = reason_code
        read.void_note = note
        read.replaced_by_standing_ref = replaced_by_standing_ref
        self._record_event(
            "standing_voided",
            standing_ref=standing_ref,
            detail={"void_reason_code": reason_code, "note": note},
        )
        return {
            "standing_ref": read.standing_ref,
            "status": read.status,
            "void_reason_code": read.void_reason_code,
            "void_note": read.void_note,
            "replaced_by_standing_ref": read.replaced_by_standing_ref,
            "entries_retained": [
                {
                    "identifier_id": e.identifier_id,
                    "scheme": e.scheme,
                    "value": e.value,
                    "standing_code": e.standing_code,
                }
                for e in read.entries
            ],
        }

    @tool
    def list_notice_events(
        self,
        event_type: Optional[
            Literal[
                "identifier_tracked",
                "identifier_retired",
                "notice_recorded",
                "notice_corrected",
                "notice_withdrawn",
                "supersession_recorded",
                "supersession_withdrawn",
                "standing_reported",
                "standing_voided",
            ]
        ] = None,
        identifier_id: Optional[str] = None,
        notice_ref: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Read the append-only audit trail of every tracking, notice, relation and standing action.

        Filters are optional and combine with AND; the occurrence window is inclusive
        on instants. Nothing is ever updated or deleted.

        Args:
            event_type: Restrict to one event type.
            identifier_id: Restrict to events concerning this watch entry.
            notice_ref: Restrict to events concerning this notice.
            occurred_from: Inclusive lower bound on occurred_at, ISO 8601.
            occurred_to: Inclusive upper bound on occurred_at, ISO 8601.
            limit: Page size, default 50, maximum 200.
            offset: Rows to skip, default 0.

        Returns:
            total, limit, offset and items ordered newest occurred_at first; each row
            carries event_id, event_type, occurred_at, the related identifier, notice,
            relation and standing refs, and a compact detail object.
        """
        for name, raw in (
            ("event_type", event_type),
            ("identifier_id", identifier_id),
            ("notice_ref", notice_ref),
        ):
            checked, err = self._check_optional_text(raw, name)
            if err is not None:
                return err
            if (
                name == "event_type"
                and checked is not None
                and checked not in EVENT_TYPES
            ):
                return _error(
                    "invalid_parameter",
                    "event_type must be one of %s" % ", ".join(EVENT_TYPES),
                    "event_type",
                )

        lower = None
        if occurred_from is not None:
            if type(occurred_from) is not str:
                return _error(
                    "invalid_parameter",
                    "occurred_from must be an ISO 8601 instant",
                    "occurred_from",
                )
            try:
                lower = _parse_instant(occurred_from)
            except (ValueError, TypeError):
                return _error(
                    "invalid_parameter",
                    "occurred_from must be an ISO 8601 instant with a UTC offset",
                    "occurred_from",
                )
        upper = None
        if occurred_to is not None:
            if type(occurred_to) is not str:
                return _error(
                    "invalid_parameter",
                    "occurred_to must be an ISO 8601 instant",
                    "occurred_to",
                )
            try:
                upper = _parse_instant(occurred_to)
            except (ValueError, TypeError):
                return _error(
                    "invalid_parameter",
                    "occurred_to must be an ISO 8601 instant with a UTC offset",
                    "occurred_to",
                )
        if lower is not None and upper is not None and lower > upper:
            return _error(
                "invalid_parameter",
                "occurred_from %s is after occurred_to %s"
                % (occurred_from, occurred_to),
                "occurred_from",
            )

        page_limit, err = self._check_int(
            50 if limit is None else limit, "limit", 1, 200
        )
        if err is not None:
            return err
        page_offset, err = self._check_int(
            0 if offset is None else offset, "offset", 0, 1000000
        )
        if err is not None:
            return err

        rows = []
        for event in self.config.events:
            if event_type is not None and event.event_type != event_type:
                continue
            if identifier_id is not None and event.identifier_id != identifier_id:
                continue
            if notice_ref is not None and event.notice_ref != notice_ref:
                continue
            occurred = _parse_instant(event.occurred_at)
            if lower is not None and occurred < lower:
                continue
            if upper is not None and occurred > upper:
                continue
            rows.append(_event_payload(event))
        rows.sort(key=lambda r: (r["occurred_at"], r["event_id"]), reverse=True)
        return {
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
            "items": rows[page_offset: page_offset + page_limit],
        }


# --------------------------------------------------------------------------
# Module-level helpers
# --------------------------------------------------------------------------


def _parse_instant(text: str) -> datetime:
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a UTC offset")
    return parsed


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _normalize_isbn(raw: str) -> Optional[str]:
    compact = "".join(ch for ch in raw if ch.isdigit() or ch in "Xx")
    if len(compact) == 10:
        body = compact[:9]
        check_char = compact[9].upper()
        if not body.isdigit():
            return None
        total = sum((10 - i) * int(d) for i, d in enumerate(body))
        remainder = (11 - (total % 11)) % 11
        expected = "X" if remainder == 10 else str(remainder)
        if expected != check_char:
            return None
        digits13 = "978" + body
        total13 = sum(
            int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits13)
        )
        return digits13 + str((10 - (total13 % 10)) % 10)
    if len(compact) == 13:
        if not compact.isdigit():
            return None
        total13 = sum(
            int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(compact[:12])
        )
        if (10 - (total13 % 10)) % 10 != int(compact[12]):
            return None
        return compact
    return None


def _normalize_doi(raw: str) -> Optional[str]:
    value = raw.strip()
    lowered = value.lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if lowered.startswith(prefix):
            value = value[len(prefix):]
            break
    if "/" not in value:
        return None
    registrant, suffix = value.split("/", 1)
    if not registrant.lower().startswith("10."):
        return None
    rest = registrant[3:]
    if not rest.isdigit():
        return None
    if not suffix.strip():
        return None
    return "10." + rest + "/" + suffix


def _normalize_registration(raw: str) -> Optional[str]:
    value = raw.strip().upper()
    if len(value) == 11 and value.startswith("NCT") and value[3:].isdigit():
        return value
    if value.startswith("ISRCTN") and value[6:].isdigit() and len(value[6:]) == 8:
        return value
    if value.startswith("ACTRN") and value[5:].isdigit() and len(value[5:]) > 0:
        return value
    return None


def _normalize_for_scheme(scheme: str, raw: str) -> Optional[str]:
    if scheme == "doi":
        return _normalize_doi(raw)
    if scheme == "isbn":
        return _normalize_isbn(raw)
    if scheme == "study_registration":
        return _normalize_registration(raw)
    return None


def _detect_scheme(raw: str) -> Optional[str]:
    if _normalize_doi(raw) is not None:
        return "doi"
    if _normalize_isbn(raw) is not None:
        return "isbn"
    if _normalize_registration(raw) is not None:
        return "study_registration"
    return None


def _valid_date(text: str) -> Optional[str]:
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None
    if parsed.date().isoformat() != text:
        return None
    return text


def _event_payload(event: NoticeEvent) -> dict:
    return {
        "event_id": event.event_id,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at,
        "identifier_id": event.identifier_id,
        "notice_ref": event.notice_ref,
        "relation_ref": event.relation_ref,
        "standing_ref": event.standing_ref,
        "detail": event.detail,
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants an authoring Seed/Advance edit must preserve."""
    before_ids = before.get("identifiers") or {}
    after_ids = after.get("identifiers") or {}
    before_notices = before.get("notices") or {}
    after_notices = after.get("notices") or {}

    for notice_ref, notice in after_notices.items():
        identifier_id = notice.get("identifier_id")
        if identifier_id not in after_ids:
            raise ValueError(
                "notice %s names identifier_id %s which does not exist; "
                "add the watch entry first" % (notice_ref, identifier_id)
            )
        identifier = after_ids[identifier_id]
        if notice.get("scheme") != identifier.get("scheme"):
            raise ValueError(
                "notice %s echoes scheme %s but identifier %s has scheme %s; "
                "echo the affected identifier's scheme"
                % (
                    notice_ref,
                    notice.get("scheme"),
                    identifier_id,
                    identifier.get("scheme"),
                )
            )
        if notice.get("value") != identifier.get("value"):
            raise ValueError(
                "notice %s echoes value %s but identifier %s has value %s; "
                "echo the affected identifier's value"
                % (
                    notice_ref,
                    notice.get("value"),
                    identifier_id,
                    identifier.get("value"),
                )
            )
        prior = before_notices.get(notice_ref)
        if prior is not None:
            if prior.get("identifier_id") != identifier_id:
                raise ValueError(
                    "notice %s must not move between identifiers; withdraw it and "
                    "record a fresh notice instead" % notice_ref
                )
            if prior.get("status") != notice.get("status"):
                raise ValueError(
                    "notice %s status is committed history and cannot be edited by "
                    "authoring; status was %s and would become %s"
                    % (notice_ref, prior.get("status"), notice.get("status"))
                )

    for identifier_id, identifier in after_ids.items():
        prior = before_ids.get(identifier_id)
        if prior is None:
            continue
        if prior.get("scheme") != identifier.get("scheme"):
            raise ValueError(
                "identifier %s scheme is immutable; was %s and would become %s"
                % (identifier_id, prior.get("scheme"), identifier.get("scheme"))
            )
        if prior.get("value") != identifier.get("value"):
            raise ValueError(
                "identifier %s value is immutable; was %s and would become %s"
                % (identifier_id, prior.get("value"), identifier.get("value"))
            )

    for relation_ref, relation in (after.get("relations") or {}).items():
        from_id = relation.get("from_identifier_id")
        if from_id not in after_ids:
            raise ValueError(
                "relation %s names from_identifier_id %s which does not exist; "
                "add the watch entry first" % (relation_ref, from_id)
            )
        if relation.get("from_scheme") != after_ids[from_id].get("scheme"):
            raise ValueError(
                "relation %s echoes from_scheme %s but identifier %s has scheme %s"
                % (
                    relation_ref,
                    relation.get("from_scheme"),
                    from_id,
                    after_ids[from_id].get("scheme"),
                )
            )


AUTHORING_POLICY = {
    "seed": [
        "/identifiers",
        "/notices",
        "/relations",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/standing_reads",
        "/events",
        "/identifier_seq",
        "/notice_seq",
        "/relation_seq",
        "/standing_seq",
        "/event_seq",
        "/watch_currency_as_of",
    ],
    "collections": {
        "/identifiers": {
            "key": "identifier_id",
            "counter": "/identifier_seq",
            "counter_prefix": "TID-",
            "counter_offset": 0,
        },
        "/notices": {
            "key": "notice_ref",
            "counter": "/notice_seq",
            "counter_pattern": "^ERN-[0-9]{4}-([0-9]+)$",
            "counter_offset": 0,
        },
        "/relations": {
            "key": "relation_ref",
            "counter": "/relation_seq",
            "counter_pattern": "^REL-[0-9]{4}-([0-9]+)$",
            "counter_offset": 0,
        },
        "/standing_reads": {
            "key": "standing_ref",
            "counter": "/standing_seq",
            "counter_pattern": "^SR-[0-9]{4}-([0-9]+)$",
            "counter_offset": 0,
        },
    },
}


DATABASE_SCHEMA = [
    CorrectedFact,
    NoticeCorrection,
    TrackedIdentifier,
    CorrectionNotice,
    SupersessionRelation,
    NoticeEntry,
    StandingEntry,
    StandingRead,
    NoticeEvent,
    MainModel,
]

TOOL_CLASS = ErrataDesk
