"""SupplyChanges - engineering change desk for the SupplyChainTrace ecosystem.

Configuration management at Kestrel Aerostructures (Wichita, Kansas): published
engineering change notices, revision effectivity and supersession, obsolete
substitute records and the approved manufacturing sources of one exact revision.
Every tool is a read; the register is published source evidence.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

try:  # zoneinfo requires a tz database on some platforms
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover - optional dependency
    ZoneInfo = None

from src.utils.decorator import tool

_ITEM_PATTERN = r"[0-9]{4}-[0-9]{4}-[0-9]{2}"
_LOT_PATTERN = r"[A-Z]{2}-[0-9]{2}-[0-9]{4}"
_ECN_PATTERN = r"ECN-[0-9]{4}"
_SITE_PATTERN = r"S-[0-9]{5}"
_WILDCARDS = ("*", "%", "?")

RevisionStatus = Literal["draft", "effective", "superseded", "obsolete"]
NoticeStatus = Literal["in_review", "published", "closed", "cancelled"]
ChangeClass = Literal["design", "process", "supplier"]
DispositionClass = Literal["use-as-is", "rework", "scrap", "quarantine-and-suspend"]
RetirementStatus = Literal["superseded", "obsolete"]
RetirementReason = Literal["superseded_by_new_revision", "part_number_cancelled"]
FirstArticleType = Literal["full", "partial"]
ApprovalStatus = Literal["active", "ended"]


class Item(BaseModel):
    """The part-number register: one row per dash-numbered part."""

    item_number: str = Field(
        description="Exact dashed part number; dash numbers are separate items, never revisions of one another."
    )
    description: str = Field(description="Released item description in block capitals.")
    unit_of_measure: str = Field(default="EA", description="Stock-keeping unit of measure.")
    current_revision: Optional[str] = Field(
        default=None,
        description="Revision effective on the register date, or null when the dash number is cancelled and no revision is effective.",
    )


class ItemRevision(BaseModel):
    """One released revision of one item."""

    item_number: str = Field(description="Item this revision belongs to.")
    revision: str = Field(description="One uppercase letter identifying the released revision.")
    status: RevisionStatus = Field(description="draft | effective | superseded | obsolete.")
    effective_on: str = Field(description="Calendar date the revision became effective (America/Chicago business date).")
    ended_on: Optional[str] = Field(default=None, description="Calendar date the revision stopped being effective, or null.")
    released_by_change: str = Field(description="Change notice number that released this revision.")
    description: Optional[str] = Field(default=None, description="Revision-specific note, or null.")


class AffectedLot(BaseModel):
    """One lot scoped to a change notice at one supplier site."""

    lot_code: str = Field(description="Complete lot code as scoped by the notice.")
    site_code: str = Field(description="Supplier site code the lot was produced at.")


class AffectedItem(BaseModel):
    """One affected configuration inside a change notice."""

    item_number: str = Field(description="Item affected by the change.")
    revision: str = Field(description="Revision released or acted on by the change.")
    prior_revision: Optional[str] = Field(description="Revision replaced by this change, or null.")
    effective_on: str = Field(description="Calendar date the change acts on this item.")
    affected_lots: List[AffectedLot] = Field(
        default_factory=list, description="Lots scoped to this change; the only place a lot is tied to a notice."
    )


class ChangeNotice(BaseModel):
    """A published engineering change notice."""

    change_number: str = Field(description="Exact notice number in the register's ECN-nnnn schema.")
    title: str = Field(description="Short human title of the change.")
    status: NoticeStatus = Field(description="in_review | published | closed | cancelled.")
    change_class: ChangeClass = Field(description="design | process | supplier.")
    disposition_class: Optional[DispositionClass] = Field(
        description="use-as-is | rework | scrap | quarantine-and-suspend, or null for configuration-only notices."
    )
    published_on: str = Field(description="Calendar date the notice was published; may fall after an effective_on.")
    affected_items: List[AffectedItem] = Field(description="One entry per affected configuration.")
    linked_alert_refs: List[str] = Field(default_factory=list, description="Alert numbers recorded against this notice.")
    linked_case_refs: List[str] = Field(default_factory=list, description="Containment case numbers recorded against this notice.")
    summary: str = Field(description="Free-text narrative; never a join key.")


class Successor(BaseModel):
    """The replacement revision named by a retirement record."""

    item_number: str = Field(description="Item of the replacement revision.")
    revision: str = Field(description="Replacement revision letter.")
    effective_on: str = Field(description="Calendar date the replacement revision became effective.")


class SupersessionRecord(BaseModel):
    """The retirement record of one revision."""

    item_number: str = Field(description="Item whose revision was retired.")
    revision: str = Field(description="The retired revision letter.")
    status: RetirementStatus = Field(description="superseded | obsolete.")
    ended_on: str = Field(description="Calendar date the revision stopped being effective.")
    successor: Optional[Successor] = Field(description="Replacement revision, or null when the part number was cancelled.")
    reason: RetirementReason = Field(description="superseded_by_new_revision | part_number_cancelled.")
    current_where_used: bool = Field(description="Published flag stating whether the revision is still used anywhere.")
    superseding_change: str = Field(description="Change notice number that retired the revision.")
    notes: Optional[str] = Field(default=None, description="Plain-language note, or null.")


class FirstArticle(BaseModel):
    """The first-article basis of one source approval."""

    approved_on: str = Field(description="Calendar date the first article was approved.")
    type: FirstArticleType = Field(description="full | partial.")
    report_ref: str = Field(description="First-article report reference.")


class SourceApproval(BaseModel):
    """One row per (item, revision, manufacturing site)."""

    item_number: str = Field(description="Item covered by the approval.")
    revision: str = Field(description="Revision covered by the approval; approvals never carry forward.")
    site_code: str = Field(description="Manufacturing site code in S-nnnnn form.")
    legal_name: str = Field(description="Legal entity name of the approved site, joined from the supplier-site register.")
    process_scope: str = Field(description="Processes the site is approved to perform for this revision.")
    lot_prefix: str = Field(description="Lot-code prefix the approved site uses.")
    first_article: FirstArticle = Field(description="First-article date, type and report reference.")
    approval_ended_on: Optional[str] = Field(default=None, description="Calendar date the approval ended, or null while active.")


class SupplierSiteApproval(BaseModel):
    """One approval line on a supplier site's record."""

    item_number: str = Field(description="Approved item.")
    revision: str = Field(description="Approved revision.")
    process: str = Field(description="Process scope approved at this site.")
    first_article_approved_on: str = Field(description="Calendar date the first article was approved.")
    approval_status: ApprovalStatus = Field(description="active | ended.")


