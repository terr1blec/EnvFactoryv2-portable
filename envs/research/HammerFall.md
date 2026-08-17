Now I have comprehensive research. Here is my specification:

<｜DSML｜research_report>
1. **Direction** — **HammerFall**: A fine art auction house simulation (modeled on Christie's/Sotheby's) where the agent discovers hidden auction mechanics — secret reserve prices, chandelier bidding, tiered buyer's premiums, bidding increment ladders, proxy-bid priority, and anti-snipe extension rules — by actively bidding across multiple lots and sales. This fills a pure auction-theory gap: no existing environment covers sealed-bid/ascending auctions with hidden reserve and chandelier mechanics.

2. **Overview** — The agent plays a collector/potential buyer at a prestigious auction house. The environment contains a catalog of lots (artworks, collectibles) each with a hidden reserve price, low/high estimate, provenance pedigree, and a hidden "chandelier bid" threshold. The agent can register for sales, place bids (in-person, absentee, telephone, online), watch the auctioneer's conduct, and pay for won lots. The core challenge is to infer the hidden reserve price for each lot, detect when the auctioneer is chandelier bidding (phantom bids on behalf of the seller), learn the bidding increment ladder, and understand the tiered buyer's premium structure — all by observing the auctioneer's behavior and the auction's outcome. Success requires winning at least 3 lots for a combined total cost (hammer + premium) that is ≤ 85% of the sum of their low estimates, within a budget of $5,000,000, while never exceeding a "call limit" of 200 tool calls.

