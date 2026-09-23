"""LiveServiceGameReleaseDesk — store-release, certification and rollout desk for a
live-service mobile game studio shipping every patch to Google Play (androidpublisher v3)
and the App Store Connect API.

All state lives in the single ``GameReleaseDeskState`` model; every agent-facing capability
is one ``@tool`` method on ``LiveServiceGameReleaseDesk``.  The state ships with a seeded,
internally consistent catalogue (one live title with a shipped train and its declarations,
one in-development title without declarations) plus the uploaded builds those trains attach,
so every workflow is reachable without an external fixture.
"""

from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Authoritative source URLs
# ---------------------------------------------------------------------------
EDIT_URL = "https://developers.google.com/android-publisher/api-ref/rest/v3/edits"
TRACKS_URL = "https://developers.google.com/android-publisher/api-ref/rest/v3/edits.tracks"
IAP_URL = "https://developers.google.com/android-publisher/api-ref/rest/v3/inappproducts"
RECOVERY_URL = "https://developers.google.com/android-publisher/api-ref/rest/v3/apprecovery"
API_LEVEL_URL = "https://support.google.com/googleplay/android-developer/answer/11926878"
STAGED_URL = "https://support.google.com/googleplay/android-developer/answer/6346149"
CONTENT_RATING_URL = "https://support.google.com/googleplay/android-developer/answer/9859655"
DATA_SAFETY_URL = "https://support.google.com/googleplay/android-developer/answer/10787469"
LOOT_ODDS_URL = "https://www.fenwick.com/insights/publications/google-play-now-requires-disclosure-of-loot-box-odds"
STATUS_URL = "https://developer.apple.com/help/app-store-connect/reference/app-and-submission-statuses"
PHASED_URL = "https://developer.apple.com/documentation/appstoreconnectapi/app-store-version-phased-releases"
PHASED_STATE_URL = "https://developer.apple.com/documentation/appstoreconnectapi/phasedreleasestate"
REVIEW_REPLY_URL = "https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/reply-to-app-review-messages"
AGE_DECL_URL = "https://developer.apple.com/documentation/appstoreconnectapi/ageratingdeclaration/attributes-data.dictionary"
STORE_VERSION_URL = "https://developer.apple.com/documentation/appstoreconnectapi/appstoreversion/attributes-data.dictionary"


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class PolicyWindows(BaseModel):
    """The named policy windows every derived StoreDeadline row reads."""

    phased_release_days: int = Field(default=7, ge=0, description="Days the Apple phased-release ladder spans.")
    play_edit_expiry_minutes: int = Field(default=60, ge=0, description="Minutes before an uncommitted Play edit expires.")
    review_first_response_hours: int = Field(default=24, ge=0, description="App Review first-response window in hours.")
    review_reply_window_hours: int = Field(default=72, ge=0, description="Hours allowed to answer an App Review message.")
    build_expiry_days: int = Field(default=90, ge=0, description="Days an uploaded build stays attachable.")
    staged_rollout_step_max_days: int = Field(default=3, ge=0, description="Days a staged rollout may hold one percentage.")
    data_safety_review_hours: int = Field(default=48, ge=0, description="Play Data safety review window in hours.")
    target_api_level_submission_date: str = Field(default="2026-08-31", description="Date from which new apps and updates must target API 36.")
    target_api_level_extension_date: str = Field(default="2026-11-01", description="Extension date for the target API level cliff.")
    min_extension_request_days: int = Field(default=30, ge=0, description="Days before the extension date that the request window closes.")


class PublisherProfile(BaseModel):
    """Account-level seed: store identities, merchant currency, agreements state and clocks."""

    publisher_name: str = Field(default="Northlight Interactive ApS", description="Studio of record.")
    google_developer_account_id: str = Field(default="6234158872049", description="Play Console developer account owning every package_name.")
    service_account_email: str = Field(default="play-publisher@northlight-release.iam.gserviceaccount.com", description="Service account used for all Play edits.* calls.")
    apple_team_id: str = Field(default="9A8B7C6D5E", description="10-character Apple Developer Team ID.")
    apple_issuer_id: str = Field(default="5f2c9a10-7d4e-4b31-9f77-1c8a0b6e2d43", description="App Store Connect API key issuer (UUID).")
    apple_key_id: str = Field(default="2X9YQ4WZ7L", description="10-character App Store Connect API key id.")
    apple_provider_id: str = Field(default="128743902", description="App Store Connect provider (vendor) number.")
    default_merchant_currency: str = Field(default="USD", description="ISO-4217 currency Play Price.currencyCode must equal for default_price.")
    agreements_in_effect: bool = Field(default=True, description="App Store Connect paid-apps agreement state; when false no iOS advance can publish.")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Named policy windows every derived deadline reads.")
    today: str = Field(default="2026-06-01", description="Simulated ISO-8601 current date; basis of every hours_remaining computation.")


class Money(BaseModel):
    """A Play Price / Apple price point made of currency, whole units and nanos."""

    currency_code: str = Field(default="USD", description="ISO-4217 currency code.")
    units: str = Field(default="0", description="Whole currency units, as Play Price.units.")
    nanos: int = Field(default=0, ge=0, le=999999999, description="Nano units, 0-999999999.")


class ContentRatingResult(BaseModel):
    """One rating authority's outcome for the IARC questionnaire."""

    authority: str = Field(default="", description="Rating authority, e.g. ESRB, PEGI, USK.")
    rating_label: str = Field(default="", description="Rating label issued by the authority.")
    min_age: int = Field(default=0, ge=0, description="Minimum age associated with the label.")
    territories: List[str] = Field(default=[], description="CLDR territories the rating covers.")
    descriptors: List[str] = Field(default=[], description="Content descriptors applied.")
    refused_classification: bool = Field(default=False, description="True when the authority refused classification in a territory.")
    appeal_url: Optional[str] = Field(default=None, description="Appeal URL offered by the authority.")


class ContentRating(BaseModel):
    """The IARC questionnaire projection that gates every Play commit and iOS submission."""

    id: str = Field(default="", description="Projection id, cr_*.")
    game_id: str = Field(default="", description="Owning title.")
    questionnaire_email: str = Field(default="", description="Address used for IARC correspondence and the certificate email.")
    category: str = Field(default="GAME", description="Questionnaire category (game vs app).")
    draft: bool = Field(default=False, description="True while an unfinished questionnaire exists.")
    randomized_items_declared: bool = Field(default=False, description="Whether paid randomized items were declared.")
    submitted_at: str = Field(default="", description="Submission date-time.")
    results: List[ContentRatingResult] = Field(default=[], description="One row per rating authority.")
    overridden_by_authority: bool = Field(default=False, description="True when a rating authority changed the calculated rating.")
    valid_for_version_string: str = Field(default="", description="Version string the responses describe.")


class AgeRatingDeclaration(BaseModel):
    """Apple's content-descriptor declaration, including the loot_box flag."""

    id: str = Field(default="", description="Declaration id, ard_*.")
    game_id: str = Field(default="", description="Owning title (app-level, not version-level).")
    advertising: bool = Field(default=False, description="Whether the app contains advertising.")
    alcohol_tobacco_or_drug_use_or_references: str = Field(default="NONE", description="Descriptor NONE/INFREQUENT_OR_MILD/FREQUENT_OR_INTENSE.")
    contests: str = Field(default="NONE", description="Descriptor.")
    gambling: bool = Field(default=False, description="Real gambling.")
    gambling_simulated: str = Field(default="NONE", description="Simulated gambling descriptor.")
    guns_or_other_weapons: str = Field(default="NONE", description="Descriptor.")
    health_or_wellness_topics: bool = Field(default=False, description="Health/wellness topics present.")
    kids_age_band: Optional[str] = Field(default=None, description="KidsAgeBand when the title targets children, else null.")
    loot_box: bool = Field(default=False, description="Whether the app contains loot boxes or randomized virtual item mechanics.")
    medical_or_treatment_information: str = Field(default="NONE", description="Descriptor.")
    messaging_and_chat: bool = Field(default=False, description="Messaging/chat functionality.")
    parental_controls: bool = Field(default=False, description="Offers parental controls.")
    profanity_or_crude_humor: str = Field(default="NONE", description="Descriptor.")
    age_assurance: bool = Field(default=False, description="Uses age assurance to verify age.")
    sexual_content_graphic_and_nudity: str = Field(default="NONE", description="Descriptor.")
    sexual_content_or_nudity: str = Field(default="NONE", description="Descriptor.")
    social_media: bool = Field(default=False, description="Social media features.")
    social_media_age_restricted: bool = Field(default=False, description="Whether social features are age restricted.")
    horror_or_fear_themes: str = Field(default="NONE", description="Descriptor.")
    mature_or_suggestive_themes: str = Field(default="NONE", description="Descriptor.")
    unrestricted_web_access: bool = Field(default=False, description="Embedded browser or equivalent.")
    user_generated_content: bool = Field(default=False, description="User-generated content.")
    violence_cartoon_or_fantasy: str = Field(default="NONE", description="Descriptor.")
    violence_realistic_prolonged_graphic_or_sadistic: str = Field(default="NONE", description="Descriptor.")
    violence_realistic: str = Field(default="NONE", description="Descriptor.")
    age_rating_override_v2: str = Field(default="NONE", description="Override: NONE, NINE_PLUS, THIRTEEN_PLUS, SIXTEEN_PLUS, EIGHTEEN_PLUS, UNRATED.")
    korea_age_rating_override: str = Field(default="NONE", description="NONE, FIFTEEN_PLUS or NINETEEN_PLUS.")
    developer_age_rating_info_url: Optional[str] = Field(default=None, description="URI explaining the rating publicly.")
    computed_age_rating: str = Field(default="4+", description="Desk-computed App Store band.")


class DataCollectionEntry(BaseModel):
    """One declared data type in the Play Data safety section."""

    data_type: str = Field(default="", description="Declared data type, e.g. Personal info.")
    collected: bool = Field(default=True, description="Whether the data is collected.")
    shared: bool = Field(default=False, description="Whether the data is shared with third parties.")
    purposes: List[str] = Field(default=[], description="Purposes the data is collected for.")
    optional: bool = Field(default=False, description="Whether collection is optional.")


class DataSafetyDeclaration(BaseModel):
    """Play's Data safety section projection."""

    id: str = Field(default="", description="Declaration id, dsd_*.")
    game_id: str = Field(default="", description="Owning title.")
    data_collected: List[DataCollectionEntry] = Field(default=[], description="Declared data types.")
    encrypted_in_transit: bool = Field(default=True, description="Security practice statement.")
    deletion_request_mechanism: str = Field(default="", description="How users request deletion.")
    account_deletion_url: Optional[str] = Field(default=None, description="Required where accounts exist.")
    status: str = Field(default="draft", description="draft, submitted, accepted or rejected.")
    committed_at: str = Field(default="", description="Submission date-time; basis of the data_safety_review clock.")


class RandomizedItemsDisclosure(BaseModel):
    """The loot-box odds disclosure and its territorial prohibitions."""

    id: str = Field(default="", description="Disclosure id, rid_*.")
    game_id: str = Field(default="", description="Owning title.")
    has_paid_randomized_items: bool = Field(default=False, description="Whether any purchasable item contains randomized content.")
    mechanics: List[str] = Field(default=[], description="Subset of loot_box, gacha, mystery_box, card_pack, spin_wheel.")
    odds_disclosure_url: Optional[str] = Field(default=None, description="Public odds page; required for paid randomized items.")
    odds_shown_before_purchase: bool = Field(default=False, description="Required true when paid randomized items exist.")
    product_ids: List[str] = Field(default=[], description="InAppProduct ids that award randomized items.")
    restricted_territories: List[str] = Field(default=[], description="CLDR codes where the mechanics are withheld.")
    declared_at: str = Field(default="", description="Declaration date-time.")


class CountryTargeting(BaseModel):
    """Play CountryTargeting for a production-track staged rollout."""

    countries: List[str] = Field(default=[], description="Countries to target, as two letter CLDR codes.")
    include_rest_of_world: bool = Field(default=False, description="Whether the rest of the world is included.")


class TrackRelease(BaseModel):
    """The Play rollout state machine for a single track release."""

    name: str = Field(default="", description="Release name; Play generates it from versionName when unset.")
    version_codes: List[str] = Field(default=[], description="int64 version codes in the release.")
    release_notes: List[Dict[str, str]] = Field(default=[], description="{language BCP-47, text} entries.")
    status: str = Field(default="draft", description="statusUnspecified, draft, inProgress, halted or completed.")
    user_fraction: Optional[float] = Field(default=None, gt=0, lt=1, description="0 < f < 1 staged-rollout fraction; only for inProgress/halted.")
    country_targeting: Optional[CountryTargeting] = Field(default=None, description="Only settable for inProgress releases in the production track.")
    in_app_update_priority: int = Field(default=0, ge=0, le=5, description="0-5 in-app update priority; immutable once rolled out.")


class Track(BaseModel):
    """A Play track's configuration and its active releases."""

    track: str = Field(default="production", description="Track identifier, e.g. production, beta or wear:production.")
    form_factor: str = Field(default="mobile", description="mobile, wear, automotive, tv or xr.")
    releases: List[TrackRelease] = Field(default=[], description="Active/desired TrackRelease entries in the track.")


class Game(BaseModel):
    """A title's two store identities and policy posture."""

    id: str = Field(default="", description="Desk identifier, game_*.")
    name: str = Field(default="", description="Marketing title.")
    package_name: str = Field(default="", description="Google Play applicationId, reverse-DNS and unique.")
    apple_app_id: str = Field(default="", description="App Store Connect app id, digits and unique.")
    platforms: List[str] = Field(default=["ANDROID", "IOS"], description="Subset of ANDROID, IOS.")
    genre: str = Field(default="casual", description="One of the game_genres reference rows.")
    monetization_model: str = Field(default="free_to_play", description="free_to_play, paid or subscription.")
    has_randomized_items: bool = Field(default=False, description="Whether any mechanic awards randomized paid items.")
    target_api_level: int = Field(default=35, ge=33, description="targetSdkVersion of the production build.")
    min_api_level: int = Field(default=24, ge=0, description="minSdkVersion, <= target_api_level.")
    primary_age_band: str = Field(default="13+", description="Declared age-rating band.")
    current_version_string: str = Field(default="1.0.0", description="Live version string.")
    current_version_code: str = Field(default="1", description="Live Play versionCode, int64 as string.")
    tracks: List[Track] = Field(default=[], description="Play track configuration and active releases.")
    content_rating: Optional[ContentRating] = Field(default=None, description="Current IARC projection; null until submitted.")
    age_rating_declaration: Optional[AgeRatingDeclaration] = Field(default=None, description="Apple descriptor projection; null until declared.")
    data_safety: Optional[DataSafetyDeclaration] = Field(default=None, description="Play Data safety projection; null until declared.")
    randomized_items_disclosure: Optional[RandomizedItemsDisclosure] = Field(default=None, description="Current loot-box odds disclosure; null until declared.")
    state: str = Field(default="in_development", description="Play publish state: in_development, live or unpublished.")


class Build(BaseModel):
    """An uploaded artifact that a release train attaches."""

    id: str = Field(default="", description="Desk identifier, bld_*.")
    game_id: str = Field(default="", description="Owning Game.")
    platform: str = Field(default="ANDROID", description="ANDROID or IOS.")
    version_code: Optional[str] = Field(default=None, description="Play versionCode as int64 string, monotonic per game; null for IOS.")
    apple_build_number: Optional[str] = Field(default=None, description="CFBundleVersion, digits; null for ANDROID.")
    version_string: str = Field(default="", description="Human version, e.g. 4.12.0.")
    target_api_level: Optional[int] = Field(default=None, description="Android target API level; null for IOS.")
    min_api_level: Optional[int] = Field(default=None, description="Android min API level; null for IOS.")
    bundle_size_bytes: int = Field(default=1, gt=0, description="Upload size in bytes, > 0.")
    build_state: str = Field(default="PROCESSING", description="PROCESSING, FAILED, INVALID or VALID.")
    uploaded_at: str = Field(default="", description="Upload date-time; basis of the build expiry clock.")
    expires_at: Optional[str] = Field(default=None, description="uploaded_at + build_expiry_days.")
    release_id: Optional[str] = Field(default=None, description="Train currently using the build; null when unattached.")


class PendingChange(BaseModel):
    """One uncommitted Play mutation queued on an edit."""

    change_type: str = Field(default="track_release", description="Mutation kind; only track_release is produced.")
    release_id: str = Field(default="", description="Train the mutation belongs to.")
    track: str = Field(default="production", description="Play track the mutation targets.")
    track_release: Optional[TrackRelease] = Field(default=None, description="Queued TrackRelease state.")


class PlayEdit(BaseModel):
    """The Play transaction wrapper; mutations are invisible until committed."""

    id: str = Field(default="", description="AppEdit id usable in subsequent API calls.")
    expiry_time_seconds: str = Field(default="0", description="Epoch seconds at which the edit expires.")
    opened_at: str = Field(default="", description="When the desk opened it; basis of the edit-expiry clock.")
    pending_changes: List[PendingChange] = Field(default=[], description="Uncommitted track mutations queued on the edit.")
    committed: bool = Field(default=False, description="Set true by commit_play_edit; false means nothing reached the store.")


class StoreVersion(BaseModel):
    """The Apple appStoreVersions resource and its review/release state machine."""

    id: str = Field(default="", description="Opaque appStoreVersions id.")
    release_id: str = Field(default="", description="Owning Release train.")
    platform: str = Field(default="IOS", description="IOS, MAC_OS, ...")
    version_string: str = Field(default="", description="Must equal the train's version_string.")
    app_version_state: str = Field(default="PREPARE_FOR_SUBMISSION", description="Current AppVersionState.")
    app_store_state: Optional[str] = Field(default=None, description="Deprecated legacy AppStoreVersionState alias.")
    release_type: str = Field(default="AFTER_APPROVAL", description="MANUAL, AFTER_APPROVAL or SCHEDULED.")
    earliest_release_date: Optional[str] = Field(default=None, description="Scheduled availability moment; only when release_type is SCHEDULED.")
    copyright: str = Field(default="", description="Copyright line, at most 200 characters.")
    created_date: str = Field(default="", description="Creation date-time.")
    downloadable: bool = Field(default=False, description="Whether the version is downloadable.")
    review_type: str = Field(default="APP_STORE", description="APP_STORE or NOTARIZATION.")
    build_id: Optional[str] = Field(default=None, description="Attached Build; an expired build cannot be attached.")


class ReviewItem(BaseModel):
    """One item inside an App Review submission."""

    type: str = Field(default="APP_STORE_VERSION", description="APP_STORE_VERSION, IN_APP_PURCHASE or IN_APP_EVENT.")
    id: str = Field(default="", description="Resource id of the item.")
    state: str = Field(default="WAITING_FOR_REVIEW", description="Review state of the item.")


class ReviewMessage(BaseModel):
    """One message on an App Review thread."""

    id: str = Field(default="", description="Message id.")
    sender: str = Field(default="APPLE", description="APPLE or DEVELOPER.")
    created_date: str = Field(default="", description="Message date-time; basis of the reply-window clock.")
    body: str = Field(default="", description="Message body.")
    resolved: bool = Field(default=False, description="Whether the message has been resolved.")


class RejectionReason(BaseModel):
    """One rejection reason recorded on a submission."""

    code: str = Field(default="", description="Guideline code, e.g. 3.1.1.")
    title: str = Field(default="", description="Short title of the rejection.")
    detail: str = Field(default="", description="Full rejection detail.")


class ReviewSubmission(BaseModel):
    """The App Review submission envelope, the rejection ledger and the message thread."""

    id: str = Field(default="", description="Submission id.")
    store_version_id: str = Field(default="", description="StoreVersion under review.")
    platform: str = Field(default="IOS", description="Platform under review.")
    state: str = Field(default="READY_FOR_REVIEW", description="READY_FOR_REVIEW, WAITING_FOR_REVIEW, IN_REVIEW, UNRESOLVED_ISSUES, CANCELING, COMPLETING or COMPLETE.")
    submitted_date: str = Field(default="", description="Submission date-time; basis of the review_first_response clock.")
    items: List[ReviewItem] = Field(default=[], description="Items in the submission.")
    messages: List[ReviewMessage] = Field(default=[], description="App Review message thread.")
    rejection_reasons: List[RejectionReason] = Field(default=[], description="Populated when the submission ends rejected.")


class PhasedRelease(BaseModel):
    """The Apple 7-day staged release and its pause budget."""

    id: str = Field(default="", description="Phased-release id, pr_*.")
    store_version_id: str = Field(default="", description="Owning StoreVersion; never the first version of an app.")
    phased_release_state: str = Field(default="INACTIVE", description="INACTIVE, ACTIVE, PAUSED or COMPLETE.")
    start_date: Optional[str] = Field(default=None, description="When the release started.")
    current_day_number: int = Field(default=1, ge=1, le=7, description="Day of the 7-day schedule, 1-7.")
    total_pause_duration: int = Field(default=0, ge=0, description="Accumulated pause days against the budget.")


class VersionRange(BaseModel):
    """Inclusive version-code range targeted by a recovery action."""

    version_code_from: str = Field(default="", description="First version code in range.")
    version_code_to: str = Field(default="", description="Last version code in range.")


class SdkRange(BaseModel):
    """Android SDK range targeted by a recovery action."""

    min: int = Field(default=0, ge=0, description="Minimum Android API level.")
    max: int = Field(default=0, ge=0, description="Maximum Android API level.")


class RecoveryTargeting(BaseModel):
    """Fixed targeting of a Play app recovery action."""

    all_users: bool = Field(default=False, description="Whether every user is targeted.")
    version_ranges: List[VersionRange] = Field(default=[], description="Version code ranges affected.")
    regions: List[str] = Field(default=[], description="CLDR regions affected.")
    android_sdks: List[SdkRange] = Field(default=[], description="Android SDK ranges affected.")


class AppRecovery(BaseModel):
    """Play's rollback action for a bad rollout that has already completed."""

    id: str = Field(default="", description="Recovery action id, rec_*.")
    release_id: str = Field(default="", description="Train being recovered.")
    package_name: str = Field(default="", description="Target Play applicationId.")
    version_code: str = Field(default="", description="The bad, already-live version code being recovered from.")
    recovery_status: str = Field(default="DRAFT", description="DRAFT, DEPLOYING, DEPLOYED, CANCELED or FAILED.")
    targeting: RecoveryTargeting = Field(default_factory=RecoveryTargeting, description="Targeting fixed at create time.")
    created_at: str = Field(default="", description="Creation date-time.")
    deployed_at: Optional[str] = Field(default=None, description="Deploy date-time; null while DRAFT.")


class ProductListing(BaseModel):
    """A localized store listing for an in-app product."""

    title: str = Field(default="", description="Localized title.")
    description: str = Field(default="", description="Localized description.")
    benefits: List[str] = Field(default=[], description="Benefit bullets.")


class InAppProduct(BaseModel):
    """The monetization catalog entry across both stores."""

    id: str = Field(default="", description="Desk id, iap_*.")
    game_id: str = Field(default="", description="Owning title.")
    sku: str = Field(default="", description="Play sku, unique within the app.")
    apple_product_id: str = Field(default="", description="App Store Connect productId, reverse-DNS and unique.")
    name: str = Field(default="", description="Internal product name.")
    purchase_type: str = Field(default="managedUser", description="Play managedUser/subscription or an Apple purchase type.")
    status: str = Field(default="inactive", description="Play status: active or inactive.")
    state: str = Field(default="MISSING_METADATA", description="Apple in-app product state.")
    default_price: Optional[Money] = Field(default=None, description="Default price; cannot be zero and must match the merchant currency.")
    prices: Dict[str, Money] = Field(default={}, description="Region CLDR code -> price; no entry may be zero.")
    listings: Dict[str, ProductListing] = Field(default={}, description="BCP-47 -> localized listing.")
    default_language: str = Field(default="en-US", description="Default BCP-47 locale.")
    subscription_period: Optional[str] = Field(default=None, description="ISO-8601 period; null when not a subscription.")
    trial_period: Optional[str] = Field(default=None, description="Trial period P7D..P999D; null when unused.")
    grace_period: Optional[str] = Field(default=None, description="P0D, P3D, P7D, P14D or P30D; null when unused.")
    randomized_items: bool = Field(default=False, description="Whether this SKU awards randomized items.")
    release_id: Optional[str] = Field(default=None, description="Train shipping the product change; null when unattached.")


