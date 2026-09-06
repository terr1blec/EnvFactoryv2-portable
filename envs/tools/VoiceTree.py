"""VoiceTree — a family oral-history recording and transcription archive.

The agent acts as an oral historian/archivist for the Alvarez Family History
Project: it creates an OHMS-style Interview record, records/attaches audio
assets, submits AssemblyAI-style async transcription jobs and polls them,
corrects hidden ASR errors in an editable time-coded Transcript, builds OHMS
index points, attaches notes linked to a GEDCOM-X family tree, exports the OHMS
XML cache file, and submits the archive against day/call/minutes/storage
budgets.

All state lives in the Pydantic main model ``VoiceTreeState`` and is fully
captured by ``model_dump()``. Every tool is deterministic: IDs are derived from
state counters, and any pseudo-randomness is seeded from job IDs.
"""

from typing import Dict, List, Optional
import hashlib
import random
import string
from xml.sax.saxutils import escape

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Hidden reference data (deterministic)
# ---------------------------------------------------------------------------

# Canonical (ground-truth) transcript for the Maya Alvarez session. The ASR
# engine mis-transcribes a deterministic subset of these words based on the
# hidden audio_quality of the recording microphone.
GROUND_TRUTH_LINES = [
    ("00:00:00", "Interviewer", "Jordan Rivera interviewing Maya Alvarez for the Alvarez Family History Project on June twelfth, twenty twenty-four."),
    ("00:00:12", "Interviewee", "I'm Maya Alvarez. I was born in nineteen eighty-five in Chicago, Illinois."),
    ("00:00:21", "Interviewer", "Thank you for joining us, Maya. Let's start with your childhood."),
    ("00:00:30", "Interviewee", "We grew up in a bungalow on the northwest side of Chicago, and my brother Lucas and I shared a room until I was ten."),
    ("00:01:05", "Interviewee", "My father David was an engineer, and he had a drafting table in the basement where he did drawings after work."),
    ("00:01:40", "Interviewee", "My mother Marisol grew up in San Francisco, and every summer we would visit my grandmother Elena there."),
    ("00:02:20", "Interviewer", "Tell me about your grandmother."),
    ("00:02:28", "Interviewee", "My grandmother Elena was born in Cebu in the Philippines in nineteen thirty-two."),
    ("00:02:55", "Interviewee", "She often told us stories about growing up in Baguio during the war."),
    ("00:03:30", "Interviewer", "What about your grandparents' immigration stories?"),
    ("00:03:40", "Interviewee", "My grandmother came through Honolulu in nineteen fifty-two and joined my grandfather Joaquin in San Francisco."),
    ("00:04:15", "Interviewee", "My grandfather had come from Manila a few years earlier and worked in the shipyards."),
    ("00:04:30", "Interviewee", "My great-grandmother Remedios was born in Baguio in nineteen oh eight and stayed in the Philippines."),
    ("00:04:55", "Interviewee", "They settled in the Mission district and raised my mother there."),
    ("00:05:30", "Interviewer", "Now let's talk about your engineering years."),
    ("00:05:40", "Interviewee", "I studied civil engineering at the University of Illinois and took my first structures class in my sophomore year."),
    ("00:06:15", "Interviewee", "I never looked back after that class. I specialized in structural engineering."),
    ("00:06:50", "Interviewee", "My first job was with a firm in Oakland doing seismic retrofit work on older buildings."),
    ("00:07:30", "Interviewee", "Today I work in California on seismic retrofits and structural evaluations."),
    ("00:08:00", "Interviewer", "Thank you, Maya. That's a wonderful record for the family."),
    ("00:08:08", "Interviewee", "Thank you. I'm glad my family's stories will be preserved."),
]

GROUND_TRUTH_BY_TIMECODE = {tc: text for (tc, _sp, text) in GROUND_TRUTH_LINES}

# Words the ASR reliably confuses: proper nouns, place names, jargon, Tagalog.
HOTSPOT_ERRORS = {
    "alvarez": "Alvariz",
    "maya": "Mya",
    "jordan": "Jordon",
    "rivera": "Riviera",
    "chicago": "Chicargo",
    "illinois": "Illinoi",
    "lucas": "Lucus",
    "david": "Davis",
    "marisol": "Marisal",
    "francisco": "Fransisco",
    "elena": "Alena",
    "cebu": "Seebu",
    "philippines": "Phillipines",
    "baguio": "Bahio",
    "honolulu": "Honululu",
    "joaquin": "Wahkeen",
    "manila": "Manilla",
    "remedios": "Remedius",
    "mission": "Missin",
    "oakland": "Ocland",
    "california": "Californya",
    "engineering": "enginering",
    "structural": "structual",
    "structures": "structers",
    "seismic": "sismic",
    "retrofit": "retro-fit",
    "retrofits": "retro-fits",
    "sophomore": "sophmore",
    "drafting": "draughting",
    "shipyards": "shipyeards",
}

WORKFLOW_ORDER = [
    "created",
    "metadata_complete",
    "audio_recorded",
    "transcription_completed",
    "transcript_edited",
    "indexed",
    "synced",
    "exported",
    "archived",
]

# Correct family-tree linkage targets per required topic.
TOPIC_EXPECTED_PERSONS = {
    "childhood": {"MAY-4K9", "LUC-1F5", "DAV-7C4", "MAR-2T8"},
    "immigration": {"ABUE-3X1", "ABUE-9Q2", "OCA-8H1"},
    "engineering": {"MAY-4K9", "DAV-7C4"},
}


def _wer_tokens(ref: List[str], hyp: List[str]) -> int:
    """Levenshtein distance between two token lists (deterministic)."""
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
    return d[n][m]


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2)
# ---------------------------------------------------------------------------

class ArchiveState(BaseModel):
    """Global run state: budgets, clock, gating."""
    current_day: float = Field(default=1.0, ge=1.0, description="Project calendar day; the archive must be submitted on or before day 30.")
    total_calls: int = Field(default=0, ge=0, le=250, description="Cumulative tool-call counter; the run fails at 250 calls.")
    transcription_minutes: float = Field(default=300.0, ge=0.0, description="Remaining per-minute transcription budget.")
    storage_gb: float = Field(default=5.0, ge=0.0, description="Remaining audio storage budget in GB.")
    archive_score: float = Field(default=0.0, ge=0.0, le=100.0, description="Hidden final score computed by submit_archive.")
    session_status: str = Field(default="planned", description="planned | in_progress | archived | failed.")
    is_active: bool = Field(default=True, description="True while the session is running.")


class Ref(BaseModel):
    """FamilySearch-style resource reference."""
    resource: str = Field(default="", description="Full resource URL.")
    resourceId: str = Field(default="", description="Person id embedded in the resource.")


class NamePart(BaseModel):
    """A single part of a GEDCOM X name form."""
    type: str = Field(default="", description="http://gedcomx.org/Given or http://gedcomx.org/Surname.")
    value: str = Field(default="", description="Part value.")


class NameForm(BaseModel):
    """One representation of a GEDCOM X name."""
    fullText: str = Field(default="", description="Full rendered name.")
    parts: List[NamePart] = Field(default=[], description="Name parts.")


class PersonName(BaseModel):
    """A GEDCOM X name object."""
    type: str = Field(default="http://gedcomx.org/BirthName", description="BirthName | MarriedName | AlsoKnownAs.")
    preferred: bool = Field(default=False, description="Preferred name flag.")
    nameForms: List[NameForm] = Field(default=[], description="Name forms.")


class DateValue(BaseModel):
    """A GEDCOM X date value."""
    original: str = Field(default="", description="Original date text.")
    formal: str = Field(default="", description="Formal date value.")


class PlaceNormalization(BaseModel):
    """A normalized place label."""
    lang: str = Field(default="en", description="Language code.")
    value: str = Field(default="", description="Normalized place value.")


class PlaceValue(BaseModel):
    """A GEDCOM X place value."""
    original: str = Field(default="", description="Original place text.")
    normalized: List[PlaceNormalization] = Field(default=[], description="Normalized place labels.")


class PersonFact(BaseModel):
    """A GEDCOM X fact (birth, death, residence, occupation)."""
    type: str = Field(default="http://gedcomx.org/Birth", description="Birth | Death | Residence | Occupation.")
    date: DateValue = Field(default_factory=DateValue, description="Fact date.")
    place: PlaceValue = Field(default_factory=PlaceValue, description="Fact place.")


class DisplayInfo(BaseModel):
    """Computed GEDCOM X display summary."""
    name: str = Field(default="", description="Display name.")
    gender: str = Field(default="", description="Display gender.")
    lifespan: str = Field(default="", description="Display lifespan.")
    birthDate: str = Field(default="", description="Display birth date.")
    birthPlace: str = Field(default="", description="Display birth place.")
    deathDate: str = Field(default="", description="Display death date.")


class Person(BaseModel):
    """A person in the family-tree outline (GEDCOM X shape)."""
    person_id: str = Field(..., description="Persistent person identifier, e.g. MAY-4K9.")
    living: bool = Field(..., description="True for living persons.")
    private: bool = Field(..., description="GEDCOM X privacy flag; default equals living.")
    gender: str = Field(default="http://gedcomx.org/Unknown", description="http://gedcomx.org/Male | Female | Unknown.")
    names: List[PersonName] = Field(default=[], description="GEDCOM X name objects.")
    facts: List[PersonFact] = Field(default=[], description="GEDCOM X fact objects.")
    display: DisplayInfo = Field(default_factory=DisplayInfo, description="Computed display summary.")
    identifiers: Dict[str, List[str]] = Field(default={}, description="Persistent ARK-style identifiers.")
    role: str = Field(default="family_member", description="narrator | interviewer | family_member.")
    bio: str = Field(default="", description="Short bio used for interview preparation.")


class Relationship(BaseModel):
    """A family-tree edge (childAndParents or couple)."""
    relationship_id: str = Field(..., description="Persistent relationship identifier, e.g. R12-3456.")
    kind: str = Field(..., description="childAndParents | couple.")
    parent1: Optional[Ref] = Field(default=None, description="First parent ref.")
    parent2: Optional[Ref] = Field(default=None, description="Second parent ref, or null.")
    child: Optional[Ref] = Field(default=None, description="Child ref for childAndParents.")
    spouse1: Optional[Ref] = Field(default=None, description="First spouse ref for couple.")
    spouse2: Optional[Ref] = Field(default=None, description="Second spouse ref for couple.")
    source_description: str = Field(default="", description="Optional GEDCOM X source reference.")


