## 1. Direction

**MenuBoard** — Bellwether Kitchen's menu editor's published-menu desk for the Haywood Table supper club's Friday 24 July 2026 dinner: numbered, immutable menu versions carrying dish lines with allergen codes and a USD per-head price, plus the recipe ingredients and steps a host may look up, answering public menu reads for a case that pins one exact version. It fills the gap left by ClubRoster (who is coming and what they may spend) and by the dining-guide index (opinions about the merchant): nothing in the existing set owns *what the kitchen is actually serving and at what published price*, and nothing lets a host cite that content by version so a later revision cannot silently change the amount owed.

## 2. Overview

One signed-in operator, Bellwether Kitchen's menu editor, works a single menu: the Friday family-style menu for the 24 July 2026 dinner at 743 Haywood Road, West Asheville. Two connected workflows: (a) **publish a numbered menu version** — stage a draft, write dish lines with allergen codes, set the USD per-head price and the Friday service availability, then publish it immutably so a pinned reference resolves to frozen content; (b) **answer a host's lookup** — read the published version by reference (dish lines, allergen codes, USD 38 per head) and read one dish line's recipe ingredients and ordered steps (the vegetarian main and its gluten-free variant). Corrections run as a new numbered version that supersedes the old one; a wrong published version is withdrawn with a coded reason and stays readable, and readers holding it must re-pin a replacement.

