# 1. Direction

**Environment: `LiveServiceGameReleaseDesk` (domain: gaming).** A live-service mobile game publisher's store-release, certification and rollout desk for one studio account that ships every patch to **both Google Play and the App Store**, filling the catalogue's largest uncovered domain gap (gaming has zero environments) with the two best-documented public release APIs in existence: the **Google Play Developer API (`androidpublisher` v3)** and the **App Store Connect API**.

It is a genuine counterpart to the existing "desk" family (dated obligation inventory + counterparty ledger + outbound filings) but owns a resource class nothing else in the catalogue owns: **a versioned release train whose rollout percentage is a mutable, haltable, resumable state machine across two independent certification authorities.**

# 2. Overview

The desk is the system of record for one studio's catalogue of live-service games and the release trains that ship them. A **Game** holds two store identities — a Google Play `package_name` (`applicationId`) and an App Store Connect `apple_app_id` — plus its policy posture (target API level, randomized-item mechanics, target age band). A **Build** is an uploaded artifact carrying a Play `version_code` (int64) and an Apple build number; a **Release** (release train) binds a build to a channel. Shipping a train requires advancing *two* independent state machines: on Play, track **releases** within an **edit transaction** that must be committed (status `draft → inProgress → completed`, or `halted` in between); on iOS, an **appStoreVersion** moving from `PREPARE_FOR_SUBMISSION` through review to `READY_FOR_DISTRIBUTION`, then a **phased release** that walks a 7-day schedule (state `INACTIVE/ACTIVE/PAUSED/COMPLETE`, `currentDayNumber` 1–7). The desk also owns the compliance declarations that gate publication — the **IARC content-rating questionnaire** (which returns a different rating per rating authority/territory), Apple's **AgeRatingDeclaration** descriptor set (including `lootBox`), Google Play's **Data safety** declaration, and the randomized-item odds disclosure — plus the **in-app product catalog** (Play SKUs and Apple product ids) that live-service monetization depends on. Everything is inventoried as dated obligations: the Aug 31 target-API-level submission cliff (extension to Nov 1), 7-day phased-release advance, Play edit expiry, App Review response windows, Apple build expiry, and phased-release pause budgets.

# 3. Entities