class Interview(BaseModel):
    """The OHMS interview record; the hub of the environment."""
    interview_id: str = Field(..., description="Persistent interview identifier, e.g. INT-0001.")
    accession_number: str = Field(default="", description="Accession number; used as the XML cache filename.")
    title: str = Field(default="", description="Required OHMS title.")
    date: str = Field(default="", description="Interview date as ISO YYYY-MM-DD.")
    collection_id: str = Field(default="", description="Collection code, e.g. ALV-FAM.")
    collection: str = Field(default="", description="Collection name.")
    series_id: str = Field(default="", description="Series code, e.g. GEN3.")
    series: str = Field(default="", description="Series name.")
    interviewer: str = Field(default="", description="Person id of the interviewer.")
    interviewee: str = Field(default="", description="Person id of the narrator/interviewee.")
    language: str = Field(default="en_us", description="Language code.")
    summary: str = Field(default="", description="Interview summary/abstract.")
    keywords: List[str] = Field(default=[], description="Thesaurus keyword terms.")
    subjects: List[str] = Field(default=[], description="LCSH-style subject terms.")
    fmt: str = Field(default="", description="audio | video.")
    media_host: str = Field(default="", description="local | soundcloud | vimeo | youtube.")
    media_url: str = Field(default="", description="URL of the hosted media.")
    duration: str = Field(default="", description="Interview duration as HH:MM:SS.")
    usage_statement: str = Field(default="", description="OHMS usage statement.")
    rights_statement: str = Field(default="", description="OHMS rights statement.")
    user_notes: str = Field(default="", description="OHMS user notes text.")
    workflow_status: str = Field(default="created", description="OHMS workflow stage.")
    release_form: bool = Field(default=False, description="Whether a release form exists.")
    transcript: Optional[str] = Field(default=None, description="Ref to the interview's Transcript id.")
    index: List[str] = Field(default=[], description="IndexPoint ids attached to the interview.")
    notes: List[str] = Field(default=[], description="TranscriptNote ids attached to the interview.")


class AudioAsset(BaseModel):
    """Recorded/uploaded audio for an interview."""
    asset_id: str = Field(..., description="Persistent asset identifier, e.g. AUD-001.")
    interview_id: str = Field(..., description="Ref to the owning Interview.")
    segment_label: str = Field(default="", description="Human label for the take.")
    file_name: str = Field(default="", description="File name.")
    format: str = Field(default="mp3", description="wav (archival) or mp3 (access).")
    duration_sec: float = Field(default=0.0, ge=0.0, description="Recording duration in seconds.")
    sample_rate: int = Field(default=44100, ge=0, description="Technical metadata.")
    bitrate_kbps: int = Field(default=128, ge=0, description="Technical metadata.")
    file_size_mb: float = Field(default=0.0, ge=0.0, description="Storage size in MB.")
    checksum: str = Field(default="", description="MD5 checksum for digital verification.")
    url: str = Field(default="", description="Hosted audio URL used for transcription.")
    audio_quality: float = Field(default=0.95, ge=0.0, le=1.0, description="Hidden quality; drives ASR confidence.")
    created_day: int = Field(default=1, ge=1, description="Day the asset was recorded/uploaded.")


class Word(BaseModel):
    """A word-level transcript entry with millisecond timings."""
    text: str = Field(..., description="Word text.")
    start: int = Field(default=0, ge=0, description="Start offset in milliseconds.")
    end: int = Field(default=0, ge=0, description="End offset in milliseconds.")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0, description="Word confidence 0-1.")
    speaker: Optional[str] = Field(default=None, description="Speaker label A or B.")


class Utterance(BaseModel):
    """A speaker-separated utterance."""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0, description="Utterance confidence.")
    end: int = Field(default=0, ge=0, description="End offset in milliseconds.")
    speaker: str = Field(default="A", description="Speaker label A or B.")
    start: int = Field(default=0, ge=0, description="Start offset in milliseconds.")
    text: str = Field(default="", description="Utterance text.")
    words: List[Word] = Field(default=[], description="Words in the utterance.")


class TranscriptLine(BaseModel):
    """A single time-coded transcript line."""
    timecode: str = Field(..., description="Line timecode HH:MM:SS.")
    speaker: str = Field(default="Interviewee", description="Interviewer | Interviewee.")
    text: str = Field(default="", description="Line text.")


class Transcript(BaseModel):
    """The time-coded, editable transcript."""
    transcript_id: str = Field(..., description="Persistent transcript identifier.")
    interview_id: str = Field(..., description="Ref to the owning Interview.")
    source: str = Field(default="auto", description="auto | edited.")
    lines: List[TranscriptLine] = Field(default=[], description="Time-coded lines.")
    sync_status: str = Field(default="unsynced", description="unsynced | synced.")
    version: int = Field(default=1, ge=1, description="Increments on every edit.")
    original_text: str = Field(default="", description="Immutable auto transcript text.")
    edited_text: str = Field(default="", description="Full corrected text once edited.")
    audio_duration: float = Field(default=0.0, ge=0.0, description="Audio length used for sync validation.")


class TranscriptionJob(BaseModel):
    """An AssemblyAI v2 async transcription job."""
    job_id: str = Field(..., description="UUID job id.")
    interview_id: str = Field(..., description="Ref to the owning Interview.")
    asset_id: str = Field(default="", description="Ref to the AudioAsset being transcribed.")
    audio_url: str = Field(default="", description="URL of the audio being transcribed.")
    status: str = Field(default="processing", description="queued | processing | completed | error.")
    error: Optional[str] = Field(default=None, description="Error string when status=error.")
    language_code: str = Field(default="en_us", description="Requested language code.")
    language_confidence: float = Field(default=0.99, ge=0.0, le=1.0, description="Language detection confidence.")
    text: Optional[str] = Field(default=None, description="Verbatim transcript text.")
    words: Optional[List[Word]] = Field(default=None, description="Word objects with millisecond timings.")
    utterances: Optional[List[Utterance]] = Field(default=None, description="Speaker-separated utterances.")
    confidence: Optional[float] = Field(default=None, description="Overall transcript confidence.")
    audio_duration: float = Field(default=0.0, ge=0.0, description="Audio length in seconds.")
    speaker_labels: bool = Field(default=True, description="Request option.")
    punctuate: bool = Field(default=True, description="Request option.")
    format_text: bool = Field(default=True, description="Request option.")
    language_model: str = Field(default="assemblyai_default", description="AssemblyAI model name.")
    acoustic_model: str = Field(default="assemblyai_default", description="AssemblyAI model name.")
    lines: Optional[List[TranscriptLine]] = Field(default=None, description="Time-coded lines built from the job.")
    polls: int = Field(default=0, ge=0, description="Number of polls already performed.")


class IndexPoint(BaseModel):
    """An OHMS index segment (time-coded table of contents)."""
    point_id: str = Field(..., description="Persistent index point identifier, e.g. PT-003.")
    interview_id: str = Field(..., description="Ref to the owning Interview.")
    time: str = Field(..., description="Segment start time HH:MM:SS.")
    title: str = Field(default="", description="Segment title.")
    keywords: List[str] = Field(default=[], description="Thesaurus keyword terms.")
    subjects: List[str] = Field(default=[], description="LCSH-style subject terms.")
    partial_transcript: str = Field(default="", description="Lead-in quote from the transcript.")
    synopsis: str = Field(default="", description="Segment summary.")
    gps: str = Field(default="", description="Optional lat,lon.")
    hyperlink: str = Field(default="", description="Optional related URL.")
    linked_person_ids: List[str] = Field(default=[], description="Person refs for family-tree linkage.")
    created_day: int = Field(default=1, ge=1, description="Day the point was created.")


class TranscriptNote(BaseModel):
    """An editable research note pinned to a timecode."""
    note_id: str = Field(..., description="Persistent note identifier.")
    interview_id: str = Field(..., description="Ref to the owning Interview.")
    timecode: str = Field(default="00:00:00", description="Transcript timecode HH:MM:SS.")
    text: str = Field(default="", description="Note text.")
    tag: str = Field(default="", description="Tag from the project tag vocabulary.")
    linked_person_id: Optional[str] = Field(default=None, description="Optional Person ref.")
    created_day: int = Field(default=1, ge=1, description="Day the note was created.")
    edited: bool = Field(default=False, description="Whether the note has been edited.")


class ThesaurusEntry(BaseModel):
    """A controlled-vocabulary term for keywords/subjects."""
    term: str = Field(..., description="Controlled vocabulary term.")
    type: str = Field(default="keyword", description="keyword | subject.")
    description: str = Field(default="", description="Human-readable description.")


class VoiceTreeState(BaseModel):
    """Top-level scenario model holding the full archive state."""
    state: ArchiveState = Field(default_factory=ArchiveState, description="Global run state.")
    persons: Dict[str, Person] = Field(default_factory=lambda: _seed_persons(), description="Persons keyed by person_id.")
    relationships: Dict[str, Relationship] = Field(default_factory=lambda: _seed_relationships(), description="Relationships keyed by relationship_id.")
    interviews: Dict[str, Interview] = Field(default={}, description="Interviews keyed by interview_id.")
    assets: Dict[str, AudioAsset] = Field(default={}, description="Audio assets keyed by asset_id.")
    jobs: Dict[str, TranscriptionJob] = Field(default={}, description="Transcription jobs keyed by job_id.")
    transcripts: Dict[str, Transcript] = Field(default={}, description="Transcripts keyed by transcript_id.")
    index_points: Dict[str, IndexPoint] = Field(default={}, description="Index points keyed by point_id.")
    notes: Dict[str, TranscriptNote] = Field(default={}, description="Notes keyed by note_id.")
    thesaurus: Dict[str, ThesaurusEntry] = Field(default_factory=lambda: _seed_thesaurus(), description="Thesaurus keyed by term.")


DATABASE_SCHEMA = [
    ArchiveState,
    Ref,
    NamePart,
    NameForm,
    PersonName,
    DateValue,
    PlaceNormalization,
    PlaceValue,
    PersonFact,
    DisplayInfo,
    Person,
    Relationship,
    Interview,
    AudioAsset,
    Word,
    Utterance,
    TranscriptLine,
    Transcript,
    TranscriptionJob,
    IndexPoint,
    TranscriptNote,
    ThesaurusEntry,
    VoiceTreeState,
]


