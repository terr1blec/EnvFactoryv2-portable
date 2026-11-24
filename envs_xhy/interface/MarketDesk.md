# MarketDesk

## Workflow

At 10:00 on Monday 20 July 2026 the club's analyst is deciding whether to add to an existing USD-quoted digital-asset position or to subscribe to the club's balanced fund instead. The club's watchlist, cash and positions are already recorded, and no order or settlement exists for this decision.

1. In MarketFeed the analyst resolves the instrument by symbol and quote currency, confirms the asset class, and reads the dated daily series for the interval since the last review; the same interval lookup works for a currency pair. If the instrument is the club's balanced fund, the dated value comes from FundDesk's net asset value series, not from MarketFeed. The analyst learns the dated closes, the interval range and the currency of each price.
2. In NewsWire the analyst searches dated market news for the same instrument and interval, opens the items that fall inside it, and notes each item's publication date and named source. The analyst selects one citable item for the instruction rationale.
3. In PortfolioBook the analyst compares the dated series and the cited news with the watchlist entry, the available USD cash balance and the current position. The analyst drafts a simulated instruction stating instrument, side, quantity, limit price, currency and validity, citing the MarketFeed series and the NewsWire item. The portfolio manager reviews the draft and either approves an approved quantity or refuses it; approval yields an approved instruction reference.
4. In TradingDesk the trader registers that approved instruction reference and places a simulated order for no more than the approved quantity. The simulated venue may fill only part of the order. The trader records each execution with filled quantity, price and fee, and cancels any unfilled remainder. The order ends partially filled and cancelled, or fully filled. The trader does not change cash or positions.
5. In SettlementDesk the settlement clerk takes each execution reference, confirms the trade date and settlement date, and records the USD cash amount, settled quantity and fee. Only filled quantity is settled; a cancelled remainder has no execution and no settlement.
6. Back in PortfolioBook the portfolio administrator records the settlement reference against the instruction. The dated position statement and cash balance change on the settlement date. The operator can now see the new position, the reduced cash and the linked instruction, order, execution and settlement references.

The work is complete when PortfolioBook's dated statement shows the settled quantity and cash movement, SettlementDesk shows the settlement as settled, and TradingDesk shows the order's filled quantity and any cancelled remainder.

## Member cooperation

- **MarketFeed → PortfolioBook**. Before drafting, the analyst retrieves the dated series for the named symbol and quote currency over the requested interval. PortfolioBook records the series reference and interval so the instruction is tied to those dated prices. Prices are in the instrument's quote currency; the analyst converts only where a documented conversion exists.
- **NewsWire → PortfolioBook**. The analyst retrieves dated news items for the instrument and interval with publication date and named source. The instruction rationale cites the news reference rather than copying a headline.
- **PortfolioBook → TradingDesk**. After the portfolio manager approves, the trader receives the approved instruction reference, approved quantity, limit price, currency and validity. TradingDesk may place an order only against that reference and only up to the approved quantity; it does not read the club's cash or positions.
- **TradingDesk → SettlementDesk**. Each execution is handed over with its execution reference, order reference, filled quantity, price, fee and trade date. SettlementDesk settles only executions, so a cancelled remainder produces no settlement. Fees and cash amounts are USD.
- **SettlementDesk → PortfolioBook**. The settlement record carries the settlement reference, settlement date, USD cash amount and settled quantity. PortfolioBook applies it to cash and the position, and its dated statement is the observable result. SettlementDesk owns the settlement fact; PortfolioBook owns the statement.
- **FundDesk → PortfolioBook and SettlementDesk**. When the club chooses the balanced fund instead of a market instrument, FundDesk supplies the dated NAV per unit and the fund transaction reference. A subscription or redemption is not a market order and never enters TradingDesk. SettlementDesk settles the USD cash at the dated NAV, and PortfolioBook records the fund units.

## Observable outcomes

- **Completed workflow.** PortfolioBook's dated position statement shows the settled quantity and the reduced cash balance, linked to the approved instruction, order, execution and settlement references. SettlementDesk shows the settlement as settled, and TradingDesk shows the order as partially filled and cancelled, or fully filled.
- **Alternate: fund subscription.** If the analyst and portfolio manager choose the balanced fund instead of the digital asset, the operator sees a dated NAV from FundDesk, a fund transaction reference, a settlement at that NAV in SettlementDesk, and fund units in PortfolioBook. No TradingDesk order or execution exists for the case, and cash falls by the subscribed USD amount.