class SupplierSite(BaseModel):
    """The legal-entity register behind a site code."""

    site_code: str = Field(description="Site identifier in S-nnnnn form.")
    legal_name: str = Field(description="Registered legal entity name; a namesake is a different entity.")
    city: str = Field(description="Site city.")
    state: str = Field(description="Two-letter state code.")
    country: str = Field(description="Two-letter country code.")
    legal_entity_ref: str = Field(description="Opaque local identifier of the legal entity.")


# ---------------------------------------------------------------------------
# Opening configuration baseline
# ---------------------------------------------------------------------------


def _opening_items() -> Dict[str, Item]:
    rows = [
        Item(
            item_number="2204-4412-03",
            description="PIN, SHANK DIA 12.500",
            unit_of_measure="EA",
            current_revision="C",
        ),
        Item(
            item_number="2204-4412-01",
            description="PIN, SHANK DIA 12.500 - CANCELLED CONFIGURATION",
            unit_of_measure="EA",
            current_revision=None,
        ),
        Item(
            item_number="3305-1120-01",
            description="BRACKET, CABLE CLAMP",
            unit_of_measure="EA",
            current_revision="A",
        ),
    ]
    return {row.item_number: row for row in rows}


def _opening_revisions() -> List[ItemRevision]:
    return [
        ItemRevision(
            item_number="2204-4412-03",
            revision="C",
            status="effective",
            effective_on="2026-07-15",
            ended_on=None,
            released_by_change="ECN-2418",
            description="Shank diameter 12.500 mm nominal, tolerance +/-0.010 mm",
        ),
        ItemRevision(
            item_number="2204-4412-03",
            revision="B",
            status="obsolete",
            effective_on="2024-09-03",
            ended_on="2025-11-02",
            released_by_change="ECN-2019",
            description=None,
        ),
        ItemRevision(
            item_number="2204-4412-03",
            revision="A",
            status="superseded",
            effective_on="2022-05-10",
            ended_on="2024-08-19",
            released_by_change="ECN-1744",
            description=None,
        ),
        ItemRevision(
            item_number="2204-4412-01",
            revision="B",
            status="obsolete",
            effective_on="2023-02-14",
            ended_on="2025-11-02",
            released_by_change="ECN-1901",
            description="Dash number cancelled; no replacement configuration.",
        ),
        ItemRevision(
            item_number="3305-1120-01",
            revision="A",
            status="effective",
            effective_on="2025-06-02",
            ended_on=None,
            released_by_change="ECN-2064",
            description="Cable clamp bracket, aluminum alloy",
        ),
    ]


