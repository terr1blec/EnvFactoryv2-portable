# 1. Direction

**TheKickingKeg** — a match-day UK pub operations environment combining three under-covered subsystems into one deadline-driven day: (a) **wholesale delivery intake** (receiving a drinks-wholesaler delivery against an EDI-856-style ASN, with accept/reject and signature), (b) **stock shelving & keg chilling** (put-away, cellar temperature control, tap-line gas/cleaning, FIFO), and (c) **venue AV/streaming setup** (screen routing, audio zones, stream authorization, broadcast licensing). No existing environment covers back-of-house receiving + cold-chain + broadcast readiness; TheHiddenBistro/LineKitchen cover cooking/service, StoreFlow covers e-commerce inventory, PipelinePulse covers multi-echelon ordering.

# 2. Overview

You are the duty manager of **The Kicking Keg**, a British football pub. It is a Saturday match day: a weekly wholesale delivery (kegs, cask firkins, bottled/canned beer, soft drinks, snacks) arrives at 09:00 with an Advance Ship Notice (ASN); doors open at 16:00; the Sky Sports 17:30 kick-off is the main event. The agent must (1) verify the delivery against the ASN/PO — counts, damage, temperature, best-before — accept or reject each line and sign the delivery note before the driver leaves; (2) put stock away into the correct storage locations (cellar 11–13 °C, chiller, back-bar shelf) using FIFO, connect kegs to tap lines, clean lines, set gas pressures, and let kegs reach temperature; (3) configure the venue AV: route the satellite/stream sources to the bar screens, route match audio to the correct zones, test signals, activate the streaming channel, and verify the commercial licence and the FA 3 pm blackout rules; and (4) run the service until full-time. Success is measured by match-day profit, beer-quality score, zero compliance incidents, and full broadcast readiness at kick-off.

Core resources and relationships: **Supplier → PurchaseOrder → DeliveryNote(ASN) → DeliveryLine → StockLot → StorageLocation/TapLine**; **Broadcast → SignalSource → AvDevice → VenueZone**; a global **Pub** clock and cash/reputation ledger. Hidden mechanics to discover: cold-chain loading capacity (overloading the cellar raises temperature above 14 °C → fobbing), cask settle time, overdue line cleaning, gas-mix mismatches, the Saturday 3 pm blackout, signage-sync bandwidth saturation, and zone speaker presence.

# 3. Entities

Every entity maps to an authentic source (cited inline). Field types use snake_case.

## 3.1 Pub (global state)
Purpose: the venue's ledger and clock. Modeled on MarketMan Buyer account (`BuyerGuid`, `BuyerName` — Toast/MarketMan POS onboarding docs) plus pub-global metrics.
- `pub_id` string, `"pub_kicking_keg"` — fixed identifier.
- `name` string, `"The Kicking Keg"` — fixed.
- `buyer_guid` string — MarketMan BuyerGuid; used in delivery API calls.
- `cash` float, default 4500.00 (GBP) — operating funds; reduced by delivery invoice (accepted qty × cost) and overhead; increased by service revenue.
- `reputation` float 0–100, default 70 — visible only as qualitative band (`struggling`, `acceptable`, `popular`, `renowned`, `legendary`); falls on compliance incidents, poor pints, 86s.
- `quality_score` float 0–100, default 0 — computed at end-of-day from pour tests, cellar compliance, stock waste.
- `clock_minute` integer 0–1439, default 540 (09:00) — absolute time-of-day in minutes.
- `phase` string — `"receiving"` (09:00–10:00), `"prep"` (10:00–16:00), `"service"` (16:00–20:00), `"closed"`. Driven by `start_service()` and `advance_time()`.
- `compliance_incidents` list — every blackout violation / unlicensed screening / EHO cellar breach appended as `{time, type, detail}`. Hidden until end of day unless queried.
- `waste_ullage` float (litres) — beer lost to fobbing, expired stock, spills. Tracked for profit and quality.
- `delivery_invoice_total` float — accrued cost of accepted lines (paid on `sign_delivery_note`).
- `revenue_today` float, default 0 — accumulated by service simulation.
- `notes` list — free-text hypotheses.

## 3.2 Supplier
Purpose: wholesalers that send deliveries. Modeled on MarketMan Vendor (`VendorGuid` — MarketMan Vendor Onboarding).
- `supplier_id` string, prefix `sup_`.
- `name` string — e.g., `Meridian Drinks Wholesale`.
- `vendor_guid` string — MarketMan VendorGuid used in `CreateOrder`-shaped references.
- `reliability` float 0–1, **HIDDEN** per-supplier (0.90–0.99) — probability that a line ships exactly as ordered; low reliability → shorts/overages.
- `credit_policy` string — `"full_credit_on_reject"` (standard); damaged/short/expired lines rejected on the delivery note earn a credit (MarketMan invoice credit workflow).