**Sources relied on** (no live web access this run; these are cited from published documentation rather than re-verified): schema.org's `Menu`/`MenuSection`/`MenuItem`/`RestrictedDiet` and `Recipe`/`HowToStep` vocabularies for the public menu-and-recipe read shape; Square's Catalog API documentation for catalog-object versioning (`version` as a monotonic int64, `is_deleted` soft delete, `SearchCatalogObjects`'s `catalog_version` read, required `idempotency_key` on writes, `CatalogAvailabilityPeriod` day-of-week/local-time windows) and for money as an integer minor-unit `amount` plus ISO-4217 `currency`; the US FDA's Food Allergen Labeling and Consumer Protection Act as amended by the FASTER Act (nine major food allergens) for allergen-code semantics and its limits. **These are three distinct sources used for three distinct roles, not one vendor's API**; MenuBoard is a local simulator that borrows their semantics and must not be described as reproducing any of them.

**Scope exclusions (explicit):** MenuBoard takes no reservations, no prepaid packages, no delivery orders, no payments, no member records, no per-party totals, no delivery fees and no budget-cap comparisons. Table availability and the 19:00 seating are TableBook's; package price and voucher terms are PackageDesk's; item lines, address, time estimate, amount owed, substitutions and order status are DeliveryDesk's; ratings, neighbourhood and delivery coverage are MerchantIndex's.

## 3. Entities

**Menu** (stable identity). `menu_reference`; merchant = Bellwether Kitchen, 743 Haywood Road, West Asheville, Asheville, North Carolina, USA (fixed, single-operator); `title` (the brief fixes only its character: a *Friday family-style* menu — exact wording is a local choice); `service_style` = family_style; lifecycle status. Additional menus (other service periods) are possible but out of scope; exactly one menu is in play.

**MenuVersion** (the citable unit; numbered, immutable once published). `menu_reference` + `version_number` (integer, ascending from 1) is the pair a host pins and every peer cites. Fields: `status`; `service_date` (`2026-07-24`); `availability` (day-of-week + local start/end time window in America/New_York, in the shape Square documents for catalog availability periods — a claim about when *this menu is served*, never about table availability); `price_per_head_usd` (decimal USD; the brief fixes version 1 at **USD 38 per head**); `currency` = USD; `change_note`; `published_at`, `published_by`; `supersedes_version_number`; `superseded_at`; `withdrawn_at`, `withdrawal_reason_code`; `source` (draft vs. copied-from-version). Published versions are frozen: their dish lines, allergen codes, price and recipes never change after publication.

**MenuSection** (optional course grouping inside a version; schema.org `MenuSection`). Ordered `section_code`/`title` — a local ordering device only.

**DishLine** (one dish inside one version; schema.org `MenuItem` analogue). `line_reference` (stable within the version, so a substitution can name the line); `section`; `dish_name`; `description`; `allergen_codes` — zero or more from the **closed** shared set `gluten | dairy | tree_nut`, declared as *contains* facts about the dish as written; `diet_tags` — zero or more from MenuBoard's own closed set (representatives: `vegetarian`, `gluten_free`; basis: schema.org `RestrictedDiet` values `VegetarianDiet`, `GlutenFreeDiet`), used to identify the vegetarian main and its gluten-free variant; `variant_of_line_reference` (the gluten-free variant points at the vegetarian main); `per_head_price_usd` **only if** Draft needs dish-level pricing (see §5 gap). Dish names, dish count and which dishes carry which codes are **not** fixed by the brief and are Draft's fixture choices; the fixed constraints are: the version must contain a vegetarian main and a gluten-free variant of it with recipes, and — because the alternate path has the vegetarian main replaced by "a dish carrying the gluten and dairy allergen codes at USD 3 per head more" — the pinned version should also contain a dish carrying exactly `gluten` + `dairy` so the substitution can cite a line from the same version (see §5, unresolved).

**Recipe** (public-readable lookup content, bound to one dish line of one version; schema.org `Recipe`). `recipe_reference`; binding (`menu_reference`, `version_number`, `line_reference`); `ingredients` — ordered array of text lines (`recipeIngredient`); `steps` — ordered array of step objects each with a sequence number and text (`recipeInstructions` → `HowToStep.text`); optional `yield` (`recipeYield`), `prep_time`/`cook_time` as ISO-8601 durations, `notes`. Because the recipe lives inside the version snapshot, a recipe correction is a new version, not an edit.

**MenuVersionEvent** (append-only audit). Publication, supersession, withdrawal, draft creation/discard, each with instant, actor and reason — readback only.

Ownership: MenuBoard owns Menu, MenuVersion, MenuSection, DishLine, Recipe and their events. It holds no roster, member, dietary-requirement, table, package, order, payment or review record.

## 4. Tools

Source endpoints are **not** reproduced; Square Catalog's operations (`UpsertCatalogObject`, `RetrieveCatalogObject`, `SearchCatalogObjects`, `DeleteCatalogObject` with `is_deleted`) inform the *semantics* only. Local names/signatures are Draft's.

**Reads (public-safe; the host's lookup path).**
- **Read the current published menu** for the merchant / service date: returns the published version reference (`menu_reference` + `version_number`), per-head USD price, availability window and every dish line with its allergen codes and diet tags. This is the read from which the coordinator copies the version reference onto the dinner case. A draft is never returned here.
- **Read one exact version by reference** — the pinned-version read that PackageDesk and DeliveryDesk price against; returns frozen content with publication stamps and, if not current, why (superseded by which number, or withdrawn with code). Unknown reference is an error, not an empty menu.
- **List version chain** for the menu (numbers, statuses, dates, change notes) so an editor sees that a newer version exists and a host can find a replacement.
- **Look up a recipe** by version + dish line (or by dish name within the pinned version): ingredients and ordered steps. Refuses when the line has no recipe and when the version does not exist.
- **Check a version's standing** — is this exact `menu_reference`+`version_number` still published and current, and if not, what replaced it? This is the recovery read downstream needs after a withdrawal; it is a standing answer, not a price quote.
- **Reference data read** — the closed catalogs and rules below.

**Writes (editor only).**
- **Open a draft version** (new menu's version 1, or the next number copied from the current published version) with a change note. At most one open draft per menu (local choice).
- **Edit the draft**: set header (title, service date, availability window, per-head USD price, change note); **add / update / remove a dish line** (name, section, description, allergen codes from the closed set, diet tags, variant link); **set or replace a recipe** on a draft dish line (ordered ingredients and ordered steps). All rejected once the version is published.
- **Discard the draft** — removes unpublished content only; a published version is never destroyed this way.
- **Publish the draft** — assigns the next version number, freezes content, stamps `published_at`, supersedes the previously published version (which stays readable), and makes the new version the one public reads return. Required at publish: at least one dish line, a positive per-head USD price, a service date and availability window, and an explicit allergen-code set on every line (an empty set must be recorded as *no codes declared*, not silently omitted). Publish is refused when the draft is empty/incomplete or when another version has already taken that number.
- **Withdraw a published version** with a coded reason (e.g. wrong price, wrong allergen declaration, dish discontinued, service cancelled). The version stays readable and non-current; no older version is silently restored. Withdrawing an already-withdrawn or superseded version is refused.
- **Reinstate** is *not* offered: a withdrawn version is replaced by publishing a new numbered version, so every peer reference keeps pointing at something that either stands or has a named replacement.

No reservation, package, order, payment, review or member tool exists here.

## 5. State & Rules

1. **Version numbering and immutability.** Versions are integers ascending from 1 per menu. Published content is frozen: price, dish lines, allergen codes, diet tags and recipes cannot be edited in place. The only correction path is a new numbered version that supersedes the old one (mirrors Square's catalog versioning where a change produces a new `version` for the object, and AnswerLibrary's immutable-published-version pattern already used in this catalogue).
2. **Pinned references.** A peer cites `menu_reference` + `version_number` (plus `line_reference` for a dish). A later revision never mutates that reference's content, which is the whole reason the coordinator copies the reference onto the case; downstream price and allergen judgments are judged against the pinned number, not the current menu.
3. **Withdrawal and stale pins.** Withdrawal is the only way to stop a wrong version being relied on; it sets `withdrawn_at` + `withdrawal_reason_code` and leaves the content readable. A withdrawn version is not current, and a pinned reference to it must surface through the standing read as non-current with the replacing version (if any). No automatic rollback to an earlier version (an older version may carry the same defect).
4. **Allergen semantics (source-grounded, consequential).** `allergen_codes` are the kitchen's **contains** declarations on the dish as written, drawn from the shared closed set `gluten | dairy | tree_nut`. Two cautions that must be enforced as wording/validation, not weakened: (a) an empty code set means *no code declared*, never "allergen-free" — FALCPA/FASTER Act labelling covers nine major allergens (milk, eggs, fish, crustacean shellfish, tree nuts, peanuts, wheat, soybeans, sesame) and does not cover gluten as such (wheat is the labelled allergen; barley and rye are not), and US restaurant menus are not FALCPA-labelled packaged food; (b) the codes carry no cross-contact ("may contain") claim and no safety verdict. MenuBoard therefore never answers "is this safe for member X".
5. **Two vocabularies, never merged.** ClubRoster's dietary requirement codes (`vegetarian`, `gluten_free`, `tree_nut_allergy`) belong to ClubRoster; MenuBoard's `allergen_codes` are its own, and its `diet_tags` are menu attributes. MenuBoard does not translate a requirement code into an allergen code, does not assert a dish satisfies a member's requirement, and does not accept ClubRoster codes as input. The comparison is SupperDesk's (visible in the alternate path, where the substitution's `gluten` + `dairy` codes are reported back and SupperDesk records the unresolved conflict against the pinned `gluten_free` members).
6. **Price rules.** MenuBoard publishes exactly one price per head in USD for the version (version 1: **USD 38.00**). It does not compute a party total (12 × 38 = 456 is a downstream computation), does not add a delivery fee (the USD 12 fee is DeliveryDesk's), does not compare against the USD 45 cap or the USD 540 party cap, and does not know the headcount. Money representation: Square documents `amount` as an integer in minor units plus an ISO-4217 `currency`; the brief's USD figures are decimals, so minor-unit integer storage is a **local representation choice for Draft**, not a source fact.
7. **Time.** All timestamps are America/New_York (EDT, UTC−4) rendered with offset; opening instant 2026-07-20T14:00:00Z (10:00 local). The 24 July service date and Friday availability window are legitimate future attributes. MenuBoard's availability window is a service claim; it must not be presented as table availability or as a promised delivery window.
8. **Opening state (fixed).** At 10:00 local on Monday 20 July 2026 the Friday family-style menu exists as **version 1, published, USD 38.00 per head**, service date 2026-07-24, with dish lines carrying allergen codes and with recipes on the vegetarian main and its gluten-free variant. No draft is open unless Draft chooses to seed one (an unsent draft is legitimate). Nothing else in the supper-club workflow has happened: no table, no package acceptance, no delivery order, no review.
9. **Refusals and recovery.** Refuse: editing or removing content of a published version; publishing an incomplete draft or a non-positive price; withdrawing a non-current version twice; returning drafts on public reads; recipe lookups against an unknown version or a line without a recipe; allergen codes outside the closed set. Recovery from a wrong publication is always *new version + withdraw the wrong one*, and from a wrong draft is *edit or discard*.

**Gaps left to Draft (unresolved).** (i) Dish names, count, course structure and which line is the "vegetarian main" are unnamed in the brief — fixture choices. (ii) Whether MenuBoard publishes a **per-dish** per-head price so DeliveryDesk's "+USD 3 per head more" substitution delta is derivable from the pinned version, or whether that delta is purely DeliveryDesk's own pricing, is not fixed; recommendation: keep the version's authoritative price at per-head menu level and let DeliveryDesk own the delta, while ensuring the pinned version contains a dish line carrying `gluten` + `dairy` that the substitution can cite. (iii) Whether a dish marked unavailable at service time is a menu-version concern or DeliveryDesk's substitution record: the brief assigns substitution to DeliveryDesk, so a dish-level availability flag inside the version should be treated as advisory only. (iv) Local status catalog and withdrawal reason codes, idempotency behaviour, ID allocation and response envelopes are Draft's.

## 6. Reference Data

Needed by every write (validation) and by every public read (interpretation):

| Catalog | Entries (representative, closed) | Used by |
|---|---|---|
| `allergen_codes` (fixed by the shared brief) | `gluten`, `dairy`, `tree_nut` | dish-line writes and all reads; the substitution path reports `gluten`+`dairy` |
| `diet_tags` (MenuBoard-local; basis schema.org `RestrictedDiet`) | `vegetarian`, `gluten_free` | naming the vegetarian main and its gluten-free variant |
| version `status` (local) | `draft`, `published`, `superseded`, `withdrawn` | publish/withdraw transitions and the standing read |
| `withdrawal_reason_code` (local) | `incorrect_price`, `incorrect_allergen_declaration`, `dish_discontinued`, `service_cancelled` | withdrawal only |
| `service_style` (local) | `family_style` | version header |
| Units | USD; price expressed per head; time America/New_York (EDT) | price and availability fields |

Prerequisite data: the merchant record (Bellwether Kitchen, 743 Haywood Road, West Asheville — MenuBoard does not own its rating, neighbourhood or 5 km delivery coverage) and the seeded published version 1 above. ClubRoster's roster version, requirement counts, member ceilings and the USD 45 cap are **peer-owned inputs the coordinator supplies to SupperDesk** — MenuBoard must not seed, copy or validate them. Draft should not build a member or restaurant catalog here.

## 7. Response Examples

Source shapes I am confident about, kept minimal; local JSON is Draft's.

schema.org `Recipe` (JSON-LD, documented property names — this is the vocabulary MenuBoard's recipe read mirrors, not a vendor endpoint):

```json
{
  "@context": "https://schema.org",
  "@type": "Recipe",
  "name": "<dish name>",
  "recipeYield": "12",
  "recipeIngredient": ["<ingredient line 1>", "<ingredient line 2>"],
  "recipeInstructions": [
    {"@type": "HowToStep", "position": 1, "text": "<step 1>"},
    {"@type": "HowToStep", "position": 2, "text": "<step 2>"}
  ],
  "suitableForDiet": "https://schema.org/VegetarianDiet"
}
```
Consequential documented detail: `recipeIngredient` is a list of plain-text lines (no structured quantities are required by the vocabulary) and `recipeInstructions` may be `HowToStep` objects with `position`/`text`; `suitableForDiet` takes `RestrictedDiet` values such as `VegetarianDiet` and `GlutenFreeDiet`. These map to `ingredients[]`, `steps[]` and `diet_tags[]` above; nothing in schema.org supplies versioning, so the version binding is a local adaptation.

Square Catalog money and versioning (documented field names, illustrative values):

```json
{"object": {"id": "<catalog object id>", "type": "ITEM", "version": 1690000000000,
            "is_deleted": false,
            "item_data": {"name": "<item name>",
                          "variations": [{"item_variation_data":
                            {"price_money": {"amount": 3800, "currency": "USD"}}}]}}}
```
Documented behaviour relied on: `version` is a monotonically increasing int64 regenerated on every write; `is_deleted` is a soft delete that keeps the object readable; `SearchCatalogObjects` can be scoped to a `catalog_version` to read a historical state; write calls require an `idempotency_key`. Mapping `amount: 3800` to "USD 38.00 per head" and treating it as a *per-head* price is a **simulation adaptation** — Square has no per-head price concept.

**Unverified:** I could not re-check the live Square or schema.org pages in this run, and I make no claim about Square's restaurant-specific allergen/dietary fields (`food_and_beverage_details`) beyond their existence. No source response envelope for a "menu version publish" operation was verified; MenuBoard's version, dish-line, recipe, list and error JSON, its pagination and its refusal shapes are left to Draft, with the business fields and consequences fixed in §3–§5.