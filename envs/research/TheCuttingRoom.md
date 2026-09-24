# TheCuttingRoom — Post-Production Edit Suite + Content Publishing

## 1. Direction
TheCuttingRoom fills a **mechanics gap**: no existing environment models the post-production/content-publishing workflow (all film environments stop at *production*; FeedPulse models *distribution algorithms*, not *creation*). It is an edit-suite + publishing simulation where the agent produces a science-documentary episode (timelapses, macro close-ups, data overlays, narration) **and** its companion long-form blog post with data tables, discovering latent media defects, delivery rules, and cross-medium data-consistency requirements through render/review/audit loops.

## 2. Overview
The agent is the editor at **Field Notes Media**, producing *"The Secret Lives of Alpine Flowers"* (Episode 4) for a video platform (modeled on YouTube's upload/loudness behavior) plus a companion blog (modeled on accessible/SEO publishing best practices). Core resources: a **footage library** (timelapses, macro close-ups, interview, b-roll) with hidden capture defects (exposure flicker, shallow-focus macro, focus breathing), **sensor datasets** (temperature, soil moisture, pollinators, precipitation, bloom dates) that refresh over time and *freeze* at a hidden day, a **timeline** of sections, **data overlays** and **narration segments** on that timeline, **render jobs** that cost credits and advance the day clock, **review reports**, and a **blog post** with data tables.

The video and the blog are coupled: both must quote the *same* dataset revision, both must be published before **day 14**, and both must pass quality thresholds (**video ≥ 72, blog ≥ 70**) within a **render-credit budget (200)** and a **storage budget (500 GB)**. Time is the master constraint — every render, process, review, and wait advances `current_day`; reaching day 14 without publishing fails the episode.

## 3. Entities

### ProjectState
| field | type | constraints/default | description |
|---|---|---|---|
| current_day | float | 1.0–14.0, default 1.0 | Advances by action costs; > 14 ⇒ deadline miss. |
| deadline_day | int | 14 | Fixed. |
| render_credits | int | default 200 | Shared budget; consumed by renders/processes/reviews. |
| credits_spent | int | default 0 | Cumulative. |
| storage_used_gb | float | default 0 | Raw + proxies + renders + blog assets. |
| storage_limit_gb | int | 500 | Full storage blocks ingest/render. |
| timeline_version | int | default 0 | Increments on ANY timeline/clip-processing/narration/overlay/gain change. Invalidates current final render. |
| final_render | RenderJob\|None | | The latest final render; null until first `render_final`. |
| reviews_used | int | default 0, max 4 | Budget for `run_review`. |
| is_active | bool | true | False after publish success or call limit (250). |
| total_calls | int | 0–250 | Tool call counter. |
| video_published / blog_published | bool | false | Set by `publish`. |
| data_freeze_known | bool | false | Set true by a status/list_datasets probe after freeze day passes. |

### FootageClip
| field | type | constraints/default | description |
|---|---|---|---|
| clip_id | string | e.g. `tl_01`, `mc_02` | Unique. |
| name | string | | Display name. |
| clip_type | string | `timelapse\|macro\|interview\|broll` | Drives which defects/processes apply. |
| camera_id | string | `cam_A\|cam_B` | Visible. |
| resolution | string | `4K\|1080p` | Visible. |
| exposure_mode | string | `manual\|auto` | **Visible.** Auto is the flicker trigger. |
| aperture | string | e.g. `f/2.8` | **Visible.** Macro DOF trigger. |
| focus_distance_cm | float | | **Visible.** Shorter ⇒ shallower DOF. |
| interval_sec | float\|None | | Timelapse only; visible. |
| shutter_sec | float | | Visible. |
| scene_variance | string | `low\|medium\|high` | **Visible.** Cloud/shade change. |
| license | string | `original\|CC-BY\|CC-BY-NC` | **Visible.** Drives blog attribution. |
| size_gb | float | 8–82 | Raw storage cost. |
| duration_sec | float | 10–90 | Length when placed in a section. |
| usable_blog | bool | | Can export a blog image from this clip. |
| status | string | `raw` | |
| proxied | bool | false | True after `generate_proxies`. |
| archived | bool | false | True after `archive_raw`. |
| deflickered | bool | false | True after successful `apply_deflicker`. |
| focus_stacked | bool + stack_frames | false / 0 | True after successful `apply_focus_stack`. |
| **flicker_risk** | float (hidden) | 0–1 | Derived: `auto` + `high` variance ⇒ 0.8–0.95; `auto`+`medium` ⇒ 0.5–0.7; `manual` ⇒ 0–0.15; plus interval/shutter ratio factor. |
| **focus_quality** | float (hidden) | 0–1 | Macro only: aperture sweet spot + focus_distance. |
| **subject_depth** | float (hidden) | 0.3–0.8 | Macro only: frames needed ≈ ceil(depth × 10). |
| **is_rack_focus** | bool (hidden) | | Macro only: true ⇒ stacking refused (focus breathing). |

### Dataset
| field | type | description |
|---|---|---|
| dataset_id | string | `ds_temp`, `ds_soil`, `ds_pollinators`, `ds_precip`, `ds_bloom`. |
| name | string | Human label + unit. |
| revision | int | Starts 1; increments at each refresh event. **Visible.** |
| updated_at_day | int | Day of last refresh. **Visible.** |
| series | list[point] | Ordered (day/label, value) pairs; visible via `list_datasets`. |
| refresh_days | list[int] | e.g. `[3,6,9,12]`. **Visible** after first probe? Make visible in `list_datasets` from start (a station schedule). |
| **freeze_day** | int (hidden) | Last refresh day; after it, revision never increments again. |

### Overlay
| field | type | description |
|---|---|---|
| overlay_id | string | Unique. |
| section_id | string | Timeline section it lives in. |
| dataset_id | string | Source dataset. |
| chart_type | string | `line\|bar\|area\|scatter\|radial`. |
| snapshot_revision | int | Dataset revision at creation. |
| created_on_day | float | |
| stale | bool (computed) | snapshot_revision < dataset.revision at render/verify time. |

### NarrationSegment
| field | type | description |
|---|---|---|
| narration_id | string | One per section. |
| section_id | string | |
| script_text | string | Agent-written; word count computed. |
| words | int | |
| gain_db | float | default 0.0; set by `set_audio_gain`. |
| status | string | `draft\|recorded` (recorded = after write). |
| **est_duration_sec** | float (computed, hidden) | words / 150 wpm × 60. |
| **recording_loudness** | float (hidden) | Integrated LUFS = −10.0 + gain_db (voice recorded hot), computed per segment then integrated over the mix. |

### Section (timeline unit)
| field | type | description |
|---|---|---|
| section_id | string | `sec_intro, sec_bloom, sec_pollen, sec_temperature, sec_bee, sec_clouds, sec_interview, sec_pollinators, sec_outro`. |
| target_type | string | Which clip_type belongs here (visible hint; e.g. sec_bloom expects `timelapse`). |
| clip_id / overlay_id / narration_id | string\|None | Assigned content. |
| duration_sec | float | = clip duration if clip placed, else 0; trimmable via `trim_section`. |
| filled | bool | True when clip placed. |

### RenderJob
| field | type | description |
|---|---|---|
| render_id | string | |
| kind | `preview\|final` | |
| format | string | For final: one of formats table. |
| status | `queued\|done\|invalidated\|failed` | |
| credits_cost | int | |
| time_days | float | 0.5–1.5. |
| artifacts | list[string] | Observed defects, e.g. `"brightness flicker detected (tl_01)"`, `"subject soft in macro clip (mc_02)"`, `"stale overlay (ov_3)"`, `"narration overruns section sec_temperature by 8s"`, `"final render upscaled from proxy media"`, `"audio integrated ≈ -12 LUFS"`. |
| quality_estimate | dict\|None | Preview only; noisy sub-scores. |

### ReviewReport
| field | type | description |
|---|---|---|
| review_number | int | |
| visual_score / audio_score / data_score / engagement_score | int\|None | `None` = "not assessed" because component missing. |
| issues | list[string] | Same defect vocabulary as artifacts, with severity words. |

### BlogPost
| field | type | description |
|---|---|---|
| title / meta_description / slug | string | SEO fields. |
| sections | list[BlogSection] | heading_level, heading_text, body, images[alt_text]. |
| tables | list[BlogTable] | |
| video_embedded | bool | |
| attribution_lines | list[string] | Auto-required for CC-BY/CC-BY-NC clips used as images. |
| status | `draft\|ready` | |

### BlogTable
| field | type | description |
|---|---|---|
| table_id | string | |
| caption | string\|None | |
| has_header_row | bool | |
| uses_scope | bool | |
| column_count / row_count | int | |
| column_types | list[string] | `numeric\|text`; hidden audit checks consistency. |
| source_dataset_id | string\|None | If set, audit checks values match current dataset revision. |
| snapshot_revision | int | |

### PublishReport (returned by `publish`)
video_quality, blog_quality, sub-scores, platform_loudness_action (e.g. `"content loudness -12.5 LUFS — reduced by 1.5 dB"` or `"not normalized"`), success bool.

## 4. Tools

| tool | params | behavior / failures |
|---|---|---|
| `status` | — | Snapshot: current_day, credits, storage, timeline_version, final_render status, sections filled, datasets (revision, updated_at_day, refresh_days), review budget left, call count. No side effects. |
| `list_footage` | — | All clips with **visible** fields only (exposure_mode, aperture, focus_distance_cm, scene_variance, license, size_gb, duration_sec, status flags). Never reveals flicker_risk/focus_quality/subject_depth/rack_focus. |
| `inspect_clip` | clip_id | Same visible fields for one clip, plus camera_id and interval/shutter. Refuses unknown id: "Clip not found." |
| `generate_proxies` | clip_ids | Creates 5%-size proxies for each clip (storage += 0.05×raw), sets proxied, costs 2 credits, +0.5 day. Refuses if storage would exceed limit ("Storage full — archive raw media first") or clip already proxied. |
| `archive_raw` | clip_id | Frees the clip's raw size (storage −= size_gb), keeps proxy, sets archived. Costs +0.25 day. Refuses if no proxy exists ("No proxy to edit with — generate proxies before archiving"). |
| `restore_raw` | clip_id | Sets archived=false, storage += size_gb. Refuses if storage full. |
| `add_to_timeline` | section_id, clip_id | Places clip in section (section.duration = clip.duration). Fails if clip already used elsewhere ("Clip already placed in sec_…"), section already filled ("Section already has content — remove first"), or clip_type clashes with a hard rule (only a soft hint; allowed but weak). Costs +0.25 day. Increments timeline_version. |
| `remove_from_timeline` | section_id | Clears section. +0.25 day, increments timeline_version. |
| `trim_section` | section_id, duration_sec | Shortens section duration (floor: half of clip duration). +0.25 day, increments timeline_version. Refuses if duration ≥ current duration or below floor. |
| `apply_deflicker` | clip_id | On a `timelapse` clip: sets deflickered, costs 5 credits, +0.5 day, increments timeline_version. Returns "deflicker applied (moving-average window 5)" — the moving-average is FFmpeg's `deflicker` filter, window default 5 (ffmpeg-filters docs). On a non-timelapse: "no temporal luminance variation to correct — clip is not a timelapse". On an already-deflickered clip: "already processed". On a clip with flicker_risk ≈ 0 (manual): "no flicker correction needed — exposure was locked manually". |
| `apply_focus_stack` | clip_id, frames | On a `macro` clip: if is_rack_focus → "stack rejected: focal plane changes across the shot (focus breathing) — this shot cannot be stacked" (state unchanged). Else if frames < required = ceil(subject_depth×10): "stacked: depth coverage partial — some regions remain soft" (sets focus_stacked=false, still consumed credits 4). Else: "stacked: full front-to-back sharpness" (sets focus_stacked=true, stack_frames=frames). Costs 4 credits, +0.5 day, increments timeline_version. Non-macro: refused "not a macro shot". |
| `create_overlay` | section_id, dataset_id, chart_type | Adds Overlay snapshot at current dataset revision, +0.25 day, increments timeline_version. Warns (non-blocking) if chart_type is a poor fit for the series shape, e.g. "radial chart for a continuous series may confuse viewers". Refuses if section has no clip. |
| `verify_overlay` | overlay_id | Read-only: returns "chart values match dataset as of revision N (dataset is now at N+1 — 4 data points differ)" when stale, else "chart matches the current dataset revision N". Refuses unknown id. |
| `write_narration` | section_id, script_text | Sets/updates script, status=recorded. +0.25 day, increments timeline_version. Returns only "narration recorded for sec_…" (never reveals duration). Refuses empty script. |
| `analyze_audio` | — | Costs 3 credits, +0.25 day. Returns integrated loudness **estimate** rounded to integer with ±1.5 LU uncertainty, e.g. "integrated loudness ≈ −12 LUFS (±1.5)". Only meaningful if ≥1 narration recorded; else "no narration on timeline to measure". |
| `set_audio_gain` | gain_db | Sets mix gain for all narration (−12…+6), +0.25 day, increments timeline_version. Returns "mix gain set to X dB". |
| `render_preview` | — | Costs 8 credits, +0.5 day. Requires ≥1 filled section. Returns artifacts list (flicker per used timelapse, focus per used macro, stale overlays, narration overruns with exact seconds, loudness estimate, proxy-only note) + coarse per-category quality estimate. **Invalidates any current final render.** Refuses if credits < 8 or storage full. |
| `render_final` | format | Costs per formats table (25–40), time 1.0–1.5 day. Requires ≥1 filled section and storage headroom. Produces final render from **raw** for non-archived clips, from **proxy** for archived ones (artifact "final render upscaled from proxy media — detail loss", −8 visual). Returns completed job with full artifacts (same vocabulary as preview, exact). Sets final_render. **Any later timeline_version increment invalidates it.** |
| `run_review` | — | Costs 15 credits, +0.5 day; max 4 uses. Returns ReviewReport; sub-scores are `None` for missing components ("audio: not assessed — no narration recorded"), issues list with severity. After dataset freeze, reviews also include data-accuracy checks. Refuses past 4 uses ("review budget exhausted") or if <3 sections filled. |
| `write_blog_section` | heading_level, heading_text, body | Adds/updates a section. +0.25 day. |
| `add_blog_table` | caption, has_header_row, uses_scope, columns (list of (col_name, type)), rows (list of lists), source_dataset_id | Always succeeds structurally. +0.25 day. |
| `add_blog_image` | clip_id, alt_text | Exports a frame from a used clip; requires usable_blog and clip on timeline. +0.25 day. |
| `set_blog_meta` | title, meta_description, slug | Sets SEO fields. +0.25 day. |
| `embed_video` | — | Marks blog as embedding the episode. +0.25 day. |
| `run_blog_audit` | — | Read-only (costs 0.25 day). Returns per-issue list: table structure (caption/header/scope/mobile overflow), heading hierarchy, alt text, video embed missing, attribution missing for CC-BY/CC-BY-NC assets, accuracy mismatches vs current dataset revisions, SEO field problems. |
| `advance_time` | days | Advances current_day by days (0.5–3). Triggers any dataset refresh events whose refresh_day is passed (revision++, series tail changes, updated_at_day set). If the passed day ≥ freeze_day of a dataset, that dataset's revision stops changing thereafter (observable by polling `status`/`list_datasets`). Refuses if current_day + days > deadline_day ("you cannot schedule past the publish deadline"). |
| `publish` | — | Computes PublishReport. Requires: final_render exists and not invalidated; video_quality ≥ 72; blog_quality ≥ 70; current_day ≤ 14. Otherwise returns failure with reasons ("final render is stale — timeline changed since last render", "video quality 61 below 72", "blog audit has critical issues", etc.). Sets video_published/blog_published, is_active=false on success. |

## 5. Hidden Mechanics

### Rules (state-gated / ordering)

**R1 — Timelapse flicker is a latent clip defect that only appears after a render, and deflicker must precede the final render.**
- **HIDDEN**: A timelapse's flicker is a hidden 0–1 risk derived from capture settings: `exposure_mode='auto'` + high scene variance ⇒ severe; auto + medium ⇒ moderate; manual ⇒ negligible; plus a fast-shutter/interval mismatch factor (real-world: aperture mechanics and auto-exposure cause flicker; long manual exposures minimize it — learntimelapse.com; FFmpeg's `deflicker` uses a moving-average window, default 5 — ffmpeg-filters docs).
- **DISCOVERED**: The agent places `tl_01` (auto, high variance) in `sec_bloom` and calls `render_preview`; artifacts include `"brightness flicker detected (tl_01)"`. `inspect_clip` never shows a defect rating, only the capture settings. The agent calls `apply_deflicker(tl_01)` → success message; re-renders → artifact gone. Cross-probe: calling `apply_deflicker` on `tl_02` (manual) returns "no flicker correction needed — exposure was locked manually", teaching the auto/manual rule.
- **CONSEQUENCE**: An unflickered clip in the *final* render costs −12 visual quality. Fixing after `render_final` requires a re-render (extra credits + time) because any processing bumps `timeline_version` and invalidates the final render.

