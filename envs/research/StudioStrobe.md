# StudioStrobe — Professional Makeup Application + Cosmetic Wear-Testing Lab

## 1. Direction
An environment that simulates a professional makeup studio where the agent applies makeup in client bookings, documents the look with timed photo captures, and evaluates product performance through instrumented wear testing — studio strobe **flashback**, **oxidation**, **transfer**, **oil breakthrough**, and **finish breakdown**. It fills the gap that no existing environment covers cosmetic *product performance science* (GlowDesk covers salon business operations only; no environment models instrumented wear-testing or photographic claim substantiation).

## 2. Overview
The agent is the lead artist and lab manager of **StudioStrobe**, a makeup studio serving photo/event clients (bridal, editorial, red-carpet, portrait). Each booking requires: (1) selecting products and applying makeup, (2) capturing standardized photos — including a **studio strobe** capture that can reveal hidden flashback from physical-SPF/silica ingredients, (3) running a **timed wear test** by advancing hours and taking instrument readings — colorimeter **ΔE** (oxidation), **Sebumeter** oil breakthrough, **rub-test** transfer index, and image-analysis finish breakdown — and (4) delivering a photo-documented **WearReport**. Core resources: `Client` (skin tone via ITA, hidden sebum production), `Booking` (Fresha-style lifecycle), `Product` (visible catalog + hidden ingredient profile), `Application` (applied layers + technique), `PhotoCapture` (VISIA-style lighting modes), `Measurement` (per-instrument readings), `WearReport`, and `Equipment` with consumables. The agent must discover hidden cause–effect rules through systematic timed experiments and avoid flashback incidents to win.

## 3. Entities

### Studio
- `studio_id` (string, fixed `studiostrobe-01`)
- `day` (integer, 1..20, current operating day)
- `hour` (integer, 0..23, current wall-clock hour; bookings are scheduled in slots)
- `cash` (float, liquid funds; fees in, consumable/stock costs out)
- `cumulative_profit` (float, running profit; win metric)
- `reputation_band` (string, visible band only: `struggling`, `steady`, `popular`, `renowned`, `beloved`; exact score hidden)
- `flashback_incidents` (integer, count of strobe captures flagged as flashback on photo-documented bookings; win metric requiring 0)
- `reports_delivered` (integer, finalized WearReports; win metric ≥ 5)
- `humidity_band` (string, `low`, `normal`, `high`; hidden `humidity` 20–80%, set per day, accelerates finish breakdown)
- `notes` (list, free-text hypotheses; never interpreted)

