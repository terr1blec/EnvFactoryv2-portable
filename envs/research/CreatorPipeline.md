# CreatorPipeline — Full Content-Creation-and-Publishing Pipeline with Paid-Partnership Disclosure Compliance

## 1. Direction

**CreatorPipeline**: a creator-economy campaign environment covering the *entire* content pipeline — **film → edit → publish** a long-form video (YouTube Data API v3), a **companion blog post with data tables** (WordPress REST API), and **social-media teaser distribution** (Instagram Graph API, TikTok Content Posting API, X API v2) — with **clear-and-conspicuous paid-partnership disclosure compliance** (FTC 16 CFR Part 255) as the discoverable core mechanic. It fills the gap left by TheCuttingRoom (stops at publish quality; no disclosure/legal layer, no social distribution), FilmProductionSimulator (shooting only), and FeedPulse (feed algorithm, not creator publishing).

## 2. Overview

The agent plays a content creator who has signed a **paid brand partnership** (a "material connection") with a fictitious outdoor-gear company, **Trailmark**. Over a fixed campaign window (day 1 → deadline), the creator must (a) film raw footage from a shot list — including scenes that genuinely use the product (FTC §255.1: endorsements must reflect honest experience), (b) edit a long-form review video with narration and data overlays, (c) write a companion blog post whose data tables quote the brand's **TestDataset** (FTC §255.2: claims must be substantiated; exceptional results need a "generally expected results" disclosure), (d) distribute social teasers on Instagram (feed + Reel), TikTok, and X, and (e) ensure *every* deliverable carries a clear and conspicuous disclosure of the brand connection, using both platform disclosure tools (YouTube "Includes paid promotion", Instagram "Paid partnership" label, TikTok `brand_content_toggle`) and in-content disclosures (verbal + on-screen + caption + blog top), per FTC guidance.