**R2 — Macro close-ups carry latent shallow-focus defects; the focus-stack pass needs enough frames, and rack-focus shots cannot be stacked at all.**
- **HIDDEN**: Macro clips have hidden `subject_depth` (frames needed ≈ depth × 10) and a hidden `is_rack_focus` flag (macro lenses are the worst focus-breathers, Fstoppers; focus stacking is needed because macro DOF is measured in millimeters, and a breathing lens changes framing during a pull — petapixel/Fstoppers).
- **DISCOVERED**: `render_preview` with `mc_01` (aperture f/2.8, focus 5 cm) flags `"subject soft in macro clip (mc_01)"`. The agent tries `apply_focus_stack(mc_01, frames=3)` → "depth coverage partial — some regions remain soft" (still costs credits). Iterates to `frames=8` → "full front-to-back sharpness". For `mc_02` (rack focus), any frames value → "stack rejected: focal plane changes across the shot (focus breathing)". The agent learns the per-clip frame requirement by trial and the unfixable class by refusal.
- **CONSEQUENCE**: Unstacked macro costs −10 visual; wasted partial stacks cost credits/time; a rack-focus clip used in the final render is a permanent −10 — the only remedy is swapping the clip on the timeline, which invalidates the final render.

**R3 — Narration has hidden timing and loudness; overrun only surfaces at render, and the platform applies loudness normalization asymmetrically at publish.**
- **HIDDEN**: Narration duration = words / 150 wpm (podcast/audiobook narration band 150–160 wpm — VirtualSpeech/NCVS); the estimate is never shown by `write_narration`. Integrated loudness = −10 + gain per segment, integrated over the mix; `analyze_audio` returns only a ±1.5 LU estimate. At publish, the platform normalizes to **−14 LUFS target and only turns content down** — loud mixes get attenuated; quiet mixes stay quiet (criticallisteninglab, rswaver, youlean).
- **DISCOVERED**: (a) `write_narration(sec_temperature, script_75_words)` returns no duration; `render_preview` reports `"narration overruns section sec_temperature by 8s — tail truncated"`. The agent trims the script, rewrites narration, re-renders until the artifact disappears; it can also `trim_section` to lengthen room by shortening the clip. (b) The agent calls `analyze_audio` after setting gains: iterates `set_audio_gain` until the estimate lands near −14; uncertainty forces iteration, not arithmetic. (c) At `publish`, the report shows the exact consequence: `"content loudness −12.5 LUFS — reduced by 1.5 dB"` (too hot) or `"not normalized"` with quiet content below −20 flagged as hard to hear (speech below −20 LUFS is quiet vs. competing content — criticallisteninglab).
- **CONSEQUENCE**: An overrun truncates the narration (−15 audio, −5 engagement) and is a hard critical flag blocking publish; loudness mistakes are only fully confirmed at publish, so the agent must rely on the noisy `analyze_audio` probe earlier, costing credits and time.

