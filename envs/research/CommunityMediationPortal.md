# 1. Direction

**Community Mediation Case & Session Portal** — a county community mediation center's API for a court-annexed ADR program. It fills the gap left by generic legal case-management and generic e-filing APIs: no existing environment models the *court-referral → mediator assignment → six-week session calendar → pre-session evidence exchange → signed settlement* lifecycle that Minnesota General Rules of Practice Rule 114 (and its sister state ADR rules) actually describes ([Minn. Gen. R. Prac. 114](https://www.revisor.mn.gov/court_rules/gp/id/114/)).

# 2. Overview

A county Community Dispute Resolution Program (CDRP) receives mediation referrals from the courts and from self-referring parties. Staff review each referral, accept or decline it, and open a **case**. A **case** holds two parties, their **filings** (intake survey + statement of position + exhibits), an assigned **mediator** drawn from the **qualified-neutral roster**, a **session** booked from the **slot calendar**, case **deadlines** (referral response, evidence exchange, session completion), and — if the parties settle — a **settlement** agreement that is circulated for signature and reported to the court.

The portal's design traces four real systems: the ADR roster and neutral rules in [Minn. Gen. R. Prac. 114](https://www.revisor.mn.gov/court_rules/gp/id/114/) (roster categories, training hours, 7-day removal right, confidentiality, fees, 14-day documentary delivery); [LegalServer Core API](https://help.legalserver.org/article/3197-core-apis) for matter/case, contact, event, task/deadline and document-on-case shapes; [Docusign eSignature REST API](https://developers.docusign.com/docs/esign-rest-api/esign101/concepts/envelopes/status-codes/) for the settlement signature envelope; and [AWS S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html) for the evidence-bundle upload path.

# 3. Entities

