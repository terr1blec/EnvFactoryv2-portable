# Memoir Studio — a voice-to-draft memoir workspace (OpenAI Audio API + Notion API)

## 1. Direction
A memoir-drafting environment that fills the gap of **voice-first creative writing**: it faithfully reproduces the **OpenAI Audio API `transcriptions` endpoint** for voice dictation and the **Notion API** (pages, blocks, databases/data sources) for editable notes and chapter organization, so Ching can dictate the story of the 1960 flood at his father's hardware store and save the first draft of a memoir chapter.

## 2. Overview
The environment is a two-surface API faithful to two real, publicly documented APIs. **Voice transcription** reproduces `POST /v1/audio/transcriptions` (OpenAI): the agent uploads an audio file (≤ 25 MB) and receives a `Transcription` object with plain text, or with segments/words/timestamps, or with speaker labels. **Notes and chapters** reproduce the Notion API: a `ChaptersDatabase` (a Notion database with one data source) holds `Chapter` pages, each carrying properties (`Chapter Title`, `Status`, `Event Date`, `People`, `Notes`); a chapter's body is a list of `Note` blocks (paragraphs, headings, lists, etc.) that the agent creates, reads, appends, updates, and deletes. The canonical flow for the user story: transcribe the dictation → create/select the chapter page for "The 1960 Flood" → append the transcription as paragraph blocks → update `Status` to `Draft` — which "saves the first draft".

**Version pinning:** OpenAI surface is `POST https://api.openai.com/v1/audio/transcriptions` (bearer auth). Notion surface is pinned to `Notion-Version: 2026-03-11` (the latest documented version at research time; `https://developers.notion.com/reference/post-page` documents `parent.data_source_id`).

---

## 3. Entities

### 3.1 `AudioFile` (input to transcription) — source: OpenAI `file` param, [Speech-to-Text guide](https://developers.openai.com/api/docs/guides/speech-to-text)
| field | type | constraints | default | description |
|---|---|---|---|---|
| file | binary | required; one of `flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm`; **≤ 25 MB** | — | The audio file object (not file name) to transcribe, sent as multipart/form-data |

### 3.2 `Transcription` — source: [Create transcription reference](https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create)
The JSON (`json`/`verbose_json`) result object:
| field | type | constraints | description |
|---|---|---|---|
| text | string | required | The transcribed text |
| language | string | only in `verbose_json` | Language of the input audio |
| duration | number | only in `verbose_json` | Duration of the input audio in seconds |
| segments | array\<TranscriptionSegment\> | `verbose_json` only; `{id, seek, start, end, text, tokens, temperature, avg_logprob, compression_ratio, no_speech_prob}` | Segments of the transcribed text with timing and confidence metadata |
| words | array\<TranscriptionWord\> | `verbose_json` only when `timestamp_granularities[]=word`; `{word, start, end}` | Extracted words with timestamps |
| usage | object | optional | `{type:"tokens", input_tokens, output_tokens, total_tokens, input_token_details:{audio_tokens, text_tokens}}` **or** `{type:"duration", seconds}` |

Diarized variant (`response_format=diarized_json`, source: same reference): `{task:"transcribe", duration, text, segments:[{type:"transcript.text.segment", id, start, end, speaker, text}], usage}`. Speaker labels come from `known_speaker_names[]` or are sequential capital letters (`A`, `B`, …).

### 3.3 `Chapter` (= Notion Page) — source: [Create a page](https://developers.notion.com/reference/post-page), [Update a page](https://developers.notion.com/reference/patch-page)
| field | type | constraints | description |
|---|---|---|---|
| object | string | `"page"` | Object type |
| id | string (uuid) | required | Page ID |
| parent | object | required; one of `data_source_id`, `database_id`, `page_id`, `workspace` | Where the page lives; **cannot be changed** after creation |
| properties | object | must match the Chapters data source schema | `Chapter Title` (title), `Status` (select), `Event Date` (date), `People` (rich_text), `Notes` (rich_text) |
| created_time / last_edited_time | string (ISO 8601) | server-managed | Timestamps |
| created_by / last_edited_by | partial user | server-managed | Who created/edited |
| in_trash / is_archived / is_locked | boolean | — | Trash/archive/lock state |
| url / public_url | string | — | Page URL; `public_url` null unless published |
| icon / cover | object | optional | Page icon/cover |

