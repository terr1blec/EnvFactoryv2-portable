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

## Extension: quarterly capital accounts

The market case above settles money that belongs to the club's members, so the same quarter carries a second, downstream piece of work: turning the settled portfolio into dated capital accounts. CapitalBook owns that work and nothing else, and it is where each member finally observes the effect of the settlement.

7. In CapitalBook the club treasurer mirrors PortfolioBook's dated statement for the settlement date — its closing USD cash and each dated position quantity, together with the linked instruction, order, execution and settlement references the statement already carries. She marks every held instrument at MarketFeed's dated close for the last trading day on or before that date, in the instrument's own quote currency, converting only where MarketFeed's reference data documents a conversion. Fund units are marked at FundDesk's published NAV per unit for the valuation date instead of a market close. The treasurer records each mark reference against the mirrored statement reference and notes whether any mark is corrected, retracted or restated.
8. From the club's capital units outstanding and each member's units at the 30 June quarter close, the treasurer computes the dated capital-unit value in USD and issues one numbered member statement per member, naming the statement reference, the marks cited, that member's units and her USD value. A later statement supersedes the earlier one rather than editing it, and each member reads only her own statement by its number. Nothing is ordered or settled in CapitalBook: units move only because cash and quantity already moved.

The extended work is complete when CapitalBook's issued member statement is dated on the settlement date and cites the PortfolioBook statement reference it was built from, so a total that was only the 30 June closing figure is now a dated, cited valuation.

## Appended member cooperation

- **PortfolioBook → CapitalBook**. The handoff happens after the settlement is applied: the treasurer mirrors the dated statement and records its reference with the closing cash, dated positions and case references. PortfolioBook remains the owner of cash and positions, so CapitalBook never recomputes those quantities and never posts a settlement of its own; if the statement is corrected later, the mirrored copy is superseded rather than overwritten.
- **MarketFeed → CapitalBook**. For each held instrument the treasurer cites the dated series publication and the close for the last trading day on or before the statement date, with its quote currency. A corrected or retracted series no longer supports the mark, so the statement must be restated against a new mark reference; a price is read in the instrument's quote currency and converted only where the documented conversion exists.
- **FundDesk → CapitalBook**. When the quarter's holding is TICBX, the treasurer cites FundDesk's published NAV per unit for the valuation date rather than a MarketFeed close, and a restated or withdrawn NAV makes the valuation superseded rather than editable. FundDesk owns the NAV; CapitalBook owns the member statement built on it.

## Appended observable outcomes

- **Completed capital-account workflow.** CapitalBook issues one numbered member statement per member, dated the same day as PortfolioBook's statement, showing the club's capital-unit value in USD, each member's units and her USD value, the PortfolioBook statement reference and the MarketFeed series references used as marks. The 30 June member statement stays readable as superseded, and a case whose earlier state had no July statement now has a dated, cited one.
- **Alternate: fund path in the capital accounts.** If the club subscribed to TICBX instead, the member statement's valuation line cites FundDesk's dated NAV reference and the SettlementDesk fund settlement reference, no MarketFeed series or execution reference appears for that holding, and the mirrored cash is lower by the subscribed USD amount — so each member's unit value reflects fund units rather than the digital asset.
