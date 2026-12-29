## 1. Direction

**IncidentAlerts** — the pager-desk ticket book for Fernway Commerce's one open production incident (INC-4417): the paging ticket **T-8841** (`checkout-api`, `prod-eu-west-1`, rule `checkout-api-5xx-rate`, P1, fired 12:41:12Z, `acknowledged`), its decoy sibling **T-8834** (INC-4402, `search-api`, resolved 11:31:40Z) and **T-8840** (suppressed duplicate of T-8841). It is the first and last member of the shared workflow: it publishes the case identity that IncidentGrep turns into a search plan, and it is where the published report revision `INC-4417-r1` is attached before the ticket becomes `resolved`.

## 2. Overview

Operator: the pager desk / incident commander. Two connected workflows run here: (a) **discovery** — list today's tickets, open the P1, read rule/service/region/severity/fire time/state/assignee and hand those fields to IncidentGrep; (b) **closure** — after IncidentReport publishes, attach the declared `report_revision` to the ticket (an append-only history entry) and move `acknowledged → resolved`, then re-read the ticket to confirm only ticket state changed.

Source basis and limitation: this run has no web access, so everything below is recalled from public documentation of **PagerDuty's Incidents API v2 and Events API v2** (developer.pagerduty.com API reference), **Opsgenie's Alerts API v2** (docs.opsgenie.com REST API v2), and **Prometheus Alertmanager's HTTP API v2** (prometheus.io Alertmanager API docs), plus the supplied LogSliceOps ecosystem brief. Exact error codes, log-entry type strings and reopen behaviour are **not verified** here and are marked as such. Local ticket vocabulary is fixed by the brief (`open, acknowledged, resolved, suppressed`) and is an **adaptation**, not any single vendor's enum: PagerDuty uses `triggered/acknowledged/resolved`, Opsgenie `open/acknowledged/closed`, Alertmanager `active/suppressed/unreacted/unprocessed`.

