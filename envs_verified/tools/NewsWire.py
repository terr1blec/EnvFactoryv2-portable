"""NewsWire: the dated market-news desk of the Tidewater Investment Club."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------
# Catalogs
# --------------------------------------------------------------------------

KEYWORDS: Tuple[str, ...] = (
    "earnings",
    "macro",
    "crypto",
    "forex",
    "regulation",
    "analyst-rating",
    "fund",
    "market-close",
    "custody",
    "listing",
)

CITATION_PURPOSES: Tuple[str, ...] = (
    "instruction_rationale",
    "fund_subscription_rationale",
    "market_commentary",
    "watchlist_note",
)

CITATION_RETRACTION_REASONS: Tuple[str, ...] = (
    "cited_wrong_item",
    "instrument_scope_changed",
    "item_withdrawn",
    "instruction_cancelled",
)

WITHDRAWAL_REASONS: Tuple[str, ...] = (
    "publisher_retraction",
    "mistaken_identity",
    "wrong_source",
    "editorial_error",
)

SOURCE_KINDS: Tuple[str, ...] = (
    "wire",
    "financial_publisher",
    "analyst_research",
    "exchange_notice",
    "trade_press",
)

ASSET_CLASSES: Tuple[str, ...] = ("equity", "currency_pair", "digital_asset")

CURRENCIES: Dict[str, int] = {
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "CAD": 2,
    "JPY": 0,
    "CHF": 2,
}

NY_TZ = timezone(timedelta(hours=-4))  # America/New_York, EDT on the opening date
_NY = NY_TZ


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------


class NewsSource(BaseModel):
    source_code: str = Field(description="Stable local publisher identifier, e.g. SRC-RTRS.")
    source_name: str = Field(description="Attribution string shown to analysts.")
    source_domain: Optional[str] = Field(default=None, description="Publisher web domain; null for the exchange notice desk.")
    source_kind: Literal[
        "wire", "financial_publisher", "analyst_research", "exchange_notice", "trade_press"
    ] = Field(description="Publisher category.")
    status: Literal["active", "retired"] = Field(description="Only active sources may be attributed.")
    homepage_url: Optional[str] = Field(default=None, description="Optional publisher homepage.")


class InstrumentTag(BaseModel):
    symbol: str = Field(description="Instrument symbol exactly as the peer instrument master spells it.")
    quote_currency: Literal["USD", "EUR", "GBP", "CAD", "JPY", "CHF"] = Field(
        description="ISO 4217 quote currency of the instrument."
    )
    asset_class: Literal["equity", "currency_pair", "digital_asset"] = Field(
        description="Asset class of the instrument."
    )


class NewsItem(BaseModel):
    news_ref: str = Field(description="Desk reference in the form NW-YYYY-NNNN.")
    headline: str = Field(description="Published headline of the current version.")
    summary: str = Field(description="Short abstract shown in search rows.")
    article_url: str = Field(description="Link to the publisher article.")
    author: Optional[str] = Field(default=None, description="Optional byline.")
    keywords: List[str] = Field(default_factory=list, description="Topic catalog tags.")
    image_url: Optional[str] = Field(default=None, description="Optional lead image URL.")
    source_code: str = Field(description="Publisher code attributed on the current version.")
    source_name: str = Field(description="Publisher name frozen on the current version.")
    source_domain: Optional[str] = Field(default=None, description="Publisher domain frozen with the name.")
    instrument_tags: List[InstrumentTag] = Field(description="Non-empty ordered instrument tag list.")
    published_at: str = Field(description="Publisher's stated publication instant, UTC with Z suffix.")
    ingested_at: str = Field(description="System instant of first publication; never rewritten.")
    status: Literal["published", "superseded", "withdrawn"] = Field(description="Item lifecycle status.")
    current_version: int = Field(ge=1, description="Latest revision number.")
    supersedes: Optional[str] = Field(default=None, description="Earlier item this one replaced.")
    superseded_by: Optional[str] = Field(default=None, description="Successor item that replaced this one.")
    withdrawal_reason: Optional[
        Literal["publisher_retraction", "mistaken_identity", "wrong_source", "editorial_error"]
    ] = Field(default=None, description="Why the item was withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="System instant of withdrawal.")
    created_at: str = Field(description="System instant the item was first published.")
    updated_at: str = Field(description="System instant of the latest change.")


class NewsItemRevision(BaseModel):
    news_ref: str = Field(description="The published item this version belongs to.")
    version: int = Field(ge=1, description="Revision number starting at 1.")
    headline: str = Field(description="Headline as published in this version.")
    summary: str = Field(description="Summary as published in this version.")
    article_url: str = Field(description="Article link as published in this version.")
    author: Optional[str] = Field(default=None, description="Byline as published, or null.")
    keywords: List[str] = Field(default_factory=list, description="Topic tags as published.")
    image_url: Optional[str] = Field(default=None, description="Lead image as published, or null.")
    source_code: str = Field(description="Publisher code used in this version.")
    source_name: str = Field(description="Publisher name frozen in this version.")
    source_domain: Optional[str] = Field(default=None, description="Publisher domain in this version.")
    instrument_tags: List[InstrumentTag] = Field(description="Instrument tags as published in this version.")
    published_at: str = Field(description="Publisher publication instant carried by this version.")
    revision_reason: str = Field(description="initial_publication for v1, else the amendment reason.")
    amended_at: str = Field(description="System instant this version was written.")
    content_digest: str = Field(description="Short stable digest of the version content.")


class NewsDraft(BaseModel):
    draft_ref: str = Field(description="Desk reference in the form ND-YYYY-NNNN.")
    headline: str = Field(description="Staged headline.")
    summary: str = Field(description="Staged short abstract.")
    article_url: str = Field(description="Staged publisher article link.")
    author: Optional[str] = Field(default=None, description="Optional byline, or null.")
    keywords: List[str] = Field(default_factory=list, description="Topic catalog tags.")
    image_url: Optional[str] = Field(default=None, description="Optional lead image URL, or null.")
    source_code: str = Field(description="Active NewsSource code to attribute.")
    instrument_tags: List[InstrumentTag] = Field(description="Non-empty tag list frozen at publication.")
    planned_published_at: str = Field(description="Publisher publication instant to use at publication.")
    created_at: str = Field(description="System instant the draft was staged.")
    updated_at: str = Field(description="System instant of the latest staged revision.")


class NewsCitation(BaseModel):
    citation_ref: str = Field(description="Desk reference in the form NC-YYYY-NNNN.")
    news_ref: str = Field(description="The cited item; fixed for the life of the citation.")
    cited_version: int = Field(ge=1, description="Item version cited; fixed for life.")
    cited_published_at: str = Field(description="Publication instant of the cited version.")
    cited_headline: str = Field(description="Headline of the cited version.")
    source_code: str = Field(description="Publisher code of the cited version.")
    source_name: str = Field(description="Publisher name as published in the cited version.")
    instrument_tags: List[InstrumentTag] = Field(description="Instrument tags of the cited version.")
    symbol: str = Field(description="Instrument symbol the citation is scoped to.")
    quote_currency: Literal["USD", "EUR", "GBP", "CAD", "JPY", "CHF"] = Field(
        description="Quote currency on the same tag as symbol."
    )
    purpose: Literal[
        "instruction_rationale",
        "fund_subscription_rationale",
        "market_commentary",
        "watchlist_note",
    ] = Field(description="Why the item is relied on.")
    interval_start: str = Field(description="Start of the searched interval, as supplied.")
    interval_end: str = Field(description="End of the searched interval, as supplied.")
    cited_at: str = Field(description="System instant of citation; never back-dated.")
    status: Literal["active", "retracted"] = Field(description="Citation lifecycle status.")
    retraction_reason: Optional[
        Literal[
            "cited_wrong_item",
            "instrument_scope_changed",
            "item_withdrawn",
            "instruction_cancelled",
        ]
    ] = Field(default=None, description="Why the citation was retracted.")
    retracted_at: Optional[str] = Field(default=None, description="System instant of retraction.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Desk clock.")
    news_sources: Dict[str, NewsSource] = Field(default_factory=dict)
    news_items: Dict[str, NewsItem] = Field(default_factory=dict)
    news_revisions: Dict[str, NewsItemRevision] = Field(default_factory=dict)
    news_drafts: Dict[str, NewsDraft] = Field(default_factory=dict)
    news_citations: Dict[str, NewsCitation] = Field(default_factory=dict)
    news_seq: int = Field(default=0, description="Published item counter.")
    draft_seq: int = Field(default=0, description="Draft counter.")
    citation_seq: int = Field(default=0, description="Citation counter.")


DATABASE_SCHEMA = [NewsSource, InstrumentTag, NewsItem, NewsItemRevision, NewsDraft, NewsCitation, MainModel]


AUTHORING_POLICY = {
    "seed": [
        "/news_sources",
        "/news_items",
        "/news_revisions",
        "/news_drafts",
        "/news_citations",
        "/current_time",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/news_seq",
        "/draft_seq",
        "/citation_seq",
    ],
    "collections": {
        "/news_sources": {"key": "source_code"},
        "/news_items": {"key": "news_ref", "counter": "/news_seq", "counter_prefix": "NW-", "counter_offset": 0},
        "/news_drafts": {"key": "draft_ref", "counter": "/draft_seq", "counter_prefix": "ND-", "counter_offset": 0},
        "/news_citations": {"key": "citation_ref", "counter": "/citation_seq", "counter_prefix": "NC-", "counter_offset": 0},
    },
}


# --------------------------------------------------------------------------
# Opening fixtures
# --------------------------------------------------------------------------


def _digest(*parts: str) -> str:
    payload = "\u0001".join(parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]


def _tag(symbol: str, quote_currency: str, asset_class: str) -> InstrumentTag:
    return InstrumentTag(symbol=symbol, quote_currency=quote_currency, asset_class=asset_class)


_SEED_SOURCES = [
    NewsSource(source_code="SRC-RTRS", source_name="Reuters", source_domain="reuters.com",
               source_kind="wire", status="active", homepage_url="https://www.reuters.com/"),
    NewsSource(source_code="SRC-BNZG", source_name="Benzinga", source_domain="benzinga.com",
               source_kind="financial_publisher", status="active", homepage_url="https://www.benzinga.com/"),
    NewsSource(source_code="SRC-DJNW", source_name="Dow Jones Newswires", source_domain="dowjones.com",
               source_kind="wire", status="active", homepage_url="https://www.dowjones.com/"),
    NewsSource(source_code="SRC-CDSK", source_name="CoinDesk", source_domain="coindesk.com",
               source_kind="trade_press", status="active", homepage_url="https://www.coindesk.com/"),
    NewsSource(source_code="SRC-FXST", source_name="FXStreet", source_domain="fxstreet.com",
               source_kind="trade_press", status="active", homepage_url="https://www.fxstreet.com/"),
    NewsSource(source_code="SRC-MSTAR", source_name="Morningstar", source_domain="morningstar.com",
               source_kind="analyst_research", status="active", homepage_url="https://www.morningstar.com/"),
    NewsSource(source_code="SRC-PRNW", source_name="PR Newswire", source_domain="prnewswire.com",
               source_kind="wire", status="active", homepage_url="https://www.prnewswire.com/"),
    NewsSource(source_code="SRC-EXCH", source_name="Exchange Notice Desk", source_domain=None,
               source_kind="exchange_notice", status="active", homepage_url=None),
    NewsSource(source_code="SRC-LEGX", source_name="Legacy Wire (archive)", source_domain="legacywire.example",
               source_kind="wire", status="retired", homepage_url=None),
]

# (news_ref, headline, summary, article_url, author, keywords, image_url, source_code,
#  tags, published_at, ingested_at, status)
_SEED_ITEMS = [
    (
        "NW-2026-0001",
        "Bitcoin slips below the week's opening range as ETF flows cool",
        "Spot bitcoin funds saw net outflows for a third session, pressuring the largest digital asset.",
        "https://www.benzinga.com/markets/btc-etf-flows",
        "Jane Doe",
        ["crypto", "macro"],
        None,
        "SRC-BNZG",
        [_tag("BTCUSD", "USD", "digital_asset")],
        "2026-07-16T13:05:00Z",
        "2026-07-16T13:11:44Z",
        "published",
    ),
    (
        "NW-2026-0002",
        "Bitcoin steadies as custody demand offsets miner selling",
        "Custody inflows and steady spot volumes helped bitcoin hold the low end of its recent range.",
        "https://www.coindesk.com/markets/btc-custody-demand",
        "Mara Ellison",
        ["crypto", "custody"],
        None,
        "SRC-CDSK",
        [_tag("BTCUSD", "USD", "digital_asset")],
        "2026-07-17T20:40:00Z",
        "2026-07-17T20:47:02Z",
        "published",
    ),
    (
        "NW-2026-0003",
        "Euro firms as traders trim ECB cut odds",
        "EUR/USD pushed higher after a firmer euro-area inflation print trimmed rate-cut expectations.",
        "https://www.fxstreet.com/news/eurusd-ecb-cut-odds",
        "Luis Barros",
        ["forex", "macro"],
        None,
        "SRC-FXST",
        [_tag("EURUSD", "USD", "currency_pair")],
        "2026-07-17T18:30:00Z",
        "2026-07-17T18:36:19Z",
        "published",
    ),
    (
        "NW-2026-0004",
        "Apple holds gains as services revenue offsets hardware softness",
        "Analysts kept a constructive view on Apple after services growth covered lighter device sales.",
        "https://www.morningstar.com/stocks/aapl-services-revenue",
        "Priya Nandakumar",
        ["earnings", "analyst-rating"],
        None,
        "SRC-MSTAR",
        [_tag("AAPL", "USD", "equity")],
        "2026-07-15T15:12:00Z",
        "2026-07-15T15:20:51Z",
        "published",
    ),
]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _rev_key(news_ref: str, version: int) -> str:
    return f"{news_ref}:{version}"


def _content_digest(headline: str, summary: str, article_url: str, source_code: str,
                    tags: List[InstrumentTag], published_at: str) -> str:
    tag_text = ";".join(f"{t.symbol}|{t.quote_currency}|{t.asset_class}" for t in tags)
    return _digest(headline, summary, article_url, source_code, tag_text, published_at)


def _parse_instant(raw: str, field: str):
    if not isinstance(raw, str):
        return None, _err("invalid_type", f"{field} must be an ISO 8601 string with an explicit UTC offset.", field)
    text = raw.strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None, _err("invalid_instant", f"{field} {raw!r} is not a valid ISO 8601 instant.", field)
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None, _err(
            "missing_offset",
            f"{field} {raw!r} has no UTC offset; supply an offset-aware instant such as 2026-07-16T13:05:00Z.",
            field,
        )
    return dt.astimezone(timezone.utc), None


def _parse_bound(raw: str, field: str, end_of_day: bool):
    if not isinstance(raw, str):
        return None, _err("invalid_type", f"{field} must be a YYYY-MM-DD date or an offset-aware ISO 8601 instant.", field)
    text = raw.strip()
    if _DATE_RE.match(text):
        try:
            day = datetime.strptime(text, "%Y-%m-%d").date()
        except ValueError:
            return None, _err("invalid_date", f"{field} {raw!r} is not a real calendar date.", field)
        if day.strftime("%Y-%m-%d") != text:
            return None, _err("invalid_date", f"{field} {raw!r} is not a real calendar date in YYYY-MM-DD form.", field)
        start = datetime(day.year, day.month, day.day, tzinfo=_NY)
        if end_of_day:
            return (start + timedelta(days=1)).astimezone(timezone.utc) - timedelta(microseconds=1), None
        return start.astimezone(timezone.utc), None
    return _parse_instant(text, field)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _paging(limit, offset):
    size = 20
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            return None, None, _err("invalid_type", "limit must be an integer.", "limit")
        if limit < 1 or limit > 100:
            return None, None, _err("invalid_limit", "limit must be between 1 and 100.", "limit")
        size = limit
    start = 0
    if offset is not None:
        if isinstance(offset, bool) or not isinstance(offset, int):
            return None, None, _err("invalid_type", "offset must be an integer.", "offset")
        if offset < 0:
            return None, None, _err("invalid_offset", "offset must be zero or greater.", "offset")
        start = offset
    return size, start, None


def _item_full(item: NewsItem) -> dict:
    return {
        "news_ref": item.news_ref,
        "headline": item.headline,
        "summary": item.summary,
        "article_url": item.article_url,
        "author": item.author,
        "keywords": list(item.keywords),
        "image_url": item.image_url,
        "source_code": item.source_code,
        "source_name": item.source_name,
        "source_domain": item.source_domain,
        "instrument_tags": [t.model_dump() for t in item.instrument_tags],
        "published_at": item.published_at,
        "ingested_at": item.ingested_at,
        "status": item.status,
        "current_version": item.current_version,
        "supersedes": item.supersedes,
        "superseded_by": item.superseded_by,
        "withdrawal_reason": item.withdrawal_reason,
        "withdrawn_at": item.withdrawn_at,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def _item_summary(item: NewsItem) -> dict:
    return {
        "news_ref": item.news_ref,
        "headline": item.headline,
        "summary": item.summary,
        "published_at": item.published_at,
        "source_code": item.source_code,
        "source_name": item.source_name,
        "instrument_tags": [t.model_dump() for t in item.instrument_tags],
        "keywords": list(item.keywords),
        "status": item.status,
        "current_version": item.current_version,
    }


def _draft_full(draft: NewsDraft) -> dict:
    return {
        "draft_ref": draft.draft_ref,
        "headline": draft.headline,
        "summary": draft.summary,
        "article_url": draft.article_url,
        "author": draft.author,
        "keywords": list(draft.keywords),
        "image_url": draft.image_url,
        "source_code": draft.source_code,
        "instrument_tags": [t.model_dump() for t in draft.instrument_tags],
        "planned_published_at": draft.planned_published_at,
        "created_at": draft.created_at,
        "updated_at": draft.updated_at,
    }


def _revision_full(rev: NewsItemRevision) -> dict:
    return {
        "news_ref": rev.news_ref,
        "version": rev.version,
        "headline": rev.headline,
        "summary": rev.summary,
        "article_url": rev.article_url,
        "author": rev.author,
        "keywords": list(rev.keywords),
        "image_url": rev.image_url,
        "source_code": rev.source_code,
        "source_name": rev.source_name,
        "source_domain": rev.source_domain,
        "instrument_tags": [t.model_dump() for t in rev.instrument_tags],
        "published_at": rev.published_at,
        "revision_reason": rev.revision_reason,
        "amended_at": rev.amended_at,
        "content_digest": rev.content_digest,
    }


class NewsWire:
    """The dated, source-attributed market-news desk of the Tidewater Investment Club."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.news_sources and not self.config.news_items:
            self._load_fixtures()

    # ------------------------------------------------------------------
    # opening world
    # ------------------------------------------------------------------
    def _load_fixtures(self) -> None:
        cfg = self.config
        for source in _SEED_SOURCES:
            cfg.news_sources[source.source_code] = source.model_copy(deep=True)
        for row in _SEED_ITEMS:
            (ref, headline, summary, url, author, keywords, image, code,
             tags, published_at, ingested_at, status) = row
            source = cfg.news_sources[code]
            item = NewsItem(
                news_ref=ref,
                headline=headline,
                summary=summary,
                article_url=url,
                author=author,
                keywords=list(keywords),
                image_url=image,
                source_code=code,
                source_name=source.source_name,
                source_domain=source.source_domain,
                instrument_tags=[t.model_copy(deep=True) for t in tags],
                published_at=published_at,
                ingested_at=ingested_at,
                status=status,
                current_version=1,
                created_at=ingested_at,
                updated_at=ingested_at,
            )
            cfg.news_items[ref] = item
            cfg.news_revisions[_rev_key(ref, 1)] = NewsItemRevision(
                news_ref=ref,
                version=1,
                headline=headline,
                summary=summary,
                article_url=url,
                author=author,
                keywords=list(keywords),
                image_url=image,
                source_code=code,
                source_name=source.source_name,
                source_domain=source.source_domain,
                instrument_tags=[t.model_copy(deep=True) for t in tags],
                published_at=published_at,
                revision_reason="initial_publication",
                amended_at=ingested_at,
                content_digest=_content_digest(
                    headline, summary, url, code, item.instrument_tags, published_at
                ),
            )
        cfg.news_seq = len(_SEED_ITEMS)
        cfg.draft_seq = 0
        cfg.citation_seq = 0

    # ------------------------------------------------------------------
    # small helpers
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time).astimezone(timezone.utc)

    def _now_iso(self) -> str:
        return _iso(self._now())

    def _alloc_ref(self, seq_attr: str, prefix: str, existing: Dict[str, object]) -> str:
        year = self._now().astimezone(_NY).year
        base = int(getattr(self.config, seq_attr))
        pattern = re.compile(rf"^{re.escape(prefix)}-\d{{4}}-(\d{{4}})$")
        for key in existing:
            match = pattern.match(key)
            if match:
                base = max(base, int(match.group(1)))
        number = base
        while True:
            number += 1
            candidate = f"{prefix}-{year}-{number:04d}"
            if candidate not in existing:
                setattr(self.config, seq_attr, number)
                return candidate

    def _source(self, code):
        if not isinstance(code, str):
            return None, _err("invalid_type", "source_code must be a string.", "source_code")
        source = self.config.news_sources.get(code)
        if source is None:
            return None, _err("source_not_found", f"No news source exists for {code}.", "source_code")
        if source.status != "active":
            return None, _err("source_retired", f"News source {code} is retired and cannot be attributed.", "source_code")
        return source, None

    def _tags(self, raw_tags, field: str = "instrument_tags"):
        if not isinstance(raw_tags, list):
            return None, _err("invalid_type", f"{field} must be a list of instrument tag objects.", field)
        if not raw_tags:
            return None, _err("empty_instrument_tags", f"{field} must contain at least one instrument tag.", field)
        tags: List[InstrumentTag] = []
        for index, raw in enumerate(raw_tags):
            if not isinstance(raw, dict):
                return None, _err("invalid_type", f"{field}[{index}] must be an object with symbol, quote_currency and asset_class.", field)
            for key in ("symbol", "quote_currency", "asset_class"):
                if key not in raw:
                    return None, _err("missing_field", f"{field}[{index}] is missing {key}.", field)
                if not isinstance(raw[key], str):
                    return None, _err("invalid_type", f"{field}[{index}].{key} must be a string.", field)
            symbol = raw["symbol"]
            if not symbol.strip():
                return None, _err("invalid_symbol", f"{field}[{index}].symbol must not be blank.", field)
            currency = raw["quote_currency"]
            if currency not in CURRENCIES:
                return None, _err("unknown_quote_currency", f"{field}[{index}].quote_currency {currency!r} is not an ISO 4217 code in the currency catalog.", field)
            asset_class = raw["asset_class"]
            if asset_class not in ASSET_CLASSES:
                return None, _err("unknown_asset_class", f"{field}[{index}].asset_class {asset_class!r} is not one of equity, currency_pair, digital_asset.", field)
            tags.append(InstrumentTag(symbol=symbol, quote_currency=currency, asset_class=asset_class))
        return tags, None

    def _keywords(self, raw_keywords, field: str = "keywords"):
        if raw_keywords is None:
            return [], None
        if not isinstance(raw_keywords, list):
            return None, _err("invalid_type", f"{field} must be a list of topic strings.", field)
        seen: List[str] = []
        for item in raw_keywords:
            if not isinstance(item, str):
                return None, _err("invalid_type", f"{field} entries must be strings.", field)
            if item not in KEYWORDS:
                return None, _err("unknown_keyword", f"{item!r} is not in the keyword catalog; use get_reference_data for the list.", field)
            if item not in seen:
                seen.append(item)
        return seen, None

    def _live_url_owner(self, article_url: str, exclude_ref: Optional[str] = None) -> Optional[str]:
        for ref, item in self.config.news_items.items():
            if exclude_ref is not None and ref == exclude_ref:
                continue
            if item.status in ("published", "superseded") and item.article_url == article_url:
                return ref
        return None

    def _tags_overlap(self, left_item: NewsItem, right_item: NewsItem) -> bool:
        left = {(t.symbol, t.quote_currency, t.asset_class) for t in left_item.instrument_tags}
        right = {(t.symbol, t.quote_currency, t.asset_class) for t in right_item.instrument_tags}
        return bool(left & right)

    def _check_supersession_links(self, item: NewsItem):
        """Re-validate the supersession links an item already carries after a content amendment."""
        if item.supersedes is not None:
            partner = self.config.news_items.get(item.supersedes)
            if partner is not None:
                if not self._tags_overlap(item, partner):
                    return _err(
                        "no_overlapping_tag",
                        f"{item.news_ref} and {partner.news_ref} would share no instrument tag; keep a tag they have in common.",
                        "instrument_tags",
                    )
                item_dt = datetime.fromisoformat(item.published_at.replace("Z", "+00:00"))
                partner_dt = datetime.fromisoformat(partner.published_at.replace("Z", "+00:00"))
                if item_dt < partner_dt:
                    return _err(
                        "successor_precedes_predecessor",
                        f"{item.news_ref} would be published at {item.published_at}, earlier than {partner.news_ref} at {partner.published_at}.",
                        "published_at",
                    )
        if item.superseded_by is not None:
            partner = self.config.news_items.get(item.superseded_by)
            if partner is not None:
                if not self._tags_overlap(item, partner):
                    return _err(
                        "no_overlapping_tag",
                        f"{item.news_ref} and {partner.news_ref} would share no instrument tag; keep a tag they have in common.",
                        "instrument_tags",
                    )
                item_dt = datetime.fromisoformat(item.published_at.replace("Z", "+00:00"))
                partner_dt = datetime.fromisoformat(partner.published_at.replace("Z", "+00:00"))
                if partner_dt < item_dt:
                    return _err(
                        "successor_precedes_predecessor",
                        f"{partner.news_ref} is published at {partner.published_at}, earlier than {item.news_ref} would be at {item.published_at}.",
                        "published_at",
                    )
        return None

    def _standing(self, citation: NewsCitation) -> str:
        item = self.config.news_items.get(citation.news_ref)
        if item is None:
            return "item_withdrawn"
        if item.status == "withdrawn":
            return "item_withdrawn"
        if item.status == "superseded":
            return "superseded_version"
        if citation.cited_version == item.current_version:
            return "current"
        return "item_amended"

    def _citation_full(self, citation: NewsCitation) -> dict:
        return {
            "citation_ref": citation.citation_ref,
            "news_ref": citation.news_ref,
            "cited_version": citation.cited_version,
            "cited_published_at": citation.cited_published_at,
            "cited_headline": citation.cited_headline,
            "source_code": citation.source_code,
            "source_name": citation.source_name,
            "instrument_tags": [t.model_dump() for t in citation.instrument_tags],
            "symbol": citation.symbol,
            "quote_currency": citation.quote_currency,
            "purpose": citation.purpose,
            "interval_start": citation.interval_start,
            "interval_end": citation.interval_end,
            "cited_at": citation.cited_at,
            "status": citation.status,
            "retraction_reason": citation.retraction_reason,
            "retracted_at": citation.retracted_at,
            "standing": self._standing(citation),
        }

    def _revision_for(self, news_ref: str, version: int) -> Optional[NewsItemRevision]:
        return self.config.news_revisions.get(_rev_key(news_ref, version))

    def _interval(self, interval_start, interval_end):
        start, error = _parse_bound(interval_start, "interval_start", end_of_day=False)
        if error is not None:
            return None, None, error
        end, error = _parse_bound(interval_end, "interval_end", end_of_day=True)
        if error is not None:
            return None, None, error
        if start > end:
            return None, None, _err("invalid_interval", "interval_start is later than interval_end.", "interval_start")
        return start, end, None

    def _publish_ready(self, headline: str, summary: str, article_url: str, source_code: str,
                       raw_tags, raw_keywords, planned_at: str, exclude_ref: Optional[str] = None):
        source, error = self._source(source_code)
        if error is not None:
            return None, error
        tags, error = self._tags(raw_tags)
        if error is not None:
            return None, error
        keywords, error = self._keywords(raw_keywords)
        if error is not None:
            return None, error
        published_dt, error = _parse_instant(planned_at, "published_at")
        if error is not None:
            return None, error
        if published_dt > self._now():
            return None, _err(
                "published_at_in_future",
                f"published_at {_iso(published_dt)} is later than the desk clock {self._now_iso()}; the item stays a draft until then.",
                "published_at",
            )
        owner = self._live_url_owner(article_url, exclude_ref=exclude_ref)
        if owner is not None:
            return None, _err(
                "duplicate_article_url",
                f"article_url is already used by live item {owner}; amend or supersede that item instead.",
                "article_url",
            )
        return {
            "source": source,
            "tags": tags,
            "keywords": keywords,
            "published_at": _iso(published_dt),
        }, None


    # ------------------------------------------------------------------
    # publication path (editor)
    # ------------------------------------------------------------------
    @tool
    def save_news_draft(
        self,
        headline: str,
        summary: str,
        article_url: str,
        source_code: str,
        instrument_tags: List[Dict[str, str]],
        planned_published_at: str,
        author: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        image_url: Optional[str] = None,
    ) -> dict:
        """Stage an editor-authored market news item, including an embargoed one whose publication instant is still in the future.

        Args:
            headline: Headline as the desk will publish it.
            summary: Short abstract shown in search rows.
            article_url: Publisher article link; must be unique among live items at publication.
            source_code: Active publisher code from list_news_sources, e.g. SRC-CDSK.
            instrument_tags: Non-empty list of {symbol, quote_currency, asset_class} objects, e.g. [{"symbol":"BTCUSD","quote_currency":"USD","asset_class":"digital_asset"}].
            planned_published_at: Offset-aware ISO 8601 publisher instant, e.g. 2026-07-20T09:40:00-04:00; may be in the future while staged.
            author: Optional byline.
            keywords: Optional topics from get_reference_data.
            image_url: Optional lead image URL.

        Returns:
            The staged draft object with draft_ref (ND-YYYY-NNNN) for update, discard or publish; or an error object.
        """
        for name, value in (
            ("headline", headline),
            ("summary", summary),
            ("article_url", article_url),
        ):
            if not isinstance(value, str):
                return _err("invalid_type", f"{name} must be a string.", name)
        if author is not None and not isinstance(author, str):
            return _err("invalid_type", "author must be a string or null.", "author")
        if image_url is not None and not isinstance(image_url, str):
            return _err("invalid_type", "image_url must be a string or null.", "image_url")
        source, error = self._source(source_code)
        if error is not None:
            return error
        tags, error = self._tags(instrument_tags)
        if error is not None:
            return error
        keyword_list, error = self._keywords(keywords)
        if error is not None:
            return error
        planned_dt, error = _parse_instant(planned_published_at, "planned_published_at")
        if error is not None:
            return error
        now_iso = self._now_iso()
        draft_ref = self._alloc_ref("draft_seq", "ND", self.config.news_drafts)
        draft = NewsDraft(
            draft_ref=draft_ref,
            headline=headline,
            summary=summary,
            article_url=article_url,
            author=author,
            keywords=keyword_list,
            image_url=image_url,
            source_code=source_code,
            instrument_tags=tags,
            planned_published_at=_iso(planned_dt),
            created_at=now_iso,
            updated_at=now_iso,
        )
        self.config.news_drafts[draft_ref] = draft
        return _draft_full(draft)

    @tool
    def update_news_draft(
        self,
        draft_ref: str,
        headline: Optional[str] = None,
        summary: Optional[str] = None,
        article_url: Optional[str] = None,
        source_code: Optional[str] = None,
        instrument_tags: Optional[List[Dict[str, str]]] = None,
        planned_published_at: Optional[str] = None,
        author: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        image_url: Optional[str] = None,
    ) -> dict:
        """Correct a staged draft before publication, replacing only the staged fields supplied.

        Args:
            draft_ref: Draft reference from save_news_draft or list_my_drafts.
            headline: Replacement headline.
            summary: Replacement summary.
            article_url: Replacement article link.
            source_code: Replacement active publisher code.
            instrument_tags: Replacement tag list; replaces the staged list entirely.
            planned_published_at: Replacement offset-aware publication instant.
            author: Replacement byline.
            keywords: Replacement topic list from get_reference_data.
            image_url: Replacement lead image URL.

        Returns:
            The updated draft object with its restamped updated_at, or an error object.
        """
        if not isinstance(draft_ref, str):
            return _err("invalid_type", "draft_ref must be a string.", "draft_ref")
        draft = self.config.news_drafts.get(draft_ref)
        if draft is None:
            return _err("draft_not_found", f"No draft exists for {draft_ref}.", "draft_ref")
        candidate = draft.model_copy(deep=True)
        for name, value in (
            ("headline", headline),
            ("summary", summary),
            ("article_url", article_url),
        ):
            if value is not None:
                if not isinstance(value, str):
                    return _err("invalid_type", f"{name} must be a string.", name)
                setattr(candidate, name, value)
        if author is not None:
            if not isinstance(author, str):
                return _err("invalid_type", "author must be a string.", "author")
            candidate.author = author
        if image_url is not None:
            if not isinstance(image_url, str):
                return _err("invalid_type", "image_url must be a string.", "image_url")
            candidate.image_url = image_url
        if source_code is not None:
            source, error = self._source(source_code)
            if error is not None:
                return error
            candidate.source_code = source.source_code
        if instrument_tags is not None:
            tags, error = self._tags(instrument_tags)
            if error is not None:
                return error
            candidate.instrument_tags = tags
        if keywords is not None:
            keyword_list, error = self._keywords(keywords)
            if error is not None:
                return error
            candidate.keywords = keyword_list
        if planned_published_at is not None:
            planned_dt, error = _parse_instant(planned_published_at, "planned_published_at")
            if error is not None:
                return error
            candidate.planned_published_at = _iso(planned_dt)
        if not candidate.instrument_tags:
            return _err("empty_instrument_tags", "instrument_tags must contain at least one instrument tag.", "instrument_tags")
        candidate.updated_at = self._now_iso()
        self.config.news_drafts[draft_ref] = candidate
        return _draft_full(candidate)

    @tool
    def discard_news_draft(self, draft_ref: str) -> dict:
        """Remove a staged draft that will not be published, so it never becomes a citeable item.

        Args:
            draft_ref: Draft reference from save_news_draft or list_my_drafts.

        Returns:
            The discarded draft_ref and headline with discarded true and the discard instant; or an error object. Published items cannot be discarded.
        """
        if not isinstance(draft_ref, str):
            return _err("invalid_type", "draft_ref must be a string.", "draft_ref")
        draft = self.config.news_drafts.get(draft_ref)
        if draft is None:
            return _err("draft_not_found", f"No draft exists for {draft_ref}.", "draft_ref")
        discarded_at = self._now_iso()
        del self.config.news_drafts[draft_ref]
        return {
            "draft_ref": draft.draft_ref,
            "headline": draft.headline,
            "discarded": True,
            "discarded_at": discarded_at,
        }

    @tool
    def publish_news_item(self, draft_ref: str) -> dict:
        """Freeze a staged draft into a published, searchable, citeable news item with its version 1 revision.

        Args:
            draft_ref: Draft reference returned by save_news_draft.

        Returns:
            The published item with its news_ref (NW-YYYY-NNNN), both instants, frozen source name and tags, or an error object. The draft is removed only on success.
        """
        if not isinstance(draft_ref, str):
            return _err("invalid_type", "draft_ref must be a string.", "draft_ref")
        draft = self.config.news_drafts.get(draft_ref)
        if draft is None:
            return _err("draft_not_found", f"No draft exists for {draft_ref}.", "draft_ref")
        ready, error = self._publish_ready(
            draft.headline,
            draft.summary,
            draft.article_url,
            draft.source_code,
            [t.model_dump() for t in draft.instrument_tags],
            list(draft.keywords),
            draft.planned_published_at,
        )
        if error is not None:
            return error
        now_iso = self._now_iso()
        news_ref = self._alloc_ref("news_seq", "NW", self.config.news_items)
        source = ready["source"]
        tags = ready["tags"]
        item = NewsItem(
            news_ref=news_ref,
            headline=draft.headline,
            summary=draft.summary,
            article_url=draft.article_url,
            author=draft.author,
            keywords=list(ready["keywords"]),
            image_url=draft.image_url,
            source_code=source.source_code,
            source_name=source.source_name,
            source_domain=source.source_domain,
            instrument_tags=tags,
            published_at=ready["published_at"],
            ingested_at=now_iso,
            status="published",
            current_version=1,
            created_at=now_iso,
            updated_at=now_iso,
        )
        revision = NewsItemRevision(
            news_ref=news_ref,
            version=1,
            headline=item.headline,
            summary=item.summary,
            article_url=item.article_url,
            author=item.author,
            keywords=list(item.keywords),
            image_url=item.image_url,
            source_code=item.source_code,
            source_name=item.source_name,
            source_domain=item.source_domain,
            instrument_tags=[t.model_copy(deep=True) for t in tags],
            published_at=item.published_at,
            revision_reason="initial_publication",
            amended_at=now_iso,
            content_digest=_content_digest(
                item.headline, item.summary, item.article_url, item.source_code, tags, item.published_at
            ),
        )
        self.config.news_items[news_ref] = item
        self.config.news_revisions[_rev_key(news_ref, 1)] = revision
        del self.config.news_drafts[draft_ref]
        return _item_full(item)

    @tool
    def amend_news_item(
        self,
        news_ref: str,
        revision_reason: str,
        headline: Optional[str] = None,
        summary: Optional[str] = None,
        article_url: Optional[str] = None,
        source_code: Optional[str] = None,
        instrument_tags: Optional[List[Dict[str, str]]] = None,
        published_at: Optional[str] = None,
        author: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        image_url: Optional[str] = None,
    ) -> dict:
        """Publish a corrected version of an existing item under the same news_ref, keeping every earlier version readable.

        Args:
            news_ref: Reference of the published item to amend, e.g. NW-2026-0001.
            revision_reason: Why the version is reissued; recorded on the new revision.
            headline: Corrected headline; omit to keep the current one.
            summary: Corrected summary.
            article_url: Corrected article link; must not belong to another live item.
            source_code: Corrected active publisher code; re-freezes the attribution name.
            instrument_tags: Corrected tag list of {symbol, quote_currency, asset_class}; replaces the whole list.
            published_at: Corrected offset-aware publisher instant, not later than the desk clock; it must keep any existing supersession link ordered (a successor never precedes the item it replaces).
            author: Corrected byline.
            keywords: Corrected topic list from get_reference_data.
            image_url: Corrected lead image URL.

        Returns:
            The amended item's news_ref, status, new current_version, frozen source and tags, the appended revision and updated_at; or an error object. A corrected published_at or tag list that would break an existing supersession link is refused with successor_precedes_predecessor or no_overlapping_tag.
        """
        if not isinstance(news_ref, str):
            return _err("invalid_type", "news_ref must be a string.", "news_ref")
        item = self.config.news_items.get(news_ref)
        if item is None:
            return _err("news_item_not_found", f"No news item exists for {news_ref}.", "news_ref")
        if item.status == "withdrawn":
            return _err("item_withdrawn", f"{news_ref} is withdrawn and cannot be amended; publish a replacement item instead.", "news_ref")
        if not isinstance(revision_reason, str) or not revision_reason.strip():
            return _err("invalid_revision_reason", "revision_reason is required and must not be blank.", "revision_reason")
        candidate = item.model_copy(deep=True)
        for name, value in (
            ("headline", headline),
            ("summary", summary),
            ("article_url", article_url),
        ):
            if value is not None:
                if not isinstance(value, str):
                    return _err("invalid_type", f"{name} must be a string.", name)
                setattr(candidate, name, value)
        if author is not None:
            if not isinstance(author, str):
                return _err("invalid_type", "author must be a string.", "author")
            candidate.author = author
        if image_url is not None:
            if not isinstance(image_url, str):
                return _err("invalid_type", "image_url must be a string.", "image_url")
            candidate.image_url = image_url
        if source_code is not None:
            if not isinstance(source_code, str):
                return _err("invalid_type", "source_code must be a string.", "source_code")
            candidate.source_code = source_code
        if instrument_tags is not None:
            tags, error = self._tags(instrument_tags)
            if error is not None:
                return error
            candidate.instrument_tags = tags
        if keywords is not None:
            keyword_list, error = self._keywords(keywords)
            if error is not None:
                return error
            candidate.keywords = keyword_list
        planned_at = published_at if published_at is not None else candidate.published_at
        ready, error = self._publish_ready(
            candidate.headline,
            candidate.summary,
            candidate.article_url,
            candidate.source_code,
            [t.model_dump() for t in candidate.instrument_tags],
            list(candidate.keywords),
            planned_at,
            exclude_ref=news_ref,
        )
        if error is not None:
            return error
        source = ready["source"]
        new_version = candidate.current_version + 1
        now_iso = self._now_iso()
        candidate.source_name = source.source_name
        candidate.source_domain = source.source_domain
        candidate.instrument_tags = ready["tags"]
        candidate.keywords = list(ready["keywords"])
        candidate.published_at = ready["published_at"]
        chain_error = self._check_supersession_links(candidate)
        if chain_error is not None:
            return chain_error
        candidate.current_version = new_version
        candidate.updated_at = now_iso
        revision = NewsItemRevision(
            news_ref=news_ref,
            version=new_version,
            headline=candidate.headline,
            summary=candidate.summary,
            article_url=candidate.article_url,
            author=candidate.author,
            keywords=list(candidate.keywords),
            image_url=candidate.image_url,
            source_code=candidate.source_code,
            source_name=candidate.source_name,
            source_domain=candidate.source_domain,
            instrument_tags=[t.model_copy(deep=True) for t in candidate.instrument_tags],
            published_at=candidate.published_at,
            revision_reason=revision_reason,
            amended_at=now_iso,
            content_digest=_content_digest(
                candidate.headline,
                candidate.summary,
                candidate.article_url,
                candidate.source_code,
                candidate.instrument_tags,
                candidate.published_at,
            ),
        )
        self.config.news_items[news_ref] = candidate
        self.config.news_revisions[_rev_key(news_ref, new_version)] = revision
        return {
            "news_ref": candidate.news_ref,
            "status": candidate.status,
            "current_version": candidate.current_version,
            "published_at": candidate.published_at,
            "source_name": candidate.source_name,
            "instrument_tags": [t.model_dump() for t in candidate.instrument_tags],
            "revision": {
                "version": revision.version,
                "revision_reason": revision.revision_reason,
                "amended_at": revision.amended_at,
                "content_digest": revision.content_digest,
            },
            "updated_at": candidate.updated_at,
        }

    @tool
    def supersede_news_item(self, news_ref: str, superseded_by: str) -> dict:
        """Link a newly published item over an earlier one when the publisher reissued the story as a separate article.

        Args:
            news_ref: The earlier item being replaced.
            superseded_by: The newly published successor item's news_ref.

        Returns:
            Both items' news_ref, status and links, with the successor's published_at; or an error object. Citations keep their own news_ref and read as superseded_version.
        """
        for name, value in (("news_ref", news_ref), ("superseded_by", superseded_by)):
            if not isinstance(value, str):
                return _err("invalid_type", f"{name} must be a string.", name)
        earlier = self.config.news_items.get(news_ref)
        if earlier is None:
            return _err("news_item_not_found", f"No news item exists for {news_ref}.", "news_ref")
        successor = self.config.news_items.get(superseded_by)
        if successor is None:
            return _err("news_item_not_found", f"No news item exists for {superseded_by}.", "superseded_by")
        if earlier.news_ref == successor.news_ref:
            return _err("invalid_supersession", "An item cannot supersede itself.", "superseded_by")
        if earlier.status == "withdrawn":
            return _err("item_withdrawn", f"{news_ref} is withdrawn and cannot be superseded.", "news_ref")
        if earlier.status == "superseded":
            return _err("already_superseded", f"{news_ref} is already superseded by {earlier.superseded_by}.", "news_ref")
        if successor.status == "withdrawn":
            return _err("item_withdrawn", f"{superseded_by} is withdrawn and cannot supersede another item.", "superseded_by")
        if successor.status == "superseded":
            return _err("already_superseded", f"{superseded_by} is itself superseded and cannot be the successor.", "superseded_by")
        earlier_tags = {(t.symbol, t.quote_currency, t.asset_class) for t in earlier.instrument_tags}
        successor_tags = {(t.symbol, t.quote_currency, t.asset_class) for t in successor.instrument_tags}
        if not (earlier_tags & successor_tags):
            return _err("no_overlapping_tag", f"{news_ref} and {superseded_by} share no instrument tag.", "superseded_by")
        earlier_dt = datetime.fromisoformat(earlier.published_at.replace("Z", "+00:00"))
        successor_dt = datetime.fromisoformat(successor.published_at.replace("Z", "+00:00"))
        if successor_dt < earlier_dt:
            return _err(
                "successor_precedes_predecessor",
                f"{superseded_by} was published at {successor.published_at}, earlier than {news_ref} at {earlier.published_at}.",
                "superseded_by",
            )
        now_iso = self._now_iso()
        new_earlier = earlier.model_copy(deep=True)
        new_earlier.status = "superseded"
        new_earlier.superseded_by = successor.news_ref
        new_earlier.updated_at = now_iso
        new_successor = successor.model_copy(deep=True)
        new_successor.supersedes = earlier.news_ref
        new_successor.updated_at = now_iso
        self.config.news_items[news_ref] = new_earlier
        self.config.news_items[superseded_by] = new_successor
        return {
            "news_ref": new_earlier.news_ref,
            "status": new_earlier.status,
            "superseded_by": new_earlier.superseded_by,
            "successor": {
                "news_ref": new_successor.news_ref,
                "status": new_successor.status,
                "supersedes": new_successor.supersedes,
                "published_at": new_successor.published_at,
            },
        }

    @tool
    def withdraw_news_item(self, news_ref: str, withdrawal_reason: str) -> dict:
        """Make a published item non-citeable after a retraction, mistaken tag or wrong source, while keeping it readable.

        Args:
            news_ref: Reference of the published item to withdraw.
            withdrawal_reason: One of publisher_retraction, mistaken_identity, wrong_source, editorial_error.

        Returns:
            The withdrawn item's news_ref, status, withdrawal_reason, withdrawn_at, current_version and superseded_by; or an error object.
        """
        if not isinstance(news_ref, str):
            return _err("invalid_type", "news_ref must be a string.", "news_ref")
        item = self.config.news_items.get(news_ref)
        if item is None:
            return _err("news_item_not_found", f"No news item exists for {news_ref}.", "news_ref")
        if not isinstance(withdrawal_reason, str) or withdrawal_reason not in WITHDRAWAL_REASONS:
            return _err(
                "invalid_withdrawal_reason",
                "withdrawal_reason must be one of publisher_retraction, mistaken_identity, wrong_source, editorial_error.",
                "withdrawal_reason",
            )
        if item.status == "withdrawn":
            return _err("already_withdrawn", f"{news_ref} is already withdrawn.", "news_ref")
        now_iso = self._now_iso()
        candidate = item.model_copy(deep=True)
        candidate.status = "withdrawn"
        candidate.withdrawal_reason = withdrawal_reason
        candidate.withdrawn_at = now_iso
        candidate.updated_at = now_iso
        self.config.news_items[news_ref] = candidate
        return {
            "news_ref": candidate.news_ref,
            "status": candidate.status,
            "withdrawal_reason": candidate.withdrawal_reason,
            "withdrawn_at": candidate.withdrawn_at,
            "current_version": candidate.current_version,
            "superseded_by": candidate.superseded_by,
        }

    @tool
    def search_news(
        self,
        symbol: str,
        quote_currency: str,
        interval_start: str,
        interval_end: str,
        keyword: Optional[str] = None,
        source_code: Optional[str] = None,
        asset_class: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Find published items for one symbol and quote currency inside an inclusive publication interval.

        Args:
            symbol: Instrument symbol exactly as authored on the tag, e.g. BTCUSD or EURUSD.
            quote_currency: ISO 4217 quote currency on the same tag, e.g. USD.
            interval_start: Inclusive lower bound on published_at; YYYY-MM-DD (New York local date) or an offset-aware instant.
            interval_end: Inclusive upper bound on published_at; YYYY-MM-DD (New York local date, whole day) or an offset-aware instant.
            keyword: Optional catalog topic filter.
            source_code: Optional publisher filter from list_news_sources.
            asset_class: Optional tag filter: equity, currency_pair or digital_asset.
            status: Optional status filter: published, superseded or withdrawn; omit for published plus superseded.
            limit: Page size, default 20, maximum 100.
            offset: 0-based row offset, default 0.

        Returns:
            count, the ordered items (news_ref, published_at, source_name, headline, tags, status) for the page, limit, offset and a message that reads "no items in interval" when empty; or an error object.
        """
        for name, value in (("symbol", symbol), ("quote_currency", quote_currency)):
            if not isinstance(value, str):
                return _err("invalid_type", f"{name} must be a string.", name)
        if quote_currency not in CURRENCIES:
            return _err("unknown_quote_currency", f"quote_currency {quote_currency!r} is not an ISO 4217 code in the currency catalog.", "quote_currency")
        start, end, error = self._interval(interval_start, interval_end)
        if error is not None:
            return error
        if keyword is not None and (not isinstance(keyword, str) or keyword not in KEYWORDS):
            return _err("unknown_keyword", f"keyword {keyword!r} is not in the keyword catalog.", "keyword")
        if asset_class is not None and (not isinstance(asset_class, str) or asset_class not in ASSET_CLASSES):
            return _err("unknown_asset_class", f"asset_class {asset_class!r} is not one of equity, currency_pair, digital_asset.", "asset_class")
        allowed_status = ("published", "superseded", "withdrawn")
        if status is not None and (not isinstance(status, str) or status not in allowed_status):
            return _err("unknown_status", "status must be published, superseded or withdrawn.", "status")
        page_size, page_offset, error = _paging(limit, offset)
        if error is not None:
            return error
        wanted_status = [status] if status is not None else ["published", "superseded"]
        matched: List[NewsItem] = []
        for item in self.config.news_items.values():
            if item.status not in wanted_status:
                continue
            tag_match = any(
                t.symbol == symbol and t.quote_currency == quote_currency for t in item.instrument_tags
            )
            if not tag_match:
                continue
            if asset_class is not None and not any(
                t.symbol == symbol and t.quote_currency == quote_currency and t.asset_class == asset_class
                for t in item.instrument_tags
            ):
                continue
            if keyword is not None and keyword not in item.keywords:
                continue
            if source_code is not None and item.source_code != source_code:
                continue
            published_dt = datetime.fromisoformat(item.published_at.replace("Z", "+00:00"))
            if published_dt < start or published_dt > end:
                continue
            matched.append(item)
        matched.sort(key=lambda i: (i.published_at, i.news_ref), reverse=True)
        page = matched[page_offset:page_offset + page_size]
        return {
            "count": len(matched),
            "items": [_item_summary(i) for i in page],
            "limit": page_size,
            "offset": page_offset,
            "message": None if matched else "no items in interval",
        }

    @tool
    def get_news_item(self, news_ref: str) -> dict:
        """Open one item by news_ref to read the full content, both instants, named source, tags and supersession state.

        Args:
            news_ref: Reference of the item, e.g. NW-2026-0001, from search_news or list_news_items.

        Returns:
            The full item including headline, summary, article_url, source name and domain, instrument_tags, published_at, ingested_at, status, current_version and supersession links; or an error object. Withdrawn items stay readable.
        """
        if not isinstance(news_ref, str):
            return _err("invalid_type", "news_ref must be a string.", "news_ref")
        item = self.config.news_items.get(news_ref)
        if item is None:
            return _err("news_item_not_found", f"No news item exists for {news_ref}.", "news_ref")
        return _item_full(item)

    @tool
    def list_news_items(
        self,
        symbol: Optional[str] = None,
        quote_currency: Optional[str] = None,
        source_code: Optional[str] = None,
        status: Optional[str] = None,
        interval_start: Optional[str] = None,
        interval_end: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Recover a news_ref without knowing it, by listing items filtered by instrument, source, status or publication window.

        Args:
            symbol: Optional instrument symbol filter, exact match.
            quote_currency: Required when symbol is supplied; ISO 4217 quote currency filter.
            source_code: Optional publisher filter.
            status: Optional status filter: published, superseded or withdrawn; omit for published plus superseded.
            interval_start: Optional inclusive lower bound on published_at; YYYY-MM-DD (New York local date) or offset-aware instant.
            interval_end: Optional inclusive upper bound on published_at; YYYY-MM-DD (New York local date) or offset-aware instant.
            limit: Page size, default 20, maximum 100.
            offset: 0-based row offset, default 0.

        Returns:
            count, the ordered item summaries (news_ref, headline, published_at, source_name, tags, status, current_version) for the page, limit and offset; an empty page is a success with count 0.
        """
        for name, value in (("symbol", symbol), ("quote_currency", quote_currency), ("source_code", source_code)):
            if value is not None and not isinstance(value, str):
                return _err("invalid_type", f"{name} must be a string.", name)
        if symbol is not None and quote_currency is None:
            return _err("quote_currency_required", "quote_currency is required when symbol is supplied.", "quote_currency")
        if quote_currency is not None and quote_currency not in CURRENCIES:
            return _err("unknown_quote_currency", f"quote_currency {quote_currency!r} is not an ISO 4217 code in the currency catalog.", "quote_currency")
        allowed_status = ("published", "superseded", "withdrawn")
        if status is not None and (not isinstance(status, str) or status not in allowed_status):
            return _err("unknown_status", "status must be published, superseded or withdrawn.", "status")
        start = end = None
        if interval_start is not None:
            start, error = _parse_bound(interval_start, "interval_start", end_of_day=False)
            if error is not None:
                return error
        if interval_end is not None:
            end, error = _parse_bound(interval_end, "interval_end", end_of_day=True)
            if error is not None:
                return error
        if start is not None and end is not None and start > end:
            return _err("invalid_interval", "interval_start is later than interval_end.", "interval_start")
        page_size, page_offset, error = _paging(limit, offset)
        if error is not None:
            return error
        wanted_status = [status] if status is not None else ["published", "superseded"]
        matched: List[NewsItem] = []
        for item in self.config.news_items.values():
            if item.status not in wanted_status:
                continue
            if symbol is not None and not any(
                t.symbol == symbol and t.quote_currency == quote_currency for t in item.instrument_tags
            ):
                continue
            if quote_currency is not None and symbol is None and not any(
                t.quote_currency == quote_currency for t in item.instrument_tags
            ):
                continue
            if source_code is not None and item.source_code != source_code:
                continue
            published_dt = datetime.fromisoformat(item.published_at.replace("Z", "+00:00"))
            if start is not None and published_dt < start:
                continue
            if end is not None and published_dt > end:
                continue
            matched.append(item)
        matched.sort(key=lambda i: (i.published_at, i.news_ref), reverse=True)
        page = matched[page_offset:page_offset + page_size]
        return {
            "count": len(matched),
            "items": [_item_summary(i) for i in page],
            "limit": page_size,
            "offset": page_offset,
        }

    @tool
    def list_news_revisions(self, news_ref: str) -> dict:
        """Show the version trail of one item, newest version first, so a citation can be checked against what it cited.

        Args:
            news_ref: Reference of the item whose versions are listed.

        Returns:
            news_ref, current_version, count and the revisions with version, content, source name, tags, published_at, revision_reason, amended_at and content_digest; or an error object.
        """
        if not isinstance(news_ref, str):
            return _err("invalid_type", "news_ref must be a string.", "news_ref")
        item = self.config.news_items.get(news_ref)
        if item is None:
            return _err("news_item_not_found", f"No news item exists for {news_ref}.", "news_ref")
        revisions = [
            rev for key, rev in self.config.news_revisions.items() if rev.news_ref == news_ref
        ]
        revisions.sort(key=lambda r: r.version, reverse=True)
        return {
            "news_ref": item.news_ref,
            "current_version": item.current_version,
            "count": len(revisions),
            "revisions": [_revision_full(r) for r in revisions],
        }

    @tool
    def list_my_drafts(self) -> dict:
        """Show the editor's unpublished staging list so a draft reference can be recovered for update, discard or publication.

        Returns:
            count and the drafts newest first with draft_ref, headline, source_code, instrument_tags, planned_published_at, created_at and updated_at. Drafts never appear in search_news.
        """
        drafts = list(self.config.news_drafts.values())
        drafts.sort(key=lambda d: (d.created_at, d.draft_ref), reverse=True)
        return {
            "count": len(drafts),
            "drafts": [
                {
                    "draft_ref": d.draft_ref,
                    "headline": d.headline,
                    "source_code": d.source_code,
                    "instrument_tags": [t.model_dump() for t in d.instrument_tags],
                    "planned_published_at": d.planned_published_at,
                    "created_at": d.created_at,
                    "updated_at": d.updated_at,
                }
                for d in drafts
            ],
        }

    @tool
    def list_news_sources(self, status: Optional[str] = None) -> dict:
        """List the publisher catalog so the editor can pick a valid source_code and the analyst can filter search.

        Args:
            status: Optional filter, active or retired; omit to return both.

        Returns:
            count and the source rows with source_code, source_name, source_domain, source_kind, status and homepage_url, sorted by name; or an error object.
        """
        if status is not None and (not isinstance(status, str) or status not in ("active", "retired")):
            return _err("unknown_status", "status must be active or retired.", "status")
        rows = [
            s for s in self.config.news_sources.values() if status is None or s.status == status
        ]
        rows.sort(key=lambda s: (s.source_name, s.source_code))
        return {
            "count": len(rows),
            "sources": [
                {
                    "source_code": s.source_code,
                    "source_name": s.source_name,
                    "source_domain": s.source_domain,
                    "source_kind": s.source_kind,
                    "status": s.status,
                    "homepage_url": s.homepage_url,
                }
                for s in rows
            ],
        }

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs the editor and analyst need so every supplied code is discoverable.

        Returns:
            keywords, citation_purposes, citation_retraction_reasons, currencies with minor_units, asset_classes, source_kinds and withdrawal_reasons.
        """
        return {
            "keywords": list(KEYWORDS),
            "citation_purposes": list(CITATION_PURPOSES),
            "citation_retraction_reasons": list(CITATION_RETRACTION_REASONS),
            "currencies": [
                {"code": code, "minor_units": CURRENCIES[code]} for code in CURRENCIES
            ],
            "asset_classes": list(ASSET_CLASSES),
            "source_kinds": list(SOURCE_KINDS),
            "withdrawal_reasons": list(WITHDRAWAL_REASONS),
        }

    @tool
    def record_news_citation(
        self,
        news_ref: str,
        symbol: str,
        quote_currency: str,
        purpose: str,
        interval_start: str,
        interval_end: str,
        cited_version: Optional[int] = None,
    ) -> dict:
        """Record that the analyst relies on one item version for one purpose and instrument, and return the citation_ref.

        Args:
            news_ref: Reference of the item being cited, from search_news or list_news_items.
            symbol: Instrument symbol the citation is scoped to; must appear on the cited version's tags.
            quote_currency: ISO 4217 quote currency on the same tag as symbol.
            purpose: One of instruction_rationale, fund_subscription_rationale, market_commentary, watchlist_note.
            interval_start: Start of the interval the analyst searched; YYYY-MM-DD (New York local) or offset-aware instant.
            interval_end: End of the interval the analyst searched; YYYY-MM-DD (New York local, whole day) or offset-aware instant; must contain the cited version's published_at.
            cited_version: Optional published version to cite; defaults to the item's current_version.

        Returns:
            The citation with citation_ref (NC-YYYY-NNNN), cited version content and source name, the scoped instrument, purpose, interval, cited_at, status and derived standing; or an error object.
        """
        for name, value in (("news_ref", news_ref), ("symbol", symbol), ("quote_currency", quote_currency)):
            if not isinstance(value, str):
                return _err("invalid_type", f"{name} must be a string.", name)
        item = self.config.news_items.get(news_ref)
        if item is None:
            return _err("news_item_not_found", f"No news item exists for {news_ref}.", "news_ref")
        if item.status == "withdrawn":
            return _err("item_withdrawn", f"{news_ref} is withdrawn and cannot be cited; publish a replacement item and cite that.", "news_ref")
        if not isinstance(purpose, str) or purpose not in CITATION_PURPOSES:
            return _err("unknown_purpose", "purpose must be one of instruction_rationale, fund_subscription_rationale, market_commentary, watchlist_note.", "purpose")
        if quote_currency not in CURRENCIES:
            return _err("unknown_quote_currency", f"quote_currency {quote_currency!r} is not an ISO 4217 code in the currency catalog.", "quote_currency")
        if cited_version is None:
            version = item.current_version
        else:
            if isinstance(cited_version, bool) or not isinstance(cited_version, int):
                return _err("invalid_type", "cited_version must be an integer.", "cited_version")
            version = cited_version
        revision = self._revision_for(news_ref, version)
        if revision is None:
            return _err("cited_version_not_found", f"{news_ref} has no published version {version}; current_version is {item.current_version}.", "cited_version")
        start, end, error = self._interval(interval_start, interval_end)
        if error is not None:
            return error
        published_dt = datetime.fromisoformat(revision.published_at.replace("Z", "+00:00"))
        if published_dt < start or published_dt > end:
            return _err(
                "published_at_outside_interval",
                f"{news_ref} was published at {revision.published_at}, outside {interval_start} to {interval_end}.",
                "interval_start",
            )
        tagged = any(
            t.symbol == symbol and t.quote_currency == quote_currency
            for t in revision.instrument_tags
        )
        if not tagged:
            return _err(
                "instrument_not_tagged",
                f"{news_ref} version {version} is not tagged with {symbol}/{quote_currency}.",
                "symbol",
            )
        citation_ref = self._alloc_ref("citation_seq", "NC", self.config.news_citations)
        citation = NewsCitation(
            citation_ref=citation_ref,
            news_ref=news_ref,
            cited_version=version,
            cited_published_at=revision.published_at,
            cited_headline=revision.headline,
            source_code=revision.source_code,
            source_name=revision.source_name,
            instrument_tags=[t.model_copy(deep=True) for t in revision.instrument_tags],
            symbol=symbol,
            quote_currency=quote_currency,
            purpose=purpose,
            interval_start=interval_start,
            interval_end=interval_end,
            cited_at=self._now_iso(),
            status="active",
        )
        self.config.news_citations[citation_ref] = citation
        return self._citation_full(citation)

    @tool
    def get_news_citation(self, citation_ref: str) -> dict:
        """Read back one citation with its re-derived standing and the current item state, so a rationale can be checked.

        Args:
            citation_ref: Reference returned by record_news_citation, e.g. NC-2026-0001.

        Returns:
            Every stored citation field with the standing derived at read time plus an item block (news_ref, status, current_version, superseded_by); or an error object.
        """
        if not isinstance(citation_ref, str):
            return _err("invalid_type", "citation_ref must be a string.", "citation_ref")
        citation = self.config.news_citations.get(citation_ref)
        if citation is None:
            return _err("citation_not_found", f"No citation exists for {citation_ref}.", "citation_ref")
        payload = self._citation_full(citation)
        item = self.config.news_items.get(citation.news_ref)
        payload["item"] = {
            "news_ref": citation.news_ref,
            "status": item.status if item is not None else "withdrawn",
            "current_version": item.current_version if item is not None else None,
            "superseded_by": item.superseded_by if item is not None else None,
        }
        return payload

    @tool
    def list_news_citations(
        self,
        news_ref: Optional[str] = None,
        symbol: Optional[str] = None,
        purpose: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Recover citations by item, instrument or purpose, with each standing re-derived at read time.

        Args:
            news_ref: Optional filter on the cited item.
            symbol: Optional filter on the citation's scoped symbol.
            purpose: Optional filter: instruction_rationale, fund_subscription_rationale, market_commentary, watchlist_note.
            status: Optional filter: active or retracted.
            limit: Page size, default 20, maximum 100.
            offset: 0-based row offset, default 0.

        Returns:
            count, the citation summaries (citation_ref, news_ref, cited_version, source_name, symbol, quote_currency, purpose, cited_at, status, standing) newest first, limit and offset.
        """
        for name, value in (("news_ref", news_ref), ("symbol", symbol), ("purpose", purpose), ("status", status)):
            if value is not None and not isinstance(value, str):
                return _err("invalid_type", f"{name} must be a string.", name)
        if purpose is not None and purpose not in CITATION_PURPOSES:
            return _err("unknown_purpose", "purpose must be one of instruction_rationale, fund_subscription_rationale, market_commentary, watchlist_note.", "purpose")
        if status is not None and status not in ("active", "retracted"):
            return _err("unknown_status", "status must be active or retracted.", "status")
        page_size, page_offset, error = _paging(limit, offset)
        if error is not None:
            return error
        rows = list(self.config.news_citations.values())
        rows.sort(key=lambda c: (c.cited_at, c.citation_ref), reverse=True)
        matched = []
        for citation in rows:
            if news_ref is not None and citation.news_ref != news_ref:
                continue
            if symbol is not None and citation.symbol != symbol:
                continue
            if purpose is not None and citation.purpose != purpose:
                continue
            if status is not None and citation.status != status:
                continue
            matched.append(citation)
        page = matched[page_offset:page_offset + page_size]
        return {
            "count": len(matched),
            "citations": [
                {
                    "citation_ref": c.citation_ref,
                    "news_ref": c.news_ref,
                    "cited_version": c.cited_version,
                    "source_name": c.source_name,
                    "symbol": c.symbol,
                    "quote_currency": c.quote_currency,
                    "purpose": c.purpose,
                    "cited_at": c.cited_at,
                    "status": c.status,
                    "standing": self._standing(c),
                }
                for c in page
            ],
            "limit": page_size,
            "offset": page_offset,
        }

    @tool
    def withdraw_news_citation(self, citation_ref: str, retraction_reason: str) -> dict:
        """Retire a citation that no longer supports its rationale, keeping the record readable.

        Args:
            citation_ref: Reference of the citation to retire.
            retraction_reason: One of cited_wrong_item, instrument_scope_changed, item_withdrawn, instruction_cancelled.

        Returns:
            The citation's citation_ref, news_ref, status retracted, retraction_reason, retracted_at and its standing derived from the item; or an error object.
        """
        if not isinstance(citation_ref, str):
            return _err("invalid_type", "citation_ref must be a string.", "citation_ref")
        citation = self.config.news_citations.get(citation_ref)
        if citation is None:
            return _err("citation_not_found", f"No citation exists for {citation_ref}.", "citation_ref")
        if not isinstance(retraction_reason, str) or retraction_reason not in CITATION_RETRACTION_REASONS:
            return _err(
                "invalid_retraction_reason",
                "retraction_reason must be one of cited_wrong_item, instrument_scope_changed, item_withdrawn, instruction_cancelled.",
                "retraction_reason",
            )
        if citation.status == "retracted":
            return _err("already_retracted", f"{citation_ref} is already retracted.", "citation_ref")
        candidate = citation.model_copy(deep=True)
        candidate.status = "retracted"
        candidate.retraction_reason = retraction_reason
        candidate.retracted_at = self._now_iso()
        self.config.news_citations[citation_ref] = candidate
        return {
            "citation_ref": candidate.citation_ref,
            "news_ref": candidate.news_ref,
            "status": candidate.status,
            "retraction_reason": candidate.retraction_reason,
            "retracted_at": candidate.retracted_at,
            "standing": self._standing(candidate),
        }


def _key_version(key: str) -> Optional[Tuple[str, int]]:
    if ":" not in key:
        return None
    ref, _, number = key.rpartition(":")
    if not number.isdigit():
        return None
    return ref, int(number)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants a Seed or Advance edit must not break."""
    sources = after.get("news_sources") or {}
    items = after.get("news_items") or {}
    revisions = after.get("news_revisions") or {}
    citations = after.get("news_citations") or {}
    old_items = before.get("news_items") or {}
    old_revisions = before.get("news_revisions") or {}
    old_citations = before.get("news_citations") or {}

    live_urls: Dict[str, str] = {}
    for ref, item in items.items():
        if item.get("news_ref") != ref:
            raise ValueError(
                f"news_items[{ref}].news_ref is {item.get('news_ref')!r}; it must equal the key {ref!r}."
            )
        code = item.get("source_code")
        if code not in sources:
            raise ValueError(
                f"news_items[{ref}].source_code {code!r} is not in news_sources; add that source or use one of {sorted(sources)}."
            )
        if not item.get("instrument_tags"):
            raise ValueError(f"news_items[{ref}].instrument_tags is empty; every published item needs at least one tag.")
        status = item.get("status")
        if status in ("published", "superseded"):
            url = item.get("article_url")
            if url in live_urls:
                raise ValueError(
                    f"news_items[{ref}].article_url {url!r} is already used by live item {live_urls[url]}; a live article_url must be unique."
                )
            live_urls[url] = ref
        version = item.get("current_version")
        current = revisions.get(f"{ref}:{version}")
        if current is None:
            raise ValueError(
                f"news_items[{ref}].current_version {version} has no news_revisions row; add revisions[{ref}:{version}]."
            )
        if current.get("source_code") != code:
            raise ValueError(
                f"news_items[{ref}].source_code {code!r} disagrees with revisions[{ref}:{version}].source_code {current.get('source_code')!r}."
            )
        if current.get("published_at") != item.get("published_at"):
            raise ValueError(
                f"news_items[{ref}].published_at {item.get('published_at')!r} disagrees with revisions[{ref}:{version}].published_at {current.get('published_at')!r}."
            )
        previous = old_items.get(ref)
        if previous is not None:
            for field in ("ingested_at", "created_at"):
                if previous.get(field) != item.get(field):
                    raise ValueError(
                        f"news_items[{ref}].{field} is immutable; keep {previous.get(field)!r} rather than {item.get(field)!r}."
                    )
            if item.get("current_version", 0) < previous.get("current_version", 0):
                raise ValueError(
                    f"news_items[{ref}].current_version must not decrease from {previous.get('current_version')}."
                )

    for key, rev in revisions.items():
        parsed = _key_version(key)
        if parsed is None:
            raise ValueError(f"news_revisions[{key}] key must be 'news_ref:version'.")
        ref, version = parsed
        if ref not in items:
            raise ValueError(f"news_revisions[{key}].news_ref {ref!r} does not exist in news_items.")
        if rev.get("news_ref") != ref or rev.get("version") != version:
            raise ValueError(f"news_revisions[{key}] must carry news_ref {ref!r} and version {version}.")
        old = old_revisions.get(key)
        if old is not None and old != rev:
            raise ValueError(f"news_revisions[{key}] is append-only; it cannot be rewritten.")
    for key in old_revisions:
        if key not in revisions:
            raise ValueError(f"news_revisions[{key}] is append-only; it cannot be removed.")

    for ref, citation in citations.items():
        if citation.get("citation_ref") != ref:
            raise ValueError(f"news_citations[{ref}].citation_ref must equal the key {ref!r}.")
        target = citation.get("news_ref")
        if target not in items:
            raise ValueError(f"news_citations[{ref}].news_ref {target!r} does not exist in news_items.")
        if self_revision_missing(revisions, target, citation.get("cited_version")):
            raise ValueError(
                f"news_citations[{ref}].cited_version {citation.get('cited_version')} has no news_revisions row for {target}."
            )
        old = old_citations.get(ref)
        if old is not None:
            for field in ("news_ref", "cited_version", "cited_published_at", "source_name"):
                if old.get(field) != citation.get(field):
                    raise ValueError(
                        f"news_citations[{ref}].{field} is fixed for the life of the citation; retract it and record a new one instead."
                    )
    for ref in old_citations:
        if ref not in citations:
            raise ValueError(f"news_citations[{ref}] cannot be deleted; retract it with a reason instead.")


def self_revision_missing(revisions: dict, news_ref: str, version) -> bool:
    return f"{news_ref}:{version}" not in revisions


def advance(state: dict, new_time: str) -> dict:
    """Move the desk clock; NewsWire has no time-driven transitions of its own."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


TOOL_CLASS = NewsWire