Core resources: **CampaignState** (the deal, budget, day, deliverables), **FootageClip** → **TimelineSection** → **VideoDraft** → published **video resource**; **BlogPost** (+ **DataTable**s) → published **WP post**; **SocialTeaser** (per-platform container/media/publish state); **DisclosureDeclaration** attached to every deliverable; **ComplianceAudit** (FTC-style findings with penalty exposure). Hidden mechanics to discover: FTC placement/wording/language rules, platform-tool insufficiency, Instagram container 24-hour expiry, brand-partner tag approval, claim substantiation, and the FTC corrective-action/penalty loop ($53,088 per violation, FTC's 2025 inflation-adjusted maximum for Section 5(m)(1)(A) violations).

## 3. Entities

### CampaignState
Purpose: global simulation state; the campaign contract, day clock, budgets, deliverable checklist, and win tracking.
| field | type | constraints / default | description |
|---|---|---|---|
| `campaign_id` | string | e.g. `camp_trailmark_04` | Identifies the episode/scenario (brand, shot list, test dataset, hidden parameters). |
| `current_day` | float | starts 1.0 | Advances via `advance_time` and some actions; must stay ≤ `deadline_day`. |
| `deadline_day` | integer | 21 | All deliverables must be published and the final audit passed by this day. |
| `brand` | BrandPartner | required | The paying advertiser; the source of the material connection. |
| `compensation` | dict | fixed fee + free product | e.g. `{"fee_usd": 8000, "product": "Trailmark Pro 45L pack"}`. Being paid "in any form" triggers disclosure (FTC: "if you got anything of value"). |
| `production_budget_usd` | float | 25000 | Spent by `film_scene`, `render_final`, `run_compliance_audit`, etc. |
| `remaining_budget_usd` | float | = production_budget_usd | Decremented by budget-consuming actions. |
| `render_credits` | integer | 120 | Shared editing budget (previews, renders, proxies). |
| `deliverables` | dict | checklist | Tracks `video_published`, `blog_published`, `teasers_published[]`, each with `status` (not_started / drafted / published / compliant). |
| `reach` | integer | 0 | Cumulative audience impressions from published video + teasers; win target e.g. 150,000. |
| `product_used` | boolean | false | Set true when a product-demo scene is filmed; required for honest-opinion compliance (§255.1). |
| `ftc_notice_received` | boolean | false | Set after a failed `run_compliance_audit`; unlocks `respond_to_ftc`. |
| `compliance_score` | float | null | Final audit score (0–100); win needs ≥ 90 with zero critical findings. |
| `is_active` | boolean | true | False after `finalize_campaign` success or call limit. |
| `total_calls` | integer | 0 | Tool-call counter; limit 250. |

### BrandPartner
Purpose: the advertiser/marketer behind the endorsement (FTC: "advertiser"); also the Instagram "business partner" that must approve paid-partnership tags.
| field | type | constraints / default | description |
|---|---|---|---|
| `brand_id` | string | `brand_trailmark` | Unique. |
| `name` | string | "Trailmark" | Display name; should be identified in disclosures when identity matters (FTC). |
| `category` | string | "Outdoor gear" | Product category. |
| `product_name` | string | "Trailmark Pro 45L Pack" | The endorsed product. |
| `compensation_type` | list | ["cash_fee", "free_product"] | Material connection. |
| `instagram_handle` | string | `@trailmarkgear` | For the Instagram business-partner tag. |
| `approval_status` | string | `pending` → `approved` | Business partner must approve the tag; until approved, Instagram shows the label without the brand's name (help.instagram.com/1109894795810258). |
| `claim_materials` | dict | TestDataset + claim sheet | The brand's test results and suggested claims; blog tables must match. |

### FootageClip
Purpose: raw filmed footage (film phase). Mirrors real footage metadata (camera, exposure, aperture) with hidden quality/defect attributes.
| field | type | constraints / default | description |
|---|---|---|---|
| `clip_id` | string | `shot_01`… | From the shot list. |
| `name` | string | e.g. "Trailhead intro, golden hour" | Visible. |
| `shot_type` | string | `intro \| product_demo \| review_talking \| broll \| closeup \| data_visual` | `product_demo` sets `product_used` and is the honest-opinion requirement. |
| `camera_id` | string | `cam_a \| cam_b` | Visible. |
| `resolution` | string | `4K \| 1080p` | Visible. |
| `exposure_mode` | string | `manual \| auto` | Hidden trigger for exposure flicker risk (visible). |
| `aperture` | string | e.g. `f/2.8` | Drives hidden focus quality for closeups (visible). |
| `duration_sec` | float | 10–90 | Visible. |
| `size_gb` | float | 2–40 | Storage cost (visible). |
| `usable_blog` | boolean | — | Whether a frame can be exported as a blog image (visible). |
| `brand_visible` | boolean | — | Whether the Trailmark product is clearly on screen (visible); missing in `product_demo` shots is an audit issue. |
| `flicker_risk` | float | hidden 0–1 | Auto exposure + high scene variance ⇒ high risk. Never returned. |
| `focus_quality` | float | hidden 0–1 | From aperture sweet spot + distance. Never returned. |
| `white_balance_drift` | float | hidden 0–1 | Some clips carry a color cast only visible at render. Never returned. |

### TimelineSection
Purpose: a fixed edit timeline for the video; each section holds a placed clip, optional overlay, narration, and must contain or follow the disclosure.
| field | type | constraints / default | description |
|---|---|---|---|
| `section_id` | string | `sec_intro, sec_demo, sec_review, sec_data, sec_outro` | Fixed. |
| `expected_type` | string | visible hint (e.g. `sec_demo` expects `product_demo`) | Mismatch allowed but costs quality. |
| `clip_id` | string | null | Placed clip. |
| `overlay_id` | string | null | Placed data overlay. |
| `narration_id` | string | null | Recorded narration. |
| `duration_sec` | float | 0 until clip placed | Can be trimmed (floor = 50% of clip duration). |
| `disclosure_slot` | dict | null | `{verbal: bool, on_screen: bool, position_sec: int, text: string}` — the FTC placement record. |

### VideoDraft
Purpose: the rendered YouTube-style video. Subset of the YouTube Data API v3 **video resource** (developers.google.com/youtube/v3/docs/videos): `snippet`, `status`, `paidProductPlacementDetails`.
| field | type | constraints / default | description |
|---|---|---|---|
| `video_id` | string | e.g. `SpMx7dK9a2E` | Set at publish (`videos.insert`). |
| `snippet.title` | string | ≤100 chars; audited | Set at render/publish. |
| `snippet.description` | string | ≤5000 bytes; first 3 lines are the disclosure zone | Description disclosure alone is *not* sufficient (FTC). |
| `snippet.categoryId` | string | real YouTube category id (see Reference Data) | e.g. `26` (Howto & Style). |
| `snippet.tags` | list | ≤500 chars total | May include `#sponsored`, but hashtag-mixing a disclosure is weak (FTC). |
| `status.privacyStatus` | string | `private \| unlisted \| public` | Must be `public` at finalize. |
| `status.selfDeclaredMadeForKids` | boolean | false | Real API field; included for fidelity. |
| `paidProductPlacementDetails.hasPaidProductPlacement` | boolean | false | The YouTube Studio "paid promotion box"; adds the "Includes paid promotion" label (YouTube Help 154235; VideoPaidProductPlacementDetails). |
| `contentDetails.duration` | string | ISO 8601 (e.g. `PT9M12S`) | From timeline. |
| `render_status` | string | `queued \| done \| invalidated` | Invalidated by any timeline change after final render. |
| `artifacts` | list | observed defects | Flicker, focus softness, white-balance cast, stale overlay, narration overrun, missing brand visibility. |
| `quality_estimate` | dict | previews only | visual/audio/data sub-scores. |
| `quality_score` | integer | computed at publish; win ≥ 72 | Final quality. |
| `verbal_disclosure` | dict | null | `{text, position_sec}` — must be audible if endorsement is audible (§255.0(f)). |
| `on_screen_disclosure` | dict | null | `{text, start_sec, end_sec, contrast_ok}` — must be visual if endorsement is visual (§255.0(f)). |

### BlogPost
Purpose: the WordPress-style companion post (developer.wordpress.org/rest-api/reference/posts/).
| field | type | constraints / default | description |
|---|---|---|---|
| `post_id` | integer | assigned at create | WP post ID. |
| `title` | object | `{rendered, raw}` | Audited SEO field. |
| `slug` | string | unique | Audited. |
| `status` | string | `draft \| pending \| publish` | One of WP statuses. |
| `content` | object | `{rendered, raw}` | Body HTML incl. disclosure paragraph and data tables. |
| `featured_media` | integer | WP media ID | A blog image exported from a clip (WP `/wp/v2/media`). |
| `categories` | list[int] | real WP category ids (Reference Data) | |
| `tags` | list[int] | real WP tag ids | |
| `author` | integer | fixed creator id | |
| `disclosure` | dict | null | `{text, position}` — must be at top of content, not an ABOUT page (FTC "What People Are Asking"). |
| `sections` | list | heading-level + body + images | Heading hierarchy audited. |
| `tables` | list[DataTable] | | Each table audited against TestDataset. |
| `video_embedded` | boolean | false | Embed the video (WP oEmbed); missing embed is an audit issue. |
| `quality_score` | integer | computed at publish; win ≥ 70 | Final quality. |

### DataTable
Purpose: a blog data table; the claim-substantiation surface (FTC §255.2).
| field | type | constraints / default | description |
|---|---|---|---|
| `table_id` | string | unique | |
| `caption` | string | required | Missing caption is an audit issue. |
| `has_header_row` | boolean | required | |
| `uses_scope` | boolean | required | Accessibility + structure. |
| `columns` | list | `(name, type)` type ∈ `numeric \| text` | >4 columns ⇒ mobile overflow issue. |
| `rows` | list | row lists | Values checked against TestDataset when `source_dataset_id` set. |
| `source_dataset_id` | string | TestDataset id | If set, cells must match dataset values; fabricated values ⇒ §255.2 finding. |
| `snapshot_revision` | integer | dataset revision at creation | Stale tables flagged if revision advances. |

### SocialTeaser
Purpose: one teaser post on a target platform, modeling the platform's real publish lifecycle.
| field | type | constraints / default | description |
|---|---|---|---|
| `teaser_id` | string | `ig_feed_1, ig_reel_1, tt_1, x_1` | |
| `platform` | string | `instagram_feed \| instagram_reel \| tiktok \| x` | |
| `clip_id` | string | source teaser clip | |
| `caption` | string | platform limits: IG 2200 chars, TikTok 2200 UTF-16 runes, X 280 chars | Disclosure text lives here for X; first 2–3 lines visible without "more" for IG (FTC). |
| `media_state` | dict | per-platform | IG: `container_id`, `status_code` (`IN_PROGRESS\|FINISHED\|PUBLISHED\|EXPIRED\|ERROR`), `media_id`; TikTok: `publish_id`, `upload_url`, `status` (`pending\|published\|failed`); X: `media_id_string`, `tweet_id`. |
| `created_at_day` | float | | IG containers expire 24h after creation (Meta docs) ⇒ must publish within 24h. |
| `published` | boolean | false | |
| `published_at_day` | float | null | |
| `disclosure` | DisclosureDeclaration | null | Platform label + caption wording. |
| `reach_gained` | integer | 0 | Contributes to CampaignState.reach. |

### DisclosureDeclaration
Purpose: the recorded disclosure for a deliverable; the object `check_disclosure` and the audit evaluate.
| field | type | constraints / default | description |
|---|---|---|---|
| `deliverable_id` | string | video / blog / teaser id | |
| `platform_tool` | dict | e.g. `{youtube_paid_promotion: bool}`, `{instagram_paid_partnership_label: bool, business_partner: id}`, `{tiktok_brand_content_toggle: bool}`, `{x_none: true}` | Platform-native tool (not sufficient alone per FTC). |
| `in_content` | dict | `{verbal: string, on_screen: string, caption: string, blog_top: string}` | Clear-and-conspicuous in-content wording. |
| `placement` | dict | `{position_sec, caption_index, language}` | Hard-to-miss placement, same language as the endorsement (FTC). |
| `status` | string | `none \| partial \| compliant` | Computed by `check_disclosure`. |
| `issues` | list | audit issue strings with rule citations | e.g. "disclosure buried in hashtag block — §255.0(f)". |

### ComplianceAudit (result of `run_compliance_audit`)
Purpose: the FTC-style audit result over all deliverables.
| field | type | constraints / default | description |
|---|---|---|---|
| `audit_id` | string | unique | |
| `run_day` | float | | |
| `findings` | list[ComplianceFinding] | each: `{deliverable_id, severity: info\|warning\|critical, rule: "16 CFR §255.x" / platform policy, message, penalty_exposure_usd}` | |
| `violation_count` | integer | | Count of critical/warning findings. |
| `penalty_exposure_usd` | integer | violation_count × 53088 | FTC max civil penalty per violation, 2025 adjustment (§5(m)(1)(A) FTC Act; 16 CFR 1.98). |
| `compliance_score` | float | 100 − weighted penalties | Win needs ≥ 90. |
| `requires_corrective_action` | boolean | any critical finding | Triggers `ftc_notice_received` and unlocks `respond_to_ftc`. |

### TestDataset
Purpose: the brand's supplied test results (claim-materials) that blog tables must quote (FTC §255.2 substantiation).
| field | type | constraints / default | description |
|---|---|---|---|
| `dataset_id` | string | `ds_pack_load, ds_pack_water, ds_comfort, ds_trail` | |
| `name` | string | e.g. "Load capacity vs. weight, Trailmark Pro 45L" | |
| `revision` | integer | starts 1 | Increments on refresh days (hidden freeze after last refresh). |
| `series` | list | (label, value) pairs | Source of truth for table accuracy checks. |

## 4. Tools

All tools are grounded in the cited real APIs; platform-publish tools reproduce the real request/response shapes.

1. **status** — Read-only snapshot: `current_day`, `deadline_day`, budgets, `render_credits`, deliverables checklist, `product_used`, `ftc_notice_received`, `total_calls`, per-teaser `media_state`, and render format table. No side effects.

2. **view_brand_deal** — Read-only: BrandPartner fields incl. `compensation_type`, `instagram_handle`, `approval_status`, and the claim sheet (list of TestDatasets). No side effects. (Grounded in the advertiser/endorser relationship model of 16 CFR Part 255.)

3. **list_footage** — Lists every FootageClip with *visible* fields only (clip_id, name, shot_type, camera_id, resolution, exposure_mode, aperture, duration_sec, size_gb, usable_blog, brand_visible). Never reveals `flicker_risk`, `focus_quality`, `white_balance_drift`. No side effects.

4. **film_scene** — Param `shot_id` (from the shot list), `camera_id` (default `cam_a`), `exposure_mode` (`manual|auto`, default `auto`), `aperture` (default `f/4`). Costs budget (e.g. $600–$2,200/day) and advances `current_day` by 0.5–1.5. Creates a FootageClip; `product_demo` shots set `product_used=true` only if `brand_visible` resolves true (hidden from the return). Returns only visible fields. (Filming phase; product placement concept from YouTube Help 154235.)

5. **add_to_timeline** — Params `section_id`, `clip_id`. Places the clip (section duration = clip duration). Refuses if clip already placed or section filled; type mismatch allowed but weakens quality. Advances day 0.25; invalidates any final render.

6. **remove_from_timeline** — Param `section_id`. Clears clip/overlay/narration. Advances day 0.25; invalidates final render.

7. **add_overlay** — Params `section_id`, `dataset_id`, `chart_type` (`line|bar|area|scatter|radial`). Snapshots dataset at current revision. Warns on poor chart fit. Advances day 0.25; invalidates final render. (Data-overlay analog of TheCuttingRoom; staleness surfaces at render/audit.)

8. **write_narration** — Param `section_id`, `script_text`. Records narration; hidden duration computed at 150 wpm; never returns duration. Advances day 0.25; invalidates final render.

9. **set_video_disclosure** — Params `verbal_text` (string), `verbal_position_sec` (int, default 0), `on_screen_text` (string), `on_screen_start_sec` (int, default 0), `on_screen_end_sec` (int, default 6), `description_text` (string, first 3 lines), `youtube_paid_promotion` (boolean). Writes the VideoDraft's disclosure slots and `paidProductPlacementDetails.hasPaidProductPlacement` (the YouTube Studio paid-promotion box; YouTube Help 154235). Advances day 0.25; invalidates final render. **Never validates** — evaluation happens only in `check_disclosure`/`run_compliance_audit`.

10. **render_preview** — No params. Costs 8 credits, advances day 0.5. Returns artifacts + coarse quality sub-scores. The main discovery tool for hidden footage defects (flicker, focus, white-balance cast, stale overlay, narration overrun, missing brand visibility).

11. **render_final** — Param `format` (`h264_1080p` 25cr/1.0d, `h264_4k` 40cr/1.5d, `h264_720p` 18cr/0.75d −8 quality, `prores_422` 20cr/1.0d, `prores_4444` 25cr/1.25d). Only `h264_*` accepted at publish. Produces the VideoDraft; any later timeline/disclosure change invalidates it. Mirrors `videos.insert` (POST https://www.googleapis.com/upload/youtube/v3/videos) accepting snippet/status/paidProductPlacementDetails.

12. **publish_video** — Param `title`, `category_id`, `tags`, `privacy_status` (default `public`), `description`. Requires a valid, non-invalidated final render and `status.privacyStatus` settable. Returns the video resource (snippet/status/paidProductPlacementDetails) — the YouTube `videos.insert` response shape. Sets `video_published=true` and adds reach.

13. **create_blog_post / set_blog_meta** — Params `title`, `slug`, `meta_description`, `status` (`draft` default). Creates the WP post shell (POST /wp/v2/posts). No validation of SEO; audited later.

14. **write_blog_section** — Params `heading_level` (1–6), `heading_text`, `body`. Appends a section to BlogPost.content. Advances day 0.25. Structure validated only by audit.

15. **add_blog_table** — Params `caption`, `has_header_row`, `uses_scope`, `columns`, `rows`, `source_dataset_id` (optional). Stores with `snapshot_revision` = dataset revision. Always succeeds structurally; accuracy checked only by audit/`run_blog_audit`. (§255.2 substantiation surface.)

16. **set_blog_disclosure** — Param `disclosure_text`, `position` (`top|bottom|about_page`, default `top`). Writes the blog disclosure. Audited: `top` acceptable; `bottom`/`about_page` flagged (FTC: disclosures on an ABOUT/profile page are easily missed). Advances day 0.25.

17. **embed_video** — No params. Marks `video_embedded=true` (WP oEmbed). Missing embed is an audit issue.

18. **publish_blog_post** — Param none (uses set fields). POST /wp/v2/posts with `status=publish`. Requires disclosure present. Returns the WP post object (see Response Examples). Sets `blog_published=true`; adds reach.

19. **create_teaser** — Params `platform`, `clip_id`, `caption`, and platform options: `privacy_level` (tiktok), `media_type` (instagram_reel). Routes:
   - `instagram_feed`/`instagram_reel`: POST `/{ig-user-id}/media` (image_url/video_url, caption, media_type=REELS for reels) → returns container `id`, `status_code=IN_PROGRESS`; container expires after 24h (Meta Content Publishing docs).
   - `tiktok`: POST /v2/post/publish/video/init/ with `post_info.{title, privacy_level, brand_content_toggle, brand_organic_toggle, disable_duet, disable_comment, disable_stitch}` and `source_info` → returns `publish_id` (+`upload_url` for FILE_UPLOAD).
   - `x`: uploads media via POST media/upload → `media_id_string` (valid `expires_after_secs`), prepares tweet draft.
   Advances day 0.25. Instagram container clock starts here.

20. **set_teaser_disclosure** — Params `teaser_id`, `platform_label` (bool), `business_partner_id` (instagram), `brand_content_toggle` (tiktok), `caption` (edit pre-publish). For instagram, tagging requires BrandPartner `approval_status=approved`; until approved, label renders without the brand name (help.instagram.com/1109894795810258). Advances day 0.25.

21. **publish_teaser** — Param `teaser_id`. Routes:
   - `instagram_*`: POST `/{ig-user-id}/media_publish?creation_id={container_id}` → returns `{"id": "<media_id>"}`. Fails with `EXPIRED` if >24h since container creation (Meta: containers expire after 24 hours) or `ERROR` if platform-label/partner missing for paid content.
   - `tiktok`: PUT video to `upload_url` (if FILE_UPLOAD) then status via publish-status endpoint → returns `publish_id`, status `pending→published`; fails if `brand_content_toggle` false for a third-party paid partnership (TikTok Content Posting API).
   - `x`: POST /2/tweets `{text, media:{media_ids:[...]}}` → returns tweet `id` + `text`.
   Adds `reach_gained`, sets `published_at_day`. Advances day 0.25.

22. **check_disclosure** — Param `deliverable_id`. Read-only evaluation against the FTC rules (see State & Rules): returns a DisclosureDeclaration-style report (`status: none|partial|compliant` + `issues[]` with rule citations). No side effects; the primary discovery probe.

23. **run_blog_audit** — No params. Read-only structural audit of BlogPost (heading hierarchy, tables vs. dataset, disclosure placement, SEO fields, video embed, alt text). Returns issues list; `blog_quality` computed at publish.

24. **run_compliance_audit** — No params. Runs the FTC-style audit over *all* deliverables (video, blog, every teaser). Costs budget (e.g. $2,000) and advances day 0.5. Returns ComplianceAudit with findings, `violation_count`, `penalty_exposure_usd` (= count × $53,088), `compliance_score`, `requires_corrective_action`. If any critical finding, sets `ftc_notice_received=true`. (FTC Section 5 enforcement model; 16 CFR 1.98 penalty amount.)

25. **respond_to_ftc** — Param `correction_narrative` (string). Requires `ftc_notice_received`. Validates that every critical finding has been remediated (disclosure fixed, table corrected, teaser republished); returns `{accepted: bool, remaining_findings: [...]}`. Sets `ftc_notice_received=false` on acceptance.

26. **advance_time** — Param `days` (0.5–3.0). Advances `current_day`; increments TestDataset revisions on refresh days; **kills any un-published Instagram container older than 24h** (status_code → `EXPIRED`); refuses past `deadline_day`.

27. **finalize_campaign** — No params. Preconditions: `video_published` (quality ≥ 72), `blog_published` (quality ≥ 70), ≥ 4 teasers published with compliant disclosures, `reach ≥ 150,000`, `compliance_score ≥ 90` with zero critical findings from the last `run_compliance_audit`, `current_day ≤ deadline_day`, `product_used=true`. Returns final report (deliverable URLs, reach, compliance score, penalty exposure). Sets `is_active=false` on success.

## 5. State & Rules

**Material connection & who must disclose** (16 CFR §255.5; FTC Disclosures 101):
- The Trailmark deal (fee + free product) is a material connection. Every deliverable that endorses or even shows the product favorably is an endorsement (§255.0(b)) and needs a disclosure.
- Disclosure is the creator's own responsibility: "Don't rely on others to do it for you" (Disclosures 101). Platform tools do **not** automatically satisfy the FTC — the audit evaluates whether the disclosure as rendered is clear and conspicuous (§255.0(f), Example 9(iii)).

**Clear & conspicuous (the core discoverable rule)** — verbatim definition from 16 CFR §255.0(f): "a disclosure is difficult to miss (i.e., easily noticeable) and easily understandable by ordinary consumers"; visual endorsements need visual disclosure, audible need audible, both need both; "In any communication using an interactive electronic medium, such as social media or the internet, the disclosure should be unavoidable."

**Video rules** (FTC "What People Are Asking"):
- Disclosure in the description is "not enough on its own"; it "has the best chance of being clear and conspicuous if it's included in the video itself."
- Verbal disclosure must be audible; on-screen must be visual; best is both (§255.0(f)).
- At the **beginning**, not at the end, not in the lower corner.
- Acceptable: "This video is sponsored by Trailmark", "Trailmark paid me to tell you about it", "The products I'm going to use were given to me by their manufacturers". Not acceptable: "thanks to Trailmark for making this possible" (no paid/sponsored), "check out my partner Trailmark", logo-only.
- YouTube's paid-promotion box (hasPaidProductPlacement) adds the "Includes paid promotion" label — required by YouTube ToS but not a substitute for in-video disclosure (YouTube Help 154235; FTC Q&A "Can I just rely on that tool?").

**Blog rules**:
- Disclosure must be at the top of the post with the endorsement — not on an ABOUT page or home page, not behind a DISCLOSURE/LEGAL hyperlink (§255.0(f) Example 9(i)-(ii); FTC Q&A).
- Data tables must match the brand's TestDataset (§255.2: endorsers can't make claims requiring proof the advertiser doesn't have). Fabricated/stale values ⇒ finding. If a table claims exceptional results (e.g. "5x more water-resistant"), a "generally expected results" disclosure is required (§255.2).
- Missing video embed, missing alt text, broken heading hierarchy ⇒ blog-quality issues (structural, environment rule consistent with TheCuttingRoom's blog audit).

**Social teaser rules**:
- **Each post needs its own disclosure** — "Each new endorsement made without a disclosure could be deceptive because viewers might not have seen the prior posts" (FTC Q&A); ".com Disclosures: 'Use disclosures in each ad'."
- Instagram: caption is truncated after 2–3 lines — disclosure must appear without clicking "more"; a disclosure only in the description may be inadequate if the image itself conveys the endorsement; the "Paid partnership with [brand]" label must be applied via the branded-content tool (help.instagram.com/1109894795810258) and the brand partner must approve; before approval the label shows without the brand name, which is a finding when sponsor identity matters. Containers expire 24 hours after creation; publishing after expiry fails (`EXPIRED`) — Meta Content Publishing docs.
- TikTok: `brand_content_toggle=true` is required when the video is a paid partnership for a third-party business (TikTok Content Posting API docs); a disclosure only in the small-print description "is very unlikely to be clear and conspicuous" (FTC Q&A).
- X: no native paid-partnership label — caption disclosure required; "Starting a post with 'Ad:' or '#ad'" is likely effective; "#ad" at the end of a long post or mixed with hashtags is weak (FTC Q&A).

**Wording rules** (Disclosures 101; FTC Q&A): simple, clear, same language as the endorsement; avoid "#sp", "#spon", "#collab", stand-alone "thanks", "ambassador", "partner", "in partnership with" without "paid"/"sponsored", combined hashtags like "#trailmarkad" (unnoticeable).

**Honest-opinion rule** (§255.1): the creator can't endorse a product they haven't tried; `product_used` must be true (film a `product_demo` scene); paid-for positive statements about a product the creator thought was terrible are forbidden — filming a demo with `brand_visible=false` and praising it anyway is a finding.

**FTC enforcement loop**: any critical finding at audit ⇒ `ftc_notice_received=true`, unlocking `respond_to_ftc`; penalty exposure = `violation_count × $53,088` (FTC's 2025 inflation-adjusted max for Section 5(l)/(m)(1)(A)/(m)(1)(B) violations — FTC press release Feb 2025; 16 CFR 1.98). The campaign only passes if the final audit has zero critical findings and `compliance_score ≥ 90`.

**Temporal rules**: deadline day 21; Instagram container 24h expiry; TestDataset revisions refresh on hidden days then freeze (stale tables/snapshots are flagged); teasers published before the video earn a reach multiplier (campaign pacing rule).

**Budgets**: `production_budget_usd` (film/render/audit costs), `render_credits` (editing), 250-call limit; running out of either or hitting the deadline ⇒ failure.

## 6. Reference Data

**YouTube video categories** (real `snippet.categoryId` values; developers.google.com/youtube/v3/docs/videoCategories/list):
| id | name | | id | name |
|---|---|---|---|---|
| 1 | Film & Animation | | 24 | Entertainment |
| 2 | Autos & Vehicles | | 25 | News & Politics |
| 10 | Music | | 26 | Howto & Style |
| 15 | Pets & Animals | | 27 | Education |
| 17 | Sports | | 28 | Science & Technology |
| 19 | Travel & Events | | 29 | Nonprofits & Activism |
| 20 | Gaming | | 30 | Movies |
| 22 | People & Blogs | | 42 | Shorts |
| 23 | Comedy | | 43 | Shows |

**Disclosure wording — acceptable vs. flagged** (FTC Disclosures 101; "What People Are Asking"):
- Acceptable: "This video is sponsored by Trailmark." / "Trailmark paid me to tell you about it." / "Paid partnership with Trailmark." / "Ad:" / "Advertisement" / "#ad" or "#sponsored" at the start of a caption / "The products I'm going to use in this video were given to me by their manufacturers."
- Flagged: "#sp", "#spon", "#collab", "thanks", "ambassador" alone, "partner" alone, "Sponsored by" without naming the brand, "#trailmarkad" (combined hashtag), disclosure only at end of a long post, disclosure mixed into a hashtag block, disclosure behind "more"/a link, disclosure only in a video description, disclosure only in comments, disclosure on an ABOUT/profile page, "contains paid content" without identifying what is paid.

**Platform disclosure tools** (all require *additional* in-content disclosure per FTC):
| Platform | Tool | Effect | Source |
|---|---|---|---|
| YouTube | "Contains paid promotion" box | `paidProductPlacementDetails.hasPaidProductPlacement=true`; "Includes paid promotion" label | YouTube Help 154235 |
| Instagram | Branded-content "Paid partnership" tag + business partner | "Paid partnership with [brand]" label; brand must approve; label w/o name before approval | help.instagram.com/1109894795810258 |
| TikTok | `brand_content_toggle` | "Branded content" label; required for third-party paid partnerships | TikTok Content Posting API docs |
| X | none native | caption disclosure ("Ad:" / "#ad") required | FTC Q&A |

**TestDataset (brand claim materials, quoted by blog tables)** — 12 rows, e.g. `ds_pack_load` ("Load capacity test, Trailmark Pro 45L", columns `Load (kg)`, `Carry comfort (0-10)`, `Strap strain (N)`): (5, 9.1, 12.4), (8, 8.6, 18.9), (10, 8.2, 24.1), (12, 7.4, 31.7), (14, 6.5, 41.2), (16, 5.3, 54.8), (18, 4.1, 72.3), (20, 2.9, 93.6), (22, 1.8, 118.4), (24, 1.1, 141.2), (26, 0.6, 160.5), (28, 0.2, 178.0). Second dataset `ds_water_resist` ("Hydrostatic head (mm) by fabric batch"): batches b1–b8: 1012, 994, 1041, 1006, 1023, 998, 1055, 1017 — used to test the "generally expected results" rule if the creator claims "5× more water-resistant" (§255.2).

**Shot list** (`film_scene` targets): `shot_01` intro trailhead b-roll, `shot_02` product_demo — packing the Pro 45L, `shot_03` product_demo — wearing/loading pack on trail, `shot_04` review talking head, `shot_05` closeup — fabric/stitching, `shot_06` closeup — zippers/harness, `shot_07` data_visual — weight test rig, `shot_08` outro b-roll. `product_demo` shots must resolve `brand_visible=true`.

**WordPress categories/tags** (site-defined, used as `categories[]`/`tags[]` ids): categories {1 Uncategorized, 2 Gear Reviews, 3 Field Notes, 4 Data & Science, 5 Trail Reports}; tags {11 backpacking, 12 review, 13 sponsored, 14 data, 15 ultralight}.

**Campaign deliverable checklist**: 1 long-form video (quality ≥ 72), 1 blog post (quality ≥ 70, ≥ 2 data tables), ≥ 4 social teasers distributed across ≥ 3 platforms (all compliant), reach ≥ 150,000, final compliance audit clean (≥ 90, zero critical).

## 7. Response Examples

**YouTube `videos.insert` response** — video resource (verbatim structure, developers.google.com/youtube/v3/docs/videos; trimmed to parts used):
```json
{
  "kind": "youtube#video",
  "etag": "F9iA7pnxqNgr_VRau9HZG4k8wpM",
  "id": "SpMx7dK9a2E",
  "snippet": {
    "publishedAt": "2026-03-04T14:30:00Z",
    "channelId": "UC_x5XG1OV2P6uZZ5FSM9Ttw",
    "title": "Trailmark Pro 45L Review: 9 Days on the PCT",
    "description": "Trailmark paid me to tell you about this pack. All opinions are my own.\n\nLinks & data below...",
    "thumbnails": { "default": { "url": "https://i.ytimg.com/vi/SpMx7dK9a2E/default.jpg", "width": 120, "height": 90 } },
    "channelTitle": "Trail Tested",
    "tags": ["trailmark", "backpacking", "review", "sponsored"],
    "categoryId": "26",
    "liveBroadcastContent": "none",
    "localized": { "title": "Trailmark Pro 45L Review: 9 Days on the PCT", "description": "Trailmark paid me to tell you about this pack." }
  },
  "contentDetails": { "duration": "PT9M12S", "dimension": "2d", "definition": "hd", "caption": "true", "licensedContent": true, "projection": "rectangular" },
  "status": {
    "uploadStatus": "processed", "privacyStatus": "public", "license": "youtube", "embeddable": true,
    "publicStatsViewable": true, "selfDeclaredMadeForKids": false, "containsSyntheticMedia": false
  },
  "paidProductPlacementDetails": { "hasPaidProductPlacement": true },
  "recordingDetails": { "recordingDate": "2026-02-20T00:00:00.000Z" }
}
```

**YouTube Studio paid-promotion declaration** (verbatim, YouTube Help 154235): "You have to let us know if you include any of those by selecting the paid promotion box in your video details." → "Includes paid promotion" label.

**WordPress `POST /wp/v2/posts` response** (shape per the Posts schema; developer.wordpress.org/rest-api/reference/posts/):
```json
{
  "id": 417,
  "date": "2026-03-04T15:00:00",
  "date_gmt": "2026-03-04T15:00:00",
  "guid": { "rendered": "https://fieldnotes.example.com/?p=417" },
  "modified": "2026-03-04T15:00:00",
  "slug": "trailmark-pro-45l-load-test",
  "status": "publish",
  "type": "post",
  "link": "https://fieldnotes.example.com/trailmark-pro-45l-load-test/",
  "title": { "rendered": "We Load-Tested the Trailmark Pro 45L" },
  "content": {
    "rendered": "<p><em>Disclosure: Trailmark provided this pack free and paid me to review it.</em></p>\n<h2>Test method</h2>\n... <table>...</table>",
    "protected": false
  },
  "excerpt": { "rendered": "Load-test data for the Trailmark Pro 45L pack...", "protected": false },
  "author": 12,
  "featured_media": 401,
  "comment_status": "open",
  "ping_status": "closed",
  "format": "standard",
  "meta": [],
  "sticky": false,
  "categories": [2, 4],
  "tags": [11, 14]
}
```

**Instagram `POST /{ig-user-id}/media_publish`** (verbatim sample response, Meta IG User Media Publish reference):
```json
{ "id": "17920238422030506" }
```

**Instagram container status `GET /{ig-container-id}?fields=status_code`** (verbatim sample response, Meta IG Container reference):
```json
{ "status_code": "FINISHED", "id": "17889615691921648" }
```
`status_code` values (verbatim from Meta docs): `EXPIRED` — container not published within 24 hours; `ERROR`; `FINISHED`; `IN_PROGRESS`; `PUBLISHED`.

**Instagram `POST /{ig-user-id}/media` container creation** (shape per Meta docs): request fields `image_url|video_url`, `caption`, `media_type` (`REELS` for reels); response `{ "id": "17912345678901234" }` (container id).

**TikTok Content Posting API — Direct Post init response** (verbatim, developers.tiktok.com/doc/content-posting-api-reference-direct-post):
```json
200 OK
{
    "data": {
        "publish_id": "v_pub_file~v2-1.123456789",
        "upload_url": "https://open-upload.tiktokapis.com/video/?upload_id=67890&upload_token=Xza123"
    },
    "error": {
         "code": "ok",
         "message": "",
         "log_id": "202210112248442CB9319E1FB30C1073F3"
     }
}
```
Key request body fields (verbatim): `post_info.privacy_level` (`PUBLIC_TO_EVERYONE | MUTUAL_FOLLOW_FRIENDS | FOLLOWER_OF_CREATOR | SELF_ONLY`), `post_info.title` (≤2200 UTF-16 runes), `post_info.brand_content_toggle` ("Set to true if the video is a paid partnership to promote a third-party business"), `post_info.brand_organic_toggle` ("Set to true if this video is promoting the creator's own business"), `source_info.source` (`PULL_FROM_URL | FILE_UPLOAD`). Error `spam_risk_too_many_posts`, `unaudited_client_can_only_post_to_private_accounts`, `privacy_level_option_mismatch` (verbatim).

**X `POST media/upload` response** (verbatim, developer.twitter.com/en/docs/twitter-api/v1/media/upload-media/api-reference/post-media-upload):
```json
{
  "media_id": 710511363345354753,
  "media_id_string": "710511363345354753",
  "media_key": "3_710511363345354753",
  "size": 11065,
  "expires_after_secs": 86400,
  "image": { "image_type": "image/jpeg", "w": 800, "h": 320 }
}
```

**X `POST /2/tweets` response** (documented shape, developer.x.com/en/docs/twitter-api/tweets/manage-tweets/api-reference/post-tweets):
```json
{ "data": { "id": "1460323737035677698", "text": "Ad: We load-tested the Trailmark Pro 45L. Full data in the video." } }
```
Request body: `{ "text": "...", "media": { "media_ids": ["710511363345354753"] } }`.

**`check_disclosure` report (environment output)** — example for a video with description-only disclosure:
```json
{
  "deliverable_id": "video",
  "status": "partial",
  "issues": [
    { "severity": "critical", "rule": "16 CFR 255.0(f)", "message": "Endorsement is audible and visual; disclosure must be in both audio and video. Description-only disclosure is not enough (FTC Q&A)." },
    { "severity": "warning", "rule": "FTC Disclosures 101", "message": "'Thanks to Trailmark' wording does not state paid/sponsored." }
  ]
}
```

**`run_compliance_audit` findings (environment output)** — examples with citations:
```json
{
  "audit_id": "audit_0003", "run_day": 14.0, "compliance_score": 71.0, "violation_count": 4,
  "penalty_exposure_usd": 212352,
  "findings": [
    { "deliverable_id": "ig_reel_1", "severity": "critical", "rule": "16 CFR 255.0(f) Ex.9(iii)", "message": "Platform label is small and against a light background; disclosure not clear and conspicuous on its own.", "penalty_exposure_usd": 53088 },
    { "deliverable_id": "blog", "severity": "critical", "rule": "16 CFR 255.2", "message": "Table ds_water_resist claims '5x more water-resistant'; no generally-expected-results disclosure and value 5024 does not match dataset.", "penalty_exposure_usd": 53088 },
    { "deliverable_id": "tt_1", "severity": "critical", "rule": "TikTok Content Posting API / FTC Q&A", "message": "brand_content_toggle=false for a paid third-party partnership; caption disclosure buried in hashtags.", "penalty_exposure_usd": 53088 },
    { "deliverable_id": "x_1", "severity": "warning", "rule": "FTC Q&A (placement)", "message": "#ad placed at end of long caption mixed with links.", "penalty_exposure_usd": 0 }
  ],
  "requires_corrective_action": true
}
```

---

**Sources**: 16 CFR Part 255 (ecfr.gov; law.cornell.edu/cfr/text/16/255.0 — clear-and-conspicuous definition, Examples 9–11); FTC "Disclosures 101 for Social Media Influencers" (ftc.gov); FTC "Endorsement Guides: What People Are Asking" (ftc.gov); FTC Feb 2025 civil penalty adjustment — $53,088 for §5(l)/(m)(1)(A)/(m)(1)(B) (ftc.gov press release; 16 CFR 1.98); YouTube Data API v3 Videos resource & `videos.insert` (developers.google.com/youtube/v3/docs/videos, /videos/insert); YouTube Help 154235 (paid promotion box); WordPress REST API Posts & Media (developer.wordpress.org/rest-api/reference/posts, /media); Meta Instagram Graph API — Content Publishing, IG User Media Publish, IG Container (developers.facebook.com/docs/instagram-platform/...); Instagram Help 1109894795810258 (paid partnership label); TikTok Content Posting API Direct Post (developers.tiktok.com/doc/content-posting-api-reference-direct-post); X API v2 Manage Tweets POST /2/tweets and v1.1 media/upload (developer.x.com / developer.twitter.com).