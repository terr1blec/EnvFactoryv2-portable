1. **Direction**

AcceptanceDesk — the account manager's numbered acceptance-record desk at Blue Heron Web Studio, which assembles one client-acceptance record per migration case from the five fixed evidence kinds, refuses when any citation is missing, void, stale or out of order, sends it to the client, and records the client's own accept or coded revision decision (never the staff's) for CutoverDesk to mirror and close on.

2. **Overview**

One signed-in operator — the studio's account manager — works the Copper Kettle Coffee migration case (`copperkettlecoffee.com`, owner Marisol Reyes) on Monday 20 July 2026. The desk mirrors the coordinator's CutoverDesk case, documentation pin and performed change, the technical coordinator's DomainDesk check, the editor's RenderCheck capture and public-record extraction, and the tester's FormCheck submission; it then (a) runs a readiness check over the five shared evidence kinds, (b) assembles and sends a numbered acceptance record, and (c) records Marisol Reyes's acceptance or a coded revision request naming the evidence kind she disputes, which the coordinator's desk mirrors to close or reopen the case. Scope excludes every upstream observation (registry reads, documentation versions, captures, form submissions) and every peer write: this desk only mirrors, cites, validates, sends and records a decision.

**Source basis and limitation.** No vendor or standards body publishes an "agency website-migration acceptance record" API; the record is studio-local and is specified by the supplied ecosystem brief and by CutoverDesk's declared mirror contract (`record_acceptance_standing`), not by an external specification. The only external standards this desk touches are consumed *through peers* and are named where a rule rests on them: RDAP (RFC 9082 query format, RFC 9083 JSON responses) for the delegation/network evidence, DNS name case-insensitivity (RFC 4343) for the lowercase-FQDN-set comparison, HTTP status/final-URL semantics (RFC 9110) for a capture, SHA-256 hex digests (FIPS 180-4) for snapshot identity, and RFC 3339/ISO 8601 UTC instants. The shared fact that `198.51.100.0/24` is "registered to Juniper Hosting" is a simulator fixture, not a real registry fact: that block is TEST-NET-2, reserved for documentation by RFC 5737 (and listed in the IANA IPv4 Special-Purpose Address Registry), so a real RDAP read would return a special-purpose registration. AcceptanceDesk never re-derives that attribution; it consumes DomainDesk's confirmation verdict.

3. **Entities**

**CaseHandover** — the desk's mirror of the CutoverDesk migration case and the only case identity used in every citation: `case_reference`, `hostname`, `client_name`, `client_owner_name`, `source_host`, `target_host`, `required_evidence_kinds` (must be exactly the five shared kinds), `client_acceptance_due_at` (from the case, never invented here), `mirrored_at`. One handover per case reference; re-mirroring the same case corrects nothing in the peer and must not create a second case identity.

**DocumentationEvidence** — mirror of the case's pinned Juniper Hosting migration-guide version (PlatformDocs → CutoverDesk pin): `documentation_pin_id`, `doc_version_label`, `doc_source_url`, `doc_published_at`, `doc_standing_at_read` (current / withdrawn / superseded), optional `effective_from`/`effective_to`. Supplies the `hosting-documentation` citation.

**ChangeEvidence** — mirror of the coordinator's standing performed change: `change_id`, `changed_at`, `saved_nameservers` (a set, compared case-insensitively), `documentation_pin_id` it names, `matches_documented_pair`, `state` (standing / restated / void). A restated change supersedes the earlier one; only the standing change may be cited.

**DomainCheckEvidence** — mirror of DomainDesk's citable check: `check_reference`, `hostname`, `documentation_pin_id`/version, `documented_nameserver_pair`, `documented_network` (CIDR), `pre_change_read_reference`, `post_change_read_reference`, `post_change_checked_as_of`, `completeness` (pre-and-post / pre-only), `delegation_verdict` (match / mismatch), `citable`, `voided`. Supplies the `domain-delegation` citation; its `post_change_checked_as_of` is the temporal gate for the two studio observations.

**RenderCaptureEvidence** — mirror of RenderCheck's current capture: `capture_reference`, `case_reference`, `page_path`, `captured_at`, `follows_check_reference`, `follows_checked_as_of`, `http_status`, `final_url`, `title`, `headings`, `asset_count`, `snapshot_checksum` (SHA-256 hex), `state` (current / voided / superseded), `retaken_by_capture_reference`. Supplies the `rendered-page` citation.

**PublicRecordEvidence** — mirror of RenderCheck's extraction: `extraction_reference`, `capture_reference`, `capture_checksum`, `record_type` (catalogue value, e.g. the Hillside store visit record), `record_label`, `fields` (verbatim rendered values — for the named record at least `address` and `hours`), `extracted_at`, `state`. Supplies the `public-record` citation and must stay bound to the capture checksum it was read off.

**FormReturnEvidence** — mirror of the tester's FormCheck result: the FormCheck-owned reference, the `capture_reference` the form was exercised against, `outcome` (returned_record / no_record / observed_error), `submission_reference`, `acknowledgement_text`, `received_at`, `test_marked` (studio test declared in the message field), `state`. Supplies the `form-return` citation. **Unresolved:** FormCheck has no built sketch in this run, so its exact record and reference field names are unknown; the mirror above is a local input shape and Draft must keep it tolerant of FormCheck's eventual names rather than inventing peer fields as facts.

**AcceptanceRecord** — the numbered artefact: `acceptance_reference`, `case_reference`, `version_number` (1, 2, … per case), `standing` (DRAFT / SENT / ACCEPTED / REVISION_REQUESTED / SUPERSEDED / WITHDRAWN), five citations, `cited_change_id`, `cited_documentation_pin_id`, `client_recipient_name`, `client_recipient_email`, `assembled_at`, `assembled_by`, `sent_at`, `decision` (see ClientDecision), `accepted_late` (signed after `client_acceptance_due_at`), `supersedes_acceptance_reference`, `superseded_by_acceptance_reference`, `withdrawal_reason_code`, `withdrawn_at`.

**ClientDecision** — `outcome` (ACCEPTED / REVISION_REQUESTED), `signer_name`, `signer_role` (CLIENT_OWNER / CLIENT_DELEGATE), `signer_email`, `signed_at` (UTC), `decision_evidence_reference` (the client's own reply/acknowledgement the staff read the decision from), `disputed_evidence_kinds` (subset of the five; non-empty iff REVISION_REQUESTED), `note`.

**AcceptanceEvent** — append-only trail of mirrors, readiness refusals, assemblies, sends, decisions, corrections, withdrawals and supersessions, with before/after values for corrections.

4. **Tools**

Capabilities the workflows need; names, signatures, defaults and envelopes are Draft's.

*Mirroring (discovery of the upstream business fact).* A tool to file the CutoverDesk case handover by `case_reference` (the operator obtains it from CutoverDesk `list_cases`/`get_case`), and tools to record/replace each upstream evidence reference onto that case: documentation pin, performed change, domain check, render capture, public-record extraction, form return. Each takes the peer reference plus the consequential fields above, refuses a reference belonging to a different case or hostname, and replaces (not silently overwrites) an earlier mirror of the same kind with the newer reference so a re-pin, a restated change, a retaken capture or a re-issued check is traceable. A retire/withdraw tool retires a mirror recorded against the wrong case or read wrongly.

*Readiness check (refusal path).* A check tool over a case returns the readiness verdict and coded findings naming each missing, void, future-stamped, mismatched or out-of-order evidence kind, and never creates a record. This is the path that produces the brief's "package naming the missing or mismatched evidence kinds" when the post-change read still shows the old nameservers.

*Assembly and send.* An assemble tool creates the next numbered acceptance record as a DRAFT from the current five citations and the case's change/pin ids, refusing when readiness fails. A send tool sends the record to the named client recipient and stamps `sent_at`; it requires a complete DRAFT and re-runs readiness at send time (evidence may have been retaken since assembly). A discard tool drops a never-sent draft.

*Decision.* A record-decision tool takes the outcome, signer name/role/email, `signed_at`, `decision_evidence_reference` and (for a revision request) the disputed kinds. It refuses a signer role of studio staff, refuses a `signed_at` earlier than `sent_at` or earlier than the latest cited evidence instant, refuses a future `signed_at`, and refuses a revision request with no disputed kind. A correction tool repairs a mis-keyed signer identity or signing instant with before/after audit rather than rewriting history.

*Correction and replacement.* A withdraw tool retires a sent record whose citation went stale or which was assembled against the wrong case, with a coded reason; the replacement is a new numbered version. A supersede link is recorded when the new version is sent.

*Readback.* A full read of one acceptance record (citations, instants, decision, standing, supersession), a list across a case with versions and standings, and a reference-data read of the closed catalogues below. The desk also exposes the exact payload CutoverDesk's `record_acceptance_standing` consumes — see Response Examples — so the operator can hand off without translation.

5. **State & Rules**

**Readiness rules (each stated once; all are checked at assembly *and* at send).**
- R1. All five shared kinds must be cited exactly once each, present, and not void/withdrawn; the case's `required_evidence_kinds` must equal the shared five. Any citation instant later than the desk's current instant is a refusal, not a tolerated skew.
- R2. `hosting-documentation`: the pinned version's `doc_standing_at_read` must still be current at assembly (a version PlatformDocs withdrew or superseded no longer stands — the coordinator must re-pin and restate, which changes the citation), and `doc_published_at` must be strictly before `changed_at`. A version published on or after the save cannot be the basis of the change.
- R3. `domain-delegation`: the check must be complete (both a pre-change and a post-change delegation read), `citable` and not voided; `post_change_checked_as_of` must be later than `changed_at`; `delegation_verdict` must be `match` and the check's documented pair must equal the change's `saved_nameservers` as a lowercase FQDN set (DNS names are case-insensitive, RFC 4343). A `mismatch` verdict is the alternate path: readiness fails with a delegation-mismatch finding and no record can be assembled.
- R4. `rendered-page`: `captured_at` must be later than the check's `post_change_checked_as_of`; `follows_check_reference` must name that same check; the capture must be current (not voided or retaken) and `http_status` must be a successful response (RFC 9110 2xx, in practice 200) with a final URL on the case hostname and a well-formed 64-hex SHA-256 `snapshot_checksum`.
- R5. `public-record`: the extraction must be bound to the same capture and capture checksum, `extracted_at` not earlier than `captured_at`, and the named record type's required rendered field keys (address, hours for the Hillside store visit record) must be present with non-empty values.
- R6. `form-return`: `outcome` must be `returned_record` with a `submission_reference`, non-empty `acknowledgement_text`, `received_at` later than `post_change_checked_as_of`, and the form must have been exercised against the case's current capture — a retaken capture makes the earlier form evidence stale and readiness fails.
- R7. Every finding is coded and names the evidence kind; a failed check never creates, sends or mutates an acceptance record.

**Decision rules.**
- R8. Only the client decides. `signer_role` must be CLIENT_OWNER or CLIENT_DELEGATE; a studio role, or a signer name matching a studio operator, is refused, as is recording an acceptance "on her behalf". The staff member records the decision *and* the `decision_evidence_reference` it was read from.
- R9. `signed_at` must be ≥ `sent_at`, ≥ every cited instant, and ≤ the desk's current instant. A `signed_at` after `client_acceptance_due_at` is accepted but flagged `accepted_late` (CutoverDesk derives its own `acceptance_late` from the same comparison).
- R10. REVISION_REQUESTED requires at least one `disputed_evidence_kinds` entry. The desk marks those kinds disputed for the case and sends them in the handoff; it does **not** void the peer's record — RenderCheck, DomainDesk, FormCheck and PlatformDocs own their voids. A new acceptance version may be assembled only once a fresh, non-void reference exists for each disputed kind. AcceptanceDesk cannot assemble a second standing record while a revision-requested or sent record is unresolved; the recovery path is withdraw-then-new-version.

**Staleness, correction and terminal paths.**
- R11. If a cited peer record is later voided, retaken, restated or superseded (change restated, check voided, capture retaken, documentation re-pinned, form result withdrawn) before the client decides, the record's citations are stale: withdraw the record with a coded reason and assemble a new numbered version. Earlier versions stay readable and are never edited.
- R12. A mistaken case mirror or a record assembled against the wrong hostname is withdrawn, not deleted. A mis-keyed signer identity or signing instant is corrected with before/after audit; if the wrong decision was recorded, the record is withdrawn and the client's actual decision recorded against a fresh version.
- R13. An ACCEPTED record whose citation is afterwards found wrong cannot be edited: it is withdrawn with a reason and a corrected version is sent, which is what the coordinator's mirror and case closure follow. Withdrawal after acceptance reopens the coordinator's case in practice — the acceptance mirror stops standing.
- R14. Nothing here changes registrar, registry, documentation, capture or form state; the desk's only outward effect is the handoff payload below plus the client message.

**Scenario choices (not source facts).** The opening state has no acceptance records and no mirrored case, so the first reachable action is mirroring the CutoverDesk handover. The version-numbering scheme, the `decision_evidence_reference` field, and treating the Hillside record's required keys as `address` + `hours` are local design choices Draft may settle; the five evidence kinds, the ordering constraints, the signer-is-the-client rule and the handoff keys are fixed by the brief and CutoverDesk.

6. **Reference Data**

**Evidence kinds (closed, shared, exactly five)** — needed to build and validate every record; each has one citation instant meaning: `domain-delegation` → `post_change_checked_as_of`; `hosting-documentation` → `doc_published_at` (plus version label); `rendered-page` → `captured_at`; `public-record` → `extracted_at`; `form-return` → `received_at`.

**Acceptance standings (closed)**: DRAFT, SENT, ACCEPTED, REVISION_REQUESTED, SUPERSEDED, WITHDRAWN. Only ACCEPTED closes the case downstream.

**Decision outcomes (closed)**: ACCEPTED, REVISION_REQUESTED.

**Signer roles (closed)**: CLIENT_OWNER, CLIENT_DELEGATE. Studio roles are refused by R8.

**Readiness finding codes (representative, ≤10)**: EVIDENCE_MISSING, EVIDENCE_VOID, EVIDENCE_FUTURE_STAMPED, DOC_NOT_CURRENT, DOC_NOT_BEFORE_CHANGE, CHECK_INCOMPLETE, DELEGATION_MISMATCH, CAPTURE_BEFORE_CHECK, CAPTURE_NOT_CURRENT, RECORD_NOT_ON_CAPTURE, FORM_NOT_RETURNED. The desk should expose a full closed list; Draft may extend the tail (e.g. FORM_AGAINST_STALE_CAPTURE, CASE_NOT_MIRRORED).

**Withdrawal / correction reason codes (representative, ≤10)**: WRONG_CASE, EVIDENCE_RETAKEN, EVIDENCE_RESTATED, DOCUMENTATION_REPINNED, CLIENT_DISPUTED, SIGNER_ERROR, SUPERSEDED_BY_REISSUE.

**Delivery channel for the client message**: EMAIL to `client_recipient_email` (studio-local choice; the brief names no other channel).

**Prerequisite data, not fixture people**: the case handover (`case_reference`, hostname, `client_owner_name` = Marisol Reyes, `client_acceptance_due_at`) is the only prerequisite, obtained from CutoverDesk at the time of use; the five evidence references are obtained from their owning desks during the workflow. No seeded acceptance records, no seeded evidence.

7. **Response Examples**

Source limitation: there is no external API specification for this record, so no vendor response shape can be verified, and this report deliberately does not invent local record/list/pagination/error JSON — Draft settles those. The one *fixed* wire is the supplied CutoverDesk contract, and AcceptanceDesk must preserve its declared keys and JSON types exactly when the operator hands the standing over: `record_acceptance_standing(case_reference, acceptance_reference, standing, signer_name, signer_role, signed_at, cited_change_id, cited_documentation_pin_id, cited_evidence, disputed_evidence_kinds)`. `cited_evidence` carries the per-kind citations with each reference and instant (the five kinds are its keys; the inner shape is Draft's), `cited_change_id` and `cited_documentation_pin_id` name the coordinator's own records explicitly, and `disputed_evidence_kinds` is a subset of the five, non-empty only for a revision request. Lateness is not an extra key: CutoverDesk derives `acceptance_late` from `signed_at` against the case's `client_acceptance_due_at`.

Peer shapes this desk consumes but does not own (for Draft's mapping only): RDAP domain/network object members used by DomainDesk (`ldhName`, `status`, `events`, `nameservers`, `startAddress`/`endAddress`, `ipVersion`, `name`, `type`, `country`, registrant entity vCard) are RFC 9083 shapes; `198.51.100.0/24` is RFC 5737 documentation space, so its Juniper Hosting registrant is a simulator fixture. HTTP capture fields follow RFC 9110 (status code, final URL after redirects); the snapshot checksum is a 64-character lowercase hex SHA-256 (FIPS 180-4); all instants are RFC 3339 UTC while the cutover window and studio hours are America/Los_Angeles (PDT, UTC−7) in July; the client signature is recorded as an electronic signature under the ESIGN Act definition (15 U.S.C. § 7001), executed by the client, not the studio.