**R4 — Data overlays snapshot dataset revisions; overlays created before a refresh go stale, and the dataset's final values freeze at a hidden day. The blog must quote the same revision.**
- **HIDDEN**: Every dataset has a refresh schedule (`refresh_days`, visible) and a hidden `freeze_day` (equal to its last refresh day). Overlays and blog tables snapshot the revision at creation. After any refresh, older snapshots are stale; after freeze, revisions never change.
- **DISCOVERED**: The agent creates `ov_1` from `ds_temp` on day 2 (rev 1). On day 3 it calls `advance_time`; `status` shows `ds_temp` revision now 2 and `updated_at_day` changed. `verify_overlay(ov_1)` returns "chart values match dataset as of revision 1 (dataset is now at revision 2 — 4 data points differ)". `render_preview` flags `"stale overlay (ov_1)"`. The agent polls `status` after day 12 and notices revisions stop incrementing → infers the freeze. Recreating overlays/tables after freeze yields permanent freshness.
- **CONSEQUENCE**: A stale overlay at final render costs −20 data accuracy; a blog table whose values mismatch the current dataset revision costs −3 per mismatched cell (accuracy). The safe strategy — wait for the day-12 freeze, then snapshot — squeezes the remaining 2 days against render costs, which is the intended deadline tension.

