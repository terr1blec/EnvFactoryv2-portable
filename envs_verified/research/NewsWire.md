## 1. Direction

**NewsWire** — the dated, source-attributed market-news desk of the Tidewater Investment Club. It fills the ecosystem gap left by MarketFeed (prices only) and FundDesk (NAV only): nothing in the catalogue currently publishes an *editorially sourced, timestamped, instrument-scoped news item that can be cited by reference* as the rationale evidence for a simulated trading or fund instruction.

## 2. Overview

NewsWire is operated by one signed-in **news editor** at the club's Portland, Maine desk (America/New_York, EDT, UTC-4; opening 2026-07-20T14:00:00Z). The editor keeps a catalog of named news sources, stages and publishes dated news items tagged to one or more instrument identities (symbol + quote currency, e.g. a USD-quoted digital asset or a currency pair), amends them when the publisher corrects or reissues a story, and withdraws items that must no longer be relied on. The same desk exposes the analyst's read path used in the shared workflow: search dated items for one symbol and quote currency over an interval, open the items that fall inside it, read each item's publication instant and named source, and record a citation that PortfolioBook carries into the instruction rationale. Scope exclusions: NewsWire publishes no prices, NAVs, watchlists, cash, positions, orders, executions or settlements; it holds no fund identity (FundDesk owns that) and no instrument master (MarketFeed owns that).

**Source basis and limitation.** Public vendor contracts for instrument-scoped dated news were used as the shape reference, chiefly the **Polygon.io REST API "News" endpoint (`GET /v2/reference/news`)** and, as cross-checks on timestamp conventions only, the **Finnhub "Company News" endpoint**, the **Alpha Vantage `NEWS_SENTIMENT` feed** and **NewsAPI.org `/v2/everything`**. This run had no web access, so those documents are cited from knowledge, not re-fetched; exact optional-field presence and plan-gated fields are marked uncertain below. None of these vendors exposes a news *correction* or *citation* operation — those are simulator-local adaptations, labelled as such.

## 3. Entities

**NewsSource** (reference record; editor-maintained lookup)
- A named publisher the desk is allowed to attribute an item to: `source_code` (local, stable), `source_name` (the attribution string shown to analysts, e.g. "Reuters"), `source_domain`, `source_kind` from a closed catalog (wire / financial publisher / analyst-research / exchange-notice / trade press), `status` (active / retired), `homepage_url` (optional).
- Purpose: satisfies the workflow requirement that each item carry a **named source**; Polygon returns the publisher as a nested `publisher{name, homepage_url, logo_url, favicon_url}` object, NewsAPI as `source{id, name}`, Finnhub as a flat `source` string — the desk stores the name plus a stable local code so citations survive a rename. Retiring a source does not change items already attributed to it.

