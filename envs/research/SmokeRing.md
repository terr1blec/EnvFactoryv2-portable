# SmokeRing — Personal Smartphone + Group Messaging for the Sunday Brisket Cookout Crew

## 1. Direction
This is the first environment, so the gap is the user guidance itself: a **personal smartphone environment** (address book, message threads, notifications, calendar) whose **group messaging** coordinates a **Sunday brisket cookout crew**. It reproduces real, verifiable APIs: Android `ContactsContract`/`Telephony` (phone-side data), Twilio Conversations (group thread wire protocol), WhatsApp Cloud API message behaviors (reactions, polls, edit/delete windows), Google Calendar Events (the cookout schedule + RSVPs), and Apple APNs (notification payloads).

## 2. Overview
The environment is the user's phone ("you"), who runs the **Brisket Crew** group chat. Core resources:
- **Contact** (address book, Android ContactsContract) — crew members with phone numbers.
- **Conversation** (Twilio Conversations) — the group thread containing Participants and Messages; carries `state`, delivery summaries, and per-participant read position.
- **Participant** (Twilio Conversations) — each crew member's membership, with `messaging_binding`, role, and `last_read_message_index` (drives unread counts).
- **Message** (Twilio Conversations shape + WhatsApp Cloud API behaviors) — text, media, polls, reactions, with `delivery` summary and edit/delete windows.
- **Media** (Twilio Conversation Media) — camera-roll photos (brisket pics) attachable to messages.
- **CalendarEvent** (Google Calendar) — the Sunday cookout with attendees and RSVP `responseStatus`.
- **Notification** (Apple APNs) — derived badge/alerts for unread messages and event reminders.

Flow: search the address book → create the crew conversation → add participants → send text/media/polls, react, read receipts → schedule the cookout event, RSVP → check notifications.

## 3. Entities

### Contact — Android `ContactsContract` (Contacts, CommonDataKinds.Phone)
Purpose: the crew roster in the phone's address book.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | required, unique | — | `Contacts._ID`, opaque contact id (Android ContactsContract) |
| `display_name` | string | required | — | `DISPLAY_NAME` (ContactsContract) |
| `phone_numbers` | array[{number, type, label?}] | ≥1 | — | `CommonDataKinds.Phone.NUMBER`; `TYPE`: `1`=home, `2`=mobile, `3`=work (Phone.TYPE_HOME/TYPE_MOBILE/TYPE_WORK) |
| `photo_uri` | string | optional | null | `Contacts.PHOTO_URI` avatar |
| `last_updated` | datetime | server-set | — | ContactsContract sync column |

### Conversation — Twilio Conversations Conversation Resource
Purpose: the Brisket Crew group thread.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `sid` | string | `^CH[0-9a-fA-F]{32}$` | — | unique id (Twilio) |
| `account_sid` | string | `^AC…` | — | Twilio account |
| `chat_service_sid` | string | `^IS…` | — | Conversation Service |
| `messaging_service_sid` | string | `^MG…` | null | Messaging Service |
| `friendly_name` | string | ≤256 chars | null | "Brisket Crew" |
| `unique_name` | string | unique per app | null | addressable in place of sid |
| `attributes` | string | valid JSON | `"{}"` | free metadata (e.g. `{"crew":"brisket"}`) |
| `state` | enum | `initializing`\|`active`\|`inactive`\|`closed` | `active` | lifecycle state (Twilio) |
| `date_created` / `date_updated` | datetime | server-set | — | RFC3339 |
| `timers` | object | — | `{}` | `date_inactive`, `date_closed` |
| `url` / `links` | string/object | — | — | absolute URL; links to participants/messages/webhooks |
| `unread_count` *(derived)* | int | ≥0 | 0 | messages with `index` > my participant's `last_read_message_index`, not authored by me |

### Participant — Twilio Conversations Participant Resource
Purpose: crew membership in the group.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `sid` | string | `^MB[0-9a-fA-F]{32}$` | — | unique id (Twilio) |
| `conversation_sid` | string | `^CH…` | — | owning conversation |
| `identity` | string | ≤256, nullable | null | SDK user id |
| `attributes` | string | valid JSON | `"{}"` | e.g. `{"role":"pit_master"}` |
| `messaging_binding` | object | nullable | null | `{type:"sms", address, proxy_address}` |
| `role_sid` | string | `^RL…`, nullable | null | conversation Role |
| `date_created` / `date_updated` | datetime | — | — | RFC3339 |
| `last_read_message_index` | int | nullable | null | index of last read message (read receipts) |
| `last_read_timestamp` | datetime | nullable | null | timestamp of last read |
| `unread_count` *(derived)* | int | ≥0 | 0 | as above |