class ReleaseDeskPlay(BaseModel):
    """Desk-normalized Play side of a release train."""

    play_edit_id: Optional[str] = Field(default=None, description="Open Play edit id, null once committed.")
    track: str = Field(default="production", description="Play track the train targets.")
    release_status: Optional[str] = Field(default=None, description="Committed TrackRelease status.")
    user_fraction: Optional[float] = Field(default=None, description="Committed staged-rollout fraction.")
    version_codes: List[str] = Field(default=[], description="Committed version codes.")


class PhasedReleaseSummary(BaseModel):
    """Desk-normalized snapshot of a train's phased release."""

    id: str = Field(default="", description="Phased-release id.")
    phased_release_state: str = Field(default="INACTIVE", description="INACTIVE, ACTIVE, PAUSED or COMPLETE.")
    start_date: Optional[str] = Field(default=None, description="When the release started.")
    current_day_number: int = Field(default=1, description="Day of the 7-day schedule.")
    total_pause_duration: int = Field(default=0, description="Accumulated pause days.")


class ReleaseDeskAppStore(BaseModel):
    """Desk-normalized App Store side of a release train."""

    store_version_id: Optional[str] = Field(default=None, description="StoreVersion resource id.")
    app_version_state: Optional[str] = Field(default=None, description="Current Apple AppVersionState.")
    release_type: Optional[str] = Field(default=None, description="MANUAL, AFTER_APPROVAL or SCHEDULED.")
    phased_release: Optional[PhasedReleaseSummary] = Field(default=None, description="Phased-release snapshot.")


class CreatedDeadline(BaseModel):
    """A StoreDeadline row a train's advance created (snapshot, not a store of truth)."""

    deadline_id: str = Field(default="", description="DDL-##### identifier.")
    category: str = Field(default="", description="One of the deadline_categories rows.")
    due_at: str = Field(default="", description="Due moment.")
    hours_remaining: float = Field(default=0.0, description="Hours from now to due_at.")
    status: str = Field(default="upcoming", description="upcoming, due_soon or overdue.")


class Release(BaseModel):
    """The release train binding one build to one channel across both stores."""

    id: str = Field(default="", description="Desk identifier, rel_*.")
    game_id: str = Field(default="", description="Owning Game.")
    version_string: str = Field(default="", description="Version shipped by the train.")
    version_code: Optional[str] = Field(default=None, description="Play version code shipped by the train.")
    apple_build_number: Optional[str] = Field(default=None, description="Apple build number shipped by the train.")
    build_id: str = Field(default="", description="Attached Build.")
    channel: str = Field(default="production", description="Store channel the train ships to.")
    state: str = Field(default="preparing", description="preparing, rolling_out, paused or released.")
    created_at: str = Field(default="", description="Train creation date-time.")
    updated_at: str = Field(default="", description="Last store-side change date-time.")
    released_at: Optional[str] = Field(default=None, description="Date-time the train reached released.")
    play: ReleaseDeskPlay = Field(default_factory=ReleaseDeskPlay, description="Desk-normalized Play side.")
    app_store: ReleaseDeskAppStore = Field(default_factory=ReleaseDeskAppStore, description="Desk-normalized App Store side.")
    content_rating_id: Optional[str] = Field(default=None, description="ContentRating that gated the train.")
    age_rating_declaration_id: Optional[str] = Field(default=None, description="AgeRatingDeclaration in force for the train.")
    randomized_items_disclosure_id: Optional[str] = Field(default=None, description="RandomizedItemsDisclosure in force for the train.")
    deadlines_created: List[CreatedDeadline] = Field(default=[], description="StoreDeadline rows spawned by the train's advances.")


class ReleaseEvent(BaseModel):
    """Append-only ledger proving an advance landed in a store."""

    event_id: str = Field(default="", description="evt_* identifier.")
    game_id: str = Field(default="", description="Scope game.")
    release_id: Optional[str] = Field(default=None, description="Scope train; null for game-level declarations.")
    type: str = Field(default="", description="Closed event-type list.")
    store: str = Field(default="google_play", description="google_play or app_store_connect.")
    created_at: str = Field(default="", description="Event date-time.")
    payload_ref: str = Field(default="", description="Id of the object the event recorded.")


# ---------------------------------------------------------------------------
# Seeded catalogue (keeps every workflow reachable from an empty config)
# ---------------------------------------------------------------------------
GAME_STARFALL = "game_1000"
GAME_PIXEL = "game_1001"
SEED_RELEASE = "rel_07000"
SEED_STORE_VERSION = "sv_00001"
SEED_SUBMISSION = "rs_00001"
SEED_PRODUCT_RANDOMIZED = "iap_00001"

SEED_COUNTERS: Dict[str, int] = {
    "game": 1002,
    "build": 30004,
    "release": 7001,
    "play_edit": 1,
    "store_version": 2,
    "review_submission": 2,
    "phased_release": 1,
    "app_recovery": 1,
    "in_app_product": 3,
    "release_event": 5,
    "content_rating": 2,
    "age_rating_declaration": 2,
    "data_safety": 2,
    "randomized_items": 2,
    "deadline": 1,
}


def _seed_starfall_content_rating() -> ContentRating:
    """The live IARC projection of the shipped title."""
    return ContentRating(
        id="cr_00001",
        game_id=GAME_STARFALL,
        questionnaire_email="ratings@northlight.games",
        category="GAME",
        draft=False,
        randomized_items_declared=True,
        submitted_at="2026-05-18T10:00:00Z",
        results=[
            ContentRatingResult(authority="ESRB", rating_label="TEEN", min_age=13,
                                territories=["US", "CA", "MX"],
                                descriptors=["In-Game Purchases", "Users Interact"]),
            ContentRatingResult(authority="PEGI", rating_label="PEGI 12", min_age=12,
                                territories=["GB", "DE", "FR", "NL", "BE", "ES", "IT", "SE", "DK"],
                                descriptors=["In-Game Purchases"]),
            ContentRatingResult(authority="USK", rating_label="USK: Ages 12 and above", min_age=12,
                                territories=["DE"], descriptors=["In-Game Purchases"]),
            ContentRatingResult(authority="GRAC", rating_label="15+", min_age=15,
                                territories=["KR"], descriptors=["In-Game Purchases"]),
        ],
        overridden_by_authority=False,
        valid_for_version_string="3.4.0",
    )


def _seed_starfall_age_rating() -> AgeRatingDeclaration:
    """The Apple descriptor declaration in force for the shipped title."""
    return AgeRatingDeclaration(
        id="ard_00001",
        game_id=GAME_STARFALL,
        advertising=False,
        gambling=False,
        gambling_simulated="INFREQUENT_OR_MILD",
        loot_box=True,
        messaging_and_chat=True,
        mature_or_suggestive_themes="INFREQUENT_OR_MILD",
        user_generated_content=True,
        violence_cartoon_or_fantasy="INFREQUENT_OR_MILD",
        age_rating_override_v2="NONE",
        korea_age_rating_override="NONE",
        computed_age_rating="13+",
    )


def _seed_starfall_data_safety() -> DataSafetyDeclaration:
    """The submitted Play Data safety section for the shipped title."""
    return DataSafetyDeclaration(
        id="dsd_00001",
        game_id=GAME_STARFALL,
        data_collected=[
            DataCollectionEntry(data_type="Personal info", collected=True, shared=False,
                                purposes=["App functionality", "Analytics"], optional=False),
            DataCollectionEntry(data_type="Financial info", collected=True, shared=False,
                                purposes=["App functionality"], optional=True),
            DataCollectionEntry(data_type="Device or other IDs", collected=True, shared=True,
                                purposes=["Advertising or marketing"], optional=False),
        ],
        encrypted_in_transit=True,
        deletion_request_mechanism="In-app account settings request plus privacy@northlight.games.",
        account_deletion_url="https://northlight.games/starfall/account-deletion",
        status="submitted",
        committed_at="2026-05-30T09:00:00Z",
    )


def _seed_starfall_disclosure() -> RandomizedItemsDisclosure:
    """The loot-box odds disclosure that must agree with the other three declarations."""
    return RandomizedItemsDisclosure(
        id="rid_00001",
        game_id=GAME_STARFALL,
        has_paid_randomized_items=True,
        mechanics=["loot_box", "gacha"],
        odds_disclosure_url="https://northlight.games/starfall/odds",
        odds_shown_before_purchase=True,
        product_ids=[SEED_PRODUCT_RANDOMIZED],
        restricted_territories=[],
        declared_at="2026-05-18T10:05:00Z",
    )


def _seed_games() -> Dict[str, Game]:
    """The two seeded titles: one live, one still in development."""
    starfall = Game(
        id=GAME_STARFALL,
        name="Starfall Odyssey",
        package_name="com.northlight.starfall",
        apple_app_id="1551238042",
        platforms=["ANDROID", "IOS"],
        genre="rpg",
        monetization_model="free_to_play",
        has_randomized_items=True,
        target_api_level=35,
        min_api_level=24,
        primary_age_band="13+",
        current_version_string="3.4.0",
        current_version_code="3400",
        tracks=[
            Track(track="production", form_factor="mobile", releases=[
                TrackRelease(
                    name="3.4.0",
                    version_codes=["3400"],
                    release_notes=[
                        {"language": "en-US", "text": "Season 7: The Emberwake arrives."},
                        {"language": "de-DE", "text": "Staffel 7: Emberwake ist da."},
                    ],
                    status="completed",
                    user_fraction=None,
                    in_app_update_priority=3,
                ),
            ]),
            Track(track="beta", form_factor="mobile", releases=[]),
        ],
        content_rating=_seed_starfall_content_rating(),
        age_rating_declaration=_seed_starfall_age_rating(),
        data_safety=_seed_starfall_data_safety(),
        randomized_items_disclosure=_seed_starfall_disclosure(),
        state="live",
    )
    pixel = Game(
        id=GAME_PIXEL,
        name="Pixel Drift Racers",
        package_name="com.northlight.pixeldrift",
        apple_app_id="1553998417",
        platforms=["ANDROID", "IOS"],
        genre="racing",
        monetization_model="free_to_play",
        has_randomized_items=False,
        target_api_level=35,
        min_api_level=24,
        primary_age_band="9+",
        current_version_string="1.0.0",
        current_version_code="1",
        tracks=[Track(track="production", form_factor="mobile", releases=[])],
        content_rating=None,
        age_rating_declaration=None,
        data_safety=None,
        randomized_items_disclosure=None,
        state="in_development",
    )
    return {starfall.id: starfall, pixel.id: pixel}


def _seed_builds() -> Dict[str, Build]:
    """Uploaded artifacts: two attached to the shipped train, two ready to release."""
    builds = [
        Build(id="bld_30000", game_id=GAME_STARFALL, platform="ANDROID", version_code="3400",
              apple_build_number=None, version_string="3.4.0", target_api_level=35, min_api_level=24,
              bundle_size_bytes=284317696, build_state="VALID", uploaded_at="2026-05-19T07:30:00Z",
              expires_at="2026-08-17T07:30:00Z", release_id=SEED_RELEASE),
        Build(id="bld_30001", game_id=GAME_STARFALL, platform="IOS", version_code=None,
              apple_build_number="3400", version_string="3.4.0", target_api_level=None, min_api_level=None,
              bundle_size_bytes=312475648, build_state="VALID", uploaded_at="2026-05-19T07:35:00Z",
              expires_at="2026-08-17T07:35:00Z", release_id=SEED_RELEASE),
        Build(id="bld_30002", game_id=GAME_PIXEL, platform="ANDROID", version_code="2",
              apple_build_number=None, version_string="1.1.0", target_api_level=35, min_api_level=24,
              bundle_size_bytes=173015040, build_state="VALID", uploaded_at="2026-05-30T09:00:00Z",
              expires_at="2026-08-28T09:00:00Z", release_id=None),
        Build(id="bld_30003", game_id=GAME_PIXEL, platform="IOS", version_code=None,
              apple_build_number="2", version_string="1.1.0", target_api_level=None, min_api_level=None,
              bundle_size_bytes=195035136, build_state="VALID", uploaded_at="2026-05-30T09:05:00Z",
              expires_at="2026-08-28T09:05:00Z", release_id=None),
    ]
    return {build.id: build for build in builds}


def _seed_releases() -> Dict[str, Release]:
    """The one shipped train, reconciled on both stores."""
    release = Release(
        id=SEED_RELEASE,
        game_id=GAME_STARFALL,
        version_string="3.4.0",
        version_code="3400",
        apple_build_number="3400",
        build_id="bld_30000",
        channel="production",
        state="released",
        created_at="2026-05-19T08:00:00Z",
        updated_at="2026-05-24T12:00:00Z",
        released_at="2026-05-24T12:00:00Z",
        content_rating_id="cr_00001",
        age_rating_declaration_id="ard_00001",
        randomized_items_disclosure_id="rid_00001",
    )
    release.play.play_edit_id = None
    release.play.track = "production"
    release.play.release_status = "completed"
    release.play.user_fraction = None
    release.play.version_codes = ["3400"]
    release.app_store.store_version_id = SEED_STORE_VERSION
    release.app_store.app_version_state = "READY_FOR_DISTRIBUTION"
    release.app_store.release_type = "AFTER_APPROVAL"
    release.app_store.phased_release = None
    return {release.id: release}


def _seed_store_versions() -> Dict[str, StoreVersion]:
    """The appStoreVersions resource of the shipped train."""
    version = StoreVersion(
        id=SEED_STORE_VERSION,
        release_id=SEED_RELEASE,
        platform="IOS",
        version_string="3.4.0",
        app_version_state="READY_FOR_DISTRIBUTION",
        app_store_state=None,
        release_type="AFTER_APPROVAL",
        earliest_release_date=None,
        copyright="\u00a9 2026 Northlight Interactive ApS",
        created_date="2026-05-19T08:30:00Z",
        downloadable=True,
        review_type="APP_STORE",
        build_id="bld_30001",
    )
    return {version.id: version}


def _seed_submissions() -> Dict[str, ReviewSubmission]:
    """The completed App Review submission of the shipped train."""
    submission = ReviewSubmission(
        id=SEED_SUBMISSION,
        store_version_id=SEED_STORE_VERSION,
        platform="IOS",
        state="COMPLETE",
        submitted_date="2026-05-19T09:00:00Z",
        items=[ReviewItem(type="APP_STORE_VERSION", id=SEED_STORE_VERSION, state="ACCEPTED")],
        messages=[],
        rejection_reasons=[],
    )
    return {submission.id: submission}


def _seed_products() -> Dict[str, InAppProduct]:
    """One live randomized SKU and one subscription still needing metadata."""
    stage = PublisherProfile()
    gems = InAppProduct(
        id=SEED_PRODUCT_RANDOMIZED,
        game_id=GAME_STARFALL,
        sku="starfall_gems_100",
        apple_product_id="com.northlight.starfall.gems100",
        name="100 Star Gems",
        purchase_type="managedUser",
        status="active",
        state="READY_TO_SUBMIT",
        default_price=Money(currency_code=stage.default_merchant_currency, units="4", nanos=990000000),
        prices={
            "US": Money(currency_code="USD", units="4", nanos=990000000),
            "GB": Money(currency_code="GBP", units="3", nanos=490000000),
            "DE": Money(currency_code="EUR", units="4", nanos=490000000),
        },
        listings={
            "en-US": ProductListing(title="100 Star Gems", description="A pouch of 100 Star Gems.",
                                    benefits=["Instant delivery"]),
            "de-DE": ProductListing(title="100 Sternengems", description="Ein Beutel mit 100 Sternengems.",
                                    benefits=["Sofortige Lieferung"]),
        },
        default_language="en-US",
        randomized_items=True,
        release_id=None,
    )
    season_pass = InAppProduct(
        id="iap_00002",
        game_id=GAME_STARFALL,
        sku="starfall_season_pass",
        apple_product_id="com.northlight.starfall.seasonpass",
        name="Season Pass",
        purchase_type="auto_renewable_subscription",
        status="inactive",
        state="MISSING_METADATA",
        default_price=None,
        prices={},
        listings={},
        default_language="en-US",
        subscription_period="P1M",
        trial_period="P7D",
        grace_period="P3D",
        randomized_items=False,
        release_id=None,
    )
    return {gems.id: gems, season_pass.id: season_pass}


def _seed_events() -> Dict[str, ReleaseEvent]:
    """The tail of the append-only ledger for the shipped train."""
    rows = [
        ("evt_00001", "build.registered", "google_play", "bld_30000", "2026-05-19T07:30:00Z"),
        ("evt_00002", "release.created", "google_play", SEED_RELEASE, "2026-05-19T08:00:00Z"),
        ("evt_00003", "review.submitted", "app_store_connect", SEED_SUBMISSION, "2026-05-19T09:00:00Z"),
        ("evt_00004", "version.released", "app_store_connect", SEED_STORE_VERSION, "2026-05-24T12:00:00Z"),
    ]
    result: Dict[str, ReleaseEvent] = {}
    for event_id, event_type, store, payload_ref, created_at in rows:
        result[event_id] = ReleaseEvent(
            event_id=event_id,
            game_id=GAME_STARFALL,
            release_id=SEED_RELEASE,
            type=event_type,
            store=store,
            created_at=created_at,
            payload_ref=payload_ref,
        )
    return result


class GameReleaseDeskState(BaseModel):
    """Top-level state: profile, catalogue, release trains, declarations and the event ledger."""

    current_time: str = Field(default="2026-06-01T09:00:00Z", description="Current instant as an ISO-8601 string.")
    profile: PublisherProfile = Field(default_factory=PublisherProfile, description="The single publisher account.")
    games: Dict[str, Game] = Field(default_factory=_seed_games, description="Catalogue keyed by game id.")
    builds: Dict[str, Build] = Field(default_factory=_seed_builds, description="Uploaded artifacts keyed by build id.")
    releases: Dict[str, Release] = Field(default_factory=_seed_releases, description="Release trains keyed by release id.")
    play_edits: Dict[str, PlayEdit] = Field(default_factory=dict, description="Play edit transactions keyed by edit id.")
    store_versions: Dict[str, StoreVersion] = Field(default_factory=_seed_store_versions, description="App Store versions keyed by resource id.")
    review_submissions: Dict[str, ReviewSubmission] = Field(default_factory=_seed_submissions, description="App Review submissions keyed by id.")
    phased_releases: Dict[str, PhasedRelease] = Field(default_factory=dict, description="Phased releases keyed by id.")
    app_recoveries: Dict[str, AppRecovery] = Field(default_factory=dict, description="Play recovery actions keyed by id.")
    in_app_products: Dict[str, InAppProduct] = Field(default_factory=_seed_products, description="Monetization catalog keyed by iap_* id.")
    release_events: Dict[str, ReleaseEvent] = Field(default_factory=_seed_events, description="Append-only event ledger keyed by event id.")
    counters: Dict[str, int] = Field(
        default_factory=lambda: dict(SEED_COUNTERS),
        description="Deterministic next-id counters per id kind; every authoring-policy counter path resolves here.",
    )


DATABASE_SCHEMA = [
    PolicyWindows,
    PublisherProfile,
    Money,
    ContentRatingResult,
    ContentRating,
    AgeRatingDeclaration,
    DataCollectionEntry,
    DataSafetyDeclaration,
    RandomizedItemsDisclosure,
    CountryTargeting,
    TrackRelease,
    Track,
    Game,
    Build,
    PendingChange,
    PlayEdit,
    StoreVersion,
    ReviewItem,
    ReviewMessage,
    RejectionReason,
    ReviewSubmission,
    PhasedRelease,
    VersionRange,
    SdkRange,
    RecoveryTargeting,
    AppRecovery,
    ProductListing,
    InAppProduct,
    ReleaseDeskPlay,
    PhasedReleaseSummary,
    ReleaseDeskAppStore,
    CreatedDeadline,
    Release,
    ReleaseEvent,
    GameReleaseDeskState,
]


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/profile",
        "/games",
        "/builds",
        "/releases",
        "/play_edits",
        "/store_versions",
        "/review_submissions",
        "/phased_releases",
        "/app_recoveries",
        "/in_app_products",
        "/release_events",
        "/counters",
    ],
    "advance": [
        "/games",
        "/builds",
        "/releases",
        "/play_edits",
        "/store_versions",
        "/review_submissions",
        "/phased_releases",
        "/app_recoveries",
        "/in_app_products",
        "/release_events",
        "/counters",
    ],
    "protected": [
        "/profile/publisher_name",
        "/profile/google_developer_account_id",
        "/profile/service_account_email",
        "/profile/apple_team_id",
        "/profile/apple_issuer_id",
        "/profile/apple_key_id",
        "/profile/default_merchant_currency",
        "/release_events",
        "/games/*/id",
        "/games/*/package_name",
        "/games/*/apple_app_id",
    ],
    "collections": {
        "/games": {"key": "id", "counter": "/counters/game"},
        "/builds": {"key": "id", "counter": "/counters/build"},
        "/releases": {"key": "id", "counter": "/counters/release"},
        "/play_edits": {"key": "id", "counter": "/counters/play_edit"},
        "/store_versions": {"key": "id", "counter": "/counters/store_version"},
        "/review_submissions": {"key": "id", "counter": "/counters/review_submission"},
        "/phased_releases": {"key": "id", "counter": "/counters/phased_release"},
        "/app_recoveries": {"key": "id", "counter": "/counters/app_recovery"},
        "/in_app_products": {"key": "id", "counter": "/counters/in_app_product"},
        "/release_events": {"key": "event_id", "counter": "/counters/release_event"},
    },
}

_TERMINAL_RELEASE_STATES = ("released",)


def _val_authoring_fk(after: dict) -> None:
    """Referential-integrity checks over an authored state."""
    games = after.get("games", {}) or {}
    builds = after.get("builds", {}) or {}
    releases = after.get("releases", {}) or {}
    edits = after.get("play_edits", {}) or {}
    versions = after.get("store_versions", {}) or {}
    submissions = after.get("review_submissions", {}) or {}
    phased = after.get("phased_releases", {}) or {}
    recoveries = after.get("app_recoveries", {}) or {}
    products = after.get("in_app_products", {}) or {}
    events = after.get("release_events", {}) or {}

    for bid, b in builds.items():
        if b.get("game_id") and b["game_id"] not in games:
            raise ValueError("build %s references unknown game %s" % (bid, b["game_id"]))
        if b.get("release_id") and b["release_id"] not in releases:
            raise ValueError("build %s references unknown release %s" % (bid, b["release_id"]))
    for rid, r in releases.items():
        if r.get("game_id") and r["game_id"] not in games:
            raise ValueError("release %s references unknown game %s" % (rid, r["game_id"]))
        if r.get("build_id") and r["build_id"] not in builds:
            raise ValueError("release %s references unknown build %s" % (rid, r["build_id"]))
        play = r.get("play", {}) or {}
        if play.get("play_edit_id") and play["play_edit_id"] not in edits:
            raise ValueError("release %s references unknown play edit %s" % (rid, play["play_edit_id"]))
        app_store = r.get("app_store", {}) or {}
        if app_store.get("store_version_id") and app_store["store_version_id"] not in versions:
            raise ValueError("release %s references unknown store version %s" % (rid, app_store["store_version_id"]))
        if r.get("state") == "released":
            play_status = play.get("release_status")
            if play_status not in ("completed", "inProgress"):
                raise ValueError("release %s is released but Play status is %r" % (rid, play_status))
            if app_store.get("app_version_state") != "READY_FOR_DISTRIBUTION":
                raise ValueError("release %s is released but the App Store version is not READY_FOR_DISTRIBUTION" % rid)
    for eid, e in edits.items():
        for change in e.get("pending_changes", []) or []:
            if change.get("release_id") and change["release_id"] not in releases:
                raise ValueError("edit %s queues a change for unknown release %s" % (eid, change["release_id"]))
    for sid, sv in versions.items():
        if sv.get("release_id") and sv["release_id"] not in releases:
            raise ValueError("store version %s references unknown release %s" % (sid, sv["release_id"]))
        if sv.get("build_id") and sv["build_id"] not in builds:
            raise ValueError("store version %s references unknown build %s" % (sid, sv["build_id"]))
    for sid, sub in submissions.items():
        if sub.get("store_version_id") and sub["store_version_id"] not in versions:
            raise ValueError("submission %s references unknown store version %s" % (sid, sub["store_version_id"]))
    for pid, ph in phased.items():
        if ph.get("store_version_id") and ph["store_version_id"] not in versions:
            raise ValueError("phased release %s references unknown store version %s" % (pid, ph["store_version_id"]))
    for aid, rec in recoveries.items():
        if rec.get("release_id") and rec["release_id"] not in releases:
            raise ValueError("recovery %s references unknown release %s" % (aid, rec["release_id"]))
    for pid, prod in products.items():
        if prod.get("game_id") and prod["game_id"] not in games:
            raise ValueError("product %s references unknown game %s" % (pid, prod["game_id"]))
        if prod.get("release_id") and prod["release_id"] not in releases:
            raise ValueError("product %s references unknown release %s" % (pid, prod["release_id"]))
    for eid, ev in events.items():
        if ev.get("game_id") and ev["game_id"] not in games:
            raise ValueError("event %s references unknown game %s" % (eid, ev["game_id"]))
        if ev.get("release_id") and ev["release_id"] not in releases:
            raise ValueError("event %s references unknown release %s" % (eid, ev["release_id"]))


