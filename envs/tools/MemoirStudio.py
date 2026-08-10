"""Memoir Studio — a voice-to-draft memoir workspace.

Faithfully reproduces the OpenAI Audio transcriptions endpoint
(POST /v1/audio/transcriptions) for voice dictation and the Notion API
(pages, data sources, and blocks) for chapter organization. The canonical
flow: transcribe a dictation, create or select a Chapter page, append the
transcription paragraphs as Note blocks, then set the Chapter Status to
Draft.
"""

import json
import math
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (OpenAI Audio API + Notion API)
# ---------------------------------------------------------------------------

SUPPORTED_AUDIO_FORMATS = ["flac", "mp3", "mp4", "mpeg", "mpga", "m4a", "ogg", "wav", "webm"]
TRANSCRIPTION_MODELS = [
    "whisper-1",
    "gpt-transcribe",
    "gpt-4o-transcribe",
    "gpt-4o-mini-transcribe",
    "gpt-4o-mini-transcribe-2025-12-15",
    "gpt-4o-transcribe-diarize",
]
GPT4O_JSON_ONLY_MODELS = {"gpt-4o-transcribe", "gpt-4o-mini-transcribe", "gpt-4o-mini-transcribe-2025-12-15"}
GPT4O_FAMILY_MODELS = GPT4O_JSON_ONLY_MODELS | {"gpt-4o-transcribe-diarize"}
RESPONSE_FORMATS = ["json", "text", "srt", "verbose_json", "vtt", "diarized_json"]
CHAPTER_STATUSES = ["Idea", "Outline", "Draft", "Revised", "Final"]
STATUS_COLORS = {"Idea": "gray", "Outline": "blue", "Draft": "yellow", "Revised": "green", "Final": "red"}
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024
WHISPER_PROMPT_TOKEN_LIMIT = 224
MAX_CHILDREN = 100
MAX_RICH_TEXT_LENGTH = 2000

BLOCK_TYPES = [
    "paragraph", "heading_1", "heading_2", "heading_3", "heading_4",
    "bulleted_list_item", "numbered_list_item", "to_do", "quote", "callout",
    "toggle", "divider", "audio", "image", "child_page", "table",
]
TEXT_BLOCK_TYPES = [
    "paragraph", "heading_1", "heading_2", "heading_3", "heading_4",
    "bulleted_list_item", "numbered_list_item", "quote", "toggle",
]
COLORS = [
    "default", "gray", "brown", "orange", "yellow", "green", "blue", "purple",
    "pink", "red", "gray_background", "brown_background", "orange_background",
    "yellow_background", "green_background", "blue_background", "purple_background",
    "pink_background", "red_background",
]

# ISO-639-1 language codes accepted by the transcriptions endpoint.
ISO_639_1_CODES = [
    "aa", "ab", "ae", "af", "ak", "am", "an", "ar", "as", "av", "ay", "az",
    "ba", "be", "bg", "bh", "bi", "bm", "bn", "bo", "br", "bs", "ca", "ce",
    "ch", "co", "cr", "cs", "cu", "cv", "cy", "da", "de", "dv", "dz", "ee",
    "el", "en", "eo", "es", "et", "eu", "fa", "ff", "fi", "fj", "fo", "fr",
    "fy", "ga", "gd", "gl", "gn", "gu", "gv", "ha", "he", "hi", "ho", "hr",
    "ht", "hu", "hy", "hz", "ia", "id", "ie", "ig", "ii", "ik", "io", "is",
    "it", "iu", "ja", "jv", "ka", "kg", "ki", "kj", "kk", "kl", "km", "kn",
    "ko", "kr", "ks", "ku", "kv", "kw", "ky", "la", "lb", "lg", "li", "ln",
    "lo", "lt", "lu", "lv", "mg", "mh", "mi", "mk", "ml", "mn", "mr", "ms",
    "mt", "my", "na", "nb", "nd", "ne", "ng", "nl", "nn", "no", "nr", "nv",
    "ny", "oc", "oj", "om", "or", "os", "pa", "pi", "pl", "ps", "pt", "qu",
    "rm", "rn", "ro", "ru", "rw", "sa", "sc", "sd", "se", "sg", "si", "sk",
    "sl", "sm", "sn", "so", "sq", "sr", "ss", "st", "su", "sv", "sw", "ta",
    "te", "tg", "th", "ti", "tk", "tl", "tn", "to", "tr", "ts", "tt", "tw",
    "ty", "ug", "uk", "ur", "uz", "ve", "vi", "vo", "wa", "wo", "xh", "yi",
    "yo", "za", "zh", "zu",
]

STARTER_DATABASE_ID = "a1a2a3a4-b1b2-4c1c-8d1d-e1e2e3e4e5e6"
STARTER_DATA_SOURCE_ID = "c174b72c-d782-432f-8dc0-b647e1c96df6"
STARTER_USER_ID = "45ee8d13-687b-47ce-a5ca-6e2e45548c4b"

# (chapter id, title, status, event date)
STARTER_CHAPTERS = [
    ("11111111-1111-4111-8111-111111111111", "The Store on Main Street", "Outline", "1958-04-12"),
    ("22222222-2222-4222-8222-222222222222", "Saturday Morning at Cheng Hardware", "Idea", None),
    ("3c90c3cc-0d44-4b50-8888-8dd25736052a", "The 1960 Flood", "Draft", "1960-06-14"),
    ("44444444-4444-4444-8444-444444444444", "Sandbags at Dawn", "Outline", "1960-06-14"),
    ("55555555-5555-4555-8555-555555555555", "The Water Came Through the Cracks", "Idea", "1960-06-15"),
    ("66666666-6666-4666-8666-666666666666", "Mud and Oil", "Idea", "1960-06-16"),
    ("77777777-7777-4777-8777-777777777777", "Rebuilding the Shelves", "Outline", "1960-07-02"),
    ("88888888-8888-4888-8888-888888888888", "What We Saved", "Idea", None),
    ("99999999-9999-4999-8999-999999999999", "The Bell Over the Door", "Idea", None),
    ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "After the Waters Receded", "Outline", "1960-08-20"),
    ("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "My Father's Ledger", "Idea", None),
    ("cccccccc-cccc-4ccc-8ccc-cccccccccccc", "The Store That Never Closed", "Idea", None),
]


def _slugify(title: str) -> str:
    """Turn a page title into a URL slug (deterministic)."""
    return re.sub(r"[^a-zA-Z0-9]+", "-", title.lower()).strip("-")


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------


class AudioFile(BaseModel):
    """The binary audio file object uploaded to the transcriptions endpoint."""
    file: str = Field(..., description="The audio file object (uploaded file reference) to transcribe; must be one of flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm and ≤ 25 MB.")


class TranscriptionWord(BaseModel):
    """A transcribed word with timestamps."""
    word: str = Field(default="", description="The transcribed word.")
    start: float = Field(default=0.0, ge=0, description="Start time of the word in seconds.")
    end: float = Field(default=0.0, ge=0, description="End time of the word in seconds.")


class TranscriptionSegment(BaseModel):
    """A transcribed segment with timing and confidence metadata."""
    id: int = Field(default=0, ge=0, description="Segment index.")
    seek: int = Field(default=0, ge=0, description="Seek position of the segment.")
    start: float = Field(default=0.0, ge=0, description="Start time of the segment in seconds.")
    end: float = Field(default=0.0, ge=0, description="End time of the segment in seconds.")
    text: str = Field(default="", description="Transcribed text of the segment.")
    tokens: List[int] = Field(default_factory=list, description="Token ids for the segment.")
    temperature: float = Field(default=0.0, ge=0, le=1, description="Sampling temperature.")
    avg_logprob: float = Field(default=0.0, description="Average log probability.")
    compression_ratio: float = Field(default=1.0, description="Compression ratio.")
    no_speech_prob: float = Field(default=0.0, description="Probability of no speech.")


class InputTokenDetails(BaseModel):
    """Token accounting detail for audio transcription usage."""
    audio_tokens: int = Field(default=0, ge=0, description="Audio tokens consumed.")
    text_tokens: int = Field(default=0, ge=0, description="Text tokens consumed.")


class Usage(BaseModel):
    """Usage accounting for a transcription (tokens or duration)."""
    type: str = Field(default="tokens", description="Usage type: tokens or duration.")
    input_tokens: Optional[int] = Field(default=None, ge=0, description="Input tokens (tokens usage).")
    input_token_details: Optional[InputTokenDetails] = Field(default=None, description="Input token detail.")
    output_tokens: Optional[int] = Field(default=None, ge=0, description="Output tokens (tokens usage).")
    total_tokens: Optional[int] = Field(default=None, ge=0, description="Total tokens (tokens usage).")
    seconds: Optional[float] = Field(default=None, ge=0, description="Duration in seconds (duration usage).")


class Transcription(BaseModel):
    """The result object returned by the transcriptions endpoint."""
    text: str = Field(default="", description="The transcribed text; present in every response format.")
    language: Optional[str] = Field(default=None, description="Language of the input audio; present only in verbose_json.")
    duration: Optional[float] = Field(default=None, ge=0, description="Duration of the input audio in seconds; present only in verbose_json.")
    segments: List[TranscriptionSegment] = Field(default_factory=list, description="Segments of the transcribed text.")
    words: List[TranscriptionWord] = Field(default_factory=list, description="Extracted words with timestamps.")
    usage: Optional[Usage] = Field(default=None, description="Usage accounting.")


class RichTextLink(BaseModel):
    """A hyperlink attached to a rich text object."""
    url: str = Field(default="", description="The link URL (≤ 2000 characters).")