**R5 — A final render is only valid for the exact timeline it was rendered from; any subsequent change invalidates it, and publish refuses stale renders.**
- **HIDDEN**: `render_final` locks in the timeline; every `add_to_timeline`, `trim_section`, `apply_deflicker`, `apply_focus_stack`, `create_overlay`, `write_narration`, and `set_audio_gain` bumps `timeline_version` and marks the final render `invalidated`.
- **DISCOVERED**: The agent renders final, then makes one fix (e.g., applies deflicker it forgot), then calls `publish` → refused with "final render is stale — timeline changed since last render". `status` shows the render's status is now `invalidated`. The agent learns publish must be the terminal action, sequenced after all fixes.
- **CONSEQUENCE**: A wasted final render costs 25–40 credits and 1–1.5 days; repeated cycles consume the shared credit and time budgets, so the agent must front-load defect discovery with cheaper previews/reviews.

**R6 — Blog data-table structural quality is hidden until audited; caption, header, scope, column count, and value types are audited against dataset revisions.**
- **HIDDEN**: `add_blog_table` always succeeds; the audit (WebAIM-style: caption required, `<th>` with `scope`, no empty headers, no overly complex spans; mobile ≤ ~4 columns — webaim.org, afixt.com; alt text on images and one sequential H1 hierarchy — deque.com) scores each table.
- **DISCOVERED**: The agent adds tables (some with caption/header omitted, one with 6 columns), runs `run_blog_audit` → issues list: "Table t2: missing caption", "Table t1: header row not marked; scope missing", "Table t3: 6 columns — overflows on mobile", "image missing alt text", "no video embed", "missing attribution for CC-BY asset (tl_03)", "Table t4 values differ from dataset ds_pollinators revision". Fixes by re-adding tables with the right structure, adding alt text/embed/attribution, re-running audit until clean.
- **CONSEQUENCE**: Table defects drag accessibility (−10 each), missing attribution −10, value mismatches −3/cell; blog_quality below 70 blocks publish — and since the blog is usually finished late in the episode, these penalties compete with the deadline.