def _opening_notices() -> Dict[str, ChangeNotice]:
    rows = [
        ChangeNotice(
            change_number="ECN-2418",
            title="Pin 2204-4412-03 machining and heat-treat sequence change",
            status="published",
            change_class="process",
            disposition_class="quarantine-and-suspend",
            published_on="2026-07-17",
            affected_items=[
                AffectedItem(
                    item_number="2204-4412-03",
                    revision="C",
                    prior_revision="B",
                    effective_on="2026-07-15",
                    affected_lots=[AffectedLot(lot_code="MC-24-0618", site_code="S-10392")],
                )
            ],
            linked_alert_refs=["NCR-26-0118"],
            linked_case_refs=["CASE-26-0074"],
            summary=(
                "Process change to the pin shank diameter control plan at Meridian Castings LLC; "
                "affected lot quarantined and site suspended pending disposition."
            ),
        ),
        ChangeNotice(
            change_number="ECN-2091",
            title="Cancel pin dash number 2204-4412-01 and withdraw 2204-4412-03 Rev B",
            status="closed",
            change_class="supplier",
            disposition_class=None,
            published_on="2025-11-02",
            affected_items=[
                AffectedItem(
                    item_number="2204-4412-01",
                    revision="B",
                    prior_revision=None,
                    effective_on="2025-11-02",
                    affected_lots=[AffectedLot(lot_code="MC-24-0577", site_code="S-10392")],
                ),
                AffectedItem(
                    item_number="2204-4412-03",
                    revision="B",
                    prior_revision=None,
                    effective_on="2025-11-02",
                    affected_lots=[],
                ),
            ],
            linked_alert_refs=["NCR-25-0442"],
            linked_case_refs=[],
            summary=(
                "Cancellation of the -01 dash number and withdrawal of the -03 Rev B configuration "
                "pending a new revision of the pin."
            ),
        ),
        ChangeNotice(
            change_number="ECN-2019",
            title="Pin 2204-4412-03 Rev B finish and inspection update",
            status="closed",
            change_class="process",
            disposition_class="rework",
            published_on="2024-08-19",
            affected_items=[
                AffectedItem(
                    item_number="2204-4412-03",
                    revision="B",
                    prior_revision="A",
                    effective_on="2024-09-03",
                    affected_lots=[],
                )
            ],
            linked_alert_refs=[],
            linked_case_refs=[],
            summary="Rev B added a controlled finish operation and a revised in-process inspection plan.",
        ),
        ChangeNotice(
            change_number="ECN-1744",
            title="Pin 2204-4412-03 Rev A coating revision",
            status="closed",
            change_class="design",
            disposition_class=None,
            published_on="2022-05-10",
            affected_items=[
                AffectedItem(
                    item_number="2204-4412-03",
                    revision="A",
                    prior_revision=None,
                    effective_on="2022-05-10",
                    affected_lots=[],
                )
            ],
            linked_alert_refs=[],
            linked_case_refs=[],
            summary="First released baseline of the pin dash number used by the housing build.",
        ),
        ChangeNotice(
            change_number="ECN-2064",
            title="Bracket 3305-1120-01 Rev A release",
            status="closed",
            change_class="design",
            disposition_class=None,
            published_on="2025-06-02",
            affected_items=[
                AffectedItem(
                    item_number="3305-1120-01",
                    revision="A",
                    prior_revision=None,
                    effective_on="2025-06-02",
                    affected_lots=[],
                )
            ],
            linked_alert_refs=[],
            linked_case_refs=[],
            summary="Release of the cable clamp bracket used on the forward harness stand-offs.",
        ),
        ChangeNotice(
            change_number="ECN-1901",
            title="Pin 2204-4412-01 Rev B release",
            status="closed",
            change_class="design",
            disposition_class=None,
            published_on="2023-02-01",
            affected_items=[
                AffectedItem(
                    item_number="2204-4412-01",
                    revision="B",
                    prior_revision=None,
                    effective_on="2023-02-14",
                    affected_lots=[],
                )
            ],
            linked_alert_refs=[],
            linked_case_refs=[],
            summary="Release of the alternate pin dash number later cancelled in favour of the -03 configuration.",
        ),
    ]
    return {row.change_number: row for row in rows}


