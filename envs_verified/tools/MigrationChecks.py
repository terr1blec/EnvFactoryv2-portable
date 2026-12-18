"""MigrationChecks - independent data-steward audit desk for SQLiteMigrateLab.

Kestrel Freight, Manchester.  This member never opens a database: it owns CR-204's
acceptance specification, imports MigrationDB's real result and current source/target
rows, re-derives eligible-key coverage itself, and stores immutable audits for the
recovery lead.
"""

import hashlib
import json
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

STATUS_VOCABULARY = ("paid", "open", "void", "cancelled")
ELIGIBLE_STATUSES = ("paid", "open")
EXCLUDED_STATUSES = ("void", "cancelled")
ELIGIBLE_SET = frozenset(ELIGIBLE_STATUSES)
EXCLUDED_SET = frozenset(EXCLUDED_STATUSES)
OPERATION_STATUSES = ("committed", "rolled_back")
VERDICTS = ("pass", "fail", "inconclusive")

REQUIRED_CHECKS = [
    "target_schema_present",
    "source_to_target_key_coverage",
    "no_excluded_status_rows",
    "no_extra_target_rows",
    "foreign_key_clean",
    "counts_consistent",
]

FAILURE_CODE_ORDER = [
    "SHORT_COPY",
    "SCHEMA_MISSING",
    "REVISION_MISMATCH",
    "FK_VIOLATIONS",
    "EXTRA_TARGET_ROWS",
    "EXCLUDED_STATUS_COPIED",
    "COUNT_MISMATCH",
    "MIGRATION_ROLLED_BACK",
    "STALE_EVIDENCE",
    "EVIDENCE_INCOMPLETE",
]

OPENING_TIME = "2026-07-20T14:00:00+00:00"
MAX_FACT_PAGE_ROWS = 200