### referral
The court's or agency's request that the center mediate a dispute. Purpose: the entry point and the source of the legal deadlines.
| field | type | constraints | default | description |
|---|---|---|---|---|
| referral_id | string | `^REF-\d{4}-\d{5}$`, unique | — | Human-readable referral number |
| source | enum `referral_source` | required | `county_district_court` | Originating body |
| referring_court | object | `{court_id, court_uuid, court_name}` | — | Organization reference, LegalServer organization-reference shape ([LegalServer v1 field nuances](https://help.legalserver.org/article/3197-core-apis)) |
| court_case_number | string | required, ≥1 char | — | Docket/cause number |
| case_caption | string | required | — | e.g. "Nguyen v. Brightwater Property LLC" |
| case_type | enum `case_type` | required | — | Subject matter |
| ordered_process | enum `adr_process` | required | `mediation` | Process ordered |
| order_date | date | ≤ today | — | Date of Order of Referral / appointment |
| referral_received_at | datetime | required | now | When the center received it |
| response_due_at | datetime | derived | `referral_received_at + 14d` | Notice-of-selection due date (mirrors "no later than 14 days after the order referring the matter to mediation", [N.D. Ill. Local ADR R. 16.3 / B-9019-2](https://www.insb.uscourts.gov/book/export/html/646)) |
| process_completion_due_at | datetime | derived | `order_date + 56d` | ADR must conclude within ~8 weeks of the referral order ([Cook County Law Div. Mediation](https://www.cookcountycourtil.gov/division/law-division/law-division-mediation)) |
| referring_judge | string | — | — | Signing judicial officer |
| local_rule_citation | string | — | — | e.g. "Minn. Gen. R. Prac. 114.04(b)" |
| inability_to_pay | boolean | — | false | Triggers Rule 114.01(c) fee-waiver handling |
| status | enum `referral_status` | — | `received` | lifecycle |
| external_id | string | unique, nullable | — | Third-party alignment key ([LegalServer external_id](https://help.legalserver.org/article/3197-core-apis)) |

### case
The center's own mediation matter, opened when a referral is accepted.
| field | type | constraints | default | description |
|---|---|---|---|---|
| case_id | uuid | PK | — | Internal key |
| case_number | string | `^CMC-\d{4}-\d{4}$`, unique | — | Case file number |
| referral_id | string | FK, required | — | Originating referral |
| case_disposition | enum `case_disposition` | — | `Open` | Verbatim LegalServer disposition values: `Open, Closed, Incomplete Intake, Pending, Rejected, Prescreen` ([Search Matters](https://www.apidocs.legalserver.org/docs/ls-apis/f6da10f37ea81-search-matters)) |
| status | enum `case_status` | — | `intake` | Portal lifecycle (see §5) |
| case_type | enum `case_type` | required | — | Copied from referral |
| county | enum `county` | required | — | Service county |
| program | string | — | `community_mediation` | Program code |
| assigned_mediator_id | string | FK `mediator`, nullable | null | Must be set before booking |
| next_session_id | string | FK `session`, nullable | null | Convenience pointer |
| dv_screening | enum | `cleared, flagged, screened_out` | `cleared` | Family/domestic-abuse screening outcome ([Rule 114.12 subd. 4(c)(2)(G)](https://www.revisor.mn.gov/court_rules/gp/id/114/)) |
| fee_scale_tier | enum `fee_scale_tier` | — | `tier_100` | Sliding-scale band |
| fee_per_party_per_session_cents | integer | ≥0 | 0 | Fee assessed |
| fee_waived | boolean | — | false | Rule 114.01(c) |
| language | enum `language` | — | `en` | Proceeding language |
| accommodations | string[] | — | `[]` | Interpreter/accessibility (interpreter, ASL, wheelchair) |
| confidentiality_notice | string | read-only | constant | Rendered from Rules 114.07–114.08 |
| opened_at / closed_at | datetime | — | now / null | |
| closed_by | object | `{user_id, user_uuid, user_name}` | null | LegalServer user-reference shape |
| external_id | string | unique, nullable | — | |

### party
One side of the dispute (LegalServer models these as matter contacts / adverse / non-adverse parties).
| field | type | constraints | default | description |
|---|---|---|---|---|
| party_id | string | `^PTY-\d{6}$` | — | |
| case_id | uuid | FK | — | |
| role | enum | `requesting_party, responding_party, counsel, third_party` | — | |
| full_name / first / last | string | required | — | |
| is_represented | boolean | — | false | |
| counsel_name / counsel_bar_number | string | nullable | null | |
| email | string | format email | — | |
| phone / phone_safe | string / boolean | — | — | Mirrors LegalServer `*_phone_safe` privacy flags ([Search Matters](https://www.apidocs.legalserver.org/docs/ls-apis/f6da10f37ea81-search-matters)) |
| preferred_contact | enum | `email, phone, sms` | `email` | |
| participation_status | enum | `invited, responded, confirmed, declined, no_show` | `invited` | Gate for booking |
| has_settlement_authority | boolean | — | true | Rule 114.06(d): must attend evaluative/facilitative sessions |
| inability_to_pay | boolean | — | false | |
| external_id | string | unique, nullable | — | |

### filing
A party's submission to the case: the intake survey, the statement of position, or a response.
| field | type | constraints | default | description |
|---|---|---|---|---|
| filing_id | string | `^FIL-\d{6}$` | — | |
| case_id / party_id | | FK, required | — | |
| filing_type | enum `filing_type` | required | `statement_of_position` | |
| title | string | ≤200 chars | — | |
| body_text | string | ≤20 000 chars | — | Narrative |
| survey | object | nullable | null | `{survey_id, completed_at, answers:[{question_code, question_text, answer, answer_scale}]}` — the intake survey; question codes in §6 |
| exhibit_ids | string[] | — | `[]` | Exhibits referenced |
| status | enum `filing_status` | — | `submitted` | `draft, submitted, accepted_with_defects, rejected` |
| defects | string[] | — | `[]` | Reasons for `accepted_with_defects` |
| submitted_at | datetime | required | now | |
| hash | string | sha256 | computed | Tamper evidence |

### exhibit
A single piece of evidence in a party's bundle.
| field | type | constraints | default | description |
|---|---|---|---|---|
| exhibit_id | string | `^EXH-\d{6}$` | — | |
| case_id / party_id / bundle_id | | FK, required | — | |
| exhibit_label | string | `^[AR]-\d{1,3}$`, unique per case | — | Party prefix: `A-` requesting, `R-` responding |
| title | string | ≤200 chars | — | |
| document_type | enum `document_type` | required | `other` | |
| file_name | string | required | — | |
| content_type | enum | `application/pdf, image/jpeg, image/png, audio/mpeg, video/mp4, text/plain` | `application/pdf` | |
| size_bytes | integer | 1 … 26214400 | — | 25 MB cap, enforced on the presigned PUT ([S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)) |
| page_count | integer | ≥1 | — | |
| checksum_sha256 | string | 64 hex | — | |
| storage_key | string | read-only | — | Opaque object key |
| upload_status | enum | `pending, verified, rejected` | `pending` | |
| uploaded_at | datetime | — | — | |
| late_upload | boolean | read-only, derived | false | True if uploaded after the exchange deadline |
| exchanged_at | datetime | read-only | null | Set when bundle exchange completes |
| admitted | boolean | — | true | |

### evidence_bundle
The bundle one party must exchange by the deadline.
| field | type | constraints | default | description |
|---|---|---|---|---|
| bundle_id | string | `^BND-\d{6}$` | — | |
| case_id / party_id / deadline_id | | FK, required | — | |
| status | enum | `open, locked, exchanging, exchanged` | `open` | |
| exhibit_count / total_pages / total_bytes | integer | ≥0 | 0,0,0 | |
| submitted_at | datetime | nullable | null | Party marked the bundle complete |
| exchanged_at | datetime | nullable | null | Auto-set by `mark_bundle_exchanged` |
| served_on | string[] (party_id) | — | `[]` | Counterparties served |
| receipt_confirmed | boolean | — | false | |

### deadline
A tracked due date on a case (LegalServer "Tasks/Deadlines").
| field | type | constraints | default | description |
|---|---|---|---|---|
| deadline_id | string | `^DDL-\d{6}$` | — | |
| case_id | uuid | FK | — | |
| deadline_type | enum `deadline_type` | required | — | |
| due_at | datetime | required | — | |
| status | enum | `pending, met, missed, extended, waived` | `pending` | |
| source | string | — | — | Rule or order citation |
| extension_count | integer | 0 … 2 | 0 | |
| extended_to | datetime | nullable | null | |
| external_id | string | unique, nullable | — | |

### mediator
A qualified neutral on the roster ([Rule 114.12 subd. 2](https://www.revisor.mn.gov/court_rules/gp/id/114/)).
| field | type | constraints | default | description |
|---|---|---|---|---|
| mediator_id | string | `^MED-\d{5}$` | — | |
| full_name / first / last | string | required | — | |
| roster_category | enum `roster_category` | required | `civil_facilitative_hybrid` | Verbatim roster names from Rule 114.12 subd. 2(a) |
| roster_status | enum | `active, suspended_license, expired_ce, removed, pending` | `active` | Rule 114.12 subd. 2(a): names deleted on license suspension/revocation |
| roster_expires_at | date | — | — | |
| classroom_training_hours / experiential_hours | number | — | — | 30 h civil facilitative, 40 h family, 6 h adjudicative ([Rule 114.12 subd. 4](https://www.revisor.mn.gov/court_rules/gp/id/114/)) |
| ce_hours_completed / ce_period_end | number / date | — | — | 18 h per 3 years ([subd. 4(j)](https://www.revisor.mn.gov/court_rules/gp/id/114/)) |
| service_counties | enum `county`[] | ≥1 | — | |
| languages | enum `language`[] | ≥1 | `["en"]` | |
| subject_matter | enum `case_type`[] | ≥1 | — | |
| years_of_experience | number | ≥0 | 0 | |
| licensed_professional / license_type / bar_number | boolean / string / string | — | — | |
| session_rate_cents / hourly_rate_cents | integer | ≥0 | — | Rule 114.11(a) fair-and-reasonable fees |
| accepts_court_appointments / accepts_community_cases | boolean | — | true | |
| sliding_scale_available | boolean | — | false | |
| is_cdrp_staff | boolean | — | false | Rule 114.12 subd. 3(b) CDRP roster entry |
| recused_case_ids | uuid[] | — | `[]` | Conflict of interest |
| insurance_carrier / insurance_expires_at | string / date | — | — | |
| bio | string | ≤2000 chars | — | |
| photo_url | string | — | — | |

### session
A booked mediation session.
| field | type | constraints | default | description |
|---|---|---|---|---|
| session_id | string | `^SES-\d{6}$` | — | |
| case_id / mediator_id / slot_id | | FK, required | — | |
| starts_at / ends_at | datetime | `starts_at < ends_at` | — | |
| duration_minutes | integer | 60 … 480 | 120 | |
| mode | enum `session_mode` | — | `in_person` | |
| location | string | — | — | Room or join URL |
| status | enum `session_status` | — | `confirmed` | `proposed, held_open, confirmed, completed, cancelled, rescheduled, no_show` |
| attendance | object[] | — | `[]` | `[{party_id, attended: attended/late/no_show, joined_at}]` |
| outcome | enum `session_outcome` | nullable until completed | null | |
| outcome_summary | string | ≤2000 chars | — | Neutral's reportable statement, without comment ([Rule 114.10(d)](https://www.revisor.mn.gov/court_rules/gp/id/114/)) |
| caucus_used | boolean | — | false | |
| interpreter_language | enum `language` | nullable | null | |
| fee_assessed_cents | integer | ≥0 | 0 | |

### slot
A unit of mediator availability in the calendar.
| field | type | constraints | default | description |
|---|---|---|---|---|
| slot_id | string | `^SLT-\d{7}$` | — | |
| mediator_id | string | FK required | — | |
| starts_at / ends_at | datetime | within `[today, today+42d]` | — | Six-week window |
| duration_minutes | integer | 60 … 240 | 120 | |
| mode | enum `session_mode` | — | `in_person` | |
| room | string | — | — | |
| status | enum `slot_status` | — | `available` | `available, held, booked, blocked` |
| hold_token | string | nullable | null | Present while `held` |
| hold_expires_at | datetime | nullable | null | 15-minute TTL |
| series_id | string | nullable | — | Recurring-availability group |

### settlement
The mediated agreement, circulated as a signature envelope.
| field | type | constraints | default | description |
|---|---|---|---|---|
| settlement_id | string | `^STL-\d{6}$` | — | |
| case_id / session_id | | FK, required | — | |
| title | string | — | `Mediation Agreement` | |
| version | integer | ≥1 | 1 | |
| terms | object[] | ≥1 | — | `[{term_no, obligation, responsible_party_id, due_date, amount_cents}]` |
| drafted_by | enum | `mediator, parties, joint` | `parties` | Rule 114.12: mediation is facilitative; parties own the agreement |
| envelope_id | string | uuid, nullable | null | Docusign envelope GUID |
| status | enum `envelope_status` | — | `draft` | Verbatim Docusign codes |
| sent_at / completed_at | datetime | nullable | null | |
| signatures | object[] | — | `[]` | `[{recipient_id, party_id, role: signer/cc/in_person_signer, status, signed_at, ip_address}]` |
| report_to_court | boolean | — | true | Rule 114.05 requires prompt notice of settlement |
| filed_with_court_at | datetime | nullable | null | |

# 4. Tools

All tools return the standard envelope `{data, meta}` plus the rate-limit headers below; errors use `§7` codes.

## Referral intake
| tool | use case | parameters | behavior | returns | errors |
|---|---|---|---|---|---|
| `list_referrals` | Discover referrals awaiting review | `status` (enum, default `received`), `source`, `county`, `case_type`, `received_from`/`received_to` (date), `page_number` (≥1, default 1), `page_size` (1–100, default 20), `sort` (`asc`/`desc`, default `asc`) | Searches the referral queue. Pagination and ordering-by-id semantics follow [LegalServer Search Matters](https://www.apidocs.legalserver.org/docs/ls-apis/f6da10f37ea81-search-matters) | `{page_number, page_size, total_number_of_pages, total_records, data:[referral_summary]}` | 400, 401, 429 |
| `get_referral` | Review the referral | `referral_id` (path, required) | Full referral incl. derived deadlines and local rule citation | `referral` | 404 `REFERRAL_NOT_FOUND` |
| `accept_referral` | Advance: open the case | `referral_id`, `county` (required), `program` (default `community_mediation`), `assigned_coordinator` (string), `overrides.response_due_at` (datetime, optional) | Sets referral `accepted`, creates `case` in `intake` with `case_disposition: Open`, seeds the standard `deadline` set, creates two `party` records and one empty `evidence_bundle` per party, returns the new case | `{referral, case}` | 409 `REFERRAL_ALREADY_RESOLVED`, 422 `MISSING_REQUIRED_FIELD` |
| `decline_referral` | Advance/recovery | `referral_id`, `decline_reason` (enum `decline_reason`, required), `note` (≤1000) | Sets referral `declined`; no case is created | `referral` | 409, 422 |
| `get_case` | Verify effect / load the file | `case_id` | Returns the case with parties, filings, exhibits, deadlines, mediator, session and settlement summaries | `case_full` | 404 `CASE_NOT_FOUND` |

## Parties, filings, survey
| tool | use case | parameters | behavior | returns | errors |
|---|---|---|---|---|---|
| `list_parties` | Discover `party_id`s needed by filings and exhibits | `case_id`, `role`, `participation_status` | Lists parties on a case | `{data:[party]}` | 404 |
| `create_filing` | File the party's submission + intake survey | `case_id`, `party_id`, `filing_type`, `title`, `body_text`, `survey.answers[]` (optional) | Creates a filing; validates answer codes against the survey question reference table; auto-links open exhibits | `filing` | 409 `PARTY_NOT_ON_CASE`, 422 `UNKNOWN_QUESTION_CODE`, 422 `FILING_WINDOW_CLOSED` |

## Evidence bundle (§3 upload path)
| tool | use case | parameters | behavior | returns | errors |
|---|---|---|---|---|---|
| `create_upload_url` | Upload an exhibit without credentials on the API | `case_id`, `party_id`, `file_name`, `content_type`, `size_bytes`, `checksum_sha256` | Issues a scoped, time-limited presigned `PUT` URL ([AWS S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)) and a pending `exhibit_id` | `{exhibit_id, upload_url, method:"PUT", headers, expires_at, max_bytes}` | 409 `BUNDLE_LOCKED`, 413 `FILE_TOO_LARGE`, 422 `UNSUPPORTED_CONTENT_TYPE` |
| `register_exhibit` | Confirm the uploaded object | `exhibit_id`, `exhibit_label`, `title`, `document_type`, `page_count`, `checksum_sha256` | Verifies the object against the presigned upload (size/checksum), marks `upload_status: verified`, assigns the label, recalcs bundle totals, flags `late_upload` vs. the exchange deadline | `exhibit`, `bundle_summary` | 400 `CHECKSUM_MISMATCH`, 409 `EXHIBIT_LABEL_TAKEN` |
| `list_exhibits` | Inspect the bundle | `case_id`, `party_id`, `bundle_id`, `upload_status` | Lists exhibits with `late_upload` and `exchanged_at` | `{data:[exhibit], bundle:bundle_summary}` | 404 |
| `mark_bundle_exchanged` | Complete the exchange by the deadline | `bundle_id`, `served_on` (party_id[], default all other parties) | Requires the bundle not be empty; sets `exchanged`, stamps `exchange_deadline.status: met`, records service on the counterparties | `evidence_bundle` | 409 `BUNDLE_EMPTY`, 409 `DEADLINE_MISSED` (use `request_deadline_extension` first) |

## Deadlines
| tool | use case | parameters | behavior | returns | errors |
|---|---|---|---|---|---|
| `list_deadlines` | Discover what's due | `case_id`, `deadline_type`, `status`, `due_before` | Lists deadlines with rule citations and remaining time | `{data:[deadline]}` | 404 |
| `request_deadline_extension` | Recovery path when a party misses a deadline | `deadline_id`, `requested_due_at`, `reason`, `requested_by` (party_id) | Grants one automatic extension ≤14 days; caps the exchange deadline at session start − 3 days; second request requires `coordinator_approval: true` | `deadline` | 409 `EXTENSION_LIMIT_REACHED`, 422 `EXTENSION_TOO_LONG`, 422 `INVALID_EXTENSION_TARGET` |

## Mediator roster
| tool | use case | parameters | behavior | returns | errors |
|---|---|---|---|---|---|
| `search_mediators` | Discover an assignable neutral | `roster_category`, `county`, `language`, `case_type`, `roster_status` (default `active`), `available_from`/`available_to`, `max_rate_cents`, `accepts_community_cases` | Searches the roster, excluding mediators recused for the case when `case_id` is supplied | `{data:[mediator_summary]}` | 400, 429 |
| `get_mediator` | Review qualifications | `mediator_id` | Full roster record incl. training/CE hours and availability windows | `mediator` | 404 `MEDIATOR_NOT_FOUND` |
| `assign_mediator` | Advance: needed before booking | `case_id`, `mediator_id`, `appointment_type` (`agreed_by_parties` \| `court_appointed`), `order_of_appointment_url` (optional) | Verifies roster `active`, license not suspended, no recusal/conflict; sets `case.assigned_mediator_id`, generates slot availability from the mediator's windows, creates the `session_completion` deadline if absent | `{case, mediator, available_slot_count}` | 409 `MEDIATOR_NOT_ACTIVE`, 409 `CONFLICT_OF_INTEREST`, 422 `ROSTER_CATEGORY_MISMATCH` |
| `remove_mediator` | Recovery: party's statutory removal right | `case_id`, `party_id`, `ground` (`as_of_right` \| `motion_showing_prejudice`), `notice_text` | Enforces the 7-day window from notice of appointment ([Rule 114.04(c)](https://www.revisor.mn.gov/court_rules/gp/id/114/)); releases booked slots; clears the assignment | `{case, removed_mediator_id, reassignment_required: true}` | 409 `REMOVAL_WINDOW_EXPIRED`, 409 `SECOND_REMOVAL_REQUIRES_MOTION` |

## Session calendar (six weeks)
| tool | use case | parameters | behavior | returns | errors |
|---|---|---|---|---|---|
| `list_available_slots` | Select a session slot | `case_id` or `mediator_id` (one required), `date_from`, `date_to` (both default `today`…`today+42d`), `duration_minutes` (default 120), `mode`, `party_availability` (optional 2-party intersection) | Returns bookable slots inside the six-week window; slots outside the window are never returned | `{window:{from,to}, data:[slot]}` | 422 `DATE_RANGE_OUTSIDE_WINDOW`, 400 |
| `hold_slot` | Advance: temporary reservation while parties confirm | `slot_id`, `case_id`, `hold_minutes` (5–30, default 15) | Sets `held` with `hold_token`/`hold_expires_at`; concurrent holds fail | `slot` | 409 `SLOT_NOT_AVAILABLE`, 409 `CASE_ALREADY_HAS_CONFIRMED_SESSION` |
| `book_session` | Confirm the session | `slot_id`, `case_id`, `hold_token` (required if held), `mode`, `location`, `interpreter_language`, `attendees` (party_id[]) | Requires an assigned mediator matching the slot, and `participation_status: confirmed` for both parties; seals the slot to `booked`; sets `case.status: scheduled` | `session` | 409 `SLOT_NOT_AVAILABLE`, 409 `MEDIATOR_NOT_ASSIGNED`, 409 `PARTIES_NOT_CONFIRMED`, 422 `BOOKING_OUTSIDE_WINDOW`, 409 `MEDIATOR_DOUBLE_BOOKED` |
| `get_session` | Verify | `session_id` | Session with attendance, outcome and linked bundle status | `session` | 404 |
| `reschedule_session` | Recovery | `session_id`, `new_slot_id`, `reason` | Cancels the existing booking (status `rescheduled`) and books the new slot in one transaction; the evidence deadline shifts with the session | `{previous_session, session}` | 409, 422 |
| `cancel_session` | Recovery | `session_id`, `cancelled_by` (party_id or coordinator), `reason` | Releases the slot; if the whole process is abandoned, sets `case.status: withdrawn` | `session` | 409 `SESSION_ALREADY_COMPLETED` |
| `record_session_outcome` | Advance toward settlement/impasse | `session_id`, `outcome`, `attendance[]`, `outcome_summary`, `caucus_used`, `additional_session_needed` (bool) | Marks `completed`; sets `case.status` to `settled`/`impasse`; produces only the court-reportable statement permitted by [Rule 114.10(d)](https://www.revisor.mn.gov/court_rules/gp/id/114/) — never mediator notes | `{session, court_report}` | 409 `SESSION_NOT_HELD`, 422 `OUTCOME_REQUIRES_SETTLED_OR_IMPASSE` |

## Settlement
| tool | use case | parameters | behavior | returns | errors |
|---|---|---|---|---|---|
| `create_settlement` | Draft the agreement once reached | `case_id`, `session_id`, `title`, `terms[]`, `drafted_by` | Only allowed when the session outcome is `settled` or `partially_settled`; renders the agreement PDF and stores it on the case as a document | `settlement` | 409 `NO_SETTLED_SESSION`, 422 `TERM_MISSING_PARTY` |
| `send_settlement` | Send for signature | `settlement_id`, `signers[]` (`{party_id, role, email}`), `email_subject`, `expires_in_days` (default 7) | Creates a Docusign envelope and sends it (mirrors `POST /v2.1/accounts/{accountId}/envelopes` with `documents`, `recipients.signers`, `status: "sent"`); sets `status: sent` | `{settlement_id, envelope_id, status}` | 422 `MISSING_SIGNER`, 409 `ENVELOPE_ALREADY_SENT` |
| `get_settlement` | Verify | `settlement_id` | Settlement with per-signer statuses and the authority copy URL | `settlement` | 404 |
| `get_settlement_signing_url` | Advance: embed signing | `settlement_id`, `party_id`, `return_url` | Returns a one-time embedded signing URL (mirrors `POST /…/envelopes/{envelopeId}/views/recipient`, [EnvelopeViews:createRecipientView](https://developers.docusign.com/docs/esign-rest-api/reference/envelopes/envelopeviews/createrecipient/)); rejects parties already `completed` | `{url, expires_at}` | 409 `RECIPIENT_ALREADY_SIGNED`, 422 `PARTY_NOT_A_SIGNER` |

**Excluded as redundant or peripheral:** LegalServer's Create/Update Matter, Users, Organizations, Lookups, Conflict Check and Note APIs (folding/conflict checks are absorbed into `assign_mediator`); Docusign bulk-send, chunked upload, template CRUD, custom-field, folder and cloud-storage endpoints; MiCOURT's separate Case API; Clio/Filevine matter, task, time-entry and billing endpoints; S3 bucket/ACL management. The source APIs' admin CRUD matrices are deliberately not reproduced.

# 5. State & Rules

**Referral lifecycle.** `received → under_review → accepted | declined`. `decline_referral` requires one of the `decline_reason` codes; mandatory-decline grounds derive from [Rule 114.01(a)](https://www.revisor.mn.gov/court_rules/gp/id/114/) exclusions (matter not subject to ADR) plus program grounds (outside service area, DV screening flag, conflict). `accept_referral` is the only path that creates a `case`, and it seeds deadlines in one transaction.

**Case lifecycle.** `intake → awaiting_party_response → scheduled → in_session → settled | impasse | withdrawn → closed`. Invariants:
- No `session` may be booked while `assigned_mediator_id` is null.
- `case_disposition` stays `Open` until either settlement completion + court report or an impasse report; then `Closed`.
- `dv_screening: flagged` blocks `book_session` for family cases until a screening-safe protocol is recorded (Rule 114.12 subd. 4(c)(2)(G) domestic-abuse screening training requirement).
- `fee_waived: true` + no free/low-cost provider → the case may be closed without a session ([Rule 114.01(c)](https://www.revisor.mn.gov/court_rules/gp/id/114/)).

**Deadline rules (temporal).**
| deadline_type | derivation | citation |
|---|---|---|
| `referral_response` | `referral_received_at + 14d` | [N.D. Ill. B-9019-2](https://www.insb.uscourts.gov/book/export/html/646); Cuyahoga uses 10 days to return mediator rankings ([Cuyahoga Cty. R. 21.1](https://cp.cuyahogacounty.gov/media/4080/2024-03-27-211.pdf)) |
| `party_confirmation` | `accept_referral + 10d` | program standard |
| `evidence_exchange` | `session.starts_at − 14d` | 14-day documentary delivery principle, [Rule 114.09(b)(2)(i)](https://www.revisor.mn.gov/court_rules/gp/id/114/) |
| `session_completion` | `referral.order_date + 56d` | Cook County 8-week rule |
| `settlement_signature` | `send_settlement.sent_at + expires_in_days` | envelope expiry |
| `mediation_report_to_court` | `session.ends_at + 3d` | [Rule 114.05](https://www.revisor.mn.gov/court_rules/gp/id/114/) / 114.10(d) |

Rescheduling a session **must** shift the `evidence_exchange` deadline with it. A `deadline` in `missed` state blocks `mark_bundle_exchanged` until an extension is granted or waived.

**Session calendar rules.** The calendar spans exactly six weeks: `[today, today+42d]`. Any `date_from`/`date_to` beyond `today+42d` returns `422 DATE_RANGE_OUTSIDE_WINDOW`. Holds expire after 15 minutes; expired holds release to `available`. A mediator may not have two `booked` sessions with overlapping `[starts_at, ends_at)`. Slots that fall inside a mediator's `recused_case_ids` or outside `service_counties` are never returned.

**Mediator assignment rules.** Roster must be `active`; `suspended_license` and `expired_ce` are non-assignable ([Rule 114.12 subd. 2(a)](https://www.revisor.mn.gov/court_rules/gp/id/114/)). `roster_category` must match the case type (family case types require a `family_*` category). A party may remove a court-appointed neutral as of right **within 7 days** of notice of appointment, and a second removal only by motion showing prejudice within a further 7 days ([Rule 114.04(c)](https://www.revisor.mn.gov/court_rules/gp/id/114/)); `remove_mediator` enforces both windows.

**Evidence & confidentiality rules.** Exhibits are confidential and inadmissible except as [Rule 114.07](https://www.revisor.mn.gov/court_rules/gp/id/114/) allows; the API must never return mediator notes or recollections ([Rule 114.08(a)](https://www.revisor.mn.gov/court_rules/gp/id/114/)), and the only cross-boundary exposure is the `court_report` produced by `record_session_outcome`, restricted to the six permitted disclosures plus the post-process four ([Rule 114.10(c)–(d)](https://www.revisor.mn.gov/court_rules/gp/id/114/)). Once a bundle is `locked`/`exchanged`, `create_upload_url` returns `409 BUNDLE_LOCKED`; a late exhibit is admitted only after an extension and is flagged `late_upload: true`.

**Settlement rules.** A settlement can only be created from a completed session with outcome `settled` or `partially_settled`. Every party with `has_settlement_authority: true` must be a signer (Rule 114.06(d) attendance requirement). Envelope status transitions follow Docusign verbatim: `created → sent → delivered → signed → completed`, with `declined`, `correct`, `voided` as terminal/branch states ([Docusign status codes](https://developers.docusign.com/docs/esign-rest-api/esign101/concepts/envelopes/status-codes/)). `report_to_court` becomes actionable only at `completed`.

# 6. Reference Data

**`roster_category`** — verbatim from [Rule 114.12 subd. 2(a)](https://www.revisor.mn.gov/court_rules/gp/id/114/):
`civil_facilitative_hybrid` (30 h classroom), `civil_adjudicative_evaluative` (6 h), `family_facilitative_hybrid` (40 h), `family_hybrid_parenting_time_expeditor` (12 h), `family_hybrid_parenting_consultant` (18 h), `family_evaluative_hybrid_sene` (12 h), `family_evaluative_hybrid_fene` (12 h + 5 h), `family_evaluative_hybrid_msc` (4 h), `family_adjudicative` (6 h + 6 h domestic abuse), `cdrp_organization` (Rule 114.12 subd. 3(b)).

**`adr_process`** — from [Rule 114.02](https://www.revisor.mn.gov/court_rules/gp/id/114/): `mediation`, `arbitration_binding`, `arbitration_non_binding`, `consensual_special_magistrate`, `summary_jury_trial`, `early_neutral_evaluation`, `non_binding_advisory_opinion`, `neutral_fact_finding`, `mini_trial`, `med_arb`, `arb_med`, `moderated_settlement_conference`, `parenting_time_expediting`, `parenting_consulting`, `other_written_agreement`.

**`case_type`** (community-mediation caseload, 18 entries): `small_claims_consumer_debt`, `landlord_tenant_eviction`, `neighbor_nuisance`, `homeowner_association`, `condominium_dispute`, `family_parenting_time`, `family_property_division`, `family_child_support`, `elder_caregiving`, `workplace_employment`, `business_contract`, `special_education`, `foreclosure`, `home_repair_contractor`, `code_enforcement`, `personal_injury_property_damage`, `agricultural_farm`, `interpersonal_community`.

**`referral_source`** (12): `county_district_court_civil`, `county_district_court_family`, `county_small_claims`, `county_housing_court`, `justice_of_the_peace_court`, `probation_juvenile_services`, `county_human_services`, `city_attorney`, `school_district`, `legal_aid_referral`, `self_referral`, `other_agency`.

**`decline_reason`** (11): `outside_service_area`, `dv_screening_flag`, `conflict_of_interest`, `not_subject_to_adr`, `party_unable_to_pay_no_free_service`, `prior_mediation_same_dispute`, `jurisdiction_outside_county`, `duplicate_referral`, `no_qualified_neutral_available`, `matter_in_litigation_stay`, `party_declined_services`.

**`document_type`** (exhibit categories, 16): `photograph`, `video_recording`, `audio_recording`, `invoice`, `receipt`, `lease_agreement`, `contract`, `text_message_thread`, `email_thread`, `police_report`, `repair_estimate`, `medical_record`, `bank_statement`, `affidavit`, `inspection_report`, `correspondence`.

**`deadline_type`** (8, with defaults and citations): `referral_response` (14 d, R. 16.3), `party_confirmation` (10 d), `evidence_exchange` (session − 14 d, R. 114.09(b)), `session_completion` (order + 56 d, Cook Cty.), `settlement_signature` (send + 7 d), `mediation_report_to_court` (session + 3 d, R. 114.05), `neutral_fee_payment` (session + 14 d, R. 114.11), `file_settlement_with_court` (completed + 10 d, R. 114.05).

**`session_mode`** (4): `in_person`, `video`, `phone`, `hybrid`. **`session_outcome`** (6): `settled`, `partially_settled`, `impasse`, `not_held`, `withdrawn`, `rescheduled`. **`session_status`** (7): `proposed`, `held_open`, `confirmed`, `completed`, `cancelled`, `rescheduled`, `no_show`.

**`envelope_status`** — verbatim Docusign: `created`, `sent`, `delivered`, `signed`, `completed`, `declined`, `correct`, `deleted`, `template`, `timedout`, `voided` ([status codes](https://developers.docusign.com/docs/esign-rest-api/esign101/concepts/envelopes/status-codes/)).

**`case_disposition`** — verbatim LegalServer: `Open`, `Closed`, `Incomplete Intake`, `Pending`, `Rejected`, `Prescreen` ([Search Matters](https://www.apidocs.legalserver.org/docs/ls-apis/f6da10f37ea81-search-matters)).

**`county`** (15, Minnesota program counties): `Hennepin`, `Ramsey`, `Dakota`, `Anoka`, `Washington`, `Scott`, `Carver`, `Wright`, `Stearns`, `Olmsted`, `St. Louis`, `Blue Earth`, `Clay`, `Rice`, `Nobles`.

**`language`** (14): `en`, `es`, `so`, `hmn`, `vi`, `ru`, `ar`, `fr`, `am`, `om`, `zh`, `ko`, `sw`, `asl`.

**`fee_scale_tier`** (6, sliding scale): `tier_0_waiver` (≤200% FPL), `tier_25` (201–250% FPL), `tier_50` (251–350% FPL), `tier_75` (351–450% FPL), `tier_100` (>450% FPL), `tier_court_ordered`. Fee per party per session benchmarked to the $60/session band used by court mediation programs ([12th Cir. Fla. Family Mediation](https://www.jud12.florida.courts.gov/Programs/Family-Mediation/Family-Mediation-Requirements)).

**Intake survey question codes** (`survey.answers[].question_code`, 16): `DISPUTE_SUMMARY`, `DESIRED_OUTCOME`, `RELATIONSHIP_TO_PARTY`, `DISPUTE_DURATION`, `PRIOR_CONTACT`, `SAFETY_CONCERNS`, `DV_HISTORY`, `SUBSTANCE_ABUSE_CONCERN`, `POWER_IMBALANCE`, `PROPERTY_AT_ISSUE`, `AMOUNT_IN_CONTROVERSY`, `WITNESSES`, `PRIOR_MEDIATION`, `ATTORNEY_REPRESENTED`, `INTERPRETER_NEEDED`, `ACCESSIBILITY_NEEDED`.

# 7. Response Examples

**Standard success envelope** (`data` + pagination, per [LegalServer Search Matters](https://www.apidocs.legalserver.org/docs/ls-apis/f6da10f37ea81-search-matters)):
```json
{
  "page_number": 0,
  "page_size": 20,
  "total_number_of_pages": 0,
  "total_records": 0,
  "data": [
    {
      "case_number": "string",
      "case_id": 0,
      "matter_uuid": "string",
      "case_email_address": "string",
      "client_full_name": "string",
      "first": "string",
      "last": "string",
      "case_disposition": "string",
      "intake_date": { "raw_value": "2019-08-24", "text_value": "02\/01\/2014" },
      "date_opened": { "raw_value": "2019-08-24", "text_value": "02\/01\/2014" },
      "home_phone": "string",
      "home_phone_safe": true,
      "mobile_phone": "string",
      "mobile_phone_safe": true,
      "other_phone": "string",
      "other_phone_safe": true,
      "work_phone": "string",
      "work_phone_safe": true,
      "fax_phone": "string",
      "fax_phone_safe": true,
      "legal_problem_code": "string",
      "date_of_birth": { "raw_value": "2019-08-24", "text_value": "02\/01\/2014" },
      "case_profile_url": "string"
    }
  ]
}
```
Response headers (verbatim, [LegalServer rate limiting](https://help.legalserver.org/article/3197-core-apis)): `x-rate-limit-limit: 200`, `x-rate-limit-remaining: 187`, `x-rate-limit-reset: 1767225600`. Error codes from the same source: `200, 400, 401, 403, 404, 429, 503`, with `429` = "Too Many Requests". The `%empty%` sentinel sets/queries nulls.

**`get_referral`:**
```json
{
  "referral_id": "REF-2026-01184",
  "source": "county_district_court_civil",
  "referring_court": {
    "court_id": 11,
    "court_uuid": "8b1f0c52-3f4b-4a1e-9d6c-6c1e0f2a77aa",
    "court_name": "Hennepin County District Court - Civil Division"
  },
  "court_case_number": "27-CV-26-4412",
  "case_caption": "Nguyen v. Brightwater Property LLC",
  "case_type": "landlord_tenant_eviction",
  "ordered_process": "mediation",
  "order_date": "2026-02-09",
  "referral_received_at": "2026-02-11T09:14:00-06:00",
  "response_due_at": "2026-02-25T23:59:59-06:00",
  "process_completion_due_at": "2026-04-06T23:59:59-05:00",
  "referring_judge": "Hon. A. Lindqvist",
  "local_rule_citation": "Minn. Gen. R. Prac. 114.04(b)",
  "inability_to_pay": false,
  "status": "received",
  "external_id": "LS-MATTER-88231"
}
```

**`create_upload_url`** (presigned PUT, [AWS S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)):
```json
{
  "exhibit_id": "EXH-004417",
  "upload_url": "https://cmc-evidence.s3.us-east-2.amazonaws.com/cases/6f2a.../PTY-004821/lease.pdf?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Expires=900&X-Amz-Signature=...",
  "method": "PUT",
  "headers": { "Content-Type": "application/pdf", "x-amz-checksum-sha256": "9f2b..." },
  "expires_at": "2026-02-20T15:09:00-06:00",
  "max_bytes": 26214400
}
```

**`mark_bundle_exchanged`:**
```json
{
  "bundle_id": "BND-002214",
  "case_id": "6f2a1c7e-91b0-4d33-9c88-4b0a2e77c015",
  "party_id": "PTY-004821",
  "deadline_id": "DDL-007733",
  "status": "exchanged",
  "exhibit_count": 7,
  "total_pages": 42,
  "total_bytes": 5871920,
  "submitted_at": "2026-02-20T14:41:00-06:00",
  "exchanged_at": "2026-02-20T14:41:02-06:00",
  "served_on": ["PTY-004822"],
  "receipt_confirmed": true
}
```

**`list_available_slots`:**
```json
{
  "window": { "from": "2026-02-12", "to": "2026-03-26" },
  "data": [
    {
      "slot_id": "SLT-0104472",
      "mediator_id": "MED-00193",
      "starts_at": "2026-03-03T13:00:00-06:00",
      "ends_at": "2026-03-03T15:00:00-06:00",
      "duration_minutes": 120,
      "mode": "video",
      "room": "Zoom A",
      "status": "available",
      "hold_token": null,
      "hold_expires_at": null,
      "series_id": "SER-00318"
    }
  ]
}
```

**`book_session`:**
```json
{
  "session_id": "SES-003912",
  "case_id": "6f2a1c7e-91b0-4d33-9c88-4b0a2e77c015",
  "mediator_id": "MED-00193",
  "slot_id": "SLT-0104472",
  "starts_at": "2026-03-03T13:00:00-06:00",
  "ends_at": "2026-03-03T15:00:00-06:00",
  "duration_minutes": 120,
  "mode": "video",
  "location": "Zoom A",
  "status": "confirmed",
  "attendance": [
    { "party_id": "PTY-004821", "attended": null, "joined_at": null },
    { "party_id": "PTY-004822", "attended": null, "joined_at": null }
  ],
  "outcome": null,
  "outcome_summary": null,
  "caucus_used": false,
  "interpreter_language": null,
  "fee_assessed_cents": 6000
}
```

**`record_session_outcome`** (court report limited to [Rule 114.10(d)](https://www.revisor.mn.gov/court_rules/gp/id/114/)):
```json
{
  "session": {
    "session_id": "SES-003912",
    "status": "completed",
    "outcome": "settled",
    "attendance": [
      { "party_id": "PTY-004821", "attended": "attended", "joined_at": "2026-03-03T12:58:00-06:00" },
      { "party_id": "PTY-004822", "attended": "late", "joined_at": "2026-03-03T13:12:00-06:00" }
    ],
    "caucus_used": true
  },
  "court_report": {
    "case_number": "CMC-2026-0431",
    "court_case_number": "27-CV-26-4412",
    "reportable_statements": [
      { "code": "ADR_PROCESS_CONDUCTED", "text": "The case has undergone an ADR process.", "resolved": true },
      { "code": "CASE_SETTLED", "text": "The case has been settled; a copy of the written agreement is attached." },
      { "code": "FEES_UNPAID", "text": null },
      { "code": "ADDITIONAL_TIME_REQUESTED", "text": null }
    ],
    "rule_citation": "Minn. Gen. R. Prac. 114.10(d)"
  }
}
```
Mediator notes, impressions and recollections are never returned ([Rule 114.08(a)](https://www.revisor.mn.gov/court_rules/gp/id/114/)).

**`get_settlement`** (envelope fields verbatim from the [Docusign envelope example](https://developers.docusign.com/docs/esign-rest-api/how-to/get-envelope-information/) and [status codes](https://developers.docusign.com/docs/esign-rest-api/esign101/concepts/envelopes/status-codes/)):
```json
{
  "settlement_id": "STL-001188",
  "case_id": "6f2a1c7e-91b0-4d33-9c88-4b0a2e77c015",
  "session_id": "SES-003912",
  "title": "Mediation Agreement",
  "version": 1,
  "drafted_by": "parties",
  "terms": [
    { "term_no": 1, "obligation": "Repair the bathroom ceiling to code within 30 days.", "responsible_party_id": "PTY-004822", "due_date": "2026-04-02", "amount_cents": 0 },
    { "term_no": 2, "obligation": "Abate March rent by $450.00.", "responsible_party_id": "PTY-004821", "due_date": "2026-03-01", "amount_cents": 45000 }
  ],
  "envelope_id": "bc4799a2-xxxx-xxxx-xxxx-20d1921aeb87",
  "status": "completed",
  "sent_at": "2026-03-03T16:20:00-06:00",
  "completed_at": "2026-03-05T08:02:00-06:00",
  "signatures": [
    { "recipient_id": "1", "party_id": "PTY-004821", "role": "signer", "status": "completed", "signed_at": "2026-03-04T19:44:00-06:00", "ip_address": "203.0.113.42" },
    { "recipient_id": "2", "party_id": "PTY-004822", "role": "signer", "status": "completed", "signed_at": "2026-03-05T08:02:00-06:00", "ip_address": "198.51.100.7" }
  ],
  "report_to_court": true,
  "filed_with_court_at": null
}
```

**Uniform error body:**
```json
{
  "error": {
    "code": "DEADLINE_MISSED",
    "message": "The evidence exchange deadline (DDL-007733) passed at 2026-02-17T23:59:59-06:00. Request an extension or mark the bundle late.",
    "status": 409,
    "details": { "deadline_id": "DDL-007733", "deadline_type": "evidence_exchange", "due_at": "2026-02-17T23:59:59-06:00" },
    "documentation_url": "https://cmc.example.gov/docs/errors/DEADLINE_MISSED"
  }
}
```