**NewsItem** (the published record; the citation target)
- Identity and content: `news_ref` (desk-assigned reference the analyst cites and PortfolioBook records), `headline`, `summary` (short abstract, Polygon `description`), `body` or `article_url` (source link), `author` (optional, may be absent/empty), `keywords`/topics (optional list from the topic catalog), `image_url` (optional).
- Dating — two distinct instants, both consequential: `published_at` (the **publisher's stated publication instant**, offset-aware, stored UTC; Polygon `published_utc`, Finnhub `datetime` epoch seconds, NewsAPI `publishedAt`) and `ingested_at` (system-stamped when the editor published it into the desk). The analyst's interval test is on `published_at`.
- Attribution: `source_code` + `source_name` (resolved from NewsSource at publication so the citation keeps the name as published), `source_domain` (optional).
- Instrument scope: an ordered list of **instrument tags**, each `{symbol, quote_currency, asset_class}` — `asset_class` ∈ {equity, currency_pair, digital_asset}, the vocabulary the shared brief uses for MarketFeed instruments. This is the desk's own tag list, not a copy of MarketFeed's master; see §5 for validation limits.
- Lifecycle: `status` ∈ {draft, published, superseded, withdrawn}; `current_version` (integer); `supersedes` / `superseded_by` (`news_ref` links); `withdrawal_reason`, `withdrawn_at`; `created_at`, `updated_at`.
- Ownership: the editor owns publication, amendment, supersession and withdrawal. The item is never deleted once published.

**NewsItemRevision** (append-only)
- One row per published version of a NewsItem: `news_ref`, `version`, `published_at`, `headline`, `summary`, `source_code`, instrument tags, `revision_reason`, `amended_at`, `content_digest`. Superseded versions stay readable so a citation taken against version *n* can be shown to be stale rather than silently rewritten.

**NewsCitation** (the handoff record; simulator-local)
- Created by the analyst-side read path, consumed by PortfolioBook. Fields: `citation_ref`, `news_ref`, `cited_version`, `published_at` of that version, `source_name`, instrument tags of that version, `purpose` from a closed catalog (`instruction_rationale`, `fund_subscription_rationale`, `market_commentary`, `watchlist_note`), `interval_start`/`interval_end` of the search the analyst ran, `symbol`/`quote_currency` the citation is scoped to, `cited_at`, and a derived `standing` ∈ {current, superseded_version, item_amended, item_withdrawn}. PortfolioBook cites `citation_ref`; NewsWire owns the citation record and the standing derivation, PortfolioBook owns the instruction.

**NewsDraft** (unpublished staging record)
- Same content fields as NewsItem plus a `planned_published_at` that may legitimately be in the future (embargo/next-session staging). Drafts are invisible to search and cannot be cited; they can be updated or discarded.

## 4. Tools

Publication path (editor):
- **save_news_draft** — stage an item: headline, summary/body or article URL, `source_code`, `published_at` (or future `planned_published_at`), ≥1 instrument tag, optional author/keywords/image. Refuses an unknown or retired `source_code`, an empty instrument tag list, an unknown `quote_currency`, and a `published_at` later than the desk's current time.
- **update_news_draft** / **discard_news_draft** — revise or delete an unpublished draft only; both refuse once the draft has been published (the published record is amended, never discarded).
- **publish_news_item** — validates and freezes the content into version 1 with a new `news_ref`, stamps `ingested_at`, makes it findable and citeable. Refusals: future `published_at`; unknown source; no instrument tag; duplicate `article_url` already published as a live item (points to the existing `news_ref` so the editor amends or supersedes instead of double-publishing).
- **amend_news_item** — publishes a new version under the same `news_ref` for a corrected headline/summary/source/date/tag set, with a mandatory `revision_reason`; the prior version stays readable and any citation taken on it becomes `superseded_version` / `item_amended`. Refuses a new `published_at` later than now, and refuses on a withdrawn item (reissue instead).
- **supersede_news_item** — links a newly published item over an earlier one (`supersedes`/`superseded_by`) when the publisher reissued the story as a separate article; requires overlapping instrument tags and a `published_at` not earlier than the superseded item's.
- **withdraw_news_item** — marks an item non-citeable with a reason (publisher retraction, mistaken identity/tag, wrong source). The `news_ref` stays resolvable and readable; existing citations survive but read `item_withdrawn`.

Read path (analyst):
- **search_news** — the core read: `symbol`, `quote_currency`, `interval_start`, `interval_end` (inclusive, date or offset-aware instant), optional `keyword`, `source_code`, `asset_class`, `status`, `limit`/`offset`. Returns items whose `published_at` falls inside the interval with `news_ref`, `published_at`, `source_name`, headline, tags and standing, plus the count and an explicit "no items in interval" signal. Only `published` and `superseded` items are returned by default; `withdrawn` requires an explicit status filter. (Shape reference: Polygon `ticker` + `published_utc.gte` / `published_utc.lte` + `sort=published_utc` + `order=desc` + `limit`; default limit 10, max 1000, `next_url` cursor — the desk's own `limit`/`offset` is a local choice.)
- **get_news_item** — open one item by `news_ref`: full content, both instants, named source, tags, status, supersession links, current version.
- **list_news_items** — recover a `news_ref` cited earlier without knowing it (filter by symbol, source, status, publication window).
- **list_news_revisions** — the version trail for one item, so the editor and the analyst can see what a citation was actually taken against.
- **list_my_drafts** — the editor's unpublished staging list.
- **list_news_sources** and **get_reference_data** — the source catalog, topic/keyword catalog, citation-purpose catalog and ISO 4217 currency list with minor units.

Citation handoff:
- **record_news_citation** — records that the analyst relies on one item for one purpose, binding `news_ref` + `cited_version` + the instrument/currency and interval that were searched, and returns `citation_ref` for PortfolioBook. Refuses a `news_ref` that is `withdrawn`, a `symbol`/`quote_currency` the item is not tagged with, and an interval that does not contain the item's `published_at`.
- **get_news_citation** — readback by `citation_ref` with the derived standing and the current item state, so the portfolio administrator can tell whether the rationale still stands.
- **list_news_citations** — recover citations by `news_ref`, symbol or purpose.

Omitted deliberately: no sentiment/analytics scoring endpoint, no per-ticker price impact, no deletion of published items, no fund-NAV reads (FundDesk), no instrument-master CRUD (MarketFeed).

## 5. State & Rules

Publication lifecycle (simulator policy, stated once):
`draft → published (v1) → [amended (v2…n)] → superseded | withdrawn`. Published items are never deleted; drafts may be discarded. A `withdrawn` item cannot be amended or cited, only replaced by a fresh published item; a `superseded` item remains readable and citeable but the desk's standing flags it as not the current account.

Temporal rules:
- All instants are offset-aware and stored in UTC; `published_at` and `cited_at` render in America/New_York for the operator. Polygon supplies `published_utc` as a `Z`-suffixed ISO instant; Alpha Vantage supplies `time_published` as `YYYYMMDDTHHMMSS` **in US Eastern without an offset** — the desk requires the offset-aware form and treats an offset-less timestamp as an error rather than guessing a zone (this is why the two instants are separated and typed).
- `published_at` must not be later than the desk's current time; embargoed items stay drafts. No clock skew or future tolerance is invented to admit an early item.
- Interval search is **calendar-inclusive on `published_at`** and is not restricted to market sessions or MarketFeed's trading calendar: news legitimately publishes on weekends and outside RTH. Date-only bounds are interpreted as America/New_York local dates and converted to UTC bounds (local adaptation; Polygon's `.gte`/`.lte` accept `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SSZ`).
- `ingested_at` is monotonic per item and never rewritten by an amendment; it is the desk's own evidence, not a publisher fact.

Attribution and identity rules:
- Every published item names exactly one source from the active NewsSource catalog at the time of publication; the citation stores the name as published, so retiring or renaming a source cannot retroactively change what an analyst cited.
- An item must carry at least one instrument tag with an ISO 4217 `quote_currency`. Tags are desk-authored `symbol` strings that must match MarketFeed's symbol spelling **exactly** for the analyst's search to find them; NewsWire holds no instrument master and performs no symbol resolution, prefixing or currency conversion. If the analyst's search finds no items, the desk says "no items in interval" and must not imply the instrument is unknown — that distinction belongs to MarketFeed. (Adaptation note: Polygon encodes asset class in the ticker prefix — `X:` for crypto, `C:` for forex, bare for equities — and returns a flat `tickers` array; the desk keeps explicit `{symbol, quote_currency, asset_class}` tags instead of parsing prefixes, because the shared contract identifies instruments by symbol **and** quote currency.)
- Mistaken identity/reference is correctable but not silently: a wrongly tagged item is amended (new version) or withdrawn and reissued; a citation taken on the wrong-tag version reads `superseded_version`/`item_withdrawn` and must be re-recorded against a correct item. A citation can never be re-pointed at a different `news_ref`; it is withdrawn and replaced.

Citation standing rules (evidence freshness):
- `current` — the cited version is still the item's current version and the item is `published`.
- `superseded_version` — the item was amended after the citation, or the item was superseded by a successor; the citation still resolves to the numbers it cited.
- `item_withdrawn` — the item was withdrawn; the citation is no longer usable evidence and the analyst must cite another item before the instruction stands.
- `cited_at` is system time and cannot be back-dated by the caller; a caller assertion that contradicts a known item event (e.g. citing a version that never existed, or an interval that excludes the item's `published_at`) is refused.

Unknowns / left to Draft: local `news_ref` and `citation_ref` allocation format, revision numbering display, pagination envelope and error JSON, whether `body` is stored or only `article_url` + `summary`, and whether sentiment fields are reproduced at all (Polygon `insights[]` is plan-gated; the shared workflow requires only publication date and named source, so sentiment is out of scope).

## 6. Reference Data

**News source catalog** (needed by publish/amend and by the analyst's `source_code` filter; seed examples, not a closed list of the world's publishers):

| source_code | source_name | source_kind | source_domain |
|---|---|---|---|
| SRC-RTRS | Reuters | wire | reuters.com |
| SRC-BNZG | Benzinga | financial publisher | benzinga.com |
| SRC-DJNW | Dow Jones Newswires | wire | dowjones.com |
| SRC-CDSK | CoinDesk | trade press | coindesk.com |
| SRC-FXST | FXStreet | trade press | fxstreet.com |
| SRC-MSTAR | Morningstar | analyst research | morningstar.com |
| SRC-PRNW | PR Newswire | wire | prnewswire.com |
| SRC-EXCH | (exchange notice desk) | exchange-notice | — |

**Topic/keyword catalog**: earnings, macro, crypto, forex, regulation, analyst-rating, fund, market-close, custody, listing — used to tag `keywords` and to filter search; free text is rejected so keyword search is predictable.

**Citation purpose catalog**: instruction_rationale, fund_subscription_rationale, market_commentary, watchlist_note.

**Currencies**: ISO 4217 codes with minor units (USD, EUR, GBP, CAD, JPY, CHF), needed to type `quote_currency` on instrument tags. `asset_class` values (equity, currency_pair, digital_asset) are the peer vocabulary from the shared brief; NewsWire stores them on the tag but does not own the catalog.

**Prerequisite data for a reachable opening workflow**: at least one published item whose `published_at` falls inside the analyst's "since the last review" interval and is tagged with the digital-asset symbol + USD, plus one or two items for a currency pair and one equity so interval search is non-trivial. The instrument symbols used in seeds must match MarketFeed's fixture exactly (illustrative only — e.g. a USD-quoted crypto symbol and `EURUSD`/USD — to be aligned by Code, not fixed here). Opening state must contain **no citations** (no instruction exists yet) and no orders or settlements anywhere in the ecosystem.

## 7. Response Examples

Verified-shape reference — Polygon.io `GET /v2/reference/news` (documented shape; optional/plan-gated fields marked):

```json
{
  "results": [
    {
      "id": "a1b2c3d4-0000-1111-2222-333344445555",
      "publisher": {
        "name": "Benzinga",
        "homepage_url": "https://www.benzinga.com/",
        "logo_url": "https://.../logo.png",
        "favicon_url": "https://.../favicon.ico"
      },
      "title": "Bitcoin slips below the week's opening range as ETF flows cool",
      "author": "Jane Doe",
      "published_utc": "2026-07-16T13:05:00Z",
      "article_url": "https://www.benzinga.com/markets/...",
      "tickers": ["X:BTCUSD"],
      "image_url": "https://.../image.jpg",
      "description": "Short abstract of the story.",
      "keywords": ["crypto", "bitcoin", "etf"],
      "insights": [
        {"ticker": "X:BTCUSD", "sentiment": "negative", "sentiment_reasoning": "..."}
      ]
    }
  ],
  "status": "OK",
  "request_id": "6a7bf5e2c1d94e0f8b3a...",
  "count": 1,
  "next_url": "https://api.polygon.io/v2/reference/news?cursor=YXA9..."
}
```

Notes for Draft: `author` may be an empty string; `image_url`, `keywords` and `insights` may be absent or plan-gated; `tickers` is a flat string array using the vendor's `X:`/`C:`/bare prefix convention; `next_url` is a cursor, not an offset. Finnhub returns `datetime` as Unix seconds with a flat `source` string, NewsAPI returns `publishedAt` plus `source{id,name}` and `totalResults`/`articles`, and Alpha Vantage returns `time_published` in Eastern time without an offset — these are cited only to justify the two-instant, offset-aware dating rule, not as a blended contract.

**Limitation:** no verified vendor contract exists for an item *correction*, *supersession* or *citation* record, so those local records, their references, list/pagination envelopes and error bodies are simulator-local and are left to Draft. Established business fields and consequences (named source, publisher publication instant, ingest instant, instrument tags with quote currency, citeable reference, withdrawn = non-citeable, citation standing) are fixed in §3 and §5.