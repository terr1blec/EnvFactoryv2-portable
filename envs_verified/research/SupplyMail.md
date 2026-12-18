## 1. Direction

**SupplyMail** — the manufacturer-mailbox desk of the SupplyChainTrace workflow: outbound suspension notices, their delivery/bounce events, and inbound manufacturer replies with addressing and timestamps. It fills the "did the notice actually reach the supplier, and what did they say back" gap between the alert/change/inspection/BOM desks and the receipt desk.

## 2. Overview

Operator: the supplier-communications coordinator manning Kestrel Aerostructures' containment mailbox in Wichita, Kansas. Two connected workflows:

1. **Delivered-notice verification.** For each supplier site the restricted where-used registry names, the coordinator searches that site's correspondence over a bounded date window, opens the suspension notice, and reads its delivery events — confirming a *delivered* attempt rather than a *bounced* one before treating any correspondence as evidence of an issued suspension.
2. **Inbound-reply triage.** The coordinator opens the manufacturer's reply, checks it threads to the delivered notice (not the bounced attempt), checks its scope against the quarantined lot/serial range, and hands the message content to the receipt desk — the mailbox itself can never mark a case acknowledged.

**Source status.** There is no vendor product or public API for this role; nothing here is a verified vendor contract. The wire semantics are grounded in the Internet mail standards that any real implementation would expose: message headers (RFC 5322), SMTP envelope and reply codes (RFC 5321), enhanced status codes (RFC 3463) and delivery status notifications (RFC 3464), plus the automotive/aerospace supplier-communication obligations of ISO 9001:2015 §8.4.3 and AS9100D §8.4 (communicating requirements and their changes to external providers), §8.7 (control of nonconforming outputs) and §10.2 (nonconformity and corrective action). The API surface (search/by-id reads, contact directory) is a **simulation adaptation** of a journalled corporate mail store; its JSON envelopes, IDs and pagination are local choices for Draft.

**Scope boundary.** In scope: messages (outbound notices, inbound replies, delivery-failure notifications, other supplier correspondence), delivery attempts, the organisation's own supplier address book, and message threading. Out of scope: quality dispositions, inspection data, engineering data, where-used, and any acknowledgment status — the mailbox carries content only. One meaningful exclusion: the mailbox never mirrors the receipt register or the restricted BOM; it shows what was said and whether it was delivered, nothing more.

## 3. Entities