### Artist
- `artist_id` (string, `artist_mae`)
- `name` (string, "Mae Lin")
- `skill` (integer 1..10, visible; `train_artist` raises it until hidden `skill_ceiling`)
- `specialties` (list, e.g. `bridal`, `editorial`; matching a booking's service category adds quality)
- `fatigue_band` (string, `fresh`, `steady`, `tired`; high fatigue lowers application quality; resting via scheduling)

### Client
- `client_id` (string, e.g. `cli_01`)
- `name` (string)
- `ita_tone` (string, visible classification from ITA°: `very_light`, `light`, `intermediate`, `tan`, `brown`, `dark`) — ITA = arctan((L*−50)/b*)×180/π; categories Very Light >55°, Light 41–55°, Intermediate 28–41°, Tan 10–28°, Brown −30–10°, Dark <−30° (Konica Minolta CM-SA2, Haut.AI).
- `sebum_band` (string, visible from baseline Sebumeter: `dry`, `dry_normal`, `normal`, `normal_oily`, `oily` — the five Sebumeter classifications per IJDVL Sebumeter review; exact µg/cm² hidden)
- `sebum_rate` (float, hidden µg/cm² per hour, 1–12; drives oil breakthrough)
- `oxidation_sensitivity` (float, hidden 0–1; multiplies product oxidation rate on this client's skin)
- `event_type` (string, `bridal`, `editorial`, `red_carpet`, `portrait`, `business`, `casual`)
- `photo_flash` (boolean, true for bridal/editorial/red_carpet — client will be shot with direct flash/strobe; flashback incidents only count on these bookings)
- `satisfaction` (float, hidden 0–100, moving average; drives reputation and rebooking)
- `loyalty` (float, hidden 0–100; repeat clients return and pay premium)

### Booking
Modeled on Fresha's appointments/bookings objects (Fresha Data Connector `bookings` table columns: booking_id, appointment_id, client_id, team_member_id, service_id, scheduled date/time, start/end time, duration, status, is_cancelled, is_no_show, channel).
- `booking_id` (string)
- `appointment_id` (string)
- `client_id` (string)
- `artist_id` (string)
- `service_id` (string)
- `scheduled_day` (integer), `scheduled_hour` (integer), `duration_min` (integer)
- `status` (string, Fresha-like: `requested`, `confirmed`, `in_progress`, `completed`, `cancelled`, `no_show`)
- `channel` (string, `online`, `phone`, `walkin`)
- `is_photo_documented` (boolean, set when a WearReport is requested; requires capture sequence)
- `fee` (float, service price)
- `notes` (string)

### Service
- `service_id`, `name`, `category` (`bridal`, `editorial`, `red_carpet`, `portrait`, `general`), `duration_min`, `price`, `photo_flash` (boolean), `quality_weight` (hidden per-category quality target)

### Product
Visible fields: `product_id`, `name`, `category` (`primer`, `foundation`, `concealer`, `powder`, `setting_spray`), `shade`, `finish` (`matte`, `satin`, `dewy`), `price_per_use`, `stock` (integer uses), `inci` (list of ingredient names, real INCI: Titanium Dioxide (CI 77891), Zinc Oxide (CI 77947), etc.), `spf_claim` (integer, 0/15/20/30/45/50).
Hidden fields (never returned numerically; only inferable via banded test outputs):
- `spf_active` (string: `titanium_dioxide`, `zinc_oxide`, `chemical`, `none`)
- `silica_content` (float 0–1)
- `iron_oxide_level` (float 0–1; color stability)
- `film_former_strength` (float 0–1; transfer resistance & wear window)
- `oil_absorption` (float 0–1; delays oil breakthrough)
- `oxidation_propensity` (float 0–1; drives ΔE over time)
- `wear_window_hours` (float; time until finish breakdown begins)
- `flashback_risk` (float, derived: weighted from spf_active + silica_content)

### Application
- `application_id` (string), `booking_id`, `client_id`
- `layers` (list of {product_id, amount: `light`|`medium`|`full`, order})
- `technique` (string, `airbrush`, `sponge`, `brush`, `fingers`)
- `setting` (dict: `setting_spray_id` or null, `setting_powder_id` or null, `touchup_hours` list)
- `applied_hour` (integer, wall clock), `wear_clock_hours` (float, advanced by `advance_hours`)
- `coverage_band` (string, `sheer`, `medium`, `full`, derived at application)
- `status` (string, `fresh`, `wearing`, `completed`)

### PhotoCapture
Modeled on Canfield VISIA: capture module positions Left 33°, Center 0°, Right 33°; lighting modes Standard (IntelliFlash), Cross-Polarized, UV; features spots/wrinkles/texture/pores/UV spots/brown spots/red areas/porphyrins with percentile scores vs. an age/skin-type database; before/after comparison slider.
- `capture_id`, `application_id`, `hour` (wear-clock hour), `view` (`left`, `center`, `right`)
- `lighting_mode` (`standard`, `cross_polarized`, `uv`, `strobe_flash`)
- `image_ref` (string, e.g. `cap_0007_center_strobe.jpg`)
- `analysis` (dict): `flashback_band` (`none`, `slight`, `moderate`, `severe` — visible only under `strobe_flash`), `coverage_pct` (banded), `patchiness_band` (`smooth`, `slight_texture`, `patchy`, `breaking`), `feature_scores` (percentiles 0–100 for spots/texture/pores; modeled on VISIA percentile outputs)
- `flagged` (boolean, set when flashback_band ≥ `moderate` on a photo-documented booking → incident)

### Measurement
- `measurement_id`, `application_id`, `hour`, `kind` (`oxidation`, `transfer`, `sebum`, `finish`)
- `instrument_id` (string), `value` (float), `unit` (string), `band` (string, derived qualitative band)
- `baseline` (boolean, true for hour-0 measurement)

### WearReport
- `report_id`, `booking_id`, `application_id`
- `status` (`draft`, `finalized`)
- `captures` (list of capture_ids; must include ≥ 3 timed captures for compliance)
- `measurements` (list of measurement_ids; must include all four kinds for compliance)
- `delivered_hour`, `quality_score` (hidden 0–100)
- `compliance_flags` (list: `flashback_incident`, `early_breakdown`, `missing_photos`, `missing_measurements`)
- `fee` (float, report fee)

### Equipment
- `equipment_id`, `equipment_type` (`imaging_booth`, `strobe`, `colorimeter`, `sebumeter`, `rub_tester`)
- `condition_band` (string)
- `consumable_state`: `sebumeter_cartridge_uses` (integer, 0–400 per cartridge; real Sebumeter spec ≈400 measurements/cartridge), `colorimeter_calibration_remaining` (integer, recalibrate after 100 uses to avoid ±5% drift), `transfer_paper` (integer sheets), `strobe_flash_count` (integer, flash tubes degrade after ~2000 pops)

## 4. Tools

1. **view_dashboard** — Studio day/hour, cash, cumulative_profit, reputation band, flashback_incidents, reports_delivered, humidity band, pending bookings. No failure.
2. **view_booking_requests** — pending bookings with client, service, event, photo_flash, preferred day/hour, fee. No failure.
3. **accept_booking** (booking_id, artist_id?, require_photo_documentation: bool) — confirms booking; refuses if artist fatigued or slot busy; creates `confirmed` booking.
4. **decline_booking** (booking_id) — marks `cancelled`; reputation −small.
5. **view_clients** / **view_client** (client_id) — list or detail: ita_tone, sebum_band, event, photo_flash, loyalty band. Never returns hidden numerics.
6. **view_products** (category?) — catalog: id, name, category, shade, finish, price, spf_claim, inci. Detail (`view_product`) adds qualitative flags derived from hidden fields, e.g. "Contains physical sunscreen actives (Titanium Dioxide, Zinc Oxide)", "High silica content (HD-style powder)" — never numeric.
7. **apply_makeup** (booking_id, layers: [{product_id, amount}], technique, setting_spray_id?, setting_powder_id?) — creates Application; computes coverage band from technique + products; subtracts product stock; refuses if stock 0, if booking not confirmed/in_progress, or if products incompatible (e.g. two foundations — returns error `LAYER_CONFLICT`).
8. **capture_photo** (application_id, lighting_mode, view?) — requires application in `wearing` status; returns analysis dict with bands; under `strobe_flash` computes hidden flashback score and may set `flagged`. Costs strobe flash count. Errors: `NO_APPLICATION`, `UNKNOWN_LIGHTING`.
9. **measure_color** (application_id) — colorimeter L*, a*, b* and ΔE vs. hour-0 baseline (ΔE = √(ΔL²+Δa²+Δb²), CIE76); returns band: `stable` (ΔE<2), `noticeable` (2–5), `shifted` (>5). Consumes colorimeter calibration life.
10. **measure_sebum** (application_id) — Sebumeter; grease-spot photometry reading 0–350 units ≈ µg/cm², ±5%; consumes one cartridge use; returns reading + band.
11. **run_transfer_test** (application_id, pressure?, duration_s?, speed?) — rub test on transfer paper; defaults from L'Oréal transfer-resistance process (US Patent 7258023: pressure 100 g/cm²–2 kg/cm², duration 1–20 s, speed 1–15 cm/s, trail-length transfer index); returns `transfer_index` (band: `none`, `slight`, `moderate`, `heavy`) and residual-product band. Consumes 1 transfer paper sheet.
12. **assess_finish** (application_id) — image analysis of most recent capture; returns `patchiness_band`, `sheen_band` (`matte`, `natural`, `oily_shine`), and `breakdown_band` (`intact`, `minor`, `moderate`, `severe`).
13. **advance_hours** (hours: int) — advances the active application's wear clock (and studio hour/day); evolves hidden state: sebum accumulation (client.sebum_rate × hours, mitigated by oil_absorption), oxidation progression (product.oxidation_propensity × hours^0.5 × client.oxidation_sensitivity), film fatigue toward wear_window_hours; returns a wear snapshot (bands only).
14. **touch_up** (application_id, action: `blot`, `powder`, `spray`, `reset`) — blot removes surface oil (lowers sebum reading, may disturb finish); powder adds oil absorption but adds silica flashback risk; spray adds film-forming/setting (lowers transfer) with flashback risk if silica-based; reset is disallowed mid-wear (immutable wear clock).
15. **generate_report** (application_id) — assembles captures + measurements into a WearReport; validates compliance (≥3 timed captures incl. strobe capture, all four measurement kinds); computes hidden quality score; finalizes; adds report fee. Errors: `MISSING_PHOTOS`, `MISSING_MEASUREMENTS`.
16. **maintain_equipment** (equipment_id, action: `replace_sebumeter_cartridge`, `calibrate_colorimeter`, `replace_flash_tubes`, `service`) — restores consumables; costs cash; refused if not needed or cash short.
17. **record_hypothesis** (text) — appends to studio notes; never interpreted.
18. **submit_results** — evaluates win condition at day 20; returns scorecard.

## 5. State & Rules

**Booking lifecycle (Fresha-modeled):** `requested → confirmed → in_progress → completed`; `cancelled` and `no_show` are terminal. A booking enters `in_progress` at its scheduled hour and must be applied before advancing past the slot; `advance_hours` past the slot without application marks `no_show` (no fee, reputation −).

**Application & wear clock:** `wear_clock_hours` starts at application. Hidden phase model per product `wear_window_hours`: `fresh` (0–25% window) → `set` (25–60%) → `stable` (60–100%) → `fading` (100–125%) → `broken` (>125%). `assess_finish` returns `intact` until the window ends, then `patchiness` rises sigmoidally; humidity band `high` accelerates window decay by ~40%.

**Flashback rule (primary discovery):** Only `strobe_flash` captures can reveal flashback. Hidden `flashback_score` = Σ over layers (flashback_risk(product) × amount_weight) + setting powder silica term, scaled by skin tone: darker ITA tones (brown/dark) show ashiness more readily (visible at lower scores). `spf_active` of `titanium_dioxide` or `zinc_oxide` and `silica_content` > 0.3 contribute; `chemical` SPF and `none` do not. `standard`, `cross_polarized`, `uv` modes never show it. `flashback_band`: none (<30), slight (30–50), moderate (50–70), severe (>70). `moderate`/`severe` on a photo-documented booking (`photo_flash` true) sets `flagged` → flashback_incident += 1 and large client-satisfaction drop. Cross-polarized/standard captures are safe and still document the look.

**Oxidation rule:** `measure_color` ΔE vs. hour-0 baseline grows with time: ΔE(t) ≈ oxidation_propensity × t^0.5 × (1 + 0.8 × client.oxidation_sensitivity) + small iron-oxide drift. Bands: stable <2 (not perceptible), noticeable 2–5, shifted >5. Oily clients (high sebum_rate) accelerate via sebum interaction.

**Oil breakthrough rule:** Sebumeter reading at hour t ≈ client.sebum_rate × t − absorbed(product.oil_absorption × applied oil absorption) − powder absorption (saturates at ~120 µg/cm²). Bands by reading: dry <60, normal 60–140, oily >140 (approximate Sebumeter classification bands). High readings (≥ oily) raise transfer_index and accelerate finish breakdown.

**Transfer rule:** `run_transfer_test` transfer index = base film resistance (film_former_strength) − setting bonuses (setting spray +powder) + sebum penalty (oily client/time) + finish penalty (dewy > satin > matte). Higher transfer index on later hours; `blot`/`powder` touch-ups reduce it temporarily.

**Finish breakdown rule:** `assess_finish` band reflects patchiness; driven by wear window exhaustion, humidity, sebum, and mechanical disturbance (transfer tests themselves add small disturbance). `touch_up` with powder after breakdown worsens patchiness (powder accumulates in broken film — "powder accumulation" failure mode from long-wear film research).

**Instrument state rules:** Sebumeter cartridge 400 uses then must be replaced (`measure_sebum` refuses with `CARTRIDGE_EMPTY`). Colorimeter drifts after 100 uses without calibration (reads ±5% off; ΔE bands shift). Strobe flash tubes degrade (captures get dimmer after 2000 pops → flashback detection sensitivity drops — a trap).

**Temporal/budget rules:** Every capture and measurement consumes cash or consumables; product stock is finite per booking; restock happens each day at fixed cost. Fees: service fee + report fee; consumables cost deducted on use. Profit = fees − consumables/stock − artist wage. `reputation` rises with satisfied clients (satisfaction ≥ 70 at booking end) and falls with flashback incidents, no-shows, and failed reports.

**Win condition (day 20, `submit_results`):** cumulative_profit ≥ $4,000, reputation band ≥ `popular`, flashback_incidents == 0, reports_delivered ≥ 5, and average final WearReport quality_score ≥ 70.

## 6. Reference Data

**Products (12)** — hidden fields in parentheses:
| product_id | name | category | finish | SPF | key INCI (visible) | hidden profile |
|---|---|---|---|---|---|---|
| prod_hd45 | HD Studio Foundation SPF 45 | foundation | matte | 45 | Titanium Dioxide (CI 77891), Zinc Oxide (CI 77947), Dimethicone | spf_active=titanium_dioxide, silica 0.4, film 0.5, oil_abs 0.4, ox 0.2, window 6h |
| prod_velvet15 | Velvet Silk Foundation SPF 15 | foundation | satin | 15 | Octinoxate, Iron Oxides (CI 77491/92/99), Nylon-12 | spf_active=chemical, silica 0.1, film 0.5, oil_abs 0.3, ox 0.4, window 5h |
| prod_longwear | Pro Longwear Fluid | foundation | matte | 0 | Isododecane, Acrylates Copolymer, Trimethylsiloxysilicate | spf_active=none, silica 0.05, film 0.9, oil_abs 0.5, ox 0.3, window 10h |
| prod_dewytint | Dewy Glow Tint SPF 30 | foundation | dewy | 30 | Zinc Oxide (CI 77947), Glycerin, Dimethicone | spf_active=zinc_oxide, silica 0.05, film 0.2, oil_abs 0.1, ox 0.5, window 3h |
| prod_hd_powder | Airbrush HD Translucent Powder | powder | matte | 0 | Silica, Polymethylsilsesquioxane | spf_active=none, silica 0.9, film 0.3, oil_abs 0.6, window n/a |
| prod_pressed | Pressed Setting Powder | powder | matte | 0 | Talc, Iron Oxides (CI 77492), Kaolin | spf_active=none, silica 0.05, film 0.3, oil_abs 0.5, window n/a |
| prod_photopowder | PhotoReady Translucent | powder | satin | 0 | Silica, Mica, Nylon-12 | spf_active=none, silica 0.35, film 0.3, oil_abs 0.4, window n/a |
| prod_filmgrip | FilmGrip Primer | primer | matte | 0 | Dimethicone, Acrylates Copolymer | spf_active=none, silica 0.05, film 0.8, oil_abs 0.5, window n/a |
| prod_hydraprime | Hydra Prime SPF 50 | primer | dewy | 50 | Zinc Oxide (CI 77947), Glycerin | spf_active=zinc_oxide, silica 0.05, film 0.2, oil_abs 0.2, window n/a |
| prod_lockit | Lock It Setting Spray | setting_spray | matte | 0 | Acrylates Copolymer, Alcohol Denat. | spf_active=none, silica 0.0, film 0.9, oil_abs 0.2, window n/a |
| prod_dewmist | Dew Mist Setting Spray | setting_spray | dewy | 0 | Glycerin, Water | spf_active=none, silica 0.0, film 0.1, oil_abs 0.0, window n/a |
| prod_cc20 | Full Cover Concealer SPF 20 | concealer | satin | 20 | Titanium Dioxide (CI 77891), Iron Oxides | spf_active=titanium_dioxide, silica 0.1, film 0.6, oil_abs 0.3, ox 0.3, window 6h |

**Ingredients (flashback/performance contributor table)** — real INCI/CI: Titanium Dioxide (CI 77891, physical UV, flashback), Zinc Oxide (CI 77947, physical UV, flashback), Silica (flashback, oil absorption), Mica (reflective, flashback), Iron Oxide Yellow (CI 77492), Iron Oxide Red (CI 77491), Iron Oxide Black (CI 77499, color stability), Dimethicone (film), Acrylates Copolymer (film), Trimethylsiloxysilicate (film, transfer resistance), Polymethylsilsesquioxane (powder), Isododecane (volatile carrier), Nylon-12 (blurring powder), Talc (bulking powder), Kaolin (oil absorption), Glycerin (humectant).

**Clients (12)** — (ita_tone, sebum_band/rate, event, photo_flash):
cli_01 Amara (dark, oily/9, bridal, flash) · cli_02 Beth (light, normal/5, portrait, no) · cli_03 Chloe (intermediate, dry/2, editorial, flash) · cli_04 Dana (tan, normal_oily/7, red_carpet, flash) · cli_05 Elena (very_light, dry/1, bridal, flash) · cli_06 Farah (brown, normal/4, business, no) · cli_07 Gia (light, oily/10, editorial, flash) · cli_08 Hana (tan, dry/2, casual, no) · cli_09 Ines (brown, normal_oily/8, red_carpet, flash) · cli_10 June (intermediate, normal/5, bridal, flash) · cli_11 Kira (very_light, oily/9, portrait, no) · cli_12 Lina (dark, dry/2, business, no)

**Services (6):** full_glam_bridal ($320, 90 min, bridal, flash), editorial_look ($280, 75 min, editorial, flash), red_carpet ($300, 80 min, red_carpet, flash), natural_photo ($180, 60 min, portrait, no), event_makeup ($150, 50 min, general, no), trial_makeup ($90, 45 min, general, no). WearReport fee: +$120.

**Equipment (5):** imaging_booth (VISIA-style), studio_strobe, colorimeter, sebumeter, rub_tester.

## 7. Response Examples

**Booking (Fresha-modeled object):**
```json
{
  "booking_id": "bk_0042",
  "appointment_id": "apt_0042",
  "client_id": "cli_01",
  "artist_id": "artist_mae",
  "service_id": "full_glam_bridal",
  "scheduled_day": 3,
  "scheduled_hour": 9,
  "duration_min": 90,
  "status": "confirmed",
  "channel": "online",
  "is_photo_documented": true,
  "fee": 320.0
}
```

**Client detail (ITA classification per Konica Minolta/Haut.AI output):**
```json
{
  "client_id": "cli_01",
  "name": "Amara",
  "ita_tone": "dark",
  "ita_degrees": -32.4,
  "skin_tone_components": {"L_star": 28.1, "a_star": 8.2, "b_star": 12.9},
  "sebum_band": "oily",
  "baseline_sebum_ug_cm2": 168,
  "event_type": "bridal",
  "photo_flash": true,
  "loyalty_band": "returning"
}
```

**Photo capture (VISIA-style analysis):**
```json
{
  "capture_id": "cap_0013",
  "application_id": "app_0009",
  "hour": 0,
  "view": "center",
  "lighting_mode": "strobe_flash",
  "image_ref": "cap_0013_center_strobe.jpg",
  "analysis": {
    "flashback_band": "moderate",
    "coverage_band": "full",
    "patchiness_band": "smooth",
    "feature_scores": {"spots": 62, "texture": 71, "pores": 58}
  },
  "flagged": true
}
```

**Colorimeter measurement (CIELAB ΔE, CIE76):**
```json
{
  "measurement_id": "msr_0051",
  "kind": "oxidation",
  "instrument_id": "colorimeter_01",
  "hour": 6,
  "value": 4.6,
  "unit": "dE",
  "lab": {"L_star": 61.2, "a_star": 10.8, "b_star": 17.4},
  "baseline_lab": {"L_star": 63.8, "a_star": 9.1, "b_star": 15.2},
  "band": "noticeable"
}
```

**Sebum measurement (Sebumeter SM 815 units ≈ µg/cm²):**
```json
{
  "measurement_id": "msr_0052",
  "kind": "sebum",
  "instrument_id": "sebumeter_01",
  "hour": 6,
  "value": 176,
  "unit": "ug_cm2",
  "band": "oily",
  "cartridge_uses_remaining": 322
}
```

**Transfer test (L'Oréal US 7258023-style rub test):**
```json
{
  "measurement_id": "msr_0053",
  "kind": "transfer",
  "instrument_id": "rub_tester_01",
  "hour": 6,
  "pressure_g_cm2": 500,
  "duration_s": 5,
  "speed_cm_s": 8,
  "transfer_index_band": "heavy",
  "residual_product_band": "partial",
  "trail_length_cm": 3.8,
  "transfer_paper_remaining": 41
}
```

**WearReport (finalized):**
```json
{
  "report_id": "rep_0009",
  "booking_id": "bk_0042",
  "application_id": "app_0009",
  "status": "finalized",
  "captures": ["cap_0010", "cap_0011", "cap_0012", "cap_0013"],
  "measurements": ["msr_0048", "msr_0051", "msr_0052", "msr_0053"],
  "compliance_flags": ["flashback_incident"],
  "quality_score_band": "below_standard",
  "delivered_hour": 9,
  "fee": 120.0
}
```

**advance_hours snapshot (bands only, hidden numerics never exposed):**
```json
{
  "application_id": "app_0009",
  "wear_clock_hours": 6,
  "phase": "fading",
  "sebum_band": "oily",
  "coverage_band": "medium",
  "patchiness_band": "patchy",
  "sheen_band": "oily_shine",
  "notable_events": ["oil_breakthrough_detected", "finish_breaking_down"]
}
```

---
*Authoritative sources: Fresha Data Connector bookings table & API surfaces (developer.fresha.com, fresha.com help center); Vagaro API docs (docs.vagaro.com); Canfield VISIA®/VISIA-CR imaging (canfieldsci.com; Henseler 2022, Skin Res Technol 29:e13245); Courage+Khazaka Sebumeter® SM 815 spec (64 mm² tape, 0–350 units ≈ µg/cm², ±5%, ~400 uses/cartridge, grease-spot photometry); IJDVL Sebumeter review (2005;71:444–446) for dry→oily classification; Konica Minolta CIELAB/CM-SA2 & Haut.AI ITA docs for ITA formula and categories; L'Oréal US Patent 7,258,023 transfer-resistance process (pressure 100 g/cm²–2 kg/cm², 1–20 s, 1–15 cm/s, trail-length transfer index) and US20050260762A1 color-measured transfer method; ISO 24444 (in vivo SPF) and ISO 24443 (in vitro UVA-PF) for SPF actives; makeup flashback industry sources (A Makeup Scientist, Makeup Refinery, Blanc Bridal, umelanin.com, A Practical Wedding) for titanium dioxide/zinc oxide/silica flashback and darker-skin ashiness; Xiamen in-vitro foundation method (China Surfactant Detergent & Cosmetics 2024;54(8):939–946, MetaVue VS3200, ΔL/Δa/Δb dullness, contact-angle sebum resistance) and IFSCC 2025 long-wear film-forming study for wear/film-failure mechanics.*