class RichTextContent(BaseModel):
    """The text payload of a rich text object."""
    content: str = Field(default="", max_length=MAX_RICH_TEXT_LENGTH, description="Plain text content (≤ 2000 characters).")
    link: Optional[RichTextLink] = Field(default=None, description="Optional hyperlink object.")


class Annotations(BaseModel):
    """Style annotations for a rich text object."""
    bold: bool = Field(default=False, description="Bold style.")
    italic: bool = Field(default=False, description="Italic style.")
    strikethrough: bool = Field(default=False, description="Strikethrough style.")
    underline: bool = Field(default=False, description="Underline style.")
    code: bool = Field(default=False, description="Inline code style.")
    color: str = Field(default="default", description="Color enum value.")


class RichTextObject(BaseModel):
    """A Notion rich text object (text, mention, or equation)."""
    type: str = Field(default="text", description="Rich text kind: text, mention, or equation.")
    text: RichTextContent = Field(default_factory=RichTextContent, description="Object holding content and link.")
    annotations: Annotations = Field(default_factory=Annotations, description="Style annotations.")
    plain_text: str = Field(default="", description="Read-only unformatted text convenience field.")
    href: Optional[str] = Field(default=None, description="Read-only link URL or null.")


class UserRef(BaseModel):
    """A partial user object referenced by Notion objects."""
    object: str = Field(default="user", description="Object type discriminator.")
    id: str = Field(default=STARTER_USER_ID, description="User UUID.")


class ExternalRef(BaseModel):
    """An external file reference for audio/image blocks."""
    url: str = Field(default="", description="External URL.")


class FileRef(BaseModel):
    """An uploaded file reference for audio/image blocks."""
    url: str = Field(default="", description="File URL.")
    expiry_time: Optional[str] = Field(default=None, description="Optional expiry timestamp.")


class Icon(BaseModel):
    """A page icon or cover object."""
    type: str = Field(default="emoji", description="Icon type: emoji, external, or file.")
    emoji: Optional[str] = Field(default=None, description="Emoji character when type is emoji.")
    external: Optional[ExternalRef] = Field(default=None, description="External reference when type is external.")
    file: Optional[FileRef] = Field(default=None, description="File reference when type is file.")


class ParentRef(BaseModel):
    """A Notion parent reference (data_source_id, database_id, page_id, block_id, or workspace)."""
    type: str = Field(default="page_id", description="Parent type.")
    page_id: Optional[str] = Field(default=None, description="Parent page UUID when type is page_id.")
    block_id: Optional[str] = Field(default=None, description="Parent block UUID when type is block_id.")
    database_id: Optional[str] = Field(default=None, description="Parent database UUID when type is database_id.")
    data_source_id: Optional[str] = Field(default=None, description="Parent data source UUID when type is data_source_id.")
    workspace: Optional[bool] = Field(default=None, description="True when type is workspace.")


class SelectOption(BaseModel):
    """A Notion select property option."""
    id: str = Field(default="", description="Select option id.")
    name: str = Field(default="", description="Select option name.")
    color: str = Field(default="default", description="Select option color.")


class DateValue(BaseModel):
    """A Notion date property value."""
    start: Optional[str] = Field(default=None, description="Start date (ISO 8601).")
    end: Optional[str] = Field(default=None, description="End date or null.")
    time_zone: Optional[str] = Field(default=None, description="Time zone or null.")


class PropertyValue(BaseModel):
    """A single Notion page property value (superset of the Chapters schema)."""
    id: str = Field(default="", description="Property id.")
    type: str = Field(default="", description="Property type.")
    title: List[RichTextObject] = Field(default_factory=list, description="Title rich text (title property).")
    select: Optional[SelectOption] = Field(default=None, description="Selected option (select property).")
    date: Optional[DateValue] = Field(default=None, description="Date value (date property).")
    rich_text: List[RichTextObject] = Field(default_factory=list, description="Rich text value (rich_text property).")


class DataSource(BaseModel):
    """A child data source of a Notion database."""
    id: str = Field(..., description="Data source UUID.")
    name: str = Field(default="", description="Data source name.")


class ChaptersDatabase(BaseModel):
    """The Chapters Notion database holding the memoir chapters data source."""
    object: str = Field(default="database", description="Object type discriminator.")
    id: str = Field(default=STARTER_DATABASE_ID, description="Database UUID.")
    data_sources: List[DataSource] = Field(
        default_factory=lambda: [DataSource(id=STARTER_DATA_SOURCE_ID, name="Chapters")],
        description="Child data sources; pages are created under a data source.",
    )
    title: List[RichTextObject] = Field(
        default_factory=lambda: [RichTextObject(text=RichTextContent(content="Chapters"), plain_text="Chapters")],
        description="Database name as an array of rich text.",
    )
    description: List[RichTextObject] = Field(default_factory=list, description="Database description as rich text.")
    parent: Optional[ParentRef] = Field(default=None, description="The database's parent.")
    created_time: str = Field(default="2025-10-01T00:00:00Z", description="ISO 8601 UTC creation timestamp.")
    last_edited_time: str = Field(default="2025-10-01T00:00:00Z", description="ISO 8601 UTC last-edited timestamp.")
    created_by: UserRef = Field(default_factory=UserRef, description="Creator user.")
    last_edited_by: UserRef = Field(default_factory=UserRef, description="Last editor user.")
    in_trash: bool = Field(default=False, description="Trash state flag.")
    is_inline: bool = Field(default=True, description="Whether the database is displayed inline.")
    url: str = Field(
        default=f"https://www.notion.so/Chapters-{STARTER_DATABASE_ID.replace('-', '')}",
        description="Database URL.",
    )
    public_url: Optional[str] = Field(default=None, description="Public URL or null.")


class Chapter(BaseModel):
    """A Chapter page in the Chapters data source (a Notion page object)."""
    object: str = Field(default="page", description="Object type discriminator.")
    id: str = Field(..., description="Page UUID, assigned at creation and never changed.")
    parent: ParentRef = Field(..., description="Where the page lives; cannot be changed after creation.")
    properties: Dict[str, PropertyValue] = Field(default_factory=dict, description="Page properties matching the Chapters schema.")
    created_time: str = Field(default="", description="ISO 8601 UTC creation timestamp.")
    last_edited_time: str = Field(default="", description="ISO 8601 UTC timestamp bumped on every update.")
    created_by: UserRef = Field(default_factory=UserRef, description="Creator user.")
    last_edited_by: UserRef = Field(default_factory=UserRef, description="Last editor user.")
    in_trash: bool = Field(default=False, description="Trash state flag.")
    is_archived: bool = Field(default=False, description="Archive state flag.")
    is_locked: bool = Field(default=False, description="Lock state flag.")
    url: str = Field(default="", description="Page URL.")
    public_url: Optional[str] = Field(default=None, description="Public URL or null unless published.")
    icon: Optional[Icon] = Field(default=None, description="Optional page icon.")
    cover: Optional[Icon] = Field(default=None, description="Optional page cover.")


class BlockTypeValue(BaseModel):
    """Type-specific content of a Note block (superset of supported block types)."""
    rich_text: List[RichTextObject] = Field(default_factory=list, description="Rich text content.")
    color: str = Field(default="default", description="Block color enum.")
    caption: List[RichTextObject] = Field(default_factory=list, description="Caption for audio/image blocks.")
    checked: bool = Field(default=False, description="Checked state for to_do blocks.")
    title: str = Field(default="", description="Title for child_page blocks.")
    table_width: int = Field(default=2, ge=1, description="Table width for table blocks.")
    has_column_header: bool = Field(default=False, description="Column header flag for table blocks.")
    has_row_header: bool = Field(default=False, description="Row header flag for table blocks.")
    icon: Optional[Icon] = Field(default=None, description="Icon for callout blocks.")
    external: Optional[ExternalRef] = Field(default=None, description="External reference for audio/image blocks.")
    file: Optional[FileRef] = Field(default=None, description="File reference for audio/image blocks.")


class Note(BaseModel):
    """A Note block under a Chapter page (a Notion block object)."""
    object: str = Field(default="block", description="Object type discriminator.")
    id: str = Field(..., description="Block UUID, assigned at creation and never changed.")
    type: str = Field(..., description="Block type (paragraph, heading_1..4, lists, to_do, quote, callout, toggle, divider, audio, image, child_page, table).")
    parent: ParentRef = Field(default_factory=ParentRef, description="Parent object (page_id or block_id).")
    created_time: str = Field(default="", description="ISO 8601 UTC creation timestamp.")
    last_edited_time: str = Field(default="", description="ISO 8601 UTC timestamp bumped on every update.")
    created_by: UserRef = Field(default_factory=UserRef, description="Creator user.")
    last_edited_by: UserRef = Field(default_factory=UserRef, description="Last editor user.")
    has_children: bool = Field(default=False, description="Whether the block nests children.")
    in_trash: bool = Field(default=False, description="Trash state flag.")
    content: BlockTypeValue = Field(default_factory=BlockTypeValue, description="Type-specific content.")


class StoredAudioFile(BaseModel):
    """An audio file stored in the environment's file store (uploaded to the transcriptions endpoint)."""
    name: str = Field(..., description="File reference name.")
    format: str = Field(..., description="Audio format extension (one of the supported formats).")
    size_bytes: int = Field(default=0, ge=0, description="File size in bytes (≤ 25 MB).")
    duration_seconds: float = Field(default=0.0, ge=0, description="Duration of the audio in seconds.")
    language: str = Field(default="english", description="Language of the audio.")
    text: str = Field(default="", description="Canonical transcript text for the file.")
    speaker_plan: List[int] = Field(default_factory=list, description="Per-sentence speaker identities for diarization.")