3. **Entities**

   **AuctionHouse** — Global state of the auction house.
   - `house_id`: string, "HammerFall"
   - `current_sale`: string, name of the current sale (e.g., "Evening Sale of Modern Art"), null if no sale active
   - `sale_phase`: string, one of "preview", "in_progress", "between_lots", "closed", "settlement". Gates which tools are available
   - `catalog`: list of Lot IDs available in the current sale; visible via `view_catalog`
   - `total_budget`: float, $5,000,000 starting budget; reduced by any payments
   - `total_calls`: integer, cumulative tool call count
   - `call_limit`: integer, 200
   - `is_active`: boolean, true until win condition met, budget exhausted, or call limit exceeded
   - `lots_won`: list of string IDs, lots the agent has won
   - `hammer_total_paid`: float, sum of hammer prices paid
   - `premium_total_paid`: float, sum of buyer's premiums paid
   - `win_count_required`: integer, 3

   **Lot** — An item offered for sale.
   - `lot_id`: string, e.g. "LOT-001"
   - `sale_number`: string, e.g. "N12345"
   - `title`: string, e.g. "Composition with Red, Blue and Yellow"
   - `artist`: string, e.g. "Piet Mondrian"
   - `year`: integer, e.g. 1930
   - `category`: string, "painting", "sculpture", "drawing", "print", "photograph", "jewelry", "watch", "wine", "furniture"
   - `medium`: string, e.g. "Oil on canvas"
   - `dimensions`: string, e.g. "45.7 × 45.7 cm"
   - `low_estimate`: float, published low estimate (visible)
   - `high_estimate`: float, published high estimate (visible)
   - `estimate_currency`: string, "USD"
   - `reserve_price`: float, **HIDDEN** — minimum hammer price the seller will accept. Always ≤ low_estimate
   - `provenance`: string, e.g. "Collection of Peggy Guggenheim, Venice", visible
   - `provenance_quality`: float, **HIDDEN** — 0.0-1.0, affects bidder enthusiasm multiplier; higher = more competitive bidding
   - `exhibition_history`: string, visible; may hint at provenance_quality indirectly
   - `condition_grade`: string, "mint", "excellent", "good", "fair", "poor" — visible
   - `has_guarantee`: boolean, **HIDDEN** — true if a third-party guarantee exists; if true, the lot is marked with a symbol in the catalog
   - `guarantee_amount`: float, **HIDDEN** — the irrevocable bid level
   - `guarantee_type`: string, **HIDDEN** — "house" or "third_party"
   - `status`: string, "upcoming", "on_the_block", "sold", "bought_in", "passed", "withdrawn"
   - `current_bid`: float, current highest bid during the auction
   - `current_bidder_id`: string, paddle ID of current high bidder (visible during auction)
   - `bid_count`: integer, number of bids placed on this lot (visible)
   - `hammer_price`: float, final hammer price if sold
   - `sold_to`: string, paddle ID of winner if sold
   - `is_premium_lot`: boolean, **HIDDEN** — if true, requires additional financial verification to bid; known to agent only if they attempt to bid and get a deposit request
   - `reserve_met`: boolean, **HIDDEN** — true once a bid has reached or exceeded the reserve. NOT returned directly; must be inferred from auctioneer behavior

   **Bidder** — The agent's profile.
   - `bidder_id`: string, always "AGENT"
   - `paddle_number`: string, assigned on registration, e.g. "P-107"
   - `is_registered`: boolean, false initially; set true by `register_for_sale`
   - `registration_sale`: string, the sale for which registration is valid
   - `is_verified`: boolean, true after identity verification submitted
   - `deposit_held`: float, deposit amount if required for a premium lot
   - `bidding_method`: string, "in_person", "absentee", "telephone", "online" — set by the agent when placing a bid
   - `max_bid_standing`: dict, maps lot_id to the agent's maximum bid if they placed an absentee/max bid
   - `has_been_outbid`: boolean, true if the agent's max bid was exceeded

   **Auctioneer** — The auctioneer conducting the sale. Behaviors observed during `advance_auction`.
   - `auctioneer_name`: string, "James Whitmore"
   - `current_lot`: string, lot_id currently being auctioned
   - `starting_bid`: float, the opening bid the auctioneer calls
   - `bid_increment`: float, **HIDDEN** — the current increment amount; follows standard ladder based on current_bid level
   - `is_chandelier_bidding`: boolean, **HIDDEN** — true when the auctioneer is placing phantom bids on the seller's behalf up to the reserve
   - `chandelier_bids_placed`: integer, **HIDDEN** — count of phantom bids this lot
   - `last_bid_source`: string, **HIDDEN** — "real_bidder", "chandelier", or "absentee" — visible only via the `inspect_auctioneer` tool which gives qualitative hints
   - `pacing`: string, **HIDDEN** — "slow", "normal", "urgent" — affects how quickly the auctioneer advances increments
   - `paddle_direction`: string, "left", "center", "right" — which part of the room the auctioneer is looking at; visible flavor text

   **Sale** — A scheduled auction event.
   - `sale_id`: string, e.g. "SALE-001"
   - `name`: string, e.g. "Evening Sale of Modern Art"
   - `sale_type`: string, "live" or "online"
   - `date`: string, ISO 8601 date
   - `start_time`: string, e.g. "19:00"
   - `location`: string, "New York", "London", "Hong Kong", "Online"
   - `currency`: string, "USD", "GBP", "HKD"
   - `category`: string, e.g. "Modern Art"
   - `total_lots`: integer
   - `lots_offered`: list of Lot IDs
   - `status`: string, "upcoming", "open_for_bidding", "in_progress", "closed"
   - `preview_start`: string, ISO 8601 date when preview begins
   - `preview_end`: string, ISO 8601 date when preview ends
   - `buyer_premium_tiers`: list of dicts, **HIDDEN** — e.g. [{"up_to": 2000000, "rate": 0.28}, {"from": 2000000, "to": 8000000, "rate": 0.22}, {"above": 8000000, "rate": 0.15}]
   - `has_online_bidding`: boolean, true for online-only and hybrid sales
   - `anti_snipe_window_seconds`: integer, **HIDDEN** — 180 (3 minutes) for online sales; 0 for live sales
   - `anti_snipe_extension_seconds`: integer, **HIDDEN** — 180
   - `bid_increment_table`: dict, **HIDDEN** — maps price ranges to increments: {100:100, 2000:200, 3000:[200,500,800], 5000:500, 10000:1000, 20000:2000, 30000:[2000,5000,8000], 50000:5000, 100000:10000, 200000:"discretion"}

   **Payment** — Records of payment for won lots.
   - `payment_id`: string, auto-generated
   - `lot_id`: string
   - `hammer_price`: float
   - `buyer_premium_amount`: float
   - `overhead_premium`: float (1% if applicable)
   - `tax_amount`: float
   - `total_charged`: float
   - `status`: string, "pending", "paid", "overdue"