def _val_authoring_randomized(after: dict) -> None:
    """The four randomized-items statements must agree."""
    for gid, game in (after.get("games", {}) or {}).items():
        has = bool(game.get("has_randomized_items"))
        cr = game.get("content_rating")
        if has and cr is not None and not cr.get("randomized_items_declared"):
            raise ValueError("game %s has randomized items but its content rating declares none" % gid)
        ard = game.get("age_rating_declaration")
        if has and ard is not None and not ard.get("loot_box"):
            raise ValueError("game %s has randomized items but its age rating declaration says lootBox=false" % gid)
        disc = game.get("randomized_items_disclosure")
        if disc is not None and bool(disc.get("has_paid_randomized_items")) != has:
            raise ValueError("game %s randomized-items disclosure disagrees with has_randomized_items" % gid)
        if disc is not None and disc.get("has_paid_randomized_items"):
            if not disc.get("odds_disclosure_url") or not disc.get("odds_shown_before_purchase"):
                raise ValueError("game %s declares paid randomized items without an odds disclosure shown before purchase" % gid)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a host-authored transition. Pure: never mutates its inputs.

    Raises ValueError for broken links, rewritten history or disagreeing declarations.
    """
    if mode not in ("seed", "advance"):
        raise ValueError("unknown authoring mode %r" % (mode,))

    before_events = before.get("release_events", {}) or {}
    after_events = after.get("release_events", {}) or {}
    for eid, ev in before_events.items():
        if eid not in after_events or after_events[eid] != ev:
            raise ValueError("committed event history for %s was rewritten or removed" % eid)

    before_releases = before.get("releases", {}) or {}
    for rid, rel in before_releases.items():
        if rel.get("state") in _TERMINAL_RELEASE_STATES:
            after_rel = (after.get("releases", {}) or {}).get(rid)
            if after_rel is None or after_rel.get("state") != "released":
                raise ValueError("release %s has already shipped and cannot leave the released state" % rid)

    if mode == "advance":
        before_games = before.get("games", {}) or {}
        after_games = after.get("games", {}) or {}
        for gid, game in before_games.items():
            if gid not in after_games:
                raise ValueError("game %s cannot be removed by an advance" % gid)
            for field_name in ("package_name", "apple_app_id", "id"):
                if game.get(field_name) != after_games[gid].get(field_name):
                    raise ValueError("game identity field %s of %s cannot change during an advance" % (field_name, gid))
        for field_name in ("publisher_name", "google_developer_account_id", "default_merchant_currency"):
            if (before.get("profile", {}) or {}).get(field_name) != (after.get("profile", {}) or {}).get(field_name):
                raise ValueError("publisher profile field %s cannot change during an advance" % field_name)

    _val_authoring_fk(after)
    _val_authoring_randomized(after)


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------
REFERENCE_DATA = {
    "deadline_categories": [
        {"category": "target_api_level_submission", "basis_field": "game_.target_api_level", "offset": "absolute 2026-08-31", "consequence": "new apps and app updates must target API level 36 to be submitted", "source": API_LEVEL_URL},
        {"category": "target_api_level_extension_window", "basis_field": "today", "offset": "absolute 2026-11-01 minus min_extension_request_days", "consequence": "extension request window closes; the app stops being distributable to new users on newer devices", "source": API_LEVEL_URL},
        {"category": "build_expiry", "basis_field": "build_.uploaded_at", "offset": "+90 days", "consequence": "build can no longer be attached to a version", "source": STATUS_URL},
        {"category": "play_edit_expiry", "basis_field": "play_edit.opened_at", "offset": "+60 minutes", "consequence": "edit no longer valid for use; uncommitted track changes are lost", "source": EDIT_URL},
        {"category": "play_staged_rollout_step", "basis_field": "track_release.updated_at", "offset": "+3 days", "consequence": "staged rollout stalls; the percentage is not increased automatically", "source": STAGED_URL},
        {"category": "phased_release_day", "basis_field": "phased_release.start_date", "offset": "day current_day_number of 7", "consequence": "day percentage missed; the update reaches fewer users than scheduled", "source": PHASED_URL},
        {"category": "phased_release_pause_budget", "basis_field": "phased_release.total_pause_duration", "offset": "max 7 days", "consequence": "paused release must resume or be completed immediately", "source": PHASED_STATE_URL},
        {"category": "review_first_response", "basis_field": "review_submission.submitted_date", "offset": "+24 hours", "consequence": "review response overdue; escalate", "source": STATUS_URL},
        {"category": "review_message_reply", "basis_field": "review_message.created_date", "offset": "+72 hours", "consequence": "unresolved issues delay the submission", "source": REVIEW_REPLY_URL},
        {"category": "scheduled_release", "basis_field": "store_version.earliest_release_date", "offset": "absolute earliest_release_date", "consequence": "scheduled availability missed", "source": STORE_VERSION_URL},
        {"category": "manual_release_window", "basis_field": "store_version.app_version_state = PENDING_DEVELOPER_RELEASE", "offset": "+7 days", "consequence": "version sits unreleased while accepted", "source": STATUS_URL},
        {"category": "data_safety_review", "basis_field": "data_safety.committed_at", "offset": "+48 hours", "consequence": "declaration still under Play review", "source": DATA_SAFETY_URL},
        {"category": "content_rating_refresh", "basis_field": "game_.current_version_string vs content_rating.valid_for_version_string", "offset": "immediate on content change", "consequence": "update may be rejected for misrepresenting content", "source": CONTENT_RATING_URL},
        {"category": "odds_disclosure_required", "basis_field": "in_app_product.activated_at", "offset": "before the first purchase is offered", "consequence": "product cannot be offered where odds are undisclosed", "source": LOOT_ODDS_URL},
        {"category": "export_compliance_review", "basis_field": "store_version.app_version_state = WAITING_FOR_EXPORT_COMPLIANCE", "offset": "+72 hours", "consequence": "version held in export compliance review", "source": STATUS_URL},
        {"category": "agreement_renewal", "basis_field": "publisher_profile.agreements_in_effect", "offset": "annual", "consequence": "app cannot distribute while agreements are out of effect", "source": STATUS_URL},
    ],
    "release_statuses": [
        {"status": "statusUnspecified", "description": "Unspecified status.", "source": TRACKS_URL},
        {"status": "draft", "description": "The release's APKs are not being served to users.", "source": TRACKS_URL},
        {"status": "inProgress", "description": "The release's APKs are being served to a fraction of users, determined by 'userFraction'.", "source": TRACKS_URL},
        {"status": "halted", "description": "The release's APKs will no longer be served to users. Users who already have these APKs are unaffected.", "source": TRACKS_URL},
        {"status": "completed", "description": "The release will have no further changes. Its APKs are being served to all users, unless they are eligible to APKs of a more recent release.", "source": TRACKS_URL},
    ],
    "store_version_states": [
        {"state": s, "description": "App Store Connect AppVersionState.", "source": STATUS_URL}
        for s in [
            "PREPARE_FOR_SUBMISSION", "READY_FOR_REVIEW", "WAITING_FOR_REVIEW", "IN_REVIEW", "ACCEPTED",
            "REJECTED", "METADATA_REJECTED", "DEVELOPER_REJECTED", "INVALID_BINARY",
            "WAITING_FOR_EXPORT_COMPLIANCE", "PENDING_DEVELOPER_RELEASE", "PENDING_APPLE_RELEASE",
            "PENDING_CONTRACT", "PROCESSING_FOR_DISTRIBUTION", "READY_FOR_DISTRIBUTION",
            "REPLACED_WITH_NEW_VERSION",
        ]
    ],
    "phased_release_states": [
        {"state": "INACTIVE", "description": "The release hasn't started.", "source": PHASED_STATE_URL},
        {"state": "ACTIVE", "description": "The release is being released over a 7-day period to a percentage of users, randomly selected.", "source": PHASED_STATE_URL},
        {"state": "PAUSED", "description": "The release is paused, at your request.", "source": PHASED_STATE_URL},
        {"state": "COMPLETE", "description": "The release has been released to all devices that have automatic updates enabled.", "source": PHASED_STATE_URL},
    ],
    "play_tracks": [
        {"track": t, "source": TRACKS_URL}
        for t in [
            "internal", "alpha", "beta", "production", "wear:internal", "wear:alpha", "wear:beta",
            "wear:production", "automotive:production", "tv:production", "xr:production",
            "closed_testing", "open_testing",
        ]
    ],
    "rating_authorities": [
        {"authority": "ESRB", "territories": "US,CA,MX", "scale": "EVERYONE,EVERYONE 10+,TEEN,MATURE,ADULTS ONLY", "source": CONTENT_RATING_URL},
        {"authority": "PEGI", "territories": "GB,DE,FR,NL,BE,ES,IT,SE,DK", "scale": "3,7,12,16,18,PARENTAL GUIDANCE RECOMMENDED", "source": CONTENT_RATING_URL},
        {"authority": "USK", "territories": "DE", "scale": "All ages,6,12,16,18", "source": CONTENT_RATING_URL},
        {"authority": "ACB", "territories": "AU", "scale": "General,Parental Guidance,Mature,MA 15+,R 18+", "source": CONTENT_RATING_URL},
        {"authority": "ClassInd", "territories": "BR", "scale": "All ages,10+,12+,14+,16+,18+", "source": CONTENT_RATING_URL},
        {"authority": "GRAC", "territories": "KR", "scale": "For all,12+,15+,19+", "source": CONTENT_RATING_URL},
        {"authority": "IARC_GENERIC", "territories": "JP,TR", "scale": "3+,7+,12+,16+,18+", "source": CONTENT_RATING_URL},
        {"authority": "GOOGLE_PLAY_KR", "territories": "KR", "scale": "3+,7+,12+,16+,19+", "source": CONTENT_RATING_URL},
        {"authority": "GOOGLE_PLAY_RU", "territories": "RU", "scale": "3+,7+,12+,16+,18+", "source": CONTENT_RATING_URL},
        {"authority": "Refused classification", "territories": "", "scale": "removes the title in that territory only", "source": CONTENT_RATING_URL},
    ],
    "age_rating_bands": [
        {"band": "4+", "apple_value": "NONE", "source": AGE_DECL_URL},
        {"band": "9+", "apple_value": "NINE_PLUS", "source": AGE_DECL_URL},
        {"band": "13+", "apple_value": "THIRTEEN_PLUS", "source": AGE_DECL_URL},
        {"band": "16+", "apple_value": "SIXTEEN_PLUS", "source": AGE_DECL_URL},
        {"band": "18+", "apple_value": "EIGHTEEN_PLUS", "source": AGE_DECL_URL},
        {"band": "UNRATED", "apple_value": "UNRATED", "source": AGE_DECL_URL},
    ],
    "age_rating_descriptors": (
        [{"field": f, "type": "boolean", "enum": "true|false", "source": AGE_DECL_URL}
         for f in [
             "advertising", "gambling", "healthOrWellnessTopics", "lootBox", "messagingAndChat",
             "parentalControls", "ageAssurance", "socialMedia", "socialMediaAgeRestricted",
             "unrestrictedWebAccess", "userGeneratedContent",
         ]]
        + [{"field": f, "type": "enum", "enum": "NONE|INFREQUENT_OR_MILD|FREQUENT_OR_INTENSE", "source": AGE_DECL_URL}
           for f in [
               "alcoholTobaccoOrDrugUseOrReferences", "contests", "gamblingSimulated", "gunsOrOtherWeapons",
               "medicalOrTreatmentInformation", "profanityOrCrudeHumor", "sexualContentGraphicAndNudity",
               "sexualContentOrNudity", "horrorOrFearThemes", "matureOrSuggestiveThemes",
               "violenceCartoonOrFantasy", "violenceRealistic",
               "violenceRealisticProlongedGraphicOrSadistic",
           ]]
    ),
    "android_api_levels": [
        {"level": "33", "codename": "Android 13", "policy_status": "legacy", "source": API_LEVEL_URL},
        {"level": "34", "codename": "Android 14", "policy_status": "legacy", "source": API_LEVEL_URL},
        {"level": "35", "codename": "Android 15", "policy_status": "required_for_existing_app_availability", "source": API_LEVEL_URL},
        {"level": "36", "codename": "Android 16", "policy_status": "required_for_updates_from_2026-08-31", "source": API_LEVEL_URL},
    ],
    "in_app_purchase_types": [
        {"purchase_type": "managedUser", "side": "play", "description": "One time purchase.", "source": IAP_URL},
        {"purchase_type": "subscription", "side": "play", "description": "In-app product with a recurring period.", "source": IAP_URL},
        {"purchase_type": "consumable", "side": "app_store_connect", "description": "Consumable in-app purchase.", "source": "https://developer.apple.com/help/app-store-connect/reference/in-app-purchases-and-subscriptions/in-app-purchase-types"},
        {"purchase_type": "non_consumable", "side": "app_store_connect", "description": "Non-consumable in-app purchase.", "source": "https://developer.apple.com/help/app-store-connect/reference/in-app-purchases-and-subscriptions/in-app-purchase-types"},
        {"purchase_type": "non_renewing_subscription", "side": "app_store_connect", "description": "Non-renewing subscription.", "source": "https://developer.apple.com/help/app-store-connect/reference/in-app-purchases-and-subscriptions/in-app-purchase-types"},
        {"purchase_type": "auto_renewable_subscription", "side": "app_store_connect", "description": "Auto-renewable subscription.", "source": "https://developer.apple.com/help/app-store-connect/reference/in-app-purchases-and-subscriptions/in-app-purchase-types"},
    ],
    "in_app_product_states": (
        [{"state": s, "side": "app_store_connect", "description": "Apple in-app purchase state.", "source": "https://developer.apple.com/help/app-store-connect/reference/in-app-purchases-and-subscriptions/in-app-purchase-statuses"}
         for s in ["MISSING_METADATA", "READY_TO_SUBMIT", "WAITING_FOR_REVIEW", "IN_REVIEW",
                   "DEVELOPER_ACTION_NEEDED", "PENDING_BINARY_APPROVAL", "APPROVED", "REJECTED"]]
        + [{"state": "active", "side": "play", "description": "Published and active in the store.", "source": IAP_URL},
           {"state": "inactive", "side": "play", "description": "Not published.", "source": IAP_URL}]
    ),
    "subscription_periods": (
        [{"value": p, "kind": "subscription_period", "source": IAP_URL} for p in ["P1W", "P1M", "P3M", "P6M", "P1Y"]]
        + [{"value": p, "kind": "trial_period", "source": IAP_URL} for p in ["P7D", "P14D", "P30D", "P90D", "P365D", "P999D"]]
        + [{"value": p, "kind": "grace_period", "source": IAP_URL} for p in ["P0D", "P3D", "P7D", "P14D", "P30D"]]
    ),
    "territories": [
        {"code": "US", "name": "United States", "note": "", "source": TRACKS_URL},
        {"code": "GB", "name": "United Kingdom", "note": "", "source": TRACKS_URL},
        {"code": "DE", "name": "Germany", "note": "", "source": TRACKS_URL},
        {"code": "FR", "name": "France", "note": "", "source": TRACKS_URL},
        {"code": "NL", "name": "Netherlands", "note": "paid randomized items restricted", "source": TRACKS_URL},
        {"code": "BE", "name": "Belgium", "note": "paid randomized items restricted", "source": TRACKS_URL},
        {"code": "ES", "name": "Spain", "note": "", "source": TRACKS_URL},
        {"code": "IT", "name": "Italy", "note": "", "source": TRACKS_URL},
        {"code": "SE", "name": "Sweden", "note": "", "source": TRACKS_URL},
        {"code": "DK", "name": "Denmark", "note": "", "source": TRACKS_URL},
        {"code": "BR", "name": "Brazil", "note": "", "source": TRACKS_URL},
        {"code": "MX", "name": "Mexico", "note": "", "source": TRACKS_URL},
        {"code": "JP", "name": "Japan", "note": "", "source": TRACKS_URL},
        {"code": "KR", "name": "South Korea", "note": "", "source": TRACKS_URL},
        {"code": "AU", "name": "Australia", "note": "", "source": TRACKS_URL},
        {"code": "CA", "name": "Canada", "note": "", "source": TRACKS_URL},
    ],
    "recovery_states": [
        {"state": s, "description": description, "source": RECOVERY_URL}
        for s, description in [
            ("DRAFT", "Create an app recovery action with recovery status as DRAFT."),
            ("DEPLOYING", "The recovery action is being deployed to users."),
            ("DEPLOYED", "The recovery action settled after rollout."),
            ("CANCELED", "An already-executing recovery action was cancelled."),
            ("FAILED", "The store reported the recovery action as failed."),
        ]
    ],
    "game_genres": [{"genre": g, "source": "desk"} for g in [
        "action", "adventure", "arcade", "casual", "hypercasual", "puzzle",
        "racing", "rpg", "shooter", "simulation", "sports", "strategy",
    ]],
    "release_note_languages": [
        {"language": lang, "description": "Language localization code (a BCP-47 language tag).", "source": TRACKS_URL}
        for lang in ["en-US", "en-GB", "de-DE", "fr-FR", "es-ES", "it-IT", "pt-BR", "ja-JP", "ko-KR", "zh-Hans", "zh-Hant", "tr-TR"]
    ],
}

PLAY_TRACK_NAMES = [row["track"] for row in REFERENCE_DATA["play_tracks"]]
CHANNEL_NAMES = ["production", "beta", "alpha", "internal", "closed_testing", "open_testing"]
PURCHASE_TYPES = [row["purchase_type"] for row in REFERENCE_DATA["in_app_purchase_types"]]
TERRITORY_CODES = [row["code"] for row in REFERENCE_DATA["territories"]]
SUBSCRIPTION_PERIODS = ["P1W", "P1M", "P3M", "P6M", "P1Y"]
TRIAL_PERIODS = ["P7D", "P14D", "P30D", "P90D", "P365D", "P999D"]
GRACE_PERIODS = ["P0D", "P3D", "P7D", "P14D", "P30D"]
MECHANICS = ["loot_box", "gacha", "mystery_box", "card_pack", "spin_wheel"]
DESCRIPTOR_ENUMS = ["NONE", "INFREQUENT_OR_MILD", "FREQUENT_OR_INTENSE", "INFREQUENT", "FREQUENT"]
AGE_OVERRIDES_V2 = ["NONE", "NINE_PLUS", "THIRTEEN_PLUS", "SIXTEEN_PLUS", "EIGHTEEN_PLUS", "UNRATED"]
KOREA_OVERRIDES = ["NONE", "FIFTEEN_PLUS", "NINETEEN_PLUS"]
PHASED_LADDER = [1, 2, 5, 10, 20, 50, 100]
PLATFORMS = ["ANDROID", "IOS"]
STORE_VERSION_EDITABLE = ("PREPARE_FOR_SUBMISSION", "READY_FOR_REVIEW")

ENUM_DESCRIPTOR_FIELDS = [
    "alcohol_tobacco_or_drug_use_or_references", "contests", "gambling_simulated", "guns_or_other_weapons",
    "medical_or_treatment_information", "profanity_or_crude_humor", "sexual_content_graphic_and_nudity",
    "sexual_content_or_nudity", "horror_or_fear_themes", "mature_or_suggestive_themes",
    "violence_cartoon_or_fantasy", "violence_realistic", "violence_realistic_prolonged_graphic_or_sadistic",
]
BOOL_DESCRIPTOR_FIELDS = [
    "advertising", "gambling", "health_or_wellness_topics", "loot_box", "messaging_and_chat",
    "parental_controls", "age_assurance", "social_media", "social_media_age_restricted",
    "unrestricted_web_access", "user_generated_content",
]
DESCRIPTOR_ALIASES = {}
for _f in ENUM_DESCRIPTOR_FIELDS + BOOL_DESCRIPTOR_FIELDS:
    _camel = _f.split("_")[0] + "".join(part.title() for part in _f.split("_")[1:])
    DESCRIPTOR_ALIASES[_f] = _f
    DESCRIPTOR_ALIASES[_camel] = _f
DESCRIPTOR_ALIASES["kidsAgeBand"] = "kids_age_band"
DESCRIPTOR_ALIASES["kids_age_band"] = "kids_age_band"


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------
def _parse_dt(value):
    """Parse an ISO-8601 date or date-time into a naive UTC datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _iso(moment: datetime) -> str:
    """Render a datetime as a second-precision ISO-8601 UTC string."""
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _date_only(moment: datetime) -> str:
    """Render a datetime as an ISO-8601 date."""
    return moment.strftime("%Y-%m-%d")


def _epoch_seconds(moment: datetime) -> str:
    """Render a datetime as epoch seconds."""
    return str(int(moment.replace(tzinfo=timezone.utc).timestamp()))


def _err_id(code: str, detail: str) -> str:
    """Deterministic UUID-shaped error id derived from the error itself."""
    acc = 0
    for ch in (str(code) + "|" + str(detail)).lower():
        acc = (acc * 131 + ord(ch)) % (16 ** 12)
    text = "%012x" % acc
    return "%s-%s-4000-8000-%s" % (text[0:8], text[8:12], text[0:12])


def _g_err(code: int, status: str, message: str, reason: str, detail: str = None) -> dict:
    """Google Play error envelope."""
    return {
        "error": {
            "code": code,
            "status": status,
            "message": message,
            "errors": [{"domain": "androidpublisher", "reason": reason, "message": detail or message}],
        }
    }


def _a_err(http_status: int, code: str, detail: str,
           title: str = "The request cannot be fulfilled because of the state of the resource.") -> dict:
    """App Store Connect error envelope."""
    return {
        "errors": [
            {
                "id": _err_id(code, detail),
                "status": str(http_status),
                "code": code,
                "title": title,
                "detail": detail,
            }
        ]
    }


def _money_from(raw) -> Optional[Money]:
    """Build a Money from a dict accepting snake_case or camelCase keys."""
    if not isinstance(raw, dict):
        return None
    code = raw.get("currency_code", raw.get("currencyCode"))
    units = raw.get("units", 0)
    nanos = raw.get("nanos", 0)
    if code is None:
        return None
    try:
        units_str = str(int(units)) if not isinstance(units, str) else units.strip()
    except (TypeError, ValueError):
        return None
    if not units_str.isdigit():
        return None
    try:
        nanos_int = int(nanos)
    except (TypeError, ValueError):
        return None
    if nanos_int < 0 or nanos_int > 999999999:
        return None
    return Money(currency_code=str(code), units=units_str, nanos=nanos_int)


