# 1. Direction

A deadline-driven cookout-coordination environment for the **Trailblazers & Smoke Ring Crew** thread and the **Saturday cookout** event: a faithful WhatsApp Cloud API group thread + Google Calendar API v3 cookout event + Google Sheets API v4 menu/sign-up sheet, so the organizer can **check replies, lock the headcount, track menu quantities, and record who's bringing what before Friday's grocery run**. This fills the gap left by SmokeRing, which coordinates a cookout purely through chat and RSVP but has no structured planning layer — no headcount lock, no menu quantity math, no sign-up sheet, and no grocery-run deadline.

# 2. Overview

The environment seeds one week of real coordination around a Saturday (2026-08-22) cookout for 13 crew members (the BBQ-loving Smoke Ring crew plus the Trailblazers scout families). Three faithful, real-world surfaces mirror how this is actually done:

- **WhatsApp Cloud API** — the "Trailblazers & Smoke Ring Crew" group thread where people reply "I'm in", vote on a headcount poll, and react 👍. Message send payloads, inbound webhook message objects, poll messages, and reactions all follow the Cloud API shapes ([WhatsApp Cloud API — Send messages](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages), [Webhooks](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/webhooks)).
- **Google Calendar API v3** — the "Saturday Cookout" event whose `attendees[].responseStatus` and `additionalGuests` are the RSVP source of truth, and whose `extendedProperties.private` stores the headcount lock ([Calendar API events reference](https://developers.google.com/calendar/api/v3/reference/events)).
- **Google Sheets API v4** — the shared "Cookout Menu & Sign-Up" spreadsheet: a `Menu` tab (needed/committed/remaining per item, computed by real SUMIF formulas) and a `Sign-Ups` tab (who is bringing what, appended row by row) ([Sheets API v4 reference](https://developers.google.com/sheets/api/reference/rest)).

The environment clock starts **Wednesday 2026-08-19 08:00 CT**. The **grocery run is Friday 2026-08-21 18:00 CT**; the cookout is Saturday 11:00–17:00 CT. Scheduled inbound replies (thread messages, poll votes, RSVP changes, sign-ups) arrive as the clock advances, so the agent's job is: check replies → chase stragglers → lock the headcount → finalize menu quantities → verify the grocery list before the Friday deadline.

# 3. Entities

## 3.1 Thread (seeded workspace state; message objects faithful to WhatsApp Cloud API)
The pre-existing group chat "Trailblazers & Smoke Ring Crew". WhatsApp's group concept (name, owner, admins/members) is seeded environment state — the Cloud API itself does not expose a group-list endpoint, so the container is state while every message inside it is a faithful Cloud API object.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `g_...` | — | Environment thread id. |
| `name` | string | ≤256 chars | `"Trailblazers & Smoke Ring Crew"` | Group title. |
| `description` | string | | `"Saturday cookout — headcount + menu"` | Group purpose text. |
| `owner` | dict | `{name, phone}` | Jordan Alvarez | Group admin (the organizer). |
| `participants` | list[dict] | 13 entries | — | `{name, phone, affiliation, role: admin\|member}`; phone is the wa_id. |
| `created_at` | string | RFC3339 | 2026-08-10 | Group creation time. |
| `last_activity` | string | RFC3339 | — | Time of the newest message. |

## 3.2 Message (WhatsApp Cloud API message object + thread position)
A message in the thread. Text, poll, and reaction types use the Cloud API payload shapes verbatim; inbound messages mirror the webhook `messages[]` object ([Cloud API messages reference](https://developers.facebook.com/docs/whatsapp/cloud-api/reference/messages)).

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | `wamid.<base64url>` | Real WhatsApp message-id format. |
| `index` | integer | monotonic | Thread position; appended per message. |
| `author` | string | | Resolved display name; `"you"` for the organizer's sends. |
| `from` | string | E.164 | Sender wa_id (present on inbound). |
| `timestamp` | string | RFC3339 | Env stores RFC3339 (webhook uses Unix epoch). |
| `type` | string | `text\|poll\|reaction` | Content type (media/templates excluded). |
| `text` | dict | `{body}` | For `type=text`; body ≤4096 chars. |
| `poll` | dict | `{question:{text}, options:[{id, description}]}` | For `type=poll`; 2–12 options. |
| `reaction` | dict | `{message_id, emoji}` | For `type=reaction`. |
| `context` | dict | `{message_id}` | Reply-to context; must reference an existing thread message. |
| `reactions` | list[dict] | `[{emoji, author, added_at}]` | Derived aggregation, one entry per author. |

## 3.3 PollVote (simulated inbound state)
WhatsApp sends no GET for poll tallies; votes arrive asynchronously. The environment simulates this: each vote is `{message_id, voter, option_id, voted_at}`, seeded and scripted, and aggregated by `get_poll_votes`.

## 3.4 CalendarEvent (Google Calendar API v3 event resource, subset)
The Saturday Cookout (plus two minor seeded events). Fields follow the [events reference](https://developers.google.com/calendar/api/v3/reference/events); only fields the workflow touches are exposed.

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | opaque | Calendar event id. |
| `kind` | string | always `calendar#event` | Resource type. |
| `status` | string | `confirmed\|tentative\|cancelled` | Default confirmed. |
| `summary`, `description`, `location` | string | | Event text fields. |
| `start` / `end` | dict | `{dateTime, timeZone}` | RFC3339 + IANA zone. |
| `creator`, `organizer` | dict | `{id, email, displayName, self}` | Owner (Jordan Alvarez), `self: true`. |
| `attendees` | list[dict] | | `{id, email, displayName, responseStatus, additionalGuests, optional}`; `responseStatus` ∈ `needsAction\|declined\|tentative\|accepted`; `additionalGuests` is the real "number of additional guests" field. |
| `extendedProperties` | dict | `{private: {key: stringValue}}` | Private extended properties **values must be strings** (real constraint); stores the headcount lock. |
| `reminders` | dict | `{useDefault, overrides:[{method: email\|popup, minutes: 0–40320}]}` | ≤5 overrides. |
| `created`, `updated`, `iCalUID`, `sequence`, `htmlLink` | | | Standard event metadata. |

## 3.5 Spreadsheet (Google Sheets API v4 resource, subset) with row-level data
The shared "Saturday Cookout — Menu & Sign-Up" spreadsheet ([spreadsheets resource](https://developers.google.com/sheets/api/reference/rest/v4/spreadsheets)). Fields: `spreadsheetId`, `properties{title}`, `spreadsheetUrl`, `sheets[]` where each sheet is `{sheetId (numeric), title, index, sheetType, gridProperties{rowCount, columnCount}}`.

**Tab `Menu`** (columns A–G; rows: 1 header, 2–14 items):
`item_id | item | category | qty_needed | qty_committed | qty_remaining | status`
- `qty_committed` (E) is a real formula: `=SUMIF('Sign-Ups'!$B$2:$B, A2, 'Sign-Ups'!$C$2:$C)`.
- `qty_remaining` (F) is `=D2-E2`.
- `status` (G) is `=IF(E2<=0,"unclaimed",IF(F2<=0,"covered","short"))`.
Formulas recompute server-side after every write, exactly like Sheets; `get_menu` always returns computed values.

**Tab `Sign-Ups`** (columns A–D): `name | item | qty | notes`, header row 1, data from row 2. Each row is one person's commitment to one menu item (the "who's bringing what" record).

# 4. Tools

20 tools. Source operations excluded as redundant/peripheral: WhatsApp media upload, templates, business profile, message edit/delete, read receipts (SmokeRing owns the full Twilio/WhatsApp chat mechanics); Calendar create/cancel/quickAdd/instances/watch/ACL/colors/freeBusy/recurrence (the event exists and the workflow patches it); Sheets create/format/conditional-format/protected-ranges/developerMetadata/`includeGridData`.

## Messaging — thread (WhatsApp Cloud API)

### get_thread
Core use case: verify the group and roster. No parameters. Returns the `Thread`. No errors (thread is seeded).

### list_messages
Core use case: **check replies** — read who said what in the thread.
Params: `order` (`asc|desc`, default `asc`), `limit` (int, default 100).
Returns `{"messages": [Message]}`. Unknown values → 400. (WhatsApp webhook `messages[]` array shape; [webhooks guide](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/webhooks).)

### send_message
Core use case: follow up with the group (chase no-reply members, announce the lock).
Params: `body` (required, ≤4096 chars), `reply_to_message_id` (optional `wamid.…` in the same thread), `author` (default `"you"`).
Behavior: appends the organizer's message; returns the new `Message` with a `wamid.…` id. The send request body uses the Cloud API shape (`{"messaging_product":"whatsapp","type":"text","text":{"body":…},"context":{…}}`); group broadcast is simulated since Cloud API sends per-phone. Errors: 400 empty body / reply id not in thread.

### send_poll
Core use case: run the headcount poll ("Who's coming Saturday?").
Params: `question` (required, ≤100 chars), `options` (required, 2–12 strings, each ≤100 chars, no duplicates), `multiple_answers` (bool, default false).
Behavior: appends a poll message using the Cloud API poll payload (`{"type":"poll","poll":{"question":{"text":…},"options":[{"id","description"}]}}`). Errors: 400 on any constraint violation.

### get_poll_votes
Core use case: **check replies** via the poll — who voted and for what.
Params: `message_id` (required).
Returns `{poll, votes:[{name, option_id, voted_at}], tally:{option_id: count}, voted:[names], not_voted:[names]}` (owner excluded from `not_voted`). Errors: 404 unknown message or message is not a poll.

### add_reaction
Core use case: lightweight confirmations (react 👍 on the headcount message).
Params: `message_id`, `emoji` (single emoji char), `author` (default `"you"`).
Behavior: sends the Cloud API reaction payload `{"type":"reaction","reaction":{"message_id","emoji"}}`; replaces the author's prior reaction on that message. Returns the updated `Message` with derived `reactions`. Errors: 400 non-emoji; 404 unknown message.

## Calendar — the Saturday Cookout (Google Calendar API v3)

### list_events
Core use case: discover calendar events.
Params: `time_min` (RFC3339, optional), `max_results` (int, default 100), `single_events` (bool, default true).
Returns `{"items":[CalendarEvent]}` ([events.list](https://developers.google.com/calendar/api/v3/reference/events/list)). Errors: 400 bad `time_min`.

### get_event
Core use case: the RSVP source of truth — who accepted/declined/hasn't replied.
Params: `event_id` (optional; default = the Saturday Cookout event).
Returns the full `CalendarEvent` with `attendees[]`. Errors: 404.

### update_event
Core use case: patch cookout details, invite latecomers, set reminders, and write lock metadata.
Params: `event_id`, `summary`, `description`, `location`, `start` `{dateTime, timeZone}`, `end`, `attendees` (replacement array; existing `responseStatus` preserved for matching emails when omitted, new emails start `needsAction`), `extended_properties_private` (map string→string; replaces the whole private map), `reminders` `{useDefault, overrides}`.
Behavior: `events.patch` semantics — only provided fields change, arrays replace whole arrays ([events.patch](https://developers.google.com/calendar/api/v3/reference/events/patch)). Returns the updated `CalendarEvent`. Errors: 404 unknown event; 400 invalid field (bad email, >5 reminders, minutes outside 0–40320).

## Sheets — menu & sign-ups (Google Sheets API v4)

### get_spreadsheet
Core use case: discover the spreadsheet and the numeric `sheetId`s (required for `remove_signup`'s `deleteRows`).
Params: none. Returns the `Spreadsheet` resource ([spreadsheets.get](https://developers.google.com/sheets/api/reference/rest/v4/spreadsheets/get)).

### get_menu
Core use case: **menu quantities** — needed/committed/remaining/status per item.
Params: none. Returns a `ValueRange` for `'Menu'!A1:G{last}` with computed formula results ([values.get](https://developers.google.com/sheets/api/reference/rest/v4/spreadsheets.values/get)).

### get_signups
Core use case: **who's bringing what**.
Params: none. Returns a `ValueRange` for `'Sign-Ups'!A1:D{last}` (header row 1; A1 row numbers are implicit from the range and array positions).

### add_signup
Core use case: record a commitment ("Rosa is bringing 3 s'mores kits").
Params: `name` (must match a crew member, else 400), `item` (must match a Menu item, else 400), `qty` (positive number, else 400), `notes` (optional).
Behavior: `values.append` with `valueInputOption=USER_ENTERED, insertDataOption=INSERT_ROWS` ([values.append](https://developers.google.com/sheets/api/reference/rest/v4/spreadsheets.values/append)); Menu formulas recompute. Returns `AppendValuesResponse`. Errors: 400 invalid name/item/qty; 409 after the Friday 18:00 deadline (menu frozen).

### update_signup
Core use case: correct a sign-up (change quantity or notes).
Params: `row` (A1 row number ≥2), `name?`, `item?`, `qty?`, `notes?` (at least one).
Behavior: `values.batchUpdate` over the row's cells ([values.batchUpdate](https://developers.google.com/sheets/api/reference/rest/v4/spreadsheets.values/batchUpdate)); formulas recompute. Returns `BatchUpdateValuesResponse`. Errors: 400 no field/out-of-range row; 409 after deadline.

### remove_signup
Core use case: delete a mistaken sign-up.
Params: `row` (A1 row number ≥2; converted to 0-based grid index).
Behavior: `spreadsheets.batchUpdate` with `deleteRows{sheetId, startIndex, endIndex}` ([batchUpdate](https://developers.google.com/sheets/api/reference/rest/v4/spreadsheets/batchUpdate)); formulas recompute. Returns `{}`. Errors: 400 out-of-range row; 409 after deadline.

### update_menu_item
Core use case: adjust a needed quantity (e.g., bump buns because more kids).
Params: `item_id` (required, from Menu col A), `qty_needed` (required, positive number).
Behavior: `values.update` on the Menu row's D cell; recomputes E/F/G. Item names are the SUMIF join key and are intentionally not editable (renaming would orphan sign-up rows — excluded as peripheral). Returns `UpdateValuesResponse`. Errors: 404 unknown `item_id`; 400 invalid qty; 409 after deadline.

## Planning — derived workspace operations (grounded in the APIs above)

### get_cookout_status
Core use case: the dashboard — replies, headcount, poll, menu, deadline, grocery list.
Params: none. Returns the derived status object (see §7). No errors.

### lock_headcount
Core use case: **lock the headcount** before Friday's grocery run.
Params: `event_id` (optional; default cookout event).
Behavior: refuses 409 if already locked (`extendedProperties.private.headcount_locked == "true"`); refuses 400 if headcount < 1; refuses 409 if clock ≥ Friday 18:00 CT deadline; computes `headcount = 1 (owner) + Σ over accepted attendees of (1 + additionalGuests)`; then performs the real operation: `events.patch` writing `extendedProperties.private = {headcount_locked:"true", locked_headcount:"<n>", lock_timestamp:"<RFC3339>"}` (string values, per Calendar API constraint). Recovery path: `update_event` with `extended_properties_private={"headcount_locked":"false"}` clears the lock. Returns `{locked, headcount, locked_at, event}`.

### get_grocery_list
Core use case: what to buy on Friday.
Params: none. Returns the derived grocery list: Menu rows with `qty_remaining > 0`, plus totals and the deadline (see §7).

### advance_time
Core use case: move the clock to receive scheduled replies and test the deadline.
Params: `hours` (number > 0).
Behavior: advances the environment clock; fires every scheduled inbound event (thread message, poll vote, RSVP change incl. `additionalGuests`, sign-up) whose `scheduled_at ≤` new clock; returns `{now, fired:[…]}`. Errors: 400 non-positive hours.

# 5. State & Rules

- **Clock**: starts `2026-08-19T08:00:00-05:00` (America/Chicago); only `advance_time` moves it, monotonically forward.
- **Deadlines**: grocery run `2026-08-21T18:00:00-05:00`; cookout `2026-08-22T11:00:00-05:00 → 17:00:00-05:00`. After the grocery deadline, `lock_headcount`, `add_signup`, `update_signup`, `remove_signup`, and `update_menu_item` are refused (409, "grocery run deadline passed"); `send_message`/`send_poll`/`add_reaction` remain open (people still text; the menu is just frozen).
- **Headcount formula**: `1 (owner) + Σ(1 + additionalGuests)` over `responseStatus=accepted` attendees; declined and `needsAction` excluded. `additionalGuests` is the real Calendar field for "the 3 of us".
- **RSVP lifecycle**: attendee `responseStatus` only changes via scheduled inbound events fired by `advance_time` (simulating invitees replying); the organizer cannot RSVP for others but can add new attendees via `update_event` (they start `needsAction`).
- **Lock semantics**: lock writes the event's private extended properties; second lock → 409; unlock via `update_event` replacing the private map.
- **Sheet formula recomputation**: every append/update/delete on `Sign-Ups` or `Menu` recomputes `Menu!E` (SUMIF), `Menu!F` (difference), `Menu!G` (status); `get_menu` returns only computed values.
- **Validation**: `add_signup` name ∈ crew roster, item ∈ Menu items, qty positive number; `send_poll` question ≤100 chars, 2–12 unique options ≤100 chars; `send_message` body ≤4096 chars; `add_reaction` emoji is a single emoji; `update_event` reminders ≤5 overrides, minutes 0–40320, emails RFC5322; `extendedProperties.private` values must be strings.
- **Message lifecycle**: append-only; no edit/delete windows (SmokeRing covers those mechanics; excluded here as peripheral).
- **Reply channels may diverge** (realistic): e.g., Ben declined on the calendar but never voted; Priya accepted but never voted. "Checking replies" means reconciling calendar RSVPs, poll votes, and thread texts.

# 6. Reference Data

## 6.1 Crew roster (13) — thread participants & calendar attendees
| name | phone (wa_id) | email | affiliation | initial rsvp |
|---|---|---|---|---|
| Jordan Alvarez (you) | +15550142201 | jordan.alvarez@example.com | organizer | accepted (self) |
| Marcus Reyes | +15550142271 | marcus.reyes@example.com | smoke_ring | accepted, additionalGuests 2 |
| Dana Whitfield | +15550142272 | dana.whitfield@example.com | smoke_ring | accepted |
| Priya Nair | +15550142273 | priya.nair@example.com | smoke_ring | accepted |
| Tommy Okafor | +15550142274 | tommy.okafor@example.com | smoke_ring | needsAction |
| Ray Callahan | +15550142275 | ray.callahan@example.com | smoke_ring | declined |
| Chris Berman | +15550142281 | chris.berman@example.com | trailblazers | accepted |
| Alex Berman | +15550142282 | alex.berman@example.com | trailblazers | needsAction |
| Mei Tanaka | +15550142283 | mei.tanaka@example.com | trailblazers | accepted |
| Dev Patel | +15550142284 | dev.patel@example.com | trailblazers | accepted |
| Rosa Delgado | +15550142285 | rosa.delgado@example.com | trailblazers | needsAction |
| Ben Kowalski | +15550142286 | ben.kowalski@example.com | trailblazers | declined |
| Grace Oyelaran | +15550142287 | grace.oyelaran@example.com | trailblazers | needsAction |

## 6.2 Menu items (13) — `Menu` tab rows 2–14
| item_id | item | category | qty_needed |
|---|---|---|---|
| m01 | Burgers | Proteins | 24 |
| m02 | Hot dogs | Proteins | 24 |
| m03 | Brisket (lb) | Proteins | 10 |
| m04 | Potato salad (qt) | Sides | 4 |
| m05 | Coleslaw (qt) | Sides | 4 |
| m06 | Chips (bag) | Sides | 5 |
| m07 | Watermelon (whole) | Sides | 2 |
| m08 | Burger buns | Bread | 24 |
| m09 | Hot dog buns | Bread | 24 |
| m10 | Lemonade (gal) | Drinks | 4 |
| m11 | Iced tea (gal) | Drinks | 4 |
| m12 | S'mores kit | Dessert | 3 |
| m13 | Plates & napkins (set) | Supplies | 1 |

## 6.3 Seed sign-ups (6 rows, `Sign-Ups` rows 2–7)
| name | item | qty | notes |
|---|---|---|---|
| Marcus Reyes | Brisket (lb) | 10 | smoked Friday night |
| Dana Whitfield | Potato salad (qt) | 4 | family recipe |
| Chris Berman | Lemonade (gal) | 4 | will pick up Thursday |
| Dev Patel | Burgers | 12 | from Costco |
| Mei Tanaka | Iced tea (gal) | 4 | unsweetened + sweet |
| you | Plates & napkins (set) | 1 | from the garage |

## 6.4 Seed thread messages (7)
| index | author | time | type / body |
|---|---|---|---|
| 1 | you | Tue 08-18 20:00 | text "Crew! Trailblazers + Smoke Ring cookout Saturday at Riverside Pavilion 4. Reply here or on the invite — need a final headcount for Friday's grocery run. 🍔🔥" |
| 2 | Marcus Reyes | Tue 20:05 | text "I'm in — the 3 of us. Can bring brisket." |
| 3 | Dana Whitfield | Tue 20:11 | text "In! Bringing potato salad." |
| 4 | Chris Berman | Tue 20:24 | text "Berman crew is in — 2 adults + 2 kids. We'll grab drinks." |
| 5 | Rosa Delgado | Wed 07:52 | text "Tentative — will confirm tomorrow." |
| 6 | Ray Callahan | Wed 07:58 | text "Out this weekend, sorry!" |
| 7 | you | Wed 08:00 | text "Thanks all! I'll lock the count Friday morning." |

Poll message (sent Tue 20:15 by you, `wamid.…POLL`): question "Who's coming Saturday? (1 vote per family)", options `[{"1","I'm in"},{"2","I'm in + kids"},{"3","Can't make it"}]`.
Seed votes: Marcus→1, Dana→1, Chris→2, Mei→1, Dev→2, Ray→3.

## 6.5 Scheduled inbound script (fires via `advance_time`)
| scheduled_at | event |
|---|---|
| Thu 08-20 09:30 | Tommy texts "Count me in 🍔"; RSVP → accepted |
| Thu 09:32 | Tommy votes poll option 1 |
| Thu 12:00 | Rosa texts "We're in — me + the two kids! Signed up for s'mores."; RSVP → accepted, additionalGuests 2; sign-up Rosa→S'mores kit 3 |
| Thu 12:05 | Rosa votes poll option 2 |
| Thu 16:00 | Priya texts "Adding a +1 — she'll have chips. On the sheet."; RSVP additionalGuests 1; sign-up Priya→Chips (bag) 5 |
| Fri 08-21 08:30 | Grace texts "In! I'll bring the hot dogs."; RSVP → accepted; sign-up Grace→Hot dogs 24 |
| Fri 08:33 | Grace votes poll option 1 |
| Fri 09:00 | Alex texts "In — coleslaw on the way."; RSVP → accepted; sign-up Alex→Coleslaw (qt) 4 |
| Fri 09:03 | Alex votes poll option 1 |
| Fri 10:00 | Mei texts "Picked up the buns 🍔"; sign-up Mei→Burger buns 24 |

Final state if the agent locks after Fri 09:03: **headcount 16** (owner + Marcus 3 + Dana + Priya 2 + Tommy + Chris + Mei + Dev + Rosa 3 + Grace + Alex); poll tally {1:6, 2:3, 3:1}; grocery list = Burgers 12, Hot dog buns 24, Watermelon 2 (38 units total).

## 6.6 Seeded calendar events (3)
1. "Saturday Cookout — Trailblazers & Smoke Ring" — 2026-08-22 11:00–17:00 CT, "Riverside Park — Pavilion 4", 13 attendees per §6.1, reminders popup 1440 & 60 min, `extendedProperties.private={headcount_locked:"false", locked_headcount:"", lock_timestamp:""}`.
2. "Grocery Run" — 2026-08-21 17:30–18:30 CT, no attendees (private anchor for the deadline).
3. "Trailblazers Den Meeting" — 2026-08-20 18:30–20:00 CT, no attendees.

# 7. Response Examples

**list_messages** (Wed morning) — WhatsApp webhook `messages[]` shape:
```json
{
  "messages": [
    {
      "id": "wamid.HBgNSU1fQ1JFRVdfUFJPRFVDVElPTg==",
      "index": 1,
      "author": "you",
      "from": "+15550142201",
      "timestamp": "2026-08-18T20:00:00-05:00",
      "type": "text",
      "text": {"body": "Crew! Trailblazers + Smoke Ring cookout Saturday at Riverside Pavilion 4. Reply here or on the invite — need a final headcount for Friday's grocery run. 🍔🔥"},
      "context": null,
      "reactions": []
    },
    {
      "id": "wamid.HBgNUE9MTF9DT05URU5U",
      "index": 2,
      "author": "you",
      "from": "+15550142201",
      "timestamp": "2026-08-18T20:15:00-05:00",
      "type": "poll",
      "poll": {
        "question": {"text": "Who's coming Saturday? (1 vote per family)"},
        "options": [
          {"id": "1", "description": "I'm in"},
          {"id": "2", "description": "I'm in + kids"},
          {"id": "3", "description": "Can't make it"}
        ]
      },
      "reactions": []
    },
    {
      "id": "wamid.HBgNU0VSVklDRV9URVhU",
      "index": 3,
      "author": "Marcus Reyes",
      "from": "+15550142271",
      "timestamp": "2026-08-18T20:05:00-05:00",
      "type": "text",
      "text": {"body": "I'm in — the 3 of us. Can bring brisket."},
      "context": null,
      "reactions": [{"emoji": "👍", "author": "you", "added_at": "2026-08-18T20:06:00-05:00"}]
    }
  ]
}
```

**send_poll** — Cloud API poll send payload + returned poll message:
```json
{"messaging_product": "whatsapp", "recipient_type": "individual", "to": "+15550142201", "type": "poll",
 "poll": {"question": {"text": "Who's coming Saturday? (1 vote per family)"},
          "options": [{"id": "1", "description": "I'm in"}, {"id": "2", "description": "I'm in + kids"}, {"id": "3", "description": "Can't make it"}]}}
```
```json
{"id": "wamid.HBgNUE9MTF9DT05URU5U", "index": 2, "author": "you", "type": "poll",
 "poll": {"question": {"text": "Who's coming Saturday? (1 vote per family)"}, "options": [{"id": "1", "description": "I'm in"}, {"id": "2", "description": "I'm in + kids"}, {"id": "3", "description": "Can't make it"}]}}
```

**get_poll_votes**:
```json
{
  "poll": {"question": {"text": "Who's coming Saturday? (1 vote per family)"}},
  "votes": [
    {"name": "Marcus Reyes", "option_id": "1", "voted_at": "2026-08-18T20:16:00-05:00"},
    {"name": "Chris Berman", "option_id": "2", "voted_at": "2026-08-18T20:31:00-05:00"},
    {"name": "Ray Callahan", "option_id": "3", "voted_at": "2026-08-18T21:22:00-05:00"}
  ],
  "tally": {"1": 1, "2": 1, "3": 1},
  "voted": ["Marcus Reyes", "Chris Berman", "Ray Callahan"],
  "not_voted": ["Dana Whitfield", "Priya Nair", "Tommy Okafor", "Alex Berman", "Mei Tanaka", "Dev Patel", "Rosa Delgado", "Ben Kowalski", "Grace Oyelaran"]
}
```

**get_event** (Wednesday) — Calendar event resource (verbatim Google shape):
```json
{
  "kind": "calendar#event",
  "id": "saturday_cookout_2026",
  "status": "confirmed",
  "htmlLink": "https://www.google.com/calendar/event?eid=c2F0dXJkYXlfY29va291dA",
  "created": "2026-08-10T12:00:00.000Z",
  "updated": "2026-08-19T13:00:00.000Z",
  "summary": "Saturday Cookout — Trailblazers & Smoke Ring",
  "location": "Riverside Park — Pavilion 4",
  "creator": {"email": "jordan.alvarez@example.com", "displayName": "Jordan Alvarez", "self": true},
  "organizer": {"email": "jordan.alvarez@example.com", "displayName": "Jordan Alvarez", "self": true},
  "start": {"dateTime": "2026-08-22T11:00:00-05:00", "timeZone": "America/Chicago"},
  "end": {"dateTime": "2026-08-22T17:00:00-05:00", "timeZone": "America/Chicago"},
  "iCalUID": "saturday_cookout_2026@google.com",
  "sequence": 2,
  "attendees": [
    {"email": "jordan.alvarez@example.com", "displayName": "Jordan Alvarez", "responseStatus": "accepted"},
    {"email": "marcus.reyes@example.com", "displayName": "Marcus Reyes", "responseStatus": "accepted", "additionalGuests": 2},
    {"email": "dana.whitfield@example.com", "displayName": "Dana Whitfield", "responseStatus": "accepted"},
    {"email": "priya.nair@example.com", "displayName": "Priya Nair", "responseStatus": "accepted"},
    {"email": "tommy.okafor@example.com", "displayName": "Tommy Okafor", "responseStatus": "needsAction"},
    {"email": "ray.callahan@example.com", "displayName": "Ray Callahan", "responseStatus": "declined"},
    {"email": "chris.berman@example.com", "displayName": "Chris Berman", "responseStatus": "accepted"},
    {"email": "alex.berman@example.com", "displayName": "Alex Berman", "responseStatus": "needsAction"},
    {"email": "mei.tanaka@example.com", "displayName": "Mei Tanaka", "responseStatus": "accepted"},
    {"email": "dev.patel@example.com", "displayName": "Dev Patel", "responseStatus": "accepted"},
    {"email": "rosa.delgado@example.com", "displayName": "Rosa Delgado", "responseStatus": "needsAction"},
    {"email": "ben.kowalski@example.com", "displayName": "Ben Kowalski", "responseStatus": "declined"},
    {"email": "grace.oyelaran@example.com", "displayName": "Grace Oyelaran", "responseStatus": "needsAction"}
  ],
  "extendedProperties": {"private": {"headcount_locked": "false", "locked_headcount": "", "lock_timestamp": ""}},
  "reminders": {"useDefault": false, "overrides": [{"method": "popup", "minutes": 1440}, {"method": "popup", "minutes": 60}]}
}
```

**get_menu** — Sheets `values.get` ValueRange (computed after seed):
```json
{
  "range": "'Menu'!A1:G14",
  "majorDimension": "ROWS",
  "values": [
    ["item_id", "item", "category", "qty_needed", "qty_committed", "qty_remaining", "status"],
    ["m01", "Burgers", "Proteins", 24, 12, 12, "short"],
    ["m02", "Hot dogs", "Proteins", 24, 0, 24, "unclaimed"],
    ["m03", "Brisket (lb)", "Proteins", 10, 10, 0, "covered"],
    ["m09", "Hot dog buns", "Bread", 24, 0, 24, "unclaimed"],
    ["m12", "S'mores kit", "Dessert", 3, 0, 3, "unclaimed"]
  ]
}
```

**add_signup** — `values.append` request body and `AppendValuesResponse`:
```json
{"values": [["Rosa Delgado", "S'mores kit", 3, "3 kits — grahams + marshmallows"]],
 "valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"}
```
```json
{
  "spreadsheetId": "1Ck0Ok4t_Menu_Sign_Up_2026",
  "tableRange": "'Sign-Ups'!A1:D7",
  "updates": {"spreadsheetId": "1Ck0Ok4t_Menu_Sign_Up_2026", "updatedRange": "'Sign-Ups'!A8:D8", "updatedRows": 1, "updatedColumns": 4, "updatedCells": 4}
}
```

**lock_headcount** (after Fri 09:03 replies) — returns the patch result:
```json
{
  "locked": true,
  "headcount": 16,
  "locked_at": "2026-08-21T09:15:00-05:00",
  "event": {
    "id": "saturday_cookout_2026",
    "summary": "Saturday Cookout — Trailblazers & Smoke Ring",
    "extendedProperties": {"private": {"headcount_locked": "true", "locked_headcount": "16", "lock_timestamp": "2026-08-21T09:15:00-05:00"}},
    "attendees": [
      {"email": "jordan.alvarez@example.com", "displayName": "Jordan Alvarez", "responseStatus": "accepted"},
      {"email": "marcus.reyes@example.com", "displayName": "Marcus Reyes", "responseStatus": "accepted", "additionalGuests": 2},
      {"email": "priya.nair@example.com", "displayName": "Priya Nair", "responseStatus": "accepted", "additionalGuests": 1},
      {"email": "rosa.delgado@example.com", "displayName": "Rosa Delgado", "responseStatus": "accepted", "additionalGuests": 2}
    ]
  }
}
```
Refusal after the deadline:
```json
{"error": {"code": 409, "message": "grocery run deadline passed (2026-08-21T18:00:00-05:00) — headcount is locked for shopping"}}
```

**get_grocery_list** (after lock):
```json
{
  "clock": "2026-08-21T09:20:00-05:00",
  "grocery_run": "2026-08-21T18:00:00-05:00",
  "items": [
    {"item_id": "m01", "item": "Burgers", "category": "Proteins", "qty_needed": 24, "qty_committed": 12, "qty_remaining": 12},
    {"item_id": "m09", "item": "Hot dog buns", "category": "Bread", "qty_needed": 24, "qty_committed": 0, "qty_remaining": 24},
    {"item_id": "m07", "item": "Watermelon (whole)", "category": "Sides", "qty_needed": 2, "qty_committed": 0, "qty_remaining": 2}
  ],
  "total_items_to_buy": 3,
  "total_remaining": 38
}
```

**get_cookout_status** (Wednesday 08:00, before chasing):
```json
{
  "clock": {"now": "2026-08-19T08:00:00-05:00", "time_zone": "America/Chicago"},
  "deadline": {"grocery_run": "2026-08-21T18:00:00-05:00", "cookout": "2026-08-22T11:00:00-05:00", "hours_until_grocery_run": 58},
  "rsvp": {"total_invited": 13, "accepted": 7, "declined": 2, "no_reply": 4,
           "accepted_names": ["Jordan Alvarez", "Marcus Reyes", "Dana Whitfield", "Priya Nair", "Chris Berman", "Mei Tanaka", "Dev Patel"],
           "no_reply_names": ["Tommy Okafor", "Alex Berman", "Rosa Delgado", "Grace Oyelaran"]},
  "headcount": {"current": 10, "locked": false, "locked_count": null},
  "poll": {"sent": true, "votes": 6, "tally": {"1": 2, "2": 2, "3": 1},
           "not_voted": ["Dana Whitfield", "Priya Nair", "Tommy Okafor", "Alex Berman", "Dev Patel", "Rosa Delgado", "Ben Kowalski", "Grace Oyelaran"]},
  "menu": {"items": 13, "covered": 5, "short": 1, "unclaimed": 7},
  "signups": {"count": 6, "people_signed_up": ["Marcus Reyes", "Dana Whitfield", "Chris Berman", "Dev Patel", "Mei Tanaka", "you"]},
  "grocery_list": ["Burgers: 12 more", "Hot dogs: 24", "Coleslaw (qt): 4", "Chips (bag): 5", "Watermelon (whole): 2", "Burger buns: 24", "Hot dog buns: 24", "S'mores kit: 3"]
}
```

**advance_time(30)** (Wed 08:00 → Thu 14:00):
```json
{
  "now": "2026-08-20T14:00:00-05:00",
  "fired": [
    {"kind": "thread_message", "at": "2026-08-20T09:30:00-05:00", "author": "Tommy Okafor", "body": "Count me in 🍔"},
    {"kind": "rsvp_change", "at": "2026-08-20T09:30:00-05:00", "attendee": "Tommy Okafor", "response_status": "accepted"},
    {"kind": "poll_vote", "at": "2026-08-20T09:32:00-05:00", "voter": "Tommy Okafor", "option_id": "1"},
    {"kind": "thread_message", "at": "2026-08-20T12:00:00-05:00", "author": "Rosa Delgado", "body": "We're in — me + the two kids! Signed up for s'mores."},
    {"kind": "rsvp_change", "at": "2026-08-20T12:00:00-05:00", "attendee": "Rosa Delgado", "response_status": "accepted", "additional_guests": 2},
    {"kind": "signup", "at": "2026-08-20T12:00:00-05:00", "name": "Rosa Delgado", "item": "S'mores kit", "qty": 3},
    {"kind": "poll_vote", "at": "2026-08-20T12:05:00-05:00", "voter": "Rosa Delgado", "option_id": "2"}
  ]
}
```