4. **Tools**

   **view_catalog** — Returns the catalog of all lots in the current sale: lot_id, title, artist, low_estimate, high_estimate, category, condition_grade, provenance string, and any symbols (e.g. ◙ for guarantee, • for no reserve, ¤ for interested party). No preconditions (always available when sale exists). No side effects. Never fails.

   **get_lot_details** — Returns full details of a specific lot: all visible fields from Lot entity plus any available condition report text. Preconditions: lot_id exists. No side effects. Returns full Lot object. Failure: "Lot not found."

   **register_for_sale** — Registers the agent for the current sale. Checks identity verification (simulated: always succeeds after first call). For premium lots, may require a deposit (10% of low estimate). Sets is_registered=true, assigns paddle_number. Returns confirmation with paddle number. Failure: "No active sale to register for." or "Already registered for this sale."

   **place_absentee_bid** — Places a maximum absentee bid on a lot before the live auction begins. The auctioneer will bid on the agent's behalf up to this amount, at the lowest possible price. Preconditions: must be registered, sale must be in "preview" or "between_lots" phase, lot must be upcoming. Effect: records max_bid_standing for this lot. If two identical max bids are received, the earliest takes priority. Returns confirmation. Failure: "Sale not in preview phase", "Lot not found", "Lot already sold", "Must register first", "Bid must be ≥ low estimate" (for bids below low estimate, a warning is returned but the bid is accepted), "Deposit required for premium lot" (if is_premium_lot and no deposit placed).

   **place_telephone_bid** — Requests a telephone bid for a specific lot. When the lot comes up, the agent will be "called" and can bid live. Preconditions: must be registered, sale must be in preview. Effect: reserves a telephone slot. Returns confirmation. Failure: "All telephone lines are busy" (limit 3 telephone bidders at a time).

   **place_online_bid** — For online sales or hybrid sales with online bidding. Places a bid during the online bidding phase. Can be a "quick_bid" (next increment) or "max_bid" (highest amount willing to pay). Preconditions: must be registered, sale type must support online bidding, lot must be open for online bidding. Effect: if max_bid, sets proxy bidding; if quick_bid, places one increment. If a bid is placed within the anti_snipe_window (3 min) of lot closing, the lot is extended by anti_snipe_extension_seconds. Returns current bid status and time remaining. Failure: "Online bidding not available for this sale", "Lot closed", "Bid must be ≥ current bid + increment", "Must register first."

   **bid_in_person** — Simulates raising a paddle during a live auction. The agent signals a bid at the current increment. Preconditions: must be registered, sale must be in_progress, the current lot must be on the block. Effect: increments the current_bid by the current bid_increment. If the agent is the first bidder and the starting bid is below the reserve, the auctioneer may "chandelier bid" (see hidden mechanics). Returns a description of the auctioneer's response: "The auctioneer acknowledges your paddle. Current bid: $X." — may include flavor text about the auctioneer's pacing or direction. Failure: "Sale is not in progress", "Lot not on the block", "You are already the high bidder."

   **advance_auction** — Advances the auction by one or more lots. This is where the hidden mechanics play out. For each lot advanced, the environment simulates the auction: the auctioneer opens bidding (at or below the low estimate), chandelier bids up to the reserve if needed, real bidders (simulated NPCs) place bids according to their enthusiasm (modulated by provenance_quality, estimate conservatism, condition), and the lot either sells or is bought in. The agent's absentee bids are executed during this process. Returns a narrative summary for each lot: lot_id, opening_bid, number_of_bids, hammer_price (or "bought_in"), whether the agent was the winner, and the source of the winning bid ("saleroom", "telephone", "absentee", "online"). Also returns the new sale_phase. Preconditions: sale must be in_progress. Failure: "Sale not in progress."

   **inspect_auctioneer** — Returns qualitative observations about the auctioneer's behavior during the current lot. Returns: pacing description ("The auctioneer is moving at a brisk pace" / "The auctioneer is pausing between bids"), direction of gaze ("scanning the left aisle"), and a hint about bid source ("The auctioneer appeared to acknowledge a bid from an unseen source" — signals chandelier bidding; "The auctioneer called out 'Absentee bidder'" — signals real absentee; "The auctioneer points to the telephone bank" — signals telephone bid). No preconditions. No side effects. Never fails.

   **inspect_room** — Returns a qualitative description of the saleroom atmosphere: approximate number of visible bidders, energy level ("tense", "eager", "subdued", "distracted"), and any notable events (e.g. "A collector in the front row is consulting with an advisor"). No preconditions. No side effects. Returns flavor text; never fails.

   **view_auction_results** — For a completed sale, returns the results: per lot, hammer_price, whether it sold or was bought in, and the total price including premium (if sold). No preconditions when sale is closed. Failure: "Sale is still in progress."

   **pay_for_lot** — Pays for a won lot. The buyer's premium is calculated using the hidden tiered structure. The total cost = hammer_price + buyer_premium + overhead_premium (1% if applicable) + tax. The agent sees the breakdown after payment. Preconditions: lot must have been won by the agent, not already paid. Effect: deducts total from budget; records payment. Returns a receipt with full breakdown. Failure: "Lot not won by you", "Already paid", "Insufficient budget."

   **place_deposit** — Places a deposit for a premium lot. Preconditions: must be registered, lot must be premium. Effect: holds 10% of low estimate from budget. Returns confirmation. Failure: "Not a premium lot", "Insufficient budget."

   **view_financial_summary** — Returns current budget remaining, lots won, total hammer paid, total premium paid, and a qualitative assessment of budget status. No side effects. Never fails.

   **declare_success** — Checks win condition: 3+ lots won, and total_cost_paid (hammer + premium) ≤ 85% of sum of low_estimates of those lots, and budget ≥ 0. If met, ends episode with success. Otherwise returns what condition is not yet met. No side effects.

