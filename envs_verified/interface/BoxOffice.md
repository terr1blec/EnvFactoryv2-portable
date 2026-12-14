# BoxOffice

## Workflow

The Wickham Theater's marketing coordinator is filling the August Mainstage opening, and the box office is selling single tickets against the published season. At the start the season is scheduled in StageCalendar, the public listing is live in Playbill, PatronBook holds subscriptions and marketing consent, and no campaign has been sent and no order carries a campaign source. All amounts are USD.

1. In **PatronBook** the coordinator reads which households may be contacted about the opening: subscription standing, consent per channel, opt-outs and do-not-contact flags. PatronBook owns that fact; she keeps the version she read.
2. In **CampaignDesk** she schedules the campaign against one performance reference taken from the live **Playbill** listing, sets the send window, and the send run records one result per recipient: sent, suppressed by opt-out, or bounced. CampaignDesk issues the campaign source code that the rest of the work is attributed to.
3. Patrons book through **TicketWindow**. The box office records each order with its own order reference, the performance reference, seats, USD total and the campaign source code the buyer used, so a sale can be traced to the campaign that produced it.
4. Back in **CampaignDesk** the coordinator records the reconciliation: for that campaign source she reads the attributed order references and gross USD from TicketWindow and stores the resulting bookings. This is where the campaign's effect becomes visible.
5. Later the production office moves a performance in **StageCalendar** - a new date and time, a stated reason, and a new version of the performance record. The superseded version stays readable.
6. In **TicketWindow** the box office lists the open orders that carry the moved performance reference and decides per order: exchange to another performance, or refund. The household's subscription entitlement, read from PatronBook, decides whether that exchange carries a fee.
7. For refunds, **HouseAccounts** posts the refund against the order reference and returns a refund confirmation with its own reference; TicketWindow records that confirmation on the order and moves it to exchanged or refunded.
8. The box office supplies the revised date, time and on-sale state to **Playbill**, which publishes a superseding listing version for the same performance reference. The moved date is now public.
9. The work is complete when the operator can see, in Playbill, the moved listing version; in TicketWindow, no open orders left on the old date and every affected order marked exchanged or refunded; in HouseAccounts, a refund confirmation per refunded order; and in CampaignDesk, the reconciliation still naming the attributed orders with their final state read back.

Subscriptions and opt-outs stay in PatronBook, sends in CampaignDesk, order references in TicketWindow and refund confirmations in HouseAccounts. Each is queryable on its own, and no member needs another member's internal identifiers.

## Member cooperation

- **StageCalendar → Playbill**. Playbill publishes each public entry from a performance reference in StageCalendar. When the production office issues a new version with a revised date and time, the listings editor matches by performance reference and publishes a superseding entry; Playbill never works out a date itself. Times on both sides are America/New_York local.
- **StageCalendar → TicketWindow**. The box office opens a performance for sale from the same performance reference, and after a move reads the current version to learn the revised date, time and status. Orders are matched to a performance by reference, never by title or by the old date.
- **PatronBook → CampaignDesk**. Before a send the coordinator records the audience snapshot with the PatronBook versions it rests on. A household that opts out or is flagged do-not-contact is suppressed in the send run rather than dropped silently, so the send report still accounts for every recipient.
- **CampaignDesk → TicketWindow**. A scheduled campaign gives the box office the campaign source code, the performance reference and the send window; the box office attaches that source code to each order placed with it. The order reference stays TicketWindow's identifier and the send reference stays CampaignDesk's.
- **TicketWindow → CampaignDesk**. When the coordinator reconciles, she reads the attributed order references with their USD totals and current order state for one campaign source and stores that read. She does not copy seats or patron records.
- **PatronBook → TicketWindow**. The box office reads the ordering household's subscription tier and exchange entitlement to decide whether an exchange is free or carries a fee, and records which entitlement it relied on.
- **TicketWindow → HouseAccounts → TicketWindow**. A refund request carries the order reference and the USD amount to return. HouseAccounts answers with its own refund confirmation reference and status, which the box office records on the order; only HouseAccounts can confirm that money was returned, and only the box office can decide that an order is exchanged rather than refunded.
- **TicketWindow → Playbill**. Once the moved performance's orders are dispositioned, the box office supplies the revised date, time and on-sale state, and Playbill publishes the new public version. Until then Playbill shows the performance as changed.

## Observable outcomes

- **Completed workflow.** After the last step the operator can retrieve from Playbill the superseding listing version showing the new date and time for that performance reference; from TicketWindow, a closed set of affected orders each marked exchanged (with its new performance and seats) or refunded, and no open order left on the old date; from HouseAccounts, one refund confirmation per refunded order; and from CampaignDesk, the reconciliation of the campaign source with its attributed orders and gross USD, now reading back as refunded or exchanged.
- **If the business has an alternate path.** If the production office cancels the performance in StageCalendar instead of moving it, there is nothing to exchange against: TicketWindow must refund every affected order in full, HouseAccounts confirms each refund, and Playbill publishes the cancellation and takes the performance off sale. CampaignDesk then reconciles the same campaign source with those bookings refunded rather than carried, and the coordinator has no new date to schedule a follow-up send for.