def _opening_supersessions() -> List[SupersessionRecord]:
    return [
        SupersessionRecord(
            item_number="2204-4412-03",
            revision="A",
            status="superseded",
            ended_on="2024-08-19",
            successor=Successor(item_number="2204-4412-03", revision="B", effective_on="2024-09-03"),
            reason="superseded_by_new_revision",
            current_where_used=False,
            superseding_change="ECN-2019",
            notes=None,
        ),
        SupersessionRecord(
            item_number="2204-4412-03",
            revision="B",
            status="obsolete",
            ended_on="2025-11-02",
            successor=Successor(item_number="2204-4412-03", revision="C", effective_on="2026-07-15"),
            reason="superseded_by_new_revision",
            current_where_used=False,
            superseding_change="ECN-2091",
            notes=(
                "Rev B withdrawn from production on 2025-11-02; no production-effective revision "
                "until Rev C became effective 2026-07-15."
            ),
        ),
        SupersessionRecord(
            item_number="2204-4412-01",
            revision="B",
            status="obsolete",
            ended_on="2025-11-02",
            successor=None,
            reason="part_number_cancelled",
            current_where_used=False,
            superseding_change="ECN-2091",
            notes="Dash number cancelled; no replacement configuration.",
        ),
    ]


def _opening_approvals() -> List[SourceApproval]:
    return [
        SourceApproval(
            item_number="2204-4412-03",
            revision="C",
            site_code="S-10392",
            legal_name="Meridian Castings LLC",
            process_scope="casting and machining",
            lot_prefix="MC-",
            first_article=FirstArticle(approved_on="2026-06-18", type="partial", report_ref="FAI-2026-0331"),
            approval_ended_on=None,
        ),
        SourceApproval(
            item_number="2204-4412-03",
            revision="C",
            site_code="S-20771",
            legal_name="Calder Precision",
            process_scope="machining",
            lot_prefix="CP-",
            first_article=FirstArticle(approved_on="2026-06-30", type="full", report_ref="FAI-2026-0352"),
            approval_ended_on=None,
        ),
        SourceApproval(
            item_number="2204-4412-03",
            revision="B",
            site_code="S-10392",
            legal_name="Meridian Castings LLC",
            process_scope="casting and machining",
            lot_prefix="MC-",
            first_article=FirstArticle(approved_on="2024-08-20", type="partial", report_ref="FAI-2024-0212"),
            approval_ended_on="2025-11-02",
        ),
        SourceApproval(
            item_number="2204-4412-03",
            revision="A",
            site_code="S-10392",
            legal_name="Meridian Castings LLC",
            process_scope="casting and machining",
            lot_prefix="MC-",
            first_article=FirstArticle(approved_on="2022-05-12", type="partial", report_ref="FAI-2022-0064"),
            approval_ended_on="2024-08-19",
        ),
        SourceApproval(
            item_number="3305-1120-01",
            revision="A",
            site_code="S-11902",
            legal_name="Meridian Castings Ltd.",
            process_scope="machining",
            lot_prefix="ML-",
            first_article=FirstArticle(approved_on="2025-05-12", type="full", report_ref="FAI-2025-0198"),
            approval_ended_on=None,
        ),
    ]


def _opening_sites() -> Dict[str, SupplierSite]:
    rows = [
        SupplierSite(
            site_code="S-10392",
            legal_name="Meridian Castings LLC",
            city="Wichita",
            state="KS",
            country="US",
            legal_entity_ref="LE-4410",
        ),
        SupplierSite(
            site_code="S-20771",
            legal_name="Calder Precision",
            city="Newton",
            state="KS",
            country="US",
            legal_entity_ref="LE-6621",
        ),
        SupplierSite(
            site_code="S-11902",
            legal_name="Meridian Castings Ltd.",
            city="Springfield",
            state="MO",
            country="US",
            legal_entity_ref="LE-7719",
        ),
    ]
    return {row.site_code: row for row in rows}