## 3.3 PurchaseOrder
Purpose: what was ordered. Modeled on EDI 850 / MarketMan `CreateOrder` (`VendorGuid`, `OrderStatus`, `deliveryDateUTC`, `catalogItems` — MarketMan Orders API).
- `po_number` string, e.g., `PO-2026-0412`.
- `supplier_id` string — FK to Supplier.
- `placed_at` string (HH:MM), default `"Tue 09:00"` two days prior.
- `delivery_date` string, `"Sat"` (today).
- `status` string — `"placed"`, `"shipped"`, `"received"`, `"closed"`. Advances as ASN arrives → signed.
- `lines` list of `{product_id, ordered_qty}`.

## 3.4 DeliveryNote (ASN)
Purpose: the inbound shipment notice. Modeled on **ANSI X12 EDI 856** (PartnerLinQ spec): `BSN` (shipment id, purpose), `REF BM` (bill of lading), `TD5` (carrier), `DTM 017` (estimated delivery), SOPI hierarchy via `HL`.
- `asn_id` string — maps to `BSN02` shipment id, e.g., `SH-2026-0412-01`.
- `bsn_purpose` string — `"00"` original (BSN01).
- `supplier_id` string — FK to Supplier.
- `bol_number` string — `REF BM` bill of lading.
- `carrier` string — `TD5` carrier name/SCAC, e.g., `"BrewLine Logistics"`.
- `eta` string — `DTM 017` estimated delivery, e.g., `"09:00"`.
- `driver_wait_minutes` integer, default 60 — the driver waits until 10:00; if unsigned, the note is auto-finalized accepting everything as-is (a trap when damage exists).
- `status` string — `"expected"` (ASN received before truck), `"arrived"`, `"in_check"`, `"signed"`, `"auto_closed"`.
- `sopi_hierarchy` dict — pack→item mapping (`MAN` SSCC → `LIN` items) describing which cartons/pallets hold which products; shown in the manifest.
- `lines` list of DeliveryLine.

## 3.5 DeliveryLine
Purpose: one product line on the ASN. Modeled on EDI 856 `LIN` (item id/UPC), `SN1` (qty shipped), `PID` (description), `DTM` (dates), plus cold-chain checks (TempTale/Monnit).
- `line_id` string, e.g., `LN-001`.
- `product_id` string — FK to Product.
- `upc` string — `LIN02`-style UPC/GTIN.
- `qty_shipped` integer — `SN1` quantity shipped.
- `qty_received` integer — physical count at the dock; set by inspection, **differs from qty_shipped when the supplier short-ships or over-ships** (MarketMan invoice reconciliation).
- `pack_sscc` string — `MAN` SSCC-18 carton/pallet id.
- `lot_number` string — batch/lot id (grocery/foodservice ASN traceability).
- `best_before` string (YYYY-MM-DD) — sell-by; **cask must have ≥14 days, lager/keg ≥21 days left on delivery** (Cask Marque Cellar Card).
- `arrival_temp_c` float — **HIDDEN until inspected**; ambient (18–22 °C) vs chilled.
- `condition` dict — flags discovered by inspection: `{damaged: bool, leaking: bool, dented: bool, frozen: bool}`.
- `status` string — `"pending"`, `"inspected"`, `"accepted"`, `"rejected"`, `"short"`.
- `reject_reason` string — `"damaged" | "short" | "expired" | "wrong_product" | "warm"` (MarketMan-style discrepancy reasons).
- `checked` boolean — whether the agent inspected it.

## 3.6 Product
Purpose: catalog items. Modeled on MarketMan `SetProducts` (SKU/barcode, unit type, pack quantity, tax) and the Cask Marque/Molson Coors product classes.
- `product_id` string, prefix `prd_`.
- `sku` string — stable SKU/barcode (MarketMan guidance: treat SKUs as permanent).
- `name` string — display name.
- `category` string — `"keg_lager" | "cask_ale" | "keg_stout" | "cider" | "bottled_beer" | "canned_beer" | "soft_drink" | "snack"`.
- `unit_type` string — `"each" | "case" | "keg" | "firkin"` (MarketMan unit types + UK keg 30/50 L, firkin 9 gal).
- `pack_quantity` integer — units per case (e.g., 24).
- `storage_location` string — required put-away location: `"cellar" | "chiller" | "shelf"`.
- `sell_by_rule_days` integer — shelf life window: cask 3 days once on sale, keg 5 days (Cask Marque), best-before floor 14/21 days at delivery.
- `unit_cost` float — wholesale cost per sellable unit (used for invoice).
- `retail_price` float — sale price per serving (pint/can/packet).
- `serving_temp_c` dict — target serving temperatures: lager 3–5 °C, extra cold 1–3 °C, cask ale 11–13 °C, keg ale/stout 5–8 °C (Cask Marque/Molson Coors).
- `gas_mix` string — `"co2" | "n2_co2"` (stout requires N2/CO2 blend; lager CO2 — Carlsberg Beer Quality Guide).
- `settle_minutes` integer — cask settle time after stillage (~120 sim-minutes); kegs have 0 (Carlsberg: cask needs to settle before tapping).