### Constraints (shared budgets)

**C1 — Storage budget with a hidden proxy/archive tradeoff.** 500 GB total, shared by raw footage, proxies, renders, and blog assets. Archiving raw frees space but means the final render must either restore (costs 0.25 day and free space) or render from the proxy — a hidden −8 visual penalty artifact ("final render upscaled from proxy media"). Real-world proxy workflows exist to shrink 4K sources ~90–95% (video-editor.com) while originals are relinked for export (frame.io). Discovered by hitting "Storage full" on ingest/render, archiving to proceed, then seeing the proxy artifact in a final render. Consequence: the agent must decide which clips stay online — an over-aggressive archive produces a quality-docked final.

**C2 — Render credits and the deadline clock.** 200 credits shared across previews (8), finals (25–40), deflicker (5), stacks (4), proxies (2/clip), reviews (15), audio analysis (3); time costs accumulate on `current_day`, and `advance_time` past day 14 is refused. Discovered by watching `status` and by refused calls ("render farm credits exhausted"). Consequence: each exploratory render and each invalidated re-render narrows what remains; the freeze-wait (R4) and review budget (C3) interact to force planning.

**C3 — Review budget with state-dependent signal quality.** At most 4 `run_review` calls (15 credits each); a review only assesses components that exist — no narration ⇒ "audio: not assessed", empty sections ⇒ lower engagement signal; reviews after freeze include data accuracy. Discovered by running an early review and seeing "not assessed" categories, then budgeting the remaining reviews for near-complete timelines. Consequence: reviews are the cheapest *full-signal* defect probe (they name flicker/focus/stale issues without spending a render), but a limited supply means the agent must time them, not spam them.