# ---------------------------------------------------------------------------
# Seed data factories (pure, deterministic)
# ---------------------------------------------------------------------------

KEYWORD_TERMS = [
    "childhood", "immigration", "engineering", "education", "family", "career",
    "san_francisco", "chicago", "philippines", "cebu", "baguio", "world_war_two",
    "housing", "structural_engineering", "seismic_retrofit", "grandmother",
    "grandfather", "parents", "siblings", "college", "first_job", "citizenship",
]

SUBJECT_TERMS = [
    "Immigrants—United States—Biography",
    "Filipino Americans—Illinois—Chicago",
    "Women engineers—United States",
    "Structural engineering—California",
    "Oral history",
    "Families—United States",
    "Emigration and immigration—Philippines",
]


def _seed_persons() -> Dict[str, Person]:
    def make(person_id, given, surname, display_name, gender, birth_date, birth_place, living, role, bio, death_hint=None):
        gender_uri = f"http://gedcomx.org/{gender}"
        full_text = display_name or f"{given} {surname}"
        facts = []
        if birth_date or birth_place:
            facts.append(PersonFact(
                type="http://gedcomx.org/Birth",
                date=DateValue(original=birth_date or "", formal=f"+{birth_date}" if birth_date else ""),
                place=PlaceValue(original=birth_place or "", normalized=[]),
            ))
        if not living and death_hint:
            facts.append(PersonFact(
                type="http://gedcomx.org/Death",
                date=DateValue(original=death_hint, formal=f"+{death_hint}" if death_hint else ""),
                place=PlaceValue(original="", normalized=[]),
            ))
        lifespan = birth_date if living else (f"{birth_date} - Dead" if birth_date else "Dead")
        display = DisplayInfo(
            name=full_text,
            gender=gender,
            lifespan=lifespan,
            birthDate=birth_date or "",
            birthPlace=birth_place or "",
            deathDate=death_hint or "",
        )
        return Person(
            person_id=person_id,
            living=living,
            private=living,
            gender=gender_uri,
            names=[PersonName(
                type="http://gedcomx.org/BirthName",
                preferred=True,
                nameForms=[NameForm(
                    fullText=full_text,
                    parts=[
                        NamePart(type="http://gedcomx.org/Given", value=given),
                        NamePart(type="http://gedcomx.org/Surname", value=surname),
                    ],
                )],
            )],
            facts=facts,
            display=display,
            identifiers={"http://gedcomx.org/Persistent": [f"https://familysearch.org/ark:/61903/4:1:{person_id}"]},
            role=role,
            bio=bio,
        )

    persons = {}
    persons["ABUE-3X1"] = make(
        "ABUE-3X1", "Elena", "Alvarez", "Elena Alvarez (née Ocampo)", "Female",
        "1932", "Cebu, Philippines", False, "family_member",
        "Matriarch and primary immigration-story narrator; born in Cebu, Philippines, 1932; immigrated via Honolulu in 1952; lived in San Francisco.",
    )
    persons["ABUE-9Q2"] = make(
        "ABUE-9Q2", "Joaquin", "Alvarez", "Joaquin Alvarez", "Male",
        "1928", "Manila, Philippines", False, "family_member",
        "Grandfather; born in Manila, Philippines, 1928; immigrated to San Francisco in the late 1940s; worked in the shipyards.",
    )
    persons["MAR-2T8"] = make(
        "MAR-2T8", "Marisol", "Alvarez", "Marisol Alvarez", "Female",
        "1956", "San Francisco, CA", True, "family_member",
        "Mother of Maya and Lucas; born in San Francisco, 1956; daughter of Elena and Joaquin.",
    )
    persons["DAV-7C4"] = make(
        "DAV-7C4", "David", "Chen", "David Chen", "Male",
        "1954", "Oakland, CA", True, "family_member",
        "Father of Maya and Lucas; born in Oakland, 1954; engineer with a drafting table in the basement.",
    )
    persons["MAY-4K9"] = make(
        "MAY-4K9", "Maya", "Alvarez", "Maya Alvarez", "Female",
        "1985", "Chicago, IL", True, "narrator",
        "Narrator of the 2024 oral history session; born in Chicago, 1985; structural engineer in California.",
    )
    persons["LUC-1F5"] = make(
        "LUC-1F5", "Lucas", "Alvarez", "Lucas Alvarez", "Male",
        "1988", "Chicago, IL", True, "family_member",
        "Maya's younger brother; born in Chicago, 1988.",
    )
    persons["ETH-6P3"] = make(
        "ETH-6P3", "Ethan", "Park", "Ethan Park", "Male",
        "1983", "Seattle, WA", True, "family_member",
        "Maya's spouse; born in Seattle, 1983.",
    )
    persons["OCA-8H1"] = make(
        "OCA-8H1", "Remedios", "Ocampo", "Remedios Ocampo", "Female",
        "1908", "Baguio, Philippines", False, "family_member",
        "Great-grandmother; born in Baguio, Philippines, 1908; mentioned during the interview; not yet linked as Elena's parent.",
    )
    return persons


def _seed_relationships() -> Dict[str, Relationship]:
    def ref(pid):
        return Ref(resource=f"https://api.familysearch.org/platform/tree/persons/{pid}", resourceId=pid)

    rels = {
        "R01-3456": Relationship(relationship_id="R01-3456", kind="couple", spouse1=ref("ABUE-3X1"), spouse2=ref("ABUE-9Q2")),
        "R02-3457": Relationship(relationship_id="R02-3457", kind="childAndParents", parent1=ref("ABUE-3X1"), parent2=ref("ABUE-9Q2"), child=ref("MAR-2T8")),
        "R03-3458": Relationship(relationship_id="R03-3458", kind="couple", spouse1=ref("MAR-2T8"), spouse2=ref("DAV-7C4")),
        "R04-3459": Relationship(relationship_id="R04-3459", kind="childAndParents", parent1=ref("MAR-2T8"), parent2=ref("DAV-7C4"), child=ref("MAY-4K9")),
        "R05-3460": Relationship(relationship_id="R05-3460", kind="childAndParents", parent1=ref("MAR-2T8"), parent2=ref("DAV-7C4"), child=ref("LUC-1F5")),
        "R06-3461": Relationship(relationship_id="R06-3461", kind="couple", spouse1=ref("MAY-4K9"), spouse2=ref("ETH-6P3")),
    }
    return rels