### Message — Twilio Conversation Message Resource (+ WhatsApp Cloud API overlays)
Purpose: a message in the crew thread; may be text, media, poll, or reaction-bearing.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `sid` | string | `^IM[0-9a-fA-F]{32}$` | — | unique id (Twilio) |
| `conversation_sid` | string | `^CH…` | — | owning conversation |
| `index` | int | ordered, may skip | 0 | position in conversation (Twilio) |
| `author` | string | — | `"system"` | channel-specific author id |
| `body` | string | ≤1600 chars, nullable | null | text content (Twilio) |
| `media` | array[{sid, size, content_type, filename}] | nullable | null | attached media (Twilio) |
| `participant_sid` | string | `^MB…`, nullable | null | author participant; null for system |
| `date_created` / `date_updated` | datetime | `date_updated` null until edited | — | RFC3339 |
| `delivery` | object | — | — | `{total, sent, delivered, read, failed, undelivered}` with values `all`\|`some`\|`none` (Twilio) |
| `attributes` | string | valid JSON | `"{}"` | metadata |
| `content_sid` | string | nullable | null | rich-content template id (not used here) |
| `reply_to_message_id` *(overlay)* | string | nullable | null | WhatsApp `context.message_id` — the message this replies to |
| `reactions` *(derived)* | array[{emoji, author, added_at}] | — | [] | aggregated WhatsApp-style reactions |
| `type` *(derived)* | enum | `text`\|`image`\|`poll`\|`reaction` | `text` | derived from content |
| `poll` *(overlay)* | object | nullable | null | `{title, options:[{id, description}], count}` (WhatsApp poll) |

### Media — Twilio Conversation Media
Purpose: camera-roll attachments (smoke-ring photos).
| field | type | constraints | description |
|---|---|---|---|
| `sid` | string | `^ME[0-9a-fA-F]{32}$` | media id |
| `size` | int | ≥0 | bytes |
| `content_type` | string | MIME | e.g. `image/jpeg` |
| `filename` | string | — | e.g. `smoke_ring_sunday.jpg` |

### CalendarEvent — Google Calendar Events resource
Purpose: the cookout schedule and RSVP tracking.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | base32hex, 5–1024 chars | auto | opaque id (Google Calendar) |
| `kind` | string | `"calendar#event"` | — | resource type |
| `status` | enum | `confirmed`\|`tentative`\|`cancelled` | `confirmed` | cancelled == deleted |
| `summary` | string | — | — | "Sunday Brisket Cookout" |
| `description` / `location` | string | — | — | free text |
| `start` / `end` | object | RFC3339 | — | `{dateTime, timeZone}` or `{date}` |
| `creator` / `organizer` | object | — | — | `{id, email, displayName, self}` |
| `attendees` | array | `email` required when adding | [] | `{id, email, displayName, optional, responseStatus, comment, additionalGuests}` |
| `attendees[].responseStatus` | enum | `needsAction`\|`declined`\|`tentative`\|`accepted` | `needsAction` | RSVP state, writable |
| `attendeesOmitted` | boolean | — | false | true ⇒ patch updates only participant responses |
| `reminders` | object | ≤5 overrides | calendar default | `{useDefault, overrides:[{method: email\|popup, minutes: 0–40320}]}` |
| `created` / `updated` | datetime | read-only | — | RFC3339 |
| `htmlLink`, `iCalUID`, `sequence` | string/int | — | — | standard fields |

### Notification — Apple APNs payload (derived, read-only)
Purpose: the phone's badge/alerts verifying unread messages and reminders.
| field | type | description |
|---|---|---|
| `aps` | object | `{alert:{title, body}, badge, sound}` (APNs) |
| `category` | string | `message` \| `reaction` \| `event_reminder` |
| `timestamp` | datetime | when generated |

## 4. Tools (26)

