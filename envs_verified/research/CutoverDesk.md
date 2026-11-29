1. **Direction**
CutoverDesk — the migration coordinator's case-and-change log at Blue Heron Web Studio for the Copper Kettle Coffee cutover. It fills the ecosystem's "record what was planned and what was actually changed" gap: the case, the pinned Juniper Hosting migration-guide version, the performed nameserver save (operator, instant, pair actually saved), and the mirrored client acceptance that closes the case. It reads no registries.

2. **Overview**
Operator: the studio's migration coordinator, signed in, working one case for `copperkettlecoffee.com` (client Copper Kettle Coffee, owner Marisol Reyes) moving from an unnamed old shared host to Juniper Hosting, cutover window Monday 20 July 2026 13:00–15:00 America/Los_Angeles (20:00–22:00Z), client acceptance due the same local day, five required evidence kinds (`domain-delegation`, `hosting-documentation`, `rendered-page`, `public-record`, `form-return`). Two connected workflows: (a) **open case → pin documentation version → record performed change** (with restatement when the pinned version is withdrawn or superseded before the save), and (b) **mirror AcceptanceDesk standing → close the case as migrated and accepted**, or keep it open against a second cutover window.

Source basis and limitation: **CutoverDesk has no vendor API and no public specification of its own** — it is an internal change-management log, and I found no authoritative API to reproduce. Its consequential facts are nevertheless grounded in real, documented protocols that define what "saved the delegation" and "read the delegation back" mean: EPP `domain:update` changing the NS RRset at the registrar ([RFC 5731](https://www.rfc-editor.org/rfc/rfc5731)), DNS delegation and NS RRset caching with the zone TTL ([RFC 1034](https://www.rfc-editor.org/rfc/rfc1034), [RFC 1035](https://www.rfc-editor.org/rfc/rfc1035)), and RDAP as the public read surface whose field names the acceptance cites ([RFC 9083](https://www.rfc-editor.org/rfc/rfc9083), [RFC 7480](https://www.rfc-editor.org/rfc/rfc7480), [RFC 9220](https://www.rfc-editor.org/rfc/rfc9220)). Those grounded field names are recorded below because the case's change record and the domain-delegation evidence speak the same vocabulary; the case/change record itself is a **simulator-local adaptation**, and all local record, list, pagination and error JSON is left to Draft.

Scope/exclusions once: one case per client site; hostnames, hosts, window, go-ahead, documentation pin, performed change, mirrored acceptance, audit. It does **not** perform registry reads, capture pages, submit forms, hold documentation versions, or make the client's decision — those belong to DomainDesk, PlatformDocs, RenderCheck, FormCheck and AcceptanceDesk.

3. **Entities**

- **MigrationCase** — one client-site migration, owned by CutoverDesk, addressed by a case reference the coordinator hands to DomainDesk and reads back downstream.
  - `case_reference` (stable, issued at open), `client_name` (`Copper Kettle Coffee`), `client_owner_name` (`Marisol Reyes`), `hostname` (lowercase FQDN, `copperkettlecoffee.com`; the case's identity key — see rules), `source_host` (old shared host, no vendor name supplied), `target_host` (`Juniper Hosting`).
  - `cutover_window`: `window_start_local` / `window_end_local` with `window_timezone` = `America/Los_Angeles`, **plus** the resolved UTC instants `window_start_at` = `2026-07-20T20:00:00Z`, `window_end_at` = `2026-07-20T22:00:00Z`. Local time is what the client agreed to; UTC is what every instant is compared in (shared reading).
  - `client_go_ahead`: recorded written authorisation — `authorised_by` (`Marisol Reyes`), `received_at` (UTC), `channel` (e.g. `email`), `evidence_note`. Required before the case is usable; the operator records it, never invents it.
  - `required_evidence_kinds`: the fixed five codes, recorded on the case at open (closed catalog in §6).
  - `client_acceptance_due_at`: acceptance due the same local day; the brief does not fix a clock time — treat `2026-07-21T06:59:59Z` (end of 20 July PDT) as a **simulator choice**, or the 17:30 local studio close as an alternative; mark whichever Draft picks.
  - `status` (local catalog, §6), `opened_by`, `opened_at`, `closed_at`, `close_basis` (the acceptance reference and change id relied on), `voided_at`/`void_reason`, `supersedes_case_reference` (for a case re-opened after a window change).

- **DocumentationPin** — the pinned Juniper Hosting migration-guide version the plan rests on, and the requirement facts that version names. Append-only per case; a case has exactly one **active** pin.
  - `pin_id`, `case_reference`, `doc_source_url` (`docs.juniperhost.net/migrate`), `doc_version_label` (`4`), `doc_published_at` (`2026-06-30`), `doc_standing_at_pin` (`current`), `pinned_by`, `pinned_at`.
  - Requirement facts carried from that version and named by the change record: `target_nameservers` (exactly two lowercase FQDNs, compared as a **set**), `serving_network_cidr` (`198.51.100.0/24`), `delegation_ttl_seconds` (`3600`), `save_ahead_requirement` (the version's wording, e.g. "save the delegation at least one TTL ahead of verification"; the derived minimum interval is `3600` s).
  - `state` (`active` | `superseded` | `withdrawn_by_publisher`), `superseded_by_pin_id`, `note`.
  - Opening facts to seed as read-from-source at pin time: version 4 published 2026-06-30 and current, version 3 withdrawn. The **actual nameserver pair strings are not given in the brief** — they are a PlatformDocs-owned value the coordinator reads at pin time; any concrete pair (e.g. `ns1.juniperhost.net` / `ns2.juniperhost.net`) is illustrative and must be recorded as received, not invented independently.

- **PerformedChange** — the record of what the coordinator actually saved at the registrar. Append-only; at most one **standing** (non-void) change per case.
  - `change_id`, `case_reference`, `hostname`, `documentation_pin_id` + `doc_version_label` (the plan it rests on), `operator` (signed-in coordinator, recorded server-side, not a caller string), `changed_at` (UTC), `saved_nameservers` (the pair **as saved**, lowercase FQDN set), `registrar_update_kind` (`nameserver_delegation_update` — the EPP `domain:update` NS-RRset change, RFC 5731 §3.2.2; explicitly *not* an inter-registrar transfer, so ICANN transfer-policy locks do not apply), `verification_not_before` (derived `changed_at + delegation_ttl_seconds`), `state` (`recorded` | `restated` | `voided`), `restatement_reason_code`, `supersedes_change_id`, `voided_at`, `void_reason`, `recorded_at`.

- **AcceptanceMirror** — CutoverDesk's copy of AcceptanceDesk's standing for the case. CutoverDesk never decides; it records the acceptance reference, standing and signer as held downstream.
  - `mirror_id`, `case_reference`, `acceptance_reference`, `standing` (`accepted` | `revision_requested` | `returned_incomplete`), `signer_name`, `signer_role` (`owner` | `named_delegate`), `signed_at` (UTC), `cited_evidence` (map of the five kinds → peer references, with the instants AcceptanceDesk stated), `recorded_by`, `recorded_at`, `voided_at`, `void_reason`.
  - Standing values and the coded revision reason are AcceptanceDesk's vocabulary; CutoverDesk stores them opaquely and must not re-derive them.

- **CaseEvent** — append-only audit: `event_id`, `event_type`, `subject` (case / pin / change / mirror), `actor`, `at`, `reason`, `previous`, `current`.

4. **Tools** (workflow capabilities; local names, signatures, envelopes and pagination left to Draft)
Source endpoints: none exist — this member is a local adaptation. Each capability below states precondition, effect and refusal.

- **open_case** — record `hostname`, `source_host`, `target_host`, cutover window (local + timezone), `client_go_ahead`, and the required evidence kinds (default and only allowed set: the five codes). Issues `case_reference`; status becomes open/planned; nothing is changed yet. Refuse: duplicate hostname with an open, non-void case; `window_end` ≤ `window_start`; missing go-ahead or missing authoriser; window timezone other than `America/Los_Angeles`; a hostname that is not a valid lowercase FQDN.
- **get_case** — full readback: case header, active pin with requirement facts, standing performed change, latest non-void acceptance mirror, derived `verification_not_before`, status and close basis. This is the readback the coordinator hands DomainDesk (case reference + hostname) and the standing downstream reads.
- **list_cases** — locate cases by hostname / client / status / window date (paged).
- **record_documentation_pin** — record the version located in PlatformDocs: source URL, version label, publication date, current/withdrawn standing, and the requirement lines (nameserver pair, CIDR, TTL, save-ahead). Refuse: pinning a version whose standing at pin time is `withdrawn` or `superseded`; a second active pin while one is active (use re-pin); a nameserver pair that is not exactly two FQDNs, or a network that is not a CIDR; a TTL that is not a positive integer of seconds.
- **repin_documentation_version** — replace the active pin when PlatformDocs withdraws or supersedes it before the save. Requires `reason`; supersedes the earlier pin (kept readable) and sets `state = superseded`. If a change record already exists, the case must be **restated**: refuse the re-pin unless the call also names the change to restate, or refuse while a standing change names the retired version (Draft's choice; either way the change record must end up naming the newer version).
- **record_performed_change** — the coordinator's own change record: pinned pin id, `changed_at`, `saved_nameservers` as actually saved, operator (server-side). Preconditions: case open with active pin; `changed_at` inside the cutover window; pinned version still `current` at `changed_at`; no standing change already recorded. Effects: sets `verification_not_before`, moves case status to change-recorded, exposes the record to the acceptance path. Refuse with coded reasons: `WINDOW_NOT_OPEN`, `WINDOW_ELAPSED`, `DOC_VERSION_NOT_CURRENT`, `CHANGE_ALREADY_RECORDED`, `NO_ACTIVE_PIN`, `INVALID_INSTANT` (future-dated beyond current_time, or missing zone).
- **restate_performed_change** — correct the change record with a `reason_code` (wrong saved pair, wrong instant, plan re-pinned): the earlier record becomes `restated` and readable, the new one stands and recomputes `verification_not_before`. Refuse while no change exists; refuse a restatement that leaves `changed_at` outside the window (amend the window first).
- **void_performed_change** — void a change recorded against the wrong case or hostname, or a change never actually saved. Requires `void_reason`; the record stays readable and stops being citable; the case returns to planned with no standing change. Refuse to void silently (reason mandatory) and refuse to close a case whose only change is void.
- **amend_cutover_window** — record a second (or corrected) cutover window with a `reason_code` and the client's agreement reference; keeps the earlier window readable. This is the recovery path for the alternate outcome (post-change read still showing the old nameservers → new window). Refuse a window that overlaps an existing standing change's `changed_at`.
- **record_acceptance_standing** — mirror AcceptanceDesk's numbered acceptance record: `acceptance_reference`, `standing`, `signer_name`, `signer_role`, `signed_at`, and the cited evidence references with their instants. Refuse: `standing = accepted` when the case has no standing performed change; an acceptance whose cited change id / documentation version is not the case's current ones; a signer who is neither Marisol Reyes nor a named delegate; `signed_at` before `verification_not_before` or before the change instant; a second non-void mirror (void the first instead).
- **void_acceptance_standing** — void a mirror recorded against the wrong case or acceptance reference (reason required), returning the case to awaiting acceptance.
- **close_case** — close as migrated and accepted. Requires: active pin, standing performed change, non-void mirror with `standing = accepted` and `signed_at` ≥ the change instant, and all five evidence kinds cited on the mirror. Refuse with coded reasons: `NO_PERFORMED_CHANGE`, `ACCEPTANCE_NOT_ACCEPTED`, `EVIDENCE_KIND_MISSING`, `ACCEPTANCE_STALE` (mirror cites a superseded change or pin).
- **list_case_events** — audit read by case, subject and event type.
- **get_reference_data** — evidence-kind catalog, case statuses, reason codes, timezone/unit rules, and the pinned-version standing values accepted from PlatformDocs.
- Omitted deliberately: any registry read, page capture, form submission, documentation publishing, or decision-making tool — they belong to peer members.

5. **State & Rules**

Lifecycle (local catalog, simulator choice): `planned` → `documentation_pinned` → `change_recorded` → `awaiting_acceptance` → `migrated_accepted`; side states `revision_requested` (returns the case to the coordinator), `reopened_for_second_window`, `voided`. Terminal only through `close_case` on an accepted mirror; a voided case is terminal and never `migrated_accepted`.

Identity and version identity: the **hostname (lowercase FQDN)** is the case's business key; one open case per hostname. The case reference is the handoff key DomainDesk files reads against; the change record names the **pinned documentation version label** and the nameserver pair. Nameservers compare as a lowercase FQDN **set** (order-insensitive, two members); the network compares as **CIDR**; TTL is integer **seconds**; every instant is **UTC** while the window is stated in **America/Los_Angeles** (PDT = UTC−7 on 20 July 2026) — a supplied reading, not a new contract.

Window rule: a performed change is valid only when `window_start_at ≤ changed_at ≤ window_end_at` (inclusive of both boundaries is a **simulator choice**; the brief says "inside the window"). At opening the window is a legitimate **future** attribute (20:00–22:00Z vs current_time 16:00Z); no tolerance or skew may be invented to record a change at 16:00Z.

Documentation-precedence rule (grounded in the shared contract, not in a vendor API): the pinned version must be the one current at the moment of the save; its `published_at` must precede `changed_at` (v4 published 2026-06-30 precedes any 20 July save); a version withdrawn before the save may not back a standing change — re-pin and restate. Version 3 is withdrawn and can never be pinned.

Save-ahead rule (grounded in DNS caching, RFC 1034 §3.6 / RFC 1035): because the parent NS RRset carries the documented 3600-second TTL, a public read can still return the old delegation for up to one TTL after the save. CutoverDesk therefore derives and exposes `verification_not_before = changed_at + delegation_ttl_seconds`; the post-change public read that the acceptance cites must be at or after that instant. CutoverDesk does **not** perform that read — DomainDesk does, and AcceptanceDesk enforces the ordering. (Resolvers may serve stale data beyond TTL under RFC 8767; the 3600 s figure is the documented requirement, not a guarantee.)

Change-record authority: the coordinator's performed-change record is **not** evidence that the public delegation changed — only DomainDesk's post-change read is. CutoverDesk therefore never marks a case as migrated on the strength of its own record; it closes only on the mirrored accepted standing.

Ordering rules enforced on the mirror and on close: `doc_published_at` < `changed_at`; `verification_not_before` ≤ `signed_at`; `signed_at` within the same local day if the due-at field is enforced (simulator choice); cited change id and pin must be the current ones.

Correction coverage: wrong hostname / wrong client / wrong window at open → correct the case header before any change is recorded; wrong saved pair or wrong instant → `restate_performed_change`; change recorded against the wrong case or never saved → `void_performed_change` with a reason (the original stays readable, never overwritten); acceptance mirrored against the wrong case or a superseded change → `void_acceptance_standing`; superseded documentation → re-pin plus restatement; abandoned case → `void_case` only while no standing change and no non-void accepted mirror exist. Unsent planning state (a case with no pin, no change) is absent from any downstream citation and must not be presented as progress. Caller assertions cannot contradict known predecessor events: an `accepted` mirror without a standing change, or a change naming a withdrawn version, is refused rather than stored.

Alternate path: if the post-change public read still shows the old nameservers, AcceptanceDesk cannot assemble a complete record and returns the package naming the missing/mismatched kind; CutoverDesk receives no `accepted` mirror, keeps the case open, and the coordinator records a second cutover window (`amend_cutover_window`) plus a fresh change record. No rule is weakened to let such a case close.

Unknowns for Draft: exact status names, the client acceptance due clock time, whether window boundaries are inclusive, whether `repin` may auto-restate, and whether `verification_not_before` is stored or derived.

6. **Reference Data**

| Table | Representative entries | Needed by |
|---|---|---|
| `evidence_kind` (closed, supplied contract) | `domain-delegation`, `hosting-documentation`, `rendered-page`, `public-record`, `form-return` | `open_case` (required set), `close_case` completeness check |
| `case_status` (local) | `planned`, `documentation_pinned`, `change_recorded`, `awaiting_acceptance`, `revision_requested`, `reopened_for_second_window`, `migrated_accepted`, `voided` | every case write/read |
| `documentation_standing` (as reported by PlatformDocs) | `current`, `withdrawn`, `superseded` | pin and re-pin validation |
| `restatement_reason_code` (local) | `nameserver_pair_corrected`, `change_instant_corrected`, `plan_repinned_to_newer_version`, `recorded_against_wrong_case` | `restate_performed_change`, `void_performed_change` |
| `close_refusal_code` (local) | `NO_PERFORMED_CHANGE`, `ACCEPTANCE_NOT_ACCEPTED`, `EVIDENCE_KIND_MISSING`, `ACCEPTANCE_STALE` | `close_case` |
| `unit_rule` (local) | instants `UTC` (`ISO-8601`), window `America/Los_Angeles`, nameservers lowercase FQDN set (2 members), network CIDR, TTL seconds, amounts USD | all comparisons |
| `acceptance_standing` (peer vocabulary, opaque) | `accepted`, `revision_requested`, `returned_incomplete` | `record_acceptance_standing` |
| Opening prerequisite data | case: Copper Kettle Coffee / Marisol Reyes / `copperkettlecoffee.com` / old shared host → `Juniper Hosting`; window `2026-07-20 13:00–15:00 America/Los_Angeles` = `20:00–22:00Z`; required evidence = the five codes. Pin prerequisites read at pin time: `docs.juniperhost.net/migrate` version `4`, published `2026-06-30`, current (version 3 withdrawn); serving network `198.51.100.0/24`; TTL `3600` s; save-ahead requirement. | `open_case`, `record_documentation_pin` |

Notes: the five evidence kinds and the nameserver-set/CIDR/UTC readings are supplied contract, not local invention. `198.51.100.0/24` is **TEST-NET-2**, reserved for documentation by [RFC 5737](https://www.rfc-editor.org/rfc/rfc5737) and never allocated; a real ARIN RDAP lookup of that address would not return Juniper Hosting. DomainDesk's "registered to Juniper Hosting" answer is therefore a scenario adaptation of an IP-registry read, not a real allocation — CutoverDesk simply records the CIDR string and must not treat it as a verified allocation.

7. **Response Examples**

No vendor API exists for CutoverDesk, so there is **no verified source response shape for its own records**; local case/pin/change/mirror/list/pagination/error JSON is left to Draft, and the established business fields and consequences are stated in §3–§5 instead. The peer wire contract supplied with this ecosystem is referenced, not copied.

The one genuinely documented shape this member's vocabulary rests on is RDAP, which is what the `domain-delegation` evidence and the network confirmation read; field names and enums below are per [RFC 9083](https://www.rfc-editor.org/rfc/rfc9083) and the ICANN gTLD RDAP profile (Verisign publishes the `.com` service; ARIN publishes IP-network RDAP). Sample values are **illustrative**, since `copperkettlecoffee.com` is not a domain I can verify:

```json
{ "rdapConformance": ["rdap_level_0", "icann_rdap_technical_implementation_guide_0", "icann_rdap_response_profile_0"],
  "objectClassName": "domain",
  "handle": "<registry handle>",
  "ldhName": "COPPERKETTLECOFFEE.COM",
  "unicodeName": "copperkettlecoffee.com",
  "status": ["client transfer prohibited", "client delete prohibited", "client update prohibited"],
  "events": [
    { "eventAction": "registration", "eventDate": "2019-03-14T…Z" },
    { "eventAction": "expiration",   "eventDate": "2027-03-14T…Z" },
    { "eventAction": "last changed", "eventDate": "2026-07-20T…Z" } ],
  "nameservers": [
    { "objectClassName": "nameserver", "ldhName": "NS1.OLDHOST.EXAMPLE" },
    { "objectClassName": "nameserver", "ldhName": "NS2.OLDHOST.EXAMPLE" } ],
  "secureDNS": { "delegationSigned": false },
  "entities": [ { "objectClassName": "entity", "handle": "<registrar id>", "roles": ["registrar"] } ] }
```
Documented facts to preserve: `status` values are EPP status names in RDAP's space-separated form (IANA "RDAP JSON Values" registry, RFC 9083 §10.2); `events[].eventAction` comes from a closed registry (`registration`, `reregistration`, `last changed`, `expiration`, `deletion`, `transfer`, `locked`, `unlocked`, …); `nameservers` is an array of `nameserver` objects with `ldhName` (uppercase as served — the case compares lowercase sets); `ldhName` is the ASCII form and `unicodeName` the U-label form; `entities[].roles` carries `registrar`/`registrant`.

```json
{ "rdapConformance": ["nro_rdap_profile_0", "rdap_level_0", "cidr0", "arin_originas0"],
  "objectClassName": "ip network",
  "handle": "<network handle>",
  "startAddress": "198.51.100.0", "endAddress": "198.51.100.255", "ipVersion": "v4",
  "name": "<network name>", "type": "<allocation type>",
  "status": ["active"],
  "cidr0_cidrs": [ { "v4prefix": "198.51.100.0", "length": 24 } ],
  "events": [ { "eventAction": "registration", "eventDate": "…" },
              { "eventAction": "last changed", "eventDate": "…" } ],
  "entities": [ { "objectClassName": "entity", "roles": ["registrant"] } ] }
```
Documented facts to preserve: an IP-network RDAP object uses `objectClassName: "ip network"`, `startAddress`/`endAddress`/`ipVersion`, the `cidr0` extension array `cidr0_cidrs[]` with `v4prefix`+`length`, and `entities` with a `registrant` role; the registered organization name and address live inside the registrant entity's `vcardArray` (`fn`, `adr` with `label`), which is what DomainDesk reports as "registered organization and address". Unknown/uncertain: which registry serves a given block (RDAP bootstrap, RFC 9220) and the exact vCard rendering per registry — leave to DomainDesk's own evidence.

Conflict noted for Draft, not a blocker: the brief's serving network is a documentation-only prefix, and the concrete target nameserver strings are not supplied by the brief; both are scenario values to be recorded as received from PlatformDocs rather than asserted as verified registry facts.