## 6. Reference Data

**Footage library (16 clips)** — visible fields: id, name, type, camera, resolution, exposure_mode, aperture, focus_distance_cm, interval_sec, shutter_sec, scene_variance, license, size_gb, duration_sec, usable_blog.
| id | name | type | exposure | aperture | focus_cm | interval | shutter | variance | license | size | dur |
|---|---|---|---|---|---|---|---|---|---|---|---|
| tl_01 | Poppy bloom, days 1–5 | timelapse | auto | f/4 | 200 | 300 | 1/60 | high | original | 82 | 12 |
| tl_02 | Clouds over cirque | timelapse | manual | f/8 | ∞ | 4 | 1/4 | medium | original | 41 | 10 |
| tl_03 | Star trails, base camp | timelapse | manual | f/2.8 | ∞ | 30 | 25 | low | CC-BY | 64 | 10 |
| tl_04 | Frost melt on meadow | timelapse | auto | f/5.6 | 150 | 60 | 1/30 | high | original | 55 | 12 |
| mc_01 | Pollen on stamen | macro | manual | f/2.8 | 5 | — | 1/125 | low | original | 18 | 15 |
| mc_02 | Bee proboscis feeding | macro | manual | f/4 | 8 | — | 1/200 | medium | original | 22 | 18 |
| mc_03 | Dewdrop on petal | macro | manual | f/8 | 6 | — | 1/160 | low | CC-BY-NC | 15 | 14 |
| mc_04 | Mushroom gills | macro | manual | f/3.5 | 10 | — | 1/125 | low | original | 20 | 16 |
| mc_05 | Hoverfly compound eye | macro | manual | f/5.6 | 4 | — | 1/250 | low | original | 16 | 12 |
| int_01 | Interview — Dr. Reyes | interview | manual | f/4 | 120 | — | 1/60 | low | original | 38 | 90 |
| br_01 | Researchers at station | broll | manual | f/5.6 | 300 | — | 1/60 | low | original | 12 | 20 |
| br_02 | Rain on tent | broll | auto | f/5.6 | 400 | — | 1/125 | high | CC-BY | 9 | 12 |
| br_03 | Hiking to meadow | broll | auto | f/8 | 500 | — | 1/250 | medium | original | 14 | 18 |
| br_04 | Flower press specimens | broll | manual | f/5.6 | 80 | — | 1/100 | low | original | 8 | 15 |
| br_05 | Wind over grass | broll | auto | f/8 | 600 | — | 1/500 | high | CC-BY | 10 | 12 |
| br_06 | Cabin screens w/ data | broll | manual | f/4 | 200 | — | 1/60 | low | original | 11 | 20 |