All IDs are returned by prior calls (Twilio-style SIDs, calendar event ids, contact ids). Errors use HTTP semantics: `400` validation, `403` not a participant/not allowed, `404` not found, `409` duplicate `unique_name` or already-participant, `410` edit/delete window expired (Twilio error codes; WhatsApp FAQ windows).

### Contacts (Android ContactsContract)
1. **search_contacts** — discover. `search_contacts(query: str, max_results: int = 10) -> [Contact]` — matches `display_name` prefix or phone number (ContactsContract query on `Contacts._ID`, `DISPLAY_NAME`, `Phone.NUMBER`). Empty list when no match. *(source: Android ContactsContract)*
2. **get_contact** — discover. `get_contact(contact_id: str) -> Contact`. `404` unknown id.

### Conversations (Twilio Conversations)
3. **create_conversation** — advance. `create_conversation(friendly_name: str, unique_name: str = None, attributes: str = "{}", state: str = "active") -> Conversation`. `POST /v1/Conversations`; `attributes` must be valid JSON (`400`), duplicate `unique_name` → `409`. *(source: Twilio Conversation Resource)*
4. **list_conversations** — discover/verify. `list_conversations(page_size: int = 50, page: int = 0, state: str = None) -> {conversations: [], meta}`. Sorted by recent activity; `state` filters `active|inactive|closed`. *(source: Twilio Conversation Resource)*
5. **get_conversation** — verify. `get_conversation(conversation_sid: str) -> Conversation` (accepts sid or `unique_name`). `404` unknown.
6. **add_participant** — advance. `add_participant(conversation_sid: str, contact_id: str, attributes: str = "{}", role_sid: str = None) -> Participant`. Resolves `contact_id` → `messaging_binding.address` (their phone) + `proxy_address` (the crew's Twilio number), Twilio `POST /Conversations/{sid}/Participants`. Duplicate phone in the conversation → `409`. *(source: Twilio Participant Resource)*
7. **list_participants** — discover. `list_participants(conversation_sid: str, page_size: int = 50, page: int = 0) -> {participants: [], meta}`.
8. **update_participant** — advance. `update_participant(conversation_sid: str, participant_sid: str, attributes: str = None, role_sid: str = None, last_read_message_index: int = None, last_read_timestamp: str = None) -> Participant`. Changes role/attributes or advances read position (powering `mark_read`). *(source: Twilio Participant Resource update)*
9. **remove_participant** — advance/recovery. `remove_participant(conversation_sid: str, participant_sid: str) -> 204`. Removed member keeps past messages; receives nothing new (Twilio semantics).

### Messages (Twilio Conversations + WhatsApp Cloud API behaviors)
10. **send_message** — advance. `send_message(conversation_sid: str, body: str, author: str, attributes: str = "{}", reply_to_message_id: str = None) -> Message`. `POST /Conversations/{sid}/Messages`; `body` ≤ 1600 chars. `reply_to_message_id` sets WhatsApp-style `context.message_id` (renders as reply); must reference a message in the same conversation (`400`). *(sources: Twilio Conversation Message Resource; WhatsApp Cloud API context)*
11. **send_media_message** — advance. `send_media_message(conversation_sid: str, media_id: str, body: str = None, author: str) -> Message`. Attaches camera-roll media (`media_id` is a `ME…` sid; `404` if not in the gallery) via Twilio `MediaSid`; `body` is an optional caption. Response `media: [{sid,size,content_type,filename}]`. *(source: Twilio Conversation Message Resource media)*
12. **list_messages** — discover. `list_messages(conversation_sid: str, order: str = "asc", page_size: int = 50, page: int = 0) -> {messages: [], meta}`. `order` ∈ `asc|desc` (Twilio query params).
13. **get_message** — verify. `get_message(conversation_sid: str, message_sid: str) -> Message`. Includes `delivery` summary (`total/sent/delivered/read/failed/undelivered`) and links to `delivery_receipts`.
14. **edit_message** — advance/recovery. `edit_message(conversation_sid: str, message_sid: str, body: str) -> Message`. `POST …/Messages/{Sid}` with new `Body` (Twilio update). Enforce WhatsApp's **15-minute edit window** from `date_created` (`410` after) and author-only (`403`). `date_updated` becomes non-null. *(sources: Twilio Conversation Message Resource update; WhatsApp FAQ "How to edit messages")*
15. **delete_message** — recovery. `delete_message(conversation_sid: str, message_sid: str, delete_for: str = "all") -> 204`. Twilio `DELETE …/Messages/{Sid}`; `delete_for: "all"` (WhatsApp "Delete for everyone") limited to the 2-day/60-hour window (`410` after); `delete_for: "me"` anytime. *(sources: Twilio Conversation Message Resource delete; WhatsApp FAQ "How to delete messages"; TechCrunch 2022)*
16. **react_to_message** — advance. `react_to_message(conversation_sid: str, message_sid: str, emoji: str) -> Message`. Sends WhatsApp reaction `{messaging_product, to, type:"reaction", reaction:{message_id, emoji}}`; single emoji replaces the sender's previous reaction (one reaction per user per message). *(source: WhatsApp Cloud API reaction messages)*
17. **remove_reaction** — recovery. `remove_reaction(conversation_sid: str, message_sid: str) -> 204`. Sends the same reaction payload with `emoji` set to an empty string `""`, removing the sender's reaction. *(source: WhatsApp Cloud API reaction docs mirrors: "send the same request with emoji set to an empty string (\"\")")*
18. **create_poll** — advance. `create_poll(conversation_sid: str, question: str, options: [str], multiple_answers: bool = False) -> Message`. WhatsApp interactive poll; question ≤ 255 chars, 2–12 options, each option ≤ 100 chars; returns a `type:"poll"` message with `poll:{title, options:[{id,description}], count}`. *(sources: WhatsApp FAQ "How to use polls"; WhatsApp Cloud API interactive poll)*
19. **mark_read** — advance. `mark_read(conversation_sid: str, participant_sid: str = None) -> Participant`. Sets `last_read_message_index` = latest message index and `last_read_timestamp` = now (Twilio participant update), zeroing the derived `unread_count`. *(source: Twilio Participant Resource update)*

### Calendar (Google Calendar API v3)
20. **create_event** — advance. `create_event(summary: str, start_date_time: str, end_date_time: str, time_zone: str = None, location: str = None, description: str = None, attendees: [{email, display_name?}] = [], reminders: {use_default, overrides} = None) -> CalendarEvent`. `events.insert` on the primary calendar; each attendee requires an RFC5322 `email`. *(source: Google Calendar events reference)*
21. **list_events** — discover. `list_events(time_min: str = None, max_results: int = 100, single_events: bool = True) -> {items: [CalendarEvent]}`. `events.list`; `timeMin` filters upcoming cookouts.
22. **get_event** — verify. `get_event(event_id: str) -> CalendarEvent`. `404` unknown/cancelled-without-details.
23. **update_event** — advance. `update_event(event_id: str, summary=None, start=None, end=None, location=None, description=None, attendees_add=[{email}], reminders=None) -> CalendarEvent`. `events.patch` semantics (specified fields replace; array fields replace whole arrays). *(source: Google Calendar events reference, patch semantics)*
24. **rsvp_event** — advance. `rsvp_event(event_id: str, response_status: str, attendee_email: str = "self") -> CalendarEvent`. `events.patch` with `attendeesOmitted: true` and only the caller's attendee entry updated — "this parameter can be used to only update participant responses". `response_status` ∈ `needsAction|declined|tentative|accepted`. *(source: Google Calendar events reference, attendeesOmitted)*
25. **cancel_event** — recovery. `cancel_event(event_id: str) -> CalendarEvent`. Sets `status: "cancelled"` (deleted). *(source: Google Calendar events reference, status)*

### Notifications (Apple APNs shape, derived)
26. **list_notifications** — verify. `list_notifications() -> [Notification]`. Read-only: one APNs-shaped notification per unread message (badge = total unread across conversations) plus one `event_reminder` per cookout reminder that has fired. Verifies effects of `send_message`, `react_to_message`, `mark_read`, and `create_event` reminders. *(source: Apple APNs remote notification payload)*

**Excluded source operations (redundant/peripheral):** Twilio webhook resources, timers config, Roles/Service admin, Content/`ContentSid` rich templates, Media binary download, delivery-receipts subresource (folded into `delivery`), Participant-Conversation index; WhatsApp template/media-upload/contacts-check endpoints (media comes from the camera roll); Google Calendar `quickAdd`, `move`, `import`, `watch`, `instances`; Android provider raw inserts.

## 5. State & Rules

- **Conversation lifecycle** (Twilio): `initializing → active → inactive → closed`; default `active`. Participants can be added/removed at any `active`/`inactive` state; removing a participant does **not** delete their past messages; the removed participant receives no new messages. *(source: Twilio Conversation/Participant resources)*
- **Message lifecycle**: create → delivery summary transitions (`sent: all|some|none` → `delivered` → `read` → `failed`/`undelivered`); `date_updated` stays `null` until edited, then set on every edit. Deleting removes the message from all members' history. *(sources: Twilio Message resource; delivery object)*
- **Edit window**: a message may be edited only within **15 minutes** of sending; after that `410`. Only the author may edit. *(source: WhatsApp FAQ "How to edit messages")*
- **Delete windows**: `delete_for: "all"` only within **2 days (60 hours)** of sending (`410` after); `delete_for: "me"` always allowed. *(sources: WhatsApp FAQ "How to delete messages"; TechCrunch Aug 9, 2022)*
- **Reactions**: one reaction per author per message — sending a new emoji replaces the prior one; removing sends `emoji: ""`; reaction `emoji` must be a single emoji character. *(source: WhatsApp Cloud API reaction messages mirrors)*
- **Poll rules**: question ≤ 255 chars; 2–12 options; each option ≤ 100 chars; `multiple_answers` defaults false; duplicate option text rejected. *(sources: WhatsApp FAQ "How to use polls"; Green-API SendPoll)*
- **Unread/read receipts**: unread count per participant = messages with `index > last_read_message_index` not authored by that participant; `mark_read` sets `last_read_message_index`/`last_read_timestamp` (Twilio participant fields); badges aggregate across conversations.
- **Reply context**: `reply_to_message_id` must reference a message in the same conversation (WhatsApp `context.message_id` rule).
- **Calendar rules** (Google): `status` default `confirmed`; cancel ⇒ `cancelled`; attendee `responseStatus` starts `needsAction` and moves to `accepted|declined|tentative`; `attendeesOmitted: true` patches only responses; reminders: max 5 overrides, `minutes` 0–40320; guests cannot modify by default (`guestsCanModify` false); attendee `email` required when adding. *(source: Google Calendar events reference)*
- **Temporal (seeded scenario)**: environment starts one week before a Sunday. Seed: the Brisket Crew conversation exists with 6 participants; the cookout event is created for the **upcoming Sunday 06:00** (brisket takes 12+ hours) at the park pavilion with reminders at −1440 min and −60 min; unread messages and reactions exist so `list_notifications` has content.

## 6. Reference Data

**Crew roster (Contact, 12 entries)** — name / mobile / role tag:
1. Marcus Reyes / +1 555 014 2271 / Pit Master
2. Dana Whitfield / +1 555 014 8832 / Fire Tender
3. Priya Nair / +1 555 016 5590 / Sides
4. Omar Haddad / +1 555 014 9910 / Rub & Sauce
5. Jess Tanaka / +1 555 013 4472 / Drinks & Ice
6. Sam Okafor / +1 555 017 3304 / Setup & Cleanup
7. Leo Marchetti / +1 555 012 7718 / Photographer
8. Rosa Delgado / +1 555 018 2265 / Backup Pit
9. Nate Calloway / +1 555 015 6631 / Firewood
10. Tanya Brooks / +1 555 019 8840 / Sides
11. Kim Park / +1 555 011 2257 / Drinks
12. Andre Silva / +1 555 016 4479 / Setup

**Crew roles (8)** — pit_master, fire_tender, sides, rub_sauce, drinks_ice, setup, cleanup, photographer. (Used in participant `attributes`, e.g. `{"role":"pit_master"}`.)

**Quick reactions (6, iOS Tapbacks)** — ❤️ 👍 👎 😂 ❗ ❓ *(source: Apple "React with Tapbacks in Messages on iPhone")*.

**Camera-roll media (4 items, Twilio Media shape)**:
- `MEaaa…01` smoke_ring_sunday.jpg image/jpeg 42176
- `MEaaa…02` brisket_sliced.jpg image/jpeg 38921
- `MEaaa…03` cooler_check.jpg image/jpeg 51203
- `MEaaa…04` coals_lit.mp4 video/mp4 884736

**Poll presets (WhatsApp constraints)** — "Who's bringing the charcoal?" [Me, Dana, Nate]; "Brisket done temp?" [195°F, 203°F, 205°F, "Probe like butter"]; "Fire up time?" [4 AM, 5 AM, 6 AM, "Whenever I wake up"].

**Event template** — summary "Sunday Brisket Cookout"; location "Riverside Park — Pavilion 4"; start Sunday 06:00, end 18:00, `timeZone: America/Chicago`; reminders `[{method:popup,minutes:1440},{method:popup,minutes:60}]` *(Google Calendar reminders shape)*.

## 7. Response Examples

**Create Conversation** (Twilio Conversation Resource — verbatim):
```json
{
  "sid": "CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "account_sid": "ACaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "chat_service_sid": "ISaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "messaging_service_sid": "MGaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "friendly_name": "Friendly Conversation",
  "unique_name": "unique_name",
  "attributes": "{\"topic\":\"feedback\"}",
  "date_created": "2015-12-16T22:18:37Z",
  "date_updated": "2015-12-16T22:18:38Z",
  "state": "inactive",
  "timers": { "date_inactive": "2015-12-16T22:19:38Z", "date_closed": "2015-12-16T22:28:38Z" },
  "bindings": {},
  "url": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "links": {
    "participants": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Participants",
    "messages": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Messages",
    "webhooks": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Webhooks",
    "export": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Export"
  }
}
```

**List Conversations** (Twilio Conversation Resource — verbatim):
```json
{
  "conversations": [
    {
      "sid": "CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "account_sid": "ACaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "chat_service_sid": "ISaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "messaging_service_sid": "MGaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "friendly_name": "Home Repair Visit",
      "unique_name": null,
      "attributes": "{\"topic\":\"feedback\"}",
      "date_created": "2015-12-16T22:18:37Z",
      "date_updated": "2015-12-16T22:18:38Z",
      "state": "active",
      "timers": { "date_inactive": "2015-12-16T22:19:38Z", "date_closed": "2015-12-16T22:28:38Z" },
      "bindings": {},
      "url": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "links": { "participants": "…/Participants", "messages": "…/Messages", "webhooks": "…/Webhooks", "export": "…/Export" }
    }
  ],
  "meta": {
    "page": 0,
    "page_size": 50,
    "first_page_url": "https://conversations.twilio.com/v1/Conversations?PageSize=50&Page=0",
    "previous_page_url": null,
    "url": "https://conversations.twilio.com/v1/Conversations?PageSize=50&Page=0",
    "next_page_url": null,
    "key": "conversations"
  }
}
```

**Add Participant (SMS)** (Twilio Participant Resource — verbatim):
```json
{
  "account_sid": "ACaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "conversation_sid": "CHXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
  "sid": "MBaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "identity": null,
  "attributes": "{\"role\":\"driver\"}",
  "messaging_binding": { "type": "sms", "address": "+15558675310", "proxy_address": "+15017122661" },
  "role_sid": "RLaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "date_created": "2015-12-16T22:18:37Z",
  "date_updated": "2015-12-16T22:18:38Z",
  "url": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Participants/MBaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "last_read_message_index": null,
  "last_read_timestamp": null
}
```

**Create Message (with delivery summary)** (Twilio Message Resource — verbatim):
```json
{
  "sid": "IMaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "account_sid": "ACaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "conversation_sid": "CHXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
  "body": "Ahoy there!",
  "media": null,
  "author": "smee",
  "participant_sid": "MBaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "attributes": "{\"importance\":\"high\"}",
  "date_created": "2015-12-16T22:18:37Z",
  "date_updated": "2015-12-16T22:18:38Z",
  "index": 0,
  "delivery": { "total": 2, "sent": "all", "delivered": "some", "read": "some", "failed": "none", "undelivered": "none" },
  "content_sid": null,
  "url": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Messages/IMaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "links": {
    "delivery_receipts": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Messages/IMaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Receipts",
    "channel_metadata": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Messages/IMaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/ChannelMetadata"
  }
}
```

**List Messages (media example)** (Twilio Message Resource — verbatim excerpt): a media message with `body: null`:
```json
{
  "sid": "IMaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "account_sid": "ACaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "conversation_sid": "CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "body": null,
  "media": [ { "sid": "MEaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "size": 42056, "content_type": "image/jpeg", "filename": "car.jpg" } ],
  "author": "cake_lover",
  "participant_sid": "MBaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "attributes": "{\"importance\":\"high\"}",
  "date_created": "2016-03-24T20:38:21Z",
  "date_updated": "2016-03-24T20:38:21Z",
  "index": 9,
  "delivery": { "total": 2, "sent": "all", "delivered": "some", "read": "some", "failed": "none", "undelivered": "none" },
  "content_sid": null,
  "url": "https://conversations.twilio.com/v1/Conversations/CHaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/Messages/IMaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "links": { "delivery_receipts": "…/Receipts", "channel_metadata": "…/ChannelMetadata" }
}
```

**React / Remove reaction** (WhatsApp Cloud API reaction messages — payload shape as documented; removal uses `""`):
```json
{
  "messaging_product": "whatsapp",
  "to": "15551234567",
  "type": "reaction",
  "reaction": { "message_id": "wamid.HBgLMTU1NTEyMzQ1NjcVAgoQ…", "emoji": "👍" }
}
```
Remove: same payload with `"emoji": ""`. Standard Cloud API send response (all message types):
```json
{
  "messaging_product": "whatsapp",
  "contacts": [ { "input": "15551234567", "wa_id": "15551234567" } ],
  "messages": [ { "id": "wamid.HBgLMTU1NTEyMzQ1NjcVAgoQ…" } ]
}
```
*(source: WhatsApp Cloud API Message API reference)*

**Calendar Event (inserted cookout)** (Google Calendar events reference — resource representation, English fields):
```json
{
  "kind": "calendar#event",
  "id": "0abc1234def56789",
  "status": "confirmed",
  "htmlLink": "https://www.google.com/calendar/event?eid=…",
  "created": "2025-06-08T18:30:00.000Z",
  "updated": "2025-06-08T18:31:12.000Z",
  "summary": "Sunday Brisket Cookout",
  "location": "Riverside Park — Pavilion 4",
  "creator": { "email": "you@gmail.com", "self": true },
  "organizer": { "email": "you@gmail.com", "self": true },
  "start": { "dateTime": "2025-06-15T06:00:00-05:00", "timeZone": "America/Chicago" },
  "end": { "dateTime": "2025-06-15T18:00:00-05:00", "timeZone": "America/Chicago" },
  "attendees": [
    { "email": "marcus.reyes@example.com", "displayName": "Marcus Reyes", "responseStatus": "accepted" },
    { "email": "dana.whitfield@example.com", "displayName": "Dana Whitfield", "responseStatus": "needsAction" }
  ],
  "reminders": { "useDefault": false, "overrides": [ { "method": "popup", "minutes": 1440 }, { "method": "popup", "minutes": 60 } ] }
}
```

**Notification** (Apple APNs remote-notification payload — verbatim shape):
```json
{
  "aps": {
    "alert": { "title": "Brisket Crew", "body": "Marcus: Smoke's rolling at 250°F 🔥" },
    "badge": 3,
    "sound": "default"
  },
  "category": "message",
  "timestamp": "2025-06-14T08:12:00Z"
}
```
*(source: Apple Developer "Generating a remote notification")*

---

**Sources** — Twilio Conversations API (Conversation Resource, Conversation Message Resource, Conversation Participant Resource — twilio.com/docs/conversations-classic/api/…); WhatsApp Cloud API (Message API reference, reaction messages, interactive poll; WhatsApp FAQs: "How to edit messages" 6614640168569481, "How to delete messages" 1370476507114859, "How to use polls" 796470361614974; TechCrunch "WhatsApp extends time limit to delete a message to 60 hours" 2022-08-09; reaction-removal mirrors Turn.io/Dualhook); Google Calendar API v3 Events reference (developers.google.com/workspace/calendar/api/v3/reference/events); Android `ContactsContract` and `Telephony.TextBasedSmsColumns`/`Telephony.ThreadsColumns` (developer.android.com); Apple "React with Tapbacks in Messages on iPhone" (support.apple.com/guide/iphone/iph018d3c336) and APNs remote notification payload (Apple Developer).
