# 1. Direction

**Environment: Journal Production & Rights Tracker (JPRT)** — the production system of record for a single *accepted* journal article, holding the article's own ledger (copyedited files, proof versions, rights clearances for every reproduced item) alongside the **counterparty records that arrive against it** (the production editor's proof queries, the rights holder's permissions responses), with a dated inventory keyed to the proof-correction deadline and the permissions response window.

**Gap filled:** no environment covers the post-acceptance publication pipeline. Existing scholarly-publishing surface area stops at submission/peer review and at bibliographic metadata retrieval; nothing models the production handoff, proof annotation/return, third-party image rights clearance, or CrossMark post-publication updates.

---

# 2. Overview

JPRT models one journal article from `accepted` to `published` and beyond. The **article ledger** contains `article_version` rows (accepted manuscript → copyedited file → proof → version-of-record, using the NISO/ALPSP **Journal Article Versions (JAV)** stage vocabulary as adopted by JATS4R: Source: https://jats4r.niso.org/article-publication-and-history-dates/), `reproduced_item` rows (each figure/table/media object reproduced from a prior publication, an archive, or a rights holder), and `rights_clearance` rows recording how permission was obtained.

The **counterparty ledger** contains `annotation` rows — the production editor's proof queries arrive as W3C Web Annotation objects with motivation `questioning`, and the author's answers are `replying` annotations (Source: https://www.w3.org/TR/annotation-model/ ; profile and JSON serialization: https://github.com/readium/annotations) — and `permissions_request` rows, the rights-clearance requests raised against a specific reproduced item with the classic RightsLink request fields (Type of Use, Portion, Format, Circulation, Number of Copies, Territory, Duration, Order reference number: Source: https://oaktrust.library.tamu.edu/... RightsLink printable license and Springer RightsLink license examples).

Everything is date-bounded: the proof must come back before `proof_correction_deadline` (publishers set 48 hours to one week: Source: https://www.elsevier.com/publishing/publish-in-a-journal/proofing-and-publication) and every permissions request has a `response_due` derived from the journal's response window. Publication is gated on all reproduced items being cleared. After publication, editorial changes are registered as one of Crossref's **12 CrossMark update types** (Source: https://www.crossref.org/documentation/crossmark/participating-in-crossmark/) and must carry the journal's update-policy DOI.

API conventions are modelled on the two real APIs that anchor this domain: the **Crossref REST API** envelope (`status` / `message-type` / `message-version` / `message`, `mailto` politeness parameter, `X-Rate-Limit-*` headers: Sources: https://github.com/Crossref/rest-api-doc , https://github.com/CrossRef/rest-api-doc/blob/master/api_format.md) and the **Wellcome Collection Catalogue API** resources/`ResultList` shape for archive image lookups (Source: https://developers.wellcomecollection.org/api/catalogue).

---

# 3. Entities

## 3.1 `journal`
The publication's production policy container. Seed data only; read via `get_journal`.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^\d{4}-\d{3}[\dX]$`, required | — | ISSN-L, the linking ISSN used as key (Crossref `/journals/{issn}`: https://github.com/Crossref/rest-api-doc) |
| `title` | string | required | — | Journal title |
| `publisher` | string | required | — | Publisher / Crossref member name |
| `crossref_member_id` | string | digits | — | Crossref member ID, e.g. `"78"` |
| `doi_prefix` | string | `^10\.\d{4,9}$` | — | DOI owner prefix, e.g. `"10.5555"` |
| `issn_print` / `issn_electronic` | string | ISSN pattern | null | `issn-type` values `pissn` / `eissn` (api_format.md `ISSN with Type`) |
| `proof_correction_window_hours` | integer | 48–168 | `168` | Journal proof-correction window (Elsevier: "typically ranging from 48 hours to one week") |
| `proofs_delivered_within_days` | integer | 7–21 | `14` | "most journals deliver proofs within two weeks of the acknowledgement letter" (Elsevier) |
| `permissions_response_window_days` | integer | 7–60 | `14` | Days a rights holder has to answer a permissions request |
| `default_license_uri` | string (URI) | canonical CC/rights URI | `https://creativecommons.org/licenses/by/4.0/` | Default article license written into `<permissions>` |
| `update_policy_doi` | string | DOI, required if CrossMark enabled | — | "Designate an update policy page and assign it a DOI" (Crossref CrossMark) |
| `default_license_model` | string | key of `image_license_models` | `all-rights-reserved` | Fallback for third-party figures |

## 3.2 `article`
The accepted article's own record.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^JPRT-\d{4}-\d{6}$` | — | Environment's article id |
| `journal_id` | string | FK `journal.id` | — | |
| `manuscript_number` | string | required | — | Publisher identifier, e.g. `JBI-2026-0455` |
| `title` | string | required | — | Article title (`title` array in Crossref) |
| `article_type` | enum | `research-article`\|`review-article`\|`case-report`\|`editorial`\|`letter`\|`addendum`\|`corrigendum` | `research-article` | Crossref work `type` |
| `corresponding_author` | object | `{family, given, email, orcid}` | — | The only party who may `return_corrected_proof` and answer queries (Elsevier: "To be the corresponding author of your article") |
| `received_date` / `accepted_date` | date | ISO-8601, required | — | `date-type="received"` / `"accepted"` (JATS4R history dates) |
| `doi` | string | null until published | null | |
| `doi_status` | enum | `none`\|`submitted`\|`registered`\|`error` | `none` | |
| `status` | enum | `accepted`\|`in_copyediting`\|`proof_out`\|`proof_returned`\|`ready_to_publish`\|`published`\|`updated`\|`withdrawn` | `accepted` | Production state machine (§5) |
| `version_stage_current` | enum | key of `version_stages` | `accepted-manuscript` | JAV stage of the current instance |
| `copyright_holder` / `copyright_year` | string / integer | 4-digit year, no whitespace; if one present the other is required | — | JATS4R `<copyright-holder>` / `<copyright-year>` rules |
| `copyright_statement` | string | must contain `copyright_holder` and `copyright_year` verbatim | — | Display string (`<copyright-statement>`) |
| `license_uri` | string (URI) | must match a canonical pattern | journal default | `<ali:license_ref>` |
| `ali_free_to_read` | boolean | | `false` | `<ali:free_to_read>` |
| `proof_out_at` | datetime | set by `register_article_version`/`start_production` | null | When the proof was sent |
| `proof_correction_deadline` | datetime | = `proof_out_at` + `journal.proof_correction_window_hours` | null | The dated inventory anchor #1 |
| `proof_returned_at` | datetime | null until returned | null | |
| `is_late_correction` | boolean | computed | `false` | `proof_returned_at > proof_correction_deadline` |
| `date_stamp` | date | ISO-8601 `YYYY-MM-DD` | null | CrossMark `MajorVersionDate`; "when a member makes significant corrections to a PDF in-situ … the date_stamp should reflect when the PDF was regenerated" |
| `production_editor` | object | `{name, organisation, email}` | — | The counterparty that raises proof queries |
| `created_at` / `updated_at` | datetime | ISO-8601 | now | |

## 3.3 `article_version`
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^V-\d{4}$` | — | |
| `article_id` | string | FK | — | |
| `stage` | enum | `authors-original`\|`submitted-manuscript-under-review`\|`accepted-manuscript`\|`proof`\|`version-of-record`\|`corrected-version-of-record`\|`enhanced-version-of-record`\|`pre-print` | — | JATS4R `@content-type` / `@date-type` values |
| `revision` | integer | ≥0 | `0` | Rendered as suffix `-r1`, `-r2` (JATS4R: "subsequent revisions should be labelled with suffixes") |
| `file_name` | string | required | — | e.g. `JBI-2026-0455_proof.pdf` |
| `content_type` | string | MIME | `application/pdf` | Proofs may be PDF, HTML, or LaTeX source (Elsevier: Proof Central / NEPTUNE / SkyLaTeX / email PDF) |
| `byte_size` | integer | >0 | — | |
| `checksum_sha256` | string | 64 hex | computed | Proof integrity check used by `return_corrected_proof` |
| `page_count` | integer | >0 | null | |
| `produced_by` | string | | — | Typesetter/vendor (`self` or vendor name) |
| `origin` | enum | `article`\|`counterparty` | — | Two-ledger marker |
| `received_at` | datetime | | now | |
| `download_url` | string (URL) | expiring, signed | null | Returned by `get_article_version` / `download_proof` |
| `download_url_expires_at` | datetime | | `now + 30 min` | |
| `is_returned` / `returned_at` | boolean / datetime | | `false` / null | Set by `return_corrected_proof` |

## 3.4 `annotation` (proof query / author annotation)
Modelled on the W3C Web Annotation Data Model and the Readium JSON profile. A **counterparty proof query** is an annotation with `origin = counterparty`, `kind = proof_query`, `motivation = questioning`; the author's **answer** is `origin = article`, `motivation = replying`, `parent_annotation_id` set.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^urn:uuid:[0-9a-f-]{36}$` | — | "A uuid formatted as a URN is recommended" |
| `@context` | string | fixed | `http://www.w3.org/ns/anno.jsonld` | |
| `type` | string | fixed | `Annotation` | |
| `article_id` / `version_id` | string | FK | — | The proof being annotated |
| `origin` | enum | `article`\|`counterparty` | — | Ledger marker |
| `kind` | enum | `proof_query`\|`author_annotation`\|`correction` | `proof_query` | |
| `number` | string | `^[A-Z]{2}\d{1,3}$` | — | Production-editor query label, e.g. `AQ1`, `CE7` |
| `page` | string | | null | Readium `meta.page` ("synthetic page or print equivalent") |
| `target.source` | string | must be a resource of the proof version | — | e.g. `OEBPS/text/0002.xhtml` or `proof.pdf#page=3` |
| `target.selector[]` | array | ≥1 selector | — | `TextQuoteSelector{prefix,exact,suffix}`, `CssSelector{value}` refined by `TextPositionSelector{start,end}`, `FragmentSelector{conformsTo,value}`, `ProgressionSelector{value}` |
| `target.meta` | object | `{headings:[{level,txt}], page}` | null | Breadcrumbs |
| `motivation` | enum | `questioning`\|`replying`\|`editing`\|`commenting`\|`highlighting`\|`tagging` | `questioning` | W3C motivation |
| `body` | object | `{type:"TextualBody", value, format, color, highlight, language, tags[]}` | — | `color ∈ pink\|orange\|yellow\|green\|blue\|purple`; `highlight ∈ solid\|underline\|strikethrough\|outline` |
| `creator` | object | `{id, type:"Person"\|"Organization", name}` | — | Production editor or author |
| `created` / `modified` | datetime | ISO-8601 | now | |
| `status` | enum | `open`\|`answered`\|`closed` | `open` | |
| `response_due_at` | datetime | = article `proof_correction_deadline` | — | |
| `resolution` | enum | `accepted`\|`declined`\|`rewrite`\|null | null | Author's decision on a query |
| `responded_by` / `responded_at` | string / datetime | | null | |

## 3.5 `reproduced_item`
A third-party object to be reproduced — the unit that rights clearance attaches to. Item types are exactly the JATS4R list of elements that may carry `<permissions>`.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^RI-\d{3,}$` | — | |
| `article_id` | string | FK | — | |
| `item_type` | enum | `fig`\|`table-wrap`\|`boxed-text`\|`supplementary-material`\|`disp-formula`\|`media`\|`graphic`\|`app`\|`disp-quote`\|`verse-group`\|`preformat`\|`chem-struct-wrap`\|`array`\|`statement` | `fig` | JATS4R permissions table |
| `label` | string | required | — | e.g. `Fig. 1`, `Table 2` |
| `caption_xml` / `section` | string | | — | Locator within the article |
| `portion` | string | | null | Describes part-publication, e.g. "Figure 1, upper panel" (JATS4R composite-figure example) |
| `source_type` | enum | `prior_publication`\|`archive`\|`rights_holder`\|`open_access`\|`public_domain`\|`author_original`\|`coauthor_permission` | — | Drives which clearance basis is legal |
| `source_work` | object | `{title, doi, isbn_issn, publication, publisher, year, volume, pages}` | null | The work the object was taken from |
| `source_archive_image_id` | string | FK `archive_image.id` | null | Set when found via `search_archive_images` |
| `rights_holder` / `rights_holder_id` | string | FK `rights_holders.name` | null | |
| `credit_line` | string | required when `clearance_status = cleared` | null | Verbatim credit, e.g. "The National Portrait Gallery, London. All rights reserved" or Wellcome's `credit` string |
| `rights_statement_uri` | string (URI) | from `rights_statements` | null | |
| `license_uri` | string (URI) | from `licenses` | null | |
| `license_model` | string | key of `image_license_models` | null | |
| `permission_required` | boolean | | derived from source_type | |
| `clearance_status` | enum | `uncleared`\|`requested`\|`cleared`\|`denied`\|`not_required` | `uncleared` | |
| `clearance_id` | string | FK `rights_clearance.id` | null | |
| `created_at` | datetime | | now | |

## 3.6 `permissions_request` (counterparty record: inbound request to a rights holder)
Field names follow the RightsLink permission order as it appears verbatim on issued licences and printable licences.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^PR-\d{4}$` | — | |
| `item_id` / `article_id` | string | FK | — | |
| `requestor` | object | `{name, role, organisation, email}` | article `production_editor` | Counterparty who raised it |
| `request_date` | date | ISO-8601, required | today | |
| `rights_holder` / `rights_holder_id` | string | FK `rights_holders.name` | — | |
| `source_publication` | object | `{title, publication_type:"journal"\|"book", isbn_issn, doi, year, publisher}` | — | |
| `portion` | string | required | — | e.g. "Figure 3" |
| `type_of_use` | enum | key of `permission_types_of_use` | — | RightsLink "Type of Use" |
| `format` | enum | `print`\|`electronic`\|`print_and_electronic` | `print_and_electronic` | RightsLink "Format" |
| `number_of_copies` / `circulation` | integer / string | | `1` / null | RightsLink "Number of copies", "Circulation" |
| `territory` | string | | `World` | RightsLink "Territory" |
| `language` | string | | `all languages` | |
| `duration` | string | | `life of the edition` | RightsLink "Duration"/validity |
| `response_due` | date | = `request_date` + journal `permissions_response_window_days` | computed | The dated inventory anchor #2 |
| `status` | enum | `draft`\|`sent`\|`awaiting_response`\|`granted`\|`denied`\|`partial`\|`no_response`\|`expired`\|`cancelled` | `sent` | |
| `order_reference_number` | string | e.g. `600123456` | null | RightsLink order reference ("Order reference number: None" when absent) |
| `fee_amount` / `currency` | number / string | ISO-4217 | 0 / `USD` | |
| `clearing_route` | enum | `rightslink`\|`ccc_marketplace`\|`plsclear`\|`email_permission`\|`web_form`\|`stm_automatic` | from rights holder | STM signatory table |
| `response` | object | `{responded_at, decision, granted_terms{territory,format,language,duration}, exclusions[], credit_line_required}` | null | |
| `resend_of` | string | FK `permissions_request.id` | null | Follow-up after expiry |
| `notes` | string | | null | |

## 3.7 `rights_clearance` (article ledger: clearance obtained)
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^RC-\d{4}$` | — | |
| `item_id` / `article_id` | string | FK | — | |
| `basis` | enum | `stm_guidelines`\|`rightslink_license`\|`direct_grant`\|`open_license`\|`public_domain`\|`rights_statement`\|`in_house` | required | |
| `permissions_request_id` | string | FK, required for `stm_guidelines`/`rightslink_license`/`direct_grant` | null | Cross-entity rule (§5) |
| `rights_holder` | string | FK | — | |
| `rights_statement_uri` / `license_uri` | string (URI) | at least one required unless `basis = stm_guidelines` | null | |
| `license_model` | enum | key of `image_license_models` | null | |
| `granted_at` | date | ISO-8601 | today | |
| `territory` / `duration` | string | | `World` / `life of the edition` | |
| `credit_line` | string | required | — | Copied to `reproduced_item.credit_line` |
| `evidence_reference` | string | required for non-open bases | — | Order reference number, permission letter ref, or agreement id |
| `fee_amount` / `currency` | number / string | | 0 / `USD` | |
| `restrictions` | array | e.g. `["no advertising use","English language only"]` | `[]` | |
| `cleared_by` / `cleared_at` | string / datetime | | — | |

## 3.8 `post_publication_update`
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | string | `^PU-\d{3}$` | — | |
| `article_id` | string | FK | — | |
| `update_type` | enum | one of the 12 CrossMark types (§6.1) | required | |
| `notice_doi` | string | DOI of the notice document | null | A separate notice gets its own DOI |
| `updates_doi` | string | "The DOI of the content being updated" | = article DOI when in-situ | |
| `in_situ` | boolean | | `false` | "not considered best practice as they obscure the scholarly record" |
| `updated_at` | date | ISO-8601 | required | Populates `update-to[].updated` |
| `label` | string | display label | derived | `update-to[].label` |
| `note` | string | | null | Maps to a Crossref `assertion` when "an update does not fall into one of these categories" |
| `date_stamp` | date | required when `in_situ` | — | PDF regeneration date |
| `index_status` | enum | `pending`\|`indexed`\|`error` | `pending` | Crossref: records appear "within 20 minutes"; summaries "every 24 hours" |

## 3.9 `article_event` (JATS `<history>`)
| field | type | description |
|---|---|---|
| `id` | string | `^EV-\d{4}$` |
| `article_id` | string | FK |
| `date_type` | enum | `received`\|`revised`\|`accepted`\|`copyedit-complete`\|`proof-out`\|`proof-returned`\|`published-online`\|`published-print`\|`corrected`\|`update` (JATS4R `@date-type`) |
| `iso_8601_date` | date | ISO-8601 `YYYY-MM-DD` (JATS4R `@iso-8601-date`) |
| `event_desc` | string | Textual description (JATS `<event-desc>`) |
| `self_uri` / `content_type` | URI / string | Link to that version + its JAV stage (`<self-uri @content-type>`) |
| `origin` | enum | `article`\|`counterparty` |

## 3.10 `archive_image` (external lookup, Wellcome-shaped)
Returned by `search_archive_images` / `get_archive_image`; the environment keeps a local cache keyed by `id`.
| field | type | description |
|---|---|---|
| `id` | string | Archive image id |
| `thumbnail` | object | `{locationType{id,label,type}, url, credit, linkText, license{id,label,url,type}, accessConditions[], type}` |
| `locations[]` | array | Same `DigitalLocation` shape, plus `accessConditions[{method{id,label,type}, status{id,label,type}, terms, note}]` |
| `aspectRatio` / `averageColor` | number / string | Readium-style display hints |
| `source` | object | `{id, title, contributors[], genres[], subjects[], languages[]}` — the work the image derives from |
| `type` | string | `"Image"` |
(Shape verbatim from the Wellcome Collection Catalogue API OpenAPI samples, media type `application/json`: https://developers.wellcomecollection.org/api/catalogue)

## 3.11 `inventory_entry` (derived, dated inventory)
| field | type | description |
|---|---|---|
| `kind` | enum | `proof_correction`\|`permissions_response`\|`open_proof_query`\|`clearance_blocker` |
| `article_id`, `item_id`, `request_id`, `annotation_id` | string | The subject |
| `counterparty` | string | Production editor or rights holder |
| `due_at` | datetime | Deadline / response window end |
| `days_remaining` | number | Negative ⇒ overdue |
| `is_overdue` | boolean | |
| `severity` | enum | `info`\|`warn`\|`blocking` |
| `blocking` | boolean | True for `clearance_blocker` |

---

# 4. Tools

Base URL `https://api.journalproduction.example/v1`. Auth: `Authorization: Bearer <token>`. All responses use the Crossref-style envelope `{"status":"ok"|"error","message-type":"<type>","message-version":"1.0.0","message":{…}}`; clients may add `?mailto=` for the polite pool and should expect `X-Rate-Limit-Limit` / `X-Rate-Limit-Interval` headers (Source: https://github.com/Crossref/rest-api-doc). Timestamps are ISO-8601; dates are `YYYY-MM-DD`.

### Production setup & discovery
1. **`get_journal(issn)`** — use case: resolve a journal and its production policy before starting production. Params: `issn` (string, required, `^\d{4}-\d{3}[\dX]$`). Returns `message-type:"journal"`, the journal record. Errors: `400 INVALID_ISSN`; `404 JOURNAL_NOT_FOUND`.
2. **`list_articles({status, journal_id, due_before, overdue_only, limit=20, cursor})`** — use case: **the dated inventory**. Returns `message-type:"work-list"` with `total-results` and `items[]` of `{article_id, manuscript_number, title, status, next_due:{kind,due_at,days_remaining,is_overdue}, blocking_count}` sorted by soonest due date. Errors: `400 INVALID_DATE`.
3. **`get_article(article_id, {include})`** — `include` ∈ `versions,items,queries,requests,clearances,events` (comma list). Returns the full article record (§7.1).
4. **`start_production(article_id, {production_editor, proof_correction_deadline, notes})`** — moves `accepted → in_copyediting`, stamps `received_date`/`accepted_date` history events, computes `proof_correction_deadline` from journal policy when not supplied. Errors: `409 PRODUCTION_ALREADY_STARTED`; `404 ARTICLE_NOT_FOUND`.
5. **`register_article_version(article_id, {stage, file_name, content_type, byte_size, page_count, produced_by, origin, revision})`** — records a copyedited file or a proof. When `stage = proof`, sets article `status = proof_out`, `proof_out_at`, and `proof_correction_deadline`; creates a `proof-out` article_event. Returns the version with `checksum_sha256` and a temporary `download_url`. Errors: `400 INVALID_STAGE`; `409 STAGE_ORDER_CONFLICT` (e.g. registering `version-of-record` before a `proof` exists); `409 VERSION_OF_RECORD_EXISTS`.
6. **`get_article_version(version_id, {include_download_url=true})`** — returns metadata + signed `download_url` + `download_url_expires_at` + `checksum_sha256` + counts of linked annotations. Errors: `404 VERSION_NOT_FOUND`; `410 VERSION_SUPERSEDED` (a newer revision exists).
7. **`download_proof(version_id, {purpose="author_proofing"})`** — the "download the proof" operation. Returns `{download_url, checksum_sha256, content_type, page_count, correction_deadline, open_query_count, queries:[{number,page,motivation}]}` and a `proof_bundle_token` that `return_corrected_proof` requires. Errors: `403 NOT_CORRESPONDING_AUTHOR`; `409 PROOF_NOT_OUT`; `410 PROOF_WINDOW_CLOSED` (past deadline; caller must pass `override_reason`).

### Proof annotation, queries, return
8. **`list_annotations(article_id, {version_id, origin, motivation, status, kind, limit})`** — the counterparty proof queries and the article's own annotations. Returns `message-type:"annotation-list"`, `items[]` of W3C annotations.
9. **`annotate_proof(version_id, {target_source, selectors[], motivation, body, page, headings, parent_annotation_id, kind, number})`** — creates an annotation on the proof. Validates that `target_source` is a resource of that proof version (else `400 TARGET_NOT_IN_PROOF`); requires ≥1 selector (`400 INVALID_SELECTOR`), valid `motivation` (`400 INVALID_MOTIVATION`), and a non-empty body for `questioning`/`replying`. Returns the created annotation with `id` (URN UUID) and `created`. Errors: `409 PROOF_RETURNED` (annotations frozen after the corrected proof is returned unless `origin=article` and `post_return=true`).
10. **`answer_proof_query(annotation_id, {value, decision, format="text/plain", tags})`** — convenience wrapper for the author's reply to a counterparty query: creates a `replying` child annotation, sets the parent's `status = answered`, `resolution ∈ accepted|declined|rewrite`, `responded_by`, `responded_at`. Errors: `404 ANNOTATION_NOT_FOUND`; `409 ALREADY_ANSWERED`; `403 NOT_CORRESPONDING_AUTHOR`.
11. **`return_corrected_proof(version_id, {proof_bundle_token, correction_summary, annotation_ids[], acknowledge_open_queries=false, no_corrections_confirmed=false, override_reason})`** — the "return a corrected proof" operation. Requires ≥1 annotation *or* `no_corrections_confirmed`; requires all proof queries answered unless `acknowledge_open_queries=true`; verifies the bundle token and checksum; sets `returned_at`, computes `is_late_correction`, moves article to `proof_returned` (or straight to `ready_to_publish` when the clearance gate passes), writes a `proof-returned` event. Returns the receipt (§7.4). Errors: `409 NO_CHANGES_SUPPLIED`; `409 OPEN_QUERIES`; `409 STALE_PROOF_BUNDLE`; `422 CHECKSUM_MISMATCH`.

### Reproduced items and rights
12. **`register_reproduced_item(article_id, {item_type, label, caption, section, portion, source_type, source_work, rights_holder, rights_statement_uri, license_uri, license_model, requires_display_permission})`** — adds a third-party object. Sets `clearance_status = not_required` when `source_type ∈ {public_domain, author_original, coauthor_permission}` or the licence is CC0/PDM, otherwise `uncleared`. Errors: `400 INVALID_ITEM_TYPE`; `409 DUPLICATE_LABEL`.
13. **`list_reproduced_items(article_id, {clearance_status, item_type, limit})`** — the clearance blocker inventory: each item with `clearance_status`, linked `permissions_request.status`, days remaining, and `blocks_publication`.
14. **`search_archive_images({query, archive, license, access_status, color, page, page_size, sort})`** — discovers valid archive identifiers and their rights metadata before requesting permission. Returns `message-type:"archive-image-list"` in the `ResultList` shape with `aggregations.license` buckets (§7.6). Errors: `400 UNKNOWN_ARCHIVE`; `503 ARCHIVE_UNAVAILABLE`.
15. **`get_archive_image(image_id)`** — full `Image` object incl. `thumbnail.credit`, `thumbnail.license`, and `locations[].accessConditions[].status` (values include `permission-required`, `open`, `restricted`, `closed`, `licensed-resources`, `unavailable`, `open-with-advisory`). Archive images whose status is `permission-required` must be cleared before the item is used. Errors: `404 IMAGE_NOT_FOUND`; `410 IMAGE_WITHDRAWN`.
16. **`submit_permissions_request(item_id, {rights_holder, type_of_use, portion, format, territory, duration, language, number_of_copies, circulation, requestor, clearing_route})`** — the counterparty permissions-request record. Derives `response_due` from the journal's `permissions_response_window_days`, sets `status = sent`, `order_reference_number` when the route is RightsLink/CCC/PLSclear; sets the item to `requested`. Returns the request plus `response_window_days`. Errors: `404 ITEM_NOT_FOUND`; `409 REQUEST_ALREADY_OPEN`; `422 CLEARANCE_NOT_REQUIRED` (item is `not_required`).
17. **`list_permissions_requests({status, rights_holder, article_id, due_before, overdue_only, limit})`** — the permissions **response-window** inventory; each entry carries `days_remaining`/`is_overdue` and `blocking`. Requests whose `response_due` has passed and which are still `awaiting_response` are auto-transitioned to `no_response` on read.
18. **`record_permissions_response(request_id, {decision, granted_terms, exclusions, credit_line_required, fee_amount, currency, order_reference_number, note, received_at})`** — the inbound rights-holder answer. `decision ∈ granted|denied|partial`; a response after `response_due` sets `late_response = true` and requires `note`. Sets the request `status` and `resolved_at`; does **not** clear the item. Errors: `404 REQUEST_NOT_FOUND`; `409 REQUEST_ALREADY_RESOLVED`; `410 REQUEST_EXPIRED`.
19. **`record_rights_clearance(item_id, {basis, rights_holder, permissions_request_id, rights_statement_uri, license_uri, license_model, territory, duration, credit_line, evidence_reference, restrictions, fee_amount, currency, granted_at})`** — the article-ledger clearance. Requires `credit_line`; requires `license_uri` or `rights_statement_uri` unless `basis ∈ {stm_guidelines}`; requires a `granted`/`partial` `permissions_request` for `basis ∈ {stm_guidelines, rightslink_license, direct_grant}`; sets item `clearance_status = cleared`, `clearance_id`. Returns the clearance plus the updated gate summary. Errors: `409 CLOSING_REQUEST_REQUIRED`; `422 MISSING_CREDIT_LINE`; `422 MISSING_RIGHTS_URI`; `409 CLEARANCE_EXISTS`.
20. **`check_clearance_gate(article_id)`** — verification before publication. Returns `{all_cleared, blocking_count, blockers:[{item_id,label,clearance_status,reason,request_id,response_due}], not_required_count, cleared_count}`. No errors other than `404 ARTICLE_NOT_FOUND`.

### Publication, DOI registration, corrections
21. **`publish_article(article_id, {published_online_at, volume, issue, page, article_number, resource_url, license_uri, copyright_holder})`** — requires `proof_returned_at`/`ready_to_publish` **and** a passing clearance gate. Registers the article's DOI under `journal.doi_prefix`, writes the Crossref-shaped work record (§7.2) including `license[]`, `update-policy`, `assertion[]` and `content-domain`, appends `published-online`/`issued` history events, stamps `date_stamp`, and sets `version_stage_current = version-of-record`. Returns the work message + `doi` + `URL` + `doi_status`. Errors: `409 PROOF_NOT_RETURNED`; `422 CLEARANCE_GATE_FAILED`; `409 DOI_ALREADY_REGISTERED`.
22. **`get_crossmark_record(doi, {fresh=true})`** — verification of the published record: returns `{doi, update_policy, update_to[], content_domain, date_stamp, indexed_at, freshness}` (CrossMark popup semantics: "The system will then use the date_stamp in order to tell whether the reader needs to be alerted to updates or not"). `freshness = "stale"` while the local index is behind the 20-minute deposit-to-index window. Errors: `404 DOI_NOT_FOUND`; `404 NOT_A_CROSSREF_DOI`.
23. **`record_post_publication_update(article_id, {update_type, notice_doi, updates_doi, updated_at, label, note, in_situ, date_stamp})`** — registers an editorial update. Validates `update_type` against the 12 CrossMark types (`400 INVALID_UPDATE_TYPE`; categories outside the 12 must be recorded as an `assertion` note); `in_situ = true` reuses the article DOI and requires `date_stamp` (`422 DATE_STAMP_REQUIRED`); a separate notice requires `notice_doi` (`422 NOTICE_DOI_REQUIRED`); sets article `status = updated`. Returns `update-to` entry + `index_status`.
24. **`get_reference_data(table, {query, limit=50})`** — lookup tables (§6): `update_types`, `rights_statements`, `licenses`, `image_license_models`, `version_stages`, `permission_types_of_use`, `archive_access_conditions`, `rights_holders`, `stm_reuse_limits`. Errors: `400 UNKNOWN_TABLE`.

**Representative source operations deliberately excluded** (redundant or peripheral to the core use cases): Crossref `/funders`, `/prefixes`, `/types`, `/members`, `/works/{doi}/agency`, `/journals` list routes and the whole deposit-admin surface; Crossref `review` (peer-review) fields and `/works/{doi}/agency`; Wellcome `/concepts` (subject vocabulary browsing) and `/works` full detail beyond what `get_archive_image` needs; CCC RightsLink invoicing/payment/refund endpoints and OA-charge collection (`RightsLink for Scientific Communications`, which is about APCs rather than reuse permissions: https://www.copyright.com/solutions-rightslink-scientific-communications/); submission and peer-review systems (Editorial Manager / ScholarOne); ORCID write API; COUNTER/SUSHI usage reporting; thin getters such as `/members/{id}` and `/types/{id}`.

---

# 5. State & Rules

**5.1 Article production state machine**
`accepted → in_copyediting → proof_out → proof_returned → ready_to_publish → published → updated`. Legal transitions are only those performed by tools: `start_production` (accepted→in_copyediting); `register_article_version(stage="proof")` (in_copyediting→proof_out; requires at least one `accepted-manuscript` and one copyedited stage version to exist); `return_corrected_proof` (proof_out→proof_returned; →ready_to_publish when the clearance gate passes); `publish_article` (ready_to_publish→published); `record_post_publication_update` (published→updated). `withdrawn` may be set only after a `withdrawal` update is registered.

**5.2 Version rules**
Exactly one `version-of-record` may exist per article; `stage` values and `-r1/-r2` revision suffixes follow the JAV/JATS4R vocabulary. A `proof` version may not be registered before an `accepted-manuscript` exists, and no version may carry a `received_at` earlier than the article's `received_date`. History is monotonic: `proof-returned` ≥ `proof-out` ≥ `accepted` ≥ `received`, and no event date may precede an earlier event of the same article.

**5.3 Proof-correction deadline (temporal rule 1)**
`proof_correction_deadline = proof_out_at + journal.proof_correction_window_hours` (48–168h; "Most journals provide a specific deadline for proof corrections, typically ranging from 48 hours to one week"). Proofs are expected to be delivered within `journal.proofs_delivered_within_days` (default 14) of `accepted_date`. A return after the deadline sets `is_late_correction = true`, keeps the article in `proof_returned`, and marks the inventory entry `severity: warn`; `download_proof` after the deadline requires `override_reason`.

**5.4 Query reconciliation rule**
`return_corrected_proof` reconciles the article's ledger against the counterparty's queries: every `proof_query` annotation must be `answered` or `closed` unless `acknowledge_open_queries=true`, and the response returns `unanswered_query_count`. Annotations become read-only once the corrected proof is returned; late author annotations are allowed only with `post_return=true` and are recorded as a `proof_returned_at`-after event.

**5.5 Permissions request state machine and response window (temporal rule 2)**
`sent → awaiting_response → granted | denied | partial | no_response → expired`. `response_due = request_date + journal.permissions_response_window_days` (default 14). Reading a request past `response_due` while still `awaiting_response` auto-sets `no_response`. `record_permissions_response` after `response_due` sets `late_response = true` and requires a note. Re-requesting after expiry creates a new request with `resend_of` set; the original is never mutated back to `sent`.

**5.6 Clearance rules (cross-entity)**
An item becomes `cleared` only via `record_rights_clearance`, which requires: (a) a non-empty `credit_line`; (b) `license_uri` **or** `rights_statement_uri`, unless `basis = stm_guidelines`; (c) for `basis ∈ {stm_guidelines, rightslink_license, direct_grant}`, a linked `permissions_request` whose status is `granted` or `partial` and whose `evidence_reference` (order reference number / permission letter) is recorded. `basis = stm_guidelines` additionally requires the rights holder to be an STM signatory and the reuse to be within `stm_reuse_limits`; the clearance records `stm_volume_figure_count`. Items whose `rights_statement_uri ∈ {NoC-CR, NoC-NC, NoC-OKLR, InC-RUU, UND, CNE}` or whose `basis = public_domain` still require the credit line and a `restrictions[]` note. A `denied` response sets the item to `denied` and produces a blocking inventory entry — the item must be removed, replaced, or re-requested.

**5.7 Publication gate (verification rule)**
`publish_article` fails with `422 CLEARANCE_GATE_FAILED` while any reproduced item is `uncleared`, `requested`, or `denied`, and with `409 PROOF_NOT_RETURNED` before the corrected proof exists. The gate never blocks on `not_required` items.

**5.8 Permissions/licence tagging rules (JATS4R)**
`copyright_year` must be a bare four-digit year; `copyright_year` and `copyright_holder` must appear together; `copyright_statement` must contain both verbatim; a canonical Creative Commons URI must be the *only* machine-readable location for the licence and must follow the canonical patterns (`https://creativecommons.org/licenses/<code>/<version>/`, `…/publicdomain/<type>/1.0/`); when multiple `<ali:license_ref>` exist, each needs `@start_date` in `YYYY-MM-DD`; `@end_date` on `<ali:free_to_read>` must be later than `@start_date`; an object with permissions different from the article's must carry its own complete `<permissions>` and must **not** inherit the article-level set (Example 2 in §7.8).

**5.9 CrossMark / post-publication rules**
The journal's `update_policy_doi` is written into every registered record. Only the 12 defined update types are accepted; anything else is recorded as an `assertion`. An in-situ correction reuses the article's own DOI, requires `date_stamp`, and is flagged `in_situ` ("not considered best practice"). A separately published notice gets its own DOI and sets `updates_doi` to the corrected article's DOI. Minor spelling/formatting corrections need no update record at all — they are recorded only as an `article_event`. `index_status` stays `pending` until the documented indexing lag elapses (records: ~20 minutes; summary counts: 24 hours).

**5.10 Two-ledger reconciliation**
Every record carries `origin ∈ {article, counterparty}`. Counterparty records are: `annotation.origin=counterparty` (production editor's proof queries), `permissions_request` (requests raised by the production editor's team), and `permissions_request.response` + `article_event` rows with `origin=counterparty` (rights-holder/archive answers). Article records are: `article_version`, `reproduced_item`, `rights_clearance`, `article_event` (self), and author annotations. `get_article` returns both ledgers and a `reconciliation` block listing unmatched items (counterparty queries with no reply, granted responses with no clearance, clearances with no evidence reference).

---

# 6. Reference Data

### 6.1 `update_types` (12 entries — verbatim CrossMark list)
`addendum`, `clarification`, `correction`, `corrigendum`, `erratum`, `expression_of_concern`, `new_edition`, `new_version`, `partial_retraction`, `removal`, `retraction`, `withdrawal`. Each row: `{code, label, severity, allows_in_situ, is_retraction_family}`. Labels: `Addendum`, `Clarification`, `Correction`, `Corrigendum`, `Erratum`, `Expression of concern`, `New edition`, `New version`, `Partial retraction`, `Removal`, `Retraction`, `Withdrawal`. (Source: https://www.crossref.org/documentation/crossmark/participating-in-crossmark/)

### 6.2 `rights_statements` (12 entries — verbatim names and canonical URIs)
| code | label | uri | category |
|---|---|---|---|
| `InC` | In Copyright | http://rightsstatements.org/vocab/InC/1.0/ | in-copyright |
| `InC-OW-EU` | In Copyright - EU Orphan Work | …/InC-OW-EU/1.0/ | in-copyright |
| `InC-EDU` | In Copyright - Educational Use Permitted | …/InC-EDU/1.0/ | in-copyright |
| `InC-NC` | In Copyright - Non-Commercial Use Permitted | …/InC-NC/1.0/ | in-copyright |
| `InC-RUU` | In Copyright - Rights-holder(s) Unlocatable or Unidentifiable | …/InC-RUU/1.0/ | in-copyright |
| `NoC-CR` | No Copyright - Contractual Restrictions | …/NoC-CR/1.0/ | no-copyright |
| `NoC-NC` | No Copyright - Non-Commercial Use Only | …/NoC-NC/1.0/ | no-copyright |
| `NoC-OKLR` | No Copyright - Other Known Legal Restrictions | …/NoC-OKLR/1.0/ | no-copyright |
| `NoC-US` | No Copyright - United States | …/NoC-US/1.0/ | no-copyright |
| `CNE` | Copyright Not Evaluated | …/CNE/1.0/ | other |
| `UND` | Copyright Undetermined | …/UND/1.0/ | other |
| `NKC` | No Known Copyright | …/NKC/1.0/ | other |
Add per row: `requires_credit_line` (true for all except `CNE`/`UND`), `clearance_permitted` (false for `InC`, `InC-OW-EU`, `InC-RUU`, `NoC-OKLR`, `NoC-CR`, `CNE`, `UND`). (Source: https://rightsstatements.org/vocab/1.0/)

### 6.3 `licenses` (14 entries; canonical URIs per JATS4R)
`cc-by-4.0` https://creativecommons.org/licenses/by/4.0/ · `cc-by-sa-4.0` …/by-sa/4.0/ · `cc-by-nc-4.0` …/by-nc/4.0/ · `cc-by-nc-sa-4.0` · `cc-by-nd-4.0` · `cc-by-nc-nd-4.0` · `cc-by-3.0` https://creativecommons.org/licenses/by/3.0/ · `cc-by-nc-sa-2.0-fr` https://creativecommons.org/licenses/by-nc-sa/2.0/fr/ · `cc0-1.0` https://creativecommons.org/publicdomain/zero/1.0/ · `pdm-1.0` https://creativecommons.org/publicdomain/mark/1.0/ · `all-rights-reserved` (no URI) · `publisher-exclusive-licence` (no URI) · `non-exclusive-licence-to-publish` (no URI) · `crown-copyright` (no URI). Fields: `{code, uri, label, oa, permits_redistribution, requires_attribution, canonical_pattern_ok}`. (Source: https://jats4r.niso.org/permissions/)

### 6.4 `image_license_models` (8 entries)
`royalty-free` (RF), `rights-ready` (RR), `rights-managed` (RM), `rights-managed-exclusive`, `editorial-use-only`, `open-license`, `public-domain`, `all-rights-reserved`. Fields: `{code, label, exclusive, time_limited, territory_limited, notes}`. (Getty Images states three license models — royalty-free, rights-ready, rights-managed: https://www.gettyimages.com/eula)

### 6.5 `version_stages` (8 entries — JAV via JATS4R)
`authors-original`, `submitted-manuscript-under-review`, `accepted-manuscript`, `proof`, `version-of-record`, `corrected-version-of-record`, `enhanced-version-of-record`, `pre-print`. Fields: `{code, label, is_published_stage, revision_suffix_allowed}`. (Source: https://jats4r.niso.org/article-publication-and-history-dates/)

### 6.6 `permission_types_of_use` (12 entries)
`reuse_in_journal`, `reuse_in_book`, `reuse_in_thesis`, `reuse_in_presentation`, `reuse_in_e_product`, `reuse_in_coursepack`, `reuse_in_professional_publication`, `photocopy_academic`, `post_on_intranet`, `post_on_website`, `translate`, `reuse_in_newsletter`. Fields: `{code, label, default_format, requires_fee, typical_validity}`. (Values observed in issued CCC RightsLink licences — "Type of Use: reuse in a thesis/dissertation", "Format", "Circulation", "Number of copies", "Order reference number": Sources: https://oaktrust.library.tamu.edu/server/api/core/bitstreams/a77ed5e1-9da7-4b13-9a5a-9c5bc5e4670e/content ; https://scholarcommons.sc.edu/cgi/viewcontent.cgi?article=1534&context=etd)

### 6.7 `archive_access_conditions` (7 entries)
`open`, `open-with-advisory`, `restricted`, `closed`, `licensed-resources`, `unavailable`, `permission-required`. Fields: `{code, label, permits_reuse, requires_permissions_request}` (`permission-required` ⇒ true). (Source: https://developers.wellcomecollection.org/api/catalogue)

### 6.8 `rights_holders` (16 entries, STM signatories with clearing route and exclusions)
| name | clearing_route | permissions_contact | exclusions (verbatim gist) |
|---|---|---|---|
| AIP Publishing | web_form | publishing.aip.org/…/permissions/ | — |
| American Chemical Society | web_form | pubs.acs.org/copyright | — |
| American Mathematical Society | rightslink | reprint-permission@ams.org | Notices of the AMS excluded |
| American Physical Society | web_form | librarians.aps.org/permissionscopy.html | — |
| American Society of Civil Engineers | email_permission | permissions@asce.org | — |
| BMJ | rightslink | bmj.permissions@bmj.com | Infographics excluded; journal-article reuse only |
| Cambridge University Press | web_form | cambridge.org/…/permissions-requests/ | — |
| CABI | plsclear | permissions@cabi.org | — |
| De Gruyter Brill | ccc_marketplace | rights@degruyter.com | Brill and Birkhäuser imprints excluded |
| Elsevier | email_permission | elsevier.com/permissions | Anatomical charts ("Netter") need express permission |
| Emerald Group Publishing | rightslink | contracts@emerald.com | — |
| John Wiley & Sons | rightslink | permissions@wiley.com | For Dummies; measures/scales/tests; Tortora charts; named titles |
| Springer Nature | web_form | springernature.com/…/rights-permissions | Scientific American excluded |
| Taylor & Francis (Journals) | email_permission | JournalPermissions@tandf.co.uk | — |
| Thieme Publishing Group | email_permission | permissions@thieme.de | Numerous illustrations incl. all anatomical illustrations removed |
| Wolters Kluwer (LWW) | web_form | lww.com/pages/journals.aspx | Medknow Publications excluded |
Fields: `{name, member:true, clearing_route, permissions_contact, notification_required, exclusions[], reuse_in_journal_only, stm_signatory}`. **Seeding note:** `notification_required` must be copied from the two notification columns of the STM signatory table (the source page renders them as a flattened √ column); verify per publisher before shipping. (Source: https://stm-assoc.org/what-we-do/core-services/ip-copyright/permissions/permissions-guidelines/)

### 6.9 `stm_reuse_limits` (4 entries)
`{scope:"journal_article", max_figures_including_tables:3}`, `{scope:"book_or_chapter", max_figures:5}`, `{scope:"annual_journal_volume", max_figures_tables_images:6}`, `{scope:"text", max_words:400}`. "The arrangement is voluntary and reciprocal"; it applies "only to specified types and amounts of content", some publishers "require notification before reuse", and "individual Signatories may exclude particular publications or content". (Sources: https://stm-assoc.org/…/permissions-guidelines/ ; https://www.elsevier.support/elsevier/answer/what-is-the-stm-guideline ; https://www.emeraldgrouppublishing.com/publish-with-us/author-policies/publishing-permissions)

---

# 7. Response Examples

### 7.1 `GET /v1/articles/JPRT-2026-000123?include=versions,items,queries,requests,clearances,events`
Envelope modelled on the Crossref API envelope (`status` / `message-type` / `message-version` / `message`).
```json
{
  "status": "ok",
  "message-type": "article",
  "message-version": "1.0.0",
  "message": {
    "id": "JPRT-2026-000123",
    "journal_id": "1549-7712",
    "manuscript_number": "JBI-2026-0455",
    "title": "Retinal microvascular change after prolonged hypobaric exposure",
    "article_type": "research-article",
    "corresponding_author": {
      "family": "Okafor", "given": "Adaeze",
      "email": "a.okafor@example.ac.uk", "orcid": "https://orcid.org/0000-0002-1825-0097"
    },
    "received_date": "2026-02-11",
    "accepted_date": "2026-06-30",
    "doi": null,
    "doi_status": "none",
    "status": "proof_out",
    "version_stage_current": "proof",
    "copyright_holder": "The Author(s)",
    "copyright_year": 2026,
    "copyright_statement": "© 2026 The Author(s)",
    "license_uri": "https://creativecommons.org/licenses/by/4.0/",
    "ali_free_to_read": true,
    "proof_out_at": "2026-07-10T09:15:00Z",
    "proof_correction_deadline": "2026-07-17T09:15:00Z",
    "proof_returned_at": null,
    "is_late_correction": false,
    "date_stamp": null,
    "production_editor": {"name": "R. Miller", "organisation": "Prepress Projects", "email": "rmiller@example-prepress.com"},
    "versions": [
      {"id": "V-0001", "stage": "accepted-manuscript", "revision": 0, "file_name": "JBI-2026-0455_AM.docx",
       "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
       "byte_size": 1843200, "checksum_sha256": "9f2c…", "origin": "article", "received_at": "2026-06-30T11:02:00Z"},
      {"id": "V-0002", "stage": "proof", "revision": 0, "file_name": "JBI-2026-0455_proof.pdf",
       "content_type": "application/pdf", "byte_size": 2411724, "page_count": 11, "checksum_sha256": "4b71…",
       "produced_by": "Prepress Projects", "origin": "counterparty", "received_at": "2026-07-10T09:15:00Z",
       "is_returned": false, "returned_at": null}
    ],
    "items": [
      {"id": "RI-001", "item_type": "fig", "label": "Fig. 1", "portion": "Figure 1, upper panel",
       "source_type": "prior_publication",
       "source_work": {"title": "Age-related capillary loss in the human retina", "doi": "10.1000/j.retina.2007.11.004", "publication": "Journal of Retinal Biology", "publisher": "Thieme Medical Publishers", "year": 2007, "volume": 45, "pages": "1120-1131"},
       "rights_holder": "Thieme Publishing Group", "rights_holder_id": "Thieme Publishing Group",
       "credit_line": "Figure 1, upper panel, is reproduced from Hughes and Sperandio, 2007 with permission.",
       "rights_statement_uri": null, "license_uri": null, "license_model": "rights-managed",
       "permission_required": true, "clearance_status": "requested", "clearance_id": null},
      {"id": "RI-002", "item_type": "fig", "label": "Fig. 2", "source_type": "archive",
       "source_archive_image_id": "wcc-9f8v3k2p", "rights_holder": "Wellcome Collection",
       "credit_line": "Wellcome Collection. Attribution 4.0 International (CC BY 4.0)",
       "license_uri": "https://creativecommons.org/licenses/by/4.0/", "license_model": "open-license",
       "permission_required": false, "clearance_status": "not_required", "clearance_id": null}
    ],
    "queries": [
      {"id": "urn:uuid:1d3e1b9e-2b0e-4d0d-9a5f-2f1a3c9b7a11", "kind": "proof_query", "origin": "counterparty",
       "number": "AQ1", "version_id": "V-0002", "page": "3", "motivation": "questioning",
       "target": {"source": "proof.pdf#page=3",
                  "selector": [{"type": "TextQuoteSelector", "prefix": "was measured using", "exact": "0.5 mm Hg s", "suffix": "of perfusion pressure"}],
                  "meta": {"headings": [{"level": 1, "txt": "Methods"}], "page": "3"}},
       "body": {"type": "TextualBody", "value": "AQ1: Please confirm the unit and whether a standard deviation should be given.", "format": "text/plain", "color": "yellow", "highlight": "solid", "language": "en"},
       "creator": {"id": "https://example.org/agents/rmiller", "type": "Person", "name": "R. Miller"},
       "created": "2026-07-10T09:18:22Z", "modified": "2026-07-10T09:18:22Z", "status": "open",
       "response_due_at": "2026-07-17T09:15:00Z", "resolution": null}
    ],
    "requests": [
      {"id": "PR-0007", "item_id": "RI-001", "request_date": "2026-07-02",
       "requestor": {"name": "R. Miller", "role": "production_editor", "organisation": "Prepress Projects"},
       "rights_holder": "Thieme Publishing Group", "clearing_route": "email_permission",
       "source_publication": {"title": "Journal of Retinal Biology", "publication_type": "journal", "isbn_issn": "1745-5500", "year": 2007, "publisher": "Thieme Medical Publishers"},
       "portion": "Figure 1 (upper panel)", "type_of_use": "reuse_in_journal", "format": "print_and_electronic",
       "number_of_copies": 1, "territory": "World", "language": "all languages", "duration": "life of the edition",
       "response_due": "2026-07-16", "status": "awaiting_response", "order_reference_number": null,
       "fee_amount": 0, "currency": "USD", "response": null}
    ],
    "clearances": [],
    "events": [
      {"id": "EV-0001", "date_type": "accepted", "iso_8601_date": "2026-06-30", "origin": "article", "event_desc": "Accepted after minor revision"},
      {"id": "EV-0002", "date_type": "proof-out", "iso_8601_date": "2026-07-10", "origin": "counterparty", "event_desc": "Proof and 6 author queries issued to corresponding author"}
    ],
    "reconciliation": {
      "unanswered_queries": 1,
      "granted_responses_without_clearance": 0,
      "clearances_without_evidence": 0
    }
  }
}
```

### 7.2 `publish_article` — registered work record (Crossref `/works/{doi}` message shape)
Wrapper and field set verbatim from the Crossref REST API format documentation; `update-to`, `update-policy`, `assertion`, `content-domain`, `license`, `issn-type` are the CrossMark-relevant fields.
```json
{
  "status": "ok",
  "message-type": "work",
  "message-version": "1.0.0",
  "message": {
    "publisher": "Example Science Press",
    "title": ["Retinal microvascular change after prolonged hypobaric exposure"],
    "container-title": ["Journal of Biomedical Investigation"],
    "short-container-title": ["J. Biomed. Investig."],
    "DOI": "10.5555/jbi.2026.0455",
    "URL": "https://doi.org/10.5555/jbi.2026.0455",
    "source": "Crossref",
    "prefix": "10.5555",
    "member": "1234",
    "type": "journal-article",
    "created": {"date-parts": [[2026, 7, 24]], "timestamp": 1789000000000, "date-time": "2026-07-24T10:04:00Z"},
    "deposited": {"date-parts": [[2026, 7, 24]], "timestamp": 1789000000000, "date-time": "2026-07-24T10:04:00Z"},
    "indexed": {"date-parts": [[2026, 7, 24]], "timestamp": 1789001200000, "date-time": "2026-07-24T10:24:00Z"},
    "issued": {"date-parts": [[2026, 7, 24]]},
    "published-online": {"date-parts": [[2026, 7, 24]]},
    "accepted": {"date-parts": [[2026, 6, 30]]},
    "volume": "14", "issue": "3", "page": "221-232", "article-number": null,
    "ISSN": ["1549-7712"],
    "issn-type": [{"value": "1549-7712", "type": "pissn"}, {"value": "1745-5500", "type": "eissn"}],
    "license": [
      {"content-version": "vor", "delay-in-days": 0, "start": {"date-parts": [[2026, 7, 24]]},
       "URL": "https://creativecommons.org/licenses/by/4.0/"}
    ],
    "update-policy": "https://doi.org/10.5555/jbi.updates-policy",
    "content-domain": {"domain": ["www.example-journal.org"], "crossmark-restriction": false},
    "assertion": [
      {"name": "peer-review-method", "value": "single-blind", "label": "Peer review", "order": 1,
       "group": {"name": "publication-record", "label": "Publication record"}}
    ],
    "author": [
      {"family": "Okafor", "given": "Adaeze", "ORCID": "https://orcid.org/0000-0002-1825-0097",
       "authenticated-orcid": false, "affiliation": [{"name": "Example University"}]}
    ],
    "reference-count": 41, "is-referenced-by-count": 0,
    "doi_status": "registered"
  }
}
```
Agency check (**verbatim** from https://github.com/Crossref/rest-api-doc):
```json
{ "status": "ok", "message-type": "work-agency", "message-version": "1.0.0",
  "message": { "DOI": "10.1037/0003-066x.59.1.29", "agency": { "id": "crossref", "label": "Crossref" } } }
```

### 7.3 `download_proof` receipt
```json
{
  "status": "ok", "message-type": "proof-bundle", "message-version": "1.0.0",
  "message": {
    "version_id": "V-0002", "article_id": "JPRT-2026-000123",
    "download_url": "https://files.journalproduction.example/v1/proofs/V-0002?token=eyJhbGciOi…",
    "download_url_expires_at": "2026-07-10T10:15:00Z",
    "content_type": "application/pdf", "page_count": 11, "checksum_sha256": "4b71e0c1f2…",
    "proof_bundle_token": "pb_8f31c2e0a9",
    "correction_deadline": "2026-07-17T09:15:00Z",
    "hours_to_deadline": 166,
    "open_query_count": 6,
    "queries": [{"number": "AQ1", "page": "3", "motivation": "questioning"},
                {"number": "AQ2", "page": "4", "motivation": "questioning"}]
  }
}
```

### 7.4 `return_corrected_proof` receipt
```json
{
  "status": "ok", "message-type": "proof-return", "message-version": "1.0.0",
  "message": {
    "article_id": "JPRT-2026-000123", "version_id": "V-0002",
    "returned_at": "2026-07-14T08:40:11Z",
    "correction_deadline": "2026-07-17T09:15:00Z",
    "is_late_correction": false,
    "corrections_supplied": 9, "no_corrections_confirmed": false,
    "unanswered_query_count": 0, "acknowledged_open_queries": false,
    "annotation_ids": ["urn:uuid:3c1a…", "urn:uuid:77be…"],
    "article_status": "proof_returned",
    "clearance_gate": {"all_cleared": false, "blocking_count": 1, "blockers": ["RI-001"]}
  }
}
```

### 7.5 Annotations — counterparty query and author reply (W3C/Readium JSON)
Core annotation structure verbatim from the Readium profile of the W3C Web Annotation Data Model:
```json
{"@context": "http://www.w3.org/ns/anno.jsonld", "id": "urn:uuid:123-123-123-123", "type": "Annotation",
 "created": "2023-10-14T15:13:28Z", "modified": "2024-01-29T09:00:00Z", "target": {}, "body": {}}
```
Author reply (`POST /v1/annotations` via `answer_proof_query`), selector sample verbatim from the Readium spec:
```json
{
  "status": "ok", "message-type": "annotation", "message-version": "1.0.0",
  "message": {
    "@context": "http://www.w3.org/ns/anno.jsonld",
    "id": "urn:uuid:4f0c9a51-8c4a-4f0e-9d2e-8b1f2a6c7d90",
    "type": "Annotation",
    "motivation": "replying",
    "created": "2026-07-14T08:31:02Z",
    "creator": {"id": "https://orcid.org/0000-0002-1825-0097", "type": "Person", "name": "Adaeze Okafor"},
    "target": {
      "source": "proof.pdf#page=3",
      "selector": [
        {"type": "CssSelector", "value": "#aqu1 > p:nth-child(2)",
         "refinedBy": {"type": "TextPositionSelector", "start": 4, "end": 19}},
        {"type": "ProgressionSelector", "value": 0.534234255}
      ],
      "meta": {"headings": [{"level": 1, "txt": "Methods"}], "page": "3"}
    },
    "body": {"type": "TextualBody", "value": "Correct as set; SD ± 0.12 mm Hg s. Please keep the unit in lower case.",
             "tags": ["correction"], "color": "blue", "language": "en", "textDirection": "ltr"}
  }
}
```
Annotation set export (media type `application/rd-annotations+json`) — see `/v1/annotations/export`:
```json
{"@context": "http://www.w3.org/ns/anno.jsonld", "id": "urn:uuid:9a1b-…", "type": "AnnotationSet",
 "generator": "https://example.org/jprt/releases/tag/v1.0.0",
 "generated": "2026-07-14T08:45:00Z",
 "title": "JPRT-2026-000123 author proof corrections",
 "about": {"dc:identifier": ["JBI-2026-0455"], "dc:title": "Retinal microvascular change after prolonged hypobaric exposure",
           "dc:format": "application/pdf", "dc:publisher": "Example Science Press", "dc:date": "2026"},
 "items": [{"@context": "http://www.w3.org/ns/anno.jsonld", "id": "urn:uuid:234-234-234-234",
            "type": "Annotation", "target": {"source": "proof.pdf#page=5",
            "meta": {"headings": [{"level": 2, "txt": "Results"}], "page": "5"}},
            "body": {"type": "TextualBody", "value": "Delete the duplicated sentence.", "tags": ["query-closed"]}}]}
```

### 7.6 `search_archive_images` and `get_archive_image` (Wellcome `ResultList` / `Image` shapes)
```json
{
  "status": "ok", "message-type": "archive-image-list", "message-version": "1.0.0",
  "message": {
    "type": "ResultList", "pageSize": 10, "totalPages": 3, "totalResults": 27,
    "results": [
      {"id": "wcc-9f8v3k2p", "type": "Image",
       "thumbnail": {"locationType": {"id": "iiif", "label": "IIIF Image API", "type": "LocationType"},
                     "url": "https://iiif.wellcomecollection.org/image/V0001234/info.json",
                     "credit": "Wellcome Collection. Attribution 4.0 International (CC BY 4.0)",
                     "linkText": "Wellcome Collection",
                     "license": {"id": "cc-by", "label": "Attribution 4.0 International (CC BY 4.0)",
                                 "url": "https://creativecommons.org/licenses/by/4.0/", "type": "License"},
                     "accessConditions": [{"method": {"id": "open-shelves", "label": "Open shelves", "type": "AccessMethod"},
                                           "status": {"id": "open", "label": "Open", "type": "AccessStatus"},
                                           "terms": null, "note": null, "type": "AccessCondition"}],
                     "type": "DigitalLocation"},
       "locations": [{"locationType": {"id": "iiif-image", "label": "IIIF Image API", "type": "LocationType"},
                      "url": "https://iiif.wellcomecollection.org/image/V0001234/full/full/0/default.jpg",
                      "credit": "Wellcome Collection. Attribution 4.0 International (CC BY 4.0)",
                      "license": {"id": "cc-by", "label": "Attribution 4.0 International (CC BY 4.0)",
                                  "url": "https://creativecommons.org/licenses/by/4.0/", "type": "License"},
                      "accessConditions": [{"method": {"id": "view-online", "label": "View online", "type": "AccessMethod"},
                                            "status": {"id": "online", "label": "Online", "type": "AccessStatus"},
                                            "terms": null, "note": null, "type": "AccessCondition"}],
                      "type": "DigitalLocation"}],
       "aspectRatio": 1.4, "averageColor": "#a6875f",
       "source": {"id": "abc1234", "title": "Photograph of a retinal dissection",
                  "contributors": [{"agent": {"id": "pp1", "label": "Wellcome", "type": "Agent"}, "roles": [{"label": "Author", "type": "Role"}], "primary": true, "type": "Contributor"}],
                  "languages": [{"id": "eng", "label": "English", "type": "Language"}], "type": "Work"}},
      {"id": "wcc-permreq-1183", "type": "Image",
       "thumbnail": {"license": {"id": "inc", "label": "In Copyright", "url": "http://rightsstatements.org/vocab/InC/1.0/", "type": "License"},
                     "credit": "© 1968 Estate of the artist. Reproduced with permission.",
                     "accessConditions": [{"method": {"id": "manual-request", "label": "Manual request", "type": "AccessMethod"},
                                           "status": {"id": "permission-required", "label": "Permission required", "type": "AccessStatus"},
                                           "terms": "High-resolution reproduction requires a signed licence.",
                                           "note": "Contact rights holder", "type": "AccessCondition"}],
                     "type": "DigitalLocation"}}
    ],
    "nextPage": "https://api.journalproduction.example/v1/archive-images?page=2",
    "aggregations": {
      "license": {"buckets": [
        {"data": {"id": "cc-by", "label": "Attribution 4.0 International (CC BY 4.0)"}, "count": 19, "type": "AggregationBucket"},
        {"data": {"id": "inc", "label": "In Copyright"}, "count": 8, "type": "AggregationBucket"}], "type": "Aggregation"}
    }
  }
}
```
(Shapes taken from the Wellcome Collection Catalogue API OpenAPI samples for `/images` and `/images/{id}`, media type `application/json`; `license`, `credit` and `accessConditions[].status` are the fields this environment consumes.)

### 7.7 Dated inventory — `list_permissions_requests?status=awaiting_response`
```json
{
  "status": "ok", "message-type": "permission-request-list", "message-version": "1.0.0",
  "message": {
    "total-results": 2,
    "items": [
      {"id": "PR-0007", "kind": "permissions_response", "article_id": "JPRT-2026-000123", "item_id": "RI-001",
       "counterparty": "Thieme Publishing Group", "clearing_route": "email_permission",
       "type_of_use": "reuse_in_journal", "portion": "Figure 1 (upper panel)",
       "request_date": "2026-07-02", "response_due": "2026-07-16",
       "days_remaining": -2, "is_overdue": true, "severity": "blocking", "blocking": true,
       "status": "awaiting_response"},
      {"id": "PR-0009", "kind": "permissions_response", "article_id": "JPRT-2026-000123", "item_id": "RI-004",
       "counterparty": "Springer Nature", "clearing_route": "web_form",
       "type_of_use": "reuse_in_book", "portion": "Table 2",
       "request_date": "2026-07-08", "response_due": "2026-07-22",
       "days_remaining": 4, "is_overdue": false, "severity": "warn", "blocking": true,
       "status": "awaiting_response"}
    ]
  }
}
```

### 7.8 Rights records — request response and clearance (RightsLink field vocabulary) + `check_clearance_gate`
```json
{
  "status": "ok", "message-type": "permission-response", "message-version": "1.0.0",
  "message": {
    "request_id": "PR-0007", "status": "granted", "late_response": false, "resolved_at": "2026-07-15T13:22:00Z",
    "response": {
      "responded_at": "2026-07-15T13:22:00Z", "decision": "granted",
      "granted_terms": {"territory": "World", "format": "print_and_electronic",
                        "language": "English", "duration": "life of the edition",
                        "number_of_copies": 1, "circulation": "unlimited"},
      "exclusions": ["no advertising or promotional use", "credit line required"],
      "credit_line_required": true
    },
    "order_reference_number": "600123456", "fee_amount": 0.00, "currency": "USD"
  }
}
```
```json
{
  "status": "ok", "message-type": "rights-clearance", "message-version": "1.0.0",
  "message": {
    "id": "RC-0004", "item_id": "RI-001", "article_id": "JPRT-2026-000123",
    "basis": "direct_grant", "permissions_request_id": "PR-0007",
    "rights_holder": "Thieme Publishing Group", "license_model": "rights-managed",
    "license_uri": null, "rights_statement_uri": "http://rightsstatements.org/vocab/InC/1.0/",
    "granted_at": "2026-07-15", "territory": "World", "duration": "life of the edition",
    "credit_line": "Figure 1, upper panel, is reproduced from Hughes and Sperandio, 2007, with permission from Thieme Medical Publishers.",
    "evidence_reference": "600123456",
    "restrictions": ["no advertising or promotional use"],
    "fee_amount": 0.00, "currency": "USD", "cleared_by": "production.rights@example-journal.org",
    "gate": {"all_cleared": true, "blocking_count": 0, "cleared_count": 3, "not_required_count": 1}
  }
}
```
JATS `<permissions>` written for the cleared item (markup verbatim from the JATS4R permissions recommendation, Example 2):
```xml
<fig id="fig1">
  <label>Fig. 1</label>
  <caption>…</caption>
  <graphic xlink:href="images/fig1"/>
  <!--Here, this particular image is published under a copyright that is different from the one that applies to the article as a whole (and is, in fact, all rights reserved).-->
  <permissions>
    <copyright-statement>The National Portrait Gallery, London. All rights reserved</copyright-statement>
    <copyright-year>2013</copyright-year>
    <!-- Note: no license element here: all rights reserved. -->
  </permissions>
</fig>
```

### 7.9 `record_post_publication_update` and `get_crossmark_record`
```json
{
  "status": "ok", "message-type": "post-publication-update", "message-version": "1.0.0",
  "message": {
    "id": "PU-001", "article_id": "JPRT-2026-000123",
    "update_type": "correction", "label": "Correction",
    "notice_doi": "10.5555/jbi.2026.0455.c1", "updates_doi": "10.5555/jbi.2026.0455",
    "updated_at": "2026-09-02", "in_situ": false, "date_stamp": null,
    "note": "Table 3 footnote corrected; unit changed from mm Hg s to mm Hg·s.",
    "index_status": "pending",
    "update_to": [{"updated": {"date-parts": [[2026, 9, 2]]}, "DOI": "10.5555/jbi.2026.0455", "type": "correction", "label": "Correction"}]
  }
}
```
```json
{
  "status": "ok", "message-type": "crossmark-record", "message-version": "1.0.0",
  "message": {
    "doi": "10.5555/jbi.2026.0455", "date_stamp": "2026-07-24",
    "update_policy": "https://doi.org/10.5555/jbi.updates-policy",
    "update_to": [],
    "updates": [{"DOI": "10.5555/jbi.2026.0455.c1", "type": "correction", "label": "Correction",
                 "updated": {"date-parts": [[2026, 9, 2]]}}],
    "content_domain": {"domain": ["www.example-journal.org"], "crossmark_restriction": false},
    "indexed_at": "2026-09-02T10:24:00Z", "freshness": "indexed"
  }
}
```

### 7.10 `get_reference_data("update_types")` / `("rights_statements")` (truncated rows)
```json
{
  "status": "ok", "message-type": "reference-data", "message-version": "1.0.0",
  "message": {
    "table": "update_types", "total-results": 12,
    "items": [
      {"code": "addendum", "label": "Addendum", "severity": "info", "allows_in_situ": true, "is_retraction_family": false},
      {"code": "correction", "label": "Correction", "severity": "warn", "allows_in_situ": true, "is_retraction_family": false},
      {"code": "expression_of_concern", "label": "Expression of concern", "severity": "high", "allows_in_situ": false, "is_retraction_family": false},
      {"code": "corrigendum", "label": "Corrigendum", "severity": "warn", "allows_in_situ": true, "is_retraction_family": false},
      {"code": "partial_retraction", "label": "Partial retraction", "severity": "high", "allows_in_situ": false, "is_retraction_family": true},
      {"code": "retraction", "label": "Retraction", "severity": "critical", "allows_in_situ": false, "is_retraction_family": true},
      {"code": "withdrawal", "label": "Withdrawal", "severity": "critical", "allows_in_situ": false, "is_retraction_family": true}
    ]
  }
}
```
```json
{
  "status": "ok", "message-type": "reference-data", "message-version": "1.0.0",
  "message": {
    "table": "rights_statements", "total-results": 12,
    "items": [
      {"code": "InC", "label": "In Copyright", "uri": "http://rightsstatements.org/vocab/InC/1.0/",
       "category": "in-copyright", "requires_credit_line": true, "clearance_permitted": false},
      {"code": "InC-EDU", "label": "In Copyright - Educational Use Permitted", "uri": "http://rightsstatements.org/vocab/InC-EDU/1.0/",
       "category": "in-copyright", "requires_credit_line": true, "clearance_permitted": true},
      {"code": "NoC-US", "label": "No Copyright - United States", "uri": "http://rightsstatements.org/vocab/NoC-US/1.0/",
       "category": "no-copyright", "requires_credit_line": true, "clearance_permitted": true},
      {"code": "NKC", "label": "No Known Copyright", "uri": "http://rightsstatements.org/vocab/NKC/1.0/",
       "category": "other", "requires_credit_line": true, "clearance_permitted": true}
    ]
  }
}
```

---

## Source index (authoritative references used)
- JATS4R **Permissions** recommendation v2.0, NISO RP: https://jats4r.niso.org/permissions/ (`<permissions>`, `<copyright-year>`, `<copyright-holder>`, `<license>`, `<ali:license_ref>`, `<ali:free_to_read>`, item-type table)
- JATS4R **Article publication and history dates**: https://jats4r.niso.org/article-publication-and-history-dates/ (JAV stage vocabulary, `<history>`, `<event>`, `<self-uri @content-type>`, `@date-type`, `@iso-8601-date`)
- Crossref **REST API** documentation: https://github.com/Crossref/rest-api-doc (envelope, `message-type`, polite pool, `X-Rate-Limit-*`, filters incl. `updates`, `is-update`, `has-update-policy`, `license.url`, `from-accepted-date`, resource routes)
- Crossref **Metadata API JSON Format**: https://github.com/CrossRef/rest-api-doc/blob/master/api_format.md (Work, License, Update, Assertion, Content Domain, ISSN with Type, Partial Date, Contributor)
- Crossref **Crossmark — Participating in Crossmark**: https://www.crossref.org/documentation/crossmark/participating-in-crossmark/ (12 update types, update-policy DOI, `date_stamp`, in-situ corrections, assertion for other categories, indexing lag)
- Elsevier **Proofing and publication**: https://www.elsevier.com/publishing/publish-in-a-journal/proofing-and-publication (proof timeline, 48h–1 week correction deadline, delivery methods, missing-deadline consequences)
- Wellcome Collection **Catalogue API v2**: https://developers.wellcomecollection.org/api/catalogue (`/images`, `/images/{id}`, `/works` — `license`, `credit`, `accessConditions.method/status`, `ResultList`, `aggregations`)
- **RightsStatements.org** vocab 1.0 (12 statements + URIs): https://rightsstatements.org/vocab/1.0/
- **STM Permissions Guidelines** signatory table, reciprocity, notification and exclusion rules: https://stm-assoc.org/what-we-do/core-services/ip-copyright/permissions/permissions-guidelines/
- STM reuse thresholds (restatements): https://www.elsevier.support/elsevier/answer/what-is-the-stm-guideline ; https://www.emeraldgrouppublishing.com/publish-with-us/author-policies/publishing-permissions
- CCC **RightsLink** licence field vocabulary (Type of Use, Format, Circulation, Number of copies, Order reference number, Requestor Type): https://oaktrust.library.tamu.edu/server/api/core/bitstreams/a77ed5e1-9da7-4b13-9a5a-9c5bc5e4670e/content ; https://scholarcommons.sc.edu/cgi/viewcontent.cgi?article=1534&context=etd
- CCC **RightsLink for Scientific Communications** (scope contrast: APCs/OA agreements, not reuse permissions): https://www.copyright.com/solutions-rightslink-scientific-communications/
- W3C **Web Annotation Data Model** (motivation, selectors, TextualBody): https://www.w3.org/TR/annotation-model/ ; JSON profile and verbatim samples: https://github.com/readium/annotations
- Getty Images licence models (RF / RR / RM): https://www.gettyimages.com/eula