## 3.7 StockLot
Purpose: received inventory with lot traceability. Modeled on MarketMan inventory items + TempTale cold-chain lot monitoring.
- `lot_id` string, prefix `lot_`.
- `product_id` string — FK to Product.
- `quantity` float — sellable units (pints for kegs/casks, units for cases).
- `best_before` string — inherited from DeliveryLine.
- `location_id` string — FK to StorageLocation; `"dock"` until put away.
- `received_at` string (HH:MM).
- `temp_c` float — current product temperature; moves toward location temp over time (cold-chain model).
- `conditioned` boolean — true when `temp_c` within ±1 °C of the location target (keg ready to serve, cask settled).
- `state` string — `"in_transit" | "stored" | "on_tap" | "empty" | "expired" | "wasted"`.

## 3.8 StorageLocation
Purpose: physical storage with temperature. Modeled on cellar standards (11–13 °C cellar; 3–5 °C chiller — BBPA/Cask Marque) and Monnit/TempTale sensors.
- `location_id` string — `"dock" | "cellar" | "chiller" | "back_bar_shelf" | "store_shelf"`.
- `name` string — e.g., `"Cellar"`, `"Under-counter chiller"`.
- `target_temp_c` float — cellar 12.0 (11–13 band), chiller 4.0, shelves ambient.
- `current_temp_c` float — moves with load; **hidden mechanic: adding many warm kegs raises current_temp; >14 °C sustained >30 min triggers EHO breach + fobbing flags** (Molson Coors: contact refrigeration if >14 °C).
- `capacity` integer / `load` integer — keg/shelf slots; over capacity blocks put-away.
- `door_open` boolean — default false; leaving it open raises temp (Cask Marque: do not leave cellar door open).
- `sensor_id` string — FK to Sensor (Monnit-style).

## 3.9 TapLine
Purpose: the draft system. Modeled on BBPA Draught Beer Quality Guidelines (line cleaning every 7 days, 14 for keg-only) and Molson Coors keg-handling steps.
- `tap_line_id` string, e.g., `TAP-1`.
- `name` string — e.g., `"Main bar lager"`.
- `product_id` string — nullable until a keg is connected.
- `lot_id` string — FK to the connected StockLot.
- `gas_mix` string + `pressure_psi` float — expected gas mix (CO2 or N2/CO2); **wrong mix → fobbing or flat pints** (Carlsberg dispense systems).
- `days_since_cleaned` float — default 8.0 (overdue; **hidden until the agent checks**). >7 (cask lines) / >14 (keg-only) → quality penalty.
- `status` string — `"idle" | "ready" | "pouring" | "fobbing" | "out"`.

## 3.10 Sensor
Purpose: temperature telemetry. Modeled on **iMonnit REST API** `SensorDataMessages` (Temperature profile, ApplicationID 2) and Sensitech TempTale GEO real-time monitors (−30 to +55 °C).
- `sensor_id` integer — Monnit SensorID, e.g., `861001`.
- `sensor_name` string — e.g., `"Cellar - main"`.
- `application_id` integer — `2` (temperature).
- `data_types` string — `"TemperatureData"`.
- `plot_labels` string — `"Celsius"`.
- `last_reading` dict — `{data, display_data, plot_value, message_date, state, signal_strength, battery, met_notification_requirements, gateway_id, data_values, plot_values}`.

## 3.11 SignalSource
Purpose: broadcast sources. Modeled on AWS IVS `channel`/`streamKey` (ingest endpoint, playback URL) and Sky Business commercial TV.
- `source_id` string — `"sky_sat_box" | "stream_box" | "signage_player"`.
- `source_type` string — `"satellite" | "streaming" | "signage"`.
- `channel_id` string — nullable FK to Broadcast.
- `state` string — `"off" | "booting" | "no_signal" | "ready" | "streaming" | "buffering"`.
- `bandwidth_mbps` float — current usage; **hidden mechanic: signage auto-sync + stream concurrently saturate the pub WAN → stream buffers** (BrightSign content sync behavior).
- `licensed` boolean — commercial-subscription flag; **showing a channel with `licensed=false` = compliance incident** (Sky Business licensing; Morning Advertiser illegal-screening fines).
- `stream_key` / `playback_url` strings — IVS-style identifiers returned by `activate_channel`.

## 3.12 AvDevice
Purpose: screens and audio endpoints. Modeled on Q-SYS named controls and named components (QRC).
- `device_id` string — e.g., `"main_bar_screen"`, `"lounge_screen"`, `"corner_screen"`, `"beer_garden_tv"`.
- `zone_id` string — FK to VenueZone.
- `current_source` string — nullable FK to SignalSource.
- `input` string — HDMI input number.
- `state` string — `"off" | "on" | "test_pattern" | "no_signal" | "playing"`.
- `has_speakers` boolean — **hidden; beer garden has no speakers**; routing audio there is a no-op (discoverable via `get_av_status`).
- `aspect_ok` boolean — some screens have overscan/zoom issues until the source resolution is matched (Q-SYS video routing).

