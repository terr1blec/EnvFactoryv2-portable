"""CampaignSpend: the ad-group spend ledger for Fieldnote Media's June 2026 Wren & Loom close."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool


# --- closed vocabularies and ledger constants ---------------------------------

AD_GROUP_STATUSES: List[str] = ["FINAL", "TEST", "VOIDED", "PAUSED"]
CHANNEL_CODES: List[str] = ["META", "GOOG", "TIKT"]
SPEND_STATES: List[str] = ["PRESENT", "ZERO", "ABSENT"]
REASON_CODES: List[str] = [
    "PLATFORM_SYNC_GAP",
    "PLATFORM_RESTATEMENT",
    "INVOICE_RECONCILIATION",
    "DATA_ENTRY_ERROR",
    "DUPLICATE_REMOVAL",
]

REASON_DESCRIPTIONS: List[Dict[str, str]] = [
    {"code": "PLATFORM_SYNC_GAP", "description": "The platform report omitted the spend metric; the row is being completed."},
    {"code": "PLATFORM_RESTATEMENT", "description": "The platform later restated the reported spend."},
    {"code": "INVOICE_RECONCILIATION", "description": "The value is aligned to the invoiced amount."},
    {"code": "DATA_ENTRY_ERROR", "description": "A previously posted value was typed incorrectly."},
    {"code": "DUPLICATE_REMOVAL", "description": "Spend counted twice is removed by posting the corrected figure."},
]

SPEND_STATE_DESCRIPTIONS: List[Dict[str, str]] = [
    {"code": "PRESENT", "description": "Effective spend above 0.00; counts in a channel total."},
    {"code": "ZERO", "description": "Effective spend exactly 0.00; a real value that still counts in a channel total."},
    {"code": "ABSENT", "description": "No effective spend entry; spend_usd is null and is never treated as 0.00."},
]

REPORTING_PERIOD_START = "2026-06-01"
REPORTING_PERIOD_END = "2026-06-30"
OPERATOR = "ivy.okafor"
OPENING_TIME = "2026-07-20T14:00:00+00:00"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_AMOUNT_RE = re.compile(r"^(0|[1-9]\d*)\.\d{2}$")
_UNSET = "__omit__"

AUTHORING_POLICY = {
    "seed": ["/ad_groups", "/spend_entries", "/ad_group_events"],
    "advance": [],
    "protected": [
        "/ad_groups/*/ad_group_key",
        "/ad_groups/*/platform_ref",
        "/ad_groups/*/status",
        "/spend_entries/*/entry_id",
        "/spend_entries/*/posted_at",
    ],
    "collections": {
        "/ad_groups": {"key": "ad_group_key"},
        "/spend_entries": {
            "key": "entry_id",
            "counter": "/entry_seq",
            "counter_prefix": "SE-2606-",
            "counter_offset": 0,
        },
        "/ad_group_events": {"key": "event_id"},
    },
}


# --- helpers ------------------------------------------------------------------

def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _canonical_date(value: str) -> Optional[str]:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return value if parsed.isoformat() == value else None


def _amount(value: str) -> Optional[Decimal]:
    if not isinstance(value, str) or not _AMOUNT_RE.match(value):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _value_state(spend_usd: str) -> str:
    return "ZERO" if Decimal(spend_usd) == 0 else "PRESENT"


def _plain(value: object) -> dict:
    if hasattr(value, "model_dump"):
        dumped = value.model_dump()
        return dumped if isinstance(dumped, dict) else {}
    return value if isinstance(value, dict) else {}


# --- opening fixtures ---------------------------------------------------------

# (key, display_name, client_code, client_name, campaign_code, campaign_name,
#  channel_code, platform_ref, status, effective spend (None = absent), sync time)
_SEED_ROWS = [
    ("AG-2606-101", "SR26_Social_Prospecting_Broad", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "META", "23851234567890123", "FINAL", "1843.25", "2026-07-20T13:02:00Z"),
    ("AG-2606-102", "SR26_Social_Retargeting_Warm", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "META", "23851234567890456", "FINAL", "612.40", "2026-07-20T13:03:00Z"),
    ("AG-2606-103", "SR26_Social_Story_Launch", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "META", "23851234567890789", "FINAL", "0.00", "2026-07-20T13:04:00Z"),
    ("AG-2606-104", "SR26_Search_Brand_Exact", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "GOOG", "customers/4815162345/adGroups/9876543210", "FINAL", "2310.75", "2026-07-20T13:05:00Z"),
    ("AG-2606-105", "SR26_Search_NonBrand_Phrase", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "GOOG", "customers/4815162345/adGroups/9876543211", "FINAL", "988.20", "2026-07-20T13:06:00Z"),
    ("AG-2606-106", "SR26_ShortVideo_Spark_Launch", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "TIKT", "1790000000000000001", "FINAL", None, "2026-07-20T13:07:00Z"),
    ("AG-2606-107", "SR26_ShortVideo_Creator_Whitelist", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "TIKT", "1790000000000000002", "FINAL", "1520.00", "2026-07-20T13:07:30Z"),
    ("AG-2606-108", "SR26_Social_Testing_Carousel", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "META", "23851234567890111", "TEST", "318.60", "2026-07-20T13:08:00Z"),
    ("AG-2606-109", "SR26_Search_Clearance_Exact", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "GOOG", "customers/4815162345/adGroups/9876543212", "VOIDED", "0.00", "2026-07-20T13:09:00Z"),
    ("AG-2606-110", "SR26_ShortVideo_Holiday_Teaser", "WL-01", "Wren & Loom", "CMP-SR26",
     "Summer Refresh 2026", "TIKT", "1790000000000000003", "PAUSED", "402.15", "2026-07-20T13:10:00Z"),
    ("AG-2606-210", "SR26_Social_Prospecting_Broad", "HP-02", "Harbor & Pine", "CMP-HP26",
     "Harbor Summer 2026", "META", "23851234567899012", "FINAL", "908.75", "2026-07-20T13:11:00Z"),
]

_SEED_EVENTS = [
    ("EV-2606-001", "AG-2606-108", "STATUS_CHANGE", "FINAL", "TEST", "2026-06-03T15:20:00Z",
     "Ad group reclassified from FINAL to TEST on 2026-06-03: media ops carousel-format experiment, never part of the client return."),
    ("EV-2606-002", "AG-2606-109", "STATUS_CHANGE", "PAUSED", "VOIDED", "2026-06-24T18:40:00Z",
     "Google Ads ad group removed on 2026-06-24 as a duplicate clearance search group; not billable and out of scope."),
    ("EV-2606-003", "AG-2606-110", "STATUS_CHANGE", "FINAL", "PAUSED", "2026-06-18T20:15:00Z",
     "TikTok ad group disabled on 2026-06-18 after creative fatigue; excluded from the June return."),
    ("EV-2606-004", "AG-2606-106", "SYNC_GAP", None, None, "2026-07-20T13:07:00Z",
     "TikTok report returned no spend metric for 2026-06-01..2026-06-30; spend is absent rather than 0.00 and must be posted before the channel ratio can be published."),
]


def _seed_spend_entries() -> Dict[str, dict]:
    entries: Dict[str, dict] = {}
    number = 0
    for row in _SEED_ROWS:
        key = row[0]
        spend = row[9]
        synced_at = row[10]
        if spend is None:
            continue
        number += 1
        entry_id = "SE-2606-%04d" % number
        entries[entry_id] = {
            "entry_id": entry_id,
            "ad_group_key": key,
            "effective_date": REPORTING_PERIOD_END,
            "spend_usd": spend,
            "value_state": _value_state(spend),
            "source": "PLATFORM_SYNC",
            "reason_code": None,
            "supersedes_entry_id": None,
            "posted_at": synced_at,
            "posted_by": "platform_sync",
        }
    return entries


def _seed_ad_groups() -> Dict[str, dict]:
    entries = _seed_spend_entries()
    effective: Dict[str, dict] = {}
    counts: Dict[str, int] = {}
    for entry in entries.values():
        key = entry["ad_group_key"]
        effective[key] = entry
        counts[key] = counts.get(key, 0) + 1
    groups: Dict[str, dict] = {}
    for row in _SEED_ROWS:
        (key, display_name, client_code, client_name, campaign_code, campaign_name,
         channel_code, platform_ref, status, _spend, synced_at) = row
        entry = effective.get(key)
        groups[key] = {
            "ad_group_key": key,
            "display_name": display_name,
            "client_code": client_code,
            "client_name": client_name,
            "campaign_code": campaign_code,
            "campaign_name": campaign_name,
            "channel_code": channel_code,
            "platform_ref": platform_ref,
            "status": status,
            "spend_usd": entry["spend_usd"] if entry else None,
            "spend_state": entry["value_state"] if entry else "ABSENT",
            "effective_entry_id": entry["entry_id"] if entry else None,
            "spend_entry_count": counts.get(key, 0),
            "version": counts.get(key, 0),
            "last_updated_at": synced_at,
            "reporting_period_start": REPORTING_PERIOD_START,
            "reporting_period_end": REPORTING_PERIOD_END,
        }
    return groups


def _seed_ad_group_events() -> Dict[str, dict]:
    events: Dict[str, dict] = {}
    for (event_id, key, event_type, from_status, to_status, occurred_at, detail) in _SEED_EVENTS:
        events[event_id] = {
            "event_id": event_id,
            "ad_group_key": key,
            "event_type": event_type,
            "from_status": from_status,
            "to_status": to_status,
            "occurred_at": occurred_at,
            "detail": detail,
        }
    return events


# --- state models -------------------------------------------------------------

StatusLiteral = Literal["FINAL", "TEST", "VOIDED", "PAUSED"]
ChannelLiteral = Literal["META", "GOOG", "TIKT"]
SpendStateLiteral = Literal["PRESENT", "ZERO", "ABSENT"]
ValueStateLiteral = Literal["PRESENT", "ZERO"]
SourceLiteral = Literal["PLATFORM_SYNC", "OPERATOR_CORRECTION"]
ReasonLiteral = Literal[
    "PLATFORM_SYNC_GAP",
    "PLATFORM_RESTATEMENT",
    "INVOICE_RECONCILIATION",
    "DATA_ENTRY_ERROR",
    "DUPLICATE_REMOVAL",
]


class AdGroup(BaseModel):
    ad_group_key: str = Field(description="Stable agency key such as AG-2606-101; the only safe join key.")
    display_name: str = Field(description="Platform ad-group/ad-set name; not unique across clients.")
    client_code: str = Field(description="Client scope code; WL-01 is Wren & Loom, HP-02 the decoy client.")
    client_name: str = Field(description="Human-readable client name paired with client_code.")
    campaign_code: str = Field(description="Campaign scope code such as CMP-SR26.")
    campaign_name: str = Field(description="Human-readable campaign name paired with campaign_code.")
    channel_code: ChannelLiteral = Field(description="Registered channel code: META, GOOG or TIKT.")
    platform_ref: str = Field(description="Normalized source identifier from the ad platform.")
    status: StatusLiteral = Field(description="Lifecycle status: FINAL, TEST, VOIDED or PAUSED.")
    spend_usd: Optional[str] = Field(description="Effective June 2026 spend as a two-decimal USD string; null when absent.")
    spend_state: SpendStateLiteral = Field(description="Derived spend state: PRESENT, ZERO or ABSENT.")
    effective_entry_id: Optional[str] = Field(description="Entry id currently supplying spend_usd, or null while absent.")
    spend_entry_count: int = Field(ge=0, description="Number of spend entries appended for this key.")
    version: int = Field(ge=0, description="Record version, incremented on every appended entry.")
    last_updated_at: str = Field(description="UTC timestamp of the seed sync or the most recent posted entry.")
    reporting_period_start: str = Field(description="First business date of the reporting window, 2026-06-01.")
    reporting_period_end: str = Field(description="Last business date of the reporting window, 2026-06-30.")


class SpendEntry(BaseModel):
    entry_id: str = Field(description="Ledger-assigned entry identifier, form SE-2606-000N.")
    ad_group_key: str = Field(description="Ad group this entry belongs to.")
    effective_date: str = Field(description="Reporting business date of the spend, inside the open June period.")
    spend_usd: str = Field(description="Posted amount as a non-negative two-decimal USD string, stored verbatim.")
    value_state: ValueStateLiteral = Field(description="PRESENT when above 0.00, ZERO when exactly 0.00.")
    source: SourceLiteral = Field(description="PLATFORM_SYNC for seeded entries, OPERATOR_CORRECTION for postings.")
    reason_code: Optional[ReasonLiteral] = Field(description="Correction reason; required when superseding existing spend.")
    supersedes_entry_id: Optional[str] = Field(description="Previously effective entry this one replaces, or null.")
    posted_at: str = Field(description="UTC timestamp when the entry was recorded.")
    posted_by: str = Field(description="Operator label for the entry; platform_sync for seeded entries.")


class AdGroupEvent(BaseModel):
    event_id: str = Field(description="Event identifier, form EV-2606-00N.")
    ad_group_key: str = Field(description="Ad group whose lifecycle or sync the event describes.")
    event_type: Literal["STATUS_CHANGE", "SYNC_GAP"] = Field(description="Lifecycle change or platform sync gap.")
    from_status: Optional[StatusLiteral] = Field(description="Prior status for a STATUS_CHANGE event, null otherwise.")
    to_status: Optional[StatusLiteral] = Field(description="Resulting status for a STATUS_CHANGE event, null otherwise.")
    occurred_at: str = Field(description="UTC timestamp of the platform event or sync run; before opening.")
    detail: str = Field(description="Plain-English explanation the analyst reads before deciding to hold or post.")


class CampaignSpendState(BaseModel):
    model_config = ConfigDict(validate_default=True)

    current_time: str = Field(default=OPENING_TIME, description="Environment clock; tools stamp new entries with it.")
    entry_seq: int = Field(default_factory=lambda: len(_seed_spend_entries()), ge=0,
                           description="Last issued spend-entry sequence number.")
    ad_groups: Dict[str, AdGroup] = Field(default_factory=_seed_ad_groups,
                                          description="Ad-group reporting rows keyed by ad_group_key.")
    spend_entries: Dict[str, SpendEntry] = Field(default_factory=_seed_spend_entries,
                                                 description="Append-only spend history keyed by entry_id.")
    ad_group_events: Dict[str, AdGroupEvent] = Field(default_factory=_seed_ad_group_events,
                                                     description="Seeded lifecycle and sync events keyed by event_id.")


# --- authoring invariants -----------------------------------------------------

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    before = _plain(before)
    after = _plain(after)
    before_groups = _plain_map(before.get("ad_groups"))
    groups = _plain_map(after.get("ad_groups"))
    before_entries = _plain_map(before.get("spend_entries"))
    entries = _plain_map(after.get("spend_entries"))

    for entry_id, entry in before_entries.items():
        current = entries.get(entry_id)
        if current is None:
            raise ValueError(
                "Spend entry %s is append-only and cannot be deleted; append a superseding entry instead." % entry_id
            )
        if current != entry:
            raise ValueError(
                "Spend entry %s must not be modified; append a superseding entry for ad group %s instead."
                % (entry_id, entry.get("ad_group_key"))
            )

    immutable = ("client_code", "campaign_code", "channel_code", "display_name", "platform_ref",
                 "reporting_period_start", "reporting_period_end", "status")
    for key, group in before_groups.items():
        current = groups.get(key)
        if current is None:
            raise ValueError("Ad group %s cannot be deleted from the ledger." % key)
        for name in immutable:
            if current.get(name) != group.get(name):
                raise ValueError(
                    "Ad group %s field %s is immutable; it must stay %r, not %r."
                    % (key, name, group.get(name), current.get(name))
                )

    for entry_id, entry in entries.items():
        key = entry.get("ad_group_key")
        if key not in groups:
            raise ValueError("Spend entry %s references ad group %s, which does not exist." % (entry_id, key))
        group = groups[key]
        effective_date = entry.get("effective_date")
        if not (group.get("reporting_period_start") <= str(effective_date) <= group.get("reporting_period_end")):
            raise ValueError(
                "Spend entry %s effective_date %r must fall inside %s..%s for ad group %s."
                % (entry_id, effective_date, group.get("reporting_period_start"),
                   group.get("reporting_period_end"), key)
            )
        amount = _amount(entry.get("spend_usd"))
        if amount is None:
            raise ValueError(
                "Spend entry %s spend_usd %r must be a non-negative two-decimal USD string such as '966.40'."
                % (entry_id, entry.get("spend_usd"))
            )
        if entry.get("value_state") != _value_state(entry["spend_usd"]):
            raise ValueError(
                "Spend entry %s value_state must be %s for spend_usd %r."
                % (entry_id, _value_state(entry["spend_usd"]), entry["spend_usd"])
            )
        superseded = entry.get("supersedes_entry_id")
        if superseded is not None:
            prior = entries.get(superseded)
            if prior is None:
                raise ValueError("Spend entry %s supersedes missing entry %s." % (entry_id, superseded))
            if prior.get("ad_group_key") != key:
                raise ValueError(
                    "Spend entry %s supersedes %s, which belongs to ad group %s, not %s."
                    % (entry_id, superseded, prior.get("ad_group_key"), key)
                )

    for key, group in groups.items():
        own = [entry for entry in entries.values() if entry.get("ad_group_key") == key]
        if int(group.get("spend_entry_count", -1)) != len(own):
            raise ValueError(
                "Ad group %s spend_entry_count must be %d to match its spend entries." % (key, len(own))
            )
        if int(group.get("version", -1)) != len(own):
            raise ValueError("Ad group %s version must be %d to match its spend entries." % (key, len(own)))
        effective_id = group.get("effective_entry_id")
        if effective_id is None:
            if group.get("spend_usd") is not None or group.get("spend_state") != "ABSENT":
                raise ValueError(
                    "Ad group %s has no effective entry, so spend_usd must be null and spend_state ABSENT."
                    % key
                )
        else:
            effective = entries.get(effective_id)
            if effective is None or effective.get("ad_group_key") != key:
                raise ValueError(
                    "Ad group %s effective_entry_id %s must name its own newest spend entry." % (key, effective_id)
                )
            latest = max(own, key=lambda item: (item.get("posted_at", ""), item.get("entry_id", "")))
            if latest.get("entry_id") != effective_id:
                raise ValueError(
                    "Ad group %s effective_entry_id must be the newest entry %s, not %s."
                    % (key, latest.get("entry_id"), effective_id)
                )
            if group.get("spend_usd") != effective.get("spend_usd"):
                raise ValueError(
                    "Ad group %s spend_usd must equal effective entry %s value %r."
                    % (key, effective_id, effective.get("spend_usd"))
                )
            if group.get("spend_state") != effective.get("value_state"):
                raise ValueError(
                    "Ad group %s spend_state must equal effective entry %s value_state %s."
                    % (key, effective_id, effective.get("value_state"))
                )

    for event_id, event in _plain_map(after.get("ad_group_events")).items():
        if event.get("ad_group_key") not in groups:
            raise ValueError(
                "Event %s references ad group %s, which does not exist." % (event_id, event.get("ad_group_key"))
            )


def _plain_map(value: object) -> Dict[str, dict]:
    if not isinstance(value, dict):
        return {}
    return {str(key): _plain(row) for key, row in value.items()}


# --- serializers --------------------------------------------------------------

def _ad_group_full(group: AdGroup) -> dict:
    return {
        "ad_group_key": group.ad_group_key,
        "display_name": group.display_name,
        "client_code": group.client_code,
        "client_name": group.client_name,
        "campaign_code": group.campaign_code,
        "campaign_name": group.campaign_name,
        "channel_code": group.channel_code,
        "platform_ref": group.platform_ref,
        "status": group.status,
        "spend_usd": group.spend_usd,
        "spend_state": group.spend_state,
        "effective_entry_id": group.effective_entry_id,
        "spend_entry_count": group.spend_entry_count,
        "version": group.version,
        "reporting_period_start": group.reporting_period_start,
        "reporting_period_end": group.reporting_period_end,
        "last_updated_at": group.last_updated_at,
    }


def _ad_group_search_row(group: AdGroup) -> dict:
    return {
        "ad_group_key": group.ad_group_key,
        "display_name": group.display_name,
        "client_code": group.client_code,
        "client_name": group.client_name,
        "campaign_code": group.campaign_code,
        "channel_code": group.channel_code,
        "status": group.status,
        "spend_usd": group.spend_usd,
        "spend_state": group.spend_state,
    }


def _entry_full(entry: SpendEntry) -> dict:
    return {
        "entry_id": entry.entry_id,
        "ad_group_key": entry.ad_group_key,
        "effective_date": entry.effective_date,
        "spend_usd": entry.spend_usd,
        "value_state": entry.value_state,
        "source": entry.source,
        "reason_code": entry.reason_code,
        "supersedes_entry_id": entry.supersedes_entry_id,
        "posted_at": entry.posted_at,
        "posted_by": entry.posted_by,
    }


def _event_full(event: AdGroupEvent) -> dict:
    return {
        "event_id": event.event_id,
        "ad_group_key": event.ad_group_key,
        "event_type": event.event_type,
        "from_status": event.from_status,
        "to_status": event.to_status,
        "occurred_at": event.occurred_at,
        "detail": event.detail,
    }


# --- environment --------------------------------------------------------------

class CampaignSpend:
    def __init__(self, config: dict):
        self.config = CampaignSpendState(**config)

    @tool
    def list_ad_groups(
        self,
        client_code: str,
        campaign_code: str,
        start_date: str,
        end_date: str,
        status: Optional[Literal["FINAL", "TEST", "VOIDED", "PAUSED"]] = None,
        channel_code: Optional[Literal["META", "GOOG", "TIKT"]] = None,
    ) -> dict:
        """List ad groups in one client and campaign whose reporting window overlaps a date range.

        Every lifecycle status is returned unless a filter is supplied, so TEST, VOIDED and PAUSED
        rows stay visible beside eligible FINAL rows; an unknown client or campaign returns an empty
        list. No spend total is ever computed here, and the response is a read that never writes.

        Args:
            client_code: Client scope code, matched exactly, e.g. "WL-01".
            campaign_code: Campaign scope code, matched exactly, e.g. "CMP-SR26".
            start_date: First reporting date of the window, YYYY-MM-DD, inclusive.
            end_date: Last reporting date of the window, YYYY-MM-DD, inclusive.
            status: Optional lifecycle filter; omit to see FINAL, TEST, VOIDED and PAUSED together.
            channel_code: Optional channel filter; omit to see META, GOOG and TIKT together.

        Returns:
            {"ad_groups": [...], "count": n, "scope": {...}} with each row's stable ad_group_key,
            channel_code, status, nullable spend_usd and spend_state (PRESENT, ZERO or ABSENT).
        """
        for name, value in (("client_code", client_code), ("campaign_code", campaign_code),
                            ("start_date", start_date), ("end_date", end_date)):
            if not isinstance(value, str):
                return _error("INVALID_ARGUMENT", "%s is required and must be a string." % name, name)
        if status is not None and (not isinstance(status, str) or status not in AD_GROUP_STATUSES):
            return _error("INVALID_ARGUMENT",
                          "status must be FINAL, TEST, VOIDED or PAUSED when supplied.", "status")
        if channel_code is not None and (not isinstance(channel_code, str) or channel_code not in CHANNEL_CODES):
            return _error("INVALID_ARGUMENT",
                          "channel_code must be META, GOOG or TIKT when supplied.", "channel_code")
        start = _canonical_date(start_date)
        if start is None:
            return _error("INVALID_DATE", "start_date must be a real calendar date in YYYY-MM-DD form.", "start_date")
        end = _canonical_date(end_date)
        if end is None:
            return _error("INVALID_DATE", "end_date must be a real calendar date in YYYY-MM-DD form.", "end_date")
        if start > end:
            return _error("INVALID_DATE_RANGE", "start_date must be on or before end_date.", "start_date")

        rows: List[dict] = []
        for key in sorted(self.config.ad_groups):
            group = self.config.ad_groups[key]
            if group.client_code != client_code or group.campaign_code != campaign_code:
                continue
            if group.reporting_period_start > end_date or group.reporting_period_end < start_date:
                continue
            if status is not None and group.status != status:
                continue
            if channel_code is not None and group.channel_code != channel_code:
                continue
            rows.append(_ad_group_full(group))
        return {
            "ad_groups": rows,
            "count": len(rows),
            "scope": {
                "client_code": client_code,
                "campaign_code": campaign_code,
                "start_date": start_date,
                "end_date": end_date,
            },
        }

    @tool
    def search_ad_groups(
        self,
        name_fragment: str,
        client_code: Optional[str] = None,
        campaign_code: Optional[str] = None,
        channel_code: Optional[Literal["META", "GOOG", "TIKT"]] = None,
    ) -> dict:
        """Search display names across every client and campaign with a case-insensitive fragment.

        Display names repeat across clients, so this is how an identically named decoy row is found
        beside the in-scope row. Status and eligibility are never filtered, no spend total is
        computed, and a fragment that matches nothing returns an empty list rather than an error.

        Args:
            name_fragment: Case-insensitive substring of display_name, e.g. "SR26_Social_Prospecting".
            client_code: Optional narrowing to one client code, e.g. "HP-02"; omit to search every client.
            campaign_code: Optional narrowing to one campaign code, e.g. "CMP-SR26".
            channel_code: Optional narrowing to one channel; valid values META, GOOG, TIKT.

        Returns:
            {"matches": [...], "count": n}; each match carries ad_group_key, display_name, client_code,
            client_name, campaign_code, channel_code, status, spend_usd and spend_state.
        """
        if not isinstance(name_fragment, str):
            return _error("INVALID_ARGUMENT", "name_fragment is required and must be a string.", "name_fragment")
        if not name_fragment.strip():
            return _error("INVALID_ARGUMENT", "name_fragment must contain at least one character.",
                          "name_fragment")
        for name, value in (("client_code", client_code), ("campaign_code", campaign_code)):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_ARGUMENT", "%s must be a string when supplied." % name, name)
        if channel_code is not None and (not isinstance(channel_code, str) or channel_code not in CHANNEL_CODES):
            return _error("INVALID_ARGUMENT",
                          "channel_code must be META, GOOG or TIKT when supplied.", "channel_code")

        needle = name_fragment.lower()
        matches: List[dict] = []
        for key in sorted(self.config.ad_groups):
            group = self.config.ad_groups[key]
            if needle not in group.display_name.lower():
                continue
            if client_code is not None and group.client_code != client_code:
                continue
            if campaign_code is not None and group.campaign_code != campaign_code:
                continue
            if channel_code is not None and group.channel_code != channel_code:
                continue
            matches.append(_ad_group_search_row(group))
        return {"matches": matches, "count": len(matches)}

    @tool
    def get_ad_group(self, ad_group_key: str) -> dict:
        """Read one ad group by its stable key, with its effective spend entry and seeded events.

        Works for any client and any status, so a wrong-but-existing key can be inspected before and
        after a posting. While the row is ABSENT the effective entry is null and spend_usd is null;
        the posting history itself is read with list_spend_entries.

        Args:
            ad_group_key: Stable agency key from list_ad_groups, search_ad_groups or a posting, e.g. "AG-2606-106".

        Returns:
            {"ad_group": {...full record...}, "effective_entry": entry or null, "events": [...] newest first}
            with event_type, statuses and the plain-English detail explaining holds and sync gaps.
        """
        if not isinstance(ad_group_key, str):
            return _error("INVALID_ARGUMENT", "ad_group_key is required and must be a string.", "ad_group_key")
        group = self.config.ad_groups.get(ad_group_key)
        if group is None:
            return _error("AD_GROUP_NOT_FOUND",
                          "No ad group exists with the supplied ad_group_key.", "ad_group_key")
        entry = None
        if group.effective_entry_id is not None:
            found = self.config.spend_entries.get(group.effective_entry_id)
            if found is not None:
                entry = _entry_full(found)
        events = [
            _event_full(item)
            for item in sorted(
                (ev for ev in self.config.ad_group_events.values() if ev.ad_group_key == ad_group_key),
                key=lambda ev: (ev.occurred_at, ev.event_id),
                reverse=True,
            )
        ]
        return {"ad_group": _ad_group_full(group), "effective_entry": entry, "events": events}

    @tool
    def list_spend_entries(
        self,
        ad_group_key: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> dict:
        """Read the append-only spend history of one ad group, newest entry first.

        Entries are never mutated, so re-reading after a correction shows both the superseded figure
        and the figure that replaced it with the supersedes chain and reason code intact. An ABSENT
        row returns an empty history with count 0 rather than an error.

        Args:
            ad_group_key: Stable agency key whose posting history is being verified, e.g. "AG-2606-106".
            start_date: Optional inclusive lower bound on effective_date, YYYY-MM-DD.
            end_date: Optional inclusive upper bound on effective_date, YYYY-MM-DD.

        Returns:
            {"ad_group_key": ..., "entries": [...], "count": n} with entry_id, effective_date, spend_usd,
            value_state, source, reason_code, supersedes_entry_id, posted_at and posted_by.
        """
        if not isinstance(ad_group_key, str):
            return _error("INVALID_ARGUMENT", "ad_group_key is required and must be a string.", "ad_group_key")
        low = None
        if start_date is not None:
            if not isinstance(start_date, str):
                return _error("INVALID_ARGUMENT", "start_date must be a string when supplied.", "start_date")
            if _canonical_date(start_date) is None:
                return _error("INVALID_DATE", "start_date must be a real calendar date in YYYY-MM-DD form.",
                              "start_date")
            low = start_date
        high = None
        if end_date is not None:
            if not isinstance(end_date, str):
                return _error("INVALID_ARGUMENT", "end_date must be a string when supplied.", "end_date")
            if _canonical_date(end_date) is None:
                return _error("INVALID_DATE", "end_date must be a real calendar date in YYYY-MM-DD form.",
                              "end_date")
            high = end_date
        if low is not None and high is not None and low > high:
            return _error("INVALID_DATE_RANGE", "start_date must be on or before end_date.", "start_date")
        if ad_group_key not in self.config.ad_groups:
            return _error("AD_GROUP_NOT_FOUND",
                          "No ad group exists with the supplied ad_group_key.", "ad_group_key")

        rows: List[dict] = []
        for entry in self.config.spend_entries.values():
            if entry.ad_group_key != ad_group_key:
                continue
            if low is not None and entry.effective_date < low:
                continue
            if high is not None and entry.effective_date > high:
                continue
            rows.append(_entry_full(entry))
        rows.sort(key=lambda item: (item["posted_at"], item["entry_id"]), reverse=True)
        return {"ad_group_key": ad_group_key, "entries": rows, "count": len(rows)}

    @tool
    def get_ledger_reference(self) -> dict:
        """Read the ledger's closed vocabularies and scope constants.

        Pure reference read: it never returns ad-group data and cannot change state. Use it to confirm
        the lifecycle statuses, the registered channel codes, what each spend state means, the accepted
        correction reasons and the June reporting period a posted effective_date must fall inside.

        Returns:
            The status, channel and spend-state lists, the five reason codes with their meanings, plus
            reporting_period_start, reporting_period_end, currency and money_format.
        """
        return {
            "ad_group_status": list(AD_GROUP_STATUSES),
            "channel_code": list(CHANNEL_CODES),
            "spend_state": [dict(item) for item in SPEND_STATE_DESCRIPTIONS],
            "reason_code": [dict(item) for item in REASON_DESCRIPTIONS],
            "reporting_period_start": REPORTING_PERIOD_START,
            "reporting_period_end": REPORTING_PERIOD_END,
            "currency": "USD",
            "money_format": "non-negative decimal string with exactly two decimals",
        }

    @tool
    def record_spend_entry(
        self,
        ad_group_key: str,
        effective_date: str,
        spend_usd: str,
        reason_code: Optional[Literal[
            "PLATFORM_SYNC_GAP",
            "PLATFORM_RESTATEMENT",
            "INVOICE_RECONCILIATION",
            "DATA_ENTRY_ERROR",
            "DUPLICATE_REMOVAL",
        ]] = None,
        expected_current_spend: Optional[str] = _UNSET,
    ) -> dict:
        """Append one dated USD spend entry to an ad group, superseding any current effective value.

        This is the ledger's only write. The amount is stored exactly as submitted and no channel total
        is computed. Posting never changes status, channel_code, client_code, campaign_code or
        display_name, and a syntactically valid posting aimed at a wrong-but-existing key, a wrong June
        date or a TEST/VOIDED/PAUSED row is accepted, so correctness is proven by reading the history back.
        reason_code is required when the row already has effective spend and optional on an ABSENT row.

        Args:
            ad_group_key: Stable agency key to post against, e.g. "AG-2606-106".
            effective_date: Reporting business date, YYYY-MM-DD, inside 2026-06-01..2026-06-30.
            spend_usd: Non-negative USD decimal string with exactly two decimals, e.g. "966.40" or "0.00".
            reason_code: Correction reason; valid values PLATFORM_SYNC_GAP, PLATFORM_RESTATEMENT,
                INVOICE_RECONCILIATION, DATA_ENTRY_ERROR, DUPLICATE_REMOVAL.
            expected_current_spend: Optional optimistic guard: omit to post without a guard, pass null to
                require that the row is currently ABSENT, or pass a two-decimal string that must equal the
                current effective spend.

        Returns:
            http_status 200 with "entry" (the appended entry), "previous" (spend_usd, spend_state,
            effective_entry_id before the post) and "ad_group" (the updated summary); read the history
            with list_spend_entries to verify the result.
        """
        for name, value in (("ad_group_key", ad_group_key), ("effective_date", effective_date),
                            ("spend_usd", spend_usd)):
            if not isinstance(value, str):
                return _error("INVALID_ARGUMENT", "%s is required and must be a string." % name, name)
        if reason_code is not None and (not isinstance(reason_code, str) or reason_code not in REASON_CODES):
            return _error("INVALID_ARGUMENT",
                          "reason_code must be one of the registered correction reasons when supplied.",
                          "reason_code")

        group = self.config.ad_groups.get(ad_group_key)
        if group is None:
            return _error("AD_GROUP_NOT_FOUND",
                          "No ad group exists with the supplied ad_group_key.", "ad_group_key")

        if _canonical_date(effective_date) is None:
            return _error("INVALID_DATE",
                          "effective_date must be a real calendar date in YYYY-MM-DD form.",
                          "effective_date")
        if not (group.reporting_period_start <= effective_date <= group.reporting_period_end):
            return _error("DATE_OUT_OF_PERIOD",
                          "effective_date must fall inside %s..%s for this reporting period."
                          % (group.reporting_period_start, group.reporting_period_end),
                          "effective_date")

        amount = _amount(spend_usd)
        if amount is None:
            return _error("INVALID_AMOUNT",
                          "spend_usd must be a non-negative decimal string with exactly two decimals, "
                          "e.g. '966.40'.", "spend_usd")

        previous = {
            "spend_usd": group.spend_usd,
            "spend_state": group.spend_state,
            "effective_entry_id": group.effective_entry_id,
        }

        if expected_current_spend != _UNSET:
            if not isinstance(expected_current_spend, str) and expected_current_spend is not None:
                return _error("INVALID_ARGUMENT",
                              "expected_current_spend must be a two-decimal string or null when supplied.",
                              "expected_current_spend")
            if expected_current_spend != group.spend_usd:
                return _error("CONFLICT_CURRENT_SPEND",
                              "expected_current_spend %r does not match the current effective spend %r."
                              % (expected_current_spend, group.spend_usd),
                              "expected_current_spend")

        if group.spend_state != "ABSENT" and reason_code is None:
            return _error("MISSING_REASON_CODE",
                          "reason_code is required because ad group %s already has effective spend %s."
                          % (ad_group_key, group.spend_usd),
                          "reason_code")

        base = self.config.model_dump()
        entries = dict(base["spend_entries"])
        groups = dict(base["ad_groups"])
        sequence = int(base.get("entry_seq") or 0)
        taken = set(entries.keys())
        while True:
            sequence += 1
            entry_id = "SE-2606-%04d" % sequence
            if entry_id not in taken:
                break
        now = str(base.get("current_time") or OPENING_TIME)

        entry_payload = {
            "entry_id": entry_id,
            "ad_group_key": ad_group_key,
            "effective_date": effective_date,
            "spend_usd": spend_usd,
            "value_state": _value_state(spend_usd),
            "source": "OPERATOR_CORRECTION",
            "reason_code": reason_code,
            "supersedes_entry_id": group.effective_entry_id,
            "posted_at": now,
            "posted_by": OPERATOR,
        }
        entries[entry_id] = entry_payload

        group_payload = dict(groups[ad_group_key])
        group_payload.update({
            "spend_usd": spend_usd,
            "spend_state": _value_state(spend_usd),
            "effective_entry_id": entry_id,
            "spend_entry_count": int(group.spend_entry_count) + 1,
            "version": int(group.version) + 1,
            "last_updated_at": now,
        })
        groups[ad_group_key] = group_payload

        base["spend_entries"] = entries
        base["ad_groups"] = groups
        base["entry_seq"] = sequence
        candidate = CampaignSpendState(**base)
        self.config = candidate

        updated = self.config.ad_groups[ad_group_key]
        return {
            "http_status": 200,
            "entry": entry_payload,
            "previous": previous,
            "ad_group": {
                "ad_group_key": updated.ad_group_key,
                "client_code": updated.client_code,
                "campaign_code": updated.campaign_code,
                "channel_code": updated.channel_code,
                "status": updated.status,
                "spend_usd": updated.spend_usd,
                "spend_state": updated.spend_state,
                "effective_entry_id": updated.effective_entry_id,
                "spend_entry_count": updated.spend_entry_count,
                "version": updated.version,
                "last_updated_at": updated.last_updated_at,
            },
        }


DATABASE_SCHEMA = [AdGroup, SpendEntry, AdGroupEvent, CampaignSpendState]
TOOL_CLASS = CampaignSpend