# ---------------------------------------------------------------------------
# Starter state factories
# ---------------------------------------------------------------------------


def _default_files() -> Dict[str, StoredAudioFile]:
    """The starter audio file store for the transcriptions endpoint."""
    return {
        "flood_dictation.wav": StoredAudioFile(
            name="flood_dictation.wav",
            format="wav",
            size_bytes=6_000_000,
            duration_seconds=312.4,
            language="english",
            text=(
                "It was the morning of June fourteenth, nineteen sixty, when the rain finally stopped. "
                "The gauge on the wall of Cheng Hardware read forty-one inches for the month. "
                "My father stood at the window, watching the water climb over the culvert on Main Street. "
                "He handed me a sandbag and said, Ching, we stack them high as we can. "
                "By noon the water crept through the cracks in the floor, carrying mud and oil into the aisles. "
                "We moved the kerosene lamps and the fuse boxes up to the second shelf. "
                "The ledger books went onto the highest shelf, above the awnings and the hay bales we had dragged in from the county road. "
                "The sump pump coughed and died just after three o'clock. "
                "I remember the smell of wet wood and the way the bell over the door never rang, because nobody came to buy anything that day."
            ),
            speaker_plan=[0, 1, 0, 1, 0, 0, 1, 0, 1],
        ),
        "store_opening.mp3": StoredAudioFile(
            name="store_opening.mp3",
            format="mp3",
            size_bytes=2_400_000,
            duration_seconds=148.2,
            language="english",
            text=(
                "The store on Main Street opened in April of nineteen fifty-eight. "
                "My father had saved for years to buy the building from the widow Chen. "
                "The first customer was Alvarez, who came in for a bag of nails. "
                "She paid in cash and asked if we would stay open late on Saturdays. "
                "My father said yes, and we have kept that promise ever since. "
                "The bell over the door was his idea, so we would always hear when someone needed help."
            ),
            speaker_plan=[0, 0, 0, 0, 0, 0],
        ),
        "sandbags_dawn.m4a": StoredAudioFile(
            name="sandbags_dawn.m4a",
            format="m4a",
            size_bytes=3_100_000,
            duration_seconds=201.5,
            language="english",
            text=(
                "At dawn on the fourteenth, the county road was already under water. "
                "We loaded sandbags into the back of Pa's truck before the sun came up. "
                "Neighbors came from the hardware store to help us stack them against the door. "
                "The water rose a foot by midmorning, then two feet by noon. "
                "We worked in shifts, filling bags with the wet sand from the levee. "
                "By nightfall we had built a wall three bags high around the whole store."
            ),
            speaker_plan=[0, 1, 0, 1, 0, 1],
        ),
        "father_ledger.ogg": StoredAudioFile(
            name="father_ledger.ogg",
            format="ogg",
            size_bytes=1_800_000,
            duration_seconds=96.7,
            language="english",
            text=(
                "My father kept a ledger in the drawer under the cash register. "
                "Every sale went into it, every debt, every handshake that sealed a deal. "
                "After the flood, the pages were swollen and the ink had run. "
                "We dried them one by one on the counter, weights on the corners. "
                "He said the numbers mattered less than the names next to them. "
                "That ledger is the reason the store never closed."
            ),
            speaker_plan=[0, 0, 0, 0, 1, 0],
        ),
        "bell_over_door.webm": StoredAudioFile(
            name="bell_over_door.webm",
            format="webm",
            size_bytes=1_200_000,
            duration_seconds=73.9,
            language="english",
            text=(
                "The bell over the door was brass, the size of my fist. "
                "It rang every time a customer came in, and my father never tired of the sound. "
                "During the flood, the water reached the bottom hinge of the door. "
                "I climbed up and took the bell down, wrapped it in oilcloth, and put it in my pocket. "
                "We hung it back up the week we reopened. "
                "It still rings today."
            ),
            speaker_plan=[0, 0, 0, 1, 0, 0],
        ),
    }


