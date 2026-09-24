# 1. Direction

**VoiceTree** — a family oral-history recording and transcription archive, modeled on the OHMS (Oral History Metadata Synchronizer) interview-indexing application, the AssemblyAI v2 async transcription API, and the FamilySearch/GEDCOM X family-tree model. It fills a missing **cultural-heritage/humanities** gap: no existing environment covers oral-history workflows, async speech-to-text with word-level timestamps, transcript editing, OHMS-style segment indexing, or genealogy-annotated archival notes (adjacent envs like CreatorStudio/TheCuttingRoom are short-form video publishing and post-production, not archival documentation).

# 2. Overview

The agent acts as an oral historian/archivist for the *Alvarez Family History Project*, recording and processing **Maya Alvarez's** oral-history session (childhood, immigration stories, engineering years). The workflow mirrors real oral-history practice (OHA lifecycle: Plan → Interview → Process → Disseminate, per the [OHA Metadata Task Force element list](https://oralhistory.org/wp-content/uploads/2023/03/OHAMTF_Comprehensive-Oral-History-Element-List-for-download-20220517.pdf)): create the **Interview** record in the OHMS-style Interview Manager (metadata: accession, title, date, collection/series, interviewer, interviewee) ([OHMS User Guide v3.8.3](https://www.oralhistoryonline.org/wp-content/uploads/2020/11/@OHMS_user_guide_master_v3-8-3.pdf)); record/attach **audio segments**; submit **transcription jobs** to an AssemblyAI-style API and poll them until `completed`; correct the auto-transcript's hidden ASR errors via an editable **Transcript**; create **IndexPoints** (OHMS segments with time/title/keywords/subjects/partial transcript/synopsis); and organize **notes** around a **family-tree outline** (FamilySearch persons + `childAndParentsRelationships`/`coupleRelationships`). Success = exporting a complete, synchronized, indexed OHMS XML cache file for the session and archiving it before the deadline, with the three required topics covered and metadata complete. Core resources and relations: `Person` ↔ `Relationship` form the family tree; `Interview` is the hub (OHMS record); `AudioAsset` feeds `TranscriptionJob` (AssemblyAI) which produces the `Transcript`; `IndexPoint` + `TranscriptNote` provide time-coded access and are linkable to `Person`s; `export_ohms_xml` produces the OHMS XML artifact.

# 3. Entities

## 3.1 ArchiveState
Purpose: global run state (budgets, clock, gating). Mirrors the OHMS Application's repository/workflow state ([OHMS User Guide v3.8.3](https://www.oralhistoryonline.org/wp-content/uploads/2020/11/@OHMS_user_guide_master_v3-8-3.pdf)).
- `current_day` — int, 1–30, default 1. Calendar day of the project; deadline-gated.
- `total_calls` — int, 0–250, default 0. Call counter; run ends in failure at 250.
- `transcription_minutes` — float, default 300.0. Budget consumed per audio minute transcribed (AssemblyAI pricing is per audio-minute; retries consume it).
- `storage_gb` — float, default 5.0. Audio asset storage; each asset's `file_size_mb` deducts from it.
- `archive_score` — float, hidden 0–100. Computed at submit from metadata completeness, transcript accuracy, index coverage, tree linkage.
- `session_status` — string: `planned | in_progress | archived | failed`.
- `is_active` — bool, default true.