class _Refusal(Exception):
    """A controlled refusal; the state is never modified when one is raised."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", field + " must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", field + " must be an integer.", field)
    if value < minimum:
        raise _Refusal("INVALID_ARGUMENT", field + " must be at least " + str(minimum) + ".", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", field + " must be a boolean.", field)
    return value


def _digest(payload: dict) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


class CheckResult(BaseModel):
    check: str = Field(description="Name of one required acceptance check.")
    outcome: Literal["pass", "fail", "unknown"] = Field(description="Outcome of that check.")
    detail: str = Field(description="Short derived detail explaining the outcome.")


class AcceptanceSpecification(BaseModel):
    spec_id: str = Field(description="Specification identity, equal to the governed change_id.")
    change_id: str = Field(description="Change the rules apply to, e.g. CR-204.")
    spec_version: int = Field(description="Rule-set version, 1 at opening.")
    title: str = Field(description="Short business wording of the change.")
    base_revision: int = Field(description="Revision the change must start from, 17.")
    target_revision: int = Field(description="Revision a committed change must reach, 18.")
    target_table: str = Field(description="Table required after a commit, dispatch_orders_v2.")
    required_columns: List[str] = Field(description="Ordered required columns of the target table.")
    eligible_statuses: List[Literal["paid", "open"]] = Field(description="Statuses that must be covered.")
    excluded_statuses: List[Literal["void", "cancelled"]] = Field(description="Statuses that must never be copied.")
    key_column: str = Field(description="Coverage key column, order_id.")
    fk_child_column: str = Field(description="Foreign-key child column on the target table, depot_id.")
    fk_parent_table: str = Field(description="Foreign-key parent table, depots.")
    fk_parent_column: str = Field(description="Foreign-key parent key column, depot_id.")
    site_code: str = Field(description="Primary trial site, NTH.")
    trial_window_start: str = Field(description="ISO-8601 window start with offset.")
    trial_window_end: str = Field(description="ISO-8601 window end with offset.")
    required_checks: List[str] = Field(description="Closed ordered list of the six checks every audit reports.")
    registered_at: str = Field(description="ISO-8601 timestamp the specification was opened.")


class ResultImport(BaseModel):
    import_id: str = Field(description="Local identity per change, IMP-204-01, IMP-204-02, ...")
    change_id: str = Field(description="Change the evidence belongs to, e.g. CR-204.")
    observed_revision: int = Field(description="Revision MigrationDB observed, 17 or 18.")
    schema_present: bool = Field(description="Whether the peer's fresh query found the target table.")
    source_count: int = Field(description="Reported source row count; cross-checked against imported rows.")
    target_count: int = Field(description="Reported target row count; cross-checked when the schema is present.")
    missing_keys: List[str] = Field(description="Reported missing order IDs, stored as the bounded page delivered.")
    missing_next_offset: Optional[int] = Field(default=None, description="Offset of the next reported page, or null.")
    missing_truncated: bool = Field(description="Whether the reported missing-key list was truncated.")
    fk_violations: int = Field(description="Foreign-key violation count the peer derived.")
    evidence_digest: str = Field(description="Opaque peer digest; stored and compared, never recomputed here.")
    operation_status: Literal["committed", "rolled_back"] = Field(description="Peer outcome enum.")
    imported_at: str = Field(description="ISO-8601 import timestamp from current_time.")
    superseded_by_import_id: Optional[str] = Field(default=None, description="Newer import of the change, or null.")
    sequence: int = Field(default=0, description="Import order within the desk, used for newest-first reads.")


class KeyFact(BaseModel):
    fact_id: str = Field(description="Local identity of one imported row.")
    import_id: str = Field(description="Owning ResultImport.")
    side: Literal["source", "target"] = Field(description="source (dispatch_orders) or target (dispatch_orders_v2).")
    order_id: str = Field(description="Order key such as D-1002.")
    depot_id: str = Field(description="Depot key such as NTH, SOU or the absent ZZZ.")
    status: Optional[Literal["paid", "open", "void", "cancelled"]] = Field(default=None, description="Source rows only.")
    total_pence: Optional[int] = Field(default=None, description="Source rows only: integer GBP pence.")
    page_offset: int = Field(description="Offset within the side's fact set where this row was appended.")


class FactPage(BaseModel):
    page_id: str = Field(description="Local identity of one imported page.")
    import_id: str = Field(description="The ResultImport whose fact set this page extends.")
    side: Literal["source", "target"] = Field(description="source or target.")
    offset: int = Field(description="Offset the page started at; pages are contiguous from zero.")
    row_count: int = Field(description="Rows carried by the page.")
    truncated: bool = Field(description="Whether further rows follow; false marks the final page.")
    received_at: str = Field(description="ISO-8601 timestamp of the page import from current_time.")


class Audit(BaseModel):
    audit_id: str = Field(description="AUD-204-01 for the first audit of CR-204, incrementing per change.")
    change_id: str = Field(description="Change audited, CR-204.")
    import_id: str = Field(description="ResultImport the verdict was derived from.")
    verdict: Literal["pass", "fail", "inconclusive"] = Field(description="Closed verdict enum.")
    observed_revision: int = Field(description="Revision carried by the audited import.")
    evidence_digest: str = Field(description="Digest carried by the audited import, passed through.")
    eligible_count: int = Field(description="Imported source keys with status paid or open at audit time.")
    covered_count: int = Field(description="Eligible keys also present among imported target keys.")
    missing_keys: List[str] = Field(description="Snapshot of eligible keys absent from the target, sorted.")
    extra_target_keys: List[str] = Field(description="Snapshot of target keys that are not eligible source keys.")
    excluded_status_hits: List[str] = Field(description="Snapshot of target keys whose source row is void or cancelled.")
    target_count: int = Field(description="Target row count derived from imported target facts.")
    source_count: int = Field(description="Source row count derived from imported source facts.")
    fk_violations: int = Field(description="Foreign-key violation count carried by the audited import.")
    failure_codes: List[str] = Field(description="Closed failure-code catalogue in fixed order; empty only for pass.")
    checks_run: List[CheckResult] = Field(description="One entry per required check with its derived outcome.")
    created_at: str = Field(description="ISO-8601 audit timestamp from current_time.")
    sequence: int = Field(default=0, description="Audit order within the desk, used for newest-first reads.")


def _opening_specs() -> Dict[str, AcceptanceSpecification]:
    spec = AcceptanceSpecification(
        spec_id="CR-204",
        change_id="CR-204",
        spec_version=1,
        title="dispatch order schema v2 and backfill",
        base_revision=17,
        target_revision=18,
        target_table="dispatch_orders_v2",
        required_columns=[
            "order_id",
            "depot_id",
            "customer_ref",
            "dispatched_on",
            "total_pence",
            "status",
        ],
        eligible_statuses=["paid", "open"],
        excluded_statuses=["void", "cancelled"],
        key_column="order_id",
        fk_child_column="depot_id",
        fk_parent_table="depots",
        fk_parent_column="depot_id",
        site_code="NTH",
        trial_window_start="2026-07-20T15:00:00+01:00",
        trial_window_end="2026-07-20T16:00:00+01:00",
        required_checks=list(REQUIRED_CHECKS),
        registered_at=OPENING_TIME,
    )
    return {"CR-204": spec}


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Lab clock, ISO-8601 with offset.")
    acceptance_specs: Dict[str, AcceptanceSpecification] = Field(
        default_factory=_opening_specs, description="Steward-owned acceptance rules, keyed by change_id."
    )
    result_imports: Dict[str, ResultImport] = Field(
        default_factory=dict, description="Imported MigrationDB result readbacks, keyed by import_id."
    )
    key_facts: Dict[str, KeyFact] = Field(
        default_factory=dict, description="Imported source/target rows, keyed by fact_id."
    )
    fact_pages: Dict[str, FactPage] = Field(
        default_factory=dict, description="Imported page bookkeeping, keyed by page_id."
    )
    audits: Dict[str, Audit] = Field(default_factory=dict, description="Immutable audits, keyed by audit_id.")
    import_seq: Dict[str, int] = Field(default_factory=dict, description="Per-change import ID counter.")
    audit_seq: Dict[str, int] = Field(default_factory=dict, description="Per-change audit ID counter.")


AUTHORING_POLICY = {
    "seed": ["/acceptance_specs"],
    "advance": ["/result_imports", "/key_facts", "/fact_pages"],
    "protected": [
        "/acceptance_specs/*/change_id",
        "/acceptance_specs/*/spec_id",
        "/acceptance_specs/*/spec_version",
        "/acceptance_specs/*/base_revision",
        "/acceptance_specs/*/target_revision",
        "/audits",
        "/import_seq",
        "/audit_seq",
    ],
    "collections": {
        "/result_imports": {"key": "import_id"},
        "/key_facts": {"key": "fact_id"},
        "/fact_pages": {"key": "page_id"},
        "/audits": {"key": "audit_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the MigrationChecks state."""
    state = MainModel(**after)
    for key, spec in state.acceptance_specs.items():
        if key != spec.change_id:
            raise ValueError(
                "acceptance_specs[" + key + "].change_id must equal the key, got " + spec.change_id
            )
        if spec.spec_id != spec.change_id:
            raise ValueError(
                "acceptance_specs[" + key + "].spec_id must equal change_id " + spec.change_id
            )
        if spec.base_revision >= spec.target_revision:
            raise ValueError(
                "acceptance_specs[" + key + "].target_revision "
                + str(spec.target_revision)
                + " must exceed base_revision "
                + str(spec.base_revision)
            )
        overlap = sorted(set(spec.eligible_statuses) & set(spec.excluded_statuses))
        if overlap:
            raise ValueError(
                "acceptance_specs[" + key + "].excluded_statuses must not repeat eligible statuses "
                + str(overlap)
            )
    for key, fact in state.key_facts.items():
        if fact.import_id not in state.result_imports:
            raise ValueError(
                "key_facts[" + key + "].import_id " + fact.import_id
                + " has no result_imports entry; accepted values are existing import IDs"
            )
        if fact.side == "source" and fact.status not in STATUS_VOCABULARY:
            raise ValueError(
                "key_facts[" + key + "].status must be one of "
                + ", ".join(STATUS_VOCABULARY) + " for a source row"
            )
    for key, page in state.fact_pages.items():
        if page.import_id not in state.result_imports:
            raise ValueError(
                "fact_pages[" + key + "].import_id " + page.import_id
                + " has no result_imports entry; accepted values are existing import IDs"
            )
    for key, audit in state.audits.items():
        if key != audit.audit_id:
            raise ValueError("audits[" + key + "].audit_id must equal the key, got " + audit.audit_id)
        if audit.import_id not in state.result_imports:
            raise ValueError(
                "audits[" + key + "].import_id " + audit.import_id
                + " has no result_imports entry; accepted values are existing import IDs"
            )
        unknown = [code for code in audit.failure_codes if code not in FAILURE_CODE_ORDER]
        if unknown:
            raise ValueError(
                "audits[" + key + "].failure_codes contains unknown codes " + str(unknown)
            )