**Message** (the only substantive record). Business fields established by the standards or by the shared fixtures:
- `message_id` — RFC 5322 Message-ID, unique `id-left@id-right` (RFC 5322 §3.6.4); exact-match key for reads.
- `direction` — local enum `outbound` / `inbound`.
- `kind` — local enum `outbound_notice`, `inbound_reply`, `delivery_failure` (the DSN), `other_correspondence`. Draft may rename but the four classes must be distinguishable, because a `delivery_failure` is never acknowledgment evidence.
- `from` / `to` / `cc` — display name plus address; a message may have several `to`/`cc` recipients (RFC 5322 §3.6.3).
- `subject` — carries the notice reference and case reference in the fixtures; no separate lookup index over subject/body text.
- `sent_at` — RFC 5322 `Date` header, stored UTC with `Z`, presented with the Kansas offset `-05:00` (CDT at the fixture dates).
- `received_at` — transport arrival instant for inbound messages (local adaptation; the store's journal timestamp). Inbound messages have no delivery status; outbound messages have no `received_at`.
- `body_text` — verbatim content; the acknowledgement date, lot code and serial range quoted in a reply live here.
- `in_reply_to` / `references` — RFC 5322 §3.6.4 threading fields; a reply's `references` contains the parent's references plus the parent's Message-ID.
- `site_code` — the correspondent supplier site the message is filed under (local index derived from the correspondent's mail domain + address book), exact code such as the two contributing sites. This is not a copy of any peer table: it is the mailbox's own filing attribute.
- `thread_id` — local grouping of a notice and its follow-ups.
- `attachments` (optional) — filename/size metadata only; no content extraction (avoids inventing document behaviour).

**Delivery attempt / event** (child of an outbound notice). One row per attempt to one recipient address:
- `notice_ref` (the message's business reference), `recipient_address`, `attempted_at` (UTC), `status` (`queued` / `delivered` / `bounced`), and for failures the DSN facts: `final_recipient`, `action` (`failed`), `enhanced_status` (e.g. `5.1.1`), `diagnostic_code` (e.g. `smtp; 550 5.1.1 ...`), `remote_mta`. Field vocabulary follows RFC 3464 per-recipient fields and RFC 3463 enhanced codes; the local `queued/delivered/bounced` triad is an adaptation of RFC 3464 `Action` values (`delayed`/`delivered`/`failed`).

**Contact** (address-book entry, mutable, owned by the mailbox):
- `site_code`, `contact_name`, `role`, `email_address`, `status` (`active` / `inactive`), `valid_from`, `valid_until` (nullable), `note` (e.g. "left the company"). This record is what makes a stale-contact bounce interpretable and gives the coordinator an alternate path.

**Thread** — ordering of messages by `references`, with participants. Not a stored table in itself.

Relationships: one outbound notice → many delivery attempts (a bounced attempt and a later delivered resend are separate messages with separate notice references, each with its own attempts); one thread → one notice root plus its DSN and reply.

## 4. Tools

Capabilities grounded in the standards above; names/signatures are Draft's. All tools default `current_time = 2026-07-20T14:00:00Z`; none can mutate receipt or quality state.

1. **Site-scoped correspondence search.** Inputs: `site_code` (exact site code obtained from an upstream record — never named in the description or in any example), `start_date`, `end_date` (local Kansas dates, inclusive), window ≤ 7 days, `end ≥ start`. Effect: bounded summary list for that one site (message id, direction, kind, subject, from/to display, `sent_at`, delivery `status` where outbound). Refusals, all generic and hint-free: blank, wildcard or non-site token; window longer than the bound or reversed; substring/broad text search is not offered at all. A site code the directory does not know and a known site with no mail both return the same empty answer. No list-all, no export, no enumeration across sites.
2. **Read one message.** Input: exact `message_id` from a search result. Effect: headers (`from`, `to`, `cc`, `reply_to`, `subject`, `date`, `message_id`, `in_reply_to`, `references`), `body_text`, `kind`, `received_at`/`sent_at`, attachment metadata, and the notice's delivery state. Unknown id → plain "no such message", identical whether or not a near id could exist.
3. **Read a notice's delivery record.** Input: exact notice reference discovered in a message. Effect: every attempt for that reference with recipient address, timestamp, status, and on failure the DSN facts. This is the operation that distinguishes an issued suspension from an undelivered one.
4. **Read a thread.** Input: a `message_id`. Effect: the ordered messages sharing the reference chain (notice → DSN → resend → reply), which is how the coordinator verifies that a reply answers the delivered notice and not the bounced earlier attempt.
5. **Look up site contacts.** Input: exact `site_code`. Effect: that site's address-book entries with `status` and validity dates, so a bounce on an `inactive` address is explainable and a currently valid address is discoverable. Unknown code returns a generic empty directory answer.
6. **(Draft decision, not required by the workflow) narrow resend.** If Draft wants a write path, a single "resend suspension notice to a known contact" operation is the maximum: inputs would be case reference, site code, notice-to-be-superseded reference and one address already present and `active` in that site's directory; it would create an outbound message with `queued` delivery state and could never create or imply an acknowledgment, and could never accept an address absent from the directory. The shared opening state already contains the resend, so including this is optional and must not alter existing fixtures.

**Handoffs.** Upstream: the restricted registry supplies `affected_sites` (exact site codes) and the serial allocation; the inspection record supplies the process site and the lot/serial scope the reply must match. Downstream: message content feeds the supplied acknowledgment payload (see §5 and §7); the payload fields are read out of the message, not emitted by a "normalize acknowledgment" tool.

## 5. State & Rules

**Authorisation and scope of a search.** A search is authorised by an exact site code that the operator already holds from another desk plus a bounded window (≤ 7 days, covering the fixture window 2026-07-16…2026-07-20). Blank, wildcard, partial or bulk forms are refused generically; refusals must not indicate whether a similar site code exists.

**Observability of a reply addressed elsewhere.** The reply in the fixtures was addressed to the case owner's personal address, not to the shared containment mailbox — which is why the receipt desk never saw it. The store therefore exposes the *journaled* correspondence for a supplier site, showing `to`/`cc` verbatim, so the mis-addressing is itself inspectable (`to: dana.whitfield@…` rather than `containment@…`). This is a **simulation adaptation** and must be stated as such, not presented as SMTP behaviour; real SMTP delivers to the envelope recipients only.

**Delivery semantics.** A notice counts as *issued and received* only when an attempt for that notice reference has `status = delivered`. A `delivery_failure` message is generated with a null reverse-path by definition (RFC 5321 §4.5.5) and reports `Action: failed` with an enhanced status such as `5.1.1` (RFC 3463) — it is evidence of non-delivery and must never be recorded, quoted, or accepted as an acknowledgment. A reply cannot legitimately reference a bounced notice; a message purporting to do so is stale/invalid evidence and must be rejected by the operator.

**Acknowledgment evidence test (for the downstream payload).** Valid acknowledgment evidence requires all of: kind `inbound_reply`; `references`/`in_reply_to` leading to a *delivered* notice for the same case and site; body scope matching the quarantined lot and serial range; and an acknowledgement date stated in local Kansas business terms. One inbound reply supports exactly one receipt-desk record (`case_ref`, `site_code`, `notice_ref`, `acknowledged_on`, `lot_code`, `serials`), field names and string types as fixed in the supplied contract.

**Time rules.** All stored instants are UTC; business dates are America/Chicago local dates derived from the RFC 5322 `Date` header. The fixture reply's header is `Sat, 18 Jul 2026 16:40:00 -0500` = `2026-07-18T21:40:00Z`, so `acknowledged_on = 2026-07-18`; the delivery/receipt instant must not be substituted for the acknowledged date, and no clock skew or future-tolerance is applied. Dates are historical facts, not schedules to be awaited.

**Identity, decoy and stale-lead rules.** Correspondent identity is disambiguated by *two* independent attributes — the mail domain/address book entry plus a business attribute in the message (notice reference, case reference, lot code, serial block). The namesake Meridian entity's domain differs from the primary one and its mail carries no notice/case reference. The second-source lot's notice belongs to a different case and lot prefix, and a plating message refers to a different serial block; both are plausible-looking but are excluded by their own content. Recovery from a stale lead: an operator who starts from the bounced earlier attempt sees `bounced` in its delivery record and no acknowledgment, then finds the later notice reference in the same thread/ site search — the error text never names the correct reference.

**Correction coverage.** Wrong site code → empty result, no suggestion; wrong/obsolete notice reference → a record exists but shows non-delivery, so the operator must find the delivered one; wrong addressee assumption → the `to`/`cc` fields show the mis-addressing. A saved-but-unsent draft, if the store holds one, has no delivery attempts and is invisible to the supplier: it can never satisfy the acknowledgment test and must not be used as evidence that a suspension was issued. Immutable historical messages are never rewritten; correction happens by *new* correspondence (a resend) and by the operator choosing the right evidence.

**Boundary between members (no weakening).** SupplyMail cannot mark a case acknowledged, cannot change engineering data, and does not store a "suspended" flag; the receipt desk owns status. Conversely, the receipt desk's status readback is the independent verification that a record was created from mail evidence.

## 6. Reference Data

**A. Correspondent sites and addresses (mailbox's own address book; mutable, updated by the coordinator).** Needed to make a bounce interpretable and to search by site.

| site_code | organisation | mail domain | active address (valid_from) | inactive address (valid_until) |
|---|---|---|---|---|
| S-10392 | Meridian Castings LLC | meridiancastings.example | containment@meridiancastings.example (2026-02-01) | — |
| S-30418 | Apex Heat Treat | apexheattreat.example | p.raman@apexheattreat.example (2026-07-06, Quality Manager) | quality@apexheattreat.example (2026-06-30, "contact left the company") |
| S-20771 | Calder Precision | calderprecision.example | quality@calderprecision.example (2026-06-30) | — |
| S-11902 | Meridian Castings Ltd. (namesake) | meridiancastingsltd.example | admin@meridiancastingsltd.example (2025-04-14) | — |
| S-45011 | Northline Plating | northlineplating.example | receiving@northlineplating.example (2026-01-12) | — |

These rows are fixtures/adaptations, not vendor data. Site *codes* legitimately arrive from upstream desks; site *mail addresses* are this member's own records.

**B. Kestrel mailboxes.** `containment@kestrelaero.example` — shared containment mailbox monitored by this desk; `dana.whitfield@kestrelaero.example` — case owner's personal mailbox, whose supplier correspondence is in the journal (see the observability adaptation in §5); `supplier-communications@kestrelaero.example` — the desk's own `from` address.

**C. Local enums.** `direction`: outbound/inbound. `kind`: outbound_notice/inbound_reply/delivery_failure/other_correspondence. Delivery `status`: queued/delivered/bounced. Contact `status`: active/inactive. Observed enhanced status code: `5.1.1`.

**D. Consequential opening correspondence (fixture literals; times not fixed by the brief are marked `~` as local choices).** This is the state the workflow starts from, not a seeded future success.

| site | dir | kind | ref / subject anchor | at (UTC) | delivery |
|---|---|---|---|---|---|
| S-10392 | out | outbound_notice | SUP-2026-0091, case CASE-26-0074, 2204-4412-03 Rev C, lot MC-24-0618, serials 1042-1057 | 2026-07-17~15:12Z | delivered 2026-07-17~15:14Z |
| S-30418 | out | outbound_notice | SUP-2026-0086 (first attempt), same case/lot scope | 2026-07-16~19:05Z | **bounced** 2026-07-16~19:06Z, 5.1.1 |
| S-30418 | in | delivery_failure | DSN for SUP-2026-0086, final-recipient quality@apexheattreat.example | 2026-07-16~19:06Z | n/a |
| S-30418 | out | outbound_notice | SUP-2026-0092 (resend), same case/lot scope | 2026-07-17~14:40Z | delivered 2026-07-17~14:41Z |
| S-30418 | in | inbound_reply | "RE: … SUP-2026-0092 … CASE-26-0074", to dana.whitfield@…, acknowledges lot MC-24-0618 serials 1042-1057, dated 2026-07-18 | 2026-07-18T21:40Z (=16:40 CDT) | n/a |
| S-20771 | out | outbound_notice | SUP-2026-0088, case CASE-26-0071, 2204-4412-03 Rev C lot CP-25-0314 (decoy) | 2026-07-16~ | delivered |
| S-11902 | in | other_correspondence | "RE: casting capacity — Q3", no notice or case reference (decoy) | 2026-07-16~ | n/a |
| S-45011 | in | other_correspondence | plating schedule for housing serial block 900-941, no notice or case reference (decoy) | 2026-07-16~ | n/a |

No message exists for any site under case CASE-26-0074 other than the five rows above; that absence is what makes the unaffected state independently checkable.

## 7. Response Examples

**Verified (standards-derived) shapes.** The DSN and header fragments below are documented in RFC 3464 (per-recipient delivery-status fields) and RFC 5322 §3.6 (header fields, `In-Reply-To`/`References`). Values are fixture content.

```
Reporting-MTA: dns; mx.apexheattreat.example
Original-Envelope-Id: SUP-2026-0086
Final-Recipient: rfc822; quality@apexheattreat.example
Action: failed
Status: 5.1.1
Remote-MTA: dns; mx.apexheattreat.example
Diagnostic-Code: smtp; 550 5.1.1 <quality@apexheattreat.example>: Recipient address rejected: User unknown
```

```
Date: Sat, 18 Jul 2026 16:40:00 -0500
From: "Priya Raman" <p.raman@apexheattreat.example>
To: "Dana Whitfield" <dana.whitfield@kestrelaero.example>
Subject: RE: Containment suspension notice SUP-2026-0092 - case CASE-26-0074
Message-ID: <20260718214000.7f31@apexheattreat.example>
In-Reply-To: <20260717144000.2c9a@outbound.kestrelaero.example>
References: <20260717144000.2c9a@outbound.kestrelaero.example>
```

**Unverified (local).** No vendor API exists for this desk, so the JSON envelopes for search results, message reads, delivery records, contact lists, pagination and errors are **not** sourced and are left entirely to Draft, constrained only by: exact-match keys, bounded windows, generic hint-free refusals, no bulk/enumerated reads, UTC instants with Kansas local-date derivation, and no acknowledgment field anywhere in the mailbox. The Mail→Receipts payload is the supplied wire contract and is not restated here; the producer-side origins of its fields are the reply's `body_text` (lot code, serial range, acknowledgement date, notice reference) and its headers (`site_code` correspondent filing, `references` for the delivered-notice check, `Date` for the local business date).