## 3.13 Broadcast (Fixture)
Purpose: the matches of the day. Modeled on real Sky/TNT packages (Sky: Sat 17:30; TNT: Sat 12:30 — BBC/The Times) and the **FA Saturday 3 pm blackout (14:45–17:15, no live football may be shown, and it is illegal for pubs to stream 3 pm games — BBC Sport, Goal.com)**.
- `broadcast_id` string — e.g., `"BRD-001"`.
- `fixture` string — e.g., `"United vs City (Premier League)"`.
- `provider` string — `"Sky Sports" | "TNT Sports" | "Amazon Prime"`.
- `kickoff` string (HH:MM).
- `blackout_applies` boolean — true iff kickoff within Sat 14:45–17:15.
- `channel_state` string — `"pre_roll" | "live" | "off_air"`.

## 3.14 VenueZone
Purpose: physical areas with audio routing. Modeled on Q-SYS mixer outputs.
- `zone_id` string — `"bar" | "lounge" | "beer_garden"`.
- `speakers` boolean — presence of audio endpoints.
- `gain_db` float, default −12.0 — Q-SYS `Mixer.SetOutputGain`-style gain.
- `mute` boolean.
- `demand_multiplier` float — customer demand coefficient; higher when the zone has a screen showing the match with audio.

# 4. Tools

All operations are synchronous; each call advances the clock by a **fixed action cost** (5 minutes) unless noted. Sources cited inline.

## Delivery intake (MarketMan V3 + EDI 856 shapes)

### get_delivery_manifest()
Returns the ASN header (`asn_id`, supplier, BOL, carrier, ETA, driver_wait_minutes, status, SOPI hierarchy) and every line with `line_id`, product, UPC, qty_shipped, pack SSCC, best_before, status, checked. Read-only. Errors: none.

### inspect_delivery_line(line_id)
Physical check of one line: reveals `qty_received` (may differ from `qty_shipped`), `arrival_temp_c`, `condition` flags, and whether `best_before` meets the 14-day cask / 21-day lager rule (Cask Marque). Sets `checked=true`, `status=inspected`. Errors: unknown line → `"Unknown delivery line."`; note not yet arrived → `"Delivery has not arrived."`

### accept_line(line_id, qty)
Accepts all or part of the received quantity. Sets `status=accepted` (or `short` when partial). Errors: `qty > qty_received` → `"Cannot accept more than received."`; line not inspected → `"Inspect the line before accepting."`

### reject_line(line_id, reason)
Rejects a line; `reason ∈ damaged|short|expired|wrong_product|warm`. Rejected quantities are excluded from the invoice and earn a credit (MarketMan credit workflow). Errors: invalid reason; line already signed.

### sign_delivery_note()
Finalizes intake: applies accepted quantities to inventory (creates StockLots with best-before, sets location `"dock"`), deducts `delivery_invoice_total` from cash, closes the ASN. If the driver already left (after 10:00), the note was auto-finalized accepting everything — damaged stock is then counted as waste. Errors: called after auto-close → `"Delivery was auto-finalized when the driver left."`

## Stock shelving & keg chilling (MarketMan + cellar standards + Monnit)

### get_stock_report()
Inventory summary by location with qty, best-before, FIFO warnings (`"Old stock behind new stock"`), and StockLot state. Modeled on MarketMan inventory counts. Errors: none.

### get_cellar_status()
Returns each StorageLocation: target/current temp, load/capacity, door_open, and qualitative band (`"within range"`, `"too warm"`, `"too cold"`, `"breach risk"`). Errors: none.

### read_sensor(sensor_id)
Returns a Monnit-shaped telemetry reading for the cellar/chiller sensor (verbatim shape in §7). Errors: unknown sensor.

### set_cellar_cooler(target_temp_c)
Sets the cellar cooler target within 4–20 °C. The cooler has hysteresis and recovery lag; **overloading with warm stock pushes current_temp above 14 °C, which recovers slowly** (Molson Coors: contact refrigeration if >14 °C). Errors: out of range.

### put_away(lot_id, location_id)
Moves an accepted StockLot from the dock to a location. Enforces product storage rules (kegs/casks → cellar, chilled bottles → chiller, shelf goods → shelf) and capacity; places new stock **behind** older stock (FIFO). Errors: wrong location for product class → `"[Product] must be stored in [location]."`; location full.

### connect_keg(tap_line_id, lot_id)
Connects a conditioned keg/cask lot to a tap line (Molson Coors: use oldest keg first, check within best-before, purge coupler). Requires the line to have been cleaned within the window and correct gas. Errors: lot not conditioned → `"Keg is still too warm — give it time to settle."`; line overdue → `"Line has not been cleaned — clean lines first."`

### clean_tap_lines(line_ids)
Cleans the listed lines with line cleaner (BBPA: every 7 days cask / 14 keg-only). Resets `days_since_cleaned` to 0; costs 15 minutes; beer in cleaned lines is flushed (small waste). Errors: none.

### set_gas_pressure(tap_line_id, gas_mix, pressure_psi)
Sets gas supply (CO2 or N2/CO2 blend; Carlsberg dispense systems). Errors: invalid gas mix.

### pour_test(tap_line_id)
Pours a test pint and reports qualitative bands: temperature (`"chilled"`/`"warm"`), clarity (`"bright"`/`"hazy"`), head (`"good"`/`"thin"`), fobbing (`"clean"`/`"fobbing"`), and a `quality_hint` that flags the likely cause (dirty line, gas mix, warm keg, expired stock). Errors: line has no keg.