class MainModel(BaseModel):
    """Complete state of the change desk."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Register clock, ISO-8601 instant.")
    time_zone: str = Field(default="America/Chicago", description="Business time zone for calendar dates.")
    items: Dict[str, Item] = Field(default_factory=_opening_items, description="Part-number register keyed by item number.")
    revisions: List[ItemRevision] = Field(default_factory=_opening_revisions, description="Released revision ladder rows.")
    change_notices: Dict[str, ChangeNotice] = Field(default_factory=_opening_notices, description="Notices keyed by change number.")
    supersession_records: List[SupersessionRecord] = Field(
        default_factory=_opening_supersessions, description="Retirement records of retired revisions."
    )
    source_approvals: List[SourceApproval] = Field(default_factory=_opening_approvals, description="Approved source rows.")
    supplier_sites: Dict[str, SupplierSite] = Field(default_factory=_opening_sites, description="Legal-entity register keyed by site code.")


DATABASE_SCHEMA = [
    Item,
    ItemRevision,
    AffectedLot,
    AffectedItem,
    ChangeNotice,
    Successor,
    SupersessionRecord,
    FirstArticle,
    SourceApproval,
    SupplierSiteApproval,
    SupplierSite,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/items",
        "/revisions",
        "/change_notices",
        "/supersession_records",
        "/source_approvals",
        "/supplier_sites",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/time_zone",
        "/items/*/item_number",
        "/change_notices/*/change_number",
        "/supplier_sites/*/site_code",
    ],
    "collections": {
        "/items": {"key": "item_number"},
        "/change_notices": {"key": "change_number"},
        "/supplier_sites": {"key": "site_code"},
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _refuse() -> Dict[str, Dict[str, str]]:
    """The single generic refusal body shared by every rejected lookup."""
    return {
        "error": {
            "code": "lookup_key_rejected",
            "message": "The supplied lookup key is not accepted by this register.",
        }
    }


def _exact_key(value, pattern: str) -> Optional[str]:
    """Trim and validate one exact lookup key, or return None for the generic refusal."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or any(mark in text for mark in _WILDCARDS):
        return None
    if re.fullmatch(pattern, text) is None:
        return None
    return text


def _business_date(stamp: str, zone_name: str) -> str:
    """Calendar date of an ISO-8601 instant in the register's business time zone."""
    if not isinstance(stamp, str) or not stamp:
        return ""
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if ZoneInfo is not None and zone_name:
        try:
            return moment.astimezone(ZoneInfo(zone_name)).date().isoformat()
        except Exception:  # pragma: no cover - missing tz data
            pass
    return moment.astimezone(timezone.utc).date().isoformat()