def _seed_thesaurus() -> Dict[str, ThesaurusEntry]:
    d = {}
    for t in KEYWORD_TERMS:
        d[t] = ThesaurusEntry(term=t, type="keyword", description=f"Keyword term '{t}'.")
    for t in SUBJECT_TERMS:
        d[t] = ThesaurusEntry(term=t, type="subject", description=f"Subject term '{t}'.")
    return d


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class VoiceTree:
    """A family oral-history recording and transcription archive."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = VoiceTreeState(**config)

    # -- internal helpers -------------------------------------------------

    def _begin_call(self, mutating: bool = False) -> Optional[str]:
        """Meter a tool call; returns an error string when the call is refused."""
        if self.config.state.total_calls >= 250:
            return "Call limit exceeded."
        self.config.state.total_calls += 1
        if mutating:
            if self.config.state.session_status == "planned":
                self.config.state.session_status = "in_progress"
            if not self.config.state.is_active:
                return "Session inactive."
        return None

    def _promote(self, interview: Interview, new_status: str) -> None:
        """Advance an interview's workflow_status only forward through the OHMS sequence."""
        if new_status in WORKFLOW_ORDER and WORKFLOW_ORDER.index(new_status) > WORKFLOW_ORDER.index(interview.workflow_status):
            interview.workflow_status = new_status

    def _tc_to_sec(self, tc: Optional[str]) -> Optional[int]:
        """Convert HH:MM:SS to integer seconds, or None when invalid."""
        if not tc:
            return None
        try:
            h, m, s = tc.split(":")
            return int(h) * 3600 + int(m) * 60 + int(s)
        except Exception:
            return None

    def _sec_to_tc(self, sec: int) -> str:
        """Convert integer seconds to HH:MM:SS."""
        h = int(sec // 3600)
        m = int((sec % 3600) // 60)
        s = int(sec % 60)
        return f"{h:02d}:{m:02d}:{s:02d}"

    def _checksum(self, value: str) -> str:
        """Deterministic md5 hex digest."""
        return hashlib.md5(value.encode("utf-8")).hexdigest()

    def _format_uuid(self, hexdigest: str) -> str:
        """Format a 32-char hex digest as a UUID string."""
        return f"{hexdigest[0:8]}-{hexdigest[8:12]}-{hexdigest[12:16]}-{hexdigest[16:20]}-{hexdigest[20:32]}"

    def _ref(self, pid: str) -> Ref:
        return Ref(resource=f"https://api.familysearch.org/platform/tree/persons/{pid}", resourceId=pid)

    def _person_name(self, pid: str) -> str:
        p = self.config.persons.get(pid)
        if p is not None:
            return p.display.name or pid
        return pid

    def _media_duration_sec(self, interview: Interview) -> Optional[float]:
        """Media duration used for index/sync range checks."""
        if interview.duration:
            s = self._tc_to_sec(interview.duration)
            if s is not None:
                return float(s)
        if interview.transcript and interview.transcript in self.config.transcripts:
            return self.config.transcripts[interview.transcript].audio_duration
        return None

    def _is_ancestor(self, ancestor_id: str, person_id: str) -> bool:
        """True when ancestor_id is an ancestor of person_id in the current tree."""
        if ancestor_id == person_id:
            return True
        visited = set()
        stack = [person_id]
        while stack:
            cur = stack.pop()
            if cur in visited:
                continue
            visited.add(cur)
            for rel in self.config.relationships.values():
                if rel.kind != "childAndParents" or rel.child is None:
                    continue
                if rel.child.resourceId == cur:
                    for p in (rel.parent1, rel.parent2):
                        if p is not None:
                            if p.resourceId == ancestor_id:
                                return True
                            if p.resourceId not in visited:
                                stack.append(p.resourceId)
        return False

    # -- view builders ----------------------------------------------------

    def _interview_view(self, iv: Interview) -> dict:
        return {
            "interview_id": iv.interview_id,
            "accession_number": iv.accession_number,
            "title": iv.title,
            "date": iv.date or None,
            "collection_id": iv.collection_id,
            "collection": iv.collection,
            "series_id": iv.series_id,
            "series": iv.series,
            "interviewer": iv.interviewer,
            "interviewee": iv.interviewee,
            "language": iv.language,
            "summary": iv.summary,
            "keywords": iv.keywords,
            "subjects": iv.subjects,
            "fmt": iv.fmt,
            "media_host": iv.media_host,
            "media_url": iv.media_url,
            "duration": iv.duration,
            "usage_statement": iv.usage_statement,
            "rights_statement": iv.rights_statement,
            "user_notes": iv.user_notes,
            "workflow_status": iv.workflow_status,
            "release_form": iv.release_form,
            "transcript": iv.transcript,
            "index": iv.index,
            "notes": iv.notes,
        }

    def _person_view(self, p: Person) -> dict:
        return {
            "id": p.person_id,
            "living": p.living,
            "private": p.private,
            "gender": {"type": p.gender},
            "identifiers": p.identifiers,
            "names": [n.model_dump() for n in p.names],
            "facts": [f.model_dump() for f in p.facts],
            "display": p.display.model_dump(),
            "role": p.role,
            "bio": p.bio,
        }

    def _relationship_view(self, rel: Relationship) -> dict:
        return {
            "relationship_id": rel.relationship_id,
            "kind": rel.kind,
            "parent1": rel.parent1.model_dump() if rel.parent1 else None,
            "parent2": rel.parent2.model_dump() if rel.parent2 else None,
            "child": rel.child.model_dump() if rel.child else None,
            "spouse1": rel.spouse1.model_dump() if rel.spouse1 else None,
            "spouse2": rel.spouse2.model_dump() if rel.spouse2 else None,
            "source_description": rel.source_description,
        }

    def _asset_view(self, asset: AudioAsset) -> dict:
        return {
            "asset_id": asset.asset_id,
            "interview_id": asset.interview_id,
            "segment_label": asset.segment_label,
            "file_name": asset.file_name,
            "format": asset.format,
            "duration_sec": asset.duration_sec,
            "sample_rate": asset.sample_rate,
            "bitrate_kbps": asset.bitrate_kbps,
            "file_size_mb": asset.file_size_mb,
            "checksum": asset.checksum,
            "url": asset.url,
            "created_day": asset.created_day,
        }

    def _point_view(self, point: IndexPoint, warning: Optional[str] = None) -> dict:
        return {
            "point_id": point.point_id,
            "interview_id": point.interview_id,
            "time": point.time,
            "title": point.title,
            "keywords": point.keywords,
            "subjects": point.subjects,
            "partial_transcript": point.partial_transcript,
            "synopsis": point.synopsis,
            "gps": point.gps,
            "hyperlink": point.hyperlink,
            "linked_person_ids": point.linked_person_ids,
            "created_day": point.created_day,
            "warning": warning,
        }

    def _job_view(self, job: TranscriptionJob) -> dict:
        base = {
            "id": job.job_id,
            "language_model": job.language_model,
            "acoustic_model": job.acoustic_model,
            "language_code": job.language_code,
            "status": job.status,
            "audio_url": job.audio_url,
            "text": job.text,
            "words": [w.model_dump() for w in job.words] if job.words is not None else None,
            "confidence": job.confidence,
            "audio_duration": int(job.audio_duration) if float(job.audio_duration).is_integer() else round(job.audio_duration, 2),
            "punctuate": job.punctuate,
            "format_text": job.format_text,
            "speaker_labels": job.speaker_labels,
        }
        if job.status == "error":
            base["error"] = job.error
        if job.utterances is not None:
            base["utterances"] = [u.model_dump() for u in job.utterances]
        else:
            base["utterances"] = None
        return base

    def _submit_view(self, job: TranscriptionJob) -> dict:
        base = {
            "id": job.job_id,
            "language_model": job.language_model,
            "acoustic_model": job.acoustic_model,
            "language_code": job.language_code,
            "status": job.status,
            "audio_url": job.audio_url,
            "text": None,
            "words": None,
            "confidence": None,
            "audio_duration": int(job.audio_duration) if float(job.audio_duration).is_integer() else round(job.audio_duration, 2),
            "punctuate": job.punctuate,
            "format_text": job.format_text,
            "speaker_labels": job.speaker_labels,
        }
        if job.status == "error":
            base["error"] = job.error
        return base

    # -- ASR machinery (hidden) -------------------------------------------

    def _replace_token(self, token: str) -> str:
        """Apply a deterministic mis-transcription to a single token."""
        leading = ""
        trailing = ""
        while token and token[0] in string.punctuation:
            leading += token[0]
            token = token[1:]
        while token and token[-1] in string.punctuation:
            trailing = token[-1] + trailing
            token = token[:-1]
        if not token:
            return leading + trailing
        clean = token.lower()
        rep = HOTSPOT_ERRORS.get(clean)
        if rep is None:
            return leading + token + trailing
        if token[0].isupper():
            rep = rep[0].upper() + rep[1:]
        return leading + rep + trailing

    def _corrupt_line(self, text: str, quality: float, line_idx: int, seed: str,
                      start: float, end: float, speaker: str):
        """Return (corrupted_text, words, speaker) for one transcript line."""
        tokens = text.split()
        n = len(tokens)
        rng_swap = random.Random(f"{seed}:swap:{line_idx}")
        swap = rng_swap.random() < (0.04 if quality >= 0.9 else 0.12)
        out_sp = ("Interviewee" if speaker == "Interviewer" else "Interviewer") if swap else speaker
        label = "A" if out_sp == "Interviewer" else "B"
        words = []
        for j, tok in enumerate(tokens):
            clean = tok.strip(string.punctuation).lower()
            is_hot = clean in HOTSPOT_ERRORS
            if is_hot:
                rngw = random.Random(f"{seed}:w:{line_idx}:{j}")
                prob = {0.95: 0.8, 0.8: 0.9, 0.55: 1.0}.get(round(quality, 2), 0.7)
                if rngw.random() < prob:
                    tok = self._replace_token(tok)
                conf = round(min(0.85, 0.45 + quality * 0.35), 5)
            else:
                conf = round(min(0.99999, 0.90 + quality * 0.09), 5)
            seg = (end - start) / max(1, n)
            ws = int(round((start + j * seg) * 1000))
            we = int(round((start + (j + 1) * seg) * 1000))
            words.append(Word(text=tok, start=ws, end=we, confidence=conf, speaker=label))
        corr_text = " ".join(w.text for w in words)
        return corr_text, words, out_sp

    def _finalize_job(self, job: TranscriptionJob) -> None:
        """Generate words/utterances/text for a completed job."""
        asset = self.config.assets.get(job.asset_id)
        quality = asset.audio_quality if asset is not None else 0.95
        duration = job.audio_duration
        included = [gt for gt in GROUND_TRUTH_LINES
                    if self._tc_to_sec(gt[0]) is not None and self._tc_to_sec(gt[0]) <= duration]
        if not included:
            included = [GROUND_TRUTH_LINES[0]]
        lines = []
        all_words = []
        for i, (tc, sp, txt) in enumerate(included):
            start = self._tc_to_sec(tc)
            if i + 1 < len(included):
                end = self._tc_to_sec(included[i + 1][0])
            else:
                end = min(duration, start + 20)
            if end <= start:
                end = start + 1
            corr_text, words, out_sp = self._corrupt_line(txt, quality, i, job.job_id, start, end, sp)
            lines.append(TranscriptLine(timecode=tc, speaker=out_sp, text=corr_text))
            all_words.extend(words)
        utterances = []
        if job.speaker_labels and all_words:
            current = [all_words[0]]
            for w in all_words[1:]:
                if w.speaker == current[-1].speaker:
                    current.append(w)
                else:
                    utterances.append(self._make_utterance(current))
                    current = [w]
            utterances.append(self._make_utterance(current))
        job.text = " ".join(w.text for w in all_words)
        job.words = all_words
        job.utterances = utterances or None
        job.confidence = round(sum(w.confidence for w in all_words) / max(1, len(all_words)), 5)
        job.lines = lines
        job.status = "completed"

    def _make_utterance(self, words: List[Word]) -> Utterance:
        return Utterance(
            confidence=round(sum(w.confidence for w in words) / len(words), 5),
            end=words[-1].end,
            speaker=words[0].speaker,
            start=words[0].start,
            text=" ".join(w.text for w in words),
            words=words,
        )

    def _maybe_set_transcript(self, job: TranscriptionJob) -> None:
        """Populate/replace the interview Transcript from a completed job."""
        interview = self.config.interviews.get(job.interview_id)
        if interview is None or not job.lines:
            return
        existing = self.config.transcripts.get(interview.transcript) if interview.transcript else None
        if existing is not None and existing.source == "edited":
            return
        if existing is not None and existing.audio_duration >= job.audio_duration:
            return
        tr_id = existing.transcript_id if existing else f"TR-{len(self.config.transcripts) + 1:03d}"
        lines = [TranscriptLine(timecode=l.timecode, speaker=l.speaker, text=l.text) for l in job.lines]
        original_text = "\n".join(f"[{l.timecode}] {l.speaker}: {l.text}" for l in job.lines)
        if existing is None:
            tr = Transcript(
                transcript_id=tr_id,
                interview_id=interview.interview_id,
                source="auto",
                lines=lines,
                original_text=original_text,
                audio_duration=job.audio_duration,
            )
            self.config.transcripts[tr_id] = tr
        else:
            existing.lines = lines
            existing.original_text = original_text
            existing.edited_text = ""
            existing.source = "auto"
            existing.sync_status = "unsynced"
            existing.version = 1
            existing.audio_duration = job.audio_duration
        interview.transcript = tr_id
        self._promote(interview, "transcription_completed")

    # -- scoring ----------------------------------------------------------

    def _metadata_score(self, iv: Interview) -> float:
        checks = [
            bool(iv.title),
            bool(iv.fmt),
            bool(iv.media_url),
            bool(iv.interviewer),
            bool(iv.interviewee),
            bool(iv.date),
            bool(iv.summary),
            bool(iv.keywords),
            bool(iv.subjects),
            bool(iv.duration),
            bool(iv.usage_statement),
            bool(iv.rights_statement),
            iv.release_form,
        ]
        return round(100.0 * sum(1 for c in checks if c) / len(checks), 1)

    def _transcript_accuracy(self, iv: Interview) -> float:
        tr = self.config.transcripts.get(iv.transcript) if iv.transcript else None
        if tr is None or not tr.lines:
            return 0.0
        ref_tokens = []
        hyp_tokens = []
        for l in tr.lines:
            ref_tokens.extend(GROUND_TRUTH_BY_TIMECODE.get(l.timecode, l.text).split())
            hyp_tokens.extend(l.text.split())
        if not ref_tokens:
            return 0.0
        dist = _wer_tokens(ref_tokens, hyp_tokens)
        wer = dist / len(ref_tokens)
        return round(max(0.0, 100.0 * (1.0 - wer)), 1)

    def _point_topics(self, point: IndexPoint) -> set:
        blob = (" ".join(point.keywords) + " " + point.title + " " + point.partial_transcript).lower()
        topics = set()
        if "childhood" in blob:
            topics.add("childhood")
        if "immigration" in blob:
            topics.add("immigration")
        if "engineering" in blob:
            topics.add("engineering")
        return topics

    def _note_topics(self, note: TranscriptNote) -> set:
        blob = (note.tag + " " + note.text).lower()
        topics = set()
        if "childhood" in blob:
            topics.add("childhood")
        if "immigration" in blob:
            topics.add("immigration")
        if "engineering" in blob:
            topics.add("engineering")
        return topics

    def _index_coverage(self, iv: Interview) -> float:
        points = [self.config.index_points[pid] for pid in iv.index if pid in self.config.index_points]
        count = len(points)
        topics = {"childhood": False, "immigration": False, "engineering": False}
        for p in points:
            for t in self._point_topics(p):
                topics[t] = True
        count_score = min(1.0, count / 3.0)
        topic_score = sum(1 for v in topics.values() if v) / 3.0
        return round(100.0 * (0.5 * count_score + 0.5 * topic_score), 1)

    def _family_linkage(self, iv: Interview) -> float:
        total = 0
        correct = 0
        for pid in iv.index:
            p = self.config.index_points.get(pid)
            if p is None:
                continue
            topics = self._point_topics(p)
            if not topics:
                continue
            total += 1
            if any(t in TOPIC_EXPECTED_PERSONS and any(lp in TOPIC_EXPECTED_PERSONS[t] for lp in p.linked_person_ids) for t in topics):
                correct += 1
        for nid in iv.notes:
            n = self.config.notes.get(nid)
            if n is None:
                continue
            topics = self._note_topics(n)
            if not topics:
                continue
            total += 1
            if any(t in TOPIC_EXPECTED_PERSONS and n.linked_person_id in TOPIC_EXPECTED_PERSONS[t] for t in topics):
                correct += 1
        if total == 0:
            return 0.0
        return round(100.0 * correct / total, 1)

    # -- tools ------------------------------------------------------------

    @tool
    def read_brief(self) -> dict:
        """Return the project charter: deadline, budgets, initial family tree, and Maya's session brief.

        Args:
            (none)

        Returns:
            Dictionary describing the project and the required session topics.
        """
        err = self._begin_call(mutating=False)
        if err:
            return {"error": err}
        tree_persons = []
        for pid in sorted(self.config.persons.keys()):
            p = self.config.persons[pid]
            tree_persons.append({"person_id": pid, "name": p.display.name, "role": p.role})
        tree_relationships = []
        for rid in sorted(self.config.relationships.keys()):
            rel = self.config.relationships[rid]
            if rel.kind == "couple":
                tree_relationships.append({
                    "kind": "couple",
                    "person1_id": rel.spouse1.resourceId if rel.spouse1 else None,
                    "person2_id": rel.spouse2.resourceId if rel.spouse2 else None,
                })
            else:
                tree_relationships.append({
                    "kind": "childAndParents",
                    "parent1_id": rel.parent1.resourceId if rel.parent1 else None,
                    "parent2_id": rel.parent2.resourceId if rel.parent2 else None,
                    "child_id": rel.child.resourceId if rel.child else None,
                })
        return {
            "project": "Alvarez Family History Project",
            "deadline_day": 30,
            "transcription_minutes": 300.0,
            "storage_gb": 5.0,
            "call_limit": 250,
            "narrator": "MAY-4K9",
            "interviewer": "Jordan Rivera",
            "required_topics": ["childhood", "immigration stories", "engineering years"],
            "tree": {"persons": tree_persons, "relationships": tree_relationships},
        }

    @tool
    def get_status(self) -> dict:
        """Return a read-only snapshot of global state.

        Args:
            (none)

        Returns:
            Dictionary with current_day, total_calls, budgets, session and interview status.
        """
        err = self._begin_call(mutating=False)
        if err:
            return {"error": err}
        iv = None
        if self.config.interviews:
            iv = self.config.interviews[sorted(self.config.interviews.keys())[0]]
        tr = self.config.transcripts.get(iv.transcript) if iv and iv.transcript else None
        index_count = len(iv.index) if iv else 0
        day = self.config.state.current_day
        return {
            "current_day": int(day) if float(day).is_integer() else day,
            "total_calls": self.config.state.total_calls,
            "transcription_minutes": self.config.state.transcription_minutes,
            "storage_gb": self.config.state.storage_gb,
            "session_status": self.config.state.session_status,
            "workflow_status": iv.workflow_status if iv else "created",
            "index_point_count": index_count,
            "transcript_sync_status": tr.sync_status if tr else "unsynced",
            "tree_persons_count": len(self.config.persons),
            "is_active": self.config.state.is_active,
        }

    @tool
    def list_interviews(self) -> dict:
        """OHMS Interview Manager view.

        Args:
            (none)

        Returns:
            Dictionary with an interviews list of summary rows.
        """
        err = self._begin_call(mutating=False)
        if err:
            return {"error": err}
        rows = []
        for iv_id in sorted(self.config.interviews.keys()):
            iv = self.config.interviews[iv_id]
            tr = self.config.transcripts.get(iv.transcript) if iv.transcript else None
            rows.append({
                "title": iv.title,
                "accession_number": iv.accession_number,
                "collection_id": iv.collection_id,
                "series_id": iv.series_id,
                "fmt": iv.fmt,
                "has_index": bool(iv.index),
                "has_transcript": iv.transcript is not None,
                "synced": bool(tr and tr.sync_status == "synced"),
                "notes": iv.notes,
                "workflow_status": iv.workflow_status,
            })
        return {"interviews": rows}

    @tool
    def create_interview(
        self,
        title: Optional[str] = None,
        fmt: Optional[str] = None,
        accession_number: Optional[str] = None,
        date: Optional[str] = None,
        collection_id: Optional[str] = None,
        collection: Optional[str] = None,
        series_id: Optional[str] = None,
        series: Optional[str] = None,
        interviewer_id: Optional[str] = None,
        interviewee_id: Optional[str] = None,
    ) -> dict:
        """Create an OHMS Interview record (only title and fmt are required).

        Args:
            title: OHMS interview title.
            fmt: audio or video.
            accession_number: Optional accession number.
            date: Optional interview date YYYY-MM-DD.
            collection_id: Optional collection code.
            collection: Optional collection name.
            series_id: Optional series code.
            series: Optional series name.
            interviewer_id: Optional person id of the interviewer.
            interviewee_id: Optional person id of the narrator.

        Returns:
            The created interview record, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        if not title or not fmt:
            return {"error": "Title and media format are required."}
        if interviewer_id and interviewer_id not in self.config.persons:
            return {"error": "Person not found."}
        if interviewee_id and interviewee_id not in self.config.persons:
            return {"error": "Person not found."}
        seq = len(self.config.interviews) + 1
        iv_id = f"INT-{seq:04d}"
        if not accession_number:
            accession_number = f"2024OH{seq:03d}"
        iv = Interview(
            interview_id=iv_id,
            accession_number=accession_number,
            title=title,
            fmt=fmt,
            date=date or "",
            collection_id=collection_id or "",
            collection=collection or "",
            series_id=series_id or "",
            series=series or "",
            interviewer=interviewer_id or "",
            interviewee=interviewee_id or "",
            workflow_status="created",
        )
        self.config.interviews[iv_id] = iv
        return self._interview_view(iv)

    @tool
    def update_interview_metadata(
        self,
        interview_id: Optional[str] = None,
        date: Optional[str] = None,
        collection_id: Optional[str] = None,
        collection: Optional[str] = None,
        series_id: Optional[str] = None,
        series: Optional[str] = None,
        interviewer_id: Optional[str] = None,
        interviewee_id: Optional[str] = None,
        language: Optional[str] = None,
        summary: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        subjects: Optional[List[str]] = None,
        duration: Optional[str] = None,
        usage_statement: Optional[str] = None,
        rights_statement: Optional[str] = None,
        media_host: Optional[str] = None,
        media_url: Optional[str] = None,
        release_form: Optional[bool] = None,
        accession_number: Optional[str] = None,
    ) -> dict:
        """Edit OHMS Metadata Module fields of an Interview.

        Args:
            interview_id: Target interview.
            date: Interview date YYYY-MM-DD.
            collection_id: Collection code.
            collection: Collection name.
            series_id: Series code.
            series: Series name.
            interviewer_id: Person id of the interviewer.
            interviewee_id: Person id of the interviewee.
            language: Language code.
            summary: Interview summary.
            keywords: Thesaurus keyword terms.
            subjects: Thesaurus subject terms.
            duration: Duration HH:MM:SS.
            usage_statement: OHMS usage statement.
            rights_statement: OHMS rights statement.
            media_host: local | soundcloud | vimeo | youtube.
            media_url: URL of hosted media.
            release_form: Whether a release form exists.
            accession_number: Accession number.

        Returns:
            The updated interview record, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        iv = self.config.interviews.get(interview_id) if interview_id else None
        if iv is None:
            return {"error": "Interview not found."}
        if keywords is not None:
            for t in keywords:
                entry = self.config.thesaurus.get(t)
                if entry is None or entry.type != "keyword":
                    return {"error": f"Keyword '{t}' not in project thesaurus."}
        if subjects is not None:
            for t in subjects:
                entry = self.config.thesaurus.get(t)
                if entry is None or entry.type != "subject":
                    return {"error": f"Subject '{t}' not in project thesaurus."}
        updates = {
            "date": date,
            "collection_id": collection_id,
            "collection": collection,
            "series_id": series_id,
            "series": series,
            "interviewer": interviewer_id,
            "interviewee": interviewee_id,
            "language": language,
            "summary": summary,
            "keywords": keywords,
            "subjects": subjects,
            "duration": duration,
            "usage_statement": usage_statement,
            "rights_statement": rights_statement,
            "media_host": media_host,
            "media_url": media_url,
            "release_form": release_form,
            "accession_number": accession_number,
        }
        for key, value in updates.items():
            if value is not None:
                setattr(iv, key, value)
        if iv.title and iv.fmt and iv.media_url and iv.interviewer and iv.interviewee and iv.date:
            self._promote(iv, "metadata_complete")
        return self._interview_view(iv)

    @tool
    def add_person(
        self,
        given_name: Optional[str] = None,
        surname: Optional[str] = None,
        gender: Optional[str] = None,
        birth_date: Optional[str] = None,
        birth_place: Optional[str] = None,
        living: Optional[bool] = None,
        facts: Optional[list] = None,
        role: Optional[str] = None,
    ) -> dict:
        """Add a Person to the family tree in GEDCOM X shape.

        Args:
            given_name: Given name (required).
            surname: Surname (required).
            gender: http://gedcomx.org/Male | Female | Unknown.
            birth_date: Birth date string.
            birth_place: Birth place string.
            living: True for a living person.
            facts: Optional GEDCOM X fact objects.
            role: narrator | interviewer | family_member.

        Returns:
            The created Person, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        if not given_name or not surname:
            return {"error": "Given and surname are required."}
        is_living = True if living is None else living
        gender_short = "Unknown"
        if gender:
            for g in ("Male", "Female", "Unknown"):
                if gender.endswith(g):
                    gender_short = g
                    break
        seq = len(self.config.persons) + 1
        pid = f"NEW-{seq:04d}"
        full_text = f"{given_name} {surname}"
        person_facts = []
        if birth_date or birth_place:
            person_facts.append(PersonFact(
                type="http://gedcomx.org/Birth",
                date=DateValue(original=birth_date or "", formal=f"+{birth_date}" if birth_date else ""),
                place=PlaceValue(original=birth_place or "", normalized=[]),
            ))
        for f in facts or []:
            if not isinstance(f, dict):
                continue
            person_facts.append(PersonFact(
                type=f.get("type", "http://gedcomx.org/Birth"),
                date=DateValue(
                    original=(f.get("date") or {}).get("original", ""),
                    formal=(f.get("date") or {}).get("formal", ""),
                ),
                place=PlaceValue(
                    original=(f.get("place") or {}).get("original", ""),
                    normalized=[PlaceNormalization(**pn) for pn in (f.get("place") or {}).get("normalized", [])],
                ),
            ))
        lifespan = (birth_date or "") if is_living else (f"{birth_date} - Dead" if birth_date else "Dead")
        p = Person(
            person_id=pid,
            living=is_living,
            private=is_living,
            gender=f"http://gedcomx.org/{gender_short}",
            names=[PersonName(
                type="http://gedcomx.org/BirthName",
                preferred=True,
                nameForms=[NameForm(
                    fullText=full_text,
                    parts=[
                        NamePart(type="http://gedcomx.org/Given", value=given_name),
                        NamePart(type="http://gedcomx.org/Surname", value=surname),
                    ],
                )],
            )],
            facts=person_facts,
            display=DisplayInfo(
                name=full_text,
                gender=gender_short,
                lifespan=lifespan,
                birthDate=birth_date or "",
                birthPlace=birth_place or "",
                deathDate="",
            ),
            identifiers={"http://gedcomx.org/Persistent": [f"https://familysearch.org/ark:/61903/4:1:{pid}"]},
            role=role or "family_member",
            bio="",
        )
        self.config.persons[pid] = p
        return self._person_view(p)

    @tool
    def get_family_tree(self) -> dict:
        """Return the complete family-tree outline.

        Args:
            (none)

        Returns:
            Dictionary with persons, childAndParentsRelationships, and coupleRelationships.
        """
        err = self._begin_call(mutating=False)
        if err:
            return {"error": err}
        persons = [self._person_view(self.config.persons[pid]) for pid in sorted(self.config.persons.keys())]
        child_parents = []
        couples = []
        for rid in sorted(self.config.relationships.keys()):
            rel = self.config.relationships[rid]
            if rel.kind == "childAndParents":
                child_parents.append({
                    "id": rel.relationship_id,
                    "parent1": rel.parent1.model_dump() if rel.parent1 else None,
                    "parent2": rel.parent2.model_dump() if rel.parent2 else None,
                    "child": rel.child.model_dump() if rel.child else None,
                })
            else:
                couples.append({
                    "id": rel.relationship_id,
                    "spouse1": rel.spouse1.model_dump() if rel.spouse1 else None,
                    "spouse2": rel.spouse2.model_dump() if rel.spouse2 else None,
                })
        return {"persons": persons, "childAndParentsRelationships": child_parents, "coupleRelationships": couples}

    @tool
    def add_child_parent_relationship(
        self,
        parent1_id: Optional[str] = None,
        parent2_id: Optional[str] = None,
        child_id: Optional[str] = None,
    ) -> dict:
        """Create a childAndParents edge.

        Args:
            parent1_id: First parent person id.
            parent2_id: Second parent person id, or None.
            child_id: Child person id.

        Returns:
            The created relationship, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        for pid in (parent1_id, parent2_id, child_id):
            if pid and pid not in self.config.persons:
                return {"error": "Person not found."}
        new_parents = {parent1_id, parent2_id}
        for rel in self.config.relationships.values():
            if rel.kind != "childAndParents":
                continue
            if rel.child is None or rel.child.resourceId != child_id:
                continue
            rel_parents = {
                rel.parent1.resourceId if rel.parent1 else None,
                rel.parent2.resourceId if rel.parent2 else None,
            }
            if rel_parents == new_parents:
                return {"error": "Relationship already exists."}
        for pid in (parent1_id, parent2_id):
            if pid and self._is_ancestor(child_id or "", pid):
                return {"error": "Relationship would create a cycle."}
        seq = len(self.config.relationships) + 1
        rel_id = f"R{seq:02d}-{3455 + seq:04d}"
        rel = Relationship(
            relationship_id=rel_id,
            kind="childAndParents",
            parent1=self._ref(parent1_id) if parent1_id else None,
            parent2=self._ref(parent2_id) if parent2_id else None,
            child=self._ref(child_id) if child_id else None,
            source_description="",
        )
        self.config.relationships[rel_id] = rel
        return self._relationship_view(rel)

    @tool
    def add_couple_relationship(
        self,
        person1_id: Optional[str] = None,
        person2_id: Optional[str] = None,
    ) -> dict:
        """Create a couple (spouse) edge.

        Args:
            person1_id: First spouse person id.
            person2_id: Second spouse person id.

        Returns:
            The created relationship, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        for pid in (person1_id, person2_id):
            if pid and pid not in self.config.persons:
                return {"error": "Person not found."}
        if person1_id == person2_id:
            return {"error": "Relationship already exists."}
        pair = {person1_id, person2_id}
        for rel in self.config.relationships.values():
            if rel.kind != "couple":
                continue
            rel_pair = {
                rel.spouse1.resourceId if rel.spouse1 else None,
                rel.spouse2.resourceId if rel.spouse2 else None,
            }
            if rel_pair == pair:
                return {"error": "Relationship already exists."}
        if self._is_ancestor(person1_id or "", person2_id or "") or self._is_ancestor(person2_id or "", person1_id or ""):
            return {"error": "Relationship would create a cycle."}
        seq = len(self.config.relationships) + 1
        rel_id = f"R{seq:02d}-{3455 + seq:04d}"
        rel = Relationship(
            relationship_id=rel_id,
            kind="couple",
            spouse1=self._ref(person1_id) if person1_id else None,
            spouse2=self._ref(person2_id) if person2_id else None,
            source_description="",
        )
        self.config.relationships[rel_id] = rel
        return self._relationship_view(rel)

    @tool
    def upload_audio(
        self,
        interview_id: Optional[str] = None,
        file_name: Optional[str] = None,
        format: Optional[str] = None,
        duration_sec: Optional[float] = None,
        file_size_mb: Optional[float] = None,
        url: Optional[str] = None,
    ) -> dict:
        """Store an AudioAsset for an interview and deduct storage.

        Args:
            interview_id: Owning interview.
            file_name: File name.
            format: wav or mp3.
            duration_sec: Duration in seconds.
            file_size_mb: Storage size in MB.
            url: Hosted audio URL.

        Returns:
            The stored asset, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        iv = self.config.interviews.get(interview_id) if interview_id else None
        if iv is None:
            return {"error": "Interview not found."}
        size = file_size_mb if file_size_mb is not None else 0.0
        if self.config.state.storage_gb * 1024.0 < size:
            return {"error": "Storage limit exceeded."}
        seq = len(self.config.assets) + 1
        asset_id = f"AUD-{seq:03d}"
        created_day = int(self.config.state.current_day)
        asset = AudioAsset(
            asset_id=asset_id,
            interview_id=iv.interview_id,
            file_name=file_name or f"{iv.accession_number}_a{seq}.mp3",
            format=format or "mp3",
            duration_sec=duration_sec or 0.0,
            sample_rate=44100,
            bitrate_kbps=128,
            file_size_mb=size,
            checksum=self._checksum(f"{iv.interview_id}:{file_name}:{duration_sec}:{created_day}"),
            url=url or "",
            audio_quality=0.95,
            created_day=created_day,
        )
        self.config.assets[asset_id] = asset
        self.config.state.storage_gb -= size / 1024.0
        self._promote(iv, "audio_recorded")
        return self._asset_view(asset)

    @tool
    def record_segment(
        self,
        interview_id: Optional[str] = None,
        segment_label: Optional[str] = None,
        duration_sec: Optional[float] = None,
        mic: Optional[str] = None,
    ) -> dict:
        """Simulate recording a take, consuming storage and advancing the day.

        Args:
            interview_id: Owning interview.
            segment_label: Label for the take.
            duration_sec: Recorded duration in seconds.
            mic: lavalier | built_in | ambient.

        Returns:
            The recorded asset, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        iv = self.config.interviews.get(interview_id) if interview_id else None
        if iv is None:
            return {"error": "Interview not found."}
        quality = {"lavalier": 0.95, "built_in": 0.8, "ambient": 0.55}.get(mic or "lavalier", 0.95)
        duration = duration_sec or 0.0
        bitrate = 128
        size = round(duration * bitrate / 8.0 / 1024.0, 2)
        if self.config.state.storage_gb * 1024.0 < size:
            return {"error": "Storage limit exceeded."}
        seq = len(self.config.assets) + 1
        asset_id = f"AUD-{seq:03d}"
        label = segment_label or f"s{seq}"
        file_name = f"{iv.accession_number}_{label}.mp3"
        url = f"https://archive.example.org/audio/{file_name}"
        created_day = int(self.config.state.current_day)
        asset = AudioAsset(
            asset_id=asset_id,
            interview_id=iv.interview_id,
            segment_label=label,
            file_name=file_name,
            format="mp3",
            duration_sec=duration,
            sample_rate=44100,
            bitrate_kbps=bitrate,
            file_size_mb=size,
            checksum=self._checksum(f"{iv.interview_id}:{file_name}:{duration}:{created_day}"),
            url=url,
            audio_quality=quality,
            created_day=created_day,
        )
        self.config.assets[asset_id] = asset
        self.config.state.storage_gb -= size / 1024.0
        self.config.state.current_day += 0.25
        self._promote(iv, "audio_recorded")
        return self._asset_view(asset)

    @tool
    def transcribe_audio(
        self,
        audio_url: Optional[str] = None,
        asset_id: Optional[str] = None,
        language_code: Optional[str] = "en_us",
        speaker_labels: Optional[bool] = True,
        punctuate: Optional[bool] = True,
        audio_start_from: Optional[float] = None,
        audio_end_at: Optional[float] = None,
    ) -> dict:
        """Submit an AssemblyAI-style async transcription job.

        Args:
            audio_url: URL of hosted audio, or provide asset_id instead.
            asset_id: Id of an existing AudioAsset whose url is used.
            language_code: Language code.
            speaker_labels: Request speaker-labeled utterances.
            punctuate: Add punctuation.
            audio_start_from: Optional start offset in milliseconds.
            audio_end_at: Optional end offset in milliseconds.

        Returns:
            The submitted TranscriptionJob, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        asset = None
        if asset_id:
            asset = self.config.assets.get(asset_id)
        elif audio_url:
            for a in self.config.assets.values():
                if a.url == audio_url:
                    asset = a
                    break
        if asset is None:
            return {"error": "Invalid audio URL."}
        if audio_url and not (audio_url.startswith("http://") or audio_url.startswith("https://")):
            return {"error": "Invalid audio URL."}
        start_s = (audio_start_from or 0.0) / 1000.0
        end_s = (audio_end_at / 1000.0) if audio_end_at is not None else asset.duration_sec
        effective = max(0.0, end_s - start_s)
        cost = effective / 60.0
        if self.config.state.transcription_minutes < cost:
            return {"error": "Insufficient transcription minutes."}
        seq = len(self.config.jobs) + 1
        job_id = self._format_uuid(self._checksum(f"{asset.interview_id}:{seq}:{asset.asset_id}"))
        has_active = any(
            j.status in ("queued", "processing") and j.interview_id == asset.interview_id
            for j in self.config.jobs.values()
        )
        status = "queued" if has_active else "processing"
        job = TranscriptionJob(
            job_id=job_id,
            interview_id=asset.interview_id,
            asset_id=asset.asset_id,
            audio_url=asset.url,
            status=status,
            language_code=language_code or "en_us",
            speaker_labels=bool(speaker_labels),
            punctuate=bool(punctuate),
            audio_duration=effective,
        )
        if effective < 10:
            job.status = "error"
            job.error = "Audio too short."
        elif asset.format not in ("wav", "mp3"):
            job.status = "error"
            job.error = "Unsupported format."
        self.config.state.transcription_minutes -= cost
        self.config.jobs[job_id] = job
        return self._submit_view(job)

    @tool
    def get_transcription(self, job_id: Optional[str] = None) -> dict:
        """Poll a TranscriptionJob and advance it through the pipeline.

        Args:
            job_id: TranscriptionJob id to poll.

        Returns:
            The full verbatim transcript object, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        job = self.config.jobs.get(job_id) if job_id else None
        if job is None:
            return {"error": "Not found"}
        if job.status == "queued":
            job.status = "processing"
        if job.status == "processing":
            job.polls += 1
            if job.polls >= 2:
                self._finalize_job(job)
                self._maybe_set_transcript(job)
        return self._job_view(job)

    @tool
    def edit_transcript(
        self,
        interview_id: Optional[str] = None,
        timecode: Optional[str] = None,
        word_index: Optional[int] = None,
        new_text: Optional[str] = None,
    ) -> dict:
        """Correct a transcript line at a timecode (or word index).

        Args:
            interview_id: Owning interview.
            timecode: Line timecode HH:MM:SS to correct.
            word_index: Alternative index of the word to correct.
            new_text: Replacement text for the line.

        Returns:
            The updated line, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        iv = self.config.interviews.get(interview_id) if interview_id else None
        if iv is None:
            return {"error": "Interview not found."}
        tr = self.config.transcripts.get(iv.transcript) if iv.transcript else None
        if tr is None:
            return {"error": "Timecode not in transcript."}
        line = None
        if timecode is not None:
            for l in tr.lines:
                if l.timecode == timecode:
                    line = l
                    break
        elif word_index is not None:
            idx = 0
            for l in tr.lines:
                n_tokens = len(l.text.split())
                if word_index < idx + n_tokens:
                    line = l
                    break
                idx += n_tokens
        if line is None or new_text is None:
            return {"error": "Timecode not in transcript."}
        line.text = new_text
        tr.source = "edited"
        tr.version += 1
        tr.edited_text = "\n".join(f"[{l.timecode}] {l.speaker}: {l.text}" for l in tr.lines)
        self._promote(iv, "transcript_edited")
        return {"timecode": line.timecode, "speaker": line.speaker, "text": line.text, "source": tr.source, "version": tr.version}

    @tool
    def sync_transcript(self, interview_id: Optional[str] = None) -> dict:
        """Validate transcript timecodes and mark the transcript synced.

        Args:
            interview_id: Owning interview.

        Returns:
            Sync result with offending_line on failure.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        iv = self.config.interviews.get(interview_id) if interview_id else None
        if iv is None:
            return {"error": "Interview not found."}
        tr = self.config.transcripts.get(iv.transcript) if iv.transcript else None
        if tr is None:
            return {"error": "No transcript to sync."}
        prev_sec = None
        for l in tr.lines:
            sec = self._tc_to_sec(l.timecode)
            if sec is None or sec > tr.audio_duration:
                return {"sync_status": "unsynced", "offending_line": {"timecode": l.timecode, "speaker": l.speaker, "text": l.text}}
            if prev_sec is not None and sec <= prev_sec:
                return {"sync_status": "unsynced", "offending_line": {"timecode": l.timecode, "speaker": l.speaker, "text": l.text}}
            prev_sec = sec
        tr.sync_status = "synced"
        self.config.state.current_day += 0.25
        self._promote(iv, "synced")
        return {"interview_id": iv.interview_id, "sync_status": "synced", "offending_line": None}

    @tool
    def create_index_point(
        self,
        interview_id: Optional[str] = None,
        time: Optional[str] = None,
        title: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        subjects: Optional[List[str]] = None,
        partial_transcript: Optional[str] = None,
        synopsis: Optional[str] = None,
        gps: Optional[str] = None,
        hyperlink: Optional[str] = None,
        linked_person_ids: Optional[List[str]] = None,
    ) -> dict:
        """Create an OHMS index segment.

        Args:
            interview_id: Owning interview.
            time: Segment start time HH:MM:SS.
            title: Segment title.
            keywords: Thesaurus keyword terms.
            subjects: Thesaurus subject terms.
            partial_transcript: Lead-in quote.
            synopsis: Segment summary.
            gps: Optional lat,lon.
            hyperlink: Optional related URL.
            linked_person_ids: Person refs for family-tree linkage.

        Returns:
            The created index point, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        iv = self.config.interviews.get(interview_id) if interview_id else None
        if iv is None:
            return {"error": "Interview not found."}
        for t in keywords or []:
            entry = self.config.thesaurus.get(t)
            if entry is None or entry.type != "keyword":
                return {"error": f"Keyword '{t}' not in project thesaurus."}
        for t in subjects or []:
            entry = self.config.thesaurus.get(t)
            if entry is None or entry.type != "subject":
                return {"error": f"Subject '{t}' not in project thesaurus."}
        time_sec = self._tc_to_sec(time)
        if time_sec is None:
            return {"error": "Invalid segment time."}
        dur = self._media_duration_sec(iv)
        if dur is not None and time_sec > dur:
            return {"error": "Segment time exceeds media duration."}
        existing = [self.config.index_points[pid] for pid in iv.index if pid in self.config.index_points]
        existing_sorted = sorted(existing, key=lambda p: self._tc_to_sec(p.time))
        prev_sec = self._tc_to_sec(existing_sorted[-1].time) if existing_sorted else None
        if prev_sec is not None and time_sec < prev_sec:
            return {"error": f"Segment time must be later than the previous segment ({self._sec_to_tc(prev_sec)})."}
        warning = None
        if prev_sec is not None and time_sec == prev_sec:
            warning = "Warning: timestamp identical to existing segment."
        seq = len(self.config.index_points) + 1
        pid = f"PT-{seq:03d}"
        point = IndexPoint(
            point_id=pid,
            interview_id=iv.interview_id,
            time=time,
            title=title or "",
            keywords=keywords or [],
            subjects=subjects or [],
            partial_transcript=partial_transcript or "",
            synopsis=synopsis or "",
            gps=gps or "",
            hyperlink=hyperlink or "",
            linked_person_ids=linked_person_ids or [],
            created_day=int(self.config.state.current_day),
        )
        self.config.index_points[pid] = point
        iv.index.append(pid)
        self.config.state.current_day += 0.25
        self._promote(iv, "indexed")
        return self._point_view(point, warning)

    @tool
    def update_index_point(
        self,
        point_id: Optional[str] = None,
        time: Optional[str] = None,
        title: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        subjects: Optional[List[str]] = None,
        partial_transcript: Optional[str] = None,
        synopsis: Optional[str] = None,
        gps: Optional[str] = None,
        hyperlink: Optional[str] = None,
        linked_person_ids: Optional[List[str]] = None,
    ) -> dict:
        """Edit an existing IndexPoint's fields.

        Args:
            point_id: Index point to edit.
            time: New segment time HH:MM:SS.
            title: New title.
            keywords: New thesaurus keywords.
            subjects: New thesaurus subjects.
            partial_transcript: New partial transcript.
            synopsis: New synopsis.
            gps: New lat,lon.
            hyperlink: New related URL.
            linked_person_ids: New linked person refs.

        Returns:
            The updated index point, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        point = self.config.index_points.get(point_id) if point_id else None
        if point is None:
            return {"error": "Index point not found."}
        iv = self.config.interviews.get(point.interview_id)
        for t in keywords or []:
            entry = self.config.thesaurus.get(t)
            if entry is None or entry.type != "keyword":
                return {"error": f"Keyword '{t}' not in project thesaurus."}
        for t in subjects or []:
            entry = self.config.thesaurus.get(t)
            if entry is None or entry.type != "subject":
                return {"error": f"Subject '{t}' not in project thesaurus."}
        warning = None
        if time is not None:
            time_sec = self._tc_to_sec(time)
            if time_sec is None:
                return {"error": "Invalid segment time."}
            dur = self._media_duration_sec(iv) if iv else None
            if dur is not None and time_sec > dur:
                return {"error": "Segment time exceeds media duration."}
            others = []
            if iv:
                others = [
                    self.config.index_points[pid]
                    for pid in iv.index
                    if pid in self.config.index_points and pid != point.point_id
                ]
            others_sorted = sorted(others, key=lambda p: self._tc_to_sec(p.time))
            if others_sorted:
                prev_sec = self._tc_to_sec(others_sorted[-1].time)
                if time_sec < prev_sec:
                    return {"error": f"Segment time must be later than the previous segment ({self._sec_to_tc(prev_sec)})."}
                if time_sec == prev_sec:
                    warning = "Warning: timestamp identical to existing segment."
            point.time = time
        if title is not None:
            point.title = title
        if keywords is not None:
            point.keywords = keywords
        if subjects is not None:
            point.subjects = subjects
        if partial_transcript is not None:
            point.partial_transcript = partial_transcript
        if synopsis is not None:
            point.synopsis = synopsis
        if gps is not None:
            point.gps = gps
        if hyperlink is not None:
            point.hyperlink = hyperlink
        if linked_person_ids is not None:
            point.linked_person_ids = linked_person_ids
        return self._point_view(point, warning)

    @tool
    def create_note(
        self,
        interview_id: Optional[str] = None,
        timecode: Optional[str] = None,
        text: Optional[str] = None,
        tag: Optional[str] = None,
        linked_person_id: Optional[str] = None,
    ) -> dict:
        """Pin an editable research note to the transcript.

        Args:
            interview_id: Owning interview.
            timecode: Transcript timecode HH:MM:SS.
            text: Note text.
            tag: Tag from the project tag vocabulary.
            linked_person_id: Optional Person ref.

        Returns:
            The created note, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        iv = self.config.interviews.get(interview_id) if interview_id else None
        if iv is None:
            return {"error": "Interview not found."}
        if linked_person_id and linked_person_id not in self.config.persons:
            return {"error": "Person not found."}
        seq = len(self.config.notes) + 1
        note_id = f"NT-{seq:03d}"
        note = TranscriptNote(
            note_id=note_id,
            interview_id=iv.interview_id,
            timecode=timecode or "00:00:00",
            text=text or "",
            tag=tag or "",
            linked_person_id=linked_person_id,
            created_day=int(self.config.state.current_day),
            edited=False,
        )
        self.config.notes[note_id] = note
        iv.notes.append(note_id)
        self.config.state.current_day += 0.1
        return {
            "note_id": note.note_id,
            "interview_id": note.interview_id,
            "timecode": note.timecode,
            "text": note.text,
            "tag": note.tag,
            "linked_person_id": note.linked_person_id,
            "created_day": note.created_day,
            "edited": note.edited,
        }

    @tool
    def export_ohms_xml(self, interview_id: Optional[str] = None) -> dict:
        """Produce the OHMS XML cache file (the deliverable).

        Args:
            interview_id: Interview to export.

        Returns:
            Dictionary with the XML text, or an error refusal.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        iv = self.config.interviews.get(interview_id) if interview_id else None
        if iv is None:
            return {"error": "Interview not found."}
        missing = []
        if not iv.title:
            missing.append("title missing")
        if not iv.fmt:
            missing.append("media format missing")
        if not iv.media_url:
            missing.append("media URL missing")
        if not iv.interviewer:
            missing.append("interviewer missing")
        if not iv.interviewee:
            missing.append("interviewee missing")
        if not iv.date:
            missing.append("interview date missing")
        if not iv.index:
            missing.append("no index points")
        tr = self.config.transcripts.get(iv.transcript) if iv.transcript else None
        if tr is None or tr.sync_status != "synced":
            missing.append("transcript not synced")
        if not iv.release_form:
            missing.append("release form missing")
        if missing:
            return {"error": "Cannot export: " + "; ".join(missing) + "."}
        xml = self._build_xml(iv, tr)
        self.config.state.current_day += 0.5
        self._promote(iv, "exported")
        return {"xml": xml}

    def _build_xml(self, iv: Interview, tr: Transcript) -> str:
        """Build the OHMS XML cache file text."""
        interviewer_name = self._person_name(iv.interviewer)
        interviewee_name = self._person_name(iv.interviewee)
        lines = []
        lines.append('<?xml version="1.0" encoding="UTF-8"?>')
        lines.append("<ROOT>")
        lines.append(f'  <record id="{escape(iv.accession_number)}">')
        lines.append(f"    <title>{escape(iv.title)}</title>")
        lines.append(f"    <date>{escape(iv.date)}</date>")
        lines.append(f"    <collection_id>{escape(iv.collection_id)}</collection_id>")
        lines.append(f"    <collection>{escape(iv.collection)}</collection>")
        lines.append(f"    <series_id>{escape(iv.series_id)}</series_id>")
        lines.append(f"    <series>{escape(iv.series)}</series>")
        lines.append(f"    <interviewer>{escape(interviewer_name)}</interviewer>")
        lines.append(f"    <interviewee>{escape(interviewee_name)}</interviewee>")
        lines.append(f"    <accession>{escape(iv.accession_number)}</accession>")
        lines.append(f"    <usage>{escape(iv.usage_statement)}</usage>")
        lines.append(f"    <rights>{escape(iv.rights_statement)}</rights>")
        lines.append(f"    <fmt>{escape(iv.fmt)}</fmt>")
        lines.append(f"    <mediafile>{escape(iv.media_url)}</mediafile>")
        lines.append(f"    <duration>{escape(iv.duration)}</duration>")
        transcript_text = "\n".join(f"[{l.timecode}] {l.speaker}: {l.text}" for l in tr.lines)
        lines.append("    <transcript><![CDATA[")
        lines.append(transcript_text)
        lines.append("    ]]></transcript>")
        lines.append("    <index>")
        points = [self.config.index_points[pid] for pid in iv.index if pid in self.config.index_points]
        for p in sorted(points, key=lambda x: self._tc_to_sec(x.time)):
            lines.append("      <point>")
            lines.append(f"        <time>{escape(p.time)}</time>")
            lines.append(f"        <title>{escape(p.title)}</title>")
            lines.append(f"        <keywords>{escape('; '.join(p.keywords))}</keywords>")
            lines.append(f"        <subjects>{escape('; '.join(p.subjects))}</subjects>")
            if p.partial_transcript:
                lines.append(f"        <partial_transcript>{escape(p.partial_transcript)}</partial_transcript>")
            if p.synopsis:
                lines.append(f"        <synopsis>{escape(p.synopsis)}</synopsis>")
            if p.gps:
                lines.append(f"        <gps>{escape(p.gps)}</gps>")
            if p.hyperlink:
                lines.append(f"        <hyperlink>{escape(p.hyperlink)}</hyperlink>")
            lines.append("      </point>")
        lines.append("    </index>")
        lines.append("  </record>")
        lines.append("</ROOT>")
        return "\n".join(lines)

    @tool
    def submit_archive(self, interview_id: Optional[str] = None) -> dict:
        """Final evaluation: compute the archive score and set the session status.

        Args:
            interview_id: Interview to submit.

        Returns:
            The scorecard with archive_score and sub-scores.
        """
        err = self._begin_call(mutating=True)
        if err:
            return {"error": err}
        iv = self.config.interviews.get(interview_id) if interview_id else None
        if iv is None:
            return {"error": "Interview not found."}
        metadata = self._metadata_score(iv)
        accuracy = self._transcript_accuracy(iv)
        index_cov = self._index_coverage(iv)
        linkage = self._family_linkage(iv)
        archive_score = round(0.25 * metadata + 0.30 * accuracy + 0.25 * index_cov + 0.20 * linkage, 1)
        sub_scores = {
            "metadata_completeness": metadata,
            "transcript_accuracy": accuracy,
            "index_coverage": index_cov,
            "family_tree_linkage": linkage,
        }
        self.config.state.archive_score = archive_score
        self.config.state.is_active = False
        ok = (
            metadata >= 80.0
            and accuracy >= 60.0
            and index_cov >= 90.0
            and linkage >= 50.0
            and self.config.state.current_day <= 30.0
            and self.config.state.total_calls <= 250
        )
        if ok:
            self.config.state.session_status = "archived"
            self._promote(iv, "archived")
            return {"result": "SUCCESS", "archive_score": archive_score, "sub_scores": sub_scores, "session_status": "archived"}
        self.config.state.session_status = "failed"
        return {"result": "FAILURE", "archive_score": archive_score, "sub_scores": sub_scores, "session_status": "failed"}


TOOL_CLASS = VoiceTree