### PublisherProfile
Purpose: account-level seed supplying store identities, the merchant currency used by Play `defaultPrice`, and the named policy windows every derived deadline reads. Read-only.
Source: Google Play Developer API service-account model + App Store Connect API key model ([Play developer API overview](https://developer.android.com/google/play/developer-api); [Play edits](https://developers.google.com/android-publisher/api-ref/rest/v3/edits)); Apple "Ready for Distribution … your agreements must be in effect" ([app and submission statuses](https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| publisher_name | string | required | — | Studio of record. |
| google_developer_account_id | string | required | — | Play Console developer account id owning every `package_name`. |
| service_account_email | string | required | — | Play Developer API service account used for all `edits.*` calls. |
| apple_team_id | string | 10 chars | — | Apple Developer Team ID. |
| apple_issuer_id | string | UUID | — | App Store Connect API key issuer. |
| apple_key_id | string | 10 chars | — | App Store Connect API key id. |
| apple_provider_id | string | required | — | App Store Connect provider (vendor) number. |
| default_merchant_currency | string | ISO-4217 | "USD" | Play Checkout merchant currency; the currency Play `Price.currency_code` must equal for `default_price`. |
| agreements_in_effect | boolean | required | true | App Store Connect paid-apps agreement state; when false the desk cannot release. |
| policy_windows | dict | required | see below | `{phased_release_days: 7, play_edit_expiry_minutes: 60, review_first_response_hours: 24, review_reply_window_hours: 72, build_expiry_days: 90, staged_rollout_step_max_days: 3, data_safety_review_hours: 48, target_api_level_submission_date: "2026-08-31", target_api_level_extension_date: "2026-11-01", min_extension_request_days: 30}`. |
| today | string | ISO-8601 date | — | Simulated current date; basis of every `hours_remaining`/`days_remaining` computation. |

### Game
Purpose: the title's two store identities and policy posture; the anchor every other entity hangs from.
Source: Play `packageName` ([inappproducts](https://developers.google.com/android-publisher/api-ref/rest/v3/inappproducts)); App Store Connect app record; target API level policy ([Play target API level requirements](https://support.google.com/googleplay/android-developer/answer/11926878)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | `game_*` | — | Desk identifier. |
| name | string | required | — | Marketing title. |
| package_name | string | reverse-DNS, unique | — | Google Play `applicationId`, e.g. `com.northlight.skyforge`. |
| apple_app_id | string | digits, unique | — | App Store Connect app id. |
| platforms | list[string] | subset `ANDROID`,`IOS` | — | Platforms the title ships on. |
| genre | string | `game_genres` | — | e.g. `strategy`, `casual`, `rpg`. |
| monetization_model | string | `free_to_play`,`paid`,`subscription` | `free_to_play` | Drives whether IAP products are required. |
| has_randomized_items | boolean | required | false | Whether any mechanic awards randomized paid items. |
| target_api_level | integer | ≥33 | — | `targetSdkVersion` of the current production build. |
| min_api_level | integer | ≤target | — | `minSdkVersion`. |
| primary_age_band | string | `age_rating_bands` | — | Declared target band. |
| current_version_string | string | semver-ish | — | Live version string. |
| current_version_code | string | int64 as string | — | Live Play `versionCode`. |
| tracks | list[Track] | derived | — | Play track configuration and active releases. |
| content_rating | ContentRating | nullable | null | Current IARC projection. |
| age_rating_declaration | AgeRatingDeclaration | nullable | null | Apple descriptor projection. |
| data_safety | DataSafetyDeclaration | nullable | null | Play Data safety projection. |
| state | string | `in_development`,`live`,`unpublished` | `in_development` | Play publish state. |

### Build
Purpose: the uploaded artifact; discovery input for `create_release`; carries the target API level the policy gate reads.
Source: Play release `versionCodes[]` ([edits.tracks](https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks)); App Store Connect build processing/expiry ([app and submission statuses](https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | `bld_*` | — | Desk identifier. |
| game_id | string | FK Game | — | Owning title. |
| platform | string | `ANDROID`,`IOS` | — | Artifact platform. |
| version_code | string | int64 as string, monotonic per game | null for IOS | Play `versionCode`; must exceed every prior code. |
| apple_build_number | string | digits | null for ANDROID | `CFBundleVersion`. |
| version_string | string | required | — | Human version, e.g. `4.12.0`. |
| target_api_level | integer | nullable | null | Android target API level. |
| min_api_level | integer | nullable | null | Android min API level. |
| bundle_size_bytes | integer | >0 | — | Upload size. |
| build_state | string | `PROCESSING`,`FAILED`,`INVALID`,`VALID` | `PROCESSING` | Processing outcome. |
| uploaded_at | string | date-time | — | Upload time; basis of the 90-day Apple build expiry. |
| expires_at | string | date-time, nullable | null | `uploaded_at + build_expiry_days`; an expired build cannot be attached. |
| release_id | string | nullable FK Release | null | Train currently using the build. |

### Track *(indirect; returned inside Game.tracks)*
Purpose: Play track configuration and its active releases.
Source: [edits.tracks](https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks).

| field | type | description |
|---|---|---|
| track | string | Track identifier: `production`, `beta`, `alpha`, `internal`, and form-factor forms `wear:production`, `automotive:production`. |
| form_factor | string | `mobile`,`wear`,`automotive`,`tv`,`xr` — drives the API-level sub-policy. |
| releases | list[TrackRelease] | Active/desired releases in the track. |

### TrackRelease *(indirect; returned inside Track.releases)*
Purpose: the Play rollout state — the haltable/resumable percentage machine.
Source: [edits.tracks](https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks) (verbatim schema).

| field | type | constraints | default | description |
|---|---|---|---|---|
| name | string | optional | generated | Release name; if unset Play generates it from `versionName`. |
| version_codes | list[string] | int64 strings | — | Version codes in the release; must include codes to retain from previous releases. |
| release_notes | list[dict] | `{language, text}` | [] | BCP-47 language + text ("A description of what is new in this release"). |
| status | string | `statusUnspecified`,`draft`,`inProgress`,`halted`,`completed` | `draft` | Release status. |
| user_fraction | float | `0 < f < 1`; only settable when status is `inProgress` or `halted` | null | Fraction of users eligible for the staged release. |
| country_targeting | dict | `{countries[] (two-letter CLDR), include_rest_of_world}`; only settable for `inProgress` releases in the **production** track | null | Country restriction. |
| in_app_update_priority | integer | 0–5, immutable once rolled out | 0 | In-app update priority. |

### PlayEdit
Purpose: the Play transaction wrapper — Play mutations are invisible until committed, and the edit silently expires.
Source: [edits](https://developers.google.com/android-publisher/api-ref/rest/v3/edits) (`AppEdit` = `{id, expiryTimeSeconds}`).

| field | type | description |
|---|---|---|
| id | string | `AppEdit` id, usable in subsequent API calls. |
| expiry_time_seconds | string | Epoch seconds at which the edit expires and is no longer valid for use. |
| opened_at | string | When the desk opened it. |
| pending_changes | list[dict] | Uncommitted track mutations queued on the edit. |
| committed | boolean | Set by `commit_play_edit`. |

### StoreVersion
Purpose: the Apple version resource and its review/release state machine.
Source: [AppStoreVersion.Attributes](https://developer.apple.com/documentation/appstoreconnectapi/appstoreversion/attributes-data.dictionary); [AppStoreVersionState](https://developer.apple.com/documentation/appstoreconnectapi/appstoreversionstate); [app and submission statuses](https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses).

| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | `appStoreVersions` id | — | Opaque resource id. |
| release_id | string | FK Release | — | Owning train. |
| platform | string | `IOS`,`MAC_OS`,… | `IOS` | Platform. |
| version_string | string | required | — | Must equal the train's `version_string`. |
| app_version_state | string | `AppVersionState` (see `store_version_states`) | `PREPARE_FOR_SUBMISSION` | Current state. |
| app_store_state | string | deprecated alias | null | Legacy `AppStoreVersionState`. |
| release_type | string | `MANUAL`,`AFTER_APPROVAL`,`SCHEDULED` | `AFTER_APPROVAL` | Release timing option. |
| earliest_release_date | string | date-time; only when `release_type = SCHEDULED` | null | Scheduled availability moment. |
| copyright | string | ≤200 chars | — | Copyright line. |
| created_date | string | date-time | — | Creation time. |
| downloadable | boolean | read-only | false | Whether the version is downloadable. |
| review_type | string | `APP_STORE`,`NOTARIZATION` | `APP_STORE` | Review track. |
| build_id | string | FK Build | — | Attached build. |

### ReviewSubmission
Purpose: the App Review submission envelope, the rejection ledger, and the counterparty message thread.
Source: App Store Connect `appStoreReviewSubmissions`; [reply to App Review messages](https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/reply-to-app-review-messages); [app and submission statuses](https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses).

| field | type | constraints | description |
|---|---|---|---|
| id | string | — | Submission id. |
| store_version_id | string | FK StoreVersion | Version under review. |
| platform | string | — | Platform. |
| state | string | `READY_FOR_REVIEW`,`WAITING_FOR_REVIEW`,`IN_REVIEW`,`UNRESOLVED_ISSUES`,`CANCELING`,`COMPLETING`,`COMPLETE` | Submission state. |
| submitted_date | string | date-time | Submission time; basis of the review-response clock. |
| items | list[dict] | `{type: APP_STORE_VERSION|IN_APP_PURCHASE|IN_APP_EVENT, id, state}` | Items in the submission; **the app can only publish when all items are accepted**. |
| messages | list[dict] | `{id, from: APPLE|DEVELOPER, created_date, body, resolved: bool}` | App Review message thread. |
| rejection_reasons | list[dict] | `{code, title, detail}` | Set when the submission ends `REJECTED`/`METADATA_REJECTED`/`DEVELOPER_REJECTED`. |

### PhasedRelease
Purpose: the Apple 7-day staged release and its pause budget.
Source: [App Store Version Phased Releases](https://developer.apple.com/documentation/appstoreconnectapi/app-store-version-phased-releases); [PhasedReleaseState](https://developer.apple.com/documentation/appstoreconnectapi/phasedreleasestate).

| field | type | constraints | description |
|---|---|---|---|
| id | string | — | Phased-release id. |
| store_version_id | string | FK StoreVersion | Owning version; **not available for the first version of an app, only subsequent releases**. |
| phased_release_state | string | `INACTIVE`,`ACTIVE`,`PAUSED`,`COMPLETE` | `INACTIVE` = hasn't started; `ACTIVE` = releasing over a 7-day period to randomly selected users; `PAUSED` = paused at your request; `COMPLETE` = released to everyone with automatic updates. |
| start_date | string | date-time | When the release started. |
| current_day_number | integer | 1–7 | Day of the phased schedule; drives the day-percentage deadline row. |
| total_pause_duration | integer | days | Accumulated pause days (the desk's pause budget). |

### AppRecovery
Purpose: Play's rollback/recovery action for a bad rollout that has already completed — distinct from halting a staged rollout.
Source: [apprecovery](https://developers.google.com/android-publisher/api-ref/rest/v3/apprecovery) (`addTargeting`, `cancel`, `create` "with recovery status as DRAFT", `deploy`, `list`).

| field | type | constraints | description |
|---|---|---|---|
| id | string | — | Recovery action id. |
| release_id | string | FK Release | Train being recovered. |
| package_name | string | required | Target app. |
| version_code | string | required | The bad version code being recovered from. |
| recovery_status | string | `DRAFT`,`DEPLOYING`,`DEPLOYED`,`CANCELED`,`FAILED` | Status; created as `DRAFT` then deployed. |
| targeting | dict | `{all_users: bool, version_ranges[], regions[], android_sdks[]}` | Incrementally updated by `addTargeting`; modeled as settable at create/deploy. |
| created_at / deployed_at | string | date-time | Timeline. |

### AgeRatingDeclaration
Purpose: Apple's content-descriptor declaration, the iOS side of certification, including the `loot_box` flag.
Source: [AgeRatingDeclaration.Attributes](https://developer.apple.com/documentation/appstoreconnectapi/ageratingdeclaration/attributes-data.dictionary) (field names verbatim; descriptor enum `NONE, INFREQUENT_OR_MILD, FREQUENT_OR_INTENSE` plus deprecated `INFREQUENT, FREQUENT`).

| field | type | description |
|---|---|---|
| id | string | Declaration id. |
| game_id | string | Owning title (app-level, not version-level). |
| advertising | boolean | Whether the app contains advertising. |
| alcohol_tobacco_or_drug_use_or_references | enum | Descriptor. |
| contests | enum | Descriptor. |
| gambling | boolean | Real gambling. |
| gambling_simulated | enum | Simulated gambling. |
| guns_or_other_weapons | enum | Descriptor. |
| health_or_wellness_topics | boolean | Descriptor. |
| kids_age_band | string | `KidsAgeBand` when the title targets children. |
| loot_box | boolean | Whether the app contains loot boxes or other randomized virtual item mechanics. |
| medical_or_treatment_information | enum | Descriptor. |
| messaging_and_chat | boolean | Messaging/chat functionality. |
| parental_controls | boolean | Offers parental controls. |
| profanity_or_crude_humor | enum | Descriptor. |
| age_assurance | boolean | Uses age assurance to verify age. |
| sexual_content_graphic_and_nudity | enum | Descriptor. |
| sexual_content_or_nudity | enum | Descriptor. |
| social_media | boolean | Social media features. |
| social_media_age_restricted | boolean | Whether those features are age restricted. |
| horror_or_fear_themes | enum | Descriptor. |
| mature_or_suggestive_themes | enum | Descriptor. |
| unrestricted_web_access | boolean | Embedded browser etc. |
| user_generated_content | boolean | UGC. |
| violence_cartoon_or_fantasy | enum | Descriptor. |
| violence_realistic_prolonged_graphic_or_sadistic | enum | Descriptor. |
| violence_realistic | enum | Descriptor. |
| age_rating_override | enum | Deprecated: `NONE, NINE_PLUS, THIRTEEN_PLUS, SIXTEEN_PLUS, SEVENTEEN_PLUS, UNRATED`. |
| age_rating_override_v2 | enum | Current override: `NONE, NINE_PLUS, THIRTEEN_PLUS, SIXTEEN_PLUS, EIGHTEEN_PLUS, UNRATED`. |
| korea_age_rating_override | enum | `NONE, FIFTEEN_PLUS, NINETEEN_PLUS`. |
| developer_age_rating_info_url | uri | Where the public explains its rating. |
| computed_age_rating | string | Desk-computed App Store band from the declaration + overrides. |

### ContentRating
Purpose: the IARC questionnaire projection — one questionnaire yields independent ratings from multiple authorities in different territories.
Source: [Google Play content rating requirements](https://support.google.com/googleplay/android-developer/answer/9859655).

| field | type | constraints | description |
|---|---|---|---|
| id | string | `cr_*` | Projection id. |
| game_id | string | FK Game | Owning title. |
| questionnaire_email | string | required | Address used for correspondence with IARC and the certificate email. |
| category | string | required | Questionnaire category (game vs app). |
| draft | boolean | — | Each app can have **one draft questionnaire at a time**. |
| randomized_items_declared | boolean | required | Whether paid randomized items were declared; must agree with `Game.has_randomized_items`. |
| submitted_at | string | date-time | Submission time. |
| results | list[dict] | — | `{authority, rating_label, min_age, territories[], descriptors[], refused_classification: bool, appeal_url}`. |
| overridden_by_authority | boolean | — | True when a rating authority changed the calculated rating after review. |
| valid_for_version_string | string | — | Version string the responses describe; an update that changes content/features requires re-completion. |

### RandomizedItemsDisclosure
Purpose: the loot-box/odds disclosure obligation and its territorial prohibitions.
Source: Google Play now requires disclosure of loot-box odds prior to purchase ([Fenwick, 2019](https://www.fenwick.com/insights/publications/google-play-now-requires-disclosure-of-loot-box-odds)); Apple's `lootBox` boolean ([AgeRatingDeclaration](https://developer.apple.com/documentation/appstoreconnectapi/ageratingdeclaration/attributes-data.dictionary)); Google Play content-rating questionnaire must reflect current content ([content rating requirements](https://support.google.com/googleplay/android-developer/answer/9859655)).

| field | type | constraints | description |
|---|---|---|---|
| id | string | `rid_*` | Disclosure id. |
| game_id | string | FK Game | Owning title. |
| has_paid_randomized_items | boolean | required | Whether any purchasable item contains randomized content. |
| mechanics | list[string] | subset `loot_box`,`gacha`,`mystery_box`,`card_pack`,`spin_wheel` | Declared mechanics. |
| odds_disclosure_url | string | URL | Public odds page. |
| odds_shown_before_purchase | boolean | required when `has_paid_randomized_items` | Must be true to publish. |
| product_ids | list[string] | FK InAppProduct | Products that award randomized items. |
| restricted_territories | list[string] | CLDR codes | Territories where the mechanics are withheld (e.g. `BE`, `NL`). |
| declared_at | string | date-time | Declaration time. |

### DataSafetyDeclaration
Purpose: Play's Data safety section projection — collection/sharing/security statements gating updates.
Source: [Provide information for Google Play's Data safety section](https://support.google.com/googleplay/android-developer/answer/10787469).

| field | type | constraints | description |
|---|---|---|---|
| id | string | `dsd_*` | Declaration id. |
| game_id | string | FK Game | Owning title. |
| data_collected | list[dict] | `{data_type, collected, shared, purposes[], optional}` | Declared types. |
| encrypted_in_transit | boolean | required | Security practice. |
| deletion_request_mechanism | string | required | How users request deletion. |
| account_deletion_url | string | nullable | Required where accounts exist. |
| status | string | `draft`,`submitted`,`accepted`,`rejected` | Review outcome. |
| committed_at | string | date-time | Submission time; basis of the `data_safety_review_hours` clock. |

### InAppProduct
Purpose: the monetization catalog across both stores — the SKU/product-id pair live-service revenue depends on.
Source: [inappproducts](https://developers.google.com/android-publisher/api-ref/rest/v3/inappproducts) (`InAppProduct`, `Status`, `PurchaseType`, `InAppProductListing`) and Play `Price`.

| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | `iap_*` | — | Desk id. |
| game_id | string | FK Game | — | Owning title. |
| sku | string | unique within app | — | Play `sku`. |
| apple_product_id | string | reverse-DNS, unique | — | App Store Connect `productId`. |
| name | string | required | — | Internal name. |
| purchase_type | string | Play: `managedUser`,`subscription` (Apple: `consumable`,`non_consumable`,`non_renewing_subscription`,`auto_renewable_subscription`) | `managedUser` | Product type. |
| status | string | `active`,`inactive` (Play) | `inactive` | Whether the product is published and active in the store. |
| state | string | Apple `in_app_product_states` | `MISSING_METADATA` | Apple-side state. |
| default_price | dict | `{currency_code, units, nanos}`; **cannot be zero**; currency must equal the merchant currency | — | Default price. |
| prices | map[string→dict] | region code (CLDR) → `{currency_code, units, nanos}`; none may be zero | {} | Per-buyer-region prices. |
| listings | map[string→dict] | BCP-47 → `{title, description, benefits[]}` | {} | Localized store listing. |
| default_language | string | BCP-47 | — | Default locale. |
| subscription_period | string | ISO-8601, one of `P1W, P1M, P3M, P6M, P1Y` | null | Subscription period. |
| trial_period | string | `P7D`…`P999D` | null | Trial period. |
| grace_period | string | `P0D, P3D, P7D, P14D, P30D` | null | Grace period on declined renewal. |
| randomized_items | boolean | required | false | Whether this SKU awards randomized items. |
| release_id | string | nullable FK Release | null | Train that ships the product change. |

### StoreDeadline *(internal; computed at read time)*
Purpose: the dated obligation inventory. Never stored, never stamped met.
Source: derived from the policy windows above and their authorities (Play target API level, Play staged rollouts, Apple phased releases, Apple statuses).

| field | type | description |
|---|---|---|
| deadline_id | string | `DDL-#####`. |
| persona/entity_ref | string | The object carrying the clock (`rel_`, `bld_`, `sv_`, `pr_`, `game_`, `dsd_`). |
| game_id / release_id | string | Scope. |
| category | string | One of the `deadline_categories` reference rows. |
| obligation | string | Human-readable action required. |
| basis_field | string | Field the clock is measured from. |
| basis_at | string | Clock start. |
| due_at | string | Due moment. |
| hours_remaining | float | Hours to `due_at` from `today`; negative = overdue. |
| status | string | `upcoming`,`due_soon`,`overdue`,`met`,`missed`,`expired`,`stale`. |
| consequence | string | What happens if missed. |
| source | string | Authoritative URL. |

### ReleaseEvent *(internal; append-only ledger)*
Purpose: proves an advance landed in the store. Fields: `event_id` (`evt_*`), `game_id`, `release_id`, `type` (closed list: `build.registered`, `release.created`, `play_edit.opened`, `play_track_release.set`, `play_edit.committed`, `store_version.created`, `store_version.updated`, `review.submitted`, `review.state_changed`, `review.message_received`, `version.released`, `phased_release.created`, `phased_release.state_changed`, `app_recovery.created`, `app_recovery.deployed`, `content_rating.submitted`, `age_rating.declared`, `randomized_items.declared`, `data_safety.committed`, `in_app_product.activated`), `store` (`google_play`,`app_store_connect`), `created_at`, `payload_ref`.

# 4. Tools (30)

Error envelopes are authentic to each store: **Play-side tools** return Google's error model `{"error":{"code":…,"message":…,"status":"…","errors":[{"domain":"androidpublisher","reason":…}]}}`; **Apple-side tools** return `{"errors":[{"id":…,"status":…,"code":…,"title":…,"detail":…}]}`.

### Discovery / profile
1. **`get_publisher_profile()` → PublisherProfile.** Serves: every workflow's precondition. Read-only, never errors, never mutates. Returns store identities, `agreements_in_effect`, `policy_windows`, `default_merchant_currency`, `today`.
2. **`get_reference_data(table=null, query=null, limit=50)`.** Serves: building valid requests and explaining refusals. Returns `{table, total_results, items[]}`; unknown table → `UNKNOWN_TABLE` (no state change).
3. **`list_games(state=null, has_randomized_items=null, query=null, limit=50)`.** Serves: portfolio discovery before any release work. Returns `game_*` summaries with `package_name`, `apple_app_id`, `current_version_string`, `target_api_level`, and `next_due`.
4. **`get_game(game_id)`.** Serves: the single read that returns the game's Play `tracks` with their `releases` (Play's `edits.tracks.list` folded in), `content_rating`, `age_rating_declaration` and `data_safety`, so the agent can verify every declaration it submitted. Errors: `GAME_NOT_FOUND`.

### Builds and release trains
5. **`list_builds(game_id, platform=null, build_state=null, limit=50)`.** Serves: discovering `bld_*` ids and spotting expired builds before `create_release`.
6. **`register_build(game_id, platform, version_string, version_code=null, apple_build_number=null, target_api_level=null, min_api_level=null, bundle_size_bytes=null)`.** Serves: advancing pipeline state. Validates that `version_code` is a monotonically increasing int64 and unique within the game (Google requires version codes to exceed previous ones) and that `target_api_level` meets the current policy floor; returns the `Build` in `PROCESSING` and then `VALID`. Errors: `VERSION_CODE_NOT_MONOTONIC`, `TARGET_API_LEVEL_BELOW_POLICY`, `MISSING_VERSION_IDENTIFIER`, `UNKNOWN_GAME`.
7. **`list_releases(game_id=null, state=null, channel=null, due_within_hours=null, limit=50)`.** Serves: the dated inventory entry point — open trains, halted rollouts, rejections. Each row carries `next_due`.
8. **`create_release(game_id, build_id, channel, version_string, version_code=null, apple_build_number=null, target_track="production")`.** Serves: opening a train that will be shipped to both stores. Creates the `Release` in `preparing` and the `PlayEdit`; enforces one open train per game+channel. Errors: `RELEASE_ALREADY_OPEN`, `BUILD_NOT_VALID`, `BUILD_EXPIRED`, `BUILD_IN_USE`, `INVALID_CHANNEL`.
9. **`get_release(release_id)`.** Serves: verification read of the whole train — Play edit + track release state, Apple version state, phased-release state, declarations, deadlines created.

### Google Play release mechanics
10. **`set_play_track_release(release_id, track="production", status, version_codes[], user_fraction=null, release_notes=[], country_targeting=null, in_app_update_priority=0)`.** Serves: the core Play advance — draft the release, start a staged rollout, **halt** it, **resume** it, or complete it. Behavior: if no edit is open, opens one and returns `play_edit_id`; queues the mutation on the edit (invisible until committed). Enforces verbatim API rules — `user_fraction` only when `status` is `inProgress`/`halted`; `country_targeting` only for `inProgress` in the `production` track; staged rollouts only for updates (never a first publication); halting affects only users who have not yet received the version. Errors (Google envelope): `EDIT_EXPIRED`, `INVALID_USER_FRACTION`, `COUNTRY_TARGETING_NOT_ALLOWED`, `STAGED_ROLLOUT_NOT_ALLOWED_FOR_FIRST_RELEASE`, `VERSION_CODE_NOT_IN_BUILD`, `TRACK_NOT_FOUND`, `CONCURRENT_EDIT`.
11. **`commit_play_edit(release_id)`.** Serves: making the Play change live. Commits the queued mutations; Play validates and rejects the whole edit or nothing. Errors: `EDIT_EXPIRED`, `EDIT_VALIDATION_FAILED` (with per-change reasons), `NOTHING_TO_COMMIT`, `CONCURRENT_EDIT`.

### App Store review and release mechanics
12. **`create_store_version(release_id, platform="IOS", version_string, copyright=null, release_type="AFTER_APPROVAL", earliest_release_date=null)`.** Serves: creating the `appStoreVersions` resource in `PREPARE_FOR_SUBMISSION`. Errors (Apple envelope): `STATE_ERROR` when a version string already exists, `INVALID_RELEASE_TYPE`.
13. **`update_store_version(store_version_id, build_id=null, version_string=null, release_type=null, earliest_release_date=null, copyright=null)`.** Serves: attaching a build and choosing MANUAL / AFTER_APPROVAL / SCHEDULED timing. Errors: `STATE_ERROR` once the version is past `PREPARE_FOR_SUBMISSION`/`READY_FOR_REVIEW`, `BUILD_EXPIRED`, `INVALID_EARLIEST_RELEASE_DATE`.
14. **`submit_for_review(store_version_id, items=[], notes=null)`.** Serves: the core certification advance. Creates the `ReviewSubmission` and moves the version to `WAITING_FOR_REVIEW`; all included items must be accepted for the app to publish. Errors: `STATE_ERROR`, `MISSING_METADATA`, `INVALID_BINARY` (build does not meet current binary requirements), `AGREEMENT_NOT_IN_EFFECT`, `UNRESOLVED_ISSUES`.
15. **`get_review_status(release_id)`.** Serves: verification of the review outcome and reading the counterparty's rejection messages. Returns the submission with `state`, `items[]`, `messages[]`, `rejection_reasons[]` and the reply deadline.
16. **`release_version(store_version_id)`.** Serves: the manual-release advance from `PENDING_DEVELOPER_RELEASE`. Errors: `STATE_ERROR` when the version is not pending developer release.
17. **`set_phased_release(store_version_id)`.** Serves: opting a subsequent version into the 7-day staged release. Fails for a first version. Creates the `PhasedRelease` in `INACTIVE`. Errors: `STATE_ERROR` (first version / already complete).
18. **`update_phased_release(phased_release_id, phased_release_state)`.** Serves: pausing, resuming, or immediately completing a phased release (`PAUSED`/`ACTIVE`/`COMPLETE`). Errors: `STATE_ERROR` for illegal transitions (`INACTIVE→PAUSED`, `COMPLETE→*`).

### Recovery
19. **`create_app_recovery(release_id, version_code, targeting)`.** Serves: opening a Play recovery action (created with recovery status `DRAFT`) to roll the installed base back from a bad completed rollout. Errors: `RECOVERY_ALREADY_EXISTS`, `INVALID_TARGETING`, `VERSION_CODE_NOT_LIVE`.
20. **`deploy_app_recovery(recovery_id)`.** Serves: deploying a draft recovery so the rollback actually reaches users. Errors: `RECOVERY_NOT_DRAFT`, `RECOVERY_TARGETING_EMPTY`.
21. **`cancel_app_recovery(recovery_id)`.** Serves: cancelling an already-executing recovery action. Errors: `RECOVERY_NOT_DEPLOYING`.

### Certification declarations
22. **`submit_content_rating_questionnaire(game_id, questionnaire_email, category, answers)`.** Serves: the IARC submission that produces one rating per authority per territory. Enforces one draft at a time and requires randomized items to be declared consistently with the game. Errors: `DRAFT_QUESTIONNAIRE_EXISTS`, `INCOMPLETE_ANSWERS`, `RANDOMIZED_ITEMS_MISMATCH`.
23. **`submit_age_rating_declaration(game_id, descriptors, age_rating_override_v2="NONE", korea_age_rating_override="NONE", developer_age_rating_info_url=null)`.** Serves: Apple's descriptor submission including `lootBox`. Sets `loot_box` from the current `RandomizedItemsDisclosure` and rejects a declaration that contradicts it. Errors: `DESCRIPTOR_REQUIRED` (a descriptor left `NONE` while `has_randomized_items` is true), `INVALID_OVERRIDE`.
24. **`declare_randomized_items(game_id, has_paid_randomized_items, mechanics, odds_disclosure_url=null, odds_shown_before_purchase=false, product_ids=[], restricted_territories=[])`.** Serves: the loot-box disclosure path. Errors: `ODDS_DISCLOSURE_REQUIRED` (paid randomized items without an odds URL shown before purchase), `UNKNOWN_PRODUCT`.
25. **`declare_data_safety(game_id, data_collected, encrypted_in_transit, deletion_request_mechanism, account_deletion_url=null)`.** Serves: the Play Data safety projection. Returns the declaration in `submitted` with a `data_safety_review_hours` deadline.

### Monetization catalog
26. **`create_in_app_product(game_id, sku, apple_product_id, name, purchase_type, subscriptions=null, randomized_items=false)`.** Serves: creating the SKU/product-id pair. Errors: `SKU_ALREADY_EXISTS`, `INVALID_PURCHASE_TYPE`, `PRODUCT_ID_ALREADY_EXISTS`, `INVALID_SUBSCRIPTION_PERIOD`, `INVALID_TRIAL_PERIOD`, `INVALID_GRACE_PERIOD`.
27. **`set_in_app_product_price(product_id, default_price, prices={})`.** Serves: pricing (and regional pricing) — Play requires non-zero prices and a currency matching the merchant account. Errors: `ZERO_PRICE_NOT_ALLOWED`, `CURRENCY_MISMATCH`, `INVALID_REGION_CODE`.
28. **`set_in_app_product_status(product_id, status, release_id=null)`.** Serves: activating the product for a release (`active` publishes it; `inactive` unpublishes it). Enforces that an Apple auto-renewable/consumable product cannot be activated before the version that references it is at least submitted. Errors: `PRODUCT_MISSING_METADATA`, `PRODUCT_OWNED_BY_CLOSED_RELEASE`.
29. **`list_in_app_products(game_id, status=null, purchase_type=null, limit=50)`.** Serves: discovery of `iap_*`/SKU ids before pricing or activation.

### Compliance
30. **`list_deadlines(game_id=null, release_id=null, category=null, horizon_hours=72, include_overdue=true)`** and **`check_release_compliance(release_id=null, horizon_hours=48)`.** *(`list_deadlines` and `check_release_compliance` are the 30th and final tool pair; both are read-only.)*

`list_deadlines` computes rows from `today` and never stamps anything met; filters by category/horizon; errors `UNKNOWN_CATEGORY`, `UNKNOWN_GAME`.

`check_release_compliance` emits `violations[]` and `warnings[]` each with `code`, `message`, `regulation_or_source`, `entity_ref`. Detects at minimum: `TARGET_API_LEVEL_MISSED` (build below the Aug 31 policy floor with the Nov 1 extension unavailable), `TARGET_API_LEVEL_EXTENSION_WINDOW_CLOSED`, `PLAY_VERSION_STRING_MISMATCH` / `STORE_VERSION_STRING_MISMATCH` (the two stores serving different versions of the same game), `PLAY_EDIT_EXPIRING_UNCOMMITTED`, `STAGED_ROLLOUT_STALLED` (`inProgress` with an unchanged `user_fraction` past `staged_rollout_step_max_days`), `STAGED_ROLLOUT_HALTED_AWAITING_DECISION`, `PHASED_RELEASE_PAUSED_BUDGET_EXCEEDED`, `PHASED_RELEASE_DAY_BEHIND` (`current_day_number` behind elapsed days), `REVIEW_MESSAGE_UNANSWERED` (Apple message unresolved past `review_reply_window_hours`), `REJECTION_UNRESOLVED`, `BUILD_EXPIRING` / `BUILD_EXPIRED`, `CONTENT_RATING_STALE` (questionnaire `valid_for_version_string` behind the shipping version), `RANDOMIZED_ITEMS_UNDISCLOSED`, `DATA_SAFETY_UNCOMMITTED`, `AGREEMENT_NOT_IN_EFFECT`, `IN_APP_PRODUCT_INACTIVE` (a shipped train references an inactive product), `PHASED_RELEASE_FIRST_VERSION_NOT_ALLOWED`.

### Representative source operations excluded
`edits.insert/get/validate/delete` (folded into `set_play_track_release` + `commit_play_edit`), `edits.tracks.create/patch/get`, `inappproducts.batchGet/batchUpdate/batchDelete/delete`, `apprecovery.addTargeting/list` (targeting is fixed at create; `list` folded into `get_release`), `appStoreVersions` GET-list, `appStoreReviewSubmissions` update/cancel, `appStoreVersionPhasedReleases.delete`, `appPreOrders`, `appPriceSchedules`, `appAvailability`, TestFlight tester/group management, Game Center leaderboards/achievements, alternative distribution & notarization, customer reviews (`reviews.list/reply`), and sales/financial reporting. The newer Play **Monetization API** (`monetization.subscriptions` with base plans/offers, `monetization.onetimeproducts`) is not modeled; the `inappproducts` resource is used because it is the documented v3 REST resource whose `Price`/`Status`/`PurchaseType`/`InAppProductListing` shapes cover the selected use cases.

# 5. State & Rules

**Play release state machine (`TrackRelease.status`).** `statusUnspecified → draft` (APKs not served) → `inProgress` (served to `user_fraction` of users) → `completed` ("the release will have no further changes … served to all users"); `inProgress → halted` ("APKs will no longer be served to users. Users who already have these APKs are unaffected") → back to `inProgress`. `user_fraction` is legal only in `inProgress`/`halted`. `country_targeting` is legal only for `inProgress` releases in the `production` track. `in_app_update_priority` is immutable once rolled out. Staged rollouts are impossible for a first publication, and once a staged rollout has started no country can be *removed*; halting then resuming targets the same user set. Sources: [edits.tracks](https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks), [staged rollouts](https://support.google.com/googleplay/android-developer/answer/6346149).

**Edit transaction rule.** Every Play mutation lives inside an `AppEdit` that expires (`expiry_time_seconds`) and has no effect until committed. The desk must therefore treat an uncommitted edit older than `play_edit_expiry_minutes` as `expired` and re-open one. Source: [edits](https://developers.google.com/android-publisher/api-ref/rest/v3/edits).

**Apple version state machine.** `PREPARE_FOR_SUBMISSION → READY_FOR_REVIEW → WAITING_FOR_REVIEW → IN_REVIEW → {REJECTED | METADATA_REJECTED | DEVELOPER_REJECTED | ACCEPTED} → PENDING_DEVELOPER_RELEASE → PROCESSING_FOR_DISTRIBUTION → READY_FOR_DISTRIBUTION`; `INVALID_BINARY` is reached when "the build does not meet the current binary requirements"; `WAITING_FOR_EXPORT_COMPLIANCE` when a CCATS file is in export-compliance review; `REPLACED_WITH_NEW_VERSION` when superseded; `PENDING_APPLE_RELEASE` when Apple holds a version until a corresponding OS release. Metadata is editable only in editable states; images/videos become non-editable at `READY_FOR_REVIEW`; a build can be removed from review while `WAITING_FOR_REVIEW`/`IN_REVIEW`; `ACCEPTED` still requires every item in the submission to be accepted before publishing; `READY_FOR_DISTRIBUTION` additionally requires agreements in effect. Sources: [AppStoreVersionState](https://developer.apple.com/documentation/appstoreconnectapi/appstoreversionstate), [app and submission statuses](https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses).

**Manual release and phased release.** `MANUAL` release means the version parks at `PENDING_DEVELOPER_RELEASE` until `release_version` is called; `AFTER_APPROVAL` releases automatically on acceptance; `SCHEDULED` requires `earliest_release_date`. A `PhasedRelease` exists only for **subsequent** versions, starts `INACTIVE`, becomes `ACTIVE` on release, may be `PAUSED`/resumed, and ends `COMPLETE`; it spans 7 days and exposes `current_day_number` and `total_pause_duration`. Day percentages the implementation must ship: day 1 = 1%, 2 = 2%, 3 = 5%, 4 = 10%, 5 = 20%, 6 = 50%, 7 = 100%. Sources: [phased releases](https://developer.apple.com/documentation/appstoreconnectapi/app-store-version-phased-releases), [PhasedReleaseState](https://developer.apple.com/documentation/appstoreconnectapi/phasedreleasestate), [release requests](https://developer.apple.com/documentation/appstoreconnectapi/app-store-version-release-requests).

**Recovery vs halt.** Halting a staged rollout is a `TrackRelease.status` change and is only possible while the release is `inProgress`/`halted`. Once a rollout is `completed`, rollback is a separate `apprecovery` action (`DRAFT → DEPLOYING → DEPLOYED | CANCELED | FAILED`). The desk must not conflate them.

**Cross-entity / cross-store rules.**
- A train reaches `released` only when Play's `TrackRelease.status = completed` **or** an `inProgress` rollout is accepted *and* the Apple version is `READY_FOR_DISTRIBUTION`; any mismatch is `PLAY_VERSION_STRING_MISMATCH` / `STORE_VERSION_STRING_MISMATCH`.
- `commit_play_edit` and `submit_for_review` are both refused while the game has no valid `ContentRating` (`CONTENT_RATING_REQUIRED`) or while `agreements_in_effect` is false.
- `Game.has_randomized_items`, `ContentRating.randomized_items_declared`, `AgeRatingDeclaration.loot_box` and `RandomizedItemsDisclosure.has_paid_randomized_items` must all agree; disagreement is a hard violation.
- An `InAppProduct` with `randomized_items = true` must appear in `RandomizedItemsDisclosure.product_ids` and must be `active` before the train containing it is released.
- Paid randomized items in `restricted_territories` (BE, NL) must be withheld in those territories via `country_targeting.countries` — the desk issues a warning, not a violation, when the restriction is declared but not applied to the production track.
- `set_in_app_product_status(active)` is refused for a product whose `release_id` is not yet submitted on iOS, and for a product in `MISSING_METADATA`.

**Temporal rules.**
- Google Play target API level: from **August 31, 2026** new apps and updates must target **Android 16 (API level 36)** — except Wear OS / Automotive (API 35) and Android TV / XR (API 34); existing apps must target API 35 or higher to remain available to new users on newer devices; an **extension to November 1, 2026** may be requested. The desk models the extension request window as closing `min_extension_request_days` before Nov 1. Source: [target API level requirements](https://support.google.com/googleplay/android-developer/answer/11926878).
- Apple builds expire 90 days after upload (`build_expiry_days`): an expired build cannot be attached to a version or submitted.
- Content-rating questionnaires must be re-completed for **all app updates where content or features changed in a way that affects questionnaire responses**, and each app may have only one draft questionnaire at a time. Source: [content rating requirements](https://support.google.com/googleplay/android-developer/answer/9859655).
- A `DataSafetyDeclaration` moved to `submitted` starts a `data_safety_review_hours` clock; `rejected` requires re-declaration before the train can commit.
- App Review messages start a `review_reply_window_hours` clock; unresolved past it produces `REVIEW_MESSAGE_UNANSWERED`.

# 6. Reference Data

All tables are shipped rows of `get_reference_data`. Every table carries `source`.

**`deadline_categories`** (16 rows; columns `category, basis_field, offset, consequence, source`):
1. `target_api_level_submission` — `game_.target_api_level` — `absolute 2026-08-31` — "new apps and app updates must target API level 36 to be submitted" — [Play target API level](https://support.google.com/googleplay/android-developer/answer/11926878)
2. `target_api_level_extension_window` — `today` — `absolute 2026-11-01 minus min_extension_request_days` — "extension request window closes; app stops being distributable to new users on newer devices" — same
3. `build_expiry` — `build_.uploaded_at` — `+90 days` — "build can no longer be attached to a version" — [App Store Connect statuses](https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses)
4. `play_edit_expiry` — `play_edit.opened_at` — `+60 minutes` — "edit no longer valid for use; uncommitted track changes are lost" — [Play edits](https://developers.google.com/android-publisher/api-ref/rest/v3/edits)
5. `play_staged_rollout_step` — `track_release.updated_at` — `+3 days` — "staged rollout stalls; percentage is not increased automatically" — [staged rollouts](https://support.google.com/googleplay/android-developer/answer/6346149)
6. `phased_release_day` — `phased_release.start_date` — `day current_day_number of 7` — "day percentage missed; update reaches fewer users than scheduled" — [phased releases](https://developer.apple.com/documentation/appstoreconnectapi/app-store-version-phased-releases)
7. `phased_release_pause_budget` — `phased_release.total_pause_duration` — `max 7 days` — "paused release must resume or be completed immediately" — [PhasedReleaseState](https://developer.apple.com/documentation/appstoreconnectapi/phasedreleasestate)
8. `review_first_response` — `review_submission.submitted_date` — `+24 hours` — "review response overdue; escalate" — [app and submission statuses](https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses)
9. `review_message_reply` — `review_message.created_date` — `+72 hours` — "unresolved issues delay the submission" — [reply to App Review messages](https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/reply-to-app-review-messages)
10. `scheduled_release` — `store_version.earliest_release_date` — `absolute earliest_release_date` — "scheduled availability missed" — [AppStoreVersion.Attributes](https://developer.apple.com/documentation/appstoreconnectapi/appstoreversion/attributes-data.dictionary)
11. `manual_release_window` — `store_version.app_version_state = PENDING_DEVELOPER_RELEASE` — `+7 days` — "version sits unreleased while accepted" — [release requests](https://developer.apple.com/documentation/appstoreconnectapi/app-store-version-release-requests)
12. `data_safety_review` — `data_safety.committed_at` — `+48 hours` — "declaration still under Play review" — [Data safety](https://support.google.com/googleplay/android-developer/answer/10787469)
13. `content_rating_refresh` — `game_.current_version_string` vs `content_rating.valid_for_version_string` — `immediate on content change` — "update may be rejected for misrepresenting content" — [content rating requirements](https://support.google.com/googleplay/android-developer/answer/9859655)
14. `odds_disclosure_required` — `in_app_product.activated_at` — `before first purchase is offered` — "product cannot be offered where odds are undisclosed" — [Fenwick (Play loot-box odds)](https://www.fenwick.com/insights/publications/google-play-now-requires-disclosure-of-loot-box-odds)
15. `export_compliance_review` — `store_version.app_version_state = WAITING_FOR_EXPORT_COMPLIANCE` — `+72 hours` — "version held in export compliance review" — [app and submission statuses](https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses)
16. `agreement_renewal` — `publisher_profile.agreements_in_effect` — `annual` — "app cannot distribute while agreements are out of effect" — same

**`release_statuses`** (5): `statusUnspecified` ("Unspecified status"), `draft` ("APKs are not being served to users"), `inProgress` ("served to a fraction of users, determined by userFraction"), `halted` ("APKs will no longer be served to users; users who already have these APKs are unaffected"), `completed` ("no further changes; served to all users, unless they are eligible to APKs of a more recent release"). Source: [edits.tracks](https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks).

**`store_version_states`** (16): `PREPARE_FOR_SUBMISSION`, `READY_FOR_REVIEW`, `WAITING_FOR_REVIEW`, `IN_REVIEW`, `ACCEPTED`, `REJECTED`, `METADATA_REJECTED`, `DEVELOPER_REJECTED`, `INVALID_BINARY`, `WAITING_FOR_EXPORT_COMPLIANCE`, `PENDING_DEVELOPER_RELEASE`, `PENDING_APPLE_RELEASE`, `PENDING_CONTRACT`, `PROCESSING_FOR_DISTRIBUTION`, `READY_FOR_DISTRIBUTION`, `REPLACED_WITH_NEW_VERSION`. Source: [AppStoreVersionState](https://developer.apple.com/documentation/appstoreconnectapi/appstoreversionstate).

**`phased_release_states`** (4): `INACTIVE` ("hasn't started"), `ACTIVE` ("released … over a 7-day period to a percentage of your users, randomly selected"), `PAUSED` ("paused, at your request"), `COMPLETE` ("released to all devices that have automatic updates enabled"). Source: [PhasedReleaseState](https://developer.apple.com/documentation/appstoreconnectapi/phasedreleasestate).

**`play_tracks`** (12): `internal`, `alpha`, `beta`, `production`, `wear:internal`, `wear:alpha`, `wear:beta`, `wear:production`, `automotive:production`, `tv:production`, `xr:production`, `closed_testing`/`open_testing` aliases. Note: "Form factor tracks have a special prefix as an identifier, for example wear:production, automotive:production." Source: [edits.tracks](https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks).

**`rating_authorities`** (10) with territories and scales: `ESRB` (Americas; EVERYONE, EVERYONE 10+, TEEN, MATURE, ADULTS ONLY), `PEGI` (Europe/Middle East; 3, 7, 12, 16, 18, PARENTAL GUIDANCE RECOMMENDED), `USK` (Germany; All ages, 6, 12, 16, 18), `ACB` (Australia, games only; General, Parental Guidance, Mature, MA 15+, R 18+), `ClassInd` (Brazil; All ages, 10+, 12+, 14+, 16+, 18+), `GRAC` (South Korea, games only; For all, 12+, 15+, 19+), `IARC_GENERIC` (unrepresented territories; 3+, 7+, 12+, 16+, 18+), `GOOGLE_PLAY_KR` (apps only; 3+, 7+, 12+, 16+, 19+), `GOOGLE_PLAY_RU` (3+, 7+, 12+, 16+, 18+), plus the `Refused classification` designation that removes the title in that territory only. Source: [content rating requirements](https://support.google.com/googleplay/android-developer/answer/9859655).

**`age_rating_bands`** (6, Apple): `4+`, `9+` (NINE_PLUS), `13+` (THIRTEEN_PLUS), `16+` (SIXTEEN_PLUS), `18+` (EIGHTEEN_PLUS), `UNRATED`; plus `korea_age_rating_override` values `NONE, FIFTEEN_PLUS, NINETEEN_PLUS`. Source: [AgeRatingDeclaration.Attributes](https://developer.apple.com/documentation/appstoreconnectapi/ageratingdeclaration/attributes-data.dictionary).

**`age_rating_descriptors`** (24 fields): the `descriptor` names above with their enum domains — booleans for `advertising, gambling, healthOrWellnessTopics, lootBox, messagingAndChat, parentalControls, ageAssurance, socialMedia, socialMediaAgeRestricted, unrestrictedWebAccess, userGeneratedContent`, and `NONE|INFREQUENT_OR_MILD|FREQUENT_OR_INTENSE` for the remaining thirteen. Source: same.

**`android_api_levels`** (4+): `33` Android 13, `34` Android 14, `35` Android 15, `36` Android 16, with `policy_status` (`required_for_updates_from_2026-08-31` for 36; `required_for_existing_app_availability` for 35; `legacy` for 33/34). Source: [target API level requirements](https://support.google.com/googleplay/android-developer/answer/11926878).

**`in_app_purchase_types`** (6): Play `managedUser` ("one time purchase"), Play `subscription` ("in-app product with a recurring period"), Apple `consumable`, `non_consumable`, `non_renewing_subscription`, `auto_renewable_subscription`. Sources: [inappproducts](https://developers.google.com/android-publisher/api-ref/rest/v3/inappproducts), [App Store Connect In-App Purchase types](https://developer.apple.com/help/app-store-connect/reference/in-app-purchases-and-subscriptions/in-app-purchase-types).

**`in_app_product_states`** (8, Apple): `MISSING_METADATA`, `READY_TO_SUBMIT`, `WAITING_FOR_REVIEW`, `IN_REVIEW`, `DEVELOPER_ACTION_NEEDED`, `PENDING_BINARY_APPROVAL`, `APPROVED`, `REJECTED`, plus Play `status` values `active` ("published and active in the store") / `inactive` ("not published"). Sources: [inappproducts](https://developers.google.com/android-publisher/api-ref/rest/v3/inappproducts), [In-App Purchase statuses](https://developer.apple.com/help/app-store-connect/reference/in-app-purchases-and-subscriptions/in-app-purchase-statuses).

**`subscription_periods`** (15): `P1W, P1M, P3M, P6M, P1Y` (subscription period); trial `P7D…P999D`; grace periods `P0D, P3D, P7D, P14D, P30D`. Source: [inappproducts](https://developers.google.com/android-publisher/api-ref/rest/v3/inappproducts).

**`territories`** (16): `US` United States, `GB` United Kingdom, `DE` Germany, `FR` France, `NL` Netherlands (paid randomized items restricted), `BE` Belgium (restricted), `ES` Spain, `IT` Italy, `SE` Sweden, `DK` Denmark, `BR` Brazil, `MX` Mexico, `JP` Japan, `KR` South Korea, `AU` Australia, `CA` Canada — "Countries to target, specified as two letter CLDR codes". Source: [CountryTargeting](https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks).

**`recovery_states`** (5): `DRAFT` ("create an app recovery action with recovery status as DRAFT"), `DEPLOYING`, `DEPLOYED`, `CANCELED`, `FAILED`. Source: [apprecovery](https://developers.google.com/android-publisher/api-ref/rest/v3/apprecovery).

**`game_genres`** (12): `action, adventure, arcade, casual, hypercasual, puzzle, racing, rpg, shooter, simulation, sports, strategy`.

**`release_note_languages`** (12): `en-US, en-GB, de-DE, fr-FR, es-ES, it-IT, pt-BR, ja-JP, ko-KR, zh-Hans, zh-Hant, tr-TR`, "Language localization code (a BCP-47 language tag; for example, 'de-AT' for Austrian German)". Source: [LocalizedText](https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks).

# 7. Response Examples

**`get_publisher_profile`**
```json
{
  "publisher_name": "Northlight Interactive ApS",
  "google_developer_account_id": "6234158872049",
  "service_account_email": "play-publisher@northlight-release.iam.gserviceaccount.com",
  "apple_team_id": "9A8B7C6D5E",
  "apple_issuer_id": "5f2c9a10-7d4e-4b31-9f77-1c8a0b6e2d43",
  "apple_key_id": "2X9YQ4WZ7L",
  "apple_provider_id": "128743902",
  "default_merchant_currency": "USD",
  "agreements_in_effect": true,
  "policy_windows": {
    "phased_release_days": 7,
    "play_edit_expiry_minutes": 60,
    "review_first_response_hours": 24,
    "review_reply_window_hours": 72,
    "build_expiry_days": 90,
    "staged_rollout_step_max_days": 3,
    "data_safety_review_hours": 48,
    "target_api_level_submission_date": "2026-08-31",
    "target_api_level_extension_date": "2026-11-01",
    "min_extension_request_days": 30
  },
  "today": "2026-06-01"
}
```

**`get_reference_data` (table = `release_statuses`)**
```json
{
  "table": "release_statuses",
  "total_results": 5,
  "items": [
    {"status": "draft", "description": "The release's APKs are not being served to users.", "source": "https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks"},
    {"status": "inProgress", "description": "The release's APKs are being served to a fraction of users, determined by 'userFraction'.", "source": "https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks"},
    {"status": "halted", "description": "The release's APKs will no longer be served to users. Users who already have these APKs are unaffected.", "source": "https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks"},
    {"status": "completed", "description": "The release will have no further changes. Its APKs are being served to all users, unless they are eligible to APKs of a more recent release.", "source": "https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks"}
  ]
}
```
*Refusal (Play error envelope):*
```json
{"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "No reference table named 'reviews' exists.", "errors": [{"domain": "androidpublisher", "reason": "invalidValue", "message": "Unknown table 'reviews'."}]}}
```

**`get_game` (abridged — `tracks` is Play's `Track` schema verbatim)**
```json
{
  "id": "game_0113kQ9mSkyforgePraxis",
  "name": "Skyforge Tactics",
  "package_name": "com.northlight.skyforge",
  "apple_app_id": "1612845530",
  "platforms": ["ANDROID", "IOS"],
  "genre": "strategy",
  "monetization_model": "free_to_play",
  "has_randomized_items": true,
  "target_api_level": 35,
  "min_api_level": 24,
  "primary_age_band": "13+",
  "current_version_string": "4.11.2",
  "current_version_code": "41102",
  "state": "live",
  "tracks": [
    {
      "track": "production",
      "form_factor": "mobile",
      "releases": [
        {
          "name": "4.11.2",
          "versionCodes": ["41102"],
          "status": "completed",
          "releaseNotes": [{"language": "en-US", "text": "Season 7 balance pass and two new commanders."}],
          "inAppUpdatePriority": 2
        }
      ]
    },
    {
      "track": "beta",
      "form_factor": "mobile",
      "releases": [
        {
          "name": "4.12.0-rc2",
          "versionCodes": ["41201", "41202"],
          "status": "inProgress",
          "userFraction": 0.1,
          "countryTargeting": {"countries": ["US", "GB", "DK"], "includeRestOfWorld": false},
          "inAppUpdatePriority": 5
        }
      ]
    }
  ],
  "content_rating": {
    "id": "cr_2207fQn1",
    "questionnaire_email": "ratings@northlight.example",
    "category": "GAME",
    "draft": false,
    "randomized_items_declared": true,
    "submitted_at": "2026-02-14T10:02:00Z",
    "valid_for_version_string": "4.12.0",
    "overridden_by_authority": false,
    "results": [
      {"authority": "ESRB", "rating_label": "TEEN", "min_age": 13, "territories": ["US", "CA", "MX"], "descriptors": ["Violence", "Users Interact", "In-Game Purchases"], "refused_classification": false},
      {"authority": "PEGI", "rating_label": "PEGI 12", "min_age": 12, "territories": ["GB", "DE", "FR", "NL", "BE", "ES", "IT", "SE", "DK"], "descriptors": ["Violence", "In-Game Purchases"], "refused_classification": false},
      {"authority": "USK", "rating_label": "USK: Ages 12 and above", "min_age": 12, "territories": ["DE"], "descriptors": [], "refused_classification": false},
      {"authority": "IARC_GENERIC", "rating_label": "Rated for 12+", "min_age": 12, "territories": ["JP", "AU"], "descriptors": [], "refused_classification": false}
    ]
  },
  "age_rating_declaration": {
    "id": "ard_8812",
    "age_rating_override_v2": "NONE",
    "korea_age_rating_override": "NONE",
    "computed_age_rating": "13+",
    "loot_box": true,
    "gambling": false,
    "gamblingSimulated": "INFREQUENT_OR_MILD",
    "gunsOrOtherWeapons": "FREQUENT_OR_INTENSE",
    "violenceCartoonOrFantasy": "FREQUENT_OR_INTENSE",
    "violenceRealistic": "NONE",
    "violenceRealisticProlongedGraphicOrSadistic": "NONE",
    "profanityOrCrudeHumor": "INFREQUENT_OR_MILD",
    "matureOrSuggestiveThemes": "NONE",
    "horrorOrFearThemes": "INFREQUENT_OR_MILD",
    "sexualContentOrNudity": "NONE",
    "sexualContentGraphicAndNudity": "NONE",
    "alcoholTobaccoOrDrugUseOrReferences": "NONE",
    "contests": "INFREQUENT_OR_MILD",
    "medicalOrTreatmentInformation": "NONE",
    "advertising": false,
    "messagingAndChat": true,
    "parentalControls": false,
    "ageAssurance": true,
    "socialMedia": false,
    "socialMediaAgeRestricted": false,
    "unrestrictedWebAccess": false,
    "userGeneratedContent": false,
    "healthOrWellnessTopics": false,
    "kidsAgeBand": null,
    "developerAgeRatingInfoUrl": "https://northlight.example/ratings"
  },
  "data_safety": {
    "id": "dsd_4471",
    "status": "accepted",
    "encrypted_in_transit": true,
    "deletion_request_mechanism": "in-app path: Settings > Account > Delete account",
    "account_deletion_url": "https://northlight.example/delete-account",
    "committed_at": "2026-03-02T09:11:00Z"
  }
}
```
*Refusal:* `{"error": {"code": 404, "status": "NOT_FOUND", "message": "No game found with id game_0000.", "errors": [{"domain": "androidpublisher", "reason": "notFound", "message": "Unknown game."}]}}`

**`set_play_track_release` — staged rollout started (queued on a fresh edit)**
```json
{
  "play_edit_id": "0fKd2mQ9sVp1",
  "play_edit_expiry_time_seconds": "1780560000",
  "release_id": "rel_7751",
  "track": {
    "track": "production",
    "releases": [
      {
        "name": "4.12.0",
        "versionCodes": ["41201", "41202"],
        "releaseNotes": [{"language": "en-US", "text": "Season 8, new guild raid, and a full balance pass."}],
        "status": "inProgress",
        "userFraction": 0.05,
        "countryTargeting": {"countries": ["US", "GB", "DK", "SE"], "includeRestOfWorld": false},
        "inAppUpdatePriority": 5
      }
    ]
  },
  "committed": false,
  "deadline_created": {
    "deadline_id": "DDL-00317",
    "category": "play_staged_rollout_step",
    "obligation": "Increase or halt the staged rollout percentage",
    "basis_field": "track_release.updated_at",
    "basis_at": "2026-06-01T09:12:00Z",
    "due_at": "2026-06-04T09:12:00Z",
    "hours_remaining": 72.0,
    "status": "upcoming",
    "consequence": "Staged rollouts don't increase automatically; the update reaches no additional users.",
    "source": "https://support.google.com/googleplay/android-developer/answer/6346149"
  }
}
```
*Refusal (halt requested on a draft release):*
```json
{"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "userFraction can only be set when status is \"inProgress\" or \"halted\".", "errors": [{"domain": "androidpublisher", "reason": "invalidUserFraction", "message": "Release status is 'draft'."}]}}
```
*Refusal (halt after the edit lapsed):*
```json
{"error": {"code": 400, "status": "FAILED_PRECONDITION", "message": "The edit 0fKd2mQ9sVp1 expired at 1780560000 and can no longer be used.", "errors": [{"domain": "androidpublisher", "reason": "editExpired", "message": "Edit expired."}]}}
```

**`commit_play_edit`**
```json
{
  "play_edit_id": "0fKd2mQ9sVp1",
  "id": "0fKd2mQ9sVp1",
  "expiryTimeSeconds": "1780560000",
  "committed": true,
  "release": {
    "id": "rel_7751",
    "play_release_status": "inProgress",
    "play_user_fraction": 0.05
  }
}
```

**`create_app_recovery` then `deploy_app_recovery`**
```json
{
  "id": "rec_9f21c0",
  "package_name": "com.northlight.skyforge",
  "version_code": "41201",
  "release_id": "rel_7751",
  "recovery_status": "DRAFT",
  "targeting": {
    "all_users": false,
    "version_ranges": [{"version_code_from": "41201", "version_code_to": "41202"}],
    "regions": ["US", "GB", "DK", "SE"],
    "android_sdks": [{"min": 24, "max": 36}]
  },
  "created_at": "2026-06-02T08:40:11Z"
}
```
```json
{
  "id": "rec_9f21c0",
  "recovery_status": "DEPLOYING",
  "deployed_at": "2026-06-02T08:47:52Z",
  "affected_version_codes": ["41201", "41202"],
  "note": "Users who already installed the rollback target are unaffected; the recovery action has no persistent data of its own."
}
```

**`get_review_status` (App Store Connect envelope: `data` + `errors`)**
```json
{
  "data": {
    "type": "appStoreReviewSubmissions",
    "id": "8f4c1b52-7a3d-4e09-9c11-5b6e0d2a7f31",
    "attributes": {
      "platform": "IOS",
      "state": "UNRESOLVED_ISSUES",
      "submittedDate": "2026-06-01T07:02:00Z"
    },
    "relationships": {
      "appStoreVersion": {"data": {"type": "appStoreVersions", "id": "b7a1d0e9-2c44-4f8a-a1f0-63c9e5d20ab7"}}
    }
  },
  "store_version": {
    "id": "b7a1d0e9-2c44-4f8a-a1f0-63c9e5d20ab7",
    "attributes": {
      "platform": "IOS",
      "appVersionState": "REJECTED",
      "versionString": "4.12.0",
      "releaseType": "AFTER_APPROVAL",
      "earliestReleaseDate": null,
      "copyright": "2026 Northlight Interactive ApS",
      "createdDate": "2026-05-29T12:31:07Z",
      "downloadable": false,
      "reviewType": "APP_STORE"
    }
  },
  "items": [
    {"type": "APP_STORE_VERSION", "id": "b7a1d0e9-2c44-4f8a-a1f0-63c9e5d20ab7", "state": "REJECTED"},
    {"type": "IN_APP_PURCHASE", "id": "1912845501", "state": "ACCEPTED"}
  ],
  "messages": [
    {"id": "msg_1", "from": "APPLE", "created_date": "2026-06-01T18:20:00Z", "body": "Guideline 3.1.1 — the odds for the Season 8 loot chest are not disclosed before purchase.", "resolved": false}
  ],
  "rejection_reasons": [
    {"code": "3.1.1", "title": "In-App Purchase", "detail": "Apps offering randomized virtual items for purchase must disclose the odds of receiving each type of item before purchase."}
  ],
  "deadline": {"category": "review_message_reply", "due_at": "2026-06-04T18:20:00Z", "hours_remaining": 81.2, "status": "upcoming"}
}
```
*Refusal (Apple envelope) when releasing a version that is not pending developer release:*
```json
{"errors": [{"id": "a1e5c7f2-6b8d-4a02-9d3e-2f7c1b0a4e88", "status": "409", "code": "STATE_ERROR", "title": "The request cannot be fulfilled because of the state of the resource.", "detail": "App Store version b7a1d0e9-... is in state REJECTED; only a version in PENDING_DEVELOPER_RELEASE can be released manually."}]}
```

**`get_release` (release train with both stores reconciled)**
```json
{
  "id": "rel_7751",
  "game_id": "game_0113kQ9mSkyforgePraxis",
  "version_string": "4.12.0",
  "version_code": "41202",
  "apple_build_number": "41202",
  "build_id": "bld_30914",
  "channel": "production",
  "state": "paused",
  "created_at": "2026-05-29T12:20:44Z",
  "updated_at": "2026-06-02T08:47:52Z",
  "released_at": null,
  "play": {
    "play_edit_id": null,
    "track": "production",
    "release_status": "completed",
    "user_fraction": null,
    "version_codes": ["41201", "41202"]
  },
  "app_store": {
    "store_version_id": "b7a1d0e9-2c44-4f8a-a1f0-63c9e5d20ab7",
    "app_version_state": "READY_FOR_DISTRIBUTION",
    "release_type": "AFTER_APPROVAL",
    "phased_release": {
      "id": "pr_55210",
      "phased_release_state": "PAUSED",
      "start_date": "2026-06-01T00:00:00Z",
      "current_day_number": 3,
      "total_pause_duration": 2
    }
  },
  "content_rating_id": "cr_2207fQn1",
  "age_rating_declaration_id": "ard_8812",
  "randomized_items_disclosure_id": "rid_3310",
  "deadlines_created": [
    {"deadline_id": "DDL-00322", "category": "phased_release_pause_budget", "due_at": "2026-06-06T00:00:00Z", "hours_remaining": 110.0, "status": "upcoming"}
  ]
}
```

**`list_deadlines`**
```json
{
  "as_of": "2026-06-01",
  "deadlines": [
    {"deadline_id": "DDL-00301", "game_id": "game_0113kQ9mSkyforgePraxis", "release_id": "rel_7690", "category": "target_api_level_submission", "obligation": "Ship an update targeting Android 16 (API level 36) before the submission cliff", "basis_field": "game_.target_api_level", "basis_at": "2026-06-01", "due_at": "2026-08-31", "hours_remaining": 2184.0, "status": "upcoming", "entity_ref": "game_0113kQ9mSkyforgePraxis", "consequence": "From August 31, 2026 no app update can be submitted to Google Play.", "source": "https://support.google.com/googleplay/android-developer/answer/11926878"},
    {"deadline_id": "DDL-00317", "game_id": "game_0113kQ9mSkyforgePraxis", "release_id": "rel_7751", "category": "play_staged_rollout_step", "obligation": "Increase or halt the staged rollout percentage", "basis_field": "track_release.updated_at", "basis_at": "2026-06-01T09:12:00Z", "due_at": "2026-06-04T09:12:00Z", "hours_remaining": 72.0, "status": "upcoming", "entity_ref": "rel_7751", "consequence": "The percentage will not increase automatically.", "source": "https://support.google.com/googleplay/android-developer/answer/6346149"},
    {"deadline_id": "DDL-00320", "game_id": "game_0113kQ9mSkyforgePraxis", "release_id": "rel_7751", "category": "review_message_reply", "obligation": "Answer App Review's unresolved Guideline 3.1.1 message", "basis_field": "review_message.created_date", "basis_at": "2026-06-01T18:20:00Z", "due_at": "2026-06-04T18:20:00Z", "hours_remaining": 81.2, "status": "upcoming", "entity_ref": "8f4c1b52-7a3d-4e09-9c11-5b6e0d2a7f31", "consequence": "The submission stays in UNRESOLVED_ISSUES and cannot publish.", "source": "https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/reply-to-app-review-messages"},
    {"deadline_id": "DDL-00322", "game_id": "game_0113kQ9mSkyforgePraxis", "release_id": "rel_7751", "category": "phased_release_pause_budget", "obligation": "Resume or complete the paused phased release", "basis_field": "phased_release.total_pause_duration", "basis_at": "2026-06-01", "due_at": "2026-06-06", "hours_remaining": 110.0, "status": "due_soon", "entity_ref": "pr_55210", "consequence": "Update continues to reach only the users already served on day 3.", "source": "https://developer.apple.com/documentation/appstoreconnectapi/phasedreleasestate"},
    {"deadline_id": "DDL-00309", "game_id": "game_0113kQ9mSkyforgePraxis", "release_id": "rel_7744", "category": "build_expiry", "obligation": "Use or discard build bld_30872", "basis_field": "build_.uploaded_at", "basis_at": "2026-03-15T06:00:00Z", "due_at": "2026-06-13T06:00:00Z", "hours_remaining": 285.0, "status": "upcoming", "entity_ref": "bld_30872", "consequence": "An expired build cannot be attached to a version or submitted.", "source": "https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses"}
  ]
}
```

**`check_release_compliance`**
```json
{
  "as_of": "2026-06-01",
  "scope": {"release_id": "rel_7751", "game_id": "game_0113kQ9mSkyforgePraxis"},
  "violations": [
    {"code": "RANDOMIZED_ITEMS_UNDISCLOSED", "message": "In-app product sku 'season8_loot_chest_10' awards randomized items but is missing from randomized_items_disclosure.product_ids.", "regulation_or_source": "https://www.fenwick.com/insights/publications/google-play-now-requires-disclosure-of-loot-box-odds", "entity_ref": "iap_32091"},
    {"code": "DATA_SAFETY_UNCOMMITTED", "message": "The Data safety declaration for com.northlight.skyforge is in status 'draft'; this update changes the data types collected and cannot be committed until it is submitted.", "regulation_or_source": "https://support.google.com/googleplay/android-developer/answer/10787469", "entity_ref": "dsd_4480"}
  ],
  "warnings": [
    {"code": "PHASED_RELEASE_PAUSED_BUDGET_EXCEEDED", "message": "Phased release pr_55210 has accumulated total_pause_duration of 2 days; current_day_number is 3 of 7 and the remaining percentage ladder has not run.", "regulation_or_source": "https://developer.apple.com/documentation/appstoreconnectapi/app-store-version-phased-releases", "entity_ref": "pr_55210"},
    {"code": "CONTENT_RATING_STALE", "message": "The content rating questionnaire was answered for version_string 4.12.0 but shares only that version; any further change to randomized items requires re-completion of the questionnaire (one draft questionnaire per app at a time).", "regulation_or_source": "https://support.google.com/googleplay/android-developer/answer/9859655", "entity_ref": "cr_2207fQn1"},
    {"code": "TARGET_API_LEVEL_EXTENSION_WINDOW_OPEN", "message": "Skyforge Tactics targets API level 35; the Aug 31 2026 cliff requires 36 for updates. An extension to November 1, 2026 can still be requested.", "regulation_or_source": "https://support.google.com/googleplay/android-developer/answer/11926878", "entity_ref": "game_0113kQ9mSkyforgePraxis"}
  ]
}
```

**`create_in_app_product` + `set_in_app_product_price`**
```json
{
  "packageName": "com.northlight.skyforge",
  "sku": "season8_loot_chest_10",
  "status": "inactive",
  "purchaseType": "managedUser",
  "defaultPrice": {"currencyCode": "USD", "units": "4", "nanos": 990000000},
  "prices": {
    "GB": {"currencyCode": "GBP", "units": "4", "nanos": 490000000},
    "DE": {"currencyCode": "EUR", "units": "4", "nanos": 990000000},
    "DK": {"currencyCode": "DKK", "units": "39", "nanos": 0}
  },
  "listings": {
    "en-US": {"title": "Season 8 Loot Chest", "description": "One chest containing a randomized Season 8 commander or cosmetic.", "benefits": []},
    "da-DK": {"title": "Sæson 8-skattekiste", "description": "Én kiste med en tilfældig sæson 8-kommandør eller kosmetik.", "benefits": []}
  },
  "defaultLanguage": "en-US",
  "apple_product_id": "com.northlight.skyforge.season8.lootchest10",
  "subscriptionPeriod": null,
  "trialPeriod": null,
  "gracePeriod": null,
  "randomized_items": true,
  "state": "MISSING_METADATA"
}
```
*Refusal (zero price, verbatim rule "Cannot be zero, as in-app products are never free"):*
```json
{"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "defaultPrice is invalid: in-app products are never free.", "errors": [{"domain": "androidpublisher", "reason": "zeroPriceNotAllowed", "message": "defaultPrice.units and nanos are both zero."}]}}
```

**`submit_age_rating_declaration`**
```json
{
  "id": "ard_8812",
  "game_id": "game_0113kQ9mSkyforgePraxis",
  "lootBox": true,
  "gambling": false,
  "gamblingSimulated": "INFREQUENT_OR_MILD",
  "gunsOrOtherWeapons": "FREQUENT_OR_INTENSE",
  "violenceCartoonOrFantasy": "FREQUENT_OR_INTENSE",
  "violenceRealistic": "NONE",
  "violenceRealisticProlongedGraphicOrSadistic": "NONE",
  "profanityOrCrudeHumor": "INFREQUENT_OR_MILD",
  "horrorOrFearThemes": "INFREQUENT_OR_MILD",
  "matureOrSuggestiveThemes": "NONE",
  "sexualContentOrNudity": "NONE",
  "sexualContentGraphicAndNudity": "NONE",
  "alcoholTobaccoOrDrugUseOrReferences": "NONE",
  "medicalOrTreatmentInformation": "NONE",
  "contests": "INFREQUENT_OR_MILD",
  "advertising": false,
  "messagingAndChat": true,
  "parentalControls": false,
  "userGeneratedContent": false,
  "socialMedia": false,
  "socialMediaAgeRestricted": false,
  "unrestrictedWebAccess": false,
  "ageAssurance": true,
  "healthOrWellnessTopics": false,
  "kidsAgeBand": null,
  "ageRatingOverrideV2": "NONE",
  "koreaAgeRatingOverride": "NONE",
  "developerAgeRatingInfoUrl": "https://northlight.example/ratings",
  "computed_age_rating": "13+"
}
```

**`declare_randomized_items`**
```json
{
  "id": "rid_3310",
  "game_id": "game_0113kQ9mSkyforgePraxis",
  "has_paid_randomized_items": true,
  "mechanics": ["loot_box", "card_pack"],
  "odds_disclosure_url": "https://northlight.example/skyforge/loot-odds",
  "odds_shown_before_purchase": true,
  "product_ids": ["iap_32091", "iap_32094"],
  "restricted_territories": ["BE", "NL"],
  "declared_at": "2026-06-01T11:05:00Z",
  "downstream_effects": {
    "apple_age_rating_declaration.loot_box": true,
    "play_content_rating.randomized_items_declared": true,
    "production_country_targeting_excludes": ["BE", "NL"]
  }
}
```
*Refusal:* `{"errors": [{"id": "c9d0e1f2-3a4b-4c5d-9e8f-7a6b5c4d3e2f", "status": "409", "code": "STATE_ERROR", "title": "The request cannot be fulfilled because of the state of the resource.", "detail": "has_paid_randomized_items is true but odds_shown_before_purchase is false."}]}`