## 3.2 Person
Purpose: everyone in the family-tree outline; doubles as interviewee/narrator, interviewer, or "person mentioned during interview". Modeled on FamilySearch Platform Person / GEDCOM X JSON ([Read Persons example](https://developers.familysearch.org/main/docs/read-persons), [GEDCOM X](https://developers.familysearch.org/main/docs/gedcom-x)).
- `person_id` — string, e.g. `MAYA-4K9`. Persistent id.
- `living` — bool. Living persons are `private: true` (GEDCOM X).
- `private` — bool, default = living.
- `gender` — string: `http://gedcomx.org/Male | http://gedcomx.org/Female | http://gedcomx.org/Unknown`.
- `names` — list of Name: `{type: BirthName|MarriedName|AlsoKnownAs, preferred: bool, nameForms: [{fullText, parts: [{type: Given|Surname, value}]}]}`.
- `facts` — list of Fact: `{type: Birth|Death|Residence|Occupation, date: {original, formal}, place: {original, normalized[]}}`.
- `display` — dict: `{name, gender, lifespan, birthDate, birthPlace, deathDate}`.
- `identifiers` — dict of persistent ARK-style ids (FamilySearch `identifiers`).
- `role` — string: `narrator | interviewer | family_member`.
- `bio` — string; short bio used for interview prep (OHA "Interviewee biographical history info").

## 3.3 Relationship
Purpose: family-tree edges. Modeled on FamilySearch `childAndParentsRelationships` and `coupleRelationships` ([Read Child-and-Parents Relationship example](https://www.familysearch.org/en/developers/docs/api/tree/Read_Child-and-Parents_Relationship_usecase), [Create Child and Parents Relationship](https://www.familysearch.org/developers/docs/api/tree/Create_Child_and_Parents_Relationship_usecase)).
- `relationship_id` — string, e.g. `R12-3456`.
- `kind` — string: `childAndParents | couple`.
- `parent1` — ref `{resource, resourceId}` (one parent).
- `parent2` — ref `{resource, resourceId}` (other parent; may be null for unknown).
- `child` — ref `{resource, resourceId}` (only for `childAndParents`).
- `spouse1` / `spouse2` — refs (only for `couple`).
- `source_description` — string, optional; e.g. "2022 oral history session" (GEDCOM X source reference).

## 3.4 Interview
Purpose: the OHMS interview record; the hub of the environment. Field set follows OHMS interview-level metadata ([OHMS User Guide v3.8.3](https://www.oralhistoryonline.org/wp-content/uploads/2020/11/@OHMS_user_guide_master_v3-8-3.pdf), [OHMS FAQ](https://www.oralhistoryonline.org/help/faq/)).
- `interview_id` — string, e.g. `INT-0001`.
- `accession_number` — string, e.g. `2024OH001`; used as the XML cache filename (OHMS practice: cache file named by accession; [ohla.info tutorial](https://ohla.info/from-xml-to-wordpress/)).
- `title` — string, required. Format: "Oral history interview with Maya Alvarez, 2024 June 12" (OHA "Title of interview").
- `date` — ISO date `YYYY-MM-DD`, required (interview date).
- `collection_id` / `collection` — string / string, e.g. `ALV-FAM` / "Alvarez Family History Project".
- `series_id` / `series` — string / string, e.g. `GEN3` / "Third Generation".
- `interviewer` — ref to Person (required).
- `interviewee` — ref to Person, the narrator (required).
- `language` — string code, default `en_us`.
- `summary` — text (abstract; OHA "Interview summary").
- `keywords` — list of thesaurus terms (OHMS keyword field).
- `subjects` — list of LCSH-style subjects (OHMS subjects field).
- `fmt` — string: `audio | video`, required (OHMS "Media Format").
- `media_host` — string: `local | soundcloud | vimeo | youtube` (OHMS media host selection; audio is hosted locally, per Nunn Center practice).
- `media_url` — string URL; required before sync/export (OHMS "Media URL or Media Host information").
- `duration` — string `HH:MM:SS` (OHMS duration field).
- `usage_statement` / `rights_statement` — text (OHMS Usage/Rights statements).
- `user_notes` — text (OHMS user notes field).
- `workflow_status` — string: `created → metadata_complete → audio_recorded → transcription_completed → transcript_edited → indexed → synced → exported | archived`.
- `release_form` — bool, default false; OHA requires documenting "Existence of release form" before dissemination.
- `transcript` — ref to Transcript (nullable).
- `index` — list of IndexPoint.
- `notes` — list of TranscriptNote.

## 3.5 AudioAsset
Purpose: recorded audio (segments/takes) for a session. Technical metadata follows OHMS mediafile/PBCore instantiation practice ([code4lib article on OHMS](https://journal.code4lib.org/articles/10643), [OHA elements: Format (recording), Duration (recording)]).
- `asset_id` — string, e.g. `AUD-001`.
- `interview_id` — ref.
- `segment_label` — string, e.g. `s1_childhood`.
- `file_name` — string, e.g. `2024OH001_s1.mp3`.
- `format` — string: `wav | mp3`; `wav` is the archival standard, `mp3` the access copy (OHA/OHMS).
- `duration_sec` — float.
- `sample_rate` — int, e.g. 44100 (technical metadata).
- `bitrate_kbps` — int, e.g. 128.
- `file_size_mb` — float; deducted from `storage_gb`.
- `checksum` — string md5 (OHA "Process for digital verification: checksums").
- `url` — hosted URL used as AssemblyAI `audio_url`.
- `audio_quality` — hidden float 0–1; derived from recording setup; drives ASR confidence.
- `created_day` — int.

## 3.6 TranscriptionJob
Purpose: async speech-to-text job. Modeled exactly on AssemblyAI v2 transcript resource ([AssemblyAI Get transcript](https://www.assemblyai.com/docs/api-reference/transcripts/get), [Check transcript status](https://www.assemblyai.com/docs/pre-recorded-audio/check-transcript-status)).
- `job_id` — string UUID.
- `interview_id` — ref.
- `audio_url` — string.
- `status` — enum: `queued | processing | completed | error`.
- `error` — string, only when status=error (e.g. "Audio too short", "Unsupported format").
- `language_code` — string, e.g. `en_us`.
- `language_confidence` — float 0–1.
- `text` — string.
- `words` — list of `{text, start, end, confidence, speaker}`; start/end in **milliseconds**.
- `utterances` — list of `{confidence, end, speaker ("A"/"B"), start, text, words[]}`.
- `confidence` — float 0–1.
- `audio_duration` — float (seconds).
- `speaker_labels` — bool (request option).

## 3.7 Transcript
Purpose: the time-coded, editable transcript. OHMS transcripts are plain text (UTF-8) with speaker names prepended and `[HH:MM:SS]` timecodes inserted during sync ([OHMS Transcript Formatting Guide](https://www.oralhistoryonline.org/), [Oberlin OHMS guide](https://libguides.oberlin.edu/c.php?g=1029281&p=7838652), [OHMS sync module](https://libguides.oberlin.edu/c.php?g=1029281&p=7512413)).
- `transcript_id` — string.
- `interview_id` — ref.
- `source` — string: `auto | edited`.
- `lines` — list of `{timecode: "HH:MM:SS", speaker: "Interviewer"|"Interviewee", text}`.
- `sync_status` — string: `unsynced | synced`.
- `version` — int, default 1; increments on every `edit_transcript`.
- `original_text` — text; immutable auto transcript.
- `edited_text` — text; set once any edit is made (OHMS "Edit Transcript"/"Save").

## 3.8 IndexPoint
Purpose: an OHMS index segment (time-coded table of contents). Fields from the OHMS Indexing module / Nunn Center tutorial ([OHMS Indexing guide](https://ohda.matrix.msu.edu/2014/11/indexing-interviews-in-ohms/), [Nunn Center tutorial](https://www.youtube.com/watch?v=PvfweBl586g)).
- `point_id` — string.
- `interview_id` — ref.
- `time` — string `HH:MM:SS`; segment start time.
- `title` — string; segment title (e.g., "Interview introduction", "Childhood in Chicago").
- `keywords` — list of thesaurus terms.
- `subjects` — list of LCSH-style subjects.
- `partial_transcript` — text (lead-in quote from the transcript).
- `synopsis` — text (segment summary).
- `gps` — string `lat,lon`, optional (e.g. `41.8781,-87.6298`).
- `hyperlink` — string URL, optional (related photo/web page).
- `linked_person_ids` — list of Person refs; our mechanism for organizing the index around the family-tree outline (grounded in OHA "People mentioned during the interview name" + OHMS hyperlink/subjects).
- `created_day` — int.

## 3.9 TranscriptNote
Purpose: editable research/editorial notes pinned to a timecode, taggable, and linkable to a family member. Grounded in OHMS "user notes" and the OHD transcript model (`speaker, words, tags, timestamp`) ([OHD docs](https://oralhistoryasdata.github.io/docs/content/prepare-content/transcript-preparation-overview.html)).
- `note_id` — string.
- `interview_id` — ref.
- `timecode` — string `HH:MM:SS`.
- `text` — string.
- `tag` — string from the project tag vocabulary.
- `linked_person_id` — Person ref, optional.
- `created_day` — int.
- `edited` — bool.

## 3.10 ThesaurusEntry
Purpose: controlled vocabulary for keywords/subjects; OHMS thesauri are uploaded as CSV and auto-populate during indexing ([OHA/OHMS thesaurus practice](https://musicoclcusers.org/wp-content/uploads/Perera_MOUG17_lightningtalk_OHMS.pdf), [code4lib](https://journal.code4lib.org/articles/10643)).
- `term` — string.
- `type` — string: `keyword | subject`.
- `description` — string.

# 4. Tools

## 4.1 read_brief
Returns the project charter: project name, deadline (day 30), budgets (transcription minutes, storage, call limit), the initial family tree (persons + relationships), and Maya's session brief listing the required topics (childhood, immigration stories, engineering years) and the narrator/interviewer. No side effects. Grounded in OHA "Plan" lifecycle stage elements ([OHA element list](https://oralhistory.org/wp-content/uploads/2023/03/OHAMTF_Comprehensive-Oral-History-Element-List-for-download-20220517.pdf)).

## 4.2 get_status
Read-only snapshot: `current_day, total_calls, transcription_minutes, storage_gb, session_status, interview workflow_status, index_point_count, transcript sync_status, tree persons count, is_active`. No side effects.

## 4.3 list_interviews
OHMS Interview Manager view: for each Interview returns `title, accession_number, collection_id, series_id, fmt, has_index, has_transcript, synced, notes, workflow_status` (columns per [OHMS User Guide v3.8.3](https://www.oralhistoryonline.org/wp-content/uploads/2020/11/@OHMS_user_guide_master_v3-8-3.pdf)). No side effects.

## 4.4 create_interview
Params: `title`, `fmt` (`audio|video`), optional `accession_number`, `date`, `collection_id`, `collection`, `series_id`, `series`, `interviewer_id`, `interviewee_id`. **Behavior:** only `title` and `fmt` are required to save (OHMS FAQ: "There are three metadata fields that must be completed… Title, Media Format, and Media URL" — but you can save with Title+Format and complete metadata later; [OHMS FAQ](https://www.oralhistoryonline.org/help/faq/)). Creates an Interview in `created` status. Returns the interview record. Errors: missing title/fmt → `"Title and media format are required."`; unknown interviewer/interviewee person id → `"Person not found."`

## 4.5 update_interview_metadata
Params: `interview_id` + any of `date, collection_id, collection, series_id, series, interviewer_id, interviewee_id, language, summary, keywords, subjects, duration, usage_statement, rights_statement, media_host, media_url, release_form, accession_number`. **Behavior:** OHMS Metadata Module edit-and-save; updates fields and sets `workflow_status=metadata_complete` when title/fmt/media_url/interviewer/interviewee/date are all present. Keywords/subjects are validated against the thesaurus (OHMS thesauri auto-populate); unknown terms are refused with a warning listing valid terms. Errors: unknown interview → `"Interview not found."`; term not in thesaurus → `"Keyword 'X' not in project thesaurus."`

## 4.6 add_person
Params: `given_name`, `surname`, `gender`, `birth_date`, `birth_place`, `living` (bool), optional `facts[]`, `role`. **Behavior:** mirrors `POST /platform/tree/persons` ([Create Person example](https://www.familysearch.org/en/developers/docs/api/tree/Create_Person_usecase)); returns the created Person in GEDCOM X shape with a generated `person_id`. Living persons get `private=true`. Errors: missing names → validation error.

## 4.7 get_family_tree
Returns the whole outline: all `persons[]` (GEDCOM X shape) plus `childAndParentsRelationships[]` and `coupleRelationships[]` (FamilySearch shape). No side effects. This is how the agent learns the family-tree outline.

## 4.8 add_child_parent_relationship
Params: `parent1_id`, `parent2_id`, `child_id`. **Behavior:** mirrors `POST /platform/tree/relationships` with `childAndParentsRelationships` ([Create Child and Parents Relationship](https://www.familysearch.org/developers/docs/api/tree/Create_Child_and_Parents_Relationship_usecase)). Errors: unknown person id → `"Person not found."`; duplicate relationship → `"Relationship already exists."`; cycle (child is ancestor of a parent) → `"Relationship would create a cycle."`

## 4.9 add_couple_relationship
Params: `person1_id`, `person2_id`. Adds a `couple` edge (spouse). Same error semantics as 4.8.

## 4.10 upload_audio
Params: `interview_id`, `file_name`, `format`, `duration_sec`, `file_size_mb`, `url`. **Behavior:** mirrors AssemblyAI `POST /v2/upload` (returns an `upload_url`) ([AssemblyAI upload flow](https://www.assemblyai.com/docs/pre-recorded-audio/check-transcript-status)); stores an AudioAsset, sets its `url`, deducts `file_size_mb` from storage. Errors: storage exceeded → `"Storage limit exceeded."`; interview missing → `"Interview not found."`

## 4.11 record_segment
Params: `interview_id`, `segment_label`, `duration_sec`, `mic` (`lavalier | built_in | ambient`). **Behavior:** simulates recording a take; creates an AudioAsset; consumes storage proportional to duration×bitrate; advances day by 0.25. The hidden `audio_quality` depends on mic choice and environment noise (lavalier ≈ 0.95, built_in ≈ 0.8, ambient ≈ 0.55) and is never returned directly — it surfaces only as lowered ASR confidence in the transcription. Errors: storage exceeded.

## 4.12 transcribe_audio
Params: `audio_url` (or `asset_id`), optional `language_code`, `speaker_labels` (bool, default true), `punctuate` (bool, default true), `audio_start_from`, `audio_end_at`. **Behavior:** mirrors `POST /v2/transcript` ([AssemblyAI Transcribe audio](https://www.postman.com/assembly-ai/assemblyai-pub/request/hoi1dzz/transcribe-audio)); returns a TranscriptionJob in `queued`/`processing` status with `id`. Consumes `transcription_minutes` by `audio_duration/60` (per AssemblyAI per-minute billing). Errors: invalid URL → `"Invalid audio URL."`; no budget → `"Insufficient transcription minutes."`

## 4.13 get_transcription
Params: `job_id`. **Behavior:** mirrors `GET /v2/transcript/{transcript_id}` ([AssemblyAI Get transcript](https://www.assemblyai.com/docs/api-reference/transcripts/get)); returns the full verbatim transcript object; status may be `queued | processing | completed | error`. Must be polled. When completed, it also populates the Interview's `Transcript` (source=auto). Errors: unknown id → `{"error": "Not found"}`.

## 4.14 edit_transcript
Params: `interview_id`, `timecode` (or `word_index`), `new_text`. **Behavior:** corrects a transcript line (OHMS "Edit Transcript"/"Save" for minor edits); sets `source=edited`, increments `version`, sets `edited_text`. This is the only way to fix the hidden ASR errors (wrong proper nouns, swapped speaker labels). Errors: timecode out of range → `"Timecode not in transcript."`

## 4.15 sync_transcript
Params: `interview_id`. **Behavior:** OHMS Transcript Sync validation: verifies transcript timecodes are strictly increasing and within the audio `duration`; marks `sync_status=synced`; day +0.25. Errors: timecodes unsorted/out of range → returns the first offending line, status stays `unsynced`.

## 4.16 create_index_point
Params: `interview_id`, `time` (HH:MM:SS), `title`, `keywords[]`, `subjects[]`, optional `partial_transcript`, `synopsis`, `gps`, `hyperlink`, `linked_person_ids[]`. **Behavior:** OHMS Indexing "Tag Now" creates a segment ([Nunn Center indexing tutorial](https://www.youtube.com/watch?v=PvfweBl586g)). Rules: first point should be `00:00:00` (protocol); points must be chronological and within `duration`; an identical timestamp returns a warning `"Warning: timestamp identical to existing segment."` but still saves; keywords must be in thesaurus. Day +0.25. Errors: non-chronological → `"Segment time must be later than the previous segment (HH:MM:SS)."`; out of range → `"Segment time exceeds media duration."`

## 4.17 update_index_point
Params: `point_id`, any segment fields. **Behavior:** OHMS "Edit" a segment; `time` overwrite is allowed with the same warning as 4.16 (per the veterans-museum tutorial: "Update time… will overwrite what you put there before").

## 4.18 create_note
Params: `interview_id`, `timecode`, `text`, optional `tag`, `linked_person_id`. **Behavior:** pins an editable note to the transcript (OHD `speaker,words,tags,timestamp` row model); day +0.1. Errors: unknown linked person → `"Person not found."`

## 4.19 export_ohms_xml
Params: `interview_id`. **Behavior:** produces the OHMS XML cache file (the deliverable). Validates: title, fmt, media_url, interviewer, interviewee, date present; ≥1 index point; transcript present and `sync_status=synced`; release_form true. Returns the XML text (see §7). Errors: missing requirements → lists them, e.g. `"Cannot export: transcript not synced."` Day +0.5.

## 4.20 submit_archive
Params: `interview_id`. **Behavior:** final evaluation: computes `archive_score` from metadata completeness, transcript accuracy (WER against hidden ground truth), index coverage (≥3 points; the three required topics childhood/immigration/engineering each represented), family-tree linkage (notes/index points linked to correct persons), and `current_day ≤ 30` and `total_calls ≤ 250`. Returns scorecard and sets `session_status=archived|failed`.

# 5. State & Rules

- **Transcription job lifecycle (AssemblyAI):** `queued → processing → completed | error`. `queued` only appears when throttled; normally goes straight to `processing` ([AssemblyAI Check transcript status](https://www.assemblyai.com/docs/pre-recorded-audio/check-transcript-status)). On `error`, the job carries an `error` string; the agent must re-transcribe (costing minutes).
- **Interview workflow:** `created → metadata_complete → audio_recorded → transcription_completed → transcript_edited → indexed → synced → exported → archived`. OHMS minimum requirements before indexing/syncing: Title, Media Format, and Media URL/Host ([OHMS FAQ](https://www.oralhistoryonline.org/help/faq/)). Export is refused until the transcript is synced and release form is recorded.
- **OHMS index rules:** first segment at `00:00:00` (Nunn Center protocol); timestamps strictly chronological, non-overlapping, within audio duration; duplicate timestamp is warned, not blocked ([Wisconsin Veterans Museum tutorial](https://www.youtube.com/watch?v=cetKsL5WX9Q)); segments should cover the interview like a book's table of contents ([Nunn Center indexing overview](https://ohda.matrix.msu.edu/2014/11/indexing-interviews-in-ohms/)).
- **Transcript rules:** plain text UTF-8 only (Word/Google-Docs formatting breaks OHMS); speaker names prepended (`Interviewer:` / `Interviewee:`); timecodes `[HH:MM:SS]` strictly increasing and within duration ([Oberlin transcript guide](https://libguides.oberlin.edu/c.php?g=1029281&p=7838652)).
- **Family-tree rules (GEDCOM X):** a `childAndParentsRelationships` edge has one `child`, up to two parents (`parent1`, `parent2`); no cycles; a person may have multiple child-and-parents edges; living persons are `private` and their death facts are absent ([GEDCOM X](https://developers.familysearch.org/main/docs/gedcom-x)).
- **Hidden ASR mechanics:** audio with lower `audio_quality` yields lower word `confidence`; proper nouns (family names, place names like "Cebu", "Baguio", employer names) and jargon ("structural engineering", "seismic retrofit") are mis-transcribed with confidence < ~0.85; speaker labels occasionally misassign (interviewer/interviewee swapped). Only `edit_transcript` fixes these; transcript accuracy at submit is WER against hidden ground truth.
- **Coverage rule:** the session must cover Maya's childhood, family immigration stories, and engineering years; each required topic must be represented by ≥1 index point whose keywords/title/partial transcript match, and ideally linked to the correct family member (immigration → grandparents; engineering → Maya/dad). Linkage to correct persons raises the archive score.
- **Budgets/temporal:** 30-day deadline, 250-call limit, 300 transcription minutes, 5 GB storage, day advances on most actions.
- **Completeness gating:** OHMS export requires all mandatory metadata; missing release form, missing summary, missing keywords reduce score (OHA best practice: document preparation/methods and legal forms ([OHA Metadata essay](https://ohda.matrix.msu.edu/2012/06/metadata))).

# 6. Reference Data

## 6.1 Family-tree persons (initial outline; GEDCOM X shapes)
| person_id | name | gender | birth | living | role |
|---|---|---|---|---|---|
| ABUE-3X1 | Elena Alvarez (née Ocampo) | Female | 1932, Cebu, Philippines | false | grandmother/narrator-adjacent (immigration story) |
| ABUE-9Q2 | Joaquin Alvarez | Male | 1928, Manila, Philippines | false | grandfather (immigration story) |
| MAR-2T8 | Marisol Alvarez | Female | 1956, San Francisco, CA | true | mother |
| DAV-7C4 | David Chen | Male | 1954, Oakland, CA | true | father (engineer) |
| MAY-4K9 | Maya Alvarez | Female | 1985, Chicago, IL | true | narrator (interviewee), structural engineer |
| LUC-1F5 | Lucas Alvarez | Male | 1988, Chicago, IL | true | brother |
| ETH-6P3 | Ethan Park | Male | 1983, Seattle, WA | true | spouse |
| OCA-8H1 | Remedios Ocampo | Female | 1908, Baguio, Philippines | false | great-grandmother (mentioned) |

Relationships seeded: (ABUE-3X1, ABUE-9Q2) → couple; (ABUE-3X1, ABUE-9Q2) → parents of MAR-2T8; (MAR-2T8, DAV-7C4) → couple; (MAR-2T8, DAV-7C4) → parents of MAY-4K9 and LUC-1F5; (MAY-4K9, ETH-6P3) → couple. Note: OCA-8H1 exists in the tree but is *not* yet linked as mother of ABUE-3X1 — the agent must add that edge (rewarded by OHA "People mentioned during the interview" practice).

## 6.2 Keyword thesaurus (OHMS keyword thesaurus, CSV-uploaded; [OHMS thesaurus practice](https://musicoclcusers.org/wp-content/uploads/Perera_MOUG17_lightningtalk_OHMS.pdf))
childhood; immigration; engineering; education; family; career; san_francisco; chicago; philippines; cebu; baguio; world_war_two; housing; structural_engineering; seismic_retrofit; grandmother; grandfather; parents; siblings; college; first_job; citizenship.

## 6.3 Subjects (LCSH-style)
Immigrants—United States—Biography; Filipino Americans—Illinois—Chicago; Women engineers—United States; Structural engineering—California; Oral history; Families—United States; Emigration and immigration—Philippines.

## 6.4 Collections / Series
| collection_id | collection | series_id | series |
|---|---|---|---|
| ALV-FAM | Alvarez Family History Project | GEN1 | First Generation (grandparents) |
| ALV-FAM | Alvarez Family History Project | GEN2 | Second Generation (parents) |
| ALV-FAM | Alvarez Family History Project | GEN3 | Third Generation (Maya, Lucas) |

## 6.5 Recording setups (mic param)
`lavalier` (clip-on, quiet) ≈ quality 0.95; `built_in` (laptop) ≈ 0.80; `ambient` (cafe background) ≈ 0.55. Hidden.

## 6.6 Language codes
`en_us`, `en`, `es`, `tl` (Tagalog); transcript is English; immigration segments may include Tagalog phrases that ASR mishears (hidden).

# 7. Response Examples

## 7.1 AssemblyAI — POST /v2/transcript (submit) — verbatim from [AssemblyAI docs / Postman](https://www.postman.com/assembly-ai/assemblyai-pub/request/hoi1dzz/transcribe-audio) and [check-transcript-status](https://www.assemblyai.com/docs/pre-recorded-audio/check-transcript-status)
```json
{
  "id": "8b8a20a2-e5a3-4e1e-9b0c-1e8d3f0a0c1d",
  "language_model": "assemblyai_default",
  "acoustic_model": "assemblyai_default",
  "language_code": "en_us",
  "status": "processing",
  "audio_url": "https://archive.example.org/audio/2024OH001_s1.mp3",
  "text": null,
  "words": null,
  "confidence": null,
  "audio_duration": 812,
  "punctuate": true,
  "format_text": true,
  "speaker_labels": true
}
```

## 7.2 AssemblyAI — GET /v2/transcript/{id} — verbatim (trimmed from the official [Get transcript](https://www.assemblyai.com/docs/api-reference/transcripts/get) response)
```json
{
  "id": "9ea68fd3-f953-42c1-9742-976c447fb463",
  "language_code": "en_us",
  "status": "completed",
  "audio_url": "https://assembly.ai/wildfires.mp3",
  "text": "Smoke from hundreds of wildfires in Canada is triggering air quality alerts throughout the US. ...",
  "words": [
    { "text": "Smoke", "start": 250, "end": 650, "confidence": 0.97465, "speaker": null },
    { "text": "from", "start": 730, "end": 1022, "confidence": 0.99999, "speaker": null }
  ],
  "utterances": [
    {
      "confidence": 0.9359033333333334,
      "end": 26950,
      "speaker": "A",
      "start": 250,
      "text": "Smoke from hundreds of wildfires in Canada is triggering air quality alerts throughout the US. ...",
      "words": [ { "text": "Smoke", "start": 250, "end": 650, "confidence": 0.97503, "speaker": "A" } ]
    }
  ],
  "confidence": 0.9404651451800253,
  "audio_duration": 281,
  "punctuate": true,
  "format_text": true,
  "speaker_labels": true
}
```
Errors (verbatim, from same page): `{"error": "Not found"}`, `{"error": "Authentication error, API token missing/invalid"}`, `{"error": "Too Many Requests"}`.

## 7.3 FamilySearch — GET /platform/tree/persons — verbatim (from [Read Persons example](https://developers.familysearch.org/main/docs/read-persons))
```json
{
  "persons" : [ {
    "id" : "PPPJ-MYZ",
    "living" : true,
    "gender" : { "type" : "http://gedcomx.org/Male" },
    "identifiers" : { "http://gedcomx.org/Persistent" : [ "https://familysearch.org/ark:/61903/4:1:PPPJ-MYZ" ] },
    "names" : [ {
      "type" : "http://gedcomx.org/BirthName",
      "preferred" : true,
      "nameForms" : [ {
        "fullText" : "Alex Aleksandrova",
        "parts" : [ { "type" : "http://gedcomx.org/Given", "value" : "Alex" },
                     { "type" : "http://gedcomx.org/Surname", "value" : "Aleksandrova" } ]
      } ]
    } ],
    "facts" : [ {
      "type" : "http://gedcomx.org/Birth",
      "date" : { "original" : "3 Apr 1836", "formal" : "+1836" },
      "place" : { "original" : "Moscow, Russia", "normalized" : [ { "lang" : "en", "value" : "Moscow, Moskva, Russia" } ] }
    } ],
    "display" : { "name" : "Alex Aleksandrova", "gender" : "Male", "lifespan" : "3 Apr 1836 - Dead", "birthDate" : "3 Apr 1836", "birthPlace" : "Moscow, Russia" }
  } ]
}
```

## 7.4 FamilySearch — childAndParentsRelationships — verbatim (from [Read Child-and-Parents Relationship](https://www.familysearch.org/en/developers/docs/api/tree/Read_Child-and-Parents_Relationship_usecase))
```json
{
  "childAndParentsRelationships" : [ {
    "id" : "PPPX-PP0",
    "parent1" : { "resource" : "https://api.familysearch.org/platform/tree/persons/PPPX-MP1", "resourceId" : "PPPX-MP1" },
    "parent2" : { "resource" : "https://api.familysearch.org/platform/tree/persons/PPPX-FP2", "resourceId" : "PPPX-FP2" },
    "child" :   { "resource" : "https://api.familysearch.org/platform/tree/persons/PPPX-PP3", "resourceId" : "PPPX-PP3" }
  } ]
}
```

## 7.5 OHMS XML cache file export (reconstructed from the documented OHMS field set: [OHMS User Guide v3.8.3](https://www.oralhistoryonline.org/wp-content/uploads/2020/11/@OHMS_user_guide_master_v3-8-3.pdf), [Islandora OHMS solution pack](https://github.com/SFULibrary/islandora_solution_pack_ohms) for `media_url`/`mediafile`, [code4lib](https://journal.code4lib.org/articles/10643) for `point` slots, [Nunn Center tutorial](https://www.youtube.com/watch?v=PvfweBl586g) for segment fields)
```xml
<?xml version="1.0" encoding="UTF-8"?>
<ROOT>
  <record id="2024OH001">
    <title>Oral history interview with Maya Alvarez, 2024 June 12</title>
    <date>2024-06-12</date>
    <collection_id>ALV-FAM</collection_id>
    <collection>Alvarez Family History Project</collection>
    <series_id>GEN3</series_id>
    <series>Third Generation</series>
    <interviewer>Jordan Rivera</interviewer>
    <interviewee>Maya Alvarez</interviewee>
    <accession>2024OH001</accession>
    <usage>This interview is open for research.</usage>
    <rights>Copyright held by the Alvarez Family History Project.</rights>
    <fmt>audio</fmt>
    <mediafile>https://archive.example.org/audio/2024OH001.mp3</mediafile>
    <duration>00:42:15</duration>
    <transcript><![CDATA[
[00:00:00] Interviewer: Jordan Rivera interviewing Maya Alvarez for the Alvarez Family History Project, June twelfth, twenty twenty-four.
[00:00:12] Interviewee: I'm Maya Alvarez. I was born in nineteen eighty-five in Chicago.
[00:00:21] Interviewer: Let's start with your childhood.
...
    ]]></transcript>
    <index>
      <point>
        <time>00:00:00</time>
        <title>Interview introduction</title>
        <keywords>childhood; chicago</keywords>
        <subjects>Oral history</subjects>
        <partial_transcript>Jordan Rivera interviewing Maya Alvarez for the Alvarez Family History Project.</partial_transcript>
        <synopsis>Introduction to the interview; narrator identifies herself and her birth year.</synopsis>
      </point>
      <point>
        <time>00:04:30</time>
        <title>Childhood in Chicago</title>
        <keywords>childhood; family; parents; siblings</keywords>
        <subjects>Families—United States</subjects>
        <partial_transcript>We grew up in a bungalow on the northwest side.</partial_transcript>
        <synopsis>Maya describes growing up with brother Lucas in Chicago; her father's after-hours drafting table.</synopsis>
      </point>
      <point>
        <time>00:18:05</time>
        <title>Grandparents' immigration from the Philippines</title>
        <keywords>immigration; philippines; cebu; grandmother; grandfather</keywords>
        <subjects>Immigrants—United States—Biography; Emigration and immigration—Philippines</subjects>
        <partial_transcript>My lola came through Honolulu in 1952.</partial_transcript>
        <synopsis>Stories of grandmother Elena and grandfather Joaquin arriving in the 1950s.</synopsis>
      </point>
      <point>
        <time>00:31:40</time>
        <title>Engineering years</title>
        <keywords>engineering; structural_engineering; seismic_retrofit; college; first_job</keywords>
        <subjects>Women engineers—United States; Structural engineering—California</subjects>
        <partial_transcript>I took my first structures class at Illinois and never looked back.</partial_transcript>
        <synopsis>Maya's path from civil engineering studies to structural engineering practice in California.</synopsis>
      </point>
    </index>
  </record>
</ROOT>
```

## 7.6 create_index_point (tool output)
```json
{
  "point_id": "PT-003",
  "interview_id": "INT-0001",
  "time": "00:18:05",
  "title": "Grandparents' immigration from the Philippines",
  "keywords": ["immigration", "philippines", "cebu", "grandmother", "grandfather"],
  "subjects": ["Immigrants—United States—Biography"],
  "partial_transcript": "My lola came through Honolulu in 1952.",
  "synopsis": "Stories of grandmother Elena and grandfather Joaquin arriving in the 1950s.",
  "gps": "13.7563,121.0584",
  "linked_person_ids": ["ABUE-3X1", "ABUE-9Q2"],
  "created_day": 7,
  "warning": null
}
```

## 7.7 submit_archive (scorecard)
```json
{
  "result": "SUCCESS",
  "archive_score": 91.0,
  "sub_scores": {
    "metadata_completeness": 100,
    "transcript_accuracy": 94.2,
    "index_coverage": 100,
    "family_tree_linkage": 88.0
  },
  "session_status": "archived"
}
```