def _notice_payload(notice: ChangeNotice):
    """Serialize one stored change notice for a caller."""
    return {
        "change_number": notice.change_number,
        "title": notice.title,
        "status": notice.status,
        "change_class": notice.change_class,
        "disposition_class": notice.disposition_class,
        "published_on": notice.published_on,
        "affected_items": [
            {
                "item_number": item.item_number,
                "revision": item.revision,
                "prior_revision": item.prior_revision,
                "effective_on": item.effective_on,
                "affected_lots": [
                    {"lot_code": lot.lot_code, "site_code": lot.site_code} for lot in item.affected_lots
                ],
            }
            for item in notice.affected_items
        ],
        "linked_alert_refs": list(notice.linked_alert_refs),
        "linked_case_refs": list(notice.linked_case_refs),
        "summary": notice.summary,
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state; the host owns path permissions and clocks."""
    items = after.get("items") or {}
    revisions = after.get("revisions") or []
    notices = after.get("change_notices") or {}
    supersessions = after.get("supersession_records") or []
    approvals = after.get("source_approvals") or []
    sites = after.get("supplier_sites") or {}
    as_of = _business_date(after.get("current_time") or "", after.get("time_zone") or "")

    rev_index: Dict[tuple, dict] = {}
    for row in revisions:
        item_no = row.get("item_number")
        rev = row.get("revision")
        tag = f"ItemRevision {item_no} {rev}"
        if item_no not in items:
            raise ValueError(f"{tag}: item_number {item_no!r} is not in /items; add that item row first.")
        if row.get("released_by_change") not in notices:
            raise ValueError(
                f"{tag}: released_by_change {row.get('released_by_change')!r} is not a notice in /change_notices; "
                "use a notice held in this register."
            )
        if (item_no, rev) in rev_index:
            raise ValueError(f"{tag}: duplicate revision row; record one row per released revision.")
        rev_index[(item_no, rev)] = row

    for item_no, item in items.items():
        effective = [
            row for row in revisions if row.get("item_number") == item_no and row.get("status") == "effective"
        ]
        if len(effective) > 1:
            raise ValueError(
                f"Item {item_no}: {len(effective)} revisions are effective; exactly one revision per item may be "
                "effective, so retire the extra rows by setting ended_on."
            )
        current = None
        for row in effective:
            if row.get("ended_on") is not None:
                raise ValueError(
                    f"ItemRevision {item_no} {row.get('revision')}: status effective requires ended_on null."
                )
            if as_of and str(row.get("effective_on") or "") > as_of:
                raise ValueError(
                    f"ItemRevision {item_no} {row.get('revision')}: effective_on {row.get('effective_on')!r} is after "
                    f"the register date {as_of!r}; a revision is current only from its effective_on."
                )
            current = row.get("revision")
        if item.get("current_revision") != current:
            raise ValueError(
                f"Item {item_no}: current_revision {item.get('current_revision')!r} does not match the effective "
                f"revision {current!r} in /revisions; set current_revision to the single revision effective on "
                f"{as_of!r} with ended_on null, or null when the dash number is cancelled."
            )
        for row in revisions:
            if (
                row.get("item_number") == item_no
                and row.get("status") in ("superseded", "obsolete")
                and row.get("ended_on") is None
            ):
                raise ValueError(
                    f"ItemRevision {item_no} {row.get('revision')}: status {row.get('status')!r} requires ended_on."
                )

    for row in supersessions:
        item_no = row.get("item_number")
        rev = row.get("revision")
        tag = f"SupersessionRecord {item_no} {rev}"
        revision = rev_index.get((item_no, rev))
        if revision is None:
            raise ValueError(f"{tag}: no released revision {item_no} {rev} in /revisions; a retirement needs its revision row.")
        if revision.get("status") != row.get("status"):
            raise ValueError(
                f"{tag}: status {row.get('status')!r} must match the revision status {revision.get('status')!r}."
            )
        if revision.get("ended_on") != row.get("ended_on"):
            raise ValueError(
                f"{tag}: ended_on {row.get('ended_on')!r} must match the revision ended_on {revision.get('ended_on')!r}."
            )
        successor = row.get("successor")
        if row.get("reason") == "part_number_cancelled":
            if successor is not None:
                raise ValueError(f"{tag}: reason part_number_cancelled requires successor null.")
        else:
            if not isinstance(successor, dict):
                raise ValueError(f"{tag}: reason superseded_by_new_revision requires a successor object.")
            target = rev_index.get((successor.get("item_number"), successor.get("revision")))
            if target is None:
                raise ValueError(
                    f"{tag}: successor {successor.get('item_number')} {successor.get('revision')} is not in /revisions; "
                    "name a released revision."
                )
            if successor.get("effective_on") != target.get("effective_on"):
                raise ValueError(
                    f"{tag}: successor effective_on {successor.get('effective_on')!r} must match that revision's "
                    f"effective_on {target.get('effective_on')!r}."
                )
        if row.get("superseding_change") not in notices:
            raise ValueError(
                f"{tag}: superseding_change {row.get('superseding_change')!r} is not a notice in /change_notices."
            )

    for row in approvals:
        item_no = row.get("item_number")
        rev = row.get("revision")
        site = row.get("site_code")
        tag = f"SourceApproval {item_no} {rev} {site}"
        revision = rev_index.get((item_no, rev))
        if revision is None:
            raise ValueError(f"{tag}: no released revision {item_no} {rev} in /revisions; approvals attach to a released revision only.")
        site_row = sites.get(site)
        if site_row is None:
            raise ValueError(f"{tag}: site_code {site!r} is not in /supplier_sites; add the legal-entity row first.")
        if row.get("legal_name") != site_row.get("legal_name"):
            raise ValueError(
                f"{tag}: legal_name {row.get('legal_name')!r} must equal the registered legal name "
                f"{site_row.get('legal_name')!r} for {site}."
            )
        if revision.get("status") == "effective" and row.get("approval_ended_on") is not None:
            raise ValueError(
                f"{tag}: an approval of an effective revision cannot have approval_ended_on "
                f"{row.get('approval_ended_on')!r}; set it null."
            )
        if revision.get("status") in ("superseded", "obsolete") and row.get("approval_ended_on") is None:
            raise ValueError(
                f"{tag}: the revision is {revision.get('status')!r}, so the approval needs approval_ended_on."
            )

    for number, notice in notices.items():
        if number != notice.get("change_number"):
            raise ValueError(
                f"ChangeNotice {number}: change_number {notice.get('change_number')!r} must equal its key in /change_notices."
            )
        seen = []
        for affected in notice.get("affected_items") or []:
            item_no = affected.get("item_number")
            rev = affected.get("revision")
            tag = f"ChangeNotice {number} affected item {item_no} {rev}"
            if item_no not in items:
                raise ValueError(f"{tag}: item_number {item_no!r} is not in /items.")
            if (item_no, rev) not in rev_index:
                raise ValueError(f"{tag}: no released revision {rev!r} for item {item_no!r} in /revisions.")
            if (item_no, rev) in seen:
                raise ValueError(f"{tag}: duplicate affected item; one entry per configuration.")
            seen.append((item_no, rev))
            for lot in affected.get("affected_lots") or []:
                if lot.get("site_code") not in sites:
                    raise ValueError(
                        f"{tag}: affected lot {lot.get('lot_code')!r} names site_code {lot.get('site_code')!r}, "
                        "which is not in /supplier_sites."
                    )
        if len(seen) == 0:
            raise ValueError(f"ChangeNotice {number}: a notice must scope at least one affected configuration.")

    for number, notice in (before.get("change_notices") or {}).items():
        if notice != notices.get(number):
            raise ValueError(
                f"ChangeNotice {number}: a published notice is immutable source evidence and cannot be edited or "
                "removed; record a new notice instead and re-read the key downstream."
            )


class SupplyChanges:
    """Engineering change desk: notices, revision effectivity, supersession and approved sources."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers ----------------------------------------------------------

    def _as_of(self) -> str:
        return _business_date(self.config.current_time, self.config.time_zone)

    # -- tools ------------------------------------------------------------

    @tool
    def get_change_notice(self, change_number: str):
        """Resolve one engineering change notice by its exact notice number.

        Args:
            change_number: Engineering change notice number in the register's ECN-nnnn
                schema, taken from the alert record's change reference or from a
                revision row's released_by_change. Trimmed, case-sensitive, no wildcards.

        Returns:
            The notice with status, change class, disposition class, publication date,
            affected items with effectivity and affected lots, linked alert and case
            references, and its summary text.
        """
        key = _exact_key(change_number, _ECN_PATTERN)
        if key is None:
            return _refuse()
        notice = self.config.change_notices.get(key)
        if notice is None:
            return _refuse()
        return _notice_payload(notice)

    @tool
    def resolve_change_notice(self, item_number: str, lot_code: str):
        """Recover change notices from the exact item-and-lot pair an alert carries.

        Use this when the notice number is not at hand; the alert's free-text suspect
        configuration is not a join key.

        Args:
            item_number: Exact dashed part number in four-digits/four-digits/two-digits
                form, as carried by the alert record.
            lot_code: Complete lot code in PREFIX-nn-nnnn form (two letters, two digits,
                four digits) exactly as carried by the alert record; a prefix or partial
                lot is refused.

        Returns:
            Object with matches (change number, status, change class, disposition class,
            published date, item, revision, effectivity, lot) ordered most recently
            published first, and count zero when no notice scopes that pair.
        """
        item_key = _exact_key(item_number, _ITEM_PATTERN)
        lot_key = _exact_key(lot_code, _LOT_PATTERN)
        if item_key is None or lot_key is None:
            return _refuse()
        matches = []
        for number in sorted(self.config.change_notices):
            notice = self.config.change_notices[number]
            for affected in notice.affected_items:
                if affected.item_number != item_key:
                    continue
                for lot in affected.affected_lots:
                    if lot.lot_code != lot_key:
                        continue
                    matches.append(
                        {
                            "change_number": notice.change_number,
                            "status": notice.status,
                            "change_class": notice.change_class,
                            "disposition_class": notice.disposition_class,
                            "published_on": notice.published_on,
                            "item_number": affected.item_number,
                            "revision": affected.revision,
                            "effective_on": affected.effective_on,
                            "lot_code": lot.lot_code,
                        }
                    )
        matches.sort(key=lambda row: (row["published_on"], row["change_number"]), reverse=True)
        return {"matches": matches, "count": len(matches)}

    @tool
    def get_revision_history(self, item_number: str):
        """Show the released revision ladder of one exact item.

        Proves which single revision is effective on the register date and gives the
        dates and releasing notices of the superseded and obsolete revisions.

        Args:
            item_number: Exact dashed part number in four-digits/four-digits/two-digits
                form; the full ladder of that one item is returned.

        Returns:
            Item header (number, description, unit of measure, current revision), the
            as-of business date and revisions newest first with status, effectivity,
            end date, releasing change and revision note.
        """
        key = _exact_key(item_number, _ITEM_PATTERN)
        if key is None:
            return _refuse()
        item = self.config.items.get(key)
        if item is None:
            return _refuse()
        as_of = self._as_of()
        rows = [row for row in self.config.revisions if row.item_number == key]
        rows.sort(key=lambda row: (row.effective_on, row.revision), reverse=True)
        current = None
        for row in rows:
            if row.status == "effective" and row.ended_on is None and row.effective_on <= as_of:
                current = row.revision
        return {
            "item_number": item.item_number,
            "description": item.description,
            "unit_of_measure": item.unit_of_measure,
            "current_revision": current,
            "as_of": as_of,
            "revisions": [
                {
                    "revision": row.revision,
                    "status": row.status,
                    "effective_on": row.effective_on,
                    "ended_on": row.ended_on,
                    "released_by_change": row.released_by_change,
                    "description": row.description,
                }
                for row in rows
            ],
        }

    @tool
    def get_supersession(self, item_number: str, revision: str):
        """Return the retirement record of one exact revision.

        Args:
            item_number: Exact dashed part number of the revision under investigation.
            revision: Single uppercase revision letter of that revision.

        Returns:
            Retirement record with status, end date, successor (item, revision,
            effectivity) or null when the part number was cancelled, reason, the
            published current-where-used flag, superseding change and notes.
        """
        item_key = _exact_key(item_number, _ITEM_PATTERN)
        rev_key = _exact_key(revision, r"[A-Z]")
        if item_key is None or rev_key is None:
            return _refuse()
        record = None
        for row in self.config.supersession_records:
            if row.item_number == item_key and row.revision == rev_key:
                record = row
                break
        if record is None:
            return _refuse()
        successor = record.successor
        return {
            "item_number": record.item_number,
            "revision": record.revision,
            "status": record.status,
            "ended_on": record.ended_on,
            "successor": (
                None
                if successor is None
                else {
                    "item_number": successor.item_number,
                    "revision": successor.revision,
                    "effective_on": successor.effective_on,
                }
            ),
            "reason": record.reason,
            "current_where_used": record.current_where_used,
            "superseding_change": record.superseding_change,
            "notes": record.notes,
        }

    @tool
    def get_approved_sources(self, item_number: str, revision: str):
        """List the approved manufacturing sources of one exact item and revision.

        Args:
            item_number: Exact dashed part number whose revision sources are wanted.
            revision: Single uppercase revision letter; only approvals recorded for that
                exact revision are returned, never carried forward from a prior revision.

        Returns:
            Object with the item, revision and sources (site code, legal name, process
            scope, lot prefix, first-article date, type and report reference, approval
            end date), possibly empty when the revision has no approved source.
        """
        item_key = _exact_key(item_number, _ITEM_PATTERN)
        rev_key = _exact_key(revision, r"[A-Z]")
        if item_key is None or rev_key is None:
            return _refuse()
        released = any(
            row.item_number == item_key and row.revision == rev_key for row in self.config.revisions
        )
        if not released:
            return _refuse()
        rows = [
            row
            for row in self.config.source_approvals
            if row.item_number == item_key and row.revision == rev_key
        ]
        rows.sort(key=lambda row: row.site_code)
        return {
            "item_number": item_key,
            "revision": rev_key,
            "sources": [
                {
                    "site_code": row.site_code,
                    "legal_name": row.legal_name,
                    "process_scope": row.process_scope,
                    "lot_prefix": row.lot_prefix,
                    "first_article": {
                        "approved_on": row.first_article.approved_on,
                        "type": row.first_article.type,
                        "report_ref": row.first_article.report_ref,
                    },
                    "approval_ended_on": row.approval_ended_on,
                }
                for row in rows
            ],
        }

    @tool
    def get_supplier_site(self, site_code: str):
        """Inspect one site code's legal identity and its full approval list.

        Separates an approved source from a namesake and rules out a site that holds no
        item-level approval, independently of trade-name similarity.

        Args:
            site_code: Exact supplier site code in S-nnnnn form, taken from an approval
                row, a notice's affected lot or a published site reference.

        Returns:
            Site code, legal name, city, state, country, legal-entity reference and the
            approvals held at that site with item, revision, process, first-article date
            and active or ended status.
        """
        key = _exact_key(site_code, _SITE_PATTERN)
        if key is None:
            return _refuse()
        site = self.config.supplier_sites.get(key)
        if site is None:
            return _refuse()
        rows = [row for row in self.config.source_approvals if row.site_code == key]
        rows.sort(key=lambda row: (row.item_number, row.revision))
        approvals = [
            SupplierSiteApproval(
                item_number=row.item_number,
                revision=row.revision,
                process=row.process_scope,
                first_article_approved_on=row.first_article.approved_on,
                approval_status="active" if row.approval_ended_on is None else "ended",
            ).model_dump()
            for row in rows
        ]
        return {
            "site_code": site.site_code,
            "legal_name": site.legal_name,
            "city": site.city,
            "state": site.state,
            "country": site.country,
            "legal_entity_ref": site.legal_entity_ref,
            "approvals": approvals,
        }


TOOL_CLASS = SupplyChanges