def _money_dict(money: Optional[Money]) -> Optional[dict]:
    """Render a Money in Play's wire shape."""
    if money is None:
        return None
    return {"currencyCode": money.currency_code, "units": money.units, "nanos": money.nanos}


def _money_zero(money: Optional[Money]) -> bool:
    """Whether a price is zero (in-app products are never free)."""
    if money is None:
        return True
    return int(money.units) == 0 and money.nanos == 0


def _form_factor_for(track_name: str) -> str:
    """Derive a Play form factor from a track identifier."""
    if ":" in track_name:
        return track_name.split(":", 1)[0]
    return "mobile"


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class LiveServiceGameReleaseDesk:
    """Store-release, certification and rollout desk for a live-service studio."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GameReleaseDeskState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        parsed = _parse_dt(self.config.current_time)
        return parsed if parsed is not None else datetime(2026, 1, 1)

    def _pw(self) -> PolicyWindows:
        return self.config.profile.policy_windows

    def _next_id(self, kind: str, prefix: str, start: int, width: int = 5) -> str:
        counter = int(self.config.counters.get(kind, start))
        self.config.counters[kind] = counter + 1
        return prefix + str(counter).zfill(width)

    def _event(self, game_id: Optional[str], release_id: Optional[str], event_type: str, store: str, payload_ref: str) -> str:
        event_id = self._next_id("release_event", "evt_", 1)
        self.config.release_events[event_id] = ReleaseEvent(
            event_id=event_id,
            game_id=game_id or "",
            release_id=release_id,
            type=event_type,
            store=store,
            created_at=self._now(),
            payload_ref=payload_ref,
        )
        return event_id

    def _endorse(self, release: Release, game: Game) -> None:
        """Stamp the declarations in force on a train."""
        if game.content_rating is not None:
            release.content_rating_id = game.content_rating.id
        if game.age_rating_declaration is not None:
            release.age_rating_declaration_id = game.age_rating_declaration.id
        if game.randomized_items_disclosure is not None:
            release.randomized_items_disclosure_id = game.randomized_items_disclosure.id

    def _edit_expired(self, edit: PlayEdit) -> bool:
        try:
            expiry = float(edit.expiry_time_seconds or 0)
        except (TypeError, ValueError):
            expiry = 0.0
        now = self._now_dt()
        now_ts = now.replace(tzinfo=timezone.utc).timestamp()
        return now_ts > expiry

    def _open_play_edit(self, game_id: str, release: Release) -> PlayEdit:
        edit_id = self._next_id("play_edit", "pe_", 1)
        opened = self._now_dt()
        expiry = opened + timedelta(minutes=self._pw().play_edit_expiry_minutes)
        edit = PlayEdit(id=edit_id, expiry_time_seconds=_epoch_seconds(expiry), opened_at=self._now(), pending_changes=[], committed=False)
        self.config.play_edits[edit_id] = edit
        release.play.play_edit_id = edit_id
        self._event(game_id, release.id, "play_edit.opened", "google_play", edit_id)
        return edit

    def _hours_to(self, due_at: Optional[str]) -> Optional[float]:
        parsed = _parse_dt(due_at)
        if parsed is None:
            return None
        return (parsed - self._now_dt()).total_seconds() / 3600.0

    def _status_for_hours(self, hours: Optional[float], expired: bool = False) -> str:
        if expired:
            return "expired"
        if hours is None:
            return "stale"
        if hours < 0:
            return "overdue"
        if hours <= 24:
            return "due_soon"
        return "upcoming"

    def _recompute_release_state(self, release: Release) -> None:
        if release.state == "released":
            return
        game = self.config.games.get(release.game_id)
        play_status = release.play.release_status
        apple_state = release.app_store.app_version_state
        phased = release.app_store.phased_release
        paused = play_status == "halted" or (phased is not None and phased.phased_release_state == "PAUSED")
        if play_status == "completed" and apple_state == "READY_FOR_DISTRIBUTION":
            release.state = "released"
            if release.released_at is None:
                release.released_at = self._now()
            if game is not None:
                game.current_version_string = release.version_string
                if release.version_code:
                    game.current_version_code = release.version_code
                game.state = "live"
                self._endorse(release, game)
        elif paused:
            release.state = "paused"
        elif play_status in ("inProgress", "completed") or apple_state in (
            "WAITING_FOR_REVIEW", "IN_REVIEW", "ACCEPTED", "WAITING_FOR_EXPORT_COMPLIANCE",
            "PENDING_DEVELOPER_RELEASE", "PENDING_APPLE_RELEASE", "PROCESSING_FOR_DISTRIBUTION",
            "READY_FOR_DISTRIBUTION",
        ):
            release.state = "rolling_out"
        else:
            release.state = "preparing"

    def _upsert_track_release(self, game: Game, track_name: str, queued: TrackRelease) -> None:
        track = None
        for candidate in game.tracks:
            if candidate.track == track_name:
                track = candidate
                break
        if track is None:
            track = Track(track=track_name, form_factor=_form_factor_for(track_name), releases=[])
            game.tracks.append(track)
        replaced = False
        for index, existing in enumerate(track.releases):
            if set(existing.version_codes) & set(queued.version_codes):
                track.releases[index] = queued.model_copy(deep=True)
                replaced = True
                break
        if not replaced:
            track.releases.append(queued.model_copy(deep=True))

    def _live_track_release(self, game: Game, track_name: str) -> Optional[TrackRelease]:
        for track in game.tracks:
            if track.track == track_name and track.releases:
                return track.releases[-1]
        return None

    def _wire_track_release(self, release: TrackRelease) -> dict:
        payload = {
            "name": release.name,
            "versionCodes": list(release.version_codes),
            "releaseNotes": [dict(note) for note in release.release_notes],
            "status": release.status,
            "inAppUpdatePriority": release.in_app_update_priority,
        }
        if release.user_fraction is not None:
            payload["userFraction"] = release.user_fraction
        if release.country_targeting is not None:
            payload["countryTargeting"] = {
                "countries": list(release.country_targeting.countries),
                "includeRestOfWorld": release.country_targeting.include_rest_of_world,
            }
        return payload

    def _wire_track(self, track: Track) -> dict:
        return {
            "track": track.track,
            "form_factor": track.form_factor,
            "releases": [self._wire_track_release(release) for release in track.releases],
        }

    def _wire_store_version(self, version: StoreVersion) -> dict:
        return {
            "id": version.id,
            "attributes": {
                "platform": version.platform,
                "versionString": version.version_string,
                "appVersionState": version.app_version_state,
                "releaseType": version.release_type,
                "earliestReleaseDate": version.earliest_release_date,
                "copyright": version.copyright,
                "createdDate": version.created_date,
                "downloadable": version.downloadable,
                "reviewType": version.review_type,
            },
            "build_id": version.build_id,
        }

    def _wire_product(self, product: InAppProduct) -> dict:
        game = self.config.games.get(product.game_id)
        return {
            "packageName": game.package_name if game is not None else "",
            "id": product.id,
            "game_id": product.game_id,
            "sku": product.sku,
            "apple_product_id": product.apple_product_id,
            "name": product.name,
            "status": product.status,
            "purchaseType": product.purchase_type,
            "state": product.state,
            "defaultPrice": _money_dict(product.default_price),
            "prices": {region: _money_dict(price) for region, price in sorted(product.prices.items())},
            "listings": {
                locale: {"title": item.title, "description": item.description, "benefits": list(item.benefits)}
                for locale, item in sorted(product.listings.items())
            },
            "defaultLanguage": product.default_language,
            "subscriptionPeriod": product.subscription_period,
            "trialPeriod": product.trial_period,
            "gracePeriod": product.grace_period,
            "randomized_items": product.randomized_items,
            "release_id": product.release_id,
        }

    # ------------------------------------------------------------------
    # deadline derivation
    # ------------------------------------------------------------------
    def _all_deadlines(self) -> List[dict]:
        profile = self.config.profile
        windows = profile.policy_windows
        now = self._now_dt()
        rows: List[dict] = []

        def add(entity_ref, game_id, release_id, category, obligation, basis_field, basis_at, due_at, consequence, source):
            due = _parse_dt(due_at)
            hours = ((due - now).total_seconds() / 3600.0) if due is not None else 0.0
            rows.append({
                "deadline_id": "",
                "entity_ref": entity_ref,
                "game_id": game_id,
                "release_id": release_id,
                "category": category,
                "obligation": obligation,
                "basis_field": basis_field,
                "basis_at": basis_at,
                "due_at": due_at,
                "hours_remaining": round(hours, 1),
                "status": self._status_for_hours(hours),
                "consequence": consequence,
                "source": source,
            })

        extension_window_close = _parse_dt(windows.target_api_level_extension_date) - timedelta(days=windows.min_extension_request_days)
        extension_window_iso = _date_only(extension_window_close)

        for game_id in sorted(self.config.games):
            game = self.config.games[game_id]
            if game.target_api_level < 36 and profile.today <= windows.target_api_level_submission_date:
                add(game_id, game_id, None, "target_api_level_submission",
                    "Ship an update targeting Android 16 (API level 36) before the submission cliff",
                    "game_.target_api_level", profile.today, windows.target_api_level_submission_date,
                    "From August 31, 2026 no app update can be submitted to Google Play.", API_LEVEL_URL)
            if game.target_api_level < 36:
                add(game_id, game_id, None, "target_api_level_extension_window",
                    "Request the target API level extension before the window closes",
                    "today", profile.today, extension_window_iso,
                    "The extension request window closes and the app stops being distributable to new users on newer devices.", API_LEVEL_URL)
            if game.content_rating is not None and game.content_rating.valid_for_version_string and \
                    game.content_rating.valid_for_version_string != game.current_version_string:
                add(game.content_rating.id, game_id, None, "content_rating_refresh",
                    "Re-complete the IARC questionnaire for the shipping version",
                    "content_rating.valid_for_version_string", game.content_rating.submitted_at or profile.today,
                    profile.today, "The update may be rejected for misrepresenting content.", CONTENT_RATING_URL)
            if game.data_safety is not None and game.data_safety.status == "submitted":
                committed = _parse_dt(game.data_safety.committed_at)
                if committed is not None:
                    add(game.data_safety.id, game_id, None, "data_safety_review",
                        "Wait for or act on the Play Data safety review",
                        "data_safety.committed_at", game.data_safety.committed_at,
                        _iso(committed + timedelta(hours=windows.data_safety_review_hours)),
                        "The declaration stays under review; the update cannot commit until it is accepted.", DATA_SAFETY_URL)

        for game_id in sorted(self.config.games):
            game = self.config.games[game_id]
            for track in game.tracks:
                if not track.releases:
                    continue
                latest = track.releases[-1]
                if latest.status == "inProgress" and track.track == "production":
                    add(game_id, game_id, None, "play_staged_rollout_step",
                        "Increase or halt the staged rollout percentage",
                        "track_release.updated_at", self._now(),
                        _iso(self._now_dt() + timedelta(days=windows.staged_rollout_step_max_days)),
                        "Staged rollouts do not increase automatically; the update reaches no additional users.", STAGED_URL)

        for build_id in sorted(self.config.builds):
            build = self.config.builds[build_id]
            if build.release_id is not None or not build.expires_at:
                continue
            add(build_id, build.game_id, None, "build_expiry",
                "Use or discard build %s" % build_id, "build_.uploaded_at", build.uploaded_at, build.expires_at,
                "An expired build cannot be attached to a version or submitted.", STATUS_URL)

        for release_id in sorted(self.config.releases):
            release = self.config.releases[release_id]
            if release.play.play_edit_id:
                edit = self.config.play_edits.get(release.play.play_edit_id)
                if edit is not None and not edit.committed:
                    opened = _parse_dt(edit.opened_at)
                    if opened is not None:
                        add(edit.id, release.game_id, release.id, "play_edit_expiry",
                            "Commit or discard the open Play edit",
                            "play_edit.opened_at", edit.opened_at,
                            _iso(opened + timedelta(minutes=windows.play_edit_expiry_minutes)),
                            "Edit no longer valid for use; uncommitted track changes are lost.", EDIT_URL)
            if release.play.release_status == "inProgress":
                add(release_id, release.game_id, release.id, "play_staged_rollout_step",
                    "Increase or halt the staged rollout percentage",
                    "track_release.updated_at", release.updated_at or release.created_at,
                    _iso(_parse_dt(release.updated_at or self._now()) + timedelta(days=windows.staged_rollout_step_max_days)),
                    "Staged rollouts do not increase automatically; the update reaches no additional users.", STAGED_URL)

        for phased_id in sorted(self.config.phased_releases):
            phased = self.config.phased_releases[phased_id]
            version = self.config.store_versions.get(phased.store_version_id)
            release = self.config.releases.get(version.release_id) if version is not None else None
            game_id = release.game_id if release is not None else None
            release_ref = release.id if release is not None else None
            if phased.phased_release_state in ("ACTIVE", "PAUSED"):
                ladder_due = (phased.current_day_number - 1)
                previous_day_iso = phased.start_date or self._now()
                add(phased.id, game_id, release_ref, "phased_release_day",
                    "Advance the phased release to day %d (%.0f%% of users)" % (
                        min(7, phased.current_day_number + 1),
                        PHASED_LADDER[min(6, phased.current_day_number)]),
                    "phased_release.start_date", previous_day_iso,
                    _iso(_parse_dt(previous_day_iso) + timedelta(days=ladder_due + 1)),
                    "Day percentage missed; the update reaches fewer users than scheduled.", PHASED_URL)
            if phased.phased_release_state == "PAUSED":
                remaining = max(0, 7 - phased.total_pause_duration)
                add(phased.id, game_id, release_ref, "phased_release_pause_budget",
                    "Resume or complete the paused phased release",
                    "phased_release.total_pause_duration", profile.today,
                    _date_only(self._now_dt() + timedelta(days=remaining)),
                    "The update continues to reach only the users already served on day %d." % phased.current_day_number,
                    PHASED_STATE_URL)

        for submission_id in sorted(self.config.review_submissions):
            submission = self.config.review_submissions[submission_id]
            version = self.config.store_versions.get(submission.store_version_id)
            release = self.config.releases.get(version.release_id) if version is not None else None
            game_id = release.game_id if release is not None else None
            release_ref = release.id if release is not None else None
            if submission.state in ("READY_FOR_REVIEW", "WAITING_FOR_REVIEW", "IN_REVIEW"):
                submitted = _parse_dt(submission.submitted_date)
                if submitted is not None:
                    add(submission_id, game_id, release_ref, "review_first_response",
                        "Wait for App Review's first response or escalate",
                        "review_submission.submitted_date", submission.submitted_date,
                        _iso(submitted + timedelta(hours=windows.review_first_response_hours)),
                        "Review response overdue; escalate.", STATUS_URL)
            for message in submission.messages:
                if message.sender == "APPLE" and not message.resolved:
                    created = _parse_dt(message.created_date)
                    if created is not None:
                        add(message.id, game_id, release_ref, "review_message_reply",
                            "Answer App Review's unresolved message",
                            "review_message.created_date", message.created_date,
                            _iso(created + timedelta(hours=windows.review_reply_window_hours)),
                            "The submission stays in UNRESOLVED_ISSUES and cannot publish.", REVIEW_REPLY_URL)

        for version_id in sorted(self.config.store_versions):
            version = self.config.store_versions[version_id]
            release = self.config.releases.get(version.release_id)
            game_id = release.game_id if release is not None else None
            release_ref = release.id if release is not None else None
            if version.release_type == "SCHEDULED" and version.earliest_release_date:
                add(version_id, game_id, release_ref, "scheduled_release",
                    "Meet the scheduled availability moment",
                    "store_version.earliest_release_date", version.earliest_release_date,
                    version.earliest_release_date, "Scheduled availability missed.", STORE_VERSION_URL)
            if version.app_version_state == "PENDING_DEVELOPER_RELEASE":
                add(version_id, game_id, release_ref, "manual_release_window",
                    "Release the accepted version manually",
                    "store_version.app_version_state", self._now(),
                    _date_only(self._now_dt() + timedelta(days=7)),
                    "Version sits unreleased while accepted.", STATUS_URL)
            if version.app_version_state == "WAITING_FOR_EXPORT_COMPLIANCE":
                add(version_id, game_id, release_ref, "export_compliance_review",
                    "Wait for or act on the export compliance review",
                    "store_version.app_version_state", self._now(),
                    _iso(self._now_dt() + timedelta(hours=72)),
                    "Version held in export compliance review.", STATUS_URL)

        for product_id in sorted(self.config.in_app_products):
            product = self.config.in_app_products[product_id]
            if product.randomized_items and product.status == "active":
                disclosure = None
                game = self.config.games.get(product.game_id)
                if game is not None:
                    disclosure = game.randomized_items_disclosure
                if disclosure is None or product.id not in disclosure.product_ids:
                    add(product_id, product.game_id, product.release_id, "odds_disclosure_required",
                        "Disclose the odds for %s before it is offered" % product.sku,
                        "in_app_product.activated_at", self._now(), profile.today,
                        "The product cannot be offered where the odds are undisclosed.", LOOT_ODDS_URL)

        if not profile.agreements_in_effect:
            add(profile.google_developer_account_id, None, None, "agreement_renewal",
                "Restore the App Store Connect agreements",
                "publisher_profile.agreements_in_effect", profile.today, profile.today,
                "App cannot distribute while the agreements are out of effect.", STATUS_URL)

        rows.sort(key=lambda row: (row["category"], str(row["entity_ref"]), row["due_at"], row["obligation"]))
        for index, row in enumerate(rows):
            row["deadline_id"] = "DDL-%05d" % (300 + index + 1)
        return rows

    def _next_due(self, game_id: Optional[str] = None, release_id: Optional[str] = None) -> Optional[dict]:
        rows = [row for row in self._all_deadlines()
                if (game_id is None or row["game_id"] == game_id)
                and (release_id is None or row["release_id"] == release_id)]
        if not rows:
            return None
        best = min(rows, key=lambda row: (row["hours_remaining"], row["deadline_id"]))
        return {
            "deadline_id": best["deadline_id"],
            "category": best["category"],
            "due_at": best["due_at"],
            "hours_remaining": best["hours_remaining"],
            "status": best["status"],
        }

    def _deadline_snapshot(self, category: str, due_at: str, consequence: str, source: str) -> dict:
        deadline_id = self._next_id("deadline", "DDL-", 1)
        hours = self._hours_to(due_at) or 0.0
        snapshot = {
            "deadline_id": deadline_id,
            "category": category,
            "obligation": {
                "play_staged_rollout_step": "Increase or halt the staged rollout percentage",
                "phased_release_pause_budget": "Resume or complete the paused phased release",
                "review_first_response": "Wait for App Review's first response or escalate",
                "data_safety_review": "Wait for or act on Play Data safety review",
                "play_edit_expiry": "Commit or discard the open Play edit",
            }.get(category, category),
            "basis_field": category + ".basis",
            "basis_at": self._now(),
            "due_at": due_at,
            "hours_remaining": round(hours, 1),
            "status": self._status_for_hours(hours),
            "consequence": consequence,
            "source": source,
        }
        return snapshot

    def _record_deadline(self, release: Release, snapshot: dict) -> None:
        release.deadlines_created.append(CreatedDeadline(
            deadline_id=snapshot["deadline_id"],
            category=snapshot["category"],
            due_at=snapshot["due_at"],
            hours_remaining=float(snapshot["hours_remaining"]),
            status=snapshot["status"],
        ))

    # ------------------------------------------------------------------
    # 1. Discovery / profile
    # ------------------------------------------------------------------
    @tool
    def get_publisher_profile(self) -> dict:
        """Return the single publisher account that supplies every workflow's preconditions.

        Returns:
            Dictionary with store identities, agreements state, merchant currency, policy windows and today.
        """
        return self.config.profile.model_dump()

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None, limit: int = 50) -> dict:
        """Return rows of a closed reference table used to build valid requests.

        Args:
            table: Reference table name; null returns the table index.
            query: Substring filter applied to row values.
            limit: Maximum rows returned.

        Returns:
            Dictionary with {table, total_results, items[]}, or the table index, or a Google error envelope.
        """
        if table is None:
            return {"tables": sorted(REFERENCE_DATA.keys()), "total_results": len(REFERENCE_DATA)}
        if table not in REFERENCE_DATA:
            return _g_err(400, "INVALID_ARGUMENT", "No reference table named '%s' exists." % table,
                          "invalidValue", "Unknown table '%s'." % table)
        rows = [dict(row) for row in REFERENCE_DATA[table]]
        if query:
            needle = str(query).lower()
            rows = [row for row in rows if any(needle in str(value).lower() for value in row.values())]
        total = len(rows)
        capped = max(0, int(limit))
        return {"table": table, "total_results": total, "items": rows[:capped]}

    @tool
    def list_games(self, state: Optional[str] = None, has_randomized_items: Optional[bool] = None,
                   query: Optional[str] = None, limit: int = 50) -> dict:
        """List the portfolio with both store identities and the nearest dated obligation.

        Args:
            state: Filter on Game.state (in_development, live, unpublished).
            has_randomized_items: Filter on the randomized-items flag.
            query: Free-text match on name or package_name.
            limit: Maximum games returned.

        Returns:
            Dictionary with {total_results, games[]} where each game carries next_due.
        """
        rows = []
        needle = str(query).lower() if query else None
        for game_id in sorted(self.config.games):
            game = self.config.games[game_id]
            if state is not None and game.state != state:
                continue
            if has_randomized_items is not None and bool(game.has_randomized_items) != bool(has_randomized_items):
                continue
            if needle and needle not in game.name.lower() and needle not in game.package_name.lower():
                continue
            rows.append({
                "id": game.id,
                "name": game.name,
                "package_name": game.package_name,
                "apple_app_id": game.apple_app_id,
                "current_version_string": game.current_version_string,
                "target_api_level": game.target_api_level,
                "state": game.state,
                "next_due": self._next_due(game_id=game.id),
            })
        return {"total_results": len(rows), "games": rows[:max(0, int(limit))]}

    @tool
    def get_game(self, game_id: Optional[str] = None) -> dict:
        """Return one game with its Play tracks and its declaration projections.

        Args:
            game_id: Game id from list_games.

        Returns:
            Dictionary with the game, its tracks (Play edits.tracks.list folded in) and its
            content_rating, age_rating_declaration, data_safety and randomized_items_disclosure,
            or a Google error envelope.
        """
        game = self.config.games.get(game_id)
        if game is None:
            return _g_err(404, "NOT_FOUND", "No game found with id %s." % game_id, "notFound", "Unknown game.")
        payload = game.model_dump()
        payload["tracks"] = [self._wire_track(track) for track in game.tracks]
        return payload

    @tool
    def list_release_events(self, game_id: Optional[str] = None, release_id: Optional[str] = None,
                            type: Optional[str] = None, store: Optional[str] = None, limit: int = 50) -> dict:
        """List the append-only ledger of every advance that reached a store.

        Args:
            game_id: Restrict to one game.
            release_id: Restrict to one release train.
            type: Filter on the event type, e.g. play_edit.committed or version.released.
            store: Filter google_play or app_store_connect.
            limit: Maximum events returned.

        Returns:
            Dictionary with {total_results, events[]}, or a Google error envelope.
        """
        if game_id is not None and game_id not in self.config.games:
            return _g_err(404, "NOT_FOUND", "No game found with id %s." % game_id, "notFound", "Unknown game.")
        if release_id is not None and release_id not in self.config.releases:
            return _g_err(404, "NOT_FOUND", "No release found with id %s." % release_id,
                          "notFound", "Unknown release train.")
        rows = []
        for event_id in sorted(self.config.release_events):
            event = self.config.release_events[event_id]
            if game_id is not None and event.game_id != game_id:
                continue
            if release_id is not None and event.release_id != release_id:
                continue
            if type is not None and event.type != type:
                continue
            if store is not None and event.store != store:
                continue
            rows.append(event.model_dump())
        return {"total_results": len(rows), "events": rows[:max(0, int(limit))]}

    # ------------------------------------------------------------------
    # 2. Builds and release trains
    # ------------------------------------------------------------------
    @tool
    def list_builds(self, game_id: Optional[str] = None, platform: Optional[str] = None,
                    build_state: Optional[str] = None, limit: int = 50) -> dict:
        """List uploaded builds with their processing state and expiry.

        Args:
            game_id: Game whose builds are listed; null lists every game.
            platform: Filter ANDROID or IOS.
            build_state: Filter PROCESSING, FAILED, INVALID or VALID.
            limit: Maximum builds returned.

        Returns:
            Dictionary with {total_results, builds[]}.
        """
        rows = []
        for build_id in sorted(self.config.builds):
            build = self.config.builds[build_id]
            if game_id is not None and build.game_id != game_id:
                continue
            if platform is not None and build.platform != platform:
                continue
            if build_state is not None and build.build_state != build_state:
                continue
            rows.append(build.model_dump())
        return {"total_results": len(rows), "builds": rows[:max(0, int(limit))]}

    @tool
    def register_build(self, game_id: Optional[str] = None, platform: Optional[str] = None,
                       version_string: Optional[str] = None, version_code: Optional[str] = None,
                       apple_build_number: Optional[str] = None, target_api_level: Optional[int] = None,
                       min_api_level: Optional[int] = None, bundle_size_bytes: Optional[int] = None) -> dict:
        """Upload a build: validates the store version identity and the target API level policy floor.

        Args:
            game_id: Owning game from list_games.
            platform: ANDROID or IOS.
            version_string: Human version, e.g. 4.12.0.
            version_code: Play versionCode as int64 string; required for ANDROID.
            apple_build_number: CFBundleVersion; required for IOS.
            target_api_level: Android target API level; defaults to the game's current level.
            min_api_level: Android min API level.
            bundle_size_bytes: Upload size in bytes, > 0.

        Returns:
            The created Build settled to VALID, or a Google error envelope.
        """
        game = self.config.games.get(game_id)
        if game is None:
            return _g_err(404, "NOT_FOUND", "No game found with id %s." % game_id, "notFound", "Unknown game.")
        if platform not in PLATFORMS:
            return _g_err(400, "INVALID_ARGUMENT", "platform must be ANDROID or IOS.", "invalidValue",
                          "Received %r." % (platform,))
        if not version_string:
            return _g_err(400, "INVALID_ARGUMENT", "version_string is required.", "invalidValue", "Missing version string.")
        if platform == "ANDROID" and not version_code:
            return _g_err(400, "INVALID_ARGUMENT", "version_code is required for an ANDROID build.", "missingVersionIdentifier",
                          "Supply the Play versionCode as an int64 string.")
        if platform == "IOS" and not apple_build_number:
            return _g_err(400, "INVALID_ARGUMENT", "apple_build_number is required for an IOS build.", "missingVersionIdentifier",
                          "Supply the CFBundleVersion.")
        if version_code is not None and not str(version_code).isdigit():
            return _g_err(400, "INVALID_ARGUMENT", "version_code must be an int64 string.", "invalidValue",
                          "Received %r." % (version_code,))
        if bundle_size_bytes is not None and int(bundle_size_bytes) <= 0:
            return _g_err(400, "INVALID_ARGUMENT", "bundle_size_bytes must be greater than zero.", "invalidValue",
                          "Received %r." % (bundle_size_bytes,))

        if platform == "ANDROID":
            highest = 0
            for build in self.config.builds.values():
                if build.game_id == game.id and build.version_code and str(build.version_code).isdigit():
                    highest = max(highest, int(build.version_code))
            if game.current_version_code and str(game.current_version_code).isdigit():
                highest = max(highest, int(game.current_version_code))
            if int(version_code) <= highest:
                return _g_err(400, "INVALID_ARGUMENT",
                              "Version code %s is not greater than the existing version code %d." % (version_code, highest),
                              "versionCodeNotMonotonic", "versionCodes must be strictly increasing per app.")
            floor = 36 if self.config.profile.today >= self._pw().target_api_level_submission_date else 35
            level = int(target_api_level) if target_api_level is not None else int(game.target_api_level)
            if level < floor:
                return _g_err(400, "INVALID_ARGUMENT",
                              "target_api_level %d is below the current policy floor %d." % (level, floor),
                              "targetApiLevelBelowPolicy",
                              "From %s new apps and updates must target Android 16 (API level 36)." % self._pw().target_api_level_submission_date)
        else:
            level = int(target_api_level) if target_api_level is not None else None

        build_id = self._next_id("build", "bld_", 30000)
        uploaded = self._now_dt()
        build = Build(
            id=build_id,
            game_id=game.id,
            platform=platform,
            version_code=str(version_code) if version_code else None,
            apple_build_number=str(apple_build_number) if apple_build_number else None,
            version_string=version_string,
            target_api_level=level,
            min_api_level=int(min_api_level) if min_api_level is not None else (game.min_api_level if platform == "ANDROID" else None),
            bundle_size_bytes=int(bundle_size_bytes) if bundle_size_bytes else 1,
            build_state="VALID",
            uploaded_at=self._now(),
            expires_at=_iso(uploaded + timedelta(days=self._pw().build_expiry_days)),
            release_id=None,
        )
        self.config.builds[build_id] = build
        self._event(game.id, None, "build.registered", "google_play" if platform == "ANDROID" else "app_store_connect", build_id)
        return build.model_dump()

    @tool
    def list_releases(self, game_id: Optional[str] = None, state: Optional[str] = None,
                      channel: Optional[str] = None, due_within_hours: Optional[float] = None,
                      limit: int = 50) -> dict:
        """List release trains with their nearest dated obligation.

        Args:
            game_id: Restrict to one game.
            state: Filter preparing, rolling_out, paused or released.
            channel: Filter the store channel.
            due_within_hours: Only trains whose nearest deadline is within this many hours.
            limit: Maximum releases returned.

        Returns:
            Dictionary with {total_results, releases[]} where each row carries next_due.
        """
        rows = []
        for release_id in sorted(self.config.releases):
            release = self.config.releases[release_id]
            if game_id is not None and release.game_id != game_id:
                continue
            if state is not None and release.state != state:
                continue
            if channel is not None and release.channel != channel:
                continue
            next_due = self._next_due(release_id=release.id)
            if due_within_hours is not None:
                if next_due is None or next_due["hours_remaining"] > float(due_within_hours):
                    continue
            rows.append({
                "id": release.id,
                "game_id": release.game_id,
                "version_string": release.version_string,
                "channel": release.channel,
                "state": release.state,
                "created_at": release.created_at,
                "updated_at": release.updated_at,
                "next_due": next_due,
            })
        return {"total_results": len(rows), "releases": rows[:max(0, int(limit))]}

    @tool
    def create_release(self, game_id: Optional[str] = None, build_id: Optional[str] = None,
                       channel: Optional[str] = None, version_string: Optional[str] = None,
                       version_code: Optional[str] = None, apple_build_number: Optional[str] = None,
                       target_track: str = "production") -> dict:
        """Open a release train binding a valid build to a channel and open the Play edit.

        Args:
            game_id: Owning game.
            build_id: Build from list_builds / register_build.
            channel: Store channel, e.g. production or beta.
            version_string: Version the train ships; must match the Apple version string.
            version_code: Play version code; defaults to the build's code.
            apple_build_number: Apple build number; defaults to the build's number.
            target_track: Play track the train targets.

        Returns:
            The created Release in preparing with play_edit_id and play_edit_expiry_time_seconds,
            or a Google error envelope.
        """
        game = self.config.games.get(game_id)
        if game is None:
            return _g_err(404, "NOT_FOUND", "No game found with id %s." % game_id, "notFound", "Unknown game.")
        if channel not in CHANNEL_NAMES:
            return _g_err(400, "INVALID_ARGUMENT", "channel '%s' is not a valid store channel." % channel,
                          "invalidChannel", "Choose one of: %s." % ", ".join(CHANNEL_NAMES))
        if target_track not in PLAY_TRACK_NAMES:
            return _g_err(404, "NOT_FOUND", "Track '%s' does not exist." % target_track, "trackNotFound",
                          "See get_reference_data(table='play_tracks').")
        if not version_string:
            return _g_err(400, "INVALID_ARGUMENT", "version_string is required.", "invalidValue", "Missing version string.")
        for existing_id in sorted(self.config.releases):
            existing = self.config.releases[existing_id]
            if existing.game_id == game.id and existing.channel == channel and existing.state != "released":
                return _g_err(400, "FAILED_PRECONDITION",
                              "A release train is already open for %s on track %s." % (game.package_name, channel),
                              "releaseAlreadyOpen",
                              "Close or ship %s before opening another train." % existing_id)
        build = self.config.builds.get(build_id)
        if build is None or build.game_id != game.id:
            return _g_err(404, "NOT_FOUND", "No build found with id %s for this game." % build_id, "notFound", "Unknown build.")
        if build.build_state != "VALID":
            return _g_err(400, "FAILED_PRECONDITION", "Build %s is %s and cannot be released." % (build.id, build.build_state),
                          "buildNotValid", "Only a VALID build can be attached.")
        expires = _parse_dt(build.expires_at)
        if expires is not None and expires < self._now_dt():
            return _g_err(400, "FAILED_PRECONDITION", "Build %s expired at %s." % (build.id, build.expires_at),
                          "buildExpired", "An expired build cannot be attached to a version.")
        if build.release_id:
            return _g_err(400, "FAILED_PRECONDITION", "Build %s is already attached to %s." % (build.id, build.release_id),
                          "buildInUse", "Detach the build before reusing it.")

        release_id = self._next_id("release", "rel_", 7000)
        release = Release(
            id=release_id,
            game_id=game.id,
            version_string=version_string,
            version_code=str(version_code) if version_code else build.version_code,
            apple_build_number=str(apple_build_number) if apple_build_number else build.apple_build_number,
            build_id=build.id,
            channel=channel,
            state="preparing",
            created_at=self._now(),
            updated_at=self._now(),
        )
        release.play.track = target_track
        self.config.releases[release_id] = release
        build.release_id = release_id
        self._endorse(release, game)
        self._event(game.id, release_id, "release.created", "google_play", release_id)
        edit = self._open_play_edit(game.id, release)
        snapshot = self._deadline_snapshot(
            "play_edit_expiry",
            _iso(_parse_dt(edit.opened_at) + timedelta(minutes=self._pw().play_edit_expiry_minutes)),
            "Edit no longer valid for use; uncommitted track changes are lost.", EDIT_URL)
        self._record_deadline(release, snapshot)
        return {
            "id": release.id,
            "game_id": release.game_id,
            "version_string": release.version_string,
            "version_code": release.version_code,
            "apple_build_number": release.apple_build_number,
            "build_id": release.build_id,
            "channel": release.channel,
            "state": release.state,
            "created_at": release.created_at,
            "updated_at": release.updated_at,
            "released_at": release.released_at,
            "play_edit_id": edit.id,
            "play_edit_expiry_time_seconds": edit.expiry_time_seconds,
            "target_track": target_track,
        }

    @tool
    def get_release(self, release_id: Optional[str] = None) -> dict:
        """Read one release train with both stores reconciled.

        Args:
            release_id: Train id from list_releases or create_release.

        Returns:
            Dictionary with desk-normalized play{} and app_store{} blocks, the declarations in force
            and deadlines_created, or a Google error envelope.
        """
        release = self.config.releases.get(release_id)
        if release is None:
            return _g_err(404, "NOT_FOUND", "No release found with id %s." % release_id, "notFound", "Unknown release train.")
        payload = release.model_dump()
        payload["play"] = {
            "play_edit_id": release.play.play_edit_id,
            "track": release.play.track,
            "release_status": release.play.release_status,
            "user_fraction": release.play.user_fraction,
            "version_codes": list(release.play.version_codes),
        }
        return payload

    # ------------------------------------------------------------------
    # 3. Google Play release mechanics
    # ------------------------------------------------------------------
    @tool
    def set_play_track_release(self, release_id: Optional[str] = None, track: str = "production",
                               status: Optional[str] = None, version_codes: Optional[list] = None,
                               user_fraction: Optional[float] = None, release_notes: Optional[list] = None,
                               country_targeting: Optional[dict] = None,
                               in_app_update_priority: int = 0) -> dict:
        """Queue a Play track release (draft / staged rollout / halt / resume / complete) on an edit.

        Args:
            release_id: Train from list_releases / create_release.
            track: Play track identifier, e.g. production or wear:production.
            status: Desired TrackRelease status: draft, inProgress, halted or completed.
            version_codes: Version codes served by the release, including retained codes.
            user_fraction: 0 < f < 1 staged-rollout fraction; legal only for inProgress/halted.
            release_notes: {language BCP-47, text} entries.
            country_targeting: {countries[], include_rest_of_world}; legal only for inProgress on production.
            in_app_update_priority: 0-5 priority; immutable once rolled out.

        Returns:
            Dictionary with play_edit_id, the queued track view, committed=false and deadline_created,
            or a Google error envelope.
        """
        release = self.config.releases.get(release_id)
        if release is None:
            return _g_err(404, "NOT_FOUND", "No release found with id %s." % release_id, "notFound", "Unknown release train.")
        game = self.config.games.get(release.game_id)
        if game is None:
            return _g_err(404, "NOT_FOUND", "Release %s has no game." % release_id, "notFound", "Unknown game.")
        if status not in ("draft", "inProgress", "halted", "completed"):
            return _g_err(400, "INVALID_ARGUMENT",
                          "status must be one of draft, inProgress, halted or completed.", "invalidValue",
                          "Received %r." % (status,))
        if track not in PLAY_TRACK_NAMES:
            return _g_err(404, "NOT_FOUND", "Track '%s' does not exist for %s." % (track, game.package_name),
                          "trackNotFound", "See get_reference_data(table='play_tracks').")
        if status in ("halted", "inProgress") and release.play.release_status == "completed":
            return _g_err(400, "FAILED_PRECONDITION",
                          "Release %s has completed its rollout to every user and cannot be rolled back on the track."
                          % release.id,
                          "completedRolloutCannotBeRolledBack",
                          "Reverse a completed rollout with create_app_recovery / deploy_app_recovery.")

        if version_codes is None:
            if release.play.version_codes:
                codes = list(release.play.version_codes)
            else:
                codes = [release.version_code] if release.version_code else []
        elif not isinstance(version_codes, list) or not version_codes:
            return _g_err(400, "INVALID_ARGUMENT", "version_codes must be a non-empty list of version codes.",
                          "invalidValue", "Received %r." % (version_codes,))
        else:
            codes = [str(code) for code in version_codes]
        known_codes = {build.version_code for build in self.config.builds.values()
                       if build.game_id == game.id and build.version_code}
        for code in codes:
            if code not in known_codes:
                return _g_err(400, "INVALID_ARGUMENT",
                              "versionCodes [%s] are not attached to any build of %s." % (code, game.package_name),
                              "versionCodeNotInBuild", "Only codes uploaded for this game can be served.")

        if user_fraction is not None:
            if status not in ("inProgress", "halted"):
                return _g_err(400, "INVALID_ARGUMENT",
                              "userFraction can only be set when status is \"inProgress\" or \"halted\".",
                              "invalidUserFraction", "Release status is '%s'." % status)
            if not 0 < float(user_fraction) < 1:
                return _g_err(400, "INVALID_ARGUMENT", "userFraction must be greater than 0 and less than 1.",
                              "invalidUserFraction", "Received %r." % (user_fraction,))
            first_publication = not any(entry.status == "completed" for t in game.tracks for entry in t.releases)
            if first_publication:
                return _g_err(400, "FAILED_PRECONDITION",
                              "Staged rollouts are not available for the first release of %s." % game.package_name,
                              "stagedRolloutNotAllowedForFirstRelease",
                              "Publish a completed release before starting a staged rollout.")
        fraction = float(user_fraction) if user_fraction is not None else (
            release.play.user_fraction if status == "halted" else None)

        targeting = None
        if country_targeting is not None:
            if status != "inProgress" or track != "production":
                return _g_err(400, "INVALID_ARGUMENT",
                              "countryTargeting can only be set for an inProgress release in the production track.",
                              "countryTargetingNotAllowed", "Release status is '%s' on track '%s'." % (status, track))
            if not isinstance(country_targeting, dict):
                return _g_err(400, "INVALID_ARGUMENT", "country_targeting must be an object.", "invalidValue",
                              "Received %r." % (country_targeting,))
            countries = country_targeting.get("countries", [])
            include_rest = country_targeting.get("include_rest_of_world",
                                                 country_targeting.get("includeRestOfWorld", False))
            if not isinstance(countries, list) or any(str(code) not in TERRITORY_CODES for code in countries):
                return _g_err(400, "INVALID_ARGUMENT", "country_targeting.countries must be two-letter CLDR codes.",
                              "invalidValue", "See get_reference_data(table='territories').")
            targeting = CountryTargeting(countries=[str(code) for code in countries],
                                         include_rest_of_world=bool(include_rest))

        notes: List[Dict[str, str]] = []
        if release_notes:
            if not isinstance(release_notes, list):
                return _g_err(400, "INVALID_ARGUMENT", "release_notes must be a list.", "invalidValue",
                              "Received %r." % (release_notes,))
            for note in release_notes:
                if not isinstance(note, dict) or "language" not in note or "text" not in note:
                    return _g_err(400, "INVALID_ARGUMENT",
                                  "Each release note needs a 'language' (BCP-47) and a 'text'.",
                                  "invalidValue", "Received %r." % (note,))
                notes.append({"language": str(note["language"]), "text": str(note["text"])})

        live = self._live_track_release(game, track)
        priority = int(in_app_update_priority)
        if live is not None and live.status in ("inProgress", "halted", "completed"):
            priority = live.in_app_update_priority

        edit = None
        if release.play.play_edit_id:
            edit = self.config.play_edits.get(release.play.play_edit_id)
        reopened = False
        if edit is not None and (edit.committed or self._edit_expired(edit)):
            edit.pending_changes = []
            release.play.play_edit_id = None
            edit = None
            reopened = True
        if edit is None:
            edit = self._open_play_edit(game.id, release)

        queued = TrackRelease(
            name=release.version_string,
            version_codes=codes,
            release_notes=notes,
            status=status,
            user_fraction=fraction,
            country_targeting=targeting,
            in_app_update_priority=priority,
        )
        edit.pending_changes = [change for change in edit.pending_changes
                                if not (change.release_id == release.id and change.track == track)]
        edit.pending_changes.append(PendingChange(change_type="track_release", release_id=release.id,
                                                  track=track, track_release=queued))
        self._event(game.id, release.id, "play_track_release.set", "google_play", edit.id)

        deadline_created = None
        if status == "inProgress":
            snapshot = self._deadline_snapshot(
                "play_staged_rollout_step",
                _iso(self._now_dt() + timedelta(days=self._pw().staged_rollout_step_max_days)),
                "Staged rollouts don't increase automatically; the update reaches no additional users.", STAGED_URL)
            snapshot["basis_field"] = "track_release.updated_at"
            snapshot["basis_at"] = self._now()
            self._record_deadline(release, snapshot)
            deadline_created = snapshot

        return {
            "play_edit_id": edit.id,
            "play_edit_expiry_time_seconds": edit.expiry_time_seconds,
            "play_edit_reopened": reopened,
            "release_id": release.id,
            "track": {"track": track, "releases": [self._wire_track_release(queued)]},
            "committed": False,
            "deadline_created": deadline_created,
        }

    @tool
    def commit_play_edit(self, release_id: Optional[str] = None) -> dict:
        """Commit the open Play edit so the queued track release actually serves users.

        Args:
            release_id: Train whose open edit should be committed.

        Returns:
            Dictionary with the committed edit and the resulting release status, or a Google error envelope.
        """
        release = self.config.releases.get(release_id)
        if release is None:
            return _g_err(404, "NOT_FOUND", "No release found with id %s." % release_id, "notFound", "Unknown release train.")
        game = self.config.games.get(release.game_id)
        edit = self.config.play_edits.get(release.play.play_edit_id) if release.play.play_edit_id else None
        if edit is None or edit.committed:
            return _g_err(400, "FAILED_PRECONDITION", "There is no open edit for %s." % release_id,
                          "nothingToCommit", "Open an edit with set_play_track_release first.")
        if self._edit_expired(edit):
            return _g_err(400, "FAILED_PRECONDITION",
                          "The edit %s expired at %s and can no longer be used." % (edit.id, edit.expiry_time_seconds),
                          "editExpired", "Edit expired; queue the change on a fresh edit.")
        if not edit.pending_changes:
            return _g_err(400, "FAILED_PRECONDITION", "The edit %s has no pending changes." % edit.id,
                          "nothingToCommit", "Queue a track release before committing.")
        if game is None:
            return _g_err(404, "NOT_FOUND", "Release %s has no game." % release_id, "notFound", "Unknown game.")
        if game.content_rating is None or game.content_rating.draft:
            return _g_err(400, "FAILED_PRECONDITION",
                          "App %s has no valid content rating; complete the IARC questionnaire first." % game.package_name,
                          "contentRatingRequired", "Get a non-draft ContentRating before committing.")
        if not self.config.profile.agreements_in_effect:
            return _g_err(400, "FAILED_PRECONDITION",
                          "The App Store Connect agreements are not in effect; the edit cannot be committed.",
                          "agreementNotInEffect", "Restore agreements_in_effect before shipping.")
        if game.data_safety is not None and game.data_safety.status == "rejected":
            return _g_err(400, "INVALID_ARGUMENT",
                          "Edit validation failed: the release changes cannot be applied.",
                          "editValidationFailed",
                          "The Data safety declaration is rejected and must be re-declared before committing.")

        for change in edit.pending_changes:
            queued = change.track_release
            if queued is None:
                continue
            self._upsert_track_release(game, change.track, queued)
            release.play.track = change.track
            release.play.release_status = queued.status
            release.play.user_fraction = queued.user_fraction
            release.play.version_codes = list(queued.version_codes)
        release.updated_at = self._now()
        edit.committed = True
        edit.pending_changes = []
        release.play.play_edit_id = None
        self._endorse(release, game)
        self._recompute_release_state(release)
        self._event(game.id, release.id, "play_edit.committed", "google_play", edit.id)
        return {
            "play_edit_id": edit.id,
            "id": edit.id,
            "expiryTimeSeconds": edit.expiry_time_seconds,
            "committed": True,
            "release": {
                "id": release.id,
                "play_release_status": release.play.release_status,
                "play_user_fraction": release.play.user_fraction,
            },
        }

    # ------------------------------------------------------------------
    # 4. App Store review and release mechanics
    # ------------------------------------------------------------------
    @tool
    def create_store_version(self, release_id: Optional[str] = None, platform: str = "IOS",
                             version_string: Optional[str] = None, copyright: Optional[str] = None,
                             release_type: str = "AFTER_APPROVAL",
                             earliest_release_date: Optional[str] = None) -> dict:
        """Create the Apple appStoreVersions resource for a train in PREPARE_FOR_SUBMISSION.

        Args:
            release_id: Owning train.
            platform: Apple platform; default IOS.
            version_string: Must match the train's version_string.
            copyright: Copyright line, at most 200 characters.
            release_type: MANUAL, AFTER_APPROVAL (default) or SCHEDULED.
            earliest_release_date: Required when release_type is SCHEDULED.

        Returns:
            Apple envelope with the created version, or an Apple error envelope.
        """
        release = self.config.releases.get(release_id)
        if release is None:
            return _a_err(404, "RESOURCE_NOT_FOUND", "Release train %s does not exist." % release_id,
                          "The specified resource does not exist.")
        if release_type not in ("MANUAL", "AFTER_APPROVAL", "SCHEDULED"):
            return _a_err(409, "INVALID_RELEASE_TYPE",
                          "release_type %r is not MANUAL, AFTER_APPROVAL or SCHEDULED." % (release_type,))
        if release_type == "SCHEDULED" and not earliest_release_date:
            return _a_err(409, "INVALID_RELEASE_TYPE",
                          "release_type SCHEDULED requires earliest_release_date.")
        if earliest_release_date is not None and _parse_dt(earliest_release_date) is None:
            return _a_err(409, "INVALID_EARLIEST_RELEASE_DATE",
                          "earliest_release_date %r is not an ISO-8601 date-time." % (earliest_release_date,))
        if not version_string:
            return _a_err(409, "STATE_ERROR", "version_string is required.")
        if version_string != release.version_string:
            return _a_err(409, "STATE_ERROR",
                          "versionString %s does not match the train's version %s." % (version_string, release.version_string))
        if copyright is not None and len(str(copyright)) > 200:
            return _a_err(409, "STATE_ERROR", "copyright must be at most 200 characters.")
        game = self.config.games.get(release.game_id)
        for existing in self.config.store_versions.values():
            other = self.config.releases.get(existing.release_id)
            if other is not None and game is not None and other.game_id == game.id and existing.version_string == version_string:
                return _a_err(409, "STATE_ERROR",
                              "A version with versionString %s already exists for this app." % version_string)

        version_id = self._next_id("store_version", "sv_", 1)
        version = StoreVersion(
            id=version_id,
            release_id=release.id,
            platform=platform,
            version_string=version_string,
            app_version_state="PREPARE_FOR_SUBMISSION",
            release_type=release_type,
            earliest_release_date=earliest_release_date if release_type == "SCHEDULED" else None,
            copyright=copyright or "",
            created_date=self._now(),
        )
        self.config.store_versions[version_id] = version
        release.app_store.store_version_id = version_id
        release.app_store.release_type = release_type
        release.app_store.app_version_state = version.app_version_state
        release.updated_at = self._now()
        self._event(release.game_id, release.id, "store_version.created", "app_store_connect", version_id)
        return {
            "data": {
                "type": "appStoreVersions",
                "id": version.id,
                "attributes": {
                    "platform": version.platform,
                    "versionString": version.version_string,
                    "appVersionState": version.app_version_state,
                    "releaseType": version.release_type,
                    "earliestReleaseDate": version.earliest_release_date,
                    "copyright": version.copyright,
                    "createdDate": version.created_date,
                    "downloadable": version.downloadable,
                    "reviewType": version.review_type,
                },
                "release_id": release.id,
                "build_id": version.build_id,
            }
        }

    @tool
    def update_store_version(self, store_version_id: Optional[str] = None, build_id: Optional[str] = None,
                             version_string: Optional[str] = None, release_type: Optional[str] = None,
                             earliest_release_date: Optional[str] = None, copyright: Optional[str] = None) -> dict:
        """Attach a build and choose the release timing while Apple still allows metadata edits.

        Args:
            store_version_id: Version from create_store_version or get_release.app_store.
            build_id: Build to attach; must be VALID and unexpired.
            version_string: Replacement version string.
            release_type: MANUAL, AFTER_APPROVAL or SCHEDULED.
            earliest_release_date: Scheduled availability moment; only with SCHEDULED.
            copyright: Replacement copyright line.

        Returns:
            Apple envelope with the updated version, or an Apple error envelope.
        """
        version = self.config.store_versions.get(store_version_id)
        if version is None:
            return _a_err(404, "RESOURCE_NOT_FOUND", "App Store version %s does not exist." % store_version_id,
                          "The specified resource does not exist.")
        if version.app_version_state not in STORE_VERSION_EDITABLE:
            return _a_err(409, "STATE_ERROR",
                          "App Store version %s is in state %s; metadata is no longer editable." % (version.id, version.app_version_state))
        if release_type is not None and release_type not in ("MANUAL", "AFTER_APPROVAL", "SCHEDULED"):
            return _a_err(409, "INVALID_RELEASE_TYPE", "release_type %r is not a valid release type." % (release_type,))
        if release_type == "SCHEDULED" and not earliest_release_date:
            return _a_err(409, "INVALID_RELEASE_TYPE", "release_type SCHEDULED requires earliest_release_date.")
        if earliest_release_date is not None and _parse_dt(earliest_release_date) is None:
            return _a_err(409, "INVALID_EARLIEST_RELEASE_DATE",
                          "earliest_release_date %r is not an ISO-8601 date-time." % (earliest_release_date,))
        if copyright is not None and len(str(copyright)) > 200:
            return _a_err(409, "STATE_ERROR", "copyright must be at most 200 characters.")

        attach = None
        if build_id is not None:
            attach = self.config.builds.get(build_id)
            if attach is None:
                return _a_err(404, "RESOURCE_NOT_FOUND", "Build %s does not exist." % build_id,
                              "The specified resource does not exist.")
            if attach.build_state != "VALID":
                return _a_err(409, "INVALID_BINARY", "Build %s is %s and cannot be attached." % (attach.id, attach.build_state))
            expires = _parse_dt(attach.expires_at)
            if expires is not None and expires < self._now_dt():
                return _a_err(409, "BUILD_EXPIRED", "Build %s expired at %s and cannot be attached." % (attach.id, attach.expires_at))
        if version_string is not None:
            release = self.config.releases.get(version.release_id)
            game = self.config.games.get(release.game_id) if release is not None else None
            for other in self.config.store_versions.values():
                if other.id == version.id or other.version_string != version_string:
                    continue
                other_release = self.config.releases.get(other.release_id)
                if game is not None and other_release is not None and other_release.game_id == game.id:
                    return _a_err(409, "STATE_ERROR",
                                  "A version with versionString %s already exists for this app." % version_string)

        if attach is not None:
            version.build_id = attach.id
        if version_string is not None:
            version.version_string = version_string
        if copyright is not None:
            version.copyright = str(copyright)
        if release_type is not None:
            version.release_type = release_type
            version.earliest_release_date = earliest_release_date if release_type == "SCHEDULED" else None
        elif earliest_release_date is not None and version.release_type == "SCHEDULED":
            version.earliest_release_date = earliest_release_date

        release = self.config.releases.get(version.release_id)
        if release is not None:
            release.app_store.release_type = version.release_type
            release.app_store.app_version_state = version.app_version_state
            release.updated_at = self._now()
            self._recompute_release_state(release)
        self._event(release.game_id if release is not None else None, version.release_id,
                    "store_version.updated", "app_store_connect", version.id)
        payload = self._wire_store_version(version)
        payload["attributes"]["buildId"] = version.build_id
        return {"data": {"type": "appStoreVersions", **payload}, "build_id": version.build_id}

    @tool
    def submit_for_review(self, store_version_id: Optional[str] = None, items: Optional[list] = None,
                          notes: Optional[str] = None) -> dict:
        """Submit a version and its items to App Review and create the submission envelope.

        Args:
            store_version_id: Version to submit.
            items: {type, id} items to review; an empty list adds only the version itself.
            notes: Notes for App Review.

        Returns:
            Apple envelope with the submission, the moved store version, items and the review deadline,
            or an Apple error envelope.
        """
        version = self.config.store_versions.get(store_version_id)
        if version is None:
            return _a_err(404, "RESOURCE_NOT_FOUND", "App Store version %s does not exist." % store_version_id,
                          "The specified resource does not exist.")
        if version.app_version_state not in STORE_VERSION_EDITABLE:
            return _a_err(409, "STATE_ERROR",
                          "App Store version %s is in state %s and cannot be submitted." % (version.id, version.app_version_state))
        release = self.config.releases.get(version.release_id)
        game = self.config.games.get(release.game_id) if release is not None else None
        build = self.config.builds.get(version.build_id) if version.build_id else None
        if build is None:
            return _a_err(409, "MISSING_METADATA",
                          "App Store version %s has no build attached; attach a valid build before submitting." % version.id)
        if build.build_state != "VALID":
            return _a_err(409, "INVALID_BINARY",
                          "Build %s is %s; the build does not meet the current binary requirements." % (build.id, build.build_state))
        expires = _parse_dt(build.expires_at)
        if expires is not None and expires < self._now_dt():
            return _a_err(409, "INVALID_BINARY", "Build %s expired at %s." % (build.id, build.expires_at))
        if game is None:
            return _a_err(409, "STATE_ERROR", "The version's train has no game.")
        if game.content_rating is None or game.content_rating.draft:
            return _a_err(409, "STATE_ERROR",
                          "App %s has no valid content rating; complete the IARC questionnaire first." % game.package_name)
        if not self.config.profile.agreements_in_effect:
            return _a_err(409, "AGREEMENT_NOT_IN_EFFECT",
                          "The App Store Connect agreements are not in effect; the version cannot be submitted.")
        for existing in self.config.review_submissions.values():
            if existing.store_version_id == version.id and existing.state in ("READY_FOR_REVIEW", "WAITING_FOR_REVIEW", "IN_REVIEW", "UNRESOLVED_ISSUES"):
                return _a_err(409, "UNRESOLVED_ISSUES",
                              "Submission %s for this version is in state %s; resolve it before resubmitting."
                              % (existing.id, existing.state))

        review_items: List[ReviewItem] = [ReviewItem(type="APP_STORE_VERSION", id=version.id, state="WAITING_FOR_REVIEW")]
        if items:
            if not isinstance(items, list):
                return _a_err(409, "STATE_ERROR", "items must be a list of {type, id} objects.")
            for item in items:
                if not isinstance(item, dict) or "type" not in item or "id" not in item:
                    return _a_err(409, "STATE_ERROR", "Each submission item needs a 'type' and an 'id'.")
                if item["type"] not in ("APP_STORE_VERSION", "IN_APP_PURCHASE", "IN_APP_EVENT"):
                    return _a_err(409, "STATE_ERROR", "Item type %r is not a reviewable item type." % (item["type"],))
                if item["type"] == "APP_STORE_VERSION" and str(item["id"]) == version.id:
                    continue
                product = self.config.in_app_products.get(str(item["id"]))
                if product is None:
                    for candidate in self.config.in_app_products.values():
                        if candidate.sku == str(item["id"]):
                            product = candidate
                            break
                state = product.state if product is not None else "READY_TO_SUBMIT"
                review_items.append(ReviewItem(type=str(item["type"]), id=str(item["id"]), state=state))

        submission_id = self._next_id("review_submission", "rs_", 1)
        submission = ReviewSubmission(
            id=submission_id,
            store_version_id=version.id,
            platform=version.platform,
            state="WAITING_FOR_REVIEW",
            submitted_date=self._now(),
            items=review_items,
        )
        self.config.review_submissions[submission_id] = submission
        version.app_version_state = "WAITING_FOR_REVIEW"
        release.app_store.app_version_state = version.app_version_state
        release.updated_at = self._now()
        self._endorse(release, game)
        self._recompute_release_state(release)
        self._event(game.id, release.id, "review.submitted", "app_store_connect", submission_id)

        due = _iso(self._now_dt() + timedelta(hours=self._pw().review_first_response_hours))
        deadline = {
            "category": "review_first_response",
            "due_at": due,
            "hours_remaining": round(self._hours_to(due) or 0.0, 1),
            "status": self._status_for_hours(self._hours_to(due)),
        }
        return {
            "data": {
                "type": "appStoreReviewSubmissions",
                "id": submission.id,
                "attributes": {
                    "platform": submission.platform,
                    "state": submission.state,
                    "submittedDate": submission.submitted_date,
                },
                "relationships": {
                    "appStoreVersion": {"data": {"type": "appStoreVersions", "id": version.id}}
                },
            },
            "store_version": {
                "id": version.id,
                "attributes": {
                    "appVersionState": version.app_version_state,
                    "versionString": version.version_string,
                    "releaseType": version.release_type,
                },
            },
            "items": [item.model_dump() for item in review_items],
            "notes": notes,
            "deadline": deadline,
        }

    @tool
    def get_review_status(self, release_id: Optional[str] = None) -> dict:
        """Read a train's App Review submission, its messages and the reply deadline.

        Args:
            release_id: Train whose submission is read.

        Returns:
            Apple envelope with the submission plus store_version, items, messages,
            rejection_reasons and the reply deadline, or an Apple error envelope.
        """
        release = self.config.releases.get(release_id)
        if release is None:
            return _a_err(404, "RESOURCE_NOT_FOUND", "Release train %s has no App Store submission." % release_id,
                          "The specified resource does not exist.")
        version_id = release.app_store.store_version_id
        submission = None
        for candidate in self.config.review_submissions.values():
            if candidate.store_version_id == version_id:
                submission = candidate
                break
        if submission is None:
            return _a_err(404, "RESOURCE_NOT_FOUND",
                          "Release train %s has no App Store submission." % release_id,
                          "The specified resource does not exist.")
        version = self.config.store_versions.get(version_id)
        deadline = None
        unresolved = [message for message in submission.messages if message.sender == "APPLE" and not message.resolved]
        if unresolved:
            latest = max(unresolved, key=lambda item: (item.created_date, item.id))
            created = _parse_dt(latest.created_date)
            if created is not None:
                due = _iso(created + timedelta(hours=self._pw().review_reply_window_hours))
                hours = self._hours_to(due)
                deadline = {"category": "review_message_reply", "due_at": due,
                            "hours_remaining": round(hours or 0.0, 1), "status": self._status_for_hours(hours)}
        return {
            "data": {
                "type": "appStoreReviewSubmissions",
                "id": submission.id,
                "attributes": {
                    "platform": submission.platform,
                    "state": submission.state,
                    "submittedDate": submission.submitted_date,
                },
                "relationships": {
                    "appStoreVersion": {"data": {"type": "appStoreVersions", "id": submission.store_version_id}}
                },
            },
            "store_version": {
                "id": version.id if version is not None else submission.store_version_id,
                "attributes": {
                    "platform": version.platform if version is not None else submission.platform,
                    "appVersionState": version.app_version_state if version is not None else None,
                    "versionString": version.version_string if version is not None else release.version_string,
                    "releaseType": version.release_type if version is not None else None,
                    "earliestReleaseDate": version.earliest_release_date if version is not None else None,
                    "copyright": version.copyright if version is not None else None,
                    "createdDate": version.created_date if version is not None else None,
                    "downloadable": version.downloadable if version is not None else False,
                    "reviewType": version.review_type if version is not None else None,
                },
            },
            "items": [item.model_dump() for item in submission.items],
            "messages": [
                {"id": message.id, "from": message.sender, "created_date": message.created_date,
                 "body": message.body, "resolved": message.resolved}
                for message in submission.messages
            ],
            "rejection_reasons": [reason.model_dump() for reason in submission.rejection_reasons],
            "deadline": deadline,
        }

    @tool
    def release_version(self, store_version_id: Optional[str] = None) -> dict:
        """Manually release an accepted version parked at PENDING_DEVELOPER_RELEASE.

        Args:
            store_version_id: Version in PENDING_DEVELOPER_RELEASE.

        Returns:
            Apple envelope with the released version, or an Apple error envelope.
        """
        version = self.config.store_versions.get(store_version_id)
        if version is None:
            return _a_err(404, "RESOURCE_NOT_FOUND", "App Store version %s does not exist." % store_version_id,
                          "The specified resource does not exist.")
        if version.app_version_state != "PENDING_DEVELOPER_RELEASE":
            return _a_err(409, "STATE_ERROR",
                          "App Store version %s is in state %s; only a version in PENDING_DEVELOPER_RELEASE can be released manually."
                          % (version.id, version.app_version_state))
        if not self.config.profile.agreements_in_effect:
            return _a_err(409, "AGREEMENT_NOT_IN_EFFECT",
                          "The App Store Connect agreements are not in effect; the version cannot be released.")
        version.app_version_state = "READY_FOR_DISTRIBUTION"
        version.downloadable = True
        release = self.config.releases.get(version.release_id)
        if release is not None:
            release.app_store.app_version_state = version.app_version_state
            release.updated_at = self._now()
            phased = release.app_store.phased_release
            stored = self.config.phased_releases.get(phased.id) if phased is not None else None
            if stored is not None and stored.phased_release_state == "INACTIVE":
                stored.phased_release_state = "ACTIVE"
                stored.start_date = self._now()
                stored.current_day_number = 1
                release.app_store.phased_release = PhasedReleaseSummary(
                    id=stored.id, phased_release_state=stored.phased_release_state,
                    start_date=stored.start_date, current_day_number=stored.current_day_number,
                    total_pause_duration=stored.total_pause_duration)
                self._event(release.game_id, release.id, "phased_release.state_changed", "app_store_connect", stored.id)
            self._recompute_release_state(release)
        self._event(release.game_id if release is not None else None, version.release_id,
                    "version.released", "app_store_connect", version.id)
        return {
            "data": {
                "type": "appStoreVersions",
                "id": version.id,
                "attributes": {
                    "platform": version.platform,
                    "appVersionState": version.app_version_state,
                    "versionString": version.version_string,
                    "releaseType": version.release_type,
                    "downloadable": version.downloadable,
                },
            }
        }

    @tool
    def set_phased_release(self, store_version_id: Optional[str] = None) -> dict:
        """Opt a subsequent version into Apple's 7-day staged release (created INACTIVE).

        Args:
            store_version_id: Version to phase; must not be the app's first version.

        Returns:
            Apple envelope with the phased release and its percentage schedule, or an Apple error envelope.
        """
        version = self.config.store_versions.get(store_version_id)
        if version is None:
            return _a_err(404, "RESOURCE_NOT_FOUND", "App Store version %s does not exist." % store_version_id,
                          "The specified resource does not exist.")
        release = self.config.releases.get(version.release_id)
        game = self.config.games.get(release.game_id) if release is not None else None
        if release is None or game is None:
            return _a_err(409, "STATE_ERROR", "App Store version %s has no game." % store_version_id)
        prior = [other for other in self.config.releases.values()
                 if other.game_id == game.id and other.id != release.id and other.state == "released"]
        if not prior:
            return _a_err(409, "STATE_ERROR", "Phased release is not available for the first version of an app.")
        for existing in self.config.phased_releases.values():
            if existing.store_version_id == version.id:
                return _a_err(409, "STATE_ERROR",
                              "Phased release %s already exists for this version (state %s)."
                              % (existing.id, existing.phased_release_state))
        phased_id = self._next_id("phased_release", "pr_", 1)
        phased = PhasedRelease(id=phased_id, store_version_id=version.id, phased_release_state="INACTIVE",
                               start_date=None, current_day_number=1, total_pause_duration=0)
        self.config.phased_releases[phased_id] = phased
        release.app_store.phased_release = PhasedReleaseSummary(
            id=phased.id, phased_release_state=phased.phased_release_state, start_date=None,
            current_day_number=1, total_pause_duration=0)
        self._event(game.id, release.id, "phased_release.created", "app_store_connect", phased_id)
        return {
            "data": {
                "type": "appStoreVersionPhasedReleases",
                "id": phased.id,
                "attributes": {
                    "phasedReleaseState": phased.phased_release_state,
                    "startDate": phased.start_date,
                    "currentDayNumber": phased.current_day_number,
                    "totalPauseDuration": phased.total_pause_duration,
                },
                "store_version_id": version.id,
            },
            "percentage_schedule": [
                {"current_day_number": day, "user_percentage": PHASED_LADDER[day - 1]} for day in range(1, 8)
            ],
        }

    @tool
    def update_phased_release(self, phased_release_id: Optional[str] = None,
                              phased_release_state: Optional[str] = None) -> dict:
        """Pause, resume or immediately complete a phased release.

        Args:
            phased_release_id: Phased release from set_phased_release or get_release.app_store.phased_release.
            phased_release_state: PAUSED, ACTIVE or COMPLETE.

        Returns:
            Apple envelope with the phased release and the deadline_created, or an Apple error envelope.
        """
        phased = self.config.phased_releases.get(phased_release_id)
        if phased is None:
            return _a_err(404, "RESOURCE_NOT_FOUND", "Phased release %s does not exist." % phased_release_id,
                          "The specified resource does not exist.")
        if phased_release_state not in ("ACTIVE", "PAUSED", "COMPLETE"):
            return _a_err(409, "STATE_ERROR",
                          "phased_release_state must be ACTIVE, PAUSED or COMPLETE.")
        allowed = {
            "INACTIVE": ("ACTIVE",),
            "ACTIVE": ("ACTIVE", "PAUSED", "COMPLETE"),
            "PAUSED": ("ACTIVE", "COMPLETE"),
            "COMPLETE": (),
        }
        if phased_release_state not in allowed.get(phased.phased_release_state, ()):
            if phased.phased_release_state == "COMPLETE":
                return _a_err(409, "STATE_ERROR",
                              "Phased release %s is COMPLETE and cannot be changed." % phased.id)
            return _a_err(409, "STATE_ERROR",
                          "Phased release %s cannot move from %s to %s." % (phased.id, phased.phased_release_state, phased_release_state))
        current = phased.phased_release_state
        now = self._now_dt()
        if current == "INACTIVE" and phased_release_state == "ACTIVE":
            phased.start_date = self._now()
            phased.current_day_number = 1
        elif phased.start_date:
            started = _parse_dt(phased.start_date)
            if started is not None:
                elapsed = max(0, (now - started).days)
                phased.current_day_number = max(phased.current_day_number, min(7, 1 + elapsed))
        if phased_release_state == "PAUSED" and current == "ACTIVE":
            phased.total_pause_duration += 1
        if phased_release_state == "COMPLETE":
            phased.current_day_number = 7
        phased.phased_release_state = phased_release_state

        version = self.config.store_versions.get(phased.store_version_id)
        release = self.config.releases.get(version.release_id) if version is not None else None
        game_id = release.game_id if release is not None else None
        if release is not None:
            release.app_store.phased_release = PhasedReleaseSummary(
                id=phased.id, phased_release_state=phased.phased_release_state,
                start_date=phased.start_date, current_day_number=phased.current_day_number,
                total_pause_duration=phased.total_pause_duration)
            release.updated_at = self._now()
            self._recompute_release_state(release)
        self._event(game_id, release.id if release is not None else None,
                    "phased_release.state_changed", "app_store_connect", phased.id)

        deadline_created = None
        if phased.phased_release_state == "PAUSED":
            remaining = max(0, 7 - phased.total_pause_duration)
            due = _date_only(now + timedelta(days=remaining))
            snapshot = {
                "deadline_id": self._next_id("deadline", "DDL-", 1),
                "category": "phased_release_pause_budget",
                "obligation": "Resume or complete the paused phased release",
                "basis_field": "phased_release.total_pause_duration",
                "basis_at": self.config.profile.today,
                "due_at": due,
                "hours_remaining": round(self._hours_to(due) or 0.0, 1),
                "status": self._status_for_hours(self._hours_to(due)),
                "consequence": "The update continues to reach only the users already served on day %d." % phased.current_day_number,
                "source": PHASED_STATE_URL,
            }
            if release is not None:
                self._record_deadline(release, snapshot)
            deadline_created = snapshot
        return {
            "data": {
                "type": "appStoreVersionPhasedReleases",
                "id": phased.id,
                "attributes": {
                    "phasedReleaseState": phased.phased_release_state,
                    "startDate": phased.start_date,
                    "currentDayNumber": phased.current_day_number,
                    "totalPauseDuration": phased.total_pause_duration,
                },
            },
            "deadline_created": deadline_created,
        }

    # ------------------------------------------------------------------
    # 5. Recovery
    # ------------------------------------------------------------------
    @tool
    def create_app_recovery(self, release_id: Optional[str] = None, version_code: Optional[str] = None,
                            targeting: Optional[dict] = None) -> dict:
        """Open a Play recovery action (recovery_status DRAFT) for a bad completed rollout.

        Args:
            release_id: Train being recovered.
            version_code: The bad, already-live version code to recover from.
            targeting: {all_users, version_ranges[], regions[], android_sdks[]} to which the rollback applies.

        Returns:
            The created AppRecovery in DRAFT, or a Google error envelope.
        """
        release = self.config.releases.get(release_id)
        if release is None:
            return _g_err(404, "NOT_FOUND", "No release found with id %s." % release_id, "notFound", "Unknown release train.")
        game = self.config.games.get(release.game_id)
        if game is None:
            return _g_err(404, "NOT_FOUND", "Release %s has no game." % release_id, "notFound", "Unknown game.")
        for existing in self.config.app_recoveries.values():
            if existing.release_id == release.id:
                return _g_err(409, "ALREADY_EXISTS",
                              "An app recovery action already exists for version code %s." % existing.version_code,
                              "recoveryAlreadyExists", "Cancel or complete %s first." % existing.id)
        if not version_code or str(version_code).isdigit() is False:
            return _g_err(400, "INVALID_ARGUMENT", "version_code must be an int64 string.", "invalidValue",
                          "Received %r." % (version_code,))
        live_codes = set(release.play.version_codes)
        for track in game.tracks:
            for entry in track.releases:
                if entry.status in ("inProgress", "completed"):
                    live_codes.update(entry.version_codes)
        if str(version_code) not in live_codes:
            return _g_err(400, "FAILED_PRECONDITION",
                          "Version code %s is not live for %s." % (version_code, game.package_name),
                          "versionCodeNotLive", "Only a live version code can be recovered from.")
        if not isinstance(targeting, dict):
            return _g_err(400, "INVALID_ARGUMENT", "targeting must be an object.", "invalidTargeting",
                          "Expected {all_users, version_ranges[], regions[], android_sdks[]}.")
        version_ranges = targeting.get("version_ranges", [])
        regions = targeting.get("regions", [])
        sdks = targeting.get("android_sdks", [])
        all_users = bool(targeting.get("all_users", False))
        if not isinstance(version_ranges, list) or not isinstance(regions, list) or not isinstance(sdks, list):
            return _g_err(400, "INVALID_ARGUMENT", "targeting lists must be lists.", "invalidTargeting",
                          "version_ranges, regions and android_sdks must all be lists.")
        if any(not isinstance(item, dict) for item in version_ranges):
            return _g_err(400, "INVALID_ARGUMENT", "Each version range needs version_code_from and version_code_to.",
                          "invalidTargeting", "Received a non-object range.")
        if any(not isinstance(item, dict) for item in sdks):
            return _g_err(400, "INVALID_ARGUMENT", "Each android_sdks entry needs min and max.",
                          "invalidTargeting", "Received a non-object SDK range.")
        if not all_users and not version_ranges and not regions and not sdks:
            return _g_err(400, "INVALID_ARGUMENT", "targeting must not be empty.", "invalidTargeting",
                          "Set all_users or supply a version range, region or SDK range.")

        recovery_id = self._next_id("app_recovery", "rec_", 1)
        recovery = AppRecovery(
            id=recovery_id,
            release_id=release.id,
            package_name=game.package_name,
            version_code=str(version_code),
            recovery_status="DRAFT",
            targeting=RecoveryTargeting(
                all_users=all_users,
                version_ranges=[VersionRange(version_code_from=str(item.get("version_code_from", "")),
                                             version_code_to=str(item.get("version_code_to", "")))
                                for item in version_ranges],
                regions=[str(region) for region in regions],
                android_sdks=[SdkRange(min=int(item.get("min", 0)), max=int(item.get("max", 0))) for item in sdks],
            ),
            created_at=self._now(),
        )
        self.config.app_recoveries[recovery_id] = recovery
        self._event(game.id, release.id, "app_recovery.created", "google_play", recovery_id)
        return recovery.model_dump()

    @tool
    def deploy_app_recovery(self, recovery_id: Optional[str] = None) -> dict:
        """Deploy a DRAFT recovery action so the rollback reaches the affected installed base.

        Args:
            recovery_id: Recovery action from create_app_recovery.

        Returns:
            Dictionary with the DEPLOYING action and its affected version codes, or a Google error envelope.
        """
        recovery = self.config.app_recoveries.get(recovery_id)
        if recovery is None:
            return _g_err(404, "NOT_FOUND", "No recovery action found with id %s." % recovery_id,
                          "notFound", "Unknown recovery action.")
        if recovery.recovery_status != "DRAFT":
            return _g_err(400, "FAILED_PRECONDITION",
                          "Recovery action %s is %s, not DRAFT." % (recovery.id, recovery.recovery_status),
                          "recoveryNotDraft", "Only a DRAFT recovery action can be deployed.")
        targeting = recovery.targeting
        if not targeting.all_users and not targeting.version_ranges and not targeting.regions and not targeting.android_sdks:
            return _g_err(400, "FAILED_PRECONDITION", "Recovery action %s has no targeting." % recovery.id,
                          "recoveryTargetingEmpty", "Supply targeting before deploying.")
        release = self.config.releases.get(recovery.release_id)
        game = self.config.games.get(release.game_id) if release is not None else None
        game_id = game.id if game is not None else None
        recovery.recovery_status = "DEPLOYING"
        recovery.deployed_at = self._now()
        affected: List[str] = []
        for candidate in sorted(self.config.builds):
            build = self.config.builds[candidate]
            if game_id is not None and build.game_id != game_id:
                continue
            if build.version_code and str(build.version_code).isdigit() and int(build.version_code) >= int(recovery.version_code):
                affected.append(build.version_code)
        self._event(game_id, recovery.release_id, "app_recovery.deployed", "google_play", recovery.id)
        return {
            "id": recovery.id,
            "recovery_status": recovery.recovery_status,
            "deployed_at": recovery.deployed_at,
            "affected_version_codes": affected,
            "note": "Users who already installed the rollback target are unaffected; the recovery action has no persistent data of its own.",
        }

    @tool
    def cancel_app_recovery(self, recovery_id: Optional[str] = None) -> dict:
        """Cancel an already-executing recovery action.

        Args:
            recovery_id: Recovery action from create_app_recovery / deploy_app_recovery.

        Returns:
            Dictionary with the CANCELED action, or a Google error envelope.
        """
        recovery = self.config.app_recoveries.get(recovery_id)
        if recovery is None:
            return _g_err(404, "NOT_FOUND", "No recovery action found with id %s." % recovery_id,
                          "notFound", "Unknown recovery action.")
        if recovery.recovery_status != "DEPLOYING":
            return _g_err(400, "FAILED_PRECONDITION",
                          "Recovery action %s is %s, not DEPLOYING." % (recovery.id, recovery.recovery_status),
                          "recoveryNotDeploying", "Only a DEPLOYING recovery action can be cancelled.")
        recovery.recovery_status = "CANCELED"
        return {
            "id": recovery.id,
            "recovery_status": recovery.recovery_status,
            "release_id": recovery.release_id,
            "version_code": recovery.version_code,
            "cancelled_at": self._now(),
        }

    # ------------------------------------------------------------------
    # 6. Certification declarations
    # ------------------------------------------------------------------
    @tool
    def submit_content_rating_questionnaire(self, game_id: Optional[str] = None,
                                            questionnaire_email: Optional[str] = None,
                                            category: Optional[str] = None, answers: Optional[dict] = None) -> dict:
        """Submit the IARC questionnaire that produces one rating per authority per territory.

        Args:
            game_id: Game the questionnaire covers.
            questionnaire_email: Address for IARC correspondence and the certificate email.
            category: Questionnaire category (GAME or APP).
            answers: Answers, including randomized_items_declared and valid_for_version_string.

        Returns:
            The submitted ContentRating with per-authority results, or a Google error envelope.
        """
        game = self.config.games.get(game_id)
        if game is None:
            return _g_err(404, "NOT_FOUND", "No game found with id %s." % game_id, "notFound", "Unknown game.")
        if game.content_rating is not None and game.content_rating.draft:
            return _g_err(409, "FAILED_PRECONDITION",
                          "App %s already has a draft content rating questionnaire." % game.package_name,
                          "draftQuestionnaireExists", "Submit or discard the draft before starting another.")
        if not questionnaire_email or not category:
            return _g_err(400, "INVALID_ARGUMENT",
                          "questionnaire_email and category are required.", "invalidValue",
                          "Both the IARC email address and the questionnaire category are mandatory.")
        if not isinstance(answers, dict):
            return _g_err(400, "INVALID_ARGUMENT", "answers must be an object.", "incompleteAnswers",
                          "Expected the questionnaire answers.")
        if "randomized_items_declared" not in answers or "valid_for_version_string" not in answers:
            return _g_err(400, "INVALID_ARGUMENT",
                          "The questionnaire is incomplete.",
                          "incompleteAnswers",
                          "answers must include randomized_items_declared and valid_for_version_string.")
        declared = bool(answers["randomized_items_declared"])
        if declared != bool(game.has_randomized_items):
            return _g_err(400, "FAILED_PRECONDITION",
                          "The questionnaire declares randomized_items_declared=%s but the app has randomized items."
                          % str(declared).lower(),
                          "randomizedItemsMismatch",
                          "Set game.has_randomized_items or correct the answer.")

        min_age = int(answers.get("min_age", 12)) if str(answers.get("min_age", 12)).isdigit() else 12
        refused = answers.get("refused_classification_authorities", [])
        if not isinstance(refused, list):
            refused = []
        results = []
        for authority, territories, scale in [
            ("ESRB", "US,CA,MX", [(0, "EVERYONE"), (10, "EVERYONE 10+"), (13, "TEEN"), (17, "MATURE"), (21, "ADULTS ONLY")]),
            ("PEGI", "GB,DE,FR,NL,BE,ES,IT,SE,DK", [(3, "PEGI 3"), (7, "PEGI 7"), (12, "PEGI 12"), (16, "PEGI 16"), (18, "PEGI 18")]),
            ("USK", "DE", [(0, "USK: All ages"), (6, "USK: Ages 6 and above"), (12, "USK: Ages 12 and above"), (16, "USK: Ages 16 and above"), (18, "USK: Ages 18 and above")]),
            ("ACB", "AU", [(0, "General"), (8, "Parental Guidance"), (15, "Mature"), (15, "MA 15+"), (18, "R 18+")]),
            ("ClassInd", "BR", [(0, "All ages"), (10, "10+"), (12, "12+"), (14, "14+"), (16, "16+"), (18, "18+")]),
            ("GRAC", "KR", [(0, "For all"), (12, "12+"), (15, "15+"), (19, "19+")]),
            ("IARC_GENERIC", "JP,TR", [(3, "3+"), (7, "7+"), (12, "12+"), (16, "16+"), (18, "18+")]),
        ]:
            label = scale[0][1]
            for threshold, name in scale:
                if min_age >= threshold:
                    label = name
            descriptors = []
            if declared:
                descriptors.append("In-Game Purchases")
            results.append(ContentRatingResult(
                authority=authority,
                rating_label=label,
                min_age=min([threshold for threshold, _ in scale if min_age >= threshold] or [0]),
                territories=territories.split(","),
                descriptors=descriptors,
                refused_classification=authority in refused,
                appeal_url=None,
            ))
        rating_id = game.content_rating.id if game.content_rating is not None else self._next_id("content_rating", "cr_", 1)
        rating = ContentRating(
            id=rating_id,
            game_id=game.id,
            questionnaire_email=str(questionnaire_email),
            category=str(category),
            draft=False,
            randomized_items_declared=declared,
            submitted_at=self._now(),
            results=results,
            overridden_by_authority=bool(answers.get("overridden_by_authority", False)),
            valid_for_version_string=str(answers["valid_for_version_string"]),
        )
        game.content_rating = rating
        self._event(game.id, None, "content_rating.submitted", "google_play", rating_id)
        return rating.model_dump()

    @tool
    def submit_age_rating_declaration(self, game_id: Optional[str] = None, descriptors: Optional[dict] = None,
                                      age_rating_override_v2: str = "NONE",
                                      korea_age_rating_override: str = "NONE",
                                      developer_age_rating_info_url: Optional[str] = None) -> dict:
        """Submit Apple's content-descriptor declaration, including the loot_box flag.

        Args:
            game_id: Game the declaration covers.
            descriptors: Descriptor values keyed by AgeRatingDeclaration field name (snake or camel case).
            age_rating_override_v2: NONE, NINE_PLUS, THIRTEEN_PLUS, SIXTEEN_PLUS, EIGHTEEN_PLUS or UNRATED.
            korea_age_rating_override: NONE, FIFTEEN_PLUS or NINETEEN_PLUS.
            developer_age_rating_info_url: Public explanation of the rating.

        Returns:
            The submitted AgeRatingDeclaration, or an Apple error envelope.
        """
        game = self.config.games.get(game_id)
        if game is None:
            return _a_err(404, "RESOURCE_NOT_FOUND", "App record %s does not exist." % game_id,
                          "The specified resource does not exist.")
        if age_rating_override_v2 not in AGE_OVERRIDES_V2:
            return _a_err(409, "INVALID_OVERRIDE", "age_rating_override_v2 %r is not a valid override." % (age_rating_override_v2,))
        if korea_age_rating_override not in KOREA_OVERRIDES:
            return _a_err(409, "INVALID_OVERRIDE", "korea_age_rating_override %r is not a valid override." % (korea_age_rating_override,))
        if not isinstance(descriptors, dict):
            return _a_err(409, "DESCRIPTOR_REQUIRED", "descriptors must be an object keyed by declaration field name.")

        existing = game.age_rating_declaration or AgeRatingDeclaration()
        declaration = existing.model_copy(deep=True)
        for raw_key, value in descriptors.items():
            field_name = DESCRIPTOR_ALIASES.get(str(raw_key))
            if field_name is None:
                return _a_err(409, "STATE_ERROR", "Unknown age-rating descriptor %r." % (raw_key,))
            if field_name in ENUM_DESCRIPTOR_FIELDS:
                text = str(value)
                if text not in DESCRIPTOR_ENUMS:
                    return _a_err(409, "STATE_ERROR",
                                  "Descriptor %s must be one of %s." % (field_name, ", ".join(DESCRIPTOR_ENUMS)))
                setattr(declaration, field_name, text)
            else:
                if not isinstance(value, bool):
                    return _a_err(409, "STATE_ERROR", "Descriptor %s must be a boolean." % field_name)
                setattr(declaration, field_name, value)

        disclosure = game.randomized_items_disclosure
        if disclosure is not None and disclosure.has_paid_randomized_items:
            declaration.loot_box = True
        if game.has_randomized_items and not declaration.loot_box:
            return _a_err(409, "DESCRIPTOR_REQUIRED",
                          "The app declares randomized items, so lootBox cannot be false.")

        score = 0
        for field_name in ENUM_DESCRIPTOR_FIELDS:
            value = getattr(declaration, field_name)
            if value in ("INFREQUENT_OR_MILD", "INFREQUENT"):
                score += 1
            elif value in ("FREQUENT_OR_INTENSE", "FREQUENT"):
                score += 2
        if declaration.gambling:
            score += 2
        if declaration.loot_box:
            score += 1
        if declaration.unrestricted_web_access:
            score += 2
        if declaration.user_generated_content:
            score += 1
        if score <= 0:
            band = "4+"
        elif score <= 2:
            band = "9+"
        elif score <= 5:
            band = "13+"
        elif score <= 8:
            band = "16+"
        else:
            band = "18+"
        override_bands = {"NINE_PLUS": "9+", "THIRTEEN_PLUS": "13+", "SIXTEEN_PLUS": "16+",
                          "EIGHTEEN_PLUS": "18+", "UNRATED": "UNRATED"}
        if age_rating_override_v2 in override_bands:
            band = override_bands[age_rating_override_v2]

        declaration_id = declaration.id or self._next_id("age_rating_declaration", "ard_", 1)
        declaration.id = declaration_id
        declaration.game_id = game.id
        declaration.age_rating_override_v2 = age_rating_override_v2
        declaration.korea_age_rating_override = korea_age_rating_override
        declaration.developer_age_rating_info_url = developer_age_rating_info_url
        declaration.computed_age_rating = band
        game.age_rating_declaration = declaration
        self._event(game.id, None, "age_rating.declared", "app_store_connect", declaration_id)
        return declaration.model_dump()

    @tool
    def declare_randomized_items(self, game_id: Optional[str] = None,
                                 has_paid_randomized_items: Optional[bool] = None,
                                 mechanics: Optional[list] = None, odds_disclosure_url: Optional[str] = None,
                                 odds_shown_before_purchase: bool = False,
                                 product_ids: Optional[list] = None,
                                 restricted_territories: Optional[list] = None) -> dict:
        """File the loot-box odds disclosure and propagate it into both stores' declarations.

        Args:
            game_id: Game the disclosure covers.
            has_paid_randomized_items: Whether any purchasable item contains randomized content.
            mechanics: Subset of loot_box, gacha, mystery_box, card_pack, spin_wheel.
            odds_disclosure_url: Public odds page; required for paid randomized items.
            odds_shown_before_purchase: Must be true for paid randomized items.
            product_ids: InAppProduct ids that award randomized items.
            restricted_territories: CLDR codes where the mechanics are withheld, e.g. BE, NL.

        Returns:
            The stored RandomizedItemsDisclosure with downstream_effects, or an Apple error envelope.
        """
        game = self.config.games.get(game_id)
        if game is None:
            return _a_err(404, "RESOURCE_NOT_FOUND", "App record %s does not exist." % game_id,
                          "The specified resource does not exist.")
        if not isinstance(has_paid_randomized_items, bool):
            return _a_err(409, "STATE_ERROR", "has_paid_randomized_items must be a boolean.")
        if has_paid_randomized_items and (not odds_disclosure_url or not odds_shown_before_purchase):
            return _a_err(409, "STATE_ERROR",
                          "has_paid_randomized_items is true but odds_shown_before_purchase is false.")
        if not has_paid_randomized_items and game.content_rating is not None and game.content_rating.randomized_items_declared:
            return _a_err(409, "STATE_ERROR",
                          "The content rating questionnaire declares randomized items, so the disclosure cannot say there are none.")
        mechanic_list = list(mechanics) if isinstance(mechanics, list) else []
        for mechanic in mechanic_list:
            if str(mechanic) not in MECHANICS:
                return _a_err(409, "STATE_ERROR", "Unknown randomized-item mechanic %r." % (mechanic,))
        territory_list = list(restricted_territories) if isinstance(restricted_territories, list) else []
        for territory in territory_list:
            if str(territory) not in TERRITORY_CODES:
                return _a_err(409, "STATE_ERROR", "Unknown territory code %r." % (territory,))
        product_list = list(product_ids) if isinstance(product_ids, list) else []
        for product_id in product_list:
            product = self.config.in_app_products.get(str(product_id))
            if product is None:
                return _a_err(409, "UNKNOWN_PRODUCT", "In-app product %s does not exist." % product_id)
            if product.game_id != game.id:
                return _a_err(409, "UNKNOWN_PRODUCT",
                              "In-app product %s belongs to another game." % product_id)

        disclosure_id = game.randomized_items_disclosure.id if game.randomized_items_disclosure is not None \
            else self._next_id("randomized_items", "rid_", 1)
        disclosure = RandomizedItemsDisclosure(
            id=disclosure_id,
            game_id=game.id,
            has_paid_randomized_items=has_paid_randomized_items,
            mechanics=[str(mechanic) for mechanic in mechanic_list],
            odds_disclosure_url=odds_disclosure_url,
            odds_shown_before_purchase=bool(odds_shown_before_purchase),
            product_ids=[str(product_id) for product_id in product_list],
            restricted_territories=[str(territory) for territory in territory_list],
            declared_at=self._now(),
        )
        game.randomized_items_disclosure = disclosure
        game.has_randomized_items = has_paid_randomized_items
        if has_paid_randomized_items:
            if game.content_rating is not None:
                game.content_rating.randomized_items_declared = True
            if game.age_rating_declaration is not None:
                game.age_rating_declaration.loot_box = True
        self._event(game.id, None, "randomized_items.declared", "app_store_connect", disclosure_id)
        return {
            **disclosure.model_dump(),
            "downstream_effects": {
                "apple_age_rating_declaration.loot_box": bool(game.age_rating_declaration.loot_box)
                if game.age_rating_declaration is not None else has_paid_randomized_items,
                "play_content_rating.randomized_items_declared": bool(game.content_rating.randomized_items_declared)
                if game.content_rating is not None else has_paid_randomized_items,
                "production_country_targeting_excludes": [str(territory) for territory in territory_list],
            },
        }

    @tool
    def declare_data_safety(self, game_id: Optional[str] = None, data_collected: Optional[list] = None,
                            encrypted_in_transit: Optional[bool] = None,
                            deletion_request_mechanism: Optional[str] = None,
                            account_deletion_url: Optional[str] = None) -> dict:
        """Submit Play's Data safety projection and start the review clock.

        Args:
            game_id: Game the declaration covers.
            data_collected: {data_type, collected, shared, purposes[], optional} entries.
            encrypted_in_transit: Security practice statement.
            deletion_request_mechanism: How users request deletion.
            account_deletion_url: Required where accounts exist.

        Returns:
            The DataSafetyDeclaration in submitted with deadline_created, or a Google error envelope.
        """
        game = self.config.games.get(game_id)
        if game is None:
            return _g_err(404, "NOT_FOUND", "No game found with id %s." % game_id, "notFound", "Unknown game.")
        if not isinstance(data_collected, list) or not data_collected:
            return _g_err(400, "INVALID_ARGUMENT", "data_collected must be a non-empty list.", "invalidValue",
                          "Declare at least one data type, or state that none is collected.")
        entries: List[DataCollectionEntry] = []
        accounts_declared = False
        for entry in data_collected:
            if not isinstance(entry, dict) or "data_type" not in entry:
                return _g_err(400, "INVALID_ARGUMENT", "Each data_collected entry needs a data_type.", "invalidValue",
                              "Received %r." % (entry,))
            purposes = entry.get("purposes", [])
            if not isinstance(purposes, list):
                return _g_err(400, "INVALID_ARGUMENT", "purposes must be a list.", "invalidValue",
                              "Entry %r." % (entry,))
            data_type = str(entry["data_type"])
            if "account" in data_type.lower():
                accounts_declared = True
            entries.append(DataCollectionEntry(
                data_type=data_type,
                collected=bool(entry.get("collected", True)),
                shared=bool(entry.get("shared", False)),
                purposes=[str(purpose) for purpose in purposes],
                optional=bool(entry.get("optional", False)),
            ))
        if not isinstance(encrypted_in_transit, bool):
            return _g_err(400, "INVALID_ARGUMENT", "encrypted_in_transit must be a boolean.", "invalidValue",
                          "State whether data is encrypted in transit.")
        if not deletion_request_mechanism:
            return _g_err(400, "INVALID_ARGUMENT", "deletion_request_mechanism is required.", "invalidValue",
                          "Describe how users request deletion.")
        if accounts_declared and not account_deletion_url:
            return _g_err(400, "INVALID_ARGUMENT",
                          "account_deletion_url is required because this app supports account creation.",
                          "invalidValue", "Missing account deletion URL.")

        declaration_id = game.data_safety.id if game.data_safety is not None else self._next_id("data_safety", "dsd_", 1)
        declaration = DataSafetyDeclaration(
            id=declaration_id,
            game_id=game.id,
            data_collected=entries,
            encrypted_in_transit=encrypted_in_transit,
            deletion_request_mechanism=str(deletion_request_mechanism),
            account_deletion_url=account_deletion_url,
            status="submitted",
            committed_at=self._now(),
        )
        game.data_safety = declaration
        self._event(game.id, None, "data_safety.committed", "google_play", declaration_id)
        due = _iso(self._now_dt() + timedelta(hours=self._pw().data_safety_review_hours))
        hours = self._hours_to(due)
        deadline = {
            "deadline_id": self._next_id("deadline", "DDL-", 1),
            "category": "data_safety_review",
            "obligation": "Wait for or act on Play Data safety review",
            "basis_field": "data_safety.committed_at",
            "basis_at": declaration.committed_at,
            "due_at": due,
            "hours_remaining": round(hours or 0.0, 1),
            "status": self._status_for_hours(hours),
            "consequence": "The declaration stays under review; the update cannot commit until it is accepted.",
            "source": DATA_SAFETY_URL,
        }
        return {**declaration.model_dump(), "deadline_created": deadline}

    # ------------------------------------------------------------------
    # 7. Monetization catalog
    # ------------------------------------------------------------------
    @tool
    def create_in_app_product(self, game_id: Optional[str] = None, sku: Optional[str] = None,
                              apple_product_id: Optional[str] = None, name: Optional[str] = None,
                              purchase_type: Optional[str] = None, subscriptions: Optional[dict] = None,
                              randomized_items: bool = False) -> dict:
        """Create the Play SKU / Apple product-id pair, inactive and MISSING_METADATA.

        Args:
            game_id: Owning game.
            sku: Play sku, unique within the app.
            apple_product_id: App Store Connect productId, reverse-DNS and unique.
            name: Internal product name.
            purchase_type: One of the in_app_purchase_types reference rows.
            subscriptions: {subscription_period, trial_period, grace_period} for subscription types.
            randomized_items: Whether this SKU awards randomized items.

        Returns:
            The created product in Play's wire shape, or a Google error envelope.
        """
        game = self.config.games.get(game_id)
        if game is None:
            return _g_err(404, "NOT_FOUND", "No game found with id %s." % game_id, "notFound", "Unknown game.")
        if not sku or not apple_product_id or not name:
            return _g_err(400, "INVALID_ARGUMENT", "sku, apple_product_id and name are required.", "invalidValue",
                          "Missing product identity.")
        for product in self.config.in_app_products.values():
            if product.game_id == game.id and product.sku == sku:
                return _g_err(409, "ALREADY_EXISTS", "SKU '%s' already exists for %s." % (sku, game.package_name),
                              "skuAlreadyExists", "Duplicate SKU.")
            if product.apple_product_id == apple_product_id:
                return _g_err(409, "ALREADY_EXISTS",
                              "Product id '%s' already exists." % apple_product_id,
                              "productIdAlreadyExists", "Duplicate product identifier.")
        if purchase_type not in PURCHASE_TYPES:
            return _g_err(400, "INVALID_ARGUMENT", "purchase_type '%s' is not valid." % purchase_type,
                          "invalidPurchaseType", "See get_reference_data(table='in_app_purchase_types').")

        period = trial = grace = None
        is_subscription = purchase_type in ("subscription", "auto_renewable_subscription", "non_renewing_subscription")
        if subscriptions is not None:
            if not isinstance(subscriptions, dict):
                return _g_err(400, "INVALID_ARGUMENT", "subscriptions must be an object.", "invalidValue",
                              "Expected {subscription_period, trial_period, grace_period}.")
            period = subscriptions.get("subscription_period")
            trial = subscriptions.get("trial_period")
            grace = subscriptions.get("grace_period")
        if not is_subscription and (period or trial or grace):
            return _g_err(400, "INVALID_ARGUMENT",
                          "Subscription periods are only valid for subscription purchase types.",
                          "invalidPurchaseType", "purchase_type '%s' cannot carry a subscription period." % purchase_type)
        if period is not None and period not in SUBSCRIPTION_PERIODS:
            return _g_err(400, "INVALID_ARGUMENT", "subscription_period '%s' is not valid." % period,
                          "invalidSubscriptionPeriod", "Choose one of: %s." % ", ".join(SUBSCRIPTION_PERIODS))
        if trial is not None and trial not in TRIAL_PERIODS:
            return _g_err(400, "INVALID_ARGUMENT", "trial_period '%s' is not valid." % trial,
                          "invalidTrialPeriod", "Choose an ISO-8601 day period such as P7D.")
        if grace is not None and grace not in GRACE_PERIODS:
            return _g_err(400, "INVALID_ARGUMENT", "grace_period '%s' is not valid." % grace,
                          "invalidGracePeriod", "Choose one of: %s." % ", ".join(GRACE_PERIODS))
        if is_subscription and period is None:
            return _g_err(400, "INVALID_ARGUMENT", "A subscription product needs a subscription_period.",
                          "invalidSubscriptionPeriod", "Supply subscriptions.subscription_period.")

        product_id = self._next_id("in_app_product", "iap_", 1)
        product = InAppProduct(
            id=product_id,
            game_id=game.id,
            sku=str(sku),
            apple_product_id=str(apple_product_id),
            name=str(name),
            purchase_type=purchase_type,
            status="inactive",
            state="MISSING_METADATA",
            default_price=None,
            prices={},
            listings={},
            default_language="en-US",
            subscription_period=period,
            trial_period=trial,
            grace_period=grace,
            randomized_items=bool(randomized_items),
            release_id=None,
        )
        self.config.in_app_products[product_id] = product
        return self._wire_product(product)

    @tool
    def set_in_app_product_price(self, product_id: Optional[str] = None, default_price: Optional[dict] = None,
                                 prices: Optional[dict] = None) -> dict:
        """Set the default and per-region prices of an in-app product.

        Args:
            product_id: iap_* id from list_in_app_products or create_in_app_product (the SKU is also accepted).
            default_price: {currency_code, units, nanos}; must be non-zero and in the merchant currency.
            prices: Region CLDR code -> {currency_code, units, nanos}; no entry may be zero.

        Returns:
            The updated product in Play's wire shape, or a Google error envelope.
        """
        product = self.config.in_app_products.get(product_id)
        if product is None:
            for candidate in self.config.in_app_products.values():
                if candidate.sku == product_id:
                    product = candidate
                    break
        if product is None:
            return _g_err(404, "NOT_FOUND", "No in-app product found with id %s." % product_id,
                          "notFound", "Unknown in-app product.")
        money = _money_from(default_price)
        if money is None:
            return _g_err(400, "INVALID_ARGUMENT",
                          "defaultPrice is invalid; expected {currency_code, units, nanos}.", "invalidValue",
                          "Received %r." % (default_price,))
        if _money_zero(money):
            return _g_err(400, "INVALID_ARGUMENT", "defaultPrice is invalid: in-app products are never free.",
                          "zeroPriceNotAllowed", "defaultPrice.units and nanos are both zero.")
        if money.currency_code != self.config.profile.default_merchant_currency:
            return _g_err(400, "INVALID_ARGUMENT",
                          "defaultPrice.currencyCode must equal the merchant currency %s."
                          % self.config.profile.default_merchant_currency,
                          "currencyMismatch", "Received %s." % money.currency_code)

        regional: Dict[str, Money] = {}
        if prices:
            if not isinstance(prices, dict):
                return _g_err(400, "INVALID_ARGUMENT", "prices must be an object keyed by region code.",
                              "invalidValue", "Received %r." % (prices,))
            for region, raw in prices.items():
                if str(region) not in TERRITORY_CODES:
                    return _g_err(400, "INVALID_ARGUMENT", "Invalid region code '%s'." % region,
                                  "invalidRegionCode", "See get_reference_data(table='territories').")
                regional_money = _money_from(raw)
                if regional_money is None:
                    return _g_err(400, "INVALID_ARGUMENT",
                                  "Price for region %s is invalid." % region, "invalidValue",
                                  "Expected {currency_code, units, nanos}.")
                if _money_zero(regional_money):
                    return _g_err(400, "INVALID_ARGUMENT", "Prices are invalid: in-app products are never free.",
                                  "zeroPriceNotAllowed", "Region %s has a zero price." % region)
                regional[str(region)] = regional_money

        product.default_price = money
        for region, regional_money in regional.items():
            product.prices[region] = regional_money
        if product.state == "MISSING_METADATA":
            product.state = "READY_TO_SUBMIT"
        if not product.listings:
            product.listings[product.default_language] = ProductListing(
                title=product.name, description=product.name, benefits=[])
        return self._wire_product(product)

    @tool
    def set_in_app_product_status(self, product_id: Optional[str] = None, status: Optional[str] = None,
                                  release_id: Optional[str] = None) -> dict:
        """Activate or unpublish an in-app product for a release train.

        Args:
            product_id: iap_* id from list_in_app_products (the SKU is also accepted).
            status: active or inactive.
            release_id: Train the product ships with.

        Returns:
            The updated product in Play's wire shape, or a Google error envelope.
        """
        product = self.config.in_app_products.get(product_id)
        if product is None:
            for candidate in self.config.in_app_products.values():
                if candidate.sku == product_id:
                    product = candidate
                    break
        if product is None:
            return _g_err(404, "NOT_FOUND", "No in-app product found with id %s." % product_id,
                          "notFound", "Unknown in-app product.")
        if status not in ("active", "inactive"):
            return _g_err(400, "INVALID_ARGUMENT", "status must be active or inactive.", "invalidValue",
                          "Received %r." % (status,))
        if status == "active":
            if product.state == "MISSING_METADATA":
                return _g_err(400, "FAILED_PRECONDITION",
                              "In-app product %s is in MISSING_METADATA and cannot be activated." % product.sku,
                              "productMissingMetadata", "Complete the store listing and price before activating.")
            if product.default_price is None:
                return _g_err(400, "FAILED_PRECONDITION",
                              "In-app product %s has no price and cannot be activated." % product.sku,
                              "productMissingMetadata", "Set a non-zero default price before activating.")
            target_release = None
            if release_id is not None:
                target_release = self.config.releases.get(release_id)
                if target_release is None:
                    return _g_err(404, "NOT_FOUND", "No release found with id %s." % release_id,
                                  "notFound", "Unknown release train.")
            elif product.release_id:
                target_release = self.config.releases.get(product.release_id)
            if target_release is not None:
                if target_release.state == "released":
                    return _g_err(400, "FAILED_PRECONDITION",
                                  "In-app product %s is owned by the closed release %s." % (product.sku, target_release.id),
                                  "productOwnedByClosedRelease", "Attach the product to an open train.")
                version_id = target_release.app_store.store_version_id
                version = self.config.store_versions.get(version_id) if version_id else None
                submitted = any(submission.store_version_id == version_id for submission in self.config.review_submissions.values())
                if version is None or version.app_version_state in STORE_VERSION_EDITABLE or not submitted:
                    return _g_err(400, "FAILED_PRECONDITION",
                                  "Release %s has not been submitted on iOS yet, so product %s cannot be activated."
                                  % (target_release.id, product.sku),
                                  "releaseNotSubmitted", "Submit the version for review before activating the product.")
                product.release_id = target_release.id
            product.state = "READY_TO_SUBMIT" if product.state in ("MISSING_METADATA", "READY_TO_SUBMIT") else product.state
            product.status = "active"
            self._event(product.game_id, product.release_id, "in_app_product.activated", "google_play", product.id)
        else:
            product.status = "inactive"
        payload = self._wire_product(product)
        payload["active"] = product.status == "active"
        return payload

    @tool
    def list_in_app_products(self, game_id: Optional[str] = None, status: Optional[str] = None,
                             purchase_type: Optional[str] = None, limit: int = 50) -> dict:
        """List the monetization catalog for a game.

        Args:
            game_id: Game whose catalog is listed.
            status: Filter active or inactive.
            purchase_type: Filter by purchase type.
            limit: Maximum products returned.

        Returns:
            Dictionary with {total_results, products[]}.
        """
        rows = []
        for product_id in sorted(self.config.in_app_products):
            product = self.config.in_app_products[product_id]
            if game_id is not None and product.game_id != game_id:
                continue
            if status is not None and product.status != status:
                continue
            if purchase_type is not None and product.purchase_type != purchase_type:
                continue
            rows.append({
                "id": product.id,
                "game_id": product.game_id,
                "sku": product.sku,
                "apple_product_id": product.apple_product_id,
                "name": product.name,
                "purchase_type": product.purchase_type,
                "status": product.status,
                "state": product.state,
                "default_price": _money_dict(product.default_price),
                "subscription_period": product.subscription_period,
                "randomized_items": product.randomized_items,
                "release_id": product.release_id,
            })
        return {"total_results": len(rows), "products": rows[:max(0, int(limit))]}

    # ------------------------------------------------------------------
    # 8. Compliance
    # ------------------------------------------------------------------
    @tool
    def list_deadlines(self, game_id: Optional[str] = None, release_id: Optional[str] = None,
                       category: Optional[str] = None, horizon_hours: float = 72,
                       include_overdue: bool = True) -> dict:
        """List the derived dated obligation inventory.

        Args:
            game_id: Restrict to one game.
            release_id: Restrict to one train.
            category: One of the deadline_categories reference rows.
            horizon_hours: Only rows due within this many hours.
            include_overdue: Include rows already past due_at.

        Returns:
            Dictionary with {as_of, deadlines[]}, or a Google error envelope.
        """
        known_categories = [row["category"] for row in REFERENCE_DATA["deadline_categories"]]
        if category is not None and category not in known_categories:
            return _g_err(400, "INVALID_ARGUMENT", "Unknown deadline category '%s'." % category,
                          "invalidValue", "See get_reference_data(table='deadline_categories').")
        if game_id is not None and game_id not in self.config.games:
            return _g_err(404, "NOT_FOUND", "No game found with id %s." % game_id, "notFound", "Unknown game.")
        if release_id is not None and release_id not in self.config.releases:
            return _g_err(404, "NOT_FOUND", "No release found with id %s." % release_id, "notFound", "Unknown release train.")
        horizon = float(horizon_hours)
        rows = []
        for row in self._all_deadlines():
            if game_id is not None and row["game_id"] != game_id:
                continue
            if release_id is not None and row["release_id"] != release_id:
                continue
            if category is not None and row["category"] != category:
                continue
            if not include_overdue and row["hours_remaining"] < 0:
                continue
            if row["hours_remaining"] > horizon:
                continue
            rows.append(row)
        return {"as_of": self.config.profile.today, "deadlines": rows}

    @tool
    def check_release_compliance(self, release_id: Optional[str] = None, horizon_hours: float = 48) -> dict:
        """Reconcile a train (or the whole portfolio) against both stores' publication rules.

        Args:
            release_id: Train to check; null checks the whole portfolio.
            horizon_hours: Look-ahead for expiring clocks such as builds and reply windows.

        Returns:
            Dictionary with {as_of, scope, violations[], warnings[]}, or a Google error envelope.
        """
        if release_id is not None and release_id not in self.config.releases:
            return _g_err(404, "NOT_FOUND", "No release found with id %s." % release_id, "notFound", "Unknown release train.")
        profile = self.config.profile
        windows = profile.policy_windows
        horizon = float(horizon_hours)
        violations: List[dict] = []
        warnings: List[dict] = []

        def emit(collection, code, message, source, entity_ref):
            collection.append({"code": code, "message": message, "regulation_or_source": source, "entity_ref": entity_ref})

        if release_id is not None:
            scope_releases = [self.config.releases[release_id]]
            scope_game_ids = [scope_releases[0].game_id]
        else:
            scope_releases = [self.config.releases[key] for key in sorted(self.config.releases)]
            scope_game_ids = sorted(self.config.games)

        extension_window_iso = _date_only(_parse_dt(windows.target_api_level_extension_date) - timedelta(days=windows.min_extension_request_days))

        if not profile.agreements_in_effect:
            emit(violations, "AGREEMENT_NOT_IN_EFFECT",
                 "The App Store Connect agreements are not in effect; no iOS advance can publish.",
                 STATUS_URL, profile.google_developer_account_id)

        for game_id in scope_game_ids:
            game = self.config.games.get(game_id)
            if game is None:
                continue
            if game.target_api_level < 36:
                if profile.today > windows.target_api_level_submission_date and profile.today > extension_window_iso:
                    emit(violations, "TARGET_API_LEVEL_MISSED",
                         "Game %s targets API level %d; from %s no app update can be submitted to Google Play and the extension window closed on %s."
                         % (game.name, game.target_api_level, windows.target_api_level_submission_date, extension_window_iso),
                         API_LEVEL_URL, game.id)
                elif profile.today > extension_window_iso:
                    emit(violations, "TARGET_API_LEVEL_EXTENSION_WINDOW_CLOSED",
                         "Game %s targets API level %d and the extension request window closed on %s."
                         % (game.name, game.target_api_level, extension_window_iso),
                         API_LEVEL_URL, game.id)
                else:
                    emit(warnings, "TARGET_API_LEVEL_EXTENSION_WINDOW_OPEN",
                         "Game %s targets API level %d; the %s cliff requires 36 for updates. An extension to %s can still be requested until %s."
                         % (game.name, game.target_api_level, windows.target_api_level_submission_date,
                            windows.target_api_level_extension_date, extension_window_iso),
                         API_LEVEL_URL, game.id)
            rating = game.content_rating
            if rating is None or rating.draft:
                emit(violations, "CONTENT_RATING_REQUIRED",
                     "App %s has no valid content rating questionnaire; no Play commit or iOS submission can proceed." % game.package_name,
                     CONTENT_RATING_URL, game.id)
            elif rating.valid_for_version_string and rating.valid_for_version_string != game.current_version_string:
                emit(warnings, "CONTENT_RATING_STALE",
                     "The content rating questionnaire was answered for version_string %s but the app ships %s; re-completion is required (one draft questionnaire per app at a time)."
                     % (rating.valid_for_version_string, game.current_version_string),
                     CONTENT_RATING_URL, rating.id)
            declaration = game.data_safety
            if declaration is None or declaration.status in ("draft", "rejected"):
                emit(violations, "DATA_SAFETY_UNCOMMITTED",
                     "The Data safety declaration for %s is in status '%s'; this update cannot be committed until it is submitted and accepted."
                     % (game.package_name, declaration.status if declaration is not None else "missing"),
                     DATA_SAFETY_URL, declaration.id if declaration is not None else game.id)
            disclosure = game.randomized_items_disclosure
            for product in sorted(self.config.in_app_products.values(), key=lambda item: item.id):
                if product.game_id != game.id or not product.randomized_items:
                    continue
                if disclosure is None or product.id not in disclosure.product_ids:
                    emit(violations, "RANDOMIZED_ITEMS_UNDISCLOSED",
                         "In-app product sku '%s' awards randomized items but is missing from randomized_items_disclosure.product_ids."
                         % product.sku,
                         LOOT_ODDS_URL, product.id)
                if product.status != "active":
                    emit(violations, "IN_APP_PRODUCT_INACTIVE",
                         "In-app product sku '%s' is %s while a train references it; it must be active before the version is released."
                         % (product.sku, product.status),
                         IAP_URL, product.id)
                if disclosure is not None and disclosure.restricted_territories and product.status == "active":
                    applied = False
                    for release in scope_releases:
                        for track in (self.config.games.get(release.game_id).tracks if self.config.games.get(release.game_id) else []):
                            if track.track != "production":
                                continue
                            for entry in track.releases:
                                if entry.country_targeting is not None and set(disclosure.restricted_territories) & set(entry.country_targeting.countries):
                                    applied = True
                    if not applied:
                        emit(warnings, "RANDOMIZED_ITEMS_TERRITORY_WARNING",
                             "Paid randomized items are withheld in %s but no production-track country targeting excludes them."
                             % ", ".join(disclosure.restricted_territories),
                             LOOT_ODDS_URL, product.id)

        for build in sorted(self.config.builds.values(), key=lambda item: item.id):
            if build.release_id is not None:
                continue
            expires = _parse_dt(build.expires_at)
            if expires is None:
                continue
            hours = (expires - self._now_dt()).total_seconds() / 3600.0
            if hours < 0:
                emit(violations, "BUILD_EXPIRED", "Build %s expired at %s and can no longer be attached." % (build.id, build.expires_at),
                     STATUS_URL, build.id)
            elif hours <= horizon:
                emit(warnings, "BUILD_EXPIRING", "Build %s expires at %s." % (build.id, build.expires_at), STATUS_URL, build.id)

        for release in scope_releases:
            game = self.config.games.get(release.game_id)
            if release.play.play_edit_id:
                edit = self.config.play_edits.get(release.play.play_edit_id)
                if edit is not None and not edit.committed and edit.pending_changes:
                    hours = self._hours_to(_iso(_parse_dt(edit.opened_at) + timedelta(minutes=windows.play_edit_expiry_minutes)))
                    if hours is not None and hours <= horizon:
                        emit(warnings, "PLAY_EDIT_EXPIRING_UNCOMMITTED",
                             "Edit %s carries uncommitted track changes and expires in %.1f hours; uncommitted changes are lost when it lapses."
                             % (edit.id, hours), EDIT_URL, edit.id)
            if release.play.release_status == "inProgress":
                updated = _parse_dt(release.updated_at or release.created_at)
                if updated is not None:
                    stalled = (self._now_dt() - updated).total_seconds() / 86400.0
                    if stalled > windows.staged_rollout_step_max_days:
                        emit(warnings, "STAGED_ROLLOUT_STALLED",
                             "Release %s has held user_fraction %s on track %s for %.1f days; staged rollouts do not advance automatically."
                             % (release.id, release.play.user_fraction, release.play.track, stalled),
                             STAGED_URL, release.id)
            elif release.play.release_status == "halted":
                emit(warnings, "STAGED_ROLLOUT_HALTED_AWAITING_DECISION",
                     "Release %s is halted; the rollout is not being served to new users and needs a resume or complete decision."
                     % release.id, STAGED_URL, release.id)
            if release.play.release_status == "completed" and release.app_store.app_version_state == "READY_FOR_DISTRIBUTION":
                if release.version_string != (game.current_version_string if game is not None else release.version_string) \
                        and release.state == "released":
                    emit(warnings, "PLAY_VERSION_STRING_MISMATCH",
                         "Play serves %s while the game's live version string is %s."
                         % (release.version_string, game.current_version_string if game is not None else ""),
                         STATUS_URL, release.id)
            version = self.config.store_versions.get(release.app_store.store_version_id) if release.app_store.store_version_id else None
            if version is not None and version.version_string != release.version_string:
                emit(violations, "STORE_VERSION_STRING_MISMATCH",
                     "App Store version %s serves %s while the train ships %s."
                     % (version.id, version.version_string, release.version_string),
                     STATUS_URL, version.id)
            for submission in self.config.review_submissions.values():
                if version is None or submission.store_version_id != version.id:
                    continue
                if submission.rejection_reasons and submission.state in ("UNRESOLVED_ISSUES", "REJECTED"):
                    emit(violations, "REJECTION_UNRESOLVED",
                         "Submission %s carries unresolved rejection reasons (%s)."
                         % (submission.id, ", ".join(reason.code for reason in submission.rejection_reasons)),
                         STATUS_URL, submission.id)
                for message in submission.messages:
                    if message.sender != "APPLE" or message.resolved:
                        continue
                    created = _parse_dt(message.created_date)
                    if created is None:
                        continue
                    hours = ((created + timedelta(hours=windows.review_reply_window_hours)) - self._now_dt()).total_seconds() / 3600.0
                    if hours < 0:
                        emit(violations, "REVIEW_MESSAGE_UNANSWERED",
                             "App Review message %s was created at %s and has been unresolved past the %d-hour reply window."
                             % (message.id, message.created_date, windows.review_reply_window_hours),
                             REVIEW_REPLY_URL, message.id)
            phased = release.app_store.phased_release
            if phased is not None:
                if phased.phased_release_state == "PAUSED" and phased.current_day_number < 7:
                    emit(warnings, "PHASED_RELEASE_PAUSED_BUDGET_EXCEEDED",
                         "Phased release %s has accumulated total_pause_duration of %d days; current_day_number is %d of 7 and the remaining percentage ladder has not run."
                         % (phased.id, phased.total_pause_duration, phased.current_day_number),
                         PHASED_URL, phased.id)
                if phased.phased_release_state in ("ACTIVE", "PAUSED") and phased.start_date:
                    started = _parse_dt(phased.start_date)
                    if started is not None:
                        elapsed = (self._now_dt() - started).days + 1
                        if elapsed > phased.current_day_number:
                            emit(warnings, "PHASED_RELEASE_DAY_BEHIND",
                                 "Phased release %s is on day %d but %d days have elapsed since %s."
                                 % (phased.id, phased.current_day_number, elapsed, phased.start_date),
                                 PHASED_URL, phased.id)
        for release in scope_releases:
            game = self.config.games.get(release.game_id)
            if game is None:
                continue
            if release.app_store.phased_release is not None:
                others = [other for other in self.config.releases.values()
                          if other.game_id == game.id and other.id != release.id and other.state == "released"]
                if not others:
                    emit(violations, "PHASED_RELEASE_FIRST_VERSION_NOT_ALLOWED",
                         "A phased release exists for %s although it is the first version of the app." % release.id,
                         PHASED_URL, release.app_store.phased_release.id)

        return {
            "as_of": profile.today,
            "scope": {
                "release_id": release_id,
                "game_id": scope_releases[0].game_id if release_id is not None and scope_releases else None,
            },
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = LiveServiceGameReleaseDesk