### 3.4 `ChaptersDatabase` (= Notion Database) — source: [Database reference](https://developers.notion.com/reference/database)
| field | type | constraints | description |
|---|---|---|---|
| object | string | `"database"` | Object type |
| id | string (uuid) | required | Database ID |
| data_sources | array | `[{id, name}]` | Child data sources; pages are created under a data source |
| title | array of rich text | — | Database name |
| description | array of rich text | — | Database description |
| parent | object | — | Database's parent page |
| created_time / last_edited_time | string (ISO 8601) | server-managed | Timestamps |
| created_by / last_edited_by | partial user | server-managed | — |
| url / in_trash / is_inline / public_url | string/boolean | — | Display and state fields |

### 3.5 `Note` (= Notion Block) — source: [Block reference](https://developers.notion.com/reference/block)
| field | type | constraints | description |
|---|---|---|---|
| object | string | `"block"` | Object type |
| id | string (uuid) | required | Block ID |
| type | enum | `paragraph`, `heading_1..4`, `bulleted_list_item`, `numbered_list_item`, `to_do`, `quote`, `callout`, `toggle`, `divider`, `audio`, `image`, `child_page`, `table`, … (unsupported types report `"unsupported"`) | Block type |
| {type} | block type object | required; e.g. `paragraph: {rich_text, color, children}` | Type-specific content |
| created_time / last_edited_time | string (ISO 8601) | server-managed | Timestamps |
| created_by / last_edited_by | partial user | server-managed | — |
| has_children | boolean | — | Whether the block nests children |
| in_trash | boolean | — | Trash state |
| parent | object | — | `page_id` or `block_id` parent |

### 3.6 `RichTextObject` — source: [Working with page content](https://developers.notion.com/guides/data-apis/working-with-page-content), [Block reference](https://developers.notion.com/reference/block)
| field | type | constraints | description |
|---|---|---|---|
| type | enum | `text`, `mention`, `equation` | Rich text kind |
| text.content | string | **≤ 2000 chars** | Plain text content |
| text.link | object | optional; url ≤ 2000 chars | Hyperlink |
| annotations | object | `{bold, italic, strikethrough, underline, code (bool), color (enum)}` | Style |
| plain_text | string | read-only | Unformatted text convenience field |
| href | string \| null | read-only | Link URL |

---

## 4. Tools

