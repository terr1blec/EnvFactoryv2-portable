1. **Direction**
   **TaskBoard** — Ridgeline Project Office's delivery-coordinator board system of record for the Tamarack Utilities "Meter Portal Rollout" (engagement MP-2026): the board, its five lists, its custom fields, the task cards, their list membership, assignee and due dates, and the dated activity history of every move and field change. It closes the ProjectOffice gap that no existing member owns task state: neighbouring environments are schedules of record (SessionBoard), public job boards (OpeningBoard) or case desks, none of which holds lists-as-state, board custom fields and per-card activity history.

2. **Overview**
   The operator is the delivery coordinator (Nia Okafor, single signed-in user, America/Denver). Two connected workflows: (a) *discovery and readback* — find the board by engagement code MP-2026, read its lists and custom-field definitions, locate task MP-148 by its key, and read its current list, due date, assignee, custom-field values and activity; (b) *the scope-change application* — move MP-148 from list Sprint 11 to Sprint 12, change its due date from 2026-07-24 to 2026-07-31, keep the METER workstream and High client-impact values, and record the decision reference D-7 and the peer-issued document reference on the card, so the activity history shows the move, the new due date and both citations. TaskBoard never decides the change: the decision (D-7, 16 July 2026) and the filed letter (TAM-SC-014) are facts produced elsewhere; TaskBoard records the coordinator's application of them and makes it readable.

   **Source basis and version.** The board/list/card/custom-field/activity model is grounded in **Trello's REST API v1** (Atlassian; `https://api.trello.com/1`, documentation: *Trello REST API — developer.atlassian.com/cloud/trello/rest/*, plus the *Trello Custom Fields* Power-Up API pages). That is the vendor contract I verify below: boards own lists, cards live in exactly one list, list membership *is* the state, cards carry `due`, `dueComplete`, `idMembers`, `pos`, `idShort`, `closed` and `dateLastActivity`, boards carry custom-field definitions and cards carry custom-field items, and every mutation appends an action to the board/card activity feed. Where the shared brief fixes something Trello does not model the same way (the task key `MP-148`, the engagement code `MP-2026`, date-only due dates, guarded writes), the difference is labelled an **adaptation**, not a vendor fact.

   **Scope and exclusions.** In scope: one board, its lists, custom-field definitions, cards, members, custom-field values, and the activity feed. Out of scope: attachments, checklists, labels-as-tags (the brief's two classification fields are modelled as board custom fields, which is the Trello construct that matches "custom fields"), comments beyond an optional audit note, notification/webhook delivery, board permission administration, and any other ProjectOffice member's records. TaskBoard does not verify the decision reference or the document reference against any other system, does not hold decision state (APPROVED/SUSPENDED/WITHDRAWN belongs to the wiki's decision log), and does not send email, file documents, post channel messages or book meetings.

3. **Entities**

   **Board** — the engagement's board of record. One per engagement; owns its lists, custom-field definitions, member roster and activity feed.
   Fields: local board id; `engagement_code` = `MP-2026` (**adaptation**: Trello has no engagement-code field — the nearest documented attributes are `name`, `desc` and `idOrganization`; the brief fixes the board name as "MP-2026 Delivery", so the code is carried as a local board attribute rather than parsed out of the name); `name` = "MP-2026 Delivery"; `desc` (may name the client engagement, Tamarack Utilities / Meter Portal Rollout); `closed` (archived flag); `date_last_activity`; `created_at`. Trello documents `prefs` (permission level, voting, comments), `shortLink`/`url`, `labelNames`, `starred`, `subscribed`; none are consequential here.

   **BoardList** — a column on the board; membership in a list is the task's state, because Trello has no separate status field.
   Fields: local list id; `id_board`; `name`; `pos`; `closed`; `card_count` (derived); optional `soft_limit` (Trello documents a nullable soft limit per list). Opening set, fixed by the shared code set and by the brief's list vocabulary: **Intake, Sprint 11, Sprint 12, Client review, Done**, in that order. List names are the only movement vocabulary for this engagement; a task never carries a separate "status" value.

   **CustomFieldDefinition** — a board-level field definition (Trello "Custom Fields" object). Owns the closed option sets the brief calls code sets.
   Fields: local field id; `id_model` (board); `model_type` = `board`; `name`; `type` (Trello documents `checkbox`, `date`, `list`, `number`, `text`); `pos`; `display` (`cardFront`, `name`, `pos`); for `type: "list"`, an ordered `options` array of `{id, value, color, pos}`.
   Opening definitions: **Workstream** (list; options `METER`, `BILL`, `PORTAL` — the shared closed set, all three present), **Client impact** (list; options `High`, `Medium`, `Low`), **Decision reference** (text), **Document reference** (text). The two text definitions exist at opening with **no value on any card**; a definition is not evidence that a citation was made.

   **Card** (the task) — the unit of work the coordinator moves and re-dates.
   Fields: local card id; **`task_key`** = `MP-148` (**adaptation**: Trello's card identifiers are the 24-character `id` and a per-board integer `idShort`; the brief's `MP-<n>` key is a local formatted key carried alongside them, and must not be derived from a fresh board's `idShort` counter — a board that opens with a handful of cards cannot legitimately reach short number 148); `id_board`; `id_list` (exactly one); `name` = "Meter data migration — batch reconciliation"; `desc`; **`due_date`** (see the date rule in State & Rules); `due_complete` (Trello `dueComplete` boolean, default false); `start_date` (optional, Trello `start`); `id_members` (Trello allows several assignees; the brief speaks of "assignee", so the local model may permit one or more — see the assignee note below); `pos` (Trello float, or `top`/`bottom` on write); `closed` (archived); `date_last_activity`; `created_at`; the card's custom-field values (next entity).

   **CustomFieldValue** (Trello "custom field item") — one card's value for one board field definition.
   Fields: local item id; `id_custom_field`; `id_model` (card); `model_type` = `card`; typed `value`: for a `list` field Trello documents the option pointer (`idValue` → an option id defined on that field); for a `text` field a string (`text`). Trello also documents `checked` (checkbox), `date` (date), `number` (number) shapes — unused here. Values are replaced, not versioned: the *activity* entry, not the item, carries the old value.

   **CardActivity** (Trello "action") — the dated, append-only record that makes the change auditable; this is the entity the wiki and meeting steps rely on.
   Fields: local action id; `id_card`; `id_board`; `type` (documented types used here: `createCard`, `updateCard`, `updateCustomFieldItem`, `addMemberToCard`; `commentCard` if Draft wants an audit note); `date` (ISO-8601 UTC instant); `id_member_creator`; `data` carrying, per type, the card/board identity and the before/after evidence: for a move, `listBefore` and `listAfter` objects (`{id, name}`); for a re-date, `old.due` and the new value; for a field change, the field identity plus the old and new item value. Activity is never edited or deleted by the workflows above.

   **BoardMember** — the member roster a card can be assigned to.
   Fields: local member id; `full_name`; `username`; `initials`; `member_type`. Roles implied by the ecosystem: delivery coordinator (the operator), team lead, documentation editor, correspondence coordinator, records clerk. **Assignee note:** the shared facts do not state who owns MP-148, so the opening card may be left unassigned rather than inventing a person; the assignee is a field the coordinator can read and (if Draft exposes it) change.

4. **Tools**
   Verified Trello REST API v1 operations behind each capability are named; local tool names, signatures and envelopes are Draft's.

   - **Reference data / discovery read** — no single Trello endpoint; compose from `GET /1/members/{id}/boards` (fields/filter) and `GET /1/boards/{id}`. Must return the closed code sets the writes validate against: workstream `METER/BILL/PORTAL`, client impact `High/Medium/Low`, the five list names in order, the custom-field `type` vocabulary, the activity `type` values used, and the member roster. Every other tool's arguments must be drawable from this read plus the board read, so no write is attempted from a guessed code.
   - **Find the board** — `GET /1/members/{id}/boards` and `GET /1/search` (`query`, `modelTypes=cards|boards`, `idBoards`, `partial`, `card_list`, `card_board`). Goal: resolve engagement code `MP-2026` to the board "MP-2026 Delivery". Effect: none. Refusal: no matching board returns an empty list, not a fabricated board.
   - **Read board structure** — `GET /1/boards/{id}` with `GET /1/boards/{id}/lists` (`filter` = `all|open|closed|none`, `fields`) and `GET /1/boards/{id}/customFields`. Goal: the coordinator sees the five lists with their ids and order, and each custom-field definition with its option ids and values, before moving anything. Must expose the *option ids*, because a list-field write is by option id, not by option label.
   - **Search cards** — `GET /1/search` (board-scoped) or `GET /1/boards/{id}/cards` with `filter` (`all|open|closed|none|visible`) and `fields`. Goal: find task `MP-148` by key or name within the engagement board and see which list it is in. Refusal: an unknown key returns no result; it is never treated as a new card.
   - **Read card** — `GET /1/cards/{id}` plus `GET /1/cards/{id}/customFieldItems`. Goal: the proof surface for "MP-148 is in Sprint 12 with due 2026-07-31 and both citations". Must return list id **and** list name, due date, due-complete, assignee(s), closed flag, `date_last_activity`, the task key, and every custom-field value with its field name and (for list fields) the option *value* — because the wiki step may only publish after the board shows this state.
   - **Read card activity** — `GET /1/cards/{id}/actions` (or `GET /1/boards/{id}/actions`) with `filter`, `since`, `before`, `limit` (Trello default 50, maximum 1000) and `page`. Goal: show that the move, the new due date and the two citation writes are dated entries naming Sprint 11 → Sprint 12, `old.due` 2026-07-24 → 2026-07-31, and the decision and document references. Effect: none. Must return the entries newest-first with their UTC instants so the operator can render them in America/Denver.
   - **Move a card** — `PUT /1/cards/{id}` with `idList` (Trello also documents a dedicated idList update endpoint for a card; treat that endpoint's exact path as **uncertain** and prefer the documented card update). Effect: `id_list` changes, `pos` is set within the target list, `date_last_activity` advances, and an `updateCard` action records `listBefore`/`listAfter`. Refusals: unknown card; unknown list; a list belonging to another board without an explicit board move (Trello requires `idBoard` alongside `idList` for a cross-board move — this workflow never crosses boards, so refuse); and, as an **adaptation**, a caller-supplied expected-current-list that does not match the card's actual list (Trello is last-write-wins with no optimistic concurrency; the guard is local auditability, not vendor behaviour).
   - **Change the due date** — `PUT /1/cards/{id}` with `due` (and optionally `dueComplete`). Effect: the due date changes, `date_last_activity` advances, and an `updateCard` action carries `old.due` and the new value. Refusals: unknown card; a due value that cannot be resolved to a valid America/Denver calendar date. **No** rule exists in the source for refusing a date earlier than today or outside a sprint window — do not invent one; the coordinator's authority to re-date is a business rule of the brief, not an API constraint.
   - **Set or clear a custom-field value** — `PUT /1/cards/{id}/customField/{idCustomField}/item` with a typed `value`, and the matching delete operation to clear. Goal: keep Workstream = `METER` and Client impact = `High` unchanged while setting **Decision reference** = `D-7` and **Document reference** = the reference FileRoom issues. Effect: the item value is replaced and an `updateCustomFieldItem` action records the field, the old value and the new value. Refusals: unknown field; a value that is not one of the field's defined options for a `list` field (Trello rejects invalid list options); an attempt to write a value to a field whose type does not accept that shape; and — **adaptation** — a clear of a citation that the operator has not explicitly asked to clear, so a known-good reference is never silently blanked. Note the write is by **option id** for list fields and by **string** for text fields, so the operator needs the board's field read first.
   - **Create a card** (optional, only if Draft wants an Intake path) — `POST /1/cards` with required `idList` and `name`, plus optional `desc`, `pos`, `due`, `dueComplete`, `idMembers`. Not required by the shared workflow; the opening card already exists and must not be re-created.
   - **Assign / unassign a member** (optional) — `PUT /1/cards/{id}` with `idMembers` (replace), or the add/remove member sub-resources. Not required by the shared workflow; if exposed, it must record `addMemberToCard`/`removeMemberFromCard` activity.

   Not needed and deliberately omitted: board creation, list creation/rename/archive in this workflow, label administration, checklist and attachment operations, cross-board moves, permanent deletion, webhooks, notification delivery, and the whole CRUD matrix for `desc`/`name` edits beyond the writes above.

5. **State & Rules**

   **List membership is the task state.** A task is in exactly one list of its board; there is no parallel status field, and no rule lets a task be in two lists or no list. The five lists of the engagement board (Intake, Sprint 11, Sprint 12, Client review, Done) are a closed set for this board; creating or renaming a list is out of scope for the workflow.

   **The scope-change application is four facts on one card, all of which must be readable before the wiki may publish.** After the coordinator's write, the card must show: `id_list` = Sprint 12; `due_date` = 2026-07-31; Workstream = METER and Client impact = High unchanged; Decision reference = D-7 and Document reference = the FileRoom-issued reference both non-empty. TaskBoard does not verify D-7 or the document reference against any peer, does not compute the new date, and does not hold decision state. **Ordering** (business rule from the shared workflow, not an API rule): the wiki publishes page version 4 only after the board shows Sprint 12 with due 2026-07-31, so Draft must ensure the board reaches the complete observable state before a wiki read; either one guarded write that sets list, due and both citations together, or a documented sequence whose completeness is provable from the card read. A partial state (moved but uncited) is an operator error to be completed, not a valid resting state for the handoff.

   **Due dates are America/Denver calendar dates.** The shared facts fix 2026-07-24 and 2026-07-31 as Denver calendar dates, not instants. Trello documents `due` as an ISO-8601 **datetime**, so the local field is a **date (YYYY-MM-DD) rendered in America/Denver**, adapted from the vendor's datetime. If a datetime is stored, it must resolve to the same Denver date: 2026-07-31 00:00 MDT is `2026-07-31T06:00:00Z`, whereas a naive UTC midnight (`2026-07-31T00:00:00Z`) is 2026-07-30 18:00 MDT and would silently move the due date a day earlier. Do not derive the Denver date by truncating a UTC instant.

   **The task key and the engagement code are carried, not computed.** `MP-148` is the operator's handle across MailDesk, FileRoom, ChannelDesk, WikiSpace and MeetingDesk; `MP-2026` is how TaskBoard and its peers match the engagement. Neither is derived from Trello's `idShort` or from the board name. A card created fresh on this board receives a local key from the board's own sequence; the opening card keeps `MP-148`.

   **Correction, replacement and terminal paths.** There is no edit of history: a mis-keyed due date is corrected by a further due write, a card moved to the wrong list is moved back, and a wrong citation is replaced by a further field write or cleared by an explicit clear. Each of those appends its own activity entry, and the earlier value survives in the earlier entry (`old.due`, `listBefore`/`listAfter`, old item value). Nothing in this workflow permanently deletes a card, a list or an activity entry; Trello's `closed` flag is an archive, and an archived card stays readable and re-openable. If the letter were withdrawn before the move, the correct outcome is that **no** move and **no** re-date is written — the card stays in Sprint 11 with due 2026-07-24 — so Draft must not seed any pre-applied change, must not treat a citation as authority to move, and must not implement a "suspend" state on the card (suspension lives in the wiki's decision log).

   **Opening state constraints.** At `2026-07-20T15:00:00Z` (09:00 MDT) the board exists with the five lists; MP-148 is in Sprint 11 with due 2026-07-24, Workstream METER, Client impact High, and **no** decision or document citation; every activity instant is at or before the opening instant. Any prior activity (card created, card placed in Sprint 11) must be ordinary board housekeeping dated before opening, not a version of the change the workflow is about to make.

   **Refusal vocabulary.** Unknown card key, unknown list, list on another board, invalid option for a list-type field, unknown field, and (adaptation) expected-current-state mismatch. Trello's own error bodies are **not verified** here: the REST API returns a variety of 400/401/404 responses and I have not confirmed a single stable JSON error envelope, so the local error shape is Draft's choice and must not be presented as a Trello contract.

   **Time and actor.** Activity `date` is a UTC instant; the operator reads it in America/Denver. The single signed-in operator is the delivery coordinator, who is the only member permitted to move a task or change its due date (business rule from the shared workflow). Other named members exist only as roster entries a card may be assigned to.

6. **Reference Data**

   | Set | Values | Needed by |
   |---|---|---|
   | Board lists (ordered, closed for this board) | `Intake`, `Sprint 11`, `Sprint 12`, `Client review`, `Done` | every move; the board read is the only legitimate source of list ids |
   | Workstream codes (closed) | `METER`, `BILL`, `PORTAL` | the Workstream custom field; MP-148 keeps `METER` |
   | Client impact (closed) | `High`, `Medium`, `Low` | the Client impact custom field; MP-148 keeps `High` |
   | Custom field types (Trello vocabulary) | `checkbox`, `date`, `list`, `number`, `text` | field read/write validation; only `list` and `text` are used here |
   | Custom field definitions on the board | Workstream (`list`), Client impact (`list`), Decision reference (`text`), Document reference (`text`) | the citation writes; the definitions exist at opening, their values do not |
   | Activity types used | `createCard`, `updateCard`, `updateCustomFieldItem`, `addMemberToCard`, (`commentCard`) | activity readback filter and rendering |
   | Member roster | delivery coordinator, team lead, documentation editor, correspondence coordinator, records clerk | assignee rendering; MP-148's assignee is not fixed by the shared facts |

   Peer-owned values are **not** lookup codes and must arrive only as operator-supplied references: the decision reference `D-7` (ChannelDesk owns the decision message and its date) and the document reference plus folder path (FileRoom owns them). TaskBoard stores them as opaque strings in the two text fields; it must not validate their format, must not derive a decision state from them, and must not keep its own catalogue of decisions or documents. Seed values alone are not a closed eligibility catalogue: the workstream and client-impact sets are closed because the brief says so, not because only some options appear on cards.

7. **Response Examples**

   All shapes below are **Trello REST API v1** (developer.atlassian.com/cloud/trello/rest/), reduced to the fields this workflow depends on; ids and timestamps are illustrative, and the two citation values are the ones the shared workflow fixes (`D-7`; the document reference is whatever FileRoom issues). Where Trello's type differs from the brief's field, the difference is noted.

   *Card (`GET /1/cards/{id}`, fields subset) — note `due` is an ISO-8601 UTC datetime while the brief's due date is a Denver calendar date:*
   ```json
   {
     "id": "6a0b1c2d3e4f5a6b7c8d9e0f",
     "idShort": 148,
     "name": "Meter data migration — batch reconciliation",
     "idBoard": "5f9e8d7c6b5a49382716a5b4",
     "idList": "6a0b1c2d3e4f5a6b7c8d9e11",
     "due": "2026-07-24T06:00:00.000Z",
     "dueComplete": false,
     "idMembers": [],
     "idLabels": [],
     "closed": false,
     "pos": 32768,
     "dateLastActivity": "2026-07-20T15:24:11.000Z",
     "shortLink": "kR7pQ2xL"
   }
   ```

   *List (`GET /1/boards/{id}/lists`) — newer optional attributes (`softLimit`, `type`, `color`, `limits`) vary by API revision and are marked uncertain:*
   ```json
   { "id": "6a0b1c2d3e4f5a6b7c8d9e11", "name": "Sprint 11", "closed": false, "idBoard": "5f9e8d7c6b5a49382716a5b4", "pos": 32768, "subscribed": false }
   ```

   *Custom field definition, `list` type (`GET /1/boards/{id}/customFields`) — the option **ids** are what a write needs:*
   ```json
   {
     "id": "6b1c2d3e4f5a6b7c8d9e0f12",
     "idModel": "5f9e8d7c6b5a49382716a5b4",
     "modelType": "board",
     "name": "Workstream",
     "type": "list",
     "pos": 16384,
     "display": { "cardFront": true, "name": "Workstream", "pos": 1 },
     "options": [
       { "id": "6c1d2e3f4a5b6c7d8e9f0a13", "value": "METER",  "color": "blue",   "pos": 1 },
       { "id": "6c1d2e3f4a5b6c7d8e9f0a14", "value": "BILL",   "color": "green",  "pos": 2 },
       { "id": "6c1d2e3f4a5b6c7d8e9f0a15", "value": "PORTAL", "color": "purple", "pos": 3 }
     ]
   }
   ```

   *Card custom field item (`GET /1/cards/{id}/customFieldItems`) — list value is an option pointer (`idValue`; the exact key name is documented for the Custom Fields API but worth re-checking against a live response), text value is a string:*
   ```json
   [
     { "id": "6d1e2f3a4b5c6d7e8f9a0b16", "idCustomField": "6b1c2d3e4f5a6b7c8d9e0f12", "idModel": "6a0b1c2d3e4f5a6b7c8d9e0f", "modelType": "card", "value": { "idValue": "6c1d2e3f4a5b6c7d8e9f0a13" } },
     { "id": "6d1e2f3a4b5c6d7e8f9a0b17", "idCustomField": "6b1c2d3e4f5a6b7c8d9e0f19", "idModel": "6a0b1c2d3e4f5a6b7c8d9e0f", "modelType": "card", "value": { "text": "D-7" } }
   ]
   ```

   *Activity entry for the move plus re-date (`GET /1/cards/{id}/actions`) — `listBefore`/`listAfter` and `old` are the auditable before/after evidence; a combined Trello `updateCard` carries both changes:*
   ```json
   {
     "id": "6e1f2a3b4c5d6e7f8a9b0c18",
     "idMemberCreator": "5d0e1f2a3b4c5d6e7f8a9b1c",
     "type": "updateCard",
     "date": "2026-07-20T15:24:11.000Z",
     "data": {
       "card":  { "id": "6a0b1c2d3e4f5a6b7c8d9e0f", "name": "Meter data migration — batch reconciliation", "idShort": 148 },
       "board": { "id": "5f9e8d7c6b5a49382716a5b4", "name": "MP-2026 Delivery" },
       "listBefore": { "id": "6a0b1c2d3e4f5a6b7c8d9e11", "name": "Sprint 11" },
       "listAfter":  { "id": "6a0b1c2d3e4f5a6b7c8d9e12", "name": "Sprint 12" },
       "old": { "idList": "6a0b1c2d3e4f5a6b7c8d9e11", "due": "2026-07-24T06:00:00.000Z" }
     }
   }
   ```

   *Activity entry for a custom-field write (`type: "updateCustomFieldItem"`) — field identity plus old and new item; the exact nested keys are documented for the Custom Fields API and are the least certain shape in this report:*
   ```json
   {
     "id": "6e1f2a3b4c5d6e7f8a9b0c19",
     "idMemberCreator": "5d0e1f2a3b4c5d6e7f8a9b1c",
     "type": "updateCustomFieldItem",
     "date": "2026-07-20T15:25:02.000Z",
     "data": {
       "card": { "id": "6a0b1c2d3e4f5a6b7c8d9e0f", "idShort": 148 },
       "customField": { "id": "6b1c2d3e4f5a6b7c8d9e0f19", "name": "Decision reference" },
       "customFieldItem": { "value": { "text": "D-7" } },
       "old": { "value": { "text": null } }
     }
   }
   ```

   **Unverified / left to Draft.** Trello's error envelopes, pagination cursors beyond `limit`/`page`/`before`/`since` on actions, whether a dedicated card-`idList` endpoint exists in addition to the card update, and the exact `idValue` and `updateCustomFieldItem` nested key names. The local board/card/list/activity JSON, list and activity pagination, and error shapes are Draft's, and no local envelope should be described as a Trello response.