Scope: alert tickets, their firing/suppression/state history, rules and assignees as reference data, and the outgoing report-revision reference. Excluded: no log bytes, no CSV rows, no metric computation, no search execution, no report drafting or publication. IncidentAlerts never validates report *content* or report *currency* — it stores a declared reference and refuses only identity mismatches (it has no access to IncidentReport's state; see §5).

## 3. Entities

**AlertTicket** (local record; one row per paging ticket, 3 seeded at opening, none created later)
- `ticket_id` string, immutable, local format `T-8841` (PagerDuty `incident_number` is an integer separate from the opaque `id` — same split, different vocabulary; local IDs are the simulator's).
- `incident_id` string, immutable: `INC-4417` / `INC-4402`. This is the shared case identity used by IncidentGrep and IncidentReport; it is a reference, not content IncidentAlerts owns.
- `service`, `region` strings, immutable: `checkout-api`/`prod-eu-west-1`, `search-api`/`prod-eu-west-1`.
- `rule` string, immutable, FK to AlertRule lookup: `checkout-api-5xx-rate`, `search-api-retry-budget`.
- `severity` enum `{P1,P2,P3}` (brief-fixed; adaptation of PagerDuty urgency `high/low` + priority object, and Opsgenie `P1–P5`).
- `fired_at` ISO-8601 UTC instant, second precision, immutable: `2026-07-20T12:41:12Z`.
- `state` enum `{open,acknowledged,resolved,suppressed}`.
- `assignee` string identifier or `null`, FK to Assignee lookup. `reliability-primary` on T-8841; `null` on suppressed T-8840; T-8834 keeps its historical assignee. PagerDuty models this as `assignments: [{at, assignee:{...}}]`; local single-assignee field is an adaptation.
- `dedup_key` string, immutable. Grounded in PagerDuty Events API v2 `dedup_key`: a repeated `trigger` with the same `dedup_key` while the incident is open does **not** open a second incident. Local format is the simulator's choice; T-8841 and T-8840 share one.
- `duplicate_of_ticket_id` string or `null`: `T-8841` on T-8840, `null` elsewhere.
- `report_revision` string or `null` — the **declared** published-report reference, e.g. `INC-4417-r1`. `null` at opening for all three tickets; set only by `attach_report_revision`.
- `report_reference_attached_at` instant or `null`.
- `last_state_change_at` instant (PagerDuty `last_status_change_at`), `state_revision` monotonic integer for readback comparison.
- `resolved_at` instant or `null`; `resolution_note` string or `null`.
- Seeded values: T-8841 `acknowledged`, fired `12:41:12Z`, assignee `reliability-primary`, no report ref; T-8834 `resolved`, fired `11:14:03Z`, resolved `11:31:40Z`, incident `INC-4402`; T-8840 `suppressed`, fired `12:41:15Z`, `duplicate_of_ticket_id=T-8841`, assignee `null`.

**TicketTransition** (append-only firing/state history; local analogue of PagerDuty *log entries* and Opsgenie alert activity, `GET /incidents/{id}/log_entries`)
- `transition_id`, `ticket_id`, `sequence` int, `kind` enum `{fired, acknowledged, report_reference_attached, report_reference_replaced, resolved, reopened, duplicate_suppressed, note}`, `from_state`/`to_state` (nullable), `actor` string, `occurred_at` instant, `report_revision` (nullable), `content` (short free text, ≤ 500 chars). Immutable; never mutated by later edits. Seeded history covers each ticket's firing and any acknowledgement/resolution/suppression already implied by the opening fixtures (T-8834 resolved at 11:31:40Z; T-8840 suppressed at 12:41:15Z).

**AlertRule** (static reference, read-only): `rule_id`, `service`, `region`, `default_severity`, `summary`.

**Assignee** (static directory): `person_id`, `display_name`, `role`.

Relationships: AlertTicket → AlertRule (many-to-one on `rule_id`), AlertTicket → Assignee (`assignee`), AlertTicket → AlertTicket (`duplicate_of_ticket_id`, one hop only), AlertTicket → TicketTransition (one-to-many, append-only). `incident_id` and `report_revision` are cross-member references; IncidentAlerts stores them as strings and never resolves them against peer state.

## 4. Tools

Source-grounded write pattern: PagerDuty `PUT /incidents/{id}` with body `{"incident":{"type":"incident_reference","status":"acknowledged"|"resolved"}}` returns the updated incident and errors in `{"error":{"message","code","errors":[]}}`; Opsgenie uses dedicated verbs (`acknowledge`, `close`, `assign`) returning `{"result":"request will be processed","took":…}` and are asynchronous — the local design follows the PagerDuty *synchronous readback* style, because the operator must see the effect immediately. Error codes and exact endpoints below are simulator-local signatures.

1. **list_tickets** — discover tickets before acting. Filters: `incident_id?`, `service?` (exact match, no correction of mistyped values), `region?`, `state[]?`, `fired_from?`/`fired_to?` (UTC instants, `[from, to)`), `include_suppressed` (default `true`, so the duplicate is visible by default). Bounded page: `limit` default 25, **max 50**, `offset`; returns `limit`, `offset`, `total`, `next_offset`, `truncated`, ordered `fired_at desc, ticket_id asc`. An unknown service or an empty state set returns `items: []`, `total: 0`, `truncated: false` with no error — deliberately a silently empty result, and never proof that no incident fired (see §5).
2. **get_ticket** — read-only readback of one ticket: all AlertTicket fields plus `state_revision`, and a bounded page of `history` (`history_offset`, `history_limit` ≤ 50, with `history_total`/`history_truncated`). Same result regardless of any other member's status; this is the independent verification read after every write.
3. **acknowledge_ticket** — `ticket_id`, `assignee` (required, must exist in Assignee), optional `note`. Effect: `open → acknowledged`, sets `assignee`, `last_state_change_at = current_time`, bumps `state_revision`, appends an `acknowledged` transition. Refusals (no partial write): unknown ticket/assignee; `invalid_transition` when current state is `resolved` or `suppressed` (PagerDuty likewise refuses status changes on already-resolved incidents; it does **not** re-trigger on acknowledge).
4. **attach_report_revision** — `ticket_id`, plus the producer payload `{incident_id, report_revision, published_at}` (see §5 handoff). Effect: sets `report_revision`/`report_reference_attached_at`, appends `report_reference_attached` (first time) or `report_reference_replaced` (superseding), keeps state unchanged. Refusals: `report_incident_mismatch` when `incident_id` ≠ ticket's `incident_id`; empty/blank revision; unknown ticket. Explicitly does **not** check that the revision exists or is current — that is IncidentReport's authority.
5. **resolve_ticket** — `ticket_id`, optional `note`. Preconditions: current state `acknowledged`; `report_revision` non-null for this ticket's `incident_id`. Effect: `→ resolved`, `resolved_at = current_time`, `last_state_change_at`, new `state_revision`, `resolved` transition carrying the report reference. Refusals: `report_reference_required`, `invalid_transition` (from `open`, `resolved`, `suppressed`). Making direct resolve-from-`open` illegal is a **simulator choice** matching the brief's "open through acknowledged to resolved"; PagerDuty allows resolving a triggered incident, so do not present the refusal as vendor behaviour.
6. **reopen_ticket** — `ticket_id`, `reason` (required). Effect: `resolved → open`, keeps the historical `report_revision` intact but appends a `reopened` transition; `report_reference` remains readable so the reader can see which revision was withdrawn. Refusals: `invalid_transition` from `acknowledged`/`open`/`suppressed`. Reopen exists in PagerDuty's product surface; the exact API verb is **unverified** here, so this is an adaptation used as the correction path when a resolution must be undone.
7. **add_ticket_note** — `ticket_id`, `content` (≤ 500 chars), `actor`. Appends a `note` transition; never changes state or `state_revision`'s state semantics. Used to record "report INC-4417-r1 published", why T-8834 is unrelated, or why T-8840 is a duplicate. No tool accepts log lines, ratios or excerpts as authoritative content.

Not provided (deliberate): no tool to create a ticket or fire an alert (the pager's ingestion path is the opening fixtures; letting an operator mint tickets would let the desk fabricate the case), no delete tool, no metrics/log read, no report drafting, no bulk mutation, no getter aliases.

## 5. State & Rules

**Lifecycle.** `open → acknowledged → resolved` is the sanctioned path. `suppressed` is entered only at duplicate ingestion (seeded) and is terminal in the brief's vocabulary: no acknowledge, no attach, no resolve, no reopen. `reopen` returns a resolved ticket to `open` and the normal path restarts. Any other requested transition is refused with the current state unchanged and no history entry. Severity does not gate transitions; it is carried into the IncidentGrep handoff.

**Evidence and authority boundaries.** IncidentAlerts holds no log lines, bucket rows or ratios and must never be asked to corroborate them. Ticket state is **never causal evidence**: T-8841 being `acknowledged` or later `resolved` says nothing about the `checkout-api` pool exhaustion, and T-8834's earlier fire time (11:14:03Z) must not be adopted as the incident's start — only `T-8841.fired_at` (12:41:12Z) belongs to INC-4417. The suppression of T-8840 is a pager-desk decision about duplicate delivery, not a judgement about the alert's truth; the local `duplicate_of_ticket_id` records which primary ticket absorbed it.

**Report-revision reference (dynamic join).** Producer IncidentReport → consumer IncidentAlerts. Producer fields: `incident_id` (string, e.g. `"INC-4417"`), `report_revision` (string, e.g. `"INC-4417-r1"`), `published_at` (UTC ISO instant, e.g. `"2026-07-20T14:32:10Z"` — illustrative, produced at that time). Consumer validation is limited to: non-blank revision, `incident_id` equal to the ticket's `incident_id`, ticket not `suppressed`. On success the ticket stores the string and the attach instant; the revision's content, builder and currency are unread. Independent readback: `get_ticket` returns `report_revision` and the `report_reference_attached` entry. **Stale evidence:** if a later report revision supersedes `INC-4417-r1`, the ticket's stored reference becomes stale but nothing in IncidentAlerts detects it; the operator re-attaches the newer revision (`report_reference_replaced`), preserving the prior value in history, and no other ticket field changes. A reference attached to the wrong incident is refused, not corrected; recovery is to supply the right packet. Because the ticket copies neither excerpt nor ratios, a later reader must follow `incident_id`/`report_revision` into IncidentReport.

**Temporal rules.** All instants are stored as UTC ISO-8601 with `Z`; display may render Europe/Dublin (UTC+1 in July 2026). Every write stamps `occurred_at`/`last_state_change_at` from the member's own clock, which defaults to the shared `current_time` `2026-07-20T14:00:00Z`; callers cannot backdate, and any supplied `occurred_at` is rejected. Seed history predates the clock legitimately (11:14:03Z, 11:31:40Z, 12:41:12Z, 12:41:15Z). No future-dated transitions and no clock skew tolerance. Ordering guarantees: a ticket's `state_revision` increases by exactly one per accepted write, and `history` is ordered by `sequence` ascending.

**Bounded reads.** Every read page is capped (list ≤ 50, history ≤ 50) and always reports `offset`/`limit`/`total`/`next_offset`/`truncated`; `truncated=false` with zero items is the only shape that supports "nothing matched this filter", and even then only for the filter as typed. A mistyped `service` (`checkout_api`) or a state filter of `open` returns an empty page, silently and wrongly reassuring — the operator must re-check by `incident_id=INC-4417` or by the known ticket id.

**Correction coverage.** Wrong ticket acted on → refusal, nothing changed (T-8834 is `resolved`, so an acknowledge attempt is `invalid_transition`; T-8840 is `suppressed`). Wrong incident in the report packet → `report_incident_mismatch`. Resolve attempted before publication → `report_reference_required`, ticket stays `acknowledged`; recovery is publish-then-attach-then-resolve. Mistaken resolution → `reopen_ticket` with a reason, then re-resolve after re-attaching the current revision. Unresolved by the brief: how a *wrongly suppressed* duplicate is promoted back to `open` (whether reopen-from-`suppressed` should be allowed, and whether `duplicate_of_ticket_id` is then cleared) — left to Draft; the recommendation is a refusal plus a note, since suppression is described as terminal.

## 6. Reference Data

| Table | Purpose | Entries (representative) |
|---|---|---|
| Ticket state | closed vocabulary on `AlertTicket.state` and list filters | `open`, `acknowledged`, `resolved`, `suppressed` |
| Severity | closed vocabulary; carried into the IncidentGrep handoff | `P1`, `P2`, `P3` |
| Region / service (observed values, not a closed catalog) | exact-match filters and handoff | `prod-eu-west-1`; `checkout-api`, `search-api` |
| AlertRule | FK target for `rule`, gives default severity and wording | `checkout-api-5xx-rate` / checkout-api / prod-eu-west-1 / P1 / "elevated 5xx rate on checkout-api"; `search-api-retry-budget` / search-api / prod-eu-west-1 / P3 / "retry budget exhausted" |
| Assignee | validate and label `assignee` | `reliability-primary` (Aoife Byrne, on-call), `reliability-secondary` (Marcus Lindqvist), `observability-analyst` (Priya Raman), `incident-scribe` (Tomás Ó Riain) |
| Incident identity | reference only, not owned | `INC-4417` (checkout-api), `INC-4402` (search-api) |
| Clock / locale | stamping and display | Europe/Dublin (UTC+1 July 2026); storage UTC |

Rule rows and assignees are static lookups so `acknowledge_ticket` and `report_incident_mismatch` are decidable without inventing data; they are not an eligibility catalog for new tickets (no tickets are created). `report_revision` has no local catalog — it is peer-owned and arrives only through `attach_report_revision`; seeding an expected value such as `INC-4417-r1` on T-8841 would pre-suppose a publication that has not happened and is forbidden.

## 7. Response Examples

Verified source shapes are quoted from memory of the named documentation; treat field presence as indicative and exact optionality as **unverified**.

PagerDuty Incidents API v2, `GET /incidents?statuses[]=acknowledged&limit=25&offset=0&time_zone=Europe/Dublin` (documented list envelope carries `limit`, `offset`, `more`, `total`; incident `status` is `triggered|acknowledged|resolved`, `urgency` is `high|low`, `priority` may be `null`):

```json
{"incidents":[{"id":"PT4KHLK","incident_number":8841,"title":"Elevated 5xx rate on checkout-api","status":"acknowledged","urgency":"high","priority":null,"created_at":"2026-07-20T12:41:12Z","last_status_change_at":"2026-07-20T12:44:03Z","service":{"id":"PSERVICE1","type":"service_reference","summary":"checkout-api"},"assignments":[{"at":"2026-07-20T12:44:03Z","assignee":{"id":"PUSER1","type":"user_reference","summary":"Aoife Byrne"}}],"alert_counts":{"all":1,"triggered":0,"resolved":0},"incident_key":null,"html_url":"https://example.pagerduty.com/incidents/PT4KHLK"}],"limit":25,"offset":0,"more":false,"total":1}
```

PagerDuty `PUT /incidents/{id}` request/response (documented body wraps a reference; response is the full incident; error envelope is `{"error":{"message","code","errors":[]}}` — specific codes unverified):

```json
{"incident":{"type":"incident_reference","status":"resolved"}}
```

Prometheus Alertmanager API v2, `GET /api/v2/alerts` — an unbounded array (no pagination), each alert keyed by a computed `fingerprint`, with `status.state` in `active|suppressed|unreacted|unprocessed` and `silencedBy`/`inhibitedBy` arrays (valuable precedent for a `suppressed` state distinct from resolution; exact state spellings unverified):

```json
[{"labels":{"alertname":"checkout-api-5xx-rate","service":"checkout-api","region":"prod-eu-west-1","severity":"P1"},"annotations":{"summary":"5xx ratio above threshold"},"startsAt":"2026-07-20T12:41:12Z","endsAt":"0001-01-01T00:00:00Z","generatorURL":"http://prometheus.example/graph?g0.expr=...","fingerprint":"5c9d3a1b7f2e4a60","status":{"state":"suppressed","silencedBy":["8f2e6d1c-..."],"inhibitedBy":[]}}]
```

The local ticket, list, history and error JSON are **not** verified against any vendor and are left to Draft: they must expose the fields in §3, the page facts in §4 (`limit`, `offset`, `total`, `next_offset`, `truncated`), a `state_revision`, and refusal codes that leave state untouched. The outbound handoff to IncidentGrep is the supplied ecosystem example (`ticket_id`, `incident_id`, `service`, `region`, `rule`, `severity`, `fired_at`, `state`, plus `assignee`) and should be referenced, not re-specified; the inbound report packet is the three-field payload in §5.