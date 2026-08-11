# 1. Direction

**The Evening Book Club** — a social reading-club environment where a five-member club reads a book, collects favorite quotes into a shared reading notebook, and gathers for an evening discussion session about the book's film adaptation. As the first environment in the catalogue, it fills the social/community-reading gap with a faithful composite of four real-world APIs: Meetup (club, members, discussion session, RSVP, comments, attendance), Goodreads (book, quotes, reviews), Google Books (volume metadata), and TMDb (film adaptation + cast).

The demo club is the **Cerulean Book Club**, currently reading ***The Devil Wears Prada* by Lauren Weisberger (2003)** and discussing its **2006 film adaptation starring Meryl Streep as Miranda Priestly** (TMDb movie id `350`).

# 2. Overview

The environment models a real book club's full workflow using the documented contracts of four public APIs:

- **Meetup API** supplies the social spine: a *club* (= Meetup Group), *members* (= Meetup member profiles/roles), the *discussion session* (= Meetup Event with a default 3-hour duration), *RSVPs*, *event comments*, *attendance*, and *event ratings*.
- **Goodreads API** supplies the reading artifacts: the *book* (via `book.show`, `search.books`), the *quote* objects members favorite (Goodreads "Quotes" page structure, plus `quotes.create` and `rating.create`/`rating.destroy` like/unlike), and optionally *reviews* (`review.create`).
- **Google Books API** supplies canonical *volume* metadata (title, authors, ISBNs, publisher, published date, ratings, image links).
- **TMDb API** supplies the *film* entity and its *credits* (`/movie/{id}`, `/movie/{id}/credits`), which is how the environment proves the book's film adaptation stars Meryl Streep.