## Venue AV/streaming (Q-SYS QRC + AWS IVS + blackout)

### get_av_status()
Returns every AvDevice (state, current_source, input), every SignalSource (state, licensed, bandwidth), every VenueZone (speakers, gain, mute), and each Broadcast fixture (kickoff, blackout_applies, channel_state). Q-SYS `Component.GetControls`-style table.

### route_signal(device_id, source_id)
Routes a SignalSource to an AvDevice input. **If the source is a Broadcast with `blackout_applies=true`, the action fails with a compliance warning and records a licensing incident if the agent forces it via a foreign stream.** Errors: source off → `"Source is off."`; blackout violation.

### set_audio(zone_id, gain_db, mute)
Sets zone gain/mute via the Q-SYS mixer model (`Mixer.SetOutputGain` / `Mixer.SetInputMute`). Routing match audio to a zone with `speakers=false` is a silent no-op. Errors: none.

### test_signal(device_id)
Puts the screen on the test pattern and verifies the routed source is actually producing picture (`state` → `"test_pattern"` then `"playing"`/`"no_signal"`). Also reports aspect/overscan issues. Errors: none.

### activate_channel(broadcast_id)
For a streaming source: authorizes the channel and returns an IVS-style `{channel, streamKey}` (verbatim shape §7); for satellite: verifies the commercial licence (`licensed=true`). **If the broadcast is blacked out, activation refuses.** Errors: unlicensed source.

### check_broadcast(broadcast_id)
Returns kickoff, provider, and `blackout_applies` per the FA 3 pm rule (Sat 14:45–17:15). Read-only; the agent should call this before configuring screens. Errors: none.

## Time & service

### advance_time(minutes)
Moves the clock (5–30 min per call). Applies continuous dynamics: keg/cask temperature toward location target, cellar temperature drift (load + door), line fouling accumulation, stream buffering, sensor telemetry updates, customer service simulation during `"service"` phase (revenue accrual, stock depletion, waste/ullage from fobbing/expired stock, reputation changes). Returns a narrative summary of events. Errors: none.

### start_service()
Opens doors (16:00) — phase → `"service"`; begins demand simulation keyed to screens/audio/beer availability. Errors: called before 16:00 → `"Doors open at 16:00."`

### run_match()
Simulates service through full-time (ends phase at 20:00) and returns the **MatchDayReport**: revenue, invoice cost, profit, reputation band, quality_score, compliance_incidents, waste_ullage, taps pouring at kickoff, screens live at kickoff, and win/loss vs targets. Errors: none.

### record_note(text)
Appends free text to `Pub.notes`. Never interpreted. Errors: none.

# 5. State & Rules

## 5.1 Timeline (absolute clock; every tool call costs 5 sim-minutes)
- **09:00** delivery arrives (`phase=receiving`); driver waits until **10:00** (auto-finalize trap).
- **10:00–16:00** prep (`phase=prep`): cellar, lines, AV.
- **16:00** doors open (`start_service`), customers build toward kickoff.
- **17:30** Sky Sports kickoff — screens must show the match with audio; taps must be pouring.
- **~19:30** full-time; **20:00** end of day (`run_match` or `advance_time` past 20:00).

## 5.2 Delivery / ASN lifecycle
`expected → arrived → in_check → signed | auto_closed`. A line goes `pending → inspected → accepted | rejected`. The invoice is computed from accepted quantities only (MarketMan credit workflow). Short/damaged/expired lines must be rejected before signing; unsigned-by-10:00 auto-accepts everything.

## 5.3 Cold-chain rules (Cask Marque / Molson Coors / BBPA)
- Cellar target 11–13 °C; chiller 3–5 °C; ambient shelves.
- Serving temps: cask ale 11–13 °C; lager 3–5 °C (extra cold 1–3 °C); keg ale/stout 5–8 °C.
- **HIDDEN loading mechanic**: each warm keg/cask adds heat; loading more than 3 warm units per 15 min raises cellar temp; sustained >14 °C for >30 min → EHO breach + fobbing flags; recovery is slow.
- Kegs need ~90 sim-minutes in the cellar to `conditioned`; casks additionally need ~120 min settle after stillage before tapping; tapping early → cloudy/off pints.
- **HIDDEN door mechanic**: leaving the cellar door open raises temp ~0.5 °C per 5 min.
- Stock on sale: cask must sell within 3 days, keg within 5; best-before at delivery: cask ≥14 days, lager/keg ≥21 days — else reject.

## 5.4 Tap lines
- Clean every 7 days (cask lines) / 14 days (keg-only lines) — BBPA minimum. Start `days_since_cleaned=8` (overdue).
- Dirty lines → `pour_test` shows hazy/off/fobbing pints.
- Gas: lager = CO2; stout = N2/CO2 blend; wrong mix → fobbing (CO2 too high) or flat (too low).

## 5.5 FIFO and waste
- `put_away` places new stock behind older lots; `get_stock_report` warns when FIFO is violated.
- Expired lots → `wasted` (ullage); fobbing adds waste; waste lowers profit and quality_score.