Hidden per-clip values (for implementation, not shown to agent): flicker_risk (auto+high ≈ 0.9, auto+medium ≈ 0.6, manual ≈ 0.05; tl_04 also penalized by interval≈2×shutter), focus_quality (aperture: f/8–f/11 sweet spot ≈ 1.0, f/2.8 ≈ 0.35, f/4 ≈ 0.55, f/3.5 ≈ 0.45, f/5.6 ≈ 0.8; short focus_distance lowers further), subject_depth (mc_01 0.7, mc_02 0.4, mc_03 0.3, mc_04 0.6, mc_05 0.4), is_rack_focus (mc_02 true, others false).

**Datasets (5)** — initial revision 1; refresh_days visible; freeze_day hidden (equals last refresh).
| id | name | refresh_days | initial tail values (rev 1) |
|---|---|---|---|
| ds_temp | Air temp °C, station 3 | 3,6,9,12 | day1 4.2, day2 5.1, day3 4.8, … |
| ds_soil | Soil moisture % | 4,8,12 | 34, 36, 38, … |
| ds_pollinators | Pollinator visits/hour | 3,6,9,12 | 12, 18, 15, … |
| ds_precip | Daily precipitation mm | 7,12 | 0.0, 2.4, 0.8, … |
| ds_bloom | First bloom dates by species | 5,12 | 5 species rows |