class MigrationChecks:
    """Independent audit desk for CR-204: imports real results, decides acceptance."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ------------------------------------------------------------- state helpers
    @staticmethod
    def _facts(st: MainModel, import_id: str, side: str) -> List[KeyFact]:
        rows = [f for f in st.key_facts.values() if f.import_id == import_id and f.side == side]
        rows.sort(key=lambda f: f.order_id)
        return rows

    @staticmethod
    def _pages(st: MainModel, import_id: str, side: str) -> List[FactPage]:
        pages = [p for p in st.fact_pages.values() if p.import_id == import_id and p.side == side]
        pages.sort(key=lambda p: p.offset)
        return pages

    def _side_complete(self, st: MainModel, imp: ResultImport, side: str) -> bool:
        pages = self._pages(st, imp.import_id, side)
        if not pages:
            reported = imp.source_count if side == "source" else imp.target_count
            return reported == 0
        return not pages[-1].truncated

    def _spec(self, change_id: str, spec_version: Optional[int] = None) -> AcceptanceSpecification:
        cid = _require_text(change_id, "change_id")
        spec = self.config.acceptance_specs.get(cid)
        if spec is None:
            known = ", ".join(sorted(self.config.acceptance_specs)) or "none"
            raise _Refusal(
                "SPEC_NOT_FOUND",
                "No acceptance specification for change_id " + cid + "; known change IDs: " + known + ".",
                "change_id",
            )
        if spec_version is not None:
            version = _require_int(spec_version, "spec_version", 1)
            if version != spec.spec_version:
                raise _Refusal(
                    "SPEC_VERSION_NOT_FOUND",
                    "change_id " + cid + " has specification version "
                    + str(spec.spec_version) + ", not version " + str(version) + ".",
                    "spec_version",
                )
        return spec

    def _current_import(self, st: MainModel, change_id: str) -> ResultImport:
        rows = [
            i
            for i in st.result_imports.values()
            if i.change_id == change_id and i.superseded_by_import_id is None
        ]
        if not rows:
            raise _Refusal(
                "IMPORT_NOT_FOUND",
                "Change " + change_id + " has no result import to use; call import_result first.",
                "change_id",
            )
        rows.sort(key=lambda i: i.sequence)
        return rows[-1]

    def _pick_import(self, st: MainModel, change_id: str, import_id: Optional[str]) -> ResultImport:
        if import_id is None:
            return self._current_import(st, change_id)
        iid = _require_text(import_id, "import_id")
        imp = st.result_imports.get(iid)
        if imp is None:
            raise _Refusal("IMPORT_NOT_FOUND", "No result import with import_id " + iid + ".", "import_id")
        if imp.change_id != change_id:
            raise _Refusal(
                "IMPORT_NOT_FOUND",
                "import_id " + iid + " belongs to change " + imp.change_id
                + ", not " + change_id + ".",
                "import_id",
            )
        return imp

    @staticmethod
    def _change_token(change_id: str) -> str:
        tail = change_id.rsplit("-", 1)[-1]
        return tail if tail.isdigit() else "0"

    def _next_import_id(self, st: MainModel, change_id: str) -> str:
        token = self._change_token(change_id)
        seq = st.import_seq.get(change_id, 0)
        while True:
            seq += 1
            candidate = "IMP-" + token + "-" + str(seq).zfill(2)
            if candidate not in st.result_imports:
                break
        st.import_seq[change_id] = seq
        return candidate

    def _next_audit_id(self, st: MainModel, change_id: str) -> str:
        token = self._change_token(change_id)
        seq = st.audit_seq.get(change_id, 0)
        while True:
            seq += 1
            candidate = "AUD-" + token + "-" + str(seq).zfill(2)
            if candidate not in st.audits:
                break
        st.audit_seq[change_id] = seq
        return candidate

    def _derive(self, st: MainModel, imp: ResultImport) -> dict:
        source_rows = self._facts(st, imp.import_id, "source")
        target_rows = self._facts(st, imp.import_id, "target")
        status_by_key = {row.order_id: row.status for row in source_rows}
        eligible = sorted([row.order_id for row in source_rows if row.status in ELIGIBLE_SET])
        target_keys = sorted([row.order_id for row in target_rows])
        eligible_set = set(eligible)
        target_set = set(target_keys)
        missing = sorted(eligible_set - target_set)
        extra = sorted([key for key in target_set if key not in eligible_set])
        excluded_hits = sorted([key for key in target_set if status_by_key.get(key) in EXCLUDED_SET])
        reported = list(imp.missing_keys)
        # The peer's missing-key report is only cross-checked on committed evidence whose
        # fresh query found the target table. A rollback at the base revision, or an
        # absent target table, carries no meaningful key report, so it may not make the
        # evidence inconclusive.
        reported_checked = imp.operation_status == "committed" and imp.schema_present
        if not reported_checked:
            reported_disagrees = False
        elif imp.missing_truncated:
            reported_disagrees = not set(reported).issubset(eligible_set - target_set)
        else:
            reported_disagrees = sorted(set(reported)) != missing
        return {
            "source_rows": source_rows,
            "target_rows": target_rows,
            "eligible": eligible,
            "covered": sorted(eligible_set & target_set),
            "missing": missing,
            "extra": extra,
            "excluded_hits": excluded_hits,
            "source_count_derived": len(source_rows),
            "target_count_derived": len(target_rows),
            "source_facts_complete": self._side_complete(st, imp, "source"),
            "target_facts_complete": self._side_complete(st, imp, "target"),
            "reported_missing_disagrees": reported_disagrees,
            "reported_missing_checked": reported_checked,
        }

    @staticmethod
    def _effective_target_count(imp: ResultImport, derived: dict) -> int:
        if imp.schema_present:
            return derived["target_count_derived"]
        return imp.target_count

    # --------------------------------------------------------------- serializers
    @staticmethod
    def _spec_view(spec: AcceptanceSpecification) -> dict:
        return {
            "spec_id": spec.spec_id,
            "change_id": spec.change_id,
            "spec_version": spec.spec_version,
            "title": spec.title,
            "base_revision": spec.base_revision,
            "target_revision": spec.target_revision,
            "target_table": spec.target_table,
            "required_columns": list(spec.required_columns),
            "eligible_statuses": list(spec.eligible_statuses),
            "excluded_statuses": list(spec.excluded_statuses),
            "key_column": spec.key_column,
            "fk_child_column": spec.fk_child_column,
            "fk_parent_table": spec.fk_parent_table,
            "fk_parent_column": spec.fk_parent_column,
            "site_code": spec.site_code,
            "trial_window_start": spec.trial_window_start,
            "trial_window_end": spec.trial_window_end,
            "required_checks": list(spec.required_checks),
            "registered_at": spec.registered_at,
        }

    @staticmethod
    def _import_view(imp: ResultImport, created: bool) -> dict:
        return {
            "import_id": imp.import_id,
            "change_id": imp.change_id,
            "observed_revision": imp.observed_revision,
            "schema_present": imp.schema_present,
            "source_count": imp.source_count,
            "target_count": imp.target_count,
            "missing_keys": list(imp.missing_keys),
            "missing_next_offset": imp.missing_next_offset,
            "missing_truncated": imp.missing_truncated,
            "fk_violations": imp.fk_violations,
            "evidence_digest": imp.evidence_digest,
            "operation_status": imp.operation_status,
            "imported_at": imp.imported_at,
            "created": created,
            "superseded_by_import_id": imp.superseded_by_import_id,
        }

    @staticmethod
    def _page_slice(values: List[str], offset: int, limit: int) -> dict:
        page = values[offset : offset + limit]
        end = offset + len(page)
        truncated = end < len(values)
        return {
            "items": page,
            "offset": offset,
            "limit": limit,
            "next_offset": end if truncated else None,
            "truncated": truncated,
        }

    # ------------------------------------------------------------------- tools
    @tool
    def get_acceptance_spec(self, change_id: str, spec_version: Optional[int] = None) -> dict:
        """Read the steward-owned acceptance rules for a change.

        Args:
            change_id: Change whose rules are wanted, e.g. CR-204.
            spec_version: Rule-set version; omit to read the latest version.

        Returns:
            The structural rules only (revisions, target table and columns, eligible and
            excluded statuses, key and foreign-key columns, trial window and required
            checks). It never carries an expected count, digest or missing-key list.
        """
        try:
            return self._spec_view(self._spec(change_id, spec_version))
        except _Refusal as exc:
            return exc.envelope()


    @tool
    def import_result(
        self,
        change_id: str,
        observed_revision: int,
        schema_present: bool,
        source_count: int,
        target_count: int,
        missing_keys: List[str],
        missing_truncated: bool,
        fk_violations: int,
        evidence_digest: str,
        operation_status: Literal["committed", "rolled_back"],
        missing_next_offset: Optional[int] = None,
    ) -> dict:
        """Import MigrationDB's actual result readback as desk evidence for one change.

        Args:
            change_id: Change the evidence belongs to; must have a stored specification.
            observed_revision: Revision the peer observed, either base 17 or target 18.
            schema_present: Whether the peer's fresh query found dispatch_orders_v2.
            source_count: Source row count the peer reported, non-negative.
            target_count: Target row count the peer reported, non-negative, 0 when absent.
            missing_keys: Order-ID strings the peer reported missing, as one bounded page.
            missing_truncated: Whether that reported missing-key list was truncated.
            fk_violations: Foreign-key violation count the peer derived, non-negative.
            evidence_digest: Opaque peer digest identifying the readback; compared, never recomputed.
            operation_status: committed or rolled_back.
            missing_next_offset: Offset of the next reported page; omit or null when complete.

        Returns:
            The stored import with import_id, the received fields and created false on an
            exact replay. Pass the import_id to import_key_facts, run_audit and verify_coverage.
        """
        try:
            spec = self._spec(change_id)
            cid = spec.change_id
            revision = _require_int(observed_revision, "observed_revision", 0)
            if revision not in (spec.base_revision, spec.target_revision):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "observed_revision " + str(revision) + " is neither base_revision "
                    + str(spec.base_revision) + " nor target_revision " + str(spec.target_revision)
                    + " for " + cid + ".",
                    "observed_revision",
                )
            schema_flag = _require_bool(schema_present, "schema_present")
            src_count = _require_int(source_count, "source_count", 0)
            tgt_count = _require_int(target_count, "target_count", 0)
            if not isinstance(missing_keys, list):
                raise _Refusal("INVALID_ARGUMENT", "missing_keys must be an array of order-ID strings.", "missing_keys")
            keys = [_require_text(key, "missing_keys") for key in missing_keys]
            truncated = _require_bool(missing_truncated, "missing_truncated")
            if missing_next_offset is None:
                next_offset = len(keys) if truncated else None
            else:
                next_offset = _require_int(missing_next_offset, "missing_next_offset", 0)
                if not truncated:
                    next_offset = None
            if truncated and next_offset is not None and next_offset < len(keys):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "missing_next_offset " + str(next_offset) + " cannot precede the "
                    + str(len(keys)) + " reported missing keys.",
                    "missing_next_offset",
                )
            fk = _require_int(fk_violations, "fk_violations", 0)
            digest = _require_text(evidence_digest, "evidence_digest")
            status = _require_text(operation_status, "operation_status")
            if status not in OPERATION_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "operation_status must be one of " + ", ".join(OPERATION_STATUSES) + ".",
                    "operation_status",
                )
            if status == "rolled_back" and revision == spec.target_revision:
                raise _Refusal(
                    "INCONSISTENT_EVIDENCE",
                    "operation_status rolled_back cannot be reported at observed_revision "
                    + str(revision) + "; a rollback leaves the base revision "
                    + str(spec.base_revision) + ".",
                    "observed_revision",
                )
            st = self.config.model_copy(deep=True)
            for existing in sorted(st.result_imports.values(), key=lambda i: i.sequence):
                if (
                    existing.change_id == cid
                    and existing.observed_revision == revision
                    and existing.evidence_digest == digest
                ):
                    return self._import_view(existing, False)
            sequence = max([i.sequence for i in st.result_imports.values()] or [0]) + 1
            new_id = self._next_import_id(st, cid)
            record = ResultImport(
                import_id=new_id,
                change_id=cid,
                observed_revision=revision,
                schema_present=schema_flag,
                source_count=src_count,
                target_count=tgt_count,
                missing_keys=keys,
                missing_next_offset=next_offset,
                missing_truncated=truncated,
                fk_violations=fk,
                evidence_digest=digest,
                operation_status=status,
                imported_at=st.current_time,
                superseded_by_import_id=None,
                sequence=sequence,
            )
            for other in st.result_imports.values():
                if other.change_id == cid and other.superseded_by_import_id is None:
                    other.superseded_by_import_id = new_id
            st.result_imports[new_id] = record
            MainModel(**st.model_dump())
            response = self._import_view(record, True)
            json.dumps(response)
            self.config = st
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_key_facts(
        self,
        import_id: str,
        side: Literal["source", "target"],
        rows: List[Dict[str, Union[str, int]]],
        offset: int,
        truncated: bool,
    ) -> dict:
        """Import one page of the peer's current source or target rows for a stored import.

        Args:
            import_id: Import the page belongs to, e.g. IMP-204-01.
            side: source (dispatch_orders) or target (dispatch_orders_v2).
            rows: Source rows need order_id, depot_id, status (paid/open/void/cancelled) and
                total_pence in integer pence; target rows need order_id and depot_id. At most
                200 rows per call and no repeated order_id.
            offset: Zero-based offset; must equal the rows already stored for that import and side.
            truncated: True when further rows follow; false completes that side's fact set.

        Returns:
            rows_stored, next_offset and fact_set_complete for that side plus created false on an
            exact replay. A completed side refuses further pages; an unfinished side blocks a pass.
        """
        try:
            iid = _require_text(import_id, "import_id")
            if iid not in self.config.result_imports:
                raise _Refusal(
                    "IMPORT_NOT_FOUND",
                    "No result import with import_id " + iid + "; call import_result first.",
                    "import_id",
                )
            sd = _require_text(side, "side")
            if sd not in ("source", "target"):
                raise _Refusal("INVALID_ARGUMENT", "side must be one of source, target.", "side")
            start = _require_int(offset, "offset", 0)
            page_truncated = _require_bool(truncated, "truncated")
            if not isinstance(rows, list):
                raise _Refusal("INVALID_ARGUMENT", "rows must be an array of row objects.", "rows")
            if len(rows) > MAX_FACT_PAGE_ROWS:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "rows carries " + str(len(rows)) + " rows; a page may carry at most "
                    + str(MAX_FACT_PAGE_ROWS) + ".",
                    "rows",
                )
            parsed = []
            seen = set()
            for index, row in enumerate(rows):
                if not isinstance(row, dict):
                    raise _Refusal("INVALID_ARGUMENT", "rows[" + str(index) + "] must be an object.", "rows")
                order_id = _require_text(row.get("order_id"), "rows[" + str(index) + "].order_id")
                depot_id = _require_text(row.get("depot_id"), "rows[" + str(index) + "].depot_id")
                if order_id in seen:
                    raise _Refusal(
                        "DUPLICATE_KEY",
                        "rows[" + str(index) + "].order_id " + order_id + " repeats within this page.",
                        "rows",
                    )
                seen.add(order_id)
                if sd == "source":
                    row_status = row.get("status")
                    if row_status not in STATUS_VOCABULARY:
                        raise _Refusal(
                            "INVALID_ARGUMENT",
                            "rows[" + str(index) + "].status must be one of "
                            + ", ".join(STATUS_VOCABULARY) + ".",
                            "rows",
                        )
                    total = _require_int(row.get("total_pence"), "rows[" + str(index) + "].total_pence", 0)
                    parsed.append((order_id, depot_id, row_status, total))
                else:
                    parsed.append((order_id, depot_id, None, None))
            st = self.config.model_copy(deep=True)
            imp = st.result_imports[iid]
            stored = self._facts(st, iid, sd)
            pages = self._pages(st, iid, sd)
            existing_page = None
            for page in pages:
                if page.offset == start:
                    existing_page = page
                    break
            if existing_page is not None:
                held = set()
                for fact in stored:
                    if fact.page_offset != start:
                        continue
                    if sd == "source":
                        held.add((fact.order_id, fact.depot_id, fact.status, fact.total_pence))
                    else:
                        held.add((fact.order_id, fact.depot_id))
                incoming = set()
                for item in parsed:
                    if sd == "source":
                        incoming.add(item)
                    else:
                        incoming.add((item[0], item[1]))
                if existing_page.row_count == len(parsed) and existing_page.truncated == page_truncated and held == incoming:
                    return {
                        "import_id": iid,
                        "side": sd,
                        "offset": start,
                        "rows_in_page": existing_page.row_count,
                        "rows_stored": len(stored),
                        "next_offset": start + existing_page.row_count,
                        "fact_set_complete": self._side_complete(st, imp, sd),
                        "created": False,
                        "received_at": existing_page.received_at,
                    }
                raise _Refusal(
                    "PAGE_CONFLICT",
                    "offset " + str(start) + " already holds a different " + sd + " page for "
                    + iid + "; stored pages are immutable.",
                    "offset",
                )
            if start != len(stored):
                raise _Refusal(
                    "PAGE_OFFSET_MISMATCH",
                    "offset " + str(start) + " does not continue the " + sd + " fact set for "
                    + iid + ", which holds " + str(len(stored)) + " rows.",
                    "offset",
                )
            if pages and not pages[-1].truncated:
                raise _Refusal(
                    "FACT_SET_COMPLETE",
                    "The " + sd + " fact set for " + iid
                    + " is already complete; import a new result to carry changed facts.",
                    "side",
                )
            clashes = sorted(set(fact.order_id for fact in stored) & set(item[0] for item in parsed))
            if clashes:
                raise _Refusal(
                    "DUPLICATE_KEY",
                    "rows repeat order IDs already stored for " + iid + " " + sd + ": "
                    + ", ".join(clashes[:5]) + ".",
                    "rows",
                )
            received_at = st.current_time
            for order_id, depot_id, row_status, total in parsed:
                fid = iid + ":" + sd + ":" + order_id
                st.key_facts[fid] = KeyFact(
                    fact_id=fid,
                    import_id=iid,
                    side=sd,
                    order_id=order_id,
                    depot_id=depot_id,
                    status=row_status,
                    total_pence=total,
                    page_offset=start,
                )
            pid = iid + ":" + sd + ":" + str(start)
            st.fact_pages[pid] = FactPage(
                page_id=pid,
                import_id=iid,
                side=sd,
                offset=start,
                row_count=len(parsed),
                truncated=page_truncated,
                received_at=received_at,
            )
            MainModel(**st.model_dump())
            complete = self._side_complete(st, st.result_imports[iid], sd)
            response = {
                "import_id": iid,
                "side": sd,
                "offset": start,
                "rows_in_page": len(parsed),
                "rows_stored": len(self._facts(st, iid, sd)),
                "next_offset": start + len(parsed),
                "fact_set_complete": complete,
                "created": True,
                "received_at": received_at,
            }
            json.dumps(response)
            self.config = st
            return response
        except _Refusal as exc:
            return exc.envelope()

    def _evaluate(self, spec: AcceptanceSpecification, imp: ResultImport, derived: dict) -> dict:
        incomplete = []
        if not derived["source_facts_complete"]:
            incomplete.append("imported source fact set is incomplete")
        if not derived["target_facts_complete"]:
            incomplete.append("imported target fact set is incomplete")
        if imp.source_count != derived["source_count_derived"]:
            incomplete.append(
                "reported source_count " + str(imp.source_count) + " differs from "
                + str(derived["source_count_derived"]) + " imported source rows"
            )
        if imp.schema_present and imp.target_count != derived["target_count_derived"]:
            incomplete.append(
                "reported target_count " + str(imp.target_count) + " differs from "
                + str(derived["target_count_derived"]) + " imported target rows"
            )
        if derived["reported_missing_checked"] and derived["reported_missing_disagrees"]:
            incomplete.append("reported missing_keys disagree with the imported rows")
        stale = imp.superseded_by_import_id is not None
        eligible_count = len(derived["eligible"])
        covered_count = len(derived["covered"])
        missing = derived["missing"]
        extra = derived["extra"]
        excluded_hits = derived["excluded_hits"]
        effective_target = self._effective_target_count(imp, derived)
        evidence_ok = not stale and not incomplete
        rolled_back = imp.operation_status == "rolled_back"
        checks = []
        if imp.schema_present:
            checks.append(
                CheckResult(
                    check="target_schema_present",
                    outcome="pass",
                    detail=spec.target_table + " present at revision " + str(imp.observed_revision),
                )
            )
        elif rolled_back:
            checks.append(
                CheckResult(
                    check="target_schema_present",
                    outcome="pass",
                    detail=spec.target_table + " absent after rollback at revision " + str(imp.observed_revision),
                )
            )
        else:
            checks.append(
                CheckResult(
                    check="target_schema_present",
                    outcome="fail",
                    detail=spec.target_table + " absent after a committed run",
                )
            )
        if not evidence_ok:
            reason = "imported facts are not usable for this check"
            checks.append(CheckResult(check="source_to_target_key_coverage", outcome="unknown", detail=reason))
            checks.append(CheckResult(check="no_excluded_status_rows", outcome="unknown", detail=reason))
            checks.append(CheckResult(check="no_extra_target_rows", outcome="unknown", detail=reason))
            checks.append(
                CheckResult(
                    check="foreign_key_clean",
                    outcome="pass" if imp.fk_violations == 0 else "fail",
                    detail=str(imp.fk_violations) + " foreign-key violations carried by the import",
                )
            )
            checks.append(CheckResult(check="counts_consistent", outcome="unknown", detail=reason))
        elif rolled_back:
            after = "not evaluated after a rollback"
            checks.append(CheckResult(check="source_to_target_key_coverage", outcome="unknown", detail=after))
            checks.append(CheckResult(check="no_excluded_status_rows", outcome="unknown", detail=after))
            checks.append(CheckResult(check="no_extra_target_rows", outcome="unknown", detail=after))
            checks.append(
                CheckResult(
                    check="foreign_key_clean",
                    outcome="pass" if imp.fk_violations == 0 else "fail",
                    detail=str(imp.fk_violations) + " foreign-key violations carried by the import",
                )
            )
            checks.append(CheckResult(check="counts_consistent", outcome="unknown", detail=after))
        else:
            checks.append(
                CheckResult(
                    check="source_to_target_key_coverage",
                    outcome="pass" if not missing else "fail",
                    detail=str(covered_count) + " of " + str(eligible_count) + " eligible keys covered",
                )
            )
            checks.append(
                CheckResult(
                    check="no_excluded_status_rows",
                    outcome="pass" if not excluded_hits else "fail",
                    detail="no void or cancelled source keys in target" if not excluded_hits
                    else "excluded-status keys in target: " + ", ".join(excluded_hits[:5]),
                )
            )
            checks.append(
                CheckResult(
                    check="no_extra_target_rows",
                    outcome="pass" if not extra else "fail",
                    detail="every target key is an eligible source key" if not extra
                    else "target keys with no eligible source row: " + ", ".join(extra[:5]),
                )
            )
            checks.append(
                CheckResult(
                    check="foreign_key_clean",
                    outcome="pass" if imp.fk_violations == 0 else "fail",
                    detail=str(imp.fk_violations) + " foreign-key violations carried by the import",
                )
            )
            checks.append(
                CheckResult(
                    check="counts_consistent",
                    outcome="pass" if effective_target == eligible_count else "fail",
                    detail="target_count " + str(effective_target) + " equals eligible_count "
                    + str(eligible_count) if effective_target == eligible_count
                    else "target_count " + str(effective_target) + " differs from eligible_count "
                    + str(eligible_count),
                )
            )
        codes = []
        if stale:
            codes.append("STALE_EVIDENCE")
        if incomplete:
            codes.append("EVIDENCE_INCOMPLETE")
        if evidence_ok and rolled_back:
            codes.append("MIGRATION_ROLLED_BACK")
        if evidence_ok and not rolled_back:
            if missing:
                codes.append("SHORT_COPY")
            if not imp.schema_present:
                codes.append("SCHEMA_MISSING")
            if imp.observed_revision != spec.target_revision:
                codes.append("REVISION_MISMATCH")
            if imp.fk_violations > 0:
                codes.append("FK_VIOLATIONS")
            if extra:
                codes.append("EXTRA_TARGET_ROWS")
            if excluded_hits:
                codes.append("EXCLUDED_STATUS_COPIED")
            if imp.schema_present and effective_target != eligible_count:
                codes.append("COUNT_MISMATCH")
        present = set(codes)
        ordered = [code for code in FAILURE_CODE_ORDER if code in present]
        if not evidence_ok:
            verdict = "inconclusive"
        elif ordered:
            verdict = "fail"
        else:
            verdict = "pass"
        return {"verdict": verdict, "failure_codes": ordered, "checks_run": checks}

    def _audit_view(self, st: MainModel, audit: Audit, missing_limit: int, missing_offset: int) -> dict:
        page = self._page_slice(audit.missing_keys, missing_offset, missing_limit)
        owner = st.result_imports.get(audit.import_id)
        evidence_current = owner is not None and owner.superseded_by_import_id is None
        latest = max([a.sequence for a in st.audits.values() if a.change_id == audit.change_id] or [0])
        extra = audit.extra_target_keys
        excluded = audit.excluded_status_hits
        return {
            "audit_id": audit.audit_id,
            "change_id": audit.change_id,
            "import_id": audit.import_id,
            "verdict": audit.verdict,
            "observed_revision": audit.observed_revision,
            "evidence_digest": audit.evidence_digest,
            "eligible_count": audit.eligible_count,
            "covered_count": audit.covered_count,
            "missing_key_count": len(audit.missing_keys),
            "missing_keys": page["items"],
            "missing_offset": page["offset"],
            "missing_limit": page["limit"],
            "missing_next_offset": page["next_offset"],
            "missing_truncated": page["truncated"],
            "extra_target_keys": extra[:100],
            "extra_target_key_count": len(extra),
            "extra_target_keys_truncated": len(extra) > 100,
            "excluded_status_hits": excluded[:100],
            "excluded_status_hit_count": len(excluded),
            "excluded_status_hits_truncated": len(excluded) > 100,
            "source_count": audit.source_count,
            "target_count": audit.target_count,
            "fk_violations": audit.fk_violations,
            "failure_codes": list(audit.failure_codes),
            "checks_run": [
                {"check": c.check, "outcome": c.outcome, "detail": c.detail} for c in audit.checks_run
            ],
            "created_at": audit.created_at,
            "is_latest": audit.sequence == latest,
            "evidence_current": evidence_current,
        }

    @tool
    def run_audit(self, change_id: str, import_id: Optional[str] = None) -> dict:
        """Run the independent acceptance audit on an imported result and store the verdict.

        Args:
            change_id: Change to audit, e.g. CR-204.
            import_id: Import to audit; omit to audit the change's current import.

        Returns:
            The stored audit with audit_id, verdict, observed_revision, evidence_digest,
            eligible/covered counts, the leading missing keys (100 per page), failure_codes and
            checks_run. Incomplete or stale evidence yields an inconclusive audit, never a refusal.
        """
        try:
            spec = self._spec(change_id)
            cid = spec.change_id
            st = self.config.model_copy(deep=True)
            imp = self._pick_import(st, cid, import_id)
            derived = self._derive(st, imp)
            evaluation = self._evaluate(spec, imp, derived)
            audit_id = self._next_audit_id(st, cid)
            sequence = max([a.sequence for a in st.audits.values()] or [0]) + 1
            audit = Audit(
                audit_id=audit_id,
                change_id=cid,
                import_id=imp.import_id,
                verdict=evaluation["verdict"],
                observed_revision=imp.observed_revision,
                evidence_digest=imp.evidence_digest,
                eligible_count=len(derived["eligible"]),
                covered_count=len(derived["covered"]),
                missing_keys=list(derived["missing"]),
                extra_target_keys=list(derived["extra"]),
                excluded_status_hits=list(derived["excluded_hits"]),
                target_count=derived["target_count_derived"],
                source_count=derived["source_count_derived"],
                fk_violations=imp.fk_violations,
                failure_codes=list(evaluation["failure_codes"]),
                checks_run=list(evaluation["checks_run"]),
                created_at=st.current_time,
                sequence=sequence,
            )
            st.audits[audit_id] = audit
            MainModel(**st.model_dump())
            response = self._audit_view(st, audit, 100, 0)
            json.dumps(response)
            self.config = st
            return response
        except _Refusal as exc:
            return exc.envelope()


    @tool
    def get_audit(
        self,
        audit_id: str,
        missing_limit: Optional[int] = None,
        missing_offset: Optional[int] = None,
    ) -> dict:
        """Read one stored audit with a bounded missing-key page and current-evidence flags.

        Args:
            audit_id: Audit to read, e.g. AUD-204-01.
            missing_limit: Missing-key page size, default 2, maximum 100.
            missing_offset: Offset into the stored missing-key snapshot, default 0.

        Returns:
            The stored verdict, observed_revision, evidence_digest, derived counts, the missing-key
            page with next_offset and truncation, failure_codes, checks_run, is_latest and
            evidence_current. Reading it never changes the verdict.
        """
        try:
            aid = _require_text(audit_id, "audit_id")
            audit = self.config.audits.get(aid)
            if audit is None:
                raise _Refusal("AUDIT_NOT_FOUND", "No audit with audit_id " + aid + ".", "audit_id")
            limit = 2 if missing_limit is None else _require_int(missing_limit, "missing_limit", 1)
            if limit > 100:
                raise _Refusal("INVALID_ARGUMENT", "missing_limit must be between 1 and 100.", "missing_limit")
            offset = 0 if missing_offset is None else _require_int(missing_offset, "missing_offset", 0)
            return self._audit_view(self.config, audit, limit, offset)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_audits(
        self,
        change_id: Optional[str] = None,
        verdict: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List produced audits newest first, filtered by change and verdict.

        Args:
            change_id: Restrict to one change, e.g. CR-204; omit for all changes.
            verdict: pass, fail or inconclusive; omit for all verdicts.
            limit: Page size, default 10, maximum 50.
            offset: Audits to skip, default 0.

        Returns:
            audits with audit_id, verdict, observed_revision, evidence_digest, failure_codes,
            created_at, is_latest and evidence_current, plus limit, offset, total, next_offset and
            truncated. Use it to locate AUD-204-01 after a later audit was stored.
        """
        try:
            cid = None
            if change_id is not None:
                cid = _require_text(change_id, "change_id")
            want = None
            if verdict is not None:
                want = _require_text(verdict, "verdict")
                if want not in VERDICTS:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "verdict must be one of " + ", ".join(VERDICTS) + ".",
                        "verdict",
                    )
            size = 10 if limit is None else _require_int(limit, "limit", 1)
            if size > 50:
                raise _Refusal("INVALID_ARGUMENT", "limit must be between 1 and 50.", "limit")
            start = 0 if offset is None else _require_int(offset, "offset", 0)
            st = self.config
            rows = [a for a in st.audits.values() if cid is None or a.change_id == cid]
            if want is not None:
                rows = [a for a in rows if a.verdict == want]
            rows.sort(key=lambda a: a.sequence, reverse=True)
            latest = {}
            for audit in st.audits.values():
                if audit.sequence > latest.get(audit.change_id, 0):
                    latest[audit.change_id] = audit.sequence
            page = rows[start : start + size]
            items = []
            for audit in page:
                owner = st.result_imports.get(audit.import_id)
                items.append(
                    {
                        "audit_id": audit.audit_id,
                        "change_id": audit.change_id,
                        "import_id": audit.import_id,
                        "verdict": audit.verdict,
                        "observed_revision": audit.observed_revision,
                        "evidence_digest": audit.evidence_digest,
                        "missing_key_count": len(audit.missing_keys),
                        "failure_codes": list(audit.failure_codes),
                        "created_at": audit.created_at,
                        "is_latest": latest.get(audit.change_id) == audit.sequence,
                        "evidence_current": owner is not None and owner.superseded_by_import_id is None,
                    }
                )
            end = start + len(page)
            truncated = end < len(rows)
            response = {
                "audits": items,
                "limit": size,
                "offset": start,
                "total": len(rows),
                "next_offset": end if truncated else None,
                "truncated": truncated,
            }
            json.dumps(response)
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def verify_coverage(
        self,
        change_id: str,
        import_id: Optional[str] = None,
        missing_limit: Optional[int] = None,
        missing_offset: Optional[int] = None,
    ) -> dict:
        """Recompute eligible-key coverage from stored facts, independent of any verdict.

        Args:
            change_id: Change being rechecked, e.g. CR-204.
            import_id: Import to recompute against; omit for the change's current import.
            missing_limit: Missing-key page size, default 20, maximum 100.
            missing_offset: Offset into the derived missing-key list, default 0.

        Returns:
            The re-derived eligible/covered counts, the missing-key page with next_offset and
            truncation, extra_target_keys, excluded_status_hits, reported versus derived counts,
            coverage_complete, differences against the import's own reported counts and, for a
            committed schema-present report, its missing keys, plus a reproducible
            computation_digest. It never writes or alters a stored audit.
        """
        try:
            spec = self._spec(change_id)
            cid = spec.change_id
            st = self.config
            imp = self._pick_import(st, cid, import_id)
            derived = self._derive(st, imp)
            limit = 20 if missing_limit is None else _require_int(missing_limit, "missing_limit", 1)
            if limit > 100:
                raise _Refusal("INVALID_ARGUMENT", "missing_limit must be between 1 and 100.", "missing_limit")
            start = 0 if missing_offset is None else _require_int(missing_offset, "missing_offset", 0)
            page = self._page_slice(derived["missing"], start, limit)
            effective_target = self._effective_target_count(imp, derived)
            differences = []
            if derived["reported_missing_checked"] and derived["reported_missing_disagrees"]:
                differences.append(
                    {
                        "field": "missing_keys",
                        "reported": list(imp.missing_keys),
                        "derived": list(derived["missing"]),
                    }
                )
            if imp.source_count != derived["source_count_derived"]:
                differences.append(
                    {
                        "field": "source_count",
                        "reported": imp.source_count,
                        "derived": derived["source_count_derived"],
                    }
                )
            if imp.schema_present and imp.target_count != derived["target_count_derived"]:
                differences.append(
                    {
                        "field": "target_count",
                        "reported": imp.target_count,
                        "derived": derived["target_count_derived"],
                    }
                )
            coverage_complete = (
                derived["source_facts_complete"]
                and derived["target_facts_complete"]
                and not derived["missing"]
                and not derived["extra"]
                and not derived["excluded_hits"]
                and imp.fk_violations == 0
                and effective_target == len(derived["eligible"])
            )
            owner = st.result_imports.get(imp.import_id)
            digest = _digest(
                {
                    "spec_version": spec.spec_version,
                    "base_revision": spec.base_revision,
                    "target_revision": spec.target_revision,
                    "import_id": imp.import_id,
                    "observed_revision": imp.observed_revision,
                    "evidence_digest": imp.evidence_digest,
                    "eligible": list(derived["eligible"]),
                    "covered": list(derived["covered"]),
                    "missing": list(derived["missing"]),
                    "extra": list(derived["extra"]),
                    "excluded": list(derived["excluded_hits"]),
                    "source_rows": derived["source_count_derived"],
                    "target_rows": derived["target_count_derived"],
                    "fk_violations": imp.fk_violations,
                }
            )
            response = {
                "change_id": cid,
                "import_id": imp.import_id,
                "observed_revision": imp.observed_revision,
                "operation_status": imp.operation_status,
                "eligible_count": len(derived["eligible"]),
                "covered_count": len(derived["covered"]),
                "missing_key_count": len(derived["missing"]),
                "missing_keys": page["items"],
                "missing_offset": page["offset"],
                "missing_limit": page["limit"],
                "missing_next_offset": page["next_offset"],
                "missing_truncated": page["truncated"],
                "extra_target_keys": derived["extra"][:100],
                "extra_target_key_count": len(derived["extra"]),
                "extra_target_keys_truncated": len(derived["extra"]) > 100,
                "excluded_status_hits": derived["excluded_hits"][:100],
                "excluded_status_hit_count": len(derived["excluded_hits"]),
                "excluded_status_hits_truncated": len(derived["excluded_hits"]) > 100,
                "source_count_derived": derived["source_count_derived"],
                "source_count_reported": imp.source_count,
                "target_count_derived": derived["target_count_derived"],
                "target_count_reported": imp.target_count,
                "fk_violations": imp.fk_violations,
                "source_facts_complete": derived["source_facts_complete"],
                "target_facts_complete": derived["target_facts_complete"],
                "coverage_complete": coverage_complete,
                "evidence_current": owner is not None and owner.superseded_by_import_id is None,
                "differences": differences,
                "computation_digest": digest,
            }
            json.dumps(response)
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_imports(
        self,
        change_id: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List stored result imports newest first with current state and fact completeness.

        Args:
            change_id: Restrict to one change, e.g. CR-204; omit for all changes.
            limit: Page size, default 10, maximum 50.
            offset: Imports to skip, default 0.

        Returns:
            imports with import_id, observed_revision, schema_present, reported counts and the
            peer's reported missing-key page (missing_keys, missing_next_offset,
            missing_truncated), digest, operation_status, is_current, superseded_by_import_id and
            each side's imported counts and completeness, plus limit, offset, total, next_offset
            and truncated.
        """
        try:
            cid = None
            if change_id is not None:
                cid = _require_text(change_id, "change_id")
            size = 10 if limit is None else _require_int(limit, "limit", 1)
            if size > 50:
                raise _Refusal("INVALID_ARGUMENT", "limit must be between 1 and 50.", "limit")
            start = 0 if offset is None else _require_int(offset, "offset", 0)
            st = self.config
            rows = [i for i in st.result_imports.values() if cid is None or i.change_id == cid]
            rows.sort(key=lambda i: i.sequence, reverse=True)
            page = rows[start : start + size]
            items = []
            for imp in page:
                items.append(
                    {
                        "import_id": imp.import_id,
                        "change_id": imp.change_id,
                        "observed_revision": imp.observed_revision,
                        "schema_present": imp.schema_present,
                        "source_count": imp.source_count,
                        "target_count": imp.target_count,
                        "missing_key_count": len(imp.missing_keys),
                        "missing_keys": list(imp.missing_keys),
                        "missing_next_offset": imp.missing_next_offset,
                        "missing_truncated": imp.missing_truncated,
                        "fk_violations": imp.fk_violations,
                        "evidence_digest": imp.evidence_digest,
                        "operation_status": imp.operation_status,
                        "imported_at": imp.imported_at,
                        "is_current": imp.superseded_by_import_id is None,
                        "superseded_by_import_id": imp.superseded_by_import_id,
                        "source_rows_imported": len(self._facts(st, imp.import_id, "source")),
                        "source_facts_complete": self._side_complete(st, imp, "source"),
                        "target_rows_imported": len(self._facts(st, imp.import_id, "target")),
                        "target_facts_complete": self._side_complete(st, imp, "target"),
                    }
                )
            end = start + len(page)
            truncated = end < len(rows)
            response = {
                "imports": items,
                "limit": size,
                "offset": start,
                "total": len(rows),
                "next_offset": end if truncated else None,
                "truncated": truncated,
            }
            json.dumps(response)
            return response
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_import_facts(
        self,
        import_id: str,
        side: Literal["source", "target"],
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Read back the source or target rows stored for one import in bounded pages.

        Args:
            import_id: Import whose facts are wanted, e.g. IMP-204-01.
            side: source or target.
            limit: Page size, default 20, maximum 200.
            offset: Rows to skip, default 0.

        Returns:
            rows ordered by order_id (source rows carry depot_id, status and total_pence; target
            rows carry depot_id only) plus offset, limit, total_rows, next_offset, truncated and
            fact_set_complete. An out-of-range page returns an empty rows array.
        """
        try:
            iid = _require_text(import_id, "import_id")
            imp = self.config.result_imports.get(iid)
            if imp is None:
                raise _Refusal("IMPORT_NOT_FOUND", "No result import with import_id " + iid + ".", "import_id")
            sd = _require_text(side, "side")
            if sd not in ("source", "target"):
                raise _Refusal("INVALID_ARGUMENT", "side must be one of source, target.", "side")
            size = 20 if limit is None else _require_int(limit, "limit", 1)
            if size > 200:
                raise _Refusal("INVALID_ARGUMENT", "limit must be between 1 and 200.", "limit")
            start = 0 if offset is None else _require_int(offset, "offset", 0)
            facts = self._facts(self.config, iid, sd)
            page = facts[start : start + size]
            rows = []
            for fact in page:
                if sd == "source":
                    rows.append(
                        {
                            "order_id": fact.order_id,
                            "depot_id": fact.depot_id,
                            "status": fact.status,
                            "total_pence": fact.total_pence,
                        }
                    )
                else:
                    rows.append({"order_id": fact.order_id, "depot_id": fact.depot_id})
            end = start + len(page)
            truncated = end < len(facts)
            response = {
                "import_id": iid,
                "side": sd,
                "rows": rows,
                "offset": start,
                "limit": size,
                "total_rows": len(facts),
                "next_offset": end if truncated else None,
                "truncated": truncated,
                "fact_set_complete": self._side_complete(self.config, imp, sd),
            }
            json.dumps(response)
            return response
        except _Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    CheckResult,
    AcceptanceSpecification,
    ResultImport,
    KeyFact,
    FactPage,
    Audit,
    MainModel,
]

TOOL_CLASS = MigrationChecks