## 5.6 Broadcast rules (FA 3 pm blackout; Sky/TNT)
- Sat 14:45–17:15 no live football may be shown, including foreign leagues; **illegal for pubs to stream 3 pm games** (BBC Sport; Goal.com). Any attempt to route/activate a blacked-out fixture records a compliance incident (licensing fine, reputation loss).
- The 17:30 Sky fixture is legal; the 12:30 TNT and 19:00 Amazon fixtures are legal.
- Commercial licence required: `licensed=false` source showing a match = incident.
- **HIDDEN bandwidth mechanic**: signage-player content sync competes with the streaming box; running both during the match makes the stream `buffering` every ~15 min unless the sync is paused.

## 5.7 AV
- Screens must be `on` with the correct source and `test_signal` verified; unverified sources may be `no_signal` at kickoff.
- Match audio should route to zones with speakers; beer garden has none (hidden).
- Stream box needs ~15 min to buffer after `activate_channel` before `streaming` state holds.

## 5.8 Service & scoring
- Demand scales with: screens showing the match (×1.0/zone), audio on in a speaker zone (+15%), taps pouring the core range (no 86s), reputation band.
- **Win conditions** (reported by `run_match`): `match_day_profit ≥ £800`, `quality_score ≥ 75`, `compliance_incidents == 0`, `≥4 taps pouring at kickoff`, `≥3 screens live with audio at kickoff`.

# 6. Reference Data

## 6.1 Suppliers (2)
| supplier_id | name | vendor_guid | reliability (hidden) |
|---|---|---|---|
| sup_meridian | Meridian Drinks Wholesale | vnd_8f3a91 | 0.97 |
| sup_orchard | Orchard Cider Co. | vnd_2c44b8 | 0.90 |

## 6.2 Products (16) — MarketMan SetProducts catalog + UK cellar classes
| product_id | sku | name | category | unit_type | pack_qty | storage | sell_by_rule_days | unit_cost £ | retail £ | gas |
|---|---|---|---|---|---|---|---|---|---|---|
| prd_lager50 | 5012345678901 | Premium Lager 50L Keg | keg_lager | keg | 1 | cellar | 5 | 118.00 | 5.20 | co2 |
| prd_lager30 | 5012345678902 | Standard Lager 30L Keg | keg_lager | keg | 1 | cellar | 5 | 72.00 | 4.80 | co2 |
| prd_cask | 5012345678903 | Golden Bitter 9gal Firkin | cask_ale | firkin | 1 | cellar | 3 | 96.00 | 4.60 | co2 |
| prd_stout | 5012345678904 | Irish Stout 50L Keg | keg_stout | keg | 1 | cellar | 5 | 124.00 | 5.40 | n2_co2 |
| prd_cider | 5012345678905 | Apple Cider 30L Keg | cider | keg | 1 | cellar | 5 | 68.00 | 4.90 | co2 |
| prd_bbottled | 5012345678906 | Bottled Lager 24×330ml | bottled_beer | case | 24 | shelf | 90 | 18.50 | 3.20 | — |
| prd_abottled | 5012345678907 | Bottled Ale 12×500ml | bottled_beer | case | 12 | shelf | 120 | 16.00 | 3.60 | — |
| prd_cans | 5012345678908 | Craft Cans 24×440ml | canned_beer | case | 24 | shelf | 60 | 19.00 | 3.40 | — |
| prd_cola_syrup | 5012345678909 | Cola Post-Mix Syrup | soft_drink | each | 1 | shelf | 180 | 22.00 | 0.40 | — |
| prd_lemonade | 5012345678910 | Lemonade 12×1L | soft_drink | case | 12 | shelf | 45 | 9.00 | 1.80 | — |
| prd_tonic | 5012345678911 | Tonic 12×1L | soft_drink | case | 12 | shelf | 45 | 8.00 | 1.80 | — |
| prd_crisps | 5012345678912 | Crisps 24×45g | snack | case | 24 | shelf | 30 | 7.50 | 1.20 | — |
| prd_nuts | 5012345678913 | Peanuts 12×150g | snack | case | 12 | shelf | 60 | 6.00 | 1.50 | — |
| prd_chiller_white | 5012345678914 | Chilled White Wine 6×75cl | bottled_beer | case | 6 | chiller | 365 | 21.00 | 5.00 | — |
| prd_chiller_prosecco | 5012345678915 | Prosecco 6×75cl | bottled_beer | case | 6 | chiller | 365 | 24.00 | 5.50 | — |
| prd_keg_extra | 5012345678916 | Extra Cold Lager 30L Keg | keg_lager | keg | 1 | cellar | 5 | 76.00 | 5.00 | co2 |

## 6.3 Storage locations (5)
| location_id | name | target_temp_c | capacity | sensor |
|---|---|---|---|---|
| dock | Loading Dock | ambient | — | — |
| cellar | Cellar (stillage + keg rack) | 12.0 | 12 keg-slots + 4 stillage | 861001 |
| chiller | Under-counter chiller | 4.0 | 40 cases | 861002 |
| back_bar_shelf | Back-bar shelf | ambient | 30 cases | — |
| store_shelf | Store room shelf | ambient | 50 cases | — |

