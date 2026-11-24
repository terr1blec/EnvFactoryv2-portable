## 1. Direction

**MarketFeed** — the Tidewater Investment Club's simulated market-data desk, filling the ecosystem's missing upstream leg: a dated instrument master, interval price-series publications and latest quotes for USD-quoted equities, currency pairs and digital assets, with corrections and retirement, and no watchlists, cash, orders or fund NAVs.

## 2. Overview

One signed-in market-data operator (the club's data operator/analyst acting in that role) maintains the instrument master, publishes dated daily price series and quote snapshots, and answers interval history requests such as "BTC/USD daily closes from 2026-07-13 to 2026-07-17". The two connected workflows are (a) *publish and correct dated market data* (publish instrument → publish series for an interval → correct a bad bar or republish a superseded interval → retire an instrument) and (b) *answer an interval history read* that PortfolioBook cites as a series reference with its interval and quote currency, and that the analyst compares with the cited NewsWire item. MarketFeed never holds watchlist entries, USD cash, positions, orders, executions, settlements or the balanced fund's NAV (the fund's dated value is FundDesk's; per the ecosystem brief it must not resolve in MarketFeed).

Source basis and limitation: the workflow facts below are grounded in public market-data API documentation — Alpha Vantage (TIME_SERIES_DAILY, FX_DAILY, DIGITAL_CURRENCY_DAILY, GLOBAL_QUOTE, CURRENCY_EXCHANGE_RATE, SYMBOL_SEARCH, and its error/limit envelopes), Polygon.io (Aggregates v2 `/v2/aggs/ticker/{ticker}/range/{multiplier}/{timespan}/{from}/{to}`, Ticker Reference v3 `/v3/reference/tickers/{ticker}`, and its `{"status":"ERROR",...}` envelope), ISO 4217 for currency codes, and OpenFIGI for instrument identity. **No live vendor is called in this environment**: the vendor read endpoints are inverted into an operator publish desk plus the same interval-read semantics. Every publish/retire/correct operation below is therefore a labelled simulation adaptation of the vendor read model; the field meanings, calendars, units and error semantics are the sourced part. Out of scope: intraday/minute bars, options, funds/NAVs, FX conversion synthesis, corporate-action adjustment beyond a published `adjusted_close`, and any downstream settlement arithmetic.

## 3. Entities

**Instrument** (instrument master; the club's tradable reference record)
Purpose: the only thing a quote or series can attach to; the analyst resolves it by symbol *and* quote currency before anything else. Identity = `symbol` + `quote_currency` (a pair or digital asset is a distinct instrument per quote currency: BTC/USD ≠ BTC/EUR).
Fields: `symbol` (vendor-style ticker, e.g. `AAPL`, `EUR/USD`, `BTC/USD`), `name`, `asset_class` (closed catalog: `equity` | `currency_pair` | `digital_asset`), `base_currency` (ISO 4217 or asset code such as `BTC`/`ETH`; null for equities), `quote_currency` (ISO 4217, always stated — the currency every price of this instrument is expressed in), `exchange_code`/`market` (e.g. `XNYS`, `XNAS`, `FX_OTC`, `CRYPTO`), `trading_calendar_code`, `status` (`active` | `retired`), `retired_at`/`retirement_reason` (nullable), `price_precision` (decimal places; e.g. 2 for USD equities, 5–6 for FX, 2–8 for digital assets).
Sourced mapping: Polygon Ticker Reference `results` carries `ticker, name, market, locale, primary_exchange, type, active, currency_name, currency_symbol`; Alpha Vantage SYMBOL_SEARCH `bestMatches` carries `symbol, name, type, region, marketOpen, marketClose, timezone, currency, matchScore`. MarketFeed's three-value `asset_class` is a simulator reduction of those taxonomies (equity/ETF/mutual-fund/cryptocurrency), restricted to what the club trades. Instrument IDs beyond `symbol + quote_currency` are left to Draft.

**PriceSeriesPublication** (one immutable published load of dated daily bars for one instrument over one interval)
Purpose: what the operator publishes and what PortfolioBook cites; carries the reference the analyst hands downstream.
Fields: `series_ref`, `instrument` (symbol + quote currency), `interval_start`, `interval_end` (inclusive trading dates), `source` (named feed/vendor the operator transcribed, e.g. `Alpha Vantage daily`), `as_of` (instant the data were observed), `published_at`, `bar_count`, `status` (`active` | `superseded` | `retracted`), `supersedes`/`superseded_by` (`series_ref`, nullable), `revision_reason` (nullable), `bars[]`.
Relationships: one instrument → many publications; at most one `active` publication per instrument (adaptation: a republish supersedes the prior one so an interval read resolves a single `series_ref`).

**DailyBar** (one dated close-of-session observation, child of a publication)
Fields: `date` (the instrument's exchange-local trading date, `YYYY-MM-DD`), `open`, `high`, `low`, `close` (all in the instrument's `quote_currency`), `volume` (**nullable** — Alpha Vantage FX daily has no volume; equity volume is shares, digital-asset volume is in base units), `adjusted_close` (**nullable, equities only**; FX/digital-asset series have none), `currency` (echoes the quote currency so each price's unit is unambiguous), `bar_status` (`final` | `corrected`, with `correction_reason`/`corrected_at`).
Sourced mapping: Alpha Vantage daily row keys are `1. open, 2. high, 3. low, 4. close, 5. adjusted close, 6. volume, 7. dividend amount, 8. split coefficient`; FX rows are `1. open … 4. close` only; digital-currency rows are `1. open, 2. high, 3. low, 4. close, 5. volume`. All Alpha Vantage values are **decimal strings**; Polygon aggregate fields `o,h,l,c,v,vw,t,n` are **numbers**. Draft should pick one numeric representation and keep the currency field mandatory.

**Quote** (latest-price snapshot for one instrument)
Fields: `quote_ref`, `instrument` (symbol + quote currency), `last_trading_day` (trading date of the price), `price`, `open`, `high`, `low`, `previous_close`, `change`, `change_percent`, `volume` (nullable), `bid`/`ask` (**nullable** — Alpha Vantage CURRENCY_EXCHANGE_RATE supplies them for FX; GLOBAL_QUOTE does not), `quote_currency`, `as_of` (instant + zone), `superseded_by` (nullable).
Sourced mapping: Alpha Vantage `Global Quote` → `01. symbol, 02. open, 03. high, 04. low, 05. price, 06. volume, 07. latest trading day, 08. previous close, 09. change, 10. change percent`; `Realtime Currency Exchange Rate` → `1. From_Currency Code, 2. From_Currency Name, 3. To_Currency Code, 4. To_Currency Name, 5. Exchange Rate, 6. Last Refreshed, 7. Time Zone, 8. Bid Price, 9. Ask Price`. Quote snapshots are append-only per instrument; a new snapshot supersedes the previous (adaptation).

**TradingCalendar / MarketSession** (reference record)
Fields: `trading_calendar_code`, `exchange_code`, `timezone` (`America/New_York` for US equity venues, `UTC` for FX and digital-asset markets), `session_open_local` (`09:30`), `session_close_local` (`16:00`), `trading_days` (Mon–Fri for equities; 24/5 for FX; 24/7 for digital assets), `holidays[]` (dated non-trading days). Needed to validate bar dates, decide whether a session is complete, and explain a "missing date".

## 4. Tools

Capabilities the member needs (names/signatures/envelopes are Draft's; all are simulation adaptations except where the vendor semantics are cited):

Reference and discovery
- **Read reference data** — asset-class catalog, ISO currency codes with minor units, exchanges/markets with their calendars and sessions, series statuses. Precondition for interpreting any `quote_currency` or `trading_calendar_code`. (Vendor analogue: Polygon `/v3/reference/tickers` types/markets, ISO 4217 list.)
- **Search the instrument master** — by symbol fragment, name fragment, asset class and/or quote currency; returns matching instruments with class, quote currency, exchange and status, so the operator resolves the exact symbol+currency before any read. Excludes funds/NAVs by design. (Alpha Vantage SYMBOL_SEARCH semantics, with `currency` per match.)
- **Read one instrument** — by symbol + quote currency (plus exchange when a symbol is dual-listed); includes class, base/quote currency, calendar, status and its current active series coverage.

Publishing and maintaining the master
- **Publish an instrument** — creates an `active` instrument at a new symbol+quote currency; refuses a duplicate identity and refuses `asset_class` values outside the closed catalog; refuses a quote currency not in the ISO catalog; refuses a fund/NAV type (that belongs to FundDesk).
- **Correct an instrument** — fixes `name`, `exchange_code`, `trading_calendar_code`, `price_precision`, or `asset_class` when mis-keyed; refuses a change of `symbol`+`quote_currency` identity (that is a new instrument) so previously cited series references never silently point at a different asset.
- **Retire an instrument** — sets `retired` with a reason and instant; existing publications and quotes stay readable; no new series or quote may be published afterwards; restoration, if offered, must be an explicit new record rather than erasing the retirement.

Series publication and reads
- **Publish a price series** — registers one immutable publication for an instrument over `interval_start..interval_end` with `source` and `as_of`; validates that every bar date is a trading day on the instrument's calendar, that dates are unique and ordered, that `low ≤ open,close ≤ high`, that prices are positive and in the instrument's quote currency, and that no bar is dated after the last completed session at the publication instant; supersedes the instrument's previous active publication with `supersedes`/`superseded_by` and a reason.
- **Correct a price bar** — replaces the values for one `date` inside a publication (wrong close/volume/date-keyed mis-paste), recording `bar_status=corrected`, reason and instant, and leaving the prior value readable as a revision; the publication's `series_ref` remains the citation target (its revision is visible). Used for a mis-keyed date, a decimal-shift price or a volume transposition.
- **Read interval history** — the core read the analyst performs: given symbol + quote currency + `start_date`/`end_date` (and optional asset class guard), returns the covering `series_ref`, the instrument's identity and quote currency, the bars in the interval, the **interval range** (first close, last close, interval high, interval low, close-to-close change and percent, trading-day count), the requested-vs-covered interval, and `missing_dates` relative to the calendar. Works identically for an equity, a currency pair and a digital asset. Must not synthesize bars or cross rates.
- **Read one series publication** — by `series_ref`: interval, source, as-of, published_at, bar count, status, supersession links, and the bars with any corrections, so a downstream citation can be re-verified without re-reading the interval.
- **List series publications** — filter by instrument, status, and date range; lets the operator recover a `series_ref` cited in a previous session and see which publications are active, superseded or retracted.
- **Check interval coverage** — cheap precondition: does the active publication cover the requested interval, and which trading dates inside it are absent (holiday vs not-yet-published)? Lets the analyst avoid citing an interval that would come back short.

Quotes
- **Publish a quote** — records a new snapshot for an instrument (last trading day, price, previous close, change, change percent, optional open/high/low/volume, optional bid/ask, `as_of`); refuses a `last_trading_day` in the future relative to `as_of` or later than the last completed session, refuses a quote currency differing from the instrument's, and refuses a retired instrument; supersedes the instrument's previous quote.
- **Read quote** — current quote for an instrument by symbol + quote currency, including `last_trading_day`, currency, as-of instant and zone; the operator's "what is the latest dated price" read (distinct from the interval read).

Excluded on purpose: watchlist, cash, position, order, execution, settlement, NAV and fund-transaction operations (other members), minute/intraday bars, and any conversion tool — a conversion is only readable if the operator publishes the actual pair as an instrument.

## 5. State & Rules

**Instrument lifecycle.** `active → retired`. Publishing requires a symbol+quote-currency identity that does not already exist; a retired instrument is readable but accepts no new bars or quotes. Identity is immutable: a corrected listing is a new instrument, so a `series_ref` cited by PortfolioBook always resolves to the same asset and quote currency (adaptation, motivated by Polygon's stable `ticker` + `currency_name` reference record and OpenFIGI's separate identity layer).

**Series lifecycle.** `active → superseded` (republish of the same instrument) or `active → retracted` (publication withdrawn as wrong when no successor is published). Corrections inside a publication never mutate history silently: the corrected value carries `bar_status=corrected`, reason and instant, and the superseded value stays readable. A retracted or superseded `series_ref` remains resolvable but is marked non-current, so an instruction citing it can be identified as citing stale evidence rather than failing to resolve.

**Temporal and calendar rules** (grounded in vendor behaviour, applied locally):
- Bar dates are the exchange-local trading date, not UTC dates; FX and digital-asset series use UTC trading days (Alpha Vantage states `US/Eastern` for equity daily meta and `UTC` for FX/digital-currency meta), and equity sessions run 09:30–16:00 America/New_York.
- Only completed sessions may be published as daily bars. With shared `initial_time` 2026-07-20T14:00:00Z (= 10:00 EDT) and market data through Friday 2026-07-17 close, the latest publishable/quotable equity session is 2026-07-17; a bar or quote dated 2026-07-20 is refused at that instant, and an interval ending 2026-07-17 has no "missing" 2026-07-20. No clock skew or future tolerance is invented.
- Weekend and calendar-holiday dates cannot carry bars; a request covering them reports them as non-trading, not missing.
- `start_date > end_date` is a refused input; an interval entirely before the loaded coverage returns an empty result with a coverage note rather than fabricated bars — matching Polygon's behaviour of returning `status: OK` with `resultsCount: 0` and no `results` array rather than an HTTP error.

**Interval-read rules.** The read returns exactly the published bars in the interval with the publication's `series_ref`; the interval range statistics are computed over returned bars only. The response always states the quote currency per price. A request naming a quote currency the instrument is not published in (e.g. `BTC` with `EUR` when only `BTC/USD` exists) is "instrument not found", not a converted price: MarketFeed performs no FX or cross-rate arithmetic — a conversion is readable only when the operator publishes that pair as its own instrument.

**Freshness/evidence semantics.** `as_of` on a publication and on a quote is the observation instant the operator transcribes; a quote's `last_trading_day` may legitimately precede `as_of` (weekend/holiday). Downstream re-use of a `series_ref` after it is superseded does not change the cited numbers, but the publication status tells the downstream desk the citation is no longer current.

**Error and refusal paths.** Unknown symbol or unknown symbol+quote-currency combination; retired instrument; duplicate identity; unknown currency code; invalid asset class; non-trading-day bar; unsorted/duplicate dates; `low > high`; negative or zero price; future-dated bar/quote; interval start after end; and an over-large interval. Vendor counterparts: Alpha Vantage returns HTTP 200 with `{"Error Message": "Invalid API call…"}` or a `{"Note"/"Information"}` throttling message (documented free-tier limits, e.g. `outputsize=compact` = latest 100 points, `full` = 20+ years); Polygon returns an HTTP 4xx/5xx `{"status":"ERROR","request_id":…,"error":…}`. Draft chooses one local error envelope; both source behaviours are documented, not blended into a claim about one vendor.

**Explicit boundaries.** MarketFeed does not own the balanced fund or any NAV (FundDesk), and a fund symbol must not resolve here; it does not compute settlement dates, cash, fees or positions; and it does not adjudicate NewsWire citations. No source or brief conflict was found — the brief's "market data through Friday 2026-07-17 close" and the 10:00 EDT opening are consistent with the completed-session rule above.

## 6. Reference Data

Required lookups (small, closed; representative entries only — Draft seeds the rest):

| Table | Fields | Representative entries | Needed by |
|---|---|---|---|
| Asset classes | `asset_class`, `label`, `has_volume`, `has_adjusted_close` | `equity` (yes/yes), `currency_pair` (no/no), `digital_asset` (yes/no) | search, publish instrument, interval read |
| Currencies (ISO 4217) | `code`, `name`, `minor_units` | `USD` (US Dollar, 2), `CAD` (2), `EUR` (2), `GBP` (2), `JPY` (0) | every price's unit; quote-currency validation |
| Exchanges / markets | `exchange_code`, `name`, `timezone`, `calendar_code` | `XNYS` (New York Stock Exchange, America/New_York), `XNAS` (Nasdaq, America/New_York), `FX_OTC` (off-exchange FX, UTC), `CRYPTO` (24/7 digital-asset market, UTC) | calendar validation, session-completeness rule |
| Trading calendars | `calendar_code`, `trading_days`, `session_open_local`, `session_close_local`, `holidays[]` | `US_EQUITY` (Mon–Fri, 09:30–16:00), `FX_24_5` (Mon–Fri, 24h), `CRYPTO_24_7` | missing-date and future-bar rules |
| Series/quote statuses | `status` | `active`, `superseded`, `retracted`; `final`, `corrected` | supersession/correction reads |

Prerequisite data for a reachable workflow: at least one `active` instrument per asset class with a publication covering 2026-07-13..2026-07-17 and a Friday-close quote. Suggested representatives (Draft finalizes): `AAPL` equity/USD/XNAS, `MSFT` equity/USD/XNAS, `EUR/USD` and `GBP/USD` currency pairs with USD as quote currency, and a USD-quoted digital asset such as `BTC/USD` — the latter is the instrument the analyst is deciding whether to add to, so it must exist with an existing position referenced only in PortfolioBook, not here. No fund/NAV entries. These are seed rows, not a closed eligibility catalog: the operator can publish further instruments and further intervals through the normal tools.

## 7. Response Examples

Verified source shapes (key names and value types as documented; decimal values shown as placeholders because no live response was retrieved in this run):

Alpha Vantage `TIME_SERIES_DAILY` (equity daily; strings throughout; `outputsize` compact=100 / full=20+ years; `Time Zone: US/Eastern`):
```json
{"Meta Data":{"1. Information":"Daily Prices (open, high, low, close) and Volumes","2. Symbol":"AAPL","3. Last Refreshed":"<YYYY-MM-DD>","4. Output Size":"Compact","5. Time Zone":"US/Eastern"},
 "Time Series (Daily)":{"<YYYY-MM-DD>":{"1. open":"<decimal>","2. high":"<decimal>","3. low":"<decimal>","4. close":"<decimal>","5. adjusted close":"<decimal>","6. volume":"<integer-string>","7. dividend amount":"<decimal>","8. split coefficient":"<decimal>"}}}
```
Alpha Vantage `FX_DAILY` (no volume, no adjusted close; `Time Zone: UTC`; series key is `Time Series FX (Daily)`):
```json
{"Meta Data":{"1. Information":"FX Daily Prices (open, high, low, close)","2. From Symbol":"EUR","3. To Symbol":"USD","4. Output Size":"Compact","5. Last Refreshed":"<YYYY-MM-DD>","6. Time Zone":"UTC"},
 "Time Series FX (Daily)":{"<YYYY-MM-DD>":{"1. open":"<decimal>","2. high":"<decimal>","3. low":"<decimal>","4. close":"<decimal>"}}}
```
Alpha Vantage `DIGITAL_CURRENCY_DAILY` (base asset + `market` param supplies the quote currency; `Time Zone: UTC`):
```json
{"Meta Data":{"1. Information":"Daily Prices and Volumes for Digital Currency","2. Digital Currency Code":"BTC","3. Digital Currency Name":"Bitcoin","4. Market Code":"USD","5. Market Name":"United States Dollar","6. Last Refreshed":"<YYYY-MM-DD>","7. Time Zone":"UTC"},
 "Time Series (Digital Currency Daily)":{"<YYYY-MM-DD>":{"1. open":"<decimal>","2. high":"<decimal>","3. low":"<decimal>","4. close":"<decimal>","5. volume":"<decimal>"}}}
```
Alpha Vantage `GLOBAL_QUOTE` (`volume` present; no bid/ask) and `CURRENCY_EXCHANGE_RATE` (bid/ask present; note `5. Exchange Rate` is quote-per-base):
```json
{"Global Quote":{"01. symbol":"AAPL","02. open":"<decimal>","03. high":"<decimal>","04. low":"<decimal>","05. price":"<decimal>","06. volume":"<integer-string>","07. latest trading day":"<YYYY-MM-DD>","08. previous close":"<decimal>","09. change":"<decimal>","10. change percent":"<percent-string>"}}
{"Realtime Currency Exchange Rate":{"1. From_Currency Code":"EUR","2. From_Currency Name":"Euro","3. To_Currency Code":"USD","4. To_Currency Name":"United States Dollar","5. Exchange Rate":"<decimal>","6. Last Refreshed":"<YYYY-MM-DD HH:MM:SS>","7. Time Zone":"UTC","8. Bid Price":"<decimal>","9. Ask Price":"<decimal>"}}
```
Alpha Vantage failure envelopes (HTTP 200): `{"Error Message":"Invalid API call. Please retry or visit the documentation …"}` and throttling `{"Note":"…rate limit…"}` / `{"Information":"…"}`.

Polygon.io Aggregates v2 (numbers, not strings; `results` is **omitted** when `resultsCount` is 0; `status` may be `OK` or `DELAYED`):
```json
{"ticker":"AAPL","queryCount":<int>,"resultsCount":<int>,"adjusted":true,
 "results":[{"v":<num>,"vw":<num>,"o":<num>,"c":<num>,"h":<num>,"l":<num>,"t":<epoch-ms>,"n":<int>}],
 "status":"OK","request_id":"<string>"}
```
Polygon Ticker Reference v3 (instrument identity incl. `currency_name`/`currency_symbol`, `active`, `primary_exchange`, `type`, `market`, `locale`):
```json
{"results":{"ticker":"AAPL","name":"Apple Inc.","market":"stocks","locale":"us","primary_exchange":"XNAS","type":"CS","active":true,"currency_name":"usd","currency_symbol":"$","last_updated_utc":"<iso8601>"},"status":"OK","request_id":"<string>"}
```
Polygon failure envelope (HTTP 4xx/5xx): `{"status":"ERROR","request_id":"<string>","error":"<message>"}`.

Local envelopes are unverified by design: MarketFeed's own `series_ref`-bearing interval read (bars + interval range + `missing_dates` + coverage), its publication/quote records, list/pagination shapes and its single chosen error envelope are simulator adaptations and are left to Draft. What must be preserved from the sources: dates keyed per trading day in the instrument's exchange-local calendar, UTC for FX and digital assets, mandatory quote-currency labelling of every price, nullable volume (FX) and nullable adjusted close (non-equity), nullable bid/ask (equities), decimal-string vs numeric typing as a Draft decision, and "empty result ≠ error" for an interval with no bars.