### 4.1 `transcribe_audio` — OpenAI `POST /v1/audio/transcriptions`
**Params:** `file` (file, required), `model` (string, required, default `"whisper-1"`; see Reference Data), `language` (string, optional, ISO-639-1), `prompt` (string, optional; ≤ 224 tokens for `whisper-1`), `response_format` (string, optional, default `"json"`: `json|text|srt|verbose_json|vtt|diarized_json`), `temperature` (number, optional, default 0, range 0–1), `timestamp_granularities` (array, optional: `["word"]`, `["segment"]`; requires `verbose_json` and `whisper-1`), `keywords` (array, optional, `gpt-transcribe` only), `languages` (array, optional, `gpt-transcribe` only; replaces `language`), `stream` (boolean, optional, default false; **ignored for `whisper-1`**), `chunking_strategy` (string|object, optional: `"auto"` or `{type:"server_vad", prefix_padding_ms, silence_duration_ms, threshold}`; required for `gpt-4o-transcribe-diarize` on audio > 30 s), `known_speaker_names` (array, optional, ≤ 4), `known_speaker_references` (array, optional, data URLs, 2–10 s clips), `include` (array, optional: `["logprobs"]`, `gpt-4o-transcribe` family only).
**Behavior:** Synchronous, stateless: one file → final transcript. No job lifecycle or polling.
**Returns:** `Transcription` object (JSON), plain text (`text`), subtitle (`srt`/`vtt`), or an SSE stream of `transcript.text.delta` / `transcript.text.segment` / `transcript.text.done` events when `stream=true`.
**Errors (source: [OpenAI error-codes guide](https://developers.openai.com/api/docs/guides/error-codes)):** `invalid_request_error` (400; e.g., > 25 MB file, unsupported format, keyword containing `\n`/carriage return/line feed, `prompt` over model limit, unsupported language code), `authentication_error` (401), `permission_denied_error` (403), `rate_limit_exceeded` (429), `insufficient_quota` (429), `server_error` (5xx). Shape: `{"error": {"message": ..., "type": ..., "param": ..., "code": ...}}`.

### 4.2 `create_chapter` — Notion `POST /v1/pages`
**Params:** `parent` (object, required: `{"data_source_id": "<uuid>"}` — or `page_id`/`workspace`), `properties` (object, required, must match Chapters data source schema: `Chapter Title` title, `Status` select, `Event Date` date, `People` rich_text, `Notes` rich_text), `children` (array, optional, **max 100** block objects), `icon`, `cover`, `markdown` (string, optional, mutually exclusive with `children`), `template` (object, optional), `position` (object, optional).
**Returns:** the new `Chapter` (page object).
**Errors (source: [Create a page](https://developers.notion.com/reference/post-page)):** `validation_error` (400), `unauthorized` (401), 403 (missing capabilities), `object_not_found` (404), `rate_limited` (429), `internal_server_error` (500), `service_overload` (529). Error shape: `{"object":"error","message":...,"status":...,"code":...,"additional_data":{}}`.

### 4.3 `get_chapter` — Notion `GET /v1/pages/{page_id}`
**Params:** `page_id` (path).
**Returns:** the `Chapter` (page object).

### 4.4 `update_chapter` — Notion `PATCH /v1/pages/{page_id}`
**Params:** `properties` (object; e.g., set `Status` select to `Draft`), `icon`, `cover`, `is_locked` (boolean), `template` (object), `erase_content` (boolean; **destructive, irreversible via API**), `in_trash` (boolean), `is_archived` (boolean).
**Behavior:** Returns updated page. Updating `rollup`, `created_by`, `created_time`, `last_edited_by`, `last_edited_time` values is **not supported**; a page's `parent` **cannot** be changed (source: [Update a page](https://developers.notion.com/reference/patch-page)).
**Errors:** same error object shape as 4.2.

### 4.5 `list_chapters` — Notion query endpoint
`POST /v1/data-sources/{data_source_id}/query` (documented as *Query a data source*; pre-2025-09-03 form `POST /v1/databases/{database_id}/query` — source: [Query a database](https://developers.notion.com/reference/post-database-query)).
**Params:** `filter` (object; e.g., `{"property":"Status","select":{"equals":"Draft"}}`, supports `and`/`or` compound), `sorts` (array), `start_cursor` (string), `page_size` (integer, max 100), `filter_properties` (query param).
**Returns:** paginated list: `{"object":"list","results":[Chapter...],"has_more":false,"next_cursor":null}`. If no filter is provided, non-archived pages are returned with pagination. 404 if the database/data source doesn't exist or isn't shared.

### 4.6 `append_notes` — Notion `PATCH /v1/blocks/{block_id}/children`
**Params:** `block_id` (path; a page ID is valid since pages are blocks), `children` (array, required, **max 100** block objects, e.g., `{"paragraph":{"rich_text":[...]}}`), `position` (object, optional: `{"after_block":{"id":...}}`, `{"type":"start"}`, or default `end`).
**Returns:** list of the created block objects. Note: rich text content per block ≤ 2000 chars; create-a-page `children` also caps at 100 (source: [Working with page content](https://developers.notion.com/guides/data-apis/working-with-page-content)).

### 4.7 `get_notes` — Notion `GET /v1/blocks/{block_id}/children`
**Params:** `block_id` (path), `start_cursor`, `page_size` (max 100).
**Returns:** paginated block list envelope (see Response Examples). Blocks with `has_children: true` require recursive calls to read nested content.

### 4.8 `update_note` — Notion `PATCH /v1/blocks/{block_id}`
**Params:** `block_id` (path), one block-type object (e.g., `{"paragraph":{"rich_text":[...]}}`), `in_trash` (boolean).
**Behavior:** **Replaces the entire value for the given field**; omitted fields are unchanged. Children cannot be updated through this endpoint (use `append_notes`). Returns the updated block. 400 if the type/input is wrong; 404 if the block doesn't exist, is trashed, or inaccessible (source: [Update a block](https://developers.notion.com/reference/update-a-block)).

### 4.9 `delete_note` — Notion `DELETE /v1/blocks/{block_id}`
**Params:** `block_id` (path).
**Behavior:** Moves the block to trash; the response is the block object with `in_trash: true`. Equivalent to `update_note` with `in_trash: true`.

---

## 5. State & Rules

**Transcription surface (source: [Speech-to-Text guide](https://developers.openai.com/api/docs/guides/speech-to-text), [Create transcription reference](https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create)):**
- Synchronous and stateless: no `queued/processing/completed` lifecycle; a single request returns the final transcript.
- File limits: ≤ 25 MB; larger recordings must be compressed or split (avoid splitting mid-sentence).
- `whisper-1` prompt is limited to 224 tokens; `gpt-transcribe` accepts `prompt` + `keywords` + `languages` (don't send `language` with `gpt-transcribe`).
- `timestamp_granularities[]` only works with `response_format=verbose_json` and only for `whisper-1`; word timestamps add latency.
- `gpt-4o-transcribe`/`gpt-4o-mini-transcribe` support only `response_format=json`; `gpt-4o-transcribe-diarize` requires `chunking_strategy` for inputs > 30 s and does not support `prompt`.
- `stream=true` is ignored for `whisper-1`.
- Keywords are hints, not required output; a keyword containing `\n`, carriage return, or line feed rejects the whole request.

**Notion surface (source: [Request limits](https://developers.notion.com/reference/request-limits), [Working with page content](https://developers.notion.com/guides/data-apis/working-with-page-content), [Update a block](https://developers.notion.com/reference/update-a-block), [Update a page](https://developers.notion.com/reference/patch-page)):**
- **Pagination:** list endpoints return max 100 results; iterate with `next_cursor`/`start_cursor` until `has_more=false`.
- **Size limits:** rich text `text.content` ≤ 2000 chars; URLs ≤ 2000 chars; any array (incl. `children`, rich text arrays) ≤ 100 elements; request payload ≤ 1000 block elements and 500 KB overall. Exceeding → `validation_error` (400).
- **Rate limits:** ~3 requests/second per connection (per-workspace limits also apply) → `rate_limited` (429) or `service_overload` (529); honor `Retry-After`, exponential backoff + jitter, retry only 429/529 (and idempotent 5xx).
- **Immutability:** page `parent` cannot be changed; `rollup`/`created_*`/`last_edited_*` properties cannot be set via API; `table_width` cannot be changed after table creation; a block's children cannot be updated in place (append only).
- **Content semantics:** `update_note` replaces the whole field value; `append_notes` appends at the end by default, or uses `position` (`after_block`/`start`/`end`); `erase_content` on a page is destructive and irreversible via API.
- **Chapter lifecycle (environment convention, not API-enforced):** `Status` select transitions `Idea → Outline → Draft → Revised → Final`; "saving the first draft" = chapter page created/updated with `Status: Draft` plus the transcribed text persisted as paragraph blocks under that page.
- **Temporal rules:** `created_time`/`last_edited_time` are server-managed (ISO 8601 UTC); `Event Date` is a date property storing the memoir event date (e.g., June 1960 flood) and is filterable/sortable in `list_chapters`.

---

## 6. Reference Data

**A. Supported audio formats (OpenAI):** `flac`, `mp3`, `mp4`, `mpeg`, `mpga`, `m4a`, `ogg`, `wav`, `webm` — source: [Create transcription reference](https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create).

**B. Transcription models (OpenAI `AudioModel` enum):** `whisper-1`, `gpt-transcribe`, `gpt-4o-transcribe`, `gpt-4o-mini-transcribe`, `gpt-4o-mini-transcribe-2025-12-15`, `gpt-4o-transcribe-diarize` — same source.

**C. `response_format` values:** `json`, `text`, `srt`, `verbose_json`, `vtt`, `diarized_json` — same source.

**D. Chapter `Status` select options (Notion select property values, environment-authored):** `Idea`, `Outline`, `Draft`, `Revised`, `Final`.

**E. Starter Chapters database (12 rows; `Chapter Title` / `Status` / `Event Date`):**
| Chapter Title | Status | Event Date |
|---|---|---|
| The Store on Main Street | Outline | 1958-04-12 |
| Saturday Morning at Cheng Hardware | Idea | — |
| The 1960 Flood | Draft | 1960-06-14 |
| Sandbags at Dawn | Outline | 1960-06-14 |
| The Water Came Through the Cracks | Idea | 1960-06-15 |
| Mud and Oil | Idea | 1960-06-16 |
| Rebuilding the Shelves | Outline | 1960-07-02 |
| What We Saved | Idea | — |
| The Bell Over the Door | Idea | — |
| After the Waters Receded | Outline | 1960-08-20 |
| My Father's Ledger | Idea | — |
| The Store That Never Closed | Idea | — |

**F. Whisper `prompt` vocabulary for the memoir (dictation spelling guide; keeps names/terms accurate — technique from OpenAI's [prompting guide](https://developers.openai.com/api/docs/guides/speech-to-text#prompting)):** `Ching`, `Cheng Hardware`, `Main Street`, `the 1960 flood`, `levee`, `sandbag`, `gauge`, `culvert`, `cistern`, `kerosene`, `awning`, `fuse box`, `sump pump`, `ledger`, `hay bale`, `county road`.

**G. Notion block `color` enum (20 values):** `default`, `gray`, `brown`, `orange`, `yellow`, `green`, `blue`, `purple`, `pink`, `red`, `gray_background`, `brown_background`, `orange_background`, `yellow_background`, `green_background`, `blue_background`, `purple_background`, `pink_background`, `red_background`, `default` (for headings: + `_background` variants) — source: [Block reference](https://developers.notion.com/reference/block).

**H. Note block types usable in a chapter page (subset documented in [Block reference](https://developers.notion.com/reference/block)):** `paragraph`, `heading_1`, `heading_2`, `heading_3`, `heading_4`, `bulleted_list_item`, `numbered_list_item`, `to_do`, `quote`, `callout`, `toggle`, `divider`, `audio`, `image`, `child_page`, `table`.

---

## 7. Response Examples

### 7.1 `transcribe_audio` → JSON (verbatim from [Create transcription reference](https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create))
```json
{
  "text": "Imagine the wildest idea that you've ever had, and you're curious about how it might scale to something that's a 100, a 1,000 times bigger. This is a place where you can get to do that.",
  "usage": {
    "type": "tokens",
    "input_tokens": 14,
    "input_token_details": { "text_tokens": 0, "audio_tokens": 14 },
    "output_tokens": 45,
    "total_tokens": 59
  }
}
```

### 7.2 `transcribe_audio` → `verbose_json` with `timestamp_granularities[]=word` (verbatim from the same reference)
```json
{
  "task": "transcribe",
  "language": "english",
  "duration": 8.470000267028809,
  "text": "The beach was a popular spot on a hot summer day. People were swimming in the ocean, building sandcastles, and playing beach volleyball.",
  "words": [
    { "word": "The", "start": 0.0, "end": 0.23999999463558197 },
    { "word": "volleyball", "start": 7.400000095367432, "end": 7.900000095367432 }
  ],
  "usage": { "type": "duration", "seconds": 9 }
}
```

### 7.3 `transcribe_audio` → `diarized_json` (verbatim from the same reference)
```json
{
  "task": "transcribe",
  "duration": 27.4,
  "text": "Agent: Thanks for calling OpenAI support.\nA: Hi, I'm trying to enable diarization.\nAgent: Happy to walk you through the steps.",
  "segments": [
    { "type": "transcript.text.segment", "id": "seg_001", "start": 0.0, "end": 4.7, "text": "Thanks for calling OpenAI support.", "speaker": "agent" },
    { "type": "transcript.text.segment", "id": "seg_002", "start": 4.7, "end": 11.8, "text": "Hi, I'm trying to enable diarization.", "speaker": "A" },
    { "type": "transcript.text.segment", "id": "seg_003", "start": 12.1, "end": 18.5, "text": "Happy to walk you through the steps.", "speaker": "agent" }
  ],
  "usage": { "type": "duration", "seconds": 27 }
}
```

### 7.4 `transcribe_audio` with `stream=true` → SSE events (verbatim from the [Speech-to-Text guide](https://developers.openai.com/api/docs/guides/speech-to-text))
```
data: {"type":"transcript.text.delta","delta":" I","logprobs":[...]}
data: {"type":"transcript.text.delta","delta":" see","logprobs":[...]}
data: {"type":"transcript.text.done","text":"I see skies of blue and clouds of white, the bright blessed days, the dark sacred nights, and I think to myself, what a wonderful world.","logprobs":[...],"usage":{...}}
```

### 7.5 `create_chapter` → page object (shape from [Create a page](https://developers.notion.com/reference/post-page); demo values)
```json
{
  "object": "page",
  "id": "3c90c3cc-0d44-4b50-8888-8dd25736052a",
  "created_time": "2025-11-07T05:31:56Z",
  "last_edited_time": "2025-11-07T05:31:56Z",
  "in_trash": false,
  "is_archived": false,
  "is_locked": false,
  "url": "https://www.notion.so/The-1960-Flood-3c90c3cc0d444b5088888dd25736052a",
  "public_url": null,
  "parent": { "type": "data_source_id", "data_source_id": "c174b72c-d782-432f-8dc0-b647e1c96df6" },
  "properties": {
    "Chapter Title": { "id": "title", "type": "title", "title": [{ "type": "text", "text": { "content": "The 1960 Flood", "link": null }, "plain_text": "The 1960 Flood", "href": null }] },
    "Status": { "id": "st", "type": "select", "select": { "name": "Draft", "color": "yellow" } },
    "Event Date": { "id": "dt", "type": "date", "date": { "start": "1960-06-14", "end": null, "time_zone": null } },
    "People": { "id": "pp", "type": "rich_text", "rich_text": [] },
    "Notes": { "id": "nt", "type": "rich_text", "rich_text": [] }
  },
  "icon": { "type": "emoji", "emoji": "🌊" },
  "cover": null,
  "created_by": { "object": "user", "id": "45ee8d13-687b-47ce-a5ca-6e2e45548c4b" },
  "last_edited_by": { "object": "user", "id": "45ee8d13-687b-47ce-a5ca-6e2e45548c4b" }
}
```

### 7.6 `append_notes` / `get_notes` → paragraph block and rich text (verbatim from [Working with page content](https://developers.notion.com/guides/data-apis/working-with-page-content))
```json
{
  "object": "block",
  "id": "380c78c0-e0f5-4565-bdbd-c4ccb079050d",
  "type": "paragraph",
  "created_time": "",
  "last_edited_time": "",
  "has_children": false,
  "paragraph": {
    "rich_text": [
      {
        "type": "text",
        "text": { "content": "Grocery List", "link": null },
        "annotations": { "bold": false, "italic": false, "strikethrough": false, "underline": false, "code": false, "color": "default" },
        "plain_text": "Grocery List",
        "href": null
      }
    ]
  }
}
```

### 7.7 `get_notes` → paginated block-children list (verbatim from the same guide)
```json
{
  "object": "list",
  "results": [
    { "object": "block", "id": "380c78c0-...", "type": "paragraph", "paragraph": { "rich_text": [ { "type": "text", "text": { "content": "Grocery List" } } ] } }
  ],
  "has_more": false,
  "next_cursor": null
}
```

### 7.8 `update_note` → updated block (shape from [Update a block](https://developers.notion.com/reference/update-a-block); demo values)
```json
{
  "object": "block",
  "id": "c02fc1d3-db8b-45c5-a222-27595b15aea7",
  "type": "paragraph",
  "parent": { "type": "page_id", "page_id": "59833787-2cf9-4fdf-8782-e53db20768a5" },
  "created_time": "2025-11-07T05:31:56Z",
  "last_edited_time": "2025-11-07T06:12:04Z",
  "has_children": false,
  "in_trash": false,
  "paragraph": { "rich_text": [ { "type": "text", "text": { "content": "The water rose to the second shelf by noon.", "link": null } } ], "color": "default" }
}
```

### 7.9 Notion error object (shape from [Create a page](https://developers.notion.com/reference/post-page) / [Update a block](https://developers.notion.com/reference/update-a-block))
```json
{ "object": "error", "message": "body failed validation. Fix one: body.children should be defined, instead was `undefined`.", "status": 400, "code": "validation_error", "additional_data": {} }
{ "object": "error", "message": "Rate limit exceeded.", "status": 429, "code": "rate_limited", "additional_data": { "rate_limit_reason": "public_api_request_rate_limit" } }
```

### 7.10 End-to-end demo for the user story (contract shapes only; values illustrative)
1. `transcribe_audio(file=flood_dictation.wav, model="whisper-1", response_format="verbose_json", timestamp_granularities=["segment"], prompt="Ching, Cheng Hardware, the 1960 flood, levee, sandbag, gauge, culvert")` → `{task:"transcribe", language:"english", duration: 312.4, text: "...", segments: [{id:0, start:0.0, end:18.2, text:"It was the morning of June fourteenth, nineteen sixty...", ...}], usage:{type:"duration", seconds:312}}`.
2. `create_chapter(parent={data_source_id:"c174b72c-..."}, properties={"Chapter Title":{"title":[{"text":{"content":"The 1960 Flood"}}]},"Status":{"select":{"name":"Draft"}},"Event Date":{"date":{"start":"1960-06-14"}},"People":{"rich_text":[{"text":{"content":"Ching, Pa"}}]},"Notes":{"rich_text":[]}})` → page object (7.5).
3. `append_notes(block_id="<chapter_page_id>", children=[{paragraph:{rich_text:[{text:{content:"It was the morning of June fourteenth, nineteen sixty."}}]}}, ...])` → block list (7.6).
4. `get_notes(block_id="<chapter_page_id>", page_size=100)` → paginated block list (7.7).
5. `update_note(block_id="<block_id>", paragraph={rich_text:[{text:{content:"It was the morning of June 14, 1960, when the rain finally stopped."}}]})` → updated block (7.8).
6. `update_chapter(page_id="<chapter_page_id>", properties={"Status":{"select":{"name":"Draft"}}})` → updated page object; `list_chapters(filter={"property":"Status","select":{"equals":"Draft"}})` confirms the saved first draft.

*Sources inline above: OpenAI [Speech-to-Text guide](https://developers.openai.com/api/docs/guides/speech-to-text), [Create transcription reference](https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create); Notion [Working with page content](https://developers.notion.com/guides/data-apis/working-with-page-content), [Create a page](https://developers.notion.com/reference/post-page), [Update a page](https://developers.notion.com/reference/patch-page), [Append block children](https://developers.notion.com/reference/patch-block-children), [Update a block](https://developers.notion.com/reference/update-a-block), [Retrieve block children](https://developers.notion.com/reference/get-block-children), [Block](https://developers.notion.com/reference/block), [Request limits](https://developers.notion.com/reference/request-limits), [Query a database](https://developers.notion.com/reference/post-database-query), [Database](https://developers.notion.com/reference/database).*