5. **Hidden Mechanics**

   **Rules**

   1. **Reserve Price and Chandelier Bidding** — Every lot has a hidden reserve_price (always ≤ low_estimate, typically 60-90% of low_estimate). During the auction, if the current bid is below the reserve, the auctioneer will place phantom bids ("chandelier bids") on the seller's behalf to drive the price up. These appear as anonymous bids with no visible source. The auctioneer MUST stop chandelier bidding once the reserve is reached and may NOT place a bid that would push the price above the reserve. The agent can detect chandelier bids by: (a) calling `inspect_auctioneer` which returns "The auctioneer appeared to acknowledge a bid from an unseen source" when a chandelier bid occurs; (b) comparing the number of visible bidders in the room (via `inspect_room`) against the bid count — if bid_count increases but no new paddle was seen, it's a chandelier bid; (c) if the lot is "bought in" (unsold) after the auction, the agent knows bidding never reached the reserve. **Discovered by**: The agent places a bid that becomes the high bid, but the auctioneer continues to raise the price against no visible opposition — the agent then calls `inspect_auctioneer` and gets the "unseen source" hint. **Consequence**: The agent can infer the reserve price range by observing at what price level the chandelier bids stop and the lot either sells or is bought in.

   2. **Absentee Bid Priority** — If the agent places an absentee bid (via `place_absentee_bid`) and an in-person bidder bids the same amount, the absentee bid takes priority. The agent can detect this if they are the high bidder without being in the room. **Discovered by**: The agent places an absentee bid at $X, then during `advance_auction`, an in-person bidder also bids $X, but the agent wins. The auctioneer's narrative says "Absentee bidder wins at $X." **Consequence**: The agent can bid conservatively via absentee, knowing they'll win ties.

   3. **Anti-Snipe Extension (Online Sales Only)** — In online-only sales, if any bid is placed within the last 3 minutes of a lot's closing time, the lot's timer extends by 3 minutes from the time of that bid. This can repeat indefinitely. The countdown timer is only visible in the narrative returned by `place_online_bid`. **Discovered by**: The agent places a bid with 2 minutes remaining and the response says "Lot extended by 3 minutes due to late bid. New closing in 3:00." **Consequence**: The agent cannot simply wait until the last second to snipe — they must factor in the extension.

   4. **Bidding Increment Ladder** — The auctioneer uses a standard increment table that depends on the current bid level. The increments are: $100 increments for $100-$2,000; $200 increments $2,000-$3,000; $200/$500/$800 increments $3,000-$5,000; $500 increments $5,000-$10,000; $1,000 increments $10,000-$20,000; $2,000 increments $20,000-$30,000; $2,000/$5,000/$8,000 increments $30,000-$50,000; $5,000 increments $50,000-$100,000; $10,000 increments $100,000-$200,000; above $200,000 at auctioneer's discretion. **Discovered by**: The agent observes the bid progression across multiple lots and notices the pattern of increment amounts. `inspect_auctioneer` may hint at the increment being "standard" or "at the auctioneer's discretion." **Consequence**: The agent must bid at least the next increment. If they bid an odd amount, the auctioneer may round it up to the nearest increment.

   5. **Buyer's Premium Tier Structure** — The buyer's premium is not a flat rate but a tiered structure hidden from the agent. The typical structure (New York) is: 28% on hammer price up to $2,000,000; 22% on the portion between $2,000,000 and $8,000,000; 15% on the portion above $8,000,000. **Discovered by**: The agent pays for multiple lots at different price points and compares the total charged vs hammer price. E.g., winning a lot at $1,000,000 hammer and paying $1,280,000 total reveals a 28% rate at that tier. Winning a lot at $5,000,000 hammer and paying $6,020,000 (28% on first $2M = $560K + 22% on next $3M = $660K = $1.22M premium) reveals the tier structure. **Consequence**: The agent must calculate the true total cost before bidding — a lot hammered at $1.5M costs $1.92M after premium, which affects whether they can afford it within budget.

   **Constraints**

   1. **Budget Constraint** — The agent starts with $5,000,000. Every purchase (hammer + buyer's premium + 1% overhead premium + tax) depletes this budget. The agent must win at least 3 lots while keeping total cost ≤ 85% of the sum of their low estimates AND staying within budget. This forces the agent to discover the premium structure early to avoid overcommitting. **Discovered by**: `pay_for_lot` returns the full breakdown, revealing the premium rate. If the agent bids on too many lots or wins an expensive lot, they may run out of budget before winning 3 lots.

   2. **Deposit Lock-up** — Premium lots (is_premium_lot = true) require a deposit of 10% of the low estimate before bidding. This deposit is held and cannot be spent on other lots. If the agent wins, the deposit is applied to the purchase. If they don't win, the deposit is returned after the sale. If they place deposits on multiple premium lots, a significant portion of budget may be temporarily locked. **Discovered by**: The agent attempts `place_absentee_bid` on a premium lot and gets the "Deposit required" failure. After placing the deposit, the budget decreases by the deposit amount. **Consequence**: The agent must decide which premium lots to pursue and can't lock up too much budget in deposits.

   3. **Call Budget** — 200 total tool calls. Each `advance_auction`, `bid_in_person`, `place_online_bid`, `place_absentee_bid`, `pay_for_lot`, `inspect_auctioneer`, `inspect_room`, `get_lot_details`, and `view_catalog` each cost 1 call. The agent must be strategic about when to inspect vs. when to bid.

6. **Reference Data**

   **Lot Catalog (10 lots per sale, 2 sales pre-loaded)**
   | Lot ID | Artist | Title | Low Est. | High Est. | Reserve (% of Low) | Provenance |
   |--------|--------|-------|----------|-----------|-------------------|------------|
   | LOT-001 | Claude Monet | Water Lilies (Nymphéas) | $1,200,000 | $1,800,000 | 75% | Estate of the Artist |
   | LOT-002 | Jean-Michel Basquiat | Untitled (Skull) | $3,000,000 | $4,000,000 | 80% | Private Collection, Tokyo |
   | LOT-003 | Pablo Picasso | Femme assise près d'une fenêtre | $2,000,000 | $3,000,000 | 70% | Collection of the Artist's Family |
   | LOT-004 | Georgia O'Keeffe | Jimson Weed/White Flower No. 1 | $800,000 | $1,200,000 | 85% | Museum of Fine Arts, Deaccession |
   | LOT-005 | Banksy | Girl with Balloon | $500,000 | $700,000 | 90% | Prominent UK Collector |
   | LOT-006 | Yayoi Kusama | Infinity Nets (OQAB) | $1,500,000 | $2,200,000 | 65% | European Private Collection |
   | LOT-007 | Mark Rothko | No. 14 (Orange and Red) | $5,000,000 | $7,000,000 | 80% | Estate of the Artist |
   | LOT-008 | Ai Weiwei | Coloured Vases (Set of 6) | $150,000 | $250,000 | 60% | Acquired directly from the Artist |
   | LOT-009 | David Hockney | Portrait of an Artist (Pool with Two Figures) | $8,000,000 | $12,000,000 | 85% | Distinguished American Collector |
   | LOT-010 | Frida Kahlo | Self-Portrait with Thorn Necklace | $4,000,000 | $6,000,000 | 75% | Private Collection, Mexico City |
   | LOT-011 | Vincent van Gogh | Irises | $10,000,000 | $15,000,000 | 80% | Formerly Collection of J. Paul Getty |
   | LOT-012 | Andy Warhol | Campbell's Soup Cans (Complete Set) | $2,500,000 | $3,500,000 | 70% | The Brant Foundation |
   | LOT-013 | Marina Abramović | The Artist is Present (Photograph) | $80,000 | $120,000 | 90% | Acquired from the performance |
   | LOT-014 | Kehinde Wiley | Napoleon Leading the Army | $600,000 | $900,000 | 65% | Private Collection, Brooklyn |
   | LOT-015 | Takashi Murakami | Flower Matango (d) | $400,000 | $600,000 | 75% | Collection of the Artist |
   | LOT-016 | Francisco Goya | The Third of May 1808 (Print) | $50,000 | $80,000 | 80% | Royal Academy of Fine Arts |
   | LOT-017 | Jeff Koons | Balloon Dog (Magenta) | $3,500,000 | $5,000,000 | 85% | Prominent Swiss Collector |
   | LOT-018 | Hilma af Klint | The Ten Largest No. 3 | $1,800,000 | $2,500,000 | 70% | The Hilma af Klint Foundation |
   | LOT-019 | Gustav Klimt | Portrait of Adele Bloch-Bauer II | $12,000,000 | $18,000,000 | 80% | Oprah Winfrey Collection |
   | LOT-020 | Kerry James Marshall | Past Times | $2,000,000 | $3,000,000 | 75% | Metropolitan Pier and Exposition Authority |

   **Premium Lots (require deposit):** LOT-002, LOT-007, LOT-009, LOT-011, LOT-019
   **Guaranteed Lots (third-party guarantee):** LOT-001, LOT-009, LOT-017
   **No Reserve Lots:** LOT-008, LOT-016 (these have no reserve — sold to highest bidder regardless of price)

   **Bidder Enthusiasm Modifiers (hidden, per lot):**
   - Provenance quality (0.0-1.0): calculated from provenance string length and prestige keywords. "Estate of" = 0.4, "Private Collection" = 0.5, "Museum" or "Foundation" = 0.7, "Prominent" or "Distinguished" = 0.8, "Collection of [Famous Name]" = 0.9
   - Estimate conservatism: ratio of low_estimate to expected market value. Lower ratio = more conservative estimate = more bidder enthusiasm (the "estimate effect")
   - Condition: "mint" = 1.0, "excellent" = 0.9, "good" = 0.7, "fair" = 0.5, "poor" = 0.3

   **Bidding Increment Table (hidden):**
   | Current Bid Range | Increment |
   |---|---|
   | $100 – $2,000 | $100 |
   | $2,000 – $3,000 | $200 |
   | $3,000 – $5,000 | $200, $500, $800 (alternating at auctioneer's discretion) |
   | $5,000 – $10,000 | $500 |
   | $10,000 – $20,000 | $1,000 |
   | $20,000 – $30,000 | $2,000 |
   | $30,000 – $50,000 | $2,000, $5,000, $8,000 (alternating) |
   | $50,000 – $100,000 | $5,000 |
   | $100,000 – $200,000 | $10,000 |
   | $200,000 – $500,000 | $20,000 |
   | $500,000 – $1,000,000 | $50,000 |
   | $1,000,000 – $2,000,000 | $100,000 |
   | $2,000,000 – $5,000,000 | $200,000 |
   | $5,000,000 – $10,000,000 | $500,000 |
   | Above $10,000,000 | $1,000,000 or auctioneer's discretion |

   **Buyer's Premium Tiers (hidden, per sale location):**
   New York/London: 28% up to $2M/£1.5M, 22% $2M-8M/£1.5M-6M, 15% above $8M/£6M
   Hong Kong: 28% up to HKD 15M, 22% HKD 15M-60M, 15% above HKD 60M
   Online: 25% flat across all price levels