## 6.4 Tap lines (6)
| tap_line_id | name | expected gas | expected psi |
|---|---|---|---|
| TAP-1 | Main bar premium lager | co2 | 36 |
| TAP-2 | Main bar standard lager | co2 | 36 |
| TAP-3 | Cask ale 1 | co2 | 10 (cask breather) |
| TAP-4 | Cask ale 2 | co2 | 10 |
| TAP-5 | Stout | n2_co2 | 38 |
| TAP-6 | Cider | co2 | 30 |

## 6.5 AV devices (4) & zones (3)
| device_id | zone | speakers | notes (hidden until tested) |
|---|---|---|---|
| main_bar_screen | bar | true | overscan offset until resolution matched |
| lounge_screen | lounge | true | ok |
| corner_screen | bar | true | ok |
| beer_garden_tv | beer_garden | **false** | no audio endpoints |

## 6.6 Signal sources (3)
| source_id | type | licensed |
|---|---|---|
| sky_sat_box | satellite | true (Sky commercial) |
| stream_box | streaming | true (TNT/Amazon app) |
| signage_player | signage | — (BrightSign content sync) |

## 6.7 Broadcasts (3)
| broadcast_id | fixture | provider | kickoff | blackout_applies |
|---|---|---|---|---|
| BRD-001 | United vs City | Sky Sports | 17:30 | false |
| BRD-002 | County League: Albion v Rovers | TNT Sports | 12:30 | false |
| BRD-003 | Arsenal vs Liverpool | (foreign feed) | 15:00 | **true** (cannot be shown) |

## 6.8 Sensors (3) — Monnit-style
| sensor_id | sensor_name | application_id | data_types | plot_labels |
|---|---|---|---|---|
| 861001 | Cellar - main | 2 | TemperatureData | Celsius |
| 861002 | Chiller - undercounter | 2 | TemperatureData | Celsius |
| 861003 | Keg font - bar | 2 | TemperatureData | Celsius |

# 7. Response Examples

Verbatim shapes from the authoritative sources; the environment's tools return these shapes (with pub-specific values substituted).

## 7.1 Delivery manifest — raw EDI 856 ASN (ANSI X12 V4010, PartnerLinQ spec)
The `get_delivery_manifest()` output models the ASN/SOPI structure of this real transaction:

```
ISA*00* *00* *ZZ*SENDERID *ZZ*RECEIVERID *240101*1200*U*00401*000000001*0*T*:~
GS*SH*SENDERID*RECEIVERID*20240101*1200*1*X*004010~
ST*856*0001~
BSN*00*SHIP12345*20240101*1200*0001~
HL*1**S~
TD1*CTN*10****G*500*LB~
TD5**2*UPSN*U*UPS~
REF*BM*BOL123456~
DTM*011*20240101~
N1*SF*Supplier Company*92*10001~
N1*ST*Buyer Distribution Center*92*20002~
HL*2*1*O~
PRF*PO123456~
HL*3*2*P~
MAN*GM*000123456789012345~
HL*4*3*I~
LIN*1*UP*012345678905~
SN1*1*100*EA~
CTT*4~
SE*16*0001~
GE*1*1~
IEA*1*000000001~
```

## 7.2 MarketMan API V3 auth & buyer listing (Toast/MarketMan POS onboarding docs)
`GetToken` request/response and `GetAuthorisedAccounts` response:

```
POST /v3/GetToken
{ "Key": "your_api_key", "Password": "your_api_password" }

{ "Token": "ACCESS_TOKEN_STRING" }

POST /v3/GetAuthorisedAccounts

[ { "BuyerGuid": "6c594bb1-xxxx-xxxx-xxxx-4e0b90b30df2", "BuyerName": "Sample Restaurant" } ]
```

MarketMan `CreateOrder` request fields used for the PurchaseOrder reference: `VendorGuid`, `OrderStatus` (`"Sent"`), `deliveryDateUTC` (`"2020/05/06 00:00:00"`), `catalogItems` (MarketMan Orders API, apis.io).

## 7.3 Cellar temperature reading — iMonnit REST API `SensorDataMessages` (Temperature, ApplicationID 2)
Returned verbatim by `read_sensor` (values substituted for pub sensors):

```
{"Method":"SensorDataMessages","Result":[{
  "DataMessageGUID":"15e0e4b7-4a67-40a1-bab2-xxxxxxxxxxxx",
  "SensorID":861001,
  "MessageDate":"/Date(1649721221000)/",
  "State":18,
  "SignalStrength":68,
  "Voltage":3.12,
  "Battery":100,
  "Data":"55.4",
  "DisplayData":"55.4° C",
  "PlotValue":"55.4",
  "MetNotificationRequirements":false,
  "GatewayID":995495,
  "DataValues":"55.4",
  "DataTypes":"TemperatureData",
  "PlotValues":"55.4",
  "PlotLabels":"Celsius"
}]}
```

## 7.4 AV control — Q-SYS QRC (JSON-RPC 2.0, port 1710; QSC help)
`get_av_status()` returns a `Component.GetControls`-shaped table; `set_audio`/`route_signal` send QRC-shaped commands.