Relationships: a **club** has exactly 5 **members** (1 organizer + 4 members). The club selects a **book**, which has a **film** adaptation. Members add **quotes** to the shared **notebook** (the club's reading notebook of favorite quotes). The club schedules an evening **discussion session**; members **RSVP**, post **comments** during/after, organizers record **attendance**, and members who attended **rate** the session.

# 3. Entities

All entities use `snake_case`. Sources are cited inline.

## club (Meetup Group)
Purpose: the book club container. Fields from Meetup Group docs (`meetup.com/meetup_api/docs/2/groups/`, `EditGroup` `/{urlname}` params).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | string | required, e.g. `"6622782"` | Meetup-style group id |
| `urlname` | string | 6–60 chars; `^[a-z0-9-]+$` | URL name used for the group's web address |
| `name` | string | ≤ 60 chars | Display name, e.g. `Cerulean Book Club` |
| `description` | string | simple HTML | Summary of what the club is about |
| `who` | string | ≤ 32 chars | What members are called, e.g. `readers` |
| `join_mode` | enum | `open` \| `approval` \| `closed`; default `approval` | How members join (`open` any member, `approval` organizer approves, `closed` not accepting) |
| `visibility` | enum | `public` \| `public_limited` \| `members`; default `public` | Group visibility to non-members |
| `member_count` | int | ≥ 0 | Number of members (GetGroup `members` field) |
| `organizer` | member ref | required | The member who created the club |
| `topics` | array<topic_id> | max 15 (CreateGroupTopics) | e.g. `book_clubs`, `reading` |
| `created`, `updated` | datetime | server-set | Timestamps |

## member (Meetup Member + Profile)
Purpose: club participant. Fields from Meetup `EditMember`, `CreateProfile`/`EditProfile` (`/2/profile`), `GetProfiles` (`status=pending`), and role params (`add_role`: `coorganizer`, `event_organizer`, `assistant_organizer`).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | int | required | Member id |
| `name` | string | required | Display name |
| `bio` | string | ≤ 250 chars | Free-form bio (EditMember `bio`) |
| `intro` | string | optional | Group-profile intro shown at join (CreateProfile `intro`) |
| `role` | enum | `organizer` \| `coorganizer` \| `assistant_organizer` \| `event_organizer` \| `member`; default `member` | Role within the club |
| `title` | string | optional | Organizer-defined title (EditProfile `title`) |
| `status` | enum | `active` \| `pending` \| `declined` \| `left` | Membership status; `pending` from `GetProfiles?status=pending` |
| `joined_at` | datetime | server-set | When the profile was created |

## book (Google Books Volume + Goodreads book)
Purpose: the title under discussion. Primary schema from Google Books `Volume` (`developers.google.com/books/docs/v1/reference/volumes`); rating fields cross-checked with Goodreads `book.show`.

| field | type | constraints / default | description |
|---|---|---|---|
| `google_books_id` | string | required | Google Books volume id |
| `goodreads_book_id` | int | optional | Goodreads book id |
| `work_id` | int | optional | Goodreads work id (abstract work, one-to-many editions) |
| `title` | string | required | Volume title |
| `subtitle` | string | optional | Volume subtitle |
| `authors` | array<string> | required | Authors/editors |
| `publisher` | string | optional | Publisher (Volume `publisher`) |
| `published_date` | string | optional | e.g. `2003-04-01` |
| `description` | string | HTML synopsis | Volume `description` |
| `isbn_10`, `isbn_13` | string | optional | From `industryIdentifiers[]` (`ISBN_10`/`ISBN_13`) |
| `page_count` | int | optional | Volume `pageCount` |
| `categories` | array<string> | optional | e.g. `["Fiction"]` |
| `average_rating` | float | 1.0–5.0 | Volume `averageRating` / Goodreads `average_rating` |
| `ratings_count` | int | ≥ 0 | Volume `ratingsCount` / Goodreads `ratings_count` |
| `image_links` | object | optional | `smallThumbnail`, `thumbnail`, `small`, `medium`, `large` |
| `language` | string | ISO 639-1 | e.g. `en` |
| `preview_link`, `info_link`, `canonical_volume_link` | string | optional | Volume links |
| `film` | film ref | optional | The film adaptation (set by the club) |

## film (TMDb Movie + Credits)
Purpose: the "Meryl Streep film adaptation of the book". Schema from TMDb `GET /3/movie/{movie_id}` and `GET /3/movie/{movie_id}/credits` (`developer.themoviedb.org/reference/movie-details`).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | int | required, e.g. `350` | TMDb movie id |
| `title` | string | required | `The Devil Wears Prada` |
| `original_title` | string | required | |
| `overview` | string | required | Plot summary |
| `release_date` | string | `YYYY-MM-DD` | `2006-06-30` |
| `runtime` | int | minutes | `109` |
| `status` | string | e.g. `Released` | Release status |
| `tagline` | string | optional | |
| `vote_average`, `vote_count` | float / int | | Community score |
| `genres` | array<{id,name}> | | e.g. `[{ "id": 35, "name": "Comedy" }, { "id": 18, "name": "Drama" }]` |
| `budget`, `revenue` | int | | |
| `director` | string | from credits crew `job=="Director"` | `David Frankel` |
| `cast` | array<{actor, character, order}> | from credits cast | e.g. `Meryl Streep → Miranda Priestly` (person id `5064`) |
| `based_on` | book ref | optional | The novel it adapts |

## quote (Goodreads Quote)
Purpose: a quotable line from the book or film. Structure from the live Goodreads quotes page (`goodreads.com/work/quotes/38765-the-devil-wears-prada`): each quote has text, author, optional book, tags, and a like count ("165 likes"). Created via Goodreads `quotes.create`; liked via `rating.create`/`rating.destroy`.

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | int | required | Quote id |
| `text` | string | required, non-empty | The quoted line |
| `author` | string | required | e.g. `Lauren Weisberger` |
| `book_title` | string | optional | Book the quote is from |
| `work_id` | int | optional | Goodreads work id for book-linked quotes |
| `source` | enum | `book` \| `film`; default `book` | Whether the line is from the novel or the film |
| `tags` | array<string> | optional | e.g. `["fiction","humor"]`, `["movie"]` |
| `likes` | int | default 0 | Like count |
| `added_by` | member ref | required | Who added it |
| `added_at` | datetime | server-set | |

## notebook_entry (the club's "notebook")
Purpose: the shared reading notebook where members record favorite quotes plus a short note. Grounded in real book-club reading tools: Goodreads "Quotes" favorites and "Kindle Notes & Highlights", The StoryGraph's reading journal, and Fable's shared in-book highlights/notes (see `rosslibrary.org/clash-of-the-book-apps…` describing Fable highlights/reactions/notes shared with club members).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | string | required | e.g. `ntb-0001` |
| `club_id` | string | required | Owning club |
| `quote_id` | int | required | The favorite quote |
| `member_id` | int | required | Who added the entry |
| `note` | string | ≤ 500 chars, optional | Member's own comment on the quote |
| `added_at` | datetime | server-set | |

## discussion_session (Meetup Event)
Purpose: the evening discussion meeting. Schema/params from Meetup `CreateEvent` (`/2/event`) and `GetEvent`; time as ms since epoch on input, ISO-8601 with offset in responses (see GraphQL `dateTime`).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | string | required, alphanumeric | e.g. `305912103` |
| `club_id` / `urlname` | string | required | Hosting group |
| `name` | string | ≤ 80 chars | e.g. `Evening Discussion: The Devil Wears Prada (book vs. film)` |
| `description` | string | HTML, ≤ 50,000 chars | Session description |
| `time` | datetime | input: ms epoch; response: ISO-8601 with offset | Start time — **evening** (see State & Rules) |
| `duration` | string | ISO-8601 duration; default `PT3H` | Duration; "when not specified, a default of 3 hours may be assumed" (Meetup) |
| `status` | enum | `draft` \| `upcoming` \| `past` \| `cancelled` | Lifecycle status |
| `publish_status` | enum | `draft` \| `published` | CreateEvent param; drafts queryable with `status=draft` |
| `rsvp_open`, `rsvp_close` | datetime \| null | ms epoch or relative `d/w/m` | RSVP window |
| `rsvp_limit` | int | 0 = unlimited | Total RSVPs available |
| `yes_rsvp_count` | int | ≥ 0 | RSVPs with `yes` |
| `waitlist_count` | int | ≥ 0 | RSVPs on waitlist |
| `event_url` | string | | e.g. `https://www.meetup.com/cerulean-book-club/events/305912103/` |
| `hosts` | array<member_id> | ≤ 5 | Event hosts; default = authorized member |
| `survey_questions` | array<string> | ≤ 6, ≤ 250 chars each | From `question_{index}` params |
| `venue` | object | optional | `{name, address_1, city, country}` |

## rsvp (Meetup RSVP)
Purpose: a member's commitment to attend. Fields from Meetup `CreateRsvp` (`/2/rsvp`) and `GetRsvps` (`/2/rsvps`).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | string | required | e.g. `1870061534!chp` |
| `event_id` | string | required | Session |
| `member` | member ref | required | Who RSVP'd |
| `response` | enum | `yes` \| `no` \| `waitlist` | RSVP setting |
| `guests` | int | default 0 | Number of guests |
| `comments` | string | optional | Comment posted with the RSVP |
| `answers` | map<qid,string> | ≤ 250 chars each | Survey answers `answer_{question_id}` |
| `created`, `updated` | datetime | server-set | |

## event_comment (Meetup Event Comment)
Purpose: discussion posts on a session. Fields from `CreateEventComment` (`/2/event_comment`).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | int | required | Comment id |
| `event_id` | string | required | Session |
| `member` | member ref | required | Author (must be a club member) |
| `comment` | string | required | Comment text |
| `in_reply_to` | int | optional | Id of comment being replied to |
| `created` | datetime | server-set | |

## attendance (Meetup Attendance)
Purpose: post-session check-in. Fields from `EditGroupEventsAttendance` (`/{urlname}/events/{id}/attendance`).

| field | type | constraints / default | description |
|---|---|---|---|
| `event_id` | string | required | Session |
| `member` | member ref | required | Attendee |
| `status` | enum | `attended` \| `noshow` \| `absent` | Attendance status |
| `guests` | int | max 99 | Guests accompanying member |
| `headcount` | int | optional | Overall event headcount |

## event_rating (Meetup Event Rating)
Purpose: member satisfaction after a session. Fields from `CreateEventRating` (`/2/event_rating`).

| field | type | constraints / default | description |
|---|---|---|---|
| `event_id` | string | required | Session |
| `member` | member ref | required | Rater |
| `rating` | int | 1–5 | Member's rating |
| `attendee_count` | int | organizers/hosts only | Number of attendees |

# 4. Tools

Every tool maps to a documented real endpoint. Required parameters are marked *.

## Club & membership (Meetup)
| tool | parameters | behavior / return | errors |
|---|---|---|---|
| `create_club` | `*name`, `*urlname`, `description`, `who`, `join_mode=approval`, `visibility=public`, `topics[]`, `*organizer_member_id` | Creates a club using the `EditGroup` field set (`/{urlname}`); returns `club` | 400 invalid `urlname` length; 409 urlname taken |
| `get_club` | `*urlname` | Returns `club` with `member_count` (`GetGroup` `/2/groups`) | 404 not found |
| `join_club` | `*urlname`, `*member_id`, `intro`, `answers{}` | Joins via `CreateProfile` (`/2/profile`, params `group_urlname`, `intro`, `answer_{qid}`); returns member profile | 400 missing required intro if group requires it |
| `list_members` | `*urlname`, `status=active` | `GetProfiles` (`/2/profiles`, `status=pending` for pending); returns `[member]` | 403 non-member |
| `approve_member` | `*urlname`, `*member_ids[]` (≤200), `welcome_message` | Approves requests (`/{urlname}/member/approvals`) | 401 not organizer; 404 unknown member |
| `decline_member` | `*urlname`, `*member_ids[]`, `explanation`, `ban=false` | Declines requests (same endpoint) | 401 not organizer |
| `assign_role` | `*urlname`, `*member_id`, `*role` (`coorganizer`\|`event_organizer`\|`assistant_organizer`) | `EditProfile` `add_role`/`remove_role` (`/2/profile/{gid}/{mid}`); organizer-only | 401 not organizer |
| `leave_club` | `*urlname`, `*member_id`, `exit_comment` | `DeleteProfile` (`/2/profile/{gid}/{mid}`); organizers may not leave | 403 organizer cannot leave |

## Books & film
| tool | parameters | behavior / return | errors |
|---|---|---|---|
| `search_books` | `*q`, `max_results=10` (0–40), `start_index=0`, `order_by=relevance`, `print_type=all`, `lang_restrict` | Google Books `volumes.list` (`GET /books/v1/volumes`); returns `books#volumes` envelope | 400 bad query |
| `get_book` | `*volume_id` | Google Books `volumes.get`; returns `books#volume` | 404 |
| `get_film` | `*movie_id` | TMDb `GET /3/movie/{id}` (optionally `?append_to_response=credits`); returns movie details | TMDb `status_code 34` not found |
| `get_book_quotes` | `*work_id` | Reads the Goodreads work quotes page structure (`/work/quotes/{work_id}`); returns `[quote]` with `likes` and `tags` | 404 no such work |

## The notebook (Goodreads quotes)
| tool | parameters | behavior / return | errors |
|---|---|---|---|
| `add_quote_to_notebook` | `*club_id`, `*member_id`, `*text`, `author`, `book_title`, `work_id`, `source=book`, `tags[]`, `note` | Creates a quote (`quotes.create`) and appends a `notebook_entry`; returns the entry | 400 empty text; 409 duplicate quote in notebook |
| `list_notebook` | `*club_id` | Returns `[notebook_entry]` each joined with its `quote` | — |
| `like_quote` | `*quote_id`, `*member_id`, `unlike=false` | `rating.create` (like) / `rating.destroy` (unlike) a resource; returns new `likes` count | 404 unknown quote |

## The evening discussion session (Meetup)
| tool | parameters | behavior / return | errors |
|---|---|---|---|
| `schedule_session` | `*club_id`, `*name` (≤80), `*time`, `duration=PT3H`, `description` (≤50k), `rsvp_limit=0`, `publish_status=draft`, `hosts[]` (≤5), `questions[]` (≤6, ≤250) | `CreateEvent` (`/2/event`, POST form-urlencoded); `question_{index}` survey support; returns `discussion_session` | 400 name/time validation; 403 not organizer; **evening-time rule** (below) |
| `publish_session` | `*session_id` | `EditEvent` `publish_status=published`; returns session | 403 not organizer |
| `list_sessions` | `*urlname`, `status=upcoming` (`draft`\|`upcoming`\|`past`\|`cancelled`) | `GetEvents` (`/2/events`) | — |
| `get_session` | `*urlname`, `*session_id` | `GetEvent`; includes `survey_questions` when requested | 404 |
| `cancel_session` | `*urlname`, `*session_id` | Sets status `cancelled` (`EditEvent`/`DeleteEvent`); returns session | 403 not organizer; 400 already past |
| `rsvp_to_session` | `*event_id`, `*member_id`, `*response` (`yes`\|`no`\|`waitlist`), `guests=0`, `comments`, `answers{}` | `CreateRsvp` (`/2/rsvp`); **repeated calls update the previous RSVP**; waitlist coerced to `yes` when space frees, `yes` coerced to waitlist when full; returns `rsvp` | 403 not a member; 400 RSVPs closed / limit reached |
| `list_rsvps` | `*event_id`, `response=` (filter) | `GetRsvps` (`/2/rsvps`) | — |
| `post_discussion_comment` | `*event_id`, `*member_id`, `*comment`, `in_reply_to` | `CreateEventComment` (`/2/event_comment`); posts under "Talk about this Meetup"; returns `event_comment` | 403 not a club member |
| `list_discussion_comments` | `*event_id` | `GetEventComments`; returns `[event_comment]` | — |
| `record_attendance` | `*urlname`, `*event_id`, `*member_id`, `*status` (`attended`\|`noshow`\|`absent`), `guests=0`, `headcount` | `EditGroupEventsAttendance` (`/{urlname}/events/{id}/attendance`); organizer/host only | 401 not organizer; 400 session not past |
| `rate_session` | `*event_id`, `*member_id`, `*rating` (1–5), `attendee_count` | `CreateEventRating` (`/2/event_rating`); only for members who RSVP'd `yes`/`waitlist`, only after the event | 403 not a yes/waitlist RSVPer; 400 session not ended |

## Optional: reviews (Goodreads)
| tool | parameters | behavior / return | errors |
|---|---|---|---|
| `review_book` | `*member_id`, `*book_id`, `rating` (1–5), `review_text`, `shelf_name=read`, `date_read` | `review.create` (add review); returns `review` | 400 invalid rating |

# 5. State & Rules

**Club & membership lifecycle**
- A club has one `organizer` (the creator) and up to 5 members in the demo scenario. Roles: `organizer` > `coorganizer` = `assistant_organizer` > `event_organizer` > `member` (role assignment via `EditProfile add_role`, Meetup).
- Membership states: `pending` → (`approve_member` → `active`) | (`decline_member` → `declined`); `active` → (`leave_club` → `left`, with `exit_comment`).
- With `join_mode=approval`, `join_club` creates a `pending` profile that an organizer must approve (`/{urlname}/member/approvals`).
- Only organizers may create sessions, publish drafts, approve/decline members, assign roles, record attendance, and set group fields (Meetup permission model).

**Book → film linkage**
- The club's current selection is a `book`; its `film` is the adaptation. The environment's reference data ships `book.film_id=350` for *The Devil Wears Prada* (TMDb movie 350, verified cast: Meryl Streep as Miranda Priestly).
- `get_film` may be called with `append_to_response=credits` (TMDb feature) so `cast`/`director` arrive in one response.

**Notebook rules**
- A `quote` may appear in the notebook at most once per club (`409` on duplicates).
- `like_quote` toggles: first call `rating.create` (like), second `rating.destroy` (unlike); `likes` is the count of distinct member likes.
- Notebook entries are visible to all club members; `added_by` is immutable.

**Discussion session lifecycle** (`draft → published(upcoming) → past | cancelled`)
- `schedule_session` creates with `publish_status=draft` by default; drafts are only visible with `status=draft` (Meetup: "Doing so will require a status=draft filter on /2/event queries").
- Only after `publish_session` can members RSVP. `cancel_session` is allowed only while `upcoming`; a `past` session cannot be cancelled.
- **Evening-time rule (scenario constraint, not from Meetup):** a *published* session's start time must fall between 18:00 and 22:00 local time; the demo sessions default to 19:30. Drafts may be any time.
- Duration defaults to 3 hours (`PT3H`) when not specified (Meetup CreateEvent: "a default of 3 hours may be assumed").

**RSVP rules** (Meetup `CreateRsvp`)
- Response values: `yes`, `no`, `waitlist`. Repeated RSVP for the same member+event updates the previous RSVP.
- If `rsvp_limit` is reached, `yes` responses are coerced to `waitlist`; when space frees, `waitlist` responses are coerced to `yes`.
- RSVPs are only accepted inside `rsvp_open`/`rsvp_close` (when set) and only for `published` sessions.

**Comments**
- Only club members may comment (`CreateEventComment` requires membership of the hosting group); replies reference `in_reply_to`.

**Attendance & ratings (post-session)**
- `record_attendance` is organizer/host-only and only valid once a session is `past`; statuses `attended`/`noshow`/`absent`; `guests` max 99.
- `rate_session` is only permitted for members whose RSVP was `yes` or `waitlist` and only after the event occurred; rating is an integer 1–5 (Meetup `CreateEventRating`).
- `attendee_count` may only be supplied by organizers/assistant organizers/co-organizers/event organizers/event hosts (Meetup).

**Temporal rules**
- Meetup Open Events searches look at the past 1 month → next 3 months and only list groups with 3+ RSVPs (not directly used, but the environment's `list_sessions` default `status=upcoming` mirrors the live-window idea).
- Times are ms-since-epoch on input (Meetup) and ISO-8601 with offset on output (Meetup GraphQL `dateTime`); dates for books/films are `YYYY-MM-DD` or `YYYY-MM`.

# 6. Reference Data

## books — the club's shelf (real titles; all have Meryl Streep film adaptations)
| google_books_id (example) | title | author | published | film (TMDb id, year) |
|---|---|---|---|---|
| `UQ9vQgAACAAJ` (ex.) | The Devil Wears Prada | Lauren Weisberger | 2003 | The Devil Wears Prada (350, 2006) |
| — | Sophie's Choice | William Styron | 1979 | Sophie's Choice (1982) |
| — | Out of Africa | Karen Blixen | 1937 | Out of Africa (1985) |
| — | The French Lieutenant's Woman | John Fowles | 1969 | The French Lieutenant's Woman (1981) |
| — | The Hours | Michael Cunningham | 1998 | The Hours (2002) |
| — | August: Osage County | Tracy Letts | 2007 (play) | August: Osage County (2013) |
| — | Julie & Julia | Julie Powell | 2005 | Julie & Julia (2009) |

## members — the five club members (sample/demo data)
| id | name | role | bio (sample) |
|---|---|---|---|
| 1001 | Priya Sharma | organizer | "Started the club so we could argue about books." |
| 1002 | Marcus Bell | member | "Reads the book, then watches the movie to complain." |
| 1003 | Elena Petrova | coorganizer | "Keeper of the notebook." |
| 1004 | Sam Okafor | member | "Here for the quotes." |
| 1005 | Chloe Nguyen | member | "Will finish the book this time, promise." |

## quotes — favorite lines for the notebook (verbatim from Goodreads `work/quotes/38765-the-devil-wears-prada` and film-quote articles)
| text (abridged) | author | source | tags | likes (as shown on Goodreads) |
|---|---|---|---|---|
| "Oh, don't be silly - EVERYONE wants this. Everyone wants to be *us*." | Lauren Weisberger | book | movie | 165 |
| "…that blue represents millions of dollars and countless jobs… you're wearing the sweater that was selected for you by the people in this room." (cerulean speech) | Lauren Weisberger | book | — | 148 |
| "I've always expressed my thoughts in color but we remain blind." | Lauren Weisberger | book | — | 80 |
| "…panicked cries of 'Emily said she's on her way in' and 'Miranda's coming!'…" | Lauren Weisberger | book | fiction, humor | 24 |
| "Insatiable, impatient, impossible." | Lauren Weisberger | book | — | 8 |
| "Okay, she's tough, but if Miranda were a man… no one would notice anything about her, except how great she is at her job" | Lauren Weisberger | book | — | 10 |
| "Florals? For spring? Groundbreaking." | Miranda Priestly (Meryl Streep) | film | movie | — |
| "By all means move at a glacial pace. You know how that thrills me." | Miranda Priestly (Meryl Streep) | film | movie | — |
| "That's all." | Miranda Priestly (Meryl Streep) | film | movie | — |
| "I'm on this new diet. I don't eat anything, and when I feel like I'm about to faint, I eat a cube of cheese." | Emily Charlton (Emily Blunt) | film | movie | — |

## discussion prompts — session survey questions (`question_{index}`, Meetup-style; modeled on published reading-group guides for the novel/film, e.g. BookBrowse/LitLovers-style questions)
1. "Is Miranda Priestly a villain or a survival artist?"
2. "The cerulean speech: is Andy's sweater really 'chosen for her'?"
3. "Book vs. film: which ending lands better?"
4. "Is Andy's ambition worth what it costs her friendships?"
5. "Does the film make fashion seem more or less shallow than the book does?"
6. "If Miranda were a man, would anyone call her a devil?"

## topics (Meetup topics)
| topic_id | name |
|---|---|
| 1 | Books |
| 2 | Literature |
| 3 | Reading |
| 4 | Book Club |
| 5 | Fiction |
| 6 | Chick Lit |
| 7 | Fashion |
| 8 | Film & Movies |
| 9 | Pop Culture |
| 10 | Discussion |

## discussion_sessions — sample club calendar
| id | name | time | status |
|---|---|---|---|
| 305912100 | Kickoff: pick the book | 2026-03-04T19:30:00-05:00 | past |
| 305912101 | Mid-read check-in | 2026-03-18T19:30:00-05:00 | past |
| 305912102 | Evening Discussion: The Devil Wears Prada (book vs. film) | 2026-04-01T19:30:00-05:00 | upcoming |
| 305912103 | Draft: Sophie's Choice planning | 2026-04-15T19:30:00-05:00 | draft |

# 7. Response Examples

## Google Books `volumes.list` (verbatim envelope from the Google Books OpenAPI example, `raw.githubusercontent.com/api-evangelist/google/.../google-volumes-api-openapi.yml`)
```json
{
  "kind": "books#volumes",
  "totalItems": 1234,
  "items": [
    {
      "kind": "books#volume",
      "id": "zyTCAlFPjgYC",
      "etag": "oTRt82b5z/Q",
      "selfLink": "https://www.googleapis.com/books/v1/volumes/zyTCAlFPjgYC",
      "volumeInfo": {
        "title": "The Google Story",
        "authors": ["David A. Vise", "Mark Malseed"],
        "publisher": "Delacorte Press",
        "publishedDate": "2005-11-15"
      }
    }
  ]
}
```

## Google Books `Volume` resource (verbatim schema, `developers.google.com/books/docs/v1/reference/volumes`)
```json
{
  "kind": "books#volume",
  "id": "string",
  "etag": "string",
  "selfLink": "string",
  "volumeInfo": {
    "title": "string",
    "subtitle": "string",
    "authors": ["string"],
    "publisher": "string",
    "publishedDate": "string",
    "description": "string",
    "industryIdentifiers": [{ "type": "string", "identifier": "string" }],
    "pageCount": 0,
    "printType": "string",
    "categories": ["string"],
    "averageRating": 0.0,
    "ratingsCount": 0,
    "imageLinks": { "smallThumbnail": "string", "thumbnail": "string", "small": "string", "medium": "string", "large": "string", "extraLarge": "string" },
    "language": "string",
    "previewLink": "string",
    "infoLink": "string",
    "canonicalVolumeLink": "string"
  },
  "saleInfo": { "country": "string", "saleability": "string", "isEbook": false },
  "accessInfo": { "country": "string", "viewability": "string", "embeddable": false, "publicDomain": false }
}
```

## TMDb `GET /3/movie/{id}` (verbatim field set; sample from public TMDb docs/talk examples, e.g. movie 550 Fight Club)
```json
{
  "adult": false,
  "backdrop_path": "/hZkgoQYus5vegHoetLkCJzb17zJ.jpg",
  "belongs_to_collection": null,
  "budget": 63000000,
  "genres": [],
  "homepage": "",
  "id": 550,
  "imdb_id": "tt0137523",
  "original_language": "en",
  "original_title": "Fight Club",
  "overview": "…",
  "popularity": 134.463,
  "poster_path": "/r3pPehX4ik8NLYPpbDRAh0YRtMb.jpg",
  "production_companies": [],
  "production_countries": [],
  "release_date": "1999-10-15",
  "revenue": 100853753,
  "runtime": 139,
  "spoken_languages": [],
  "status": "Released",
  "tagline": "…",
  "title": "Fight Club",
  "video": false,
  "vote_average": 8.438,
  "vote_count": 29696
}
```
For the club's film the values are: `id: 350`, `title: "The Devil Wears Prada"`, `release_date: "2006-06-30"`, `runtime: 109`, and cast (from TMDb movie 350 cast page): Meryl Streep → Miranda Priestly (person `5064`), Anne Hathaway → Andy Sachs, Emily Blunt → Emily, Stanley Tucci → Nigel; crew includes David Frankel (Director).

## TMDb error (verbatim, `developer.themoviedb.org` / launchschool TMDB chapter)
```json
{
  "status_code": 34,
  "status_message": "The resource you requested could not be found.",
  "success": false
}
```

## Meetup event — GraphQL response (verbatim from Meetup's API Guide, `meetup.com/graphql/guide/`)
```json
{
  "data": {
    "event": {
      "title": "Testing API things 1",
      "eventUrl": "https://www.meetup.com/whiskey-wednesdays/events/305912103/",
      "description": "",
      "dateTime": "2025-02-19T19:00:00-07:00",
      "duration": "PT0S",
      "eventHosts": [{ "memberId": "246752233", "name": "Test" }],
      "featuredEventPhoto": { "id": "495693322", "baseUrl": "https://secure-content.meetupstatic.com/images/classic-events/" },
      "group": { "id": "6622782", "name": "Whiskey Wednesdays", "urlname": "whiskey-wednesdays" },
      "rsvps": {
        "edges": [{ "node": { "id": "1870061534!chp", "member": { "name": "Vadim Vlasenko (test)" } } }]
      }
    }
  }
}
```

## Modeled `discussion_session` for the club (Meetup REST field set)
```json
{
  "id": "305912102",
  "name": "Evening Discussion: The Devil Wears Prada (book vs. film)",
  "description": "We read the book, we watched the movie. Miranda vs. Andy vs. the cerulean speech.",
  "time": "2026-04-01T19:30:00-05:00",
  "duration": "PT3H",
  "status": "upcoming",
  "publish_status": "published",
  "rsvp_open": "2026-03-15T00:00:00-05:00",
  "rsvp_close": "2026-04-01T18:00:00-05:00",
  "rsvp_limit": 5,
  "yes_rsvp_count": 4,
  "waitlist_count": 0,
  "event_url": "https://www.meetup.com/cerulean-book-club/events/305912102/",
  "hosts": [1001],
  "survey_questions": [
    "Is Miranda Priestly a villain or a survival artist?",
    "Book vs. film: which ending lands better?"
  ],
  "group": { "id": "6622782", "name": "Cerulean Book Club", "urlname": "cerulean-book-club" }
}
```

## Modeled `rsvp` (Meetup `/2/rsvps` field set)
```json
{
  "rsvp_id": "1870061534!chp",
  "event_id": "305912102",
  "member": { "id": 1002, "name": "Marcus Bell" },
  "response": "yes",
  "guests": 0,
  "comments": "Cerulean sweater or bust.",
  "created": "2026-03-16T09:12:00-05:00",
  "updated": "2026-03-16T09:12:00-05:00"
}
```

## Goodreads `book.show` (XML excerpt, field structure per Goodreads API docs and real samples, e.g. gist `alexwlchan/ff18011f7b4c23e46d55f4fbaadd49ca`; values illustrative for *The Devil Wears Prada*)
```xml
<GoodreadsResponse>
  <book>
    <id>38765</id>
    <title>The Devil Wears Prada</title>
    <isbn>0767914767</isbn>
    <isbn13>9780767914765</isbn13>
    <image_url>https://images.gr-assets.com/books/...jpg</image_url>
    <publisher>Broadway Books</publisher>
    <publication_year>2003</publication_year>
    <average_rating>3.82</average_rating>
    <ratings_count>937081</ratings_count>
    <description>Andrea Sachs, a small-town girl fresh out of college…</description>
    <authors>
      <author>
        <id>3490</id>
        <name>Lauren Weisberger</name>
      </author>
    </authors>
    <work>
      <id>38765</id>
      <books_count>224</books_count>
    </work>
  </book>
</GoodreadsResponse>
```

## Goodreads quotes list (structure from the live page `goodreads.com/work/quotes/38765-the-devil-wears-prada`)
```json
[
  {
    "text": "Oh, don't be silly - EVERYONE wants this. Everyone wants to be *us*.",
    "author": "Lauren Weisberger",
    "book": "The Devil Wears Prada",
    "work_id": 38765,
    "tags": ["movie"],
    "likes": 165
  },
  {
    "text": "Insatiable, impatient, impossible.",
    "author": "Lauren Weisberger",
    "book": "The Devil Wears Prada",
    "work_id": 38765,
    "tags": [],
    "likes": 8
  }
]
```

## Notebook (modeled)
```json
{
  "club_id": "cerulean-book-club",
  "entries": [
    {
      "id": "ntb-0001",
      "member_id": 1003,
      "note": "The thesis of the whole book, in three words.",
      "added_at": "2026-03-10T20:14:00-05:00",
      "quote": {
        "text": "Insatiable, impatient, impossible.",
        "author": "Lauren Weisberger",
        "source": "book",
        "likes": 3
      }
    }
  ]
}
```

## Rate limiting (Meetup, verbatim from `meetup-api.readthedocs.io`)
| Attribute | HTTP header |
|---|---|
| limit | `X-RateLimit-Limit` |
| remaining | `X-RateLimit-Remaining` |
| reset | `X-RateLimit-Reset` |