def _default_chapters() -> Dict[str, Chapter]:
    """The 12 starter Chapter pages from Reference Data E."""
    chapters: Dict[str, Chapter] = {}
    base = datetime.strptime("2025-10-01T00:00:00Z", "%Y-%m-%dT%H:%M:%SZ")
    for i, (cid, title, status, event_date) in enumerate(STARTER_CHAPTERS):
        created = (base + timedelta(days=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        properties = {
            "Chapter Title": PropertyValue(
                id="title",
                type="title",
                title=[RichTextObject(type="text", text=RichTextContent(content=title), plain_text=title)],
            ),
            "Status": PropertyValue(
                id="st",
                type="select",
                select=SelectOption(name=status, color=STATUS_COLORS.get(status, "default")),
            ),
            "Event Date": PropertyValue(
                id="dt",
                type="date",
                date=DateValue(start=event_date) if event_date else None,
            ),
            "People": PropertyValue(id="pp", type="rich_text", rich_text=[]),
            "Notes": PropertyValue(id="nt", type="rich_text", rich_text=[]),
        }
        slug = _slugify(title)
        url = f"https://www.notion.so/{slug}-{cid.replace('-', '')}"
        chapters[cid] = Chapter(
            id=cid,
            parent=ParentRef(type="data_source_id", data_source_id=STARTER_DATA_SOURCE_ID),
            properties=properties,
            created_time=created,
            last_edited_time=created,
            created_by=UserRef(),
            last_edited_by=UserRef(),
            in_trash=False,
            is_archived=False,
            is_locked=False,
            url=url,
            public_url=None,
            icon=None,
            cover=None,
        )
    return chapters


def _default_children_map() -> Dict[str, List[str]]:
    """Empty ordered child lists for every starter chapter page."""
    return {cid: [] for cid, _, _, _ in STARTER_CHAPTERS}


class MemoirStudioScenario(BaseModel):
    """Top-level scenario model holding the full Memoir Studio state."""
    current_time: str = Field(default="2025-11-07T05:31:56Z", description="Current time as an ISO-8601 UTC string; advances only when a tool mutates state.")
    user: UserRef = Field(default_factory=UserRef, description="Workspace user acting on the API.")
    id_counter: int = Field(default=1, ge=0, description="Counter for generating deterministic fresh IDs.")
    files: Dict[str, StoredAudioFile] = Field(default_factory=_default_files, description="Audio files available to the transcriptions endpoint.")
    database: ChaptersDatabase = Field(default_factory=ChaptersDatabase, description="The Chapters Notion database and data source.")
    chapters: Dict[str, Chapter] = Field(default_factory=_default_chapters, description="Chapter pages keyed by page id.")
    blocks: Dict[str, Note] = Field(default_factory=dict, description="Note blocks keyed by block id.")
    children_map: Dict[str, List[str]] = Field(default_factory=_default_children_map, description="Ordered child ids for each page/block.")


DATABASE_SCHEMA = [
    AudioFile,
    TranscriptionWord,
    TranscriptionSegment,
    InputTokenDetails,
    Usage,
    Transcription,
    RichTextLink,
    RichTextContent,
    Annotations,
    RichTextObject,
    UserRef,
    ExternalRef,
    FileRef,
    Icon,
    ParentRef,
    SelectOption,
    DateValue,
    PropertyValue,
    DataSource,
    ChaptersDatabase,
    Chapter,
    BlockTypeValue,
    Note,
    StoredAudioFile,
    MemoirStudioScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class MemoirStudio:
    """A voice-to-draft memoir workspace (OpenAI Audio API + Notion API)."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MemoirStudioScenario(**config)

    # -- small deterministic helpers ---------------------------------------

    def _uuid_from_counter(self, n: int) -> str:
        """Build a deterministic UUID-shaped string from a counter."""
        hex_str = f"{n:032x}"[-32:]
        return f"{hex_str[0:8]}-{hex_str[8:12]}-{hex_str[12:16]}-{hex_str[16:20]}-{hex_str[20:32]}"

    def _time_after(self, time_str: str, seconds: int = 1) -> str:
        """Return the ISO-8601 UTC string `seconds` after the given time (pure)."""
        dt = datetime.strptime(time_str, "%Y-%m-%dT%H:%M:%SZ") + timedelta(seconds=seconds)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _data_source_exists(self, data_source_id: str) -> bool:
        return any(ds.id == data_source_id for ds in self.config.database.data_sources)

    def _resolve_target(self, block_id: str) -> Optional[object]:
        """Resolve a page/block id to an accessible object, or None."""
        if block_id in self.config.chapters:
            ch = self.config.chapters[block_id]
            if ch.in_trash or ch.is_archived:
                return None
            return ch
        if block_id in self.config.blocks:
            nb = self.config.blocks[block_id]
            if nb.in_trash:
                return None
            return nb
        return None

    # -- error helpers ------------------------------------------------------

    def _openai_error(self, message: str, etype: str = "invalid_request_error", param: Optional[str] = None, code: Optional[str] = None) -> dict:
        """Build the OpenAI error object shape."""
        return {"error": {"message": message, "type": etype, "param": param, "code": code}}

    def _notion_error(self, message: str, status: int = 400, code: str = "validation_error", additional_data: Optional[dict] = None) -> dict:
        """Build the Notion error object shape."""
        return {"object": "error", "message": message, "status": status, "code": code, "additional_data": additional_data or {}}

    def _validation_error(self, message: str) -> dict:
        return self._notion_error(f"body failed validation. {message}", status=400, code="validation_error")

    # -- serialization helpers ---------------------------------------------

    def _serialize_parent(self, parent: ParentRef) -> dict:
        d: dict = {"type": parent.type}
        if parent.type == "page_id":
            d["page_id"] = parent.page_id
        elif parent.type == "block_id":
            d["block_id"] = parent.block_id
        elif parent.type == "database_id":
            d["database_id"] = parent.database_id
        elif parent.type == "data_source_id":
            d["data_source_id"] = parent.data_source_id
        elif parent.type == "workspace":
            d["workspace"] = True
        return d

    def _serialize_rich_text(self, rt: RichTextObject) -> dict:
        link = rt.text.link
        return {
            "type": rt.type,
            "text": {"content": rt.text.content, "link": {"url": link.url} if link else None},
            "annotations": rt.annotations.model_dump(),
            "plain_text": rt.plain_text,
            "href": rt.href,
        }

    def _serialize_property(self, pv: PropertyValue) -> dict:
        d: dict = {"id": pv.id, "type": pv.type}
        if pv.type == "title":
            d["title"] = [self._serialize_rich_text(rt) for rt in pv.title]
        elif pv.type == "select":
            d["select"] = pv.select.model_dump() if pv.select else None
        elif pv.type == "date":
            d["date"] = pv.date.model_dump() if pv.date else None
        elif pv.type == "rich_text":
            d["rich_text"] = [self._serialize_rich_text(rt) for rt in pv.rich_text]
        return d

    def _serialize_icon(self, icon: Optional[Icon]) -> Optional[dict]:
        if icon is None:
            return None
        d: dict = {"type": icon.type}
        if icon.type == "emoji":
            d["emoji"] = icon.emoji
        elif icon.type == "external":
            d["external"] = icon.external.model_dump() if icon.external else None
        elif icon.type == "file":
            d["file"] = icon.file.model_dump() if icon.file else None
        return d

    def _serialize_chapter(self, chapter: Chapter, properties_subset: Optional[List[str]] = None) -> dict:
        props = chapter.properties
        if properties_subset:
            props = {k: v for k, v in props.items() if k in properties_subset}
        return {
            "object": chapter.object,
            "id": chapter.id,
            "created_time": chapter.created_time,
            "last_edited_time": chapter.last_edited_time,
            "in_trash": chapter.in_trash,
            "is_archived": chapter.is_archived,
            "is_locked": chapter.is_locked,
            "url": chapter.url,
            "public_url": chapter.public_url,
            "parent": self._serialize_parent(chapter.parent),
            "properties": {name: self._serialize_property(pv) for name, pv in props.items()},
            "icon": self._serialize_icon(chapter.icon),
            "cover": self._serialize_icon(chapter.cover),
            "created_by": chapter.created_by.model_dump(),
            "last_edited_by": chapter.last_edited_by.model_dump(),
        }

    def _serialize_block(self, note: Note) -> dict:
        d: dict = {
            "object": "block",
            "id": note.id,
            "type": note.type,
            "parent": self._serialize_parent(note.parent),
            "created_time": note.created_time,
            "last_edited_time": note.last_edited_time,
            "has_children": note.has_children,
            "in_trash": note.in_trash,
            "created_by": note.created_by.model_dump(),
            "last_edited_by": note.last_edited_by.model_dump(),
        }
        d[note.type] = self._serialize_block_content(note)
        return d

    def _serialize_block_content(self, note: Note) -> dict:
        c = note.content
        t = note.type
        if t == "divider":
            return {}
        if t == "to_do":
            return {"rich_text": [self._serialize_rich_text(rt) for rt in c.rich_text], "checked": c.checked, "color": c.color}
        if t == "callout":
            return {"rich_text": [self._serialize_rich_text(rt) for rt in c.rich_text], "icon": self._serialize_icon(c.icon), "color": c.color}
        if t in ("audio", "image"):
            d: dict = {"caption": [self._serialize_rich_text(rt) for rt in c.caption]}
            if c.external:
                d["external"] = c.external.model_dump()
            if c.file:
                d["file"] = c.file.model_dump()
            return d
        if t == "child_page":
            return {"title": c.title}
        if t == "table":
            return {"table_width": c.table_width, "has_column_header": c.has_column_header, "has_row_header": c.has_row_header}
        return {"rich_text": [self._serialize_rich_text(rt) for rt in c.rich_text], "color": c.color}

    # -- parsing helpers ----------------------------------------------------

    def _parse_rich_text(self, rt_in) -> RichTextObject:
        if not isinstance(rt_in, dict):
            raise ValueError("rich text should be an object.")
        rt_type = rt_in.get("type", "text")
        if rt_type not in ("text", "mention", "equation"):
            raise ValueError("rich text type should be text, mention, or equation.")
        text_obj = rt_in.get("text")
        content = text_obj.get("content", "") if isinstance(text_obj, dict) else ""
        if len(content) > MAX_RICH_TEXT_LENGTH:
            raise ValueError("rich text content should be at most 2000 characters.")
        link = None
        link_in = text_obj.get("link") if isinstance(text_obj, dict) else None
        if isinstance(link_in, dict) and link_in.get("url"):
            link = RichTextLink(url=str(link_in["url"]))
            if len(link.url) > MAX_RICH_TEXT_LENGTH:
                raise ValueError("link url should be at most 2000 characters.")
        annotations_in = rt_in.get("annotations") or {}
        color = annotations_in.get("color", "default")
        if color not in COLORS:
            raise ValueError("annotation color is invalid.")
        ann = Annotations(
            bold=bool(annotations_in.get("bold", False)),
            italic=bool(annotations_in.get("italic", False)),
            strikethrough=bool(annotations_in.get("strikethrough", False)),
            underline=bool(annotations_in.get("underline", False)),
            code=bool(annotations_in.get("code", False)),
            color=color,
        )
        href = link.url if link else None
        return RichTextObject(
            type=rt_type,
            text=RichTextContent(content=content, link=link),
            annotations=ann,
            plain_text=content,
            href=href,
        )

    def _parse_properties(self, props_input) -> Dict[str, PropertyValue]:
        if not isinstance(props_input, dict):
            raise ValueError("body.properties should be an object.")
        result: Dict[str, PropertyValue] = {}
        for name, raw in props_input.items():
            if name not in ("Chapter Title", "Status", "Event Date", "People", "Notes"):
                raise ValueError(f"body.properties.{name} should be defined in the data source.")
            if not isinstance(raw, dict):
                raise ValueError(f"body.properties.{name} should be an object.")
            if name == "Chapter Title":
                title_in = raw.get("title") or []
                title = [self._parse_rich_text(rt) for rt in title_in]
                if not title:
                    raise ValueError("Chapter Title requires at least one rich text object.")
                result[name] = PropertyValue(id="title", type="title", title=title)
            elif name == "Status":
                select_in = raw.get("select")
                if select_in is None:
                    result[name] = PropertyValue(id="st", type="select", select=None)
                elif isinstance(select_in, dict):
                    sname = select_in.get("name")
                    if not sname or sname not in CHAPTER_STATUSES:
                        raise ValueError(f"Status select should be one of: {', '.join(CHAPTER_STATUSES)}.")
                    color = select_in.get("color") or STATUS_COLORS.get(sname, "default")
                    result[name] = PropertyValue(id="st", type="select", select=SelectOption(name=sname, color=color))
                else:
                    raise ValueError("Status should be an object or null.")
            elif name == "Event Date":
                date_in = raw.get("date")
                if date_in is None:
                    result[name] = PropertyValue(id="dt", type="date", date=None)
                elif isinstance(date_in, dict):
                    result[name] = PropertyValue(
                        id="dt",
                        type="date",
                        date=DateValue(
                            start=date_in.get("start"),
                            end=date_in.get("end"),
                            time_zone=date_in.get("time_zone"),
                        ),
                    )
                else:
                    raise ValueError("Event Date should be an object or null.")
            else:  # People, Notes
                rt_in = raw.get("rich_text") or []
                rich_text = [self._parse_rich_text(rt) for rt in rt_in]
                result[name] = PropertyValue(id="pp" if name == "People" else "nt", type="rich_text", rich_text=rich_text)
        return result

    def _parse_icon(self, icon_in) -> Optional[Icon]:
        if icon_in is None:
            return None
        if not isinstance(icon_in, dict):
            raise ValueError("icon should be an object.")
        itype = icon_in.get("type", "emoji")
        if itype == "emoji":
            return Icon(type="emoji", emoji=icon_in.get("emoji"))
        if itype == "external":
            ext = icon_in.get("external") or {}
            return Icon(type="external", external=ExternalRef(url=str(ext.get("url", ""))))
        if itype == "file":
            fref = icon_in.get("file") or {}
            return Icon(type="file", file=FileRef(url=str(fref.get("url", ""))))
        raise ValueError("icon type should be emoji, external, or file.")

    def _extract_block_type_and_content(self, block_in) -> tuple:
        if not isinstance(block_in, dict):
            raise ValueError("block should be an object.")
        if isinstance(block_in.get("type"), str) and block_in["type"] in BLOCK_TYPES and isinstance(block_in.get(block_in["type"]), dict):
            return block_in["type"], block_in[block_in["type"]]
        for t in BLOCK_TYPES:
            if t in block_in and isinstance(block_in[t], dict):
                return t, block_in[t]
        raise ValueError("block type is missing or unsupported.")

    def _parse_block_content(self, btype: str, content) -> BlockTypeValue:
        if not isinstance(content, dict):
            raise ValueError("block content should be an object.")
        if btype in TEXT_BLOCK_TYPES:
            rich_text = [self._parse_rich_text(rt) for rt in (content.get("rich_text") or [])]
            color = content.get("color", "default")
            if color not in COLORS:
                raise ValueError("block color is invalid.")
            return BlockTypeValue(rich_text=rich_text, color=color)
        if btype == "to_do":
            rich_text = [self._parse_rich_text(rt) for rt in (content.get("rich_text") or [])]
            color = content.get("color", "default")
            if color not in COLORS:
                raise ValueError("block color is invalid.")
            return BlockTypeValue(rich_text=rich_text, checked=bool(content.get("checked", False)), color=color)
        if btype == "callout":
            rich_text = [self._parse_rich_text(rt) for rt in (content.get("rich_text") or [])]
            color = content.get("color", "default")
            if color not in COLORS:
                raise ValueError("block color is invalid.")
            return BlockTypeValue(rich_text=rich_text, icon=self._parse_icon(content.get("icon")), color=color)
        if btype == "divider":
            return BlockTypeValue()
        if btype in ("audio", "image"):
            caption = [self._parse_rich_text(rt) for rt in (content.get("caption") or [])]
            external = None
            if isinstance(content.get("external"), dict):
                external = ExternalRef(url=str(content["external"].get("url", "")))
            fref = None
            if isinstance(content.get("file"), dict):
                fref = FileRef(url=str(content["file"].get("url", "")))
            return BlockTypeValue(caption=caption, external=external, file=fref)
        if btype == "child_page":
            return BlockTypeValue(title=content.get("title", ""))
        if btype == "table":
            return BlockTypeValue(
                table_width=int(content.get("table_width", 2)),
                has_column_header=bool(content.get("has_column_header", False)),
                has_row_header=bool(content.get("has_row_header", False)),
            )
        raise ValueError("unsupported block type.")

    def _plan_blocks(self, children_input: list, parent_id: str, parent_type: str, counter: int, timestamp: str):
        """Build Note objects and a children map WITHOUT mutating state.

        Returns (notes, local_children, top_ids, counter). Raises ValueError on
        any validation failure, leaving state untouched.
        """
        notes: Dict[str, Note] = {}
        local_children: Dict[str, List[str]] = {}
        top_ids: List[str] = []

        def walk(block_in, pid: str, ptype: str) -> str:
            nonlocal counter
            btype, content = self._extract_block_type_and_content(block_in)
            note_id = self._uuid_from_counter(counter)
            counter += 1
            child_inputs = (content.get("children") or []) if isinstance(content, dict) else []
            if len(child_inputs) > MAX_CHILDREN:
                raise ValueError(f"body.children should contain at most {MAX_CHILDREN} items.")
            child_ids: List[str] = []
            for child_in in child_inputs:
                child_ids.append(walk(child_in, note_id, "block_id"))
            local_children[note_id] = child_ids
            parent = ParentRef(type=ptype, **{ptype: pid})
            note = Note(
                id=note_id,
                type=btype,
                parent=parent,
                created_time=timestamp,
                last_edited_time=timestamp,
                has_children=bool(child_ids),
                content=self._parse_block_content(btype, content),
            )
            notes[note_id] = note
            return note_id

        for block_in in children_input:
            top_ids.append(walk(block_in, parent_id, parent_type))
        return notes, local_children, top_ids, counter

    def _commit_blocks(self, notes: Dict[str, Note], local_children: Dict[str, List[str]], parent_id: str, top_ids: List[str], mode: str = "append", position: Optional[dict] = None) -> None:
        """Commit planned blocks into state and attach them under the parent.

        All validation happens before any state mutation so a refused call
        (for example an invalid position) leaves state untouched.
        """
        if mode == "replace":
            new_children = top_ids
        else:
            current = self.config.children_map.get(parent_id, [])
            if position is None:
                new_children = current + top_ids
            elif not isinstance(position, dict):
                raise ValueError("body.position should be an object.")
            elif position.get("type") == "start":
                new_children = top_ids + current
            elif position.get("type") == "end":
                new_children = current + top_ids
            elif "after_block" in position:
                after = position.get("after_block")
                if not isinstance(after, dict) or not after.get("id"):
                    raise ValueError("body.position.after_block should define an id.")
                after_id = after["id"]
                if after_id not in current:
                    raise ValueError("body.position.after_block.id should reference a child of the target block.")
                idx = current.index(after_id)
                new_children = current[: idx + 1] + top_ids + current[idx + 1:]
            else:
                raise ValueError("body.position should define a valid insertion position.")
        self.config.blocks.update(notes)
        self.config.children_map.update(local_children)
        self.config.children_map[parent_id] = new_children

    def _bump_parent_page(self, block_id: str) -> None:
        """Bump the last_edited_time of the page ancestor of a block."""
        seen: set = set()
        current = block_id
        while current and current not in seen:
            seen.add(current)
            if current in self.config.chapters:
                self.config.chapters[current].last_edited_time = self.config.current_time
                self.config.chapters[current].last_edited_by = self.config.user
                return
            nb = self.config.blocks.get(current)
            if nb is None:
                return
            if nb.parent.type == "page_id" and nb.parent.page_id in self.config.chapters:
                self.config.chapters[nb.parent.page_id].last_edited_time = self.config.current_time
                self.config.chapters[nb.parent.page_id].last_edited_by = self.config.user
                return
            current = nb.parent.block_id if nb.parent.type == "block_id" else None

    def _delete_block_tree(self, block_id: str) -> None:
        """Recursively move a block and its descendants to trash."""
        note = self.config.blocks.get(block_id)
        if note is None:
            return
        for cid in self.config.children_map.get(block_id, []):
            self._delete_block_tree(cid)
        note.in_trash = True

    # -- transcription helpers ---------------------------------------------

    def _split_sentences(self, text: str) -> List[str]:
        parts = re.split(r"(?<=[.!?])\s+", text.strip())
        return [p.strip() for p in parts if p.strip()]

    def _build_segments(self, af: StoredAudioFile) -> List[dict]:
        sentences = self._split_sentences(af.text)
        total_chars = sum(len(s) for s in sentences)
        if total_chars == 0:
            total_chars = 1
        segments: List[dict] = []
        cursor = 0.0
        word_offset = 0
        for i, sent in enumerate(sentences):
            frac = len(sent) / total_chars
            start = cursor
            end = cursor + frac * af.duration_seconds
            cursor = end
            words = sent.split()
            tokens = list(range(word_offset, word_offset + len(words)))
            word_offset += len(words)
            segments.append({
                "id": i,
                "seek": int(start),
                "start": round(start, 6),
                "end": round(end, 6),
                "text": sent,
                "tokens": tokens,
                "temperature": 0.0,
                "avg_logprob": round(-0.05 * (i + 1), 6),
                "compression_ratio": 1.0,
                "no_speech_prob": 0.0,
            })
        return segments

    def _build_words(self, segments: List[dict]) -> List[dict]:
        words: List[dict] = []
        for seg in segments:
            ws = seg["text"].split()
            n = len(ws)
            if n == 0:
                continue
            span = seg["end"] - seg["start"]
            for i, w in enumerate(ws):
                words.append({
                    "word": w,
                    "start": round(seg["start"] + span * i / n, 6),
                    "end": round(seg["start"] + span * (i + 1) / n, 6),
                })
        return words

    def _tokens_usage(self, af: StoredAudioFile) -> dict:
        input_tokens = max(1, int(round(af.duration_seconds)))
        output_tokens = len(af.text.split())
        return {
            "type": "tokens",
            "input_tokens": input_tokens,
            "input_token_details": {"text_tokens": 0, "audio_tokens": input_tokens},
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        }

    def _format_srt_time(self, seconds: float) -> str:
        ms = int(round(seconds * 1000))
        h, rem = divmod(ms, 3600000)
        m, rem = divmod(rem, 60000)
        s, ms = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    def _format_vtt_time(self, seconds: float) -> str:
        ms = int(round(seconds * 1000))
        h, rem = divmod(ms, 3600000)
        m, rem = divmod(rem, 60000)
        s, ms = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"

    def _blocks_from_markdown(self, markdown: str) -> list:
        blocks: list = []
        for line in markdown.splitlines():
            stripped = line.rstrip()
            if not stripped.strip():
                continue
            if stripped.startswith("#### "):
                blocks.append({"heading_4": {"rich_text": [{"text": {"content": stripped[5:]}}]}})
            elif stripped.startswith("### "):
                blocks.append({"heading_3": {"rich_text": [{"text": {"content": stripped[4:]}}]}})
            elif stripped.startswith("## "):
                blocks.append({"heading_2": {"rich_text": [{"text": {"content": stripped[3:]}}]}})
            elif stripped.startswith("# "):
                blocks.append({"heading_1": {"rich_text": [{"text": {"content": stripped[2:]}}]}})
            elif stripped.startswith("- [x] "):
                blocks.append({"to_do": {"rich_text": [{"text": {"content": stripped[6:]}}], "checked": True}})
            elif stripped.startswith("- [ ] "):
                blocks.append({"to_do": {"rich_text": [{"text": {"content": stripped[6:]}}], "checked": False}})
            elif stripped.startswith("- ") or stripped.startswith("* "):
                blocks.append({"bulleted_list_item": {"rich_text": [{"text": {"content": stripped[2:]}}]}})
            elif re.match(r"^\d+\.\s+", stripped):
                blocks.append({"numbered_list_item": {"rich_text": [{"text": {"content": re.sub(r"^\d+\.\s+", "", stripped)}}]}})
            elif stripped.startswith("> "):
                blocks.append({"quote": {"rich_text": [{"text": {"content": stripped[2:]}}]}})
            else:
                blocks.append({"paragraph": {"rich_text": [{"text": {"content": stripped}}]}})
        return blocks

    # -- filter / sort / pagination ----------------------------------------

    def _property_is_empty(self, pv: Optional[PropertyValue]) -> bool:
        if pv is None:
            return True
        if pv.type == "title":
            return len(pv.title) == 0
        if pv.type == "rich_text":
            return len(pv.rich_text) == 0
        if pv.type == "select":
            return pv.select is None
        if pv.type == "date":
            return pv.date is None
        return True

    def _matches_filter(self, chapter: Chapter, filt) -> bool:
        if not isinstance(filt, dict):
            return True
        if "property" in filt:
            prop_name = filt.get("property")
            pv = chapter.properties.get(prop_name)
            if prop_name == "Status":
                condition = filt.get("select") or {}
                if "equals" in condition:
                    return pv is not None and pv.select is not None and pv.select.name == condition["equals"]
                if "does_not_equal" in condition:
                    return pv is None or pv.select is None or pv.select.name != condition["does_not_equal"]
                if "is_empty" in condition:
                    return self._property_is_empty(pv) == condition["is_empty"]
                if "is_not_empty" in condition:
                    return self._property_is_empty(pv) != condition["is_not_empty"]
            elif prop_name == "Event Date":
                condition = filt.get("date") or {}
                if "equals" in condition:
                    return pv is not None and pv.date is not None and pv.date.start == condition["equals"]
                if "before" in condition:
                    return pv is not None and pv.date is not None and pv.date.start is not None and pv.date.start < condition["before"]
                if "after" in condition:
                    return pv is not None and pv.date is not None and pv.date.start is not None and pv.date.start > condition["after"]
                if "on_or_before" in condition:
                    return pv is not None and pv.date is not None and pv.date.start is not None and pv.date.start <= condition["on_or_before"]
                if "on_or_after" in condition:
                    return pv is not None and pv.date is not None and pv.date.start is not None and pv.date.start >= condition["on_or_after"]
                if "is_empty" in condition:
                    return self._property_is_empty(pv) == condition["is_empty"]
                if "is_not_empty" in condition:
                    return self._property_is_empty(pv) != condition["is_not_empty"]
            elif prop_name == "Chapter Title":
                condition = filt.get("title") or {}
                if "equals" in condition:
                    return pv is not None and any(rt.plain_text == condition["equals"] for rt in pv.title)
                if "contains" in condition:
                    return pv is not None and any(condition["contains"] in rt.plain_text for rt in pv.title)
                if "is_empty" in condition:
                    return self._property_is_empty(pv) == condition["is_empty"]
                if "is_not_empty" in condition:
                    return self._property_is_empty(pv) != condition["is_not_empty"]
            return True
        if "and" in filt:
            return all(self._matches_filter(chapter, f) for f in filt["and"])
        if "or" in filt:
            return any(self._matches_filter(chapter, f) for f in filt["or"])
        return True

    def _sort_key(self, chapter: Chapter, sort: dict) -> Optional[str]:
        prop = sort.get("property")
        pv = chapter.properties.get(prop)
        if prop == "Event Date":
            return pv.date.start if pv and pv.date and pv.date.start else None
        if prop == "Status":
            return pv.select.name if pv and pv.select else None
        if prop == "Chapter Title":
            return pv.title[0].plain_text if pv and pv.title else None
        return None

    def _sort_chapters(self, chapters: List[Chapter], sorts: Optional[list]) -> List[Chapter]:
        if not sorts:
            return chapters
        result = list(chapters)
        for sort in reversed(sorts):
            if not isinstance(sort, dict) or "property" not in sort:
                continue
            direction = sort.get("direction", "ascending")
            present = [c for c in result if self._sort_key(c, sort) is not None]
            missing = [c for c in result if self._sort_key(c, sort) is None]
            present.sort(key=lambda c: self._sort_key(c, sort), reverse=(direction == "descending"))
            result = present + missing
        return result

    def _paginate_chapters(self, chapters: List[Chapter], start_cursor: Optional[str], page_size: int):
        start = 0
        if start_cursor:
            for i, c in enumerate(chapters):
                if c.id == start_cursor:
                    start = i + 1
                    break
            else:
                start = len(chapters)
        end = start + page_size
        page = chapters[start:end]
        has_more = end < len(chapters)
        next_cursor = page[-1].id if has_more else None
        return page, has_more, next_cursor

    def _paginate_notes(self, notes: List[Note], start_cursor: Optional[str], page_size: int):
        start = 0
        if start_cursor:
            for i, n in enumerate(notes):
                if n.id == start_cursor:
                    start = i + 1
                    break
            else:
                start = len(notes)
        end = start + page_size
        page = notes[start:end]
        has_more = end < len(notes)
        next_cursor = page[-1].id if has_more else None
        return page, has_more, next_cursor

    # -- tools: OpenAI Audio transcriptions --------------------------------

    @tool
    def transcribe_audio(self, file: str, model: str = "whisper-1", language: Optional[str] = None,
                         prompt: Optional[str] = None, response_format: str = "json", temperature: float = 0.0,
                         timestamp_granularities: Optional[list] = None, keywords: Optional[list] = None,
                         languages: Optional[list] = None, stream: bool = False,
                         chunking_strategy: Optional[dict] = None,
                         known_speaker_names: Optional[list] = None,
                         known_speaker_references: Optional[list] = None,
                         include: Optional[list] = None) -> Union[dict, str]:
        """Transcribe an uploaded audio file into a final transcript.

        Synchronous and stateless: a single call returns the final transcript.
        The file must exist in the environment's file store, use a supported
        format, and be at most 25 MB.

        Args:
            file: The audio file reference to transcribe (one of the files stored in the environment).
            model: Transcription model (whisper-1, gpt-transcribe, gpt-4o-transcribe, gpt-4o-mini-transcribe, gpt-4o-mini-transcribe-2025-12-15, or gpt-4o-transcribe-diarize).
            language: ISO-639-1 language hint (not used with gpt-transcribe).
            prompt: Spelling/dictation guidance; for whisper-1 limited to 224 tokens; not supported by gpt-4o-transcribe-diarize.
            response_format: Output format: json, text, srt, verbose_json, vtt, or diarized_json.
            temperature: Sampling temperature between 0 and 1.
            timestamp_granularities: Word and/or segment granularity; requires response_format=verbose_json and model=whisper-1.
            keywords: Keyword hints for gpt-transcribe; newline-containing keywords are rejected.
            languages: Languages for gpt-transcribe (replaces language).
            stream: If true, return SSE events; ignored for whisper-1.
            chunking_strategy: Chunking for gpt-4o-transcribe-diarize on audio over 30 seconds.
            known_speaker_names: Up to 4 speaker names used as labels in diarized_json.
            known_speaker_references: Data URLs (2-10 s clips) for diarized transcription.
            include: ["logprobs"] for gpt-4o-transcribe family only.

        Returns:
            The Transcription object (json/verbose_json/diarized_json), plain text (text), subtitle text (srt/vtt), SSE stream (stream=true), or an OpenAI error object.
        """
        if file not in self.config.files:
            return self._openai_error(f"No such file: {file}", param="file")
        af = self.config.files[file]
        if af.format not in SUPPORTED_AUDIO_FORMATS:
            return self._openai_error(
                f"Invalid file format. Supported formats: {', '.join(SUPPORTED_AUDIO_FORMATS)}",
                param="file",
            )
        if af.size_bytes > MAX_FILE_SIZE_BYTES:
            return self._openai_error("File is too large, max size is 25MB", param="file")
        if model not in TRANSCRIPTION_MODELS:
            return self._openai_error(f"Invalid model: {model}", param="model")
        if response_format not in RESPONSE_FORMATS:
            return self._openai_error(f"Invalid response_format: {response_format}", param="response_format")
        if temperature < 0 or temperature > 1:
            return self._openai_error("temperature must be between 0 and 1", param="temperature")
        if language is not None and language.lower() not in ISO_639_1_CODES:
            return self._openai_error(f"Unsupported language code: {language}", param="language")
        if model == "gpt-transcribe" and language is not None:
            return self._openai_error(
                "language is not supported for model gpt-transcribe; use languages instead",
                param="language",
            )
        if keywords is not None:
            if model != "gpt-transcribe":
                return self._openai_error("keywords are only supported for model gpt-transcribe", param="keywords")
            for kw in keywords:
                if any(ch in str(kw) for ch in ("\n", "\r", "\f")):
                    return self._openai_error(
                        "keywords cannot contain newlines or carriage returns",
                        param="keywords",
                    )
        if languages is not None and model != "gpt-transcribe":
            return self._openai_error("languages is only supported for model gpt-transcribe", param="languages")
        if prompt is not None:
            if model == "gpt-4o-transcribe-diarize":
                return self._openai_error("prompt is not supported for model gpt-4o-transcribe-diarize", param="prompt")
            if model == "whisper-1" and len(prompt.split()) > WHISPER_PROMPT_TOKEN_LIMIT:
                return self._openai_error(
                    f"prompt exceeds the {WHISPER_PROMPT_TOKEN_LIMIT} token limit for whisper-1",
                    param="prompt",
                )
        if include is not None and model not in GPT4O_FAMILY_MODELS:
            return self._openai_error("include is only supported for gpt-4o-transcribe family models", param="include")
        if known_speaker_names is not None and len(known_speaker_names) > 4:
            return self._openai_error("known_speaker_names must contain at most 4 names", param="known_speaker_names")
        if timestamp_granularities:
            if response_format != "verbose_json" or model != "whisper-1":
                return self._openai_error(
                    "timestamp_granularities is only supported for response_format=verbose_json with model=whisper-1",
                    param="timestamp_granularities",
                )
            for g in timestamp_granularities:
                if g not in ("word", "segment"):
                    return self._openai_error(f"Invalid timestamp_granularity: {g}", param="timestamp_granularities")
        if model in GPT4O_JSON_ONLY_MODELS and response_format != "json":
            return self._openai_error("gpt-4o-transcribe family only supports response_format=json", param="response_format")
        if model == "gpt-4o-transcribe-diarize" and af.duration_seconds > 30 and chunking_strategy is None:
            return self._openai_error(
                "chunking_strategy is required for gpt-4o-transcribe-diarize on audio longer than 30 seconds",
                param="chunking_strategy",
            )

        if stream and model != "whisper-1":
            return self._build_stream(af)
        if response_format == "json":
            return {
                "text": af.text,
                "usage": self._tokens_usage(af),
            }
        if response_format == "text":
            return af.text
        if response_format == "srt":
            return self._build_srt(af)
        if response_format == "vtt":
            return self._build_vtt(af)
        if response_format == "verbose_json":
            return self._build_verbose_json(af, timestamp_granularities or [])
        if response_format == "diarized_json":
            return self._build_diarized_json(af, known_speaker_names)
        return self._openai_error(f"Invalid response_format: {response_format}", param="response_format")

    def _build_verbose_json(self, af: StoredAudioFile, granularities: list) -> dict:
        result: dict = {
            "task": "transcribe",
            "language": af.language,
            "duration": af.duration_seconds,
            "text": af.text,
            "segments": self._build_segments(af),
            "usage": {"type": "duration", "seconds": int(math.ceil(af.duration_seconds))},
        }
        if "word" in granularities:
            result["words"] = self._build_words(result["segments"])
        return result

    def _build_diarized_json(self, af: StoredAudioFile, known_speaker_names: Optional[list]) -> dict:
        sentences = self._split_sentences(af.text)
        total_chars = sum(len(s) for s in sentences)
        if total_chars == 0:
            total_chars = 1
        plan = af.speaker_plan or []
        labels: List[str] = []
        cursor = 0.0
        segments: List[dict] = []
        for i, sent in enumerate(sentences):
            identity = plan[i] if i < len(plan) else 0
            if known_speaker_names and identity < len(known_speaker_names):
                label = known_speaker_names[identity]
            else:
                label = chr(ord("A") + identity)
            labels.append(label)
            frac = len(sent) / total_chars
            start = cursor
            end = cursor + frac * af.duration_seconds
            cursor = end
            segments.append({
                "type": "transcript.text.segment",
                "id": f"seg_{i + 1:03d}",
                "start": round(start, 6),
                "end": round(end, 6),
                "text": sent,
                "speaker": label,
            })
        text = "\n".join(f"{label}: {sent}" for label, sent in zip(labels, sentences))
        return {
            "task": "transcribe",
            "duration": af.duration_seconds,
            "text": text,
            "segments": segments,
            "usage": {"type": "duration", "seconds": int(math.ceil(af.duration_seconds))},
        }

    def _build_srt(self, af: StoredAudioFile) -> str:
        segments = self._build_segments(af)
        lines: List[str] = []
        for i, seg in enumerate(segments, start=1):
            lines.append(str(i))
            lines.append(f"{self._format_srt_time(seg['start'])} --> {self._format_srt_time(seg['end'])}")
            lines.append(seg["text"])
            lines.append("")
        return "\n".join(lines).rstrip("\n")

    def _build_vtt(self, af: StoredAudioFile) -> str:
        segments = self._build_segments(af)
        lines: List[str] = ["WEBVTT", ""]
        for seg in segments:
            lines.append(f"{self._format_vtt_time(seg['start'])} --> {self._format_vtt_time(seg['end'])}")
            lines.append(seg["text"])
            lines.append("")
        return "\n".join(lines).rstrip("\n")

    def _build_stream(self, af: StoredAudioFile) -> str:
        words = af.text.split()
        lines: List[str] = []
        for i, w in enumerate(words):
            delta = w if i == 0 else " " + w
            lines.append(f"data: {json.dumps({'type': 'transcript.text.delta', 'delta': delta, 'logprobs': [round(-0.1 * i, 4)]}, ensure_ascii=False)}")
        done = {
            "type": "transcript.text.done",
            "text": af.text,
            "logprobs": [round(-0.1 * i, 4) for i in range(len(words))],
            "usage": self._tokens_usage(af),
        }
        lines.append(f"data: {json.dumps(done, ensure_ascii=False)}")
        return "\n".join(lines)

    # -- tools: Notion pages -----------------------------------------------

    @tool
    def create_chapter(self, parent: dict, properties: dict, children: Optional[list] = None,
                       icon: Optional[dict] = None, cover: Optional[dict] = None,
                       markdown: Optional[str] = None, template: Optional[dict] = None,
                       position: Optional[dict] = None) -> dict:
        """Create a new Chapter page under the given data source.

        Args:
            parent: Parent object for the new page, e.g., {"data_source_id":"<uuid>"}; may also be page_id, database_id, or workspace.
            properties: Page properties matching the Chapters schema (Chapter Title, Status, Event Date, People, Notes).
            children: Up to 100 block objects appended as the page's first blocks.
            icon: Page icon object, e.g., {"type":"emoji","emoji":"🌊"}.
            cover: Page cover object.
            markdown: Markdown content for the page; mutually exclusive with children.
            template: Template object applied at creation.
            position: Placement of child blocks among existing page children.

        Returns:
            The created Chapter page object, or a Notion error object.
        """
        if not isinstance(parent, dict):
            return self._validation_error("body.parent should be an object.")
        if "data_source_id" in parent:
            dsid = parent["data_source_id"]
            if not self._data_source_exists(dsid):
                return self._notion_error(
                    f"Could not find data source with ID: {dsid}. Make sure the requested data source ID is correct.",
                    status=404,
                    code="object_not_found",
                )
            parent_ref = ParentRef(type="data_source_id", data_source_id=dsid)
        elif "database_id" in parent:
            parent_ref = ParentRef(type="database_id", database_id=parent["database_id"])
        elif "page_id" in parent:
            if parent["page_id"] not in self.config.chapters:
                return self._notion_error(
                    f"Could not find page with ID: {parent['page_id']}. Make sure the requested page ID is correct.",
                    status=404,
                    code="object_not_found",
                )
            parent_ref = ParentRef(type="page_id", page_id=parent["page_id"])
        elif parent.get("workspace") is True:
            parent_ref = ParentRef(type="workspace", workspace=True)
        else:
            return self._validation_error("body.parent should define one of data_source_id, database_id, page_id, or workspace.")
        if children is not None and markdown is not None:
            return self._validation_error("body.children and body.markdown are mutually exclusive.")
        if children is not None and len(children) > MAX_CHILDREN:
            return self._validation_error(f"body.children should contain at most {MAX_CHILDREN} items.")
        try:
            parsed_props = self._parse_properties(properties)
        except ValueError as e:
            return self._validation_error(str(e))
        if "Chapter Title" not in parsed_props:
            return self._validation_error("body.properties should define the Chapter Title property.")

        block_inputs = children if children is not None else (self._blocks_from_markdown(markdown) if markdown else [])
        new_time = self._time_after(self.config.current_time)
        counter = self.config.id_counter
        page_id = self._uuid_from_counter(counter)
        counter += 1
        try:
            notes, local_children, top_ids, counter = self._plan_blocks(block_inputs, page_id, "page_id", counter, new_time)
            parsed_icon = self._parse_icon(icon)
            parsed_cover = self._parse_icon(cover)
        except ValueError as e:
            return self._validation_error(str(e))

        # all validations passed — commit deterministically
        self.config.id_counter = counter
        self.config.current_time = new_time
        slug = _slugify(parsed_props["Chapter Title"].title[0].plain_text)
        url = f"https://www.notion.so/{slug}-{page_id.replace('-', '')}"
        chapter = Chapter(
            id=page_id,
            parent=parent_ref,
            properties=parsed_props,
            created_time=new_time,
            last_edited_time=new_time,
            created_by=self.config.user,
            last_edited_by=self.config.user,
            in_trash=False,
            is_archived=False,
            is_locked=False,
            url=url,
            public_url=None,
            icon=parsed_icon,
            cover=parsed_cover,
        )
        self.config.chapters[page_id] = chapter
        self._commit_blocks(notes, local_children, page_id, top_ids, mode="replace")
        return self._serialize_chapter(chapter)

    @tool
    def get_chapter(self, page_id: str) -> dict:
        """Retrieve a Chapter page by id.

        Args:
            page_id: UUID of the Chapter page to retrieve.

        Returns:
            The page object, or a Notion error object.
        """
        chapter = self.config.chapters.get(page_id)
        if chapter is None or chapter.in_trash or chapter.is_archived:
            return self._notion_error(
                f"Could not find page with ID: {page_id}. Make sure the requested page ID is correct.",
                status=404,
                code="object_not_found",
            )
        return self._serialize_chapter(chapter)

    @tool
    def update_chapter(self, page_id: str, properties: Optional[dict] = None, icon: Optional[dict] = None,
                       cover: Optional[dict] = None, is_locked: Optional[bool] = None,
                       template: Optional[dict] = None, erase_content: Optional[bool] = None,
                       in_trash: Optional[bool] = None, is_archived: Optional[bool] = None) -> dict:
        """Update an existing Chapter page's properties and flags.

        Args:
            page_id: UUID of the Chapter page to update.
            properties: Properties to update, e.g., {"Status":{"select":{"name":"Draft"}}}.
            icon: New page icon object.
            cover: New page cover object.
            is_locked: Lock state to set on the page.
            template: Template object applied during update.
            erase_content: If true, destructively removes the page's child content (irreversible via API).
            in_trash: Trash state to set on the page.
            is_archived: Archive state to set on the page.

        Returns:
            The updated Chapter page object, or a Notion error object.
        """
        chapter = self.config.chapters.get(page_id)
        if chapter is None or chapter.in_trash:
            return self._notion_error(
                f"Could not find page with ID: {page_id}. Make sure the requested page ID is correct.",
                status=404,
                code="object_not_found",
            )
        parsed_props = None
        if properties is not None:
            if not isinstance(properties, dict):
                return self._validation_error("body.properties should be an object.")
            for key in properties:
                if key in ("parent", "rollup", "created_by", "created_time", "last_edited_by", "last_edited_time"):
                    return self._validation_error(f"body.properties.{key} should not be defined.")
                if key not in ("Chapter Title", "Status", "Event Date", "People", "Notes"):
                    return self._validation_error(f"body.properties.{key} should be defined in the data source.")
            try:
                parsed_props = self._parse_properties(properties)
            except ValueError as e:
                return self._validation_error(str(e))
        try:
            parsed_icon = self._parse_icon(icon)
            parsed_cover = self._parse_icon(cover)
        except ValueError as e:
            return self._validation_error(str(e))

        new_time = self._time_after(self.config.current_time)
        if parsed_props is not None:
            chapter.properties.update(parsed_props)
        if icon is not None:
            chapter.icon = parsed_icon
        if cover is not None:
            chapter.cover = parsed_cover
        if is_locked is not None:
            chapter.is_locked = is_locked
        if in_trash is not None:
            chapter.in_trash = in_trash
        if is_archived is not None:
            chapter.is_archived = is_archived
        if erase_content:
            child_ids = self.config.children_map.get(page_id, [])
            for cid in list(child_ids):
                self._delete_block_tree(cid)
            self.config.children_map[page_id] = []
        self.config.current_time = new_time
        chapter.last_edited_time = new_time
        chapter.last_edited_by = self.config.user
        return self._serialize_chapter(chapter)

    @tool
    def list_chapters(self, data_source_id: str, filter: Optional[dict] = None, sorts: Optional[list] = None,
                      start_cursor: Optional[str] = None, page_size: int = 100,
                      filter_properties: Optional[list] = None) -> dict:
        """Query the Chapters data source and return a paginated list of Chapter pages.

        Args:
            data_source_id: The Chapters data source id to query.
            filter: Property filter object, e.g., {"property":"Status","select":{"equals":"Draft"}}.
            sorts: Sort instructions for the returned pages.
            start_cursor: Pagination cursor from a previous response's next_cursor.
            page_size: Maximum number of results per page (max 100).
            filter_properties: Subset of page properties to return.

        Returns:
            A list envelope {object, results, has_more, next_cursor}, or a Notion error object.
        """
        if not self._data_source_exists(data_source_id):
            return self._notion_error(
                f"Could not find data source with ID: {data_source_id}. Make sure the requested data source ID is correct.",
                status=404,
                code="object_not_found",
            )
        if page_size is None:
            page_size = 100
        if page_size < 1 or page_size > MAX_CHILDREN:
            return self._validation_error("body.page_size should be between 1 and 100.")
        chapters = [c for c in self.config.chapters.values() if not c.in_trash and not c.is_archived]
        if filter is not None:
            chapters = [c for c in chapters if self._matches_filter(c, filter)]
        chapters = self._sort_chapters(chapters, sorts)
        page, has_more, next_cursor = self._paginate_chapters(chapters, start_cursor, page_size)
        return {
            "object": "list",
            "results": [self._serialize_chapter(c, filter_properties) for c in page],
            "has_more": has_more,
            "next_cursor": next_cursor,
        }

    # -- tools: Notion blocks ----------------------------------------------

    @tool
    def append_notes(self, block_id: str, children: list, position: Optional[dict] = None) -> dict:
        """Append up to 100 Note blocks as children of a page or block.

        Args:
            block_id: Parent page or block UUID; a chapter page id is valid.
            children: Up to 100 block objects to append, e.g., [{"paragraph":{"rich_text":[...]}}].
            position: Insertion position: {"after_block":{"id":...}}, {"type":"start"}, or default end.

        Returns:
            A list envelope of created block objects, or a Notion error object.
        """
        target = self._resolve_target(block_id)
        if target is None:
            return self._notion_error(
                f"Could not find block with ID: {block_id}. Make sure the requested block ID is correct.",
                status=404,
                code="object_not_found",
            )
        if not isinstance(children, list) or len(children) > MAX_CHILDREN:
            return self._validation_error(f"body.children should contain at most {MAX_CHILDREN} items.")
        parent_type = "page_id" if block_id in self.config.chapters else "block_id"
        new_time = self._time_after(self.config.current_time)
        counter = self.config.id_counter
        try:
            notes, local_children, top_ids, counter = self._plan_blocks(children, block_id, parent_type, counter, new_time)
            self._commit_blocks(notes, local_children, block_id, top_ids, mode="append", position=position)
        except ValueError as e:
            return self._validation_error(str(e))
        self.config.id_counter = counter
        self.config.current_time = new_time
        self._bump_parent_page(block_id)
        created = [self._serialize_block(self.config.blocks[tid]) for tid in top_ids]
        return {"object": "list", "results": created, "has_more": False, "next_cursor": None}

    @tool
    def get_notes(self, block_id: str, start_cursor: Optional[str] = None, page_size: int = 100) -> dict:
        """List the child Note blocks of a page or block with pagination.

        Args:
            block_id: Parent page or block UUID whose children to list.
            start_cursor: Pagination cursor from a previous response's next_cursor.
            page_size: Maximum number of results per page (max 100).

        Returns:
            A list envelope {object, results, has_more, next_cursor}, or a Notion error object.
        """
        target = self._resolve_target(block_id)
        if target is None:
            return self._notion_error(
                f"Could not find block with ID: {block_id}. Make sure the requested block ID is correct.",
                status=404,
                code="object_not_found",
            )
        if page_size is None:
            page_size = 100
        if page_size < 1 or page_size > MAX_CHILDREN:
            return self._validation_error("body.page_size should be between 1 and 100.")
        child_ids = self.config.children_map.get(block_id, [])
        notes = [
            self.config.blocks[cid]
            for cid in child_ids
            if cid in self.config.blocks and not self.config.blocks[cid].in_trash
        ]
        page, has_more, next_cursor = self._paginate_notes(notes, start_cursor, page_size)
        return {"object": "list", "results": [self._serialize_block(n) for n in page], "has_more": has_more, "next_cursor": next_cursor}

    @tool
    def update_note(self, block_id: str, block: Optional[dict] = None, in_trash: Optional[bool] = None) -> dict:
        """Replace the entire value of a Note block's type field or set its trash state.

        Args:
            block_id: UUID of the Note block to update.
            block: The block-type object whose value entirely replaces the existing one, e.g., {"paragraph":{"rich_text":[...]}}.
            in_trash: Trash state to set on the block.

        Returns:
            The updated block object, or a Notion error object.
        """
        note = self.config.blocks.get(block_id)
        if note is None or note.in_trash:
            return self._notion_error(
                f"Could not find block with ID: {block_id}. Make sure the requested block ID is correct.",
                status=404,
                code="object_not_found",
            )
        new_content = None
        if block is not None:
            if not isinstance(block, dict):
                return self._validation_error("body should be an object.")
            try:
                btype, content = self._extract_block_type_and_content(block)
            except ValueError as e:
                return self._validation_error(str(e))
            if btype != note.type:
                return self._validation_error(f"body.{btype} should match the block type {note.type}.")
            if isinstance(content, dict) and content.get("children"):
                return self._validation_error("children cannot be updated through this endpoint; use append_notes.")
            try:
                new_content = self._parse_block_content(btype, content)
            except ValueError as e:
                return self._validation_error(str(e))

        new_time = self._time_after(self.config.current_time)
        if new_content is not None:
            note.content = new_content
        if in_trash is not None:
            note.in_trash = in_trash
        self.config.current_time = new_time
        note.last_edited_time = new_time
        note.last_edited_by = self.config.user
        self._bump_parent_page(block_id)
        return self._serialize_block(note)

    @tool
    def delete_note(self, block_id: str) -> dict:
        """Move a Note block to trash.

        Args:
            block_id: UUID of the Note block to move to trash.

        Returns:
            The block object with in_trash true, or a Notion error object.
        """
        note = self.config.blocks.get(block_id)
        if note is None or note.in_trash:
            return self._notion_error(
                f"Could not find block with ID: {block_id}. Make sure the requested block ID is correct.",
                status=404,
                code="object_not_found",
            )
        new_time = self._time_after(self.config.current_time)
        note.in_trash = True
        self.config.current_time = new_time
        note.last_edited_time = new_time
        note.last_edited_by = self.config.user
        self._bump_parent_page(block_id)
        return self._serialize_block(note)


TOOL_CLASS = MemoirStudio