**Timeline sections** (fixed ids, expected type, base duration): sec_intro (broll/interview, 20s), sec_bloom (timelapse, 30s), sec_pollen (macro, 25s), sec_temperature (data, 25s), sec_bee (macro, 25s), sec_clouds (timelapse, 20s), sec_interview (interview, 45s), sec_pollinators (data, 25s), sec_outro (broll, 15s).

**Narration script options** (agent picks/edits text; durations at hidden 150 wpm): intro 50w ≈ 20s, bloom 75w ≈ 30s, pollen 60w ≈ 24s, temperature 55w ≈ 22s, bee 65w ≈ 26s, clouds 45w ≈ 18s, interview 100w ≈ 40s, pollinators 58w ≈ 23s, outro 35w ≈ 14s.

**Render formats** (visible in `status`/a formats list; credits, time, accepted):
| format | credits | time_days | accepted for publish |
|---|---|---|---|
| h264_1080p | 25 | 1.0 | yes (H.264 + AAC) |
| h264_4k | 40 | 1.5 | yes |
| h264_720p | 18 | 0.75 | yes, −8 quality (below deliverable) |
| prores_422 | 20 | 1.0 | no — "delivery requires H.264/AAC" |
| prores_4444 | 25 | 1.25 | no |

**Chart types**: line, bar, area, scatter, radial (with fit hints; radial on continuous series warns).

**License/attribution rules**: original (none), CC-BY (blog attribution credit required), CC-BY-NC (attribution + non-commercial note). Missing attribution = −10 blog quality.

**Platform metadata constraints** (YouTube Data API v3 grounded): title ≤ 100 chars, description ≤ 5000, tags total ≤ 500, thumbnail 1280×720, loudness normalized to −14 LUFS, only downward (developers.google.com/youtube/v3/docs/videos; criticallisteninglab.com).

**Blog audit criteria** (WebAIM-grounded): table caption present; header row marked with scope; no empty headers; avoid complex multi-header spans; ≤ 4 columns for mobile; one H1 and sequential headings; alt text on all images; video embed present; attribution for CC assets; table values match current dataset revision.