`StatusGet`:
```
{ "jsonrpc": "2.0", "method": "StatusGet", "id": 1234, "params": 0 }

{
  "jsonrpc":"2.0",
  "id":1234,
  "result":{
    "Platform":"Core 510i",
    "State":"Active",
    "DesignName":"SAF-MainPA",
    "DesignCode":"qALFilm6IcAz",
    "IsRedundant":false,
    "IsEmulator":true,
    "Status":{ "Code":0, "String":"OK" }
  }
}
```

`Control.Get` (main bar screen power/input state):
```
{ "jsonrpc": "2.0", "id": 1234, "method": "Control.Get", "params": ["MainGain", "MainMute"] }

{
  "jsonrpc": "2.0",
  "id": 1234,
  "result": [
    { "Name": "MainGain", "Value": -12, "String": "-12.0dB" },
    { "Name": "MainMute", "Value": false, "String": "Unmuted" }
  ]
}
```

`Component.Set` with `ResponseValues: true` (used by `set_audio`):
```
=> { "jsonrpc": "2.0", "method": "Component.Set", "params": {
      "Name": "Gain", "ResponseValues": true,
      "Controls": [ { "Name": "gain", "Value": -10, "Ramp": 0 } ]
    }, "id": 101 }
<= { "jsonrpc": "2.0", "result": [
      { "Component": "Gain", "Name": "gain", "String": "-10.0dB", "Value": -10, "Position": 0.75 }
    ], "id": 101 }
```

`Mixer.SetInputMute` (mute inputs 4–6):
```
{ "jsonrpc": "2.0", "method": "Mixer.SetInputMute",
  "params": { "Name": "Parade", "Inputs": "4-6", "Value": true, "Ramp": 0.0 }, "id": 1234 }
```

QRC JSON-RPC error codes the environment reproduces: `-32700` parse error, `-32601` method not found, `-32602` invalid params, `-32604` core on standby, `7` unknown component, `8` unknown control, `10` logon required.

## 7.5 Stream activation — AWS IVS `CreateChannel` (Amazon IVS Low-Latency API Reference)
Returned by `activate_channel` for the streaming source:

```
HTTP/1.1 200 Content-type: application/json
{
  "channel": {
    "arn": "string",
    "authorized": boolean,
    "containerFormat": "string",
    "ingestEndpoint": "string",
    "insecureIngest": boolean,
    "latencyMode": "string",
    "multitrackInputConfiguration": { "enabled": boolean, "maximumResolution": "string", "policy": "string" },
    "name": "string",
    "playbackRestrictionPolicyArn": "string",
    "playbackUrl": "string",
    "preset": "string",
    "recordingConfigurationArn": "string",
    "srt": { "endpoint": "string", "passphrase": "string" },
    "tags": { "string" : "string" },
    "type": "string"
  },
  "streamKey": {
    "arn": "string",
    "channelArn": "string",
    "tags": { "string" : "string" },
    "value": "string"
  }
}
```

Real-value example (AWS docs, playback-authorization guide):
```
{
  "streamKey": {
    "channelArn": "arn:aws:ivs:us-west-2:123456789:channel/fbc789c1-2c56-4ce6-a30a-d99275dc4481",
    "value": "sk_us-west-2_abcd1234efgh5678ijkl",
    "arn": "arn:aws:ivs:us-west-2:123456789:stream-key/62f15f1b-fe31-4127-b252-0666ac7f55a7",
    "tags": {}
  },
  "channel": {
    "name": "test-channel",
    "tags": {},
    "authorized": true,
    "latencyMode": "LOW",
    "ingestEndpoint": "jds34ksdg3las.global-contribute.live-video.net",
    "playbackUrl": "https://b37c565f6d79.us-west-2.playback.live-video.net/api/video/v1/aws.ivs.us-west-2.123456789.channel.oU4OKS4LA1Dz.m3u8",
    "arn": "arn:aws:ivs:us-west-2:123456789:channel/fbc789c1-2c56-4ce6-a30a-d99275dc4481"
  }
}
```

## 7.6 Blackout check — `check_broadcast` contract
Returns (per BBC Sport / Goal.com rule text): `{"broadcast_id":"BRD-003","kickoff":"15:00","provider":"(foreign feed)","blackout_applies":true,"notice":"No live football may be shown between 14:45 and 17:15 on Saturdays in the UK; it is illegal for pubs to stream 3 pm games."}`

## 7.7 MatchDayReport — `run_match` synthesized output
```
{
  "phase": "closed",
  "revenue_today": 3610.00,
  "delivery_invoice_total": 1186.50,
  "overhead": 450.00,
  "match_day_profit": 1973.50,
  "reputation": "popular",
  "quality_score": 81,
  "compliance_incidents": [],
  "waste_ullage_l": 12.5,
  "taps_pouring_at_kickoff": 5,
  "screens_live_at_kickoff": 3,
  "win": true,
  "targets": { "profit_min": 800, "quality_min": 75, "incidents_max": 0, "taps_min": 4, "screens_min": 3 }
}
```